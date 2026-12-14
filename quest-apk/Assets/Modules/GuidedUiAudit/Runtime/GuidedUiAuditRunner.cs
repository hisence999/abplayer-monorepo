#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using ABPlayer.Interaction;
using Oculus.Interaction;
using UnityEngine;
using UnityEngine.UI;

namespace ABPlayer.GuidedUiAudit
{
    /// <summary>
    /// Decoupled, removable semi-automated &amp; full-automated UI visual audit module.
    /// Self-registers with XrReplay via RuntimeInitializeOnLoadMethod; removing Assets/Modules/GuidedUiAudit
    /// leaves zero compile or runtime references in production code.
    /// </summary>
    internal sealed class GuidedUiAuditRunner
    {
        const int GuidedTotalSteps = 17;

        readonly XrReplay host;
        readonly CatalogHomeView home;
        readonly MyVulkanSurfacePlugin player;
        readonly bool semiAuto;
        GuidedUiAuditHud hud;
        bool paused, advanceRequested, finishRequested, flagRequested;
        int flagCounter;
        string currentStepId = "init";
        string currentStepTitle = "初始化";

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void Register()
        {
            XrReplay.RegisterExternalPreset("guided-audit", (host, home, player) =>
                new GuidedUiAuditRunner(host, home, player, semiAuto: true).Run());
            XrReplay.RegisterExternalPreset("ui-audit", (host, home, player) =>
                new GuidedUiAuditRunner(host, home, player, semiAuto: false).Run());
        }

        GuidedUiAuditRunner(XrReplay host, CatalogHomeView home, MyVulkanSurfacePlugin player, bool semiAuto)
        {
            this.host = host;
            this.home = home;
            this.player = player;
            this.semiAuto = semiAuto;
        }

        static T Find<T>() where T : Component => UnityEngine.Object.FindFirstObjectByType<T>(FindObjectsInactive.Include);
        static Button FindButtonIn(Transform root, string name) =>
            root ? root.GetComponentsInChildren<Button>(false).FirstOrDefault(b => b.name == name) : null;

        bool IsLiveQuest => semiAuto && Application.platform == RuntimePlatform.Android;

