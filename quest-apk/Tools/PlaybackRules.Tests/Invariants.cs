using System;
using System.Collections.Generic;
using ABPlayer;
using Xunit;
using Xunit.Abstractions;

public class Invariants(ITestOutputHelper log)
{
    static readonly PlaybackEvent[] Events = Enum.GetValues<PlaybackEvent>();
    readonly record struct Node(PlaybackInput Input, bool Preference)
    {
        // PlaybackInput is a Unity-compatible struct. Hash all fields to avoid large collision chains.
        public override int GetHashCode() => HashCode.Combine(
            Input.Kind, Input.Manual, Input.Current, Input.PositionMs, Input.LastValidMs, Preference,
            HashCode.Combine(Input.DeviceAvailable, Input.PcReady, Input.First2D,
                Input.NoOriginal, Input.PanoramaStereo, Input.Warming));
    }

    static IEnumerable<Node> States()
    {
        foreach (MovieKind kind in Enum.GetValues<MovieKind>())
        foreach (ManualFormat manual in Enum.GetValues<ManualFormat>())
        foreach (DepthMode current in Enum.GetValues<DepthMode>())
        for (int mask = 0; mask < 256; mask++)
        {
            bool Bit(int index) => (mask & (1 << index)) != 0;
            yield return new Node(new PlaybackInput {
                Kind = kind, Manual = manual, Current = current, DeviceAvailable = Bit(0), PcReady = Bit(1),
                First2D = Bit(2), NoOriginal = Bit(3), PanoramaStereo = Bit(4), Warming = Bit(5),
                PositionMs = Bit(6) ? 93450 : 0, LastValidMs = 92800
            }, Bit(7));
        }
    }

    // Independent oracle. Opening a new movie and changing a part both invalidate the old cache,
    // but only opening a new movie clears format overrides and the per-movie 2D choice.
    static Node Step(Node node, PlaybackEvent e)
    {
        var before = node.Input;
        var movie = e switch {
            PlaybackEvent.OpenFlat => MovieKind.Flat, PlaybackEvent.OpenSbs => MovieKind.Sbs,
            PlaybackEvent.OpenOu => MovieKind.Ou, PlaybackEvent.Open180 => MovieKind.Vr180,
            PlaybackEvent.Open360 => MovieKind.Vr360, _ => (MovieKind?)null
        };
        bool reset = movie.HasValue || e == PlaybackEvent.Part;
        bool failed = e is PlaybackEvent.Error or PlaybackEvent.TrackFailed or PlaybackEvent.PcFailed;
        var kind = movie ?? before.Kind;
        var manual = movie.HasValue ? ManualFormat.Auto : e switch {
            PlaybackEvent.FormatMono => ManualFormat.Mono, PlaybackEvent.FormatSbs => ManualFormat.Sbs,
            PlaybackEvent.FormatOu => ManualFormat.Ou, _ => before.Manual
        };
        bool ordinary = kind == MovieKind.Flat && manual is ManualFormat.Mono or ManualFormat.Auto;
        bool clicked = ordinary && e == PlaybackEvent.Click;
        bool enabled = clicked ? !before.Warming && before.Current is DepthMode.Mono or DepthMode.PcSingleEye
                               : node.Preference;
        bool first = !movie.HasValue && !clicked && (before.First2D || e == PlaybackEvent.Watch2D);
        bool pc = !reset && !failed && (before.PcReady || e == PlaybackEvent.PcReady);
        bool isolatedPc = !reset && before.NoOriginal;
        bool device = before.DeviceAvailable && !isolatedPc;
        int reads = 0;
        var output = PlaybackDecision.Decide(before, e, () => { reads++; return node.Preference; });
        var next = output.State;
        void Check(bool passed, string id)
        {
            if (!passed) throw new Xunit.Sdk.XunitException(
                $"{id} failed on {e} from {before.Kind}/{before.Manual}/{before.Current} " +
                $"preference={node.Preference} first2D={before.First2D} device={before.DeviceAvailable} " +
                $"pc={before.PcReady} noOriginal={before.NoOriginal} actual={output.Mode}");
        }

        bool stereo = output.Mode is DepthMode.Device or DepthMode.Pc or DepthMode.Native;
        if (ordinary)
        {
            Check(stereo == (enabled && !first && (device || pc)), "I1");
            Check(!stereo || output.Mode == (pc ? DepthMode.Pc : DepthMode.Device), "I1 source");
            Check(!isolatedPc || stereo || output.Mode == DepthMode.PcSingleEye, "I1 unavailable original");
        }
        else
        {
            Check(reads == 0 && !output.ButtonEnabled && output.WritePreference == null, "I2");
            bool encoded = kind is MovieKind.Ou or MovieKind.Sbs || (!movie.HasValue && before.PanoramaStereo);
            bool split = manual is ManualFormat.Sbs or ManualFormat.Ou || manual == ManualFormat.Auto && encoded;
            Check(output.Mode == (split ? DepthMode.Native : DepthMode.Mono), "I2 native layout");
        }
        Check(output.WritePreference == (clicked ? enabled : null), "I3");
        Check(next.Kind == kind && next.Manual == manual, "I4");
        Check(first == next.First2D && pc == next.PcReady, "I5");
        if (failed)
        {
            long saved = before.PositionMs > 0 ? before.PositionMs : before.LastValidMs;
            Check(output.TargetMs == saved, "I6 exact recovery");
            if (ordinary && enabled && !first && device) Check(output.Mode == DepthMode.Device, "I6 fallback");
        }
        Check(output.ButtonEnabled == ordinary && output.ButtonOn == stereo, "I7");
        var presented = PlaybackDecision.Observe(next);
        Check(presented.ButtonEnabled == ordinary && presented.ButtonOn == stereo &&
              presented.WritePreference == null, "I7 displayed controls");
        return new Node(next, output.WritePreference ?? node.Preference);
    }

