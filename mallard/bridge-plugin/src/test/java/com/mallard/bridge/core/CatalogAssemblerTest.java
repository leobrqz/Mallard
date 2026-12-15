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
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CatalogAssemblerTest {
    @Test
    void buildsPrimariesAndSafeAliasesFromRealRegistrations() {
        List<RawCommand> raw = List.of(
                new RawCommand("give", "give", "Give items to players.", "/give <targets> <item> [count]"),
                new RawCommand("g", "give", "Give items to players.", "/give <targets> <item> [count]"),
                new RawCommand("tp", "teleport", null, "/teleport <destination>"),
                new RawCommand("teleport", "teleport", "Teleport a player.", "/teleport <destination>"),
                new RawCommand("minecraft:give", "give", "namespaced key ignored", "/give <targets> <item> [count]"),
                new RawCommand("bukkit:reload", "reload", "namespaced key ignored", "/reload"),
                new RawCommand("?", "help", "unsafe alias ignored", "/help"),
                new RawCommand("bad alias", "help", "unsafe label ignored", "/help"));
        CommandCatalog catalog = CatalogAssembler.assemble(raw);
        List<String> names = catalog.commands().stream().map(CommandDef::name).toList();
        assertEquals(List.of("give", "teleport", "g", "tp"), names);

        CommandDef give = catalog.commands().get(0);
        assertEquals("/give <targets> <item> [count]", give.syntax());
        assertEquals("Give items to players.", give.summary());
        assertEquals(List.of(new CommandArg("targets", true), new CommandArg("item", true),
                new CommandArg("count", false)), give.args());

        CommandDef alias = catalog.commands().get(2);
        assertEquals("g", alias.name());
        assertEquals("/g <targets> <item> [count]", alias.syntax());
        assertEquals("Alias for /give — Give items to players.", alias.summary());
        assertEquals(give.args(), alias.args());

        CommandDef tpAlias = catalog.commands().get(3);
        assertEquals("/tp <destination>", tpAlias.syntax());
        assertEquals("Alias for /teleport", tpAlias.summary());

        assertTrue(catalog.hasLabel("give"));
        assertTrue(catalog.hasLabel("g"));
        assertFalse(catalog.hasLabel("minecraft:give"));
        assertFalse(catalog.hasLabel("?"));
        assertFalse(catalog.hasLabel("unknown"));
    }

    @Test
    void appliesDefaultsAndSingleLineSanitization() {
        List<RawCommand> raw = List.of(
                new RawCommand("weird", "weird", "Line one\r\nLine\ttwo\u0000", "/weird <a>\n<b>"),
                new RawCommand("plain", "plain", null, null),
                new RawCommand("template", "template", "", "/<command>"));
        CommandCatalog catalog = CatalogAssembler.assemble(raw);
        assertEquals(3, catalog.commands().size());

        CommandDef plain = catalog.commands().get(0);
        assertEquals("/plain", plain.syntax());
        assertEquals("Registered Bukkit/Paper command", plain.summary());

        CommandDef template = catalog.commands().get(1);
        assertEquals("/template", template.syntax());
        assertEquals("Registered Bukkit/Paper command", template.summary());
        assertTrue(template.args().isEmpty());

        CommandDef weird = catalog.commands().get(2);
        assertEquals("weird", weird.name());
        assertEquals("/weird <a> <b>", weird.syntax());
        assertEquals("Line one Line two", weird.summary());
        assertEquals(List.of(new CommandArg("a", true), new CommandArg("b", true)), weird.args());
    }

    @Test
    void capsCatalogPrimariesFirstAndDeduplicates() {
        List<RawCommand> raw = new ArrayList<>();
        for (int i = 0; i < 10; i++) {
            raw.add(new RawCommand("cmd" + i, "cmd" + i, "d" + i, "/cmd" + i));
            raw.add(new RawCommand("a" + i, "cmd" + i, "d" + i, "/cmd" + i));
        }
        raw.add(new RawCommand("cmd0", "cmd0", "duplicate", "/duplicate"));
        raw.add(new RawCommand("cmd0", "other", "ambiguous alias", "/other"));
        CommandCatalog catalog = CatalogAssembler.assemble(raw, 7);
        assertEquals(7, catalog.commands().size());
        // All primaries come before aliases, then only the first aliases fit.
        for (int i = 0; i < 7; i++) {
            assertEquals("cmd" + i, catalog.commands().get(i).name());
            assertEquals("d" + i, catalog.commands().get(i).summary());
        }
        assertTrue(catalog.suggestNames("a", 20).isEmpty());

        CommandCatalog withAliases = CatalogAssembler.assemble(raw, 15);
        assertEquals(15, withAliases.commands().size());
        assertEquals(List.of("cmd0", "cmd1", "cmd2", "cmd3", "cmd4", "cmd5", "cmd6", "cmd7", "cmd8", "cmd9",
                        "a0", "a1", "a2", "a3", "a4"),
                withAliases.commands().stream().map(CommandDef::name).toList());
    }

    @Test
    void emptyAndInvalidInputsProduceEmptyCatalog() {
        assertEquals(0, CatalogAssembler.assemble(null).commands().size());
        assertEquals(0, CatalogAssembler.assemble(List.of()).commands().size());
        assertEquals(0, CatalogAssembler.assemble(List.of(
                new RawCommand("bad name", "bad name", "x", "/x"),
                new RawCommand("", "give", "x", "/x"),
                new RawCommand(null, "give", "x", "/x")
        )).commands().size());
        assertEquals(0, CatalogAssembler.assemble(List.of(
                new RawCommand("give", "give", "x", "/give")), 0).commands().size());
    }

    @Test
    void suggestNamesMatchesPrefixesCaseInsensitivelyWithExactFirst() {
        List<RawCommand> raw = List.of(
                new RawCommand("gamemode", "gamemode", "Set game mode", "/gamemode <mode>"),
                new RawCommand("gamerule", "gamerule", "Rule", "/gamerule <rule>"),
                new RawCommand("give", "give", "Give", "/give <item>"),
                new RawCommand("gm", "gamemode", "Set game mode", "/gamemode <mode>"),
                new RawCommand("tp", "teleport", "Teleport", "/teleport <target>"));
        CommandCatalog catalog = CatalogAssembler.assemble(raw);

        List<Suggestion> g = catalog.suggestNames("G", 10);
        assertEquals(List.of("gamemode", "gamerule", "give", "gm"),
                g.stream().map(Suggestion::value).toList());
        assertEquals("/gamemode <mode>", g.get(0).detail());
        assertEquals("Alias for /gamemode", g.get(3).detail());

        List<Suggestion> exact = catalog.suggestNames("give", 10);
        assertEquals(List.of("give"), exact.stream().map(Suggestion::value).toList());

        List<Suggestion> limited = catalog.suggestNames("g", 2);
        assertEquals(List.of("gamemode", "gamerule"), limited.stream().map(Suggestion::value).toList());

        // Only the alias "tp" is registered for /teleport in this fixture.
        assertEquals(List.of("tp"), catalog.suggestNames("T", 10).stream().map(Suggestion::value).toList());
        assertEquals(List.of("tp"), catalog.suggestNames("TP", 10).stream().map(Suggestion::value).toList());
        assertTrue(catalog.suggestNames("zzz", 10).isEmpty());
        assertTrue(catalog.suggestNames("g", 0).isEmpty());
        assertEquals(5, catalog.suggestNames("", 10).size());
    }
}
