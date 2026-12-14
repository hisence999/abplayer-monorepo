using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace ABPlayer
{
    public sealed partial class BilibiliClient
    {
        // ---------------------------------------------------------------------
        // Catalog Browse (recommend / short / popular / partition / search /
        // dynamic / history / toview / favorite)
        // ---------------------------------------------------------------------

        public IEnumerator Browse(CatalogBrowseState state, string cursor, Action<CatalogPage> done)
        {
            int version = state.Version;
            var page = new CatalogPage();
            string cat = (state.Tab ?? "recommend").Trim().ToLowerInvariant();
            string q = (state.Search ?? "").Trim();
            string rawCursor = (cursor ?? "").Trim();
            int pageNum = int.TryParse(rawCursor, NumberStyles.Integer, CultureInfo.InvariantCulture, out int pn) && pn > 0 ? pn : 1;

            yield return EnsureVisitorCookies();
            if (state.Version != version) yield break;

            // 1. Direct BV / av / ep / ss / bilibili.com / b23.tv link resolution
            if (!string.IsNullOrEmpty(q) && IsDirectVideoInput(q))
            {
                yield return BrowseDirectVideo(q, page);
                done?.Invoke(page);
                yield break;
            }

            // 2. Keyword search (WBI search/type with legacy fallback)
            if (!string.IsNullOrEmpty(q))
            {
                yield return BrowseSearch(q, cat, pageNum, page);
                done?.Invoke(page);
                yield break;
            }

            // 3. Category feeds
            switch (cat)
            {
                case "popular":
                    yield return BrowsePopular(pageNum, page);
                    break;
                case "partition":
                    int ridNum = int.TryParse(state.Partition, NumberStyles.Integer, CultureInfo.InvariantCulture, out int r) && r > 0 ? r : 129;
                    yield return BrowsePartition(ridNum, pageNum, page);
                    break;
                case "short":
                    yield return BrowseShort(state, pageNum, page);
                    break;
                case "dynamic":
                    yield return BrowseDynamic(rawCursor, page);
                    break;
                case "history":
                    yield return BrowseHistory(rawCursor, page);
                    break;
                case "toview":
                    yield return BrowseWatchLater(pageNum, page);
                    break;
                case "favorite":
                    yield return BrowseAccountFavorites(state.FavFolderId, pageNum, page);
                    break;
                default:
                    yield return BrowseRecommend(pageNum, page);
                    break;
            }

            done?.Invoke(page);
        }

        IEnumerator BrowseDirectVideo(string rawInput, CatalogPage page)
        {
            string resolvedUri = rawInput;
            if (NeedsShortUrlResolution(rawInput))
                yield return ResolveShortUrl(ExtractUrlOrSelf(rawInput), u => resolvedUri = u);

            ViewInfo info = null;
            string error = null;

            if (TryExtractPgcId(resolvedUri, out long epId, out long seasonId))
            {
                yield return FetchPgcSeasonInfo(epId, seasonId, (v, e) => { info = v; error = e; });
            }
            else
            {
                yield return FetchViewInfo(resolvedUri, (v, e) => { info = v; error = e; });
                if (info != null && info.RedirectEpId > 0)
                {
                    ViewInfo pgcInfo = null;
                    string pgcErr = null;
                    yield return FetchPgcSeasonInfo(info.RedirectEpId, 0L, (v, e) => { pgcInfo = v; pgcErr = e; });
                    if (pgcInfo != null) info = pgcInfo;
                    else if (!string.IsNullOrEmpty(pgcErr)) error = pgcErr;
                }
            }

            if (info == null)
            {
                page.Message = string.IsNullOrEmpty(error) ? "无法解析该 B站视频链接" : error;
                yield break;
            }

            if (info.IsPgc)
            {
                long targetEp = info.ActiveEpId > 0 ? info.ActiveEpId : (info.Parts.Count > 0 ? info.Parts[0].EpisodeId : 0L);
                string pgcUri = targetEp > 0
                    ? $"https://www.bilibili.com/bangumi/play/ep{targetEp}"
                    : $"https://www.bilibili.com/bangumi/play/ss{info.SeasonId}";
                page.Items.Add(BuildCatalogMedia(
                    targetEp > 0 ? "ep" + targetEp : "ss" + info.SeasonId,
                    pgcUri, info.Title, info.Author,
                    info.CoverUrl, info.AvatarUrl, info.DurationSeconds, info.Description));
                page.Next = "";
                yield break;
            }

            int pNum = ExtractPageNumber(resolvedUri);
            if (pNum <= 1) pNum = ExtractPageNumber(rawInput);
            string canonical = $"https://www.bilibili.com/video/{info.Bvid}" + (pNum > 1 ? $"?p={pNum}" : "");
            page.Items.Add(BuildCatalogMedia(
                info.Bvid, canonical, info.Title, info.Author,
                info.CoverUrl, info.AvatarUrl, info.DurationSeconds, info.Description));
            page.Next = "";
        }

        public IEnumerator FetchSearchSuggestions(string rawQuery, Action<List<string>> done, int maxCount = BilibiliSearchSuggestRules.DefaultMaxCount)
        {
            string q = (rawQuery ?? "").Trim();
            if (!BilibiliSearchSuggestRules.ShouldFetchLive(q, IsDirectVideoInput(q)) || maxCount <= 0)
            {
                done?.Invoke(new List<string>());
                yield break;
            }

            float now = Time.unscaledTime;
            if (suggestCache.TryGetValue(q, out var cached) && now - cached.fetchedAt <= SuggestCacheTtlSeconds)
            {
                done?.Invoke(cached.items.Take(maxCount).ToList());
                yield break;
            }

            string url = $"{SuggestOrigin}/main/suggest?term={Uri.EscapeDataString(q)}&main_ver=v1";
            JObject json = null;
            yield return SendJsonGet(url, (j, _, __, ___) => json = j, timeoutSec: 4);

            var suggestions = new List<string>();
            if (json != null && ((int?)json["code"] ?? -1) == 0 &&
                json["result"] is JObject resultObj && resultObj["tag"] is JArray tags)
            {
                var raw = new List<string>(tags.Count);
                foreach (var tag in tags.OfType<JObject>())
                {
                    string term = (string)tag["value"] ?? (string)tag["term"] ?? (string)tag["name"] ?? "";
                    if (!string.IsNullOrWhiteSpace(term)) raw.Add(term);
                }
                suggestions = BilibiliSearchSuggestRules.NormalizeSuggestions(raw, q, Math.Max(maxCount, BilibiliSearchSuggestRules.DefaultMaxCount));
                if (suggestCache.Count >= 64) suggestCache.Clear();
                suggestCache[q] = (Time.unscaledTime, suggestions);
            }
            done?.Invoke(suggestions.Take(maxCount).ToList());
        }

        IEnumerator BrowseSearch(string keyword, string category, int pageNum, CatalogPage page)
        {
            var qParams = new Dictionary<string, string>
            {
                ["search_type"] = "video",
                ["keyword"] = keyword,
                ["page"] = pageNum.ToString(CultureInfo.InvariantCulture),
                ["page_size"] = (category == "short" ? 24 : 20).ToString(CultureInfo.InvariantCulture)
            };
            if (category == "short") qParams["duration"] = "1";

            JObject json = null;
            long httpCode = 0;
            yield return GetWbiJson("/x/web-interface/wbi/search/type", "/x/web-interface/search/type", qParams,
                (j, c) => { json = j; httpCode = c; });

            if (json == null)
            {
                page.Message = FormatNetworkError(httpCode, "搜索 B站失败，点此重试");
                yield break;
            }
            var data = json["data"] as JObject;
            var rows = data?["result"] as JArray;
            if (rows != null)
            {
                foreach (var row in rows.OfType<JObject>())
                {
                    string bvid = ((string)row["bvid"] ?? "").Trim();
                    if (string.IsNullOrEmpty(bvid)) continue;
                    double dur = ParseDuration(row["duration"]);
                    if (category == "short" && (dur < 10d || dur > 240d)) continue;
                    string title = StripHtmlTags((string)row["title"] ?? bvid);
                    string author = ((string)row["author"] ?? "B站UP主").Trim();
                    string cover = NormalizeImageUrl((string)row["pic"]);
                    string avatar = NormalizeImageUrl((string)row["upic"] ?? (string)row["pic"]);
                    string desc = (string)row["description"] ?? "";
                    page.Items.Add(BuildCatalogMedia(
                        bvid, "https://www.bilibili.com/video/" + bvid, title, author, cover, avatar, dur, desc));
                }
            }
            int numPages = (int?)data?["numPages"] ?? 0;
            bool hadRawRows = rows != null && rows.Count > 0;
            // Preserve pagination even when all items on a short-search page were filtered out by duration.
            bool hasMore = numPages > 0 ? pageNum < numPages : hadRawRows;
            page.Next = hasMore ? (pageNum + 1).ToString(CultureInfo.InvariantCulture) : "";
        }

        IEnumerator BrowseRecommend(int pageNum, CatalogPage page)
        {
            var qParams = new Dictionary<string, string>
            {
                ["fresh_type"] = "3",
                ["version"] = "1",
                ["ps"] = "16",
                ["fresh_idx"] = pageNum.ToString(CultureInfo.InvariantCulture)
            };
            JObject json = null;
            long httpCode = 0;
            yield return GetWbiJson("/x/web-interface/wbi/index/top/feed/rcmd", "/x/web-interface/index/top/rcmd", qParams,
                (j, c) => { json = j; httpCode = c; });

            var itemsArr = json?["data"]?["item"] as JArray;
            if (itemsArr != null)
            {
                foreach (var row in itemsArr.OfType<JObject>())
                {
                    string gotoKind = ((string)row["goto"] ?? "av").Trim();
                    if (gotoKind.Length > 0 && gotoKind != "av") continue;
                    var media = ParseArchiveMedia(row);
                    if (media != null) page.Items.Add(media);
                }
            }

            if (page.Items.Count == 0)
            {
                yield return BrowsePopular(pageNum, page);
                if (page.Items.Count == 0 && string.IsNullOrEmpty(page.Message))
                    page.Message = FormatNetworkError(httpCode, "无法获取 B站推荐，点此重试");
                yield break;
            }
            page.Next = (pageNum + 1).ToString(CultureInfo.InvariantCulture);
        }

        IEnumerator BrowsePopular(int pageNum, CatalogPage page)
        {
            string url = $"{ApiOrigin}/x/web-interface/popular?pn={pageNum}&ps=20";
            JObject json = null;
            long httpCode = 0;
            yield return SendJsonGet(url, (j, c, _, __) => { json = j; httpCode = c; });

            if (json == null || ((int?)json["code"] ?? -1) != 0)
            {
                page.Message = FormatNetworkError(httpCode, "无法获取 B站热门，点此重试");
                yield break;
            }
            var data = json["data"] as JObject;
            var list = data?["list"] as JArray;
            if (list != null)
            {
                foreach (var row in list.OfType<JObject>())
                {
                    var media = ParseArchiveMedia(row);
                    if (media != null) page.Items.Add(media);
                }
            }
            bool noMore = (bool?)data?["no_more"] == true;
            page.Next = (!noMore && page.Items.Count > 0) ? (pageNum + 1).ToString(CultureInfo.InvariantCulture) : "";
        }

        IEnumerator FetchRanking(int ridNum, Action<List<JObject>, long> done)
        {
            if (regionRankCache.TryGetValue(ridNum, out var cached) &&
                (Time.unscaledTime - cached.fetchedAt) < RegionRankCacheTtlSeconds)
            {
                done(cached.rows, 200);
                yield break;
            }
            JObject rankJson = null;
            long code = 0;
            yield return SendJsonGet($"{ApiOrigin}/x/web-interface/ranking/v2?rid={ridNum}&type=all",
                (j, c, _, __) => { rankJson = j; code = c; }, timeoutSec: 6);
            var rows = (rankJson?["data"]?["list"] as JArray)?.OfType<JObject>().ToList();
            if (rows != null && rows.Count > 0)
            {
                if (regionRankCache.Count > 32) regionRankCache.Clear();
                regionRankCache[ridNum] = (Time.unscaledTime, rows);
            }
            done(rows, code);
        }

        IEnumerator FetchRegionArchiveRows(int ridNum, int pageNum, int pageSize, List<JObject> output, Action<long> lastCode)
        {
            var seen = new HashSet<string>(StringComparer.Ordinal);
            long code = 0;
            List<JObject> cachedRankRows = null;
            yield return FetchRanking(ridNum, (rows, c) => { cachedRankRows = rows; code = c; });
            int fullRankPages = 0;
            if (cachedRankRows != null && cachedRankRows.Count > 0)
            {
                fullRankPages = cachedRankRows.Count / pageSize;
                int start = (pageNum - 1) * pageSize;
                for (int i = start; i < cachedRankRows.Count && output.Count < pageSize; i++)
                {
                    var row = cachedRankRows[i];
                    string bv = ((string)row["bvid"] ?? "").Trim();
                    if (!string.IsNullOrEmpty(bv) && seen.Add(bv))
                        output.Add(row);
                }
            }

            // 2. dynamic/region fallback (starts cleanly at pn=1 right after full ranking/v2 pages are exhausted)
            if (output.Count < pageSize)
            {
                int dynPage = Math.Max(1, pageNum - fullRankPages);
                JObject dynJson = null;
                yield return SendJsonGet($"{ApiOrigin}/x/web-interface/dynamic/region?rid={ridNum}&ps={Math.Max(20, pageSize)}&pn={dynPage}",
                    (j, c, _, __) => { dynJson = j; if (c != 0) code = c; }, timeoutSec: 6);
                var dynArchives = dynJson?["data"]?["archives"] as JArray;
                if (dynArchives != null)
                {
                    foreach (var row in dynArchives.OfType<JObject>())
                    {
                        string bv = ((string)row["bvid"] ?? "").Trim();
                        if (!string.IsNullOrEmpty(bv) && seen.Add(bv))
                        {
                            output.Add(row);
                            if (output.Count >= pageSize) break;
                        }
                    }
                }
            }

            // 3. newlist fallback
            if (output.Count < pageSize)
            {
                int nlPage = Math.Max(1, pageNum - fullRankPages);
                JObject nlJson = null;
                yield return SendJsonGet($"{ApiOrigin}/x/web-interface/newlist?rid={ridNum}&ps={Math.Max(20, pageSize)}&pn={nlPage}",
                    (j, c, _, __) => { nlJson = j; if (c != 0) code = c; }, timeoutSec: 6);
                var nlArchives = nlJson?["data"]?["archives"] as JArray;
                if (nlArchives != null)
                {
                    foreach (var row in nlArchives.OfType<JObject>())
                    {
                        string bv = ((string)row["bvid"] ?? "").Trim();
                        if (!string.IsNullOrEmpty(bv) && seen.Add(bv))
                        {
                            output.Add(row);
                            if (output.Count >= pageSize) break;
                        }
                    }
                }
            }

            // 4. classic ranking/region fallback (e.g. rid=13 anime)
            if (output.Count == 0)
            {
                JObject regJson = null;
                yield return SendJsonGet($"{ApiOrigin}/x/web-interface/ranking/region?rid={ridNum}&day=3",
                    (j, c, _, __) => { regJson = j; if (c != 0) code = c; }, timeoutSec: 6);
                if (regJson?["data"] is JArray regList)
                {
                    foreach (var row in regList.OfType<JObject>())
                    {
                        string bv = ((string)row["bvid"] ?? "").Trim();
                        if (!string.IsNullOrEmpty(bv) && seen.Add(bv))
                        {
                            output.Add(row);
                            if (output.Count >= pageSize) break;
                        }
                    }
                }
            }

            lastCode?.Invoke(code);
        }

        IEnumerator BrowsePartition(int ridNum, int pageNum, CatalogPage page)
        {
            var rows = new List<JObject>();
            long code = 0;
            yield return FetchRegionArchiveRows(ridNum, pageNum, 16, rows, c => code = c);
            foreach (var row in rows)
            {
                var media = ParseArchiveMedia(row);
                if (media != null) page.Items.Add(media);
            }
            if (page.Items.Count == 0)
                page.Message = FormatNetworkError(code, "该分区暂无内容，点此重试");
            else
                page.Next = (pageNum + 1).ToString(CultureInfo.InvariantCulture);
        }

        IEnumerator BrowseDynamic(string rawCursor, CatalogPage page)
        {
            if (!LoggedIn)
            {
                page.Message = "请到设置扫码登录 B站后查看动态";
                yield break;
            }
            string url = ApiOrigin + "/x/polymer/web-dynamic/v1/feed/all?type=video";
            if (!string.IsNullOrEmpty(rawCursor))
                url += "&offset=" + Uri.EscapeDataString(rawCursor);

            JObject json = null;
            long httpCode = 0;
            yield return SendJsonGet(url, (j, c, _, __) => { json = j; httpCode = c; });

            if (json == null)
            {
                page.Message = FormatNetworkError(httpCode, "动态加载失败，点此重试");
                yield break;
            }
            int code = (int?)json["code"] ?? -1;
            if (code == -101)
            {
                ClearAuthState(clearPersistentStore: true);
                page.Message = "B站登录已过期，请到设置重新扫码";
                yield break;
            }
            if (code != 0)
            {
                page.Message = (string)json["message"] ?? "动态加载失败";
                yield break;
            }

            var data = json["data"] as JObject;
            var items = data?["items"] as JArray;
            if (items != null)
            {
                foreach (var dyn in items.OfType<JObject>())
                {
                    var modules = dyn["modules"] as JObject;
                    var authorMod = modules?["module_author"] as JObject;
                    var archive = modules?["module_dynamic"]?["major"]?["archive"] as JObject;
                    if (archive == null) continue;
                    string bvid = ((string)archive["bvid"] ?? "").Trim();
                    if (string.IsNullOrEmpty(bvid)) continue;
                    string author = ((string)authorMod?["name"] ?? "关注UP").Trim();
                    string avatar = NormalizeImageUrl((string)authorMod?["face"]);
                    string cover = NormalizeImageUrl((string)archive["cover"]);
                    string title = StripHtmlTags((string)archive["title"] ?? bvid);
                    double dur = ParseDuration(archive["duration_text"]);
                    string desc = (string)archive["desc"] ?? "";
                    page.Items.Add(BuildCatalogMedia(
                        bvid, "https://www.bilibili.com/video/" + bvid, title, author, cover, avatar, dur, desc));
                }
            }

            bool hasMore = (bool?)data?["has_more"] == true;
            string nextOffset = ((string)data?["offset"] ?? "").Trim();
            page.Next = (hasMore && !string.IsNullOrEmpty(nextOffset) && nextOffset != rawCursor) ? nextOffset : "";
        }

        IEnumerator BrowseHistory(string rawCursor, CatalogPage page)
        {
            if (!LoggedIn)
            {
                page.Message = "请到设置扫码登录 B站后查看观看历史";
                yield break;
            }

            string url = ApiOrigin + "/x/web-interface/history/cursor?type=archive&ps=20";
            if (!string.IsNullOrEmpty(rawCursor))
            {
                string[] parts = rawCursor.Split(':');
                if (parts.Length == 2 &&
                    long.TryParse(parts[0], NumberStyles.Integer, CultureInfo.InvariantCulture, out long curMax) &&
                    long.TryParse(parts[1], NumberStyles.Integer, CultureInfo.InvariantCulture, out long curViewAt))
                {
                    url += $"&max={curMax}&view_at={curViewAt}";
                }
            }

            JObject json = null;
            long httpCode = 0;
            yield return SendJsonGet(url, (j, c, _, __) => { json = j; httpCode = c; });

            if (json == null)
            {
                page.Message = FormatNetworkError(httpCode, "观看历史加载失败，点此重试");
                yield break;
            }
            int code = (int?)json["code"] ?? -1;
            if (code == -101)
            {
                ClearAuthState(clearPersistentStore: true);
                page.Message = "B站登录已过期，请到设置重新扫码";
                yield break;
            }
            if (code != 0)
            {
                page.Message = (string)json["message"] ?? "观看历史加载失败";
                yield break;
            }

            var data = json["data"] as JObject;
            var list = data?["list"] as JArray;
            if (list != null)
            {
                foreach (var row in list.OfType<JObject>())
                {
                    var hist = row["history"] as JObject;
                    string business = ((string)hist?["business"] ?? "").Trim().ToLowerInvariant();
                    string bvid = ((string)hist?["bvid"] ?? "").Trim();
                    long epId = (long?)hist?["epid"] ?? 0L;
                    int histPage = (int?)hist?["page"] ?? 1;

                    string uri;
                    string idFallback;
                    if (epId > 0 && (business == "pgc" || string.IsNullOrEmpty(bvid)))
                    {
                        uri = "https://www.bilibili.com/bangumi/play/ep" + epId;
                        idFallback = "ep" + epId;
                    }
                    else if (!string.IsNullOrEmpty(bvid))
                    {
                        uri = "https://www.bilibili.com/video/" + bvid + (histPage > 1 ? "?p=" + histPage : "");
                        idFallback = bvid;
                    }
                    else
                    {
                        continue;
                    }

                    string title = StripHtmlTags((string)row["title"] ?? idFallback);
                    string author = ((string)row["author_name"] ?? (epId > 0 ? "哔哩哔哩番剧" : "B站UP主")).Trim();
                    string cover = NormalizeImageUrl((string)row["cover"]);
                    string avatar = NormalizeImageUrl((string)row["author_face"] ?? (string)row["cover"]);
                    double dur = ParseDuration(row["duration"]);
                    long progress = (long?)row["progress"] ?? 0L;
                    long histCid = (long?)hist?["cid"] ?? 0L;
                    if (progress != 0)
                        author = string.IsNullOrEmpty(author) ? FormatProgressHint(progress) : $"{author} · {FormatProgressHint(progress)}";

                    var item = BuildCatalogMedia(idFallback, uri, title, author, cover, avatar, dur, "");
                    if (histCid > 0) item.BilibiliCid = histCid;
                    if (progress > 0 && (dur <= 0 || progress < dur - 2))
                        item.ResumeSeconds = progress;
                    page.Items.Add(item);
                }
            }

            var cursorObj = data?["cursor"] as JObject;
            long nextMax = (long?)cursorObj?["max"] ?? 0L;
            long nextViewAt = (long?)cursorObj?["view_at"] ?? 0L;
            string nextCursor = (nextMax > 0 && nextViewAt > 0) ? $"{nextMax}:{nextViewAt}" : "";
            bool hadRows = list != null && list.Count > 0;
            page.Next = (hadRows && !string.IsNullOrEmpty(nextCursor) && nextCursor != rawCursor) ? nextCursor : "";
        }

        IEnumerator BrowseWatchLater(int pageNum, CatalogPage page)
        {
            if (!LoggedIn)
            {
                page.Message = "请到设置扫码登录 B站后查看稍后再看";
                yield break;
            }
            if (pageNum > 1)
            {
                page.Next = "";
                yield break;
            }

            string url = ApiOrigin + "/x/v2/history/toview/web";
            JObject json = null;
            long httpCode = 0;
            yield return SendJsonGet(url, (j, c, _, __) => { json = j; httpCode = c; });

            if (json == null)
            {
                page.Message = FormatNetworkError(httpCode, "稍后再看加载失败，点此重试");
                yield break;
            }
            int code = (int?)json["code"] ?? -1;
            if (code == -101)
            {
                ClearAuthState(clearPersistentStore: true);
                page.Message = "B站登录已过期，请到设置重新扫码";
                yield break;
            }
            if (code != 0)
            {
                page.Message = (string)json["message"] ?? "稍后再看加载失败";
                yield break;
            }

            var list = json["data"]?["list"] as JArray;
            if (list != null)
            {
                foreach (var row in list.OfType<JObject>())
                {
                    string bvid = ((string)row["bvid"] ?? "").Trim();
                    if (string.IsNullOrEmpty(bvid)) continue;
                    var owner = row["owner"] as JObject;
                    string title = StripHtmlTags((string)row["title"] ?? bvid);
                    string author = ((string)owner?["name"] ?? "B站UP主").Trim();
                    string cover = NormalizeImageUrl((string)row["pic"]);
                    string avatar = NormalizeImageUrl((string)owner?["face"] ?? (string)row["pic"]);
                    double dur = ParseDuration(row["duration"]);
                    var pageTok = row["page"];
                    int watchPage = pageTok is JObject pageObj
                        ? ((int?)pageObj["page"] ?? 1)
                        : ((int?)pageTok ?? 1);
                    double pageDur = pageTok is JObject pObj ? ParseDuration(pObj["duration"]) : 0d;
                    if (pageDur > 0) dur = pageDur;
                    long watchCid = (long?)row["cid"] ?? (pageTok is JObject pCidObj ? ((long?)pCidObj["cid"] ?? 0L) : 0L);
                    long progress = (long?)row["progress"] ?? 0L;
                    if (progress != 0)
                        author = string.IsNullOrEmpty(author) ? FormatProgressHint(progress) : $"{author} · {FormatProgressHint(progress)}";
                    string uri = "https://www.bilibili.com/video/" + bvid + (watchPage > 1 ? "?p=" + watchPage : "");
                    string desc = (string)row["desc"] ?? "";
                    var item = BuildCatalogMedia(bvid, uri, title, author, cover, avatar, dur, desc);
                    if (watchCid > 0) item.BilibiliCid = watchCid;
                    if (progress > 0 && (dur <= 0 || progress < dur - 2))
                        item.ResumeSeconds = progress;
                    page.Items.Add(item);
                }
            }

            page.Next = "";
        }

        public IEnumerator EnsureFavoriteFolders(Action<bool> done = null)
        {
            if (!LoggedIn || Mid <= 0)
            {
                favoriteFolders.Clear();
                favFoldersLoaded = false;
                done?.Invoke(false);
                yield break;
            }
            if (favFoldersLoaded && favFoldersAuthVersion == AuthVersion && favoriteFolders.Count > 0)
            {
                done?.Invoke(true);
                yield break;
            }

            string url = $"{ApiOrigin}/x/v3/fav/folder/created/list-all?up_mid={Mid}";
            JObject json = null;
            yield return SendJsonGet(url, (j, _, __, ___) => json = j);

            int code = (int?)json?["code"] ?? -1;
            if (code == -101)
            {
                ClearAuthState(clearPersistentStore: true);
                done?.Invoke(false);
                yield break;
            }

            favoriteFolders.Clear();
            var list = json?["data"]?["list"] as JArray;
            if (code == 0 && list != null)
            {
                foreach (var row in list.OfType<JObject>())
                {
                    long id = (long?)row["id"] ?? 0L;
                    if (id <= 0) continue;
                    favoriteFolders.Add(new BilibiliFavFolder
                    {
                        Id = id,
                        Title = ((string)row["title"] ?? "默认收藏夹").Trim(),
                        MediaCount = (int?)row["media_count"] ?? 0
                    });
                }
                favFoldersLoaded = true;
                favFoldersAuthVersion = AuthVersion;
                done?.Invoke(true);
                yield break;
            }

            done?.Invoke(false);
        }

        IEnumerator BrowseAccountFavorites(string favFolderId, int pageNum, CatalogPage page)
        {
            if (!LoggedIn || Mid <= 0)
            {
                page.Message = "请到设置登录 B站后查看 B站账号收藏";
                yield break;
            }

            bool foldersOk = false;
            yield return EnsureFavoriteFolders(ok => foldersOk = ok);
            if (!LoggedIn)
            {
                page.Message = "B站登录已过期，请到设置重新扫码";
                yield break;
            }
            if (!foldersOk || favoriteFolders.Count == 0)
            {
                page.Message = foldersOk ? "当前 B站账号暂无收藏夹" : "读取 B站账号收藏夹失败，点此重试";
                yield break;
            }

            long mediaId;
            if (!string.IsNullOrWhiteSpace(favFolderId) &&
                long.TryParse(favFolderId, NumberStyles.Integer, CultureInfo.InvariantCulture, out long requestedId) &&
                favoriteFolders.Any(f => f.Id == requestedId))
            {
                mediaId = requestedId;
            }
            else
            {
                mediaId = favoriteFolders[0].Id;
            }

            string url = $"{ApiOrigin}/x/v3/fav/resource/list?media_id={mediaId}&pn={pageNum}&ps=20&platform=web";
            JObject json = null;
            long httpCode = 0;
            yield return SendJsonGet(url, (j, c, _, __) => { json = j; httpCode = c; });

            if (json == null)
            {
                page.Message = FormatNetworkError(httpCode, "读取 B站账号收藏失败，点此重试");
                yield break;
            }
            int code = (int?)json["code"] ?? -1;
            if (code == -101)
            {
                ClearAuthState(clearPersistentStore: true);
                page.Message = "B站登录已过期，请到设置重新扫码";
                yield break;
            }
            if (code != 0)
            {
                page.Message = (string)json["message"] ?? "读取 B站账号收藏失败";
                yield break;
            }

            var data = json["data"] as JObject;
            var medias = data?["medias"] as JArray;
            if (medias != null)
            {
                foreach (var row in medias.OfType<JObject>())
                {
                    // attr == 9 indicates an invalidated/deleted Bilibili archive.
                    int attr = (int?)row["attr"] ?? 0;
                    if (attr == 9) continue;
                    string bvid = ((string)row["bvid"] ?? (string)row["bv_id"] ?? "").Trim();
                    if (string.IsNullOrEmpty(bvid)) continue;
                    var upper = row["upper"] as JObject;
                    string title = StripHtmlTags((string)row["title"] ?? bvid);
                    string author = ((string)upper?["name"] ?? "B站UP主").Trim();
                    string cover = NormalizeImageUrl((string)row["cover"]);
                    string avatar = NormalizeImageUrl((string)upper?["face"] ?? (string)row["cover"]);
                    double dur = ParseDuration(row["duration"]);
                    string intro = (string)row["intro"] ?? "";
                    page.Items.Add(BuildCatalogMedia(
                        bvid, "https://www.bilibili.com/video/" + bvid, title, author, cover, avatar, dur, intro));
                }
            }

            // Preserve pagination whenever Bilibili reports has_more, even if every item on this page was attr == 9.
            bool hasMore = (bool?)data?["has_more"] == true;
            page.Next = hasMore ? (pageNum + 1).ToString(CultureInfo.InvariantCulture) : "";
        }
    }
}