        IEnumerator Run()
        {
            var vm = Find<ViewModel>();
            var top = Find<TopBarPanelView>();
            var brightness = Find<BrightnessController>();
            var transport = Find<VideoProgressController>();
            var ui = Find<UIController>();
            var pano = Find<PanoModeController>();
            var settings = Find<SettingsPanelView>();

            if (semiAuto)
            {
                hud = GuidedUiAuditHud.Create(host.Eye, host.Placement.panel, player, pano);
                hud.PrimaryClicked += OnPrimaryClicked;
                hud.FlagIssueClicked += () => flagRequested = true;
                hud.FinishClicked += () => { finishRequested = true; paused = false; advanceRequested = true; };
            }

            try
            {
                yield return host.RunUntil("audit-headset-ready", () => host.Placement.AcceptsRecenter, IsLiveQuest ? 45f : 20f);
                if (IsLiveQuest)
                    yield return WaitHeadSettled(2.5f);
                host.Placement.RepositionPanel();
                yield return host.RunFrames(4);

                // Step 01: Cold-start near-compact 1.15m / 0.58x anchor
                float startDist = Vector3.Distance(host.Eye.position, host.Placement.panel.position);
                float startScale = host.Placement.panel.localScale.x;
                host.LogStep("audit-initial-anchor", new
                {
                    mode = semiAuto ? "guided" : "auto",
                    distance = startDist,
                    scale = startScale,
                    expectedDistance = ScreenSpatialLimits.DefaultDistance,
                    expectedScale = ScreenSpatialLimits.DefaultScale
                });
                host.Assert(Mathf.Abs(startScale - ScreenSpatialLimits.DefaultScale) < .01f,
                    $"unexpected initial scale {startScale:F3}");

                yield return AutoVisualStep(1, "audit-01-cold-start", "冷启动近距锚定 (1.15m / 0.58x)",
                    "观察首页默认近距大小、毛玻璃透明感与左侧导航栏是否舒适清晰。", 1.8f);
                if (finishRequested) yield break;

                // Step 02: Head-turn world-lock check (Manual on Quest 3, Auto verify in Editor/auto mode)
                if (IsLiveQuest)
                {
                    yield return ManualStep(2, "audit-02-head-turn", "转头验证空间世界锁定",
                        "请左右转头 ≥ 18°，观察面板是否牢牢钉在空间中不随头飘移。",
                        () => WaitHeadTurn(18f, host.Placement.panel));
                }
                else
                {
                    host.AcquireReplayInput(false, false);
                    var mover = Find<PositionController>();
                    yield return host.RunDragHandle(mover.positionControllerInteractable.GetComponent<RayInteractable>(),
                        () => mover.isAdjustingPosition, false);
                    yield return AutoVisualStep(2, "audit-02-move-drag", "底部拖拽杆空间移动", "验证面板拖拽后稳定世界锁定。", 1.0f);
                    host.Placement.RecenterPoseEventHandler();
                    yield return host.RunFrames(3);
                }
                if (finishRequested) yield break;

                // Step 03: Real-hand panel drag & distance push/pull
                if (IsLiveQuest)
                {
                    yield return ManualStep(3, "audit-03-manual-drag", "亲手拖放面板与推远拉近",
                        "用真实手柄抓底部灰条拖一拖面板，或推拉摇杆调距，感受近距阻尼。",
                        () => WaitManualPanelGrab(host.Placement.panel));
                }
                if (finishRequested) yield break;

                // Step 04: Real-hand corner shrink BELOW 0.58x & elastic feedback
                if (IsLiveQuest)
                {
                    yield return ManualStep(4, "audit-04-manual-shrink", "亲手拉角缩小 (< 0.58x) 与放大",
                        "抓右下角往里拉缩到比默认更小（感受 29% 缩小余量与回弹），松手自动继续。",
                        () => WaitManualShrink(host.Placement.panel, host.Placement.panel.localScale.x));
                    yield return WaitHeadSettled(1.2f);
                    host.Placement.RepositionPanel();
                    yield return host.RunFrames(4);
                }
                else
                {
                    host.AcquireReplayInput(false, false);
                    var corners = UnityEngine.Object.FindObjectsByType<SizeController>(FindObjectsInactive.Include, FindObjectsSortMode.None);
                    var rightCorner = Array.Find(corners, c => c.horizontalSide == SizeController.HorizontalSide.Right);
                    host.Assert(rightCorner != null, "right corner missing");
                    var handle = rightCorner.sizeControllerInteractable.GetComponent<RayInteractable>();
                    var box = handle.GetComponentInChildren<BoxCollider>(true);
                    host.ActiveInput.Target = box.transform.TransformPoint(box.center);
                    yield return host.RunUntil("shrink-hover", () => host.ActiveInput.Ray.Interactable == handle);
                    host.ActiveInput.Trigger(true);
                    yield return host.RunUntil("shrink-select", () => rightCorner.isAdjustingSize);
                    Vector3 inward = (-host.Placement.panel.right + host.Placement.panel.up).normalized * .22f;
                    host.ActiveInput.HandOffset += host.Eye.InverseTransformVector(inward);
                    host.ActiveInput.Target += inward;
                    yield return host.RunUntil("shrink-below-default", () => host.Placement.panel.localScale.x < startScale - 0.04f);
                    yield return AutoVisualStep(4, "audit-04-manual-shrink", "右下角缩小 (< 0.58x) 验证", "确认缩小后松手不回弹放大。", 1.0f);
                    host.ActiveInput.Trigger(false);
                    yield return host.RunUntil("shrink-release", () => !rightCorner.isAdjustingSize);
                    host.ActiveInput.HandOffset = Vector3.zero;
                    host.Assert(host.Placement.panel.localScale.x < startScale - 0.03f, "shrunk scale snapped back");
                    host.Placement.RecenterPoseEventHandler();
                    yield return host.RunFrames(3);
                }
                if (finishRequested) yield break;

                // Step 05: Bilibili tabs + partition picker
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(host.FindCatalogButton("热门"), "audit-bili-popular");
                yield return host.RunUntil("audit-popular-loaded", () => home.State.Tab == "popular" && home.State.Loaded);
                yield return host.RunClick(host.FindCatalogButton("分区"), "audit-bili-partition");
                yield return host.RunUntil("audit-partition-popup", () => home.HasPopupOpen);
                yield return AutoVisualStep(5, "audit-05-bili-partition", "B站分区标签与选择器",
                    "确认首次点击「分区」即展开选项，弹窗排版与遮罩正常。", 1.6f);
                if (finishRequested) yield break;
                host.AcquireReplayInput(false, false);
                var closePartition = FindButtonIn(home.MainRoot, "关闭");
                if (closePartition) yield return host.RunClick(closePartition, "audit-close-partition");
                yield return host.RunClick(host.FindCatalogButton("推荐"), "audit-bili-recommend");
                yield return host.RunUntil("audit-recommend-loaded", () => home.State.Tab == "recommend" && home.State.Loaded);

                // Step 06: Settings page
                yield return host.RunClick(host.FindCatalogButton("设置"), "audit-open-settings");
                yield return host.RunUntil("audit-settings-open", () => vm.CurrentView.Value?.ViewType == ViewModel.PlayerViewType.Settings);
                yield return AutoVisualStep(6, "audit-06-settings", "设置页（预构建 + 空间音频控件）",
                    "确认首次打开无卡顿、连接输入框与空间音频模式排版清晰。", 1.6f);
                if (finishRequested) yield break;
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(settings.backButton, "audit-settings-back");
                yield return host.RunUntil("audit-settings-returned", () => vm.CurrentView.Value?.ViewType == ViewModel.PlayerViewType.Search);

                // Step 07: Tasks page
                yield return host.RunClick(host.FindCatalogButton("任务"), "audit-open-tasks");
                yield return host.RunUntil("audit-tasks-open", () => home.InTasks);
                yield return AutoVisualStep(7, "audit-07-tasks", "任务与 3D 缓存管理页",
                    "确认顶部计数、容量进度条与列表裁切边缘干净无重叠。", 1.6f);
                if (finishRequested) yield break;

                // Step 08: Local AVM 4-col 3:2 grid + 5-dim facet filter
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(host.FindCatalogButton("AVM 片匣"), "audit-open-local");
                yield return host.RunUntil("audit-local-loaded", () => home.Source == "local" && !home.InTasks && home.VisibleCards.Any(c => c.Media?.MovieId > 0));
                yield return AutoVisualStep(8, "audit-08-local-grid", "AVM 片匣 4列 3:2 网格",
                    "确认 3:2 封面圆角裁剪、悬停框与双排工具栏对齐。", 1.5f);
                if (finishRequested) yield break;

                host.AcquireReplayInput(false, false);
                yield return host.RunClick(host.FindCatalogButton("筛选"), "audit-open-facets");
                yield return host.RunUntil("audit-facets-open", () => FindButtonIn(home.MainRoot, "应用筛选") != null);
                yield return AutoVisualStep(8, "audit-08b-local-facets", "AVM 片匣五维筛选弹窗",
                    "确认多维筛选项弹窗无溢出且不改变主面板清晰度。", 1.4f);
                if (finishRequested) yield break;
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(FindButtonIn(home.MainRoot, "应用筛选"), "audit-apply-facets");
                yield return host.RunUntil("audit-local-after-facets", () => !home.HasPopupOpen && home.VisibleCards.Any(c => c.Media?.MovieId > 0));

                // Step 09: Detail Drawer + Lightbox
                yield return host.RunClick(home.VisibleCards.First(c => c.Media.MovieId > 0).OpenButton, "audit-open-drawer");
                yield return host.RunUntil("audit-drawer-open", () => home.Drawer.IsOpen && FindButtonIn(home.Drawer.Front, "Cover") != null);
                yield return AutoVisualStep(9, "audit-09-detail-drawer", "AVM 片匣详情抽屉 (Underlay -5)",
                    "确认立体前伸景深、3:2 封面、简介/标签与底部多段条。", 1.6f);
                if (finishRequested) yield break;

                host.AcquireReplayInput(false, false);
                yield return host.RunClick(FindButtonIn(home.Drawer.Front, "Cover"), "audit-open-lightbox");
                yield return host.RunUntil("audit-lightbox-open", () => home.Drawer.Front.Find("剧照灯箱") != null);
                yield return AutoVisualStep(9, "audit-09b-lightbox", "剧照全屏灯箱",
                    "确认剧照比例不拉伸且与主画布层隔离清晰。", 1.3f);
                if (finishRequested) yield break;
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(FindButtonIn(home.Drawer.Front.Find("剧照灯箱"), "关闭"), "audit-close-lightbox");
                yield return host.RunUntil("audit-lightbox-closed", () => home.Drawer.Front.Find("剧照灯箱") == null);
                yield return host.RunClick(FindButtonIn(home.Drawer.Front, "关闭"), "audit-close-drawer");
                yield return host.RunUntil("audit-drawer-closed", () => !home.Drawer.IsOpen);

                // Step 10: Flat stereo playback + TopBar morph
                yield return host.RunClick(host.FindCatalogButton("B站"), "audit-back-bili");
                yield return host.RunUntil("audit-bili-ready", () => home.Source == "bilibili" && home.VisibleCards.Any(c => c.Media?.Uri.EndsWith("/ready") == true));
                var readyCard = home.VisibleCards.First(c => c.Media.Uri.EndsWith("/ready"));
                yield return host.RunClick(readyCard.OpenButton, "audit-play-flat");
                yield return host.RunUntil("audit-flat-playing", () =>
                    player.HasFrame && player.IsPlaying.Value &&
                    home.Presentation.State == CatalogPlaybackTransition.Phase.Playing &&
                    Find<VideoUIManager>().VideoAlpha >= .99f, 32f);
                yield return AutoVisualStep(10, "audit-10-flat-playback", "平面立体播放 + 顶栏变形 + 字幕",
                    "确认影院级过渡、TopBar 右侧图标排布与下方立体字幕位置。", 1.8f);
                if (finishRequested) yield break;

                // Step 11: Flat Format / Tone / Subtitle / Brightness popups
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(FindButtonIn(home.Presentation.PlayControls, "格式"), "audit-flat-format-open");
                yield return host.RunUntil("audit-flat-format-visible", () => top.FormatPopup != null && top.FormatPopup.IsOpen);
                yield return AutoVisualStep(11, "audit-11a-flat-format", "平面态「格式」浮层",
                    "确认平面模式下不出现 VR 视角/缩放行，毛玻璃清晰。", 1.5f);
                if (finishRequested) yield break;

                host.AcquireReplayInput(false, false);
                yield return host.RunClick(FindButtonIn(home.Presentation.PlayControls, "色调"), "audit-flat-tone-open");
                yield return host.RunUntil("audit-flat-tone-visible", () => top.TonePopup != null && top.TonePopup.IsOpen && !top.FormatPopup.IsOpen);
                yield return AutoVisualStep(11, "audit-11b-flat-tone", "平面态「色调」浮层",
                    "确认与格式浮层互斥切换顺滑，滑块排版清晰。", 1.4f);
                if (finishRequested) yield break;

                host.AcquireReplayInput(false, false);
                yield return host.RunClick(FindButtonIn(home.Presentation.PlayControls, "字幕"), "audit-flat-subtitle-open");
                yield return host.RunUntil("audit-flat-subtitle-visible", () => top.SubtitlePopup != null && top.SubtitlePopup.IsOpen && !top.TonePopup.IsOpen);
                yield return AutoVisualStep(11, "audit-11c-flat-subtitle", "平面态「字幕」浮层",
                    "确认字幕开关、位置档位与字号按钮显示正常。", 1.4f);
                if (finishRequested) yield break;

                host.AcquireReplayInput(false, false);
                yield return host.RunClick(FindButtonIn(top.SubtitlePopup.Front, "关闭"), "audit-flat-subtitle-close");
                yield return host.RunUntil("audit-flat-subtitle-closed", () => !top.SubtitlePopup.IsOpen);

                yield return host.RunClick(brightness.brightnessButton, "audit-brightness-open");
                yield return host.RunUntil("audit-brightness-active", () => brightness.brightnessMode &&
                    Mathf.Abs(brightness.topBarBackGround.sizeDelta.x - BrightnessController.BrightnessModeTopBarWidth) < 2f);
                yield return AutoVisualStep(11, "audit-11d-flat-brightness", "亮度与环境光透视调光条",
                    "确认窄顶栏滑块与环境光切换按钮渲染清晰。", 1.4f);
                if (finishRequested) yield break;
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(brightness.backButton, "audit-brightness-close");
                yield return host.RunUntil("audit-brightness-closed", () => !brightness.brightnessMode &&
                    Mathf.Abs(brightness.topBarBackGround.sizeDelta.x - brightness.GetExpandedTopBarWidth()) < 2f);

                // Step 12: Real-hand seek bar + Trigger+Thumbstick switch check
                if (IsLiveQuest)
                {
                    yield return ManualStep(12, "audit-12-manual-transport", "亲手拖进度条 & 试「扳机+摇杆」切集",
                        "请拖一下进度条（确认不误切视频），再试「按住扳机+摇杆左右」切集；体验完点下一步。",
                        () => WaitManualTransport(transport));
                    if (player.IsPanoMode.Value)
                    {
                        pano?.TryExitPanoMode(preferFlatPreview: true);
                        yield return host.RunUntil("audit-restore-flat", () => !player.IsPanoMode.Value, 6f);
                    }
                }
                else
                {
                    host.AcquireReplayInput(false, false);
                    yield return host.RunClick(transport.playButton, "audit-flat-pause");
                    yield return host.RunUntil("audit-flat-paused", () => !player.IsPlaying.Value);
                    yield return host.RunSeek(transport, player);
                    yield return host.RunClick(transport.playButton, "audit-flat-resume");
                    yield return host.RunUntil("audit-flat-resumed", () => player.IsPlaying.Value);
                }
                if (finishRequested) yield break;

                // Step 13: Immersive hide + Playback -> Settings -> Back (no zombie black screen!)
                ui.EnterImmersiveUIMode();
                yield return host.RunUntil("audit-immersive-hidden", () => ui.isImmersiveUIMode && ui.ChromeAlpha <= 0.01f);
                yield return AutoVisualStep(13, "audit-13a-immersive-hidden", "沉浸隐藏态（零 UI 遮挡）",
                    "确认所有顶栏/手柄已完全隐藏且无残影。", 1.5f);
                if (finishRequested) yield break;
                ui.ExitImmersiveUIMode();
                yield return host.RunUntil("audit-immersive-restored", () => !ui.isImmersiveUIMode && ui.ChromeAlpha >= 0.99f);

                host.AcquireReplayInput(false, false);
                yield return host.RunClick(host.FindCatalogButton("设置"), "audit-playback-to-settings");
                yield return host.RunUntil("audit-settings-from-playback", () => vm.CurrentView.Value?.ViewType == ViewModel.PlayerViewType.Settings);
                yield return AutoVisualStep(13, "audit-13b-settings-from-playback", "播放中直达设置 -> 返回大厅防黑屏",
                    "即将点击返回，确认不会退回黑屏僵尸播放页而是直接回目录大厅。", 1.3f);
                if (finishRequested) yield break;
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(settings.backButton, "audit-settings-back-no-zombie");
                yield return host.RunUntil("audit-returned-catalog-clean", () =>
                    vm.CurrentView.Value?.ViewType == ViewModel.PlayerViewType.Search &&
                    home.Presentation.State == CatalogPlaybackTransition.Phase.Library &&
                    !player.HasFrame, 12f);

                // Step 14: VR180 Auto-Pano + Pano Format / Tone / Subtitle / Toast
                yield return host.RunUntil("audit-pano-card-ready", () => home.VisibleCards.Any(c => c.Media?.Uri.EndsWith("/pano") == true));
                var panoCard = home.VisibleCards.First(c => c.Media.Uri.EndsWith("/pano"));
                yield return host.RunClick(panoCard.OpenButton, "audit-play-pano");
                yield return host.RunUntil("audit-pano-entered", () =>
                    player.HasFrame && player.IsPanoMode.Value && pano && pano.ControlsVisible, 32f);
                yield return AutoVisualStep(14, "audit-14a-pano-controls", "VR180 自动入球幕与控制栏",
                    "确认自动进入全景且底部控制栏（含新增色调按钮）清晰居中。", 1.6f);
                if (finishRequested) yield break;

                top.ToggleFormatPopup(pano.panoModeParentUI.transform, placeAbove: true);
                yield return host.RunUntil("audit-pano-format-open", () => top.FormatPopup != null && top.FormatPopup.IsOpen);
                yield return AutoVisualStep(14, "audit-14b-pano-format", "Pano 态「格式」浮层",
                    "确认 Pano 下正常显示 VR 视角与缩放行。", 1.4f);
                if (finishRequested) yield break;

                top.ToggleTonePopup(pano.panoModeParentUI.transform, placeAbove: true);
                yield return host.RunUntil("audit-pano-tone-open", () => top.TonePopup != null && top.TonePopup.IsOpen && !top.FormatPopup.IsOpen);
                yield return AutoVisualStep(14, "audit-14c-pano-tone", "Pano 态「色调」浮层",
                    "确认全景模式下色调调整弹窗位置与清晰度正常。", 1.4f);
                if (finishRequested) yield break;

                top.ToggleSubtitlePopup(pano.panoModeParentUI.transform, placeAbove: true);
                yield return host.RunUntil("audit-pano-subtitle-open", () => top.SubtitlePopup != null && top.SubtitlePopup.IsOpen && !top.TonePopup.IsOpen);
                yield return AutoVisualStep(14, "audit-14d-pano-subtitle", "Pano 态「字幕」浮层",
                    "确认平面位置按钮已置灰并展示全景自适应说明。", 1.4f);
                if (finishRequested) yield break;
                top.CloseAllAdjustments();
                yield return host.RunUntil("audit-pano-popups-closed", () => !top.Adjusting);

                top.ShowFeedback("半自动巡检 · Pano Toast 浮层正常", 4.5f);
                yield return AutoVisualStep(14, "audit-14e-pano-toast", "Pano 态 Toast 提示胶囊",
                    "确认提示胶囊渐入平滑、无首帧闪烁。", 1.2f);
                if (finishRequested) yield break;

                // Step 15: Real-hand VR180 head-look + Grip drag panorama
                if (IsLiveQuest)
                {
                    yield return ManualStep(15, "audit-15-manual-pano-drag", "亲手体验 VR180 环视与握把拖视角",
                        "请左右转头环视全景，再按住手柄握把（Grip）拖拽旋转视角；完成自动下一步。",
                        () => WaitManualPanoDrag(pano));
                }
                if (finishRequested) yield break;

                // Step 16: Real-hand hide Pano controls & verify subtitle drop-back
                if (IsLiveQuest)
                {
                    yield return ManualStep(16, "audit-16-manual-pano-clean", "亲手隐藏 Pano 控制栏看字幕归位",
                        "按右手 A 键或点击空白隐藏控制栏，确认字幕顺滑落回视线下方不卡高位。",
                        () => WaitManualPanoHide(pano));
                    if (!pano.ControlsVisible)
                    {
                        pano.SetPanelVisible(true, 0.25f);
                        yield return host.RunUntil("audit-pano-controls-back", () => pano.ControlsVisible);
                    }
                }
                else
                {
                    pano.SetPanelVisible(false, 0.25f);
                    yield return host.RunUntil("audit-pano-clean-view", () => !pano.ControlsVisible);
                    yield return AutoVisualStep(16, "audit-16-manual-pano-clean", "Pano 干净观影态", "控制栏隐藏，确认画面与字幕位置。", 1.2f);
                    pano.SetPanelVisible(true, 0.25f);
                    yield return host.RunUntil("audit-pano-controls-back", () => pano.ControlsVisible);
                }
                if (finishRequested) yield break;

                // Step 17: Clean exit back to catalog
                hud?.SetVisible(false);
                host.AcquireReplayInput(false, false);
                yield return host.RunClick(pano.backButton, "audit-pano-exit");
                yield return host.RunUntil("audit-final-catalog", () =>
                    !player.IsPanoMode.Value && !player.HasFrame &&
                    vm.CurrentView.Value?.ViewType == ViewModel.PlayerViewType.Search &&
                    home.Presentation.State == CatalogPlaybackTransition.Phase.Library, 15f);
                hud?.SetVisible(true);
                yield return AutoVisualStep(17, "audit-17-final-catalog", "全部巡检完成 · 已回到大厅",
                    "退出全景干净无残留，正在导出头显截图、90Hz 帧率与日志报告…", 1.2f);

                host.LogStep("audit-complete", new
                {
                    mode = semiAuto ? "guided" : "auto",
                    flaggedIssues = flagCounter,
                    endedEarly = finishRequested,
                    finalRoute = vm.CurrentView.Value?.ViewType.ToString(),
                    finalScale = host.Placement.panel.localScale.x,
                    finalDistance = Vector3.Distance(host.Eye.position, host.Placement.panel.position)
                });
            }
            finally
            {
                host.ReleaseReplayInput();
                if (hud) UnityEngine.Object.Destroy(hud.gameObject);
            }
        }

