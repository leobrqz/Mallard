// SPDX-License-Identifier: GPL-3.0-only
//! Exit confirmation logic.
//!
//! Exiting the tray only closes the tray icon: it never stops the Mallard
//! panel or Paper, and closing a browser tab does not stop Paper either.
//! Even so, Exit asks for explicit confirmation whenever a game server is
//! running, a server's state is unknown, or game health itself cannot be
//! verified (panel unreachable, no token, rejected token, API error). The
//! confirmation lists every active/cannot-be-confirmed server with its real
//! player count, or states honestly that game health is unknown.
//!
//! All of the text is built here from the fresh snapshot so it can be unit
//! tested without showing a Win32 dialog.

use crate::health::server_players_text;
use crate::model::{GameState, GameUnknown, HealthSnapshot, ServerSnapshot, ServerStatus};
use crate::util::shorten;

pub const EXIT_TITLE: &str = "Exit Mallard Tray?";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExitConfirmation {
    pub title: String,
    pub body: String,
    /// True when at least one server is confirmed running or has an unknown
    /// state; false when confirmation is required because game health itself
    /// cannot be verified.
    pub lists_servers: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ExitDecision {
    /// No server is active and every server state is known; Exit can close
    /// the tray immediately without a dialog.
    NoConfirmationNeeded,
    /// Show a real confirmation dialog; exit only if the user accepts.
    Confirm(ExitConfirmation),
}

const EXIT_NOTE: &str = "Exiting closes only the Mallard tray icon. The Mallard panel and its game servers keep running; connected players are not disconnected. Closing a browser tab never stops Paper, and neither does exiting this tray.";

fn active_server_line(server: &ServerSnapshot) -> String {
    let name = shorten(&server.name, 64);
    match &server.status {
        ServerStatus::Running => format!("  • {name} — running — {}", server_players_text(server)),
        ServerStatus::Unknown { reason } => {
            format!("  • {name} — status unknown — {}", shorten(reason, 160))
        }
        // Only Running and Unknown statuses are passed here.
        other => format!("  • {name} — {}", other.label()),
    }
}

fn unknown_reason_line(unknown: &GameUnknown) -> String {
    match unknown {
        GameUnknown::TokenRequired => {
            "  • API token required — no API token is configured, so game server health and player counts are unknown."
                .to_string()
        }
        GameUnknown::TokenRejected { status } => format!(
            "  • API token rejected (HTTP {status}) — the panel rejected the configured token, so game server health and player counts are unknown."
        ),
        GameUnknown::RequestFailed { detail } => format!(
            "  • Server list unavailable — {}; game server health and player counts are unknown.",
            shorten(detail, 160)
        ),
        GameUnknown::PanelUnreachable { reason } => format!(
            "  • Panel unreachable — {}; game server health and player counts are unknown.",
            shorten(reason, 160)
        ),
    }
}

/// Exit decision when no health check has completed yet. The tray cannot rule
/// out active servers, so Exit still asks for confirmation and says why.
pub fn build_pending_exit_decision() -> ExitDecision {
    ExitDecision::Confirm(ExitConfirmation {
        title: EXIT_TITLE.to_string(),
        body: format!(
            "Mallard Tray — Exit confirmation\n\nMallard Tray cannot verify which game servers are active:\n  • No health check has completed yet — server states and player counts are unknown.\n\n{}\n\nExit Mallard Tray?",
            EXIT_NOTE
        ),
        lists_servers: false,
    })
}

/// Decide whether Exit needs confirmation and build the dialog text.
pub fn build_exit_decision(snapshot: &HealthSnapshot) -> ExitDecision {
    match &snapshot.game {
        GameState::NoServers => ExitDecision::NoConfirmationNeeded,
        GameState::Unknown(unknown) => ExitDecision::Confirm(ExitConfirmation {
            title: EXIT_TITLE.to_string(),
            body: format!(
                "Mallard Tray — Exit confirmation\n\nMallard Tray cannot verify which game servers are active:\n{}\n\n{}\n\nExit Mallard Tray?",
                unknown_reason_line(unknown),
                EXIT_NOTE
            ),
            lists_servers: false,
        }),
        GameState::Known(servers) => {
            let relevant: Vec<&ServerSnapshot> = servers
                .iter()
                .filter(|s| matches!(s.status, ServerStatus::Running | ServerStatus::Unknown { .. }))
                .collect();
            if relevant.is_empty() {
                return ExitDecision::NoConfirmationNeeded;
            }
            let listing = relevant
                .iter()
                .map(|s| active_server_line(s))
                .collect::<Vec<_>>()
                .join("\n");
            ExitDecision::Confirm(ExitConfirmation {
                title: EXIT_TITLE.to_string(),
                body: format!(
                    "Mallard Tray — Exit confirmation\n\nThese game servers are running or their state cannot be confirmed:\n{listing}\n\n{EXIT_NOTE}\n\nExit Mallard Tray?"
                ),
                lists_servers: true,
            })
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{PanelState, PlayerInfo};

    fn online_panel() -> PanelState {
        PanelState::Online {
            version: Some("4.11.1".to_string()),
        }
    }

    fn server(
        id: &str,
        name: &str,
        status: ServerStatus,
        players: Option<PlayerInfo>,
    ) -> ServerSnapshot {
        ServerSnapshot {
            id: id.to_string(),
            name: name.to_string(),
            status,
            players,
            version: None,
            world: None,
            last_sample: None,
        }
    }

    fn snapshot(game: GameState) -> HealthSnapshot {
        HealthSnapshot {
            panel: online_panel(),
            game,
            checked_at_secs: 1_000,
        }
    }

    fn players(online: Option<u32>, max: Option<u32>, names: &[&str]) -> Option<PlayerInfo> {
        Some(PlayerInfo {
            online,
            max,
            names: names.iter().map(|s| s.to_string()).collect(),
        })
    }

    #[test]
    fn pending_first_check_requires_confirmation_and_admits_unknown() {
        let ExitDecision::Confirm(confirm) = build_pending_exit_decision() else {
            panic!("expected confirmation");
        };
        assert_eq!(confirm.title, "Exit Mallard Tray?");
        assert!(!confirm.lists_servers);
        assert!(confirm.body.contains("No health check has completed yet"));
        assert!(confirm.body.contains("player counts are unknown"));
        assert!(confirm.body.contains("neither does exiting this tray"));
        assert!(!confirm.body.contains("0 players"));
    }

    #[test]
    fn all_servers_stopped_or_crashed_needs_no_confirmation() {
        let snap = snapshot(GameState::Known(vec![
            server(
                "a",
                "Survival",
                ServerStatus::Stopped,
                players(Some(0), None, &[]),
            ),
            server(
                "b",
                "Creative",
                ServerStatus::Crashed,
                players(Some(0), None, &[]),
            ),
        ]));
        assert_eq!(
            build_exit_decision(&snap),
            ExitDecision::NoConfirmationNeeded
        );
    }

    #[test]
    fn no_servers_needs_no_confirmation() {
        let snap = snapshot(GameState::NoServers);
        assert_eq!(
            build_exit_decision(&snap),
            ExitDecision::NoConfirmationNeeded
        );
    }

    #[test]
    fn active_servers_require_confirmation_with_counts() {
        let snap = snapshot(GameState::Known(vec![
            server(
                "a",
                "Survival",
                ServerStatus::Running,
                players(Some(2), Some(20), &["Alex", "Steve"]),
            ),
            server(
                "b",
                "Creative",
                ServerStatus::Running,
                players(Some(0), Some(10), &[]),
            ),
            server(
                "c",
                "Lobby",
                ServerStatus::Stopped,
                players(Some(0), None, &[]),
            ),
        ]));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&snap) else {
            panic!("expected confirmation");
        };
        assert_eq!(confirm.title, "Exit Mallard Tray?");
        assert!(confirm.lists_servers);
        assert!(confirm
            .body
            .contains("• Survival — running — 2/20 players online (reported: Alex, Steve)"));
        assert!(confirm
            .body
            .contains("• Creative — running — 0/10 players online"));
        // Stopped servers are not active and must not be listed as affected.
        assert!(!confirm.body.contains("Lobby"));
        assert!(confirm.body.contains("keep running"));
        assert!(confirm
            .body
            .contains("Closing a browser tab never stops Paper"));
        assert!(confirm.body.ends_with("Exit Mallard Tray?"));
    }

    #[test]
    fn unknown_player_count_is_explicit_never_zero() {
        let snap = snapshot(GameState::Known(vec![
            server(
                "a",
                "Survival",
                ServerStatus::Running,
                players(None, None, &[]),
            ),
            server("b", "Creative", ServerStatus::Running, None),
        ]));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&snap) else {
            panic!("expected confirmation");
        };
        assert!(confirm.body.contains("Survival — running — count unknown"));
        assert!(confirm
            .body
            .contains("Creative — running — unknown (no player data reported)"));
        assert!(!confirm.body.contains("0 players"));
        assert!(!confirm.body.contains("0/"));
    }

    #[test]
    fn unknown_server_status_requires_confirmation_and_is_listed_honestly() {
        let snap = snapshot(GameState::Known(vec![
            server(
                "a",
                "Survival",
                ServerStatus::Running,
                players(Some(1), Some(20), &["Alex"]),
            ),
            server(
                "b",
                "Mystery",
                ServerStatus::Unknown {
                    reason: "stats request failed (HTTP 500)".to_string(),
                },
                None,
            ),
        ]));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&snap) else {
            panic!("expected confirmation");
        };
        assert!(confirm
            .body
            .contains("Survival — running — 1/20 players online (reported: Alex)"));
        assert!(confirm
            .body
            .contains("Mystery — status unknown — stats request failed (HTTP 500)"));
    }

    #[test]
    fn solo_unknown_status_requires_confirmation() {
        let snap = snapshot(GameState::Known(vec![server(
            "a",
            "Mystery",
            ServerStatus::Unknown {
                reason: "no statistics reported yet".to_string(),
            },
            None,
        )]));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&snap) else {
            panic!("expected confirmation");
        };
        assert!(confirm.lists_servers);
        assert!(confirm
            .body
            .contains("Mystery — status unknown — no statistics reported yet"));
    }

    #[test]
    fn missing_or_rejected_token_requires_confirmation_without_fake_servers() {
        let no_token = snapshot(GameState::Unknown(GameUnknown::TokenRequired));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&no_token) else {
            panic!("expected confirmation");
        };
        assert!(!confirm.lists_servers);
        assert!(confirm
            .body
            .contains("cannot verify which game servers are active"));
        assert!(confirm.body.contains("API token required"));
        assert!(confirm.body.contains("player counts are unknown"));
        assert!(confirm.body.contains("keep running"));
        assert!(!confirm.body.contains("• Survival"));

        let rejected = snapshot(GameState::Unknown(GameUnknown::TokenRejected {
            status: 403,
        }));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&rejected) else {
            panic!("expected confirmation");
        };
        assert!(confirm.body.contains("API token rejected (HTTP 403)"));
        assert!(!confirm.body.contains("0 players"));
    }

    #[test]
    fn panel_unreachable_requires_confirmation_and_is_honest() {
        let mut snap = snapshot(GameState::Unknown(GameUnknown::PanelUnreachable {
            reason: "connection failed: refused".to_string(),
        }));
        snap.panel = PanelState::Unreachable {
            reason: "connection failed: refused".to_string(),
        };
        let ExitDecision::Confirm(confirm) = build_exit_decision(&snap) else {
            panic!("expected confirmation");
        };
        assert!(!confirm.lists_servers);
        assert!(confirm
            .body
            .contains("Panel unreachable — connection failed: refused"));
        assert!(confirm
            .body
            .contains("game server health and player counts are unknown"));
        assert!(!confirm.body.contains("0 players"));
        assert!(!confirm.body.contains("stopped"));
    }

    #[test]
    fn request_failure_requires_confirmation() {
        let snap = snapshot(GameState::Unknown(GameUnknown::RequestFailed {
            detail: "server list request failed (HTTP 500)".to_string(),
        }));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&snap) else {
            panic!("expected confirmation");
        };
        assert!(confirm
            .body
            .contains("Server list unavailable — server list request failed (HTTP 500)"));
    }

    #[test]
    fn active_plus_unknown_player_listing() {
        let snap = snapshot(GameState::Known(vec![
            server(
                "a",
                "Survival",
                ServerStatus::Running,
                players(Some(2), None, &[]),
            ),
            server(
                "b",
                "Creative",
                ServerStatus::Running,
                players(None, None, &["Alex"]),
            ),
        ]));
        let ExitDecision::Confirm(confirm) = build_exit_decision(&snap) else {
            panic!("expected confirmation");
        };
        assert!(confirm
            .body
            .contains("Survival — running — 2 players online"));
        assert!(confirm
            .body
            .contains("count unknown (reported players: Alex)"));
    }
}
