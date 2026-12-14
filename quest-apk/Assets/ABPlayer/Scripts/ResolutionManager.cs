using System;
using System.Collections;
using UnityEngine;
using UnityEngine.XR;

namespace ABPlayer
{
    public class ResolutionManager : UnityEngine.MonoBehaviour
    {
        private const float TargetRefreshHz = 90f;
        private const float VenueMaxScale = 1.12f;
        private IDisposable _viewSub;
        private Coroutine displaySetup;
        private Camera eye;
        private float playbackNearClip;
        private bool panelMode;
        private OVRManager venueResolution;
        private float priorMin, priorMax;
        private OVRManager.FoveatedRenderingLevel priorFoveation;
        private bool hasPriorFoveation;
        private bool started;

        private void OnEnable()
        {
            VirtualEnvironmentManager.EnvironmentChanged += OnEnvironmentChanged;
            FixedVenueAdapter.SeatChanged += ApplyResolution;
            OVRManager.VrFocusAcquired += ScheduleDisplayTiming;
            OVRManager.HMDMounted += ScheduleDisplayTiming;
            OVRManager.DisplayRefreshRateChanged += OnDisplayRateChanged;
            if (started) SubscribeView();
            ScheduleDisplayTiming();
        }

        private void OnDisable()
        {
            VirtualEnvironmentManager.EnvironmentChanged -= OnEnvironmentChanged;
            FixedVenueAdapter.SeatChanged -= ApplyResolution;
            _viewSub?.Dispose();
            _viewSub = null;
            RestoreResolution();
            if (eye && playbackNearClip > 0f) eye.nearClipPlane = playbackNearClip;
            if (hasPriorFoveation && Application.platform == RuntimePlatform.Android && OVRManager.display != null)
            {
                OVRManager.foveatedRenderingLevel = priorFoveation;
                hasPriorFoveation = false;
            }
            OVRManager.VrFocusAcquired -= ScheduleDisplayTiming;
            OVRManager.HMDMounted -= ScheduleDisplayTiming;
            OVRManager.DisplayRefreshRateChanged -= OnDisplayRateChanged;
            if (displaySetup != null) StopCoroutine(displaySetup);
            displaySetup = null;
        }

        private void Start()
        {
            started = true;
            eye = Camera.main;
            if (eye) playbackNearClip = eye.nearClipPlane;
            ApplyFeedMode();
            SubscribeView();
        }

        private void SubscribeView()
        {
            if (_viewSub != null) return;
            var vm = ABPlayer.PlayerApp.GetViewModel();
            if (vm != null)
            {
                _viewSub = vm.CurrentView.ObserveOnCurrentSynchronizationContext().Subscribe(OnViewChanged);
            }
        }

        private void OnDestroy()
        {
            _viewSub?.Dispose();
            _viewSub = null;
        }

        public void OnViewChanged(ABPlayer.ViewModel.PlayerView view)
        {
            if (view == null || !isActiveAndEnabled) return;
            if (view.IsPanelView)
            {
                ApplyPanelMode();
            }
            else
            {
                ApplyFeedMode();
            }
        }

        public void ApplyFeedMode()
        {
            SetViewQuality(false);
        }

        public void ApplyPanelMode()
        {
            SetViewQuality(true);
        }

        private void SetViewQuality(bool panel)
        {
            panelMode = panel;
            if (eye) eye.nearClipPlane = panel ? Mathf.Min(.025f, playbackNearClip) : playbackNearClip;
            ApplyResolution();
            if (Application.platform == RuntimePlatform.Android && OVRManager.display != null) ApplyFoveation();
        }

        // Only the Unity eye buffers change. The video surface and its stereo rects
        // belong to the player. Keep one allocation through fixed-to-fixed switches.
        private void ApplyResolution()
        {
            if (Application.platform != RuntimePlatform.Android || !isActiveAndEnabled) return;
            var manager = OVRManager.instance;
            bool seated = !panelMode && FixedVenueAdapter.IsSeated && manager &&
                OVRManager.systemHeadsetType == OVRManager.SystemHeadsetType.Meta_Quest_3;
            if (!seated)
            {
                if (venueResolution) RestoreResolution();
                else if (!manager || !manager.enableDynamicResolution) ApplyGraphicsSettings(1f);
                return;
            }
            if (venueResolution || manager.enableDynamicResolution) return;
            venueResolution = manager;
            priorMin = manager.minDynamicResolutionScale;
            priorMax = manager.maxDynamicResolutionScale;
            manager.minDynamicResolutionScale = 1f;
            manager.maxDynamicResolutionScale = VenueMaxScale;
            manager.EnableDynamicResolution(reallocateToMaxRes: true);
            // Start at the previous pixel budget. The runtime grows the viewport
            // as it finds GPU headroom, without reallocating on each frame.
            SetViewport(1f / VenueMaxScale);
            StartCoroutine(LogVenueResolution(manager));
        }

