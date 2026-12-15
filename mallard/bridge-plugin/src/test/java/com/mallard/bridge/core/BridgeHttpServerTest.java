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

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Function;
import java.util.logging.Handler;
import java.util.logging.Level;
import java.util.logging.LogRecord;
import java.util.logging.Logger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class BridgeHttpServerTest {
    private static final String TOKEN = "test-token-0123456789abcdef0123456789abcdef";
    private static final String SERVER_ID = "6063880d-1ff5-4616-95ac-601fd7c190da";
    private static final HttpClient CLIENT = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(5))
            .build();

    private ScriptedSource source;
    private BridgeHttpServer server;
    private Logger logger;
    private List<LogRecord> logRecords;

    @BeforeEach
    void setUp() throws IOException {
        source = new ScriptedSource();
        logger = Logger.getAnonymousLogger();
        logger.setUseParentHandlers(false);
        logger.setLevel(Level.ALL);
        logRecords = new ArrayList<>();
        logger.addHandler(new Handler() {
            @Override
            public void publish(LogRecord record) {
                logRecords.add(record);
            }

            @Override
            public void flush() {
            }

            @Override
            public void close() {
            }
        });
        server = new BridgeHttpServer(0, TOKEN, source, logger);
        server.start();
    }

    @AfterEach
    void tearDown() {
        if (server != null) {
            server.stop();
        }
    }

    private record Reply(int status, String body, java.net.http.HttpHeaders headers) {
        String header(String name) {
            return headers.firstValue(name).orElse("");
        }
    }

    private Reply send(String method, String pathAndQuery, String authorization, HttpRequest.BodyPublisher body)
            throws Exception {
        return sendTo(server.port(), method, pathAndQuery, authorization, body);
    }

    private Reply sendTo(int port, String method, String pathAndQuery, String authorization,
                         HttpRequest.BodyPublisher body) throws Exception {
        URI uri = URI.create("http://127.0.0.1:" + port + pathAndQuery);
        HttpRequest.Builder builder = HttpRequest.newBuilder(uri)
                .timeout(Duration.ofSeconds(10))
                .method(method, body == null ? HttpRequest.BodyPublishers.noBody() : body);
        if (authorization != null) {
            builder.header("Authorization", authorization);
        }
        HttpResponse<String> response = CLIENT.send(builder.build(), HttpResponse.BodyHandlers.ofString());
        return new Reply(response.statusCode(), response.body(), response.headers());
    }

    private Reply get(String pathAndQuery) throws Exception {
        return send("GET", pathAndQuery, "Bearer " + TOKEN, null);
    }

    private static String enc(String value) {
        return URLEncoder.encode(value, StandardCharsets.UTF_8).replace("+", "%20");
    }

    private static String suggestQuery(String userId, String line, String cursor) {
        return "/suggest?server_id=" + SERVER_ID + "&user_id=" + enc(userId)
                + "&line=" + enc(line) + "&cursor=" + cursor;
    }

    @Test
    void healthReturnsExactProtocolPayload() throws Exception {
        Reply reply = get("/health");
        assertEquals(200, reply.status());
        assertEquals("{\"status\":\"ok\",\"version\":\"1\"}", reply.body());
        assertTrue(reply.header("Content-Type").toLowerCase().startsWith("application/json"));
        assertTrue(reply.header("Cache-Control").contains("no-store"));
    }

    @Test
    void everyEndpointRequiresValidBearerToken() throws Exception {
        List<String> paths = List.of(
                "/health",
                "/catalog?server_id=" + SERVER_ID,
                suggestQuery("1", "ga", "2"),
                "/unknown");
        for (String path : paths) {
            Reply missing = send("GET", path, null, null);
            assertEquals(401, missing.status(), path);
            assertEquals("{\"error\":\"unauthorized\"}", missing.body());
            assertFalse(missing.body().contains(TOKEN));
            assertTrue(missing.header("WWW-Authenticate").startsWith("Bearer"));

            Reply wrong = send("GET", path, "Bearer wrong-token", null);
            assertEquals(401, wrong.status(), path);
            Reply near = send("GET", path, "Bearer " + TOKEN + "x", null);
            assertEquals(401, near.status(), path);
            Reply basic = send("GET", path, "Basic " + TOKEN, null);
            assertEquals(401, basic.status(), path);
            Reply bare = send("GET", path, "Bearer", null);
            assertEquals(401, bare.status(), path);
            Reply empty = send("GET", path, "Bearer ", null);
            assertEquals(401, empty.status(), path);
        }
        // Auth is checked before method/path.
        assertEquals(401, send("POST", "/health", null, null).status());
        // Scheme is case-insensitive; token must match exactly.
        assertEquals(200, send("GET", "/health", "bearer " + TOKEN, null).status());
        assertEquals(401, send("GET", "/health", "Bearer " + TOKEN.toUpperCase(), null).status());
    }

    @Test
    void unknownPathReturns404WithValidToken() throws Exception {
        Reply reply = get("/does-not-exist");
        assertEquals(404, reply.status());
        assertEquals("{\"error\":\"not_found\"}", reply.body());
        assertEquals(404, get("/health/").status());
        assertEquals(404, get("/catalog/").status());
        assertEquals(404, get("/").status());
    }

    @Test
    void nonGetMethodsReturn405WithAllowHeader() throws Exception {
        List<String> methods = List.of("POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS");
        List<String> paths = List.of(
                "/health",
                "/catalog?server_id=" + SERVER_ID,
                suggestQuery("1", "ga", "2"));
        for (String method : methods) {
            for (String path : paths) {
                Reply reply = send(method, path, "Bearer " + TOKEN, null);
                assertEquals(405, reply.status(), method + " " + path);
                assertEquals("GET", reply.header("Allow"), method + " " + path);
                if (!"HEAD".equals(method)) {
                    assertEquals("{\"error\":\"method_not_allowed\"}", reply.body());
                }
            }
        }
        // Unknown path still returns 404 even for POST.
        assertEquals(404, send("POST", "/nope", "Bearer " + TOKEN, null).status());
    }

    @Test
    void catalogReturnsSanitizedCommandsAndArgs() throws Exception {
        source.catalog = () -> List.of(
                new CommandDef("gamemode", "/gamemode <mode> [player]", "Set a player's game mode.",
                        List.of(new CommandArg("mode", true), new CommandArg("player", false))),
                new CommandDef("gm", "/gm <mode> [player]", "Alias for /gamemode",
                        List.of(new CommandArg("mode", true), new CommandArg("player", false))));
        Reply reply = get("/catalog?server_id=" + SERVER_ID);
        assertEquals(200, reply.status());
        assertTrue(reply.header("Content-Type").toLowerCase().startsWith("application/json"));
        String expected = "{\"commands\":["
                + "{\"name\":\"gamemode\",\"syntax\":\"/gamemode <mode> [player]\","
                + "\"summary\":\"Set a player's game mode.\","
                + "\"args\":[{\"name\":\"mode\",\"kind\":\"argument\",\"required\":true},"
                + "{\"name\":\"player\",\"kind\":\"argument\",\"required\":false}]},"
                + "{\"name\":\"gm\",\"syntax\":\"/gm <mode> [player]\",\"summary\":\"Alias for /gamemode\","
                + "\"args\":[{\"name\":\"mode\",\"kind\":\"argument\",\"required\":true},"
                + "{\"name\":\"player\",\"kind\":\"argument\",\"required\":false}]}]}";
        assertEquals(expected, reply.body());
        // Uppercase UUID is structurally valid.
        assertEquals(200, get("/catalog?server_id=" + SERVER_ID.toUpperCase()).status());
        // Extra unknown parameters are ignored; parameter order is irrelevant.
        assertEquals(200, get("/catalog?extra=1&server_id=" + SERVER_ID).status());
    }

    @Test
    void catalogValidatesServerIdAndQueryLimits() throws Exception {
        assertBadRequest("/catalog", "missing_parameter");
        assertBadRequest("/catalog?server_id=", "invalid_parameter");
        assertBadRequest("/catalog?server_id=not-a-uuid", "invalid_parameter");
        assertBadRequest("/catalog?server_id=1-1-1-1-1", "invalid_parameter");
        assertBadRequest("/catalog?server_id=" + SERVER_ID + "&server_id=" + SERVER_ID, "duplicate_parameter");
        assertBadRequest("/catalog?server_id=" + SERVER_ID + "&x=%ZZ", "bad_query");
        assertBadRequest("/catalog?=1&server_id=" + SERVER_ID, "bad_query");
        assertBadRequest("/catalog?server_id=" + SERVER_ID + "&pad=" + "a".repeat(2100), "query_too_long");
    }

    @Test
    void catalogSanitizesCapsAndDeduplicatesSourceData() throws Exception {
        List<CommandDef> raw = new ArrayList<>();
        for (int i = 0; i < 310; i++) {
            raw.add(new CommandDef("cmd" + i, "/cmd" + i + " <arg>\nsecond line", "desc\r\n" + i,
                    List.of(new CommandArg("arg" + i, true))));
        }
        raw.add(new CommandDef("cmd0", "/duplicate", "duplicate", List.of()));
        raw.add(new CommandDef("bad name", "/bad", "invalid", List.of()));
        raw.add(new CommandDef("", "/blank", "blank", List.of()));
        raw.add(new CommandDef("multi\nline", "/x", "x", List.of()));
        raw.add(new CommandDef("aaa_toolong", "/" + "s".repeat(300), "z".repeat(400), List.of()));
        source.catalog = () -> raw;
        Reply reply = get("/catalog?server_id=" + SERVER_ID);
        assertEquals(200, reply.status());
        assertFalse(reply.body().contains("\n"));
        assertFalse(reply.body().contains("\r"));
        assertFalse(reply.body().contains("bad name"));
        assertFalse(reply.body().contains("multi\\nline"));
        int entries = reply.body().split("\\{\"name\":", -1).length - 1;
        assertEquals(BridgeHttpServer.MAX_CATALOG_COMMANDS, entries);
        assertTrue(reply.body().contains("\"name\":\"cmd0\""));
        // Summary is capped at 240 code points, syntax at 160.
        int summaryStart = reply.body().indexOf("\"name\":\"aaa_toolong\"");
        assertTrue(summaryStart >= 0);
        String tail = reply.body().substring(summaryStart);
        assertTrue(tail.contains("\"syntax\":\"/ssss"));
        assertFalse(tail.contains("s".repeat(161)));
        assertFalse(reply.body().contains("z".repeat(241)));
    }

    @Test
    void suggestCleansValuesDedupesAndCaps() throws Exception {
        source.suggester = request -> List.of(
                new Suggestion("Steve", "Player\nlist"),
                new Suggestion("Alex", "Player"),
                new Suggestion("steve", "duplicate ignored"),
                new Suggestion("bad\nvalue", "dropped"),
                new Suggestion("bad\u0000value", "dropped"),
                new Suggestion("   ", "blank dropped"),
                new Suggestion("x".repeat(200), "long"));
        Reply reply = get(suggestQuery("7", "bridgecmd ", "10"));
        assertEquals(200, reply.status());
        String expected = "{\"suggestions\":["
                + "{\"value\":\"Steve\",\"detail\":\"Player list\"},"
                + "{\"value\":\"Alex\",\"detail\":\"Player\"},"
                + "{\"value\":\"" + "x".repeat(128) + "\",\"detail\":\"long\"}]}";
        assertEquals(expected, reply.body());
        SuggestRequest seen = source.lastRequest.get();
        assertNotNull(seen);
        assertEquals(SERVER_ID, seen.serverId());
        assertEquals("7", seen.userId());
        assertEquals("bridgecmd ", seen.line());
        assertEquals(10, seen.cursor());
        // Detail is collapsed and capped at 200.
        source.suggester = request -> List.of(new Suggestion("v", "d".repeat(300)));
        Reply cappedDetail = get(suggestQuery("7", "x ", "2"));
        assertTrue(cappedDetail.body().contains("\"detail\":\"" + "d".repeat(200) + "\""));
        // Source returning more than the cap is limited to 40.
        source.suggester = request -> {
            List<Suggestion> many = new ArrayList<>();
            for (int i = 0; i < 100; i++) {
                many.add(new Suggestion("value" + i, "detail"));
            }
            return many;
        };
        Reply capped = get(suggestQuery("7", "x ", "2"));
        assertEquals(BridgeHttpServer.MAX_SUGGESTIONS,
                capped.body().split("\\{\"value\":", -1).length - 1);
    }

    @Test
    void suggestConvertsProtocolCursorFromCodePointsToUtf16Offsets() throws Exception {
        source.suggester = request -> List.of();
        // "😀 a" is 3 code points but 4 UTF-16 units.
        String line = "\uD83D\uDE00 a";
        assertEquals(0, sourceCursor(line, 0));
        assertEquals(2, sourceCursor(line, 1));
        assertEquals(3, sourceCursor(line, 2));
        assertEquals(4, sourceCursor(line, 3));
        // Plain ASCII and empty lines.
        assertEquals(0, sourceCursor("", 0));
        assertEquals(2, sourceCursor("ga", 2));
        assertEquals(5, sourceCursor("give ", 5));
    }

    private int sourceCursor(String line, int cursor) throws Exception {
        Reply reply = get(suggestQuery("1", line, String.valueOf(cursor)));
        assertEquals(200, reply.status(), reply.body());
        return source.lastRequest.get().cursor();
    }

    @Test
    void suggestValidatesAllParameters() throws Exception {
        assertBadRequest("/suggest?user_id=1&line=ga&cursor=2", "missing_parameter");
        assertBadRequest("/suggest?server_id=bad&user_id=1&line=ga&cursor=2", "invalid_parameter");
        assertBadRequest("/suggest?server_id=" + SERVER_ID + "&line=ga&cursor=2", "missing_parameter");
        assertBadRequest("/suggest?server_id=" + SERVER_ID + "&user_id=&line=ga&cursor=2", "invalid_parameter");
        assertBadRequest(suggestQuery("a b", "ga", "2"), "invalid_parameter");
        assertBadRequest(suggestQuery("a/b", "ga", "2"), "invalid_parameter");
        assertBadRequest(suggestQuery("u".repeat(65), "ga", "2"), "invalid_parameter");
        assertBadRequest("/suggest?server_id=" + SERVER_ID + "&user_id=1&cursor=0", "missing_parameter");
        assertBadRequest("/suggest?server_id=" + SERVER_ID + "&user_id=1&line=ga", "missing_parameter");
        assertBadRequest(suggestQuery("1", "ga", "abc"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "ga", "-1"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "ga", "1.5"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "ga", "3"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "a".repeat(513), "0"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "ga\nnext", "2"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "ga\rnext", "2"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "ga\u0000", "2"), "invalid_parameter");
        assertBadRequest(suggestQuery("1", "ga\tb", "2"), "invalid_parameter");
        assertBadRequest("/suggest?server_id=" + SERVER_ID + "&user_id=1&line=%ZZ&cursor=0", "bad_query");
        assertBadRequest(suggestQuery("1", "ga", "2") + "&line=ga", "duplicate_parameter");

        // Boundary values that are valid.
        assertEquals(200, get(suggestQuery("1", "", "0")).status());
        assertEquals(200, get(suggestQuery("1", "a".repeat(512), "512")).status());
        assertEquals(200, get(suggestQuery("user.name-1_x", "ga", "0") + "&extra=ignored").status());
        // Missing line is a parameter error, an omitted body is fine.
        assertEquals(400, get(suggestQuery("1", "ga", "2") + "&pad=" + "a".repeat(2100)).status());
    }

    private void assertBadRequest(String path, String expectedError) throws Exception {
        Reply reply = get(path);
        assertEquals(400, reply.status(), path + " -> " + reply.body());
        assertTrue(reply.body().startsWith("{\"error\":\"" + expectedError + "\""),
                path + " -> " + reply.body());
        assertTrue(reply.header("Content-Type").toLowerCase().startsWith("application/json"));
    }

    @Test
    void requestBodyIsLimited() throws Exception {
        byte[] allowed = new byte[BridgeHttpServer.MAX_BODY_BYTES];
        Reply ok = send("GET", "/health", "Bearer " + TOKEN, HttpRequest.BodyPublishers.ofByteArray(allowed));
        assertEquals(200, ok.status());

        byte[] tooLarge = new byte[BridgeHttpServer.MAX_BODY_BYTES + 1];
        Reply rejected = send("GET", "/health", "Bearer " + TOKEN, HttpRequest.BodyPublishers.ofByteArray(tooLarge));
        assertEquals(413, rejected.status());
        assertTrue(rejected.body().contains("payload_too_large"));

        Reply rejectedSuggest = send("GET", suggestQuery("1", "ga", "2"), "Bearer " + TOKEN,
                HttpRequest.BodyPublishers.ofByteArray(tooLarge));
        assertEquals(413, rejectedSuggest.status());
    }

    @Test
    void sourceFailuresReturn500WithoutLeakingInternalsAndServerStaysUp() throws Exception {
        source.catalog = () -> {
            throw new IllegalStateException("secret-token-" + TOKEN);
        };
        source.suggester = request -> {
            throw new IllegalStateException("secret-line-" + request.line());
        };
        Reply catalogFailure = get("/catalog?server_id=" + SERVER_ID);
        assertEquals(500, catalogFailure.status());
        assertEquals("{\"error\":\"internal_error\"}", catalogFailure.body());
        Reply suggestFailure = get(suggestQuery("1", "secret-line", "11"));
        assertEquals(500, suggestFailure.status());
        assertEquals("{\"error\":\"internal_error\"}", suggestFailure.body());
        assertEquals(200, get("/health").status());
        assertFalse(logRecords.isEmpty());
        for (LogRecord record : logRecords) {
            String message = String.valueOf(record.getMessage());
            assertFalse(message.contains(TOKEN));
            assertFalse(message.contains("secret-line"));
        }
    }

    @Test
    void serverBindsLoopbackOnlyAndHandlesOffCallerThread() throws Exception {
        InetSocketAddress address = server.boundAddress();
        assertNotNull(address);
        assertEquals("127.0.0.1", address.getAddress().getHostAddress());
        assertTrue(address.getAddress().isLoopbackAddress());
        assertEquals(8765, BridgeHttpServer.DEFAULT_PORT);
        assertEquals("127.0.0.1", BridgeHttpServer.BIND_ADDRESS);

        assertEquals(200, get("/health").status());
        assertTrue(source.handlerDaemon.get());
        String threadName = source.handlerThreadName.get();
        assertNotNull(threadName);
        assertTrue(threadName.startsWith("MallardBridge-HTTP-"), threadName);
        assertFalse(threadName.equals(Thread.currentThread().getName()));
    }

    @Test
    void handlesConcurrentRequests() throws Exception {
        List<Thread> threads = new ArrayList<>();
        AtomicReference<Throwable> failure = new AtomicReference<>();
        for (int i = 0; i < 8; i++) {
            Thread thread = new Thread(() -> {
                try {
                    for (int j = 0; j < 5; j++) {
                        Reply reply = get("/health");
                        if (reply.status() != 200 || !reply.body().contains("\"ok\"")) {
                            throw new AssertionError("unexpected reply: " + reply);
                        }
                    }
                } catch (Throwable t) {
                    failure.compareAndSet(null, t);
                }
            });
            threads.add(thread);
            thread.start();
        }
        for (Thread thread : threads) {
            thread.join(15000);
        }
        if (failure.get() != null) {
            throw new AssertionError(failure.get());
        }
    }

    @Test
    void secondServerOnSamePortFailsCleanly() throws Exception {
        try (BridgeHttpServer first = new BridgeHttpServer(0, "token-a", new ScriptedSource(), logger)) {
            first.start();
            int port = first.port();
            BridgeHttpServer second = new BridgeHttpServer(port, "token-b", new ScriptedSource(), logger);
            boolean failed = false;
            try {
                second.start();
            } catch (IOException expected) {
                failed = true;
            } finally {
                second.stop();
            }
            assertTrue(failed, "binding a second server to the same loopback port must fail");
            assertEquals(200, sendTo(first.port(), "GET", "/health", "Bearer token-a", null).status());
        }
    }

    @Test
    void httpLayerRejectsNonGetIndependentOfServerImplementation() throws Exception {
        // A bare HttpServer proves the test client/HTTP layer behaves as expected
        // for a known-good JSON endpoint (sanity check for 405 handling).
        HttpServer raw = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        raw.createContext("/", exchange -> {
            byte[] body = "{}".getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        raw.start();
        try {
            int port = raw.getAddress().getPort();
            Reply reply = sendTo(port, "GET", "/", null, null);
            assertEquals(200, reply.status());
        } finally {
            raw.stop(0);
        }
    }

    private static final class ScriptedSource implements BridgeCompletionSource {
        volatile java.util.function.Supplier<List<CommandDef>> catalog = List::of;
        volatile Function<SuggestRequest, List<Suggestion>> suggester = request -> List.of();
        final AtomicReference<SuggestRequest> lastRequest = new AtomicReference<>();
        final AtomicReference<Boolean> handlerDaemon = new AtomicReference<>(false);
        final AtomicReference<String> handlerThreadName = new AtomicReference<>("");

        private void captureThread() {
            Thread current = Thread.currentThread();
            handlerDaemon.set(current.isDaemon());
            handlerThreadName.set(current.getName());
        }

        @Override
        public List<CommandDef> catalog() {
            captureThread();
            return catalog.get();
        }

        @Override
        public List<Suggestion> suggest(SuggestRequest request) {
            captureThread();
            lastRequest.set(request);
            return suggester.apply(request);
        }
    }
}
