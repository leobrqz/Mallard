// SPDX-License-Identifier: GPL-3.0-only
//! Local tray configuration.
//!
//! File: `%APPDATA%\Mallard\tray.json`
//! Fields: `url`, `api_token`, `allow_invalid_certs`, `poll_interval_seconds`.
//! Environment overrides: `MALLARD_URL`, `MALLARD_API_TOKEN`.
//!
//! The API token is never logged or included in `Debug` output.

use serde::Deserialize;
use std::ffi::OsStr;
use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};
use url::Url;

pub const DEFAULT_URL: &str = "https://127.0.0.1:8443";
pub const DEFAULT_POLL_SECONDS: u64 = 10;
pub const MIN_POLL_SECONDS: u64 = 3;
pub const MAX_POLL_SECONDS: u64 = 3600;

#[derive(Clone, PartialEq, Eq)]
pub struct Config {
    /// Normalized base URL ending in `/`.
    pub url: Url,
    pub api_token: Option<String>,
    /// Opt-in TLS verification bypass for a trusted local panel with a
    /// self-signed certificate. Defaults to false.
    pub allow_invalid_certs: bool,
    pub poll_interval_seconds: u64,
}

impl Default for Config {
    fn default() -> Self {
        Config {
            url: Url::parse(DEFAULT_URL).expect("default URL is valid"),
            api_token: None,
            allow_invalid_certs: false,
            poll_interval_seconds: DEFAULT_POLL_SECONDS,
        }
    }
}

impl fmt::Debug for Config {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Config")
            .field("url", &self.url.as_str())
            .field("api_token", &self.api_token.as_ref().map(|_| "<redacted>"))
            .field("allow_invalid_certs", &self.allow_invalid_certs)
            .field("poll_interval_seconds", &self.poll_interval_seconds)
            .finish()
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ConfigError {
    PathUnavailable(String),
    Read { path: PathBuf, message: String },
    Invalid(String),
}

impl fmt::Display for ConfigError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ConfigError::PathUnavailable(msg) => write!(f, "{msg}"),
            ConfigError::Read { path, message } => {
                write!(f, "could not read {}: {message}", path.display())
            }
            ConfigError::Invalid(msg) => write!(f, "{msg}"),
        }
    }
}

impl std::error::Error for ConfigError {}

#[derive(Debug, Deserialize)]
struct RawConfig {
    url: Option<String>,
    api_token: Option<String>,
    allow_invalid_certs: Option<bool>,
    poll_interval_seconds: Option<u64>,
}

impl Config {
    /// Parse the JSON file contents (without environment overrides or file IO).
    pub fn from_json_str(json: &str) -> Result<Config, ConfigError> {
        let raw: RawConfig = serde_json::from_str(json)
            .map_err(|err| ConfigError::Invalid(format!("tray.json is not valid: {err}")))?;
        let url = match raw.url {
            Some(value) => parse_base_url(&value).map_err(|err| {
                ConfigError::Invalid(format!("invalid \"url\" in tray.json: {err}"))
            })?,
            None => Config::default().url,
        };
        let api_token = normalize_token(raw.api_token, "api_token in tray.json")?;
        let poll = raw.poll_interval_seconds.unwrap_or(DEFAULT_POLL_SECONDS);
        validate_poll_interval(poll)?;
        Ok(Config {
            url,
            api_token,
            allow_invalid_certs: raw.allow_invalid_certs.unwrap_or(false),
            poll_interval_seconds: poll,
        })
    }

    /// Apply `MALLARD_URL` / `MALLARD_API_TOKEN` overrides through the supplied
    /// environment lookup. Empty/whitespace-only override values are ignored.
    pub fn apply_env_overrides(
        mut self,
        get_env: impl Fn(&str) -> Option<String>,
    ) -> Result<Config, ConfigError> {
        if let Some(value) = env_non_empty(&get_env, "MALLARD_URL") {
            self.url = parse_base_url(&value)
                .map_err(|err| ConfigError::Invalid(format!("invalid MALLARD_URL: {err}")))?;
        }
        if let Some(value) = env_non_empty(&get_env, "MALLARD_API_TOKEN") {
            self.api_token = normalize_token(Some(value), "MALLARD_API_TOKEN")?;
        }
        Ok(self)
    }

