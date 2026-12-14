using System;
using System.Collections.Generic;
using System.Text;
using Oculus.Interaction;
using Oculus.Interaction.Surfaces;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using static ABPlayer.CatalogWidgets;

namespace ABPlayer
{
    /// <summary>
    /// Floating frosted-glass Subtitle control popover (Enable toggle, Resolve / AI Transcribe / Bilingual Translate,
    /// On-device Bilibili Official/AI Track Selector, Stereo Placement: Auto / Fixed Band / In-Picture,
    /// Font Size, Backplate Opacity) using ABPlayer's Quest-safe 3-node Underlay -5 architecture
    /// (isolated captureLayer 13), working in both Flat and Pano modes.
    /// </summary>
    public sealed class PlaybackSubtitlePopup : MonoBehaviour
    {
        static readonly Vector2 DefaultPanelSize = new(660f, 380f);
        const float ExpandedPanelHeight = 438f;
        const float BiliRowShift = 54f;
        const float PadX = 28f;
        const float ControlX = 114f;
        const float ControlWidth = 660f - ControlX - PadX; // 518f

        static readonly string[] PlacementLabels = { "智能立体", "固定字幕带", "片内叠加" };
        static readonly string[] SizeLabels = { "小", "标准", "大" };
        static readonly string[] OpacityLabels = { "浅", "标准", "深" };

        CatalogAppearance cachedStyle;
        TopBarPanelView topBar;
        SubtitleController controller;
        MyVulkanSurfacePlugin player;
        FloatingOverlayHost host;
        RectTransform front;
        Vector2 currentPanelSize = DefaultPanelSize;

        Button toggleButton, resolveButton, transcribeButton, translateButton;
        TMP_Text toggleLabel, transcribeLabel, statusHint;
        RectTransform biliTracksRow, biliTrackPillsHost;
        RectTransform placementRow, sizeRow, opacityRow, bottomDivider;
        readonly List<Button> biliTrackButtons = new();
        string lastBiliTracksSig = "";

        readonly Button[] placementButtons = new Button[3];
        readonly Button[] sizeButtons = new Button[3];
        readonly Button[] opacityButtons = new Button[3];

        public bool IsOpen => host != null && host.IsOpen;
        public bool IsHovered => host != null && host.IsHovered;
        public RectTransform Front => front;
        public BoxCollider HitCollider => host?.HitCollider;

        internal void Initialize(CatalogHomeView catalog, TopBarPanelView owner, SubtitleController subtitleController) =>
            Initialize(catalog ? catalog.Style : CatalogAppearance.Active,
                FloatingOverlayHost.ResolveSharedUiParent(catalog, owner), owner, subtitleController);

        internal void Initialize(CatalogAppearance style, Transform sharedUiParent, TopBarPanelView owner, SubtitleController subtitleController)
        {
            topBar = owner;
            controller = subtitleController;
            player = MyVulkanSurfacePlugin.Instance;
            cachedStyle = style ? style : CatalogAppearance.Active;

            host = new FloatingOverlayHost(
                "Subtitle popup root", "Subtitle popup",
                DefaultPanelSize, new Vector2(DefaultPanelSize.x, ExpandedPanelHeight),
                sortingOrderOffset: 22,
                captureLayer: OverlayCaptureLayers.PlaybackPopover,
                style: cachedStyle,
                sharedUiParent: sharedUiParent,
                owner: topBar);
            front = host.Front;

            BuildBody(cachedStyle);
            if (controller) controller.Changed += RefreshVisuals;
            if (player) player.FormatChanged += RefreshVisuals;
            RefreshVisuals();
        }

