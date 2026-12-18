using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Android;
using UnityEditor.Build;
using UnityEngine;

namespace ABPlayer.Editor
{
    /// <summary>
    /// Build-time injection & zero-residue exclusion controller for the modular FieldDebugRecorder.
    /// - Enable/Disable via Unity Menu: ABPlayer -> Field Debug Module -> Enable / Disable
    /// - Or exclude cleanly via env var ABPLAYER_FIELD_DEBUG=0 or deleting Assets/Modules/FieldDebugRecorder/.
    /// </summary>
    public sealed class FieldDebugModuleBuild : IPostGenerateGradleAndroidProject
    {
        public const string DefineSymbol = "ABPLAYER_FIELD_DEBUG";
        const string ManifestBegin = "<!-- BEGIN ABPlayer FieldDebug -->";
        const string ManifestEnd = "<!-- END ABPlayer FieldDebug -->";
        const string GradleApplyLine = "apply from: 'abplayer-field-debug.gradle'";

        public int callbackOrder => 1005;

        static string ModuleAndroidRoot => Path.Combine(Application.dataPath, "Modules/FieldDebugRecorder/Android~");

        public static bool IsEnabledForAndroid()
        {
            string env = Environment.GetEnvironmentVariable(DefineSymbol);
            if (string.Equals(env, "0", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(env, "false", StringComparison.OrdinalIgnoreCase))
                return false;
            return HasDefine(NamedBuildTarget.Android);
        }

        static bool HasDefine(NamedBuildTarget target)
        {
            PlayerSettings.GetScriptingDefineSymbols(target, out string[] defines);
            return defines != null && defines.Contains(DefineSymbol, StringComparer.Ordinal);
        }

        static void SetDefine(NamedBuildTarget target, bool enabled)
        {
            PlayerSettings.GetScriptingDefineSymbols(target, out string[] defines);
            var list = new List<string>(defines ?? Array.Empty<string>());
            list.RemoveAll(d => string.Equals(d, DefineSymbol, StringComparison.Ordinal));
            if (enabled) list.Add(DefineSymbol);
            PlayerSettings.SetScriptingDefineSymbols(target, list.ToArray());
        }

        [MenuItem("ABPlayer/Field Debug Module/Enable (Include in Builds)")]
        public static void EnableModule()
        {
            SetDefine(NamedBuildTarget.Android, true);
            SetDefine(NamedBuildTarget.Standalone, true);
            AssetDatabase.SaveAssets();
            Debug.Log("[FieldDebug] Module ENABLED (ABPLAYER_FIELD_DEBUG added to Android & Standalone).");
        }

        [MenuItem("ABPlayer/Field Debug Module/Disable (Exclude from Builds)")]
        public static void DisableModule()
        {
            SetDefine(NamedBuildTarget.Android, false);
            SetDefine(NamedBuildTarget.Standalone, false);
            AssetDatabase.SaveAssets();
            Debug.Log("[FieldDebug] Module DISABLED (ABPLAYER_FIELD_DEBUG removed; builds will contain zero debugrec code/permissions).");
        }

        [MenuItem("ABPlayer/Field Debug Module/Status")]
        public static void LogStatus()
        {
            Debug.Log($"[FieldDebug] Android={HasDefine(NamedBuildTarget.Android)}, Standalone={HasDefine(NamedBuildTarget.Standalone)}, Env={Environment.GetEnvironmentVariable(DefineSymbol) ?? "(unset)"}");
        }

#if !ABPLAYER_PICO
        /// <summary>
        /// Batchmode entrypoint to build a 100% clean Release APK with FieldDebug completely stripped,
        /// without permanently mutating ProjectSettings.
        /// </summary>
        public static void BuildQuest3ReleaseClean()
        {
            bool hadAndroid = HasDefine(NamedBuildTarget.Android);
            bool hadStandalone = HasDefine(NamedBuildTarget.Standalone);
            try
            {
                SetDefine(NamedBuildTarget.Android, false);
                SetDefine(NamedBuildTarget.Standalone, false);
                StaticVerifierAndApkBuilder.BuildQuest3(false);
            }
            finally
            {
                SetDefine(NamedBuildTarget.Android, hadAndroid);
                SetDefine(NamedBuildTarget.Standalone, hadStandalone);
                AssetDatabase.SaveAssets();
            }
            if (Application.isBatchMode) EditorApplication.Exit(0);
        }
#endif

        public void OnPostGenerateGradleAndroidProject(string library)
        {
            string javaDestDir = Path.Combine(library, "src/main/java/com/abplayer/xr/debugrec");
            string gradleIncludeDest = Path.Combine(library, "abplayer-field-debug.gradle");
            string proguardDest = Path.Combine(library, "proguard-field-debug.txt");
            string buildGradlePath = Path.Combine(library, "build.gradle");
            string manifestPath = Path.Combine(library, "src/main/AndroidManifest.xml");

            bool include = IsEnabledForAndroid() && Directory.Exists(ModuleAndroidRoot);

            // Always strip previous injected blocks first so incremental Unity exports never keep stale artifacts.
            StripManifestBlock(manifestPath);
            StripGradleApplyLine(buildGradlePath);
            if (!include)
            {
                RecycleGeneratedFiles(library, javaDestDir, gradleIncludeDest, proguardDest);
                Debug.Log("[FieldDebug] Module excluded from Android Gradle export.");
                return;
            }

            string javaSrcDir = Path.Combine(ModuleAndroidRoot, "java/com/abplayer/xr/debugrec");
            Directory.CreateDirectory(javaDestDir);
            foreach (string srcFile in Directory.GetFiles(javaSrcDir, "*.java"))
                File.Copy(srcFile, Path.Combine(javaDestDir, Path.GetFileName(srcFile)), true);

            File.Copy(Path.Combine(ModuleAndroidRoot, "proguard-field-debug.txt"), proguardDest, true);
            File.Copy(Path.Combine(ModuleAndroidRoot, "field-debug.gradle"), gradleIncludeDest, true);

            string gradleText = File.ReadAllText(buildGradlePath);
            if (!gradleText.Contains(GradleApplyLine))
                File.AppendAllText(buildGradlePath, "\n" + GradleApplyLine + "\n");

            InjectManifestBlock(manifestPath);
            Debug.Log("[FieldDebug] Injected MediaProjection Java sources, ForegroundService manifest entries, and ProGuard rules.");
        }

        static void RecycleGeneratedFiles(string library, params string[] paths)
        {
            string root = Path.GetFullPath(library).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            foreach (string path in paths)
            {
                string full = Path.GetFullPath(path);
                if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new BuildFailedException(full);
                if (!Directory.Exists(full) && !File.Exists(full)) continue;
                string method = Directory.Exists(full) ? "DeleteDirectory" : "DeleteFile";
                var start = new System.Diagnostics.ProcessStartInfo("pwsh",
                    "-NoProfile -NonInteractive -Command \"Add-Type -AssemblyName Microsoft.VisualBasic; " +
                    $"[Microsoft.VisualBasic.FileIO.FileSystem]::{method}($env:ABPLAYER_GENERATED_ITEM," +
                    "'OnlyErrorDialogs','SendToRecycleBin','ThrowException')\"") { UseShellExecute = false, CreateNoWindow = true };
                start.EnvironmentVariables["ABPLAYER_GENERATED_ITEM"] = full;
                using var process = System.Diagnostics.Process.Start(start);
                process.WaitForExit();
                if (process.ExitCode != 0 || Directory.Exists(full) || File.Exists(full)) throw new BuildFailedException("Could not recycle " + full);
            }
        }

        static void StripGradleApplyLine(string buildGradlePath)
        {
            if (!File.Exists(buildGradlePath)) return;
            string text = File.ReadAllText(buildGradlePath);
            if (!text.Contains(GradleApplyLine)) return;
            var lines = text.Split(new[] { "\r\n", "\n" }, StringSplitOptions.None)
                .Where(l => !l.Trim().Equals(GradleApplyLine, StringComparison.Ordinal));
            File.WriteAllText(buildGradlePath, string.Join("\n", lines) + "\n");
        }

        static void StripManifestBlock(string manifestPath)
        {
            if (!File.Exists(manifestPath)) return;
            string text = File.ReadAllText(manifestPath);
            while (true)
            {
                int start = text.IndexOf(ManifestBegin, StringComparison.Ordinal);
                if (start < 0) break;
                int end = text.IndexOf(ManifestEnd, start, StringComparison.Ordinal);
                if (end < 0) break;
                text = text.Remove(start, (end + ManifestEnd.Length) - start);
            }
            File.WriteAllText(manifestPath, text);
        }

        static void InjectManifestBlock(string manifestPath)
        {
            if (!File.Exists(manifestPath)) return;
            string text = File.ReadAllText(manifestPath);

            string permsBlock =
                $"\n  {ManifestBegin}\n" +
                "  <uses-permission android:name=\"android.permission.FOREGROUND_SERVICE\" />\n" +
                "  <uses-permission android:name=\"android.permission.FOREGROUND_SERVICE_MEDIA_PROJECTION\" />\n" +
                $"  {ManifestEnd}\n";

            string componentsBlock =
                $"\n    {ManifestBegin}\n" +
                "    <activity android:name=\"com.abplayer.xr.debugrec.ScreenRecordActivity\"\n" +
                "              android:exported=\"false\"\n" +
                "              android:theme=\"@android:style/Theme.Translucent.NoTitleBar\" />\n" +
                "    <service android:name=\"com.abplayer.xr.debugrec.ScreenRecordService\"\n" +
                "             android:exported=\"false\"\n" +
                "             android:foregroundServiceType=\"mediaProjection\" />\n" +
                $"    {ManifestEnd}\n";

            int appOpen = text.IndexOf("<application", StringComparison.Ordinal);
            if (appOpen >= 0) text = text.Insert(appOpen, permsBlock);

            int appClose = text.LastIndexOf("</application>", StringComparison.Ordinal);
            if (appClose >= 0) text = text.Insert(appClose, componentsBlock);

            File.WriteAllText(manifestPath, text);
        }
    }
}
