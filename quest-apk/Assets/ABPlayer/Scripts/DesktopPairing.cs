using System;
using System.Collections;
using System.Collections.Generic;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine.Networking;

namespace ABPlayer
{
    // A receipt is derived only from the requested items of this one packet.
    // The packet, tokens and cookie never go into a log or the receipt.
    internal sealed class DesktopPairing
    {
        const int Protocol = 2;

        sealed class Item
        {
            internal bool Requested, Saved, Verified;
            internal string Message = "";
            internal bool Failed => Requested && !(Saved && Verified);
            internal JObject Receipt() => new JObject
            {
                ["requested"] = Requested, ["saved"] = Saved,
                ["verified"] = Verified, ["message"] = Message
            };
        }

        readonly Item avm = new(), spatial = new(), bili = new(), external = new();
        string desktopId, desktopName, sessionId, avmOrigin, spatialOrigin, token, cookie;
        string extName, extOrigin, extDialect, extAuthMode, extSecret;
        bool trustedUsb;
        bool? avmEnabled;
        Guid desktop;

        static bool ValidField(string value, int limit)
        {
            if (value == null || value.Length > limit) return false;
            foreach (char c in value)
                if (char.IsControl(c) || char.GetUnicodeCategory(c) == System.Globalization.UnicodeCategory.Format)
                    return false;
            return true;
        }

        internal static DesktopPairing Parse(string body)
        {
            if (string.IsNullOrEmpty(body) || body.Length > 65536) return null;
            JObject json;
            try
            {
                json = JObject.Parse(body, new JsonLoadSettings { DuplicatePropertyNameHandling = DuplicatePropertyNameHandling.Error });
            }
            catch (JsonException) { return null; }
            if (json["protocol_version"]?.Type != JTokenType.Integer || json["protocol_version"].ToString() != Protocol.ToString())
                return null;
            string Read(string key) => json[key] == null ? "" : json[key].Type == JTokenType.String ? (string)json[key] : null;
            bool? parsedAvmEnabled = null;
            var avmEnabledToken = json["avm_enabled"];
            if (avmEnabledToken != null)
            {
                if (avmEnabledToken.Type != JTokenType.Boolean) return null;
                parsedAvmEnabled = (bool)avmEnabledToken;
            }
            var packet = new DesktopPairing
            {
                sessionId = Read("session_id"), desktopId = Read("desktop_id"), desktopName = Read("desktop_name"),
                avmOrigin = Read("avm_origin"), spatialOrigin = Read("spatial_origin"),
                token = Read("avm_token"), cookie = Read("bilibili_cookie"),
                extName = Read("ext_source_name"), extOrigin = Read("ext_source_origin"),
                extDialect = Read("ext_source_dialect"), extAuthMode = Read("ext_source_auth_mode"),
                extSecret = Read("ext_source_secret"),
                trustedUsb = json["trusted_usb"]?.Type == JTokenType.Boolean && (bool)json["trusted_usb"],
                avmEnabled = parsedAvmEnabled
            };
            if (!Guid.TryParseExact(packet.desktopId, "D", out packet.desktop) || packet.desktop == Guid.Empty
                || !ValidField(packet.sessionId, 128) || string.IsNullOrWhiteSpace(packet.sessionId)
                || !ValidField(packet.desktopName, 128) || string.IsNullOrWhiteSpace(packet.desktopName)
                || !ValidField(packet.avmOrigin, 512) || !ValidField(packet.spatialOrigin, 512)
                || !ValidField(packet.token, 4096) || !ValidField(packet.cookie, 32768)
                || !ValidField(packet.extName, 64) || !ValidField(packet.extOrigin, 512)
                || !ValidField(packet.extDialect, 64) || !ValidField(packet.extAuthMode, 32)
                || !ValidField(packet.extSecret, 4096)) return null;
            packet.avm.Requested = packet.avmOrigin.Length > 0;
            packet.spatial.Requested = packet.spatialOrigin.Length > 0;
            packet.bili.Requested = packet.cookie.Length > 0;
            packet.external.Requested = packet.extOrigin.Length > 0;
            if (!packet.external.Requested && packet.extSecret.Length > 0)
                return null;
            if (!packet.avm.Requested && (packet.token.Length > 0 || !(packet.spatial.Requested || packet.bili.Requested || packet.external.Requested)))
                return null;
            ConnectionSettingsStore.TryOrigin(packet.avmOrigin, out packet.avmOrigin);
            ConnectionSettingsStore.TryOrigin(packet.spatialOrigin, out packet.spatialOrigin);
            if (packet.external.Requested)
                ExternalSourceRules.TryNormalizeOrigin(packet.extOrigin, out packet.extOrigin);
            return packet;
        }

