using System;
using System.Threading.Tasks;
#if ABPLAYER_PICO
using ByteDance.PICO.XR;
using ByteDance.PICO.OpenXR;
using System.Collections.Generic;
#else
using Meta.XR.MRUtilityKit;
#endif
using UnityEngine;
using UnityEngine.Rendering;
#if UNITY_ANDROID && !UNITY_EDITOR
using UnityEngine.Android;
#endif

namespace ABPlayer
{
    /// <summary>
    /// Quest uses the optional MRUK relight layer. On PICO the scene anchors
    /// supply receivers for both additive light and immersive relighting.
    /// </summary>
    internal sealed class MrukRoomRelight : MonoBehaviour
    {
        const string ShaderResourcePath = "Shaders/ABPlayerRoomRelight";
        const float FadeSpeed = 5.5f;

        // Prefer clean planar room shell (walls, floor, ceiling) over cluttered triangulated GLOBAL_MESH
        // so bunk beds, chairs, and scan clutter never produce faceted polygon outlines.
#if !ABPLAYER_PICO
        static readonly MRUKAnchor.SceneLabels RoomShellLabels =
            MRUKAnchor.SceneLabels.WALL_FACE |
            MRUKAnchor.SceneLabels.FLOOR |
            MRUKAnchor.SceneLabels.CEILING;
#endif

        static readonly int FilteredSmooth32TexId = Shader.PropertyToID("_FilteredSmooth32Tex");
        static readonly int ScreenCenterId = Shader.PropertyToID("_ScreenCenter");
        static readonly int ScreenRightId = Shader.PropertyToID("_ScreenRight");
        static readonly int ScreenUpId = Shader.PropertyToID("_ScreenUp");
        static readonly int ScreenEmitDirId = Shader.PropertyToID("_ScreenEmitDir");
        static readonly int ScreenHalfSizeId = Shader.PropertyToID("_ScreenHalfSize");
        static readonly int ScreenAmbientColorId = Shader.PropertyToID("_ScreenAmbientColor");
        static readonly int DimAmountId = Shader.PropertyToID("_DimAmount");
        static readonly int VideoEnergyId = Shader.PropertyToID("_VideoEnergy");
        static readonly int MasterWeightId = Shader.PropertyToID("_MasterWeight");
        static readonly int UseUvEdgeFeatherId = Shader.PropertyToID("_UseUvEdgeFeather");

        Relighted scene;
        PassThroughRelight passthroughRelight;
        MyVulkanSurfacePlugin player;

        GameObject mrukHost;
#if ABPLAYER_PICO
        internal const string SpatialPermission = "com.picovr.permission.SPATIAL_DATA";
        readonly List<Mesh> shell = new List<Mesh>();
        Vector3[] floorOutline, ceilingOutline;
        internal readonly List<Vector3> ReceiverVertices = new List<Vector3>();
        internal readonly List<Vector3> ReceiverTops = new List<Vector3>();
        int receiverSpaceRevision;
        internal bool ScreenSpillActive => false;
#if DEVELOPMENT_BUILD
        (bool meshVideo, bool room, bool spill, string status) lastPath;
#endif
        volatile bool spatialRequestResolved;
        volatile bool spatialRequestGranted;
#else
        MRUK mruk;
        EffectMesh effectMesh;
#endif
        Material runtimeMaterial;

#if UNITY_ANDROID && !UNITY_EDITOR
        bool permissionRequested;
#if !ABPLAYER_PICO
        bool permissionDeniedThisSession;
#endif
#endif
        const int MaxStartupRetries = 4;
        const float RetryDelaySeconds = 1.5f;

        bool loadAttempted;
        bool loadingRoom;
        bool hasRoomMesh;
        bool meshCurrentlyVisible;
        float currentWeight;
        int retryCount;
        float nextRetryTime;
        string diagnosticStatus = "dormant";

        internal bool HasActiveRoomMesh => hasRoomMesh && meshCurrentlyVisible && currentWeight > 0.01f;
        internal string DiagnosticStatus => diagnosticStatus;
        // Share the permission prompt, provider and retry policy. Windows do not
        // turn on film relighting or change its saved preference.
#if ABPLAYER_PICO
        internal Transform WindowRoom => mrukHost ? mrukHost.transform : null;
        internal readonly List<(Matrix4x4 pose, bool ceiling, List<Vector2> boundary)> WindowPlanes = new();
#else
        internal MRUKRoom WindowRoom => mruk ? mruk.GetCurrentRoom() : null;
#endif
        internal bool WindowRequestPending
        {
            get
            {
#if UNITY_ANDROID && !UNITY_EDITOR
                if (permissionRequested) return true;
#endif
                return loadingRoom || (retryCount > 0 && !loadAttempted);
            }
        }
        internal void RequestWindowRoom()
        {
            if (loadingRoom || hasRoomMesh) return;
            loadAttempted = false;
            retryCount = 0;
            nextRetryTime = 0f;
            TryActivateRoomMesh();
        }
#if UNITY_EDITOR || DEVELOPMENT_BUILD
        internal bool RoomLookupPending => WindowRequestPending;
#endif

