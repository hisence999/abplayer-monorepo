using System;
using System.Collections;
using UnityEngine;
using UnityEngine.XR;
#if ABPLAYER_PICO
using UnityEngine.XR.OpenXR.Features.Extensions.PerformanceSettings;
using Foveation = ByteDance.PICO.OpenXR.FoveationFeature;
#endif

namespace ABPlayer
{
    public class ResolutionManager : UnityEngine.MonoBehaviour
    {
#if !ABPLAYER_PICO
        private const float TargetRefreshHz = 90f;
#endif
        private IDisposable _viewSub;
        private Coroutine displaySetup;
        private Camera eye;
        private float playbackNearClip;
        private bool panelMode;
#if !ABPLAYER_PICO
        private OVRManager.FoveatedRenderingLevel priorFoveation;
        private bool priorDynamicFoveation;
        private bool hasPriorFoveation;
#endif
        private bool started;

        private void OnEnable()
        {
            VirtualEnvironmentManager.EnvironmentChanged += OnEnvironmentChanged;
            FixedVenueAdapter.SeatChanged += ApplyResolution;
            OVRManager.VrFocusAcquired += ScheduleDisplayTiming;
            OVRManager.HMDMounted += ScheduleDisplayTiming;
#if !ABPLAYER_PICO
            OVRManager.DisplayRefreshRateChanged += OnDisplayRateChanged;
#endif
            if (started) SubscribeView();
            ScheduleDisplayTiming();
        }

        private void OnDisable()
        {
            VirtualEnvironmentManager.EnvironmentChanged -= OnEnvironmentChanged;
            FixedVenueAdapter.SeatChanged -= ApplyResolution;
            _viewSub?.Dispose();
            _viewSub = null;
#if ABPLAYER_PICO
            RestoreResolution();
#endif
            if (eye && playbackNearClip > 0f) eye.nearClipPlane = playbackNearClip;
#if !ABPLAYER_PICO
            if (hasPriorFoveation && Application.platform == RuntimePlatform.Android && OVRManager.display != null)
            {
                OVRManager.foveatedRenderingLevel = priorFoveation;
                OVRManager.useDynamicFoveatedRendering = priorDynamicFoveation;
                hasPriorFoveation = false;
            }
#endif
            OVRManager.VrFocusAcquired -= ScheduleDisplayTiming;
            OVRManager.HMDMounted -= ScheduleDisplayTiming;
#if !ABPLAYER_PICO
            OVRManager.DisplayRefreshRateChanged -= OnDisplayRateChanged;
#endif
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
#if !ABPLAYER_PICO
            if (Application.platform == RuntimePlatform.Android && OVRManager.display != null) ApplyFoveation();
#endif
        }

#if ABPLAYER_PICO
        private readonly FrameTiming[] timings = new FrameTiming[1];
        private float refreshRate, nextSample, allocatedScale = 1f;
        private int fastFrames, slowFrames;
        private float scaleLimit;
        private XRDisplaySubsystem xrDisplay;
        private Foveation.FoveatedRenderingLevel? priorSceneFoveation;
        private float missedPanelTime;
        private bool sceneFoveationUnavailable;
#if ABPLAYER_FIELD_DEBUG
        internal static int GlassFaces, FilmCopies, FilmGrids, FilmFilters;
        float renderTraceStart;
        int renderSamples, gpuSamples, compositorSamples;
        double appGpuSum, compositorSum;
        string traceRoom;

