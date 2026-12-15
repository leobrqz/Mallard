// SPDX-License-Identifier: GPL-3.0-only
//! Blocking HTTP client for the Mallard/Crafty v2 API.
//!
//! Polling sequence:
//! 1. `GET {base}/api/v2/` — panel reachability and version (no token sent).
//! 2. If the panel answered and an API token is configured:
//!    `GET {base}/api/v2/servers/` with `Authorization: Bearer <token>`.
//! 3. For each returned server:
//!    `GET {base}/api/v2/servers/{id}/stats/` with the same header.
//!
//! Every failure path produces an explicit `Unknown` state with a reason.
//! TLS verification is on unless `allow_invalid_certs` was explicitly enabled
//! in the local config; redirects and environment proxies are disabled so the
//! bearer token is only ever sent to the configured origin.

use crate::config::{join_endpoint, Config};
use crate::model::{GameState, GameUnknown, HealthSnapshot, PanelState};
use crate::payload::{self, build_server_snapshot, ServerRow};
use crate::util::{now_unix_secs, percent_encode_segment};
use reqwest::blocking::Client;
use reqwest::header::{HeaderValue, AUTHORIZATION};
use reqwest::redirect::Policy;
use reqwest::StatusCode;
use std::time::Duration;
use url::Url;

const CONNECT_TIMEOUT: Duration = Duration::from_secs(3);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(6);
const USER_AGENT: &str = concat!("MallardTray/", env!("CARGO_PKG_VERSION"));

pub struct BackendClient {
    http: Client,
    base: Url,
    token: Option<String>,
}

enum ServersError {
    TokenRejected { status: u16 },
    RequestFailed { detail: String },
}

impl BackendClient {
    pub fn new(config: &Config) -> Result<Self, String> {
        let http = Client::builder()
            .connect_timeout(CONNECT_TIMEOUT)
            .timeout(REQUEST_TIMEOUT)
            .redirect(Policy::none())
            .no_proxy()
            .user_agent(USER_AGENT)
            .danger_accept_invalid_certs(config.allow_invalid_certs)
            .build()
            .map_err(|err| format!("could not create HTTP client: {err}"))?;
        Ok(BackendClient {
            http,
            base: config.url.clone(),
            token: config.api_token.clone(),
        })
    }

    pub fn base_url(&self) -> &Url {
        &self.base
    }

    fn endpoint(&self, path: &str) -> Url {
        join_endpoint(&self.base, path)
    }

    /// Perform one complete health poll. This function never panics on network
    /// or payload errors and never fabricates server state.
    pub fn fetch_snapshot(&self) -> HealthSnapshot {
        let checked_at_secs = now_unix_secs();
        let panel = self.check_panel();
        if let PanelState::Unreachable { reason } = &panel {
            let game = GameState::Unknown(GameUnknown::PanelUnreachable {
                reason: reason.clone(),
            });
            return HealthSnapshot {
                panel,
                game,
                checked_at_secs,
            };
        }
        let Some(token) = self.token.as_deref().filter(|t| !t.is_empty()) else {
            return HealthSnapshot {
                panel,
                game: GameState::Unknown(GameUnknown::TokenRequired),
                checked_at_secs,
            };
        };
        let rows = match self.fetch_servers(token) {
            Ok(rows) => rows,
            Err(ServersError::TokenRejected { status }) => {
                return HealthSnapshot {
                    panel,
                    game: GameState::Unknown(GameUnknown::TokenRejected { status }),
                    checked_at_secs,
                }
            }
            Err(ServersError::RequestFailed { detail }) => {
                return HealthSnapshot {
                    panel,
                    game: GameState::Unknown(GameUnknown::RequestFailed { detail }),
                    checked_at_secs,
                }
            }
        };
        if rows.is_empty() {
            return HealthSnapshot {
                panel,
                game: GameState::NoServers,
                checked_at_secs,
            };
        }
        let servers = rows
            .iter()
            .map(|row| {
                let stats = self.fetch_stats(token, &row.id);
                build_server_snapshot(row, stats)
            })
            .collect();
        HealthSnapshot {
            panel,
            game: GameState::Known(servers),
            checked_at_secs,
        }
    }