        void OnPrimaryClicked()
        {
            if (currentStepIsManual)
                advanceRequested = true;
            else
                paused = !paused;
        }

        bool currentStepIsManual;

        IEnumerator CheckAndProcessFlag()
        {
            if (!flagRequested) yield break;
            flagRequested = false;
            flagCounter++;
            string issueName = $"issue-{flagCounter:D2}-{currentStepId}";
            hud?.FlashFlagged(flagCounter);
            host.LogStep("audit-flagged-issue", new
            {
                issueIndex = flagCounter,
                checkpoint = issueName,
                stepId = currentStepId,
                stepTitle = currentStepTitle,
                panelScale = host.Placement && host.Placement.panel ? host.Placement.panel.localScale.x : 0f,
                panelDistance = host.Eye && host.Placement && host.Placement.panel
                    ? Vector3.Distance(host.Eye.position, host.Placement.panel.position) : 0f,
                inPano = player && player.IsPanoMode.Value
            });
            yield return host.RunCapture(issueName);
        }

        IEnumerator AutoVisualStep(int stepNum, string stepId, string title, string desc, float androidDwell)
        {
            currentStepIsManual = false;
            currentStepId = stepId;
            currentStepTitle = title;
            hud?.SetStep(stepNum, GuidedTotalSteps, manual: false, paused: false, title, desc, "自动巡检中（随时可点「暂停查看」或「标个问题」）");

            // During dwell on Quest 3, release ReplayInput so the user can freely point at HUD buttons (Pause / Flag Issue)!
            if (IsLiveQuest)
            {
                host.ReleaseReplayInput();
                float remaining = androidDwell;
                bool captured = false;
                while ((remaining > 0f || paused || (hud && hud.IsHovered)) && !finishRequested)
                {
                    yield return CheckAndProcessFlag();
                    if (!captured && remaining <= androidDwell * 0.5f)
                    {
                        captured = true;
                        yield return host.RunCapture(stepId);
                    }
                    bool hudHovered = hud && hud.IsHovered;
                    hud?.SetStep(stepNum, GuidedTotalSteps, manual: false, paused: paused, title, desc,
                        paused ? "已暂停 — 仔细观察画面，可点「标个问题」或「继续巡检」"
                               : (hudHovered ? "指针已停在浮窗上 — 计时已暂停，放心点击按钮"
                                             : $"自动展示中（{Mathf.Max(0f, remaining):F1}s 后继续）"));
                    if (!paused && !hudHovered) remaining -= Time.unscaledDeltaTime;
                    yield return null;
                }
                if (!captured && !finishRequested) yield return host.RunCapture(stepId);
                yield return CheckAndProcessFlag();
            }
            else
            {
                yield return host.RunFrames(3);
                yield return host.RunCapture(stepId);
            }
        }

