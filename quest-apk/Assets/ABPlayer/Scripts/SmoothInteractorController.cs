using Oculus.Interaction;
using UnityEngine;

namespace ABPlayer
{
    [DefaultExecutionOrder(-100)]
    public class SmoothInteractorController : MonoBehaviour
    {
        public RayInteractor rightRayInteractor, leftRayInteractor;
        public Transform rightHandTrans, leftHandTrans;
        public float smoothSpeed = 5f;
        private Transform rightSmoothRayOrigin, leftSmoothRayOrigin;

        void Start()
        {
            rightSmoothRayOrigin = Bind(rightRayInteractor, rightHandTrans);
            leftSmoothRayOrigin = Bind(leftRayInteractor, leftHandTrans);
        }

        Transform Bind(RayInteractor interactor, Transform pointer)
        {
            if (!interactor || !pointer) return null;
            var origin = new GameObject(interactor.name + " Smooth Origin").transform;
            origin.SetParent(transform, false);
            origin.SetPositionAndRotation(pointer.position, pointer.rotation);
            interactor.InjectRayOrigin(origin);
            return origin;
        }

        void Update()
        {
            Follow(rightSmoothRayOrigin, rightHandTrans);
            Follow(leftSmoothRayOrigin, leftHandTrans);
        }

        void Follow(Transform origin, Transform pointer)
        {
            if (!origin || !pointer) return;
            // Snap cleanly if controller woke up far from its previous parked pose.
            if ((origin.position - pointer.position).sqrMagnitude > 0.25f * 0.25f)
            {
                origin.SetPositionAndRotation(pointer.position, pointer.rotation);
                return;
            }
            float dt = Application.isPlaying ? Time.unscaledDeltaTime : 0.016f;
            float rate = Mathf.Max(14f, smoothSpeed * 2.8f);
            float t = 1f - Mathf.Exp(-rate * Mathf.Clamp(dt, 0f, 0.1f));
            origin.SetPositionAndRotation(Vector3.Lerp(origin.position, pointer.position, t),
                Quaternion.Slerp(origin.rotation, pointer.rotation, t));
        }
    }
}
