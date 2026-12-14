package com.abplayer.xr.debugrec;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.util.Log;

import java.io.File;

/**
 * Modular Android MediaProjection screen recorder bridge for ABPlayer Field Debug.
 * Excluded cleanly from builds when ABPLAYER_FIELD_DEBUG is disabled.
 */
public final class ScreenRecorder {
    static final String TAG = "ABPlayerFieldDebugRec";

    public static final int STATE_IDLE = 0;
    public static final int STATE_REQUESTING = 1;
    public static final int STATE_RECORDING = 2;
    public static final int STATE_STOPPING = 3;

    private static final Object LOCK = new Object();
    private static volatile int state = STATE_IDLE;
    private static volatile String lastError = "";
    private static volatile String lastOutputPath = "";
    private static volatile String recordedResolution = "";
    private static volatile long startedAtMs = 0L;

    static volatile String pendingOutputPath = "";
    static volatile int pendingMaxWidth = 1280;
    static volatile int pendingMaxHeight = 720;
    static volatile int pendingFps = 30;
    static volatile int pendingBitrate = 6_000_000;

    private static Context appContext;

    private ScreenRecorder() {}

    public static boolean start(Activity unityActivity, String outputPath, int maxWidth, int maxHeight, int fps, int bitrate) {
        if (unityActivity == null || outputPath == null || outputPath.isEmpty()) {
            lastError = "invalid_arguments";
            return false;
        }
        synchronized (LOCK) {
            if (state != STATE_IDLE) {
                lastError = "already_active";
                return false;
            }
            appContext = unityActivity.getApplicationContext();
            File outFile = new File(outputPath);
            File parent = outFile.getParentFile();
            if (parent != null && !parent.exists() && !parent.mkdirs()) {
                lastError = "mkdir_failed";
                return false;
            }
            pendingOutputPath = outputPath;
            pendingMaxWidth = Math.max(320, maxWidth);
            pendingMaxHeight = Math.max(240, maxHeight);
            pendingFps = Math.max(15, Math.min(60, fps));
            pendingBitrate = Math.max(1_000_000, Math.min(20_000_000, bitrate));
            lastError = "";
            lastOutputPath = outputPath;
            recordedResolution = "";
            startedAtMs = 0L;
            state = STATE_REQUESTING;
        }

        try {
            Intent intent = new Intent(unityActivity, ScreenRecordActivity.class);
            intent.addFlags(Intent.FLAG_ACTIVITY_NO_ANIMATION);
            unityActivity.startActivity(intent);
            return true;
        } catch (Throwable t) {
            Log.e(TAG, "Failed to launch screen capture consent activity", t);
            fail("launch_consent_failed:" + t.getClass().getSimpleName());
            return false;
        }
    }

    public static void stop() {
        Context ctx;
        synchronized (LOCK) {
            if (state == STATE_IDLE || state == STATE_STOPPING) return;
            if (state == STATE_REQUESTING) {
                state = STATE_IDLE;
                lastError = "cancelled_while_requesting";
                return;
            }
            state = STATE_STOPPING;
            ctx = appContext;
        }
        if (ctx != null) {
            try {
                Intent stopIntent = new Intent(ctx, ScreenRecordService.class);
                stopIntent.setAction(ScreenRecordService.ACTION_STOP);
                ctx.startService(stopIntent);
            } catch (Throwable t) {
                Log.e(TAG, "Failed to dispatch stop intent", t);
                ScreenRecordService.stopActiveNow();
            }
        } else {
            ScreenRecordService.stopActiveNow();
        }
    }

    public static int getState() { return state; }
    public static boolean isRecording() { return state == STATE_RECORDING; }
    public static String getLastError() { return lastError != null ? lastError : ""; }
    public static String getLastOutputPath() { return lastOutputPath != null ? lastOutputPath : ""; }
    public static String getRecordedResolution() { return recordedResolution != null ? recordedResolution : ""; }
    public static long getStartedAtMs() { return startedAtMs; }

    static void onConsentGranted(Context context, int resultCode, Intent resultData) {
        synchronized (LOCK) {
            if (state != STATE_REQUESTING) {
                Log.w(TAG, "Consent returned after request was cancelled");
                return;
            }
            appContext = context.getApplicationContext();
        }
        try {
            Intent svc = new Intent(context, ScreenRecordService.class);
            svc.setAction(ScreenRecordService.ACTION_START);
            svc.putExtra(ScreenRecordService.EXTRA_RESULT_CODE, resultCode);
            svc.putExtra(ScreenRecordService.EXTRA_RESULT_DATA, resultData);
            svc.putExtra(ScreenRecordService.EXTRA_OUTPUT_PATH, pendingOutputPath);
            svc.putExtra(ScreenRecordService.EXTRA_MAX_WIDTH, pendingMaxWidth);
            svc.putExtra(ScreenRecordService.EXTRA_MAX_HEIGHT, pendingMaxHeight);
            svc.putExtra(ScreenRecordService.EXTRA_FPS, pendingFps);
            svc.putExtra(ScreenRecordService.EXTRA_BITRATE, pendingBitrate);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(svc);
            } else {
                context.startService(svc);
            }
        } catch (Throwable t) {
            Log.e(TAG, "Failed to start foreground recording service", t);
            fail("start_service_failed:" + t.getClass().getSimpleName() + ":" + t.getMessage());
        }
    }

    static void onRecordingStarted(String resolution, long elapsedMs) {
        synchronized (LOCK) {
            recordedResolution = resolution;
            startedAtMs = elapsedMs;
            lastError = "";
            state = STATE_RECORDING;
        }
        Log.i(TAG, "Screen recording started: " + resolution + " -> " + lastOutputPath);
    }

    static void onRecordingStopped(String errorOrEmpty) {
        synchronized (LOCK) {
            if (errorOrEmpty != null && !errorOrEmpty.isEmpty()) {
                lastError = errorOrEmpty;
            }
            state = STATE_IDLE;
        }
        Log.i(TAG, "Screen recording stopped. error=" + (errorOrEmpty == null ? "" : errorOrEmpty));
    }

    static void fail(String reason) {
        synchronized (LOCK) {
            lastError = reason != null ? reason : "unknown_error";
            state = STATE_IDLE;
        }
        Log.w(TAG, "Screen recording failed: " + lastError);
    }
}
