using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;
namespace ABPlayer
{
    public class UIThemeProfile : UnityEngine.ScriptableObject
    {
        public bool useFrostedPanels;
        public int downsampleDivisor;
        public float gaussianSigma;
        public float edgeExtensionScale;
        public UnityEngine.Color searchTagDefaultText;
        public UnityEngine.Color searchTagSelectedText;
        public UnityEngine.Color searchUnderlineSelected;
        public UnityEngine.Color searchUnderlineUnselected;
        public UnityEngine.Color searchFilterEnabled;
        public UnityEngine.Color searchFilterDisabled;
    }
}
