using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;
namespace ABPlayer
{
    public class LoadingIconDelay
    {
        public const double GracePeriodSeconds = 0.22;
        private double? _showAt;

        public void SetLoading(GameObject loadingIcon, bool isLoading, bool immediate = false)
        {
            if (isLoading)
            {
                if (immediate)
                {
                    _showAt = Time.unscaledTimeAsDouble;
                }
                else if (!_showAt.HasValue)
                {
                    _showAt = Time.unscaledTimeAsDouble + GracePeriodSeconds;
                }
            }
            else
            {
                _showAt = null;
            }
            Refresh(loadingIcon);
        }

        public void Refresh(GameObject loadingIcon)
        {
            bool shouldShow = _showAt.HasValue && Time.unscaledTimeAsDouble >= _showAt.Value;
            if (loadingIcon != null && loadingIcon.activeSelf != shouldShow)
            {
                loadingIcon.SetActive(shouldShow);
            }
        }
    }
}
