using UnityEngine;

namespace ABPlayer
{
    /// <summary>
    /// Shared single-eye, color-space-correct mipmapped film sampler for virtual environments.
    /// Prevents sRGB double-gamma washout on Android external textures and prevents SBS/OU
    /// stereo frames from reflecting side-by-side double images onto water/clouds.
    /// </summary>
    internal sealed class EnvironmentFilmSampler
    {
        const string CopyShaderResourcePath = "Shaders/ABPlayerEnvironmentFilmCopy";
        const float SampleIntervalSeconds = 0.045f; // ~22 Hz cap matches Quest 20 Hz lighting export

        static readonly int StereoLayoutId = Shader.PropertyToID("_StereoLayout");
        static readonly int SourceIsGammaId = Shader.PropertyToID("_SourceIsGamma");
        static readonly int VideoToneGainId = Shader.PropertyToID("_VideoToneGain");
        static readonly int VideoToneOffsetId = Shader.PropertyToID("_VideoToneOffset");

        Material copyMaterial;
        RenderTexture mirror;
        Texture lastSource;
        string lastSessionId;
        int lastStereoLayout = -1;
        float nextSampleAt;
        bool hasValidFrame;

        public RenderTexture Texture => hasValidFrame ? mirror : null;
        public int Width => mirror ? mirror.width : 0;
        public float AverageLod => mirror ? Mathf.Floor(Mathf.Log(Mathf.Max(mirror.width, mirror.height), 2f)) : 0f;

        public bool Sample(MyVulkanSurfacePlugin player, Vector2Int requestedSize)
        {
            if (!player || !player.HasFrame || !player.VideoTexture ||
                Relighted.GetNotInFeedOrJustSwitchedToAFeedButNoVideoPlaying())
            {
                hasValidFrame = false;
                return false;
            }

            if (!EnsureCopyMaterial())
            {
                hasValidFrame = false;
                return false;
            }

            int width = Mathf.Clamp(requestedSize.x > 0 ? requestedSize.x : 256, 32, 512);
            int height = Mathf.Clamp(requestedSize.y > 0 ? requestedSize.y : 144, 32, 512);
            bool recreated = EnsureMirror(width, height);

            Texture src = player.VideoTexture;
            string session = player.currentTrackedPlaySessionId;
            int layout = player.StereoLayout;
            bool playing = player.IsPlaying != null && player.IsPlaying.Value;
            float now = Time.unscaledTime;

            bool sourceChanged = recreated || !hasValidFrame || src != lastSource ||
                !string.Equals(session, lastSessionId) || layout != lastStereoLayout;
            if (!sourceChanged && (!playing || now < nextSampleAt))
                return hasValidFrame;

            copyMaterial.SetFloat(StereoLayoutId, layout);
            copyMaterial.SetFloat(SourceIsGammaId, Application.platform == RuntimePlatform.Android ? 1f : 0f);
            copyMaterial.SetVector(VideoToneGainId, player.ToneGain);
            copyMaterial.SetVector(VideoToneOffsetId, player.ToneOffset);

            var prevActive = RenderTexture.active;
            try
            {
                Graphics.Blit(src, mirror, copyMaterial, 0);
            }
            finally
            {
                RenderTexture.active = prevActive;
            }

            lastSource = src;
            lastSessionId = session;
            lastStereoLayout = layout;
            nextSampleAt = now + SampleIntervalSeconds;
            hasValidFrame = true;
            return true;
        }

        bool EnsureCopyMaterial()
        {
            if (copyMaterial) return true;
            var shader = Resources.Load<Shader>(CopyShaderResourcePath);
            if (!shader) return false;
            copyMaterial = new Material(shader) { hideFlags = HideFlags.DontSave };
            return true;
        }

        bool EnsureMirror(int width, int height)
        {
            if (mirror && mirror.width == width && mirror.height == height)
                return false;
            ReleaseMirror();
            mirror = new RenderTexture(width, height, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB)
            {
                name = "ABPlayer Environment Film Mirror",
                useMipMap = true,
                autoGenerateMips = true,
                wrapMode = TextureWrapMode.Clamp,
                filterMode = FilterMode.Trilinear,
                hideFlags = HideFlags.DontSave
            };
            mirror.Create();
            return true;
        }

        public void ReleaseMirror()
        {
            hasValidFrame = false;
            lastSource = null;
            lastSessionId = null;
            lastStereoLayout = -1;
            if (!mirror) return;
            if (RenderTexture.active == mirror) RenderTexture.active = null;
            mirror.Release();
            if (Application.isPlaying) Object.Destroy(mirror);
            else Object.DestroyImmediate(mirror);
            mirror = null;
        }

        public void Dispose()
        {
            ReleaseMirror();
            if (!copyMaterial) return;
            if (Application.isPlaying) Object.Destroy(copyMaterial);
            else Object.DestroyImmediate(copyMaterial);
            copyMaterial = null;
        }
    }
}
