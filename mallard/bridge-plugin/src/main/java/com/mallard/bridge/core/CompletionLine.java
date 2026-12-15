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
import java.util.List;

/**
 * Splits the console text before the cursor into completed whitespace-separated
 * tokens and the partial token currently being edited.
 */
public record CompletionLine(List<String> completedTokens, String partial) {
    public CompletionLine {
        completedTokens = completedTokens == null ? List.of() : List.copyOf(completedTokens);
        partial = partial == null ? "" : partial;
    }

    /** Zero-based index of the token being edited (0 = command name). */
    public int tokenIndex() {
        return completedTokens.size();
    }

    public static CompletionLine parse(String beforeCursor) {
        if (beforeCursor == null || beforeCursor.isEmpty()) {
            return new CompletionLine(List.of(), "");
        }
        List<String> completed = new ArrayList<>();
        String partial = "";
        int length = beforeCursor.length();
        int i = 0;
        while (i < length) {
            while (i < length && Character.isWhitespace(beforeCursor.charAt(i))) {
                i++;
            }
            if (i >= length) {
                partial = "";
                break;
            }
            int start = i;
            while (i < length && !Character.isWhitespace(beforeCursor.charAt(i))) {
                i++;
            }
            String token = beforeCursor.substring(start, i);
            if (i >= length) {
                partial = token;
            } else {
                completed.add(token);
            }
        }
        return new CompletionLine(completed, partial);
    }
}
