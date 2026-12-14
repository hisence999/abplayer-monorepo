using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    [UnityEngine.ExecuteAlways]
    public class AutoRawImageCropper : UnityEngine.MonoBehaviour
    {

            [System.NonSerialized] private UnityEngine.UI.RawImage _rawImage;
            [System.NonSerialized] private UnityEngine.Texture _lastTexture;
            [System.NonSerialized] private UnityEngine.Vector2 _lastRectSize;

            private void OnEnable()
            {
                _lastTexture = null;
                _lastRectSize = UnityEngine.Vector2.zero;
                UpdateCrop();
            }

            private void LateUpdate()
            {
                UpdateCrop();
            }

            public void UpdateCrop()
            {
                if (!enabled) return;
                if (_rawImage == null) _rawImage = GetComponent<UnityEngine.UI.RawImage>();
                if (_rawImage == null || _rawImage.texture == null) return;

                Rect r = _rawImage.rectTransform.rect;
                if (r.width <= 0f || r.height <= 0f) return;

                if (_rawImage.texture == _lastTexture &&
                    Mathf.Approximately(r.width, _lastRectSize.x) &&
                    Mathf.Approximately(r.height, _lastRectSize.y))
                    return;

                float texW = _rawImage.texture.width;
                float texH = _rawImage.texture.height;
                if (texW <= 0f || texH <= 0f) return;

                _lastTexture = _rawImage.texture;
                _lastRectSize = r.size;

                float targetAspect = r.width / r.height;
                float texAspect = texW / texH;
                if (Mathf.Approximately(targetAspect, texAspect))
                {
                    _rawImage.uvRect = new Rect(0f, 0f, 1f, 1f);
                }
                else if (texAspect > targetAspect)
                {
                    float w = targetAspect / texAspect;
                    _rawImage.uvRect = new Rect((1f - w) * 0.5f, 0f, w, 1f);
                }
                else
                {
                    float h = texAspect / targetAspect;
                    _rawImage.uvRect = new Rect(0f, (1f - h) * 0.5f, 1f, h);
                }
            }
    }
}
