// SPDX-License-Identifier: GPL-3.0-only
//! Core health data model shared by the API client, UI and tests.

/// Result of probing `GET /api/v2/` (panel health).
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PanelState {
    Online { version: Option<String> },
    Unreachable { reason: String },
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ServerStatus {
    Running,
    Stopped,
    Crashed,
    Unknown { reason: String },
}

impl ServerStatus {
    pub fn label(&self) -> &'static str {
        match self {
            ServerStatus::Running => "Running",
            ServerStatus::Stopped => "Stopped",
            ServerStatus::Crashed => "Crashed",
            ServerStatus::Unknown { .. } => "Unknown",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct PlayerInfo {
    /// `None` means the backend did not report a trustworthy count. Never
    /// coerce a missing/failed ping to zero.
    pub online: Option<u32>,
    pub max: Option<u32>,
    /// Player names reported by the server ping, when available.
    pub names: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ServerSnapshot {
    pub id: String,
    pub name: String,
    pub status: ServerStatus,
    /// `None` when player information is unavailable for this server.
    pub players: Option<PlayerInfo>,
    pub version: Option<String>,
    pub world: Option<String>,
    /// Raw timestamp string supplied by the backend, shown verbatim.
    pub last_sample: Option<String>,
}

impl ServerSnapshot {
    pub fn is_active(&self) -> bool {
        matches!(self.status, ServerStatus::Running)
    }

    pub fn status_label(&self) -> &'static str {
        self.status.label()
    }
}

/// Why game server health cannot be reported.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GameUnknown {
    TokenRequired,
    TokenRejected { status: u16 },
    RequestFailed { detail: String },
    PanelUnreachable { reason: String },
}

impl GameUnknown {
    /// Short label for menu lines and alert summaries.
    pub fn summary(&self) -> String {
        match self {
            GameUnknown::TokenRequired => "API token required".to_string(),
            GameUnknown::TokenRejected { status } => {
                format!("API token rejected (HTTP {status})")
            }
            GameUnknown::RequestFailed { .. } => "server list unavailable".to_string(),
            GameUnknown::PanelUnreachable { .. } => "panel unreachable".to_string(),
        }
    }

    /// Honest explanation for dialogs. Never claims servers are stopped.
    pub fn explanation(&self) -> String {
        match self {
            GameUnknown::TokenRequired => "Game server health and player counts are unknown because no API token is configured. Add \"api_token\" to %APPDATA%\\Mallard\\tray.json or set MALLARD_API_TOKEN, then choose Refresh now.".to_string(),
            GameUnknown::TokenRejected { status } => format!(
                "Game server health and player counts are unknown because the panel rejected the configured API token (HTTP {status}). Check api_token in %APPDATA%\\Mallard\\tray.json or MALLARD_API_TOKEN, then choose Refresh now."
            ),
            GameUnknown::RequestFailed { detail } => format!(
                "Game server health and player counts are unknown because the server list request failed: {detail}."
            ),
            GameUnknown::PanelUnreachable { reason } => format!(
                "Game server health and player counts are unknown because the panel is unreachable: {reason}."
            ),
        }
    }
}

/// Game health, kept strictly separate from panel health.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum GameState {
    Unknown(GameUnknown),
    NoServers,
    Known(Vec<ServerSnapshot>),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct HealthSnapshot {
    pub panel: PanelState,
    pub game: GameState,
    /// Unix seconds when the snapshot was collected.
    pub checked_at_secs: u64,
}

impl HealthSnapshot {
    pub fn panel_online(&self) -> bool {
        matches!(self.panel, PanelState::Online { .. })
    }

    pub fn panel_version(&self) -> Option<&str> {
        match &self.panel {
            PanelState::Online { version } => version.as_deref(),
            PanelState::Unreachable { .. } => None,
        }
    }

    pub fn servers(&self) -> Option<&[ServerSnapshot]> {
        match &self.game {
            GameState::Known(servers) => Some(servers),
            _ => None,
        }
    }
}
