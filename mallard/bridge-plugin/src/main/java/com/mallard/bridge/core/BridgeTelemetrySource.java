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

/** Read-only server telemetry source consumed by the loopback HTTP server. */
public interface BridgeTelemetrySource {
    /**
     * Capture a telemetry snapshot, or return {@code null} when it cannot be
     * collected promptly (for example the server thread is stalled). Must not
     * execute game commands or modify server state.
     */
    TelemetrySnapshot snapshot();
}
