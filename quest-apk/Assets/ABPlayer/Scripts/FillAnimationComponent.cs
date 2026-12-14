using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    public class FillAnimationComponent : UnityEngine.MonoBehaviour
    {
        public float emptyValue;
        public float fullValue;
        public float fillDuration;
        public UnityEngine.UI.Image targetImage;

            [System.NonSerialized] private bool _isAnimating;
            [System.NonSerialized] private float _timer;
            [System.NonSerialized] private float _fromFill;
            [System.NonSerialized] private float _toFill;

            private void Start()
            {
                if (targetImage == null) targetImage = GetComponent<UnityEngine.UI.Image>();
            }

            private void OnDisable() => _isAnimating = false;

            private void Update()
            {
                if (!_isAnimating || targetImage == null) return;
                _timer += Mathf.Min(Time.unscaledDeltaTime, 0.05f);
                float t = fillDuration > 0f ? Mathf.Clamp01(_timer / fillDuration) : 1f;
                targetImage.fillAmount = Mathf.Lerp(_fromFill, _toFill, t);
                if (t >= 1f) _isAnimating = false;
            }

            public void FillIn()
            {
                FillToValue(fullValue);
            }

            public void SetFillInstant(float fill)
            {
                _isAnimating = false;
                if (targetImage) targetImage.fillAmount = Mathf.Clamp01(fill);
            }

            public void FillOut()
            {
                FillToValue(emptyValue);
            }

            public void FillToValue(float targetFill)
            {
                if (targetImage == null) targetImage = GetComponent<UnityEngine.UI.Image>();
                if (targetImage == null) return;
                _fromFill = targetImage.fillAmount;
                _toFill = Mathf.Clamp01(targetFill);
                _timer = 0f;
                _isAnimating = true;
            }

            public void SetHorizontalFillOrigin(UnityEngine.UI.Image.OriginHorizontal origin)
            {
                if (targetImage == null) targetImage = GetComponent<UnityEngine.UI.Image>();
                if (targetImage != null)
                {
                    targetImage.type = UnityEngine.UI.Image.Type.Filled;
                    targetImage.fillMethod = UnityEngine.UI.Image.FillMethod.Horizontal;
                    targetImage.fillOrigin = (int)origin;
                }
            }

            public void SetVerticalFillOrigin(UnityEngine.UI.Image.OriginVertical origin)
            {
                if (targetImage == null) targetImage = GetComponent<UnityEngine.UI.Image>();
                if (targetImage != null)
                {
                    targetImage.type = UnityEngine.UI.Image.Type.Filled;
                    targetImage.fillMethod = UnityEngine.UI.Image.FillMethod.Vertical;
                    targetImage.fillOrigin = (int)origin;
                }
            }

            public void SetRadial360FillOrigin(UnityEngine.UI.Image.Origin360 origin)
            {
                if (targetImage == null) targetImage = GetComponent<UnityEngine.UI.Image>();
                if (targetImage != null)
                {
                    targetImage.type = UnityEngine.UI.Image.Type.Filled;
                    targetImage.fillMethod = UnityEngine.UI.Image.FillMethod.Radial360;
                    targetImage.fillOrigin = (int)origin;
                }
            }

            public void PlayFillAnimation(float startFill, float targetFill)
            {
                if (targetImage == null) targetImage = GetComponent<UnityEngine.UI.Image>();
                if (targetImage == null) return;
                targetImage.fillAmount = Mathf.Clamp01(startFill);
                FillToValue(targetFill);
            }

            public void PlayAnimationToTarget(float targetFill)
            {
                FillToValue(targetFill);
            }

            public void StopAllAnimations()
            {
                _isAnimating = false;
            }
    }
}
