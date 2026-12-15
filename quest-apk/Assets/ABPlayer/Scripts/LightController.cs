using UnityEngine;
using UnityEngine.Rendering;

namespace ABPlayer
{
    public class LightController : MonoBehaviour
    {
        const int RoomWindowGlowQueue = 2885;
        static readonly int GlowSrcBlendId = Shader.PropertyToID("_GlowSrcBlend");
        static readonly int GlowDstBlendId = Shader.PropertyToID("_GlowDstBlend");
        static readonly int GlowZWriteId = Shader.PropertyToID("_GlowZWrite");
        static readonly int PortalMaskId = Shader.PropertyToID("_PortalMask");
        static readonly int PortalCompId = Shader.PropertyToID("_PortalComp");

        public float fixedHorizontalDisparityAdjustment;
        public UnityEngine.Light directionalLight;

        Relighted scene;
        MeshRenderer screen;
        MeshRenderer glow;
        MyVulkanSurfacePlugin player;
        PassThroughRelight relight;
        string lightingSession;
        bool glowBlendInitialized;
        bool lastGlowRoomWindows;

        void Start()
        {
            scene = Relighted.Instance;
            player = MyVulkanSurfacePlugin.Instance;
            if (scene) relight = scene.GetComponentInChildren<PassThroughRelight>(true);
            if (scene && scene.screenTransform) screen = scene.screenTransform.GetComponent<MeshRenderer>();
            if (scene && scene.glowingMesh) glow = scene.glowingMesh.GetComponent<MeshRenderer>();
        }

        void LateUpdate()
        {
            if (directionalLight && relight)
            {
                var color = relight.SmoothedColor;
                var current = directionalLight.color;
                if (Mathf.Abs(current.r - color.r) > .005f || Mathf.Abs(current.g - color.g) > .005f ||
                    Mathf.Abs(current.b - color.b) > .005f) directionalLight.color = color;
            }
            if (!scene || !player) return;
            bool roomWindows = VirtualEnvironmentManager.RoomWindowsVisible;
            SyncGlowBlendMode(Relighted.GetSptialVideoGlowingMaterial(), roomWindows);
            if (!glow && scene.glowingMesh) glow = scene.glowingMesh.GetComponent<MeshRenderer>();
            if (scene.syncShaderVariable) scene.syncShaderVariable.SycHorizontalDisparityAdjustment(fixedHorizontalDisparityAdjustment);
            bool visible = player.HasFrame && !Relighted.GetNotInFeedOrJustSwitchedToAFeedButNoVideoPlaying() && !player.IsPanoMode.Value;
            if (screen) screen.enabled = visible && (player.UsingMeshVideoOutput && !player.FlatOverlayVisible);
            if (!visible || !player.VideoTexture)
            {
                if (glow) glow.enabled = false;
                return;
            }
            var near = scene.nearSampleBarTexture;
            var filtered = scene.filteredsmooth32Texture;
            var previous = scene.prevFilteredsmooth32Texture;
            if (!near || !near.material || !scene.smooth32Texture || !scene.doubleSmooth32Texture || !filtered || !previous)
            {
                if (glow) glow.enabled = false;
                return;
            }
            if (!previous.IsCreated()) previous.Create();
            if (!filtered.IsCreated()) filtered.Create();
            if (lightingSession != player.currentTrackedPlaySessionId)
            {
                // The external texture can keep the same native pointer across selections.
                // Fade in cleanly from black instead of mixing the previous clip or snapping hard.
                lightingSession = player.currentTrackedPlaySessionId;
                Graphics.Blit(Texture2D.blackTexture, previous);
                Graphics.Blit(Texture2D.blackTexture, filtered);
            }
            UpdateTexture(near);
            UpdateTexture(scene.smooth32Texture);
            UpdateTexture(scene.doubleSmooth32Texture);
            if ((Time.frameCount & 1) == 0) filtered.Update();
            else Graphics.Blit(filtered, previous);
            // Keep filteredSmooth32Texture alive in virtual environments and when 2D feathering is suppressed
            // (used by EnvironmentScreenHole ambient halo, room relighting, and instant 3D/passthrough return).
            // In MR room-window environments (e.g. pelagic-mr), GlowingMesh stays active strictly outside portal
            // windows (Stencil != 64, OneMinusDstAlpha One, queue 2885) so passthrough walls retain full
            // original/outward feathering while ocean windows stay owned by EnvironmentScreenHole.
            if (glow) glow.enabled = ShouldEnableGlowingMesh(
                VirtualEnvironmentManager.RequiresUnderlayHolePunch, roomWindows, Relighted.IsVideoFeatherEnabled());
        }

        public static bool ShouldEnableGlowingMesh(bool requiresUnderlayHolePunch, bool roomWindowsVisible, bool featherEnabled) =>
            (!requiresUnderlayHolePunch || roomWindowsVisible) && featherEnabled;

        void SyncGlowBlendMode(Material glowMat, bool roomWindows)
        {
            if (!glowMat) return;
            if (glowBlendInitialized && roomWindows == lastGlowRoomWindows) return;
            glowBlendInitialized = true;
            lastGlowRoomWindows = roomWindows;
            if (roomWindows)
            {
                glowMat.renderQueue = RoomWindowGlowQueue;
                glowMat.SetFloat(GlowSrcBlendId, (float)BlendMode.OneMinusDstAlpha);
                glowMat.SetFloat(GlowDstBlendId, (float)BlendMode.One);
                glowMat.SetFloat(GlowZWriteId, 0f);
                glowMat.SetFloat(PortalMaskId, 64f);
                glowMat.SetFloat(PortalCompId, (float)CompareFunction.NotEqual);
            }
            else
            {
                glowMat.renderQueue = -1;
                glowMat.SetFloat(GlowSrcBlendId, (float)BlendMode.One);
                glowMat.SetFloat(GlowDstBlendId, (float)BlendMode.Zero);
                glowMat.SetFloat(GlowZWriteId, 1f);
                glowMat.SetFloat(PortalMaskId, 0f);
                glowMat.SetFloat(PortalCompId, (float)CompareFunction.Always);
            }
        }

        static void UpdateTexture(CustomRenderTexture texture)
        {
            if (!texture.IsCreated()) texture.Create();
            texture.Update();
        }
    }
}
