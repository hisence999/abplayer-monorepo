using System;
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using static ABPlayer.CatalogWidgets;

namespace ABPlayer
{
    /// <summary>
    /// Scrollable frosted-glass Multi-P / Episode / File-Part selector popover
    /// using FloatingOverlayHost (Underlay -5, OverlayCaptureLayers.PlaybackPopover,
    /// mutually exclusive with Format / Tone / Subtitle / Danmaku). Works in both Flat and Pano modes.
    /// </summary>
    public sealed class PlaybackPartsPopup : MonoBehaviour
    {
        static readonly Vector2 PanelSize = new(640f, 520f);
        const float PadX = 28f;
        const float HeaderHeight = 76f;
        const float FooterPad = 20f;
        const float RowHeight = 48f;
        const float RowGap = 8f;

        CatalogAppearance cachedStyle;
        MyVulkanSurfacePlugin player;
        VideoPlayerManager manager;
        TopBarPanelView topBar;
        Action<string> feedbackSink;

        FloatingOverlayHost host;
        RectTransform front;
        TMP_Text headingText, countText, emptyHint;
        ScrollRect listScroll;
        RectTransform listContent;

        readonly List<Button> rowButtons = new();
        string lastListSignature = "";
        int lastActiveIndex = -2;

        public bool IsOpen => host != null && host.IsOpen;
        public bool IsHovered => host != null && host.IsHovered;
        public RectTransform Front => front;
        public BoxCollider HitCollider => host?.HitCollider;

        internal void Initialize(CatalogAppearance style, Transform sharedUiParent,
            MyVulkanSurfacePlugin videoPlayer, VideoPlayerManager playerManager,
            TopBarPanelView owner, Action<string> onFeedback = null)
        {
            cachedStyle = style ? style : CatalogAppearance.Active;
            player = videoPlayer;
            manager = playerManager;
            topBar = owner;
            feedbackSink = onFeedback;

            host = new FloatingOverlayHost(
                "Parts popup root", "Parts popup",
                PanelSize, PanelSize,
                sortingOrderOffset: 24,
                captureLayer: OverlayCaptureLayers.PlaybackPopover,
                style: cachedStyle,
                sharedUiParent: sharedUiParent,
                owner: topBar);
            front = host.Front;

            BuildBody(cachedStyle);
            if (manager) manager.PartsChanged += OnPartsChanged;
            RebuildList(force: true);
        }

        void BuildBody(CatalogAppearance style)
        {
            float w = PanelSize.x;
            float h = PanelSize.y;

            headingText = PanelText(front, "Parts heading", "选集与分段", 22f, style.ink);
            headingText.font = style.cardTemplate.Title.font;
            headingText.fontStyle = FontStyles.Bold;
            Box(headingText.rectTransform, PadX, 20f, 220f, 34f);

            countText = PanelText(front, "Parts count", "", 15.5f, style.muted);
            Box(countText.rectTransform, 256f, 25f, 220f, 26f);

            var closeBtn = PillButton(front, "× 关闭", () => { Haptics.Click(); Close(); }, style, false, false, 16.5f);
            closeBtn.name = "关闭";
            Box((RectTransform)closeBtn.transform, w - PadX - 96f, 18f, 96f, 36f);

            var divider = Rect(front, "Header divider");
            Box(divider, PadX, 64f, w - PadX * 2f, 1.5f);
            Surface(divider, new Color(1f, 1f, 1f, .22f), false, null);

            float viewportH = h - HeaderHeight - FooterPad;
            float viewportW = w - PadX * 2f;
            var viewport = Rect(front, "Parts viewport");
            Box(viewport, PadX, HeaderHeight, viewportW, viewportH);
            Surface(viewport, Color.clear, true);
            var mask = viewport.gameObject.AddComponent<RectMask2D>();
            mask.softness = new Vector2Int(0, 10);

            listScroll = viewport.gameObject.AddComponent<ScrollRect>();
            listScroll.horizontal = false;
            listScroll.vertical = true;
            listScroll.viewport = viewport;
            listScroll.movementType = ScrollRect.MovementType.Clamped;
            listScroll.scrollSensitivity = 40f;

            listContent = Rect(viewport, "Parts list");
            Box(listContent, 0f, 0f, viewportW, viewportH);
            listScroll.content = listContent;

            emptyHint = PanelText(viewport, "Empty parts hint", "当前视频仅有一个分段", 17f, style.muted, true);
            Stretch(emptyHint.rectTransform);
            emptyHint.gameObject.SetActive(false);
        }

        void OnPartsChanged()
        {
            if (IsOpen) RebuildList(force: false);
            else lastListSignature = "";
        }

        public void Open(Transform customAnchor = null, bool placeAbove = false)
        {
            if (host == null) return;
            RebuildList(force: false);
            ScrollActiveIntoView();
            host.Open(this, player, customAnchor, placeAbove);
        }

        public void Close() => host?.Close(this);

        void LateUpdate()
        {
            if (IsOpen) host.PlaceAtAnchor(player);
        }