        internal void Initialize(Relighted owner)
        {
            scene = owner;
            passthroughRelight = owner.GetComponentInChildren<PassThroughRelight>(true);
            player = MyVulkanSurfacePlugin.Instance ?? FindFirstObjectByType<MyVulkanSurfacePlugin>();
#if !ABPLAYER_PICO
            Relighted.OnImmersiveRelightModeChanged += OnImmersiveModeChanged;
            if (Relighted.GetImmersiveRelightMode())
                TryActivateRoomMesh();
#endif
        }

#if !ABPLAYER_PICO
        void OnImmersiveModeChanged(bool enabled)
        {
            if (enabled)
            {
                if (VirtualEnvironmentManager.IsVirtualEnvironmentEffectivelyVisible)
                {
                    currentWeight = 0f;
                    SetMeshVisible(false);
                    return;
                }
#if UNITY_ANDROID && !UNITY_EDITOR
                permissionDeniedThisSession = false;
#endif
                if (!hasRoomMesh)
                {
                    loadAttempted = false;
                    retryCount = 0;
                    nextRetryTime = 0f;
                }
                TryActivateRoomMesh();
            }
            else
            {
                currentWeight = 0f;
                SetMeshVisible(false);
            }
        }

#endif

#if ABPLAYER_PICO
#if UNITY_ANDROID && !UNITY_EDITOR
        // Only selecting a room-based MR card can prompt. Restoring a preference,
        // refocusing or retrying the provider must be silent.
        internal void RequestSpatialPermission()
        {
#if DEVELOPMENT_BUILD
            if (XrReplay.FixtureOrigin != null) return;
#endif
            if (permissionRequested || Permission.HasUserAuthorizedPermission(SpatialPermission)) return;
            permissionRequested = true;
            var callbacks = new PermissionCallbacks();
            // Android callbacks may arrive on the Java UI thread.
            callbacks.PermissionGranted += _ => { spatialRequestGranted = true; spatialRequestResolved = true; };
            callbacks.PermissionDenied += _ => { spatialRequestGranted = false; spatialRequestResolved = true; };
            Permission.RequestUserPermission(SpatialPermission, callbacks);
        }
#endif

        void OnApplicationFocus(bool focused)
        {
            if (!focused) return;
#if UNITY_ANDROID && !UNITY_EDITOR
#if DEVELOPMENT_BUILD
            if (XrReplay.FixtureOrigin != null) return;
#endif
            if (hasRoomMesh && !Permission.HasUserAuthorizedPermission(SpatialPermission))
            {
                ReleasePicoRoom();
                diagnosticStatus = "fallback:permission";
            }
#endif
            if (!loadingRoom && !hasRoomMesh)
                loadAttempted = false;
        }

        void ReleasePicoRoom()
        {
            SetMeshVisible(false);
            hasRoomMesh = false;
            foreach (var mesh in shell) if (mesh) Destroy(mesh);
            WindowPlanes.Clear();
            shell.Clear();
            ReceiverVertices.Clear();
            ReceiverTops.Clear();
            floorOutline = ceilingOutline = null;
            if (mrukHost) Destroy(mrukHost);
            mrukHost = null;
        }

        void TryActivateRoomMesh()
        {
            if (loadingRoom || loadAttempted || hasRoomMesh ||
                (VirtualEnvironmentManager.IsVirtualEnvironmentEffectivelyVisible && !VirtualEnvironmentManager.RoomWindowsRequested)) return;
#if DEVELOPMENT_BUILD && UNITY_ANDROID && !UNITY_EDITOR
            // A saved immersive preference can trigger Initialize before the
            // first replay Update has selected its room. Don't cache a denial.
            if (XrReplay.FixtureOrigin != null && !XrReplay.Running) return;
#endif
            loadAttempted = true;
#if UNITY_ANDROID && !UNITY_EDITOR
#if DEVELOPMENT_BUILD
            if (XrReplay.FixtureOrigin != null)
            {
                // A replay never reads room data or opens an OS dialog.
                diagnosticStatus = "fallback:permission";
                if (XrReplay.RoomScenario == "relight-no-room") diagnosticStatus = "fallback:no_room";
                if (XrReplay.RoomScenario == "relight-mesh") BuildFixtureRoom();
                return;
            }
#endif
            if (!Permission.HasUserAuthorizedPermission(SpatialPermission))
            {
                diagnosticStatus = "fallback:permission";
                return;
            }
            _ = LoadPicoRoom();
#else
            diagnosticStatus = "fallback:editor";
#endif
        }

