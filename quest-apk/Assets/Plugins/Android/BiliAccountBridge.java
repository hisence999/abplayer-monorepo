package com.abplayer.xr;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicLong;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Android Keystore AES-256-GCM encrypted persistence for Bilibili and AVM credentials,
 * plus an async HTTPS helper that preserves every Set-Cookie header individually
 * (UnityWebRequest merges duplicate response headers with commas, breaking RFC 6265 Expires dates).
 *
 * Security invariants:
 * - Zero plaintext cookies written to disk or SharedPreferences.
 * - Never logs qrcode_key, SESSDATA, bili_jct, DedeUserID, Cookie, or Authorization.
 * - Enforces HTTPS for real *.bilibili.com hosts.
 */
public final class BiliAccountBridge {
    private static final String KEYSTORE_PROVIDER = "AndroidKeyStore";
    private static final String COOKIE_ALIAS = "com.abplayer.xr.bili.cookies.v1";
    private static final String AVM_ALIAS = "com.abplayer.vr.avm.token.v1";
    private static final String PREFS_NAME = "abplayer_bili_account_v1";
    private static final String PREFS_KEY_JAR = "cookie_jar_enc";
    private static final String PREFS_KEY_AVM = "avm_token_enc";
    private static final String TRANSFORMATION = "AES/GCM/NoPadding";
    private static final int GCM_IV_LENGTH = 12;
    private static final int GCM_TAG_BITS = 128;
    private static final int CONNECT_TIMEOUT_MS = 8000;
    private static final int READ_TIMEOUT_MS = 10000;
    private static final int MAX_BODY_BYTES = 1024 * 1024;

    private static final Object KEY_LOCK = new Object();
    private static final AtomicLong NEXT_REQ_ID = new AtomicLong(1L);
    private static final long RESULT_TTL_MS = 60_000L;
    private static final class PendingEntry {
        final String json;
        final long createdAtMs;
        PendingEntry(String json, long createdAtMs) { this.json = json; this.createdAtMs = createdAtMs; }
    }
    private static final ConcurrentHashMap<Long, PendingEntry> PENDING_RESULTS = new ConcurrentHashMap<>();
    private static final ConcurrentHashMap<Long, Long> CANCELLED_REQS = new ConcurrentHashMap<>();
    private static final ExecutorService HTTP_POOL = Executors.newFixedThreadPool(2);

    private BiliAccountBridge() {}

    public static boolean saveCookieJarJson(Context context, String plainJson) {
        return saveSecret(context, PREFS_KEY_JAR, COOKIE_ALIAS, plainJson);
    }

    public static String loadCookieJarJson(Context context) {
        return loadSecret(context, PREFS_KEY_JAR, COOKIE_ALIAS);
    }

    public static boolean clearCookieJar(Context context) {
        return clearSecret(context, PREFS_KEY_JAR);
    }

    // Origin and token are stored in one authenticated envelope. No mutable
    // preference outside this envelope can redirect the token to another host.
    public static boolean saveAvmCredential(Context context, String credential) {
        return saveSecret(context, PREFS_KEY_AVM, AVM_ALIAS, credential);
    }

    public static String loadAvmCredential(Context context) {
        return loadSecret(context, PREFS_KEY_AVM, AVM_ALIAS);
    }

    private static boolean saveSecret(Context context, String entry, String alias, String plainJson) {
        if (context == null) {
            return false;
        }
        if (plainJson == null || plainJson.trim().isEmpty()) {
            return clearSecret(context, entry);
        }
        for (int attempt = 0; attempt < 2; attempt++) {
            try {
                SecretKey key = getOrCreateSecretKey(alias);
                Cipher cipher = Cipher.getInstance(TRANSFORMATION);
                cipher.init(Cipher.ENCRYPT_MODE, key);
                byte[] iv = cipher.getIV();
                if (iv == null || iv.length != GCM_IV_LENGTH) {
                    return false;
                }
                byte[] cipherBytes = cipher.doFinal(plainJson.getBytes(StandardCharsets.UTF_8));
                byte[] combined = new byte[GCM_IV_LENGTH + cipherBytes.length];
                System.arraycopy(iv, 0, combined, 0, GCM_IV_LENGTH);
                System.arraycopy(cipherBytes, 0, combined, GCM_IV_LENGTH, cipherBytes.length);

                String encoded = Base64.encodeToString(combined, Base64.NO_WRAP);
                SharedPreferences prefs = context.getApplicationContext()
                        .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
                return prefs.edit().putString(entry, encoded).commit();
            } catch (Exception ignored) {
                // Recover from AndroidKeyStore key invalidation/corruption by regenerating the alias once.
                if (attempt == 0) {
                    deleteSecretKey(alias);
                }
            }
        }
        return false;
    }

