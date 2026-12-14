#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System;
using Oculus.Interaction;
using Oculus.Interaction.Input;
using UnityEngine;

namespace ABPlayer
{
    // Inject raw device samples upstream of the scene's selector, pointer pose and interactors.
    public sealed class ReplayInput : IDisposable
    {
        sealed class Source<T> : IDataSource<T> where T : class
        {
            public T Data;
            public int CurrentDataVersion { get; private set; }
            public event Action InputDataAvailable = delegate { };
            public T GetData() => Data;
            public void MarkInputDataRequiresUpdate() { CurrentDataVersion++; InputDataAvailable(); }
        }

        readonly Controller controller;
        readonly Hand hand;
        readonly IDataSource<ControllerDataAsset> previousController;
        readonly IDataSource<HandDataAsset> previousHand;
        readonly Source<ControllerDataAsset> controllerSource = new Source<ControllerDataAsset>();
        readonly Source<HandDataAsset> handSource = new Source<HandDataAsset>();
        readonly Transform eye;
        readonly bool left;
        public readonly RayInteractor ControllerRay, HandRay;
        public bool UsingHand { get; private set; }
        public bool Pressed { get; private set; }
        public bool Tracked = true;
        public Vector3 Target;
        public Vector3 HandOffset;
        public Vector3 Origin => eye.TransformPoint(new Vector3(left ? -.22f : .22f, -.23f, .24f) + HandOffset);
        // Compensate for Meta controller pointer-pose child offset so narrow near-compact controls (1.15m / 0.58x) are hit dead-center.
        public Vector3 AimOrigin => Ray && Connected && (Ray.Origin - Origin).sqrMagnitude < 0.08f * 0.08f ? Ray.Origin : Origin;

        public ReplayInput(ABPlayer.Interaction.CommonData scene, Transform head, bool useLeft)
        {
            eye = head;
            left = useLeft;
            controller = left ? scene.leftController : scene.rightController;
            hand = left ? scene.leftHand : scene.rightHand;
            ControllerRay = left ? scene.leftControllerRayInteractor : scene.rightControllerRayInteractor;
            HandRay = left ? scene.leftHandRayInteractor : scene.rightHandRayInteractor;
            previousController = controller.ModifyDataFromSource;
            previousHand = hand.ModifyDataFromSource;
            var controllerData = new ControllerDataAsset();
            controllerData.CopyFrom(previousController.GetData());
            var handData = new HandDataAsset();
            handData.CopyFrom(previousHand.GetData());
            controllerSource.Data = controllerData;
            handSource.Data = handData;
            if (controllerData.Config?.TrackingToWorldTransformer == null || handData.Config?.TrackingToWorldTransformer == null)
                throw new InvalidOperationException("Tracking space is missing from the scene input sources");
            Target = Origin + eye.forward * 2;
            controller.InjectModifyDataFromSource(controllerSource);
            hand.InjectModifyDataFromSource(handSource);
        }

        public RayInteractor Ray => UsingHand ? HandRay : ControllerRay;
        public bool Connected => UsingHand ? hand.IsConnected : controller.IsConnected;
        public void SetMode(bool useHand) { Pressed = false; UsingHand = useHand; Tick(); }
        public void Trigger(bool down) { Pressed = down; Tick(); }

        public void Tick()
        {
            var aimFrom = AimOrigin;
            var dir = Target - aimFrom;
            var pose = new Pose(Origin, dir.sqrMagnitude > 1e-6f ? Quaternion.LookRotation(dir, eye.up) : eye.rotation);
            var c = controllerSource.Data;
            c.IsConnected = c.IsTracked = c.IsDataValid = Tracked && !UsingHand;
            c.IsDominantHand = !left;
            c.PointerPoseOrigin = c.RootPoseOrigin = c.IsTracked ? PoseOrigin.RawTrackedPose : PoseOrigin.None;
            c.RootPose = c.PointerPose = c.Config.TrackingToWorldTransformer.ToTrackingPose(pose);
            c.Input.SetButton(ControllerButtonUsage.TriggerButton, !UsingHand && Pressed);
            c.Input.SetAxis1D(ControllerAxis1DUsage.Trigger, !UsingHand && Pressed ? 1 : 0);
            var h = handSource.Data;
            h.IsDataValid = h.IsConnected = h.IsTracked = h.IsHighConfidence = Tracked && UsingHand;
            h.HandScale = 1f;
            h.IsDominantHand = !left;
            h.PointerPoseOrigin = h.RootPoseOrigin = h.IsTracked ? PoseOrigin.RawTrackedPose : PoseOrigin.None;
            h.Root = h.PointerPose = h.Config.TrackingToWorldTransformer.ToTrackingPose(pose);
            int finger = (int)HandFinger.Index;
            h.IsFingerHighConfidence[finger] = UsingHand;
            h.IsFingerPinching[finger] = UsingHand && Pressed;
            h.FingerPinchStrength[finger] = h.IsFingerPinching[finger] ? 1 : 0;
            controllerSource.MarkInputDataRequiresUpdate();
            handSource.MarkInputDataRequiresUpdate();
            controller.MarkInputDataRequiresUpdate();
            hand.MarkInputDataRequiresUpdate();
        }

        public void Dispose()
        {
            controller.InjectModifyDataFromSource(previousController);
            hand.InjectModifyDataFromSource(previousHand);
            controller.MarkInputDataRequiresUpdate();
            hand.MarkInputDataRequiresUpdate();
        }
    }
}
#endif
