using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    public class CirculatingIcon : UnityEngine.MonoBehaviour
    {
        float elapsed;

        void OnEnable()
        {
            elapsed = 0f;
            transform.localRotation = Quaternion.identity;
        }

        void Update()
        {
            elapsed += Mathf.Min(Time.unscaledDeltaTime, 0.05f);
            while (elapsed >= 0.08f)
            {
                elapsed -= 0.08f;
                transform.Rotate(0f, 0f, -45f);
            }
        }
    }
}
