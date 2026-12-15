// SPDX-License-Identifier: GPL-3.0-only
//! Mallard Tray — native Windows notification-area entry point for Mallard.
//!
//! Release builds use the Windows GUI subsystem (no console window). The
//! `--print-status` one-shot mode is available for automation and headless
//! verification; it never prints the API token.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use mallard_tray::alerts::alerts_dialog_text;
use mallard_tray::api::BackendClient;
use mallard_tray::config::{self, DEFAULT_URL};
use mallard_tray::exit_flow::{build_exit_decision, ExitDecision};
use mallard_tray::health::status_dialog_text;
use mallard_tray::state::TrayModel;
use mallard_tray::util::now_unix_secs;

const USAGE: &str = "\
Mallard Tray — native Windows notification-area entry point for Mallard

Usage:
  mallard-tray                 Start the tray icon (single instance per session)
  mallard-tray --print-status  Run one health poll and print status, recent
                               alerts and the Exit confirmation text, then exit
  mallard-tray --version       Print the version
  mallard-tray --help          Show this help

Configuration:
  %APPDATA%\\Mallard\\tray.json  {\"url\", \"api_token\", \"allow_invalid_certs\", \"poll_interval_seconds\"}
  Environment overrides: MALLARD_URL, MALLARD_API_TOKEN
  Default URL: https://127.0.0.1:8443
";

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let code = run(args);
    if code != 0 {
        std::process::exit(code);
    }
}

fn run(args: Vec<String>) -> i32 {
    match args.as_slice() {
        [] => run_gui(),
        [arg] if arg == "--help" || arg == "-h" => {
            println!("{USAGE}");
            0
        }
        [arg] if arg == "--version" => {
            println!("mallard-tray {}", env!("CARGO_PKG_VERSION"));
            0
        }
        [arg] if arg == "--print-status" => run_print_status(),
        other => {
            eprintln!("Unknown or invalid arguments: {other:?}\n\n{USAGE}");
            2
        }
    }
}

#[cfg(windows)]
fn run_gui() -> i32 {
    use mallard_tray::platform_windows::{
        run_tray, show_error_dialog, SingleInstance, SINGLE_INSTANCE_MUTEX,
    };

    let _instance = match SingleInstance::acquire(SINGLE_INSTANCE_MUTEX) {
        Ok(Some(guard)) => guard,
        Ok(None) => {
            show_error_dialog(
                "Mallard Tray",
                "Mallard Tray is already running.\n\nLook for the duck icon in the Windows notification area (system tray).",
            );
            return 0;
        }
        Err(err) => {
            show_error_dialog(
                "Mallard Tray",
                &format!(
                    "Mallard Tray could not start because the single-instance guard failed:\n{err}"
                ),
            );
            return 1;
        }
    };

    let config_path = match config::resolve_config_path() {
        Ok(path) => path,
        Err(err) => {
            show_error_dialog("Mallard Tray — Configuration error", &err.to_string());
            return 1;
        }
    };
    let cfg = match config::load_config() {
        Ok(cfg) => cfg,
        Err(err) => {
            show_error_dialog(
                "Mallard Tray — Configuration error",
                &format!(
                    "Mallard Tray could not load its configuration:\n{err}\n\nConfig file: {}\n\nFix the file, or remove it to use defaults (URL {DEFAULT_URL}, no API token).",
                    config_path.display()
                ),
            );
            return 1;
        }
    };
    let client = match BackendClient::new(&cfg) {
        Ok(client) => client,
        Err(err) => {
            show_error_dialog(
                "Mallard Tray — Startup error",
                &format!("Mallard Tray could not create its HTTP client:\n{err}"),
            );
            return 1;
        }
    };
    if let Err(err) = run_tray(cfg, client) {
        show_error_dialog(
            "Mallard Tray — Runtime error",
            &format!("Mallard Tray stopped because of an error:\n{err}"),
        );
        return 1;
    }
    0
}

#[cfg(not(windows))]
fn run_gui() -> i32 {
    eprintln!(
        "The Mallard tray UI is only available on Windows. Use `mallard-tray --print-status` for a one-shot health check."
    );
    2
}

fn run_print_status() -> i32 {
    let path = match config::resolve_config_path() {
        Ok(path) => path,
        Err(err) => {
            eprintln!("Configuration error: {err}");
            return 2;
        }
    };
    let cfg = match config::load_config() {
        Ok(cfg) => cfg,
        Err(err) => {
            eprintln!("Configuration error ({}): {err}", path.display());
            return 2;
        }
    };
    let client = match BackendClient::new(&cfg) {
        Ok(client) => client,
        Err(err) => {
            eprintln!("HTTP client error: {err}");
            return 2;
        }
    };
    let snapshot = client.fetch_snapshot();
    let mut model = TrayModel::new();
    model.apply(snapshot.clone());
    let now = now_unix_secs();

    println!("Config: {}", path.display());
    println!("URL: {}", cfg.url.as_str());
    println!("Poll interval: {}s", cfg.poll_interval_seconds);
    println!(
        "TLS certificate verification: {}",
        if cfg.allow_invalid_certs {
            "disabled (allow_invalid_certs=true)"
        } else {
            "enabled"
        }
    );
    println!(
        "API token: {}",
        if cfg.has_token() {
            "configured (hidden)"
        } else {
            "not configured"
        }
    );
    println!();
    println!(
        "{}",
        status_dialog_text(&snapshot, cfg.url.as_str(), cfg.has_token(), now)
    );
    println!();
    println!("--- Recent alerts ---");
    println!(
        "{}",
        alerts_dialog_text(Some(&snapshot), &model.events(), now)
    );
    println!();
    println!("--- Exit confirmation ---");
    match build_exit_decision(&snapshot) {
        ExitDecision::NoConfirmationNeeded => {
            println!(
                "No confirmation needed: no server is active and every server state is known."
            );
        }
        ExitDecision::Confirm(confirm) => {
            println!("{}", confirm.body);
        }
    }
    0
}
