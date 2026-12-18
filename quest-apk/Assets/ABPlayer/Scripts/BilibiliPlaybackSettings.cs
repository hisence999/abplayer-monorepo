using UnityEngine;

namespace ABPlayer
{
    public static class BilibiliPlaybackSettings
    {
        const string PreferenceKey = "ABPlayer.Bilibili.OverseasCompatibility";
        static bool previewValue;
        internal static int Revision { get; private set; }

        public static bool OverseasCompatibility
        {
            get => PlayerApp.GetNetworkManager()?.Connections.IsPreview == true
                ? previewValue : PlayerPrefs.GetInt(PreferenceKey, 0) == 1;
            set
            {
                Revision++;
                if (PlayerApp.GetNetworkManager()?.Connections.IsPreview == true)
                {
                    previewValue = value;
                    return;
                }
                PlayerPrefs.SetInt(PreferenceKey, value ? 1 : 0);
                PlayerPrefs.Save();
            }
        }
    }
}
