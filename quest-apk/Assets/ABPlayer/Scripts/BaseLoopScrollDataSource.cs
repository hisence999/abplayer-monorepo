using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;
using ABPlayer.Models;

namespace ABPlayer
{
    public abstract class BaseLoopScrollDataSource : ABPlayer.LoopScrollPrefabSource, ABPlayer.LoopScrollDataSource
    {
        protected UnityEngine.MonoBehaviour parentView;
        protected UnityEngine.RectTransform contentTemplate;
        protected UnityEngine.Transform parentPool;
        protected readonly System.Collections.Generic.Stack<UnityEngine.Transform> pool = new System.Collections.Generic.Stack<UnityEngine.Transform>();
        internal float TemplateHeight => contentTemplate ? contentTemplate.rect.height : 0f;

        protected BaseLoopScrollDataSource()
        {
        }

        protected BaseLoopScrollDataSource(UnityEngine.MonoBehaviour parentView, UnityEngine.RectTransform contentTemplate, UnityEngine.Transform parentPool)
        {
            this.parentView = parentView;
            this.contentTemplate = contentTemplate;
            this.parentPool = parentPool;
        }

        public virtual UnityEngine.GameObject GetObject(int index)
        {
            while (pool.Count > 0)
            {
                UnityEngine.Transform candidate = pool.Pop();
                if (candidate != null)
                {
                    candidate.gameObject.SetActive(true);
                    return candidate.gameObject;
                }
            }

            if (contentTemplate == null) return null;
            UnityEngine.Transform parent = parentPool != null ? parentPool : contentTemplate.parent;
            UnityEngine.RectTransform instance = UnityEngine.Object.Instantiate(contentTemplate, parent);
            instance.gameObject.SetActive(true);
            return instance.gameObject;
        }

        public virtual void ReturnObject(UnityEngine.Transform trans)
        {
            if (trans == null) return;
            trans.gameObject.SetActive(false);
            trans.SetParent(parentPool ? parentPool : parentView ? parentView.transform : null, false);
            pool.Push(trans);
        }

        public virtual void ProvideData(UnityEngine.Transform transform, int idx)
        {
        }
    }
}
