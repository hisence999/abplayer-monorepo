using System;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UI;
using UnityEngine.Events;
using TMPro;

namespace ABPlayer
{
    public class PanoModeSliderInteractingTrigger : UnityEngine.MonoBehaviour,
        UnityEngine.EventSystems.IPointerDownHandler,
        UnityEngine.EventSystems.IPointerUpHandler,
        UnityEngine.EventSystems.IBeginDragHandler,
        UnityEngine.EventSystems.IEndDragHandler
    {
        public PanoModeController panoModeController;

        private void Awake()
        {
            if (panoModeController == null)
            {
                panoModeController = GetComponentInParent<PanoModeController>();
            }
        }

        public void OnPointerDown(UnityEngine.EventSystems.PointerEventData eventData)
        {
            if (panoModeController != null) panoModeController.OnSliderBeginInteract();
        }

        public void OnBeginDrag(UnityEngine.EventSystems.PointerEventData eventData)
        {
            if (panoModeController != null) panoModeController.OnSliderBeginInteract();
        }

        public void OnEndDrag(UnityEngine.EventSystems.PointerEventData eventData)
        {
            if (panoModeController != null) panoModeController.OnSliderEndInteract();
        }

        public void OnPointerUp(UnityEngine.EventSystems.PointerEventData eventData)
        {
#if ABPLAYER_PICO
            if (eventData != null && PicoControllerRay.IsCancelling(eventData.pointerId))
            {
                if (panoModeController) panoModeController.CancelSliderInteraction();
                return;
            }
#endif
            if (panoModeController != null) panoModeController.OnSliderEndInteract();
        }
    }
}
