package com.abplayer.xr;

import android.opengl.GLES20;
import java.nio.ByteBuffer;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/** Staged exclusively into src/debug. Samples the actual draw buffer immediately before eglSwapBuffers. */
public final class OutputProbe implements VideoOutput.PresentedFrameListener {
    private final PlayerAPI api;
    private final ByteBuffer pixel=ByteBuffer.allocateDirect(4);
    private int frames, badFrames, switches, audioGaps;
    private boolean cadenceOnly;
    private long lastMs = -1;
    private int boundaries, boundaryGaps, gaps;
    private volatile boolean measuring;

    public OutputProbe(PlayerAPI api) { this.api=api; }
    public void start() { api.output.gl.post(() -> { measuring=true; api.output.frameListener=this; }); }
    public void startCadence() { cadenceOnly=true; start(); }
    public synchronized int[] cadence() { return new int[]{frames, boundaries, boundaryGaps, gaps}; }
    public void stop() { api.output.gl.post(() -> { measuring=false; api.output.frameListener=null; }); }
    private int sample(int x,int y) {
        pixel.clear();
        GLES20.glReadPixels(x,y,1,1,GLES20.GL_RGBA,GLES20.GL_UNSIGNED_BYTE,pixel);
        int red=pixel.get(0)&255, blue=pixel.get(2)&255;
        if ((pixel.get(3)&255)<150) return 0;
        return red>100 && red>blue*2 ? 1 : blue>100 && blue>red*2 ? 2 : 0;
    }
    @Override public void onFrame(VideoOutput.Input input,int width,int height,boolean switched) {
        if (!measuring) return;
        if (cadenceOnly) {
            // The seek fixture has 60 fps and one-second closed GOPs. Observe
            // the submitted stereo frame without a synchronous GPU readback.
            long ms = input.frameMs;
            if (input.layout == 0 || ms < 0 || ms == lastMs) return;
            synchronized (this) {
                if (lastMs >= 0 && ms > lastMs) {
                    boolean boundary = ms / 1000 != lastMs / 1000;
                    if (boundary) boundaries++;
                    if (ms - lastMs > 25) {
                        gaps++;
                        if (boundary) boundaryGaps++;
                    }
                }
                lastMs = ms;
                frames++;
            }
            return;
        }
        int y=height/2;
        int a=sample(width/8,y), b=sample(width*3/8,y), c=sample(width*5/8,y), d=sample(width*7/8,y);
        boolean right=input.layout==0 ? a==1 && b==2 && c==1 && d==2 : a==1 && b==1 && c==2 && d==2;
        synchronized (this) { frames++; if (!right) badFrames++; if (switched) switches++; }
        api.main.post(() -> {
            if (measuring && !audible(api.active) && !audible(api.fading)) synchronized(this) { audioGaps++; }
        });
    }
    private boolean audible(PlayerAPI.Slot slot) {
        return slot!=null && slot.player!=null && slot.player.getAudioFormat()!=null && slot.player.isPlaying() && slot.player.getVolume()>.001f;
    }
    public synchronized int[] samples() { return new int[]{frames,badFrames,switches,audioGaps}; }
    public int decoderCount() {
        int[] count={-1}; CountDownLatch done=new CountDownLatch(1);
        api.main.post(() -> {
            count[0]=0;
            for (PlayerAPI.Slot s : new PlayerAPI.Slot[]{api.active,api.spare,api.fading}) if (s!=null && s.player!=null) count[0]++;
            done.countDown();
        });
        try { if (!done.await(2,TimeUnit.SECONDS)) return -1; }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); return -1; }
        return count[0];
    }
}