        IEnumerator ManualStep(int stepNum, string stepId, string title, string desc, Func<IEnumerator> waitAction)
        {
            currentStepIsManual = true;
            currentStepId = stepId;
            currentStepTitle = title;
            advanceRequested = false;
            paused = false;
            // Hand 100% control of real Quest 3 controllers and hand tracking back to the user!
            host.ReleaseReplayInput();
            hud?.SetStep(stepNum, GuidedTotalSteps, manual: true, paused: false, title, desc, "等待你操作（也可直接点「下一步」跳过）");
            yield return waitAction();
            yield return CheckAndProcessFlag();
            if (!finishRequested) yield return host.RunCapture(stepId);
            advanceRequested = false;
        }

        IEnumerator WaitHeadSettled(float maxWaitSeconds)
        {
            if (!host.Eye) yield break;
            float deadline = Time.realtimeSinceStartup + maxWaitSeconds;
            float calmFor = 0f;
            Quaternion prev = host.Eye.rotation;
            while (Time.realtimeSinceStartup < deadline && !finishRequested)
            {
                float dt = Mathf.Max(Time.unscaledDeltaTime, 1e-4f);
                float degPerSec = Quaternion.Angle(prev, host.Eye.rotation) / dt;
                prev = host.Eye.rotation;
                if (degPerSec < 25f)
                {
                    calmFor += dt;
                    if (calmFor >= 0.25f) yield break;
                }
                else calmFor = 0f;
                yield return null;
            }
        }

