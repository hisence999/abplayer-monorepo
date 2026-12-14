#if UNITY_ANDROID && DEVELOPMENT_BUILD && !UNITY_EDITOR
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.XR;

namespace ABPlayer
{
    sealed class PanelTruthProbe : MonoBehaviour
    {
        const float Interval = 0.1f;
        static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

        StreamWriter writer;
        PlaceOnStart place;
        PositionController drag;
        OVRCameraRig rig;
        SharedOVROverlayCanvas shared;
        OVRDisplay display;
        int recenters;
        readonly List<XRInputSubsystem> inputs = new List<XRInputSubsystem>();
        readonly StringBuilder line = new StringBuilder(1024);

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Boot()
        {
            var go = new GameObject("PanelTruthProbe") { hideFlags = HideFlags.HideAndDontSave };
            DontDestroyOnLoad(go);
            go.AddComponent<PanelTruthProbe>();
        }

        IEnumerator Start()
        {
            var path = Path.Combine(Application.persistentDataPath, "panel-truth.csv");
            writer = new StreamWriter(path, false, new UTF8Encoding(false)) { AutoFlush = true };
            writer.WriteLine("time,frame,worn,focus,origin,xrOrigin,recenters,tracked,headPos,headYPR,eyePos,eyeYPR,trackingSpacePos,trackingSpaceYPR,panelPos,panelYPR,panelScale,overlayPos,overlayYPR,overlayOn,renderLPos,renderLYPR,renderRPos,panelYawFromRenderL,panelPitchFromRenderL,panelYawFromHead,vpLx,vpLy,dragging,eyeSideOfPanelMeters");
            Debug.Log("[PanelTruth] writing " + path);
            var wait = new WaitForSecondsRealtime(Interval);
            var end = new WaitForEndOfFrame();
            while (true)
            {
                yield return wait;
                yield return end;
                try { Sample(); }
                catch (Exception e) { Debug.LogWarning("[PanelTruth] " + e.Message); }
            }
        }

        void Sample()
        {
            if (!place) place = FindFirstObjectByType<PlaceOnStart>(FindObjectsInactive.Include);
            if (!drag) drag = FindFirstObjectByType<PositionController>(FindObjectsInactive.Include);
            if (!rig) rig = FindFirstObjectByType<OVRCameraRig>(FindObjectsInactive.Include);
            if (!shared && place && place.panel) shared = place.panel.GetComponent<SharedOVROverlayCanvas>();
            if (display == null && OVRManager.display != null)
            {
                display = OVRManager.display;
                display.RecenteredPose += () => recenters++;
            }
            var cam = OVRManager.FindMainCamera();
            if (!place || !place.panel || !cam) return;

            var head = InputDevices.GetDeviceAtXRNode(XRNode.Head);
            head.TryGetFeatureValue(CommonUsages.devicePosition, out Vector3 headPos);
            head.TryGetFeatureValue(CommonUsages.deviceRotation, out Quaternion headRot);
            head.TryGetFeatureValue(CommonUsages.isTracked, out bool tracked);

            SubsystemManager.GetSubsystems(inputs);
            string xrOrigin = inputs.Count > 0 ? inputs[0].GetTrackingOriginMode().ToString() : "none";

            var panel = place.panel;
            var eye = place.CenterEye ? place.CenterEye : cam.transform;
            var ts = rig ? rig.trackingSpace : null;
            var overlay = shared ? shared.Overlay : null;

            var left = cam.GetStereoViewMatrix(Camera.StereoscopicEye.Left).inverse;
            var right = cam.GetStereoViewMatrix(Camera.StereoscopicEye.Right).inverse;
            Vector3 lPos = left.GetColumn(3), rPos = right.GetColumn(3);
            Vector3 lFwd = -(Vector3)left.GetColumn(2), lUp = left.GetColumn(1);
            var lRot = Quaternion.LookRotation(lFwd, lUp);

            Vector3 toPanel = panel.position - lPos;
            float yawL = Vector3.SignedAngle(Vector3.ProjectOnPlane(lFwd, Vector3.up), Vector3.ProjectOnPlane(toPanel, Vector3.up), Vector3.up);
            float pitchL = Vector3.Angle(toPanel, Vector3.ProjectOnPlane(toPanel, Vector3.up)) * Mathf.Sign(Vector3.Dot(toPanel, Vector3.up))
                           - Vector3.Angle(lFwd, Vector3.ProjectOnPlane(lFwd, Vector3.up)) * Mathf.Sign(Vector3.Dot(lFwd, Vector3.up));
            Vector3 headFwd = eye.forward;
            float yawHead = Vector3.SignedAngle(Vector3.ProjectOnPlane(headFwd, Vector3.up), Vector3.ProjectOnPlane(panel.position - eye.position, Vector3.up), Vector3.up);
            Vector3 vp = cam.WorldToViewportPoint(panel.position, Camera.MonoOrStereoscopicEye.Left);

            line.Clear();
            line.Append(DateTime.Now.ToString("HH:mm:ss.fff", Inv)).Append(',')
                .Append(Time.frameCount).Append(',')
                .Append(OVRManager.instance && OVRManager.instance.isUserPresent).Append(',')
                .Append(OVRManager.hasVrFocus).Append(',')
                .Append(OVRManager.instance ? OVRManager.instance.trackingOriginType.ToString() : "none").Append(',')
                .Append(xrOrigin).Append(',')
                .Append(recenters).Append(',')
                .Append(tracked).Append(',');
            V(headPos); R(headRot);
            V(eye.position); R(eye.rotation);
            if (ts) { V(ts.position); R(ts.rotation); } else line.Append(",,");
            V(panel.position); R(panel.rotation); F(panel.lossyScale.x);
            if (overlay) { V(overlay.transform.position); R(overlay.transform.rotation); line.Append(overlay.enabled && !overlay.hidden).Append(','); }
            else line.Append(",,none,");
            V(lPos); R(lRot); V(rPos);
            F(yawL); F(pitchL); F(yawHead); F(vp.x); F(vp.y);
            line.Append(drag && drag.isAdjustingPosition).Append(',')
                .Append(Vector3.Dot(eye.position - panel.position, panel.forward).ToString("F3", Inv));
            writer.WriteLine(line.ToString());
        }

        void V(Vector3 v) => line.Append(v.x.ToString("F3", Inv)).Append(' ').Append(v.y.ToString("F3", Inv)).Append(' ').Append(v.z.ToString("F3", Inv)).Append(',');

        void R(Quaternion q)
        {
            var e = q.eulerAngles;
            line.Append(e.y.ToString("F1", Inv)).Append(' ').Append(e.x.ToString("F1", Inv)).Append(' ').Append(e.z.ToString("F1", Inv)).Append(',');
        }

        void F(float f) => line.Append(f.ToString("F3", Inv)).Append(',');

        void OnDestroy() => writer?.Dispose();
    }
}
#endif
