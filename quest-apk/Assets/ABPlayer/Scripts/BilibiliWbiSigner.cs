using System;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;

namespace ABPlayer
{
    /// <summary>
    /// Bilibili WBI request signer matching Bilibili web encodeURIComponent &amp; PiliPlus:
    /// - Built-in 64-entry mixin permutation table
    /// - Strips !'()* characters from parameter values before hashing
    /// - Sorts keys lexicographically (ordinal)
    /// - Encodes keys/values with RFC 3986 percent-encoding (UTF-8, uppercase %XX, space -> '%20')
    /// - Computes lowercase MD5(encodedQuery + mixinKey) -> w_rid
    /// </summary>
    public static class BilibiliWbiSigner
    {
        public static readonly int[] MixinKeyEncTab =
        {
            46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
            27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
            37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
            22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52
        };

        const string HexUpper = "0123456789ABCDEF";
        const string HexLower = "0123456789abcdef";

        public static string ExtractKeyFromUrl(string url)
        {
            if (string.IsNullOrWhiteSpace(url)) return "";
            string trimmed = url.Trim();
            int slash = trimmed.LastIndexOf('/');
            string fileName = slash >= 0 ? trimmed.Substring(slash + 1) : trimmed;
            int dot = fileName.IndexOf('.');
            return dot >= 0 ? fileName.Substring(0, dot) : fileName;
        }

        public static string ComputeMixinKey(string imgKey, string subKey)
        {
            if (string.IsNullOrEmpty(imgKey) || string.IsNullOrEmpty(subKey)) return "";
            string raw = imgKey + subKey;
            var sb = new StringBuilder(32);
            for (int i = 0; i < MixinKeyEncTab.Length && sb.Length < 32; i++)
            {
                int idx = MixinKeyEncTab[i];
                if (idx >= 0 && idx < raw.Length)
                    sb.Append(raw[idx]);
            }
            return sb.ToString();
        }

        public static string FilterWbiValue(string value)
        {
            if (string.IsNullOrEmpty(value)) return "";
            var sb = new StringBuilder(value.Length);
            for (int i = 0; i < value.Length; i++)
            {
                char c = value[i];
                if (c == '!' || c == '\'' || c == '(' || c == ')' || c == '*') continue;
                sb.Append(c);
            }
            return sb.ToString();
        }

        /// <summary>
        /// RFC 3986 / JavaScript encodeURIComponent style percent-encoding matching Bilibili web WBI
        /// and PiliPlus Uri.encodeComponent. Unreserved RFC 3986 bytes (A-Z a-z 0-9 _ . - ~) stay literal;
        /// space (0x20) becomes '%20'; all other UTF-8 bytes become uppercase %XX.
        /// </summary>
        public static string FormUrlEncode(string value)
        {
            if (string.IsNullOrEmpty(value)) return "";
            byte[] bytes = Encoding.UTF8.GetBytes(value);
            var sb = new StringBuilder(bytes.Length * 2);
            for (int i = 0; i < bytes.Length; i++)
            {
                byte b = bytes[i];
                bool isSafe =
                    (b >= (byte)'A' && b <= (byte)'Z') ||
                    (b >= (byte)'a' && b <= (byte)'z') ||
                    (b >= (byte)'0' && b <= (byte)'9') ||
                    b == (byte)'_' || b == (byte)'.' || b == (byte)'-' || b == (byte)'~';
                if (isSafe)
                {
                    sb.Append((char)b);
                }
                else
                {
                    sb.Append('%');
                    sb.Append(HexUpper[(b >> 4) & 0x0F]);
                    sb.Append(HexUpper[b & 0x0F]);
                }
            }
            return sb.ToString();
        }

        public static string BuildEncodedQuery(IEnumerable<KeyValuePair<string, string>> sortedParams, bool filterWbiChars)
        {
            var sb = new StringBuilder();
            bool first = true;
            foreach (var kv in sortedParams)
            {
                if (!first) sb.Append('&');
                first = false;
                sb.Append(FormUrlEncode(kv.Key ?? ""));
                sb.Append('=');
                string val = kv.Value ?? "";
                if (filterWbiChars) val = FilterWbiValue(val);
                sb.Append(FormUrlEncode(val));
            }
            return sb.ToString();
        }

        /// <summary>
        /// Signs query parameters with WBI wts + w_rid and returns the ready-to-send query string
        /// (sorted filtered parameters encoded via FormUrlEncode plus "&amp;w_rid=...").
        /// </summary>
        public static string SignQuery(
            IDictionary<string, string> parameters,
            string mixinKey,
            long unixSeconds,
            out string wRid)
        {
            wRid = "";
            var sorted = new SortedDictionary<string, string>(StringComparer.Ordinal);
            if (parameters != null)
            {
                foreach (var kv in parameters)
                {
                    if (string.IsNullOrEmpty(kv.Key)) continue;
                    if (kv.Key == "w_rid") continue;
                    sorted[kv.Key] = kv.Value ?? "";
                }
            }

            if (string.IsNullOrEmpty(mixinKey))
                return BuildEncodedQuery(sorted, filterWbiChars: false);

            sorted["wts"] = unixSeconds.ToString(System.Globalization.CultureInfo.InvariantCulture);
            string filteredQuery = BuildEncodedQuery(sorted, filterWbiChars: true);
            wRid = ComputeMd5HexLower(filteredQuery + mixinKey);
            return filteredQuery + "&w_rid=" + wRid;
        }

        public static string ComputeMd5HexLower(string input)
        {
            using var md5 = MD5.Create();
            byte[] hash = md5.ComputeHash(Encoding.UTF8.GetBytes(input ?? ""));
            var sb = new StringBuilder(hash.Length * 2);
            for (int i = 0; i < hash.Length; i++)
            {
                sb.Append(HexLower[(hash[i] >> 4) & 0x0F]);
                sb.Append(HexLower[hash[i] & 0x0F]);
            }
            return sb.ToString();
        }
    }
}
