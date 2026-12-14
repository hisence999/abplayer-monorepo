using UnityEngine;

namespace ABPlayer
{
    [DefaultExecutionOrder(105)]
    public class CursorUnderlayRenderer : MonoBehaviour
    {
        [System.Serializable]
        public struct CursorGroup { public GameObject root; public Renderer anchor; }
        public CursorGroup[] cursors;
        public int cursorLayer, maskLayer, textureSize, compositionDepth;
        SharedOVROverlayCanvas[] captures;
        SharedOVROverlayCanvas panel;
        Camera eye;

        internal bool PanelDrawsCursorInEye
        {
            get
            {
                return panel && panel.DrawsInWorld;
            }
        }

        void Start()
        {
            captures = new SharedOVROverlayCanvas[cursors.Length];
            var rig = FindFirstObjectByType<OVRCameraRig>();
            eye = rig ? rig.centerEyeAnchor.GetComponent<Camera>() : Camera.main;
            var root = ABPlayer.Interaction.CommonData.Instance?.UIParent;
            if (root) panel = root.GetComponent<SharedOVROverlayCanvas>();
        }

        void LateUpdate()
        {
            // World canvases and their reticles are rendered by the same stereo cameras.
            if (!SharedOVROverlayCanvas.XrActive || !eye || PanelDrawsCursorInEye)
            {
                HideCursors();
                return;
            }
            for (int i = 0; i < cursors.Length; i++)
            {
                var cursor = cursors[i];
                bool show = cursor.root && cursor.anchor && cursor.root.activeInHierarchy && cursor.anchor.enabled && cursor.anchor.gameObject.activeInHierarchy;
                if (!show)
                {
                    if (captures[i]) captures[i].enabled = false;
                    continue;
                }
                if (!captures[i])
                {
                    var node = new GameObject("ABPlayer cursor layer") { hideFlags = HideFlags.DontSave };
                    node.transform.SetParent(transform, false);
                    var group = node.AddComponent<SharedOVROverlayCanvas>();
                    group.alwaysRedraw = true;
                    group.sourceRenderers = cursor.root.GetComponentsInChildren<Renderer>(true);
                    int assignedLayer = i == 0 ? cursorLayer : Mathf.Min(30, 17 + i - 1);
                    if (assignedLayer == maskLayer) assignedLayer = Mathf.Min(30, assignedLayer + 1);
                    group.captureLayer = assignedLayer;
                    group.maskLayer = maskLayer;
                    group.boundsPadding = 0.001f;
                    group.textureResolution = new Vector2Int(textureSize, textureSize);
                    group.compositionDepth = compositionDepth - i;
                    group.SetViewer(eye);
                    captures[i] = group;
                }
                var target = captures[i];
                var center = cursor.anchor.bounds.center;
                Vector3 look = center - eye.transform.position;
                if (look.sqrMagnitude > 1e-6f)
                    target.transform.SetPositionAndRotation(center, Quaternion.LookRotation(look, eye.transform.up));
                else
                    target.transform.position = center;
                target.enabled = true;
            }
        }

        void OnDisable() => HideCursors();

        void HideCursors()
        {
            if (captures == null) return;
            foreach (var group in captures) if (group) group.enabled = false;
        }

        void OnDestroy()
        {
            if (captures != null)
                foreach (var group in captures) if (group) Destroy(group.gameObject);
        }
    }
}
