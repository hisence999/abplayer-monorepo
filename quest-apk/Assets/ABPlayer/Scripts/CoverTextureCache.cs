using System.Collections;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.UI;

namespace ABPlayer
{
    public sealed class CoverTextureCache
    {
        const int Limit = 96;
        const int MaxConcurrentLoads = 6;
        const float FailureRetryDelaySeconds = 60f;
        readonly NetworkManager network;
        readonly Dictionary<string, Texture2D> textures = new();
        readonly Dictionary<string, LinkedListNode<string>> order = new();
        readonly LinkedList<string> recent = new();
        readonly Dictionary<RawImage, string> targets = new();
        readonly Dictionary<RawImage, Texture2D> placeholders = new();
        readonly HashSet<string> loading = new();
        readonly Queue<string> queue = new();
        readonly Dictionary<string, float> failedUntil = new();
        readonly List<RawImage> deadTargets = new();
        int generation, activeLoads, bindCounter;
        public int EvictionEpoch { get; private set; }

        public CoverTextureCache(NetworkManager owner) { network = owner; }

        public Texture2D Get(string url)
        {
            if (string.IsNullOrEmpty(url) || !textures.TryGetValue(url, out var image)) return null;
            if (!image)
            {
                textures.Remove(url);
                if (order.TryGetValue(url, out var deadNode)) { recent.Remove(deadNode); order.Remove(url); }
                return null;
            }
            recent.Remove(order[url]);
            recent.AddFirst(order[url]);
            return image;
        }

        public void Unbind(RawImage target)
        {
            if (target != null)
            {
                targets.Remove(target);
                placeholders.Remove(target);
            }
        }

        internal void UnbindTree(Transform root)
        {
            if (!root) return;
            deadTargets.Clear();
            foreach (var pair in targets)
                if (!pair.Key || pair.Key.transform.IsChildOf(root)) deadTargets.Add(pair.Key);
            foreach (var target in deadTargets)
            {
                if (target) target.texture = null;
                targets.Remove(target);
                placeholders.Remove(target);
            }
            deadTargets.Clear();
        }

        internal bool HasDemand(string url)
        {
            foreach (var pair in targets)
                if (pair.Value == url && pair.Key && pair.Key.isActiveAndEnabled) return true;
            return false;
        }

        static bool IsBilibiliImageHost(string url)
        {
            if (!System.Uri.TryCreate(url, System.UriKind.Absolute, out var uri)) return false;
            string host = (uri.Host ?? "").ToLowerInvariant();
            return host == "hdslb.com" || host.EndsWith(".hdslb.com", System.StringComparison.Ordinal) ||
                   host == "bilibili.com" || host.EndsWith(".bilibili.com", System.StringComparison.Ordinal);
        }

        public void Bind(RawImage target, string url, Texture2D placeholder)
        {
            if (!target) return;
            url = BilibiliClient.NormalizeImageUrl(url);
            if (++bindCounter >= 32 || targets.Count > 128)
            {
                bindCounter = 0;
                PruneDeadTargets();
            }
            targets[target] = url ?? "";
            if (placeholder) placeholders[target] = placeholder;
            else placeholders.Remove(target);
            var image = Get(url);
            Set(target, image ? image : placeholder ? placeholder : Texture2D.grayTexture);
            if (!image && !string.IsNullOrEmpty(url) && Application.isPlaying && network && network.isActiveAndEnabled)
            {
                if (failedUntil.TryGetValue(url, out float retryAt) && Time.unscaledTime < retryAt) return;
                if (loading.Add(url))
                {
                    queue.Enqueue(url);
                    PumpQueue();
                }
            }
        }

        void PruneDeadTargets()
        {
            deadTargets.Clear();
            foreach (var pair in targets)
                if (!pair.Key) deadTargets.Add(pair.Key);
            for (int i = 0; i < deadTargets.Count; i++)
            {
                targets.Remove(deadTargets[i]);
                placeholders.Remove(deadTargets[i]);
            }
            deadTargets.Clear();
        }

