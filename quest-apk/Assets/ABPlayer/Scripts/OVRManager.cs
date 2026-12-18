#if ABPLAYER_PICO
using System;
using System.Collections.Generic;
using ByteDance.PICO.OpenXR;
using UnityEngine;
using UnityEngine.XR;
using UnityEngine.XR.OpenXR;

// Compatibility surface for the player lifecycle. The OpenXR session owns tracking,
// user presence and the system boundary. Never request boundary suppression here.
[DefaultExecutionOrder(-350)]
public sealed class OVRManager : MonoBehaviour
{
    public static OVRManager instance { get; private set; }
    public static OVRDisplay display { get; } = new OVRDisplay();
    public static event Action InputFocusLost, InputFocusAcquired, VrFocusLost, VrFocusAcquired;
    public static event Action HMDUnmounted, HMDMounted;
    public static bool hasInputFocus { get; private set; }
    public static bool hasVrFocus { get; private set; }
    // PXR expands a quad into one layer per eye, using the previous projection.
    // On session start that projection may not exist yet. Until a stereo pair
    // has rendered, keep the world canvases in Unity's eye pass.
    public static bool CanSubmitLayers { get; private set; }
    public static bool CanSubmitVideo { get; private set; }
    internal static bool RetainVideo(bool active, bool focused, int state, bool primed)
        => active && primed && (focused || state == 4);
    public static bool isHmdPresent => XRSettings.isDeviceActive;
    public bool isUserPresent { get; private set; }
    public bool shouldBoundaryVisibilityBeSuppressed { get; set; }
    public static Camera FindMainCamera() => Camera.main;
    public static bool IsInsightPassthroughInitialized() => PassthroughFeature.EnableVideoSeeThrough;
    public TrackingOriginModeFlags trackingOriginType => input?.GetTrackingOriginMode() ?? TrackingOriginModeFlags.Unknown;
    private readonly List<XRInputSubsystem> inputs = new List<XRInputSubsystem>();
    private XRInputSubsystem input;
    private bool paused, unfocused;
    private int firstStereoFrame = -1;

    private void OnEnable()
    {
        instance = this;
        unfocused = !Application.isFocused;
        Update();
    }

    private void OnDisable()
    {
        if (input != null) input.trackingOriginUpdated -= OnOriginUpdated;
        input = null;
        if (instance != this) return;
        instance = null;
        CanSubmitVideo = CanSubmitLayers = hasInputFocus = hasVrFocus = isUserPresent = false;
        firstStereoFrame = -1;
    }

    private static void OnOriginUpdated(XRInputSubsystem _) => display.RecenterPose();

    private void OnApplicationPause(bool value)
    {
        paused = value;
        if (isActiveAndEnabled) Update();
    }

    private void OnApplicationFocus(bool value)
    {
        unfocused = !value;
        if (isActiveAndEnabled) Update();
    }

    private void Update()
    {
        if (input == null || !input.running)
        {
            if (input != null) input.trackingOriginUpdated -= OnOriginUpdated;
            SubsystemManager.GetSubsystems(inputs);
            input = inputs.Find(s => s.running);
            if (input != null) input.trackingOriginUpdated += OnOriginUpdated;
        }
        bool active = !paused && isHmdPresent;
#if UNITY_ANDROID && !UNITY_EDITOR
        bool focused = active && OpenXRUtility.IsSessionFocused;
        bool present = active && OpenXRUtility.IsUserPresent;
#else
        bool focused = Application.isFocused && !paused;
        bool present = active;
#endif
        // Only an already primed video layer may keep drawing underneath
        // the system UI. Never grant focus, initialise a new surface or
        // resume cameras just because the session is still visible.
        CanSubmitVideo = RetainVideo(active,focused,ABPlayer.PicoRoomFeature.SessionState,CanSubmitVideo);
        if (!focused && !CanSubmitVideo)
        {
            firstStereoFrame = -1;
        }
        else if (focused && !CanSubmitVideo)
        {
            var eye = Camera.main;
            if (eye && eye.isActiveAndEnabled && eye.stereoEnabled && eye.stereoTargetEye == StereoTargetEyeMask.Both)
            {
                var l = eye.GetStereoViewMatrix(Camera.StereoscopicEye.Left).inverse;
                var r = eye.GetStereoViewMatrix(Camera.StereoscopicEye.Right).inverse;
                float separation = Vector3.Distance(l.GetColumn(3), r.GetColumn(3));
                if (separation > .02f && separation < .12f)
                {
                    if (firstStereoFrame < 0) firstStereoFrame = Time.frameCount;
                    CanSubmitVideo = Time.frameCount > firstStereoFrame;
                }
                else firstStereoFrame = -1;
            }
            else firstStereoFrame = -1;
        }
        CanSubmitLayers = focused && CanSubmitVideo;
        if (hasVrFocus != focused)
        {
            hasVrFocus = focused;
            (focused ? VrFocusAcquired : VrFocusLost)?.Invoke();
        }
        bool interactive = focused && !unfocused;
        if (hasInputFocus != interactive)
        {
            hasInputFocus = interactive;
            (interactive ? InputFocusAcquired : InputFocusLost)?.Invoke();
        }
        // Session suspension is already reported through focus. Do not synthesize an unmount.
        if (focused && isUserPresent != present)
        {
            isUserPresent = present;
            (present ? HMDMounted : HMDUnmounted)?.Invoke();
        }
    }
}

public sealed class OVRDisplay
{
    public event Action RecenteredPose;
    public void RecenterPose() => RecenteredPose?.Invoke();
    public float[] displayFrequenciesAvailable => DisplayRefreshRateFeature.isExtensionEnable
        ? DisplayRefreshRateFeature.GetDisplayFrequenciesAvailable() ?? Array.Empty<float>() : Array.Empty<float>();
    public float displayFrequency
    {
        get
        {
            float rate = 0f;
            if (DisplayRefreshRateFeature.isExtensionEnable) DisplayRefreshRateFeature.GetDisplayRefreshRate(ref rate);
            return rate;
        }
        set
        {
            if (DisplayRefreshRateFeature.isExtensionEnable) DisplayRefreshRateFeature.SetDisplayRefreshRate(value);
        }
    }
}

public static class OVRPlugin
{
    public enum Node { Head }
    public static bool userPresent => OVRManager.instance && OVRManager.instance.isUserPresent;
    public static bool GetNodePositionTracked(Node _) => HeadTracked(InputTrackingState.Position);
    public static bool GetNodeOrientationValid(Node _) => HeadTracked(InputTrackingState.Rotation);
    private static bool HeadTracked(InputTrackingState flag)
    {
        var head = InputDevices.GetDeviceAtXRNode(XRNode.Head);
        if (!head.isValid) head = InputDevices.GetDeviceAtXRNode(XRNode.CenterEye);
        if (head.TryGetFeatureValue(CommonUsages.trackingState, out var state)) return (state & flag) == flag;
        if (head.TryGetFeatureValue(CommonUsages.isTracked, out var tracked) && tracked) return true;
        var hmd = UnityEngine.InputSystem.InputSystem.GetDevice<UnityEngine.InputSystem.XR.XRHMD>();
        return hmd != null && ((InputTrackingState)hmd.trackingState.ReadValue() & flag) == flag;
    }
}
#endif
