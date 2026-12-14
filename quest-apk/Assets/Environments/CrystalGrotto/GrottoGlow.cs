using UnityEngine;

namespace CrystalGrotto
{
    // Drives the glow of the whole grotto: each emitter's slow breathing, the surge after
    // cuts and flashes in the film, and the light waves that roll out from the screen.
    [ExecuteAlways, DisallowMultipleComponent]
    public sealed class GrottoGlow : MonoBehaviour
    {
        [SerializeField, Tooltip("Static view of the cave used for reflections on water and crystals.")] Cubemap reflection;
        [SerializeField, Range(0f, 3f)] float glowBrightness = 1f;
        [SerializeField, Range(0f, 0.6f), Tooltip("How far each emitter's glow rises and falls on its own slow rhythm.")]
        float breathing = 0.2f;
        [SerializeField, Range(0f, 1f), Tooltip("How far the glow colours lean toward the film's average colour.")]
        float filmTint = 0.3f;
        [SerializeField, Range(0f, 2f), Tooltip("How strongly cuts and flashes in the film light up the cave.")]
        float beatResponse = 1f;
        [SerializeField, Range(0.01f, 0.3f), Tooltip("Rise in film luminance that counts as a flash.")]
        float beatThreshold = 0.05f;
        [SerializeField, Range(1f, 20f), Tooltip("Metres per second a light wave travels out from the screen.")]
        float waveSpeed = 6f;
        [SerializeField, Tooltip("Seconds between waves while the film stays calm. 0 turns them off.")]
        float calmWaveEvery = 20f;
        [SerializeField, Range(0f, 2f)] float moonlight = 1f;
        [SerializeField, Tooltip("Where waves start when no screen is linked, in local space.")]
        Vector3 waveOriginFallback = new Vector3(0f, 2.2f, 6.5f);
        [SerializeField, HideInInspector] Vector4 oculus;
        [SerializeField, HideInInspector] Vector3 moonDirection = Vector3.up;

        static readonly int TimeId = Shader.PropertyToID("_GrottoTime");
        static readonly int PulseId = Shader.PropertyToID("_GrottoPulse");
        static readonly int GlowId = Shader.PropertyToID("_GrottoGlow");
        static readonly int OriginId = Shader.PropertyToID("_GrottoWaveOrigin");
        static readonly int OculusId = Shader.PropertyToID("_GrottoOculus");
        static readonly int MoonId = Shader.PropertyToID("_GrottoMoon");
        static readonly int ReflectionId = Shader.PropertyToID("_GrottoReflection");
        static Cubemap black;

        float clock, fast, slow, surge, waveAge = 99f, waveStrength, sinceWave;
        bool hasExternalFilmPulse;
        float externalFilmLuminance;
        Vector3 externalWaveOrigin;
        float runtimeGlowScale = 1f;
        float runtimeFilmTintOverride = -1f;
        float runtimeBeatScale = 1f;
        float runtimeMoonlightScale = 1f;

        public float EffectiveGlowBrightness => glowBrightness * runtimeGlowScale;
        public float EffectiveFilmTint => runtimeFilmTintOverride >= 0f ? runtimeFilmTintOverride : filmTint;
        public float EffectiveBeatResponse => beatResponse * runtimeBeatScale;

        public void SetRuntimeAtmosphere(float glowScale, float filmTintOverride, float beatScale, float moonlightScale)
        {
            runtimeGlowScale = Mathf.Clamp(glowScale, 0.1f, 2.5f);
            runtimeFilmTintOverride = filmTintOverride >= 0f ? Mathf.Clamp01(filmTintOverride) : -1f;
            runtimeBeatScale = Mathf.Clamp(beatScale, 0f, 3f);
            runtimeMoonlightScale = Mathf.Clamp(moonlightScale, 0f, 2.5f);
        }

        public void ResetRuntimeAtmosphere()
        {
            runtimeGlowScale = 1f;
            runtimeFilmTintOverride = -1f;
            runtimeBeatScale = 1f;
            runtimeMoonlightScale = 1f;
        }

