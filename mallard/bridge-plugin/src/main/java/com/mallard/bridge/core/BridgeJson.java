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

/** Minimal dependency-free JSON writer for the loopback protocol (v1). */
public final class BridgeJson {
    private BridgeJson() {
    }

    public static String health() {
        return "{\"status\":\"ok\",\"version\":\"1\"}";
    }

    public static String error(String code) {
        return "{\"error\":" + quote(code) + "}";
    }

    public static String error(String code, String parameter) {
        if (parameter == null || parameter.isEmpty()) {
            return error(code);
        }
        return "{\"error\":" + quote(code) + ",\"parameter\":" + quote(parameter) + "}";
    }

    public static String catalog(List<CommandDef> commands) {
        StringBuilder out = new StringBuilder(128 + commands.size() * 128);
        out.append("{\"commands\":[");
        boolean first = true;
        for (CommandDef command : commands) {
            if (!first) {
                out.append(',');
            }
            first = false;
            out.append("{\"name\":").append(quote(command.name()))
                    .append(",\"syntax\":").append(quote(command.syntax()))
                    .append(",\"summary\":").append(quote(command.summary()))
                    .append(",\"args\":[");
            boolean firstArg = true;
            for (CommandArg arg : command.args()) {
                if (!firstArg) {
                    out.append(',');
                }
                firstArg = false;
                out.append("{\"name\":").append(quote(arg.name()))
                        .append(",\"kind\":\"argument\",\"required\":").append(arg.required()).append('}');
            }
            out.append("]}");
        }
        out.append("]}");
        return out.toString();
    }

    public static String suggestions(List<Suggestion> suggestions) {
        StringBuilder out = new StringBuilder(64 + suggestions.size() * 64);
        out.append("{\"suggestions\":[");
        boolean first = true;
        for (Suggestion suggestion : suggestions) {
            if (!first) {
                out.append(',');
            }
            first = false;
            out.append("{\"value\":").append(quote(suggestion.value()))
                    .append(",\"detail\":").append(quote(suggestion.detail())).append('}');
        }
        out.append("]}");
        return out.toString();
    }

    public static String quote(String value) {
        if (value == null) {
            return "null";
        }
        StringBuilder out = new StringBuilder(value.length() + 2);
        out.append('"');
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            switch (ch) {
                case '"' -> out.append("\\\"");
                case '\\' -> out.append("\\\\");
                case '\b' -> out.append("\\b");
                case '\f' -> out.append("\\f");
                case '\n' -> out.append("\\n");
                case '\r' -> out.append("\\r");
                case '\t' -> out.append("\\t");
                default -> {
                    if (ch < 0x20 || ch == 0x7f || ch == '\u2028' || ch == '\u2029') {
                        out.append(String.format("\\u%04x", (int) ch));
                    } else {
                        out.append(ch);
                    }
                }
            }
        }
        return out.append('"').toString();
    }
}
