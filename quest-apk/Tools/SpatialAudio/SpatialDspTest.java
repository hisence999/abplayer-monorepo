package com.abplayer.xr;

import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Random;

/** JVM checks for SpatialDsp. Run through Tools/SpatialAudio/run-tests.ps1. */
public final class SpatialDspTest {
    private static final int RATE = 48000, OFF = SpatialDsp.MODE_OFF, SPATIAL = SpatialDsp.MODE_SPATIAL,
        ANCHORED = SpatialDsp.MODE_ANCHORED;
    private static final int STANDARD = 0, CINEMA = 1, DIALOGUE = 2, NIGHT = 3;
    /** Woodworth: head radius over the speed of sound, in samples. */
    private static final double ITD_SCALE = 0.0875 / 343.0 * RATE;
    private static int failures;

    public static void main(String[] args) throws Exception {
        transparent();
        centredSpeechStaysNeutral();
        impulseDelayFollowsWoodworth();
        broadbandCuesGrowWithAngle();
        spatialModeIgnoresTheHead();
        sourceBehindIsDuller();
        predictionLeadsTheHead();
        turnMatchesRotationMatrix();
        if (args.length > 0 && !args[0].isEmpty()) poseVectors(Paths.get(args[0]));
        headMotionIsSmooth();
        switchingIsSmooth();
        chunkingDoesNotMatter();
        neverClips();
        presetsShapeTheSound();
        loudnessStaysPut();
        badPosesAreIgnored();
        flushLeavesNothingBehind();
        newPlayerStartsInMode();
        environmentReverbShapesTailAndStaysStable();
        environmentReverbSwitchingIsSmooth();
        environmentReverbRespectsOffTransparent();
        lowSampleRatesStayFiniteAndAudible();
        speed();
        System.out.println(failures == 0 ? "ALL PASS" : failures + " FAILED");
        System.exit(failures == 0 ? 0 : 1);
    }

    private static void check(String name, boolean ok, String detail) {
        System.out.println((ok ? "PASS  " : "FAIL  ") + name + "  [" + detail + "]");
        if (!ok) failures++;
    }

    // ---- signals -------------------------------------------------------------------------------

    private static float[] noise(int frames, long seed, double rms) {
        Random random = new Random(seed);
        float[] out = new float[frames];
        for (int i = 0; i < frames; i++) out[i] = (float) (random.nextGaussian() * rms);
        return out;
    }

    private static float[] sine(int frames, double hz, double amplitude) {
        float[] out = new float[frames];
        for (int i = 0; i < frames; i++) out[i] = (float) (amplitude * Math.sin(2 * Math.PI * hz * i / RATE));
        return out;
    }

    private static float[] stereo(float[] left, float[] right) {
        float[] out = new float[2 * left.length];
        for (int i = 0; i < left.length; i++) {
            out[2 * i] = left[i];
            out[2 * i + 1] = right[i];
        }
        return out;
    }

    private static float[] channel(float[] interleaved, int index) {
        float[] out = new float[interleaved.length / 2];
        for (int i = 0; i < out.length; i++) out[i] = interleaved[2 * i + index];
        return out;
    }

    private static float[] scaled(float[] in, double by) {
        float[] out = new float[in.length];
        for (int i = 0; i < in.length; i++) out[i] = (float) (in[i] * by);
        return out;
    }

    // ---- driving the renderer ------------------------------------------------------------------

    private static SpatialDsp.Control control(int mode, int preset) {
        SpatialDsp.Control control = new SpatialDsp.Control();
        control.setMode(mode);
        control.setPreset(preset);
        return control;
    }

    /** The listener has turned {@code yaw} degrees to the right of a stage that is straight ahead in the room. */
    private static void face(SpatialDsp.Control control, double yaw, long nanos) {
        double centre = Math.toRadians(-yaw), spread = Math.toRadians(30);
        control.setPose((float) Math.sin(centre), 0f, (float) Math.cos(centre),
            (float) Math.sin(centre - spread), 0f, (float) Math.cos(centre - spread),
            (float) Math.sin(centre + spread), 0f, (float) Math.cos(centre + spread), 0f, 0f, 0f, nanos);
    }

    private static float[] run(SpatialDsp dsp, float[] in, int chunk) {
        float[] out = new float[in.length], a = new float[2 * chunk], b = new float[2 * chunk];
        int frames = in.length / 2;
        for (int done = 0; done < frames; done += chunk) {
            int count = Math.min(chunk, frames - done);
            System.arraycopy(in, 2 * done, a, 0, 2 * count);
            dsp.process(a, b, count, (long) (done * 1e9 / RATE));
            System.arraycopy(b, 0, out, 2 * done, 2 * count);
        }
        return out;
    }

