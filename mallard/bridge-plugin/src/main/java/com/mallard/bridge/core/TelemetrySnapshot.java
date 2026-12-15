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

import java.util.List;

/** Read-only Paper telemetry snapshot (TPS, MSPT, JVM, players and worlds). */
public record TelemetrySnapshot(
        long capturedAtEpochMs,
        List<Double> tps,
        Double mspt,
        JvmStats jvm,
        List<PlayerInfo> players,
        List<WorldInfo> worlds) {

    public record JvmStats(
            long usedBytes,
            long totalBytes,
            long maxBytes,
            long uptimeMs,
            List<GcStats> garbageCollectors) {
    }

    public record GcStats(String name, long count, long timeMs) {
    }

    public record PlayerInfo(String name, int pingMs, String world) {
    }

    public record WorldInfo(String name, int players, int entities, int loadedChunks) {
    }
}