        void RebuildList(bool force)
        {
            if (!listContent || cachedStyle == null) return;
            int count = manager ? manager.PartCount : 0;
            int activeIndex = manager ? manager.SelectedPartIndex : -1;

            var sigSb = new System.Text.StringBuilder();
            sigSb.Append(count).Append(':').Append(activeIndex);
            for (int i = 0; i < count; i++)
            {
                manager.GetPartSummary(i, out string t, out double d);
                sigSb.Append('|').Append(t).Append(':').Append(Mathf.RoundToInt((float)d));
            }
            string sig = sigSb.ToString();
            if (!force && sig == lastListSignature && activeIndex == lastActiveIndex)
                return;

            lastListSignature = sig;
            lastActiveIndex = activeIndex;

            if (countText)
                countText.text = count > 1 ? $"当前第 {Mathf.Clamp(activeIndex + 1, 1, count)} / {count} 集" : "单集视频";

            Clear(listContent);
            rowButtons.Clear();

            if (emptyHint) emptyHint.gameObject.SetActive(count <= 0);
            float contentW = PanelSize.x - PadX * 2f;
            float viewportH = PanelSize.y - HeaderHeight - FooterPad;

            float y = 2f;
            for (int i = 0; i < count; i++)
            {
                int targetIdx = i;
                bool selected = i == activeIndex;
                manager.GetPartSummary(i, out string title, out double durSec);
                string durText = durSec > 0.5 ? VideoProgressController.FormatTimeMs((long)(durSec * 1000d)) : "";

                var rowRect = Rect(listContent, "PartRow_" + (i + 1));
                Box(rowRect, 0f, y, contentW, RowHeight);
                var bg = Surface(rowRect, Color.clear, true, cachedStyle.Pill);
                var btn = AttachButton(rowRect, bg);
                var hover = rowRect.gameObject.AddComponent<ButtonHoverColorEffect>();
                hover.normalColor = new Color(1f, 1f, 1f, .14f);
                hover.hoverColor = new Color(1f, 1f, 1f, .28f);
                hover.selectedColor = new Color(1f, 1f, 1f, .90f);
                hover.fadeDuration = .10f;
                hover.supportSelection = true;
                hover.startSelected = selected;
                hover.SetSelected(selected);
                hover.RefreshVisual();

                Color ink = selected ? new Color32(24, 24, 30, 255) : Color.white;
                Color subInk = selected ? new Color32(50, 50, 62, 230) : cachedStyle.muted;

                float durW = string.IsNullOrEmpty(durText) ? 0f : 84f;
                var titleLbl = PanelText(rowRect, "Title", title, 16.5f, ink, false);
                titleLbl.fontStyle = selected ? FontStyles.Bold : FontStyles.Normal;
                titleLbl.rectTransform.anchorMin = Vector2.zero;
                titleLbl.rectTransform.anchorMax = Vector2.one;
                titleLbl.rectTransform.offsetMin = new Vector2(18f, 0f);
                titleLbl.rectTransform.offsetMax = new Vector2(-(18f + durW), 0f);

                if (!string.IsNullOrEmpty(durText))
                {
                    var durLbl = PanelText(rowRect, "Duration", durText, 15f, subInk, false);
                    durLbl.alignment = TextAlignmentOptions.MidlineRight;
                    durLbl.rectTransform.anchorMin = new Vector2(1f, 0f);
                    durLbl.rectTransform.anchorMax = new Vector2(1f, 1f);
                    durLbl.rectTransform.pivot = new Vector2(1f, 0.5f);
                    durLbl.rectTransform.anchoredPosition = new Vector2(-16f, 0f);
                    durLbl.rectTransform.sizeDelta = new Vector2(durW - 6f, 0f);
                }

                btn.onClick.AddListener(() => SelectPart(targetIdx, title));
                rowButtons.Add(btn);
                y += RowHeight + RowGap;
            }

            float totalH = Mathf.Max(viewportH, y + 4f);
            Box(listContent, 0f, 0f, contentW, totalH);
        }

        void ScrollActiveIntoView()
        {
            if (!listScroll || !listContent) return;
            int count = manager ? manager.PartCount : 0;
            int idx = manager ? manager.SelectedPartIndex : -1;
            if (count <= 1 || idx < 0)
            {
                listScroll.verticalNormalizedPosition = 1f;
                return;
            }
            float viewportH = PanelSize.y - HeaderHeight - FooterPad;
            float contentH = listContent.sizeDelta.y;
            float maxScroll = contentH - viewportH;
            if (maxScroll <= 1f)
            {
                listScroll.verticalNormalizedPosition = 1f;
                return;
            }
            float rowCenterY = idx * (RowHeight + RowGap) + RowHeight * 0.5f;
            float targetTop = Mathf.Clamp(rowCenterY - viewportH * 0.5f, 0f, maxScroll);
            listScroll.verticalNormalizedPosition = 1f - (targetTop / maxScroll);
        }

        void SelectPart(int index, string title)
        {
            if (!manager) return;
            Haptics.Click();
            if (manager.SwitchPart(index))
            {
                feedbackSink?.Invoke($"已切换至 {title}");
            }
            Close();
        }

        void OnDestroy()
        {
            if (manager) manager.PartsChanged -= OnPartsChanged;
            host?.Dispose();
        }
    }
}
