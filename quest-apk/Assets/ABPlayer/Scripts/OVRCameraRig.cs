#if ABPLAYER_PICO
using System;
using UnityEngine;
using UnityEngine.XR;

// Keep the serialized ABPlayer anchor hierarchy. Both camera and panel placement
// sample OpenXR tracking space, including the late update just before rendering.
[DefaultExecutionOrder(-310)]
public sealed class OVRCameraRig : MonoBehaviour
{
    public Transform trackingSpace, centerEyeAnchor, leftEyeAnchor, rightEyeAnchor;
    public Transform leftHandAnchor, rightHandAnchor;
    public PicoGazePinch leftPinch, rightPinch;
    public event Action<OVRCameraRig> UpdatedAnchors;
    internal bool TrackingPoseValid { get; private set; }
    internal bool HasEyeSample { get; private set; }

    // A tracking loss may produce default vectors and a zero quaternion even
    // when the device still exposes the controls. Keep the last valid components.
    internal static bool ValidPosition(Vector3 position) => position.sqrMagnitude < 1e8f;
    internal static bool ValidRotation(Quaternion rotation) =>
        Mathf.Abs(Quaternion.Dot(rotation, rotation) - 1f) < .01f;

    // World-locked layers share the same floor origin as OpenXR's stereo projection.
    // Do not bake a Unity head sample into the layer. The runtime locates both
    // eyes from this one static pose at the predicted display time.
    public static ByteDance.PICO.XR.PxrPosef LayerPose(Transform item, Camera eye)
    {
        var space = eye.transform.parent;
        var p = space ? space.InverseTransformPoint(item.position) : item.position;
        var q = space ? Quaternion.Inverse(space.rotation) * item.rotation : item.rotation;
        var pose = new ByteDance.PICO.XR.PxrPosef();
        pose.position.x = p.x; pose.position.y = p.y; pose.position.z = -p.z;
        pose.orientation.x = -q.x; pose.orientation.y = -q.y;
        pose.orientation.z = q.z; pose.orientation.w = q.w;
        return pose;
    }

    private void OnEnable() => Application.onBeforeRender += UpdateAnchors;
    private void OnDisable()
    {
        Application.onBeforeRender -= UpdateAnchors;
        TrackingPoseValid = HasEyeSample = false;
    }
    private void Update() => UpdateAnchors();

    [BeforeRenderOrder(100)]
    private void UpdateAnchors()
    {
        TrackingPoseValid = false;
        var head = InputDevices.GetDeviceAtXRNode(XRNode.Head);
        if (!centerEyeAnchor) return;
        if (!head.isValid) head = InputDevices.GetDeviceAtXRNode(XRNode.CenterEye);
        var hmd = UnityEngine.InputSystem.InputSystem.GetDevice<UnityEngine.InputSystem.XR.XRHMD>();
        if (!head.isValid && hmd == null) return;
        bool hasPosition = head.TryGetFeatureValue(CommonUsages.centerEyePosition, out var position) ||
            head.TryGetFeatureValue(CommonUsages.devicePosition, out position);
        bool hasRotation = head.TryGetFeatureValue(CommonUsages.centerEyeRotation, out var rotation) ||
            head.TryGetFeatureValue(CommonUsages.deviceRotation, out rotation);
        if (!hasPosition && hmd != null) { position = hmd.centerEyePosition.ReadValue(); hasPosition = true; }
        if (!hasRotation && hmd != null) { rotation = hmd.centerEyeRotation.ReadValue(); hasRotation = true; }
        hasPosition &= ValidPosition(position);
        hasRotation &= ValidRotation(rotation);
        bool trackedPosition = hasPosition && OVRPlugin.GetNodePositionTracked(OVRPlugin.Node.Head);
        bool trackedRotation = hasRotation && OVRPlugin.GetNodeOrientationValid(OVRPlugin.Node.Head);
        // On cold start allow a rendered-eye fallback until the first tracked pose.
        bool initial = !HasEyeSample && hasPosition && hasRotation && position.sqrMagnitude > 1e-4f;
        if (trackedPosition || initial) centerEyeAnchor.localPosition = position;
        if (trackedRotation || initial) centerEyeAnchor.localRotation = rotation.normalized;
        TrackingPoseValid = trackedPosition && trackedRotation;
        HasEyeSample |= initial || TrackingPoseValid;
        if (leftEyeAnchor)
        {
            leftEyeAnchor.localPosition = trackedPosition && head.TryGetFeatureValue(CommonUsages.leftEyePosition, out var p) && ValidPosition(p)
                ? p : centerEyeAnchor.localPosition;
            leftEyeAnchor.localRotation = trackedRotation && head.TryGetFeatureValue(CommonUsages.leftEyeRotation, out var r) && ValidRotation(r)
                ? r : centerEyeAnchor.localRotation;
        }
        if (rightEyeAnchor)
        {
            rightEyeAnchor.localPosition = trackedPosition && head.TryGetFeatureValue(CommonUsages.rightEyePosition, out var p) && ValidPosition(p)
                ? p : centerEyeAnchor.localPosition;
            rightEyeAnchor.localRotation = trackedRotation && head.TryGetFeatureValue(CommonUsages.rightEyeRotation, out var r) && ValidRotation(r)
                ? r : centerEyeAnchor.localRotation;
        }
        UpdateGrip(XRNode.LeftHand, leftHandAnchor);
        UpdateGrip(XRNode.RightHand, rightHandAnchor);
        UpdatedAnchors?.Invoke(this);
    }

    private static void UpdateGrip(XRNode node, Transform anchor)
    {
        if (!anchor) return;
        var device = InputDevices.GetDeviceAtXRNode(node);
        if (device.TryGetFeatureValue(CommonUsages.devicePosition, out var p) && ValidPosition(p)) anchor.localPosition = p;
        if (device.TryGetFeatureValue(CommonUsages.deviceRotation, out var r) && ValidRotation(r)) anchor.localRotation = r;
    }
}
#endif
