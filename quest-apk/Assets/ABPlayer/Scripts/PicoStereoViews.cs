#if ABPLAYER_PICO
using System;
using System.Runtime.InteropServices;
using ByteDance.PICO.OpenXR;
using UnityEngine;

// Access the PICO OpenXR session already created by the SDK. This helper is abstract:
// it never registers an additional feature or creates an instance or session.
internal abstract class PicoStereoViews : OpenXRFeatureBase
{
    [StructLayout(LayoutKind.Sequential)]
    private struct SystemInfoXR
    {
        public int type;
        public IntPtr next;
        public int formFactor;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct View
    {
        public int type;
        public IntPtr next;
        public uint recommendedWidth, maxWidth, recommendedHeight, maxHeight;
        public uint recommendedSamples, maxSamples;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct Stereo { public View left, right; }

    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int GetProc(ulong instance, [MarshalAs(UnmanagedType.LPStr)] string name, out IntPtr fn);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int GetSystem(ulong instance, ref SystemInfoXR info, out ulong system);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    private delegate int GetViews(ulong instance, ulong system, int configuration, uint capacity, out uint count, ref Stereo views);

    public static bool TryGet(out Vector2Int recommended, out Vector2Int maximum)
    {
        recommended = maximum = default;
        if (!OVRManager.hasVrFocus || xrInstance == 0 || xrSession == 0) return false;
        try { return Query(out recommended, out maximum); }
        catch (Exception e)
        {
            Debug.LogWarning($"[ABPlayerDisplay] OpenXR view limits unavailable, retaining recommended resolution. {e.Message}");
            return false;
        }
    }

    private static bool Query(out Vector2Int recommended, out Vector2Int maximum)
    {
        recommended = maximum = default;
        if (xrGetInstanceProcAddr == IntPtr.Zero) return false;
        var getProc = Marshal.GetDelegateForFunctionPointer<GetProc>(xrGetInstanceProcAddr);
        if (getProc(xrInstance, "xrGetSystem", out var sys) != 0 || sys == IntPtr.Zero ||
            getProc(xrInstance, "xrEnumerateViewConfigurationViews", out var config) != 0 || config == IntPtr.Zero)
            return false;
        var getSystem = Marshal.GetDelegateForFunctionPointer<GetSystem>(sys);
        var getViews = Marshal.GetDelegateForFunctionPointer<GetViews>(config);
        var info = new SystemInfoXR { type = 4, formFactor = 1 }; // XR_TYPE_SYSTEM_GET_INFO, HMD
        var view = new View { type = 41 }; // XR_TYPE_VIEW_CONFIGURATION_VIEW
        var stereo = new Stereo { left = view, right = view };
        const int primaryStereo = 2;
        if (getSystem(xrInstance, ref info, out ulong system) != 0 ||
            getViews(xrInstance, system, primaryStereo, 2, out uint count, ref stereo) != 0 || count != 2) return false;
        recommended = new Vector2Int((int)Math.Max(stereo.left.recommendedWidth, stereo.right.recommendedWidth),
            (int)Math.Max(stereo.left.recommendedHeight, stereo.right.recommendedHeight));
        maximum = new Vector2Int((int)Math.Min(stereo.left.maxWidth, stereo.right.maxWidth),
            (int)Math.Min(stereo.left.maxHeight, stereo.right.maxHeight));
        return recommended.x > 0 && recommended.y > 0 && maximum.x >= recommended.x && maximum.y >= recommended.y;
    }
}
#endif