        void BuildBody(CatalogAppearance style)
        {
            float w = DefaultPanelSize.x;

            var heading = PanelText(front, "Subtitle heading", "字幕", 22f, style.ink);
            heading.font = style.cardTemplate.Title.font;
            heading.fontStyle = FontStyles.Bold;
            Box(heading.rectTransform, PadX, 22f, 200f, 34f);

            var closeBtn = PillButton(front, "× 关闭", () => { Haptics.Click(); Close(); }, style, false, false, 16.5f);
            closeBtn.name = "关闭";
            Box((RectTransform)closeBtn.transform, w - PadX - 96f, 20f, 96f, 36f);

            var divider = Rect(front, "Header divider");
            Box(divider, PadX, 68f, w - PadX * 2f, 1.5f);
            Surface(divider, new Color(1f, 1f, 1f, .22f), false, null);

            // Row 1: Toggle + Track actions
            float y1 = 84f;
            var trackLbl = PanelText(front, "Track label", "轨道", 17.5f, new Color(1f, 1f, 1f, .92f));
            trackLbl.fontStyle = FontStyles.Bold;
            Box(trackLbl.rectTransform, PadX, y1 + 4f, 76f, 32f);

            toggleButton = PillButton(front, "字幕已开", () => { Haptics.Click(); controller?.SetEnabled(!controller.Enabled); }, style, true, false, 16f);
            toggleButton.name = "字幕开关";
            toggleLabel = toggleButton.GetComponentInChildren<TMP_Text>(true);
            Box((RectTransform)toggleButton.transform, ControlX, y1, 114f, 38f);

            resolveButton = PillButton(front, "刷新字幕", () => { Haptics.Click(); controller?.ResolveNow(silent: false); }, style, false, false, 16f);
            resolveButton.name = "刷新字幕";
            Box((RectTransform)resolveButton.transform, ControlX + 124f, y1, 112f, 38f);

            transcribeButton = PillButton(front, "AI 语音转写", () =>
            {
                if (controller == null) return;
                Haptics.Click();
                if (controller.IsTranscribing) controller.CancelTranscription();
                else controller.StartTranscription();
            }, style, false, false, 16f);
            transcribeButton.name = "AI语音转写";
            transcribeLabel = transcribeButton.GetComponentInChildren<TMP_Text>(true);
            Box((RectTransform)transcribeButton.transform, ControlX + 246f, y1, 146f, 38f);

            translateButton = PillButton(front, "双语翻译", () => { Haptics.Click(); controller?.RequestTranslation("zh-Hans"); }, style, false, false, 16f);
            translateButton.name = "双语翻译";
            Box((RectTransform)translateButton.transform, ControlX + 402f, y1, 116f, 38f);

            // Dynamic Row 1b: On-device Bilibili Official / AI Subtitle Track Selector (shown only when tracks exist)
            biliTracksRow = Rect(front, "Bilibili tracks row");
            Box(biliTracksRow, 0f, 138f, w, 40f);
            var biliLbl = PanelText(biliTracksRow, "Bili track label", "B站字幕", 17.5f, new Color(1f, 1f, 1f, .92f));
            biliLbl.fontStyle = FontStyles.Bold;
            Box(biliLbl.rectTransform, PadX, 4f, 82f, 32f);
            biliTrackPillsHost = Rect(biliTracksRow, "Bili track pills");
            Box(biliTrackPillsHost, ControlX, 0f, ControlWidth, 38f);
            biliTracksRow.gameObject.SetActive(false);

            // Row 2: Stereo placement mode
            placementRow = Rect(front, "Placement row");
            Box(placementRow, 0f, 144f, w, 40f);
            var posLbl = PanelText(placementRow, "Placement label", "立体位置", 17.5f, new Color(1f, 1f, 1f, .92f));
            posLbl.fontStyle = FontStyles.Bold;
            Box(posLbl.rectTransform, PadX, 4f, 82f, 32f);
            for (int i = 0; i < PlacementLabels.Length; i++)
            {
                var mode = (SubtitlePlacementMode)i;
                var btn = PillButton(placementRow, PlacementLabels[i], () => { Haptics.Click(); controller?.SetPlacementMode(mode); }, style, false, false, 16.5f);
                btn.name = PlacementLabels[i];
                Box((RectTransform)btn.transform, ControlX + i * 176f, 0f, 164f, 38f);
                placementButtons[i] = btn;
            }

            // Row 3: Font size
            sizeRow = Rect(front, "Size row");
            Box(sizeRow, 0f, 204f, w, 40f);
            var sizeLbl = PanelText(sizeRow, "Size label", "字号", 17.5f, new Color(1f, 1f, 1f, .92f));
            sizeLbl.fontStyle = FontStyles.Bold;
            Box(sizeLbl.rectTransform, PadX, 4f, 76f, 32f);
            for (int i = 0; i < SizeLabels.Length; i++)
            {
                int tier = i;
                var btn = PillButton(sizeRow, SizeLabels[i], () => { Haptics.Click(); controller?.SetSizeTier(tier); }, style, false, false, 16.5f);
                btn.name = "字号" + SizeLabels[i];
                Box((RectTransform)btn.transform, ControlX + i * 140f, 0f, 128f, 38f);
                sizeButtons[i] = btn;
            }

            // Row 4: Plate opacity
            opacityRow = Rect(front, "Opacity row");
            Box(opacityRow, 0f, 264f, w, 40f);
            var opLbl = PanelText(opacityRow, "Opacity label", "底衬", 17.5f, new Color(1f, 1f, 1f, .92f));
            opLbl.fontStyle = FontStyles.Bold;
            Box(opLbl.rectTransform, PadX, 4f, 76f, 32f);
            for (int i = 0; i < OpacityLabels.Length; i++)
            {
                int tier = i;
                var btn = PillButton(opacityRow, OpacityLabels[i], () => { Haptics.Click(); controller?.SetPlateOpacityTier(tier); }, style, false, false, 16.5f);
                btn.name = "底衬" + OpacityLabels[i];
                Box((RectTransform)btn.transform, ControlX + i * 140f, 0f, 128f, 38f);
                opacityButtons[i] = btn;
            }

            // Bottom status strip
            bottomDivider = Rect(front, "Bottom divider");
            Box(bottomDivider, PadX, 320f, w - PadX * 2f, 1.5f);
            Surface(bottomDivider, new Color(1f, 1f, 1f, .16f), false, null);

            statusHint = PanelText(front, "Subtitle status", "", 15.5f, new Color(1f, 1f, 1f, .86f));
            Box(statusHint.rectTransform, PadX, 332f, w - PadX * 2f, 32f);
        }

