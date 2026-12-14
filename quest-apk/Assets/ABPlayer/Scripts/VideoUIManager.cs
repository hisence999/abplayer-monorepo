using System;
using UnityEngine;

namespace ABPlayer
{
    public class VideoUIManager : MonoBehaviour
    {
        public Transform GlowingMesh, LoadingIcon, ScrollableUIRoot;
        readonly LoadingIconDelay loading = new();
        readonly Tween fade = new();
        Renderer screen;
        bool visible, firstFrameShown;
        public float VideoAlpha { get; private set; } = 1f;

        void Update() { if (LoadingIcon) loading.Refresh(LoadingIcon.gameObject); }

        public void SetLoading(bool value, bool immediate = false)
        {
            if (!LoadingIcon) return;
            loading.SetLoading(LoadingIcon.gameObject, value, immediate);
        }

        public void SetVideoContentVisible(bool value)
        {
            if (!screen && Relighted.Instance) screen = Relighted.Instance.screenTransform?.GetComponent<Renderer>();
            var player = MyVulkanSurfacePlugin.Instance;
            if (screen) screen.enabled = value && (player ? player.UsingMeshVideoOutput : Application.platform != RuntimePlatform.Android);
            if (GlowingMesh) GlowingMesh.gameObject.SetActive(value);
            if (visible == value) return;
            visible = value;
            fade.Stop(this);
            if (!value) SetAlpha(0f);
            else
            {
                var presentation=CatalogHomeView.Instance?.Presentation;
                if(presentation && presentation.DrivesVideo)
                {
                    firstFrameShown=true;
                    SetAlpha(presentation.CurrentVideoOpacity());
                    return;
                }
                var duration = firstFrameShown ? .2f : 1f;
                firstFrameShown = true;
                float start = VideoAlpha;
                fade.Play(this, duration, t => SetAlpha(Mathf.Lerp(start, 1f, t)));
            }
        }

        internal void SetHandoffOpacity(float opacity)
        {
            fade.Stop(this);
            SetAlpha(opacity);
        }

        void SetAlpha(float alpha)
        {
            VideoAlpha = Mathf.Clamp01(alpha);
            Relighted.SetVideoSwitchVisualAlpha(VideoAlpha);
        }

    }
}