    private static float[] render(int mode, int preset, double yaw, float[] in) {
        SpatialDsp.Control control = control(mode, preset);
        face(control, yaw, 0);
        return run(new SpatialDsp(RATE, control), in, 1024);
    }

    // ---- measurements --------------------------------------------------------------------------

    private static void fft(double[] re, double[] im) {
        int n = re.length;
        for (int i = 1, j = 0; i < n; i++) {
            int bit = n >> 1;
            for (; (j & bit) != 0; bit >>= 1) j ^= bit;
            j ^= bit;
            if (i < j) {
                double t = re[i]; re[i] = re[j]; re[j] = t;
                t = im[i]; im[i] = im[j]; im[j] = t;
            }
        }
        for (int len = 2; len <= n; len <<= 1) {
            double angle = -2 * Math.PI / len, stepRe = Math.cos(angle), stepIm = Math.sin(angle);
            for (int i = 0; i < n; i += len) {
                double wRe = 1, wIm = 0;
                for (int k = 0; k < len / 2; k++) {
                    int p = i + k, q = p + len / 2;
                    double vRe = re[q] * wRe - im[q] * wIm, vIm = re[q] * wIm + im[q] * wRe;
                    re[q] = re[p] - vRe; im[q] = im[p] - vIm;
                    re[p] += vRe; im[p] += vIm;
                    double next = wRe * stepRe - wIm * stepIm;
                    wIm = wRe * stepIm + wIm * stepRe;
                    wRe = next;
                }
            }
        }
    }

    /** Mean power in a band, in dB, averaged over Hann-windowed segments. The first {@code skip} frames are left out. */
    private static double band(float[] x, int skip, double lo, double hi) {
        int n = 8192, segments = 0;
        double[] power = new double[n / 2], re = new double[n], im = new double[n];
        for (int start = skip; start + n <= x.length; start += n / 2, segments++) {
            for (int i = 0; i < n; i++) {
                re[i] = x[start + i] * (0.5 - 0.5 * Math.cos(2 * Math.PI * i / n));
                im[i] = 0;
            }
            fft(re, im);
            for (int i = 0; i < n / 2; i++) power[i] += re[i] * re[i] + im[i] * im[i];
        }
        if (segments == 0) throw new IllegalArgumentException("signal too short");
        double sum = 0;
        int bins = 0;
        for (int i = (int) Math.ceil(lo * n / RATE); i <= (int) Math.floor(hi * n / RATE) && i < n / 2; i++, bins++) sum += power[i];
        return 10 * Math.log10(sum / bins / segments + 1e-30);
    }

    private static double level(float[] x, int skip) {
        double sum = 0;
        for (int i = skip; i < x.length; i++) sum += (double) x[i] * x[i];
        return 10 * Math.log10(sum / (x.length - skip) + 1e-30);
    }

    private static double levelRange(float[] x, int from, int to) {
        double sum = 0;
        for (int i = from; i < to; i++) sum += (double) x[i] * x[i];
        return 10 * Math.log10(sum / Math.max(1, to - from) + 1e-30);
    }

    /** How many samples {@code b} trails {@code a}, from the cross-correlation peak. */
    private static double lag(float[] a, float[] b, int skip, int reach) {
        double[] score = new double[2 * reach + 1];
        int best = 0;
        for (int k = -reach; k <= reach; k++) {
            double sum = 0;
            for (int i = skip + reach; i < a.length - reach; i++) sum += (double) a[i] * b[i + k];
            score[k + reach] = sum;
            if (sum > score[best]) best = k + reach;
        }
        if (best == 0 || best == 2 * reach) return best - reach;
        double before = score[best - 1], at = score[best], after = score[best + 1];
        return best - reach + 0.5 * (before - after) / (before - 2 * at + after);
    }

    private static int peak(float[] x, int from, int to) {
        int best = from;
        for (int i = from; i < to; i++) if (Math.abs(x[i]) > Math.abs(x[best])) best = i;
        return best;
    }

    private static double curvature(float[] x, int from) {
        double worst = 0;
        for (int i = from + 2; i < x.length; i++) worst = Math.max(worst, Math.abs(x[i] - 2.0 * x[i - 1] + x[i - 2]));
        return worst;
    }

    private static double peakOf(float[] x) {
        double worst = 0;
        for (float v : x) {
            if (Float.isNaN(v) || Float.isInfinite(v)) return Double.POSITIVE_INFINITY;
            worst = Math.max(worst, Math.abs(v));
        }
        return worst;
    }

    private static double woodworth(double degrees) {
        double lateral = Math.toRadians(degrees);
        return ITD_SCALE * (lateral + Math.sin(lateral));
    }

    private static String fmt(double v) { return String.format(java.util.Locale.ROOT, "%.2f", v); }