    /// `GET /api/v2/` — unauthenticated panel health check.
    pub fn check_panel(&self) -> PanelState {
        let url = self.endpoint("api/v2/");
        match self.http.get(url).send() {
            Ok(response) => {
                let status = response.status();
                if !status.is_success() {
                    return PanelState::Unreachable {
                        reason: http_status_text(status),
                    };
                }
                match response.text() {
                    Ok(body) => match payload::parse_panel_response(&body) {
                        Ok(version) => PanelState::Online { version },
                        Err(err) => PanelState::Unreachable {
                            reason: format!(
                                "unexpected response from /api/v2/ (HTTP {}): {err}",
                                status.as_u16()
                            ),
                        },
                    },
                    Err(err) => PanelState::Unreachable {
                        reason: format!(
                            "could not read panel response: {}",
                            network_error_text(&err)
                        ),
                    },
                }
            }
            Err(err) => PanelState::Unreachable {
                reason: network_error_text(&err),
            },
        }
    }

    fn fetch_servers(&self, token: &str) -> Result<Vec<ServerRow>, ServersError> {
        let url = self.endpoint("api/v2/servers/");
        let auth = bearer_header(token).map_err(|detail| ServersError::RequestFailed { detail })?;
        let response = self
            .http
            .get(url)
            .header(AUTHORIZATION, auth)
            .send()
            .map_err(|err| ServersError::RequestFailed {
                detail: format!("server list request failed: {}", network_error_text(&err)),
            })?;
        let status = response.status();
        if status == StatusCode::UNAUTHORIZED || status == StatusCode::FORBIDDEN {
            return Err(ServersError::TokenRejected {
                status: status.as_u16(),
            });
        }
        if !status.is_success() {
            return Err(ServersError::RequestFailed {
                detail: http_status_text(status),
            });
        }
        let body = response.text().map_err(|err| ServersError::RequestFailed {
            detail: format!("could not read server list: {}", network_error_text(&err)),
        })?;
        payload::parse_servers_response(&body).map_err(|err| ServersError::RequestFailed {
            detail: format!("invalid server list response: {err}"),
        })
    }

    fn fetch_stats(
        &self,
        token: &str,
        server_id: &str,
    ) -> Result<Option<payload::ParsedStats>, String> {
        let path = format!(
            "api/v2/servers/{}/stats/",
            percent_encode_segment(server_id)
        );
        let url = self.endpoint(&path);
        let auth = bearer_header(token).map_err(|detail| format!("request not sent: {detail}"))?;
        let response = self
            .http
            .get(url)
            .header(AUTHORIZATION, auth)
            .send()
            .map_err(|err| format!("stats request failed: {}", network_error_text(&err)))?;
        let status = response.status();
        if status == StatusCode::UNAUTHORIZED || status == StatusCode::FORBIDDEN {
            return Err(format!(
                "not authorized to read this server's stats (HTTP {})",
                status.as_u16()
            ));
        }
        if !status.is_success() {
            return Err(format!("stats request failed (HTTP {})", status.as_u16()));
        }
        let body = response.text().map_err(|err| {
            format!(
                "could not read stats response: {}",
                network_error_text(&err)
            )
        })?;
        payload::parse_stats_response(&body).map_err(|err| format!("invalid stats response: {err}"))
    }
}

fn bearer_header(token: &str) -> Result<HeaderValue, String> {
    HeaderValue::from_str(&format!("Bearer {token}")).map_err(|_| {
        "API token contains characters that cannot be sent in an HTTP header".to_string()
    })
}

fn http_status_text(status: StatusCode) -> String {
    match status.canonical_reason() {
        Some(reason) => format!("HTTP {} ({reason})", status.as_u16()),
        None => format!("HTTP {}", status.as_u16()),
    }
}

