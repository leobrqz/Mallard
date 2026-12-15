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

/**
 * Raw registration label captured from the server's command map.
 *
 * @param label       plain command label usable from the console
 * @param primaryName primary name of the registered command object
 * @param description command description (may be null/blank)
 * @param usage       command usage string (may be null/blank)
 */
public record RawCommand(String label, String primaryName, String description, String usage) {
}
