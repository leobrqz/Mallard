// SPDX-License-Identifier: GPL-3.0-only
//! Pure health summarisation and formatting for tray labels and dialogs.
//!
//! Panel health and game health are always formatted separately. Missing
//! game data is worded as "Unknown" with a reason, never as stopped/zero.

use crate::model::{
    GameState, GameUnknown, HealthSnapshot, PanelState, PlayerInfo, ServerSnapshot, ServerStatus,
};
use crate::util::{format_age, shorten, truncate_chars};

pub fn players_word(n: u32) -> &'static str {
    if n == 1 {
        "player"
    } else {
        "players"
    }
}

pub fn servers_word(n: usize) -> &'static str {
    if n == 1 {
        "server"
    } else {
        "servers"
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct KnownSummary {
    pub total: usize,
    pub running: usize,
    pub stopped: usize,
    pub crashed: usize,
    pub unknown: usize,
    /// Sum of player counts that are actually reported. Never includes guesses.
    pub online_known: u32,
    pub players_known_servers: usize,
    pub players_unknown_servers: usize,
}

pub fn summarize_known(servers: &[ServerSnapshot]) -> KnownSummary {
    let mut summary = KnownSummary {
        total: servers.len(),
        ..KnownSummary::default()
    };
    for server in servers {
        match server.status {
            ServerStatus::Running => summary.running += 1,
            ServerStatus::Stopped => summary.stopped += 1,
            ServerStatus::Crashed => summary.crashed += 1,
            ServerStatus::Unknown { .. } => summary.unknown += 1,
        }
        match server.players.as_ref().and_then(|p| p.online) {
            Some(online) => {
                summary.online_known = summary.online_known.saturating_add(online);
                summary.players_known_servers += 1;
            }
            None => summary.players_unknown_servers += 1,
        }
    }
    summary
}

pub fn game_status_phrase(summary: &KnownSummary) -> String {
    if summary.total == 0 {
        return "No servers".to_string();
    }
    if summary.total == 1 {
        return if summary.running == 1 {
            "Running"
        } else if summary.stopped == 1 {
            "Stopped"
        } else if summary.crashed == 1 {
            "Crashed"
        } else {
            "Status unknown"
        }
        .to_string();
    }
    if summary.running == summary.total {
        return format!("All {} running", summary.total);
    }
    if summary.stopped == summary.total {
        return format!("All {} stopped", summary.total);
    }
    if summary.running == 0 {
        let mut parts = Vec::new();
        if summary.crashed > 0 {
            parts.push(format!("{} crashed", summary.crashed));
        }
        if summary.unknown > 0 {
            parts.push(format!("{} unknown", summary.unknown));
        }
        if summary.stopped > 0 {
            parts.push(format!("{} stopped", summary.stopped));
        }
        return parts.join(", ");
    }
    let mut parts = vec![format!("{} of {} running", summary.running, summary.total)];
    if summary.crashed > 0 {
        parts.push(format!("{} crashed", summary.crashed));
    }
    if summary.unknown > 0 {
        parts.push(format!("{} unknown", summary.unknown));
    }
    parts.join(", ")
}

pub fn players_phrase(summary: &KnownSummary) -> String {
    if summary.players_unknown_servers == 0 {
        let n = summary.online_known;
        format!("{n} {} online", players_word(n))
    } else if summary.players_known_servers == 0 {
        "player counts unknown".to_string()
    } else {
        let n = summary.online_known;
        format!(
            "{n} {} confirmed online; player count unknown for {} {}",
            players_word(n),
            summary.players_unknown_servers,
            servers_word(summary.players_unknown_servers)
        )
    }
}

/// Compact panel line for the tray menu.
pub fn panel_menu_line(snapshot: &HealthSnapshot) -> String {
    match &snapshot.panel {
        PanelState::Online {
            version: Some(version),
        } if !version.trim().is_empty() => {
            format!("Panel: Online ({})", shorten(version, 24))
        }
        PanelState::Online { .. } => "Panel: Online".to_string(),
        PanelState::Unreachable { .. } => "Panel: Unreachable".to_string(),
    }
}

/// Compact game line for the tray menu, kept separate from panel status.
pub fn game_menu_line(snapshot: &HealthSnapshot) -> String {
    match &snapshot.game {
        GameState::Unknown(unknown) => format!("Game: Unknown — {}", unknown.summary()),
        GameState::NoServers => "Game: No servers configured".to_string(),
        GameState::Known(servers) => {
            let summary = summarize_known(servers);
            let status = game_status_phrase(&summary);
            if summary.players_unknown_servers == 0 {
                format!("Game: {status} — {} online", summary.online_known)
            } else if summary.players_known_servers == 0 {
                format!("Game: {status} — players unknown")
            } else {
                format!("Game: {status} — player counts partly unknown")
            }
        }
    }
}

/// Tooltip for the notification-area icon (max 127 UTF-16 units on Windows).
pub fn tooltip_text(snapshot: &HealthSnapshot) -> String {
    let line = format!(
        "Mallard Tray | {} | {}",
        panel_menu_line(snapshot),
        game_menu_line(snapshot)
    );
    truncate_chars(&line, 127)
}

/// Format reported player names compactly, with an explicit "+N more" tail.
pub fn format_names(names: &[String]) -> String {
    const MAX_SHOWN: usize = 8;
    let mut shown: Vec<String> = names
        .iter()
        .take(MAX_SHOWN)
        .map(|n| shorten(n, 24))
        .collect();
    if names.len() > MAX_SHOWN {
        shown.push(format!("+{} more", names.len() - MAX_SHOWN));
    }
    shown.join(", ")
}

/// One-line player description for a server, honest about unknown counts.
pub fn server_players_text(server: &ServerSnapshot) -> String {
    match &server.players {
        None => "unknown (no player data reported)".to_string(),
        Some(PlayerInfo {
            online: None,
            names,
            ..
        }) => {
            if names.is_empty() {
                "count unknown (server ping did not report players)".to_string()
            } else {
                format!("count unknown (reported players: {})", format_names(names))
            }
        }
        Some(PlayerInfo {
            online: Some(n),
            max,
            names,
        }) => {
            let mut text = match max {
                Some(max) => format!("{n}/{max} players online"),
                None => format!("{n} {} online", players_word(*n)),
            };
            if !names.is_empty() {
                text.push_str(&format!(" (reported: {})", format_names(names)));
            }
            text
        }
    }
}

fn panel_detail(panel: &PanelState) -> String {
    match panel {
        PanelState::Online {
            version: Some(version),
        } if !version.trim().is_empty() => format!("Online ({})", shorten(version, 60)),
        PanelState::Online { .. } => "Online".to_string(),
        PanelState::Unreachable { reason } => {
            format!("Unreachable — {}", shorten(reason, 240))
        }
    }
}

/// Full text for the "Server status..." dialog.
pub fn status_dialog_text(
    snapshot: &HealthSnapshot,
    url_display: &str,
    has_token: bool,
    now_secs: u64,
) -> String {
    let mut out = String::new();
    out.push_str("Mallard Tray — Server status\n\n");
    out.push_str(&format!("Panel: {}\n", panel_detail(&snapshot.panel)));
    out.push_str(&format!("URL: {}\n", url_display));
    out.push_str(&format!(
        "API token: {}\n",
        if has_token {
            "configured (hidden)"
        } else {
            "not configured"
        }
    ));
    out.push_str(&format!(
        "Last checked: {}\n\n",
        format_age(now_secs.saturating_sub(snapshot.checked_at_secs))
    ));

    match &snapshot.game {
        GameState::Unknown(unknown) => {
            out.push_str(&format!("Game: Unknown — {}\n", unknown.summary()));
            out.push_str(&unknown.explanation());
            out.push('\n');
        }
        GameState::NoServers => {
            out.push_str("Game: No servers configured\n");
            out.push_str(
                "The panel API is reachable and accepted the token, but it reports no game servers.\n",
            );
        }
        GameState::Known(servers) => {
            let summary = summarize_known(servers);
            out.push_str(&format!(
                "Game: {} — {}\n",
                game_status_phrase(&summary),
                players_phrase(&summary)
            ));
            out.push_str(&format!(
                "Servers monitored: {} {} ({} running, {} stopped, {} crashed, {} unknown)\n",
                summary.total,
                servers_word(summary.total),
                summary.running,
                summary.stopped,
                summary.crashed,
                summary.unknown
            ));
            out.push('\n');
            for server in servers {
                out.push_str(&format_server_block(server));
            }
        }
    }
    out.trim_end().to_string()
}

fn format_server_block(server: &ServerSnapshot) -> String {
    let name = shorten(&server.name, 64);
    match &server.status {
        ServerStatus::Unknown { reason } => format!(
            "• {name} — Status unknown\n    Reason: {}\n",
            shorten(reason, 200)
        ),
        status => {
            let mut block = format!("• {name} — {}\n", status.label());
            block.push_str(&format!("    Players: {}\n", server_players_text(server)));
            let mut extras: Vec<String> = Vec::new();
            if let Some(version) = &server.version {
                extras.push(format!("version {}", shorten(version, 48)));
            }
            if let Some(world) = &server.world {
                extras.push(format!("world {}", shorten(world, 48)));
            }
            if let Some(sample) = &server.last_sample {
                extras.push(format!("last sample {}", shorten(sample, 40)));
            }
            if !extras.is_empty() {
                block.push_str(&format!("    {}\n", extras.join(" · ")));
            }
            block
        }
    }
}

/// Initial placeholder line before the first poll completes.
pub fn checking_panel_line() -> &'static str {
    "Panel: Checking…"
}

