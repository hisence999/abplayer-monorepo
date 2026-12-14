using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace ABPlayer
{
    public class ButtonHoverColorEffect : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler
    {
        public Color normalColor, hoverColor, selectedColor;
        public float fadeDuration;
        public bool supportSelection, startSelected, enableScaleEffect;
        public Vector3 normalScale, hoverScale;
        public float scaleDuration;
        [System.NonSerialized] public Image buttonImage;
        [System.NonSerialized] public RectTransform rectTransform;
        [System.NonSerialized] public bool isHovering, isSelected;
        readonly Tween colorTween = new();
        readonly Tween scaleTween = new();
        Color TargetColor => supportSelection && isSelected ? selectedColor : isHovering ? hoverColor : normalColor;

        void Awake()
        {
            buttonImage = GetComponent<Image>();
            rectTransform = (RectTransform)transform;
            isSelected = supportSelection && startSelected;
        }

        void OnEnable() => RefreshVisual();
        void OnDisable()
        {
            isHovering = false;
            colorTween.Stop(this);
            scaleTween.Stop(this);
            if (enableScaleEffect && rectTransform && normalScale != Vector3.zero)
                rectTransform.localScale = normalScale;
        }

        public void OnPointerEnter(PointerEventData _)
        {
            SetHover(true);
            ABPlayer.Haptics.Hover();
        }
        public void OnPointerExit(PointerEventData _) => SetHover(false);

        void UpdateScale(bool expand)
        {
            if (!enableScaleEffect || !rectTransform) return;
            Vector3 from = rectTransform.localScale;
            Vector3 to = expand ? hoverScale : normalScale;
            scaleTween.Play(this, scaleDuration, t => rectTransform.localScale = Vector3.Lerp(from, to, t));
        }

        void SetHover(bool hovered)
        {
            isHovering = hovered;
            FadeColor();
            UpdateScale(hovered && !(supportSelection && isSelected));
        }

        void FadeColor()
        {
            if (!buttonImage) return;
            Color from = buttonImage.color, to = TargetColor;
            colorTween.Play(this, fadeDuration, t => buttonImage.color = Color.Lerp(from, to, t));
        }

        public void SetSelected(bool selected)
        {
            if (supportSelection && isSelected == selected) return;
            supportSelection = true;
            isSelected = selected;
            FadeColor();
            UpdateScale(isHovering && !isSelected);
        }

        public void RefreshVisual()
        {
            colorTween.Stop(this);
            if (buttonImage) buttonImage.color = TargetColor;
            bool expand = isHovering && !(supportSelection && isSelected);
            if (enableScaleEffect && rectTransform && !expand && normalScale != Vector3.zero)
                rectTransform.localScale = normalScale;
        }
    }
}
