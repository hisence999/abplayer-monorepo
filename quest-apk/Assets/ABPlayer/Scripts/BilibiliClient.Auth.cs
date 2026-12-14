using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using Newtonsoft.Json.Linq;
using UnityEngine.Networking;

namespace ABPlayer
{
    public sealed partial class BilibiliClient
    {
        // ---------------------------------------------------------------------
        // Session Restore, QR Login, Logout & Playback Heartbeat
        // ---------------------------------------------------------------------

        public IEnumerator VerifyPersistedSession()
        {
            if (!HasAuthCookie(cookies))
            {
                SessionVerified = true;
                if (LoggedIn || Mid != 0)
                {
                    LoggedIn = false;
                    Mid = 0;
                    UserName = "";
                    AuthChanged?.Invoke();
                }
                yield break;
            }

            JObject nav = null;
            long statusCode = 0;
            yield return FetchNavDeduplicated(forceRefresh: false, (j, c) => { nav = j; statusCode = c; }, timeoutSec: 8);

            // Offline / transient network error on cold start: preserve stored state without revoking.
            if (nav == null || statusCode == 0 || statusCode >= 500)
            {
                yield break;
            }

            var data = nav["data"] as JObject;
            UpdateWbiKeysFromNavData(data);
            int code = (int?)nav["code"] ?? -1;
            bool isLogin = code == 0 && (bool?)data?["isLogin"] == true;
            long mid = (long?)data?["mid"] ?? 0L;
            if (isLogin && mid > 0)
            {
                SessionVerified = true;
                LoggedIn = true;
                Mid = mid;
                string uname = ((string)data["uname"] ?? "").Trim();
                UserName = !string.IsNullOrEmpty(uname) ? uname : ("UID " + mid);
                AuthChanged?.Invoke();
                yield break;
            }

            // Server explicitly confirmed the stored cookies are revoked or expired.
            ClearAuthState(clearPersistentStore: true);
        }

        public void Logout()
        {
            ClearAuthState(clearPersistentStore: true);
        }

        void ClearAuthState(bool clearPersistentStore)
        {
            // Keep visitor buvid3/buvid4/b_nut identity; remove all auth cookies.
            cookies.RemoveAll(c => c == null || !IsVisitorCookieName(c.name));
            UnityWebRequest.ClearCookieCache();
            if (clearPersistentStore) SavePersistedCookies();

            LoggedIn = false;
            Mid = 0;
            UserName = "";
            SessionVerified = true;
            AuthVersion++;
            lastNavJson = null;
            lastNavAuthVersion = -1;
            favoriteFolders.Clear();
            favFoldersLoaded = false;
            favFoldersAuthVersion = -1;
            viewCache.Clear();
            dashCache.Clear();
            AuthChanged?.Invoke();
        }

        public IEnumerator StartQrLogin(Action<BilibiliQrStartResult> done)
        {
            var res = new BilibiliQrStartResult();
            string url = PassportOrigin + "/x/passport-login/web/qrcode/generate";
            JObject json = null;
            long code = 0;
            yield return SendJsonGet(url, (j, c, _, __) => { json = j; code = c; }, timeoutSec: 8);

            var data = json?["data"] as JObject;
            string qrKey = (string)data?["qrcode_key"] ?? "";
            string qrUrl = (string)data?["url"] ?? "";
            if (!string.IsNullOrEmpty(qrKey) && !string.IsNullOrEmpty(qrUrl))
            {
                res.Ok = true;
                res.QrCodeKey = qrKey;
                res.Url = qrUrl;
            }
            else
            {
                res.Ok = false;
                string msg = (string)json?["message"] ?? "";
                res.Error = !string.IsNullOrEmpty(msg) ? msg : (code == 0 ? "无法连接 B站登录服务，请检查网络" : $"登录码获取失败 (HTTP {code})");
            }
            done?.Invoke(res);
        }

