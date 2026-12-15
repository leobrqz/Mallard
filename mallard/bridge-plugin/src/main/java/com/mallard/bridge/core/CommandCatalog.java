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
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** Immutable snapshot of registered commands plus suggestion metadata. */
public final class CommandCatalog {
    public static final CommandCatalog EMPTY = new CommandCatalog(List.of(), Map.of());

    private final List<CommandDef> commands;
    private final Map<String, String> detailByLabel;

    public CommandCatalog(List<CommandDef> commands, Map<String, String> detailByLabel) {
        this.commands = List.copyOf(commands == null ? List.of() : commands);
        Map<String, String> copy = new LinkedHashMap<>();
        if (detailByLabel != null) {
            for (Map.Entry<String, String> entry : detailByLabel.entrySet()) {
                if (entry.getKey() != null) {
                    copy.put(entry.getKey().toLowerCase(Locale.ROOT), entry.getValue() == null ? "" : entry.getValue());
                }
            }
        }
        this.detailByLabel = Map.copyOf(copy);
    }

    public List<CommandDef> commands() {
        return commands;
    }

    public boolean hasLabel(String label) {
        return label != null && detailByLabel.containsKey(label.toLowerCase(Locale.ROOT));
    }

    /** Case-insensitive prefix suggestions over registered labels (primary names and safe aliases). */
    public List<Suggestion> suggestNames(String prefix, int limit) {
        if (limit <= 0) {
            return List.of();
        }
        String lowered = prefix == null ? "" : prefix.toLowerCase(Locale.ROOT);
        List<String> matches = new ArrayList<>();
        for (CommandDef command : commands) {
            if (command.name().toLowerCase(Locale.ROOT).startsWith(lowered)) {
                matches.add(command.name());
            }
        }
        matches.sort((left, right) -> {
            boolean leftExact = left.equalsIgnoreCase(lowered);
            boolean rightExact = right.equalsIgnoreCase(lowered);
            if (leftExact != rightExact) {
                return leftExact ? -1 : 1;
            }
            return CharSequence.compare(left, right);
        });
        List<Suggestion> suggestions = new ArrayList<>();
        for (String label : matches) {
            if (suggestions.size() >= limit) {
                break;
            }
            String detail = detailByLabel.getOrDefault(label.toLowerCase(Locale.ROOT), "");
            suggestions.add(new Suggestion(label, detail));
        }
        return List.copyOf(suggestions);
    }
}
