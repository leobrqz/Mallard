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
package com.mallard.bridge;

import com.mallard.bridge.core.BridgeHttpServer;
import com.mallard.bridge.paper.BukkitCompletionSource;
import com.mallard.bridge.paper.BukkitTelemetrySource;
import org.bukkit.Bukkit;
import org.bukkit.plugin.java.JavaPlugin;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermission;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.SecureRandom;
import java.util.HexFormat;
import java.util.Set;

/**
 * Mallard Bridge plugin entry point. Starts the loopback-only, read-only
 * completion HTTP server and keeps the command snapshot fresh.
 */
public final class MallardBridgePlugin extends JavaPlugin {
    private static final String ENV_TOKEN = "MALLARD_BRIDGE_TOKEN";
    private static final int TOKEN_BYTES = 32;

    private BridgeHttpServer bridgeServer;
    private BukkitCompletionSource completionSource;
    private boolean tokenFromEnvironment;

    @Override
    public void onEnable() {
        saveDefaultConfig();
        String token = resolveToken();
        if (token == null) {
            getLogger().severe("Mallard Bridge is disabled because no valid token is configured.");
            return;
        }
        int port = readPort();
        if (port < 1) {
            getLogger().severe("Mallard Bridge is disabled because 'port' must be between 1 and 65535.");
            return;
        }
        long timeoutMs = clamp(getConfig().getLong("suggest-timeout-ms", 150L), 25L, 2000L);
        boolean argumentCompletions = getConfig().getBoolean("argument-completions", true);

        completionSource = new BukkitCompletionSource(this, timeoutMs, argumentCompletions);
        completionSource.refreshSnapshot();
        Bukkit.getScheduler().runTaskTimer(this, () -> {
            BukkitCompletionSource source = completionSource;
            if (source != null) {
                source.refreshSnapshot();
            }
        }, 40L, 40L);

        BukkitTelemetrySource telemetrySource = new BukkitTelemetrySource(this, timeoutMs);
        BridgeHttpServer server = new BridgeHttpServer(port, token, completionSource, telemetrySource, getLogger());
        try {
            server.start();
            bridgeServer = server;
            getLogger().info("Mallard Bridge listening on http://127.0.0.1:" + server.port()
                    + " (read-only; " + completionSource.catalogSize() + " command labels; telemetry enabled; token source: "
                    + (tokenFromEnvironment ? ENV_TOKEN + " environment variable" : "config.yml") + ")");
        } catch (IOException e) {
            getLogger().severe("Mallard Bridge could not bind 127.0.0.1:" + port + " ("
                    + e.getClass().getSimpleName() + "); enhanced completion is unavailable.");
        }
    }

    @Override
    public void onDisable() {
        BridgeHttpServer server = bridgeServer;
        bridgeServer = null;
        if (server != null) {
            server.stop();
        }
        completionSource = null;
        Bukkit.getScheduler().cancelTasks(this);
    }

    private String resolveToken() {
        String env = System.getenv(ENV_TOKEN);
        if (env != null && !env.trim().isEmpty()) {
            String token = env.trim();
            if (!isUsableToken(token)) {
                getLogger().severe("Mallard Bridge token from " + ENV_TOKEN
                        + " is invalid (whitespace and control characters are not allowed).");
                return null;
            }
            tokenFromEnvironment = true;
            return token;
        }
        String configured = getConfig().getString("token");
        if (configured != null && !configured.trim().isEmpty()) {
            String token = configured.trim();
            if (!isUsableToken(token)) {
                getLogger().severe("Mallard Bridge token in config.yml is invalid"
                        + " (whitespace and control characters are not allowed).");
                return null;
            }
            return token;
        }
        String generated = generateToken();
        getConfig().set("token", generated);
        saveConfig();
        restrictConfigPermissions();
        getLogger().info("Generated a new Mallard Bridge token and saved it to plugins/MallardBridge/config.yml"
                + " (value not logged).");
        return generated;
    }

    private int readPort() {
        int port = getConfig().getInt("port", BridgeHttpServer.DEFAULT_PORT);
        return port >= 1 && port <= 65535 ? port : -1;
    }

    private static boolean isUsableToken(String token) {
        if (token.isEmpty() || token.length() > 512) {
            return false;
        }
        for (int i = 0; i < token.length(); ) {
            int cp = token.codePointAt(i);
            if (Character.isWhitespace(cp) || Character.isISOControl(cp)) {
                return false;
            }
            i += Character.charCount(cp);
        }
        return true;
    }

    private static String generateToken() {
        byte[] bytes = new byte[TOKEN_BYTES];
        new SecureRandom().nextBytes(bytes);
        return HexFormat.of().formatHex(bytes);
    }

    private void restrictConfigPermissions() {
        try {
            Path config = getDataFolder().toPath().resolve("config.yml");
            if (!Files.exists(config)) {
                return;
            }
            try {
                Set<PosixFilePermission> ownerOnly = PosixFilePermissions.fromString("rw-------");
                Files.setPosixFilePermissions(config, ownerOnly);
            } catch (UnsupportedOperationException ignored) {
                // Non-POSIX filesystem (e.g. Windows): rely on default file ACLs.
            }
        } catch (IOException | RuntimeException ignored) {
            // Permission hardening is best-effort and must never disable the bridge.
        }
    }

    private static long clamp(long value, long minimum, long maximum) {
        return Math.max(minimum, Math.min(maximum, value));
    }
}
