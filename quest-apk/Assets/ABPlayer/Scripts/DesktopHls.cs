#if UNITY_EDITOR_WIN || UNITY_STANDALONE_WIN
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.Networking;
using UnityEngine.Video;
using Object = UnityEngine.Object;

namespace ABPlayer
{
    // Windows Media Foundation has no per-URL request-header API. Stream authenticated
    // requests through a session-owned loopback URL, including its byte Range and HEAD probes.
    internal sealed class DesktopHttp : IDisposable
    {
        readonly HttpListener listener = new();
        readonly HttpClient client = new(new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false });
        readonly CancellationTokenSource stop = new();
        readonly Dictionary<string, Uri> routes = new();
        readonly Dictionary<Uri, string> aliases = new();
        readonly Uri origin;
        readonly IReadOnlyDictionary<string,string> headers;
        readonly string prefix;

        internal DesktopHttp(string url, IReadOnlyDictionary<string,string> headers)
        {
            origin = new Uri(url);
            this.headers = new Dictionary<string,string>(headers);
            // Reserve an ephemeral loopback port. Retry if another listener wins the handoff.
            for (int attempt = 0; ; attempt++)
            {
                var port = new TcpListener(IPAddress.Loopback, 0);
                port.Start();
                int number = ((IPEndPoint)port.LocalEndpoint).Port;
                port.Stop();
                prefix = $"http://127.0.0.1:{number}/{Guid.NewGuid():N}/";
                listener.Prefixes.Clear();
                listener.Prefixes.Add(prefix);
                try { listener.Start(); break; }
                catch (HttpListenerException) when (attempt < 2) { }
            }
            _ = Listen();
        }
        internal string Address(Uri resource)
        {
            if (resource.IsFile) return resource.AbsoluteUri;
            lock (routes)
            {
                if (aliases.TryGetValue(resource, out string existing)) return existing;
                string url = prefix + Guid.NewGuid().ToString("N") + Path.GetExtension(resource.AbsolutePath);
                aliases[resource] = url;
                routes[new Uri(url).AbsolutePath] = resource;
                return url;
            }
        }
        async Task Listen()
        {
            try
            {
                while (listener.IsListening) _ = Forward(await listener.GetContextAsync().ConfigureAwait(false));
            }
            catch (HttpListenerException) when (!listener.IsListening) { }
            catch (ObjectDisposedException) { }
        }
        static bool IsCrossOriginMediaHeaderSafe(string name) =>
            string.Equals(name, "Referer", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(name, "User-Agent", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(name, "Origin", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(name, "Accept", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(name, "Accept-Language", StringComparison.OrdinalIgnoreCase);

        async Task Forward(HttpListenerContext connection)
        {
            var response = connection.Response;
            try
            {
                var incoming = connection.Request;
                Uri target;
                lock (routes) routes.TryGetValue(incoming.Url.AbsolutePath, out target);
                if (target == null || (incoming.HttpMethod != "GET" && incoming.HttpMethod != "HEAD"))
                { response.StatusCode = 404; return; }
                for (int hop = 0; hop < 8; hop++)
                {
                    using var request = new HttpRequestMessage(new HttpMethod(incoming.HttpMethod), target);
                    if (incoming.Headers["Range"] != null) request.Headers.TryAddWithoutValidation("Range", incoming.Headers["Range"]);
                    bool sameOrigin = ConnectionSettingsStore.SameMediaOrigin(origin, target);
                    foreach (var h in headers)
                        if (sameOrigin || IsCrossOriginMediaHeaderSafe(h.Key))
                            request.Headers.TryAddWithoutValidation(h.Key, h.Value);
                    using var remote = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, stop.Token).ConfigureAwait(false);
                    int code = (int)remote.StatusCode;
                    if (code >= 300 && code < 400 && remote.Headers.Location != null)
                    {
                        target = new Uri(target, remote.Headers.Location);
                        if (target.Scheme != "http" && target.Scheme != "https") break;
                        continue;
                    }
                    response.StatusCode = code;
                    response.ContentType = remote.Content.Headers.ContentType?.ToString() ?? "application/octet-stream";
                    if (remote.Content.Headers.ContentLength is long length) response.ContentLength64 = length;
                    else response.SendChunked = true;
                    if (remote.Content.Headers.ContentRange != null) response.Headers["Content-Range"] = remote.Content.Headers.ContentRange.ToString();
                    if (remote.Headers.AcceptRanges.Count > 0) response.Headers["Accept-Ranges"] = string.Join(",", remote.Headers.AcceptRanges);
                    response.Headers["X-ABPlayer-Media-Base"] = target.AbsoluteUri;
                    if (incoming.HttpMethod == "GET") {
                        using var stream = await remote.Content.ReadAsStreamAsync().ConfigureAwait(false);
                        await stream.CopyToAsync(response.OutputStream, 65536, stop.Token).ConfigureAwait(false);
                    }
                    return;
                }
                response.StatusCode = 502;
            }
            catch (Exception) { try { response.Abort(); } catch (ObjectDisposedException) { } }
            finally { try { response.Close(); } catch (ObjectDisposedException) { } }
        }
        public void Dispose() { stop.Cancel(); listener.Close(); client.Dispose(); }
    }

    // The spatial service publishes independently decodable MPEG-TS segments, including a growing EVENT.
    // Windows Media Foundation can seek a finalized local MP4. Keep only the current and next one.
    internal sealed class DesktopHls : IDisposable
    {
        sealed class Segment
        {
            internal Uri Uri;
            internal double Start, Duration;
        }

        readonly Transform parent;
        readonly Action<Texture> present;
        readonly Action buffering, ended;
        readonly DesktopHttp media;
        readonly List<Segment> segments = new List<Segment>();
        Uri manifest;
        UnityWebRequest playlist;
        Clip current, next, lastFrame;
        FileStream lease;
        string directory;
        long firstSequence;
        int index, serial, manifestFailures, redirects;
        double retryAt, pollPeriod = 1, firstPoll = -1, offset;
        float? deferredSeek;
        double? deferredSeconds;
        float volume = 1, playbackSpeed = 1f;
        bool complete, playing = true, endReported, compatibilityCodec;

        internal string Error { get; private set; }
        internal double Duration { get; private set; }
        internal double Position => endReported ? Duration : index < segments.Count
            ? segments[index].Start + (current != null && current.Activated ? current.Position : offset) : Duration;

        internal static bool Handles(string url)
        {
            return (Application.platform == RuntimePlatform.WindowsEditor || Application.platform == RuntimePlatform.WindowsPlayer)
                && Uri.TryCreate(url, UriKind.Absolute, out var uri)
                && (uri.IsFile || uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps)
                && uri.AbsolutePath.EndsWith(".m3u8", StringComparison.OrdinalIgnoreCase);
        }

        internal DesktopHls(string url, Transform parent, Action<Texture> present, Action buffering, Action ended, DesktopHttp media = null)
        {
            manifest = new Uri(url);
            this.parent = parent;
            this.present = present;
            this.buffering = buffering;
            this.ended = ended;
            this.media = media;
        }

        internal void Tick(double now)
        {
            if (Error != null) return;
            try
            {
                if (directory == null)
                {
                    string cacheRoot = Application.temporaryCachePath;
#if UNITY_EDITOR_WIN
                    cacheRoot = Environment.GetEnvironmentVariable("ABPLAYER_VERIFY_SCRATCH") ?? cacheRoot;
#endif
                    OpenCache(Path.Combine(cacheRoot, "ABPlayer.DesktopHls"));
                }
                PollManifest(now);
                if (Error != null || segments.Count == 0) return;
                if (deferredSeconds is double seconds) {
                    if (!complete && seconds >= Duration) return;
                    SeekSeconds(seconds);
                }
                if (deferredSeek.HasValue) Seek(deferredSeek.Value);
                if (current == null) current = OpenClip(index, now);
                current.Tick(now);
                if (current.Error != null) { Error = current.Error; return; }
                if (current.Ready && !current.Activated) current.Activate(offset, playing);
                if (current.Player && lastFrame == null && next == null && index + 1 < segments.Count)
                    next = OpenClip(index + 1, now);
                next?.Tick(now);
                if (!playing || !current.AtEnd || endReported) return;
                if (next != null && next.Error != null) { Error = next.Error; return; }
                if (next != null && next.Ready)
                {
                    lastFrame = current;
                    current = next;
                    next = null;
                    index++;
                    offset = 0;
                    current.Activate(0, true);
                }
                else if (complete && index == segments.Count - 1)
                {
                    endReported = true;
                    playing = false;
                    ended();
                }
                else buffering();
            }
            catch (Win32Exception) { Error = "无法启动 FFmpeg，请将 ffmpeg.exe 加入 Windows PATH 后重新打开视频"; }
            catch (Exception) { Error = "无法读取 HLS 播放列表或创建本地预览文件"; }
        }

        internal void SetPlaying(bool value)
        {
            playing = value;
            if (value && endReported) Seek(0);
            else if (current != null && current.Activated && !current.AtEnd)
            {
                current.SetPlaying(value);
            }
        }

        internal void Seek(float fraction)
        {
            if (Duration <= 0) { deferredSeek = fraction; return; }
            deferredSeek = null;
            endReported = false;
            double goal = Math.Max(0, Math.Min(Duration, fraction * Duration));
            int target = segments.FindLastIndex(s => s.Start <= goal);
            var segment = segments[target];
            offset = Math.Min(goal - segment.Start, Math.Max(0, segment.Duration - 0.001));
            if (target != index)
            {
                if (current != null && current.HasFrame)
                {
                    if (current.Player) current.Player.Pause();
                    lastFrame?.Dispose();
                    lastFrame = current;
                }
                else current?.Dispose();
                current = target == index + 1 ? next : null;
                if (current != next) next?.Dispose();
                next = null;
                index = target;
            }
            if (current != null && current.Ready) current.Activate(offset, playing);
            buffering();
        }

        internal void SeekSeconds(double seconds)
        {
            if (Duration <= 0 || !complete && seconds >= Duration) { deferredSeconds = seconds; return; }
            deferredSeconds = null;
            Seek((float)(seconds/Duration));
        }

        internal void SetVolume(float value)
        {
            volume = value;
            if (current?.Player && current.Player.isPrepared && current.Player.audioTrackCount > 0)
                current.Player.SetDirectAudioVolume(0, value);
        }

        internal void SetPlaybackSpeed(float speed)
        {
            playbackSpeed = Mathf.Clamp(speed, 0.25f, 3f);
            if (current?.Player && (!current.Player.isPrepared || current.Player.canSetPlaybackSpeed))
                current.Player.playbackSpeed = playbackSpeed;
            if (next?.Player && (!next.Player.isPrepared || next.Player.canSetPlaybackSpeed))
                next.Player.playbackSpeed = playbackSpeed;
        }

        void Present(Clip clip, Texture texture)
        {
            if (current != clip) return;
            present(texture);
            lastFrame?.Dispose();
            lastFrame = null;
        }

        void PollManifest(double now)
        {
            if (complete) return;
            if (firstPoll < 0) firstPoll = now;
            if (segments.Count == 0 && now - firstPoll > 25) { Error = "等待首个 HLS 片段超时"; return; }
            if (playlist == null)
            {
                if (now < retryAt) return;
                playlist = UnityWebRequest.Get(media?.Address(manifest) ?? manifest.AbsoluteUri);
                playlist.timeout = 12;
                if (!manifest.IsFile) playlist.SetRequestHeader("Cache-Control", "no-cache");
                playlist.SendWebRequest();
                return;
            }
            if (!playlist.isDone) return;
            var request = playlist;
            playlist = null;
            using (request)
            {
                retryAt = now + pollPeriod;
                if (request.result != UnityWebRequest.Result.Success)
                {
                    if (++manifestFailures >= 3 && (current == null || current.AtEnd && next == null))
                        Error = "读取 HLS 播放列表失败";
                    return;
                }
                manifestFailures = 0;
                var baseUri = new Uri(media != null ? request.GetResponseHeader("X-ABPlayer-Media-Base") ?? manifest.AbsoluteUri : request.url);
                ReadPlaylist(baseUri, request.downloadHandler.text);
            }
        }

        void ReadPlaylist(Uri baseUri, string text)
        {
            var lines = text.TrimStart('\uFEFF').Split('\n');
            if (lines.Length == 0 || lines[0].Trim() != "#EXTM3U") { Error = "HLS 播放列表格式无效"; return; }
            long sequence = 0, bandwidth = -1, bestBandwidth = -1, pixels = 0, bestPixels = -1;
            Uri variant = null;
            double seconds = 0;
            foreach (string raw in lines)
            {
                string line = raw.Trim();
                if (line.Length == 0) continue;
                if (line.StartsWith("#EXTINF:", StringComparison.Ordinal))
                    double.TryParse(line.Substring(8).Split(',')[0], NumberStyles.Float, CultureInfo.InvariantCulture, out seconds);
                else if (line.StartsWith("#EXT-X-MEDIA-SEQUENCE:", StringComparison.Ordinal))
                    long.TryParse(line.Substring(22), out sequence);
                else if (line.StartsWith("#EXT-X-TARGETDURATION:", StringComparison.Ordinal)
                    && int.TryParse(line.Substring(22), out int target))
                    pollPeriod = Math.Max(0.5, Math.Min(3, target / 2.0));
                else if (line.StartsWith("#EXT-X-STREAM-INF:", StringComparison.Ordinal))
                {
                    bandwidth = pixels = 0;
                    foreach (var attribute in line.Substring(18).Split(','))
                    {
                        if (attribute.StartsWith("BANDWIDTH=", StringComparison.Ordinal))
                            long.TryParse(attribute.Substring(10), out bandwidth);
                        else if (attribute.StartsWith("RESOLUTION=", StringComparison.Ordinal))
                        {
                            var size = attribute.Substring(11).Split('x');
                            if (size.Length == 2 && int.TryParse(size[0], out int w) && int.TryParse(size[1], out int h))
                                pixels = (long)w * h;
                        }
                    }
                }
                else if (line == "#EXT-X-ENDLIST") complete = true;
                else if (line.StartsWith("#EXT-X-MAP:", StringComparison.Ordinal)
                    || line.StartsWith("#EXT-X-BYTERANGE:", StringComparison.Ordinal)
                    || line.StartsWith("#EXT-X-KEY:", StringComparison.Ordinal) && !line.Contains("METHOD=NONE")
                    || line.StartsWith("#EXT-X-MEDIA:", StringComparison.Ordinal) && line.Contains("TYPE=AUDIO") && line.Contains("URI="))
                {
                    Error = "此桌面预览需要独立的 MPEG-TS 音视频片段";
                    return;
                }
                else if (line[0] != '#')
                {
                    if (!Uri.TryCreate(baseUri, line, out var uri) ||
                        !(uri.Scheme == Uri.UriSchemeHttp || uri.Scheme == Uri.UriSchemeHttps || baseUri.IsFile && uri.IsFile))
                    { Error = "HLS 片段地址无效"; return; }
                    if (bandwidth >= 0)
                    {
                        if (pixels > bestPixels || pixels == bestPixels && bandwidth > bestBandwidth)
                        { bestPixels = pixels; bestBandwidth = bandwidth; variant = uri; }
                        bandwidth = -1;
                        continue;
                    }
                    if (!(seconds > 0) || double.IsInfinity(seconds)) { Error = "HLS 片段时长无效"; return; }
                    if (segments.Count == 0) firstSequence = sequence;
                    long relative = sequence++ - firstSequence;
                    if (relative > segments.Count) { Error = "HLS 播放列表缺少连续片段"; return; }
                    if (relative == segments.Count)
                    {
                        segments.Add(new Segment { Uri = uri, Start = Duration, Duration = seconds });
                        Duration += seconds;
                    }
                    else if (relative >= 0) segments[(int)relative].Uri = uri;
                    seconds = 0;
                }
            }
            if (variant != null)
            {
                if (++redirects > 4) { Error = "HLS 播放列表嵌套过多"; return; }
                manifest = variant;
                retryAt = 0;
            }
            if (complete && segments.Count == 0) Error = "HLS 播放列表没有可用片段";
        }

        void OpenCache(string rootPath)
        {
            var root = Directory.CreateDirectory(rootPath);
            // Serialize publication with the sweep, including the interval before a new directory has its lease.
            using var gate = new Mutex(false, "ABPlayer.DesktopHls.CachePublication");
            try { gate.WaitOne(); }
            catch (AbandonedMutexException) { /* The abandoned publication can be recovered below. */ }
            try
            {
                directory = Directory.CreateDirectory(Path.Combine(root.FullName, Guid.NewGuid().ToString("N"))).FullName;
                lease = File.Open(Path.Combine(directory, ".lease"), FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None);
                foreach (var other in root.GetDirectories())
                {
                    if (other.FullName == directory || !Guid.TryParseExact(other.Name, "N", out _) ||
                        (other.Attributes & FileAttributes.ReparsePoint) != 0) continue;
                    try
                    {
                        var claim = File.Open(Path.Combine(other.FullName, ".lease"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
                        CloseCache(other.FullName, claim);
                    }
                    catch (IOException) { }
                    catch (UnauthorizedAccessException) { }
                }
            }
            finally { gate.ReleaseMutex(); }
        }

        Clip OpenClip(int number, double now)
        {
            string path = Path.Combine(directory, (++serial).ToString(CultureInfo.InvariantCulture));
            return new Clip(this, segments[number], path, now);
        }

        public void Dispose()
        {
            playing = false;
            if (playlist != null) { playlist.Abort(); playlist.Dispose(); playlist = null; }
            current?.Dispose();
            next?.Dispose();
            lastFrame?.Dispose();
            current = next = lastFrame = null;
            if (lease != null) CloseCache(directory, lease);
            lease = null;
            directory = null;
        }

        static void CloseCache(string path, FileStream claim)
        {
            bool RemoveMedia()
            {
                try
                {
                    var session = new DirectoryInfo(path);
                    foreach (var media in session.GetDirectories())
                        media.Delete((media.Attributes & FileAttributes.ReparsePoint) == 0);
                    foreach (var file in session.GetFiles())
                        if (!file.Name.Equals(".lease", StringComparison.OrdinalIgnoreCase)) file.Delete();
                    return true;
                }
                catch (IOException) { return false; }
                catch (UnauthorizedAccessException) { return false; }
            }

            void Finish(bool empty)
            {
                claim.Dispose();
                if (!empty) return; // Retain the marker for the next sweep if Windows still holds a clip.
                try { File.Delete(Path.Combine(path, ".lease")); Directory.Delete(path); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }

            if (RemoveMedia()) { Finish(true); return; }
            _ = Task.Run(async () =>
            {
                bool empty = false;
                try
                {
                    for (int i = 0; i < 16 && !empty; i++) { await Task.Delay(250); empty = RemoveMedia(); }
                }
                finally { Finish(empty); }
            });
        }

        static void RemoveDirectory(string path)
        {
            bool TryRemove()
            {
                try { Directory.Delete(path, true); return true; }
                catch (DirectoryNotFoundException) { return true; }
                catch (IOException) { return false; }
                catch (UnauthorizedAccessException) { return false; }
            }
            if (TryRemove()) return;
            // Media Foundation can release its handle several frames after VideoPlayer.Stop().
            _ = Task.Run(async () => { for (int i = 0; i < 16; i++) { await Task.Delay(250); if (TryRemove()) break; } });
        }

        sealed class Clip : IDisposable
        {
            readonly DesktopHls owner;
            readonly Segment segment;
            readonly string path;
            UnityWebRequest download;
            Process ffmpeg;
            double deadline, frameDeadline;
            bool h264, decoderFailed, waitingForFrame;
            internal VideoPlayer Player { get; private set; }
            internal bool Ready => Player && Player.isPrepared && !decoderFailed;
            internal bool Activated { get; private set; }
            internal bool HasFrame { get; private set; }
            internal bool AtEnd { get; private set; }
            internal string Error { get; private set; }
            internal double Position => AtEnd ? segment.Duration : Player && Player.time >= 0 ? Math.Min(segment.Duration, Player.time) : 0;

            internal Clip(DesktopHls owner, Segment segment, string path, double now)
            {
                this.owner = owner;
                this.segment = segment;
                this.path = path;
                Directory.CreateDirectory(path);
                try
                {
                    download = new UnityWebRequest(owner.media?.Address(segment.Uri) ?? segment.Uri.AbsoluteUri, "GET");
                    download.downloadHandler = new DownloadHandlerFile(Path.Combine(path, "input.ts"));
                    download.timeout = 30;
                    download.SendWebRequest();
                }
                catch { Dispose(); throw; }
                deadline = now + 35;
            }

            internal void Tick(double now)
            {
                if (Error != null) return;
                if (download != null)
                {
                    if (!download.isDone)
                    {
                        if (now > deadline) { Error = "等待 HLS 片段下载超时"; StopDownload(); }
                        return;
                    }
                    bool success = download.result == UnityWebRequest.Result.Success;
                    download.Dispose();
                    download = null;
                    if (!success) { Error = "无法下载 HLS 视频片段"; return; }
                    Convert(owner.compatibilityCodec, now);
                }
                else if (ffmpeg != null)
                {
                    if (!ffmpeg.HasExited)
                    {
                        if (now > deadline) { Error = "FFmpeg 处理 HLS 片段超时"; StopFfmpeg(); }
                        return;
                    }
                    bool success = ffmpeg.ExitCode == 0;
                    ffmpeg.Dispose();
                    ffmpeg = null;
                    if (!success) { RetryCodec(now); return; }
                    Player = MyVulkanSurfacePlugin.CreateDesktopDecoder(owner.parent);
                    Player.frameReady += Frame;
                    Player.seekCompleted += SeekCompleted;
                    Player.loopPointReached += End;
                    Player.errorReceived += DecoderError;
                    Player.url = new Uri(Path.Combine(path, h264 ? "compatible.mp4" : "video.mp4")).AbsoluteUri;
                    Player.Prepare();
                    deadline = now + 20;
                }
                else if (decoderFailed || Player && !Ready && now > deadline
                    || waitingForFrame && owner.playing && now > frameDeadline) RetryCodec(now);
            }

            void Convert(bool compatible, double now)
            {
                h264 = compatible;
                // Fixed arguments and local filenames keep network addresses and query credentials out of process listings.
                string codec = h264 ? "-c:v libx264 -preset ultrafast -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k compatible.mp4"
                    : "-c copy video.mp4";
                ffmpeg = Process.Start(new ProcessStartInfo
                {
                    FileName = "ffmpeg.exe", WorkingDirectory = path, UseShellExecute = false, CreateNoWindow = true,
                    Arguments = "-nostdin -hide_banner -loglevel error -y -i input.ts -map 0:v:0 -map 0:a:0? -movflags +faststart " + codec
                });
                deadline = now + (h264 ? 120 : 30);
            }

            void RetryCodec(double now)
            {
                if (owner.current == this && Activated)
                {
                    owner.offset = Position;
                    owner.buffering();
                }
                ReleasePlayer();
                if (h264) { Error = "Windows 或 FFmpeg 无法解码此 HLS 片段"; return; }
                owner.compatibilityCodec = true;
                decoderFailed = false;
                Convert(true, now);
            }

            internal void Activate(double offset, bool play)
            {
                Activated = true;
                if (Player.audioTrackCount > 0) Player.SetDirectAudioVolume(0, owner.volume);
                if (Player.canSetPlaybackSpeed) Player.playbackSpeed = owner.playbackSpeed;
                AtEnd = false;
                waitingForFrame = true;
                frameDeadline = Time.realtimeSinceStartupAsDouble + 20;
                if (offset > 0 || Player.time > 0)
                    Player.time = Math.Min(offset, Math.Max(0, Player.length - 1 / Math.Max(1, Player.frameRate)));
                else if (!play) Player.frame = 0;
                if (play) Player.Play();
                else Player.Pause();
            }

            internal void SetPlaying(bool play)
            {
                if (play)
                {
                    if (waitingForFrame) frameDeadline = Time.realtimeSinceStartupAsDouble + 20;
                    Player.Play();
                }
                else Player.Pause();
            }
            void SeekCompleted(VideoPlayer source) { if (!owner.playing) Frame(source, source.frame); }
            void Frame(VideoPlayer source, long frame)
            {
                if (source != Player || !Activated || frame < 0 || !source.texture) return;
                waitingForFrame = false;
                HasFrame = true;
                owner.Present(this, source.texture);
            }
            void End(VideoPlayer source) { if (source == Player && Activated) AtEnd = true; }
            void DecoderError(VideoPlayer source, string _) { if (source == Player) decoderFailed = true; }

            void ReleasePlayer()
            {
                var previous = Player;
                Player = null;
                HasFrame = Activated = waitingForFrame = false;
                if (!previous) return;
                previous.frameReady -= Frame;
                previous.seekCompleted -= SeekCompleted;
                previous.loopPointReached -= End;
                previous.errorReceived -= DecoderError;
                previous.Stop();
                Object.Destroy(previous.gameObject);
            }

            void StopDownload()
            {
                if (download != null) { download.Abort(); download.Dispose(); download = null; }
            }

            void StopFfmpeg()
            {
                if (ffmpeg != null)
                {
                    try { if (!ffmpeg.HasExited) ffmpeg.Kill(); }
                    catch (InvalidOperationException) { }
                    catch (Win32Exception) { }
                    finally { ffmpeg.Dispose(); ffmpeg = null; }
                }
            }

            public void Dispose()
            {
                StopDownload();
                StopFfmpeg();
                ReleasePlayer();
                RemoveDirectory(path);
            }
        }
    }
}
#endif
