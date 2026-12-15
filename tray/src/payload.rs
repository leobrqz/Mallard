// SPDX-License-Identifier: GPL-3.0-only
//! Parsers for the Mallard/Crafty v2 JSON payloads used by the tray.
//!
//! Verified against the backend in this repository:
//! - `GET /api/v2/` -> `{status:"ok", data:{version, message}}` (no auth)
//! - `GET /api/v2/servers/` -> `{status:"ok", data:[server rows]}` (Bearer)
//! - `GET /api/v2/servers/{id}/stats/` -> `{status:"ok", data:{...latest stats}}`
//!
//! The parser is deliberately lenient about the `players` field because
//! Crafty's `server_stats.players` column has stored both JSON strings and
//! Python-style list representations across versions. Missing or failed data
//! becomes "unknown"; it is never converted into a fake zero.

use crate::model::{PlayerInfo, ServerSnapshot, ServerStatus};
use serde_json::Value;

const MAX_PLAYER_NAMES: usize = 100;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ServerRow {
    pub id: String,
    pub name: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct ParsedStats {
    pub running: bool,
    pub crashed: bool,
    pub int_ping_results: Option<bool>,
    pub online: Option<u32>,
    pub max: Option<u32>,
    pub player_names: Vec<String>,
    pub version: Option<String>,
    pub world: Option<String>,
    pub created: Option<String>,
}

fn parse_envelope(body: &str) -> Result<serde_json::Map<String, Value>, String> {
    let value: Value =
        serde_json::from_str(body).map_err(|_| "response was not valid JSON".to_string())?;
    let object = value
        .as_object()
        .ok_or_else(|| "response was not a JSON object".to_string())?;
    let status = object.get("status").and_then(Value::as_str);
    if status != Some("ok") {
        let code = object
            .get("error")
            .and_then(Value::as_str)
            .unwrap_or("unknown error");
        return Err(format!("API returned an error ({code})"));
    }
    Ok(object.clone())
}

/// Parse `GET /api/v2/`. Returns the optional panel version when healthy.
pub fn parse_panel_response(body: &str) -> Result<Option<String>, String> {
    let object = parse_envelope(body)?;
    let version = object
        .get("data")
        .and_then(Value::as_object)
        .and_then(|data| data.get("version"))
        .and_then(Value::as_str)
        .map(str::trim)
        .filter(|v| !v.is_empty())
        .map(str::to_string);
    Ok(version)
}

/// Parse `GET /api/v2/servers/`.
pub fn parse_servers_response(body: &str) -> Result<Vec<ServerRow>, String> {
    let object = parse_envelope(body)?;
    let data = object
        .get("data")
        .and_then(Value::as_array)
        .ok_or_else(|| "server list data was not an array".to_string())?;
    let mut rows = Vec::with_capacity(data.len());
    for item in data {
        let Some(item) = item.as_object() else {
            continue;
        };
        let Some(id) = item.get("server_id").and_then(value_as_id) else {
            continue;
        };
        let name = item
            .get("server_name")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|v| !v.is_empty())
            .map(str::to_string)
            .unwrap_or_else(|| "Unnamed server".to_string());
        rows.push(ServerRow { id, name });
    }
    if !data.is_empty() && rows.is_empty() {
        return Err("server list contained no valid server entries".to_string());
    }
    Ok(rows)
}

fn value_as_id(value: &Value) -> Option<String> {
    match value {
        Value::String(s) => {
            let trimmed = s.trim();
            if trimmed.is_empty() {
                None
            } else {
                Some(trimmed.to_string())
            }
        }
        Value::Number(n) => n.as_u64().map(|v| v.to_string()),
        _ => None,
    }
}

