using System;
using UnityEngine;
using UnityEngine.UI;
using static ABPlayer.CatalogWidgets;

namespace ABPlayer
{
    internal sealed class PairingPrompt : IDisposable
    {
        readonly FloatingOverlayHost host;
        readonly MonoBehaviour owner;
        readonly Button reject, allow;
        readonly int deliveryId;
        bool allowSelected;
        internal string Decision { get; private set; }

        internal PairingPrompt(MonoBehaviour owner, Transform eye, string text, int deliveryId = 0)
        {
            this.owner = owner;
            this.deliveryId = deliveryId;
            bool confirm = deliveryId != 0;
            var size = confirm ? new Vector2(728, 352) : new Vector2(560, 86);
            var style = CatalogAppearance.Active;
            host = new FloatingOverlayHost("Pairing prompt", "Pairing canvas", size, size, 32,
                OverlayCaptureLayers.Pairing, style, null, null, compositionDepth: -6);
            var panel = host.Front;
            if (confirm)
            {
                var title = PanelText(panel, "Title", "信任这台电脑？", 27, style.ink);
                Box(title.rectTransform, 32, 20, 664, 42);
                var details = PanelText(panel, "Targets", text, 22, style.ink);
                details.textWrappingMode = TMPro.TextWrappingModes.Normal;
                details.enableAutoSizing = true;
                details.fontSizeMin = 15;
                details.fontSizeMax = 22;
                Box(details.rectTransform, 32, 62, 664, 136);
                var notice = PanelText(panel, "Remember", "允许后，同一电脑可再次同步。更改连接设置后会重新询问。", 18, style.muted);
                Box(notice.rectTransform, 32, 205, 664, 42);
                reject = PillButton(panel, "拒绝", () => Decide(false), style, true, fontSize: 22);
                allow = PillButton(panel, "允许同步", () => Decide(true), style, false, fontSize: 22);
                Box((RectTransform)reject.transform, 32, 264, 320, 60);
                Box((RectTransform)allow.transform, 376, 264, 320, 60);
                reject.navigation = allow.navigation = new Navigation { mode = Navigation.Mode.None };
            }
            else
            {
                var message = PanelText(panel, "Message", text, 21, style.ink, true);
                Stretch(message.rectTransform);
                host.HitCollider.enabled = false;
                host.FrontAlpha.blocksRaycasts = false;
            }
            host.Open(owner, MyVulkanSurfacePlugin.Instance, eye);
            host.Root.localScale = Vector3.one;
            host.Root.SetPositionAndRotation(eye.position + eye.forward * 1.05f + eye.up * (confirm ? 0f : .16f), eye.rotation);
            if (confirm)
            {
                SetNativePrompt(deliveryId);
                Debug.Log("[Pairing] confirm_open");
            }
        }

        void Decide(bool accepted)
        {
            if (Decision != null || !host.IsOpen) return;
            Decision = accepted ? "allow" : "rejected";
        }

        internal void HandleKey(string key)
        {
            if (!host.IsOpen || Decision != null || deliveryId == 0 || key == null) return;
            var prefix = deliveryId + ":";
            if (!key.StartsWith(prefix, StringComparison.Ordinal)) return;
            switch (key.Substring(prefix.Length))
            {
                case "left": allowSelected = false; break;
                case "right": allowSelected = true; break;
                case "select": Decide(allowSelected); return;
                case "back": Decide(false); return;
                default: return;
            }
            SetPillSelected(allow, allowSelected);
            SetPillSelected(reject, !allowSelected);
            Debug.Log(allowSelected ? "[Pairing] select_allow" : "[Pairing] select_reject");
        }

        static void SetNativePrompt(int id)
        {
            if (Application.platform != RuntimePlatform.Android) return;
            using var activity = new AndroidJavaClass("com.abplayer.xr.AbPlayerActivity");
            activity.CallStatic("SetPairingPrompt", id);
        }

        public void Dispose()
        {
            if (deliveryId != 0) SetNativePrompt(0);
            host.Close(owner);
            host.Dispose();
        }
    }
}
