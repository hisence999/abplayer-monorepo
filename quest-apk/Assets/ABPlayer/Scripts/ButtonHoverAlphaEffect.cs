using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace ABPlayer
{
    public class ButtonHoverAlphaEffect : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler
    {
        public float normalAlpha, hoverAlpha, selectedAlpha, fadeDuration;
        public bool supportSelection, startSelected, enableScaleEffect;
        public Vector3 normalScale, hoverScale;
        public float scaleDuration;
        public bool enableSizeEffect;
        public float hoverSizeIncreasePixels, sizeDuration;

        [System.NonSerialized] public Image buttonImage;
        [System.NonSerialized] public RectTransform rectTransform;
        [System.NonSerialized] public bool isSelected, isHovering;
        readonly Tween fade = new(), scale = new(), size = new();
        Vector2 normalSize;
        float TargetAlpha => supportSelection && isSelected ? selectedAlpha : isHovering ? hoverAlpha : normalAlpha;

        void Awake()
        {
            buttonImage = GetComponent<Image>();
            rectTransform = (RectTransform)transform;
            normalSize = rectTransform.sizeDelta;
            isSelected = supportSelection && startSelected;
        }

        void OnEnable() => RefreshVisual();
        void OnDisable()
        {
            fade.Stop(this);
            scale.Stop(this);
            size.Stop(this);
            isHovering = false;
            if (rectTransform)
            {
                if (enableScaleEffect && normalScale != Vector3.zero) rectTransform.localScale = normalScale;
                if (enableSizeEffect && normalSize.sqrMagnitude > 1e-4f) rectTransform.sizeDelta = normalSize;
            }
        }

        public void OnPointerEnter(PointerEventData _)
        {
            SetHover(true);
            ABPlayer.Haptics.Hover();
        }
        public void OnPointerExit(PointerEventData _) => SetHover(false);

        void UpdateScaleAndSize(bool expand)
        {
            if (!rectTransform) return;
            if (enableScaleEffect)
            {
                Vector3 from = rectTransform.localScale, to = expand ? hoverScale : normalScale;
                scale.Play(this, scaleDuration, t => rectTransform.localScale = Vector3.Lerp(from, to, t));
            }
            if (enableSizeEffect)
            {
                Vector2 from = rectTransform.sizeDelta;
                Vector2 to = normalSize + (expand ? Vector2.one * hoverSizeIncreasePixels : Vector2.zero);
                size.Play(this, sizeDuration, t => rectTransform.sizeDelta = Vector2.Lerp(from, to, t));
            }
        }

        void SetHover(bool hovered)
        {
            isHovering = hovered;
            bool expand = hovered && !(supportSelection && isSelected);
            FadeAlpha();
            UpdateScaleAndSize(expand);
        }

        void SetAlpha(float a)
        {
            if (!buttonImage) return;
            var color = buttonImage.color;
            color.a = a;
            buttonImage.color = color;
        }

        void FadeAlpha()
        {
            if (!buttonImage) return;
            float from = buttonImage.color.a, to = TargetAlpha;
            fade.Play(this, fadeDuration, t => SetAlpha(Mathf.Lerp(from, to, t)));
        }

        public void SetSelected(bool selected)
        {
            supportSelection = true;
            isSelected = selected;
            FadeAlpha();
            UpdateScaleAndSize(isHovering && !isSelected);
        }

        public void SetBaseSize(Vector2 baseSize)
        {
            if (!rectTransform) rectTransform = (RectTransform)transform;
            normalSize = baseSize;
            size.Stop(this);
            rectTransform.sizeDelta = baseSize + (enableSizeEffect && isHovering && !(supportSelection && isSelected)
                ? Vector2.one * hoverSizeIncreasePixels : Vector2.zero);
        }

        public void RefreshVisual()
        {
            if (!buttonImage) return;
            fade.Stop(this);
            SetAlpha(TargetAlpha);
            bool expand = isHovering && !(supportSelection && isSelected);
            if (enableScaleEffect && !expand && normalScale != Vector3.zero) rectTransform.localScale = normalScale;
            if (enableSizeEffect && !expand && normalSize.sqrMagnitude > 1e-4f) rectTransform.sizeDelta = normalSize;
        }
    }
}
