using System;
using Meta.XR;
using UnityEngine;
using UnityEngine.Android;

namespace ABPlayer
{
    public class PassthroughCameraCaptureManager : MonoBehaviour
    {
        const string CameraPermission = "horizonos.permission.HEADSET_CAMERA";
        public static PassthroughCameraCaptureManager Instance { get; private set; }
        public static event Action PermissionChanged;

        static volatile bool requestPending;
        static volatile bool refreshPending;
        static volatile bool lastRequestDenied;

        readonly PassthroughCameraAccess[] eyes = new PassthroughCameraAccess[2];
        public PassthroughCameraAccess Eye(int index) => eyes[index];
        static bool OnQuest => Application.platform == RuntimePlatform.Android;
        public static bool CanUseCameras => OnQuest && PassthroughCameraAccess.IsSupported &&
            Permission.HasUserAuthorizedPermission(CameraPermission);
        public static bool NeedsPermission => OnQuest && PassthroughCameraAccess.IsSupported &&
            !Permission.HasUserAuthorizedPermission(CameraPermission);
        public static bool LastRequestDenied => lastRequestDenied && NeedsPermission;

        void OnEnable()
        {
            Instance = this;
            RefreshCaptureState();
        }

        void OnDisable()
        {
            SetCaptureActive(false);
            if (Instance == this) Instance = null;
        }

        void Update()
        {
            if (!refreshPending) return;
            refreshPending = false;
            RefreshCaptureState();
            PermissionChanged?.Invoke();
        }

        void OnApplicationFocus(bool focused)
        {
            if (focused && isActiveAndEnabled)
            {
                requestPending = false;
                if (CanUseCameras) lastRequestDenied = false;
                RefreshCaptureState();
                PermissionChanged?.Invoke();
            }
        }

        public static void RequestCameraPermission()
        {
            if (!NeedsPermission)
            {
                requestPending = false;
                lastRequestDenied = false;
                if (Instance) Instance.RefreshCaptureState();
                PermissionChanged?.Invoke();
                return;
            }
            if (requestPending) return;
            requestPending = true;
            lastRequestDenied = false;
            var callbacks = new PermissionCallbacks();
            // AndroidJavaProxy callbacks run on Android's UI thread; defer Unity API calls to Update().
            callbacks.PermissionGranted += _ =>
            {
                requestPending = false;
                lastRequestDenied = false;
                refreshPending = true;
            };
            callbacks.PermissionDenied += _ =>
            {
                requestPending = false;
                lastRequestDenied = true;
                refreshPending = true;
            };
            Permission.RequestUserPermission(CameraPermission, callbacks);
        }

        void RefreshCaptureState() => SetCaptureActive(CanUseCameras);

        void SetCaptureActive(bool stream)
        {
            for (int i = 0; i < eyes.Length; i++)
            {
                if (stream && !eyes[i])
                {
                    var host = new GameObject(i == 0 ? "Left frosted glass camera" : "Right frosted glass camera");
                    host.SetActive(false);
                    host.transform.SetParent(transform, false);
                    eyes[i] = host.AddComponent<PassthroughCameraAccess>();
                    eyes[i].CameraPosition = (PassthroughCameraAccess.CameraPositionType)i;
                    eyes[i].RequestedResolution = new Vector2Int(640, 480);
                    eyes[i].TargetMaterial = null;
                }
                if (eyes[i]) eyes[i].gameObject.SetActive(stream);
            }
        }
    }
}
