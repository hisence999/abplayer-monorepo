using System.Collections.Generic;
using System.IO;
using UnityEditor.AssetImporters;
using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    // All tessellation and lighting are import-time work. The headset loads a non-readable mesh.
    [ScriptedImporter(4, "abvenue")]
    public sealed class VenueImporter : ScriptedImporter
    {
        public override void OnImportAsset(AssetImportContext ctx)
        {
            string id = File.ReadAllText(ctx.assetPath).Trim();
            var geometry = new VenueGeometry();
            var mesh = geometry.Bake(id);
            if (id=="lecture-301") ctx.AddObjectToAsset("sunDepth",geometry.WindowDepth());
            else ctx.AddObjectToAsset("seatDepth", geometry.SeatDepth());
            mesh.name = id;
            ctx.AddObjectToAsset("room", mesh);
            ctx.SetMainObject(mesh);
        }
    }

    sealed partial class VenueGeometry
    {
        // Materials 1-4 select quadrants of the surface sheet. 5 selects the stage fabric.
        enum Mapping { Default, Cloth=2, Local=3, Desk=4 }
        readonly struct Finish
        {
            public readonly Color color;
            public readonly int tile;
            public readonly float polish;
            public readonly bool selfLit;
            public readonly Mapping mapping;
            public Finish(int rgb, int tile = 0, float polish = 0f, bool selfLit = false, float energy = 1f, Mapping mapping = Mapping.Default)
            {
                color = new Color((rgb >> 16) / 255f, ((rgb >> 8) & 255) / 255f, (rgb & 255) / 255f).linear * energy;
                this.tile = tile;
                this.polish = polish;
                this.selfLit = selfLit;
                this.mapping = mapping;
            }
            public static implicit operator Finish(int color) => new Finish(color);
        }

        static readonly Finish Walnut = new(0xffdaba, 1, .14f, false, 1.25f);
        static readonly Finish Oak = new(0xffe2c1, 1, .2f, false, 2f);
        static readonly Finish Dark = new(0xaa7666, 1, .18f);
        static readonly Finish Stone = new(0xfff4e6, 2);
        static readonly Finish Leather = new(0xffeddb, 3, .27f);
        static readonly Finish Silk = new(0xfff4db, 4, .12f);
        static readonly Finish Wine = new(0xa01831, 4, .1f);
        static readonly Finish Gold = new(0xe4ae60, 0, .96f);
        static readonly Finish Bronze = new(0xa16b3c, 0, .65f);
        static readonly Finish Porcelain = new(0xfff8e5, 0, .52f);
        static readonly Finish Black = new(0x1c1c21, 0, .14f);
        static readonly Finish Lamp = new(0xffd384, 0, 0f, true, 1.45f);
        static readonly Finish Drape = new(0xffffff, 5, 0f, false, 1.04f);
        static readonly Finish China = new(0xfff2df, 6, .39f);
        static readonly Finish Glass = new(0xffedd7, 7, .82f);
        static readonly Finish Roses = new(0xffeee3, 8);
        static readonly Finish Brocade = new(0xffe9d1, 9, .08f);
        static readonly Finish TableCloth = new(0xfff3e5,9,.08f,false,1.9f,Mapping.Cloth);
        static readonly Finish DeskTop = new(0xffe2c1,1,.2f,false,2f,Mapping.Desk);
        static readonly Finish DeskRail = new(0xffdaba,1,.14f,false,1.25f,Mapping.Desk);
        static readonly Finish CourtFloor = new(0xfff4e6,2,mapping:Mapping.Desk);
        readonly List<Vector3> points = new(), normals = new();
        readonly List<Vector4> uv = new();
        readonly List<Color32> colors = new();
        readonly List<int> main = new(), curtains = new(), banquet = new();
        readonly List<Vector4> contact = new();
        Quaternion turn = Quaternion.identity;
        Vector3 origin;
        float modelScale = 1f;
        bool wedding, lecture;

        internal Mesh Bake(string id)
        {
            wedding = id == "table-08";
            lecture = id == "lecture-301";
            plate = VenuePlate.For(id);
            switch (id)
            {
                case "table-08": Banquet(); break;
                case "exhibit-07": Court(); break;
                case "on-air": ControlRoom(); break;
                case "rain-crossing": RainCrossing(); break;
                case "lecture-301": LectureRoom(); break;
                default: throw new InvalidDataException(id);
            }
            BakeOcclusion();
            var mesh = new Mesh();
            if (points.Count >= 65535) mesh.indexFormat = UnityEngine.Rendering.IndexFormat.UInt32;
            mesh.SetVertices(points);
            mesh.SetNormals(normals);
            mesh.SetUVs(0, uv);
            mesh.SetColors(colors);
            mesh.subMeshCount = wedding ? 3 : 1;
            mesh.SetTriangles(main, 0);
            if (wedding)
            {
                mesh.SetTriangles(curtains, 1);
                mesh.SetTriangles(banquet, 2);
            }
            mesh.RecalculateBounds();
            mesh.UploadMeshData(true);
            return mesh;
        }

        void At(float x = 0f, float y = 0f, float z = 0f, float yaw = 0f)
        {
            origin = new Vector3(x,y,z);
            turn = Quaternion.Euler(0,yaw,0);
        }

        void Shadow(float x, float y, float z, float radius) => contact.Add(new Vector4(x,y,z,radius));

        Color32 Shade(Vector3 p, Vector3 n, Finish mat)
        {
            if (mat.selfLit) return Encode(mat.color, 0);
            if (lecture) return Encode(mat.color,1);
            float floor = SmoothStep(.36f, 1f, Clamp01(p.y * 1.65f));
            float wall = Clamp01((5.12f - Abs(p.x)) * 1.45f) * Clamp01((4.76f - p.z) * 1.6f);
            float ao = floor * Lerp(.54f,1f,wall);
            if (n.y > .4f)
            {
                foreach (var s in contact)
                {
                    if (Abs(s.y - p.y) > .028f) continue;
                    float dx = p.x-s.x, dz = p.z-s.z;
                    ao *= 1f - .8f * Clamp01(1f - (dx*dx+dz*dz)/(s.w*s.w));
                }
            }
            Color c;
            if (plate.Valid)
            {
                var overhead = Max(0,n.y);
                var fromWindow = Max(0,n.z);
                var indoor = plate.Studio ? new Color(.34f,.41f,.54f) : new Color(1,.60f,.33f);
                var outdoor = new Color(.31f,.56f,.87f);
                float pool = 1f / (1f + .45f * (p.x*p.x + p.z*p.z));
                c = indoor * (.32f + .68f*overhead + .31f*pool) +
                    outdoor * (.19f + .72f * fromWindow + .32f * pool);
                if (mat.tile <= -6)
                {
                    float key = Max(0f,Dot(n,new Vector3(-.61f,.67f,-.42f)));
                    float rim = Pow(1f-Abs(Dot(n,(p-up*FixedVenueAdapter.EyeHeight).normalized)),3f);
                    c += new Color(.87f,.8f,.71f)*(.54f*key+.48f*rim);
                    if (!plate.Studio)
                        c = new Color(.95f,.82f,.7f)*(.21f+.62f*overhead+.55f*key)+
                            new Color(.65f,.8f,1f)*(.21f+.94f*fromWindow+.39f*rim);
                }
            }
            else if (wedding)
            {
                float cone = 1f / (1f + Pow((Abs(p.x)-3.18f)*1.28f,2f) + Pow((p.z-4)*.75f,2f));
                float key = Max(0, Dot(n,(new Vector3(.9f,3.8f,-.4f)-p).normalized));
                float bounce = .35f + .44f * Max(0,n.y) + .18f * Max(0,-n.z);
                c = new Color(1,.64f,.46f) * (bounce + key * .74f) + new Color(1,.88f,.70f) * cone;
            }
            else
            {
                float key = Max(0,Dot(n,new Vector3(-.78f,.46f,-.42f)));
                float sky = Max(0,Dot(n,new Vector3(-.35f,.76f,-.54f)));
                float light = Clamp01(1.03f - (p.x+4f)*.08f);
                c = new Color(.79f,.87f,1f)*(.20f+sky*light*.64f) + new Color(1,.71f,.46f)*
                    (.09f + key * light * 1.65f + .15f * Max(0,n.y));
            }
            if (plate.Valid) c *= .64f;
            else if (wedding)
            {
                float spot = 1f / (1f + 1.38f*(p.x*p.x + (p.z-1.1f)*(p.z-1.1f)));
                c *= .48f + .27f*spot + .23f*Max(0f, n.y);
            }
            else
            {
                // Slanted pools of sunlight break up the otherwise uniform witness desk.
                float sun = SmoothStep(.0f,1f,Clamp01((p.x + .81f*p.z - .54f)*5f)) *
                    SmoothStep(.0f,1f,Clamp01((.98f-p.x-.81f*p.z)*5f));
                float light = .53f + .24f*Max(0f,n.y);
                c *= light;
                if (p.y < 1.10f && p.z < 1.2f) c += new Color(.58f,.43f,.27f)*sun*Max(0,n.y);
            }
            float bleed = Clamp01(.27f + n.z*.38f + n.y*.42f + mat.polish*.35f);
            return Encode(mat.color * c * ao, bleed);
        }

        static Color32 Encode(Color c, float mask) =>
            new Color(Sqrt(c.r)*.5f, Sqrt(c.g)*.5f, Sqrt(c.b)*.5f, mask);

        void Vertex(Vector3 p, Vector3 n, float u, float v, Finish mat)
        {
            p = origin + turn*p;
            if (modelScale != 1f)
                p = up * FixedVenueAdapter.EyeHeight + (p - up * FixedVenueAdapter.EyeHeight) * modelScale;
            n = turn*n;
            points.Add(p);
            normals.Add(n);
            colors.Add(Shade(p,n,mat));
            bool board = lecture && mat.tile <= -10;
            int t = board ? -mat.tile-9 : mat.tile > 5 ? mat.tile - 5 : mat.tile;
            if (t >= 1 && t <= 4)
            {
                u = .01f + .48f*u + (t % 2 == 0 ? .5f : 0);
                v = .01f + .48f*v + (t <= 2 ? .5f : 0);
            }
            int surface = board ? 2 : t <= 0 ? t : 1;
            if (mat.mapping != Mapping.Default) surface = (int)mat.mapping;
            uv.Add(new Vector4(u,v,surface,mat.polish));
        }

        void Quad(int i, int stride, Finish mat)
        {
            var list = mat.tile > 5 ? banquet : mat.tile == 5 ? curtains : main;
            list.Add(i); list.Add(i+stride); list.Add(i+1);
            list.Add(i+1); list.Add(i+stride); list.Add(i+stride+1);
        }

        void Face(Vector3 center, Vector3 across, Vector3 vertical, Finish mat, int cols=1, int rows=1, bool flip=false)
        {
            Vector3 n = Cross(vertical,across).normalized;
            for (int y=0;y<=rows;y++)
            for (int x=0;x<=cols;x++)
            {
                float u = (float)x/cols, v = (float)y/rows;
                if (y < rows && x < cols) Quad(points.Count,cols+1,mat);
                Vertex(center+(u-.5f)*across+(v-.5f)*vertical,n,flip?1-u:u,v,mat);
            }
        }

        void Box(float x,float y,float z,float w,float h,float d,Finish mat, float roll=0f, float pitch=0f)
        {
            var p = new Vector3(x,y,z);
            var r = Quaternion.Euler(pitch,0,roll);
            Vector3 a = r*right*w, b = r*up*h, c = r*forward*d;
            Face(p-c*.5f,a,b,mat);
            Face(p+c*.5f,-a,b,mat);
            Face(p-a*.5f,-c,b,mat);
            Face(p+a*.5f,c,b,mat);
            Face(p+b*.5f,a,c,mat);
            Face(p-b*.5f,a,-c,mat);
        }

        // A profile ordered from the base up, then inward around the rim.
        void Turn(float x,float y,float z,Finish mat,int sides,params (float r,float h)[] profile) =>
            Revolve(x,y,z,mat,sides,false,profile);

        void Revolve(float x,float y,float z,Finish mat,int sides,bool smooth,params (float r,float h)[] profile)
        {
            Vector2 Normal(int j) => new Vector2(profile[j+1].h-profile[j].h, profile[j].r-profile[j+1].r).normalized;
            Vector2 RingNormal(Vector2 face,int adjacent)
            {
                if (!smooth || adjacent<0 || adjacent>=profile.Length-1) return face;
                var neighbour=Normal(adjacent);
                return Vector2.Dot(face,neighbour)>.7f ? (face+neighbour).normalized : face;
            }
            for (int j=0;j<profile.Length-1;j++)
            {
                var a = profile[j]; var b = profile[j+1];
                var face = Normal(j);
                var lower = RingNormal(face,j-1);
                var upper = RingNormal(face,j+1);
                for (int k=0;k<2;k++)
                for (int i=0;i<=sides;i++)
                {
                    float t = (float)i/sides;
                    Vector3 radial = new Vector3(Cos(t*2*PI),0,Sin(t*2*PI));
                    var ring = k==0 ? a : b;
                    if (i<sides && k==0) Quad(points.Count,sides+1,mat);
                    var normal = k==0 ? lower : upper;
                    var n = smooth ? radial*normal.x+up*normal.y : (radial*(b.h-a.h)-up*(b.r-a.r)).normalized;
                    float u=t, v=k;
                    if (mat.tile == -9)
                    {
                        // The small speckled glaze swatch wraps around the cup.
                        u=(1129+39*(.5f+.5f*Cos(6*PI*t)) - 6)/1348f;
                        v=(1186-651+310*ring.h)/1348f;
                    }
                    if (mat.tile >= 6)
                    {
                        float radius=mat.tile==6 ? profile[1].r : mat.tile==7 ? .527f : .866f;
                        u=.5f + .5f*radial.x*ring.r/radius;
                        v=.5f + .5f*radial.z*ring.r/radius;
                    }
                    Vertex(new Vector3(x,y+ring.h,z)+radial*ring.r,n,u,v,mat);
                }
            }
        }

        void Rod(Vector3 a,Vector3 b,float r,Finish mat,int sides=8)
        {
            Vector3 axis = b-a;
            Quaternion rot = Quaternion.FromToRotation(up,axis.normalized);
            for (int k=0;k<2;k++)
            for (int i=0;i<=sides;i++)
            {
                float t = (float)i/sides;
                Vector3 n = rot*new Vector3(Cos(t*2*PI),0,Sin(t*2*PI));
                if (i<sides && k==0) Quad(points.Count,sides+1,mat);
                Vertex(a+axis*k+n*r,n,t,k,mat);
            }
        }

        void Oval(Vector3 p,Vector3 size,Finish mat,int sides=10,int rings=6)
        {
            for (int j=0;j<=rings;j++)
            for (int i=0;i<=sides;i++)
            {
                float u=(float)i/sides, v=(float)j/rings;
                float t = PI*(v-.5f);
                var n = new Vector3(Cos(u*2*PI)*Cos(t),Sin(t),Sin(u*2*PI)*Cos(t));
                if (i<sides && j<rings) Quad(points.Count,sides+1,mat);
                if (mat.tile==8)
                {
                    u=.5f + .485f*n.x;
                    v=.5f + .485f*n.y;
                }
                Vertex(p+Scale(n,size),new Vector3(n.x/size.x,n.y/size.y,n.z/size.z).normalized,u,v,mat);
            }
        }

        void Frame(float x,float y,float z,float w,float h,float border,float depth,Finish mat)
        {
            for(int i=-1;i<=1;i+=2)
            {
                Box(x+i*(w-border)*.5f,y,z,border,h,depth,mat);
                Box(x,y+i*(h-border)*.5f,z,w-border*2,border,depth,mat);
            }
        }

        void Shell()
        {
            Face(new Vector3(0,0,0),right*10.2f,forward*9.6f,wedding?Wine:CourtFloor,28,26);
            Face(new Vector3(0,4.66f,0),right*10.2f,back*9.6f,wedding?Dark:Stone,14,14);
            for (int i=0;i<4;i++)
            {
                At(0,0,0,i*90);
                float end = i%2==0 ? 4.75f:5.1f;
                for (int j=-4;j<=4;j++)
                {
                    float x = j*1.16f;
                    Face(new Vector3(x,2.33f,end),right*1.16f,up*4.66f,wedding?Wine:Stone,5,12);
                    Box(x-.58f,2.33f,end-.036f,.056f,4.66f,.07f,wedding?Bronze:Dark);
                    Box(x-.58f,2.33f,end-.08f,.011f,4.65f,.02f,Gold);
                    Box(x,.52f,end-.09f,1.15f,1.04f,.12f,Walnut);
                }
                Box(0,1.07f,end-.10f,10.2f,.07f,.17f,Oak);
                Box(0,1.01f,end-.18f,10.2f,.014f,.023f,Bronze);
                Box(0,4.49f,end-.10f,10.2f,.23f,.24f,Dark);
                Box(0,4.36f,end-.17f,10.2f,.031f,.13f,Lamp);
            }
            At();
            ScreenHousing(wedding ? Gold : Bronze);
        }

        void ScreenHousing(Finish trim, float y=FixedVenueAdapter.CenterY, float z=FixedVenueAdapter.Distance)
        {
            const float w=FixedVenueAdapter.Width, h=FixedVenueAdapter.Height;
            // Black backing remains exposed as physical mattes for non-16:9 content.
            Box(0,y,z+.055f,w+.14f,h+.14f,.092f,Black);
            Face(new Vector3(0,y,z+.005f),right*w,up*h,new Finish(0,-1,0,true));
            Frame(0,y,z+.02f,w+.12f,h+.12f,.059f,.055f,Black);
            Frame(0,y,z+.012f,w+.153f,h+.153f,.015f,.076f,trim);
        }
    }
}
