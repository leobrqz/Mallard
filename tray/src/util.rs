// SPDX-License-Identifier: GPL-3.0-only
//! Small, dependency-free formatting and encoding helpers.

use std::time::{SystemTime, UNIX_EPOCH};

/// Current Unix time in whole seconds. If the clock is before the epoch, 0.
pub fn now_unix_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

/// Collapse all whitespace runs (including newlines and tabs) into one space
/// and trim. Useful before putting remote error text into a one-line label.
pub fn collapse_whitespace(s: &str) -> String {
    s.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Truncate to at most `max_chars` Unicode scalar values. When truncation is
/// needed the result ends with a single `…` character and still fits within
/// `max_chars`. `max_chars == 0` always yields an empty string.
pub fn truncate_chars(s: &str, max_chars: usize) -> String {
    if max_chars == 0 {
        return String::new();
    }
    let count = s.chars().count();
    if count <= max_chars {
        return s.to_string();
    }
    if max_chars == 1 {
        return "…".to_string();
    }
    let mut out: String = s.chars().take(max_chars - 1).collect();
    out.push('…');
    out
}

/// Collapse whitespace and truncate, for compact one-line error summaries.
pub fn shorten(s: &str, max_chars: usize) -> String {
    truncate_chars(&collapse_whitespace(s), max_chars)
}

/// Human-readable elapsed time, e.g. `just now`, `12s ago`, `3m ago`.
pub fn format_age(seconds: u64) -> String {
    if seconds < 5 {
        "just now".to_string()
    } else if seconds < 60 {
        format!("{seconds}s ago")
    } else if seconds < 3600 {
        format!("{}m ago", seconds / 60)
    } else if seconds < 86_400 {
        format!("{}h ago", seconds / 3600)
    } else {
        format!("{}d ago", seconds / 86_400)
    }
}

/// Escape text for a Win32 menu item label: `&` marks a mnemonic, tabs create
/// an accelerator column and newlines/control characters would break layout.
pub fn escape_menu_label(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 4);
    for ch in s.chars() {
        match ch {
            '&' => out.push_str("&&"),
            '\t' | '\n' | '\r' => out.push(' '),
            c if c.is_control() => {}
            c => out.push(c),
        }
    }
    out.trim().to_string()
}

/// Copy a string into a fixed NUL-terminated UTF-16 buffer as used by Win32
/// `szTip`, `szInfoTitle`, etc. Always NUL-terminates when the buffer is
/// non-empty, never splits a surrogate pair, and truncates with `…` when
/// there is room for it.
pub fn copy_wide_fixed(dst: &mut [u16], s: &str) {
    if dst.is_empty() {
        return;
    }
    dst.fill(0);
    let max_units = dst.len() - 1;
    let encoded: Vec<u16> = s.encode_utf16().collect();
    if encoded.len() <= max_units {
        dst[..encoded.len()].copy_from_slice(&encoded);
        return;
    }
    // Truncate on a UTF-16 code-unit boundary that does not split a surrogate
    // pair (a high surrogate is in 0xD800..=0xDBFF and must be followed by its
    // low surrogate).
    let ellipsis = '…' as u16;
    let mut take = max_units.saturating_sub(1);
    while take > 0 && (0xD800..=0xDBFF).contains(&encoded[take - 1]) {
        take -= 1;
    }
    dst[..take].copy_from_slice(&encoded[..take]);
    if take < dst.len() {
        dst[take] = ellipsis;
    }
}

/// Percent-encode a single URL path segment (RFC 3986 unreserved characters
/// are kept verbatim).
pub fn percent_encode_segment(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for byte in input.as_bytes() {
        let b = *byte;
        if b.is_ascii_alphanumeric() || matches!(b, b'-' | b'.' | b'_' | b'~') {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{b:02X}"));
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn truncation_respects_unicode_chars() {
        assert_eq!(truncate_chars("hello", 10), "hello");
        assert_eq!(truncate_chars("hello", 5), "hello");
        assert_eq!(truncate_chars("hello", 4), "hel…");
        assert_eq!(truncate_chars("hello", 1), "…");
        assert_eq!(truncate_chars("hello", 0), "");
        // Multi-byte characters count as one char each: 8 chars ("Mallard "),
        // one duck and the ellipsis fit in 10 chars.
        assert_eq!(truncate_chars("Mallard 🦆🦆🦆", 10), "Mallard 🦆…");
        assert_eq!(truncate_chars("Mallard 🦆🦆🦆", 9), "Mallard …");
    }

    #[test]
    fn shorten_collapses_whitespace() {
        assert_eq!(
            shorten("connection\n failed:\t refused  ", 40),
            "connection failed: refused"
        );
        assert_eq!(shorten("abcdefghij", 5), "abcd…");
    }

    #[test]
    fn age_formatting() {
        assert_eq!(format_age(0), "just now");
        assert_eq!(format_age(4), "just now");
        assert_eq!(format_age(5), "5s ago");
        assert_eq!(format_age(59), "59s ago");
        assert_eq!(format_age(60), "1m ago");
        assert_eq!(format_age(3599), "59m ago");
        assert_eq!(format_age(3600), "1h ago");
        assert_eq!(format_age(86_400), "1d ago");
    }

    #[test]
    fn menu_label_escaping() {
        assert_eq!(
            escape_menu_label("R&D Lab\tSurvival\n"),
            "R&&D Lab Survival"
        );
        assert_eq!(escape_menu_label("Survival"), "Survival");
    }

    #[test]
    fn wide_copy_fits_and_terminates() {
        let mut buf = [1u16; 8];
        copy_wide_fixed(&mut buf, "Panel: Online");
        // "Panel: " fits in 7 units; ellipsis occupies the last unit.
        let end = buf.iter().position(|&c| c == 0).expect("NUL terminator");
        assert!(end <= 7);
        assert_eq!(buf[0], 'P' as u16);
        assert_eq!(buf[7], 0);
        assert_eq!(buf[6], '…' as u16);
    }

    #[test]
    fn wide_copy_keeps_short_string() {
        let mut buf = [0xFFFFu16; 16];
        copy_wide_fixed(&mut buf, "Mallard");
        let decoded = String::from_utf16(&buf[..7]).unwrap();
        assert_eq!(decoded, "Mallard");
        assert_eq!(buf[7], 0);
        assert!(buf[8..].iter().all(|&c| c == 0));
    }

    #[test]
    fn wide_copy_does_not_split_surrogates() {
        // Buffer of 3 units => max 2 units plus NUL. "🦆" needs 2 units, and the
        // ellipsis needs 1, so the duck must not be half-written.
        let mut buf = [0u16; 3];
        copy_wide_fixed(&mut buf, "🦆🦆");
        assert_eq!(buf[0], '…' as u16);
        assert_eq!(buf[1], 0);
    }

    #[test]
    fn percent_encoding() {
        assert_eq!(percent_encode_segment("abc-123_x.y~"), "abc-123_x.y~");
        assert_eq!(percent_encode_segment("a/b?c d"), "a%2Fb%3Fc%20d");
    }
}
