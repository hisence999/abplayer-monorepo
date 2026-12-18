using CrystalGrotto;
using UnityEngine;

namespace ABPlayer
{
    /// <summary>
    /// Plugin adapter bridging AB Player's shared EnvironmentFilmFrame to CrystalGrotto's
    /// shaders and GrottoGlow pulse/wave controller without redundant per-scene Blit or readbacks.
    /// </summary>
    [DisallowMultipleComponent]
    public sealed class CrystalGrottoAdapter : VirtualEnvironmentAdapter
    {
        [SerializeField, Range(0f, 2f)] float filmBrightness = 1f;

        static readonly int ScreenTexId = Shader.PropertyToID("_GrottoScreenTex");
        static readonly int CenterId = Shader.PropertyToID("_GrottoScreenCenter");
        static readonly int RightId = Shader.PropertyToID("_GrottoScreenRight");
        static readonly int UpId = Shader.PropertyToID("_GrottoScreenUp");
        static readonly int ParamsId = Shader.PropertyToID("_GrottoScreenParams");

        GrottoGlow glow;
        bool linkEnabled = true;
        static bool firstDrawComplete;
        MeshRenderer[] firstDraw;
        int nextRenderer;
#if ABPLAYER_FIELD_DEBUG
        double firstDrawStart;
        float peakFrame;
#endif

        public override void OnEnvironmentEnter(in EnvironmentEnterContext context)
        {
            glow = GetComponentInChildren<GrottoGlow>(true);
            ClearFilmGlobals();
            if (!context.Manager.IsTransitioning) return;
            if (!Application.isPlaying || firstDrawComplete)
            {
                if (glow) glow.StartArrivalWave();
                return;
            }

            // Draw one new material per frame in the actual eye target. Keep the
            // outgoing dome fully opaque until all six pipelines have been used.
            firstDraw = GetComponentsInChildren<MeshRenderer>();
            nextRenderer = 1;
            for (int i = 1; i < firstDraw.Length; ++i)
            {
                if (firstDraw[i].forceRenderingOff) firstDraw[i] = null;
                else firstDraw[i].forceRenderingOff = true;
            }
#if ABPLAYER_FIELD_DEBUG
            firstDrawStart = Time.realtimeSinceStartupAsDouble;
            peakFrame = 0f;
#endif
        }

        internal override bool PrepareReveal()
        {
            if (firstDraw == null) return true;
#if ABPLAYER_FIELD_DEBUG
            peakFrame = Mathf.Max(peakFrame, Time.unscaledDeltaTime);
#endif
            while (nextRenderer < firstDraw.Length)
            {
                var renderer = firstDraw[nextRenderer++];
                if (!renderer) continue;
                renderer.forceRenderingOff = false;
                return false;
            }
#if ABPLAYER_FIELD_DEBUG
            Debug.Log($"[ABPlayerEnv] crystal-grotto first draws elapsedMs={(Time.realtimeSinceStartupAsDouble - firstDrawStart) * 1000:F1} peakFrameMs={peakFrame * 1000:F1}");
#endif
            firstDraw = null;
            firstDrawComplete = true;
            if (glow) glow.StartArrivalWave();
            return true;
        }

        void CancelFirstDraw()
        {
            if (firstDraw == null) return;
            for (int i = nextRenderer; i < firstDraw.Length; ++i)
                if (firstDraw[i]) firstDraw[i].forceRenderingOff = false;
            firstDraw = null;
        }

        public override void OnFilmLinkChanged(bool enabled)
        {
            linkEnabled = enabled;
            if (!enabled) ClearFilmGlobals();
        }

        public override void OnEnvironmentPausedForPano(bool paused)
        {
            if (!paused) return;
            CancelFirstDraw();
            ClearFilmGlobals();
        }

        public override void OnEnvironmentFrame(in EnvironmentFilmFrame frame)
        {
            // An immediate selection can end a transition without another tick.
            if (firstDraw != null && frame.ArrivalProgress > 0f) CancelFirstDraw();
            float envBright = Mathf.Clamp01(frame.EnvironmentBrightness);
            float relight = frame.ImmersiveRelightBlend;
            bool filmActive = linkEnabled && frame.HasLinkedImage && frame.FilmMirrorTexture != null;

            // Respond to the top-bar Environment Brightness slider and Immersive Relight toggle:
            // - Slider scales ambient cave glow and moonlight smoothly from intimate cinema to vivid cavern.
            // - Immersive Relight dims static cavern glow while strongly boosting film-driven hue tint,
            //   screen irradiance / pool reflection, and cut-reactive light waves.
            float sliderGlowScale = Mathf.Lerp(0.32f, 1.45f, envBright);
            float sliderMoonScale = Mathf.Lerp(0.22f, 1.35f, envBright);
            float effectiveGlowScale = sliderGlowScale * Mathf.Lerp(1f, filmActive ? 0.60f : 0.85f, frame.HouseDimming);
            float effectiveMoonScale = sliderMoonScale * Mathf.Lerp(1f, filmActive ? 0.42f : 0.80f, frame.HouseDimming);
            float effectiveFilmTint = filmActive ? Mathf.Lerp(0.32f, 0.88f, relight) : 0f;
            float effectiveBeatScale = filmActive ? Mathf.Lerp(1.0f, 1.65f, relight) : 0.6f;
#if ABPLAYER_PICO
            // Facets, water and the animated pulse all receive the same signal.
            // Leave headroom for the pulse on a cut to a bright frame.
            if (frame.UsePlaybackLighting && filmActive)
                effectiveBeatScale = Mathf.Lerp(.10f, .20f, relight) * frame.PlaybackBlend;
#endif

            if (glow)
                glow.SetRuntimeAtmosphere(effectiveGlowScale, effectiveFilmTint, effectiveBeatScale, effectiveMoonScale);

            if (!filmActive)
            {
                ClearFilmGlobals();
                return;
            }

            float effectiveFilmBrightness = filmBrightness * Mathf.Lerp(1.0f, 1.85f, relight);
#if ABPLAYER_PICO
            if (frame.UsePlaybackLighting)
                effectiveFilmBrightness = filmBrightness * Mathf.Lerp(.32f, .42f, relight) * frame.PlaybackBlend;
#endif
            Vector4 centre = new Vector4(frame.ScreenCenter.x, frame.ScreenCenter.y, frame.ScreenCenter.z, 1f);
            Shader.SetGlobalTexture(ScreenTexId, frame.FilmMirrorTexture);
            Shader.SetGlobalVector(CenterId, centre);
            Shader.SetGlobalVector(RightId, frame.ScreenRightHalf);
            Shader.SetGlobalVector(UpId, frame.ScreenUpHalf);
            Shader.SetGlobalVector(ParamsId, new Vector4(
                effectiveFilmBrightness,
                frame.FilmMirrorAverageLod,
                0f,
                Mathf.Max(16, frame.FilmMirrorWidth)));

            if (glow)
                glow.SetExternalFilmPulse(true, frame.Luminance * effectiveFilmBrightness, frame.ScreenCenter);
        }

        public override void OnEnvironmentExit()
        {
            CancelFirstDraw();
            ClearFilmGlobals();
            if (glow) glow.ResetRuntimeAtmosphere();
        }

        void ClearFilmGlobals()
        {
            Shader.SetGlobalVector(CenterId, Vector4.zero);
            if (glow) glow.ClearExternalFilmPulse();
        }
    }
}