        async Task LoadPicoRoom()
        {
            loadingRoom = true;
            try
            {
                var provider = PxrSenseDataProviderType.SceneCapture;
                diagnosticStatus = "fallback:provider";
                if (!PicoRoomFeature.Ready) return;
                receiverSpaceRevision = PicoRoomFeature.SpaceRevision;
                // Resolve the enabled XR_PICO entry points on this session. The
                // Unity SDK can have a null cached provider function even when
                // Android permission and all OpenXR extensions are available.
                if (await TryOpenXrRoom()) return;
                if (!this || !PicoRoomFeature.Ready) return;
                if (!PicoRoomFeature.EnsureSceneProvider()) return;
                PXR_MixedReality.GetSenseDataProviderState(provider, out var state);
                if (state != PxrSenseDataProviderState.Running &&
                    await PXR_MixedReality.StartSenseDataProvider(provider, destroyCancellationToken) != PxrResult.SUCCESS) return;
                if (!this) return;
                var labels = new[] {PxrSemanticLabel.Wall, PxrSemanticLabel.Floor, PxrSemanticLabel.Ceiling,
                    PxrSemanticLabel.Table, PxrSemanticLabel.Cabinet};
                var result = await PXR_MixedReality.QuerySceneAnchorAsync(labels, destroyCancellationToken);
                if (this && result.result != PxrResult.SUCCESS)
                {
                    // Older scene providers may support only the room shell.
                    Array.Resize(ref labels, 3);
                    result = await PXR_MixedReality.QuerySceneAnchorAsync(labels, destroyCancellationToken);
                }
                if (!this || result.result != PxrResult.SUCCESS) return;
#if UNITY_ANDROID && !UNITY_EDITOR
                if (!Permission.HasUserAuthorizedPermission(SpatialPermission))
                {
                    diagnosticStatus = "fallback:permission";
                    return;
                }
#endif
                diagnosticStatus = "fallback:no_room";
                if (result.anchorHandleList == null || result.anchorHandleList.Count == 0) return;
                foreach (var id in result.anchorHandleList)
                {
                    if (PXR_MixedReality.LocateAnchor(id, out var pos, out var rot) != PxrResult.SUCCESS) continue;
                    if (PXR_MixedReality.GetSceneSemanticLabel(id, out var kind) != PxrResult.SUCCESS ||
                        Array.IndexOf(labels, kind) < 0) continue;
                    if (kind == PxrSemanticLabel.Table || kind == PxrSemanticLabel.Cabinet)
                    {
                        if (PXR_MixedReality.GetSceneBox3DData(id, out var offset, out var orientation, out var box) == PxrResult.SUCCESS)
                            AddRoomTop(pos, rot, offset, orientation, box);
                        continue;
                    }
                    Vector2[] polygon;
                    if (kind == PxrSemanticLabel.Wall)
                    {
                        if (PXR_MixedReality.GetSceneBox2DData(id, out var center, out var size) != PxrResult.SUCCESS) continue;
                        Vector2 a = size * .5f, b = new Vector2(a.x, -a.y);
                        polygon = new[] {center-a, center+b, center+a, center-b};
                    }
                    else if (PXR_MixedReality.GetScenePolygonData(id, out polygon) != PxrResult.SUCCESS) continue;
                    AddRoomPlane(kind, pos, rot, polygon);
                }
                FinishPicoScan(result.anchorHandleList.Count);
            }
            catch (OperationCanceledException) { }
            catch (Exception e) { diagnosticStatus = "fallback:" + e.GetType().Name; Debug.LogWarning(e.Message); }
            finally
            {
                loadingRoom = false;
                if (this && diagnosticStatus == "fallback:provider" && ++retryCount <= MaxStartupRetries)
                {
                    nextRetryTime = Time.unscaledTime + RetryDelaySeconds;
                    loadAttempted = false;
                }
            }
        }

        async Task<bool> TryOpenXrRoom()
        {
            float deadline = Time.realtimeSinceStartup + 8f;
            try
            {
                while (this && PicoRoomFeature.Ready && receiverSpaceRevision == PicoRoomFeature.SpaceRevision)
                {
                    if (Time.realtimeSinceStartup >= deadline)
                    {
                        diagnosticStatus = "fallback:scan_timeout";
                        return true;
                    }
#if UNITY_ANDROID && !UNITY_EDITOR
                    if (!Permission.HasUserAuthorizedPermission(SpatialPermission))
                    {
                        diagnosticStatus = "fallback:permission";
                        return true;
                    }
#endif
                    int result = PicoRoomFeature.Step(out int phase,out int count);
                    // Older public SDK headers only have the legacy BD API.
                    if (result < 0 && phase == 0) return false;
                    if (result < 0)
                    {
                        diagnosticStatus = $"fallback:xr_{phase}_{result}";
                        Debug.LogWarning("[ABPLight] " + diagnosticStatus);
                        return true;
                    }
                    if (phase != 7) { await Task.Yield(); continue; }
                    var polygon = new Vector2[256];
                    for (int i=0; i<count; i++)
                    {
                        int n = PicoRoomFeature.Read(i,out var item,polygon);
                        if (n <= 0 || n > polygon.Length) continue;
                        var pos = item.position;
                        var rot = item.rotation;
                        pos.z = -pos.z;
                        rot.z = -rot.z;
                        rot.w = -rot.w;
                        if (item.label == PxrSemanticLabel.Table || item.label == PxrSemanticLabel.Cabinet)
                            AddRoomTop(pos,rot,item.boxCenter,item.boxRotation,item.extent);
                        else if (n >= 3)
                        {
                            var outline = new Vector2[n];
                            Array.Copy(polygon,outline,n);
                            AddRoomPlane(item.label,pos,rot,outline);
                        }
                    }
                    FinishPicoScan(count);
                    return true;
                }
                return true;
            }
            finally { PicoRoomFeature.CloseScan(); }
        }

