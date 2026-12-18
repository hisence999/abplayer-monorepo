using System.Collections;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;

namespace ABPlayer
{
    public class MarqueeTextEffect : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler
    {
        public TextMeshProUGUI targetText;
        public float scrollSpeed = 50f;
        public float pauseBeforeReset = .25f;
        public float edgeFadeWidth = 20f;
        readonly TextMarquee marquee = new TextMarquee();

        public void OnPointerEnter(PointerEventData _) =>
            marquee.Begin(this, targetText, targetText ? targetText.rectTransform.parent as RectTransform : null,
                scrollSpeed, pauseBeforeReset, edgeFadeWidth);
        public void OnPointerExit(PointerEventData _) => marquee.End();
        public void ResetImmediate() => marquee.ResetImmediate(targetText);
        void OnDisable() => marquee.End();
        void OnDestroy() => marquee.End();
    }

    // Both the world-space title interactable and list item pointer events animate the authored TMP mesh.
    internal sealed class TextMarquee
    {
        TextMeshProUGUI text;
        MonoBehaviour owner;
        Coroutine animation;
        Vector2 rest, start;
        TextOverflowModes overflow;
        TextAlignmentOptions alignment;
        bool capturedState;
        float cachedScaleRatio = 1f;

        public void Begin(MonoBehaviour host, TextMeshProUGUI label, RectTransform viewport, float speed, float pause, float fade)
        {
            if (animation != null || !label || speed <= 0) return;
            var rect = label.rectTransform;
            var clip = viewport ? viewport : host.transform as RectTransform;
            if (!clip) return;
            float clipWidth = clip.rect.width;
            if (clipWidth <= 1f || label.preferredWidth <= clipWidth + 2f) return;
            label.ForceMeshUpdate(true, false);
            owner = host;
            text = label;
            bool stretched = rect.anchorMin == Vector2.zero && rect.anchorMax == Vector2.one;
            rest = stretched ? Vector2.zero : rect.anchoredPosition;
            rect.anchoredPosition = rest;
            overflow = text.overflowMode;
            alignment = text.alignment;
            capturedState = true;
            var root = clip;
            while (root.parent is RectTransform parent && !parent.GetComponent<Canvas>()) root = parent;
            cachedScaleRatio = Mathf.Abs(root.lossyScale.x) / Mathf.Max(.00001f, Mathf.Abs(clip.lossyScale.x));
            float baseline = Baseline();
            text.overflowMode = TextOverflowModes.Overflow;
            text.horizontalAlignment = HorizontalAlignmentOptions.Left;
            text.ForceMeshUpdate(true, false);
            float afterBaseline = Baseline();
            float yDelta = Mathf.Clamp((baseline - afterBaseline) * rect.localScale.y, -8f, 8f);
            start = rest + Vector2.up * yDelta;
            animation = owner.StartCoroutine(Scroll(clip, speed, pause, fade));
        }

        float Baseline()
        {
            var info = text.textInfo;
            for (int i = 0; i < info.characterCount; i++)
                if (info.characterInfo[i].isVisible) return info.characterInfo[i].baseLine;
            return text.textBounds.center.y;
        }

        IEnumerator Scroll(RectTransform viewport, float speed, float pause, float fade)
        {
            yield return null;
            if (!text || !viewport) { End(); yield break; }
            var rect = text.rectTransform;
            float overflowWidth = Mathf.Max(0f, text.preferredWidth - viewport.rect.width + 24f);
            if (overflowWidth <= 4f) { End(); yield break; }
            float distance = overflowWidth * rect.localScale.x;
            var endPause = new WaitForSecondsRealtime(Mathf.Max(.45f, pause + .5f));
            var startPause = new WaitForSecondsRealtime(Mathf.Max(.35f, pause + .3f));
            while (text && viewport)
            {
                float offset = 0f;
                while (offset < distance)
                {
                    if (!text || !viewport) { End(); yield break; }
                    rect.anchoredPosition = start + Vector2.left * offset;
                    FadeEdges(viewport, fade);
                    yield return null;
                    offset = Mathf.Min(distance, offset + speed * Mathf.Min(Time.unscaledDeltaTime, 0.05f));
                }
                if (!text || !viewport) { End(); yield break; }
                rect.anchoredPosition = start + Vector2.left * distance;
                FadeEdges(viewport, fade);
                yield return endPause;
                if (!text || !viewport) { End(); yield break; }
                rect.anchoredPosition = start;
                FadeEdges(viewport, fade);
                yield return startPause;
            }
        }

        void FadeEdges(RectTransform viewport, float width)
        {
            if (!text || !viewport || width <= 0) return;
            width = Mathf.Min(viewport.rect.width / 4f, width * cachedScaleRatio);
            if (width <= 0) return;
            byte liveAlpha = (byte)Mathf.RoundToInt(Mathf.Clamp01(text.color.a) * 255f);
            var info = text.textInfo;
            var bounds = viewport.rect;
            Matrix4x4 toViewport = viewport.worldToLocalMatrix * text.rectTransform.localToWorldMatrix;
            for (int i = 0; i < info.characterCount; i++)
            {
                var letter = info.characterInfo[i];
                if (!letter.isVisible) continue;
                var mesh = info.meshInfo[letter.materialReferenceIndex];
                if (mesh.colors32 == null || letter.vertexIndex + 3 >= mesh.colors32.Length) continue;
                for (int j = letter.vertexIndex; j < letter.vertexIndex + 4; j++)
                {
                    float x = toViewport.MultiplyPoint3x4(mesh.vertices[j]).x;
                    float t = Mathf.Clamp01(Mathf.Min(x - bounds.xMin, bounds.xMax - x) / width);
                    mesh.colors32[j].a = (byte)Mathf.RoundToInt(liveAlpha * t * t * (3f - 2f * t));
                }
            }
            text.UpdateVertexData(TMP_VertexDataUpdateFlags.Colors32);
        }

        public void End()
        {
            if (animation != null && owner) owner.StopCoroutine(animation);
            animation = null;
            if (text)
            {
                bool stretched = text.rectTransform.anchorMin == Vector2.zero && text.rectTransform.anchorMax == Vector2.one;
                text.rectTransform.anchoredPosition = stretched ? Vector2.zero : rest;
                if (capturedState)
                {
                    text.alignment = alignment;
                    text.overflowMode = overflow;
                    if (text.isActiveAndEnabled) text.ForceMeshUpdate(false, false);
                }
            }
            capturedState = false;
            text = null;
            owner = null;
        }

        public void ResetImmediate(TextMeshProUGUI fallbackTarget)
        {
            if (animation == null && !capturedState)
            {
                if (fallbackTarget)
                {
                    var rt = fallbackTarget.rectTransform;
                    if (rt.anchorMin == Vector2.zero && rt.anchorMax == Vector2.one) rt.anchoredPosition = Vector2.zero;
                }
                return;
            }
            var label = text ? text : fallbackTarget;
            bool willRefreshInEnd = capturedState && text && text == label && text.isActiveAndEnabled;
            End();
            if (!label) return;
            bool stretched = label.rectTransform.anchorMin == Vector2.zero && label.rectTransform.anchorMax == Vector2.one;
            if (stretched) label.rectTransform.anchoredPosition = Vector2.zero;
            if (!willRefreshInEnd && label.isActiveAndEnabled) label.ForceMeshUpdate(false, false);
        }
    }
}