        static string FormatBiliTrackCaption(PlaybackSubtitleOption opt)
        {
            if (opt == null) return "字幕";
            string raw = !string.IsNullOrWhiteSpace(opt.Label) ? opt.Label.Trim() : (opt.Language ?? "字幕").Trim();
            if (raw.Length > 7) raw = raw.Substring(0, 7) + "…";
            return raw;
        }

        void RebuildBilibiliTrackPillsIfNeeded(IReadOnlyList<PlaybackSubtitleOption> tracks)
        {
            if (!biliTrackPillsHost || cachedStyle == null) return;
            int count = tracks != null ? Math.Min(tracks.Count, 4) : 0;
            var sb = new StringBuilder();
            for (int i = 0; i < count; i++)
            {
                if (i > 0) sb.Append('|');
                var t = tracks[i];
                sb.Append(t?.Id ?? "").Append(':').Append(t?.Language ?? "").Append(':').Append(t?.Label ?? "");
            }
            string sig = sb.ToString();
            if (sig == lastBiliTracksSig && biliTrackButtons.Count == count)
                return;

            lastBiliTracksSig = sig;
            Clear(biliTrackPillsHost);
            biliTrackButtons.Clear();
            if (count == 0) return;

            const float gap = 8f;
            float pillW = (ControlWidth - gap * (count - 1)) / count;
            float fontSize = count >= 4 ? 14f : 15.5f;
            for (int i = 0; i < count; i++)
            {
                int trackIdx = i;
                string caption = FormatBiliTrackCaption(tracks[i]);
                var btn = PillButton(biliTrackPillsHost, caption, () =>
                {
                    Haptics.Click();
                    controller?.SelectBilibiliTrack(trackIdx);
                }, cachedStyle, false, false, fontSize);
                btn.name = "B站字幕_" + i;
                Box((RectTransform)btn.transform, i * (pillW + gap), 0f, pillW, 38f);
                biliTrackButtons.Add(btn);
            }
        }

