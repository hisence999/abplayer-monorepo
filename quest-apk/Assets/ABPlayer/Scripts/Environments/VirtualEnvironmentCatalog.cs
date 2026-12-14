using System;
using System.Collections.Generic;
using UnityEngine;

namespace ABPlayer
{
    [CreateAssetMenu(fileName = "VirtualEnvironmentCatalog", menuName = "ABPlayer/Environments/Environment Catalog")]
    public sealed class VirtualEnvironmentCatalog : ScriptableObject
    {
        public const string ResourcesPath = "Environments/VirtualEnvironmentCatalog";

        public List<VirtualEnvironmentDescriptor> environments = new List<VirtualEnvironmentDescriptor>();

        public VirtualEnvironmentDescriptor FindById(string id)
        {
            if (string.IsNullOrEmpty(id) || environments == null) return null;
            for (int i = 0; i < environments.Count; i++)
            {
                var item = environments[i];
                if (item && string.Equals(item.id, id, StringComparison.OrdinalIgnoreCase))
                    return item;
            }
            return null;
        }

        public VirtualEnvironmentDescriptor GetDefaultPassthrough()
        {
            if (environments != null)
            {
                for (int i = 0; i < environments.Count; i++)
                {
                    var item = environments[i];
                    if (item && item.isPassthrough) return item;
                }
            }
            return VirtualEnvironmentDescriptor.CreateRuntimePassthroughFallback();
        }

        public List<VirtualEnvironmentDescriptor> GetOrderedEntries()
        {
            var list = new List<VirtualEnvironmentDescriptor>();
            if (environments != null)
            {
                for (int i = 0; i < environments.Count; i++)
                    if (environments[i]) list.Add(environments[i]);
            }
            if (list.Count == 0)
                list.Add(VirtualEnvironmentDescriptor.CreateRuntimePassthroughFallback());
            list.Sort((a, b) => a.sortOrder != b.sortOrder
                ? a.sortOrder.CompareTo(b.sortOrder)
                : string.Compare(a.id, b.id, StringComparison.Ordinal));
            return list;
        }

        public static VirtualEnvironmentCatalog LoadOrCreateFallback()
        {
            var loaded = Resources.Load<VirtualEnvironmentCatalog>(ResourcesPath);
            if (loaded) return loaded;
            var fallback = CreateInstance<VirtualEnvironmentCatalog>();
            fallback.hideFlags = HideFlags.DontSave;
            fallback.environments.Add(VirtualEnvironmentDescriptor.CreateRuntimePassthroughFallback());
            return fallback;
        }
    }
}
