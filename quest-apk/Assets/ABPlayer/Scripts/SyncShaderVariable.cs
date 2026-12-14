using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    public class SyncShaderVariable : UnityEngine.MonoBehaviour
    {
        public float _Immersive;
        public float _transitionSpeed = 3f;

        private Transform _uiParentTransform;
        private Transform _screenTransform;
        private Material _glowingMeshMaterial;
        private Material _spaitalVideoMaterial;
        private Material _spatialVideoGlowingMaterial;
        private float _currentImmersive;
        private float _currentRelightBlend;
        private bool _controllerDragSuppressImmersive;
        private int _HalfWidthID;
        private int _HalfHeightID;
        private int _UIParentSizeID;
        private int _ImmersiveID;
        private int _SliderValueID;
        private int _RelightBlendID;
        private int _OutwardFeatherModeID;
        private int _OutwardPadMetresID;
        private int _HorizontalDisparityAdjustmentID;
        private float _lastHalfWidth = -1f;
        private float _lastHalfHeight = -1f;
        private float _lastUIParentSize = -1f;
        private float _lastImmersive = -1f;
        private float _lastSliderValue = -1f;
        private float _lastRelightBlend = -1f;
        private float _lastOutwardFeatherMode = -1f;
        private float _lastOutwardPadMetres = -1f;
        private float _lastHorizontalDisparityAdjustment = -1f;

        public float CurrentRelightBlend => _currentRelightBlend;
        public float CurrentImmersive => _currentImmersive;

        private void Start()
        {
            if (_transitionSpeed <= 0f) _transitionSpeed = 3f;
            _uiParentTransform = Relighted.GetUIParentTransform();
            _screenTransform = Relighted.GetScreenTransform();
            _glowingMeshMaterial = Relighted.GetGlowingMeshMaterial();
            _spaitalVideoMaterial = Relighted.GetSpaitalVideoMaterial();
            _spatialVideoGlowingMaterial = Relighted.GetSptialVideoGlowingMaterial();
            CacheShaderPropertyIDs();
        }

        private void CacheShaderPropertyIDs()
        {
            _HalfWidthID = Shader.PropertyToID("_HalfWidth");
            _HalfHeightID = Shader.PropertyToID("_HalfHeight");
            _UIParentSizeID = Shader.PropertyToID("_UIParentSize");
            _ImmersiveID = Shader.PropertyToID("_Immersive");
            _SliderValueID = Shader.PropertyToID("_SliderValue");
            _RelightBlendID = Shader.PropertyToID("_RelightBlend");
            _OutwardFeatherModeID = Shader.PropertyToID("_OutwardFeatherMode");
            _OutwardPadMetresID = Shader.PropertyToID("_OutwardPadMetres");
            _HorizontalDisparityAdjustmentID = Shader.PropertyToID("_HorizontalDisparityAdjustment");
        }

        public void Sync()
        {
            float targetImmersive = _controllerDragSuppressImmersive ? 0f : _Immersive;
            float step = Mathf.Clamp01(Time.deltaTime * _transitionSpeed);
            float diff = targetImmersive - _currentImmersive;
            if (Mathf.Abs(diff) < 0.002f) _currentImmersive = targetImmersive;
            else _currentImmersive += diff * step;

            float targetRelight = Relighted.GetImmersiveRelightMode() ? 1f : 0f;
            float relightDt = Mathf.Min(Time.unscaledDeltaTime, 1f / 20f);
            _currentRelightBlend = Mathf.MoveTowards(_currentRelightBlend, targetRelight, relightDt * 5.5f);

            _screenTransform = Relighted.GetScreenTransform();
            if (_uiParentTransform == null) _uiParentTransform = Relighted.GetUIParentTransform();
            if (_screenTransform == null || _uiParentTransform == null) return;

            Vector3 screenScale = _screenTransform.localScale;
            Vector3 uiScale = _uiParentTransform.localScale;
            SetSpatialVideoGlowingParameters(screenScale.x, screenScale.y, uiScale.x);
        }

        private void SetSpatialVideoGlowingParameters(float screenWidth, float screenHeight, float uiParentSize)
        {
            if (_spatialVideoGlowingMaterial == null)
            {
                _spatialVideoGlowingMaterial = Relighted.GetSptialVideoGlowingMaterial();
                if (_spatialVideoGlowingMaterial == null) return;
            }

            float halfW = screenWidth * 0.5f;
            float halfH = screenHeight * 0.5f;
            const float eps = 0.0001f;

            if (Mathf.Abs(halfW - _lastHalfWidth) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_HalfWidthID, halfW);
                _lastHalfWidth = halfW;
            }
            if (Mathf.Abs(halfH - _lastHalfHeight) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_HalfHeightID, halfH);
                _lastHalfHeight = halfH;
            }
            if (Mathf.Abs(uiParentSize - _lastUIParentSize) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_UIParentSizeID, uiParentSize);
                _lastUIParentSize = uiParentSize;
            }
            if (Mathf.Abs(_currentImmersive - _lastImmersive) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_ImmersiveID, _currentImmersive);
                _lastImmersive = _currentImmersive;
            }

            float extIntensity = Relighted.GetExternalIntensity();
            float p = Mathf.Pow(2.7182818f, (extIntensity - 0.35f) * -8f);
            float sliderVal = ((1f / (p + 1f)) - 0.057324176f) / 0.88535166f;
            if (Mathf.Abs(sliderVal - _lastSliderValue) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_SliderValueID, sliderVal);
                _lastSliderValue = sliderVal;
            }
            if (Mathf.Abs(_currentRelightBlend - _lastRelightBlend) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_RelightBlendID, _currentRelightBlend);
                _lastRelightBlend = _currentRelightBlend;
            }
            float outwardMode = Relighted.ComputeCurrentOutwardPadNorm();
            float outwardPadMetres = outwardMode > 0.5f ? Relighted.OutwardMeanInwardMetres : 0f;
            if (Mathf.Abs(outwardMode - _lastOutwardFeatherMode) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_OutwardFeatherModeID, outwardMode);
                _lastOutwardFeatherMode = outwardMode;
            }
            if (Mathf.Abs(outwardPadMetres - _lastOutwardPadMetres) > eps)
            {
                _spatialVideoGlowingMaterial.SetFloat(_OutwardPadMetresID, outwardPadMetres);
                _lastOutwardPadMetres = outwardPadMetres;
            }
        }

        public void SycHorizontalDisparityAdjustment(float adjustment)
        {
            if (Mathf.Abs(adjustment - _lastHorizontalDisparityAdjustment) <= 0.0001f) return;
            if (_spatialVideoGlowingMaterial != null)
            {
                _spatialVideoGlowingMaterial.SetFloat(_HorizontalDisparityAdjustmentID, adjustment);
                _lastHorizontalDisparityAdjustment = adjustment;
            }
        }

        public void SetControllerDragImmersiveSuppressed(bool suppressed)
        {
            _controllerDragSuppressImmersive = suppressed;
        }
    }
}
