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

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;

class CompletionLineTest {
    @Test
    void parsesCurrentTokenAndCompletedTokens() {
        CompletionLine empty = CompletionLine.parse("");
        assertEquals(List.of(), empty.completedTokens());
        assertEquals("", empty.partial());
        assertEquals(0, empty.tokenIndex());

        CompletionLine spaces = CompletionLine.parse("   ");
        assertEquals(List.of(), spaces.completedTokens());
        assertEquals("", spaces.partial());

        CompletionLine first = CompletionLine.parse("ga");
        assertEquals(List.of(), first.completedTokens());
        assertEquals("ga", first.partial());
        assertEquals(0, first.tokenIndex());

        CompletionLine leading = CompletionLine.parse("  ga");
        assertEquals(List.of(), leading.completedTokens());
        assertEquals("ga", leading.partial());

        CompletionLine afterSpace = CompletionLine.parse("bridgecmd ");
        assertEquals(List.of("bridgecmd"), afterSpace.completedTokens());
        assertEquals("", afterSpace.partial());
        assertEquals(1, afterSpace.tokenIndex());

        CompletionLine argPrefix = CompletionLine.parse("bridgecmd St");
        assertEquals(List.of("bridgecmd"), argPrefix.completedTokens());
        assertEquals("St", argPrefix.partial());
        assertEquals(1, argPrefix.tokenIndex());

        CompletionLine secondArg = CompletionLine.parse("give Steve st");
        assertEquals(List.of("give", "Steve"), secondArg.completedTokens());
        assertEquals("st", secondArg.partial());
        assertEquals(2, secondArg.tokenIndex());

        CompletionLine tabs = CompletionLine.parse("give\tSteve\t");
        assertEquals(List.of("give", "Steve"), tabs.completedTokens());
        assertEquals("", tabs.partial());
        assertEquals(2, tabs.tokenIndex());

        CompletionLine trailingMultiSpace = CompletionLine.parse("give   ");
        assertEquals(List.of("give"), trailingMultiSpace.completedTokens());
        assertEquals("", trailingMultiSpace.partial());
    }
}
