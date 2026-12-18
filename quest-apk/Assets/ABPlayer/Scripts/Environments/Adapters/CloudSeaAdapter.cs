using CloudSea;
using UnityEngine;

namespace ABPlayer
{
    /// <summary>
    /// Plugin adapter bridging AB Player's shared EnvironmentFilmFrame to CloudSea's
    /// dusk sky/cloud shaders and platform rim lighting without redundant Blits.
    /// </summary>
    [DisallowMultipleComponent]
    public sealed class CloudSeaAdapter : VirtualEnvironmentAdapter
    {
        [SerializeField, Range(0f, 2f)] float filmBrightness = 1.05f;

        static readonly int ScreenTexId = Shader.PropertyToID("_CloudScreenTex");
        static readonly int CenterId = Shader.PropertyToID("_CloudScreenCenter");
        static readonly int RightId = Shader.PropertyToID("_CloudScreenRight");
        static readonly int UpId = Shader.PropertyToID("_CloudScreenUp");
        static readonly int ParamsId = Shader.PropertyToID("_CloudScreenParams");

        CloudSky cloudSky;
        bool linkEnabled = true;

        public override void OnEnvironmentEnter(in EnvironmentEnterContext context)
        {
            cloudSky = GetComponentInChildren<CloudSky>(true);
            ClearFilmGlobals();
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
            bool filmActive = linkEnabled && frame.HasLinkedImage && frame.FilmMirrorTexture != null;

            // Scale dusk sky & sun smoothly with Environment Brightness; dim static dusk light
            // when Immersive Relight is active so film irradiance takes center stage on the cloud sea.
            float skyScale = Mathf.Lerp(0.18f, 1.15f, envBright) * Mathf.Lerp(1f, filmActive ? 0.48f : 0.78f, frame.HouseDimming);
            float sunScale = Mathf.Lerp(0.14f, 1.25f, envBright) * Mathf.Lerp(1f, filmActive ? 0.34f : 0.72f, frame.HouseDimming);
            // Let the horizon appear before the direct sunlight reaches full exposure.
            sunScale *= Mathf.SmoothStep(0.30f, 1f, Mathf.InverseLerp(.32f, .93f, frame.ArrivalProgress));
            if (cloudSky) cloudSky.SetRuntimeExposure(skyScale, sunScale);

            if (!filmActive)
            {
                ClearFilmGlobals();
                return;
            }

            float effectiveFilmBrightness = filmBrightness * Mathf.Lerp(0.82f, 1.35f, relight);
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
        }

        public override void OnEnvironmentExit()
        {
            ClearFilmGlobals();
            if (cloudSky) cloudSky.ResetRuntimeExposure();
        }

        void ClearFilmGlobals()
        {
            Shader.SetGlobalVector(CenterId, Vector4.zero);
        }
    }
}
