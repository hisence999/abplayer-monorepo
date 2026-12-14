using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace ABPlayer
{
    public class TextHoverEffect : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler
    {
        public Color normalColor, hoverColor, selectedColor;
        public float fadeDuration;
        public bool supportSelection, startSelected, enableScaleEffect;
        public Vector3 normalScale;
        [System.NonSerialized] public TMP_Text targetText;
        [System.NonSerialized] public bool isHovering, isSelected;
        readonly Tween colorTween = new();
        Color TargetColor => supportSelection && isSelected ? selectedColor : isHovering ? hoverColor : normalColor;

        void Awake()
        {
            targetText = GetComponent<TMP_Text>();
            isSelected = supportSelection && startSelected;
        }

        void OnEnable() => RefreshVisual();
        void OnDisable()
        {
            isHovering = false;
            colorTween.Stop(this);
        }

        public void OnPointerEnter(PointerEventData _) => SetHover(true);
        public void OnPointerExit(PointerEventData _) => SetHover(false);

        void SetHover(bool hovered)
        {
            isHovering = hovered;
            FadeColor();
        }

        void FadeColor()
        {
            if (!targetText) return;
            Color from = targetText.color, to = TargetColor;
            colorTween.Play(this, fadeDuration, t => targetText.color = Color.Lerp(from, to, t));
        }

        public void SetSelected(bool selected)
        {
            supportSelection = true;
            isSelected = selected;
            FadeColor();
        }

        public void RefreshVisual()
        {
            colorTween.Stop(this);
            if (targetText) targetText.color = TargetColor;
        }
    }
}
