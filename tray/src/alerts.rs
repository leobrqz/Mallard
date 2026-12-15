// SPDX-License-Identifier: GPL-3.0-only
//! Locally derived alerts.
//!
//! The Mallard backend verified in this repository has no alerts feed
//! endpoint, so the tray does not invent one. "Recent alerts" combines:
//! 1. active conditions derived from the latest real API snapshot, and
//! 2. status transitions actually observed by this tray process while running.
//!
//! Events live in memory only and are never presented as persisted history.

use crate::model::{
    GameState, GameUnknown, HealthSnapshot, PanelState, ServerSnapshot, ServerStatus,
};
use crate::util::{format_age, shorten};
use std::collections::{HashMap, VecDeque};

pub const DEFAULT_ALERT_CAPACITY: usize = 20;

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Severity {
    Info,
    Warning,
    Critical,
}

impl Severity {
    pub fn label(self) -> &'static str {
        match self {
            Severity::Info => "INFO",
            Severity::Warning => "WARNING",
            Severity::Critical => "CRITICAL",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AlertEntry {
    pub at_secs: u64,
    pub severity: Severity,
    pub message: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ActiveAlert {
    pub severity: Severity,
    pub message: String,
}

/// Conditions derived from one snapshot. Nothing is carried over from older
/// polls, so every entry corresponds to real data from the latest check.
pub fn active_alerts(snapshot: &HealthSnapshot) -> Vec<ActiveAlert> {
    let mut alerts = Vec::new();
    match &snapshot.panel {
        PanelState::Online { .. } => {}
        PanelState::Unreachable { reason } => alerts.push(ActiveAlert {
            severity: Severity::Critical,
            message: format!("Panel unreachable: {}", shorten(reason, 160)),
        }),
    }
    match &snapshot.game {
        GameState::Unknown(GameUnknown::TokenRequired) => alerts.push(ActiveAlert {
            severity: Severity::Warning,
            message: "API token not configured — game server health and player counts are unknown"
                .to_string(),
        }),
        GameState::Unknown(GameUnknown::TokenRejected { status }) => alerts.push(ActiveAlert {
            severity: Severity::Critical,
            message: format!(
                "API token rejected (HTTP {status}) — game server health and player counts are unknown"
            ),
        }),
        GameState::Unknown(GameUnknown::RequestFailed { detail }) => alerts.push(ActiveAlert {
            severity: Severity::Warning,
            message: format!(
                "Server list request failed ({}) — game server health and player counts are unknown",
                shorten(detail, 120)
            ),
        }),
        // Panel unreachable already produces the panel alert above.
        GameState::Unknown(GameUnknown::PanelUnreachable { .. }) => {}
        GameState::NoServers => {}
        GameState::Known(servers) => {
            for server in servers {
                let name = shorten(&server.name, 48);
                match &server.status {
                    ServerStatus::Running => {
                        let players_unknown = server
                            .players
                            .as_ref()
                            .and_then(|p| p.online)
                            .is_none();
                        if players_unknown {
                            alerts.push(ActiveAlert {
                                severity: Severity::Warning,
                                message: format!(
                                    "Server '{name}' player count unavailable (no reliable report from the server ping)"
                                ),
                            });
                        }
                    }
                    ServerStatus::Stopped => alerts.push(ActiveAlert {
                        severity: Severity::Warning,
                        message: format!("Server '{name}' is stopped"),
                    }),
                    ServerStatus::Crashed => alerts.push(ActiveAlert {
                        severity: Severity::Critical,
                        message: format!(
                            "Server '{name}' crashed (last reported state indicates an unexpected stop)"
                        ),
                    }),
                    ServerStatus::Unknown { reason } => alerts.push(ActiveAlert {
                        severity: Severity::Warning,
                        message: format!(
                            "Server '{name}' status unknown: {}",
                            shorten(reason, 140)
                        ),
                    }),
                }
            }
        }
    }
    alerts
}

/// Stateful observer that turns snapshot-to-snapshot differences into recent
/// event entries. The first observation only establishes the baseline.
#[derive(Debug, Clone)]
pub struct AlertTracker {
    prev: Option<HealthSnapshot>,
    events: VecDeque<AlertEntry>,
    capacity: usize,
}

impl AlertTracker {
    pub fn new(capacity: usize) -> Self {
        AlertTracker {
            prev: None,
            events: VecDeque::new(),
            capacity: capacity.max(1),
        }
    }

    /// Observe a new snapshot and return any events generated by comparing it
    /// with the previous one. The first call never generates events.
    pub fn observe(&mut self, snapshot: &HealthSnapshot) -> Vec<AlertEntry> {
        let mut fresh = Vec::new();
        if let Some(prev) = &self.prev {
            diff_snapshots(prev, snapshot, &mut fresh);
        }
        for entry in &fresh {
            self.events.push_back(entry.clone());
            while self.events.len() > self.capacity {
                self.events.pop_front();
            }
        }
        self.prev = Some(snapshot.clone());
        fresh
    }

    /// Events oldest first.
    pub fn events(&self) -> Vec<AlertEntry> {
        self.events.iter().cloned().collect()
    }
}

fn event(at_secs: u64, severity: Severity, message: impl Into<String>) -> AlertEntry {
    AlertEntry {
        at_secs,
        severity,
        message: message.into(),
    }
}

fn diff_snapshots(prev: &HealthSnapshot, curr: &HealthSnapshot, out: &mut Vec<AlertEntry>) {
    let at = curr.checked_at_secs;
    match (&prev.panel, &curr.panel) {
        (PanelState::Online { .. }, PanelState::Unreachable { reason }) => {
            out.push(event(
                at,
                Severity::Critical,
                format!("Panel became unreachable: {}", shorten(reason, 140)),
            ));
        }
        (PanelState::Unreachable { .. }, PanelState::Online { version }) => {
            let suffix = version
                .as_deref()
                .map(str::trim)
                .filter(|v| !v.is_empty())
                .map(|v| format!(" ({})", shorten(v, 32)))
                .unwrap_or_default();
            out.push(event(
                at,
                Severity::Info,
                format!("Panel reachable again{suffix}"),
            ));
        }
        _ => {}
    }

    // Game-availability transitions are only compared while the panel itself
    // stayed online, so a panel outage produces one panel event rather than a
    // burst of redundant game events.
    if prev.panel_online() && curr.panel_online() {
        let prev_issue = game_issue(&prev.game);
        let curr_issue = game_issue(&curr.game);
        match (prev_issue, curr_issue) {
            (None, Some((severity, message))) => {
                out.push(event(
                    at,
                    severity,
                    format!("Game health unavailable: {message}"),
                ));
            }
            (Some(_), None) => {
                out.push(event(
                    at,
                    Severity::Info,
                    "Game health data is available again".to_string(),
                ));
            }
            (Some((_, old_msg)), Some((severity, new_msg))) if old_msg != new_msg => {
                out.push(event(
                    at,
                    severity,
                    format!("Game health unavailable: {new_msg}"),
                ));
            }
            _ => {}
        }

        if let (GameState::Known(old), GameState::Known(new)) = (&prev.game, &curr.game) {
            let old_map: HashMap<&str, &ServerSnapshot> =
                old.iter().map(|s| (s.id.as_str(), s)).collect();
            for server in new {
                let Some(previous) = old_map.get(server.id.as_str()) else {
                    continue;
                };
                if let Some((severity, message)) = server_transition(previous, server) {
                    out.push(event(at, severity, message));
                }
            }
        }
    }
}

fn game_issue(game: &GameState) -> Option<(Severity, String)> {
    match game {
        GameState::Unknown(GameUnknown::TokenRequired) => Some((
            Severity::Warning,
            "API token required — game server health and player counts are unknown".to_string(),
        )),
        GameState::Unknown(GameUnknown::TokenRejected { status }) => Some((
            Severity::Critical,
            format!(
                "API token rejected (HTTP {status}) — game server health and player counts are unknown"
            ),
        )),
        GameState::Unknown(GameUnknown::RequestFailed { detail }) => Some((
            Severity::Warning,
            format!(
                "server list request failed ({}) — game server health and player counts are unknown",
                shorten(detail, 120)
            ),
        )),
        _ => None,
    }
}

fn server_transition(old: &ServerSnapshot, new: &ServerSnapshot) -> Option<(Severity, String)> {
    use ServerStatus::*;
    let name = shorten(&new.name, 48);
    match (&old.status, &new.status) {
        (Running, Stopped) => Some((Severity::Warning, format!("Server '{name}' stopped"))),
        (Running, Crashed) => Some((Severity::Critical, format!("Server '{name}' crashed"))),
        (Running, Unknown { reason }) => Some((
            Severity::Warning,
            format!("Lost live status for '{name}': {}", shorten(reason, 120)),
        )),
        (Stopped, Running) => Some((Severity::Info, format!("Server '{name}' started"))),
        (Crashed, Running) => Some((Severity::Info, format!("Server '{name}' restarted"))),
        (Unknown { .. }, Running) => {
            Some((Severity::Info, format!("Server '{name}' is running again")))
        }
        (Stopped, Crashed) => Some((Severity::Critical, format!("Server '{name}' crashed"))),
        (Crashed, Stopped) => Some((
            Severity::Info,
            format!("Server '{name}' crash flag cleared (now stopped)"),
        )),
        (Stopped, Unknown { reason }) | (Crashed, Unknown { reason }) => Some((
            Severity::Warning,
            format!("Status unavailable for '{name}': {}", shorten(reason, 120)),
        )),
        (Unknown { .. }, Stopped) => Some((Severity::Info, format!("Server '{name}' is stopped"))),
        (Unknown { .. }, Crashed) => Some((Severity::Critical, format!("Server '{name}' crashed"))),
        _ => None,
    }
}

pub fn menu_alerts_label(active_count: usize) -> String {
    if active_count == 0 {
        "Recent alerts…".to_string()
    } else {
        format!("Recent alerts ({active_count})…")
    }
}

/// Full text for the "Recent alerts..." dialog.
pub fn alerts_dialog_text(
    snapshot: Option<&HealthSnapshot>,
    events: &[AlertEntry],
    now_secs: u64,
) -> String {
    let mut out = String::new();
    out.push_str("Mallard Tray — Recent alerts\n\n");
    match snapshot {
        None => {
            out.push_str("Active alerts: unknown (no health check has completed yet).\n\n");
        }
        Some(snapshot) => {
            let active = active_alerts(snapshot);
            if active.is_empty() {
                out.push_str("Active alerts from the latest check: None.\n\n");
            } else {
                out.push_str(&format!(
                    "Active alerts from the latest check ({}):\n",
                    active.len()
                ));
                for alert in &active {
                    out.push_str(&format!(
                        "  [{}] {}\n",
                        alert.severity.label(),
                        alert.message
                    ));
                }
                out.push('\n');
            }
        }
    }
    if events.is_empty() {
        out.push_str("Recent events observed by the tray: None since the tray started.\n");
    } else {
        out.push_str(&format!(
            "Recent events observed by the tray ({}):\n",
            events.len()
        ));
        // Newest first for quick scanning.
        for entry in events.iter().rev() {
            let age = format_age(now_secs.saturating_sub(entry.at_secs));
            out.push_str(&format!(
                "  [{age}] [{}] {}\n",
                entry.severity.label(),
                entry.message
            ));
        }
    }
    out.push_str(
        "\nAlerts are derived locally from real Mallard API responses and live only in this tray session; the backend has no alerts feed yet.",
    );
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{PanelState, PlayerInfo};

    fn online(version: &str) -> PanelState {
        PanelState::Online {
            version: Some(version.to_string()),
        }
    }

    fn srv(id: &str, name: &str, status: ServerStatus, online: Option<u32>) -> ServerSnapshot {
        ServerSnapshot {
            id: id.to_string(),
            name: name.to_string(),
            status,
            players: online.map(|n| PlayerInfo {
                online: Some(n),
                max: Some(20),
                names: vec![],
            }),
            version: None,
            world: None,
            last_sample: None,
        }
    }

    fn snap(panel: PanelState, game: GameState, at: u64) -> HealthSnapshot {
        HealthSnapshot {
            panel,
            game,
            checked_at_secs: at,
        }
    }

    #[test]
    fn healthy_snapshot_has_no_active_alerts() {
        let snapshot = snap(
            online("4.11.1"),
            GameState::Known(vec![srv("a", "Survival", ServerStatus::Running, Some(2))]),
            100,
        );
        assert!(active_alerts(&snapshot).is_empty());
    }

    #[test]
    fn active_alerts_cover_panel_and_game_problems_honestly() {
        let unreachable = snap(
            PanelState::Unreachable {
                reason: "connection failed:\nrefused".to_string(),
            },
            GameState::Unknown(GameUnknown::PanelUnreachable {
                reason: "connection failed: refused".to_string(),
            }),
            100,
        );
        let alerts = active_alerts(&unreachable);
        assert_eq!(alerts.len(), 1);
        assert_eq!(alerts[0].severity, Severity::Critical);
        assert!(alerts[0]
            .message
            .starts_with("Panel unreachable: connection failed: refused"));

        let no_token = snap(
            online("4.11.1"),
            GameState::Unknown(GameUnknown::TokenRequired),
            100,
        );
        let alerts = active_alerts(&no_token);
        assert_eq!(alerts.len(), 1);
        assert_eq!(alerts[0].severity, Severity::Warning);
        assert!(alerts[0].message.contains("token not configured"));

        let rejected = snap(
            online("4.11.1"),
            GameState::Unknown(GameUnknown::TokenRejected { status: 403 }),
            100,
        );
        let alerts = active_alerts(&rejected);
        assert_eq!(alerts[0].severity, Severity::Critical);
        assert!(alerts[0].message.contains("HTTP 403"));

        let failed = snap(
            online("4.11.1"),
            GameState::Unknown(GameUnknown::RequestFailed {
                detail: "HTTP 500".to_string(),
            }),
            100,
        );
        let alerts = active_alerts(&failed);
        assert!(alerts[0]
            .message
            .contains("Server list request failed (HTTP 500)"));

        let mixed = snap(
            online("4.11.1"),
            GameState::Known(vec![
                srv("a", "Crashed", ServerStatus::Crashed, Some(0)),
                srv("b", "Offline", ServerStatus::Stopped, Some(0)),
                srv(
                    "c",
                    "Mystery",
                    ServerStatus::Unknown {
                        reason: "HTTP 500".to_string(),
                    },
                    None,
                ),
                ServerSnapshot {
                    id: "d".into(),
                    name: "Laggy".into(),
                    status: ServerStatus::Running,
                    players: Some(PlayerInfo {
                        online: None,
                        max: None,
                        names: vec![],
                    }),
                    version: None,
                    world: None,
                    last_sample: None,
                },
            ]),
            100,
        );
        let alerts = active_alerts(&mixed);
        assert_eq!(alerts.len(), 4);
        assert_eq!(alerts[0].severity, Severity::Critical);
        assert!(alerts[0].message.contains("'Crashed' crashed"));
        assert!(alerts[1].message.contains("'Offline' is stopped"));
        assert!(alerts[2]
            .message
            .contains("'Mystery' status unknown: HTTP 500"));
        assert!(alerts[3]
            .message
            .contains("'Laggy' player count unavailable"));
    }

    #[test]
    fn first_observation_is_baseline_only() {
        let mut tracker = AlertTracker::new(5);
        let first = snap(
            PanelState::Unreachable {
                reason: "refused".to_string(),
            },
            GameState::Unknown(GameUnknown::PanelUnreachable {
                reason: "refused".to_string(),
            }),
            100,
        );
        assert!(tracker.observe(&first).is_empty());
        assert!(tracker.events().is_empty());
        // Active alerts still report the problem from the latest snapshot.
        assert_eq!(active_alerts(&first).len(), 1);
    }

    #[test]
    fn panel_outage_and_recovery_are_logged_once() {
        let mut tracker = AlertTracker::new(10);
        let healthy_game =
            || GameState::Known(vec![srv("a", "Survival", ServerStatus::Running, Some(1))]);
        tracker.observe(&snap(online("4.11.1"), healthy_game(), 100));
        let down = snap(
            PanelState::Unreachable {
                reason: "timed out".to_string(),
            },
            GameState::Unknown(GameUnknown::PanelUnreachable {
                reason: "timed out".to_string(),
            }),
            130,
        );
        let events = tracker.observe(&down);
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].severity, Severity::Critical);
        assert_eq!(events[0].at_secs, 130);
        assert!(events[0]
            .message
            .contains("Panel became unreachable: timed out"));

        // Still down: no duplicate event.
        assert!(tracker.observe(&down).is_empty());

        let back = snap(online("4.11.2"), healthy_game(), 160);
        let events = tracker.observe(&back);
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].severity, Severity::Info);
        assert_eq!(events[0].message, "Panel reachable again (4.11.2)");
        assert_eq!(tracker.events().len(), 2);
    }

    #[test]
    fn token_issue_transitions_are_logged() {
        let mut tracker = AlertTracker::new(10);
        let servers = GameState::Known(vec![srv("a", "Survival", ServerStatus::Running, Some(1))]);
        tracker.observe(&snap(online("4.11.1"), servers.clone(), 100));

        let no_token = snap(
            online("4.11.1"),
            GameState::Unknown(GameUnknown::TokenRequired),
            110,
        );
        let events = tracker.observe(&no_token);
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].severity, Severity::Warning);
        assert!(events[0].message.contains("API token required"));
        assert!(tracker.observe(&no_token).is_empty());

        let rejected = snap(
            online("4.11.1"),
            GameState::Unknown(GameUnknown::TokenRejected { status: 403 }),
            120,
        );
        let events = tracker.observe(&rejected);
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].severity, Severity::Critical);
        assert!(events[0].message.contains("HTTP 403"));

        let events = tracker.observe(&snap(online("4.11.1"), servers, 130));
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].severity, Severity::Info);
        assert_eq!(events[0].message, "Game health data is available again");
    }

    #[test]
    fn server_transitions_are_logged() {
        let mut tracker = AlertTracker::new(10);
        let s1 = || srv("a", "Survival", ServerStatus::Running, Some(2));
        tracker.observe(&snap(online("4.11.1"), GameState::Known(vec![s1()]), 100));

        // Running -> Stopped
        let events = tracker.observe(&snap(
            online("4.11.1"),
            GameState::Known(vec![srv("a", "Survival", ServerStatus::Stopped, Some(0))]),
            110,
        ));
        assert_eq!(events.len(), 1);
        assert_eq!(events[0].severity, Severity::Warning);
        assert_eq!(events[0].message, "Server 'Survival' stopped");

        // Stopped -> Running
        let events = tracker.observe(&snap(online("4.11.1"), GameState::Known(vec![s1()]), 120));
        assert_eq!(events[0].severity, Severity::Info);
        assert_eq!(events[0].message, "Server 'Survival' started");

        // Running -> Crashed
        let events = tracker.observe(&snap(
            online("4.11.1"),
            GameState::Known(vec![srv("a", "Survival", ServerStatus::Crashed, Some(0))]),
            130,
        ));
        assert_eq!(events[0].severity, Severity::Critical);
        assert_eq!(events[0].message, "Server 'Survival' crashed");

        // Crashed -> Running
        let events = tracker.observe(&snap(online("4.11.1"), GameState::Known(vec![s1()]), 140));
        assert_eq!(events[0].message, "Server 'Survival' restarted");

        // Running -> Unknown
        let events = tracker.observe(&snap(
            online("4.11.1"),
            GameState::Known(vec![srv(
                "a",
                "Survival",
                ServerStatus::Unknown {
                    reason: "HTTP 500".to_string(),
                },
                None,
            )]),
            150,
        ));
        assert_eq!(events[0].severity, Severity::Warning);
        assert!(events[0]
            .message
            .contains("Lost live status for 'Survival': HTTP 500"));

        // Unknown -> Unknown with a different reason: no noisy repeat.
        let events = tracker.observe(&snap(
            online("4.11.1"),
            GameState::Known(vec![srv(
                "a",
                "Survival",
                ServerStatus::Unknown {
                    reason: "HTTP 502".to_string(),
                },
                None,
            )]),
            160,
        ));
        assert!(events.is_empty());
    }

    #[test]
    fn event_capacity_drops_oldest() {
        let mut tracker = AlertTracker::new(2);
        tracker.observe(&snap(
            online("4.11.1"),
            GameState::Known(vec![srv("a", "A", ServerStatus::Stopped, Some(0))]),
            100,
        ));
        for (i, state) in [
            ServerStatus::Running,
            ServerStatus::Stopped,
            ServerStatus::Running,
        ]
        .into_iter()
        .enumerate()
        {
            tracker.observe(&snap(
                online("4.11.1"),
                GameState::Known(vec![srv("a", "A", state, Some(0))]),
                110 + i as u64,
            ));
        }
        let events = tracker.events();
        assert_eq!(events.len(), 2);
        // Oldest ("started" at t=110) was dropped; the two newest remain.
        assert!(events[0].message.ends_with("stopped"));
        assert!(events[1].message.ends_with("started"));
    }

    #[test]
    fn dialog_text_formats_active_and_recent_events() {
        let snapshot = snap(
            online("4.11.1"),
            GameState::Known(vec![srv("a", "Survival", ServerStatus::Crashed, Some(0))]),
            200,
        );
        let events = vec![
            AlertEntry {
                at_secs: 100,
                severity: Severity::Warning,
                message: "Server 'Survival' stopped".to_string(),
            },
            AlertEntry {
                at_secs: 190,
                severity: Severity::Critical,
                message: "Server 'Survival' crashed".to_string(),
            },
        ];
        let text = alerts_dialog_text(Some(&snapshot), &events, 250);
        assert!(text.contains("Active alerts from the latest check (1):"));
        assert!(text.contains("[CRITICAL] Server 'Survival' crashed (last reported state"));
        assert!(text.contains("Recent events observed by the tray (2):"));
        let crashed_pos = text
            .find("[1m ago] [CRITICAL] Server 'Survival' crashed")
            .unwrap();
        let stopped_pos = text
            .find("[2m ago] [WARNING] Server 'Survival' stopped")
            .unwrap();
        assert!(
            crashed_pos < stopped_pos,
            "newest event should appear first"
        );
        assert!(text.contains("live only in this tray session"));
    }

    #[test]
    fn dialog_text_handles_empty_states() {
        let snapshot = snap(
            online("4.11.1"),
            GameState::Known(vec![srv("a", "Survival", ServerStatus::Running, Some(1))]),
            100,
        );
        let text = alerts_dialog_text(Some(&snapshot), &[], 100);
        assert!(text.contains("Active alerts from the latest check: None."));
        assert!(text.contains("Recent events observed by the tray: None since the tray started."));

        let text = alerts_dialog_text(None, &[], 100);
        assert!(text.contains("Active alerts: unknown"));
    }

    #[test]
    fn menu_label_reflects_active_count() {
        assert_eq!(menu_alerts_label(0), "Recent alerts…");
        assert_eq!(menu_alerts_label(2), "Recent alerts (2)…");
    }
}
