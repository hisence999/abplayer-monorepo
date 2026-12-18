#if ABPLAYER_PICO
using System;
using System.Runtime.InteropServices;
using UnityEngine.XR.OpenXR.Features;
#if UNITY_EDITOR
using UnityEditor;
using UnityEditor.XR.OpenXR.Features;
using UnityEngine.XR.OpenXR;
#endif

namespace ABPlayer
{
    // OpenXR serializes disabled features too. Keep the type in signed players
    // while compiling the native observer only into the replay build.
    // Unity chains lower priorities closest to the runtime, after PICO's
    // composition layer feature has assembled the final xrEndFrame arguments.
#if UNITY_EDITOR
    [OpenXRFeature(UiName = "ABPlayer replay frame observation", Company = "ABPlayer",
        BuildTargetGroups = new[] { BuildTargetGroup.Android }, Priority = -100000,
        FeatureId = "abplayer.replay.frame.trace", Version = "1.0.0", OpenxrExtensionStrings = "")]
#endif
    public sealed class PicoFrameTraceFeature : OpenXRFeature
    {
#if UNITY_EDITOR
        public static void Configure(bool replay)
        {
            var settings = OpenXRSettings.GetSettingsForBuildTargetGroup(BuildTargetGroup.Android);
            var feature = settings.GetFeature<PicoFrameTraceFeature>();
            if (!feature || System.IO.File.Exists("Assets/Plugins/Android/libabplayerframetrace.so") != replay)
                throw new UnityEditor.Build.BuildFailedException("Unexpected PICO replay frame trace configuration");
            feature.enabled = replay;
            EditorUtility.SetDirty(feature);
            AssetDatabase.SaveAssets();
        }
#elif UNITY_ANDROID && DEVELOPMENT_BUILD
        [DllImport("abplayerframetrace")]
        static extern IntPtr ObserveFrames(IntPtr next);

        protected override IntPtr HookGetInstanceProcAddr(IntPtr next) => ObserveFrames(next);
#endif
    }
}
#endif
