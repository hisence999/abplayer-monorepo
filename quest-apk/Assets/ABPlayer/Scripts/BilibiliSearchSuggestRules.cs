using System;
using System.Collections.Generic;
using System.Net;
using System.Text;
using System.Text.RegularExpressions;

namespace ABPlayer
{
    /// <summary>
    /// Pure C# rules for Bilibili search suggestion triggering and candidate normalization.
    /// Designed for Quest 3 where users type Pinyin or initials via the English system keyboard
    /// and tap Chinese search suggestions directly.
    /// </summary>
    public static class BilibiliSearchSuggestRules
    {
        public const int DefaultMaxCount = 8;
        public const int MaxQueryLength = 48;

        static readonly Regex HtmlTagRe = new(@"<[^>]+>", RegexOptions.Compiled);

        public static bool ContainsCjk(string text)
        {
            if (string.IsNullOrEmpty(text)) return false;
            for (int i = 0; i < text.Length; i++)
            {
                char c = text[i];
                if ((c >= '\u4E00' && c <= '\u9FFF') ||
                    (c >= '\u3400' && c <= '\u4DBF') ||
                    (c >= '\uF900' && c <= '\uFAFF'))
                    return true;
            }
            return false;
        }

        public static bool ContainsAsciiLetter(string text)
        {
            if (string.IsNullOrEmpty(text)) return false;
            for (int i = 0; i < text.Length; i++)
            {
                char c = text[i];
                if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'))
                    return true;
            }
            return false;
        }

        public static bool ShouldFetchLive(string query, bool isDirectVideoInput)
        {
            if (isDirectVideoInput || string.IsNullOrWhiteSpace(query)) return false;
            string q = query.Trim();
            if (q.Length == 0 || q.Length > MaxQueryLength) return false;
            return ContainsAsciiLetter(q) || ContainsCjk(q);
        }

        public static bool ShouldFetchAfterSubmit(string query, bool isDirectVideoInput, string suppressedQuery)
        {
            if (!ShouldFetchLive(query, isDirectVideoInput)) return false;
            string q = query.Trim();
            if (!string.IsNullOrWhiteSpace(suppressedQuery) &&
                string.Equals(q, suppressedQuery.Trim(), StringComparison.OrdinalIgnoreCase))
                return false;
            if (ContainsCjk(q)) return false;
            return ContainsAsciiLetter(q);
        }

        public static string CleanSuggestionText(string raw)
        {
            if (string.IsNullOrWhiteSpace(raw)) return "";
            string stripped = WebUtility.HtmlDecode(HtmlTagRe.Replace(raw, ""));
            if (string.IsNullOrWhiteSpace(stripped)) return "";
            var sb = new StringBuilder(stripped.Length);
            bool prevSpace = false;
            for (int i = 0; i < stripped.Length; i++)
            {
                char c = stripped[i];
                if (char.IsControl(c) || char.IsWhiteSpace(c))
                {
                    if (sb.Length > 0 && !prevSpace)
                    {
                        sb.Append(' ');
                        prevSpace = true;
                    }
                    continue;
                }
                sb.Append(c);
                prevSpace = false;
            }
            return sb.ToString().Trim();
        }

        public static List<string> NormalizeSuggestions(
            IEnumerable<string> rawTerms,
            string query,
            int maxCount = DefaultMaxCount)
        {
            var result = new List<string>();
            if (rawTerms == null || maxCount <= 0) return result;

            string trimmedQuery = (query ?? "").Trim();
            bool preferCjk = !ContainsCjk(trimmedQuery) && ContainsAsciiLetter(trimmedQuery);
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var cjk = new List<string>();
            var other = new List<string>();

            foreach (string raw in rawTerms)
            {
                string clean = CleanSuggestionText(raw);
                if (clean.Length == 0) continue;
                if (trimmedQuery.Length > 0 && string.Equals(clean, trimmedQuery, StringComparison.OrdinalIgnoreCase))
                    continue;
                if (!seen.Add(clean)) continue;
                if (preferCjk && ContainsCjk(clean)) cjk.Add(clean);
                else other.Add(clean);
            }

            if (preferCjk && cjk.Count > 0)
            {
                for (int i = 0; i < cjk.Count && result.Count < maxCount; i++) result.Add(cjk[i]);
                for (int i = 0; i < other.Count && result.Count < maxCount; i++) result.Add(other[i]);
            }
            else
            {
                for (int i = 0; i < other.Count && result.Count < maxCount; i++) result.Add(other[i]);
            }
            return result;
        }
    }
}
