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
package com.mallard.bridge.paper;

import com.mallard.bridge.core.BridgeCompletionSource;
import com.mallard.bridge.core.CatalogAssembler;
import com.mallard.bridge.core.CommandCatalog;
import com.mallard.bridge.core.CommandDef;
import com.mallard.bridge.core.CompletionLine;
import com.mallard.bridge.core.RawCommand;
import com.mallard.bridge.core.SuggestRequest;
import com.mallard.bridge.core.Suggestion;
import com.mallard.bridge.core.TextSanitizer;
import org.bukkit.Bukkit;
import org.bukkit.command.Command;
import org.bukkit.command.CommandMap;
import org.bukkit.plugin.Plugin;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.logging.Level;

/**
 * Paper/Bukkit-backed completion source.
 *
 * <p>Command names and aliases come from an immutable snapshot of the real
 * {@link CommandMap#getKnownCommands()} registry, refreshed on the main thread.
 * Name suggestions are answered entirely off the main thread from that
 * snapshot. Argument suggestions optionally dispatch the registered
 * {@link Command#tabComplete} / {@code TabCompleter} implementation on the main
 * thread with the console sender, waiting at most a short configured timeout;
 * a stalled server thread yields an empty argument list rather than blocking
 * the HTTP worker. No command is ever executed and no player is impersonated.
 * The Mallard {@code user_id} is a Mallard backend id, not a Minecraft
 * identity, so suggestions are not permission-filtered per Mallard user.</p>
 */
public final class BukkitCompletionSource implements BridgeCompletionSource {
    public static final int MAX_SUGGESTIONS = 40;
    private static final int MAX_INSPECTED_COMPLETIONS = 200;

    private final Plugin plugin;
    private final long tabCompleteTimeoutMs;
    private final boolean argumentCompletions;
    private volatile CommandCatalog snapshot = CommandCatalog.EMPTY;

    public BukkitCompletionSource(Plugin plugin, long tabCompleteTimeoutMs, boolean argumentCompletions) {
        this.plugin = plugin;
        this.tabCompleteTimeoutMs = Math.max(25L, Math.min(tabCompleteTimeoutMs, 2000L));
        this.argumentCompletions = argumentCompletions;
    }

    /** Rebuilds the immutable command snapshot. Must be called on the main server thread. */
    public void refreshSnapshot() {
        try {
            CommandMap commandMap = Bukkit.getServer().getCommandMap();
            if (commandMap == null) {
                snapshot = CommandCatalog.EMPTY;
                return;
            }
            Map<String, Command> known = commandMap.getKnownCommands();
            if (known == null || known.isEmpty()) {
                snapshot = CommandCatalog.EMPTY;
                return;
            }
            List<RawCommand> raw = new ArrayList<>(known.size());
            for (Map.Entry<String, Command> entry : known.entrySet()) {
                String key = entry.getKey();
                Command command = entry.getValue();
                if (key == null || command == null) {
                    continue;
                }
                if (key.indexOf(':') >= 0) {
                    // Namespaced keys (minecraft:give, bukkit:reload, plugin:cmd) are not plain console labels.
                    continue;
                }
                String primary;
                String description;
                String usage;
                try {
                    primary = command.getName();
                } catch (Throwable ignored) {
                    continue;
                }
                if (primary == null) {
                    continue;
                }
                try {
                    description = command.getDescription();
                } catch (Throwable ignored) {
                    description = null;
                }
                try {
                    usage = command.getUsage();
                } catch (Throwable ignored) {
                    usage = null;
                }
                raw.add(new RawCommand(key, primary, description, usage));
            }
            snapshot = CatalogAssembler.assemble(raw);
        } catch (Throwable t) {
            plugin.getLogger().log(Level.WARNING,
                    "Mallard Bridge could not refresh command catalog (" + t.getClass().getSimpleName() + ")");
        }
    }

    public int catalogSize() {
        return snapshot.commands().size();
    }

    @Override
    public List<CommandDef> catalog() {
        return snapshot.commands();
    }

    @Override
    public List<Suggestion> suggest(SuggestRequest request) {
        CommandCatalog current = snapshot;
        String beforeCursor = request.line().substring(0, request.cursor());
        CompletionLine parsed = CompletionLine.parse(beforeCursor);
        if (parsed.tokenIndex() == 0) {
            String prefix = parsed.partial();
            if (prefix.startsWith("/")) {
                prefix = prefix.substring(1);
            }
            return current.suggestNames(prefix, MAX_SUGGESTIONS);
        }
        if (!argumentCompletions) {
            return List.of();
        }
        String label = parsed.completedTokens().get(0);
        if (label.startsWith("/")) {
            label = label.substring(1);
        }
        label = label.toLowerCase(Locale.ROOT);
        if (!current.hasLabel(label)) {
            return List.of();
        }
        List<String> args = new ArrayList<>();
        for (int i = 1; i < parsed.completedTokens().size(); i++) {
            args.add(parsed.completedTokens().get(i));
        }
        String prefix = parsed.partial();
        args.add(prefix);
        List<String> raw = completeOnMainThread(label, args);
        return filterCompletions(raw, prefix, label);
    }

    private List<String> completeOnMainThread(String label, List<String> args) {
        if (!plugin.isEnabled()) {
            return List.of();
        }
        if (Bukkit.isPrimaryThread()) {
            try {
                return runCompletion(label, args);
            } catch (Throwable t) {
                return List.of();
            }
        }
        CompletableFuture<List<String>> future = new CompletableFuture<>();
        try {
            Bukkit.getScheduler().runTask(plugin, () -> {
                if (future.isDone()) {
                    return;
                }
                try {
                    future.complete(runCompletion(label, args));
                } catch (Throwable t) {
                    future.complete(List.of());
                }
            });
        } catch (Throwable t) {
            return List.of();
        }
        try {
            return future.get(tabCompleteTimeoutMs, TimeUnit.MILLISECONDS);
        } catch (TimeoutException e) {
            future.cancel(false);
            return List.of();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return List.of();
        } catch (Exception e) {
            return List.of();
        }
    }

    private static List<String> runCompletion(String label, List<String> args) {
        CommandMap commandMap = Bukkit.getServer().getCommandMap();
        if (commandMap == null) {
            return List.of();
        }
        Map<String, Command> known = commandMap.getKnownCommands();
        if (known == null) {
            return List.of();
        }
        Command command = known.get(label);
        if (command == null) {
            return List.of();
        }
        List<String> completed = command.tabComplete(Bukkit.getConsoleSender(), label, args.toArray(new String[0]));
        return completed == null ? List.of() : new ArrayList<>(completed);
    }

    private static List<Suggestion> filterCompletions(List<String> raw, String prefix, String label) {
        if (raw == null || raw.isEmpty()) {
            return List.of();
        }
        String lowerPrefix = prefix.toLowerCase(Locale.ROOT);
        String detail = TextSanitizer.singleLine("Completion for /" + label, 200);
        List<Suggestion> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        int inspected = 0;
        for (String item : raw) {
            if (item == null) {
                continue;
            }
            if (++inspected > MAX_INSPECTED_COMPLETIONS) {
                break;
            }
            String value = TextSanitizer.suggestionValue(item, 128);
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
            if (out.size() >= MAX_SUGGESTIONS) {
                break;
            }
        }
        return out;
    }
}