    // ---- checks --------------------------------------------------------------------------------

    private static void transparent() {
        float[] in = stereo(noise(20000, 1, 0.2), noise(20000, 2, 0.2)), out = new float[in.length];
        SpatialDsp dsp = new SpatialDsp(RATE, control(OFF, STANDARD));
        boolean altered = dsp.process(in, out, 20000, 0);
        check("off + Standard is untouched", !altered && java.util.Arrays.equals(in, out), "altered=" + altered);
    }

    private static void centredSpeechStaysNeutral() {
        float[] voice = noise(6 * RATE, 3, 0.1), in = stereo(voice, voice), out = render(SPATIAL, STANDARD, 0, in);
        float[] left = channel(out, 0), right = channel(out, 1);
        double worst = 0;
        StringBuilder detail = new StringBuilder();
        for (double centre = 125; centre <= 8000; centre *= 2) {
            double lo = centre / Math.sqrt(2), hi = centre * Math.sqrt(2);
            double gainLeft = band(left, RATE / 4, lo, hi) - band(voice, RATE / 4, lo, hi);
            double gainRight = band(right, RATE / 4, lo, hi) - band(voice, RATE / 4, lo, hi);
            worst = Math.max(worst, Math.max(Math.abs(gainLeft), Math.abs(gainRight)));
            detail.append((int) centre).append("Hz ").append(fmt(gainLeft)).append("/").append(fmt(gainRight)).append(" dB  ");
        }
        check("centred speech keeps its tone in spatial mode (octaves within 1 dB)", worst <= 1.0, detail.toString().trim());
        check("centred speech sits in the middle", Math.abs(lag(left, right, RATE / 4, 40)) < 0.25, "lag " + fmt(lag(left, right, RATE / 4, 40)));
    }

    private static void impulseDelayFollowsWoodworth() {
        float[] click = new float[2048];
        click[300] = 0.5f;
        float[] in = stereo(click, click);
        double worst = 0;
        StringBuilder detail = new StringBuilder();
        for (int yaw = -90; yaw <= 90; yaw += 15) {
            float[] out = render(ANCHORED, STANDARD, yaw, in);
            // Head turned right puts the screen on the left, so the left ear hears it first.
            int measured = peak(channel(out, 1), 280, 400) - peak(channel(out, 0), 280, 400);
            double expected = Math.signum(yaw) * woodworth(Math.abs(yaw));
            worst = Math.max(worst, Math.abs(measured - expected));
            detail.append(yaw).append("deg ").append(measured).append(" vs ").append(fmt(expected)).append("  ");
        }
        check("interaural delay follows Woodworth within 1.5 samples", worst <= 1.5, detail.toString().trim());
    }

    private static void broadbandCuesGrowWithAngle() {
        float[] voice = noise(3 * RATE, 4, 0.1), in = stereo(voice, voice);
        double lastLag = -1, lastHigh = -1;
        boolean rising = true, bounded = true;
        StringBuilder detail = new StringBuilder();
        for (int yaw = 0; yaw <= 90; yaw += 15) {
            float[] out = render(ANCHORED, STANDARD, yaw, in), left = channel(out, 0), right = channel(out, 1);
            double delay = lag(left, right, RATE / 4, 60), high = band(left, RATE / 4, 3000, 6000) - band(right, RATE / 4, 3000, 6000),
                lowBand = band(left, RATE / 4, 100, 300) - band(right, RATE / 4, 100, 300);
            detail.append(yaw).append("deg lag ").append(fmt(delay)).append(" ild ").append(fmt(high)).append("/").append(fmt(lowBand)).append("  ");
            rising &= delay > lastLag && (yaw > 60 || high > lastHigh);
            if (yaw > 0) bounded &= delay >= 0.9 * woodworth(yaw) && delay <= 1.7 * woodworth(yaw);
            bounded &= Math.abs(lowBand) < 2.0;
            if (yaw == 60) bounded &= high >= 8 && high <= 25;
            lastLag = delay;
            lastHigh = high;
        }
        check("delay and high-frequency level difference grow as the head turns away", rising, detail.toString().trim());
        check("cues stay in a human range (delay 0.9-1.7x Woodworth, 8-25 dB at 60deg, bass within 2 dB)", bounded, "see above");

        float[] toLeft = render(ANCHORED, STANDARD, 50, in), toRight = render(ANCHORED, STANDARD, -50, in);
        double a = band(channel(toLeft, 0), RATE / 4, 3000, 6000) - band(channel(toLeft, 1), RATE / 4, 3000, 6000);
        double b = band(channel(toRight, 1), RATE / 4, 3000, 6000) - band(channel(toRight, 0), RATE / 4, 3000, 6000);
        double lagA = lag(channel(toLeft, 0), channel(toLeft, 1), RATE / 4, 60), lagB = lag(channel(toRight, 1), channel(toRight, 0), RATE / 4, 60);
        check("left and right turns mirror each other", Math.abs(a - b) < 0.5 && Math.abs(lagA - lagB) < 0.5 && a > 6 && lagA > 10,
            "ild " + fmt(a) + " vs " + fmt(b) + ", lag " + fmt(lagA) + " vs " + fmt(lagB));
    }

