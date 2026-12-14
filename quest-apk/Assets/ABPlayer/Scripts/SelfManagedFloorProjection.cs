using UnityEngine;

namespace ABPlayer
{
    internal sealed class SelfManagedFloorProjection : MonoBehaviour
    {
        Relighted scene;
        Mesh mesh;
        MeshRenderer strip;
        MaterialPropertyBlock materialState;
        readonly Vector3[] corners = new Vector3[4];
        readonly Vector3[] vertices = new Vector3[4];
        RectTransform panel;
        Transform head, trackingSpace;
        float visibility;
        static readonly int ColorId = Shader.PropertyToID("_ProjectionColor");

        internal void Initialize(Relighted owner)
        {
            scene = owner;
            var rig = ABPlayer.Interaction.CommonData.GetOVRCameraRig();
            if (rig) { head = rig.centerEyeAnchor; trackingSpace = rig.trackingSpace; }
            if (scene.uIParentTransform)
            {
                var background = scene.uIParentTransform.Find("SharedBackgroundPanel");
                if (background) panel = background.GetComponentInChildren<Canvas>(true)?.transform as RectTransform;
            }
            transform.SetPositionAndRotation(Vector3.zero, Quaternion.identity);
            mesh = new Mesh { name = "ABPlayer floor strip" };
            mesh.MarkDynamic();
            mesh.vertices = vertices;
            mesh.uv = new[] { Vector2.zero, Vector2.up, Vector2.one, Vector2.right };
            mesh.triangles = new[] { 0, 1, 2, 0, 2, 3 };
            gameObject.AddComponent<MeshFilter>().sharedMesh = mesh;
            strip = gameObject.AddComponent<MeshRenderer>();
            strip.sharedMaterial = owner.selfManagedFloorProjectionMaterial;
            strip.shadowCastingMode = UnityEngine.Rendering.ShadowCastingMode.Off;
            strip.receiveShadows = false;
            strip.enabled = false;
            materialState = new MaterialPropertyBlock();
            materialState.SetFloat("_EdgeFeather", .68f);
            materialState.SetFloat("_CenterLift", .58f);
        }

        void LateUpdate()
        {
            if (!scene || !head || !strip) return;
            bool usePanel = panel && panel.gameObject.activeInHierarchy;
            var screen = scene.screenTransform;
            bool hasScreen = screen && screen.gameObject.activeInHierarchy && Relighted.GetCurrentVideoSupportsFloorProjection()
                && !Relighted.GetNotInFeedOrJustSwitchedToAFeedButNoVideoPlaying();
            float target = 0f;
            if (scene.enableSelfManagedFloorProjection && (usePanel || hasScreen) &&
                !VirtualEnvironmentManager.IsVirtualEnvironmentEffectivelyVisible &&
                MyVulkanSurfacePlugin.Instance?.IsPanoMode.Value != true)
            {
                Vector3 a, b, top;
                if (usePanel)
                {
                    panel.GetWorldCorners(corners);
                    a = corners[0]; b = corners[3]; top = corners[1];
                }
                else
                {
                    a = screen.TransformPoint(new Vector3(-.5f, -.5f, 0));
                    b = screen.TransformPoint(new Vector3(.5f, -.5f, 0));
                    top = screen.TransformPoint(new Vector3(-.5f, .5f, 0));
                }
                float floor = trackingSpace && head.position.y - trackingSpace.position.y > .65f ? trackingSpace.position.y : head.position.y - 1.45f;
                float above = (a.y + b.y) * .5f - floor;
                target = Mathf.SmoothStep(0f, 1f, Mathf.Clamp01(above / .08f)) * Mathf.Lerp(1f, .25f, Mathf.InverseLerp(.45f, 1.6f, above));
                target *= usePanel ? 1f : Relighted.GetCurrentFlatVideoVisualAlpha();
                Vector3 center = (a + b) * .5f;
                center.y = floor + .012f;
                Vector3 edge = Vector3.ProjectOnPlane(b - a, Vector3.up) * (.6667f * .5f);
                Vector3 deep = Vector3.Cross(edge.normalized, Vector3.up) * (.18f + Mathf.Min(.24f, Vector3.ProjectOnPlane(top - a, Vector3.up).magnitude * .35f)) * .5f;
                vertices[0] = center - edge - deep; vertices[1] = center - edge + deep;
                vertices[2] = center + edge + deep; vertices[3] = center + edge - deep;
                mesh.vertices = vertices;
                mesh.RecalculateBounds();
            }
            visibility = Mathf.MoveTowards(visibility, target, Time.unscaledDeltaTime / .2f);
            strip.enabled = visibility > .001f;
            materialState.SetColor(ColorId, new Color(0, 0, 0, .18f * .72f * visibility));
            strip.SetPropertyBlock(materialState);
        }

        void OnDestroy() { if (mesh) Destroy(mesh); }
    }
}
