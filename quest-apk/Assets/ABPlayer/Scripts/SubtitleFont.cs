using System.Collections.Generic;
using TMPro;
using UnityEngine;

namespace ABPlayer
{
    public sealed class SubtitleFont : ScriptableObject
    {
        public Font source;
        public Font traditionalChinese;
        public Font korean;

        static readonly List<TMP_FontAsset> runtimeFaces = new();
        static List<TMP_FontAsset> authoredFallbacks;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Install()
        {
            Restore();
            var config = Resources.Load<SubtitleFont>("SubtitleFont");
            if (!config) return;
            authoredFallbacks = TMP_Settings.fallbackFontAssets;
            var runtime = authoredFallbacks != null ? new List<TMP_FontAsset>(authoredFallbacks) : new List<TMP_FontAsset>();
            // Dynamic 64pt SDFAA fallback uses CatalogChinese.otf (Noto Sans SC Regular: full SC/TC/JP/punctuation)
            // for any characters outside baked NotoSansSC-Regular.asset.
            var primaryFace = Resources.Load<Font>("CatalogChinese");
            foreach (var face in new[] { primaryFace, config.source != primaryFace ? config.source : null })
            {
                if (!face || runtime.Exists(f => f && f.sourceFontFile == face)) continue;
                var extension = TMP_FontAsset.CreateFontAsset(face, 64, 8,
                    UnityEngine.TextCore.LowLevel.GlyphRenderMode.SDFAA, 1024, 1024, AtlasPopulationMode.Dynamic, true);
                if (!extension) continue;
                extension.name = face.name + " (runtime)";
                extension.boldStyle = 0.55f;
                extension.hideFlags = HideFlags.DontSave;
                if (extension.material)
                {
                    extension.material.SetFloat("_WeightBold", 0.55f);
                    extension.material.hideFlags = HideFlags.DontSave;
                }
                if (extension.atlasTextures != null)
                {
                    foreach (var tex in extension.atlasTextures)
                        if (tex) tex.hideFlags = HideFlags.DontSave;
                }
                runtime.Add(extension);
                runtimeFaces.Add(extension);
            }
            TMP_Settings.fallbackFontAssets = runtime;
            Application.quitting -= Restore;
            Application.quitting += Restore;
        }

        static void DestroyTemp(Object obj)
        {
            if (!obj) return;
            if (Application.isPlaying) Destroy(obj); else DestroyImmediate(obj);
        }

        static void Restore()
        {
            Application.quitting -= Restore;
            if (authoredFallbacks != null)
            {
                TMP_Settings.fallbackFontAssets = authoredFallbacks;
                authoredFallbacks = null;
            }
            foreach (var face in runtimeFaces)
            {
                if (!face) continue;
                if (face.atlasTextures != null)
                {
                    foreach (var tex in face.atlasTextures) DestroyTemp(tex);
                }
                DestroyTemp(face.material);
                DestroyTemp(face);
            }
            runtimeFaces.Clear();
        }
    }
}
