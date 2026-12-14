using System;
using System.Collections.Generic;
using UnityEngine;

namespace ABPlayer
{
    /// <summary>
    /// Active dual-wing live-stream danmaku entry:
    /// <c>Side</c> is <c>0</c> (Left wing) or <c>1</c> (Right wing),
    /// <c>LaneIndex</c> is the target vertical chat row (<c>0</c> = newest bottom row, pushed upward as new entries arrive),
    /// and <c>VisualSlot</c> smoothly steps toward <c>LaneIndex</c> with zero horizontal sliding.
    /// </summary>
    public sealed class ActiveDanmaku
    {
        public long Id;
        public int Mode;
        public int Side;       // 0 = Left wing, 1 = Right wing
        public int LaneIndex;  // 0 = bottom newest slot, 1..LaneCount-1 = older slots, >= LaneCount = exiting top
        public float VisualSlot;
        public float X;
        public float Width;
        public float RawBaseSize = 1f;
        public float FontSize = 1f; // live multiplier = RawBaseSize * engine.FontSizeScale
        public Color32 Color;
        public float Alpha;
        public string Text;
        public float Speed;
        public float AgeSec;
        public float LifetimeSec;
        public float RemainingSec;
        public int SpawnPtsMs;

        public bool IsScroll => Mode == 1 || Mode == 2 || Mode == 3;
        public bool IsBottom => Mode == 4;
        public bool IsTop => Mode == 5;
    }

    /// <summary>
    /// Pure C# dual-wing live-stream danmaku scheduler:
    /// stationary live-chat rows flanking both sides of the screen (no horizontal gliding),
    /// smooth vertical slot stepping, spatial top/bottom feathering, and idle breathing fade-out.
    /// </summary>
    public sealed class DanmakuLayoutEngine
    {
        public const int MinLanes = 1;
        public const int MaxLanes = 12;
        public const int HardMaxActiveItems = 64;

        int laneCount = 5;
        float scrollDurationSec = 5.6f;
        float speedMultiplier = 1.0f;
        float fontSizeScale = 0.74f;
        float opacity = 0.88f;
        int minWeight;
        bool allowTop = true;
        bool allowBottom = true;
        bool allowColor = true;
        bool immersiveQuietMode;
        int maxActiveItems = HardMaxActiveItems;
        float fixedDurationSec = 5.2f;

        readonly List<DanmakuItem> timeline = new();
        readonly HashSet<long> loadedIds = new();
        readonly List<ActiveDanmaku> active = new();
        readonly Stack<ActiveDanmaku> pool = new();
        readonly Dictionary<string, int> recentTextCounts = new(StringComparer.Ordinal);
        readonly Queue<(int ptsMs, string text)> recentTextQueue = new();

        int nextCursor;
        long lastPtsMs = -1L;
        bool hasLastPts;
        int totalDroppedForCollision;
        int nextSideToggle;
        readonly float[] wingCooldownSec = new float[2];
        float idleSinceSpawnSec;
        float breathAlpha = 1f;

        public int LaneCount
        {
            get => laneCount;
            set
            {
                int next = Mathf.Clamp(value, MinLanes, MaxLanes);
                if (laneCount == next) return;
                laneCount = next;
                for (int i = 0; i < active.Count; i++)
                {
                    if (active[i].LaneIndex >= laneCount)
                        active[i].RemainingSec = Mathf.Min(active[i].RemainingSec, 0.22f);
                }
            }
        }

        public float ScrollDurationSec
        {
            get => scrollDurationSec;
            set => scrollDurationSec = Mathf.Clamp(value, 2.5f, 16.0f);
        }

        public float SpeedMultiplier
        {
            get => speedMultiplier;
            set => speedMultiplier = Mathf.Clamp(value, 0.5f, 2.0f);
        }

        public float FontSizeScale
        {
            get => fontSizeScale;
            set
            {
                float clamped = Mathf.Clamp(value, 0.38f, 1.60f);
                if (Mathf.Approximately(fontSizeScale, clamped)) return;
                fontSizeScale = clamped;
                // Immediately rescale all currently visible items on screen (even while paused).
                for (int i = 0; i < active.Count; i++)
                    active[i].FontSize = active[i].RawBaseSize * fontSizeScale;
            }
        }

        public float Opacity
        {
            get => opacity;
            set => opacity = Mathf.Clamp(value, 0.25f, 1.0f);
        }

        public int MinWeight
        {
            get => minWeight;
            set => minWeight = Mathf.Clamp(value, 0, 10);
        }

        public bool AllowTop
        {
            get => allowTop;
            set => allowTop = value;
        }

