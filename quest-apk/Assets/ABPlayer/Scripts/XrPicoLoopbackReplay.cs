#if ABPLAYER_PICO && UNITY_ANDROID && DEVELOPMENT_BUILD
using System;
using System.Collections;
using System.Linq;
using UnityEngine;
using UnityEngine.UI;

namespace ABPlayer
{
    public sealed partial class XrReplay
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void RegisterPicoLoopback()
        {
            RegisterExternalPreset("pico-loopback", (host, home, player) => host.PicoLoopback(home, player));
            RegisterExternalPreset("pico-gpu", (host, home, player) => host.PicoLoopback(home, player));
        }

        IEnumerator PicoLoopback(CatalogHomeView home, MyVulkanSurfacePlugin player)
        {
            var net = Find<NetworkManager>();
            Require(net.Connections.IsPreview, "refusing to pair outside temporary connection store");
            var manager = PlayerApp.GetVideoPlayerManager();
            bool gpu = preset == "pico-gpu";
            var oldAvm = net.avmOrigin;
            bool Loopback(string origin) => Uri.TryCreate(origin, UriKind.Absolute, out var uri) && uri.IsLoopback;
            yield return Until("desktop-pair", () => net.avmOrigin != oldAvm && net.spatialOrigin != FixtureOrigin &&
                Loopback(net.avmOrigin) && Loopback(net.spatialOrigin), 50);
            Require(net.Connections.IsPreview, "pairing escaped temporary connection store");
            yield return Until("desktop-services", () => home.Repository.Capabilities.CanBrowsePcFolders &&
                home.Repository.Capabilities.IsSpatialOnline && placement.AcceptsRecenter, 18);
            Record("paired", new { temporary = net.Connections.IsPreview });
            home.Navigate(AvmFolderBrowser.Tab);
            Button Named(string name) => home.MainRoot.GetComponentsInChildren<Button>(false).FirstOrDefault(b => b.name == name);
            yield return Until("desktop-roots", () => home.State.Loaded && Named("PC folder 0"));
            Named("PC folder 0").onClick.Invoke();
            yield return Until("desktop-synthetic-video", () => home.State.Loaded &&
                home.State.Items.Count == 1 && home.State.Items[0].IsPcFile && Named("PC file 0"));
            var item = home.State.Items[0];
            Require(item.Title == "Synthetic.mp4", "unexpected video in test folder");
            Named("PC file 0").onClick.Invoke();
            yield return Until("desktop-video-playing", () => player.FlatVideoVisible && player.IsPlaying.Value &&
                player.PositionMs > 800 && manager.CurrentFileId == item.FileId, 24);
            Require(player.VideoTexture.width == 1280 && player.VideoTexture.height == 720 &&
                player.StereoLayout == 0 && player.NativeBuffersThisSelection > 2, "desktop video was not decoded as mono 720p");
            yield return SweepCheckpoint("desktop-video");
            manager.Pause();
            yield return Until("desktop-pause", () => !player.IsPlaying.Value && player.FlatVideoVisible);
            player.SeekToPosition(.65f);
            yield return Until("desktop-seek", () => player.PositionMs > 7000 && player.FlatVideoVisible);
            manager.Play();
            yield return Until("desktop-resume", () => player.PositionMs > 8300 && player.IsPlaying.Value && player.FlatVideoVisible);
            Record("desktop-video", new { item.LibraryId, item.FileId, player.PositionMs, player.NativeBuffersThisSelection });
            if (gpu)
            {
                manager.Pause();
                yield return Until("desktop-gpu-capable", () => home.Repository.Capabilities.CanUseRtx3D, 15);
                home.Queue(item);
                yield return Until("desktop-gpu-submitted", () => home.Repository.Find(item) != null, 25);
                yield return Until("desktop-gpu-full", () => home.Repository.Find(item)?.Full == true, 200);
                var converted = home.Repository.Find(item);
                Require(converted.Layout == "sbs", "desktop HLS missing SBS layout");
                int generation = manager.DecoderGeneration;
                home.Play(item, part: item.FileId, explicitCache: converted, force3D: true);
                yield return Until("desktop-gpu-playback", () => manager.DecoderGeneration > generation &&
                    manager.CurrentDisplayMode == PlaybackDisplayMode.PcRtx3D && player.IsPlaying.Value &&
                    player.StereoLayout == 1 && player.FlatVideoVisible, 40);
                Require(player.VideoTexture.width == 2560 && player.VideoTexture.height == 720, "wrong eye dimensions");
                yield return SweepCheckpoint("desktop-sbs");
                Record("desktop-sbs", new { player.VideoTexture.width, player.VideoTexture.height, player.StereoLayout });
            }
            Find<TopBarPanelView>().TopBarBackButton.onClick.Invoke();
            yield return Until("desktop-return", () => home.Grid.isActiveAndEnabled && !player.HasFrame && home.InPcFolders);
            PlayerPrefs.SetInt(VideoPlayerManager.FlatPreferenceKey, 0);
            // The grid wakes before its toolbar is rebuilt when playback returns.
            Button PhotoTab() => placement.panel.GetComponentsInChildren<Button>(false)
                .FirstOrDefault(b => b.name == "图片查看" && b.IsInteractable());
            yield return Until("desktop-photo-tab", () => PhotoTab(), 12);
            PhotoTab().onClick.Invoke();
            yield return Until("desktop-photo-root", () => Named("Photo folder 0"));
            Named("Photo folder 0").onClick.Invoke();
            yield return Until("desktop-photo-file", () => Named("Photo file 0") && home.State.Loaded &&
                home.State.Items.Count == 1 && home.State.Items[0].PhotoId > 0);
            var photoItem = home.State.Items[0];
            Named("Photo file 0").onClick.Invoke();
            yield return Until("desktop-photo", () => home.HasPhotoDisplayed && home.PhotoMaterial.mainTexture, 16);
            var texture = home.PhotoMaterial.mainTexture;
            Require(texture.width == (gpu ? 8192 : 4608) && texture.height == (gpu ? 4608 : 2592) && !player.HasFrame,
                "unexpected photo size: " + texture.width + "x" + texture.height);
            yield return Frames(8);
            yield return SweepCheckpoint("desktop-photo");
            Record("desktop-photo", new { photoItem.LibraryId, photoItem.PhotoId, texture.width, texture.height });
            if (gpu)
            {
                home.SelectPhotoSourceFromUi(false);
                home.TogglePhotoStereoFromUi();
                yield return Until("desktop-v3", () => home.PhotoMaterial.GetFloat("_StereoLayout") == 1, 156);
                var sbs = home.PhotoMaterial.mainTexture;
                Require(sbs && sbs.width == 8192 && sbs.height == 2304, "unexpected PC V3 dimensions");
                yield return Frames(6);
                yield return SweepCheckpoint("desktop-v3");
                Record("desktop-v3", new { sbs.width, sbs.height });
                home.TogglePhotoStereoFromUi();
                Require(home.PhotoMaterial.mainTexture == texture, "original not restored after PC V3");
            }
            home.ClosePhotoFromUi();
            yield return Until("desktop-return-grid", () => home.Grid.isActiveAndEnabled && !home.IsPhotoOpen);
        }
    }
}
#endif
