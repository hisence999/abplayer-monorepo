using System;
using System.Collections;
using UnityEngine;

namespace ABPlayer
{
    // UI transitions start at the value currently on screen, including when direction reverses.
    internal sealed class Tween
    {
        Coroutine current;
        public void Stop(MonoBehaviour owner)
        {
            if (current != null) owner.StopCoroutine(current);
            current = null;
        }

        public void Play(MonoBehaviour owner, float duration, Action<float> sample)
        {
            Stop(owner);
            if (duration <= 0f || !Application.isPlaying || !owner.isActiveAndEnabled)
            {
                sample(1f);
                return;
            }
            current = owner.StartCoroutine(Run(duration, sample, false));
        }

        public void PlaySmooth(MonoBehaviour owner, float duration, Action<float> sample)
        {
            Stop(owner);
            if (duration <= 0f || !Application.isPlaying || !owner.isActiveAndEnabled)
            {
                sample(1f);
                return;
            }
            current = owner.StartCoroutine(Run(duration, sample, true));
        }

        IEnumerator Run(float duration, Action<float> sample, bool smooth)
        {
            float start = Time.unscaledTime;
            float t;
            do
            {
                t = Mathf.Clamp01((Time.unscaledTime - start) / duration);
                float value = t >= 1f ? 1f : (smooth ? Mathf.Min(Mathf.SmoothStep(0f, 1f, t), 0.999999f) : t);
                sample(value);
                if (t < 1f) yield return null;
            } while (t < 1f);
            current = null;
        }
    }
}
