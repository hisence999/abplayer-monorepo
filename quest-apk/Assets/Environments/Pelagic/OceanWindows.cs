using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

namespace ABPlayer
{
    // All portals write the same stencil bit, then scanned furniture subtracts
    // its silhouette. Reuse the opening mesh to release the bit before the UI.
    public sealed class OceanWindows
    {
        readonly PelagicAdapter owner;
        readonly QuestWindowRoom source = new();
        readonly GameObject root;
        readonly Mesh[] meshes = new Mesh[3];
        readonly MeshRenderer trim;
        readonly List<Vector3> vertices = new();
        readonly List<Color32> colors = new();
        readonly List<int>[] triangles = { new(), new(), new() };
        float nextCheck, warnAt;
        bool notified;
        Transform tracking;
        public int Openings { get; private set; }
        public int Blockers { get; private set; }

        public OceanWindows(PelagicAdapter adapter)
        {
            owner = adapter;
            root = new GameObject("Ocean windows") { layer = owner.gameObject.layer };
            root.transform.SetParent(owner.transform, false);
            for (int i = 0; i < meshes.Length; ++i)
                meshes[i] = new Mesh { name = "Portal " + i, hideFlags = HideFlags.DontSave };
            Part("Apertures", meshes[0], owner.openMask);
            Part("Scanned solids", meshes[1], owner.furnitureMask);
            trim = Part("Bronze rims", meshes[2], owner.trim);
            Part("Release stencil", meshes[0], owner.closeMask);
        }

        MeshRenderer Part(string name, Mesh mesh, Material material)
        {
            var go = new GameObject(name) { layer = owner.gameObject.layer };
            go.transform.SetParent(root.transform, false);
            go.AddComponent<MeshFilter>().sharedMesh = mesh;
            var r = go.AddComponent<MeshRenderer>();
            r.sharedMaterial = material;
            r.shadowCastingMode = ShadowCastingMode.Off;
            r.receiveShadows = false;
            r.lightProbeUsage = LightProbeUsage.Off;
            r.reflectionProbeUsage = ReflectionProbeUsage.Off;
            return r;
        }

        public void Start()
        {
            warnAt = Time.unscaledTime + 5;
            source.Request();
            Tick();
        }

        public void Refresh() => nextCheck = 0f;
        public void Tick()
        {
            if (Time.unscaledTime >= nextCheck)
            {
                nextCheck = Time.unscaledTime + .6f;
                if (source.Changed())
                {
                    Begin();
                    tracking = source.Fill(this);
                    if (Openings == 0) tracking = null;
                    Finish();
                }
                if (Openings == 0 && !notified && Time.unscaledTime >= warnAt && !source.Pending)
                {
                    notified = true;
                    Object.FindFirstObjectByType<TopBarPanelView>(FindObjectsInactive.Include)
                        ?.ShowFeedback("未找到可用墙面，已进入鲸游穹顶。扫描房间并允许空间数据后可开启海景天窗。", 4f);
                }
            }
            if (tracking)
                root.transform.SetPositionAndRotation(tracking.position, tracking.rotation);
            else root.transform.SetLocalPositionAndRotation(Vector3.zero, Quaternion.identity);
        }

        public void SetLight(MaterialPropertyBlock block) => trim.SetPropertyBlock(block);

        public void Begin()
        {
            vertices.Clear(); colors.Clear();
            foreach (var list in triangles) list.Clear();
            Openings = Blockers = 0;
        }

        public void Finish()
        {
            root.SetActive(Openings > 0);
            owner.SetWindowsVisible(Openings > 0);
            if (Openings == 0) return;
            for (int i = 0; i < meshes.Length; ++i)
            {
                var m = meshes[i];
                m.Clear();
                m.SetVertices(vertices);
                m.SetColors(colors);
                m.SetTriangles(triangles[i], 0);
            }
        }

        void Quad(int kind, int a, int b, int c, int d)
        {
            var t = triangles[kind];
            t.Add(a); t.Add(b); t.Add(c); t.Add(c); t.Add(d); t.Add(a);
        }

        public void Solid(Matrix4x4 pose, Bounds box)
        {
            if (Blockers >= 96) return;
            Blockers++;
            int s = vertices.Count;
            for (int j = 0; j < 8; ++j)
            {
                var v = new Vector3((j&1)==0?-1:1,(j&2)==0?-1:1,(j&4)==0?-1:1);
                vertices.Add(pose.MultiplyPoint3x4(box.center + Vector3.Scale(box.extents, v)));
                colors.Add(Color.black);
            }
            Quad(1,s,s+1,s+3,s+2); Quad(1,s+4,s+5,s+7,s+6);
            Quad(1,s,s+1,s+5,s+4); Quad(1,s+2,s+3,s+7,s+6);
            Quad(1,s,s+2,s+6,s+4); Quad(1,s+1,s+3,s+7,s+5);
        }

        public void Opening(Matrix4x4 pose, Rect rect)
        {
            if (rect.width < .68f || rect.height < .55f || Openings >= 16) return;
            Openings++;
            const int n = 32;
            float r = Mathf.Min(.17f, .18f * Mathf.Min(rect.width, rect.height));
            int Ring(float pad, float z, Color32 color)
            {
                int start = vertices.Count;
                for (int j=0;j<n;j++)
                {
                    float a = (j/8 + (j%8)/7f) * Mathf.PI * .5f;
                    float x = (j<8 || j>=24 ? rect.xMax-r : rect.xMin+r) + (r+pad)*Mathf.Cos(a);
                    float y = (j<16 ? rect.yMax-r : rect.yMin+r) + (r+pad)*Mathf.Sin(a);
                    vertices.Add(pose.MultiplyPoint3x4(new Vector3(x,y,z)));
                    colors.Add(color);
                }
                return start;
            }
            int prev = Ring(.001f, .011f, new Color32(4,12,16,255));
            for (int j=1;j<n-1;j++)
            {
                triangles[0].Add(prev); triangles[0].Add(prev+j); triangles[0].Add(prev+j+1);
            }
            void Band(float p, float z, byte red, byte green, byte blue)
            {
                int next = Ring(p,z,new Color32(red,green,blue,255));
                for (int j=0;j<n;j++)
                {
                    int k = (j+1)%n;
                    Quad(2,prev+j,prev+k,next+k,next+j);
                }
                prev = next;
            }
            Band(.004f,.04f,35,64,71);
            Band(.011f,.045f,184,137,78);
            Band(.018f,.047f,84,61,43);
            Band(.045f,.041f,26,30,36);
            Band(.061f,.004f,7,10,13);
        }

        public void Dispose()
        {
            root.SetActive(false);
            foreach (var m in meshes)
                if (Application.isPlaying) Object.Destroy(m); else Object.DestroyImmediate(m);
            if (Application.isPlaying) Object.Destroy(root); else Object.DestroyImmediate(root);
        }
    }
}