pub fn checking_game_line() -> &'static str {
    "Game: Checking…"
}

/// Text for the dialog shown when Exit needs confirmation or before the first
/// poll. Kept here so dialogs share formatting primitives.
pub fn unknown_game_for_dialog(unknown: &GameUnknown) -> String {
    format!("{} — {}", unknown.summary(), unknown.explanation())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::GameUnknown;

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

    fn running(
        id: &str,
        name: &str,
        online: Option<u32>,
        max: Option<u32>,
        names: &[&str],
    ) -> ServerSnapshot {
        server(
            id,
            name,
            ServerStatus::Running,
            Some(PlayerInfo {
                online,
                max,
                names: names.iter().map(|s| s.to_string()).collect(),
            }),
        )
    }

    fn snapshot(panel: PanelState, game: GameState) -> HealthSnapshot {
        HealthSnapshot {
            panel,
            game,
            checked_at_secs: 1_000,
        }
    }

    #[test]
    fn panel_and_game_are_reported_separately_when_token_missing() {
        let snap = snapshot(
            PanelState::Online {
                version: Some("4.11.1".to_string()),
            },
            GameState::Unknown(GameUnknown::TokenRequired),
        );
        assert_eq!(panel_menu_line(&snap), "Panel: Online (4.11.1)");
        assert_eq!(game_menu_line(&snap), "Game: Unknown — API token required");

        let status = status_dialog_text(&snap, "https://127.0.0.1:8443/", false, 1_030);
        assert!(status.contains("Panel: Online (4.11.1)"));
        assert!(status.contains("Game: Unknown — API token required"));
        assert!(status.contains("Last checked: 30s ago"));
        assert!(status.contains("API token: not configured"));
        assert!(!status.contains("0 players"));
        assert!(!status.contains("Stopped"));
    }

    #[test]
    fn summarises_mixed_known_servers() {
        let servers = vec![
            running(
                "a",
                "Survival",
                Some(3),
                Some(20),
                &["Alex", "Steve", "Kai"],
            ),
            server(
                "b",
                "Creative",
                ServerStatus::Stopped,
                Some(PlayerInfo {
                    online: Some(0),
                    max: None,
                    names: vec![],
                }),
            ),
            server(
                "c",
                "Lobby",
                ServerStatus::Unknown {
                    reason: "stats request failed".to_string(),
                },
                None,
            ),
        ];
        let summary = summarize_known(&servers);
        assert_eq!(summary.total, 3);
        assert_eq!(summary.running, 1);
        assert_eq!(summary.stopped, 1);
        assert_eq!(summary.unknown, 1);
        assert_eq!(summary.online_known, 3);
        assert_eq!(summary.players_known_servers, 2);
        assert_eq!(summary.players_unknown_servers, 1);
        assert_eq!(game_status_phrase(&summary), "1 of 3 running, 1 unknown");
        assert_eq!(
            players_phrase(&summary),
            "3 players confirmed online; player count unknown for 1 server"
        );
        let snap = snapshot(
            PanelState::Online { version: None },
            GameState::Known(servers),
        );
        assert_eq!(
            game_menu_line(&snap),
            "Game: 1 of 3 running, 1 unknown — player counts partly unknown"
        );
    }

    #[test]
    fn all_running_and_all_stopped_phrases() {
        let all_running = vec![
            running("a", "Survival", Some(2), Some(20), &["Alex", "Steve"]),
            running("b", "Creative", Some(0), Some(10), &[]),
        ];
        let s = summarize_known(&all_running);
        assert_eq!(game_status_phrase(&s), "All 2 running");
        assert_eq!(players_phrase(&s), "2 players online");
        assert_eq!(
            game_menu_line(&snapshot(
                PanelState::Online { version: None },
                GameState::Known(all_running)
            )),
            "Game: All 2 running — 2 online"
        );

        let stopped = vec![
            server(
                "a",
                "Survival",
                ServerStatus::Stopped,
                Some(PlayerInfo {
                    online: Some(0),
                    max: None,
                    names: vec![],
                }),
            ),
            server(
                "b",
                "Creative",
                ServerStatus::Crashed,
                Some(PlayerInfo {
                    online: Some(0),
                    max: None,
                    names: vec![],
                }),
            ),
        ];
        let s = summarize_known(&stopped);
        assert_eq!(game_status_phrase(&s), "1 crashed, 1 stopped");
        assert_eq!(
            game_menu_line(&snapshot(
                PanelState::Online { version: None },
                GameState::Known(stopped)
            )),
            "Game: 1 crashed, 1 stopped — 0 online"
        );
    }

    #[test]
    fn single_server_phrases() {
        let running_single = vec![running("a", "Survival", Some(1), Some(20), &["Alex"])];
        let s = summarize_known(&running_single);
        assert_eq!(game_status_phrase(&s), "Running");
        assert_eq!(players_phrase(&s), "1 player online");
        assert_eq!(
            game_menu_line(&snapshot(
                PanelState::Online { version: None },
                GameState::Known(running_single)
            )),
            "Game: Running — 1 online"
        );

        let unknown_count = vec![running("a", "Survival", None, None, &[])];
        let s = summarize_known(&unknown_count);
        assert_eq!(players_phrase(&s), "player counts unknown");
        assert_eq!(
            game_menu_line(&snapshot(
                PanelState::Online { version: None },
                GameState::Known(unknown_count)
            )),
            "Game: Running — players unknown"
        );
    }

    #[test]
    fn panel_unreachable_keeps_game_unknown() {
        let snap = snapshot(
            PanelState::Unreachable {
                reason: "connection failed: refused".to_string(),
            },
            GameState::Unknown(GameUnknown::PanelUnreachable {
                reason: "connection failed: refused".to_string(),
            }),
        );
        assert_eq!(panel_menu_line(&snap), "Panel: Unreachable");
        assert_eq!(game_menu_line(&snap), "Game: Unknown — panel unreachable");
        let status = status_dialog_text(&snap, "https://127.0.0.1:8443/", true, 1_000);
        assert!(status.contains("Panel: Unreachable — connection failed: refused"));
        assert!(status.contains("Game: Unknown — panel unreachable"));
        assert!(status.contains("are unknown because the panel is unreachable"));
        assert!(!status.contains("Stopped"));
    }

    #[test]
    fn status_dialog_lists_servers_players_and_extras() {
        let mut survival = running("a", "Survival", Some(2), Some(20), &["Alex", "Steve"]);
        survival.version = Some("Paper 1.21.4".to_string());
        survival.world = Some("world".to_string());
        survival.last_sample = Some("2026-12-15T14:03:22".to_string());
        let stopped = server(
            "b",
            "Creative",
            ServerStatus::Stopped,
            Some(PlayerInfo {
                online: Some(0),
                max: None,
                names: vec![],
            }),
        );
        let crashed = server(
            "c",
            "Test",
            ServerStatus::Crashed,
            Some(PlayerInfo {
                online: Some(0),
                max: None,
                names: vec![],
            }),
        );
        let snap = snapshot(
            PanelState::Online {
                version: Some("4.11.1".to_string()),
            },
            GameState::Known(vec![survival, stopped, crashed]),
        );
        let text = status_dialog_text(&snap, "https://127.0.0.1:8443/", true, 1_010);
        assert!(text.contains("API token: configured (hidden)"));
        assert!(!text.contains("secret"));
        assert!(text.contains("Game: 1 of 3 running, 1 crashed — 2 players online"));
        assert!(text.contains("• Survival — Running"));
        assert!(text.contains("Players: 2/20 players online (reported: Alex, Steve)"));
        assert!(
            text.contains("version Paper 1.21.4 · world world · last sample 2026-12-15T14:03:22")
        );
        assert!(text.contains("• Creative — Stopped"));
        assert!(text.contains("• Test — Crashed"));
    }

    #[test]
    fn unknown_player_count_text_is_honest() {
        let server = running("a", "Survival", None, None, &[]);
        let text = server_players_text(&server);
        assert!(text.contains("unknown"));
        assert!(!text.starts_with('0'));
    }

    #[test]
    fn no_servers_and_rejected_token_texts() {
        let no_servers = snapshot(PanelState::Online { version: None }, GameState::NoServers);
        assert_eq!(game_menu_line(&no_servers), "Game: No servers configured");
        let text = status_dialog_text(&no_servers, "http://127.0.0.1:8080/", true, 1_000);
        assert!(text.contains("reports no game servers"));

        let rejected = snapshot(
            PanelState::Online { version: None },
            GameState::Unknown(GameUnknown::TokenRejected { status: 403 }),
        );
        assert_eq!(
            game_menu_line(&rejected),
            "Game: Unknown — API token rejected (HTTP 403)"
        );
        let text = status_dialog_text(&rejected, "http://127.0.0.1:8080/", true, 1_000);
        assert!(text.contains("rejected the configured API token (HTTP 403)"));
    }

    #[test]
    fn tooltip_is_bounded_to_127_chars() {
        let long_version = "x".repeat(200);
        let snap = snapshot(
            PanelState::Online {
                version: Some(long_version),
            },
            GameState::Known(vec![running("a", &"n".repeat(80), Some(1), Some(20), &[])]),
        );
        let tip = tooltip_text(&snap);
        assert!(tip.chars().count() <= 127);
        assert!(tip.starts_with("Mallard Tray | Panel: Online"));
        assert!(tip.contains("| Game: Running"));
    }

    #[test]
    fn names_are_capped_with_tail() {
        let names: Vec<String> = (0..11).map(|i| format!("Player{i}")).collect();
        let text = format_names(&names);
        assert!(text.contains("+3 more"));
    }
}