    /// Resolve `api/v2/...` relative to the configured base URL, preserving a
    /// path prefix if one is configured.
    pub fn endpoint(&self, relative: &str) -> Url {
        join_endpoint(&self.url, relative)
    }

    pub fn has_token(&self) -> bool {
        self.api_token.as_deref().is_some_and(|t| !t.is_empty())
    }
}

/// Join a relative API path to a normalized base URL ending in `/`.
pub fn join_endpoint(base: &Url, relative: &str) -> Url {
    let relative = relative.trim_start_matches('/');
    base.join(relative).unwrap_or_else(|_| base.clone())
}

/// Locate `%APPDATA%\Mallard\tray.json`, falling back to
/// `%USERPROFILE%\AppData\Roaming\Mallard\tray.json`.
pub fn resolve_config_path_from(
    appdata: Option<&OsStr>,
    userprofile: Option<&OsStr>,
) -> Result<PathBuf, ConfigError> {
    if let Some(appdata) = appdata.filter(|v| !v.is_empty()) {
        return Ok(PathBuf::from(appdata).join("Mallard").join("tray.json"));
    }
    if let Some(profile) = userprofile.filter(|v| !v.is_empty()) {
        return Ok(PathBuf::from(profile)
            .join("AppData")
            .join("Roaming")
            .join("Mallard")
            .join("tray.json"));
    }
    Err(ConfigError::PathUnavailable(
        "neither APPDATA nor USERPROFILE is set; cannot locate Mallard\\tray.json".to_string(),
    ))
}

pub fn resolve_config_path() -> Result<PathBuf, ConfigError> {
    let appdata = std::env::var_os("APPDATA");
    let userprofile = std::env::var_os("USERPROFILE");
    resolve_config_path_from(appdata.as_deref(), userprofile.as_deref())
}

/// Load configuration from `path` plus process environment overrides.
/// A missing file is not an error: defaults are used.
pub fn load_config_from_path(
    path: &Path,
    get_env: impl Fn(&str) -> Option<String>,
) -> Result<Config, ConfigError> {
    let base = match fs::read_to_string(path) {
        Ok(contents) => Config::from_json_str(&contents)?,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Config::default(),
        Err(err) => {
            return Err(ConfigError::Read {
                path: path.to_path_buf(),
                message: err.to_string(),
            })
        }
    };
    base.apply_env_overrides(get_env)
}

/// Load configuration from `%APPDATA%\Mallard\tray.json` and environment.
pub fn load_config() -> Result<Config, ConfigError> {
    let path = resolve_config_path()?;
    load_config_from_path(&path, |key| std::env::var(key).ok())
}

fn env_non_empty(get_env: &impl Fn(&str) -> Option<String>, key: &str) -> Option<String> {
    get_env(key)
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
}

fn normalize_token(raw: Option<String>, field: &str) -> Result<Option<String>, ConfigError> {
    let Some(value) = raw else {
        return Ok(None);
    };
    let trimmed = value.trim();
    if trimmed.is_empty() {
        return Ok(None);
    }
    if trimmed.chars().any(|c| c.is_control()) {
        return Err(ConfigError::Invalid(format!(
            "{field} contains control characters"
        )));
    }
    Ok(Some(trimmed.to_string()))
}

fn validate_poll_interval(poll: u64) -> Result<(), ConfigError> {
    if !(MIN_POLL_SECONDS..=MAX_POLL_SECONDS).contains(&poll) {
        return Err(ConfigError::Invalid(format!(
            "\"poll_interval_seconds\" must be between {MIN_POLL_SECONDS} and {MAX_POLL_SECONDS}"
        )));
    }
    Ok(())
}

