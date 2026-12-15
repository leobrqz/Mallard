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

/**
 * Read-only completion data source consumed by the loopback HTTP server.
 * Implementations must never execute a command.
 */
public interface BridgeCompletionSource {
    /** Registered commands (and safe aliases) currently known to the server. */
    List<CommandDef> catalog();

    /** Suggestions for the current token; the HTTP layer validates and caps the result. */
    List<Suggestion> suggest(SuggestRequest request);
}