        void OnDisable()
        {
            currentWeight = 0f;
            SetMeshVisible(false);
        }

        void EnsureReceiverSpace()
        {
            if (!mrukHost)
            {
                mrukHost = new GameObject("PICO Room");
                mrukHost.SetActive(false);
                var rig = FindFirstObjectByType<OVRCameraRig>();
                if (rig) mrukHost.transform.SetParent(rig.trackingSpace, false);
            }
        }

        void AddRoomTop(Vector3 pos, Quaternion rot, Vector3 offset, Quaternion orientation, Vector3 box)
        {
            if (!OVRCameraRig.ValidPosition(pos) || !OVRCameraRig.ValidRotation(rot) ||
                !OVRCameraRig.ValidPosition(offset) || !OVRCameraRig.ValidRotation(orientation) ||
                !(box.x >= .2f && box.x <= 5f && box.z >= .2f && box.z <= 5f && box.y >= .03f && box.y <= 3.5f)) return;
            // SDK 6.3.2 QuerySceneAnchorAsync converts the anchor pose to Unity
            // but leaves its local Box3D pose in right-handed coordinates.
            offset.z = -offset.z;
            orientation.z = -orientation.z;
            orientation.w = -orientation.w;
            rot = rot.normalized;
            var axes = rot * orientation.normalized;
            var n = axes * Vector3.up;
            if (Mathf.Abs(n.y) < .94f) return;
            // Use only an upward-facing surface. The box sides are unreliable,
            // particularly the empty space between table legs.
            float sign = Mathf.Sign(n.y);
            var center = pos + rot * offset + n * (.5f * sign * box.y);
            var u = axes * Vector3.right * box.x;
            var v = axes * Vector3.forward * (sign * box.z);
            var a = center - (u + v) * .5f;
            EnsureReceiverSpace();
            ReceiverTops.Add(a);
            ReceiverTops.Add(a + v);
            ReceiverTops.Add(a + u);
        }

        void AddRoomPlane(PxrSemanticLabel kind, Vector3 pos, Quaternion rot, Vector2[] polygon)
        {
            if (!OVRCameraRig.ValidPosition(pos) || !OVRCameraRig.ValidRotation(rot)) return;
            var mesh = PlaneMesh(polygon);
            if (!mesh) return;
            EnsureReceiverSpace();
            shell.Add(mesh);
            if (kind == PxrSemanticLabel.Wall || kind == PxrSemanticLabel.Ceiling)
                WindowPlanes.Add((Matrix4x4.TRS(pos, rot.normalized, Vector3.one),
                    kind == PxrSemanticLabel.Ceiling, new List<Vector2>(polygon)));
            // Never draw the polygons over the passthrough. Ray intersections
            // determine the light, with no geometry colour or max-blend seams.
            var vertices = mesh.vertices;
            var rotation = rot.normalized;
            if (kind == PxrSemanticLabel.Floor || kind == PxrSemanticLabel.Ceiling)
            {
                var outline = Array.ConvertAll(vertices, v => pos + rotation * v);
                if (kind == PxrSemanticLabel.Floor) floorOutline = outline;
                else ceilingOutline = outline;
            }
            foreach (int index in mesh.triangles)
                ReceiverVertices.Add(pos + rotation * vertices[index]);
        }

        void FinishPicoScan(int count)
        {
            int walls = WindowPlanes.FindAll(p => !p.ceiling).Count;
            int ceilings = WindowPlanes.Count - walls;
            int floors = shell.Count - WindowPlanes.Count;
            // Some scans provide just two matching horizontal contours.
            // The inferred segments can receive light, never host windows.
            int inferred = walls == 0 && floors == 1 && ceilings == 1
                ? AppendBoundaryWalls(ReceiverVertices, ReceiverTops.Count/3, floorOutline, ceilingOutline) : 0;
            floorOutline = ceilingOutline = null;
            hasRoomMesh = shell.Count > 0 || ReceiverTops.Count > 0;
            diagnosticStatus = hasRoomMesh ? $"active:RoomShell({shell.Count})" :
                count == 0 ? "fallback:no_room" : "fallback:unlocated";
            Debug.Log($"[ABPLight] {diagnosticStatus} entities={count} walls={walls} floors={floors} " +
                $"ceilings={ceilings} inferred={inferred} tops={ReceiverTops.Count/3}");
        }

