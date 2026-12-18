using System.Collections;
using ABPlayer.Interaction;
using Oculus.Interaction;
using UnityEngine;
using UnityEngine.XR;

namespace ABPlayer
{
    /// <summary>
    /// Controller haptic feedback helper.
    /// Prefers Unity OpenXR InputDevice.SendHapticImpulse (works natively with Meta XR OpenXR)
    /// and falls back to OVRInput.SetControllerVibration if no XR InputDevice is valid.
    /// Automatically listens to left/right RayInteractor Hover -> Select transitions so every
    /// UI press triggers a crisp tactile pulse on the exact hand interacting with the control.
    /// </summary>
    public sealed class Haptics : MonoBehaviour
    {
        static Haptics instance;
        static float lastLeftAt = -1f, lastRightAt = -1f;
        static bool lastActiveControllerLeft;
        const float MinIntervalSeconds = 0.028f;

        RayInteractor leftRay, rightRay;
        Coroutine stopLeft, stopRight;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        static void Bootstrap()
        {
            EnsureInstance();
        }

        public static void EnsureInstance()
        {
            if (instance) return;
            var host = new GameObject("Haptics") { hideFlags = HideFlags.HideAndDontSave };
            DontDestroyOnLoad(host);
            instance = host.AddComponent<Haptics>();
        }

        void Update()
        {
            if (leftRay && rightRay) return;
            var common = CommonData.Instance;
            if (!common) return;
            if (!leftRay && common.leftControllerRayInteractor)
            {
                leftRay = common.leftControllerRayInteractor;
                leftRay.WhenStateChanged += OnLeftRayStateChanged;
            }
            if (!rightRay && common.rightControllerRayInteractor)
            {
                rightRay = common.rightControllerRayInteractor;
                rightRay.WhenStateChanged += OnRightRayStateChanged;
            }
        }

        void OnDestroy()
        {
            if (leftRay) leftRay.WhenStateChanged -= OnLeftRayStateChanged;
            if (rightRay) rightRay.WhenStateChanged -= OnRightRayStateChanged;
            if (instance == this) instance = null;
        }

        static void OnLeftRayStateChanged(InteractorStateChangeArgs args)
        {
            if (args.NewState == InteractorState.Hover || args.NewState == InteractorState.Select)
                lastActiveControllerLeft = true;
            if (args.NewState == InteractorState.Select && args.PreviousState != InteractorState.Select)
                Pulse(left: true, amplitude: 0.34f, duration: 0.022f, frequency: 0.55f);
        }

        static void OnRightRayStateChanged(InteractorStateChangeArgs args)
        {
            if (args.NewState == InteractorState.Hover || args.NewState == InteractorState.Select)
                lastActiveControllerLeft = false;
            if (args.NewState == InteractorState.Select && args.PreviousState != InteractorState.Select)
                Pulse(left: false, amplitude: 0.34f, duration: 0.022f, frequency: 0.55f);
        }

        public static void Hover() => TriggerActive(amplitude: 0.16f, duration: 0.014f, frequency: 0.35f);
        public static void Click() => TriggerActive(amplitude: 0.36f, duration: 0.022f, frequency: 0.55f);
        public static void Confirm() => TriggerActive(amplitude: 0.52f, duration: 0.032f, frequency: 0.72f);
        public static void Tick() => TriggerActive(amplitude: 0.22f, duration: 0.016f, frequency: 0.45f);

        public static void TriggerActive(float amplitude, float duration, float frequency = 0.5f)
        {
            if (Application.platform != RuntimePlatform.Android) return;
            if (IsHandTrackingOnly()) return;
            bool left = ResolveIsLeftController();
            Pulse(left, amplitude, duration, frequency);
        }

