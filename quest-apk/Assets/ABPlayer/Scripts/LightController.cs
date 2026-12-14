using UnityEngine;

namespace ABPlayer
{
    public class LightController : MonoBehaviour
    {
        public float fixedHorizontalDisparityAdjustment;
        public UnityEngine.Light directionalLight;

        Relighted scene;
        MeshRenderer screen;
        MeshRenderer glow;
        MyVulkanSurfacePlugin player;
        PassThroughRelight relight;
        string lightingSession;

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
            // (used by EnvironmentScreenHole ambient halo, room relighting, and instant 3D/passthrough return),
            // while suppressing the passthrough Blend-One-Zero GlowingMesh when feathering is inactive.
            if (glow) glow.enabled = !VirtualEnvironmentManager.RequiresUnderlayHolePunch && Relighted.IsVideoFeatherEnabled();
        }

        static void UpdateTexture(CustomRenderTexture texture)
        {
            if (!texture.IsCreated()) texture.Create();
            texture.Update();
        }
    }
}