        internal static int AppendBoundaryWalls(List<Vector3> receivers, int tops, Vector3[] floor, Vector3[] ceiling)
        {
            if (floor == null || ceiling == null || floor.Length != ceiling.Length) return 0;
            int n = floor.Length;
            if (n < 3 || receivers.Count/3 + tops + n*2 > PicoScreenLight.MaxTriangles) return 0;
            float height = ceiling[0].y - floor[0].y;
            if (height < 1.8f || height > 6f) return 0;
            var up = Vector3.up * height;
            // The starting corner and winding can differ. Reject the entire
            // inference if any corner is missing, tilted or from another room.
            for (int first = 0; first < n; ++first)
            for (int step = -1; step <= 1; step += 2)
            {
                int k = 0;
                for (; k < n; ++k)
                {
                    int j = (first + step*k + n) % n;
                    if (Mathf.Abs(floor[k].y - floor[0].y) > .06f ||
                        (floor[k] + up - ceiling[j]).sqrMagnitude > .01f) break;
                }
                if (k != n) continue;
                for (int i = 0; i < n; ++i)
                {
                    var a = floor[i];
                    var b = floor[(i+1)%n];
                    receivers.Add(a); receivers.Add(b); receivers.Add(b+up);
                    receivers.Add(a); receivers.Add(b+up); receivers.Add(a+up);
                }
                return n;
            }
            return 0;
        }

#if DEVELOPMENT_BUILD && UNITY_ANDROID && !UNITY_EDITOR
        internal int FixturePlaneCount => shell.Count;
        void BuildFixtureRoom()
        {
            var floor = new[] { new Vector2(-3,-3), new Vector2(3,-3), new Vector2(3,1),
                new Vector2(2,1), new Vector2(2,3), new Vector2(-3,3) };
            AddRoomPlane(PxrSemanticLabel.Floor, Vector3.zero, Quaternion.Euler(-90,0,0), floor);
            Array.Reverse(floor);
            AddRoomPlane(PxrSemanticLabel.Ceiling, Vector3.up * 3, Quaternion.Euler(90,0,0), floor);
            AddRoomPlane(PxrSemanticLabel.Wall, new Vector3(0,1.5f,3), Quaternion.identity,
                new[] { new Vector2(-3,-1.5f), new Vector2(2,-1.5f), new Vector2(2,1.5f), new Vector2(-3,1.5f) });
            int triangles = 0;
            foreach (var mesh in shell) triangles += mesh.triangles.Length / 3;
            var box = new Vector3(1.2f,.76f,.64f);
            var offset = new Vector3(0,.38f,-1.05f);
            AddRoomTop(Vector3.zero,Quaternion.identity,offset,Quaternion.identity,box);
            AddRoomTop(Vector3.zero,Quaternion.identity,offset,Quaternion.Euler(90,0,0),box);
            AddRoomTop(Vector3.zero,Quaternion.identity,offset,Quaternion.identity,Vector3.zero);
            hasRoomMesh = shell.Count == 3 && triangles == 10 && ReceiverTops.Count == 3 &&
                (ReceiverTops[1]+ReceiverTops[2])*.5f == new Vector3(0,.76f,1.05f);
            diagnosticStatus = hasRoomMesh ? "active:RoomShell(3)" : "fallback:invalid_fixture";
        }
#endif

        // Ear clipping keeps concave floor plans from projecting light across a missing corner.
        static Mesh PlaneMesh(Vector2[] vertices)
        {
            if (vertices == null || vertices.Length < 3 || vertices.Length > 1024) return null;
            static float Cross(Vector2 a, Vector2 b, Vector2 c) => (b.x-a.x)*(c.y-a.y)-(b.y-a.y)*(c.x-a.x);
            var ids = new List<int>();
            var triangles = new List<int>();
            float area = 0;
            for (int i = 0; i < vertices.Length; i++)
            {
                if (!(vertices[i].sqrMagnitude < 1e8f)) return null;
                ids.Add(i);
                area += Cross(Vector2.zero, vertices[i], vertices[(i+1)%vertices.Length]);
            }
            if (area < 0) ids.Reverse();
            while (ids.Count >= 3)
            {
                int n = ids.Count;
                for (int i = 0; i < n; i++)
                {
                    int a = ids[(i+n-1)%n], b = ids[i], c = ids[(i+1)%n];
                    float d = Cross(vertices[a], vertices[b], vertices[c]);
                    if (Mathf.Abs(d) < 1e-7f) { ids.RemoveAt(i); break; }
                    if (d < 0 || ids.Exists(p => p != a && p != b && p != c &&
                        Cross(vertices[a],vertices[b],vertices[p]) >= 0 &&
                        Cross(vertices[b],vertices[c],vertices[p]) >= 0 &&
                        Cross(vertices[c],vertices[a],vertices[p]) >= 0)) continue;
                    triangles.AddRange(new[]{a,b,c});
                    ids.RemoveAt(i);
                    break;
                }
                if (ids.Count == n) return null;
            }
            if (triangles.Count == 0) return null;
            var mesh = new Mesh { vertices = Array.ConvertAll(vertices, p => (Vector3)p), uv = vertices,
                                  triangles = triangles.ToArray() };
            mesh.RecalculateNormals();
            return mesh;
        }
#else
        void OnApplicationFocus(bool focused)
        {
            if (!focused || !isActiveAndEnabled) return;
            bool windows = VirtualEnvironmentManager.RoomWindowsRequested;
            if (VirtualEnvironmentManager.IsVirtualEnvironmentEffectivelyVisible && !windows) return;
            if ((windows || Relighted.GetImmersiveRelightMode()) && !hasRoomMesh && !loadingRoom)
            {
#if UNITY_ANDROID && !UNITY_EDITOR
                if (Permission.HasUserAuthorizedPermission(OVRPermissionsRequester.ScenePermission))
                {
                    permissionDeniedThisSession = false;
                    loadAttempted = false;
                    _ = LoadDeviceRoomAsync();
                }
#endif
            }
        }

