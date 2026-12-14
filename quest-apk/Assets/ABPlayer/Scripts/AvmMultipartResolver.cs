using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;
using Newtonsoft.Json.Linq;

namespace ABPlayer
{
    /// <summary>
    /// Matches avm-server multipart.py / avm-quest MovieSegments.kt so multi-copy movies
    /// resolve the exact contiguous playlist served by /api/quest/playback/{id}.
    /// </summary>
    internal static class AvmMultipartResolver
    {
        static readonly Regex SegmentTechTail = new(
            @"(?:[-_.\s]+(?:vr180|vr360|180x180_3dh|180x180|180_lr|lr180|sbs180|tb180|ou180|3dvr|3dh|3dv|fisheye|mkx200|vr|180|360|lr|rl|sbs|tb|ou|uhd|fhd|hq|[2-8]k|\d{3,4}p|\d{2,3}fps|\d{3,5}x\d{3,5}|h\.?26[45]|x26[45]|hevc|avc|restored))+$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);
        static readonly Regex SegmentCodeOnly = new(
            @"^(?:[a-z]{2,6}|\d{1,4}[a-z]{2,6})[-_.\s]?\d{1,5}$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);
        static readonly Regex[] SegmentPatterns =
        {
            new(@"(?<![a-z])[-_.\s]?(?:cd|part|pt|disc|disk|vol|dvd)[-_.\s]?(\d{1,2})$", RegexOptions.IgnoreCase | RegexOptions.Compiled),
            new(@"[-_.\s](\d{1,2})of\d{1,2}$", RegexOptions.IgnoreCase | RegexOptions.Compiled),
            new(@"[-_.\s]r(\d{1,2})$", RegexOptions.IgnoreCase | RegexOptions.Compiled),
            new(@"(?:[-_.\s]|(?<=\d))([a-e])$", RegexOptions.IgnoreCase | RegexOptions.Compiled),
            new(@"[-_](\d{1,2})$", RegexOptions.Compiled),
            new(@"^([a-e]|\d{1,2})$", RegexOptions.IgnoreCase | RegexOptions.Compiled)
        };

        static bool TryMatchSegmentCore(string core, string suffix, out string baseKey, out int number, out string letter)
        {
            baseKey = "";
            number = 0;
            letter = "";
            for (int p = 0; p < SegmentPatterns.Length; p++)
            {
                var m = SegmentPatterns[p].Match(core);
                if (!m.Success) continue;
                if (p == 4 && SegmentCodeOnly.IsMatch(core)) continue;
                string val = m.Groups[1].Value.ToLowerInvariant();
                if (val.Length == 0) continue;
                bool isDigits = val.All(char.IsDigit);
                int num = isDigits ? int.Parse(val, CultureInfo.InvariantCulture) : (val[0] - 'a' + 1);
                string prefix = core.Substring(0, m.Index).TrimEnd('-', '_', '.', ' ');
                if ((prefix.Length > 0 || p == 0 || p == 5) && num >= 1 && num <= 99)
                {
                    baseKey = prefix + suffix;
                    number = num;
                    letter = isDigits ? "" : val;
                    return true;
                }
            }
            return false;
        }

        static bool TrySplitSegment(string stem, out string baseKey, out int number, out string letter)
        {
            baseKey = "";
            number = 0;
            letter = "";
            if (string.IsNullOrEmpty(stem)) return false;
            var tail = SegmentTechTail.Match(stem);
            string core = tail.Success ? stem.Substring(0, tail.Index) : stem;
            string suffix = stem.Substring(core.Length);
            if (TryMatchSegmentCore(core, suffix, out baseKey, out number, out letter))
                return true;
            // Also handle VR180 filenames where part number sits AFTER technical tags (e.g. xxx_VR180_part2, xxx_180_LR_1).
            if (TryMatchSegmentCore(stem, "", out string rawBase, out int rawNum, out string rawLetter))
            {
                var innerTail = SegmentTechTail.Match(rawBase);
                if (innerTail.Success && innerTail.Index > 0)
                {
                    baseKey = rawBase;
                    number = rawNum;
                    letter = rawLetter;
                    return true;
                }
            }
            return false;
        }

        // Drawer choices are independent entry points. Only the selected version's
        // ticket supplies the in-player playlist and determines auto-advance.
        public static (int id, long size, string label)[] DrawerChoices(JArray files)
        {
            if (files == null) return Array.Empty<(int, long, string)>();
            var rows = files.OfType<JObject>().Where(x => !CatalogMedia.Flag(x["missing"]))
                .Select(x => (row: x, id: (int?)x["id"] ?? (int?)x["file_id"] ?? 0))
                .Where(x => x.id > 0).ToList();
            var versions = rows.GroupBy(x => (string)x.row["version_key"] ?? ("file:" + x.id)).ToList();
            var result = new List<(int, long, string)>();
            for (int v = 0; v < versions.Count; v++)
            {
                var group = versions[v].OrderBy(x => (int?)x.row["part_number"] ?? 1).ToList();
                foreach (var (row, id) in group)
                {
                    string resolution = ((string)row["resolution"] ?? "").Trim();
                    string label = versions.Count > 1 ? $"版本 {v+1}" : "";
                    if (resolution.Length > 0) label += " " + resolution;
                    if (group.Count > 1) label += " Part " + ((int?)row["part_number"] ?? 1);
                    result.Add((id, Math.Max(0L, (long?)row["size"] ?? 0), label.Trim()));
                }
            }
            return result.ToArray();
        }

        public static (int id, long size, string filename)[] SelectPlayablePartEntries(JArray files, int preferredFileId = 0)
        {
            if (files == null || files.Count == 0) return Array.Empty<(int id, long size, string filename)>();
            var raw = new List<(int id, long size, string path, string filename, bool missing)>();
            foreach (var f in files.OfType<JObject>())
            {
                int id = (int?)f["id"] ?? (int?)f["file_id"] ?? 0;
                if (id <= 0) continue;
                string path = (string)f["path"] ?? "";
                string filename = (string)f["filename"] ?? "";
                if (string.IsNullOrWhiteSpace(filename) && path.Length > 0)
                {
                    int cut = path.LastIndexOfAny(new[] { '/', '\\' });
                    filename = cut >= 0 ? path.Substring(cut + 1) : path;
                }
                raw.Add((id, Math.Max(0L, (long?)f["size"] ?? 0L), path, filename, CatalogMedia.Flag(f["missing"])));
            }

            var grouped = new Dictionary<(string parent, string baseKey), List<((int id, long size, string path, string filename, bool missing) file, int number, string letter)>>();
            foreach (var file in raw)
            {
                if (string.IsNullOrWhiteSpace(file.filename)) continue;
                int dot = file.filename.LastIndexOf('.');
                string stem = dot > 0 ? file.filename.Substring(0, dot) : file.filename;
                if (!TrySplitSegment(stem, out string baseKey, out int number, out string letter)) continue;
                int cut = file.path.LastIndexOfAny(new[] { '/', '\\' });
                string parent = (cut >= 0 ? file.path.Substring(0, cut) : "").ToLowerInvariant();
                var key = (parent, baseKey.ToLowerInvariant());
                if (!grouped.TryGetValue(key, out var list)) grouped[key] = list = new();
                list.Add((file, number, letter));
            }

            List<(int id, long size, string path, string filename, bool missing)> best = null;
            List<(int id, long size, string path, string filename, bool missing)> preferredGroup = null;
            foreach (var group in grouped.Values)
            {
                bool hasLetterPeer = group.Any(x => x.letter == "a" || x.letter == "b");
                var kept = group.Where(x => x.letter != "c" || hasLetterPeer).OrderBy(x => x.number).ToList();
                if (kept.Count < 2) continue;
                bool contiguous = true;
                for (int i = 0; i < kept.Count; i++)
                {
                    if (kept[i].number != i + 1 || kept[i].file.missing) { contiguous = false; break; }
                }
                if (!contiguous) continue;
                var candidate = kept.Select(x => x.file).ToList();
                if (preferredFileId > 0 && candidate.Any(x => x.id == preferredFileId))
                    preferredGroup = candidate;
                if (best == null ||
                    candidate.Count > best.Count ||
                    (candidate.Count == best.Count && candidate.Sum(x => x.size) > best.Sum(x => x.size)) ||
                    (candidate.Count == best.Count && candidate.Sum(x => x.size) == best.Sum(x => x.size) &&
                     string.CompareOrdinal(candidate[0].path, best[0].path) < 0))
                {
                    best = candidate;
                }
            }

            var chosen = preferredFileId > 0 ? preferredGroup : best;
            if (chosen != null && chosen.Count >= 2)
                return chosen.Select(x => (x.id, x.size, x.filename)).ToArray();

            // Unknown grouping is safe for a single file only. Never chain unrelated versions.
            return raw.Where(x => !x.missing && (preferredFileId <= 0 || x.id == preferredFileId))
                .OrderByDescending(x => x.size).Take(1).Select(x => (x.id, x.size, x.filename)).ToArray();
        }
    }
}
