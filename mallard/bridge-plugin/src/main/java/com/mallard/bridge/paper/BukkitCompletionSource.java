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
import com.mallard.bridge.core.SuggestionFilter;
import com.mojang.brigadier.CommandDispatcher;
import com.mojang.brigadier.ParseResults;
import com.mojang.brigadier.StringReader;
import com.mojang.brigadier.suggestion.Suggestions;
import org.bukkit.Bukkit;
import org.bukkit.command.Command;
import org.bukkit.command.CommandMap;
import org.bukkit.plugin.Plugin;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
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

    private final Plugin plugin;
    private final long tabCompleteTimeoutMs;
    private final boolean argumentCompletions;
    private volatile CommandCatalog snapshot = CommandCatalog.EMPTY;
    private volatile int lastLoggedSize = -1;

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
            List<RawCommand> raw = new ArrayList<>(known == null ? 0 : known.size());
            if (known != null) for (Map.Entry<String, Command> entry : known.entrySet()) {
                String key = entry.getKey();
                Command command = entry.getValue();
                if (key == null || command == null) {
                    continue;
                }
                // Paper 1.21 registers many Brigadier-backed commands only under
                // namespaced keys (minecraft:gamemode, bukkit:reload, ...).
                // Console users type the plain suffix, so expose that label.
                String label = key;
                int colon = label.indexOf(':');
                if (colon >= 0) {
                    label = label.substring(label.lastIndexOf(':') + 1);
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
                int primaryColon = primary.indexOf(':');
                if (primaryColon >= 0) {
                    primary = primary.substring(primary.lastIndexOf(':') + 1);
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
                raw.add(new RawCommand(label, primary, description, usage));
            }
            int bukkitEntries = raw.size();
            snapshot = CatalogAssembler.assemble(raw);
            int size = snapshot.commands().size();
            if (size != lastLoggedSize) {
                lastLoggedSize = size;
                plugin.getLogger().info("Mallard Bridge command catalog refreshed: " + size
                        + " labels from " + bukkitEntries + " registry entries");
            }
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
        if (raw.isEmpty()) {
            raw = completeBrigadierOnMainThread(beforeCursor);
        }
        return SuggestionFilter.completions(raw, prefix, label, MAX_SUGGESTIONS);
    }

    private static Object serverCommandDispatcher() throws Exception {
        Object craftServer = Bukkit.getServer();
        Object nmsServer = craftServer.getClass().getMethod("getServer").invoke(craftServer);
        Object commands = nmsServer.getClass().getMethod("getCommands").invoke(nmsServer);
        return commands.getClass().getMethod("getDispatcher").invoke(commands);
    }

    private static Object consoleCommandSourceStack() throws Exception {
        Object craftServer = Bukkit.getServer();
        Object nmsServer = craftServer.getClass().getMethod("getServer").invoke(craftServer);
        return nmsServer.getClass().getMethod("createCommandSourceStack").invoke(nmsServer);
    }

    private List<String> completeBrigadierOnMainThread(String line) {
        if (!plugin.isEnabled()) {
            return List.of();
        }
        if (Bukkit.isPrimaryThread()) {
            try {
                return runBrigadierCompletion(line);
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
                    future.complete(runBrigadierCompletion(line));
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

    @SuppressWarnings({"unchecked", "rawtypes"})
    private static List<String> runBrigadierCompletion(String line) throws Exception {
        Object dispatcherObj = serverCommandDispatcher();
        if (!(dispatcherObj instanceof CommandDispatcher dispatcher)) {
            return List.of();
        }
        Object source = consoleCommandSourceStack();
        ParseResults parsed = dispatcher.parse(new StringReader(line), source);
        java.util.concurrent.CompletableFuture<?> future =
                dispatcher.getCompletionSuggestions(parsed, line.length());
        Suggestions suggestions = (Suggestions) future.get();
        List<String> out = new ArrayList<>();
        for (com.mojang.brigadier.suggestion.Suggestion suggestion : suggestions.getList()) {
            out.add(suggestion.getText());
        }
        return out;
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
            // Registered only under a namespaced key (e.g. minecraft:gamemode).
            for (Map.Entry<String, Command> entry : known.entrySet()) {
                String key = entry.getKey();
                Command candidate = entry.getValue();
                if (key == null || candidate == null) {
                    continue;
                }
                int colon = key.indexOf(':');
                String plainKey = colon >= 0 ? key.substring(key.lastIndexOf(':') + 1) : key;
                String name;
                try {
                    name = candidate.getName();
                } catch (Throwable ignored) {
                    continue;
                }
                if (name == null) {
                    continue;
                }
                int nameColon = name.indexOf(':');
                if (nameColon >= 0) {
                    name = name.substring(name.lastIndexOf(':') + 1);
                }
                if (plainKey.equalsIgnoreCase(label) || name.equalsIgnoreCase(label)) {
                    command = candidate;
                    break;
                }
            }
        }
        if (command == null) {
            return List.of();
        }
        List<String> completed = command.tabComplete(Bukkit.getConsoleSender(), label, args.toArray(new String[0]));
        return completed == null ? List.of() : new ArrayList<>(completed);
    }
}
