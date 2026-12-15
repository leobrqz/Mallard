/*
 * Mallard Bridge — optional Paper companion plugin for Mallard.
 * Copyright (C) 2026 Mallard contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, version 3 of the License.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program. If not, see <https://www.gnu.org/licenses/>.
 */
package com.mallard.bridge.core;

/** Sanitizers guaranteeing single-line, length-capped protocol values. */
public final class TextSanitizer {
    private TextSanitizer() {
    }

    /**
     * Collapse a value to one line: whitespace runs become a single space,
     * control characters are removed, leading/trailing space is trimmed and
     * the result is capped at {@code maxCodePoints} Unicode code points.
     */
    public static String singleLine(String raw, int maxCodePoints) {
        if (raw == null || maxCodePoints <= 0) {
            return "";
        }
        StringBuilder out = new StringBuilder(Math.min(raw.length(), maxCodePoints));
        int count = 0;
        boolean pendingSpace = false;
        for (int i = 0; i < raw.length(); ) {
            int cp = raw.codePointAt(i);
            i += Character.charCount(cp);
            if (Character.isWhitespace(cp) || Character.isSpaceChar(cp)) {
                pendingSpace = out.length() > 0;
                continue;
            }
            if (Character.isISOControl(cp)) {
                continue;
            }
            if (pendingSpace) {
                if (count >= maxCodePoints) {
                    break;
                }
                out.append(' ');
                count++;
                pendingSpace = false;
            }
            if (count >= maxCodePoints) {
                break;
            }
            out.appendCodePoint(cp);
            count++;
        }
        return out.toString();
    }

    /**
     * Clean a suggestion value. Values containing any control character
     * (including CR/LF/NUL) are rejected with {@code null}, since they could
     * never be safely inserted into the console. Leading/trailing whitespace
     * is stripped, internal whitespace is preserved and the result is capped
     * at {@code maxCodePoints} code points.
     */
    public static String suggestionValue(String raw, int maxCodePoints) {
        if (raw == null || maxCodePoints <= 0) {
            return null;
        }
        for (int i = 0; i < raw.length(); ) {
            int cp = raw.codePointAt(i);
            if (Character.isISOControl(cp)) {
                return null;
            }
            i += Character.charCount(cp);
        }
        String stripped = raw.strip();
        if (stripped.isEmpty()) {
            return null;
        }
        int total = stripped.codePointCount(0, stripped.length());
        if (total <= maxCodePoints) {
            return stripped;
        }
        int end = stripped.offsetByCodePoints(0, maxCodePoints);
        return stripped.substring(0, end).strip();
    }
}
