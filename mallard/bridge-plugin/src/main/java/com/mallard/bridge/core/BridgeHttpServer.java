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

import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.logging.Level;
import java.util.logging.Logger;
import java.util.regex.Pattern;

/**
 * Loopback-only HTTP implementation of the Mallard Bridge protocol (v1).
 *
 * <p>All request handling runs on dedicated daemon worker threads owned by
 * this class, never on the caller's thread. The server binds exclusively to
 * {@code 127.0.0.1}. Every endpoint requires {@code Authorization: Bearer
 * <token>}. The server is read-only: it only calls
 * {@link BridgeCompletionSource} for catalog/suggestion data and never
 * dispatches commands.</p>
 */
public final class BridgeHttpServer implements AutoCloseable {
    public static final String BIND_ADDRESS = "127.0.0.1";
    public static final int DEFAULT_PORT = 8765;
    public static final int MAX_QUERY_CHARS = 2048;
    public static final int MAX_BODY_BYTES = 1024;
    public static final int MAX_LINE_CODE_POINTS = 512;
    public static final int MAX_SUGGESTIONS = 40;
    public static final int MAX_CATALOG_COMMANDS = 300;

    private static final int MAX_QUERY_PARAMS = 16;
    private static final int MAX_ARG_COUNT = 8;
    private static final int MAX_INSPECTED_SUGGESTIONS = 200;
    private static final int WORKER_THREADS = 3;
    private static final Pattern UUID_PATTERN = Pattern.compile(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$");
    private static final Pattern USER_ID_PATTERN = Pattern.compile("^[A-Za-z0-9_.-]{1,64}$");
    private static final Pattern CURSOR_PATTERN = Pattern.compile("^[0-9]{1,6}$");
    private static final Pattern COMMAND_NAME_PATTERN = Pattern.compile("^[A-Za-z0-9_:-]{1,64}$");

    private final int requestedPort;
    private final byte[] expectedToken;
    private final BridgeCompletionSource source;
    private final BridgeTelemetrySource telemetrySource;
    private final Logger logger;

    private HttpServer server;
    private ExecutorService executor;
    private int boundPort;
    private boolean running;

    public BridgeHttpServer(int port, String token, BridgeCompletionSource source, Logger logger) {
        this(port, token, source, null, logger);
    }

    public BridgeHttpServer(int port, String token, BridgeCompletionSource source,
                            BridgeTelemetrySource telemetrySource, Logger logger) {
        if (port < 0 || port > 65535) {
            throw new IllegalArgumentException("port must be between 0 and 65535");
        }
        if (token == null || token.isBlank()) {
            throw new IllegalArgumentException("token must not be blank");
        }
        if (source == null) {
            throw new IllegalArgumentException("source must not be null");
        }
        this.requestedPort = port;
        this.expectedToken = token.getBytes(StandardCharsets.UTF_8);
        this.source = source;
        this.telemetrySource = telemetrySource;
        this.logger = logger == null ? Logger.getLogger("MallardBridge") : logger;
        this.boundPort = port;
    }

    public synchronized void start() throws IOException {
        if (running) {
            return;
        }
        InetSocketAddress address = new InetSocketAddress(InetAddress.getByName(BIND_ADDRESS), requestedPort);
        HttpServer created = HttpServer.create(address, 16);
        AtomicInteger threadCounter = new AtomicInteger();
        ExecutorService pool = Executors.newFixedThreadPool(WORKER_THREADS, runnable -> {
            Thread thread = new Thread(runnable, "MallardBridge-HTTP-" + threadCounter.incrementAndGet());
            thread.setDaemon(true);
            return thread;
        });
        created.createContext("/", this::handleExchange);
        created.setExecutor(pool);
        created.start();
        this.server = created;
        this.executor = pool;
        this.boundPort = created.getAddress().getPort();
        this.running = true;
    }

    public synchronized void stop() {
        running = false;
        HttpServer current = server;
        server = null;
        if (current != null) {
            current.stop(0);
        }
        ExecutorService pool = executor;
        executor = null;
        if (pool != null) {
            pool.shutdownNow();
            try {
                pool.awaitTermination(1, TimeUnit.SECONDS);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
    }

    @Override
    public void close() {
        stop();
    }

    /** Actual bound port (useful when constructed with port 0 in tests). */
    public synchronized int port() {
        return boundPort;
    }

    /** The bound loopback socket address, or {@code null} when not started. */
    public synchronized InetSocketAddress boundAddress() {
        return server == null ? null : server.getAddress();
    }

    private void handleExchange(HttpExchange exchange) {
        try {
            handle(exchange);
        } catch (BadRequestException bad) {
            trySendError(exchange, 400, BridgeJson.error(bad.code, bad.parameter), Map.of());
        } catch (PayloadTooLargeException tooLarge) {
            trySendError(exchange, 413, BridgeJson.error("payload_too_large"), Map.of("Connection", "close"));
        } catch (Throwable unexpected) {
            logger.log(Level.WARNING, "Mallard Bridge request failed internally ("
                    + unexpected.getClass().getName() + ")");
            trySendError(exchange, 500, BridgeJson.error("internal_error"), Map.of());
        } finally {
            exchange.close();
        }
    }

    private void handle(HttpExchange exchange) throws IOException {
        if (!isAuthorized(exchange)) {
            sendJson(exchange, 401, BridgeJson.error("unauthorized"),
                    Map.of("WWW-Authenticate", "Bearer realm=\"mallard-bridge\""));
            return;
        }
        String path = exchange.getRequestURI().getPath();
        if (!"/health".equals(path) && !"/catalog".equals(path) && !"/suggest".equals(path)
                && !"/telemetry".equals(path)) {
            sendJson(exchange, 404, BridgeJson.error("not_found"), Map.of());
            return;
        }
        if (!"GET".equals(exchange.getRequestMethod())) {
            sendJson(exchange, 405, BridgeJson.error("method_not_allowed"), Map.of("Allow", "GET"));
            return;
        }
        enforceBodyLimit(exchange);
        switch (path) {
            case "/health" -> sendJson(exchange, 200, BridgeJson.health(), Map.of());
            case "/catalog" -> handleCatalog(exchange);
            case "/suggest" -> handleSuggest(exchange);
            case "/telemetry" -> handleTelemetry(exchange);
            default -> sendJson(exchange, 404, BridgeJson.error("not_found"), Map.of());
        }
    }

    private void handleTelemetry(HttpExchange exchange) throws IOException {
        Map<String, String> params = parseQuery(exchange.getRequestURI().getRawQuery());
        String serverId = requireParam(params, "server_id");
        if (!UUID_PATTERN.matcher(serverId).matches()) {
            throw new BadRequestException("invalid_parameter", "server_id");
        }
        if (telemetrySource == null) {
            sendJson(exchange, 200, BridgeJson.telemetryUnavailable("telemetry_not_configured"), Map.of());
            return;
        }
        try {
            TelemetrySnapshot snapshot = telemetrySource.snapshot();
            if (snapshot == null) {
                sendJson(exchange, 200, BridgeJson.telemetryUnavailable("telemetry_unavailable"), Map.of());
                return;
            }
            sendJson(exchange, 200, BridgeJson.telemetry(snapshot), Map.of());
        } catch (Throwable t) {
            logger.log(Level.WARNING, "Mallard Bridge telemetry snapshot failed ("
                    + t.getClass().getSimpleName() + ")");
            sendJson(exchange, 200, BridgeJson.telemetryUnavailable("telemetry_unavailable"), Map.of());
        }
    }

    private boolean isAuthorized(HttpExchange exchange) {
        List<String> values = exchange.getRequestHeaders().get("Authorization");
        if (values == null || values.size() != 1) {
            return false;
        }
        String header = values.get(0);
        if (header == null || header.length() <= 7) {
            return false;
        }
        if (!header.regionMatches(true, 0, "Bearer ", 0, 7)) {
            return false;
        }
        byte[] presented = header.substring(7).getBytes(StandardCharsets.UTF_8);
        return MessageDigest.isEqual(expectedToken, presented);
    }

    private void enforceBodyLimit(HttpExchange exchange) throws IOException {
        String contentLength = exchange.getRequestHeaders().getFirst("Content-Length");
        if (contentLength != null) {
            long declared;
            try {
                declared = Long.parseLong(contentLength.trim());
            } catch (NumberFormatException e) {
                throw new BadRequestException("bad_request", null);
            }
            if (declared < 0) {
                throw new BadRequestException("bad_request", null);
            }
            if (declared > MAX_BODY_BYTES) {
                throw new PayloadTooLargeException();
            }
        }
        try (InputStream in = exchange.getRequestBody()) {
            byte[] buffer = new byte[256];
            int total = 0;
            int read;
            while ((read = in.read(buffer)) != -1) {
                total += read;
                if (total > MAX_BODY_BYTES) {
                    throw new PayloadTooLargeException();
                }
            }
        }
    }

    private void handleCatalog(HttpExchange exchange) throws IOException {
        Map<String, String> params = parseQuery(exchange.getRequestURI().getRawQuery());
        String serverId = requireParam(params, "server_id");
        if (!UUID_PATTERN.matcher(serverId).matches()) {
            throw new BadRequestException("invalid_parameter", "server_id");
        }
        List<CommandDef> cleaned = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        List<CommandDef> raw = source.catalog();
        if (raw != null) {
            for (CommandDef item : raw) {
                if (cleaned.size() >= MAX_CATALOG_COMMANDS) {
                    break;
                }
                CommandDef command = cleanCommand(item);
                if (command != null && seen.add(command.name().toLowerCase(Locale.ROOT))) {
                    cleaned.add(command);
                }
            }
        }
        sendJson(exchange, 200, BridgeJson.catalog(cleaned), Map.of());
    }

    private void handleSuggest(HttpExchange exchange) throws IOException {
        Map<String, String> params = parseQuery(exchange.getRequestURI().getRawQuery());
        String serverId = requireParam(params, "server_id");
        if (!UUID_PATTERN.matcher(serverId).matches()) {
            throw new BadRequestException("invalid_parameter", "server_id");
        }
        String userId = requireParam(params, "user_id");
        if (!USER_ID_PATTERN.matcher(userId).matches()) {
            throw new BadRequestException("invalid_parameter", "user_id");
        }
        String line = requireParam(params, "line");
        int lineCodePoints = line.codePointCount(0, line.length());
        if (lineCodePoints > MAX_LINE_CODE_POINTS) {
            throw new BadRequestException("invalid_parameter", "line");
        }
        for (int i = 0; i < line.length(); ) {
            int cp = line.codePointAt(i);
            if (Character.isISOControl(cp)) {
                throw new BadRequestException("invalid_parameter", "line");
            }
            i += Character.charCount(cp);
        }
        String cursorRaw = requireParam(params, "cursor");
        if (!CURSOR_PATTERN.matcher(cursorRaw).matches()) {
            throw new BadRequestException("invalid_parameter", "cursor");
        }
        int cursorCodePoints = Integer.parseInt(cursorRaw);
        if (cursorCodePoints > lineCodePoints) {
            throw new BadRequestException("invalid_parameter", "cursor");
        }
        int cursorOffset = line.offsetByCodePoints(0, cursorCodePoints);

        List<Suggestion> raw = source.suggest(new SuggestRequest(serverId, userId, line, cursorOffset));
        sendJson(exchange, 200, BridgeJson.suggestions(cleanSuggestions(raw)), Map.of());
    }

    private static CommandDef cleanCommand(CommandDef raw) {
        if (raw == null) {
            return null;
        }
        String name = TextSanitizer.singleLine(raw.name(), 64);
        if (name.isEmpty() || !COMMAND_NAME_PATTERN.matcher(name).matches()) {
            return null;
        }
        String syntax = TextSanitizer.singleLine(raw.syntax(), 160);
        if (syntax.isEmpty()) {
            syntax = "/" + name;
        }
        String summary = TextSanitizer.singleLine(raw.summary(), 240);
        if (summary.isEmpty()) {
            summary = "Registered Bukkit/Paper command";
        }
        List<CommandArg> args = new ArrayList<>();
        for (CommandArg arg : raw.args()) {
            if (arg == null || args.size() >= MAX_ARG_COUNT) {
                continue;
            }
            String argName = TextSanitizer.singleLine(arg.name(), 32);
            if (argName.isEmpty()) {
                continue;
            }
            args.add(new CommandArg(argName, arg.required()));
        }
        return new CommandDef(name, syntax, summary, args);
    }

    private static List<Suggestion> cleanSuggestions(List<Suggestion> raw) {
        List<Suggestion> cleaned = new ArrayList<>();
        if (raw == null) {
            return cleaned;
        }
        Set<String> seen = new HashSet<>();
        int inspected = 0;
        for (Suggestion item : raw) {
            if (item == null) {
                continue;
            }
            if (++inspected > MAX_INSPECTED_SUGGESTIONS) {
                break;
            }
            String value = TextSanitizer.suggestionValue(item.value(), 128);
            if (value == null) {
                continue;
            }
            if (!seen.add(value.toLowerCase(Locale.ROOT))) {
                continue;
            }
            String detail = TextSanitizer.singleLine(item.detail(), 200);
            cleaned.add(new Suggestion(value, detail));
            if (cleaned.size() >= MAX_SUGGESTIONS) {
                break;
            }
        }
        return cleaned;
    }

    private static Map<String, String> parseQuery(String rawQuery) {
        if (rawQuery == null || rawQuery.isEmpty()) {
            return Map.of();
        }
        if (rawQuery.length() > MAX_QUERY_CHARS) {
            throw new BadRequestException("query_too_long", null);
        }
        String[] parts = rawQuery.split("&", -1);
        if (parts.length > MAX_QUERY_PARAMS) {
            throw new BadRequestException("bad_query", null);
        }
        Map<String, String> params = new LinkedHashMap<>();
        for (String part : parts) {
            if (part.isEmpty()) {
                continue;
            }
            int equals = part.indexOf('=');
            String rawKey = equals >= 0 ? part.substring(0, equals) : part;
            String rawValue = equals >= 0 ? part.substring(equals + 1) : "";
            String key;
            String value;
            try {
                key = URLDecoder.decode(rawKey, StandardCharsets.UTF_8);
                value = URLDecoder.decode(rawValue, StandardCharsets.UTF_8);
            } catch (IllegalArgumentException e) {
                throw new BadRequestException("bad_query", null);
            }
            if (key.isEmpty()) {
                throw new BadRequestException("bad_query", null);
            }
            if (params.put(key, value) != null) {
                throw new BadRequestException("duplicate_parameter", null);
            }
        }
        return params;
    }

    private static String requireParam(Map<String, String> params, String name) {
        String value = params.get(name);
        if (value == null) {
            throw new BadRequestException("missing_parameter", name);
        }
        return value;
    }

    private void sendJson(HttpExchange exchange, int status, String json, Map<String, String> extraHeaders)
            throws IOException {
        byte[] body = json.getBytes(StandardCharsets.UTF_8);
        Headers headers = exchange.getResponseHeaders();
        headers.set("Content-Type", "application/json; charset=utf-8");
        headers.set("Cache-Control", "no-store");
        headers.set("X-Content-Type-Options", "nosniff");
        for (Map.Entry<String, String> entry : extraHeaders.entrySet()) {
            headers.set(entry.getKey(), entry.getValue());
        }
        exchange.sendResponseHeaders(status, body.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(body);
        }
    }

    private void trySendError(HttpExchange exchange, int status, String json, Map<String, String> headers) {
        try {
            sendJson(exchange, status, json, headers);
        } catch (IOException | RuntimeException ignored) {
            // Response may already be partially written; closing the exchange is enough.
        }
    }

    private static final class BadRequestException extends RuntimeException {
        private final String code;
        private final String parameter;

        private BadRequestException(String code, String parameter) {
            super(code, null, false, false);
            this.code = code;
            this.parameter = parameter;
        }
    }

    private static final class PayloadTooLargeException extends RuntimeException {
        private PayloadTooLargeException() {
            super(null, null, false, false);
        }
    }
}
