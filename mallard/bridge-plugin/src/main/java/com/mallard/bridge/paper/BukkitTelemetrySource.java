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

import com.mallard.bridge.core.BridgeTelemetrySource;
import com.mallard.bridge.core.TelemetrySnapshot;
import org.bukkit.Bukkit;
import org.bukkit.World;
import org.bukkit.entity.Player;
import org.bukkit.plugin.Plugin;

import java.lang.management.GarbageCollectorMXBean;
import java.lang.management.ManagementFactory;
import java.lang.management.RuntimeMXBean;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * Captures Paper/Bukkit telemetry on the primary server thread with a hard
 * timeout so HTTP worker threads never block on a stalled server thread.
 */
public final class BukkitTelemetrySource implements BridgeTelemetrySource {
    private static final int MAX_PLAYERS = 200;
    private static final int MAX_WORLDS = 50;

    private final Plugin plugin;
    private final long timeoutMs;

    public BukkitTelemetrySource(Plugin plugin, long timeoutMs) {
        this.plugin = plugin;
        this.timeoutMs = Math.max(25L, Math.min(timeoutMs, 1500L));
    }

    @Override
    public TelemetrySnapshot snapshot() {
        if (plugin == null || !plugin.isEnabled()) {
            return null;
        }
        if (Bukkit.isPrimaryThread()) {
            try {
                return capture();
            } catch (Throwable t) {
                return null;
            }
        }
        CompletableFuture<TelemetrySnapshot> future = new CompletableFuture<>();
        try {
            Bukkit.getScheduler().runTask(plugin, () -> {
                if (future.isDone()) {
                    return;
                }
                try {
                    future.complete(capture());
                } catch (Throwable t) {
                    future.complete(null);
                }
            });
        } catch (Throwable t) {
            return null;
        }
        try {
            return future.get(timeoutMs, TimeUnit.MILLISECONDS);
        } catch (TimeoutException e) {
            future.cancel(false);
            return null;
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return null;
        } catch (Exception e) {
            return null;
        }
    }

    private static TelemetrySnapshot capture() {
        long now = System.currentTimeMillis();
        double[] rawTps = Bukkit.getTPS();
        List<Double> tps = new ArrayList<>(3);
        if (rawTps != null) {
            for (int i = 0; i < Math.min(3, rawTps.length); i++) {
                double value = rawTps[i];
                if (Double.isFinite(value)) {
                    tps.add(Math.round(Math.max(0.0, Math.min(20.0, value)) * 1000.0) / 1000.0);
                }
            }
        }
        double rawMspt = Bukkit.getAverageTickTime();
        Double mspt = Double.isFinite(rawMspt)
                ? Math.round(Math.max(0.0, Math.min(60000.0, rawMspt)) * 100.0) / 100.0
                : null;

        Runtime runtime = Runtime.getRuntime();
        long used = Math.max(0L, runtime.totalMemory() - runtime.freeMemory());
        long total = Math.max(0L, runtime.totalMemory());
        long max = Math.max(0L, runtime.maxMemory());
        List<TelemetrySnapshot.GcStats> gc = new ArrayList<>();
        try {
            for (GarbageCollectorMXBean bean : ManagementFactory.getGarbageCollectorMXBeans()) {
                if (gc.size() >= 8) {
                    break;
                }
                long count = Math.max(-1L, bean.getCollectionCount());
                long time = Math.max(-1L, bean.getCollectionTime());
                String name = bean.getName() == null ? "GC" : bean.getName();
                gc.add(new TelemetrySnapshot.GcStats(name.length() > 80 ? name.substring(0, 80) : name, count, time));
            }
        } catch (Throwable ignored) {
            // GC beans are optional telemetry.
        }
        long uptime = 0L;
        try {
            RuntimeMXBean runtimeBean = ManagementFactory.getRuntimeMXBean();
            uptime = Math.max(0L, runtimeBean.getUptime());
        } catch (Throwable ignored) {
            uptime = 0L;
        }

        List<TelemetrySnapshot.PlayerInfo> players = new ArrayList<>();
        try {
            int count = 0;
            for (Player player : Bukkit.getOnlinePlayers()) {
                if (count >= MAX_PLAYERS) {
                    break;
                }
                String name = player.getName();
                if (name == null || name.isBlank()) {
                    continue;
                }
                String world = "";
                try {
                    world = player.getWorld() == null ? "" : player.getWorld().getName();
                } catch (Throwable ignored) {
                    world = "";
                }
                int ping = 0;
                try {
                    ping = Math.max(0, Math.min(60000, player.getPing()));
                } catch (Throwable ignored) {
                    ping = 0;
                }
                players.add(new TelemetrySnapshot.PlayerInfo(name, ping, world == null ? "" : world));
                count++;
            }
        } catch (Throwable ignored) {
            // Player telemetry is optional; worlds still report.
        }

        List<TelemetrySnapshot.WorldInfo> worlds = new ArrayList<>();
        try {
            for (World world : Bukkit.getWorlds()) {
                if (world == null || worlds.size() >= MAX_WORLDS) {
                    break;
                }
                String name = world.getName() == null ? "world" : world.getName();
                int worldPlayers = 0;
                int entities = 0;
                int chunks = 0;
                try {
                    worldPlayers = world.getPlayers().size();
                } catch (Throwable ignored) {
                    worldPlayers = 0;
                }
                try {
                    entities = world.getEntities().size();
                } catch (Throwable ignored) {
                    entities = 0;
                }
                try {
                    chunks = world.getLoadedChunks().length;
                } catch (Throwable ignored) {
                    chunks = 0;
                }
                worlds.add(new TelemetrySnapshot.WorldInfo(name, worldPlayers, entities, chunks));
            }
        } catch (Throwable ignored) {
            // World telemetry is optional.
        }
        return new TelemetrySnapshot(
                now,
                tps,
                mspt,
                new TelemetrySnapshot.JvmStats(used, total, max, uptime, gc),
                players,
                worlds);
    }
}
