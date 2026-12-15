using System.Collections.Generic;
using UnityEditor;
using UnityEditor.AssetImporters;
using UnityEngine;
using UnityEngine.Rendering;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    public sealed class ReefTextureSettings : AssetPostprocessor
    {
        void OnPreprocessTexture()
        {
            bool reef = assetPath == PelagicImporter.Folder+"Reef.png" || assetPath == PelagicImporter.Folder+"OuterReef.png";
            if (!reef && assetPath != PelagicImporter.Folder+"Surface.png" && assetPath != PelagicImporter.Folder+"LoungeReflection.png") return;
            var t=(TextureImporter)assetImporter;
            t.npotScale=TextureImporterNPOTScale.ToLarger;
            t.wrapMode=TextureWrapMode.Clamp;
            t.mipmapEnabled=true;
            t.isReadable=false;
            t.sRGBTexture = !assetPath.EndsWith("LoungeReflection.png");
            t.maxTextureSize=reef ? 8192 : 2048;
            if (reef) t.mipmapFilter=TextureImporterMipFilter.KaiserFilter;
            var a=t.GetPlatformTextureSettings("Android");
            a.overridden=true;
            a.format=TextureImporterFormat.ASTC_6x6;
            a.maxTextureSize=t.maxTextureSize;
            t.SetPlatformTextureSettings(a);
        }
    }

    [ScriptedImporter(2,"abreef")]
    public sealed class PelagicImporter : ScriptedImporter
    {
        public const string Folder="Assets/Environments/Pelagic/";
        public override void OnImportAsset(AssetImportContext ctx)
        {
            T Load<T>(string file) where T:Object
            {
                ctx.DependsOnArtifact(Folder+file);
                var asset=AssetDatabase.LoadAssetAtPath<T>(Folder+file);
                if (!asset) throw new System.Exception("Missing pelagic asset " + file);
                return asset;
            }
            var sea=Load<Shader>("Sea.shader");
            var portal=Load<Shader>("Portal.shader");
            var photo=Load<Texture2D>("Reef.png");
            var surface=Load<Texture2D>("Surface.png");
            var outer=Load<Texture2D>("OuterReef.png");
            var reflection=Load<Texture2D>("LoungeReflection.png");
            const string finishes = "Assets/Environments/FixedVenues/Surfaces.jpg";
            ctx.DependsOnArtifact(finishes);
            var finish = AssetDatabase.LoadAssetAtPath<Texture2D>(finishes);
            if (!finish) throw new System.IO.InvalidDataException(finishes);
            var pattern=Pattern();
            ctx.AddObjectToAsset("Pattern",pattern);
            var root=new GameObject("Sea");
            var controller=root.AddComponent<PelagicAdapter>();
            var all=new List<MeshRenderer>();
            Material Mask(string name,int order,int bit)
            {
                var m=new Material(portal) { name=name, renderQueue=order };
                m.SetInt("_Bit",bit);
                ctx.AddObjectToAsset(name,m);
                return m;
            }
            controller.openMask=Mask("Open",1900,64);
            controller.furnitureMask=Mask("Occlude",1901,0);
            controller.closeMask=Mask("Clear",2099,0);
            controller.closeMask.SetInt("_Test",(int)CompareFunction.Always);
            controller.trim=new Material(sea) {name="Window rims",renderQueue=1920};
            ctx.AddObjectToAsset("Trim",controller.trim);

            Transform Part(string name, string keyword, int queue, Mesh mesh)
            {
                var go=new GameObject(name);
                go.transform.SetParent(root.transform,false);
                var mat=new Material(sea) {name=name,renderQueue=queue};
                mat.EnableKeyword("PELAGIC_"+keyword);
                if (keyword=="SKY")
                {
                    mat.mainTexture=photo;
                    mat.SetTexture("_Pattern",surface);
                    mat.SetTexture("_Outer",outer);
                    mat.SetTexture("_Reflection",reflection);
                }
                else mat.SetTexture("_Pattern",pattern);
                if (keyword=="ROCK") mat.SetTexture("_Outer",outer);
                if (keyword=="DECK")
                {
                    mat.mainTexture=finish;
                    mat.SetTexture("_Reflection",reflection);
                    mat.SetInt("_Cull",(int)CullMode.Back);
                }
                ctx.AddObjectToAsset(name+"Mat",mat);
                mesh.name=name;
                ctx.AddObjectToAsset(name+"Mesh",mesh);
                go.AddComponent<MeshFilter>().sharedMesh=mesh;
                var r=go.AddComponent<MeshRenderer>();
                r.sharedMaterial=mat;
                r.shadowCastingMode=ShadowCastingMode.Off;
                r.receiveShadows=false;
                r.motionVectorGenerationMode=MotionVectorGenerationMode.ForceNoMotion;
                r.reflectionProbeUsage=ReflectionProbeUsage.Off;
                r.lightProbeUsage=LightProbeUsage.Off;
                all.Add(r);
                return go.transform;
            }
            var build=new SeaGeometry();
            ctx.DependsOnSourceAsset(Folder+"Lounge.abrmesh");
            controller.gallery=Part("Observatory","DECK",1930,BakedRoomMesh.Read(Folder+"Lounge.abrmesh"));
            controller.whale=Part("Rhincodon","SHARK",1950,build.Whale());
            controller.whale.localScale=new Vector3(1.12f,1.23f,1.06f);
            controller.ray=Part("Manta","RAY",1950,build.Manta());
            controller.shoal=Part("Silversides","FISH",1960,build.School(148,1f));
            controller.secondShoal=Part("Chromis","FISH",1960,build.School(86,.78f));
            Part("Sea fans","ROCK",1970,build.Coral());
            Part("Blue hour","SKY",2050,build.Reef());
            controller.surfaces=all.ToArray();
            ctx.AddObjectToAsset("Sea",root);
            ctx.SetMainObject(root);
        }

        // Tileable caustic filaments (R) and mottled rows of whale-shark spots (G).
        static Texture2D Pattern()
        {
            const int n=512, cells=9;
            var random=new System.Random(65);
            var sites=new Vector2[cells,cells];
            float Rand()=>(float)random.NextDouble();
            for(int y=0;y<cells;y++)
            for(int x=0;x<cells;x++)
                sites[x,y]=new Vector2(.12f+.76f*Rand(),.12f+.76f*Rand());
            var pixels=new Color32[n*n];
            for(int j=0;j<n;j++)
            for(int i=0;i<n;i++)
            {
                float u=(float)i/n,v=(float)j/n;
                float fx=u*cells+.22f*Sin(v*PI*6+.5f*Sin(u*PI*8))+.06f*Cos(v*PI*16);
                float fy=v*cells+.24f*Sin(u*PI*4+.47f*Sin(v*PI*8))+.085f*Cos(u*PI*18);
                float f1=9,f2=9;
                int cx=FloorToInt(fx),cy=FloorToInt(fy);
                for(int y=cy-1;y<=cy+1;y++)
                for(int x=cx-1;x<=cx+1;x++)
                {
                    Vector2 s=sites[(x+cells)%cells,(y+cells)%cells];
                    float dx=fx-x-s.x,dy=fy-y-s.y,d=dx*dx+dy*dy;
                    if(d<f1){f2=f1;f1=d;} else f2=Min(f2,d);
                }
                float line=Exp(-Abs(Sqrt(f2)-Sqrt(f1))*17);
                float a=fx+.14f*Sin(4*PI*v),b=fy+.13f*Sin(6*PI*u);
                var spot=sites[(FloorToInt(a)+cells)%cells,(FloorToInt(b)+cells)%cells];
                float rx=Repeat(a,1)-.35f-.3f*spot.x,ry=Repeat(b,1)-.35f-.3f*spot.y;
                float mask=Clamp01((.124f+.105f*spot.x-Sqrt(rx*rx+ry*ry))*26);
                mask=Max(mask,.16f*Clamp01((.045f-Abs(Repeat(a/3f+.5f,1)-.5f))*36));
                pixels[j*n+i]=new Color32((byte)(line*255),(byte)(mask*255),0,255);
            }
            var tex=new Texture2D(n,n,TextureFormat.RGBA32,true,true)
                { name="Ripples",wrapMode=TextureWrapMode.Repeat, filterMode=FilterMode.Trilinear };
            tex.SetPixels32(pixels);
            tex.Apply(true,true);
            return tex;
        }
    }

    sealed partial class SeaGeometry
    {
        readonly List<Vector3> points=new(), normals=new();
        readonly List<Vector4> uv=new();
        readonly List<Color32> colors=new();
        readonly List<int> tris=new();
        readonly System.Random random=new(7349);
        float Rand(float a,float b)=>Lerp(a,b,(float)random.NextDouble());
        static Color C(int rgb,float strength=1f,float mask=0)
        {
            var c=new Color((rgb>>16)/255f,((rgb>>8)&255)/255f,(rgb&255)/255f).linear*strength;
            c.a=mask;
            return c;
        }
        int V(Vector3 p,Vector3 n,Color color,float x=0,float y=0,float z=0,float w=0)
        {
            points.Add(p); normals.Add(n); colors.Add(color); uv.Add(new Vector4(x,y,z,w));
            return points.Count-1;
        }
        void Tri(int i,int j,int k){tris.Add(i);tris.Add(j);tris.Add(k);}
        void Quad(int a,int b,int c,int d){Tri(a,b,c);Tri(c,d,a);}
        void Grid(int rows,int cols,System.Action<int,int> vertex)
        {
            for(int i=0;i<=rows;i++)
            for(int j=0;j<=cols;j++)
            {
                int s=points.Count;
                vertex(i,j);
                if(i>0 && j>0) Quad(s-cols-2,s-cols-1,s,s-1);
            }
        }
        Mesh Finish(float margin=0)
        {
            var mesh=new Mesh();
            if(points.Count>65534) mesh.indexFormat=IndexFormat.UInt32;
            mesh.SetVertices(points); mesh.SetNormals(normals);
            mesh.SetUVs(0,uv); mesh.SetColors(colors);
            mesh.SetTriangles(tris,0);
            var box=mesh.bounds; box.Expand(margin*2); mesh.bounds=box;
            mesh.UploadMeshData(true);
            points.Clear(); normals.Clear(); colors.Clear(); uv.Clear(); tris.Clear();
            return mesh;
        }
        static Vector3 Radial(float angle)=>new(Sin(angle),0,Cos(angle));
        public Mesh Reef()
        {
            // The outer panorama wraps behind the seat. Hide its seam inside the
            // frontal canyon and blend plates before the original projection folds.
            const int rows=36, cols=96;
            Grid(rows,cols,(i,j)=>{
                float a=(j/(float)cols-.5f)*2*PI, e=(i/(float)rows-.5f)*PI;
                Vector3 n=Radial(a)*Cos(e)+up*Sin(e);
                float u=.5f+.492f*Sin(Clamp(a*1.34f,-1.57f,1.57f));
                float v=Clamp01(.52f+e*.70f);
                float cap=SmoothStep(0,1,InverseLerp(.53f,.695f,e));
                float side=SmoothStep(0,1,InverseLerp(.74f,1.04f,Abs(a)));
                float around = a<0 ? 1+a/(PI*2) : a/(PI*2);
                V(n*45f+up*1.5f,-n,C(0xffffff, Lerp(.38f,1.18f,SmoothStep(0,1,InverseLerp(-.46f,.31f,e))),side),u,v,cap,around);
            });
            return Finish();
        }
    }
}