        IEnumerator WaitHeadTurn(float targetDeg, Transform panel)
        {
            Vector3 startFwd = Vector3.ProjectOnPlane(host.Eye.forward, Vector3.up).normalized;
            if (startFwd.sqrMagnitude < 1e-4f) startFwd = Vector3.forward;
            Vector3 startPanelPos = panel.position;
            float maxAngle = 0f;
            float maxDrift = 0f;
            bool recenteredDuringCheck = false;
            void OnRecenter() { recenteredDuringCheck = true; }
            if (OVRManager.display != null) OVRManager.display.RecenteredPose += OnRecenter;
            try
            {
                while (!advanceRequested && !finishRequested)
                {
                    yield return CheckAndProcessFlag();
                    if (recenteredDuringCheck)
                    {
                        recenteredDuringCheck = false;
                        yield return host.RunFrames(2);
                        startPanelPos = panel.position;
                        startFwd = Vector3.ProjectOnPlane(host.Eye.forward, Vector3.up).normalized;
                        if (startFwd.sqrMagnitude < 1e-4f) startFwd = Vector3.forward;
                    }
                    Vector3 curFwd = Vector3.ProjectOnPlane(host.Eye.forward, Vector3.up).normalized;
                    float angle = curFwd.sqrMagnitude > 1e-4f ? Vector3.Angle(startFwd, curFwd) : 0f;
                    maxAngle = Mathf.Max(maxAngle, angle);
                    if (!CommonData.IsPanelGrabActive)
                        maxDrift = Mathf.Max(maxDrift, Vector3.Distance(startPanelPos, panel.position));
                    else
                        startPanelPos = panel.position;
                    hud?.SetLiveStatus($"当前转头 {angle:F0}°（最大 {maxAngle:F0}° / 目标 {targetDeg:F0}°）· 面板漂移 {maxDrift * 1000f:F1}mm");
                    if (maxAngle >= targetDeg)
                    {
                        hud?.SetLiveStatus($"已完成转头验证（最大 {maxAngle:F0}° · 面板漂移 {maxDrift * 1000f:F1}mm）✓");
                        host.LogStep("audit-manual-head-turn", new { maxAngle, maxDriftMm = maxDrift * 1000f });
                        yield return DwellUnscaled(0.85f);
                        yield break;
                    }
                    yield return null;
                }
                host.LogStep("audit-manual-head-turn", new { maxAngle, maxDriftMm = maxDrift * 1000f, skipped = true });
            }
            finally
            {
                if (OVRManager.display != null) OVRManager.display.RecenteredPose -= OnRecenter;
            }
        }

