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

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SuggestionFilterTest {
    @Test
    void filtersByPrefixSanitizesAndDeduplicates() {
        List<String> raw = Arrays.asList("Steve", "Alex", "steve", "St", "  Steve  ", null,
                "bad\nvalue", "   ", "x".repeat(200), "St\u0000eve");
        List<Suggestion> filtered = SuggestionFilter.completions(raw, "st", "bridgecmd", 40);
        assertEquals(List.of("Steve", "St"), filtered.stream().map(Suggestion::value).toList());
        assertEquals("Completion for /bridgecmd", filtered.get(0).detail());
        // Values are truncated to 128 code points and prefix-filtering is case-insensitive.
        List<Suggestion> upperPrefix = SuggestionFilter.completions(
                List.of("Steve", "Alex", "x".repeat(200)), "ST", "give", 40);
        assertEquals(List.of("Steve"), upperPrefix.stream().map(Suggestion::value).toList());
        List<Suggestion> longValue = SuggestionFilter.completions(List.of("x".repeat(200)), "x", "give", 40);
        assertEquals(List.of("x".repeat(128)), longValue.stream().map(Suggestion::value).toList());
    }

    @Test
    void capsResultCountAndHandlesEmptyInput() {
        List<String> many = new ArrayList<>();
        for (int i = 0; i < 100; i++) {
            many.add("item" + i);
        }
        assertEquals(40, SuggestionFilter.completions(many, "item", "give", 40).size());
        assertEquals(3, SuggestionFilter.completions(many, "", "give", 3).size());
        assertTrue(SuggestionFilter.completions(List.of(), "a", "give", 40).isEmpty());
        assertTrue(SuggestionFilter.completions(null, "a", "give", 40).isEmpty());
        assertTrue(SuggestionFilter.completions(many, "item", "give", 0).isEmpty());
        // Non-matching completions are dropped rather than fabricated.
        assertTrue(SuggestionFilter.completions(List.of("Alex"), "st", "give", 40).isEmpty());
    }
}
