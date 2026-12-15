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

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class TelemetryHttpServerTest {
    private static final String TOKEN = "telemetry-test-token-0123456789abcdef";
    private static final String SERVER_ID = "6063880d-1ff5-4616-95ac-601fd7c190da";
    private static final HttpClient CLIENT = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(5))
            .build();

    private BridgeHttpServer server;

    @AfterEach
    void tearDown() {
        if (server != null) {
            server.stop();
        }
    }

    private static final BridgeCompletionSource EMPTY_SOURCE = new BridgeCompletionSource() {
        @Override
        public List<CommandDef> catalog() {
            return List.of();
        }

        @Override
        public List<Suggestion> suggest(SuggestRequest request) {
            return List.of();
        }
    };

    private HttpResponse<String> get(int port, String path, String auth) throws Exception {
        HttpRequest.Builder builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path))
                .timeout(Duration.ofSeconds(10))
                .GET();
        if (auth != null) {
            builder.header("Authorization", auth);
        }
        return CLIENT.send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void telemetryReturnsReadOnlySnapshotWithAuth() throws Exception {
        BridgeTelemetrySource telemetry = () -> new TelemetrySnapshot(
                1700000000000L,
                List.of(19.95, 20.0, 18.5),
                24.75,
                new TelemetrySnapshot.JvmStats(1024L, 2048L, 4096L, 5000L,
                        List.of(new TelemetrySnapshot.GcStats("G1 Young Generation", 3L, 42L))),
                List.of(new TelemetrySnapshot.PlayerInfo("Alex", 37, "world")),
                List.of(new TelemetrySnapshot.WorldInfo("world", 1, 123, 456)));
        server = new BridgeHttpServer(0, TOKEN, EMPTY_SOURCE, telemetry, null);
        server.start();
        int port = server.port();
        String path = "/telemetry?server_id=" + SERVER_ID;

        HttpResponse<String> unauthorized = get(port, path, null);
        assertEquals(401, unauthorized.statusCode());
        HttpResponse<String> wrong = get(port, path, "Bearer wrong");
        assertEquals(401, wrong.statusCode());

        HttpResponse<String> ok = get(port, path, "Bearer " + TOKEN);
        assertEquals(200, ok.statusCode());
        String body = ok.body();
        assertTrue(body.startsWith("{\"available\":true"));
        assertTrue(body.contains("\"mspt\":24.75"));
        assertTrue(body.contains("\"name\":\"Alex\",\"ping_ms\":37,\"world\":\"world\""));
        assertTrue(body.contains("\"name\":\"world\",\"players\":1,\"entities\":123,\"loaded_chunks\":456"));
        assertTrue(body.contains("\"used_bytes\":1024"));
        assertFalse(body.contains(TOKEN));
        assertEquals("GET", ok.headers().firstValue("Allow").orElse("GET"));
    }

    @Test
    void telemetryValidatesServerIdAndHandlesMissingSource() throws Exception {
        server = new BridgeHttpServer(0, TOKEN, EMPTY_SOURCE, (BridgeTelemetrySource) null, null);
        server.start();
        int port = server.port();
        HttpResponse<String> ok = get(port, "/telemetry?server_id=" + SERVER_ID, "Bearer " + TOKEN);
        assertEquals(200, ok.statusCode());
        assertEquals("{\"available\":false,\"reason\":\"telemetry_not_configured\"}", ok.body());

        HttpResponse<String> bad = get(port, "/telemetry?server_id=not-a-uuid", "Bearer " + TOKEN);
        assertEquals(400, bad.statusCode());
        assertTrue(bad.body().contains("invalid_parameter"));

        HttpResponse<String> post = CLIENT.send(HttpRequest.newBuilder(
                URI.create("http://127.0.0.1:" + port + "/telemetry?server_id=" + SERVER_ID))
                .header("Authorization", "Bearer " + TOKEN)
                .POST(HttpRequest.BodyPublishers.ofString("x"))
                .build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(405, post.statusCode());
        assertEquals("GET", post.headers().firstValue("Allow").orElse(""));
    }

    @Test
    void telemetryUnavailableWhenSourceReturnsNull() throws Exception {
        server = new BridgeHttpServer(0, TOKEN, EMPTY_SOURCE, () -> null, null);
        server.start();
        HttpResponse<String> ok = get(server.port(), "/telemetry?server_id=" + SERVER_ID, "Bearer " + TOKEN);
        assertEquals(200, ok.statusCode());
        assertEquals("{\"available\":false,\"reason\":\"telemetry_unavailable\"}", ok.body());
    }
}