        void RestorePlaceholder(RawImage target)
        {
            if (!target) return;
            placeholders.TryGetValue(target, out var ph);
            Set(target, ph ? ph : Texture2D.grayTexture);
        }

        void PumpQueue()
        {
            if (!network || !network.isActiveAndEnabled) return;
            while (activeLoads < MaxConcurrentLoads && queue.Count > 0)
            {
                string nextUrl = queue.Dequeue();
                // A queued URL may outlive its drawer, filter or recycled card. Other visible
                // consumers can still share the download; otherwise release the dedup slot.
                if (string.IsNullOrEmpty(nextUrl) || textures.ContainsKey(nextUrl) || !HasDemand(nextUrl))
                {
                    loading.Remove(nextUrl);
                    continue;
                }
                activeLoads++;
                network.StartCoroutine(Load(nextUrl, generation));
            }
        }

        static void Set(RawImage target, Texture texture)
        {
            target.texture = texture;
            if (target.TryGetComponent<AspectRatioFitter>(out var fit) && texture.height > 0)
                fit.aspectRatio = (float)texture.width / texture.height;
            target.GetComponent<AutoRawImageCropper>()?.UpdateCrop();
            target.GetComponent<RoundedCoverCropper>()?.Sync();
        }

        IEnumerator Load(string url, int version)
        {
            Texture2D image = null;
            bool ok = false;
            UnityWebRequest request = null;
            try
            {
                var options = DownloadedTextureParams.Default;
                options.readable = false; options.mipmapChain = true;
                request = UnityWebRequestTexture.GetTexture(url, options);
                string token = network.Connections.TokenForRequest(network.avmOrigin, url);
                if (token.Length > 0) { request.redirectLimit = 0; request.SetRequestHeader("X-Access-Token", token); }
                else if (IsBilibiliImageHost(url))
                {
                    request.SetRequestHeader("User-Agent", BilibiliClient.DefaultUserAgent);
                    request.SetRequestHeader("Referer", "https://www.bilibili.com/");
                }
                request.timeout = 10;
            }
            catch (System.Exception)
            {
                request?.Dispose();
                request = null;
            }

            if (request != null)
            {
                try
                {
                    yield return request.SendWebRequest();
                    if (version == generation && request.result == UnityWebRequest.Result.Success)
                    {
                        image = DownloadHandlerTexture.GetContent(request);
                        ok = image != null;
                    }
                }
                finally
                {
                    request.Dispose();
                    if (version == generation)
                    {
                        activeLoads = Mathf.Max(0, activeLoads - 1);
                        loading.Remove(url);
                    }
                }
            }
            else if (version == generation)
            {
                activeLoads = Mathf.Max(0, activeLoads - 1);
                loading.Remove(url);
            }

            if (version != generation)
            {
                if (image) Object.Destroy(image);
                yield break;
            }

            if (!ok)
            {
                failedUntil[url] = Time.unscaledTime + FailureRetryDelaySeconds;
                PumpQueue();
                yield break;
            }

            failedUntil.Remove(url);
            image.filterMode = FilterMode.Trilinear; image.wrapMode = TextureWrapMode.Clamp;
            Texture2D overwrittenTex = null;
            if (textures.TryGetValue(url, out var existingTex) && existingTex != image)
                overwrittenTex = existingTex;
            textures[url] = image;
            if (order.TryGetValue(url, out var existingNode))
                recent.Remove(existingNode);
            order[url] = recent.AddFirst(url);
            deadTargets.Clear();
            foreach (var binding in targets)
            {
                if (!binding.Key) deadTargets.Add(binding.Key);
                else if (binding.Value == url) Set(binding.Key, image);
            }
            for (int i = 0; i < deadTargets.Count; i++)
            {
                targets.Remove(deadTargets[i]);
                placeholders.Remove(deadTargets[i]);
            }
            deadTargets.Clear();
            if (overwrittenTex) Object.Destroy(overwrittenTex);

            bool evictedAny = false;
            for (var node = recent.Last; node != null && textures.Count > Limit;)
            {
                var older = node.Previous;
                string candidateUrl = node.Value;
                if (!HasDemand(candidateUrl))
                {
                    var evictedTex = textures[candidateUrl];
                    foreach (var pair in targets)
                        if (pair.Key && pair.Value == candidateUrl && pair.Key.texture == evictedTex)
                            RestorePlaceholder(pair.Key);
                    Object.Destroy(evictedTex);
                    textures.Remove(candidateUrl);
                    order.Remove(candidateUrl);
                    recent.Remove(node);
                    evictedAny = true;
                }
                node = older;
            }
            if (evictedAny) EvictionEpoch++;
            PumpQueue();
        }

