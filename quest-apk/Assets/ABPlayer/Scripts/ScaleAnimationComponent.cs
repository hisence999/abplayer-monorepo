using UnityEngine;

namespace ABPlayer
{
    public class ScaleAnimationComponent : MonoBehaviour
    {
        public Vector3 originalScale;
        public Vector3 pressedScale;
        public float scaleDuration;
        public Transform targetTransform;

        bool _isAnimating;
        float _timer;
        Vector3 _fromScale, _toScale;

        void Start() => ResolveOriginalScale();

        void ResolveOriginalScale()
        {
            if (!targetTransform) targetTransform = transform;
            if (originalScale == Vector3.zero)
                originalScale = targetTransform.localScale == Vector3.zero ? Vector3.one : targetTransform.localScale;
        }

        void OnDisable()
        {
            _isAnimating = false;
            if (targetTransform && originalScale != Vector3.zero) targetTransform.localScale = originalScale;
        }

        void Update()
        {
            if (!_isAnimating || !targetTransform) return;
            _timer += Mathf.Min(Time.unscaledDeltaTime, 0.05f);
            float t = scaleDuration > 0f ? Mathf.Clamp01(_timer / scaleDuration) : 1f;
            targetTransform.localScale = Vector3.Lerp(_fromScale, _toScale, t);
            if (t >= 1f) _isAnimating = false;
        }

        public void ScaleDown()
        {
            ResolveOriginalScale();
            ScaleTo(pressedScale != Vector3.zero ? pressedScale : originalScale * .95f);
        }

        public void ScaleUp()
        {
            ResolveOriginalScale();
            ScaleTo(originalScale);
        }

        public void ScaleTo(Vector3 target)
        {
            ResolveOriginalScale();
            _fromScale = targetTransform.localScale;
            _toScale = target;
            _timer = 0f;
            _isAnimating = true;
        }

        public void ScaleToPressed() => ScaleDown();
        public void ScaleToOriginal() => ScaleUp();
        public void ScaleToTarget(Vector3 targetScale) => ScaleTo(targetScale);
        public void StopAllAnimations() => _isAnimating = false;
    }
}
