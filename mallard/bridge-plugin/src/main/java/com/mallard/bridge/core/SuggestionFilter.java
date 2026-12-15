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

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Defensive filtering of raw Bukkit {@code Command#tabComplete} results before
 * they leave the plugin: single-line values only, prefix-filtered,
 * case-insensitively de-duplicated and capped.
 */
public final class SuggestionFilter {
    private static final int MAX_INSPECTED = 200;
    private static final int MAX_VALUE_CODE_POINTS = 128;

    private SuggestionFilter() {
    }

    public static List<Suggestion> completions(List<String> raw, String prefix, String label, int maxSuggestions) {
        if (raw == null || raw.isEmpty() || maxSuggestions <= 0) {
            return List.of();
        }
        String lowerPrefix = prefix == null ? "" : prefix.toLowerCase(Locale.ROOT);
        String safeLabel = label == null ? "" : label;
        String detail = TextSanitizer.singleLine("Completion for /" + safeLabel, 200);
        List<Suggestion> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        int inspected = 0;
        for (String item : raw) {
            if (item == null) {
                continue;
            }
            if (++inspected > MAX_INSPECTED) {
                break;
            }
            String value = TextSanitizer.suggestionValue(item, MAX_VALUE_CODE_POINTS);
            if (value == null) {
                continue;
            }
            if (!lowerPrefix.isEmpty() && !value.toLowerCase(Locale.ROOT).startsWith(lowerPrefix)) {
                continue;
            }
            if (!seen.add(value.toLowerCase(Locale.ROOT))) {
                continue;
            }
            out.add(new Suggestion(value, detail));
            if (out.size() >= maxSuggestions) {
                break;
            }
        }
        return List.copyOf(out);
    }
}