        void TraceRoomRendering()
        {
            var env = VirtualEnvironmentManager.Instance;
            string id = env && env.ActiveDescriptor && !env.IsHiddenForPano ? env.ActiveDescriptor.id : null;
            float now = Time.realtimeSinceStartup;
            if (id != traceRoom || now - renderTraceStart > 4f)
            {
                traceRoom = id;
                ResetRoomTrace(now);
            }
            if (id == null || !VirtualEnvironmentManager.IsVirtualEnvironmentEffectivelyVisible) return;
            ++renderSamples;
            if (xrDisplay != null && xrDisplay.running && FieldDebug.PicoFieldTrace.Current == null)
            {
                if (xrDisplay.TryGetAppGPUTimeLastFrame(out float gpu) && gpu > 0 && float.IsFinite(gpu))
                { appGpuSum += gpu * 1000; gpuSamples++; }
                if (xrDisplay.TryGetCompositorGPUTimeLastFrame(out float comp) && comp > 0 && float.IsFinite(comp))
                { compositorSum += comp * 1000; compositorSamples++; }
            }
            float period = now - renderTraceStart;
            if (period < 3f) return;
            int ffr = -1;
            try
            {
                if (Foveation.isExtensionEnable) ffr = (int)Foveation.foveatedRenderingLevel;
            }
            catch (EntryPointNotFoundException) { }
            var p = MyVulkanSurfacePlugin.Instance;
            double appMs = gpuSamples > 0 ? appGpuSum / gpuSamples : -1;
            double compMs = compositorSamples > 0 ? compositorSum / compositorSamples : -1;
            Debug.LogFormat(LogType.Log, LogOption.NoStacktrace, this, "[ABPlayerRender] {0}",
                $"id={id} panel={panelMode} video={p && p.HasFrame} depth={p && p.OnDevice3DActive} " +
                $"eye={XRSettings.eyeTextureWidth}x{XRSettings.eyeTextureHeight} viewport={XRSettings.renderViewportScale:F2} ffr={ffr} " +
                $"ms={period*1000:F0} frames={renderSamples} appGpuMs={appMs:F2} compMs={compMs:F2} " +
                $"faces={GlassFaces} mirror={FilmCopies} grid={FilmGrids} filter={FilmFilters}");
            ResetRoomTrace(now);
        }

        void ResetRoomTrace(float now)
        {
            renderTraceStart = now;
            GlassFaces = FilmCopies = FilmGrids = FilmFilters = 0;
            renderSamples = gpuSamples = compositorSamples = 0;
            appGpuSum = compositorSum = 0;
        }
#endif

        // Expensive scenery shares the frame budget with a moving catalog.
        // Foveate the stereo projection only, keeping panel and cursor quads
        // at full resolution. A short loading hitch should not change quality.
        private void UpdatePanelBudget()
        {
            if (!panelMode || !VirtualEnvironmentManager.IsVirtualEnvironmentSelected ||
                CatalogHomeView.Instance?.IsPhotoOpen == true)
            {
                RestoreSceneFoveation();
                return;
            }
            if (priorSceneFoveation.HasValue || sceneFoveationUnavailable || !OVRManager.CanSubmitLayers) return;
            // Snapshot and reveal frames include a second scene pass. Do not
            // carry that temporary cost into the new room's quality decision.
            if (VirtualEnvironmentManager.Instance.IsTransitioning)
            {
                missedPanelTime = 0;
                return;
            }
            float dt = Time.unscaledDeltaTime;
            missedPanelTime = dt * refreshRate > 1.2f
                ? missedPanelTime + Mathf.Min(dt, .04f) : Mathf.Max(0, missedPanelTime - dt);
            if (missedPanelTime < .5f) return;
            missedPanelTime = 0;
            try
            {
                if (!Foveation.isExtensionEnable) { sceneFoveationUnavailable = true; return; }
                var prior = Foveation.foveatedRenderingLevel;
                if ((int)prior >= (int)Foveation.FoveatedRenderingLevel.Medium) return;
                Foveation.foveatedRenderingLevel = Foveation.FoveatedRenderingLevel.Medium;
                priorSceneFoveation = prior;
                Debug.Log("[ABPlayerDisplay] PICO catalog scene requested medium fixed foveation.");
            }
            catch (EntryPointNotFoundException)
            {
                sceneFoveationUnavailable = true;
                Debug.LogWarning("[ABPlayerDisplay] PICO runtime lacks fixed foveation controls.");
            }
        }

        private void RestoreSceneFoveation()
        {
            missedPanelTime = 0;
            if (!priorSceneFoveation.HasValue) return;
            if (OVRManager.hasVrFocus && Foveation.isExtensionEnable)
                Foveation.foveatedRenderingLevel = priorSceneFoveation.Value;
            priorSceneFoveation = null;
        }

        public static float HighestRate(float[] rates)
        {
            float max = 0f;
            if (rates != null)
                foreach (float rate in rates) if (float.IsFinite(rate) && rate > max) max = rate;
            return max;
        }