/// Parse `GET /api/v2/servers/{id}/stats/`.
///
/// `Ok(None)` means the endpoint returned no statistics object (for example
/// `{}` or `null`); the caller must report the server state as unknown.
pub fn parse_stats_response(body: &str) -> Result<Option<ParsedStats>, String> {
    let object = parse_envelope(body)?;
    let Some(data_value) = object.get("data") else {
        return Ok(None);
    };
    if data_value.is_null() {
        return Ok(None);
    }
    let data = data_value
        .as_object()
        .ok_or_else(|| "stats data was not an object".to_string())?;
    if data.is_empty() {
        return Ok(None);
    }
    let running = data
        .get("running")
        .and_then(Value::as_bool)
        .ok_or_else(|| "stats response did not include a boolean running flag".to_string())?;
    let crashed = data
        .get("crashed")
        .and_then(Value::as_bool)
        .unwrap_or(false);
    let int_ping_results = data.get("int_ping_results").and_then(Value::as_bool);

    let (names, nested_online, nested_max) = parse_players_value(data.get("players"));
    let online = value_as_count(data.get("online")).or(nested_online);
    let max = value_as_count(data.get("max")).or(nested_max);

    Ok(Some(ParsedStats {
        running,
        crashed,
        int_ping_results,
        online,
        max,
        player_names: names,
        version: clean_optional_text(data.get("version")),
        world: clean_optional_text(data.get("world_name")),
        created: data
            .get("created")
            .and_then(Value::as_str)
            .map(str::trim)
            .filter(|v| !v.is_empty())
            .map(str::to_string),
    }))
}

fn value_as_count(value: Option<&Value>) -> Option<u32> {
    let value = value?;
    if value.is_boolean() || value.is_null() {
        return None;
    }
    let n = value.as_u64()?;
    u32::try_from(n).ok()
}

fn clean_optional_text(value: Option<&Value>) -> Option<String> {
    let text = value?.as_str()?.trim();
    if text.is_empty()
        || matches!(
            text.to_ascii_lowercase().as_str(),
            "false" | "none" | "null" | "0"
        )
    {
        return None;
    }
    Some(text.to_string())
}

/// Extract player names and optional embedded online/max counts from the
/// many shapes Crafty's `players` field has taken.
fn parse_players_value(value: Option<&Value>) -> (Vec<String>, Option<u32>, Option<u32>) {
    let Some(value) = value else {
        return (Vec::new(), None, None);
    };
    match value {
        Value::Array(items) => (extract_names(items), None, None),
        Value::Object(map) => {
            let names = map
                .get("players")
                .and_then(Value::as_array)
                .map(|items| extract_names(items))
                .unwrap_or_default();
            let online = value_as_count(map.get("online"));
            let max = value_as_count(map.get("max"));
            (names, online, max)
        }
        Value::String(text) => parse_players_string(text),
        _ => (Vec::new(), None, None),
    }
}

fn parse_players_string(text: &str) -> (Vec<String>, Option<u32>, Option<u32>) {
    let trimmed = text.trim();
    if trimmed.is_empty()
        || matches!(
            trimmed.to_ascii_lowercase().as_str(),
            "false" | "true" | "none" | "null" | "0"
        )
    {
        return (Vec::new(), None, None);
    }
    if let Ok(parsed) = serde_json::from_str::<Value>(trimmed) {
        match parsed {
            // A JSON string containing another JSON string is not expected;
            // avoid infinite recursion.
            Value::String(inner) if inner != trimmed => {
                return parse_players_value(Some(&Value::String(inner)));
            }
            Value::String(_) => return (Vec::new(), None, None),
            other => return parse_players_value(Some(&other)),
        }
    }
    // Python-style list repr, e.g. "['Alex', 'Steve']".
    (parse_python_like_names(trimmed), None, None)
}

