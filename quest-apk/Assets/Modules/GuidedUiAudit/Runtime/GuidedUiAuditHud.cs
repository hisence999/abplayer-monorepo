#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using Oculus.Interaction;
using Oculus.Interaction.Surfaces;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using static ABPlayer.CatalogWidgets;

namespace ABPlayer.GuidedUiAudit
{
    /// <summary>
    /// Isolated Quest-safe floating HUD for semi-automated visual inspection.
    /// Uses dedicated capture layer 22 and Underlay depth -6 so it sits cleanly behind cursors (-10),
    /// never collides with main UI (7) / Drawer (9) / Popups (10) / Subtitles (14), and stays
    /// non-intrusively below the viewing window or Pano controls.
    /// </summary>
    internal sealed class GuidedUiAuditHud : MonoBehaviour
    {
        const int HudCaptureLayer = 22;
        const float HudWidth = 920f;
        const float HudHeight = 136f;

        Transform eye;
        Transform panel;
        MyVulkanSurfacePlugin player;
        PanoModeController pano;
        Transform hudRoot;
        RectTransform front;
        RayInteractable rayInteractable;
        Image badgeBg;
        TMP_Text badgeText, titleText, descText, statusText, primaryBtnText, flagBtnText;
        Button primaryBtn, flagBtn, finishBtn;
        float smoothYaw;
        bool yawInit;
        float flashUntil;
        int flagCount;

        public event Action PrimaryClicked;
        public event Action FlagIssueClicked;
        public event Action FinishClicked;

        public bool IsHovered => hudRoot && hudRoot.gameObject.activeSelf && rayInteractable &&
            (rayInteractable.State == InteractableState.Hover || rayInteractable.State == InteractableState.Select);

        public void SetVisible(bool visible)
        {
            if (hudRoot && hudRoot.gameObject.activeSelf != visible)
                hudRoot.gameObject.SetActive(visible);
        }

        public static GuidedUiAuditHud Create(Transform centerEye, Transform mainPanel, MyVulkanSurfacePlugin videoPlayer, PanoModeController panoCtrl)
        {
            var host = new GameObject("GuidedUiAuditHudHost") { hideFlags = HideFlags.DontSave };
            var hud = host.AddComponent<GuidedUiAuditHud>();
            hud.Initialize(centerEye, mainPanel, videoPlayer, panoCtrl);
            return hud;
        }

