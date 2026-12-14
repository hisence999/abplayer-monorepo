using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    public class CursorVisualController : UnityEngine.MonoBehaviour
    {
        public enum ControllerType : int
        {
            SizeController = 512,
            PositionController = 2,
        }

        [System.NonSerialized] private Dictionary<UnityEngine.UI.Image, bool> hoveredImages = new Dictionary<UnityEngine.UI.Image, bool>();
        [System.NonSerialized] private Dictionary<UnityEngine.UI.Image, UnityEngine.Coroutine> fadeCoroutines = new Dictionary<UnityEngine.UI.Image, UnityEngine.Coroutine>();
        private static CursorVisualController _instance;
        private static UnityEngine.Transform previousRaycasterCursorVisual;

        public static CursorVisualController Instance
        {
            get
            {
                if (_instance == null)
                {
                    _instance = UnityEngine.Object.FindFirstObjectByType<CursorVisualController>();
                    if (_instance == null && Application.isPlaying)
                    {
                        GameObject go = new GameObject("CursorVisualController");
                        _instance = go.AddComponent<CursorVisualController>();
                        DontDestroyOnLoad(go);
                    }
                }
                return _instance;
            }
        }

        private void Awake()
        {
            if (_instance != null && _instance != this)
            {
                if (Application.isPlaying) Destroy(gameObject);
                return;
            }
            _instance = this;
            if (Application.isPlaying && transform.parent == null)
                DontDestroyOnLoad(gameObject);
        }

        public static void HideCurrentRaycasterCursorVisual()
        {
            if (Instance != null)
                Instance.hideCurrentRaycasterCursorVisual();
            previousRaycasterCursorVisual = ABPlayer.Interaction.CommonData.getCurrentRaycasterCursorVisual();
        }

        public static void ShowCurrentRaycasterCursorVisual()
        {
            if (Instance != null)
                Instance.showCurrentRaycasterCursorVisual();
        }

        public static void FadeInControllerBarImage(UnityEngine.UI.Image image, float startAlpha = 0.4f, float endAlpha = 1.0f, float duration = 0.2f)
        {
            if (Instance != null)
                Instance.SetHovered(image, startAlpha, endAlpha, duration, true);
        }

        public static void FadeOutControllerBarImage(UnityEngine.UI.Image image, float startAlpha = 1.0f, float endAlpha = 0.4f, float duration = 0.2f)
        {
            if (Instance != null)
                Instance.SetHovered(image, startAlpha, endAlpha, duration, false);
        }

        public static void ClearHovered(UnityEngine.UI.Image image, float restingAlpha = 0.4f)
        {
            if (image == null) return;
            if (_instance != null)
                _instance.ClearImageState(image);
            Color c = image.color;
            c.a = restingAlpha;
            image.color = c;
        }

        private void hideCurrentRaycasterCursorVisual()
        {
            Transform cursor = ABPlayer.Interaction.CommonData.getCurrentRaycasterCursorVisual();
            if (cursor != null && cursor.gameObject != null)
                cursor.gameObject.SetActive(false);
        }

        private void showCurrentRaycasterCursorVisual()
        {
            if (previousRaycasterCursorVisual != null && previousRaycasterCursorVisual.gameObject != null)
                previousRaycasterCursorVisual.gameObject.SetActive(true);
            previousRaycasterCursorVisual = null;
        }

        private void ClearImageState(UnityEngine.UI.Image image)
        {
            if (fadeCoroutines.TryGetValue(image, out Coroutine running) && running != null)
                StopCoroutine(running);
            fadeCoroutines.Remove(image);
            hoveredImages.Remove(image);
        }

        public void fadeIn(UnityEngine.UI.Image image, float startAlpha, float endAlpha, float duration)
        {
            SetHovered(image, startAlpha, endAlpha, duration, true);
        }

        public void fadeOut(UnityEngine.UI.Image image, float startAlpha, float endAlpha, float duration)
        {
            SetHovered(image, startAlpha, endAlpha, duration, false);
        }

        public void SetHovered(UnityEngine.UI.Image image, float startAlpha, float endAlpha, float duration, bool isHovered)
        {
            if (image == null) return;
            if (hoveredImages.Count > 16) PruneDestroyedImages();
            if (hoveredImages.TryGetValue(image, out bool current) && current == isHovered)
                return;

            hoveredImages[image] = isHovered;
            if (fadeCoroutines.TryGetValue(image, out Coroutine running) && running != null)
                StopCoroutine(running);

            if (gameObject.activeInHierarchy && Application.isPlaying && duration > 0f)
            {
                float currentAlpha = image.color.a;
                fadeCoroutines[image] = StartCoroutine(FadeCoroutine(image, currentAlpha, endAlpha, duration));
            }
            else
            {
                SetAlpha(image, endAlpha);
            }
        }

        private void PruneDestroyedImages()
        {
            var dead = new List<UnityEngine.UI.Image>();
            foreach (var key in hoveredImages.Keys)
                if (key == null) dead.Add(key);
            foreach (var key in dead)
            {
                hoveredImages.Remove(key);
                fadeCoroutines.Remove(key);
            }
        }

        private System.Collections.IEnumerator FadeCoroutine(UnityEngine.UI.Image image, float startAlpha, float endAlpha, float duration)
        {
            if (image == null) yield break;
            float elapsed = 0f;
            while (elapsed < duration && image != null)
            {
                elapsed += Time.unscaledDeltaTime;
                float t = duration > 0f ? Mathf.Clamp01(elapsed / duration) : 1f;
                SetAlpha(image, Mathf.Lerp(startAlpha, endAlpha, t));
                yield return null;
            }
            if (image != null)
                SetAlpha(image, endAlpha);
        }

        private void SetAlpha(UnityEngine.UI.Image image, float alpha)
        {
            if (image == null) return;
            Color c = image.color;
            c.a = Mathf.Clamp01(alpha);
            image.color = c;
        }
    }
}
