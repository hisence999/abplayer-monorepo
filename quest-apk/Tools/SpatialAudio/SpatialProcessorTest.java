package com.abplayer.xr;

import androidx.media3.common.C;
import androidx.media3.common.audio.AudioProcessor.AudioFormat;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** Run on a JVM with the app's compiled Android plug-ins and Media3 compile classpath.
 * Uses the same PCM processors as Renderers.buildAudioSink, without an Android audio device.
 */
public final class SpatialProcessorTest {
    private static void check(boolean pass, String message) {
        if (!pass) throw new AssertionError(message);
    }

    private static ByteBuffer buffer(int size) {
        return ByteBuffer.allocateDirect(size).order(ByteOrder.nativeOrder());
    }

    private static void tracks() throws Exception {
        SpatialAudio.setMode(SpatialAudio.MODE_OFF);
        SpatialAudio.setPreset(0);
        SpatialAudioProcessor processor = new SpatialAudioProcessor(SpatialAudio.CONTROL);
        for (int channels : new int[]{2, 1, 2}) {
            int rate = channels == 1 ? 44100 : 48000;
            AudioFormat out = processor.configure(new AudioFormat(rate, channels, C.ENCODING_PCM_16BIT));
            check(out.channelCount == 2 && out.sampleRate == rate && out.encoding == C.ENCODING_PCM_16BIT,
                    "changing tracks changed PCM rate or format");
            processor.flush();
            short[] samples = {Short.MIN_VALUE, 72, -44, Short.MAX_VALUE};
            ByteBuffer input = buffer(12);
            input.putInt(0x12345678);
            for (short sample : samples) input.putShort(sample);
            input.position(4);
            processor.queueInput(input);
            ByteBuffer pcm = processor.getOutput();
            check(!input.hasRemaining(), "PCM not consumed");
            for (short sample : samples) {
                check(pcm.getShort() == sample, "bypass is not bit exact");
                if (channels == 1) check(pcm.getShort() == sample, "mono not duplicated");
            }
            check(!pcm.hasRemaining(), "extra PCM samples");
        }
        check(processor.configure(new AudioFormat(48000, 6, C.ENCODING_PCM_16BIT)) == AudioFormat.NOT_SET,
                "unexpected surround processing");
        check(processor.configure(new AudioFormat(48000, 2, C.ENCODING_PCM_FLOAT)) == AudioFormat.NOT_SET,
                "unexpected float processing");
        processor.reset();
    }

    private static void anchored(int side) throws Exception {
        SpatialAudio.setMode(SpatialAudio.MODE_ANCHORED);
        SpatialAudio.setListenerPose(side * .866f, 0, .5f, side < 0 ? -1 : .5f, 0, side < 0 ? 0 : .866f,
                side < 0 ? -.5f : 1, 0, side < 0 ? .866f : 0, 0, 0, 0);
        SpatialAudioProcessor processor = new SpatialAudioProcessor(SpatialAudio.CONTROL);
        processor.configure(new AudioFormat(48000, 1, C.ENCODING_PCM_16BIT));
        processor.flush();
        ByteBuffer input = buffer(9600);
        input.putShort(0, (short) 24000);
        processor.queueInput(input);
        ByteBuffer pcm = processor.getOutput();
        double left = 0, right = 0;
        while (pcm.hasRemaining()) {
            double l = pcm.getShort(), r = pcm.getShort();
            left += l * l;
            right += r * r;
        }
        check(side < 0 ? left > 2 * right : right > 2 * left, "wrong anchored ear");
        processor.reset();
    }

    private static void sync(boolean floating, float speed) throws Exception {
        SpatialAudio.setSyncDelayMs(122);
        SpatialAudio.setSyncSpeed(speed);
        int channels = floating ? 6 : 2, bytes = floating ? 4 : 2;
        var delay = new SpatialAudioProcessor.SyncDelayProcessor();
        delay.configure(new AudioFormat(48000, channels, floating ? C.ENCODING_PCM_FLOAT : C.ENCODING_PCM_16BIT));
        delay.flush();
        check(SpatialAudio.syncAudioActive, "sync processor not registered");
        int offset = Math.round(122 * 48 * speed) * channels;
        ByteBuffer input = buffer((offset + channels) * bytes);
        if (floating) input.putFloat(0, .5f);
        else input.putShort(0, (short) 14000);
        // A second pulse is still in the delay ring when the seek flushes it.
        if (floating) input.putFloat(input.capacity() - bytes, .5f);
        else input.putShort(input.capacity() - bytes, (short) 14000);
        for (int pass = 0; pass < 2; pass++) {
            delay.queueInput(input);
            ByteBuffer pcm = delay.getOutput();
            for (int i = 0; i < offset + channels; i++) {
                float value = floating ? pcm.getFloat() : pcm.getShort();
                float expected = pass == 0 && i == offset ? (floating ? .5f : 14000) : 0;
                check(value == expected, "wrong sync delay or stale samples after seek");
            }
            delay.flush();
            input = buffer(input.capacity());
        }
        delay.reset();
        check(!SpatialAudio.syncAudioActive, "sync processor remains registered");
    }

    public static void main(String[] args) throws Exception {
        check(!SpatialAudioProcessor.usableTimestamp(-1, 0xffff_fff0L, 50, 48000), "initial underflow");
        check(SpatialAudioProcessor.usableTimestamp(-1, 229, 256, 48000), "new audio track");
        check(!SpatialAudioProcessor.usableTimestamp(229, 164, 0, 48000), "small regression");
        check(!SpatialAudioProcessor.usableTimestamp(229, 0xffff_fff0L, 0, 48000), "old clock on resume");
        check(SpatialAudioProcessor.usableTimestamp(229, 229, 0, 48000), "paused clock");
        check(SpatialAudioProcessor.usableTimestamp(229, 25798, 0, 48000), "next valid poll");
        check(SpatialAudioProcessor.usableTimestamp(0xffff_fff0L, 180, 0, 48000), "real clock wrap");
        tracks();
        anchored(-1);
        anchored(1);
        sync(false, 1);
        sync(true, 1.5f);
        System.out.println("PASS Media3 PCM track changes, spatial routing and sync delay");
    }
}