/// Validate and normalize the base URL: http/https only, a host is required,
/// credentials/query/fragment are rejected, and the path ends with `/`.
pub fn parse_base_url(raw: &str) -> Result<Url, ConfigError> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err(ConfigError::Invalid("URL must not be empty".to_string()));
    }
    let mut url =
        Url::parse(trimmed).map_err(|err| ConfigError::Invalid(format!("invalid URL: {err}")))?;
    match url.scheme() {
        "http" | "https" => {}
        other => {
            return Err(ConfigError::Invalid(format!(
                "URL scheme must be http or https, got \"{other}\""
            )))
        }
    }
    if url.host_str().map(|h| h.is_empty()).unwrap_or(true) {
        return Err(ConfigError::Invalid("URL must include a host".to_string()));
    }
    if !url.username().is_empty() || url.password().is_some() {
        return Err(ConfigError::Invalid(
            "URL must not contain credentials; configure api_token instead".to_string(),
        ));
    }
    if url.query().is_some() || url.fragment().is_some() {
        return Err(ConfigError::Invalid(
            "URL must not contain a query string or fragment".to_string(),
        ));
    }
    let path = url.path().to_string();
    if !path.ends_with('/') {
        url.set_path(&format!("{path}/"));
    }
    Ok(url)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;

    fn env(pairs: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> {
        let map: HashMap<String, String> = pairs
            .iter()
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .collect();
        move |key| map.get(key).cloned()
    }

    #[test]
    fn defaults_are_safe() {
        let cfg = Config::default();
        assert_eq!(cfg.url.as_str(), "https://127.0.0.1:8443/");
        assert_eq!(cfg.api_token, None);
        assert!(!cfg.allow_invalid_certs);
        assert_eq!(cfg.poll_interval_seconds, 10);
        assert!(!cfg.has_token());
    }

    #[test]
    fn parses_full_json_config() {
        let cfg = Config::from_json_str(
            r#"{
                "url": "https://panel.example.test:9443/base",
                "api_token": "secret-token-value",
                "allow_invalid_certs": true,
                "poll_interval_seconds": 15
            }"#,
        )
        .unwrap();
        assert_eq!(cfg.url.as_str(), "https://panel.example.test:9443/base/");
        assert_eq!(cfg.api_token.as_deref(), Some("secret-token-value"));
        assert!(cfg.has_token());
        assert!(cfg.allow_invalid_certs);
        assert_eq!(cfg.poll_interval_seconds, 15);
        assert_eq!(
            cfg.endpoint("api/v2/servers/").as_str(),
            "https://panel.example.test:9443/base/api/v2/servers/"
        );
    }

    #[test]
    fn partial_json_uses_defaults() {
        let cfg = Config::from_json_str(r#"{"api_token": "abc"}"#).unwrap();
        assert_eq!(cfg.url.as_str(), "https://127.0.0.1:8443/");
        assert_eq!(cfg.api_token.as_deref(), Some("abc"));
        assert!(!cfg.allow_invalid_certs);
        assert_eq!(cfg.poll_interval_seconds, 10);
    }

    #[test]
    fn empty_token_is_treated_as_missing() {
        let cfg = Config::from_json_str(r#"{"api_token": "   "}"#).unwrap();
        assert_eq!(cfg.api_token, None);
        assert!(!cfg.has_token());
    }

    #[test]
    fn env_overrides_file_values() {
        let cfg = Config::from_json_str(
            r#"{"url": "https://file.example:8443", "api_token": "file-token"}"#,
        )
        .unwrap()
        .apply_env_overrides(env(&[
            ("MALLARD_URL", "http://127.0.0.1:8080/mallard"),
            ("MALLARD_API_TOKEN", "env-token"),
        ]))
        .unwrap();
        assert_eq!(cfg.url.as_str(), "http://127.0.0.1:8080/mallard/");
        assert_eq!(cfg.api_token.as_deref(), Some("env-token"));
    }

    #[test]
    fn empty_env_overrides_are_ignored() {
        let cfg = Config::from_json_str(r#"{"api_token": "file-token"}"#)
            .unwrap()
            .apply_env_overrides(env(&[("MALLARD_URL", "  "), ("MALLARD_API_TOKEN", "")]))
            .unwrap();
        assert_eq!(cfg.url.as_str(), "https://127.0.0.1:8443/");
        assert_eq!(cfg.api_token.as_deref(), Some("file-token"));
    }

    #[test]
    fn invalid_env_url_is_reported() {
        let err = Config::default()
            .apply_env_overrides(env(&[("MALLARD_URL", "ftp://example.test")]))
            .unwrap_err();
        assert!(err.to_string().contains("MALLARD_URL"));
    }

    #[test]
    fn rejects_unsupported_or_dangerous_urls() {
        for bad in [
            "ftp://example.test",
            "javascript:alert(1)",
            "file:///C:/Windows",
            "https://user:pass@example.test",
            "https://user@example.test",
            "https://example.test/?x=1",
            "https://example.test/#frag",
            "not a url",
            "",
        ] {
            assert!(
                parse_base_url(bad).is_err(),
                "expected rejection for {bad:?}"
            );
        }
    }

    #[test]
    fn truncates_trailing_slash_normalization() {
        assert_eq!(
            parse_base_url(" http://127.0.0.1:8443 ").unwrap().as_str(),
            "http://127.0.0.1:8443/"
        );
        assert_eq!(
            parse_base_url("http://127.0.0.1:8443/prefix")
                .unwrap()
                .path(),
            "/prefix/"
        );
    }

    #[test]
    fn rejects_bad_json_types_and_poll_intervals() {
        assert!(Config::from_json_str("{not json").is_err());
        assert!(Config::from_json_str(r#"{"url": 42}"#).is_err());
        assert!(Config::from_json_str(r#"{"allow_invalid_certs": "yes"}"#).is_err());
        assert!(Config::from_json_str(r#"{"poll_interval_seconds": 0}"#).is_err());
        assert!(Config::from_json_str(r#"{"poll_interval_seconds": 2}"#).is_err());
        assert!(Config::from_json_str(r#"{"poll_interval_seconds": 99999}"#).is_err());
        assert!(Config::from_json_str(r#"{"poll_interval_seconds": 3}"#).is_ok());
    }

    #[test]
    fn rejects_control_characters_in_token() {
        assert!(Config::from_json_str("{\"api_token\": \"abc\\ndef\"}").is_err());
        assert!(Config::default()
            .apply_env_overrides(env(&[("MALLARD_API_TOKEN", "abc\r\ndef")]))
            .is_err());
    }

    #[test]
    fn debug_output_redacts_token() {
        let cfg = Config::from_json_str(r#"{"api_token": "super-secret-token"}"#).unwrap();
        let text = format!("{cfg:?}");
        assert!(!text.contains("super-secret-token"));
        assert!(text.contains("<redacted>"));
    }

    #[test]
    fn config_path_from_appdata_or_profile() {
        let with_appdata = resolve_config_path_from(
            Some(OsStr::new(r"C:\Users\duck\AppData\Roaming")),
            Some(OsStr::new(r"C:\Users\duck")),
        )
        .unwrap();
        assert_eq!(
            with_appdata,
            PathBuf::from(r"C:\Users\duck\AppData\Roaming")
                .join("Mallard")
                .join("tray.json")
        );
        let with_profile =
            resolve_config_path_from(None, Some(OsStr::new(r"C:\Users\duck"))).unwrap();
        assert_eq!(
            with_profile,
            PathBuf::from(r"C:\Users\duck")
                .join("AppData")
                .join("Roaming")
                .join("Mallard")
                .join("tray.json")
        );
        assert!(resolve_config_path_from(None, None).is_err());
        assert!(resolve_config_path_from(Some(OsStr::new("")), None).is_err());
    }

    #[test]
    fn missing_file_uses_defaults_and_env() {
        let missing = std::env::temp_dir().join(format!(
            "mallard-tray-definitely-missing-{}.json",
            std::process::id()
        ));
        let cfg =
            load_config_from_path(&missing, env(&[("MALLARD_API_TOKEN", "from-env")])).unwrap();
        assert_eq!(cfg.url.as_str(), "https://127.0.0.1:8443/");
        assert_eq!(cfg.api_token.as_deref(), Some("from-env"));
    }

    #[test]
    fn reads_file_and_applies_env() {
        let path = std::env::temp_dir().join(format!(
            "mallard-tray-config-test-{}.json",
            std::process::id()
        ));
        fs::write(
            &path,
            r#"{"url":"http://127.0.0.1:9999","api_token":"file-token","poll_interval_seconds":7}"#,
        )
        .unwrap();
        let cfg = load_config_from_path(&path, env(&[("MALLARD_URL", "https://127.0.0.1:9443")]))
            .unwrap();
        let _ = fs::remove_file(&path);
        assert_eq!(cfg.url.as_str(), "https://127.0.0.1:9443/");
        assert_eq!(cfg.api_token.as_deref(), Some("file-token"));
        assert_eq!(cfg.poll_interval_seconds, 7);
    }

    #[test]
    fn endpoint_join_preserves_base_path() {
        let base = parse_base_url("https://example.test/mallard").unwrap();
        assert_eq!(
            join_endpoint(&base, "api/v2/").as_str(),
            "https://example.test/mallard/api/v2/"
        );
        assert_eq!(
            join_endpoint(&base, "/api/v2/").as_str(),
            "https://example.test/mallard/api/v2/"
        );
    }
}