        IEnumerator WaitManualPanelGrab(Transform panel)
        {
            Vector3 startPos = panel.position;
            bool grabbed = false;
            float movedDist = 0f;
            while (!advanceRequested && !finishRequested)
            {
                yield return CheckAndProcessFlag();
                if (CommonData.IsPanelGrabActive) grabbed = true;
                movedDist = Mathf.Max(movedDist, Vector3.Distance(startPos, panel.position));
                hud?.SetLiveStatus(grabbed
                    ? (CommonData.IsPanelGrabActive ? $"正在拖动面板（已移动 {movedDist * 100f:F0}cm）— 松手即可完成" : $"已松手（移动 {movedDist * 100f:F0}cm）✓")
                    : "请用右手/左手扳机抓取底部灰色拖拽杆并拖动");
                if (grabbed && !CommonData.IsPanelGrabActive)
                {
                    host.LogStep("audit-manual-drag", new { movedMeters = movedDist, finalDist = Vector3.Distance(host.Eye.position, panel.position) });
                    yield return DwellUnscaled(0.8f);
                    yield break;
                }
                yield return null;
            }
            host.LogStep("audit-manual-drag", new { movedMeters = movedDist, skipped = true });
        }

        IEnumerator WaitManualShrink(Transform panel, float defaultScale)
        {
            float dist = host.Eye ? Vector3.Distance(host.Eye.position, panel.position) : ScreenSpatialLimits.DefaultDistance;
            ScreenSpatialLimits.GetScaleRangeForDistance(dist, out float minAtDist, out _);
            float deltaNeeded = Mathf.Clamp((defaultScale - minAtDist) * 0.45f, 0.02f, 0.05f);
            float targetScale = Mathf.Max(minAtDist + 0.01f, defaultScale - deltaNeeded);
            float minSeen = panel.localScale.x;
            bool hitTarget = false;
            while (!advanceRequested && !finishRequested)
            {
                yield return CheckAndProcessFlag();
                float s = panel.localScale.x;
                minSeen = Mathf.Min(minSeen, s);
                if (s <= targetScale) hitTarget = true;
                hud?.SetLiveStatus($"当前缩放 {s:F2}x（默认 {defaultScale:F2}x · 目标 < {targetScale:F2}x）" +
                    (hitTarget ? (CommonData.IsPanelGrabActive ? " · 已缩小，松手检验不回弹" : " ✓") : ""));
                if (hitTarget && !CommonData.IsPanelGrabActive)
                {
                    yield return DwellUnscaled(0.55f);
                    float settled = panel.localScale.x;
                    hud?.SetLiveStatus($"松手稳定在 {settled:F2}x（最小到达 {minSeen:F2}x）✓");
                    host.LogStep("audit-manual-shrink", new { defaultScale, minSeen, settledScale = settled });
                    yield return DwellUnscaled(0.6f);
                    yield break;
                }
                yield return null;
            }
            host.LogStep("audit-manual-shrink", new { defaultScale, minSeen, skipped = true });
        }