        void TryActivateRoomMesh()
        {
            if (hasRoomMesh || loadingRoom || loadAttempted) return;
#if UNITY_ANDROID && !UNITY_EDITOR
            if (!Permission.HasUserAuthorizedPermission(OVRPermissionsRequester.ScenePermission))
            {
                if (permissionRequested || permissionDeniedThisSession) return;
                permissionRequested = true;
                var callbacks = new PermissionCallbacks();
                callbacks.PermissionGranted += permissionName =>
                {
                    permissionRequested = false;
                    permissionDeniedThisSession = false;
                    if (this && isActiveAndEnabled && (Relighted.GetImmersiveRelightMode() || VirtualEnvironmentManager.RoomWindowsRequested))
                        _ = LoadDeviceRoomAsync();
                };
                callbacks.PermissionDenied += permissionName =>
                {
                    permissionRequested = false;
                    permissionDeniedThisSession = true;
                    diagnosticStatus = "fallback:permission_denied";
                    Debug.Log("[MrukRoomRelight] Scene permission denied; using full-passthrough LUT fallback.");
                };
                Permission.RequestUserPermission(OVRPermissionsRequester.ScenePermission, callbacks);
                return;
            }
            _ = LoadDeviceRoomAsync();
#else
            // In Unity Editor / desktop preview, skip Quest device scene loading cleanly and stay on full-passthrough fallback.
            loadAttempted = true;
            diagnosticStatus = "fallback:editor";
#endif
        }

        bool EnsureMaterial()
        {
            if (runtimeMaterial) return true;
            var shader = Resources.Load<Shader>(ShaderResourcePath);
            if (!shader) shader = Shader.Find("Hidden/ABPlayer/RoomRelight3D");
            if (!shader)
            {
                Debug.LogWarning("[MrukRoomRelight] Room relight shader unavailable; using full-passthrough fallback.");
                return false;
            }
            runtimeMaterial = new Material(shader)
            {
                name = "ABPlayer Room Relight 3D (Runtime)",
                hideFlags = HideFlags.DontSave
            };
            return true;
        }

        bool EnsureMrukComponents()
        {
            if (!EnsureMaterial()) return false;
            if (mruk && effectMesh) return true;

            var existing = MRUK.Instance;
            if (existing)
            {
                mruk = existing;
                if (!mrukHost)
                {
                    mrukHost = new GameObject("ABPlayerMRUKEffectMesh");
                    mrukHost.SetActive(false);
                    mrukHost.transform.SetParent(transform, false);
                    effectMesh = ConfigureEffectMesh(mrukHost);
                    mrukHost.SetActive(true);
                }
                return true;
            }

            mrukHost = new GameObject("ABPlayerMRUKHost");
            mrukHost.SetActive(false);
            mrukHost.transform.SetParent(transform, false);

            mruk = mrukHost.AddComponent<MRUK>();
            mruk.SceneSettings = new MRUK.MRUKSettings
            {
                DataSource = MRUK.SceneDataSource.Device,
                LoadSceneOnStartup = false
            };
            effectMesh = ConfigureEffectMesh(mrukHost);
            mrukHost.SetActive(true);
            return true;
        }

        EffectMesh ConfigureEffectMesh(GameObject host)
        {
            var em = host.AddComponent<EffectMesh>();
            em.SpawnOnStart = MRUK.RoomFilter.None;
            em.MeshMaterial = runtimeMaterial;
            em.Colliders = false;
            em.CastShadow = false;
            em.CutHoles = 0;
            em.HideMesh = true;
            em.Layer = 0;
            em.textureCoordinateModes = new[]
            {
                new EffectMesh.TextureCoordinateModes
                {
                    WallU = EffectMesh.WallTextureCoordinateModeU.STRETCH_SECTION,
                    WallV = EffectMesh.WallTextureCoordinateModeV.STRETCH,
                    AnchorUV = EffectMesh.AnchorTextureCoordinateMode.STRETCH
                }
            };
            return em;
        }