        public IEnumerator PollQrLogin(string qrcodeKey, Action<BilibiliQrPollResult> done)
        {
            var res = new BilibiliQrPollResult();
            if (string.IsNullOrWhiteSpace(qrcodeKey))
            {
                res.Status = "expired";
                res.Message = "登录码已失效，请重新获取";
                done?.Invoke(res);
                yield break;
            }

            string pollUrl = PassportOrigin + "/x/passport-login/web/qrcode/poll?qrcode_key=" + Uri.EscapeDataString(qrcodeKey);
            JObject json = null;
            long httpCode = 0;
            List<string> setCookies = null;
            yield return SendJsonGet(pollUrl, (j, c, sc, _) => { json = j; httpCode = c; setCookies = sc; },
                captureSetCookies: true, timeoutSec: 8);

            if (json == null)
            {
                res.Status = "error";
                res.Message = httpCode == 0 ? "网络连接异常，请稍候" : $"状态查询失败 (HTTP {httpCode})";
                done?.Invoke(res);
                yield break;
            }

            var data = json["data"] as JObject;
            int qrCode = (int?)data?["code"] ?? -1;
            string msg = (string)data?["message"] ?? "";

            if (qrCode == 86101)
            {
                res.Status = "waiting";
                res.Message = string.IsNullOrEmpty(msg) ? "请用哔哩哔哩手机客户端扫码" : msg;
                done?.Invoke(res);
                yield break;
            }
            if (qrCode == 86090)
            {
                res.Status = "scanned";
                res.Message = string.IsNullOrEmpty(msg) ? "已扫码，请在手机上确认" : msg;
                done?.Invoke(res);
                yield break;
            }
            if (qrCode == 86038)
            {
                res.Status = "expired";
                res.Message = string.IsNullOrEmpty(msg) ? "登录码已过期，请重新获取" : msg;
                done?.Invoke(res);
                yield break;
            }
            if (qrCode != 0)
            {
                res.Status = "waiting";
                res.Message = string.IsNullOrEmpty(msg) ? $"等待确认 ({qrCode})" : msg;
                done?.Invoke(res);
                yield break;
            }

            // Confirmed (code == 0): capture ALL Set-Cookie headers + fallback query params on confirmation url.
            var candidateJar = new List<BilibiliCookieEntry>();
            // Carry over existing visitor buvid3/buvid4/b_nut identity.
            foreach (var existing in cookies)
            {
                if (existing != null && IsVisitorCookieName(existing.name))
                    UpsertCookie(candidateJar, existing);
            }

            if (setCookies != null)
            {
                for (int i = 0; i < setCookies.Count; i++)
                {
                    var parsed = ParseSetCookie(setCookies[i], ".bilibili.com");
                    if (parsed != null) UpsertCookie(candidateJar, parsed);
                }
            }

            // Fallback: extract auth cookies from confirmation redirect url query parameters if missing.
            string confirmUrl = (string)data?["url"] ?? "";
            if (!string.IsNullOrEmpty(confirmUrl) && Uri.TryCreate(confirmUrl, UriKind.Absolute, out var confirmUri))
            {
                var qParams = ParseQueryString(confirmUri.Query, plusAsSpace: false);
                long fallbackExp = 0;
                if (qParams.TryGetValue("Expires", out string expStr) &&
                    long.TryParse(expStr, NumberStyles.Integer, CultureInfo.InvariantCulture, out long expVal) && expVal > 0)
                {
                    fallbackExp = expVal < 1_000_000_000L
                        ? DateTimeOffset.UtcNow.ToUnixTimeSeconds() + expVal
                        : expVal;
                }
                string[] knownAuthCookies = { "SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid" };
                for (int i = 0; i < knownAuthCookies.Length; i++)
                {
                    string ck = knownAuthCookies[i];
                    if (string.IsNullOrEmpty(GetCookieValue(candidateJar, ck)) &&
                        qParams.TryGetValue(ck, out string val) && !string.IsNullOrEmpty(val))
                    {
                        UpsertCookie(candidateJar, new BilibiliCookieEntry
                        {
                            name = ck,
                            value = val,
                            domain = ".bilibili.com",
                            path = "/",
                            secure = true,
                            expiresAtEpochSec = fallbackExp
                        });
                    }
                }
            }

            if (!HasAuthCookie(candidateJar))
            {
                res.Status = "failed";
                res.Message = "未收到有效登录凭据，请重试";
                done?.Invoke(res);
                yield break;
            }

            yield return VerifyAndCommitCandidateJar(candidateJar, res, "登录态校验未通过，请重试");
            done?.Invoke(res);
        }

        /// <summary>
        /// Builds a semicolon-delimited visitor cookie header (buvid3/buvid4/b_nut) to pre-seed
        /// the offscreen login WebView so Bilibili's passport risk checks see a consistent device session.
        /// </summary>
        public string GetVisitorCookieSeedHeader()
        {
            PruneExpiredCookies(cookies);
            var sb = new System.Text.StringBuilder();
            for (int i = 0; i < cookies.Count; i++)
            {
                var c = cookies[i];
                if (c == null || !IsVisitorCookieName(c.name) || string.IsNullOrEmpty(c.value)) continue;
                if (sb.Length > 0) sb.Append("; ");
                sb.Append(c.name).Append('=').Append(c.value);
            }
            return sb.ToString();
        }