        private static void SetViewport(float scale)
        {
            XRSettings.renderViewportScale = scale;
            ScalableBufferManager.ResizeBuffers(scale, scale);
        }

        private void RestoreResolution()
        {
            if (!venueResolution) return;
            venueResolution.enableDynamicResolution = false;
            venueResolution.minDynamicResolutionScale = priorMin;
            venueResolution.maxDynamicResolutionScale = priorMax;
            venueResolution = null;
            SetViewport(1f);
            ApplyGraphicsSettings(1f);
        }

        private IEnumerator LogVenueResolution(OVRManager manager)
        {
            yield return new WaitForSecondsRealtime(2f);
            if (!manager || venueResolution != manager) yield break;
            float viewport = XRSettings.renderViewportScale;
            Debug.Log($"[ABPlayerDisplay] Fixed venue eye={XRSettings.eyeTextureWidth}x{XRSettings.eyeTextureHeight} " +
                $"scale={XRSettings.eyeTextureResolutionScale * viewport:F3} viewport={viewport:F3} dynamic={manager.enableDynamicResolution}");
        }

        private void OnEnvironmentChanged(VirtualEnvironmentDescriptor _) => ApplyFoveation();

        // Keep Low FFR on the stereo eye buffers whenever a 3D virtual environment is active or entering;
        // primary UI panels render on independent OVROverlay compositor quads unaffected by FFR.
        private void ApplyFoveation()
        {
            if (Application.platform != RuntimePlatform.Android || OVRManager.display == null || !isActiveAndEnabled) return;
            if (!hasPriorFoveation)
            {
                priorFoveation = OVRManager.foveatedRenderingLevel;
                hasPriorFoveation = true;
            }
            var envMgr = VirtualEnvironmentManager.Instance;
            bool envActiveOrEntering = VirtualEnvironmentManager.IsVirtualEnvironmentSelected ||
                (envMgr && envMgr.TargetDescriptor && !envMgr.TargetDescriptor.isPassthrough);
            bool useFoveation = !panelMode || envActiveOrEntering;
            OVRManager.foveatedRenderingLevel = useFoveation
                ? OVRManager.FoveatedRenderingLevel.Low
                : OVRManager.FoveatedRenderingLevel.Off;
        }

        public void ApplyGraphicsSettings(float eyeTextureScale)
        {
            if (Application.platform != RuntimePlatform.Android) return;
            if (!Mathf.Approximately(XRSettings.eyeTextureResolutionScale, eyeTextureScale))
                XRSettings.eyeTextureResolutionScale = eyeTextureScale;
        }

        private void OnDisplayRateChanged(float previous, float current)
        {
            if (Mathf.Abs(current - TargetRefreshHz) > .1f) ScheduleDisplayTiming();
        }

        private void ScheduleDisplayTiming()
        {
            if (Application.platform != RuntimePlatform.Android || displaySetup != null) return;
            displaySetup = StartCoroutine(ApplyDisplayTiming());
        }

        private IEnumerator ApplyDisplayTiming()
        {
            var interval = new WaitForSecondsRealtime(.5f);
            int requests = 0;
            // XR focus can arrive before the OpenXR session exposes its refresh rates.
            while (true)
            {
                yield return interval;
                var display = OVRManager.display;
                if (!OVRManager.hasVrFocus || display == null) continue;
                var available = display.displayFrequenciesAvailable;
                float current = display.displayFrequency;
                if (available.Length == 0 || current <= 0f) continue;
                if (requests == 0)
                {
                    ApplyResolution();
                    ApplyFoveation();
                    var player = MyVulkanSurfacePlugin.Instance;
                    bool boostCpu = player != null &&
                        (player.IsOnDevice3DRequested || player.OnDevice3DOverlayActive || player.OnDevice3DActive);
                    OVRManager.suggestedCpuPerfLevel = boostCpu ? OVRManager.ProcessorPerformanceLevel.Boost :
                        OVRManager.ProcessorPerformanceLevel.SustainedHigh;
                    OVRManager.suggestedGpuPerfLevel = OVRManager.ProcessorPerformanceLevel.SustainedHigh;
                }
                // A new session can briefly report the previous application's refresh rate.
                if (Array.IndexOf(available, TargetRefreshHz) < 0 || requests >= 3 ||
                    (requests > 0 && Mathf.Abs(current - TargetRefreshHz) < .1f))
                {
                    Debug.Log($"[ABPlayerDisplay] OpenXR display {current:F0} Hz after {requests} requests.");
                    break;
                }
                display.displayFrequency = TargetRefreshHz;
                requests++;
            }
            displaySetup = null;
        }
    }
}
