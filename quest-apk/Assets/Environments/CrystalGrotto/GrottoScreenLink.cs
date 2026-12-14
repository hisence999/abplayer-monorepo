using UnityEngine;
using UnityEngine.Rendering;

namespace CrystalGrotto
{
    // Put this on the film screen. The quad's scale is the screen size in metres.
    // The grotto reads a small mipmapped copy of the frame for reflections and light,
    // and the frame's average brightness drives the glow's response to the film.
    [ExecuteAlways, DisallowMultipleComponent]
    public sealed class GrottoScreenLink : MonoBehaviour
    {
        [SerializeField, Tooltip("The frame shown on the screen.")] Texture source;
        [SerializeField, Range(0f, 2f)] float brightness = 1f;
        [SerializeField, Tooltip("Water and crystals only read blurred mips, so a small copy is enough.")]
        Vector2Int mirrorSize = new Vector2Int(256, 144);

        static readonly int ScreenTex = Shader.PropertyToID("_GrottoScreenTex");
        static readonly int Center = Shader.PropertyToID("_GrottoScreenCenter");
        static readonly int Right = Shader.PropertyToID("_GrottoScreenRight");
        static readonly int Up = Shader.PropertyToID("_GrottoScreenUp");
        static readonly int Params = Shader.PropertyToID("_GrottoScreenParams");
        static GrottoScreenLink active;
        RenderTexture mirror;
        Color average;
        bool hasAverage, pending;

        public Texture Source { get => source; set => source = value; }

        // Average film luminance from the last finished readback, a few frames old at most.
        public static bool TryGetBrightness(out float luminance)
        {
            luminance = 0f;
            if (!active || !active.isActiveAndEnabled || !active.source || !active.hasAverage) return false;
            var c = active.average;
            luminance = 0.2126f * c.r + 0.7152f * c.g + 0.0722f * c.b;
            return true;
        }

        public static bool TryGetCentre(out Vector3 centre)
        {
            centre = default;
            if (!active || !active.isActiveAndEnabled || !active.source) return false;
            centre = active.transform.position;
            return true;
        }

        void OnEnable() => active = this;

        void LateUpdate() => Publish();

        void OnDisable()
        {
            if (active == this) active = null;
            hasAverage = false;
            Shader.SetGlobalVector(Center, Vector4.zero);
            if (mirror) { mirror.Release(); DestroyImmediate(mirror); }
        }

        public void Publish()
        {
            if (!source) { Shader.SetGlobalVector(Center, Vector4.zero); return; }
            int width = Mathf.Max(mirrorSize.x, 16), height = Mathf.Max(mirrorSize.y, 16);
            if (!mirror || mirror.width != width || mirror.height != height)
            {
                if (mirror) { mirror.Release(); DestroyImmediate(mirror); }
                mirror = new RenderTexture(width, height, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB)
                {
                    name = "Crystal Grotto film copy", useMipMap = true, autoGenerateMips = true,
                    wrapMode = TextureWrapMode.Clamp, filterMode = FilterMode.Trilinear, hideFlags = HideFlags.DontSave,
                };
                mirror.Create();
            }
            Graphics.Blit(source, mirror);
            var t = transform;
            var scale = t.lossyScale;
            Vector4 centre = t.position;
            centre.w = 1f;
            Shader.SetGlobalTexture(ScreenTex, mirror);
            Shader.SetGlobalVector(Center, centre);
            Shader.SetGlobalVector(Right, t.right * (scale.x * 0.5f));
            Shader.SetGlobalVector(Up, t.up * (scale.y * 0.5f));
            float averageLod = Mathf.Floor(Mathf.Log(Mathf.Max(width, height), 2f));
            Shader.SetGlobalVector(Params, new Vector4(brightness, averageLod, 0f, width));

            // The 1x1 mip is read back without stalling the GPU; the glow only needs its rhythm.
            if (Application.isPlaying && !pending && SystemInfo.supportsAsyncGPUReadback)
            {
                pending = true;
                AsyncGPUReadback.Request(mirror, mirror.mipmapCount - 1, TextureFormat.RGBA32, OnAverage);
            }
        }

        void OnAverage(AsyncGPUReadbackRequest request)
        {
            pending = false;
            if (!this || request.hasError) return;
            var data = request.GetData<Color32>();
            if (data.Length == 0) return;
            average = ((Color)data[0]).linear * brightness;
            hasAverage = true;
        }
    }
}
