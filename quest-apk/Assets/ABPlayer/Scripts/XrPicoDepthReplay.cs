#if ABPLAYER_PICO && DEVELOPMENT_BUILD
using System.Collections;
using System.Linq;
using UnityEngine;

namespace ABPlayer
{
    public sealed partial class XrReplay
    {
        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.BeforeSceneLoad)]
        static void RegisterPicoDepth()
        {
            RegisterExternalPreset("pico-depth", (host, home, player) => host.PicoDepth(home, player));
        }

        IEnumerator PicoDepth(CatalogHomeView home, MyVulkanSurfacePlugin player)
        {
            var manager = PlayerApp.GetVideoPlayerManager();
            if (home.Source != "local") CatalogButton("AVM 片匣").onClick.Invoke();
            yield return Until("pico-depth-library", () => home.Source == "local" &&
                home.VisibleCards.Any(c => c.Media?.MovieId > 0));
            var media = home.VisibleCards.First(c => c.Media?.MovieId > 0).Media;
            home.Play(media, true);
            yield return Until("pico-depth-mono", () => manager.CurrentFileId == 17 &&
                player.currentTrackedContentId == media.Key && player.FlatVideoVisible && player.IsPlaying.Value &&
                manager.CanUseOnDevice3DForCurrentFeed && !manager.IsOnDevice3DActive, 30);
            string track = player.CurrentTrackId;
            int generation = manager.DecoderGeneration;
            var depth = player.OnDeviceDepth;
            bool mesh = player.UsingMeshVideoOutput;
            bool savedLink = Relighted.GetFeatherLink3D();
            const string pref = VideoPlayerManager.FlatPreferenceKey;
            bool hadPref = PlayerPrefs.HasKey(pref);
            int oldPref = PlayerPrefs.GetInt(pref);
            try
            {
                Relighted.SetFeatherLink3D(true);
                yield return Frames(3);
                Require(!Relighted.IsVideoFeatherEnabled(), "linked mono should have clean edges");
                // Freeze the 20 s fixture during cold engine startup. The currently bound
                // AHB must be sufficient to produce depth without a new decoder frame.
                manager.Pause();
                Require(manager.SetOnDevice3DEnabled(true), "PICO depth request refused");
                stage = "pico-depth-paused";
                float deadline = Time.realtimeSinceStartup + (player.IsPicoEmulator() ? 45 : 32);
                while (!player.OnDevice3DActive || !player.FlatVideoVisible)
                {
                    Require(player.IsOnDevice3DRequested && Time.realtimeSinceStartup < deadline,
                        "Depth startup failed " + depth.LastError);
                    yield return null;
                }
                int completed = depth.CompletedInferences;
                long paused = player.PositionMs;
                manager.Play();
                stage = "pico-depth-playing";
                deadline = Time.realtimeSinceStartup + (player.IsPicoEmulator() ? 100 : 12);
                while (!player.IsPlaying.Value || player.PositionMs < paused + 500 ||
                    (mesh && (depth.CompletedInferences < completed + 2 || depth.DepthMix < .25f)))
                {
                    Require(player.OnDevice3DActive && Time.realtimeSinceStartup < deadline,
                        "Depth stopped updating " + depth.LastError);
                    yield return null;
                }
                var mat = Relighted.GetSpaitalVideoMaterial();
                Require(mesh ? player.OnDevice3DMeshActive && depth.HasValidDepth && depth.ActiveDepthTexture &&
                    depth.ActiveSyncedRgbTexture && mat && mat.mainTexture == depth.ActiveSyncedRgbTexture &&
                    mat.GetFloat("_OnDevice3D") > .5f : player.OnDevice3DOverlayActive, "Depth not bound");
                Require(Relighted.IsVideoFeatherEnabled(), "linked depth should feather");
                if (mesh)
                {
                    var block = new MaterialPropertyBlock();
                    Relighted.GetScreenTransform().GetComponent<Renderer>().GetPropertyBlock(block);
                    Require(block.GetFloat("_FeatherWidth") > 0, "depth mesh lost its live feather mask");
                }
                Record("pico-depth-active", new { mesh, player.PositionMs, depth.ActiveBackendName,
                    depth.ActiveModelProfile, depth.CompletedInferences, depth.LastInferenceMs, depth.DepthMix });
#if UNITY_ANDROID
                if (player.IsPicoEmulator())
                {
                    // Keep depth active across the same transition that can
                    // leave a black rectangle while decoding continues.
                    manager.Pause();
                    yield return Until("depth-scene-pause", () => !player.IsPlaying.Value && player.FlatVideoVisible);
                    var env = VirtualEnvironmentManager.Instance;
                    Require(env && env.ActiveDescriptor.isPassthrough &&
                        env.SelectEnvironment("mist-meadow-wheat", persist: false), "depth meadow refused");
                    yield return Until("depth-scene-enter", () => !env.IsTransitioning &&
                        env.ActiveDescriptor.id == "mist-meadow-wheat" && player.PicoScenePanel &&
                        player.PicoSceneLayout == 0 && player.FlatVideoVisible, 25);
                    Require(player.OnDevice3DActive && depth.HasValidDepth && !env.ScreenHolePunchingActive &&
                        !player.FlatOverlayVisible && mat.mainTexture == depth.ActiveSyncedRgbTexture,
                        "lost depth or film in meadow");
                    yield return SweepCheckpoint("depth-meadow");
                    Require(env.ReturnToPassthrough(persist: false), "depth passthrough refused");
                    yield return Until("depth-scene-leave", () => !env.IsTransitioning &&
                        env.ActiveDescriptor.isPassthrough && !player.PicoScenePanel &&
                        player.PicoSceneLayout < 0 && player.FlatVideoVisible, 25);
                    Require(player.OnDevice3DActive && depth.HasValidDepth &&
                        mat.mainTexture == depth.ActiveSyncedRgbTexture, "lost depth on return");
                    yield return SweepCheckpoint("depth-passthrough");
                    manager.Play();
                }
#endif
                Require(manager.SetOnDevice3DEnabled(false), "PICO depth exit refused");
                stage = "pico-depth-return";
                deadline = Time.realtimeSinceStartup + 5;
                while (player.IsOnDevice3DRequested || player.OnDevice3DActive || !player.FlatVideoVisible ||
                       (mesh && (mat.mainTexture != player.VideoTexture || mat.GetFloat("_OnDevice3D") > .5f)))
                {
                    Require(Time.realtimeSinceStartup < deadline, "Flat output not restored");
                    yield return null;
                }
                Require(player.CurrentTrackId == track && manager.DecoderGeneration == generation &&
                    player.PlaybackError == null, "Depth transition replaced the decoder");
                yield return Until("pico-depth-clean-edges", () => !Relighted.IsVideoFeatherEnabled(), 5);
                Record("pico-depth-return", new { generation, player.PositionMs, player.FlatVideoVisible });
            }
            finally
            {
                Relighted.SetFeatherLink3D(savedLink);
                if (player.IsOnDevice3DRequested || player.OnDevice3DActive) player.ForceAbortOnDevice3D();
                if (hadPref) PlayerPrefs.SetInt(pref, oldPref);
                else PlayerPrefs.DeleteKey(pref);
                PlayerPrefs.Save();
            }
        }
    }
}
#endif
