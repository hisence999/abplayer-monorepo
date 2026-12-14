using System;
using System.IO;
using UnityEditor;
using UnityEditor.Android;
using UnityEditor.Build;
using UnityEngine;

namespace ABPlayer.Editor
{
    public static class BrandIconSetup
    {
        internal const string MainIconPath = "Assets/ABPlayer/Branding/ABPlayerIcon.png";
        internal const string BannerPath = "Assets/ABPlayer/Branding/ABPlayerBanner.png";

        [MenuItem("ABPlayer/Branding/Apply App Icons")]
        public static void ApplyAndVerify()
        {
            ConfigureImporter(MainIconPath, 512);
            ConfigureImporter(BannerPath, 2048);
            AssetDatabase.Refresh(ImportAssetOptions.ForceSynchronousImport);

            var mainIcon = LoadIcon(MainIconPath);

            // Default icon across targets.
            PlayerSettings.SetIcons(NamedBuildTarget.Unknown, new[] { mainIcon }, IconKind.Any);

            // Clear Android Adaptive (API 26+) slots so Unity emits direct raster PNG
            // mipmaps rather than mipmap-anydpi-v26 XML. Quest launchers (Lightning Launcher,
            // QGO) and PC APK tools resolve direct BitmapDrawable PNGs reliably without
            // AdaptiveIconDrawable intrinsic-size fallbacks.
            var adaptive = PlayerSettings.GetPlatformIcons(NamedBuildTarget.Android, AndroidPlatformIconKind.Adaptive);
            foreach (var slot in adaptive)
            {
                slot.SetTextures(Array.Empty<Texture2D>());
            }
            PlayerSettings.SetPlatformIcons(NamedBuildTarget.Android, AndroidPlatformIconKind.Adaptive, adaptive);

            // Android Round & Legacy icons across all density buckets.
            foreach (var kind in new[] { AndroidPlatformIconKind.Round, AndroidPlatformIconKind.Legacy })
            {
                var slots = PlayerSettings.GetPlatformIcons(NamedBuildTarget.Android, kind);
                foreach (var slot in slots)
                {
                    slot.SetTexture(mainIcon, 0);
                }
                PlayerSettings.SetPlatformIcons(NamedBuildTarget.Android, kind, slots);
            }

            AssetDatabase.SaveAssets();
            AssetVerifier.Verify();
            Debug.Log("[BrandIconSetup] Applied Default, Android Round & Legacy PNG icons (cleared Adaptive XML) + verified 1280x720 banner.");
        }

        private static void ConfigureImporter(string assetPath, int maxSize)
        {
            AssetDatabase.ImportAsset(assetPath, ImportAssetOptions.ForceSynchronousImport);
            var importer = AssetImporter.GetAtPath(assetPath) as TextureImporter;
            if (importer == null)
            {
                throw new InvalidDataException("Missing TextureImporter for " + assetPath);
            }
            bool dirty = false;
            if (importer.textureType != TextureImporterType.Default) { importer.textureType = TextureImporterType.Default; dirty = true; }
            if (importer.npotScale != TextureImporterNPOTScale.None) { importer.npotScale = TextureImporterNPOTScale.None; dirty = true; }
            if (importer.mipmapEnabled) { importer.mipmapEnabled = false; dirty = true; }
            if (!importer.sRGBTexture) { importer.sRGBTexture = true; dirty = true; }
            if (!importer.alphaIsTransparency) { importer.alphaIsTransparency = true; dirty = true; }
            if (importer.wrapMode != TextureWrapMode.Clamp) { importer.wrapMode = TextureWrapMode.Clamp; dirty = true; }
            if (importer.textureCompression != TextureImporterCompression.Uncompressed) { importer.textureCompression = TextureImporterCompression.Uncompressed; dirty = true; }
            if (importer.maxTextureSize != maxSize) { importer.maxTextureSize = maxSize; dirty = true; }
            if (dirty)
            {
                importer.SaveAndReimport();
            }
        }

        private static Texture2D LoadIcon(string assetPath)
        {
            var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(assetPath);
            if (tex == null)
            {
                throw new InvalidDataException("Failed to load icon texture: " + assetPath);
            }
            return tex;
        }
    }

    // Injects the 1280x720 launcher banner (android:banner="@drawable/abplayer_launcher_banner")
    // and full-resolution 512x512 xxxhdpi raster icons into the exported Android launcher module,
    // and clears any stale mipmap-anydpi-v26 adaptive XML from prior incremental Gradle builds.
    public sealed class BrandIconGradlePostprocessor : IPostGenerateGradleAndroidProject
    {
        public int callbackOrder => 998;

        public void OnPostGenerateGradleAndroidProject(string library)
        {
            string projectRoot = Path.GetDirectoryName(Application.dataPath);
            string bannerSrc = Path.Combine(projectRoot, BrandIconSetup.BannerPath);
            string iconSrc = Path.Combine(projectRoot, BrandIconSetup.MainIconPath);
            if (!File.Exists(bannerSrc))
                throw new BuildFailedException("Missing launcher banner PNG: " + bannerSrc);
            if (!File.Exists(iconSrc))
                throw new BuildFailedException("Missing launcher icon PNG: " + iconSrc);

            string launcherRes = Path.GetFullPath(Path.Combine(library, "..", "launcher", "src", "main", "res"));
            string drawableNoDpi = Path.Combine(launcherRes, "drawable-nodpi");
            Directory.CreateDirectory(drawableNoDpi);
            File.Copy(bannerSrc, Path.Combine(drawableNoDpi, "abplayer_launcher_banner.png"), true);

            string xxxhdpi = Path.Combine(launcherRes, "mipmap-xxxhdpi");
            Directory.CreateDirectory(xxxhdpi);
            File.Copy(iconSrc, Path.Combine(xxxhdpi, "app_icon.png"), true);
            File.Copy(iconSrc, Path.Combine(xxxhdpi, "app_icon_round.png"), true);

            // Remove any stale adaptive-icon XML/layers left over from incremental builds so
            // PackageManager & aapt2 resolve directly to raster PNG BitmapDrawables.
            string anyDpi = Path.Combine(launcherRes, "mipmap-anydpi-v26");
            foreach (string xml in new[] { "app_icon.xml", "app_icon_round.xml" })
            {
                string p = Path.Combine(anyDpi, xml);
                if (File.Exists(p)) File.Delete(p);
            }
            if (Directory.Exists(launcherRes))
            {
                foreach (string dir in Directory.GetDirectories(launcherRes, "mipmap-*"))
                {
                    foreach (string layer in new[] { "ic_launcher_background.png", "ic_launcher_foreground.png" })
                    {
                        string p = Path.Combine(dir, layer);
                        if (File.Exists(p)) File.Delete(p);
                    }
                }
            }
        }
    }
}
