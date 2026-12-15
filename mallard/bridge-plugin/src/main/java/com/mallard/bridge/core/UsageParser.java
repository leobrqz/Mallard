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
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/**
 * Derives syntax and positional argument metadata from a registered command's
 * own usage string ({@code Command#getUsage()}). Nothing is invented: if the
 * usage string has no {@code <arg>}/{@code [arg]} placeholders, the argument
 * list is empty.
 */
public final class UsageParser {
    private static final int MAX_USAGE_SCAN = 512;
    private static final Pattern ARG_NAME = Pattern.compile("[A-Za-z0-9_.:-]{1,32}");

    private UsageParser() {
    }

    public static String parseSyntax(String usage, String label, String primaryName, int maxCodePoints) {
        String cleaned = TextSanitizer.singleLine(usage, MAX_USAGE_SCAN);
        if (cleaned.isEmpty() || cleaned.equalsIgnoreCase("/<command>")) {
            return TextSanitizer.singleLine("/" + label, maxCodePoints);
        }
        if (!cleaned.startsWith("/")) {
            String first = firstToken(cleaned);
            if (first.equalsIgnoreCase(primaryName) || first.equalsIgnoreCase(label)) {
                int cut = first.length();
                String tail = cleaned.substring(cut);
                cleaned = "/" + label + (tail.isEmpty() ? "" : " " + tail.trim());
            } else {
                cleaned = "/" + label + " " + cleaned;
            }
        } else {
            String body = cleaned.substring(1);
            String first = firstToken(body);
            if (first.equalsIgnoreCase(primaryName) && !label.equalsIgnoreCase(primaryName)) {
                String tail = body.substring(first.length());
                cleaned = "/" + label + (tail.isEmpty() ? "" : " " + tail.trim());
            }
        }
        return TextSanitizer.singleLine(cleaned, maxCodePoints);
    }

    public static List<CommandArg> parseArgs(String usage, String primaryName, int maxArgs) {
        if (usage == null || maxArgs <= 0) {
            return List.of();
        }
        List<CommandArg> args = new ArrayList<>();
        int length = Math.min(usage.length(), MAX_USAGE_SCAN);
        int i = 0;
        while (i < length && args.size() < maxArgs) {
            char ch = usage.charAt(i);
            if (ch == '<' || ch == '[') {
                char closing = ch == '<' ? '>' : ']';
                int end = usage.indexOf(closing, i + 1);
                if (end < 0 || end >= length) {
                    break;
                }
                String content = usage.substring(i + 1, end).trim();
                if (isArgName(content, primaryName)) {
                    args.add(new CommandArg(content, ch == '<'));
                }
                i = end + 1;
            } else {
                i++;
            }
        }
        return List.copyOf(args);
    }

    private static boolean isArgName(String content, String primaryName) {
        if (!ARG_NAME.matcher(content).matches()) {
            return false;
        }
        String lowered = content.toLowerCase(Locale.ROOT);
        // Bukkit's default usage template "/<command>" must not become an arg.
        if (lowered.equals("command")) {
            return false;
        }
        return primaryName == null || !lowered.equals(primaryName.toLowerCase(Locale.ROOT));
    }

    private static String firstToken(String text) {
        int i = 0;
        while (i < text.length() && !Character.isWhitespace(text.charAt(i))) {
            i++;
        }
        return text.substring(0, i);
    }
}
