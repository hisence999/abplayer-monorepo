using ABPlayer;
using Xunit;

public class Regressions
{
    [Fact]
    public void A_ClosingPcWithoutSourceActuallyShowsOneEye()
    {
        var state = new PlaybackInput { Current = DepthMode.Pc, PcReady = true, NoOriginal = true, PositionMs = 38700 };
        var result = PlaybackDecision.Decide(state, PlaybackEvent.Click, () => true);
        Assert.False(result.WritePreference);
        Assert.Equal(DepthMode.PcSingleEye, result.Mode);
        Assert.False(result.ButtonOn);
        Assert.Equal(38700, result.TargetMs);
        var reopen = PlaybackDecision.Decide(result.State, PlaybackEvent.Click, () => false);
        Assert.Equal(DepthMode.Pc, reopen.Mode);
    }

    [Fact]
    public void B_DecoderErrorThenCloseKeepsLastFrameTime()
    {
        var state = new PlaybackInput { Current = DepthMode.Pc, LastValidMs = 93450, PcReady = true };
        var result = PlaybackDecision.Decide(state, PlaybackEvent.Click, () => true);
        Assert.Equal(93450, result.TargetMs);
        Assert.Equal(DepthMode.Mono, result.Mode);
    }

    [Fact]
    public void C_AutomaticPcFailureUsesDeviceInThisPart()
    {
        var state = new PlaybackInput { DeviceAvailable = true, PcReady = true, PositionMs = 18700 };
        var result = PlaybackDecision.Decide(state, PlaybackEvent.PcFailed, () => true);
        Assert.Equal(DepthMode.Device, result.Mode);
        Assert.Equal(18700, result.TargetMs);
        Assert.Null(result.WritePreference);
    }
}
