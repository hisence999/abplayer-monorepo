using System;
using System.Collections.Generic;

namespace ABPlayer
{
    public readonly struct TaskFilterProjection
    {
        public readonly string Source;
        public readonly bool IsPcLocalSource;
        public readonly string State;
        public readonly bool Active;
        public readonly bool Full;
        public readonly bool Retained;
        public readonly string Title;

        public TaskFilterProjection(string source, bool isPcLocalSource, string state, bool active, bool full, bool retained, string title)
        {
            Source = source ?? "";
            IsPcLocalSource = isPcLocalSource;
            State = state ?? "";
            Active = active;
            Full = full;
            Retained = retained;
            Title = title ?? "";
        }
    }

    public static class TaskPlaylistRules
    {
        public const string SingleItemBoundaryHint = "当前列表仅有一个视频";
        public const string FirstItemBoundaryHint = "已是列表第一个视频";
        public const string LastItemBoundaryHint = "已是列表最后一个视频";

        public static bool MatchesStatus(in TaskFilterProjection item, string statusFilter) => statusFilter switch
        {
            "active" => item.Active,
            "rotating" => item.Full && !item.Retained,
            "retained" => item.Full && item.Retained,
            "error" => item.State == "error",
            _ => true
        };

        public static bool MatchesSource(in TaskFilterProjection item, string sourceFilter) => sourceFilter switch
        {
            null or "" or "all" => true,
            "pc_folder" => item.IsPcLocalSource,
            "local" => item.Source == "local" && !item.IsPcLocalSource,
            _ => item.Source == sourceFilter
        };

        public static int SortBucket(string state) => state switch
        {
            "buffering" or "ready_partial" => 0,
            "queued" => 1,
            "error" => 2,
            _ => 3
        };

        public static bool IsPlayable(in TaskFilterProjection item) => item.Full || item.Active;

        public static List<T> FilterAndSort<T>(
            IEnumerable<T> items,
            Func<T, TaskFilterProjection> project,
            string statusFilter,
            string sourceFilter)
        {
            var matched = new List<(T item, TaskFilterProjection p)>();
            if (items != null && project != null)
            {
                foreach (var item in items)
                {
                    if (item == null) continue;
                    var p = project(item);
                    if (MatchesStatus(p, statusFilter) && MatchesSource(p, sourceFilter))
                        matched.Add((item, p));
                }
            }
            matched.Sort((a, b) =>
            {
                int bucket = SortBucket(a.p.State).CompareTo(SortBucket(b.p.State));
                if (bucket != 0) return bucket;
                int ret = b.p.Retained.CompareTo(a.p.Retained);
                if (ret != 0) return ret;
                return StringComparer.CurrentCulture.Compare(a.p.Title, b.p.Title);
            });
            var result = new List<T>(matched.Count);
            for (int i = 0; i < matched.Count; i++)
                result.Add(matched[i].item);
            return result;
        }

        public static List<TMedia> BuildVisiblePlayablePlaylist<TJob, TMedia>(
            IReadOnlyList<TJob> visibleSortedJobs,
            Func<TJob, TaskFilterProjection> project,
            Func<TJob, TMedia> selectMedia)
            where TMedia : class
        {
            var result = new List<TMedia>();
            if (visibleSortedJobs == null || project == null || selectMedia == null) return result;
            for (int i = 0; i < visibleSortedJobs.Count; i++)
            {
                var job = visibleSortedJobs[i];
                if (job == null) continue;
                var p = project(job);
                if (!IsPlayable(p)) continue;
                var media = selectMedia(job);
                if (media != null) result.Add(media);
            }
            return result;
        }

        public static bool TryStepIndex(int count, int currentIndex, int direction, out int nextIndex, out string boundaryHint)
        {
            nextIndex = -1;
            boundaryHint = null;
            if (direction == 0) return false;
            if (count <= 1 || currentIndex < 0)
            {
                boundaryHint = SingleItemBoundaryHint;
                return false;
            }
            int step = direction > 0 ? 1 : -1;
            int candidate = currentIndex + step;
            if (candidate < 0)
            {
                boundaryHint = FirstItemBoundaryHint;
                return false;
            }
            if (candidate >= count)
            {
                boundaryHint = LastItemBoundaryHint;
                return false;
            }
            nextIndex = candidate;
            return true;
        }
    }
}