    private static void spatialModeIgnoresTheHead() {
        float[] click = new float[2048];
        click[300] = 0.5f;
        float[] out = render(SPATIAL, STANDARD, 60, stereo(click, click));
        int difference = peak(channel(out, 1), 280, 400) - peak(channel(out, 0), 280, 400);
        check("spatial mode keeps the stage in front of the nose", difference == 0, "peak offset " + difference);
    }

    private static void sourceBehindIsDuller() {
        float[] voice = noise(3 * RATE, 5, 0.1), in = stereo(voice, voice);
        float[] front = channel(render(ANCHORED, STANDARD, 0, in), 0), back = channel(render(ANCHORED, STANDARD, 180, in), 0);
        double high = band(back, RATE / 4, 6000, 12000) - band(front, RATE / 4, 6000, 12000);
        double lowBand = band(back, RATE / 4, 100, 400) - band(front, RATE / 4, 100, 400);
        check("a screen behind the listener loses 3-9 dB of treble and no bass", high <= -3 && high >= -9 && Math.abs(lowBand) < 1,
            "treble " + fmt(high) + " dB, bass " + fmt(lowBand) + " dB");
    }

    private static void predictionLeadsTheHead() {
        float[] click = new float[512];
        click[100] = 0.5f;
        float[] in = stereo(click, click);
        // Facing the screen now and turning right at 200 deg/s: 100 ms later it is 20 degrees to the left.
        SpatialDsp.Control moving = control(ANCHORED, STANDARD);
        moving.setLatency(0.1f);
        moving.setPose(0f, 0f, 1f, -0.5f, 0f, 0.866f, 0.5f, 0f, 0.866f, 0f, (float) -Math.toRadians(200), 0f, 0);
        float[] predicted = run(new SpatialDsp(RATE, moving), in, 512), still = render(ANCHORED, STANDARD, 20, in);
        int a = peak(channel(predicted, 1), 90, 180) - peak(channel(predicted, 0), 90, 180);
        int b = peak(channel(still, 1), 90, 180) - peak(channel(still, 0), 90, 180);
        check("a turning head is rendered where it will be after the output latency", Math.abs(a - b) <= 1 && b >= 7,
            "predicted " + a + " samples, head already there " + b);

        // Without fresh poses the prediction must stop instead of spinning on.
        float[] late = new float[2 * RATE];
        late[RATE] = 0.5f;
        float[] out = run(new SpatialDsp(RATE, moving), stereo(late, late), 1024);
        int stale = peak(channel(out, 1), RATE - 20, RATE + 80) - peak(channel(out, 0), RATE - 20, RATE + 80);
        check("prediction is capped at 250 ms when poses stop arriving", Math.abs(stale - woodworth(50)) <= 1.5,
            stale + " samples, 50 degrees is " + fmt(woodworth(50)));
    }

    private static void turnMatchesRotationMatrix() {
        Random random = new Random(6);
        double worst = 0;
        for (int round = 0; round < 200; round++) {
            float[] from = new float[9], spin = new float[3], to = new float[9];
            for (int i = 0; i < 9; i++) from[i] = (float) random.nextGaussian();
            // About the vertical axis only, where the answer is a plain 2-D rotation.
            spin[1] = (float) (random.nextGaussian() * 4);
            double seconds = random.nextDouble() * 0.25, angle = spin[1] * seconds;
            SpatialDsp.turn(from, spin, seconds, to);
            for (int i = 0; i < 9; i += 3) {
                double x = from[i] * Math.cos(angle) + from[i + 2] * Math.sin(angle), z = -from[i] * Math.sin(angle) + from[i + 2] * Math.cos(angle);
                worst = Math.max(worst, Math.max(Math.abs(to[i] - x), Math.max(Math.abs(to[i + 1] - from[i + 1]), Math.abs(to[i + 2] - z))));
            }
        }
        check("turn() agrees with a rotation matrix about the vertical axis", worst < 1e-5, "worst error " + worst);
    }