        void UpdateDynamicRowLayout(bool showBiliTracks)
        {
            float w = DefaultPanelSize.x;
            float shift = showBiliTracks ? BiliRowShift : 0f;
            if (biliTracksRow) biliTracksRow.gameObject.SetActive(showBiliTracks);
            if (placementRow) Box(placementRow, 0f, 144f + shift, w, 40f);
            if (sizeRow) Box(sizeRow, 0f, 204f + shift, w, 40f);
            if (opacityRow) Box(opacityRow, 0f, 264f + shift, w, 40f);
            if (bottomDivider) Box(bottomDivider, PadX, 320f + shift, w - PadX * 2f, 1.5f);
            if (statusHint) Box(statusHint.rectTransform, PadX, 332f + shift, w - PadX * 2f, 32f);

            float targetH = showBiliTracks ? ExpandedPanelHeight : DefaultPanelSize.y;
            if (!Mathf.Approximately(currentPanelSize.y, targetH))
            {
                currentPanelSize = new Vector2(w, targetH);
                host?.SetSize(currentPanelSize);
                if (IsOpen) host?.PlaceAtAnchor(player);
            }
        }

        public void Open(Transform customAnchor = null, bool placeAbove = false)
        {
            if (host == null) return;
            RefreshVisuals();
            host.Open(this, player, customAnchor, placeAbove);
        }

        public void Close() => host?.Close(this);

        void LateUpdate()
        {
            if (IsOpen) host.PlaceAtAnchor(player);
        }

        internal void RefreshVisuals()
        {
            if (controller == null) return;
            SetPillSelected(toggleButton, controller.Enabled);
            if (toggleLabel) toggleLabel.text = controller.Enabled ? "字幕已开" : "字幕已关";

            bool busyTranscribe = controller.IsTranscribing;
            SetPillSelected(transcribeButton, busyTranscribe);
            if (transcribeLabel) transcribeLabel.text = busyTranscribe ? "取消转写" : "AI 语音转写";

            if (resolveButton) resolveButton.interactable = !controller.IsResolving && controller.CanResolveSubtitles;
            if (transcribeButton) transcribeButton.interactable = controller.CanUseRemoteSubtitles || controller.IsTranscribing;
            string translationHint = controller.TranslationUnavailableReason;
            if (translateButton) translateButton.interactable = translationHint.Length == 0 && !controller.IsTranslating;

            var biliTracks = controller.AvailableBilibiliTracks;
            bool showBiliTracks = biliTracks != null && biliTracks.Count > 0;
            RebuildBilibiliTrackPillsIfNeeded(biliTracks);
            for (int i = 0; i < biliTrackButtons.Count; i++)
            {
                if (biliTrackButtons[i])
                    SetPillSelected(biliTrackButtons[i], i == controller.ActiveBilibiliTrackIndex);
            }
            UpdateDynamicRowLayout(showBiliTracks);

            bool inPano = player && player.IsPanoMode.Value;
            for (int i = 0; i < placementButtons.Length; i++)
            {
                if (placementButtons[i])
                {
                    placementButtons[i].interactable = !inPano;
                    SetPillSelected(placementButtons[i], !inPano && (int)controller.PlacementMode == i);
                }
            }
            for (int i = 0; i < sizeButtons.Length; i++)
                SetPillSelected(sizeButtons[i], controller.SizeTier == i);
            for (int i = 0; i < opacityButtons.Length; i++)
                SetPillSelected(opacityButtons[i], controller.PlateOpacityTier == i);

            if (statusHint)
            {
                string msg = controller.StatusMessage;
                if (translationHint.Length != 0)
                    msg = string.IsNullOrEmpty(msg) ? translationHint : translationHint + " · " + msg;
                statusHint.text = inPano
                    ? (string.IsNullOrEmpty(msg)
                        ? "全景模式：字幕自动随视线水平与仰角避让控制条"
                        : msg + " · 全景自动避让控制条")
                    : msg;
            }
        }

        void OnDestroy()
        {
            if (controller) controller.Changed -= RefreshVisuals;
            if (player) player.FormatChanged -= RefreshVisuals;
            host?.Dispose();
        }
    }
}
