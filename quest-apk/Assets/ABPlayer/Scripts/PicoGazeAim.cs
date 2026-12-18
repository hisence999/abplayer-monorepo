#if ABPLAYER_PICO
using UnityEngine;
using UnityEngine.UI;

// Filter the world direction, not eye rotation relative to a moving head.
// Never feed the snapped position back into the filter: the user must be
// able to leave a target by looking at its neighbour.
internal sealed class PicoGazeAim
{
    Vector3 direction;
    bool jumpPending;
    Selectable hovered;
    float outsideTime = -1;

    public void Reset()
    {
        direction = default;
        jumpPending = false;
        Hover(null);
    }

    public void Hover(Selectable control)
    {
        // Continuous controls (seek, scroll, text, WebView) need the real hit.
        hovered = control is Button or Toggle ? control : null;
        outsideTime = -1;
    }

    public Quaternion Sample(Vector3 origin, Quaternion gaze, float dt)
    {
        Vector3 raw = gaze * Vector3.forward;
        if (direction == Vector3.zero || dt > .1f)
        {
            direction = raw;
            jumpPending = false;
        }
        else
        {
            float angle = Vector3.Angle(direction, raw);
            // Reject a single outlier, then follow a saccade without sweeping
            // the pointer through every intermediate control.
            if (angle >= 2f)
            {
                if (jumpPending) direction = raw;
                jumpPending = !jumpPending;
            }
            else
            {
                jumpPending = false;
                if (angle > .09f)
                {
                    float tau = Mathf.Lerp(.055f, .010f, Mathf.InverseLerp(.45f, 1.65f, angle));
                    direction = Vector3.Lerp(direction, raw, 1 - Mathf.Exp(-dt / tau)).normalized;
                }
            }
        }
        var aim = direction;
        if (hovered && hovered.isActiveAndEnabled && hovered.IsInteractable() &&
            hovered.transform is RectTransform target)
            aim = Snap(origin, target, dt);
        return Quaternion.FromToRotation(raw, aim) * gaze;
    }

    Vector3 Snap(Vector3 origin, RectTransform target, float dt)
    {
        var plane = new Plane(target.forward, target.position);
        var ray = new Ray(origin, direction);
        if (!plane.Raycast(ray, out float distance)) return direction;
        Vector2 point = target.InverseTransformPoint(ray.GetPoint(distance));
        var rect = target.rect;
        Vector2 edge = new(Mathf.Clamp(point.x, rect.xMin, rect.xMax), Mathf.Clamp(point.y, rect.yMin, rect.yMax));
        float miss = Vector3.Angle(direction, target.TransformPoint(edge) - origin);
        // Small excursions across the edge should not change a click. A
        // sustained or unambiguous move must release even at a shared edge.
        // dt precedes the current observation. A single late frame cannot
        // constitute sustained evidence that the user crossed the boundary.
        outsideTime = rect.Contains(point) ? -1 : outsideTime < 0 ? 0 : outsideTime + dt;
        if (miss > .32f || outsideTime > .065f) return direction;
        // Center compact axes, inset the hit on long ones. Do not pull a
        // pointer to the middle of a wide poster or full-screen button.
        float radius = distance * Mathf.Tan(.85f * Mathf.Deg2Rad);
        float Axis(float value, float center, float size, float scale)
        {
            float extent = Mathf.Max(0, size * .5f - radius / Mathf.Max(.00001f, Mathf.Abs(scale)));
            return Mathf.Clamp(value, center - extent, center + extent);
        }
        Vector3 scale = target.lossyScale;
        Vector2 anchor = new(Axis(point.x, rect.center.x, rect.width, scale.x),
                             Axis(point.y, rect.center.y, rect.height, scale.y));
        return (target.TransformPoint(anchor) - origin).normalized;
    }

#if UNITY_EDITOR
    internal static void Check()
    {
        var aim = new PicoGazeAim();
        foreach (float hz in new[] { 72f, 90f, 120f })
        {
            aim.Reset();
            float Step(float yaw) => Vector3.Angle(Vector3.forward,
                aim.Sample(Vector3.zero, Quaternion.Euler(0, yaw, 0), 1f / hz) * Vector3.forward);
            Step(0);
            for (int i = 0; i < 60; i++)
                if (Step(i % 2 == 0 ? .42f : -.42f) > .14f)
                    throw new System.InvalidOperationException("Gaze jitter was not damped.");
            if (Step(8) > .14f || Step(0) > .14f || Step(-8) > .14f || Step(-8) < 7.95f)
                throw new System.InvalidOperationException("Gaze outlier or saccade response failed.");
            aim.Reset();
            if (Step(20) < 19.95f) throw new System.InvalidOperationException("Stale gaze after focus loss.");
        }
        var button = new GameObject("Gaze edge", typeof(RectTransform), typeof(Button));
        var slider = new GameObject("Gaze precision", typeof(RectTransform), typeof(Slider));
        try
        {
            foreach (var node in new[] { button, slider })
            {
                var rect = (RectTransform)node.transform;
                rect.position = Vector3.forward;
                rect.sizeDelta = Vector2.one * .025f;
            }
            aim.Reset();
            aim.Hover(button.GetComponent<Button>());
            float Look(float yaw, float dt) => Vector3.Angle(Vector3.forward,
                aim.Sample(Vector3.zero, Quaternion.Euler(0, yaw, 0), dt) * Vector3.forward);
            if (Look(.85f, .12f) > .05f || Look(.85f, .035f) > .05f || Look(.85f, .035f) < .8f)
                throw new System.InvalidOperationException("Gaze edge hysteresis failed.");
            aim.Reset();
            aim.Hover(slider.GetComponent<Slider>());
            if (Look(.5f, .01f) < .48f) throw new System.InvalidOperationException("Gaze snapped a slider.");
        }
        finally
        {
            Object.DestroyImmediate(button);
            Object.DestroyImmediate(slider);
        }
    }
#endif
}
#endif