    private static String loadSecret(Context context, String entry, String alias) {
        if (context == null) {
            return "";
        }
        SharedPreferences prefs = context.getApplicationContext()
                .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        String encoded = prefs.getString(entry, null);
        if (encoded == null || encoded.isEmpty()) {
            return "";
        }
        try {
            byte[] combined = Base64.decode(encoded, Base64.NO_WRAP);
            if (combined.length <= GCM_IV_LENGTH + 16) {
                clearSecret(context, entry);
                return "";
            }
            byte[] iv = new byte[GCM_IV_LENGTH];
            byte[] cipherBytes = new byte[combined.length - GCM_IV_LENGTH];
            System.arraycopy(combined, 0, iv, 0, GCM_IV_LENGTH);
            System.arraycopy(combined, GCM_IV_LENGTH, cipherBytes, 0, cipherBytes.length);

            SecretKey key = loadExistingSecretKey(alias);
            if (key == null) {
                clearSecret(context, entry);
                return "";
            }
            Cipher cipher = Cipher.getInstance(TRANSFORMATION);
            cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(GCM_TAG_BITS, iv));
            byte[] plainBytes = cipher.doFinal(cipherBytes);
            return new String(plainBytes, StandardCharsets.UTF_8);
        } catch (Exception ignored) {
            clearSecret(context, entry);
            deleteSecretKey(alias);
            return "";
        }
    }

    private static boolean clearSecret(Context context, String entry) {
        if (context == null) {
            return false;
        }
        try {
            SharedPreferences prefs = context.getApplicationContext()
                    .getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
            return prefs.edit().remove(entry).commit();
        } catch (Exception ignored) {
            return false;
        }
    }

    /**
     * Starts a non-blocking HTTP(S) GET request on a background thread so Unity's main
     * render loop never stalls, capturing every Set-Cookie header individually.
     */
    public static long startHttpGet(String urlStr, String cookieHeader, String userAgent, String referer) {
        pruneExpiredPendingResults();
        final long reqId = NEXT_REQ_ID.getAndIncrement();
        HTTP_POOL.execute(() -> {
            if (CANCELLED_REQS.remove(reqId) != null) {
                return;
            }
            String resultJson = executeHttpGet(urlStr, cookieHeader, userAgent, referer);
            if (CANCELLED_REQS.remove(reqId) != null) {
                return;
            }
            PENDING_RESULTS.put(reqId, new PendingEntry(resultJson, System.currentTimeMillis()));
        });
        return reqId;
    }

    /**
     * Polls and removes the completed result for a prior startHttpGet call.
     * Always returns "" (never null) while still in flight so Unity JNI CallStatic<string> is safe.
     */
    public static String pollHttpGetResult(long reqId) {
        PendingEntry entry = PENDING_RESULTS.remove(reqId);
        return entry != null && entry.json != null ? entry.json : "";
    }

    /** Discards any completed or in-flight result so secrets are never retained after timeout/cancel. */
    public static void cancelHttpGet(long reqId) {
        if (reqId <= 0) return;
        long now = System.currentTimeMillis();
        PENDING_RESULTS.remove(reqId);
        CANCELLED_REQS.put(reqId, now);
        pruneCancelledReqs(now);
    }

    private static void pruneExpiredPendingResults() {
        long now = System.currentTimeMillis();
        for (Map.Entry<Long, PendingEntry> entry : PENDING_RESULTS.entrySet()) {
            PendingEntry val = entry.getValue();
            if (val == null || (now - val.createdAtMs) > RESULT_TTL_MS) {
                PENDING_RESULTS.remove(entry.getKey());
            }
        }
        pruneCancelledReqs(now);
    }

    private static void pruneCancelledReqs(long now) {
        for (Map.Entry<Long, Long> entry : CANCELLED_REQS.entrySet()) {
            Long ts = entry.getValue();
            if (ts == null || (now - ts) > RESULT_TTL_MS) {
                CANCELLED_REQS.remove(entry.getKey());
            }
        }
        // If still over cap after TTL pruning, evict only the oldest entries instead of clearing recent cancellations.
        while (CANCELLED_REQS.size() > 64) {
            Long oldestKey = null;
            long oldestTs = Long.MAX_VALUE;
            for (Map.Entry<Long, Long> entry : CANCELLED_REQS.entrySet()) {
                long ts = entry.getValue() != null ? entry.getValue() : 0L;
                if (oldestKey == null || ts < oldestTs || (ts == oldestTs && entry.getKey() < oldestKey)) {
                    oldestTs = ts;
                    oldestKey = entry.getKey();
                }
            }
            if (oldestKey == null) break;
            CANCELLED_REQS.remove(oldestKey);
        }
    }

    private static String executeHttpGet(String urlStr, String cookieHeader, String userAgent, String referer) {
        JSONObject out = new JSONObject();
        HttpURLConnection conn = null;
        try {
            if (!isAllowedEndpointUrl(urlStr)) {
                out.put("ok", false);
                out.put("statusCode", 0);
                out.put("error", "endpoint_not_allowed");
                out.put("body", "");
                out.put("setCookies", new JSONArray());
                return out.toString();
            }
            URL url = new URL(urlStr);
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
            conn.setReadTimeout(READ_TIMEOUT_MS);
            conn.setInstanceFollowRedirects(false);
            conn.setUseCaches(false);
            if (userAgent != null && !userAgent.isEmpty()) {
                conn.setRequestProperty("User-Agent", userAgent);
            }
            if (referer != null && !referer.isEmpty()) {
                conn.setRequestProperty("Referer", referer);
            }
            if (cookieHeader != null && !cookieHeader.isEmpty()) {
                conn.setRequestProperty("Cookie", cookieHeader);
            }

            int status = conn.getResponseCode();
            InputStream stream = (status >= 200 && status < 400) ? conn.getInputStream() : conn.getErrorStream();
            String body = readStreamBounded(stream);

            JSONArray setCookies = new JSONArray();
            Map<String, List<String>> headers = conn.getHeaderFields();
            if (headers != null) {
                for (Map.Entry<String, List<String>> entry : headers.entrySet()) {
                    if (entry.getKey() != null && entry.getKey().equalsIgnoreCase("Set-Cookie") && entry.getValue() != null) {
                        for (String rawCookie : entry.getValue()) {
                            if (rawCookie != null && !rawCookie.isEmpty()) {
                                setCookies.put(rawCookie);
                            }
                        }
                    }
                }
            }

            out.put("ok", status >= 200 && status < 300);
            out.put("statusCode", status);
            out.put("body", body);
            out.put("setCookies", setCookies);
            String location = conn.getHeaderField("Location");
            if (location != null) {
                out.put("location", location);
            }
            return out.toString();
        } catch (Exception ex) {
            try {
                out.put("ok", false);
                out.put("statusCode", 0);
                out.put("error", ex.getClass().getSimpleName());
                out.put("body", "");
                out.put("setCookies", new JSONArray());
                return out.toString();
            } catch (Exception ignored) {
                return "{\"ok\":false,\"statusCode\":0,\"error\":\"io\",\"body\":\"\",\"setCookies\":[]}";
            }
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    private static boolean isAllowedEndpointUrl(String urlStr) {
        if (urlStr == null || urlStr.trim().isEmpty()) {
            return false;
        }
        try {
            URI uri = URI.create(urlStr.trim());
            String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.ROOT);
            String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
            if (host.isEmpty()) {
                return false;
            }
            if ("127.0.0.1".equals(host) || "localhost".equals(host) || "::1".equals(host)) {
                return "http".equals(scheme) || "https".equals(scheme);
            }
            if (!"https".equals(scheme)) {
                return false;
            }
            return "bilibili.com".equals(host)
                    || host.endsWith(".bilibili.com")
                    || "b23.tv".equals(host)
                    || host.endsWith(".b23.tv")
                    || "bili2233.cn".equals(host)
                    || host.endsWith(".bili2233.cn");
        } catch (Exception ignored) {
            return false;
        }
    }

    private static String readStreamBounded(InputStream in) throws IOException {
        if (in == null) {
            return "";
        }
        try (InputStream stream = in; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[4096];
            int total = 0;
            int read;
            while ((read = stream.read(buf)) != -1) {
                int remaining = MAX_BODY_BYTES - total;
                if (remaining <= 0) {
                    break;
                }
                int count = Math.min(read, remaining);
                out.write(buf, 0, count);
                total += count;
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private static void deleteSecretKey(String alias) {
        synchronized (KEY_LOCK) {
            try {
                KeyStore ks = KeyStore.getInstance(KEYSTORE_PROVIDER);
                ks.load(null);
                if (ks.containsAlias(alias)) {
                    ks.deleteEntry(alias);
                }
            } catch (Exception ignored) { }
        }
    }

    private static SecretKey loadExistingSecretKey(String alias) throws Exception {
        synchronized (KEY_LOCK) {
            KeyStore ks = KeyStore.getInstance(KEYSTORE_PROVIDER);
            ks.load(null);
            if (!ks.containsAlias(alias)) {
                return null;
            }
            KeyStore.Entry entry = ks.getEntry(alias, null);
            if (entry instanceof KeyStore.SecretKeyEntry) {
                return ((KeyStore.SecretKeyEntry) entry).getSecretKey();
            }
            return null;
        }
    }

    private static SecretKey getOrCreateSecretKey(String alias) throws Exception {
        synchronized (KEY_LOCK) {
            SecretKey existing = loadExistingSecretKey(alias);
            if (existing != null) {
                return existing;
            }
            KeyGenerator keyGen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, KEYSTORE_PROVIDER);
            KeyGenParameterSpec spec = new KeyGenParameterSpec.Builder(
                    alias,
                    KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build();
            keyGen.init(spec);
            return keyGen.generateKey();
        }
    }
}
