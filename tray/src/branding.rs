// SPDX-License-Identifier: GPL-3.0-only
//! Original Mallard tray mark, rasterised in code (no copied assets).
//!
//! A small mallard drake — emerald head, pale body, amber bill — on a
//! graphite rounded tile with an emerald waterline. Colours echo the
//! graphite/emerald Mallard palette described in MALLARD.md.

pub const ICON_SIZE: usize = 32;

const INK_BORDER: [f64; 4] = [0.20, 0.25, 0.31, 1.0];
const INK_GRAPHITE: [f64; 4] = [0.063, 0.078, 0.098, 1.0];
const EMERALD: [f64; 4] = [0.145, 0.760, 0.545, 1.0];
const EMERALD_DEEP: [f64; 4] = [0.082, 0.635, 0.455, 1.0];
const RIPPLE: [f64; 4] = [0.13, 0.72, 0.52, 0.55];
const FEATHER: [f64; 4] = [0.914, 0.941, 0.922, 1.0];
const COLLAR: [f64; 4] = [0.953, 0.965, 0.949, 0.96];
const WING: [f64; 4] = [0.596, 0.702, 0.682, 1.0];
const WING_SHADE: [f64; 4] = [0.396, 0.514, 0.506, 1.0];
const EYE: [f64; 4] = [0.039, 0.059, 0.082, 1.0];
const BILL: [f64; 4] = [0.961, 0.714, 0.243, 1.0];

/// Return 32×32 straight-alpha RGBA pixels for the tray icon.
pub fn duck_icon_rgba() -> Vec<u8> {
    const SS: usize = 4;
    let total_samples = (SS * SS) as f64;
    let mut out = Vec::with_capacity(ICON_SIZE * ICON_SIZE * 4);
    for py in 0..ICON_SIZE {
        for px in 0..ICON_SIZE {
            let mut sum_a = 0.0;
            let mut sum_r = 0.0;
            let mut sum_g = 0.0;
            let mut sum_b = 0.0;
            for sy in 0..SS {
                for sx in 0..SS {
                    let x = px as f64 + (sx as f64 + 0.5) / SS as f64;
                    let y = py as f64 + (sy as f64 + 0.5) / SS as f64;
                    if let Some(color) = sample(x, y) {
                        let a = color[3];
                        sum_a += a;
                        sum_r += color[0] * a;
                        sum_g += color[1] * a;
                        sum_b += color[2] * a;
                    }
                }
            }
            let alpha = sum_a / total_samples;
            if alpha <= 0.0 {
                out.extend_from_slice(&[0, 0, 0, 0]);
            } else {
                let r = (sum_r / sum_a).clamp(0.0, 1.0);
                let g = (sum_g / sum_a).clamp(0.0, 1.0);
                let b = (sum_b / sum_a).clamp(0.0, 1.0);
                out.push((r * 255.0).round() as u8);
                out.push((g * 255.0).round() as u8);
                out.push((b * 255.0).round() as u8);
                out.push((alpha.clamp(0.0, 1.0) * 255.0).round() as u8);
            }
        }
    }
    out
}

fn sample(x: f64, y: f64) -> Option<[f64; 4]> {
    if !rounded_rect(x, y, 16.0, 16.0, 14.8, 14.8, 7.2) {
        return None;
    }
    let mut pixel = INK_BORDER;
    if rounded_rect(x, y, 16.0, 16.0, 13.6, 13.6, 6.2) {
        blend(&mut pixel, INK_GRAPHITE);
    }
    if ellipse(x, y, 16.0, 26.5, 9.5, 1.35) {
        blend(&mut pixel, RIPPLE);
    }
    if triangle(x, y, (5.6, 18.0), (3.6, 15.0), (9.4, 16.2)) {
        blend(&mut pixel, FEATHER);
    }
    if ellipse(x, y, 14.6, 20.0, 9.2, 5.7) {
        blend(&mut pixel, FEATHER);
    }
    if ellipse(x, y, 20.3, 16.3, 2.9, 3.7) {
        blend(&mut pixel, EMERALD_DEEP);
    }
    if ellipse(x, y, 20.2, 16.8, 3.3, 0.95) {
        blend(&mut pixel, COLLAR);
    }
    if ellipse(x, y, 21.7, 12.2, 4.2, 4.2) {
        blend(&mut pixel, EMERALD);
    }
    if ellipse(x, y, 14.6, 20.5, 5.0, 2.9) {
        blend(&mut pixel, WING);
    }
    if ellipse(x, y, 11.6, 21.0, 2.2, 1.2) {
        blend(&mut pixel, WING_SHADE);
    }
    if ellipse(x, y, 23.0, 11.2, 0.85, 0.85) {
        blend(&mut pixel, EYE);
    }
    if ellipse(x, y, 27.0, 13.1, 2.9, 1.45) {
        blend(&mut pixel, BILL);
    }
    Some(pixel)
}