        void Initialize(Transform centerEye, Transform mainPanel, MyVulkanSurfacePlugin videoPlayer, PanoModeController panoCtrl)
        {
            eye = centerEye;
            panel = mainPanel;
            player = videoPlayer;
            pano = panoCtrl;

            var style = CatalogAppearance.Active;
            var rootGo = new GameObject("GuidedUiAuditHudRoot") { hideFlags = HideFlags.DontSave };
            rootGo.layer = 0;
            hudRoot = rootGo.transform;
            hudRoot.SetParent(transform, false);
            hudRoot.localScale = Vector3.one;

            var colliderGo = new GameObject("Collider") { hideFlags = HideFlags.DontSave };
            colliderGo.layer = 0;
            colliderGo.transform.SetParent(hudRoot, false);
            colliderGo.transform.localScale = Vector3.one;
            var box = colliderGo.AddComponent<BoxCollider>();
            box.size = new Vector3(HudWidth * .001f, HudHeight * .001f, .00001f);
            box.center = Vector3.zero;
            var colliderSurface = colliderGo.AddComponent<ColliderSurface>();
            colliderSurface.InjectAllColliderSurface(box);
            var selectPlane = colliderGo.AddComponent<PlaneSurface>();
            selectPlane.Facing = PlaneSurface.NormalFacing.Backward;
            selectPlane.DoubleSided = true;

            front = Rect(hudRoot, "GuidedAuditCanvas");
            front.gameObject.layer = 0;
            front.sizeDelta = new Vector2(HudWidth, HudHeight);
            front.localScale = Vector3.one * .001f;
            front.localPosition = Vector3.zero;
            front.localRotation = Quaternion.identity;

            var canvas = front.gameObject.AddComponent<Canvas>();
            canvas.renderMode = RenderMode.WorldSpace;
            canvas.worldCamera = null;
            canvas.sortingOrder = 60;
            front.gameObject.AddComponent<CanvasScaler>();
            front.gameObject.AddComponent<GraphicRaycaster>();

            var pointable = rootGo.AddComponent<PointableCanvas>();
            pointable.InjectAllPointableCanvas(canvas);
            rayInteractable = rootGo.AddComponent<RayInteractable>();
            rayInteractable.InjectAllRayInteractable(colliderSurface);
            rayInteractable.InjectOptionalSelectSurface(selectPlane);
            rayInteractable.InjectOptionalPointableElement(pointable);

            var overlay = front.gameObject.AddComponent<PlayerOverlayCanvas>();
            overlay._overlayEnabled = true;
            overlay.maxTextureSize = 1024;
            overlay.renderInterval = 1;
            overlay.layer = 5;
            overlay.captureLayerOverride = HudCaptureLayer;
            overlay.SetFixedTextureBounds(new Vector2(HudWidth, HudHeight));
            overlay.SetComposition(OVROverlay.OverlayType.Underlay, -6);

            RoundedSurface(front, new Color(0.06f, 0.08f, 0.12f, 0.90f), 24f, true);

            // Top-left mode badge
            var badgeRect = Rect(front, "ModeBadge");
            Box(badgeRect, 18f, 16f, 148f, 32f);
            badgeBg = Surface(badgeRect, new Color(0.16f, 0.48f, 0.96f, 0.92f), false, style ? style.Pill : null);
            badgeText = Text(badgeRect, "Label", "自动演示", 16f, Color.white, true);
            badgeText.fontStyle = FontStyles.Bold;
            Stretch(badgeText.rectTransform);

            // Title right of badge
            titleText = PanelText(front, "StepTitle", "正在准备视觉巡检…", 20f, Color.white);
            titleText.fontStyle = FontStyles.Bold;
            Box(titleText.rectTransform, 178f, 14f, 440f, 36f);

            // Live status pill (bottom-left above/inside description area)
            descText = PanelText(front, "StepDesc", "", 16.5f, new Color(0.88f, 0.92f, 0.98f, 0.95f));
            descText.textWrappingMode = TextWrappingModes.Normal;
            Box(descText.rectTransform, 18f, 54f, 596f, 44f);

            statusText = PanelText(front, "StepStatus", "", 15.5f, new Color(0.54f, 0.94f, 0.78f, 1f));
            statusText.fontStyle = FontStyles.Bold;
            Box(statusText.rectTransform, 18f, 100f, 596f, 26f);

            // Right-side interactive buttons (large hit targets, zero conflict with controller buttons)
            primaryBtn = PillButton(front, "暂停查看", () => { Haptics.Click(); PrimaryClicked?.Invoke(); }, style, true, false, 17f);
            primaryBtn.name = "GuidedPrimary";
            Box((RectTransform)primaryBtn.transform, HudWidth - 284f, 18f, 134f, 48f);
            primaryBtnText = primaryBtn.GetComponentInChildren<TMP_Text>(true);

            flagBtn = PillButton(front, "标个问题", () => { Haptics.Click(); FlagIssueClicked?.Invoke(); }, style, false, false, 17f);
            flagBtn.name = "GuidedFlagIssue";
            Box((RectTransform)flagBtn.transform, HudWidth - 140f, 18f, 122f, 48f);
            flagBtnText = flagBtn.GetComponentInChildren<TMP_Text>(true);
            if (flagBtn.TryGetComponent<ButtonHoverColorEffect>(out var flagHover))
            {
                flagHover.normalColor = new Color(0.84f, 0.28f, 0.22f, 0.86f);
                flagHover.hoverColor = new Color(0.95f, 0.36f, 0.28f, 0.96f);
                flagHover.RefreshVisual();
            }

            finishBtn = PillButton(front, "提前结束并出报告", () => { Haptics.Click(); FinishClicked?.Invoke(); }, style, false, true, 15f);
            finishBtn.name = "GuidedFinish";
            Box((RectTransform)finishBtn.transform, HudWidth - 284f, 76f, 266f, 42f);

            UpdatePlacement(immediate: true);
        }

        public void SetStep(int index, int total, bool manual, bool paused, string title, string instruction, string status = "")
        {
            if (badgeText)
                badgeText.text = paused ? $"已暂停 {index}/{total}" : (manual ? $"手动体验 {index}/{total}" : $"自动演示 {index}/{total}");
            if (badgeBg)
                badgeBg.color = paused
                    ? new Color(0.86f, 0.56f, 0.14f, 0.94f)
                    : manual ? new Color(0.08f, 0.66f, 0.48f, 0.94f) : new Color(0.18f, 0.48f, 0.96f, 0.92f);
            if (titleText) titleText.text = title ?? "";
            if (descText) descText.text = instruction ?? "";
            if (statusText && Time.unscaledTime >= flashUntil) statusText.text = status ?? "";
            if (primaryBtnText)
                primaryBtnText.text = manual ? "下一步 ›" : (paused ? "继续巡检" : "暂停查看");
        }

        public void SetLiveStatus(string status)
        {
            if (statusText && Time.unscaledTime >= flashUntil)
                statusText.text = status ?? "";
        }

