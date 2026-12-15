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
import static org.junit.jupiter.api.Assertions.assertTrue;

class UsageParserTest {
    @Test
    void parsesRequiredAndOptionalPlaceholdersFromUsage() {
        List<CommandArg> args = UsageParser.parseArgs("/give <targets> <item> [count]", "give", 8);
        assertEquals(List.of(
                new CommandArg("targets", true),
                new CommandArg("item", true),
                new CommandArg("count", false)), args);
    }

    @Test
    void ignoresDefaultCommandTemplateAndComplexPlaceholders() {
        assertTrue(UsageParser.parseArgs("/<command>", "mycmd", 8).isEmpty());
        assertTrue(UsageParser.parseArgs("/foo <a|b> [not a name] <ok_arg>", "foo", 8)
                .equals(List.of(new CommandArg("ok_arg", true))));
        assertTrue(UsageParser.parseArgs(null, "foo", 8).isEmpty());
        assertTrue(UsageParser.parseArgs("/foo <unclosed", "foo", 8).isEmpty());
        // Placeholder equal to the command's primary name is ignored.
        assertTrue(UsageParser.parseArgs("/foo <foo>", "foo", 8).isEmpty());
    }

    @Test
    void capsArgumentCount() {
        StringBuilder usage = new StringBuilder("/cmd");
        for (int i = 0; i < 20; i++) {
            usage.append(" <arg").append(i).append(">");
        }
        List<CommandArg> args = UsageParser.parseArgs(usage.toString(), "cmd", 8);
        assertEquals(8, args.size());
        assertEquals("arg7", args.get(7).name());
    }

    @Test
    void normalizesSyntaxForPrimaryAndAlias() {
        assertEquals("/give <item>", UsageParser.parseSyntax("/give <item>", "give", "give", 160));
        assertEquals("/g <item>", UsageParser.parseSyntax("/give <item>", "g", "give", 160));
        assertEquals("/g", UsageParser.parseSyntax("/give", "g", "give", 160));
        assertEquals("/g <item>", UsageParser.parseSyntax("give <item>", "g", "give", 160));
        assertEquals("/g <item>", UsageParser.parseSyntax("<item>", "g", "give", 160));
        assertEquals("/g", UsageParser.parseSyntax(null, "g", "give", 160));
        assertEquals("/g", UsageParser.parseSyntax("   ", "g", "give", 160));
        assertEquals("/g <item>", UsageParser.parseSyntax("  /give\n<item>  ", "g", "give", 160));
        assertEquals("/g", UsageParser.parseSyntax("/<command>", "g", "give", 160));
        assertEquals("/template", UsageParser.parseSyntax("/<COMMAND>", "template", "template", 160));
        // Existing prefix that is not the primary command name is preserved.
        assertEquals("/minecraft:give <item>", UsageParser.parseSyntax("/minecraft:give <item>", "g", "give", 160));
        // Output is capped.
        String longSyntax = UsageParser.parseSyntax("/g " + "a".repeat(500), "g", "give", 20);
        assertEquals("/g " + "a".repeat(17), longSyntax);
    }
}
