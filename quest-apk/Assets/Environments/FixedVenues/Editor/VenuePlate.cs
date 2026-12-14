using UnityEngine;
using static UnityEngine.Vector3;
using static ABPlayer.FixedVenueAdapter;

namespace ABPlayer.Editor
{
    // Original 1360 x 764 proposal coordinates, measured from the top left.
    // Trim six pixels of grid border, then add 168 pixels above the source
    // and 424 below. Both the visibility bake and the shader use this camera.
    readonly struct VenuePlate
    {
        public readonly bool Studio;
        public readonly Vector4 Projection;
        readonly Vector2 focal, principal;
        public bool Valid => focal.x > 0;

        public static VenuePlate For(string id) => id switch
        {
            "on-air" => new VenuePlate(true, 423,166,511,287),
            "rain-crossing" => new VenuePlate(false, 442,151,481,261),
            _ => default
        };

        VenuePlate(bool studio, float x, float y, float w, float h)
        {
            Studio = studio;
            focal = new Vector2(w * FixedVenueAdapter.Distance/Width,h * FixedVenueAdapter.Distance/Height);
            principal = new Vector2(x + w*.5f, y + h*.5f + (CenterY-EyeHeight)*h/Height);
            Projection = new Vector4(focal.x, focal.y, principal.x-6, 1348-162-principal.y) / 1348f;
        }

        public Vector3 At(float x,float y,float z) =>
            new Vector3((x-principal.x)*z/focal.x, EyeHeight+(principal.y-y)*z/focal.y, z);
        public Vector3 Table(float x,float y,float height) =>
            At(x,y,(EyeHeight-height)*focal.y/(y-principal.y));

        public Matrix4x4 ReferenceCamera(float near, float far) =>
            Matrix4x4.Frustum(-near*principal.x/focal.x, near*(1360-principal.x)/focal.x,
                near*(principal.y-764)/focal.y, near*principal.y/focal.y, near, far);
    }

    sealed partial class VenueGeometry
    {
        VenuePlate plate;
        static readonly Finish Anodised = new(0x363d49,0,.26f);
        static readonly Finish Steel = new(0x778492,0,.54f);
        static readonly Finish Amber = new(0xff9640,0,0,true);
        static readonly Finish Ice = new(0x90dcff,0,0,true);
        static readonly Finish Felt = new(0x344359,4);
        static readonly Finish Brick = new(0xd2d8dc,2);
        const float Bench = .746f;
        const float Counter = .782f;
        // Exact local UVs on rigid parts. Solid and ink bypass both seat and
        // surround projectors, including on faces invisible in the reference.
        static Finish Solid(int rgb,float gloss=0) => new Finish(rgb,-6,gloss);
        static Finish Ink(int rgb) => new Finish(rgb,-6,0,true);
        static readonly Finish Rubber = Solid(0x171a20,.045f);
        static readonly Finish Metal = Solid(0x495261,.34f);
        static readonly Finish Trim = Solid(0xbac3cd,.46f);
        static readonly Finish Timber = new(0xffe5cc,-8,.13f);

        // A depth is specified at the visible front face, not the object centre.
        void Slab(float l,float t,float r,float b,float z,float depth,Finish mat)
        {
            var a = plate.At(l,t,z);
            var c = plate.At(r,b,z);
            Box((a.x+c.x)*.5f,(a.y+c.y)*.5f,z+depth*.5f,c.x-a.x,a.y-c.y,depth,mat);
        }

        // Coordinates are in the source plate. A subdivision grid is only
        // needed where the surface receives contact shadows or a trapezoid UV.
        void Print(Vector3 center,Vector3 across,Vector3 vertical,float left,float top,
            float rightPx,float bottom,int cols=1,int rows=1,float inset=0,float energy=1f,bool shade=false)
        {
            var finish = new Finish(0xffffff,-7,0,!shade,energy);
            var n = Cross(vertical,across).normalized;
            for(int j=0;j<=rows;j++)
            for(int i=0;i<=cols;i++)
            {
                float u=(float)i/cols,v=(float)j/rows;
                float x=Mathf.Lerp(left+v*inset,rightPx-v*inset,u), y=Mathf.Lerp(bottom,top,v);
                if (j<rows && i<cols) Quad(points.Count,cols+1,finish);
                Vertex(center+(u-.5f)*across+(v-.5f)*vertical,n,(x-6)/1348f,(1186-y)/1348f,finish);
            }
        }

        void Cable(Vector3 a, Vector3 b, Vector3 c, float radius, Finish finish,int segments=12)
        {
            var p=a;
            for (int i=1;i<=segments;i++)
            {
                float t=(float)i/segments;
                var q=a*((1-t)*(1-t))+2*b*(1-t)*t+c*(t*t);
                Rod(p,q,radius,finish,7);
                p=q;
            }
        }

        // Continue the room around the seat. Rear scenery is ordinary lit geometry
        // and uses the same draw and surface atlas as the photographed foreground.
        void Interior(float halfWidth,float top,float front,float rear)
        {
            bool studio=plate.Studio;
            float run=front+rear;
            float mid=(front-rear)*.5f;
            Face(forward*mid,right*halfWidth*2,forward*run,studio?Felt:Walnut,30,28);
            Face(forward*mid+up*top,right*halfWidth*2,back*run,studio?Anodised:Stone,22,22);
            for(int i=0;i<3;i++)
            {
                bool side=i!=1;
                At(0,0,side?mid:0,(i+1)*90);
                float end=side?halfWidth:rear;
                float length=side?run:halfWidth*2;
                int bays=Mathf.CeilToInt(length/.81f);
                float w=length/bays;
                for(int j=0;j<bays;j++)
                {
                    float x=(j+.5f)*w-length*.5f;
                    Face(new Vector3(x,top*.5f,end),right*w,up*top,studio?Felt:Stone,3,6);
                    Box(x-w*.5f,top*.5f,end-.012f,.024f,top,.026f,studio?Black:Oak);
                    Box(x,.51f,end-.032f,w-.012f,1.02f,.06f,studio?Anodised:Walnut);
                }
                Box(0,.073f,end-.077f,length,.13f,.08f,Black);
                Box(0,1.02f,end-.072f,length,.034f,.088f,studio?Black:Oak);
                Box(0,top-.15f,end-.05f,length,.26f,.14f,studio?Black:Dark);
                Box(0,top-.28f,end-.087f,length,.018f,.046f,studio?Ice:Lamp);
            }
            At();
            Box(0,1.15f,-rear+.045f,1.14f,2.3f,.084f,studio?Anodised:Walnut);
            Frame(0,1.15f,-rear+.097f,1.21f,2.35f,.052f,.09f,Black);
            Box(0,1.61f,-rear+.1f,.46f,.74f,.033f,Black);
            Frame(0,1.61f,-rear+.126f,.46f,.74f,.028f,.043f,Steel);
            Box(.4f,1.04f,-rear+.149f,.057f,.36f,.068f,Steel);
            Box(0,2.54f,-rear+.1f,.42f,.11f,.067f,new Finish(0x659b89,0,0,true));
        }
    }
}