        public void SetExternalFilmPulse(bool active, float luminance, Vector3 waveOrigin)
        {
            hasExternalFilmPulse = active;
            externalFilmLuminance = Mathf.Max(0f, luminance);
            externalWaveOrigin = waveOrigin;
        }

        public void ClearExternalFilmPulse()
        {
            hasExternalFilmPulse = false;
            externalFilmLuminance = 0f;
        }

        void OnEnable() => Publish();

        void OnDisable()
        {
            Shader.SetGlobalVector(PulseId, Vector4.zero);
            Shader.SetGlobalVector(GlowId, Vector4.zero);
        }

        void Update()
        {
            if (!Application.isPlaying) { Publish(); return; }
            float dt = Time.deltaTime;
            clock += dt;
            float luminance = 0f;
            if (hasExternalFilmPulse) luminance = externalFilmLuminance;
            else GrottoScreenLink.TryGetBrightness(out luminance);
            fast = Mathf.Lerp(fast, luminance, 1f - Mathf.Exp(-dt * 6f));
            slow = Mathf.Lerp(slow, luminance, 1f - Mathf.Exp(-dt * 0.6f));
            float rise = Mathf.Max(0f, fast - slow);
            float effBeat = EffectiveBeatResponse;
            surge = Mathf.Max(surge * Mathf.Exp(-dt * 1.8f), Mathf.Clamp01(rise * 3f) * effBeat);
            waveAge += dt;
            sinceWave += dt;
            if (effBeat > 0f && rise > beatThreshold && waveAge > 1.5f) StartWave(rise * 5f * effBeat);
            else if (calmWaveEvery > 0f && sinceWave > calmWaveEvery) StartWave(0.45f);
            Publish();
        }

        public void StartArrivalWave() => StartWave(0.56f);

        void StartWave(float strength)
        {
            waveAge = 0f;
            sinceWave = 0f;
            waveStrength = Mathf.Clamp(strength, 0.3f, 1f);
        }

        // Fixes the animated state, for captures and for baking the reflection.
        public void Pose(float time, float filmLuminance, float surgeLevel, float age, float strength)
        {
            clock = time;
            fast = slow = filmLuminance;
            surge = surgeLevel;
            waveAge = age;
            waveStrength = strength;
            Publish();
        }

        // The reflection cubemap is baked with the cave at rest and its own reflection off.
        public void PoseForBake()
        {
            Pose(0f, 0f, 0f, 99f, 0f);
            Shader.SetGlobalVector(GlowId, new Vector4(1f, 0f, 0f, waveSpeed));
            Shader.SetGlobalTexture(ReflectionId, Black());
        }

        public void Publish()
        {
            var t = transform;
            Shader.SetGlobalFloat(TimeId, clock);
            Shader.SetGlobalVector(PulseId, new Vector4(fast, surge, waveAge, waveStrength));
            Shader.SetGlobalVector(GlowId, new Vector4(EffectiveGlowBrightness, breathing, EffectiveFilmTint, waveSpeed));
            Vector3 origin = hasExternalFilmPulse
                ? externalWaveOrigin
                : (GrottoScreenLink.TryGetCentre(out var screen) ? screen : t.TransformPoint(waveOriginFallback));
            Shader.SetGlobalVector(OriginId, origin);
            Vector4 hole = t.TransformPoint(oculus);
            hole.w = oculus.w * t.lossyScale.x;
            Shader.SetGlobalVector(OculusId, hole);
            Vector4 moon = t.TransformDirection(moonDirection).normalized;
            moon.w = moonlight * runtimeMoonlightScale;
            Shader.SetGlobalVector(MoonId, moon);
            Shader.SetGlobalTexture(ReflectionId, reflection ? reflection : Black());
        }

        static Cubemap Black()
        {
            if (black) return black;
            black = new Cubemap(1, TextureFormat.RGBA32, false) { name = "Crystal Grotto no reflection", hideFlags = HideFlags.DontSave };
            for (int face = 0; face < 6; face++) black.SetPixel((CubemapFace)face, 0, 0, Color.black);
            black.Apply();
            return black;
        }
    }
}
