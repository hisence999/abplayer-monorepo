using Oculus.Interaction;
using UnityEngine;

namespace ABPlayer.Interaction
{
    public class MyRayInteractorCursorVisual : MonoBehaviour
    {
        public RayInteractor _rayInteractor;
        public Renderer _renderer;
        public Color _hoverColor, _selectColor, _outlineColor;
        public float _offsetAlongNormal;
        public Transform _playerHead;
        private readonly RayCursor visual = new RayCursor();

        void Awake() => visual.Initialize(transform);
        void OnEnable() { if (_rayInteractor) _rayInteractor.WhenPostprocessed += UpdateVisual; UpdateVisual(); }
        void OnDisable() { if (_rayInteractor) _rayInteractor.WhenPostprocessed -= UpdateVisual; if (_renderer) _renderer.enabled = false; }
        void UpdateVisual() => visual.Draw(transform, _rayInteractor, _renderer, null, _playerHead,
            _hoverColor, _selectColor, _outlineColor, _offsetAlongNormal, 1f);
    }

    internal sealed class RayCursor
    {
        Vector3 baseScale;
        MaterialPropertyBlock properties;
        public void Initialize(Transform node)
        {
            baseScale = node.localScale;
            properties = new MaterialPropertyBlock();
        }

        public void Draw(Transform node, RayInteractor ray, Renderer renderer, GameObject cursor, Transform head,
            Color hover, Color select, Color outline, float offset, float intensity)
        {
            if (!renderer || !ray) return;
            var hit = ray.CollisionInfo;
            bool visible = ray.State != InteractorState.Disabled && hit.HasValue;
            if (cursor && cursor != node.gameObject && cursor.activeSelf != visible) cursor.SetActive(visible);
            renderer.enabled = visible;
            if (!visible) return;
            var normal = hit.Value.Normal;
            node.SetPositionAndRotation(ray.End + normal * offset, Quaternion.LookRotation(normal));
            if (head) node.localScale = baseScale * Vector3.Distance(node.position, head.position);
            bool down = ray.State == InteractorState.Select;
            renderer.GetPropertyBlock(properties);
            properties.SetColor("_Color", down ? select : hover);
            properties.SetColor("_OutlineColor", outline);
            properties.SetFloat("_RadialGradientScale", down ? 0.101f : 0.2f);
            properties.SetFloat("_RadialGradientIntensity", intensity);
            properties.SetFloat("_RadialGradientBackgroundOpacity", 1f);
            renderer.SetPropertyBlock(properties);
        }
    }
}