fn parse_python_like_names(text: &str) -> Vec<String> {
    let trimmed = text.trim();
    if !(trimmed.starts_with('[') && trimmed.ends_with(']')) {
        return Vec::new();
    }
    let chars: Vec<char> = trimmed.chars().collect();
    let mut names = Vec::new();
    let mut i = 0;
    while i < chars.len() && names.len() < MAX_PLAYER_NAMES {
        let ch = chars[i];
        if ch == '\'' || ch == '"' {
            let quote = ch;
            i += 1;
            let mut current = String::new();
            while i < chars.len() {
                let c = chars[i];
                if c == '\\' && i + 1 < chars.len() {
                    current.push(chars[i + 1]);
                    i += 2;
                    continue;
                }
                if c == quote {
                    i += 1;
                    break;
                }
                current.push(c);
                i += 1;
            }
            let name = current.trim();
            if !name.is_empty() {
                names.push(name.to_string());
            }
        } else {
            i += 1;
        }
    }
    names
}

fn extract_names(items: &[Value]) -> Vec<String> {
    let mut names = Vec::new();
    for item in items {
        if names.len() >= MAX_PLAYER_NAMES {
            break;
        }
        match item {
            Value::String(s) => {
                let trimmed = s.trim();
                if !trimmed.is_empty() {
                    names.push(trimmed.to_string());
                }
            }
            Value::Object(map) => {
                if let Some(name) = map.get("name").and_then(Value::as_str) {
                    let trimmed = name.trim();
                    if !trimmed.is_empty() {
                        names.push(trimmed.to_string());
                    }
                }
            }
            _ => {}
        }
    }
    names
}