        /// <summary>
        /// Validates and commits a semicolon-delimited Cookie header captured from the in-headset
        /// Bilibili WebView login flow, encrypting verified cookies into Android Keystore.
        /// </summary>
        public IEnumerator CompleteCookieHeaderLogin(string rawCookieHeader, Action<BilibiliQrPollResult> done)
        {
            var res = new BilibiliQrPollResult();
            if (string.IsNullOrWhiteSpace(rawCookieHeader))
            {
                res.Status = "failed";
                res.Message = "未收到有效登录凭据";
                done?.Invoke(res);
                yield break;
            }

            var candidateJar = new List<BilibiliCookieEntry>();
            foreach (var existing in cookies)
            {
                if (existing != null && IsVisitorCookieName(existing.name))
                    UpsertCookie(candidateJar, existing);
            }

            long defaultExp = DateTimeOffset.UtcNow.ToUnixTimeSeconds() + 180L * 86400L;
            string[] pairs = rawCookieHeader.Split(';');
            for (int i = 0; i < pairs.Length; i++)
            {
                string part = pairs[i].Trim();
                int eq = part.IndexOf('=');
                if (eq <= 0) continue;
                string ckName = part.Substring(0, eq).Trim();
                string ckVal = part.Substring(eq + 1).Trim();
                if (string.IsNullOrEmpty(ckName) || string.IsNullOrEmpty(ckVal)) continue;
                if (ckName.Equals("Domain", StringComparison.OrdinalIgnoreCase) ||
                    ckName.Equals("Path", StringComparison.OrdinalIgnoreCase) ||
                    ckName.Equals("Expires", StringComparison.OrdinalIgnoreCase) ||
                    ckName.Equals("Max-Age", StringComparison.OrdinalIgnoreCase) ||
                    ckName.Equals("SameSite", StringComparison.OrdinalIgnoreCase) ||
                    ckName.Equals("Secure", StringComparison.OrdinalIgnoreCase) ||
                    ckName.Equals("HttpOnly", StringComparison.OrdinalIgnoreCase))
                    continue;
                if (ckName.Equals("SESSDATA", StringComparison.OrdinalIgnoreCase) && ckVal.IndexOf(',') >= 0)
                    ckVal = ckVal.Replace(",", "%2C");
                UpsertCookie(candidateJar, new BilibiliCookieEntry
                {
                    name = ckName,
                    value = ckVal,
                    domain = ".bilibili.com",
                    path = "/",
                    secure = true,
                    expiresAtEpochSec = defaultExp
                });
            }

            if (!HasAuthCookie(candidateJar))
            {
                res.Status = "failed";
                res.Message = "未检测到 B站登录 Cookie";
                done?.Invoke(res);
                yield break;
            }

            yield return VerifyAndCommitCandidateJar(candidateJar, res, "登录态校验未通过，请重新登录");
            done?.Invoke(res);
        }

        IEnumerator VerifyAndCommitCandidateJar(List<BilibiliCookieEntry> candidateJar, BilibiliQrPollResult res, string failMessage)
        {
            JObject navJson = null;
            yield return SendJsonGet(ApiOrigin + "/x/web-interface/nav", (j, _, __, ___) => navJson = j,
                cookieJarOverride: candidateJar, timeoutSec: 8);

            var navData = navJson?["data"] as JObject;
            UpdateWbiKeysFromNavData(navData);
            bool verified = navJson != null && ((int?)navJson["code"] ?? -1) == 0 &&
                            (bool?)navData?["isLogin"] == true && ((long?)navData?["mid"] ?? 0L) > 0L;

            if (!verified)
            {
                res.Status = "failed";
                res.Message = failMessage;
                yield break;
            }

            long verifiedMid = (long)navData["mid"];
            string verifiedName = ((string)navData["uname"] ?? "").Trim();
            if (string.IsNullOrEmpty(verifiedName)) verifiedName = "UID " + verifiedMid;

            res.Verified = true;
            if (!SavePersistedCookies(candidateJar))
            {
                res.Status = "failed";
                res.Message = "B站登录态加密保存失败";
                yield break;
            }
            UnityWebRequest.ClearCookieCache();
            cookies.Clear();
            cookies.AddRange(candidateJar);

            LoggedIn = true;
            Mid = verifiedMid;
            UserName = verifiedName;
            SessionVerified = true;
            AuthVersion++;
            lastNavJson = null;
            lastNavAuthVersion = -1;
            favoriteFolders.Clear();
            favFoldersLoaded = false;
            favFoldersAuthVersion = -1;
            viewCache.Clear();
            dashCache.Clear();
            AuthChanged?.Invoke();

            res.Status = "confirmed";
            res.LoggedIn = true;
            res.Mid = verifiedMid;
            res.UserName = verifiedName;
            res.Message = "B站登录成功：" + verifiedName;
        }

        public IEnumerator ReportPlaybackHeartbeat(long aid, long cid, long playedSeconds, long epId = 0, long seasonId = 0)
        {
            if (!LoggedIn || cid <= 0 || (aid <= 0 && epId <= 0)) yield break;
            string csrf = GetCookieValue(cookies, "bili_jct");
            if (string.IsNullOrEmpty(csrf)) yield break;

            var form = new Dictionary<string, string>(StringComparer.Ordinal)
            {
                ["cid"] = cid.ToString(CultureInfo.InvariantCulture),
                ["played_time"] = Math.Max(0L, playedSeconds).ToString(CultureInfo.InvariantCulture),
                ["csrf"] = csrf
            };
            if (aid > 0)
                form["aid"] = aid.ToString(CultureInfo.InvariantCulture);
            if (epId > 0)
            {
                form["epid"] = epId.ToString(CultureInfo.InvariantCulture);
                if (seasonId > 0)
                    form["sid"] = seasonId.ToString(CultureInfo.InvariantCulture);
                form["type"] = "4";
                form["sub_type"] = "1";
            }

            yield return SendFormPost(ApiOrigin + "/x/click-interface/web/heartbeat", form, null, timeoutSec: 8);
        }
    }
}
