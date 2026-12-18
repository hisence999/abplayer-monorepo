using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    [DefaultExecutionOrder(100)]
    public class OVROverlayDepthController : UnityEngine.MonoBehaviour
    {
        public int compositionDepth;
        public OVROverlay.OverlayType overlayType;
        public bool autoFindOverlay;
        public OVROverlay targetOverlay;
        public int delayFrames;
        private int enabledFrame;
        private OVROverlay applied;
        private int previousDepth;
        private OVROverlay.OverlayType previousType;
        private PlayerOverlayCanvas playerCanvas;
#if !ABPLAYER_PICO
        private OVROverlayCanvas sdkCanvas;
#endif
        private SharedOVROverlayCanvas single;
        private PlayerOverlayCanvas appliedCanvas;
        private SharedOVROverlayCanvas appliedShared;

        private void OnEnable()
        {
            enabledFrame = Time.frameCount;
            playerCanvas = GetComponent<PlayerOverlayCanvas>();
#if !ABPLAYER_PICO
            sdkCanvas = GetComponent<OVROverlayCanvas>();
#endif
            single = GetComponent<SharedOVROverlayCanvas>();
            // Apply composition depth immediately for managed PlayerOverlayCanvas / SharedOVROverlayCanvas
            // so Pano UI never flashes at depth 0 or recreates its native swapchain on frame 2.
            if (SharedOVROverlayCanvas.XrActive && targetOverlay == null && autoFindOverlay)
            {
                ApplyManagedComposition();
            }
        }

        private bool ApplyManagedComposition()
        {
            if (playerCanvas != null)
            {
                if (appliedCanvas != playerCanvas)
                {
                    Restore();
                    appliedCanvas = playerCanvas;
                    previousType = playerCanvas.Placement;
                    previousDepth = playerCanvas.Depth;
                }
                playerCanvas.SetComposition(overlayType, compositionDepth);
                return true;
            }
            if (single != null)
            {
                if (appliedShared != single)
                {
                    Restore();
                    appliedShared = single;
                    previousType = single.placement;
                    previousDepth = single.compositionDepth;
                }
                single.placement = overlayType;
                single.compositionDepth = compositionDepth;
                return true;
            }
            return false;
        }

        private void Update()
        {
            if (!SharedOVROverlayCanvas.XrActive) { Restore(); return; }
            var target = targetOverlay;
            if (target == null && autoFindOverlay)
            {
                if (ApplyManagedComposition()) return;
                if (Time.frameCount - enabledFrame < Mathf.Max(0, delayFrames)) return;
#if ABPLAYER_PICO
                target = GetComponentInChildren<OVROverlay>(true);
#else
                target = sdkCanvas != null ? sdkCanvas.Overlay : GetComponentInChildren<OVROverlay>(true);
#endif
            }
            else if (Time.frameCount - enabledFrame < Mathf.Max(0, delayFrames)) return;
            if (applied != target || appliedCanvas != null || appliedShared != null)
            {
                Restore();
                if (target == null) return;
                applied = target;
                previousDepth = target.compositionDepth;
                previousType = target.currentOverlayType;
            }
            if (target == null) return;
            target.compositionDepth = compositionDepth;
            target.currentOverlayType = overlayType;
        }

        private void Restore()
        {
            if (applied != null)
            {
                applied.compositionDepth = previousDepth;
                applied.currentOverlayType = previousType;
            }
            if (appliedCanvas != null) appliedCanvas.SetComposition(previousType, previousDepth);
            if (appliedShared != null) { appliedShared.placement = previousType; appliedShared.compositionDepth = previousDepth; }
            appliedCanvas = null;
            appliedShared = null;
            applied = null;
        }

        private void OnDisable() => Restore();
    }
}
