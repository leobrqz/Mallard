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

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

class TextSanitizerTest {
    @Test
    void singleLineCollapsesWhitespaceAndRemovesControls() {
        assertEquals("", TextSanitizer.singleLine(null, 10));
        assertEquals("", TextSanitizer.singleLine("  \n\t ", 10));
        assertEquals("a b", TextSanitizer.singleLine("  a\n\nb  ", 10));
        assertEquals("ab", TextSanitizer.singleLine("a\u0000b", 10));
        assertEquals("abc", TextSanitizer.singleLine("abc", 3));
        assertEquals("ab", TextSanitizer.singleLine("ab cd", 2));
        assertEquals("abc", TextSanitizer.singleLine("a b c", 3));
        // Unicode code points are counted, not UTF-16 units.
        assertEquals("\uD83D\uDE00\uD83D\uDE00", TextSanitizer.singleLine("\uD83D\uDE00\uD83D\uDE00\uD83D\uDE00", 2));
    }

    @Test
    void suggestionValueRejectsControlCharactersAndTrims() {
        assertNull(TextSanitizer.suggestionValue(null, 10));
        assertNull(TextSanitizer.suggestionValue("   ", 10));
        assertNull(TextSanitizer.suggestionValue("bad\nvalue", 10));
        assertNull(TextSanitizer.suggestionValue("bad\rvalue", 10));
        assertNull(TextSanitizer.suggestionValue("bad\u0000value", 10));
        assertNull(TextSanitizer.suggestionValue("bad\tvalue", 10));
        assertEquals("Steve", TextSanitizer.suggestionValue("  Steve  ", 10));
        assertEquals("hello world", TextSanitizer.suggestionValue("hello world", 20));
        assertEquals("hello", TextSanitizer.suggestionValue("hello world", 5));
        assertEquals("abc", TextSanitizer.suggestionValue("abc", 0));
    }

    @Test
    void jsonEscapesSpecialCharacters() {
        assertEquals("\"\"", BridgeJson.quote(""));
        assertEquals("\"a\\\"b\\\\c\"", BridgeJson.quote("a\"b\\c"));
        assertEquals("\"a\\nb\\u0000\"", BridgeJson.quote("a\nb\u0000"));
        assertEquals("\"hello\"", BridgeJson.quote("hello"));
        assertEquals("{\"error\":\"bad_query\"}", BridgeJson.error("bad_query"));
        assertEquals("{\"error\":\"invalid_parameter\",\"parameter\":\"cursor\"}",
                BridgeJson.error("invalid_parameter", "cursor"));
    }
}
