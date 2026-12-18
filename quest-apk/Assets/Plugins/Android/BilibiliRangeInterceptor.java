package com.abplayer.xr;

import java.io.IOException;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import okhttp3.HttpUrl;
import okhttp3.Interceptor;
import okhttp3.Request;
import okhttp3.Response;

/** Some Bilibili DASH mirrors require both byte positions, including on the first GET. */
final class BilibiliRangeInterceptor implements Interceptor {
    private static final Pattern OPEN_RANGE = Pattern.compile("bytes=(\\d+)-", Pattern.CASE_INSENSITIVE);
    private static final Pattern PROBE_RANGE = Pattern.compile("bytes 0-0/(\\d+)", Pattern.CASE_INSENSITIVE);
    private final HttpUrl mediaUrl;
    private long length; // Per track and mirror. 0 = unknown, -1 = use normal Media3 requests.

    BilibiliRangeInterceptor(String activeUrl) {
        mediaUrl = HttpUrl.parse(activeUrl);
    }

    @Override public Response intercept(Chain chain) throws IOException {
        Request request = chain.request();
        if (!"GET".equals(request.method()) || !request.url().equals(mediaUrl)) return chain.proceed(request);
        long start = 0;
        String range = request.header("Range");
        if (range != null) {
            Matcher open = OPEN_RANGE.matcher(range);
            // Keep Media3's explicit bounds and never change a suffix or multipart request.
            if (!open.matches() || request.headers("Range").size() != 1) return chain.proceed(request);
            try { start = Long.parseLong(open.group(1)); }
            catch (NumberFormatException invalid) { return chain.proceed(request); }
        }

        long total = contentLength(chain);
        if (chain.call().isCanceled()) throw new IOException("Canceled");
        if (start >= total) return chain.proceed(request); // Also preserve Media3's 416/EOF handling.
        String bounds = start + "-" + (total - 1);
        Response response = chain.proceed(request.newBuilder().header("Range", "bytes=" + bounds).build());
        if (response.code() == 206 && (!("bytes " + bounds + "/" + total).equalsIgnoreCase(response.header("Content-Range"))
                || !matchesLength(response, total - start))) {
            response.close();
            throw new IOException("Unexpected Bilibili media range");
        }
        return response;
    }

    // Use the same application chain so slot cancellation, redirects and per-hop headers apply
    // to both requests. Close the one-byte response before sending a second request on this call.
    private synchronized long contentLength(Chain chain) throws IOException {
        if (length != 0) return length;
        if (chain.call().isCanceled()) throw new IOException("Canceled");
        Request probe = chain.request().newBuilder().header("Range", "bytes=0-0").build();
        try (Response response = chain.proceed(probe)) {
            String value = response.header("Content-Range");
            if (response.code() == 206 && value != null && matchesLength(response, 1)) {
                Matcher match = PROBE_RANGE.matcher(value);
                if (match.matches()) {
                    try { length = Long.parseLong(match.group(1)); }
                    catch (NumberFormatException invalid) { /* Unsupported length. */ }
                }
            }
        }
        if (length <= 0) length = -1;
        return length;
    }

    private static boolean matchesLength(Response response, long expected) {
        long actual = response.body().contentLength();
        return actual < 0 || actual == expected;
    }
}
