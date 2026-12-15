// SPDX-License-Identifier: GPL-3.0-only
//! Mallard Tray — native Windows system tray entry point for Mallard.
//!
//! This crate deliberately keeps all Windows-specific code behind
//! `platform_windows` so the configuration, API payload, health and exit
//! confirmation logic can be unit tested without a desktop session.

pub mod alerts;
pub mod api;
pub mod branding;
pub mod config;
pub mod exit_flow;
pub mod health;
pub mod model;
pub mod payload;
pub mod state;
pub mod util;

#[cfg(windows)]
pub mod platform_windows;