        public bool AllowBottom
        {
            get => allowBottom;
            set => allowBottom = value;
        }

        public bool AllowColor
        {
            get => allowColor;
            set => allowColor = value;
        }

        public bool ImmersiveQuietMode
        {
            get => immersiveQuietMode;
            set => immersiveQuietMode = value;
        }

        public int MaxActiveItems
        {
            get => maxActiveItems;
            set => maxActiveItems = Mathf.Clamp(value, 2, HardMaxActiveItems);
        }

        public float FixedDurationSec
        {
            get => fixedDurationSec;
            set => fixedDurationSec = Mathf.Clamp(value, 1.5f, 12.0f);
        }

        public float BreathAlpha => breathAlpha;
        public IReadOnlyList<ActiveDanmaku> ActiveItems => active;
        public int LoadedCount => timeline.Count;
        public int ActiveCount => active.Count;
        public int DroppedForCollisionCount => totalDroppedForCollision;

        public void Clear()
        {
            timeline.Clear();
            loadedIds.Clear();
            ClearActive();
            nextCursor = 0;
            lastPtsMs = -1L;
            hasLastPts = false;
            totalDroppedForCollision = 0;
        }

        public void ClearActive()
        {
            for (int i = 0; i < active.Count; i++)
            {
                active[i].Text = null;
                pool.Push(active[i]);
            }
            active.Clear();
            recentTextCounts.Clear();
            recentTextQueue.Clear();
            wingCooldownSec[0] = 0f;
            wingCooldownSec[1] = 0f;
            idleSinceSpawnSec = 0f;
            breathAlpha = 1f;
        }

        public int AddItems(IReadOnlyList<DanmakuItem> items)
        {
            if (items == null || items.Count == 0)
                return 0;

            int added = 0;
            long minAddedProgressMs = long.MaxValue;
            for (int i = 0; i < items.Count; i++)
            {
                var item = items[i];
                if (item == null || string.IsNullOrWhiteSpace(item.Content))
                    continue;
                if (item.Mode < 1 || item.Mode > 5)
                    continue;
                long dedupKey = item.Id != 0L
                    ? item.Id
                    : unchecked(((long)item.ProgressMs << 32) ^ (uint)item.Content.GetHashCode());
                if (!loadedIds.Add(dedupKey))
                    continue;
                timeline.Add(item);
                if (item.ProgressMs < minAddedProgressMs)
                    minAddedProgressMs = item.ProgressMs;
                added++;
            }

            if (added > 0)
            {
                timeline.Sort((a, b) =>
                {
                    int cmp = a.ProgressMs.CompareTo(b.ProgressMs);
                    return cmp != 0 ? cmp : a.Id.CompareTo(b.Id);
                });
                if (hasLastPts)
                {
                    if (minAddedProgressMs <= lastPtsMs)
                    {
                        int backfillMs = (int)Math.Max(0L, lastPtsMs - 4500L);
                        nextCursor = LowerBound(backfillMs);
                    }
                    else
                    {
                        nextCursor = LowerBound((int)Math.Min(int.MaxValue, Math.Max(0L, lastPtsMs + 1L)));
                    }
                }
                else
                {
                    nextCursor = 0;
                }
            }
            return added;
        }

