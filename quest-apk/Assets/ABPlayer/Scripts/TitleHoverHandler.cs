using Oculus.Interaction;
using TMPro;
using UnityEngine;

namespace ABPlayer
{
    public class TitleHoverHandler : MonoBehaviour
    {
        public InteractableUnityEventWrapper titleInteractable;
        public TextMeshProUGUI titleText;
        public float scrollSpeed = 40f;
        public float pauseBeforeReset = .5f;
        public float edgeFadeWidth = 20f;
        readonly TextMarquee marquee = new TextMarquee();

        void OnEnable()
        {
            if (!titleInteractable) return;
            titleInteractable.WhenHover.AddListener(Begin);
            titleInteractable.WhenUnhover.AddListener(marquee.End);
        }

        void Begin() => marquee.Begin(this, titleText, transform as RectTransform, scrollSpeed, pauseBeforeReset, edgeFadeWidth);

        void OnDisable()
        {
            if (titleInteractable)
            {
                titleInteractable.WhenHover.RemoveListener(Begin);
                titleInteractable.WhenUnhover.RemoveListener(marquee.End);
            }
            marquee.End();
        }
    }
}
