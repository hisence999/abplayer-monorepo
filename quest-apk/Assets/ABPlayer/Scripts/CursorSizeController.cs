using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    public class CursorSizeController : UnityEngine.MonoBehaviour
    {
        public UnityEngine.Transform cameraTransform;
        public UnityEngine.Transform cursorTranform;
        public float sizeAtOneMeter = 0.3f;
        public float minSize = 0.02f;
        public float maxSize = 2.0f;

        private void Start()
        {
            if (cameraTransform == null && Camera.main != null)
                cameraTransform = Camera.main.transform;
            if (cursorTranform == null)
                cursorTranform = transform;
        }

        private void LateUpdate()
        {
            if (cameraTransform == null || cursorTranform == null) return;
            float dist = Vector3.Distance(cameraTransform.position, cursorTranform.position);
            float baseSize = sizeAtOneMeter > 0f ? sizeAtOneMeter : 0.3f;
            float minS = minSize > 0f ? minSize : 0.02f;
            float maxS = Mathf.Max(maxSize > 0f ? maxSize : 2.0f, baseSize * ABPlayer.Interaction.ScreenSpatialLimits.MaxDistance);
            float scale = Mathf.Clamp(dist * baseSize, minS, maxS);
            cursorTranform.localScale = new Vector3(scale, scale, scale);
        }
    }
}
