package com.abplayer.xr;

import android.graphics.PixelFormat;
import android.hardware.HardwareBuffer;
import android.hardware.SyncFence;
import android.media.Image;
import android.media.ImageReader;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.view.Surface;
import java.io.IOException;
import java.time.Duration;
import java.util.concurrent.atomic.AtomicBoolean;

/** Targets an RGBA HardwareBuffer allocation that Unity imports into Vulkan for lighting or on-device 3D RGB. */
final class HardwareFrames {
    static final int WIDTH = 1280, HEIGHT = 360, MAX_IMAGES = 10;
    static final int HIGHRES_MAX_IMAGES = 5;
    private static final long FENCE_WAIT_MS = 12L;
    // PlayerAPI has one submission slot across readers, including during a surface replacement.
    private static final AtomicBoolean SUBMITTING = new AtomicBoolean();

    final int width;
    final int height;
    final int maxImages;
    private final ImageReader reader;
    private final PlayerAPI api;
    private final Handler glHandler;
    private final HandlerThread fenceThread;
    private final Handler fenceHandler;
    private VideoOutput.Input source;
    private long sourceFrameSeq;
    private long sourceMediaMs = -1L;
    private int sourceGeneration;
    private boolean sourceFullRgb;
    private boolean sourceNotifyUnityOnly;
    private Runnable onPublished;
    private boolean publishing;
    private boolean closed;

    HardwareFrames(PlayerAPI api, Handler handler) {
        this(api, handler, WIDTH, HEIGHT, MAX_IMAGES);
    }

    HardwareFrames(PlayerAPI api, Handler handler, int width, int height, int maxImages) {
        this.api = api;
        this.glHandler = handler;
        this.width = Math.max(64, width & ~1);
        this.height = Math.max(64, height & ~1);
        this.maxImages = Math.max(3, maxImages);
        this.reader = ImageReader.newInstance(
            this.width, this.height, PixelFormat.RGBA_8888,
            this.maxImages, HardwareBuffer.USAGE_GPU_SAMPLED_IMAGE);
        fenceThread = new HandlerThread("ABPlayer fence publish", android.os.Process.THREAD_PRIORITY_DEFAULT);
        fenceThread.start();
        fenceHandler = new Handler(fenceThread.getLooper());
        reader.setOnImageAvailableListener(ignored -> publish(), fenceHandler);
    }

    Surface surface() { return reader.getSurface(); }

    synchronized boolean begin(VideoOutput.Input frame, long frameSeq, long mediaMs, int generation,
                               boolean fullRgb, boolean notifyUnityOnly, boolean switched, Runnable onPublished) {
        if (closed || source != null || publishing || SUBMITTING.get() ||
                PlayerAPI.awaitingTextureCallback(reader, maxImages)) return false;
        source = frame;
        sourceFrameSeq = frameSeq;
        sourceMediaMs = mediaMs;
        sourceGeneration = generation;
        sourceFullRgb = fullRgb;
        sourceNotifyUnityOnly = notifyUnityOnly;
        this.onPublished = onPublished;
        return true;
    }

    synchronized void cancelDraw() { source = null; onPublished = null; }

    private void publish() {
        VideoOutput.Input owner;
        synchronized (this) {
            if (closed) return;
            owner = source;
            publishing = true;
        }
        Image image = null;
        boolean reserved = false;
        boolean handedOff = false;
        try {
            image = reader.acquireNextImage();
            if (image == null || owner == null || !owner.live) return;
            if (Build.VERSION.SDK_INT >= 33) {
                try (SyncFence fence = image.getFence()) {
                    if (fence.isValid() && !fence.await(Duration.ofMillis(FENCE_WAIT_MS))) return;
                }
            }
            long seq, ptsMs;
            int gen;
            boolean fullRgb, notifyUnityOnly;
            Runnable publishedCb;
            synchronized (this) {
                if (closed || source == null || !owner.live) return;
                if (!SUBMITTING.compareAndSet(false, true)) return;
                reserved = true;
                seq = sourceFrameSeq;
                ptsMs = sourceMediaMs;
                gen = sourceGeneration;
                fullRgb = sourceFullRgb;
                notifyUnityOnly = sourceNotifyUnityOnly;
                publishedCb = onPublished;
            }
            String tag = owner.tag(seq + "," + ptsMs + "," + gen + "," + (fullRgb ? 1 : 0));
            HardwareBuffer buffer = image.getHardwareBuffer();
            if (buffer == null) return;
            handedOff = true;
            boolean submitted = api.submitBuffer(tag, reader, image, buffer, maxImages);
            if (submitted && notifyUnityOnly && publishedCb != null) glHandler.post(publishedCb);
        } catch (IOException e) {
            android.util.Log.e("ABPlayerLighting", "Cannot obtain the hardware frame fence", e);
        } finally {
            if (reserved) SUBMITTING.set(false);
            if (image != null && !handedOff) image.close();
            synchronized (this) {
                if (image != null) cancelDraw();
                publishing = false;
            }
        }
    }

    synchronized void close() {
        if (closed) return;
        closed = true;
        cancelDraw();
        reader.setOnImageAvailableListener(null, null);
        // A fence wait may still own an image that submitBuffer has not leased yet.
        fenceHandler.post(() -> PlayerAPI.retireReader(reader));
        fenceThread.quitSafely();
    }
}