        public IReadOnlyList<ActiveDanmaku> Step(
            long ptsMs,
            float dtSec,
            bool playing,
            float playbackSpeed,
            Func<string, float, float> measureWidth = null)
        {
            if (ptsMs < 0L) ptsMs = 0L;
            bool seekJump = hasLastPts && Math.Abs(ptsMs - lastPtsMs) > 1200L;
            bool allowBackfill = !hasLastPts || seekJump || active.Count == 0;
            if (!hasLastPts || seekJump)
            {
                ClearActive();
                int seedFromMs = (int)Math.Max(0L, ptsMs - 4500L);
                nextCursor = LowerBound(seedFromMs);
                hasLastPts = true;
                lastPtsMs = ptsMs;
            }
            else
            {
                lastPtsMs = ptsMs;
            }

            float effSpeed = Mathf.Clamp(float.IsFinite(playbackSpeed) && playbackSpeed > 0f ? playbackSpeed : 1f, 0.25f, 4f);
            float rawUiDt = dtSec > 0f && float.IsFinite(dtSec) ? Mathf.Min(dtSec, 0.1f) : 0f;
            float effDt = playing ? rawUiDt * effSpeed : 0f;

            wingCooldownSec[0] = Mathf.Max(0f, wingCooldownSec[0] - effDt);
            wingCooldownSec[1] = Mathf.Max(0f, wingCooldownSec[1] - effDt);

            // Expire burst-dedup tracking window (1.8s window).
            while (recentTextQueue.Count > 0 && ptsMs - recentTextQueue.Peek().ptsMs > 1800L)
            {
                var old = recentTextQueue.Dequeue();
                if (recentTextCounts.TryGetValue(old.text, out int c))
                {
                    if (c <= 1) recentTextCounts.Remove(old.text);
                    else recentTextCounts[old.text] = c - 1;
                }
            }

            // Spawn due cues into Left & Right live-chat wings.
            bool spawnedAny = false;
            if (timeline.Count > 0)
            {
                long minValidMs = Math.Max(0L, ptsMs - (allowBackfill ? 4500L : 1400L));
                int maxBurstThisStep = allowBackfill ? (laneCount * 2) : 4;
                int spawnedThisStep = 0;
                while (nextCursor < timeline.Count && timeline[nextCursor].ProgressMs <= ptsMs)
                {
                    var item = timeline[nextCursor++];
                    if (item.ProgressMs < minValidMs)
                        continue;
                    if (spawnedThisStep >= maxBurstThisStep)
                    {
                        totalDroppedForCollision++;
                        continue;
                    }
                    if (TrySpawn(item, (int)ptsMs, allowBackfill, measureWidth))
                    {
                        spawnedThisStep++;
                        spawnedAny = true;
                    }
                }
            }

            // Idle breathing fade: wake up quickly on new waves, breathe out smoothly during quiet gaps.
            if (spawnedAny)
            {
                idleSinceSpawnSec = 0f;
            }
            else if (effDt > 0f)
            {
                idleSinceSpawnSec += effDt;
            }

            float quietHoldSec = immersiveQuietMode ? 2.2f : 3.6f;
            float targetBreath = idleSinceSpawnSec <= quietHoldSec
                ? 1f
                : Mathf.Clamp01(1f - (idleSinceSpawnSec - quietHoldSec) / 1.5f);
            float breathRate = targetBreath > breathAlpha ? 7.5f : 1.8f;
            breathAlpha = rawUiDt > 0f
                ? Mathf.MoveTowards(breathAlpha, targetBreath, rawUiDt * breathRate)
                : targetBreath;

            // Advance vertical slot settle, lifetime, and combined spatial + breathing alpha.
            float slotLerp = rawUiDt > 0f ? (1f - Mathf.Exp(-18f * rawUiDt)) : 1f;
            for (int i = active.Count - 1; i >= 0; i--)
            {
                var a = active[i];
                a.FontSize = a.RawBaseSize * fontSizeScale;
                a.VisualSlot = Mathf.Lerp(a.VisualSlot, a.LaneIndex, slotLerp);
                if (Mathf.Abs(a.VisualSlot - a.LaneIndex) < 0.004f)
                    a.VisualSlot = a.LaneIndex;

                if (effDt > 0f)
                {
                    a.AgeSec += effDt;
                    a.RemainingSec -= effDt;
                    if (a.RemainingSec <= 0f)
                    {
                        RecycleAt(i);
                        continue;
                    }
                }

                float entryAlpha = Mathf.Clamp01((a.AgeSec + 0.04f) / 0.18f);
                float exitAlpha = Mathf.Clamp01(a.RemainingSec / 0.55f);
                // Top spatial soft edge: rows approaching or pushed past the top row feather out smoothly.
                float topFadeStart = Mathf.Max(0.85f, laneCount - 1.05f);
                float topFadeEnd = laneCount + 0.25f;
                float topSpatialAlpha = a.VisualSlot <= topFadeStart
                    ? 1f
                    : Mathf.Clamp01(1f - (a.VisualSlot - topFadeStart) / Mathf.Max(0.25f, topFadeEnd - topFadeStart));

                a.Alpha = opacity * breathAlpha * entryAlpha * exitAlpha * topSpatialAlpha;
                if (a.LaneIndex >= laneCount && a.Alpha <= 0.01f)
                {
                    RecycleAt(i);
                }
            }

            return active;
        }

