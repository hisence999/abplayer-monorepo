using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    public class LocalPositionAnimationComponent : UnityEngine.MonoBehaviour
    {
        public float xAxisOffset;
        public float moveDuration;
        public UnityEngine.Transform targetTransform;

            [System.NonSerialized] private Vector3 _basePosition;
            [System.NonSerialized] private bool _baseCaptured;
            [System.NonSerialized] private bool _isAnimating;
            [System.NonSerialized] private float _timer;
            [System.NonSerialized] private Vector3 _fromPos;
            [System.NonSerialized] private Vector3 _toPos;
            private bool visualOnly;

            internal void AnimateCanvas(Canvas canvas)
            {
                if (!canvas || canvas.transform.parent != targetTransform) return;
                // The interaction surface stays anchored while the authored bar travels across it.
                targetTransform = canvas.transform;
                _basePosition = targetTransform.localPosition;
                _baseCaptured = visualOnly = true;
            }

            private void Start()
            {
                if (targetTransform == null) targetTransform = transform;
                if (!_baseCaptured) SetBasePositionToCurrent();
            }

            private void OnDisable() => _isAnimating = false;

            private void Update()
            {
                if (!_isAnimating || targetTransform == null) return;
                _timer += Mathf.Min(Time.unscaledDeltaTime, 0.05f);
                float t = moveDuration > 0f ? Mathf.Clamp01(_timer / moveDuration) : 1f;
                targetTransform.localPosition = Vector3.Lerp(_fromPos, _toPos, t);
                if (t >= 1f) _isAnimating = false;
            }

            public void MoveToOriginal()
            {
                if (targetTransform == null) targetTransform = transform;
                if (!_baseCaptured) { _basePosition = targetTransform.localPosition; _baseCaptured = true; }
                MoveToPosition(_basePosition);
            }

            public void MoveRight()
            {
                MoveByXOffset(Mathf.Abs(xAxisOffset));
            }

            public void MoveLeft()
            {
                MoveByXOffset(-Mathf.Abs(xAxisOffset));
            }

            public void MoveByXOffset(float dx, bool instant = false)
            {
                if (targetTransform == null) targetTransform = transform;
                if (!_baseCaptured) { _basePosition = targetTransform.localPosition; _baseCaptured = true; }
                var target = _basePosition + Vector3.right * dx;
                if (instant)
                {
                    _isAnimating = false;
                    targetTransform.localPosition = target;
                }
                else MoveToPosition(target);
            }

            public void MoveToPosition(Vector3 targetPos)
            {
                if (targetTransform == null) targetTransform = transform;
                _fromPos = targetTransform.localPosition;
                _toPos = targetPos;
                _timer = 0f;
                _isAnimating = true;
            }

            public void MoveToOffset(float xOffset)
            {
                MoveByXOffset(xOffset);
            }

            public void SetBasePositionToCurrent()
            {
                if (visualOnly) return;
                if (targetTransform == null) targetTransform = transform;
                if (targetTransform != null)
                {
                    _basePosition = targetTransform.localPosition;
                    _baseCaptured = true;
                }
            }

            public void StopAllAnimations()
            {
                _isAnimating = false;
            }
    }
}
