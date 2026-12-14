using UnityEngine;

namespace ABPlayer
{
    /// <summary>
    /// Provides the single frosted-glass visual profile for AB Player.
    /// When headset camera permission is absent, panels automatically render the shader's
    /// dark frosted tint fallback without switching to a separate light theme.
    /// </summary>
    public static class UIThemeManager
    {
        private const string FrostedProfileResourcePath = "uithemes/frostedui";
        private static UIThemeProfile _frostedProfile;

        public static bool IsFrostedTheme => true;

        public static UIThemeProfile CurrentProfile
        {
            get
            {
                if (_frostedProfile == null)
                    _frostedProfile = Resources.Load<UIThemeProfile>(FrostedProfileResourcePath);
                return _frostedProfile;
            }
        }
    }
}