        internal bool NeedsConsent(ConnectionSettingsStore store, bool loopbackTransport = false, ExternalSourceStore externalStore = null)
        {
            if (loopbackTransport && trustedUsb) return false;
            return !store.IsTrusted(desktop)
                || (avm.Requested && (avmOrigin.Length == 0 || avmOrigin != store.AvmOrigin))
                || (spatial.Requested && (spatialOrigin.Length == 0 || spatialOrigin != store.SpatialOrigin))
                || (external.Requested && (extOrigin.Length == 0 || externalStore == null || extOrigin != externalStore.RemoteOrigin || ExternalSourceRules.NormalizeAuthMode(extAuthMode) != externalStore.RemoteAuthMode));
        }

        internal string ConsentText(string pairUrl)
        {
            var lines = new List<string> { desktopName + "   ·   " + new Uri(pairUrl).Authority };
            if (avm.Requested) lines.Add((avmEnabled == false ? "PC 文件夹服务" : "AVM 片匣") + (token.Length > 0 ? "与令牌" : "") + "   " + Display(avmOrigin));
            if (spatial.Requested) lines.Add("PC 3D 转换   " + Display(spatialOrigin));
            if (bili.Requested) lines.Add("B站账号同步（登录态）");
            if (external.Requested) lines.Add("第三方源" + (extSecret.Length > 0 ? "与鉴权" : "") + "   " + Display(extOrigin));
            return string.Join("\n", lines);
        }

        static string Display(string origin) => string.IsNullOrEmpty(origin) ? "无效地址" : origin;

        static IEnumerator Probe(Item item, string origin, string accessToken, bool isAvm, Action<Guid> onVerified)
        {
            item.Message = isAvm ? "AVM 片匣验证失败" : "PC 3D 转换验证失败";
            if (origin.Length == 0) yield break;
            using var request = UnityWebRequest.Get(origin + (isAvm ? "/api/quest/verify" : "/api/spatial/health"));
            request.timeout = 6;
            request.redirectLimit = 0;
            if (accessToken.Length > 0) request.SetRequestHeader("X-Access-Token", accessToken);
            yield return request.SendWebRequest();
            if (request.result != UnityWebRequest.Result.Success || request.responseCode != 200) yield break;
            JObject json;
            try { json = JObject.Parse(request.downloadHandler.text ?? ""); }
            catch (JsonException) { yield break; }
            bool True(string key) => json[key]?.Type == JTokenType.Boolean && (bool)json[key];
            var id = json[isAvm ? "library_id" : "avm_library_id"];
            if (!True("ok") || (!isAvm && !True("avm_library_match")) || id?.Type != JTokenType.String
                || !Guid.TryParseExact((string)id, "D", out var library) || library == Guid.Empty) yield break;
            item.Verified = true;
            item.Message = "";
            onVerified(library);
        }