        public static float EyeScaleLimit(Vector2Int baseline, Vector2Int maximum, int textureLimit)
        {
            if (baseline.x <= 0 || baseline.y <= 0 || textureLimit <= 0) return 1f;
            return Mathf.Max(1f, Mathf.Min((float)Mathf.Min(textureLimit, maximum.x) / baseline.x,
                (float)Mathf.Min(textureLimit, maximum.y) / baseline.y));
        }

        private void OnEnvironmentChanged(VirtualEnvironmentDescriptor _) => ApplyResolution();
        private void ApplyResolution()
        {
            fastFrames = slowFrames = 0;
            nextSample = Time.unscaledTime + 2f;
        }

        private void RestoreResolution()
        {
            RestoreSceneFoveation();
            if (allocatedScale <= 1f) return;
            XRSettings.renderViewportScale = 1f;
            ApplyGraphicsSettings(1f);
            allocatedScale = 1f;
        }

        private void ScheduleDisplayTiming()
        {
            if (Application.platform != RuntimePlatform.Android || displaySetup != null) return;
            displaySetup = StartCoroutine(ApplyDisplayTiming());
        }

        private IEnumerator ApplyDisplayTiming()
        {
            var interval = new WaitForSecondsRealtime(.5f);
            while (!OVRManager.hasVrFocus || XRSettings.eyeTextureWidth <= 0) yield return interval;
            xrDisplay = UnityEngine.XR.Management.XRGeneralSettings.Instance?.Manager?.activeLoader?.GetLoadedSubsystem<XRDisplaySubsystem>();
            bool cpu = XrPerformanceSettingsFeature.SetPerformanceLevelHint(PerformanceDomain.Cpu, PerformanceLevelHint.SustainedHigh);
            bool gpu = XrPerformanceSettingsFeature.SetPerformanceLevelHint(PerformanceDomain.Gpu, PerformanceLevelHint.SustainedHigh);
            var display = OVRManager.display;
            for (int i = 0; i < 5; ++i)
            {
                yield return interval;
                if (!OVRManager.hasVrFocus) continue;
                var target = HighestRate(display.displayFrequenciesAvailable);
                if (target <= 0f) continue;
                if (Mathf.Abs(display.displayFrequency - target) < .1f) break;
                if (i < 4) display.displayFrequency = target;
            }
            while (!OVRManager.hasVrFocus) yield return interval;
            refreshRate = display.displayFrequency;
            if (refreshRate <= 0 && xrDisplay != null) xrDisplay.TryGetDisplayRefreshRate(out refreshRate);
            allocatedScale = XRSettings.eyeTextureResolutionScale;
            var baseline = new Vector2Int(Mathf.CeilToInt(XRSettings.eyeTextureWidth / allocatedScale),
                Mathf.CeilToInt(XRSettings.eyeTextureHeight / allocatedScale));
            // Query per-view limits rather than treating the GPU's maximum 2D
            // texture size as a safe stereo swapchain size.
            bool available = PicoStereoViews.TryGet(out var recommended, out var maximum);
            scaleLimit = available ? EyeScaleLimit(baseline, maximum, SystemInfo.maxTextureSize) : 1f;
            if (!available)
                Debug.LogWarning("[ABPlayerDisplay] Stereo view maximum unavailable, keeping the OpenXR recommended size.");
            Debug.Log($"[ABPlayerDisplay] PICO {refreshRate:F1} Hz, eye {baseline}, recommended={recommended}, max={maximum}, scale limit={scaleLimit:F2}, sustained CPU={cpu} GPU={gpu}");
            ApplyResolution();
            displaySetup = null;
        }

