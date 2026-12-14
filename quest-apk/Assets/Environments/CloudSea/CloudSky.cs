using UnityEngine;

namespace CloudSea
{
    // Owns the sun and the dusk palette shared by the sky, the cloud sea and the platform.
    [ExecuteAlways, DisallowMultipleComponent]
    public sealed class CloudSky : MonoBehaviour
    {
        [SerializeField, Range(-2f, 25f), Tooltip("Degrees above the horizon.")] float sunElevation = 5f;
        [SerializeField, Range(-180f, 180f), Tooltip("Degrees clockwise from straight ahead (+Z).")] float sunAzimuth = 58f;
        [SerializeField] Color sunColor = new Color(1f, 0.66f, 0.38f);
        [SerializeField, Range(0f, 4f)] float sunIntensity = 1.5f;
        [SerializeField] Color zenith = new Color(0.22f, 0.30f, 0.55f);
        [SerializeField] Color horizonSun = new Color(1f, 0.62f, 0.34f);
        [SerializeField] Color horizonAway = new Color(0.86f, 0.60f, 0.70f);
        [SerializeField] Color earthShadow = new Color(0.42f, 0.44f, 0.62f);
        [SerializeField, Tooltip("Cloud colour where the sun does not reach.")] Color cloudShade = new Color(0.50f, 0.44f, 0.62f);
        [SerializeField, Range(0f, 4f), Tooltip("Speed of cloud drift. 1 is the material's wind.")] float timeScale = 1f;

        static readonly int Time = Shader.PropertyToID("_CloudTime");
        static readonly int SunDir = Shader.PropertyToID("_CloudSunDir");
        static readonly int SunColor = Shader.PropertyToID("_CloudSunColor");
        static readonly int Zenith = Shader.PropertyToID("_CloudZenith");
        static readonly int HorizonSun = Shader.PropertyToID("_CloudHorizonSun");
        static readonly int HorizonAway = Shader.PropertyToID("_CloudHorizonAway");
        static readonly int EarthShadow = Shader.PropertyToID("_CloudEarthShadow");
        static readonly int Shade = Shader.PropertyToID("_CloudShade");

        float clock;
        float runtimeSkyScale = 1f;
        float runtimeSunScale = 1f;

        public float EffectiveSkyExposure => runtimeSkyScale;

        public void SetRuntimeExposure(float skyScale, float sunScale)
        {
            runtimeSkyScale = Mathf.Clamp(skyScale, 0.08f, 1.5f);
            runtimeSunScale = Mathf.Clamp(sunScale, 0.05f, 1.6f);
            Publish(clock);
        }

        public void ResetRuntimeExposure()
        {
            runtimeSkyScale = 1f;
            runtimeSunScale = 1f;
            Publish(clock);
        }

        void OnEnable() => Publish(clock);

        void OnDisable()
        {
            runtimeSkyScale = 1f;
            runtimeSunScale = 1f;
        }

        void Update()
        {
            if (Application.isPlaying) clock += UnityEngine.Time.deltaTime * timeScale;
            Publish(clock);
        }

        // SetGlobalColor converts these sRGB inspector colours to linear in a linear project.
        public void Publish(float time)
        {
            clock = time;
            float el = sunElevation * Mathf.Deg2Rad, az = sunAzimuth * Mathf.Deg2Rad;
            Shader.SetGlobalFloat(Time, time);
            Shader.SetGlobalVector(SunDir, new Vector4(Mathf.Sin(az) * Mathf.Cos(el), Mathf.Sin(el), Mathf.Cos(az) * Mathf.Cos(el), 0f));
            Shader.SetGlobalColor(SunColor, sunColor.linear * (sunIntensity * runtimeSunScale));
            Shader.SetGlobalColor(Zenith, zenith.linear * runtimeSkyScale);
            Shader.SetGlobalColor(HorizonSun, horizonSun.linear * runtimeSkyScale);
            Shader.SetGlobalColor(HorizonAway, horizonAway.linear * runtimeSkyScale);
            Shader.SetGlobalColor(EarthShadow, earthShadow.linear * runtimeSkyScale);
            Shader.SetGlobalColor(Shade, cloudShade.linear * runtimeSkyScale);
        }

        void OnValidate() => Publish(clock);
    }
}