    /** Cases written by the C# pose test: where Unity's own quaternion maths says each direction ends up. */
    private static void poseVectors(Path file) throws Exception {
        double worst = 0;
        int cases = 0;
        for (String line : Files.readAllLines(file)) {
            if (line.isEmpty() || line.startsWith("#")) continue;
            String[] cells = line.trim().split("\\s+");
            float[] from = new float[9], spin = new float[3], want = new float[9], got = new float[9];
            for (int i = 0; i < 9; i++) from[i] = Float.parseFloat(cells[i]);
            for (int i = 0; i < 3; i++) spin[i] = Float.parseFloat(cells[9 + i]);
            double seconds = Double.parseDouble(cells[12]);
            for (int i = 0; i < 9; i++) want[i] = Float.parseFloat(cells[13 + i]);
            SpatialDsp.turn(from, spin, seconds, got);
            for (int i = 0; i < 9; i++) worst = Math.max(worst, Math.abs(got[i] - want[i]));
            cases++;
        }
        check("prediction matches Unity quaternion maths on the C# test vectors", cases >= 50 && worst < 2e-3,
            cases + " cases, worst error " + worst);
    }

    private static void headMotionIsSmooth() {
        int frames = 2 * RATE, step = RATE / 90;
        float[] tone = sine(frames, 200, 0.5), in = stereo(tone, tone);
        double calm = curvature(channel(render(ANCHORED, STANDARD, 90, in), 0), RATE / 4);

        SpatialDsp.Control control = control(ANCHORED, STANDARD);
        SpatialDsp dsp = new SpatialDsp(RATE, control);
        float[] out = new float[2 * step * (frames / step)], a = new float[2 * step], b = new float[2 * step];
        for (int done = 0; done + step <= frames; done += step) {
            // 300 deg/s in 90 Hz stairs with no velocity hint: the renderer has to glide between them.
            face(control, 300.0 * done / RATE, (long) (done * 1e9 / RATE));
            System.arraycopy(in, 2 * done, a, 0, 2 * step);
            dsp.process(a, b, step, (long) (done * 1e9 / RATE));
            System.arraycopy(b, 0, out, 2 * done, 2 * step);
        }
        double moving = Math.max(curvature(channel(out, 0), RATE / 4), curvature(channel(out, 1), RATE / 4));
        check("a fast head turn does not click (curvature within 2x a steady tone)", moving <= 2 * calm && peakOf(out) < 2,
            "moving " + moving + ", steady " + calm);
    }

    private static void switchingIsSmooth() {
        int frames = 4 * RATE, step = 480;
        float[] in = stereo(sine(frames, 200, 0.5), sine(frames, 310, 0.4));
        SpatialDsp.Control control = control(OFF, STANDARD);
        face(control, 40, 0);
        SpatialDsp dsp = new SpatialDsp(RATE, control);
        float[] out = new float[in.length], a = new float[2 * step], b = new float[2 * step];
        int[] modes = {OFF, ANCHORED, SPATIAL, OFF, SPATIAL, ANCHORED};
        for (int done = 0, tick = 0; done + step <= frames; done += step, tick++) {
            if (tick % 23 == 0) control.setMode(modes[(tick / 23) % modes.length]);
            if (tick % 37 == 0) control.setPreset((tick / 37) % SpatialDsp.PRESETS.length);
            System.arraycopy(in, 2 * done, a, 0, 2 * step);
            dsp.process(a, b, step, (long) (done * 1e9 / RATE));
            System.arraycopy(b, 0, out, 2 * done, 2 * step);
        }
        // A 310 Hz tone at 0.4 bends by 0.0007 per sample at most; 0.005 leaves room for the loudest preset.
        double worst = Math.max(curvature(channel(out, 0), 0), curvature(channel(out, 1), 0));
        check("switching mode and preset mid-stream does not click", worst < 0.005, "worst curvature " + worst);
    }

    private static void chunkingDoesNotMatter() {
        float[] in = stereo(noise(30000, 7, 0.2), noise(30000, 8, 0.2));
        float[] whole = null;
        boolean same = true;
        for (int chunk : new int[] {30000, 1, 7, 480, 1024, 4096}) {
            SpatialDsp.Control control = control(ANCHORED, CINEMA);
            face(control, 35, 0);
            float[] out = run(new SpatialDsp(RATE, control), in, chunk);
            if (whole == null) whole = out;
            else same &= java.util.Arrays.equals(whole, out);
        }
        check("output does not depend on how Media3 slices the stream", same, "chunks of 1, 7, 480, 1024, 4096 frames");
    }

