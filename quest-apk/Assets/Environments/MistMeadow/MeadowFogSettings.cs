using UnityEngine;

namespace MistMeadow
{
    [ExecuteAlways, DisallowMultipleComponent]
    public sealed class MeadowFogSettings : MonoBehaviour
    {
        [SerializeField, Range(9f,26f), Tooltip("Visibility in the densest ground mist, in metres. Thinner patches reveal the grass farther out.")]
        float visibilityMetres = 20f;
        static readonly int Visibility = Shader.PropertyToID("_MeadowVisibility");
        static readonly int Exposure = Shader.PropertyToID("_MeadowExposure");
        static readonly int FilmTint = Shader.PropertyToID("_MeadowFilmTint");
        static readonly int ScreenCenter = Shader.PropertyToID("_MeadowScreenCenter");
        static readonly int ScreenRight = Shader.PropertyToID("_MeadowScreenRight");
        static readonly int ScreenUp = Shader.PropertyToID("_MeadowScreenUp");
        static readonly int ScreenEdgeTex = Shader.PropertyToID("_MeadowScreenEdgeTex");
        MaterialPropertyBlock properties;
        float runtimeExposure = 1f;
        Color runtimeFilmTint = Color.black;
        float runtimeFilmTintWeight;

        public float EffectiveExposure => runtimeExposure;

        public void SetRuntimeAtmosphere(float exposure, Color linearFilmTint, float filmTintWeight)
        {
            runtimeExposure = Mathf.Clamp(exposure, 0.08f, 1.5f);
            runtimeFilmTint = linearFilmTint;
            runtimeFilmTintWeight = Mathf.Clamp01(filmTintWeight);
            ApplyAtmosphereGlobals();
        }

        public void SetScreenLight(Vector3 center, Vector3 rightHalf, Vector3 upHalf, float strength, Texture edgeTex)
        {
            if (strength <= 0.001f)
            {
                Shader.SetGlobalVector(ScreenCenter, Vector4.zero);
                return;
            }
            Shader.SetGlobalVector(ScreenCenter, new Vector4(center.x, center.y, center.z, strength));
            Shader.SetGlobalVector(ScreenRight, rightHalf);
            Shader.SetGlobalVector(ScreenUp, upHalf);
            Shader.SetGlobalTexture(ScreenEdgeTex, edgeTex ? edgeTex : Texture2D.blackTexture);
        }

        public void ResetRuntimeAtmosphere()
        {
            runtimeExposure = 1f;
            runtimeFilmTint = Color.black;
            runtimeFilmTintWeight = 0f;
            Shader.SetGlobalFloat(Exposure, 0f);
            Shader.SetGlobalVector(FilmTint, Vector4.zero);
            Shader.SetGlobalVector(ScreenCenter, Vector4.zero);
        }

        void OnEnable()
        {
            Apply();
            ApplyAtmosphereGlobals();
        }

        void OnDisable()
        {
            ResetRuntimeAtmosphere();
#if UNITY_EDITOR
            UnityEditor.EditorApplication.delayCall -= Apply;
#endif
        }

        void ApplyAtmosphereGlobals()
        {
            Shader.SetGlobalFloat(Exposure, runtimeExposure);
            Shader.SetGlobalVector(FilmTint, new Vector4(runtimeFilmTint.r, runtimeFilmTint.g, runtimeFilmTint.b, runtimeFilmTintWeight));
        }

        void Apply()
        {
            if (!this || !isActiveAndEnabled) return;
            properties ??= new MaterialPropertyBlock();
            foreach (var surface in GetComponentsInChildren<MeshRenderer>(true))
            {
                surface.GetPropertyBlock(properties);
                properties.SetFloat(Visibility, Mathf.Clamp(visibilityMetres, 9f, 26f));
                surface.SetPropertyBlock(properties);
            }
        }

#if UNITY_EDITOR
        void OnValidate()
        {
            UnityEditor.EditorApplication.delayCall -= Apply;
            UnityEditor.EditorApplication.delayCall += Apply;
        }
#endif
    }
}