        private void Update()
        {
            if (!OVRManager.hasVrFocus || refreshRate <= 0) return;
            UpdatePanelBudget();
#if ABPLAYER_FIELD_DEBUG
            TraceRoomRendering();
            FieldDebug.PicoFieldTrace.Current?.Display(xrDisplay, refreshRate, priorSceneFoveation.HasValue, sceneFoveationUnavailable);
#endif
            if (Time.unscaledTime < nextSample) return;
            FrameTimingManager.CaptureFrameTimings();
            if (FrameTimingManager.GetLatestTimings(1, timings) == 0) return;
            double gpuMs = timings[0].gpuFrameTime;
            if (gpuMs <= 0 || !double.IsFinite(gpuMs)) return;
            if (xrDisplay != null && xrDisplay.running && xrDisplay.TryGetDisplayRefreshRate(out float actual) && actual > 0)
                refreshRate = actual;
            double usage = gpuMs * refreshRate / 1000.0;
            fastFrames = usage < .72 && Time.unscaledDeltaTime * refreshRate < 1.2f ? fastFrames + 1 : 0;
            slowFrames = usage > .94 ? slowFrames + 1 : 0;
            if (fastFrames < refreshRate * 3 && slowFrames < refreshRate * .5f) return;
            float current = allocatedScale * XRSettings.renderViewportScale;
            var scale = Mathf.Clamp(current + (fastFrames > 0 ? .05f : -.05f), 1f, Mathf.Max(1f, scaleLimit));
            ApplyResolution();
            if (Mathf.Abs(current - scale) < .01f) return;
            if (scale > allocatedScale)
            {
                ApplyGraphicsSettings(scale);
                allocatedScale = XRSettings.eyeTextureResolutionScale;
            }
            XRSettings.renderViewportScale = Mathf.Clamp01(scale / allocatedScale);
            Debug.Log($"[ABPlayerDisplay] PICO GPU {gpuMs:F2}ms, eye scale={allocatedScale:F2} viewport={XRSettings.renderViewportScale:F2}");
        }
#else
        // Keep the OpenXR eye swapchain stable at 1.0x across browse and fixed-venue playback.
        // Reallocating 2112x1760 <-> 2304x1972 stalls 8-12 frames while GPU load clamps viewport back to 1.0x.
        private void ApplyResolution()
        {
            if (Application.platform != RuntimePlatform.Android || !isActiveAndEnabled) return;
            var manager = OVRManager.instance;
            if (!manager || !manager.enableDynamicResolution) ApplyGraphicsSettings(1f);
        }

        private void OnEnvironmentChanged(VirtualEnvironmentDescriptor _) => ApplyFoveation();

        // Keep Medium dynamic FFR on stereo eye buffers during 3D virtual environments (video screen & UI
        // live on independent OVROverlay compositor quads unaffected by FFR), and Low dynamic FFR during
        // passthrough video playback.
        private void ApplyFoveation()
        {
            if (Application.platform != RuntimePlatform.Android || OVRManager.display == null || !isActiveAndEnabled) return;
            if (!hasPriorFoveation)
            {
                priorFoveation = OVRManager.foveatedRenderingLevel;
                priorDynamicFoveation = OVRManager.useDynamicFoveatedRendering;
                hasPriorFoveation = true;
            }
            var envMgr = VirtualEnvironmentManager.Instance;
            bool envActiveOrEntering = VirtualEnvironmentManager.IsVirtualEnvironmentSelected ||
                (envMgr && envMgr.TargetDescriptor && !envMgr.TargetDescriptor.isPassthrough);
            // Keep Medium static FFR on stereo eye buffers during 3D virtual environments (video screen & UI
            // live on independent OVROverlay compositor quads unaffected by FFR). Dynamic FFR drops to 0D
            // between bursts and leaves zero headroom for single-frame UI redraws or 4K 3D GL preemptions.
            if (envActiveOrEntering)
            {
                OVRManager.foveatedRenderingLevel = OVRManager.FoveatedRenderingLevel.Medium;
                OVRManager.useDynamicFoveatedRendering = false;
            }
            else if (!panelMode)
            {
                OVRManager.foveatedRenderingLevel = OVRManager.FoveatedRenderingLevel.Low;
                OVRManager.useDynamicFoveatedRendering = true;
            }
            else
            {
                OVRManager.foveatedRenderingLevel = OVRManager.FoveatedRenderingLevel.Off;
                OVRManager.useDynamicFoveatedRendering = false;
            }
        }

#endif
        public void ApplyGraphicsSettings(float eyeTextureScale)
        {
            if (Application.platform != RuntimePlatform.Android) return;
            if (!Mathf.Approximately(XRSettings.eyeTextureResolutionScale, eyeTextureScale))
                XRSettings.eyeTextureResolutionScale = eyeTextureScale;
        }

#if !ABPLAYER_PICO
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
#endif
    }
}
