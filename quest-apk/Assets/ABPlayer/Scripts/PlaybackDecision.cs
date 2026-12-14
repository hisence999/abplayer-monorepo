namespace ABPlayer
{
    public enum MovieKind { Flat, Sbs, Ou, Vr180, Vr360 }
    public enum ManualFormat { Auto, Mono, Sbs, Ou }
    public enum DepthMode { Mono, Native, Device, Pc, PcSingleEye }
    public enum PlaybackEvent
    {
        Sync, Click, FormatMono, FormatSbs, FormatOu, Part, OpenFlat, OpenSbs, OpenOu, Open180, Open360,
        Error, PcReady, PcFailed, TrackFailed, Watch2D
    }

    public struct PlaybackInput
    {
        public MovieKind Kind;
        public ManualFormat Manual;
        public bool DeviceAvailable, PcReady, NoOriginal, First2D, PanoramaStereo, Warming;
        public long PositionMs, LastValidMs;
        public DepthMode Current;
    }

    public readonly struct PlaybackDecision
    {
        public readonly PlaybackInput State;
        public readonly bool? WritePreference;
        public readonly bool ButtonEnabled;
        public DepthMode Mode => State.Current;
        public bool ButtonOn => IsStereo(Mode);
        public long TargetMs => State.PositionMs;

        PlaybackDecision(PlaybackInput state, bool? write, bool enabled)
        {
            State = state;
            WritePreference = write;
            ButtonEnabled = enabled;
        }

        public static bool IsStereo(DepthMode mode) =>
            mode == DepthMode.Pc || mode == DepthMode.Device || mode == DepthMode.Native;

        public static bool Ordinary(PlaybackInput state) => state.Kind == MovieKind.Flat &&
            state.Manual != ManualFormat.Sbs && state.Manual != ManualFormat.Ou;

        // Observe the currently presented track independently of a pending asynchronous switch.
        public static DepthMode Presented(bool device, int layout, bool converted, bool singleEye) =>
            device ? DepthMode.Device : layout == 0 ? DepthMode.Mono :
            !converted ? DepthMode.Native : singleEye ? DepthMode.PcSingleEye : DepthMode.Pc;

        public static PlaybackDecision Observe(PlaybackInput state) => new PlaybackDecision(state, null, Ordinary(state));

        // A new source may be unresolved. Update movie-scoped choices without consulting a preference
        // until the decoder descriptor or AVM ticket has supplied the actual format.
        public static PlaybackInput Transition(PlaybackInput state, PlaybackEvent action)
        {
            bool open = action >= PlaybackEvent.OpenFlat && action <= PlaybackEvent.Open360;
            if (open || action == PlaybackEvent.Part)
            {
                if (open)
                {
                    state.Kind = (MovieKind)(action - PlaybackEvent.OpenFlat);
                    state.Manual = ManualFormat.Auto;
                    state.First2D = false;
                    state.PanoramaStereo = false;
                }
                state.NoOriginal = state.PcReady = state.Warming = false;
                state.PositionMs = state.LastValidMs = 0;
            }
            else
            {
                if (state.PositionMs <= 0) state.PositionMs = System.Math.Max(0L, state.LastValidMs);
                else state.LastValidMs = state.PositionMs;
            }
            switch (action)
            {
                case PlaybackEvent.FormatMono: state.Manual = ManualFormat.Mono; break;
                case PlaybackEvent.FormatSbs: state.Manual = ManualFormat.Sbs; break;
                case PlaybackEvent.FormatOu: state.Manual = ManualFormat.Ou; break;
                case PlaybackEvent.Watch2D: state.First2D = true; break;
                case PlaybackEvent.PcReady: state.PcReady = true; break;
                case PlaybackEvent.Error:
                case PlaybackEvent.TrackFailed:
                case PlaybackEvent.PcFailed:
                    state.PcReady = false;
                    state.Warming = false;
                    break;
            }
            return state;
        }

        public static PlaybackDecision Decide(PlaybackInput state, PlaybackEvent action, System.Func<bool> preference)
        {
            state = Transition(state, action);
            // Never evaluate the lazy preference on a stereo or panoramic source.
            if (!Ordinary(state))
            {
                bool stereo = state.Manual == ManualFormat.Sbs || state.Manual == ManualFormat.Ou ||
                    (state.Manual == ManualFormat.Auto && (state.Kind == MovieKind.Sbs ||
                    state.Kind == MovieKind.Ou || state.PanoramaStereo));
                state.Current = stereo ? DepthMode.Native : DepthMode.Mono;
                state.Warming = false;
                return new PlaybackDecision(state, null, false);
            }
            bool? write = null;
            if (action == PlaybackEvent.Click)
            {
                write = !IsStereo(state.Current) && !state.Warming;
                state.First2D = state.Warming = false;
            }
            bool wanted = !state.First2D && (write ?? preference());
            state.Current = wanted && state.PcReady ? DepthMode.Pc
                : wanted && state.DeviceAvailable && !state.NoOriginal ? DepthMode.Device
                : state.NoOriginal ? DepthMode.PcSingleEye : DepthMode.Mono;
            return new PlaybackDecision(state, write, true);
        }
    }
}