        public void ClearForOrigin(string origin)
        {
            if (string.IsNullOrWhiteSpace(origin)) return;
            string prefix = origin.Trim().TrimEnd('/');
            // Bump generation so any in-flight loads from the cleared origin are discarded on completion.
            generation++;
            activeLoads = 0;
            loading.Clear();
            queue.Clear();

            var toRemove = textures.Keys.Where(u => u.StartsWith(prefix, System.StringComparison.OrdinalIgnoreCase)).ToList();
            for (int i = 0; i < toRemove.Count; i++)
            {
                string url = toRemove[i];
                var tex = textures[url];
                foreach (var pair in targets)
                    if (pair.Key && pair.Value == url && pair.Key.texture == tex)
                        RestorePlaceholder(pair.Key);
                if (tex) Object.Destroy(tex);
                textures.Remove(url);
                if (order.TryGetValue(url, out var node)) { recent.Remove(node); order.Remove(url); }
            }
            var failedKeys = failedUntil.Keys.Where(u => u.StartsWith(prefix, System.StringComparison.OrdinalIgnoreCase)).ToList();
            for (int i = 0; i < failedKeys.Count; i++) failedUntil.Remove(failedKeys[i]);
            EvictionEpoch++;

            // Re-enqueue still-bound targets whose in-flight requests were superseded by generation++,
            // including same-origin covers when the cleared origin is still configured (e.g. token rotation).
            PruneDeadTargets();
            if (Application.isPlaying && network && network.isActiveAndEnabled)
            {
                bool originStillActive =
                    (!string.IsNullOrWhiteSpace(network.avmOrigin) &&
                     string.Equals(network.avmOrigin.Trim().TrimEnd('/'), prefix, System.StringComparison.OrdinalIgnoreCase)) ||
                    (!string.IsNullOrWhiteSpace(network.spatialOrigin) &&
                     string.Equals(network.spatialOrigin.Trim().TrimEnd('/'), prefix, System.StringComparison.OrdinalIgnoreCase));
                foreach (var pair in targets)
                {
                    string u = pair.Value;
                    if (!pair.Key || string.IsNullOrEmpty(u)) continue;
                    if (!originStillActive && u.StartsWith(prefix, System.StringComparison.OrdinalIgnoreCase)) continue;
                    if (textures.ContainsKey(u)) continue;
                    if (failedUntil.TryGetValue(u, out float retryAt) && Time.unscaledTime < retryAt) continue;
                    if (loading.Add(u)) queue.Enqueue(u);
                }
                PumpQueue();
            }
        }

        public void Clear()
        {
            generation++;
            EvictionEpoch++;
            activeLoads = 0;
            foreach (var pair in targets)
                if (pair.Key) RestorePlaceholder(pair.Key);
            foreach (var texture in textures.Values) if (texture) Object.Destroy(texture);
            textures.Clear(); order.Clear(); recent.Clear(); loading.Clear(); queue.Clear(); failedUntil.Clear(); targets.Clear(); placeholders.Clear();
        }
    }
}
