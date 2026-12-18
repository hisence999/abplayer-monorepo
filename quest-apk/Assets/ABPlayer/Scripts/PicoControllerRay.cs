#if ABPLAYER_PICO
using System;
using Oculus.Interaction;
using UnityEngine;

// The canvas and the player share InputDetector's controller relock and trigger gate.
public sealed class PicoControllerRay : MonoBehaviour, IActiveState, ISelector
{
    public event Action WhenSelected;
    public event Action WhenUnselected;
    public bool Active { get; private set; }
    public bool Pressed { get; private set; }

    internal void Sample(bool ready, bool down)
    {
        Active = ready && isActiveAndEnabled;
        down &= Active;
        if (down == Pressed) return;
        Pressed = down;
        if (!Active) CancelPointer(GetComponent<RayInteractor>());
        (down ? WhenSelected : WhenUnselected)?.Invoke();
    }

    // A lost controller/hand must not turn into a successful pointer-up click.
    // Let PointableCanvasModule clear the press before ISDK unselects the ray.
    // ISDK nevertheless dispatches IPointerUpHandler synchronously on Cancel.
    // Identify that event so releasing the slider cannot commit a pending seek.
    private static int? cancelling;
    internal static bool IsCancelling(int pointerId) => cancelling == pointerId;

    internal static void CancelPointer(RayInteractor ray)
    {
        if (!ray || !ray.SelectedInteractable) return;
        var previous = cancelling;
        cancelling = ray.Identifier;
        try
        {
            ray.SelectedInteractable.PointableElement?.ProcessPointerEvent(
                new PointerEvent(ray.Identifier, PointerEventType.Cancel, Pose.identity, ray.Data));
        }
        finally { cancelling = previous; }
    }

    private void OnDisable() => Sample(false, false);
}
#endif
