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
import java.util.Collection;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Turns real command-map registrations into a deterministic, sanitized,
 * capped command catalog. Only plain console labels (letters, digits, '_' and
 * '-') are kept; namespaced keys such as {@code minecraft:give} and unsafe
 * aliases containing punctuation are ignored. Primary names are listed before
 * aliases, then alphabetically.
 */
public final class CatalogAssembler {
    public static final int DEFAULT_MAX_COMMANDS = 300;
    public static final int DEFAULT_MAX_ARGS = 8;
    private static final Pattern LABEL = Pattern.compile("[a-z0-9_-]{1,64}");
    private static final Comparator<RawCommand> BY_LABEL = Comparator.comparing(RawCommand::label);

    private CatalogAssembler() {
    }

    public static CommandCatalog assemble(Collection<RawCommand> raw) {
        return assemble(raw, DEFAULT_MAX_COMMANDS);
    }

    public static CommandCatalog assemble(Collection<RawCommand> raw, int maxCommands) {
        if (raw == null || raw.isEmpty() || maxCommands <= 0) {
            return CommandCatalog.EMPTY;
        }
        List<RawCommand> sorted = new ArrayList<>();
        for (RawCommand item : raw) {
            if (item == null || item.label() == null || item.primaryName() == null) {
                continue;
            }
            String label = item.label().trim().toLowerCase(Locale.ROOT);
            String primary = item.primaryName().trim().toLowerCase(Locale.ROOT);
            if (!LABEL.matcher(label).matches() || !LABEL.matcher(primary).matches()) {
                continue;
            }
            sorted.add(new RawCommand(label, primary, item.description(), item.usage()));
        }
        sorted.sort(BY_LABEL);

        Map<String, RawCommand> deduped = new HashMap<>();
        for (RawCommand item : sorted) {
            RawCommand existing = deduped.get(item.label());
            boolean itemIsPrimary = item.label().equals(item.primaryName());
            boolean existingIsPrimary = existing != null && existing.label().equals(existing.primaryName());
            if (existing == null || (itemIsPrimary && !existingIsPrimary)) {
                deduped.put(item.label(), item);
            }
        }
        if (deduped.isEmpty()) {
            return CommandCatalog.EMPTY;
        }

        List<RawCommand> primaries = new ArrayList<>();
        List<RawCommand> aliases = new ArrayList<>();
        for (RawCommand item : deduped.values()) {
            if (item.label().equals(item.primaryName())) {
                primaries.add(item);
            } else {
                aliases.add(item);
            }
        }
        primaries.sort(BY_LABEL);
        aliases.sort(BY_LABEL);

        List<CommandDef> commands = new ArrayList<>();
        Map<String, String> details = new LinkedHashMap<>();
        int remaining = maxCommands;
        for (List<RawCommand> group : List.of(primaries, aliases)) {
            for (RawCommand item : group) {
                if (remaining <= 0) {
                    break;
                }
                boolean isAlias = !item.label().equals(item.primaryName());
                String syntax = UsageParser.parseSyntax(item.usage(), item.label(), item.primaryName(), 160);
                List<CommandArg> args = UsageParser.parseArgs(item.usage(), item.primaryName(), DEFAULT_MAX_ARGS);
                String description = TextSanitizer.singleLine(item.description(), 200);
                String summary;
                String detail;
                if (isAlias) {
                    String base = "Alias for /" + item.primaryName();
                    summary = description.isEmpty() ? base : base + " — " + description;
                    detail = base;
                } else {
                    summary = description.isEmpty() ? "Registered Bukkit/Paper command" : description;
                    detail = syntax;
                }
                summary = TextSanitizer.singleLine(summary, 240);
                detail = TextSanitizer.singleLine(detail, 200);
                commands.add(new CommandDef(item.label(), syntax, summary, args));
                details.put(item.label(), detail);
                remaining--;
            }
        }
        return new CommandCatalog(commands, details);
    }
}