    private static void neverClips() {
        int frames = 2 * RATE;
        float[] left = new float[frames], right = new float[frames];
        Random random = new Random(9);
        for (int i = 0; i < frames; i++) {
            left[i] = (i / 266) % 2 == 0 ? 1f : -1f;
            right[i] = random.nextFloat() * 2 - 1;
        }
        double worst = 0;
        // Off + Standard is skipped: it forwards the input, full scale included, bit for bit.
        for (int preset = 0; preset < SpatialDsp.PRESETS.length; preset++)
            for (int mode = preset == STANDARD ? SPATIAL : OFF; mode <= ANCHORED; mode++)
                worst = Math.max(worst, peakOf(render(mode, preset, 70, stereo(left, right))));
        SpatialDsp.Control cavern = control(ANCHORED, CINEMA);
        cavern.setEnvironmentReverb(-6f, 0.75f, 8000f, 2.5f);
        face(cavern, 45, 0);
        worst = Math.max(worst, peakOf(run(new SpatialDsp(RATE, cavern), stereo(left, right), 1024)));
        float[] burst = new float[frames];
        for (int i = frames / 2; i < frames; i++) burst[i] = (float) Math.sin(i * 0.3);
        worst = Math.max(worst, peakOf(render(ANCHORED, NIGHT, 0, stereo(burst, burst))));
        check("full-scale input never leaves the 16-bit range", worst <= 0.9801, "peak " + worst);
    }

    private static void presetsShapeTheSound() {
        float[] voice = noise(8 * RATE, 10, 0.05), centred = stereo(voice, voice), wide = stereo(voice, scaled(voice, -1));
        float[] plain = channel(render(OFF, STANDARD, 0, centred), 0);
        float[] dialogue = channel(render(OFF, DIALOGUE, 0, centred), 0);
        double speech = band(dialogue, RATE, 2200, 3500) - band(plain, RATE, 2200, 3500);
        double ambience = band(channel(render(OFF, DIALOGUE, 0, wide), 0), RATE, 500, 2000) - band(voice, RATE, 500, 2000);
        check("Dialogue lifts centred speech 5-7 dB at 2.2-3.5 kHz and drops the sides 2-3 dB", speech >= 5 && speech <= 7 && ambience <= -2 && ambience >= -3,
            "speech " + fmt(speech) + " dB, sides " + fmt(ambience) + " dB");

        float[] cinema = channel(render(OFF, CINEMA, 0, centred), 0);
        double bass = band(cinema, RATE, 40, 70) - band(plain, RATE, 40, 70), air = band(cinema, RATE, 10000, 14000) - band(plain, RATE, 10000, 14000);
        check("Cinema adds 2.5-4 dB of bass and 1-2 dB of air", bass >= 2.5 && bass <= 4 && air >= 1 && air <= 2, "bass " + fmt(bass) + " dB, air " + fmt(air) + " dB");

        float[] loudIn = noise(8 * RATE, 11, 0.5), quietIn = scaled(loudIn, 0.01);
        double loud = band(channel(render(OFF, NIGHT, 0, stereo(loudIn, loudIn)), 0), RATE, 300, 1500) - band(loudIn, RATE, 300, 1500);
        double quiet = band(channel(render(OFF, NIGHT, 0, stereo(quietIn, quietIn)), 0), RATE, 300, 1500) - band(quietIn, RATE, 300, 1500);
        check("Night raises quiet scenes 4.5-6.5 dB and narrows a 40 dB range to 22-31 dB", quiet >= 4.5 && quiet <= 6.5 && 40 + loud - quiet >= 22 && 40 + loud - quiet <= 31,
            "quiet " + fmt(quiet) + " dB, loud " + fmt(loud) + " dB, range " + fmt(40 + loud - quiet) + " dB");
    }

    private static void loudnessStaysPut() {
        int skip = RATE / 4;
        float[] a = noise(6 * RATE, 12, 0.1), b = noise(6 * RATE, 13, 0.1), silent = new float[6 * RATE];
        float[] speech = render(SPATIAL, STANDARD, 0, stereo(a, a));
        double centred = level(channel(speech, 0), skip) - level(a, skip);
        float[] wide = render(SPATIAL, STANDARD, 0, stereo(a, b));
        double ambience = 10 * Math.log10((Math.pow(10, level(channel(wide, 0), skip) / 10) + Math.pow(10, level(channel(wide, 1), skip) / 10))
            / (Math.pow(10, level(a, skip) / 10) + Math.pow(10, level(b, skip) / 10)));
        float[] panned = render(SPATIAL, STANDARD, 0, stereo(a, silent));
        double hard = 10 * Math.log10((Math.pow(10, level(channel(panned, 0), skip) / 10) + Math.pow(10, level(channel(panned, 1), skip) / 10))
            / (Math.pow(10, level(a, skip) / 10)));
        double side = level(channel(panned, 0), skip) - level(channel(panned, 1), skip);
        double presence = band(channel(panned, 0), skip, 2000, 5700) - band(channel(panned, 1), skip, 2000, 5700);
        double early = lag(channel(panned, 0), channel(panned, 1), skip, 60);
        check("spatial mode is as loud as the original (speech within 1 dB, ambience within 2 dB)", Math.abs(centred) <= 1 && Math.abs(ambience) <= 2,
            "speech " + fmt(centred) + " dB, ambience " + fmt(ambience) + " dB");
        check("a hard-left sound is louder and earlier in the left ear, total within -5..+2 dB",
            side > 3 && presence > 3 && early > 2 && hard >= -5 && hard <= 2,
            "total " + fmt(hard) + " dB, left ear +" + fmt(side) + " dB overall, +" + fmt(presence) + " dB at 2-5.7 kHz, " + fmt(early) + " samples early");
    }