fn blend(dst: &mut [f64; 4], src: [f64; 4]) {
    let sa = src[3];
    let da = dst[3];
    let out_a = sa + da * (1.0 - sa);
    if out_a <= 0.0 {
        *dst = [0.0, 0.0, 0.0, 0.0];
        return;
    }
    for channel in 0..3 {
        dst[channel] = (src[channel] * sa + dst[channel] * da * (1.0 - sa)) / out_a;
    }
    dst[3] = out_a;
}

fn rounded_rect(x: f64, y: f64, cx: f64, cy: f64, half_w: f64, half_h: f64, r: f64) -> bool {
    let dx = (x - cx).abs();
    let dy = (y - cy).abs();
    if dx > half_w || dy > half_h {
        return false;
    }
    let qx = (dx - (half_w - r)).max(0.0);
    let qy = (dy - (half_h - r)).max(0.0);
    qx * qx + qy * qy <= r * r
}

fn ellipse(x: f64, y: f64, cx: f64, cy: f64, rx: f64, ry: f64) -> bool {
    let dx = (x - cx) / rx;
    let dy = (y - cy) / ry;
    dx * dx + dy * dy <= 1.0
}

fn triangle(x: f64, y: f64, a: (f64, f64), b: (f64, f64), c: (f64, f64)) -> bool {
    let sign = |p: (f64, f64), q: (f64, f64), r: (f64, f64)| -> f64 {
        (p.0 - r.0) * (q.1 - r.1) - (q.0 - r.0) * (p.1 - r.1)
    };
    let p = (x, y);
    let d1 = sign(p, a, b);
    let d2 = sign(p, b, c);
    let d3 = sign(p, c, a);
    let has_neg = d1 < 0.0 || d2 < 0.0 || d3 < 0.0;
    let has_pos = d1 > 0.0 || d2 > 0.0 || d3 > 0.0;
    !(has_neg && has_pos)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pixel(rgba: &[u8], x: usize, y: usize) -> [u8; 4] {
        let i = (y * ICON_SIZE + x) * 4;
        [rgba[i], rgba[i + 1], rgba[i + 2], rgba[i + 3]]
    }

    #[test]
    fn icon_has_expected_dimensions_and_deterministic_output() {
        let a = duck_icon_rgba();
        let b = duck_icon_rgba();
        assert_eq!(a.len(), ICON_SIZE * ICON_SIZE * 4);
        assert_eq!(a, b);
    }

    #[test]
    fn icon_has_transparent_corners_and_opaque_body() {
        let rgba = duck_icon_rgba();
        assert_eq!(pixel(&rgba, 0, 0)[3], 0);
        assert_eq!(pixel(&rgba, 31, 0)[3], 0);
        assert_eq!(pixel(&rgba, 0, 31)[3], 0);
        assert_eq!(pixel(&rgba, 31, 31)[3], 0);
        // Centre tile is opaque graphite (or duck feather, either way opaque).
        assert_eq!(pixel(&rgba, 16, 16)[3], 255);
        // Top edge a couple of pixels in is fully opaque.
        assert_eq!(pixel(&rgba, 16, 2)[3], 255);
    }

    #[test]
    fn icon_contains_emerald_head_amber_bill_and_pale_body() {
        let rgba = duck_icon_rgba();
        // Sample the emerald head (around 21, 10), amber bill (around 27, 13)
        // and pale body/wing (around 11, 20).
        let mut has_emerald = false;
        let mut has_amber = false;
        let mut has_pale = false;
        for y in 0..ICON_SIZE {
            for x in 0..ICON_SIZE {
                let [r, g, b, a] = pixel(&rgba, x, y);
                if a < 200 {
                    continue;
                }
                let (r, g, b) = (r as i32, g as i32, b as i32);
                if g > r + 60 && g > b + 20 && g > 140 {
                    has_emerald = true;
                }
                if r > 200 && g > 140 && b < 120 {
                    has_amber = true;
                }
                if r > 190 && g > 190 && b > 180 {
                    has_pale = true;
                }
            }
        }
        assert!(has_emerald, "expected emerald mallard head pixels");
        assert!(has_amber, "expected amber bill pixels");
        assert!(has_pale, "expected pale feather pixels");
    }
}