        static bool IsHandTrackingOnly()
        {
            var common = CommonData.Instance;
            if (common)
            {
#if ABPLAYER_PICO
                var rig = CommonData.GetOVRCameraRig();
                if ((rig && ((rig.leftPinch && rig.leftPinch.Pressed) || (rig.rightPinch && rig.rightPinch.Pressed))) ||
                    (common.leftHandRayInteractor && common.leftHandRayInteractor.State == InteractorState.Select) ||
                    (common.rightHandRayInteractor && common.rightHandRayInteractor.State == InteractorState.Select))
                    return true;
#else
                bool controllerInteracting =
                    (common.rightControllerRayInteractor && common.rightControllerRayInteractor.State != InteractorState.Disabled && common.rightControllerRayInteractor.HasCandidate) ||
                    (common.leftControllerRayInteractor && common.leftControllerRayInteractor.State != InteractorState.Disabled && common.leftControllerRayInteractor.HasCandidate);
                if (!controllerInteracting)
                {
                    bool handsActive =
                        (common.rightHandActiveState && common.rightHandActiveState.Active) ||
                        (common.leftHandActiveState && common.leftHandActiveState.Active);
                    if (handsActive) return true;
                }
#endif
            }
            try
            {
                var active = OVRInput.GetActiveController();
                if (active == OVRInput.Controller.Hands || active == OVRInput.Controller.LHand || active == OVRInput.Controller.RHand)
                    return true;
            }
            catch { }
            return false;
        }

        public static void Pulse(bool left, float amplitude, float duration, float frequency = 0.5f)
        {
            if (Application.platform != RuntimePlatform.Android) return;
#if ABPLAYER_PICO
            if (!OVRManager.hasInputFocus ||
                !OVRInput.GetControllerPositionTracked(left ? OVRInput.Controller.LTouch : OVRInput.Controller.RTouch)) return;
#endif
            float now = Time.unscaledTime;
            ref float last = ref (left ? ref lastLeftAt : ref lastRightAt);
            if (now - last < MinIntervalSeconds) return;
            last = now;

            amplitude = Mathf.Clamp01(amplitude);
            duration = Mathf.Clamp(duration, 0.008f, 0.12f);

            var node = left ? XRNode.LeftHand : XRNode.RightHand;
            var device = InputDevices.GetDeviceAtXRNode(node);
            if (device.isValid && device.TryGetHapticCapabilities(out var caps) && caps.supportsImpulse)
            {
                if (device.SendHapticImpulse(0, amplitude, duration)) return;
            }

            try
            {
                var mask = left ? OVRInput.Controller.LTouch : OVRInput.Controller.RTouch;
                OVRInput.SetControllerVibration(Mathf.Clamp01(frequency), amplitude, mask);
                EnsureInstance();
                if (instance) instance.ScheduleOvrStop(left, duration);
            }
            catch
            {
                // Safe no-op when OVRInput is unavailable.
            }
        }

        void ScheduleOvrStop(bool left, float duration)
        {
            ref Coroutine slot = ref (left ? ref stopLeft : ref stopRight);
            if (slot != null) StopCoroutine(slot);
            slot = StartCoroutine(StopOvrAfter(left, duration));
        }

        IEnumerator StopOvrAfter(bool left, float duration)
        {
            yield return new WaitForSecondsRealtime(duration);
            try
            {
                OVRInput.SetControllerVibration(0f, 0f, left ? OVRInput.Controller.LTouch : OVRInput.Controller.RTouch);
            }
            catch { }
            if (left) stopLeft = null;
            else stopRight = null;
        }

        static bool ResolveIsLeftController()
        {
            var common = CommonData.Instance;
            if (common)
            {
                var r = common.rightControllerRayInteractor;
                var l = common.leftControllerRayInteractor;
                bool rSel = r && r.State == InteractorState.Select;
                bool lSel = l && l.State == InteractorState.Select;
                if (lSel && !rSel) return true;
                if (rSel && !lSel) return false;
                if (lSel && rSel) return lastActiveControllerLeft;
                bool rHov = r && r.State == InteractorState.Hover;
                bool lHov = l && l.State == InteractorState.Hover;
                if (lHov && !rHov) return true;
                if (rHov && !lHov) return false;
                if (lHov && rHov) return lastActiveControllerLeft;
            }
            try
            {
                var active = OVRInput.GetActiveController();
                if (active == OVRInput.Controller.LTouch) return true;
                if (active == OVRInput.Controller.RTouch) return false;
            }
            catch { }
            return lastActiveControllerLeft;
        }
    }
}