    [Fact]
    public void EveryStateAndEvent()
    {
        int transitions = 0;
        foreach (var node in States())
        foreach (var e in Events)
        {
            Step(node, e);
            transitions++;
        }
        log.WriteLine($"Single-step checks: {transitions} transitions");
        Assert.Equal(5 * 4 * 5 * 256 * Events.Length, transitions);
    }

    [Fact]
    public void AllSequencesThroughSixSteps()
    {
        // Merge only equal complete states at the same depth. Each has the same set of future transitions.
        var layer = new HashSet<Node>(States());
        for (int depth = 1; depth <= 6; depth++)
        {
            var next = new HashSet<Node>();
            int transitions = 0;
            foreach (var node in layer)
            {
                foreach (var e in Events) next.Add(Step(node, e));
                transitions += Events.Length;
                // Check faults both before and after the first timestamp of a new movie or part.
                if (node.Input.LastValidMs == 0 && node.Input.PositionMs == 0)
                {
                    var frame = node.Input;
                    frame.LastValidMs = 18700;
                    foreach (var e in Events) next.Add(Step(new Node(frame, node.Preference), e));
                    transitions += Events.Length;
                }
            }
            log.WriteLine($"Depth {depth}: {transitions} transitions, {next.Count} distinct states");
            Assert.NotEmpty(next);
            layer = next;
        }
    }

    [Fact]
    public void PresentationFollowsActualFrameWhileSwitching()
    {
        Assert.Equal(DepthMode.Mono, PlaybackDecision.Presented(false, 0, false, false));
        Assert.Equal(DepthMode.Device, PlaybackDecision.Presented(true, 0, false, false));
        foreach (int layout in new[] { 1, 2 })
        {
            Assert.Equal(DepthMode.Native, PlaybackDecision.Presented(false, layout, false, false));
            Assert.Equal(DepthMode.Pc, PlaybackDecision.Presented(false, layout, true, false));
            Assert.Equal(DepthMode.PcSingleEye, PlaybackDecision.Presented(false, layout, true, true));
        }
    }

    [Fact]
    public void Watch2DSurvivesPartsAndFormatsButNotNextMovie()
    {
        var state = new PlaybackInput { DeviceAvailable = true, Current = DepthMode.Device };
        foreach (var e in new[] { PlaybackEvent.Watch2D, PlaybackEvent.Part, PlaybackEvent.FormatSbs,
                     PlaybackEvent.Part, PlaybackEvent.FormatMono, PlaybackEvent.PcReady, PlaybackEvent.Error })
        {
            var step = PlaybackDecision.Decide(state, e, () => true);
            Assert.Null(step.WritePreference);
            Assert.True(step.State.First2D);
            Assert.Equal(step.State.Manual == ManualFormat.Sbs ? DepthMode.Native : DepthMode.Mono, step.Mode);
            state = step.State;
        }
        var opened = PlaybackDecision.Decide(state, PlaybackEvent.OpenFlat, () => true);
        Assert.Equal(DepthMode.Device, opened.Mode);
        Assert.False(opened.State.First2D);
        Assert.Equal(ManualFormat.Auto, opened.State.Manual);
        Assert.Null(opened.WritePreference);
    }
}