    private static void badPosesAreIgnored() {
        float[] click = new float[2048];
        click[300] = 0.5f;
        SpatialDsp.Control control = control(ANCHORED, STANDARD);
        face(control, 45, 0);
        control.setPose(Float.NaN, 0f, 1f, 0f, 0f, 1f, 0f, 0f, 1f, 0f, 0f, 0f, 1);
        control.setPose(0f, 0f, 0f, 0f, 0f, 1f, 0f, 0f, 1f, 0f, 0f, 0f, 2);
        control.setPose(0f, 0f, 1f, 0f, 0f, 1f, 0f, 0f, 1f, Float.POSITIVE_INFINITY, 0f, 0f, 3);
        float[] out = run(new SpatialDsp(RATE, control), stereo(click, click), 1024);
        int measured = peak(channel(out, 1), 280, 400) - peak(channel(out, 0), 280, 400);
        check("NaN, zero-length and infinite poses are dropped", Math.abs(measured - woodworth(45)) <= 1.5 && peakOf(out) < 2, "delay " + measured);
    }

    private static void flushLeavesNothingBehind() {
        SpatialDsp.Control control = control(ANCHORED, CINEMA);
        control.setEnvironmentReverb(-10f, 0.65f, 6000f, 2.0f);
        face(control, 30, 0);
        SpatialDsp dsp = new SpatialDsp(RATE, control);
        run(dsp, stereo(noise(RATE, 14, 0.3), noise(RATE, 15, 0.3)), 1000);
        dsp.flush();
        double residue = peakOf(run(dsp, new float[2 * 4096], 1024));
        check("a seek leaves no tail from before", residue == 0, "residue " + residue);
    }

    private static void lowSampleRatesStayFiniteAndAudible() {
        int[] rates = {4000, 8000, 11025, 12000, 16000, 22050, 44100};
        boolean allFinite = true, allAudible = true, allBounded = true;
        double minRmsDb = 0.0, maxPeak = 0.0;
        for (int sr : rates) {
            int frames = sr; // 1 second per rate
            float[] left = noise(frames, 4000L + sr, 0.12);
            float[] right = noise(frames, 5000L + sr, 0.12);
            float[] input = stereo(left, right);
            for (int preset = 0; preset < SpatialDsp.PRESETS.length; preset++) {
                for (int mode = OFF; mode <= ANCHORED; mode++) {
                    SpatialDsp.Control ctrl = control(mode, preset);
                    if (mode == ANCHORED) {
                        face(ctrl, 35, 0);
                        ctrl.setEnvironmentReverb(-14f, 0.55f, 8000f, 1.4f);
                    }
                    float[] out = run(new SpatialDsp(sr, ctrl), input, 256);
                    double sumSq = 0.0;
                    for (int i = 0; i < out.length; i++) {
                        float v = out[i];
                        if (!Float.isFinite(v)) {
                            allFinite = false;
                            break;
                        }
                        double av = Math.abs(v);
                        if (av > maxPeak) maxPeak = av;
                        sumSq += (double) v * v;
                    }
                    if (!allFinite) break;
                    double rmsDb = 10.0 * Math.log10(sumSq / Math.max(1, out.length) + 1e-30);
                    if (rmsDb < minRmsDb) minRmsDb = rmsDb;
                    if (rmsDb < -30.0) allAudible = false;
                }
                if (!allFinite) break;
            }
        }
        if (maxPeak > 0.9801) allBounded = false;
        check("low sample rates (4-44.1 kHz) stay finite, audible and bounded across all presets",
            allFinite && allAudible && allBounded,
            "finite=" + allFinite + ", minRms=" + fmt(minRmsDb) + " dBFS, peak=" + fmt(maxPeak));
    }

    private static void newPlayerStartsInMode() {
        // At 1 kHz and 60 degrees the head-shadow shelves put the near ear about 6 dB above the far ear.
        float[] tone = sine(RATE, 1000, 0.3), out = render(ANCHORED, STANDARD, 60, stereo(tone, tone));
        double early = level(java.util.Arrays.copyOfRange(channel(out, 0), 96, 576), 0) - level(java.util.Arrays.copyOfRange(channel(out, 1), 96, 576), 0);
        double settled = level(channel(out, 0), RATE / 2) - level(channel(out, 1), RATE / 2);
        check("a new player starts in the chosen mode instead of fading into it", Math.abs(early - settled) < 1 && settled >= 4 && settled <= 8,
            "ear difference " + fmt(early) + " dB in the first 10 ms, " + fmt(settled) + " dB later");
    }

