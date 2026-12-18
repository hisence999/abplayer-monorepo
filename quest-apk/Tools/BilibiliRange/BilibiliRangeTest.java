package com.abplayer.xr;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Proxy;
import java.util.*;
import java.util.concurrent.*;
import okhttp3.*;

/** Exercise the production interceptor against a loopback mirror, including real OkHttp redirects. */
public final class BilibiliRangeTest {
    private static final List<String> seen = Collections.synchronizedList(new ArrayList<>());
    private static final CountDownLatch probeStarted = new CountDownLatch(1);
    private static final CountDownLatch releaseProbe = new CountDownLatch(1);
    private static final OkHttpClient client = new OkHttpClient.Builder().proxy(Proxy.NO_PROXY).build();
    private static String origin;

    private static void serve(HttpExchange exchange) throws IOException {
        try {
            String path = exchange.getRequestURI().getPath();
            String range = exchange.getRequestHeaders().getFirst("Range");
            seen.add(path + ":" + range);
            if (path.equals("/redirect")) {
                exchange.getResponseHeaders().set("Location", "/track");
                exchange.sendResponseHeaders(302, -1);
                return;
            }
            if (path.equals("/cancel")) {
                probeStarted.countDown();
                try { releaseProbe.await(4, TimeUnit.SECONDS); }
                catch (InterruptedException e) { Thread.currentThread().interrupt(); }
            }
            if (range == null || range.endsWith("-")) {
                exchange.sendResponseHeaders(range == null ? 567 : 403, -1);
                return;
            }
            String[] parts = range.substring("bytes=".length()).split("-");
            int count = Integer.parseInt(parts[1]) - Integer.parseInt(parts[0]) + 1;
            boolean probe = range.equals("bytes=0-0");
            String contentRange = "bytes " + range.substring(6) + "/24";
            if (path.equals("/bad-probe") && probe) contentRange = "bytes 0-0/*";
            if (path.equals("/bad-data") && !probe) contentRange = "bytes 0-23/24";
            exchange.getResponseHeaders().set("Content-Range", contentRange);
            exchange.sendResponseHeaders(206, count);
            exchange.getResponseBody().write(new byte[count]);
        } finally { exchange.close(); }
    }

    private static OkHttpClient compat(String path) {
        return client.newBuilder().addInterceptor(new BilibiliRangeInterceptor(origin + path)).build();
    }

    private static Call call(OkHttpClient http, String path, String range) {
        Request.Builder request = new Request.Builder().url(origin + path);
        if (range != null) request.header("Range", range);
        return http.newCall(request.build());
    }

    private static void check(Call call, int code, int bytes) throws IOException {
        try (Response r = call.execute()) {
            if (r.code() != code || r.body().bytes().length != bytes) throw new AssertionError("HTTP " + r.code());
        }
    }

    private static void expect(String... requests) {
        if (!seen.equals(Arrays.asList(requests))) throw new AssertionError(seen.toString());
        seen.clear();
    }

    public static void main(String[] args) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        origin = "http://127.0.0.1:" + server.getAddress().getPort();
        server.createContext("/", BilibiliRangeTest::serve);
        server.start();
        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            check(call(client, "/track", null), 567, 0);
            check(call(client, "/track", "bytes=8-"), 403, 0);
            expect("/track:null", "/track:bytes=8-");

            OkHttpClient http = compat("/track");
            check(call(http, "/track", "bytes=1-3"), 206, 3);
            check(call(http, "/other", null), 567, 0);
            expect("/track:bytes=1-3", "/other:null");
            check(call(http, "/track", null), 206, 24);
            check(call(http, "/track", "bytes=8-"), 206, 16);
            check(call(http, "/track", "bytes=24-"), 403, 0);
            expect("/track:bytes=0-0", "/track:bytes=0-23", "/track:bytes=8-23", "/track:bytes=24-");

            check(call(compat("/redirect"), "/redirect", "bytes=5-"), 206, 19);
            expect("/redirect:bytes=0-0", "/track:bytes=0-0", "/redirect:bytes=5-23", "/track:bytes=5-23");
            check(call(compat("/bad-probe"), "/bad-probe", null), 567, 0);
            expect("/bad-probe:bytes=0-0", "/bad-probe:null");
            try {
                check(call(compat("/bad-data"), "/bad-data", "bytes=3-"), 206, 21);
                throw new AssertionError("Accepted wrong response offset");
            } catch (IOException expected) {
                if (!"Unexpected Bilibili media range".equals(expected.getMessage())) throw expected;
            }
            expect("/bad-data:bytes=0-0", "/bad-data:bytes=3-23");

            OkHttpClient shared = compat("/track");
            Callable<Void> load = () -> { check(call(shared, "/track", null), 206, 24); return null; };
            for (Future<Void> result : pool.invokeAll(Arrays.asList(load, load))) result.get();
            expect("/track:bytes=0-0", "/track:bytes=0-23", "/track:bytes=0-23");

            Call pending = call(compat("/cancel"), "/cancel", null);
            Future<?> inFlight = pool.submit(() -> {
                try { check(pending, 206, 24); throw new AssertionError("Ignored cancel"); }
                catch (IOException expected) { if (!pending.isCanceled()) throw new AssertionError(expected); }
            });
            if (!probeStarted.await(4, TimeUnit.SECONDS)) throw new AssertionError("Probe never started");
            pending.cancel();
            releaseProbe.countDown();
            inFlight.get(4, TimeUnit.SECONDS);
            expect("/cancel:bytes=0-0");
            System.out.println("Bilibili range loopback tests passed");
        } finally {
            releaseProbe.countDown();
            pool.shutdownNow();
            server.stop(0);
        }
    }
}