        IEnumerator WaitManualTransport(VideoProgressController transport)
        {
            string startContent = player.currentTrackedContentId;
            bool dragged = false;
            bool switched = false;
            while (!advanceRequested && !finishRequested)
            {
                yield return CheckAndProcessFlag();
                if (transport && transport.isDraggingSlider) dragged = true;
                if (player.currentTrackedContentId != startContent) switched = true;
                hud?.SetLiveStatus($"进度条拖拽：{(dragged ? "已测 ✓" : "待测")}   ·   扳机+摇杆切集：{(switched ? "已测 ✓" : "待测")}（体验完点「下一步」）");
                if (dragged && switched && !(transport && transport.isDraggingSlider))
                {
                    host.LogStep("audit-manual-transport", new { dragged, switched });
                    yield return DwellUnscaled(0.9f);
                    yield break;
                }
                yield return null;
            }
            host.LogStep("audit-manual-transport", new { dragged, switched, manualAdvance = true });
        }

        IEnumerator WaitManualPanoDrag(PanoModeController pano)
        {
            Vector3 startFwd = Vector3.ProjectOnPlane(host.Eye.forward, Vector3.up).normalized;
            if (startFwd.sqrMagnitude < 1e-4f) startFwd = Vector3.forward;
            bool dragged = false;
            float maxAngle = 0f;
            while (!advanceRequested && !finishRequested)
            {
                yield return CheckAndProcessFlag();
                Vector3 curFwd = Vector3.ProjectOnPlane(host.Eye.forward, Vector3.up).normalized;
                if (curFwd.sqrMagnitude > 1e-4f) maxAngle = Mathf.Max(maxAngle, Vector3.Angle(startFwd, curFwd));
                if (pano && pano.IsDraggingPanorama) dragged = true;
                hud?.SetLiveStatus($"环视转头 {maxAngle:F0}°/20°   ·   握把拖视角：{(dragged ? "已触发 ✓" : "按住 Grip 拖动")}");
                if ((dragged && !(pano && pano.IsDraggingPanorama)) || maxAngle >= 35f)
                {
                    host.LogStep("audit-manual-pano-drag", new { dragged, maxAngle });
                    yield return DwellUnscaled(0.8f);
                    yield break;
                }
                yield return null;
            }
            host.LogStep("audit-manual-pano-drag", new { dragged, maxAngle, skipped = true });
        }

        IEnumerator WaitManualPanoHide(PanoModeController pano)
        {
            while (!advanceRequested && !finishRequested)
            {
                yield return CheckAndProcessFlag();
                bool hidden = pano && !pano.ControlsVisible;
                hud?.SetLiveStatus(hidden ? "控制栏已隐藏 ✓ — 请观察字幕是否自然落回下方" : "请按右手 A 键或点击画面空白处隐藏 Pano 控制栏");
                if (hidden)
                {
                    yield return DwellUnscaled(1.6f);
                    host.LogStep("audit-manual-pano-hide", new { hidden = true });
                    yield break;
                }
                yield return null;
            }
            host.LogStep("audit-manual-pano-hide", new { skipped = true });
        }

        IEnumerator DwellUnscaled(float seconds)
        {
            float until = Time.realtimeSinceStartup + seconds;
            while (Time.realtimeSinceStartup < until && !finishRequested)
            {
                yield return CheckAndProcessFlag();
                yield return null;
            }
        }
    }
}
#endif