        async Task LoadDeviceRoomAsync()
        {
            if (loadingRoom || hasRoomMesh) return;
            loadingRoom = true;
            loadAttempted = true;
            try
            {
                if (!EnsureMrukComponents()) return;

                MRUKRoom room = mruk.GetCurrentRoom();
                if (room == null)
                {
                    // Never force Meta Space Setup mid-playback; gracefully fall back to full-passthrough LUT if unscanned.
                    var result = await mruk.LoadSceneFromDevice(requestSceneCaptureIfNoDataFound: false, removeMissingRooms: true);
                    if (!this || !isActiveAndEnabled) return;
                    if (result != MRUK.LoadDeviceResult.Success)
                    {
                        diagnosticStatus = $"fallback:{result}";
                        bool retryable = result == MRUK.LoadDeviceResult.NotInitialized
                            || result == MRUK.LoadDeviceResult.DiscoveryOngoing
                            || (result == MRUK.LoadDeviceResult.NoRoomsFound && retryCount < 2);
                        if (retryable && retryCount < MaxStartupRetries)
                        {
                            retryCount++;
                            loadAttempted = false;
                            nextRetryTime = Time.unscaledTime + RetryDelaySeconds;
                            Debug.Log($"[MrukRoomRelight] LoadSceneFromDevice returned {result}; retry {retryCount}/{MaxStartupRetries} in {RetryDelaySeconds:0.0}s.");
                        }
                        else
                        {
                            Debug.Log($"[MrukRoomRelight] LoadSceneFromDevice returned {result}; using full-passthrough LUT fallback.");
                        }
                        return;
                    }
                    room = mruk.GetCurrentRoom();
                }

                if (!this || !isActiveAndEnabled || room == null || !effectMesh) return;

                bool hasRoomShell = false;
                bool hasGlobalMesh = false;
                if (room.Anchors != null)
                {
                    for (int i = 0; i < room.Anchors.Count; i++)
                    {
                        var anchor = room.Anchors[i];
                        if (!anchor) continue;
                        if (anchor.HasAnyLabel(MRUKAnchor.SceneLabels.WALL_FACE))
                            hasRoomShell = true;
                        if (anchor.HasAnyLabel(MRUKAnchor.SceneLabels.GLOBAL_MESH))
                            hasGlobalMesh = true;
                    }
                }

                if (!hasRoomShell && !hasGlobalMesh)
                {
                    diagnosticStatus = "fallback:no_shell_or_mesh";
                    Debug.Log("[MrukRoomRelight] Room has no wall shell or global mesh; using full-passthrough LUT fallback.");
                    return;
                }

                // Prefer clean flat room shell (WALL_FACE/FLOOR/CEILING); only fall back to GLOBAL_MESH if absent.
                bool usingRoomShell = hasRoomShell;
                if (runtimeMaterial)
                    runtimeMaterial.SetFloat(UseUvEdgeFeatherId, usingRoomShell ? 1f : 0f);
                effectMesh.Labels = usingRoomShell ? RoomShellLabels : MRUKAnchor.SceneLabels.GLOBAL_MESH;
                effectMesh.CutHoles = 0;
                effectMesh.MeshMaterial = runtimeMaterial;
                effectMesh.HideMesh = true;
                effectMesh.CreateMesh(room);

                int renderedCount = 0;
                foreach (var kv in effectMesh.EffectMeshObjects)
                {
                    var go = kv.Value?.effectMeshGO;
                    if (!go) continue;
                    go.layer = 0;
                    if (go.TryGetComponent<MeshRenderer>(out var mr))
                    {
                        mr.sharedMaterial = runtimeMaterial;
                        mr.shadowCastingMode = ShadowCastingMode.Off;
                        mr.receiveShadows = false;
                        mr.enabled = false;
                        renderedCount++;
                    }
                }

                hasRoomMesh = renderedCount > 0;
                meshCurrentlyVisible = false;
                string meshKind = usingRoomShell ? "RoomShell" : "GLOBAL_MESH";
                diagnosticStatus = hasRoomMesh
                    ? $"active:{meshKind}({renderedCount})"
                    : "fallback:zero_meshes";
                Debug.Log(hasRoomMesh
                    ? $"[MrukRoomRelight] Activated 3D room relight ({meshKind}, {renderedCount} mesh(es))."
                    : "[MrukRoomRelight] Room loaded with 0 renderable meshes; using full-passthrough LUT fallback.");
            }
            catch (Exception ex)
            {
                diagnosticStatus = $"fallback:exception:{ex.GetType().Name}";
                Debug.LogWarning($"[MrukRoomRelight] Room mesh setup failed ({ex.Message}); using full-passthrough LUT fallback.");
                hasRoomMesh = false;
            }
            finally
            {
                loadingRoom = false;
            }
        }

#endif
        void LateUpdate()
        {
            if (!scene) return;
#if ABPLAYER_PICO && UNITY_ANDROID && !UNITY_EDITOR
            if (hasRoomMesh && receiverSpaceRevision != PicoRoomFeature.SpaceRevision
#if DEVELOPMENT_BUILD
                && XrReplay.FixtureOrigin == null
#endif
                )
            {
                ReleasePicoRoom();
                loadAttempted = false;
                retryCount = 0;
            }
            if (spatialRequestResolved)
            {
                spatialRequestResolved = permissionRequested = false;
                loadAttempted = !spatialRequestGranted;
            }
#endif
            if (!player) player = MyVulkanSurfacePlugin.Instance;
            if (!passthroughRelight) passthroughRelight = scene.GetComponentInChildren<PassThroughRelight>(true);

            bool suppressForVirtualEnv = VirtualEnvironmentManager.IsVirtualEnvironmentEffectivelyVisible;
            bool needsRoom = VirtualEnvironmentManager.RoomWindowsRequested;
#if !ABPLAYER_PICO
            bool immersiveMode = !suppressForVirtualEnv && Relighted.GetImmersiveRelightMode();
            needsRoom |= immersiveMode;
#endif
            if (needsRoom &&
                !hasRoomMesh && !loadingRoom && !loadAttempted && Time.unscaledTime >= nextRetryTime)
                TryActivateRoomMesh();

            bool playing = player && player.HasFrame && player.VideoTexture &&
                !player.IsPanoMode.Value && !suppressForVirtualEnv &&
                !Relighted.GetNotInFeedOrJustSwitchedToAFeedButNoVideoPlaying();
            var screen = scene.screenTransform;

#if ABPLAYER_PICO
            bool lightVisible = !suppressForVirtualEnv && playing && screen &&
                !VirtualEnvironmentManager.RequiresUnderlayHolePunch && !FixedVenueAdapter.IsSeated &&
                player.FlatVideoVisible;
            float targetWeight = lightVisible
                ? Relighted.GetCurrentFlatVideoVisualAlpha() : 0f;
            if (!lightVisible) currentWeight = 0f;
#else
            float targetWeight = immersiveMode && hasRoomMesh && playing && screen && runtimeMaterial
                ? Relighted.GetCurrentFlatVideoVisualAlpha()
                : 0f;
#endif

            float dt = Mathf.Min(Time.unscaledDeltaTime, 1f / 20f);
            currentWeight = Mathf.MoveTowards(currentWeight, targetWeight, dt * FadeSpeed);

#if ABPLAYER_PICO
            SetMeshVisible(hasRoomMesh && currentWeight > .001f);
#if DEVELOPMENT_BUILD
            // A USB observer can distinguish a real room, denied permission and an empty scan
            // during normal playback without reading a frame, a pose or any anchor coordinates.
            var path = (player && player.UsingMeshVideoOutput, hasRoomMesh && currentWeight > .01f,
                        ScreenSpillActive, diagnosticStatus);
            if (path != lastPath)
            {
                lastPath = path;
                Debug.Log($"[ABPLight] meshVideo={lastPath.meshVideo} room={lastPath.room} spill={lastPath.spill} status={lastPath.status}");
            }
#endif
#else
            if (currentWeight <= 0.001f || !runtimeMaterial || !screen)
            {
                SetMeshVisible(false);
                return;
            }

            SetMeshVisible(hasRoomMesh);

            float intensity = Mathf.Clamp01(Relighted.GetExternalIntensity());
            float dim = 1f - intensity;
            Vector3 lossy = screen.lossyScale;

            if (scene.filteredsmooth32Texture)
                runtimeMaterial.SetTexture(FilteredSmooth32TexId, scene.filteredsmooth32Texture);
            runtimeMaterial.SetVector(ScreenCenterId, screen.position);
            runtimeMaterial.SetVector(ScreenRightId, screen.right);
            runtimeMaterial.SetVector(ScreenUpId, screen.up);
            // ABPlayer's screen transform points +Z away from the viewer; -forward faces into the room.
            runtimeMaterial.SetVector(ScreenEmitDirId, -screen.forward);
            runtimeMaterial.SetVector(ScreenHalfSizeId, new Vector4(
                Mathf.Max(0.1f, Mathf.Abs(lossy.x) * 0.5f),
                Mathf.Max(0.1f, Mathf.Abs(lossy.y) * 0.5f), 0f, 0f));
            runtimeMaterial.SetColor(ScreenAmbientColorId, passthroughRelight ? passthroughRelight.AmbientTint : Color.white);
            runtimeMaterial.SetFloat(DimAmountId, dim);
            runtimeMaterial.SetFloat(VideoEnergyId, passthroughRelight ? passthroughRelight.VideoEnergy : 0.6f);
            runtimeMaterial.SetFloat(MasterWeightId, currentWeight);
#endif
        }

        void SetMeshVisible(bool visible)
        {
#if ABPLAYER_PICO
            meshCurrentlyVisible = visible;
#else
            if (meshCurrentlyVisible == visible && (!effectMesh || effectMesh.HideMesh == !visible)) return;
            meshCurrentlyVisible = visible;
            if (!effectMesh) return;
            effectMesh.HideMesh = !visible;
            foreach (var kv in effectMesh.EffectMeshObjects)
            {
                var go = kv.Value?.effectMeshGO;
                if (go && go.TryGetComponent<MeshRenderer>(out var mr))
                    mr.enabled = visible;
            }
#endif
        }

        void OnDestroy()
        {
#if ABPLAYER_PICO
            ReleasePicoRoom();
#else
            Relighted.OnImmersiveRelightModeChanged -= OnImmersiveModeChanged;
            SetMeshVisible(false);
            if (effectMesh) effectMesh.DestroyMesh();
            if (mrukHost) Destroy(mrukHost);
#endif
            if (runtimeMaterial) Destroy(runtimeMaterial);
        }
    }
}