        public void FlashFlagged(int totalFlagged)
        {
            flagCount = totalFlagged;
            flashUntil = Time.unscaledTime + 2.0f;
            if (statusText) statusText.text = $"★ 已截取并标红视觉问题 #{flagCount}（将置顶显示在最终报告）";
            if (flagBtnText) flagBtnText.text = $"标问题({flagCount})";
        }

        void LateUpdate() => UpdatePlacement(immediate: false);

        void UpdatePlacement(bool immediate)
        {
            if (!hudRoot || !eye) return;
            bool inPano = player && player.IsPanoMode.Value;
            Vector3 fwd = eye.forward.sqrMagnitude > 1e-6f ? eye.forward.normalized : Vector3.forward;
            Vector3 flatFwd = Vector3.ProjectOnPlane(fwd, Vector3.up);
            if (flatFwd.sqrMagnitude < 1e-4f) flatFwd = Vector3.forward;
            float headYaw = Mathf.Atan2(flatFwd.x, flatFwd.z) * Mathf.Rad2Deg;

            if (!yawInit || immediate)
            {
                smoothYaw = headYaw;
                yawInit = true;
            }
            else
            {
                float delta = Mathf.DeltaAngle(smoothYaw, headYaw);
                float deadzone = inPano ? 32f : 44f;
                if (Mathf.Abs(delta) > deadzone)
                {
                    float dt = Mathf.Min(Time.unscaledDeltaTime, 1f / 30f);
                    smoothYaw = Mathf.MoveTowardsAngle(smoothYaw, headYaw, Mathf.Abs(delta) * Mathf.Min(1f, dt * 5f));
                }
            }

            if (inPano)
            {
                bool controlsShown = pano && pano.ControlsVisible && pano.panoModeParentUI;
                if (controlsShown)
                {
                    // Anchor world-locked directly beneath the Pano control bar & bottom rotation grab bar
                    // so it never drifts across the dome or blocks Pano buttons.
                    var ui = pano.panoModeParentUI.transform;
                    Vector3 targetPos = ui.position - ui.up * 0.38f - ui.forward * 0.01f;
                    Quaternion targetRot = ui.rotation;
                    if (immediate)
                        hudRoot.SetPositionAndRotation(targetPos, targetRot);
                    else
                    {
                        float t = 1f - Mathf.Exp(-14f * Mathf.Min(Time.unscaledDeltaTime, 1f / 30f));
                        hudRoot.SetPositionAndRotation(
                            Vector3.Lerp(hudRoot.position, targetPos, t),
                            Quaternion.Slerp(hudRoot.rotation, targetRot, t));
                    }
                    hudRoot.localScale = Vector3.one * 0.84f;
                }
                else
                {
                    const float dist = 1.65f;
                    Quaternion rot = Quaternion.Euler(34f, smoothYaw, 0f);
                    Vector3 pos = eye.position + rot * (Vector3.forward * dist);
                    hudRoot.SetPositionAndRotation(pos, Quaternion.LookRotation(pos - eye.position, Vector3.up));
                    hudRoot.localScale = Vector3.one * 0.82f;
                }
            }
            else if (panel)
            {
                // Anchor directly beneath the main panel's bottom handle, matching its world pose and scale
                // so the HUD never floats through cards or feels unanchored when the user drags/resizes.
                float panelScale = Mathf.Clamp(panel.lossyScale.y, 0.24f, 1.6f);
                float hudScale = Mathf.Clamp(panelScale * 1.05f, 0.36f, 0.92f);
                float baseGap = (player && player.HasFrame) ? 0.84f : 0.64f;
                float belowOffset = baseGap * panelScale + 0.085f * hudScale + 0.03f;
                Vector3 targetPos = panel.position - panel.up * belowOffset - panel.forward * 0.015f;
                Quaternion targetRot = panel.rotation;
                if (immediate)
                    hudRoot.SetPositionAndRotation(targetPos, targetRot);
                else
                {
                    float t = 1f - Mathf.Exp(-14f * Mathf.Min(Time.unscaledDeltaTime, 1f / 30f));
                    hudRoot.SetPositionAndRotation(
                        Vector3.Lerp(hudRoot.position, targetPos, t),
                        Quaternion.Slerp(hudRoot.rotation, targetRot, t));
                }
                hudRoot.localScale = Vector3.one * hudScale;
            }
            else
            {
                const float dist = 0.98f;
                Quaternion yawRot = Quaternion.Euler(24f, smoothYaw, 0f);
                Vector3 targetPos = eye.position + yawRot * (Vector3.forward * dist);
                Vector3 look = targetPos - eye.position;
                Quaternion targetRot = look.sqrMagnitude > 1e-5f ? Quaternion.LookRotation(look, Vector3.up) : Quaternion.Euler(20f, smoothYaw, 0f);
                hudRoot.SetPositionAndRotation(targetPos, targetRot);
                hudRoot.localScale = Vector3.one * 0.64f;
            }
        }
    }
}
#endif