fn network_error_text(err: &reqwest::Error) -> String {
    if err.is_timeout() {
        return "request timed out".to_string();
    }
    if err.is_redirect() {
        return "unexpected redirect (redirects are disabled)".to_string();
    }
    // reqwest's top-level Display omits the useful root cause, so walk the
    // source chain and keep the deepest cause (for example the TLS certificate
    // error or the OS connection-refused message). Headers, including the
    // bearer token, are never part of reqwest error values.
    let mut deepest = String::new();
    let mut current = std::error::Error::source(err);
    while let Some(source) = current {
        let text = source.to_string();
        if !text.is_empty() {
            deepest = text;
        }
        current = source.source();
    }
    let prefix = if err.is_connect() {
        "connection failed"
    } else if err.is_request() {
        "request failed"
    } else {
        "network error"
    };
    if deepest.is_empty() {
        prefix.to_string()
    } else {
        crate::util::shorten(&format!("{prefix}: {deepest}"), 240)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::config::Config;
    use crate::model::{GameUnknown, PanelState, ServerStatus};
    use std::io::{Read, Write};
    use std::net::{SocketAddr, TcpListener, TcpStream};
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::{Arc, Mutex};
    use std::thread::{self, JoinHandle};

    #[derive(Debug, Clone)]
    struct RecordedRequest {
        method: String,
        path: String,
        headers: Vec<(String, String)>,
    }

    impl RecordedRequest {
        fn header(&self, name: &str) -> Option<&str> {
            self.headers
                .iter()
                .find(|(k, _)| k == name)
                .map(|(_, v)| v.as_str())
        }
    }

    struct MockServer {
        addr: SocketAddr,
        requests: Arc<Mutex<Vec<RecordedRequest>>>,
        stop: Arc<AtomicBool>,
        handle: Option<JoinHandle<()>>,
    }

    impl MockServer {
        fn start<F>(handler: F) -> MockServer
        where
            F: Fn(&RecordedRequest) -> (u16, String) + Send + 'static,
        {
            let listener = TcpListener::bind("127.0.0.1:0").expect("bind mock server");
            listener
                .set_nonblocking(true)
                .expect("nonblocking listener");
            let addr = listener.local_addr().expect("local addr");
            let requests = Arc::new(Mutex::new(Vec::new()));
            let stop = Arc::new(AtomicBool::new(false));
            let requests_thread = requests.clone();
            let stop_thread = stop.clone();
            let handle = thread::spawn(move || {
                while !stop_thread.load(Ordering::Relaxed) {
                    match listener.accept() {
                        Ok((mut stream, _)) => {
                            let _ = stream.set_nonblocking(false);
                            let _ = stream.set_read_timeout(Some(Duration::from_secs(3)));
                            let _ = stream.set_write_timeout(Some(Duration::from_secs(3)));
                            if let Some(request) = read_request(&stream) {
                                requests_thread.lock().unwrap().push(request.clone());
                                let (status, body) = handler(&request);
                                write_response(&mut stream, status, &body);
                            }
                        }
                        Err(err) if err.kind() == std::io::ErrorKind::WouldBlock => {
                            thread::sleep(Duration::from_millis(2));
                        }
                        Err(_) => break,
                    }
                }
            });
            MockServer {
                addr,
                requests,
                stop,
                handle: Some(handle),
            }
        }

        fn url(&self) -> String {
            format!("http://{}", self.addr)
        }

        fn requests(&self) -> Vec<RecordedRequest> {
            self.requests.lock().unwrap().clone()
        }
    }

    impl Drop for MockServer {
        fn drop(&mut self) {
            self.stop.store(true, Ordering::Relaxed);
            if let Some(handle) = self.handle.take() {
                let _ = handle.join();
            }
        }
    }

    fn read_request(mut stream: &TcpStream) -> Option<RecordedRequest> {
        let mut buf = Vec::new();
        let mut chunk = [0u8; 512];
        loop {
            match stream.read(&mut chunk) {
                Ok(0) => break,
                Ok(n) => {
                    buf.extend_from_slice(&chunk[..n]);
                    if buf.windows(4).any(|w| w == b"\r\n\r\n") {
                        break;
                    }
                    if buf.len() > 64 * 1024 {
                        return None;
                    }
                }
                Err(_) => return None,
            }
        }
        let text = String::from_utf8_lossy(&buf);
        let mut lines = text.split("\r\n");
        let mut first = lines.next()?.split_whitespace();
        let method = first.next()?.to_string();
        let path = first.next()?.to_string();
        let mut headers = Vec::new();
        for line in lines {
            if line.is_empty() {
                break;
            }
            if let Some((name, value)) = line.split_once(':') {
                headers.push((name.trim().to_ascii_lowercase(), value.trim().to_string()));
            }
        }
        Some(RecordedRequest {
            method,
            path,
            headers,
        })
    }

    fn write_response(stream: &mut TcpStream, status: u16, body: &str) {
        let reason = match status {
            200 => "OK",
            401 => "Unauthorized",
            403 => "Forbidden",
            404 => "Not Found",
            500 => "Internal Server Error",
            503 => "Service Unavailable",
            _ => "Status",
        };
        let response = format!(
            "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            body.len()
        );
        let _ = stream.write_all(response.as_bytes());
        let _ = stream.flush();
    }

    fn config_for(server: &MockServer, token: Option<&str>) -> Config {
        Config {
            url: crate::config::parse_base_url(&server.url()).unwrap(),
            api_token: token.map(str::to_string),
            ..Config::default()
        }
    }

    const PANEL_OK: &str = r#"{"status":"ok","data":{"version":"4.11.1","message":"docs"}}"#;

    #[test]
    fn fetches_panel_then_servers_and_stats_with_bearer_token() {
        let server = MockServer::start(|request| {
            match request.path.as_str() {
            "/api/v2/" => (200, PANEL_OK.to_string()),
            "/api/v2/servers/" => (
                200,
                r#"{"status":"ok","data":[
                    {"server_id":"srv-1","server_name":"Survival"},
                    {"server_id":"srv-2","server_name":"Creative"}
                ]}"#
                .to_string(),
            ),
            "/api/v2/servers/srv-1/stats/" => (
                200,
                r#"{"status":"ok","data":{
                    "running":true,"crashed":false,"int_ping_results":true,
                    "online":2,"max":20,
                    "players":"{\"online\":2,\"max\":20,\"players\":[\"Alex\",\"Steve\"]}",
                    "version":"Paper 1.21.4","world_name":"world",
                    "created":"2026-12-15T14:03:22"
                }}"#
                .to_string(),
            ),
            "/api/v2/servers/srv-2/stats/" => (
                200,
                r#"{"status":"ok","data":{"running":false,"crashed":false,"online":false,"max":false,"players":false}}"#
                    .to_string(),
            ),
            _ => (404, r#"{"status":"error","error":"NOT_FOUND"}"#.to_string()),
        }
        });
        let client = BackendClient::new(&config_for(&server, Some("test-token-123"))).unwrap();
        let snapshot = client.fetch_snapshot();

        assert_eq!(
            snapshot.panel,
            PanelState::Online {
                version: Some("4.11.1".to_string())
            }
        );
        let servers = snapshot.servers().expect("known servers");
        assert_eq!(servers.len(), 2);
        assert_eq!(servers[0].name, "Survival");
        assert_eq!(servers[0].status, ServerStatus::Running);
        let players = servers[0].players.as_ref().unwrap();
        assert_eq!(players.online, Some(2));
        assert_eq!(players.max, Some(20));
        assert_eq!(players.names, vec!["Alex", "Steve"]);
        assert_eq!(servers[0].version.as_deref(), Some("Paper 1.21.4"));
        assert_eq!(servers[1].name, "Creative");
        assert_eq!(servers[1].status, ServerStatus::Stopped);
        assert_eq!(servers[1].players.as_ref().unwrap().online, Some(0));

        let requests = server.requests();
        assert_eq!(requests.len(), 4);
        let panel_request = requests.iter().find(|r| r.path == "/api/v2/").unwrap();
        assert_eq!(panel_request.method, "GET");
        assert_eq!(panel_request.header("authorization"), None);
        assert!(panel_request
            .header("user-agent")
            .unwrap_or("")
            .starts_with("MallardTray/"));

        let authed: Vec<&RecordedRequest> =
            requests.iter().filter(|r| r.path != "/api/v2/").collect();
        assert_eq!(authed.len(), 3);
        for request in authed {
            assert_eq!(request.method, "GET");
            assert_eq!(
                request.header("authorization"),
                Some("Bearer test-token-123")
            );
        }
        assert!(requests
            .iter()
            .any(|r| r.path == "/api/v2/servers/srv-1/stats/"));
        assert!(requests
            .iter()
            .any(|r| r.path == "/api/v2/servers/srv-2/stats/"));
    }

    #[test]
    fn no_token_reports_panel_online_and_game_unknown_without_game_requests() {
        let server = MockServer::start(|request| match request.path.as_str() {
            "/api/v2/" => (200, PANEL_OK.to_string()),
            _ => (
                500,
                r#"{"status":"error","error":"UNEXPECTED"}"#.to_string(),
            ),
        });
        let client = BackendClient::new(&config_for(&server, None)).unwrap();
        let snapshot = client.fetch_snapshot();
        assert_eq!(
            snapshot.panel,
            PanelState::Online {
                version: Some("4.11.1".to_string())
            }
        );
        assert_eq!(
            snapshot.game,
            GameState::Unknown(GameUnknown::TokenRequired)
        );
        let requests = server.requests();
        assert_eq!(requests.len(), 1);
        assert_eq!(requests[0].path, "/api/v2/");
        assert_eq!(requests[0].header("authorization"), None);
    }

    #[test]
    fn rejected_token_reports_unknown_game() {
        let server = MockServer::start(|request| match request.path.as_str() {
            "/api/v2/" => (200, PANEL_OK.to_string()),
            "/api/v2/servers/" => (
                403,
                r#"{"status":"error","error":"ACCESS_DENIED","error_data":"denied"}"#.to_string(),
            ),
            _ => (404, "{}".to_string()),
        });
        let client = BackendClient::new(&config_for(&server, Some("bad-token"))).unwrap();
        let snapshot = client.fetch_snapshot();
        assert!(snapshot.panel_online());
        assert_eq!(
            snapshot.game,
            GameState::Unknown(GameUnknown::TokenRejected { status: 403 })
        );
        assert_eq!(server.requests().len(), 2);
    }

    #[test]
    fn server_list_http_error_is_request_failed() {
        let server = MockServer::start(|request| match request.path.as_str() {
            "/api/v2/" => (200, PANEL_OK.to_string()),
            "/api/v2/servers/" => (503, r#"{"status":"error","error":"DOWN"}"#.to_string()),
            _ => (404, "{}".to_string()),
        });
        let client = BackendClient::new(&config_for(&server, Some("token"))).unwrap();
        let snapshot = client.fetch_snapshot();
        match &snapshot.game {
            GameState::Unknown(GameUnknown::RequestFailed { detail }) => {
                assert!(detail.contains("HTTP 503"), "detail was: {detail}");
            }
            other => panic!("unexpected game state: {other:?}"),
        }
    }

    #[test]
    fn empty_server_list_reports_no_servers() {
        let server = MockServer::start(|request| match request.path.as_str() {
            "/api/v2/" => (200, PANEL_OK.to_string()),
            "/api/v2/servers/" => (200, r#"{"status":"ok","data":[]}"#.to_string()),
            _ => (404, "{}".to_string()),
        });
        let client = BackendClient::new(&config_for(&server, Some("token"))).unwrap();
        let snapshot = client.fetch_snapshot();
        assert_eq!(snapshot.game, GameState::NoServers);
        assert_eq!(server.requests().len(), 2);
    }

    #[test]
    fn stats_failure_marks_only_that_server_unknown() {
        let server = MockServer::start(|request| match request.path.as_str() {
            "/api/v2/" => (200, PANEL_OK.to_string()),
            "/api/v2/servers/" => (
                200,
                r#"{"status":"ok","data":[
                    {"server_id":"srv-1","server_name":"Broken"},
                    {"server_id":"srv-2","server_name":"Survival"}
                ]}"#
                .to_string(),
            ),
            "/api/v2/servers/srv-1/stats/" => {
                (500, r#"{"status":"error","error":"BOOM"}"#.to_string())
            }
            "/api/v2/servers/srv-2/stats/" => (
                200,
                r#"{"status":"ok","data":{
                    "running":true,"int_ping_results":true,"online":1,"max":10,
                    "players":"[\"Alex\"]"
                }}"#
                .to_string(),
            ),
            _ => (404, "{}".to_string()),
        });
        let client = BackendClient::new(&config_for(&server, Some("token"))).unwrap();
        let snapshot = client.fetch_snapshot();
        let servers = snapshot.servers().unwrap();
        assert_eq!(servers.len(), 2);
        match &servers[0].status {
            ServerStatus::Unknown { reason } => {
                assert!(reason.contains("HTTP 500"), "reason was: {reason}");
            }
            other => panic!("expected unknown, got {other:?}"),
        }
        assert!(servers[0].players.is_none());
        assert_eq!(servers[1].status, ServerStatus::Running);
        assert_eq!(servers[1].players.as_ref().unwrap().online, Some(1));
    }

    #[test]
    fn server_ids_are_percent_encoded_in_stats_path() {
        let server = MockServer::start(|request| match request.path.as_str() {
            "/api/v2/" => (200, PANEL_OK.to_string()),
            "/api/v2/servers/" => (
                200,
                r#"{"status":"ok","data":[{"server_id":"weird/id?x","server_name":"Odd"}]}"#
                    .to_string(),
            ),
            "/api/v2/servers/weird%2Fid%3Fx/stats/" => (
                200,
                r#"{"status":"ok","data":{"running":false,"crashed":false}}"#.to_string(),
            ),
            _ => (404, "{}".to_string()),
        });
        let client = BackendClient::new(&config_for(&server, Some("token"))).unwrap();
        let snapshot = client.fetch_snapshot();
        let servers = snapshot.servers().expect("known");
        assert_eq!(servers.len(), 1);
        assert_eq!(servers[0].status, ServerStatus::Stopped);
        assert!(server
            .requests()
            .iter()
            .any(|r| r.path == "/api/v2/servers/weird%2Fid%3Fx/stats/"));
    }

    #[test]
    fn invalid_panel_payload_is_unreachable_not_online() {
        let server = MockServer::start(|request| match request.path.as_str() {
            "/api/v2/" => (200, "<html>login page</html>".to_string()),
            _ => (404, "{}".to_string()),
        });
        let client = BackendClient::new(&config_for(&server, Some("token"))).unwrap();
        let snapshot = client.fetch_snapshot();
        match &snapshot.panel {
            PanelState::Unreachable { reason } => {
                assert!(reason.contains("unexpected response from /api/v2/"))
            }
            other => panic!("expected unreachable, got {other:?}"),
        }
        match &snapshot.game {
            GameState::Unknown(GameUnknown::PanelUnreachable { .. }) => {}
            other => panic!("expected game unknown, got {other:?}"),
        }
        assert_eq!(server.requests().len(), 1);
    }

    #[test]
    fn panel_http_error_is_unreachable() {
        let server = MockServer::start(|_| {
            (
                503,
                r#"{"status":"error","error":"MAINTENANCE"}"#.to_string(),
            )
        });
        let client = BackendClient::new(&config_for(&server, None)).unwrap();
        let snapshot = client.fetch_snapshot();
        match &snapshot.panel {
            PanelState::Unreachable { reason } => assert!(reason.contains("HTTP 503")),
            other => panic!("expected unreachable, got {other:?}"),
        }
        assert!(matches!(
            &snapshot.game,
            GameState::Unknown(GameUnknown::PanelUnreachable { .. })
        ));
    }

    #[test]
    fn connection_refused_is_panel_unreachable_and_game_unknown() {
        // Reserve a port, then drop the listener so the connection is refused.
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let addr = listener.local_addr().unwrap();
        drop(listener);
        let cfg = Config {
            url: crate::config::parse_base_url(&format!("http://{addr}")).unwrap(),
            api_token: Some("token-not-sent".to_string()),
            ..Config::default()
        };
        let client = BackendClient::new(&cfg).unwrap();
        let snapshot = client.fetch_snapshot();
        match &snapshot.panel {
            PanelState::Unreachable { reason } => assert!(!reason.is_empty()),
            other => panic!("expected unreachable, got {other:?}"),
        }
        match &snapshot.game {
            GameState::Unknown(GameUnknown::PanelUnreachable { reason }) => {
                assert!(!reason.is_empty())
            }
            other => panic!("expected game panel-unreachable, got {other:?}"),
        }
    }
}
