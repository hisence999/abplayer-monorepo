using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;
namespace ABPlayer
{
    public class PlayerApp : UnityEngine.MonoBehaviour
    {
        public ABPlayer.AppModel appModel;
        public ABPlayer.NetworkManager networkManager;
        public ABPlayer.VideoPlayerManager videoPlayerManager;
        public ABPlayer.VideoUIManager videoUIManager;
        public ABPlayer.ViewModel viewModel;
        public PanoModeController panoModeController;

        [System.NonSerialized] public UIController uiController;

        private static PlayerApp _instance;
        private bool referencesScanned;

        public static PlayerApp Instance
        {
            get
            {
                if (_instance == null)
                {
                    _instance = UnityEngine.Object.FindFirstObjectByType<PlayerApp>(FindObjectsInactive.Include);
                }
                return _instance;
            }
        }

        private void Awake()
        {
            _instance = this;
            EnsureReferences();
        }

        T FindManager<T>() where T : Component
        {
            var child = GetComponentInChildren<T>(true);
            return child ? child : UnityEngine.Object.FindFirstObjectByType<T>(FindObjectsInactive.Include);
        }

        public void EnsureReferences()
        {
            referencesScanned = true;
            if (appModel == null)
                appModel = FindManager<AppModel>();
            if (networkManager == null)
                networkManager = FindManager<NetworkManager>();
            if (videoPlayerManager == null)
                videoPlayerManager = FindManager<VideoPlayerManager>();
            if (videoUIManager == null)
                videoUIManager = FindManager<VideoUIManager>();
            if (viewModel == null)
                viewModel = FindManager<ViewModel>();
            if (panoModeController == null)
                panoModeController = FindManager<PanoModeController>();
            if (uiController == null)
                uiController = FindManager<UIController>();
        }

        public static AppModel GetAppModel()
        {
            var inst = Instance;
            if (inst != null) { if (inst.appModel == null && !inst.referencesScanned) inst.EnsureReferences(); return inst.appModel; }
            return UnityEngine.Object.FindFirstObjectByType<AppModel>(FindObjectsInactive.Include);
        }

        public static NetworkManager GetNetworkManager()
        {
            var inst = Instance;
            if (inst != null) { if (inst.networkManager == null && !inst.referencesScanned) inst.EnsureReferences(); return inst.networkManager; }
            return UnityEngine.Object.FindFirstObjectByType<NetworkManager>(FindObjectsInactive.Include);
        }

        public static VideoPlayerManager GetVideoPlayerManager()
        {
            var inst = Instance;
            if (inst != null) { if (inst.videoPlayerManager == null && !inst.referencesScanned) inst.EnsureReferences(); return inst.videoPlayerManager; }
            return UnityEngine.Object.FindFirstObjectByType<VideoPlayerManager>(FindObjectsInactive.Include);
        }

        public static VideoUIManager GetVideoUIManager()
        {
            var inst = Instance;
            if (inst != null) { if (inst.videoUIManager == null && !inst.referencesScanned) inst.EnsureReferences(); return inst.videoUIManager; }
            return UnityEngine.Object.FindFirstObjectByType<VideoUIManager>(FindObjectsInactive.Include);
        }

        public static ViewModel GetViewModel()
        {
            var inst = Instance;
            if (inst != null) { if (inst.viewModel == null && !inst.referencesScanned) inst.EnsureReferences(); return inst.viewModel; }
            return UnityEngine.Object.FindFirstObjectByType<ViewModel>(FindObjectsInactive.Include);
        }

        public static PanoModeController GetPanoModeController()
        {
            var inst = Instance;
            if (inst != null) { if (inst.panoModeController == null && !inst.referencesScanned) inst.EnsureReferences(); return inst.panoModeController; }
            return UnityEngine.Object.FindFirstObjectByType<PanoModeController>(FindObjectsInactive.Include);
        }

        public static UIController GetUIController()
        {
            var inst = Instance;
            if (inst != null) { if (inst.uiController == null && !inst.referencesScanned) inst.EnsureReferences(); return inst.uiController; }
            return UnityEngine.Object.FindFirstObjectByType<UIController>(FindObjectsInactive.Include);
        }
    }
}