        internal IEnumerator Apply(NetworkManager network)
        {
            var store = network.Connections;
            Guid avmLibrary = default, spatialLibrary = default;
            if (avm.Requested)
                yield return Probe(avm, avmOrigin, token.Length > 0 ? token : store.TokenFor(avmOrigin),
                    true, id => avmLibrary = id);
            if (spatial.Requested)
            {
                string paired = avm.Requested ? avmOrigin : store.AvmOrigin;
                string credential = avm.Verified && token.Length > 0 ? token : store.TokenFor(paired);
                if (ConnectionSettingsStore.PairedHost(paired, spatialOrigin) && credential.Length > 0)
                    yield return Probe(spatial, spatialOrigin, credential, false, id => spatialLibrary = id);
                else spatial.Message = "请先配对同一台电脑的 AVM 片匣";
            }

            if (avm.Verified && spatial.Verified && avmLibrary != spatialLibrary)
            {
                avm.Verified = spatial.Verified = false;
                avm.Message = spatial.Message = "两个服务连接的 AVM 片匣不一致";
            }
            if (avm.Verified && !(avm.Saved = store.TrySaveAvm(avmOrigin, token, out _)))
                avm.Message = "AVM 片匣设置保存失败";
            if (spatial.Verified && !(spatial.Saved = store.TrySaveSpatial(spatialOrigin, out _)))
                spatial.Message = "PC 3D 转换设置保存失败";
            bool appliedAvmEnabled = false;
            if (avmEnabled.HasValue && (avm.Saved || (!avm.Requested && spatial.Saved)))
            {
                store.AvmEnabled = avmEnabled.Value;
                appliedAvmEnabled = true;
            }
            if (avm.Saved || spatial.Saved || appliedAvmEnabled) network.ApplyConnectionSettings();

            if (bili.Requested)
            {
                BilibiliQrPollResult login = null;
                yield return network.Catalog.Bilibili.CompleteCookieHeaderLogin(cookie, result => login = result);
                bili.Verified = login?.Verified == true;
                bili.Saved = login?.Status == "confirmed";
                if (bili.Failed) bili.Message = bili.Verified ? "B站登录态加密保存失败" : "B站登录态验证失败";
            }
            if (!appliedAvmEnabled && avmEnabled.HasValue && !avm.Requested && !spatial.Requested && bili.Saved)
            {
                store.AvmEnabled = avmEnabled.Value;
                network.ApplyConnectionSettings();
            }
            if (external.Requested)
            {
                bool extOk = false;
                string extMsg = "";
                yield return network.ExternalSources.VerifyRemoteEndpoint(extOrigin, extAuthMode, extSecret, (ok, msg) => { extOk = ok; extMsg = msg; });
                external.Verified = extOk;
                if (extOk)
                {
                    external.Saved = network.ExternalSources.TrySaveRemote(extName, extOrigin, extDialect, extAuthMode, extSecret, out var saveMsg);
                    external.Message = external.Saved ? "" : saveMsg;
                }
                else
                {
                    external.Message = string.IsNullOrEmpty(extMsg) ? "第三方源验证失败" : extMsg;
                }
            }
            if ((avm.Saved || spatial.Saved || bili.Saved || external.Saved) && !store.IsTrusted(desktop))
                store.Trust(desktop);
        }

        internal JObject Receipt(string decision)
        {
            bool ok = decision == "allow" && !avm.Failed && !spatial.Failed && !bili.Failed && !external.Failed;
            string status = decision == "allow" ? (ok ? "applied" : "partial") : decision;
            string message = status switch
            {
                "applied" => "同步成功",
                "rejected" => "已拒绝本次同步",
                "cancelled" => "本次同步已取消",
                _ => avm.Failed ? avm.Message : spatial.Failed ? spatial.Message : bili.Failed ? bili.Message : external.Message
            };
            var results = new JObject
            {
                ["avm"] = avm.Receipt(), ["spatial"] = spatial.Receipt(), ["bilibili"] = bili.Receipt()
            };
            if (external.Requested) results["external_source"] = external.Receipt();
            return new JObject
            {
                ["protocol_version"] = Protocol, ["session_id"] = sessionId,
                ["desktop_id"] = desktopId, ["desktop_name"] = desktopName,
                ["ok"] = ok, ["status"] = status, ["message"] = message,
                ["results"] = results
            };
        }
    }
}
