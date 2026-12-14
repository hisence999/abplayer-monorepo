using UnityEngine;
using static UnityEngine.Mathf;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        // A single parallel projection onto the classroom's left wall. The
        // origin, sunlight slope and depth range travel with the room.
        internal static readonly Vector4 WindowProjection = new(.32f,.38f,5.25f,12f);

        internal Texture2D WindowDepth()
        {
            const int w=2048,h=1024;
            var map = new ushort[w*h];
            System.Array.Fill(map,ushort.MaxValue);
            var q=WindowProjection;
            var vertices=new Vector3[points.Count];
            for(int k=0;k<points.Count;k++)
            {
                var p=points[k];
                float x=p.x+q.z;
                vertices[k]=new Vector3((.5f+(p.z-q.x*x)/q.w)*w-.5f,
                    (p.y+q.y*x)*w/q.w-.5f, (x+.25f)/q.w);
            }
            // Render both sides of every solid, excluding the distant campus.
            // The resulting texture needs no realtime camera or shadow passes.
            for(int k=0;k<main.Count;k+=3)
            {
                var a=vertices[main[k]];
                var b=vertices[main[k+1]];
                var c=vertices[main[k+2]];
                if (a.z<0 && b.z<0 && c.z<0) continue;
                int x0=Max(0,CeilToInt(Min(a.x,Min(b.x,c.x)))), x1=Min(w-1,FloorToInt(Max(a.x,Max(b.x,c.x))));
                int y0=Max(0,CeilToInt(Min(a.y,Min(b.y,c.y)))), y1=Min(h-1,FloorToInt(Max(a.y,Max(b.y,c.y))));
                if(x1<x0 || y1<y0) continue;
                b-=a; c-=a;
                float det=b.x*c.y-b.y*c.x;
                if(Abs(det)<1e-6f) continue;
                float inv=1f/det;
                for(int y=y0;y<=y1;y++)
                for(int x=x0;x<=x1;x++)
                {
                    float u=((x-a.x)*c.y-(y-a.y)*c.x)*inv;
                    float v=((y-a.y)*b.x-(x-a.x)*b.y)*inv;
                    if(u<0 || v<0 || u+v>1) continue;
                    int index=y*w+x;
                    float d=Clamp01(a.z+b.z*u+c.z*v)*65535f;
                    if(d<map[index]) map[index]=(ushort)RoundToInt(d);
                }
            }
            var depth = new Texture2D(w,h,TextureFormat.R16,false,true) {
                name="Window daylight", filterMode=FilterMode.Bilinear, wrapMode=TextureWrapMode.Clamp
            };
            depth.SetPixelData(map,0);
            depth.Apply(false,true);
            return depth;
        }
    }
}
