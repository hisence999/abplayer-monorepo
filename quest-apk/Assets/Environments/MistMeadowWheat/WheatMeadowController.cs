using UnityEngine;

namespace MistMeadowWheat
{
    /// <summary>
    /// Controls wind waves, morning mist, golden wheat mood, and optional film screen tint
    /// across all Mist Meadow Wheat shaders.
    /// </summary>
    [ExecuteAlways, DisallowMultipleComponent]
    public sealed class WheatMeadowController : MonoBehaviour
    {
        [Header("Wind & Waves")]
        [SerializeField, Range(0f, 2.5f)] float windSpeed = 1.0f;
        [SerializeField, Range(0f, 2.0f)] float windStrength = 1.0f;

        [Header("Atmosphere & Palette")]
        [SerializeField, Range(0.2f, 2.5f)] float fogDensity = 0.85f;
        [SerializeField, Range(-0.4f, 0.6f), Tooltip("Offset added to material Golden Mix: negative=lush green, positive=golden wheat.")]
        float goldenOffset = 0f;

        [Header("Optional Film Link")]
        [SerializeField] Color filmTint = Color.white;
        [SerializeField, Range(0f, 1f)] float filmTintWeight = 0f;

        static readonly int TimeId = Shader.PropertyToID("_WheatTime");
        static readonly int WindSpeedId = Shader.PropertyToID("_WheatWindSpeed");
        static readonly int WindStrengthId = Shader.PropertyToID("_WheatWindStrength");
        static readonly int FogDensityId = Shader.PropertyToID("_WheatFogDensity");
        static readonly int GoldenMixId = Shader.PropertyToID("_WheatGoldenMix");
        static readonly int ExposureId = Shader.PropertyToID("_WheatExposure");
        static readonly int ScreenTintId = Shader.PropertyToID("_WheatScreenTint");
        static readonly int ScreenCenterId = Shader.PropertyToID("_WheatScreenCenter");
        static readonly int ScreenRightId = Shader.PropertyToID("_WheatScreenRight");
        static readonly int ScreenUpId = Shader.PropertyToID("_WheatScreenUp");
        static readonly int ScreenEdgeTexId = Shader.PropertyToID("_WheatScreenEdgeTex");

        float manualTime = -1f;
        float runtimeExposure = 1f;

        public float GoldenOffset { get => goldenOffset; set { goldenOffset = value; ApplyGlobals(); } }
        public float WindSpeed { get => windSpeed; set { windSpeed = value; ApplyGlobals(); } }
        public float WindStrength { get => windStrength; set { windStrength = value; ApplyGlobals(); } }
        public float FogDensity { get => fogDensity; set { fogDensity = value; ApplyGlobals(); } }
        public float EffectiveExposure => runtimeExposure;

        public void SetRuntimeExposure(float exposure)
        {
            runtimeExposure = Mathf.Clamp(exposure, 0.08f, 1.5f);
            ApplyGlobals();
        }

        public void SetScreenLight(Vector3 center, Vector3 rightHalf, Vector3 upHalf, float strength, Texture edgeTex)
        {
            if (strength <= 0.001f)
            {
                Shader.SetGlobalVector(ScreenCenterId, Vector4.zero);
                return;
            }
            Shader.SetGlobalVector(ScreenCenterId, new Vector4(center.x, center.y, center.z, strength));
            Shader.SetGlobalVector(ScreenRightId, rightHalf);
            Shader.SetGlobalVector(ScreenUpId, upHalf);
            Shader.SetGlobalTexture(ScreenEdgeTexId, edgeTex ? edgeTex : Texture2D.blackTexture);
        }

        public void ResetRuntimeAtmosphere()
        {
            runtimeExposure = 1f;
            filmTint = Color.white;
            filmTintWeight = 0f;
            Shader.SetGlobalFloat(ExposureId, 0f);
            Shader.SetGlobalVector(ScreenTintId, Vector4.zero);
            Shader.SetGlobalVector(ScreenCenterId, Vector4.zero);
        }

        public void SetScreenTint(Color linearOrSrgbColor, float weight)
        {
            filmTint = linearOrSrgbColor;
            filmTintWeight = Mathf.Clamp01(weight);
            ApplyGlobals();
        }

        public void SetManualTime(float timeSeconds)
        {
            manualTime = timeSeconds;
            ApplyGlobals();
        }

        public void ClearManualTime()
        {
            manualTime = -1f;
            ApplyGlobals();
        }

        void OnEnable() => ApplyGlobals();

        void OnDisable() => ResetRuntimeAtmosphere();

        void Update()
        {
            if (manualTime < 0f)
            {
                float t = Application.isPlaying ? Time.time : Time.realtimeSinceStartup;
                Shader.SetGlobalFloat(TimeId, t);
            }
            ApplyGlobals();
        }

        void OnValidate() => ApplyGlobals();

        public void ApplyGlobals()
        {
            if (manualTime >= 0f) Shader.SetGlobalFloat(TimeId, manualTime);
            Shader.SetGlobalFloat(WindSpeedId, Mathf.Max(0.01f, windSpeed));
            Shader.SetGlobalFloat(WindStrengthId, Mathf.Max(0.01f, windStrength));
            Shader.SetGlobalFloat(FogDensityId, Mathf.Max(0.05f, fogDensity));
            Shader.SetGlobalFloat(GoldenMixId, goldenOffset);
            Shader.SetGlobalFloat(ExposureId, runtimeExposure);
            Color c = QualitySettings.activeColorSpace == ColorSpace.Linear ? filmTint.linear : filmTint;
            Shader.SetGlobalVector(ScreenTintId, new Vector4(c.r, c.g, c.b, filmTintWeight));
        }
    }
}
