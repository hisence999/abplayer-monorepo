#if ABPLAYER_PICO
using System;
using ByteDance.PICO.CameraPack;
using UnityEngine;
using UnityEngine.XR.OpenXR;
using UnityEngine.XR.OpenXR.Features;
#if UNITY_EDITOR
using UnityEditor.XR.OpenXR.Features;
#endif

namespace ABPlayer
{
#if UNITY_EDITOR
    [OpenXRFeature(UiName = "AB Player passthrough glass", Company = "AB Player",
        BuildTargetGroups = new[] { UnityEditor.BuildTargetGroup.Android },
        OpenxrExtensionStrings = Extension,
        Version = "1.0.0", FeatureId = "com.abplayer.xr.glass")]
#endif
    public sealed class PicoCameraFeature : OpenXRFeature
    {
        internal const string Extension = "XR_PICO_camera_image";
        internal static bool Available { get; private set; }

        // Requesting the optional extension never creates a camera. Access is
        // gated again on the user's separate switch and runtime permission.
        protected override void OnSessionBegin(ulong session) =>
            Available = OpenXRRuntime.IsExtensionEnabled(Extension);
        protected override void OnSessionEnd(ulong session) => Available = false;
        protected override void OnSessionDestroy(ulong session) => Available = false;

        internal static bool Calibrate(Pose head, CameraExtrinsics ext, CameraIntrinsics intr,
            Transform space, out Pose pose, out Vector2 principal, out Vector2 focal)
        {
            pose = default;
            principal = focal = default;
            if (!OVRCameraRig.ValidPosition(head.position) || !OVRCameraRig.ValidRotation(head.rotation) ||
                !OVRCameraRig.ValidRotation(ext.CameraRot) || !(ext.CameraPos.sqrMagnitude < .25f) ||
                !(intr.Resolution.x > 0 && intr.Resolution.y > 0)) return false;
            principal = intr.CornerPoint / intr.Resolution;
            focal = intr.FocalLength / intr.Resolution;
            if (!(principal.x > 0 && principal.x < 1 && principal.y > 0 && principal.y < 1 &&
                focal.x > 0 && focal.y > 0 && focal.sqrMagnitude < 100)) return false;
            // Same camera basis as CameraPack.GetCameraPoseInWorld, but use
            // GetFramePose() at capture time, not the next display's prediction.
            var offset = ext.CameraRot.normalized * Quaternion.Euler(180, 0, 0);
            if ((offset * Vector3.forward).z < .5f) return false;
            var q = head.rotation.normalized;
            pose = new Pose(head.position + q * ext.CameraPos, q * offset);
            if (space)
                pose = new Pose(space.TransformPoint(pose.position), space.rotation * pose.rotation);
            return true;
        }

#if UNITY_EDITOR
        public static void CheckCalibration()
        {
            PassthroughCameraCaptureManager.CheckFocusRecovery();
            float since = -1f;
            bool Idle(float now, bool eligible) =>
                PassthroughCameraCaptureManager.CameraIdle(ref since, now, eligible);
            if (Idle(10f, true) || Idle(17.9f, true) || Idle(18f, false) ||
                Idle(50f, true) || Idle(57.9f, true) || !Idle(58f, true) || Idle(59f, false))
                throw new InvalidOperationException("PICO camera requires uninterrupted idle time");
            for (int mask = 0; mask < 8; mask++)
            {
                bool room = (mask & 1) != 0, passthrough = (mask & 2) != 0, catalog = (mask & 4) != 0;
                bool expected = mask == 1 || mask == 4 || mask == 5 || mask == 6;
                if (PassthroughCameraCaptureManager.CanRetireSessions(room, passthrough, catalog) != expected)
                    throw new InvalidOperationException("PICO camera idle eligibility failed " + mask);
            }
            var intr = new CameraIntrinsics { Resolution = new Vector2(1024, 768),
                CornerPoint = new Vector2(512, 384), FocalLength = new Vector2(500, 510) };
            var ext = new CameraExtrinsics { CameraRot = Quaternion.Euler(180, 0, 0) };
            var head = new Pose(new Vector3(.08f, 1.55f, .12f), Quaternion.Euler(-8, 12, 4));
            var point = head.position + head.rotation * new Vector3(0, 0, 2);
            for (int i = 0; i < 2; i++)
            {
                ext.CameraPos = Vector3.right * (i == 0 ? -.03f : .03f);
                if (!Calibrate(head, ext, intr, null, out var pose, out var principal, out var focal))
                    throw new InvalidOperationException("PICO glass rejected valid camera calibration");
                var local = Quaternion.Inverse(pose.rotation) * (point - pose.position);
                var uv = principal + Vector2.Scale(focal, new Vector2(local.x, local.y)) / local.z;
                if (Mathf.Abs(uv.x - (.5f - ext.CameraPos.x * 250f / 1024)) > .0001f ||
                    Mathf.Abs(uv.y - .5f) > .0001f)
                    throw new InvalidOperationException("PICO camera eye order or projection is invalid");
            }
            intr.Resolution = Vector2.zero;
            if (Calibrate(head, ext, intr, null, out _, out _, out _))
                throw new InvalidOperationException("PICO glass accepted missing calibration");
        }
#endif
    }
}
#endif