    private static void environmentReverbShapesTailAndStaysStable() {
        int frames = 3 * RATE;
        float[] burst = new float[frames];
        float[] seed = noise(RATE / 20, 21, 0.25);
        System.arraycopy(seed, 0, burst, 1000, seed.length);
        float[] in = stereo(burst, burst);

        float[] dryOut = channel(render(ANCHORED, STANDARD, 0, in), 0);
        SpatialDsp.Control cavern = control(ANCHORED, STANDARD);
        cavern.setEnvironmentReverb(-10f, 0.68f, 6500f, 2.0f);
        face(cavern, 0, 0);
        float[] wetOut = channel(run(new SpatialDsp(RATE, cavern), in, 1024), 0);

        double dryTail = levelRange(dryOut, RATE / 5, RATE / 2);
        double wetMidTail = levelRange(wetOut, RATE / 5, RATE / 2);
        double wetEndTail = levelRange(wetOut, 2 * RATE, frames);
        check("scene environment reverb builds a decaying tail and remains stable",
            wetMidTail > dryTail + 12.0 && wetEndTail < wetMidTail - 20.0 && peakOf(wetOut) <= 0.9801,
            "dry " + fmt(dryTail) + " dB, cavern mid " + fmt(wetMidTail) + " dB, end " + fmt(wetEndTail) + " dB");
    }

    private static void environmentReverbSwitchingIsSmooth() {
        int frames = 3 * RATE, step = 480;
        float[] in = stereo(sine(frames, 220, 0.4), sine(frames, 330, 0.35));
        SpatialDsp.Control control = control(ANCHORED, STANDARD);
        face(control, 20, 0);
        SpatialDsp dsp = new SpatialDsp(RATE, control);
        float[] out = new float[in.length], a = new float[2 * step], b = new float[2 * step];
        for (int done = 0, tick = 0; done + step <= frames; done += step, tick++) {
            if (tick == 40) control.setEnvironmentReverb(-12f, 0.65f, 6800f, 2.2f);
            else if (tick == 120) control.setEnvironmentReverb(-24f, 0.15f, 2400f, 0.8f);
            else if (tick == 200) control.clearEnvironmentReverb();
            System.arraycopy(in, 2 * done, a, 0, 2 * step);
            dsp.process(a, b, step, (long) (done * 1e9 / RATE));
            System.arraycopy(b, 0, out, 2 * done, 2 * step);
        }
        double worst = Math.max(curvature(channel(out, 0), RATE / 8), curvature(channel(out, 1), RATE / 8));
        check("changing or clearing scene reverb mid-stream does not click", worst < 0.005, "worst curvature " + worst);
    }

    private static void environmentReverbRespectsOffTransparent() {
        float[] in = stereo(noise(20000, 31, 0.2), noise(20000, 32, 0.2)), out = new float[in.length];
        SpatialDsp.Control control = control(OFF, STANDARD);
        control.setEnvironmentReverb(-8f, 0.7f, 6000f, 2.0f);
        SpatialDsp dsp = new SpatialDsp(RATE, control);
        boolean altered = dsp.process(in, out, 20000, 0);
        check("off + Standard stays untouched even with a scene reverb profile loaded", !altered && java.util.Arrays.equals(in, out),
            "altered=" + altered);
    }

    private static void speed() {
        int frames = 60 * RATE, step = 1024;
        float[] in = stereo(noise(frames, 16, 0.2), noise(frames, 17, 0.2));
        SpatialDsp.Control control = control(ANCHORED, NIGHT);
        control.setEnvironmentReverb(-14f, 0.55f, 5500f, 1.8f);
        float[] a = new float[2 * step], b = new float[2 * step];
        double best = 0;
        for (int pass = 0; pass < 3; pass++) {
            SpatialDsp dsp = new SpatialDsp(RATE, control);
            long start = System.nanoTime();
            for (int done = 0; done + step <= frames; done += step) {
                face(control, 120.0 * done / RATE, (long) (done * 1e9 / RATE));
                System.arraycopy(in, 2 * done, a, 0, 2 * step);
                dsp.process(a, b, step, (long) (done * 1e9 / RATE));
            }
            best = Math.max(best, 60.0 / ((System.nanoTime() - start) * 1e-9));
        }
        check("renders at least 30x faster than real time on this machine", best >= 30, fmt(best) + "x real time, anchored + Night + scene reverb");
    }
}
