#if ABPLAYER_PICO && UNITY_ANDROID && DEVELOPMENT_BUILD
using System.Collections;
using UnityEngine;
using UnityEngine.UI;

namespace ABPlayer
{
    public sealed partial class XrReplay
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void RegisterPicoSpace() =>
            RegisterExternalPreset("pico-space", (host, home, player) => host.PicoSpace());

        // Move the tracking origin relative to a detached panel. This is a synthetic
        // rig motion, never a substitute for physical tracking or headset timing.
        IEnumerator PicoSpace()
        {
            yield return Until("space-settled", () => placement.AcceptsRecenter);
            Require(rig.TrackingPoseValid && rig.HasEyeSample &&
                !OVRCameraRig.ValidRotation(default) && !OVRCameraRig.ValidRotation(new Quaternion(1,1,1,1)) &&
                !OVRCameraRig.ValidPosition(new Vector3(float.NaN, 0f, 0f)) &&
                !OVRCameraRig.ValidPosition(new Vector3(0f, float.PositiveInfinity, 0f)),
                "invalid tracking pose accepted");
            var panel = placement.panel;
            var shared = panel.GetComponent<SharedOVROverlayCanvas>();
            var camera = eye.GetComponent<Camera>();
            var panelPose = new Pose(panel.position, panel.rotation);
            var home = new Pose(rig.transform.position, rig.transform.rotation);
            var marker = new GameObject("PICO registration mark", typeof(RectTransform), typeof(Canvas), typeof(Image));
            var canvas = marker.GetComponent<Canvas>();
            try
            {
                canvas.renderMode = RenderMode.WorldSpace;
                canvas.worldCamera = camera;
                canvas.sortingOrder = 32000;
                var rect = (RectTransform)marker.transform;
                rect.SetParent(panel, false);
                rect.sizeDelta = new Vector2(100, 100);
                rect.localPosition = new Vector3(0, 0, -.006f);
                rect.localScale = Vector3.one * .001f;
                var image = marker.GetComponent<Image>();
                image.color = Color.magenta;
                image.raycastTarget = false;
                shared.RegisterRuntimeCanvas(canvas);
                yield return Frames(30);
                var origin = eye.position;
                var moves = new[] {
                    new Pose(Vector3.zero, Quaternion.identity),
                    new Pose(new Vector3(.18f, 0, 0), Quaternion.identity),
                    new Pose(new Vector3(-.18f, .12f, 0), Quaternion.identity),
                    new Pose(Vector3.zero, Quaternion.Euler(6f, -13f, 8f)),
                    new Pose(new Vector3(.09f, -.06f, .35f), Quaternion.Euler(-4f, 10f, -6f)),
                    new Pose(Vector3.zero, Quaternion.identity)
                };
                for (int pass = 0; pass < 2; pass++)
                {
                    bool world = pass == 1;
                    SharedOVROverlayCanvas.PicoWorldReplay = world;
                    for (int i = 0; i < moves.Length; i++)
                    {
                        var move = moves[i];
                        rig.transform.SetPositionAndRotation(origin + move.position + move.rotation * (home.position - origin),
                            move.rotation * home.rotation);
                        yield return Frames(10);
                        string name = $"space-{(world ? "world" : "quad")}-{i}";
                        Require(!panel.parent && Vector3.Distance(panel.position, panelPose.position) < .001f &&
                            Quaternion.Angle(panel.rotation, panelPose.rotation) < .1f, "panel moved " + name);
                        Require(Vector3.Distance(eye.position, origin + move.position) < .003f, "rig did not move " + name);
                        var overlay = shared.Overlay;
                        Require(shared.DrawsInWorld == world && overlay && overlay.isOverlayVisible != world,
                            "incorrect drawing path " + name + " " + shared.LastEyePath);
                        if (!world)
                        {
                            var q = overlay.ReplaySubmission;
                            Require(overlay.ReplayFrame >= Time.frameCount - 1 && PicoXrProbe.ValidQuad(in q, 1, 0, 0),
                                "stale/invalid quad " + name);
                            var p = q.poseLeft.position;
                            var resolved = rig.trackingSpace.TransformPoint(new Vector3(p.x, p.y, -p.z));
                            Require(Vector3.Distance(resolved, overlay.transform.position) < .0005f,
                                "tracked quad disagrees with panel " + name);
                        }
                        var l = camera.GetStereoViewMatrix(Camera.StereoscopicEye.Left).inverse;
                        var r = camera.GetStereoViewMatrix(Camera.StereoscopicEye.Right).inverse;
                        Vector3 baseline = (Vector3)(r.GetColumn(3) - l.GetColumn(3));
                        float separation = Vector3.Dot(baseline, camera.transform.right);
                        Record(name, new { separation, route = shared.LastEyePath,
                            anchor = camera.WorldToViewportPoint(rect.position).ToString("F4") });
                        Require(camera.stereoEnabled && separation > .02f && separation < .12f,
                            "missing, reversed or collapsed stereo eyes " + name + " separation=" + separation);
                        yield return SweepCheckpoint(name);
                    }
                }
            }
            finally
            {
                SharedOVROverlayCanvas.PicoWorldReplay = false;
                rig.transform.SetPositionAndRotation(home.position, home.rotation);
                shared.UnregisterRuntimeCanvas(canvas);
                Destroy(marker);
            }
        }
    }
}
#endif