/// Combine a server list row with the result of its stats request into the
/// snapshot shown by the tray. Errors and absent stats stay `Unknown`.
pub fn build_server_snapshot(
    row: &ServerRow,
    stats_result: Result<Option<ParsedStats>, String>,
) -> ServerSnapshot {
    let base = |status: ServerStatus, players: Option<PlayerInfo>| ServerSnapshot {
        id: row.id.clone(),
        name: row.name.clone(),
        status,
        players,
        version: None,
        world: None,
        last_sample: None,
    };
    match stats_result {
        Err(reason) => base(ServerStatus::Unknown { reason }, None),
        Ok(None) => base(
            ServerStatus::Unknown {
                reason: "no statistics reported yet".to_string(),
            },
            None,
        ),
        Ok(Some(stats)) => {
            let mut snapshot = if stats.running {
                // Crafty records `int_ping_results=false` when the game port
                // did not answer. In that case counts in the row are placeholders
                // and must not be shown as real player counts.
                let ping_failed = stats.int_ping_results == Some(false);
                let players = PlayerInfo {
                    online: if ping_failed { None } else { stats.online },
                    max: if ping_failed { None } else { stats.max },
                    names: if ping_failed {
                        Vec::new()
                    } else if stats.online.is_some() {
                        stats.player_names.clone()
                    } else {
                        Vec::new()
                    },
                };
                base(ServerStatus::Running, Some(players))
            } else {
                let status = if stats.crashed {
                    ServerStatus::Crashed
                } else {
                    ServerStatus::Stopped
                };
                base(
                    status,
                    Some(PlayerInfo {
                        online: Some(0),
                        max: None,
                        names: Vec::new(),
                    }),
                )
            };
            snapshot.version = stats.version;
            snapshot.world = stats.world;
            snapshot.last_sample = stats.created;
            snapshot
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row() -> ServerRow {
        ServerRow {
            id: "srv-1".to_string(),
            name: "Survival".to_string(),
        }
    }

    #[test]
    fn panel_root_ok_with_and_without_version() {
        assert_eq!(
            parse_panel_response(r#"{"status":"ok","data":{"version":"4.11.1","message":"docs"}}"#)
                .unwrap(),
            Some("4.11.1".to_string())
        );
        assert_eq!(
            parse_panel_response(r#"{"status":"ok","data":{}}"#).unwrap(),
            None
        );
        assert!(parse_panel_response(r#"{"status":"error","error":"ACCESS_DENIED"}"#).is_err());
        assert!(parse_panel_response("not json").is_err());
        assert!(parse_panel_response("[]").is_err());
    }

    #[test]
    fn server_list_parsing() {
        let rows = parse_servers_response(
            r#"{"status":"ok","data":[
                {"server_id":"11111111-2222-3333-4444-555555555555","server_name":"Survival"},
                {"server_id":"abc","server_name":"  "},
                {"server_name":"missing id"},
                {"server_id": 42, "server_name": "Numeric"}
            ]}"#,
        )
        .unwrap();
        assert_eq!(rows.len(), 3);
        assert_eq!(rows[0].name, "Survival");
        assert_eq!(rows[1].name, "Unnamed server");
        assert_eq!(rows[2].id, "42");
        assert_eq!(
            parse_servers_response(r#"{"status":"ok","data":[]}"#)
                .unwrap()
                .len(),
            0
        );
        assert!(parse_servers_response(r#"{"status":"ok","data":{}}"#).is_err());
        assert!(parse_servers_response(r#"{"status":"ok","data":[{"server_name":"x"}]}"#).is_err());
    }

    #[test]
    fn stats_running_with_json_object_players_string() {
        // Shape produced by ping.Players.report() stored as a JSON string.
        let body = r#"{
            "status":"ok",
            "data":{
                "running":true,
                "crashed":false,
                "int_ping_results":true,
                "online":2,
                "max":20,
                "players":"{\"online\":2,\"max\":20,\"players\":[\"Alex\",\"Steve\"]}",
                "version":"Paper 1.21.4",
                "world_name":"world",
                "created":"2026-12-15T14:03:22.123456"
            }
        }"#;
        let stats = parse_stats_response(body).unwrap().unwrap();
        assert!(stats.running);
        assert_eq!(stats.online, Some(2));
        assert_eq!(stats.max, Some(20));
        assert_eq!(stats.player_names, vec!["Alex", "Steve"]);
        assert_eq!(stats.version.as_deref(), Some("Paper 1.21.4"));
        assert_eq!(stats.world.as_deref(), Some("world"));
        assert_eq!(stats.created.as_deref(), Some("2026-12-15T14:03:22.123456"));

        let snap = build_server_snapshot(&row(), Ok(Some(stats)));
        assert_eq!(snap.status, ServerStatus::Running);
        let players = snap.players.unwrap();
        assert_eq!(players.online, Some(2));
        assert_eq!(players.max, Some(20));
        assert_eq!(players.names, vec!["Alex", "Steve"]);
    }

    #[test]
    fn stats_players_python_like_list_string() {
        // Peewee CharField may store Python's list repr from older code paths.
        let body = r#"{"status":"ok","data":{
            "running": true, "int_ping_results": true, "online": 2, "max": 10,
            "players": "['Alex', 'Steve']"
        }}"#;
        let stats = parse_stats_response(body).unwrap().unwrap();
        assert_eq!(stats.player_names, vec!["Alex", "Steve"]);
        assert_eq!(stats.online, Some(2));
    }

    #[test]
    fn stats_players_array_and_object_shapes() {
        let array_body = r#"{"status":"ok","data":{
            "running": true, "int_ping_results": true, "online": 1, "max": 5,
            "players": [{"name":"Alex","id":"x"}]
        }}"#;
        let stats = parse_stats_response(array_body).unwrap().unwrap();
        assert_eq!(stats.player_names, vec!["Alex"]);

        let object_body = r#"{"status":"ok","data":{
            "running": true, "int_ping_results": true, "online": 1, "max": 5,
            "players": {"online":1,"max":5,"players":["Alex"]}
        }}"#;
        let stats = parse_stats_response(object_body).unwrap().unwrap();
        assert_eq!(stats.player_names, vec!["Alex"]);

        let false_body = r#"{"status":"ok","data":{
            "running": false, "crashed": false, "int_ping_results": false,
            "online": false, "max": false, "players": false
        }}"#;
        let stats = parse_stats_response(false_body).unwrap().unwrap();
        assert_eq!(stats.online, None);
        assert_eq!(stats.max, None);
        assert!(stats.player_names.is_empty());
        let snap = build_server_snapshot(&row(), Ok(Some(stats)));
        assert_eq!(snap.status, ServerStatus::Stopped);
        assert_eq!(snap.players.unwrap().online, Some(0));
    }

    #[test]
    fn stats_running_with_failed_ping_has_unknown_players_not_zero() {
        let body = r#"{"status":"ok","data":{
            "running": true, "crashed": false, "int_ping_results": false,
            "online": false, "max": false, "players": false
        }}"#;
        let stats = parse_stats_response(body).unwrap().unwrap();
        let snap = build_server_snapshot(&row(), Ok(Some(stats)));
        assert_eq!(snap.status, ServerStatus::Running);
        let players = snap.players.unwrap();
        assert_eq!(players.online, None);
        assert_eq!(players.max, None);
        assert!(players.names.is_empty());
    }

    #[test]
    fn stats_running_zero_players_is_known_zero() {
        let body = r#"{"status":"ok","data":{
            "running": true, "int_ping_results": true,
            "online": 0, "max": 20, "players": "{\"online\":0,\"max\":20,\"players\":[]}"
        }}"#;
        let stats = parse_stats_response(body).unwrap().unwrap();
        let snap = build_server_snapshot(&row(), Ok(Some(stats)));
        let players = snap.players.unwrap();
        assert_eq!(players.online, Some(0));
        assert_eq!(players.max, Some(20));
    }

    #[test]
    fn stats_crashed_and_stopped() {
        let crashed = parse_stats_response(
            r#"{"status":"ok","data":{"running":false,"crashed":true,"online":false,"max":false,"players":false}}"#,
        )
        .unwrap()
        .unwrap();
        let snap = build_server_snapshot(&row(), Ok(Some(crashed)));
        assert_eq!(snap.status, ServerStatus::Crashed);
        assert_eq!(snap.players.unwrap().online, Some(0));

        let stopped =
            parse_stats_response(r#"{"status":"ok","data":{"running":false,"crashed":false}}"#)
                .unwrap()
                .unwrap();
        let snap = build_server_snapshot(&row(), Ok(Some(stopped)));
        assert_eq!(snap.status, ServerStatus::Stopped);
    }

    #[test]
    fn stats_missing_or_malformed_is_unknown() {
        assert_eq!(
            parse_stats_response(r#"{"status":"ok","data":{}}"#).unwrap(),
            None
        );
        assert_eq!(
            parse_stats_response(r#"{"status":"ok","data":null}"#).unwrap(),
            None
        );
        assert!(parse_stats_response(r#"{"status":"ok","data":{"online":2}}"#).is_err());
        assert!(parse_stats_response(r#"{"status":"error","error":"NOT_AUTHORIZED"}"#).is_err());

        let no_stats = build_server_snapshot(&row(), Ok(None));
        assert_eq!(
            no_stats.status,
            ServerStatus::Unknown {
                reason: "no statistics reported yet".to_string()
            }
        );
        assert!(no_stats.players.is_none());

        let failed = build_server_snapshot(&row(), Err("HTTP 500".to_string()));
        assert_eq!(
            failed.status,
            ServerStatus::Unknown {
                reason: "HTTP 500".to_string()
            }
        );
        assert!(failed.players.is_none());
    }

    #[test]
    fn stats_missing_online_is_unknown_not_zero() {
        let body = r#"{"status":"ok","data":{"running":true,"int_ping_results":true}}"#;
        let stats = parse_stats_response(body).unwrap().unwrap();
        let snap = build_server_snapshot(&row(), Ok(Some(stats)));
        let players = snap.players.unwrap();
        assert_eq!(players.online, None);
        assert_eq!(players.max, None);
    }
}