        bool TrySpawn(DanmakuItem item, int currentPtsMs, bool isBackfill, Func<string, float, float> measureWidth)
        {
            if (item.Weight < minWeight)
                return false;
            if (item.IsTop && !allowTop)
                return false;
            if (item.IsBottom && !allowBottom)
                return false;
            if (item.Id != 0L)
            {
                for (int i = 0; i < active.Count; i++)
                {
                    if (active[i].Id == item.Id)
                        return false;
                }
            }

            recentTextCounts.TryGetValue(item.Content, out int sameRecent);
            int dupLimit = active.Count >= laneCount ? 1 : 2;
            if (sameRecent >= dupLimit)
                return false;

            float elapsedSec = Mathf.Max(0f, (currentPtsMs - item.ProgressMs) * 0.001f);
            float baseLifetime = Mathf.Clamp(scrollDurationSec / speedMultiplier, 2.8f, 9.5f);
            float remainingSec = baseLifetime - elapsedSec;
            if (remainingSec <= 0.35f)
                return false;

            int side = SelectTargetWing(isBackfill);
            if (side < 0)
            {
                totalDroppedForCollision++;
                return false;
            }

            // Push existing items in this wing up by 1 live-chat slot.
            int activeInWing = 0;
            for (int i = 0; i < active.Count; i++)
            {
                var existing = active[i];
                if (existing.Side != side) continue;
                existing.LaneIndex++;
                if (existing.LaneIndex >= laneCount)
                    existing.RemainingSec = Mathf.Min(existing.RemainingSec, 0.22f);
                else
                    activeInWing++;
            }

            // Cap hard pool size by retiring oldest overflow item if needed.
            if (active.Count >= maxActiveItems)
            {
                int oldestIdx = -1;
                float minRem = float.MaxValue;
                for (int i = 0; i < active.Count; i++)
                {
                    if (active[i].RemainingSec < minRem)
                    {
                        minRem = active[i].RemainingSec;
                        oldestIdx = i;
                    }
                }
                if (oldestIdx >= 0) RecycleAt(oldestIdx);
            }

            float rawBase = Mathf.Clamp((item.FontSize > 0 ? item.FontSize : 25f) / 25f, 0.86f, 1.18f);
            float liveSize = rawBase * fontSizeScale;
            float width = measureWidth != null
                ? measureWidth(item.Content, liveSize)
                : EstimateNormalizedWidth(item.Content, liveSize);
            if (!float.IsFinite(width) || width <= 0.005f)
                width = EstimateNormalizedWidth(item.Content, liveSize);

            var node = pool.Count > 0 ? pool.Pop() : new ActiveDanmaku();
            node.Id = item.Id;
            node.Mode = item.Mode;
            node.Side = side;
            node.LaneIndex = 0;
            node.VisualSlot = isBackfill ? 0f : -0.32f;
            node.X = 0f;
            node.Width = Mathf.Clamp(width, 0.04f, 2.0f);
            node.RawBaseSize = rawBase;
            node.FontSize = liveSize;
            node.Color = allowColor ? item.ToColor32(255) : new Color32(255, 255, 255, 255);
            node.Alpha = opacity * breathAlpha;
            node.Text = item.Content;
            node.Speed = 0f;
            node.AgeSec = isBackfill ? Mathf.Max(0.2f, elapsedSec) : 0f;
            node.LifetimeSec = baseLifetime;
            node.RemainingSec = remainingSec;
            node.SpawnPtsMs = currentPtsMs;
            active.Add(node);

            if (!isBackfill)
                wingCooldownSec[side] = Mathf.Clamp(0.14f / speedMultiplier, 0.07f, 0.25f);
            nextSideToggle = 1 - side;

            recentTextQueue.Enqueue((currentPtsMs, item.Content));
            recentTextCounts[item.Content] = sameRecent + 1;
            return true;
        }

        int SelectTargetWing(bool isBackfill)
        {
            int count0 = 0, count1 = 0;
            for (int i = 0; i < active.Count; i++)
            {
                var a = active[i];
                if (a.LaneIndex >= laneCount) continue;
                if (a.Side == 0) count0++;
                else count1++;
            }

            int preferred = count0 < count1 ? 0 : (count1 < count0 ? 1 : nextSideToggle);
            int alternate = 1 - preferred;
            if (isBackfill || wingCooldownSec[preferred] <= 0.001f)
                return preferred;
            if (wingCooldownSec[alternate] <= 0.001f)
                return alternate;
            return -1;
        }

        void RecycleAt(int index)
        {
            var a = active[index];
            a.Text = null;
            active.RemoveAt(index);
            pool.Push(a);
        }

        int LowerBound(int targetMs)
        {
            int lo = 0;
            int hi = timeline.Count;
            while (lo < hi)
            {
                int mid = lo + ((hi - lo) >> 1);
                if (timeline[mid].ProgressMs < targetMs) lo = mid + 1;
                else hi = mid;
            }
            return lo;
        }

        public static float EstimateNormalizedWidth(string text, float fontScale)
        {
            if (string.IsNullOrEmpty(text)) return 0.04f;
            float units = 0f;
            for (int i = 0; i < text.Length; i++)
            {
                char c = text[i];
                units += c <= 0x7F ? 0.56f : 1.0f;
            }
            return Mathf.Clamp(units * 0.075f * fontScale, 0.04f, 2.0f);
        }
    }
}
