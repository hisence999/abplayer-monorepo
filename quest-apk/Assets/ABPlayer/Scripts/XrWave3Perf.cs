#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using System.Collections;
using System.Linq;
using UnityEngine;
using Projection = ABPlayer.MyVulkanSurfacePlugin.VideoProjection;

namespace ABPlayer
{
    // The fixtures are available only to the private, run-as gated replay runner.
    public sealed partial class XrReplay
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void RegisterPerformanceRuns()
        {
            foreach (string id in new[] { "heat", "flat", "switch", "pc", "native", "sphere", "grid", "2x", "loss", "settings" })
                RegisterExternalPreset("wave3-" + id, (host, home, player) => host.Wave3(home, player));
#if ABPLAYER_PICO && UNITY_ANDROID && DEVELOPMENT_BUILD
            foreach (string id in new[] { "grid", "loss", "settings", "switch", "stereo", "pc" })
                RegisterExternalPreset("wave3-pico-" + id, (host, home, player) => host.Wave3(home, player));
#endif
        }

        IEnumerator Wave3(CatalogHomeView home, MyVulkanSurfacePlugin player)
        {
            var repo = home.Repository;
            var manager = PlayerApp.GetVideoPlayerManager();
            var vm = PlayerApp.GetViewModel();
            var controls = Find<UIController>();
            var shared = placement.panel.GetComponent<SharedOVROverlayCanvas>();
            var key = VideoPlayerManager.FlatPreferenceKey;
            int prior = PlayerPrefs.GetInt(key, -1);
            double Now() => Time.realtimeSinceStartupAsDouble;
            bool Frame() => player.HasFrame && !manager.IsLoadingVisual && !manager.IsSwitching &&
                player.currentTrackedContentId == manager.CurrentPlayingFeed?.uuid && player.PlaybackError == null;
            bool Depth() => Frame() && player.OnDevice3DActive;
            void Center()
            {
                // The bench headset may be resting on its side. Face the measured
                // panel towards the HMD, without changing the system tracking origin.
                placement.RepositionPanel();
                placement.panel.SetPositionAndRotation(
                    eye.position + eye.forward * Interaction.ScreenSpatialLimits.DefaultDistance, eye.rotation);
            }
            CatalogMedia Clip(string name, string layout = "mono", string projection = "flat") =>
                new() { Source = "local", Uri = "fixture/" + run + "/" + name, Title = name,
                    Native = layout != "mono", Layout = layout, Projection = projection };
            IEnumerator Open(CatalogMedia clip, SpatialCacheItem cache = null)
            {
                int generation = manager.DecoderGeneration;
                double start = Now();
                home.Play(clip, explicitCache: cache, force3D: cache != null);
                yield return Until("start-" + clip.Title, () => manager.DecoderGeneration > generation &&
                    Frame() && home.Presentation.State == CatalogPlaybackTransition.Phase.Playing, 30);
                Record("start-" + clip.Title, new { firstMs = (Now() - start) * 1000, manager.DecoderGeneration });
            }
            IEnumerator EnableDepth()
            {
                double first = Now();
                Require(manager.SetOnDevice3DEnabled(true), "Depth request rejected");
                yield return Until("depth", Depth, 18);
                Record("depth", new { firstToDepthMs = (Now() - first) * 1000, manager.DepthRequests });
            }
            IEnumerator Sample(string id, double seconds, Action<float> tick = null)
            {
                stage = id;
                Debug.Log("[Wave3] begin " + id);
                long count = SharedOVROverlayCanvas.RenderCount;
                long cursor = SharedOVROverlayCanvas.CursorRenderCount;
                int frame = Time.frameCount;
                double start = Now();
                long at = player.PositionMs;
                int lost = 0;
                double next = 30;
                while (Now() - start < seconds)
                {
                    tick?.Invoke((float)(Now() - start));
                    if (id == "11" && !Depth()) lost++;
                    if (Now() - start >= next)
                    {
                        Debug.Log($"[Wave3] {id} elapsed={next} pos={player.PositionMs} lost={lost}");
                        next += 30;
                    }
                    yield return null;
                }
                double dt = Now() - start;
                long pointer = SharedOVROverlayCanvas.CursorRenderCount - cursor;
                long redraws = SharedOVROverlayCanvas.RenderCount - count - pointer;
                Debug.Log("[Wave3] end " + id);
                Record(id, new { dt, frames = Time.frameCount - frame, redraws, pointer, lost, at, end = player.PositionMs,
                    player.HasFrame, player.OnDevice3DActive, player.StereoLayout, mode = manager.CurrentDisplayMode.ToString(),
                    manager.DecoderGeneration, manager.DepthRequests, controls.ChromeVisible, home.Offset, home.InTasks,
                    msaa = shared ? shared.CaptureSamples : 0, tasks = repo.Jobs.Count(), drawer = home.Drawer.IsOpen,
                    rows = home.MainRoot.GetComponentsInChildren<Transform>(false).Count(x => x.name.StartsWith("Task ", StringComparison.Ordinal)),
                    angle = Vector3.Angle(eye.forward, placement.panel.position - eye.position), player.FlatOverlayVisible,
                    home.Source, avm = repo.Capabilities.AvmStatus.ToString(), route = vm.CurrentView.Value.ViewType.ToString() });
                if (id == "11") Require(lost == 0 && player.PositionMs - at >= 1195000, "Sustained playback interrupted");
            }
            IEnumerator Mark(string id)
            {
                // OS readback can stall the compositor. Keep it outside the timing windows.
                Debug.Log("[Wave3] eyes " + id);
                double start = Now();
                while (Now() - start < 5) yield return null;
            }
            IEnumerator Cue(bool visible = false)
            {
                if (player.IsPanoMode.Value) player.AlignPanoToGaze(eye);
                else Center();
                controls.ShowChrome(visible, 0);
                yield return Until("cue", () => Frame() && player.PositionMs >= 3000, 12);
            }
#if ABPLAYER_PICO && UNITY_ANDROID && DEVELOPMENT_BUILD
            // Emulator windows measure frame delivery and continuity, never hardware FPS or thermal limits.
            IEnumerator PicoWindow(string id, bool depth = false)
            {
                yield return Until("ready-" + id, () => Frame() && player.IsPlaying.Value &&
                    player.NativeBuffersThisSelection > 0 && (!depth || Depth()), 20);
                int generation = manager.DecoderGeneration, frame = Time.frameCount;
                string session = player.currentTrackedPlaySessionId, track = player.CurrentTrackId;
                int buffers = player.NativeBuffersThisSelection;
                long position = player.PositionMs;
                double start = Now();
                stage = "frames-" + id;
                do
                {
                    yield return null;
                    Require(player.PlaybackError == null && player.HasFrame && (!depth || player.OnDevice3DActive) &&
                        manager.DecoderGeneration == generation && player.CurrentTrackId == track &&
                        player.currentTrackedPlaySessionId == session, id + " lost decoder/frame continuity");
                    Require(Now() - start < 15, id + " decoder did not advance");
                } while (Time.frameCount - frame < 4 || player.NativeBuffersThisSelection - buffers < 3 ||
                         player.PositionMs - position < 500);
                var tex = player.VideoTexture;
                Require(tex && player.IsPlaying.Value && Frame(), id + " missing output");
                Record("frames-" + id, new { frames = Time.frameCount - frame, dt = Now() - start,
                    buffers = player.NativeBuffersThisSelection - buffers, advanced = player.PositionMs - position,
                    generation, player.OnDevice3DActive, player.StereoLayout, tex.width, tex.height,
                    projection = player.Projection.ToString(), mode = manager.CurrentDisplayMode.ToString() });
            }
            IEnumerator PicoFunctional()
            {
                Require(home.Network.Connections.IsPreview && home.Network.spatialOrigin == FixtureOrigin &&
                    FixtureOrigin == "http://127.0.0.1:18791", "private playback fixture required");
                yield return Until("pico-wave3-catalog", () => repo.Jobs.Count() == 120, 20);
                if (preset is "wave3-pico-grid" or "wave3-pico-loss")
                {
                    home.Navigate("local");
                    yield return Until("pico-wave3-library", () => home.IsAvmGrid && home.Grid.totalCount == 72 &&
                        home.VisibleCards.Any(c => c.Media?.MovieId > 0 && c.Cover.texture && c.Cover.texture.width == 480), 20);
                    if (preset == "wave3-pico-grid")
                    {
                        var cards = home.VisibleCards.Select(c => c.Media?.MovieId).ToArray();
                        float offset = home.Offset;
                        for (int i = 0; i < 35; ++i)
                        {
                            home.Grid.ScrollByDelta(Vector2.up * 52f);
                            yield return null;
                        }
                        yield return Until("grid-recycled", () => home.VisibleCards.Any(c => c.Media?.MovieId > 0 &&
                            !cards.Contains(c.Media.MovieId)), 10);
                        Record("pico-grid", new { before = offset, after = home.Offset, total = home.Grid.totalCount });
                        home.Navigate("tasks");
                        string[] Rows() => home.MainRoot.GetComponentsInChildren<Transform>(false)
                            .Where(t => t.parent && t.parent.name == "Tasks content" && t.name.StartsWith("Task ", StringComparison.Ordinal))
                            .Select(t => t.name).ToArray();
                        yield return Until("visible-tasks", () => home.InTasks && Rows().Length > 0);
                        var before = Rows();
                        for (int i = 0; i < 35; ++i)
                        {
                            home.ScrollTasksBy(52f);
                            yield return null;
                        }
                        var after = Rows();
                        Require(after.Except(before).Any() && after.Length < 120, "task rows not recycled");
                        Record("pico-tasks", new { total = repo.Jobs.Count(), visible = after.Length, changed = after.Except(before).Count() });
                        yield break;
                    }
                    home.Open(home.VisibleCards.First(c => c.Media?.MovieId > 0).Media);
                    yield return Until("drawer", () => home.Drawer.IsOpen);
                    yield return Frames(20);
                    yield return ChangeFault(home.Network.spatialOrigin, "spatial-offline");
                    for (int i = 0; i < 4; i++)
                    {
                        bool recover = i == 3;
                        if (recover) yield return ChangeFault(home.Network.spatialOrigin, "spatial-online");
                        using var health = UnityEngine.Networking.UnityWebRequest.Get(home.Network.avmOrigin + "/api/health");
                        var request = health.SendWebRequest();
                        yield return Until("pico-library-health", () => request.isDone, 10);
                        Require(health.responseCode == (recover ? 200 : 503), "unexpected health response");
                        repo.ReportAvmRequestResult(recover, health.responseCode);
                        var state = repo.Capabilities.AvmStatus;
                        Require(home.Drawer.IsOpen && home.Source == "local", "library/drawer replaced during outage");
                        Require(recover ? state == ServiceAvailability.Online :
                            i == 0 ? state != ServiceAvailability.Offline : i != 2 || state == ServiceAvailability.Offline,
                            "unexpected availability at probe " + i);
                        Record(recover ? "pico-recovered" : "pico-outage-" + i,
                            new { state = state.ToString(), home.Source, drawer = home.Drawer.IsOpen });
                    }
                    home.Drawer.Close();
                    yield return Until("service-recovered", () => repo.Capabilities.CanUseRtx3D, 20);
                    yield return Open(Clip("loss"));
                    yield return PicoWindow("before-seek");
                    string track = player.CurrentTrackId;
                    manager.Pause();
                    yield return Until("paused", () => !player.IsPlaying.Value);
                    player.SeekToPosition(.55f);
                    yield return Until("paused-seek", () => !player.IsPlaying.Value && player.PositionMs >= 10000 &&
                        player.PositionMs <= 12000 && !player.resumeTransitionActive, 15);
                    manager.Play();
                    yield return PicoWindow("after-seek");
                    Require(track == player.CurrentTrackId, "seek unexpectedly replaced the decoder");
                    yield break;
                }
                if (preset is "wave3-pico-stereo" or "wave3-pico-pc")
                {
                    PlayerPrefs.SetInt(key, 1);
                    int requests = manager.DepthRequests;
                    if (preset == "wave3-pico-pc")
                    {
                        foreach (var id in new[] { "pc2", "pc4" })
                        {
                            var item = repo.FindJob(id);
                            Require(item?.Full == true, "missing complete PICO stereo fixture");
                            yield return Open(item.Media, item);
                            yield return PicoWindow(id);
                            Require(manager.CurrentDisplayMode == PlaybackDisplayMode.PcRtx3D && player.StereoLayout == 1 &&
                                player.FlatVideoVisible && player.VideoTexture.width == (id == "pc2" ? 1920 : 3840), "PC stereo output");
                        }
                    }
                    else
                    {
                        foreach (var id in new[] { "sbs", "tb", "vr180", "vr360" })
                        {
                            bool sphere = id.StartsWith("vr", StringComparison.Ordinal);
                            yield return Open(Clip(id, id == "tb" ? "tb" : "sbs",
                                !sphere ? "flat" : id == "vr180" ? "VR180" : "360"));
                            yield return Until("surface-" + id, () => sphere ? player.PanoSurfaceVisible : player.FlatVideoVisible, 15);
                            yield return PicoWindow(id);
                            Require(player.IsPanoMode.Value == sphere && player.StereoLayout == (id == "tb" ? 2 : 1) &&
                                player.NativeEyeFlatten == 0 && (!sphere || player.Projection ==
                                (id == "vr180" ? Projection.Equirect180 : Projection.Equirect360)), "stereo projection changed");
                        }
                    }
                    Require(!player.OnDevice3DActive && manager.DepthRequests == requests, "unexpected depth on stereo input");
                    yield break;
                }
                yield return Open(Clip("flat"));
                controls.ShowChrome(false, 0);
                yield return PicoWindow("flat");
                Require(!controls.ChromeVisible && !player.OnDevice3DActive && player.FlatVideoVisible, "flat mode changed");
                controls.ShowChrome(true, 0);
                yield return PicoWindow("chrome");
                Require(controls.ChromeVisible, "controls disappeared");
                manager.Pause();
                Require(manager.SetOnDevice3DEnabled(true), "depth request rejected");
                yield return Until("pico-depth-first", Depth, 35);
                manager.Play();
                yield return PicoWindow("depth", true);
                if (preset == "wave3-pico-switch")
                {
                    int initial = manager.DepthRequests;
                    for (int i = 0; i < 5; ++i)
                    {
                        home.Play(Clip("switch" + i));
                        yield return new WaitForSecondsRealtime(.1f);
                    }
                    yield return Until("pico-last-selection", () => Depth() && manager.CurrentPlayingFeed?.title == "switch4", 30);
                    yield return PicoWindow("switch4", true);
                    Require(manager.CurrentPlayingFeed?.title == "switch4" && manager.DepthRequests > initial,
                        "stale request replaced last selection");
                    Record("pico-switch", new { clicks = 5, requests = manager.DepthRequests - initial });
                    yield break;
                }
                int previousGeneration = manager.DecoderGeneration;
                var panel = Find<SettingsPanelView>();
                vm.SwitchToSettingsView();
                yield return Until("settings-open", () => panel && panel.versionCode && panel.versionCode.gameObject.activeInHierarchy);
                yield return PicoWindow("settings", true);
                vm.NavigateBack();
                yield return Until("settings-return", () => vm.CurrentView.Value.IsFeedStream && player.FlatVideoVisible);
                yield return PicoWindow("return", true);
                Require(manager.DecoderGeneration == previousGeneration, "settings recreated decoder");
            }
#endif
            try
            {
                PlayerPrefs.SetInt(key, 0);
                yield return Until("services", () => repo.Capabilities.CanUseRtx3D, 18);
                yield return Frames(45);
                Center();
#if ABPLAYER_PICO && UNITY_ANDROID && DEVELOPMENT_BUILD
                if (preset.StartsWith("wave3-pico-", StringComparison.Ordinal))
                {
                    yield return PicoFunctional();
                    yield break;
                }
#endif
                if (preset is "wave3-grid" or "wave3-2x" or "wave3-loss")
                {
                    home.Navigate("local");
                    yield return Until("library", () => home.IsAvmGrid && home.VisibleCards.Any(c => c.Media?.MovieId > 0), 12);
                    yield return Frames(180);
                    if (preset == "wave3-loss")
                    {
                        home.Open(home.VisibleCards.First(c => c.Media?.MovieId > 0).Media);
                        yield return Until("drawer", () => home.Drawer.IsOpen);
                        yield return Frames(60);
                        yield return ChangeFault(home.Network.spatialOrigin, "spatial-offline");
                        for (int i = 0; i < 3; i++)
                        {
                            using var req = UnityEngine.Networking.UnityWebRequest.Get(home.Network.avmOrigin + "/api/health");
                            var op = req.SendWebRequest();
                            yield return Until("outage", () => op.isDone, 10);
                            Require(req.result != UnityEngine.Networking.UnityWebRequest.Result.Success, "Missing injected outage");
                            repo.ReportAvmRequestResult(false, req.responseCode);
                            Record("failure-" + i, new { home.Source, drawer = home.Drawer.IsOpen, state = repo.Capabilities.AvmStatus.ToString() });
                            yield return Frames(20);
                        }
                        yield return Sample("9-offline", 7);
                        yield return ChangeFault(home.Network.spatialOrigin, "spatial-online");
                        using var health = UnityEngine.Networking.UnityWebRequest.Get(home.Network.avmOrigin + "/api/health");
                        var ok = health.SendWebRequest();
                        yield return Until("recovery", () => ok.isDone);
                        Require(health.responseCode == 200, "Recovery failed");
                        repo.ReportAvmRequestResult(true, 200);
                        yield return Frames(30);
                        Record("recovered", new { home.Source, drawer = home.Drawer.IsOpen });
                        if (home.Drawer.IsOpen) home.Drawer.Close();
                        yield return Open(Clip("loss"));
                        yield return Cue();
                        bool paused = false, resumed = false;
                        yield return Sample("9-seek", 9, t => {
                            if (t >= 1 && !paused) { manager.Pause(); player.SeekToPosition(.55f); paused = true; }
                            if (t >= 3 && !resumed) { manager.Play(); resumed = true; }
                        });
                        Require(Frame() && player.IsPlaying.Value && player.PositionMs >= 15000, "Seek/resume failed");
                        yield break;
                    }
                    yield return Sample("8-still", 9);
                    yield return Mark("grid");
                    float before = home.Offset;
                    yield return Sample("8-scroll", 9, t => home.Grid.ScrollByDelta(Vector2.up *
                        (Mathf.Repeat(t, 3) < 1.5f ? 1 : -1) * 2200 * Time.unscaledDeltaTime));
                    Record("grid", new { before, home.Offset, total = home.Grid.totalCount });
                    home.Navigate("tasks");
                    yield return Until("tasks", () => home.InTasks && repo.Jobs.Count() == 120, 12);
                    yield return Frames(120);
                    yield return Sample("8-tasks", 9);
                    yield return Sample("8-taskscroll", 6, t => home.ScrollTasksBy(2100 * Time.unscaledDeltaTime));
                    yield break;
                }
                if (preset == "wave3-pc")
                {
                    foreach (var name in new[] { "pc4", "pc5" })
                    {
                        yield return Until("pc-cache", () => repo.FindJob(name)?.Full == true);
                        var item = repo.FindJob(name);
                        yield return Open(item.Media, item);
                        yield return Cue();
                        Require(manager.CurrentDisplayMode == PlaybackDisplayMode.PcRtx3D, "PC stereo not active");
                        yield return Sample("5-" + name, 9);
                        yield return Mark(name);
                    }
                    yield break;
                }
                if (preset is "wave3-native" or "wave3-sphere")
                {
                    PlayerPrefs.SetInt(key, 1);
                    bool sphere = preset == "wave3-sphere";
                    foreach (string name in sphere ? new[] { "vr180", "vr360" } : new[] { "sbs", "tb" })
                    {
                        int requests = manager.DepthRequests;
                        yield return Open(Clip(name, name == "tb" ? "tb" : "sbs",
                            !sphere ? "flat" : name == "vr180" ? "VR180" : "360"));
                        yield return Cue();
                        Require(player.IsPanoMode.Value == sphere && player.StereoLayout == (name == "tb" ? 2 : 1)
                            && player.NativeEyeFlatten == 0, "Unexpected projection or layout");
                        yield return Sample((sphere ? "7-" : "6-") + name, 9);
                        Require(!player.OnDevice3DActive && manager.DepthRequests == requests, "Depth activated");
                        yield return Mark(name);
                    }
                    yield break;
                }
                if (preset == "wave3-flat")
                {
                    foreach (string id in new[] { "1", "2", "3" })
                    {
                        yield return Open(Clip("flat" + id));
                        if (id == "3") yield return EnableDepth();
                        yield return Cue(id == "2");
                        yield return Sample(id, 9, id == "2" ? t => {
                            if (!controls.ChromeVisible) controls.ShowChrome(true, 0);
                        } : (Action<float>)null);
                        Require(controls.ChromeVisible == (id == "2") && player.OnDevice3DActive == (id == "3"), "UI/depth changed");
                        yield return Mark(id);
                    }
                    yield break;
                }
                yield return Open(Clip(preset));
                yield return EnableDepth();
                yield return Cue();
                if (preset == "wave3-heat")
                {
                    yield return Sample("11", 1200);
                    yield return Mark("heat");
                }
                else if (preset == "wave3-switch")
                {
                    int clicks = 0, depth = manager.DepthRequests;
                    double start = Now(), restored = -1;
                    yield return Sample("4", 9, t => {
                        if (clicks < 5 && t >= clicks * .10f) home.Play(Clip("switch" + clicks++));
                        if (clicks == 5 && restored < 0 && Depth() && manager.CurrentPlayingFeed.title == "switch4")
                            restored = (Now() - start) * 1000;
                    });
                    Record("switch", new { clicks, restored, requests = manager.DepthRequests - depth });
                    Require(restored > 0 && Depth() && manager.CurrentPlayingFeed.title == "switch4", "Wrong final stream");
                    yield return Mark("switch");
                }
                else
                {
                    int generation = manager.DecoderGeneration;
                    long pos = player.PositionMs;
                    var settings = Find<SettingsPanelView>();
                    vm.SwitchToSettingsView();
                    yield return Frames(45);
                    Record("open", new { active = settings && settings.versionCode && settings.versionCode.gameObject.activeInHierarchy });
                    yield return Sample("10-settings", 7);
                    vm.NavigateBack();
                    yield return Sample("10-return", 6);
                    Record("continuity", new { continuous = generation == manager.DecoderGeneration && Depth()
                        && player.PositionMs > pos + 10000 && vm.CurrentView.Value.IsFeedStream });
                }
            }
            finally
            {
                if (prior < 0) PlayerPrefs.DeleteKey(key);
                else PlayerPrefs.SetInt(key, prior);
                PlayerPrefs.Save();
            }
        }
    }
}
#endif
