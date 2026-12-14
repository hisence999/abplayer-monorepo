using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        // Rasterize the room from the seat once. Hidden surfaces revealed by a head
        // translation must retain their own finish, never a coat of the foreground.
        public Texture2D SeatDepth()
        {
            // Extend the lower part of the same frustum for the downward desk view.
            const int h=1024, frontHeight=640;
            int w=plate.Valid ? h : 960;
            var invZ = new float[w*h];
            var behind = new float[w*h];
            var camera = plate.Valid ? Quaternion.identity : Quaternion.Euler(-1.3f,0,0);
            var coords = new Vector3[points.Count];
            float scale=.5f*frontHeight/Tan(40*Deg2Rad);
            for(int i=0;i<points.Count;i++)
            {
                Vector3 p=camera*(points[i]-up*FixedVenueAdapter.EyeHeight);
                float iz=1f/Max(p.z,.04f);
                var q=plate.Projection;
                coords[i]=plate.Valid
                    ? new Vector3(w*(q.z+q.x*p.x*iz)-.5f, h*(q.w+q.y*p.y*iz)-.5f, iz)
                    : new Vector3((w-1)*.5f+scale*p.x*iz,h-.5f-.5f*frontHeight+scale*p.y*iz,iz);
            }
            for (int layer=0;layer<2;layer++)
            foreach(var indices in new[]{main,curtains,banquet})
            for(int k=0;k<indices.Count;k+=3)
            {
                Vector3 a=coords[indices[k]], b=coords[indices[k+1]], c=coords[indices[k+2]];
                // A near-plane clamp alone projects objects behind the seat into the depth map.
                if (a.z>=24.999f && b.z>=24.999f && c.z>=24.999f) continue;
                int x0=Max(0,CeilToInt(Min(a.x,Min(b.x,c.x)))), x1=Min(w-1,FloorToInt(Max(a.x,Max(b.x,c.x))));
                int y0=Max(0,CeilToInt(Min(a.y,Min(b.y,c.y)))), y1=Min(h-1,FloorToInt(Max(a.y,Max(b.y,c.y))));
                if (x0>x1 || y0>y1) continue;
                b-=a; c-=a;
                float det=b.x*c.y-b.y*c.x;
                if (det>=-1e-6f) continue;
                float inv=1f/det;
                for(int y=y0;y<=y1;y++)
                for(int x=x0;x<=x1;x++)
                {
                    float u=((x-a.x)*c.y-(y-a.y)*c.x)*inv;
                    float v=((y-a.y)*b.x-(x-a.x)*b.y)*inv;
                    if (u<0 || v<0 || u+v>1f) continue;
                    int p=y*w+x;
                    float d=a.z+u*b.z+v*c.z;
                    if(layer==0) invZ[p]=Max(invZ[p],d);
                    else if (1f/(1f+d)-1f/(1f+invZ[p])>.035f) behind[p]=Max(behind[p],d);
                }
            }
            // Keep a narrow guard around silhouettes. A brass rim or a curved
            // stem can differ by a couple of pixels from the low-poly proxy.
            if (!plate.Valid)
            {
                var foreground = (float[])invZ.Clone();
                for (int y=2;y<h-2;y++)
                for (int x=2;x<w-2;x++)
                {
                    int p=y*w+x;
                    float here=foreground[p];
                    float nearest=Max(Max(foreground[p-2],foreground[p+2]),
                                      Max(foreground[p-w*2],foreground[p+w*2]));
                    if(nearest<=.42f || 1f/(1f+here)-1f/(1f+nearest)<.045f) continue;
                    behind[p]=here;
                    invZ[p]=nearest;
                }
            }
            // The second channel stores the nearest unobstructed sample on the
            // background surface. Only needed where a near prop hides that surface.
            var data=new byte[2*w*h];
            for(int i=0;i<invZ.Length;i++) data[2*i]=(byte)RoundToInt(255f/(1f+invZ[i]));
            for(int i=0;i<invZ.Length;i++)
            {
                int offset=0;
                if (behind[i]>0 && invZ[i]>.42f)
                {
                    float depth=255f/(1f+behind[i]);
                    int x=i%w,y=i/w;
                    // Encode horizontal reflection as +/-1..63, vertical as +/-65..127.
                    // Check against the hidden plane, not just a similar colour. The
                    // floor and table have a significant depth gradient along Y.
                    bool Clear(int step,int j,int k)
                    {
                        float near=255f/(1f+invZ[i+step*j]);
                        float far=255f/(1f+invZ[i+step*k]);
                        float slope=(far-near)/(k-j);
                        return Abs(slope)<.67f && Abs(near-j*slope-depth)<2.25f &&
                            Abs(255f/(1f+invZ[i+step*(j-3)])-(near-3*slope))<2f;
                    }
                    for(int j=4;j<=32;j++)
                    {
                        // Reflect short strips into the gap, never stretch a single column across a prop.
                        int k=j*2-2;
                        if (x>=k && Clear(-1,j,k)) { offset=-k; break; }
                        if (x+k<w && Clear(1,j,k)) { offset=k; break; }
                        if (y>=k && Clear(-w,j,k)) { offset=-64-k; break; }
                        if (y+k<h && Clear(w,j,k)) { offset=64+k; break; }
                    }
                }
                data[2*i+1]=(byte)(128+offset);
            }
            var result = new Texture2D(w,h,TextureFormat.RG16,false,true)
            {
                name="Seat depth", wrapMode=TextureWrapMode.Clamp, filterMode=FilterMode.Point
            };
            result.SetPixelData(data,0);
            result.Apply(false,true);
            return result;
        }

        // Import-time short-range ambient occlusion. Spatial partition and all rays
        // are discarded after baking. The only runtime cost is the vertex colors.
        struct Triangle
        {
            public Vector3 a, b, c, centroid;
            public bool Intersects(Vector3 p, Vector3 d)
            {
                var h=Cross(d,c);
                float det=Dot(b,h);
                if (Abs(det)<1e-9f) return false;
                var delta=p-a;
                float u=Dot(delta,h)/det;
                if (u<0 || u>1) return false;
                var q=Cross(delta,b);
                float v=Dot(d,q)/det;
                if (v<0 || u+v>1) return false;
                float distance=Dot(c,q)/det;
                return distance>.0005f && distance<.46f;
            }
        }

        sealed class Occluders
        {
            readonly Occluders leftChild, rightChild;
            readonly Triangle[] tris;
            readonly int first, end;
            readonly Vector3 min, max;
            public Occluders(Triangle[] faces,int start,int length)
            {
                first=start;
                end=start+length;
                tris=faces;
                Vector3 lo=faces[start].a, hi=lo;
                for(int i=first;i<end;i++)
                {
                    var t=faces[i];
                    lo=Vector3.Min(lo,Vector3.Min(t.a,Vector3.Min(t.a+t.b,t.a+t.c)));
                    hi=Vector3.Max(hi,Vector3.Max(t.a,Vector3.Max(t.a+t.b,t.a+t.c)));
                }
                min=lo;
                max=hi;
                if (length<=8) return;
                var s=hi-lo;
                int axis=s.x>s.z ? 0 : 2;
                if (s.y>s[axis]) axis=1;
                int dim=axis;
                Array.Sort(faces,first,length,Comparer<Triangle>.Create((x,y)=>x.centroid[dim].CompareTo(y.centroid[dim])));
                int half=length/2;
                leftChild=new Occluders(faces,start,half);
                rightChild=new Occluders(faces,start+half,length-half);
            }

            public bool Blocked(Vector3 p,Vector3 ray,Vector3 inv)
            {
                var a=Scale(min-p,inv);
                var b=Scale(max-p,inv);
                var near=Vector3.Min(a,b);
                var far=Vector3.Max(a,b);
                if (Max(0f,Max(near.x,Max(near.y,near.z))) > Min(.46f,Min(far.x,Min(far.y,far.z)))) return false;
                if (leftChild!=null) return leftChild.Blocked(p,ray,inv) || rightChild.Blocked(p,ray,inv);
                for(int i=first;i<end;i++) if(tris[i].Intersects(p,ray)) return true;
                return false;
            }
        }

        void BakeOcclusion()
        {
            var faces=new List<Triangle>();
            foreach(var indices in new[]{main,curtains,banquet})
            for(int i=0;i<indices.Count;i+=3)
            {
                var a=points[indices[i]]; var b=points[indices[i+1]]; var c=points[indices[i+2]];
                if (Cross(b-a,c-a).sqrMagnitude>1e-14f)
                    faces.Add(new Triangle{a=a,b=b-a,c=c-a,centroid=(a+b+c)/3});
            }
            var tree=new Occluders(faces.ToArray(),0,faces.Count);
            var rays=new Vector3[32];
            var inv=new Vector3[rays.Length];
            for(int i=0;i<rays.Length;i++)
            {
                float y=(i+.5f)*2/rays.Length-1f, r=Sqrt(1-y*y), t=(i+.5f)*2.399963f;
                var d=rays[i]=new Vector3(Cos(t)*r,y,Sin(t)*r);
                inv[i]=new Vector3(1/d.x,1/d.y,1/d.z);
            }
            var result=colors.ToArray();
            Parallel.For(0,points.Count,new ParallelOptions {MaxDegreeOfParallelism=6},i=>
            {
                Color c=result[i];
                if(c.a<=0) return;
                var normal=normals[i];
                var p=points[i]+normal*.002f;
                float weights=0f, hits=0f;
                for(int j=0;j<rays.Length;j++)
                {
                    float w=Dot(normal,rays[j]);
                    if(w<=0) continue;
                    weights+=w;
                    if(tree.Blocked(p,rays[j],inv[j])) hits+=w;
                }
                float ao=Sqrt(1f-.82f*hits/Max(weights,.01f));
                result[i]=new Color(c.r*ao,c.g*ao,c.b*ao,c.a);
            });
            colors.Clear();
            colors.AddRange(result);
        }
    }
}
