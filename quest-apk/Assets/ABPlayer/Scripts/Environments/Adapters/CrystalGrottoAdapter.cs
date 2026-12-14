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

        public override void OnEnvironmentEnter(in EnvironmentEnterContext context)
        {
            glow = GetComponentInChildren<GrottoGlow>(true);
            ClearFilmGlobals();
            if (glow && context.Manager.IsTransitioning) glow.StartArrivalWave();
        }

        public override void OnFilmLinkChanged(bool enabled)
        {
            linkEnabled = enabled;
            if (!enabled) ClearFilmGlobals();
        }

        public override void OnEnvironmentPausedForPano(bool paused)
        {
            if (paused) ClearFilmGlobals();
        }

        public override void OnEnvironmentFrame(in EnvironmentFilmFrame frame)
        {
            float envBright = Mathf.Clamp01(frame.EnvironmentBrightness);
            float relight = frame.ImmersiveRelightBlend;
            bool filmActive = linkEnabled && frame.FilmLinkEnabled && frame.HasVideo && frame.FilmMirrorTexture != null;

            // Respond to the top-bar Environment Brightness slider and Immersive Relight toggle:
            // - Slider scales ambient cave glow and moonlight smoothly from intimate cinema to vivid cavern.
            // - Immersive Relight dims static cavern glow while strongly boosting film-driven hue tint,
            //   screen irradiance / pool reflection, and cut-reactive light waves.
            float sliderGlowScale = Mathf.Lerp(0.32f, 1.45f, envBright);
            float sliderMoonScale = Mathf.Lerp(0.22f, 1.35f, envBright);
            float effectiveGlowScale = sliderGlowScale * Mathf.Lerp(1f, filmActive ? 0.60f : 0.85f, relight);
            float effectiveMoonScale = sliderMoonScale * Mathf.Lerp(1f, filmActive ? 0.42f : 0.80f, relight);
            float effectiveFilmTint = filmActive ? Mathf.Lerp(0.32f, 0.88f, relight) : 0f;
            float effectiveBeatScale = filmActive ? Mathf.Lerp(1.0f, 1.65f, relight) : 0.6f;

            if (glow)
                glow.SetRuntimeAtmosphere(effectiveGlowScale, effectiveFilmTint, effectiveBeatScale, effectiveMoonScale);

            if (!filmActive)
            {
                ClearFilmGlobals();
                return;
            }

            float effectiveFilmBrightness = filmBrightness * Mathf.Lerp(1.0f, 1.85f, relight);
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
