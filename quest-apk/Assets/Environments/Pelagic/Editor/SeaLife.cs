using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class SeaGeometry
    {
        void Oval(Vector3 center, Vector3 size, Color c, int count=12)
        {
            Grid(count/2,count,(i,j)=>{
                float a=j*PI*2/count,b=i*2*PI/count-PI*.5f;
                Vector3 n=Radial(a)*Cos(b)+up*Sin(b);
                V(center+Scale(n,size),new Vector3(n.x/size.x,n.y/size.y,n.z/size.z).normalized,c);
            });
        }

        // Leading and trailing edges, then the varying thickness of a foil.
        void Fin(Vector3 axis,params (Vector3 lead,Vector3 trail,float width)[] stations)
        {
            Grid(stations.Length-1,16,(i,j)=>{
                var (lead,trail,width)=stations[i];
                float a=j*PI/8f;
                var p=Lerp(lead,trail,.5f-.5f*Cos(a))+axis*(Sin(a)*width);
                var normal=(axis*Sin(a)+(lead-trail).normalized*(.2f*Cos(a))).normalized;
                V(p,normal,C(normal.y<-.2f?0x8ab1b9:0x345976,1f,.6f),
                  (p.z+p.y*.45f)*.66f,(p.x+p.y)*.68f);
            });
        }

        public Mesh Whale()
        {
            // Longitudinal sections from the blunt snout to the caudal peduncle.
            (float z,float width,float height,float y)[] section={
                (3.65f,.09f,.018f,-.12f),(3.63f,.49f,.092f,-.106f),
                (3.54f,.69f,.19f,-.08f),(3.31f,.80f,.31f,-.044f),
                (3f,.855f,.39f,-.018f),(2.52f,.90f,.53f,0),
                (1.95f,.90f,.62f,.018f),(1.36f,.84f,.677f,.038f),
                (.76f,.75f,.67f,.05f),(.12f,.653f,.618f,.06f),
                (-.52f,.54f,.53f,.075f),(-1.32f,.427f,.411f,.07f),
                (-2.07f,.307f,.317f,.065f),(-2.7f,.20f,.213f,.075f),
                (-3.19f,.128f,.15f,.10f),(-3.62f,.09f,.127f,.14f),(-3.88f,.016f,.025f,.20f)
            };
            Grid(section.Length-1,48,(i,j)=>{
                var s=section[i]; float a=(j/48f-.5f)*PI*2;
                float x=Sin(a),y=Cos(a),z=s.z;
                float ridge=Pow(Max(0,Cos(17*(Abs(a)-1.07f))),8)*.032f*
                    Clamp01(2f-z)*Clamp01(z+3f)*Clamp01(1-Abs(Abs(a)-1.07f)*1.5f);
                Vector3 p=new((s.width+ridge)*x,s.y+(s.height+ridge)*y,z);
                var n=new Vector3(x*s.height/s.width,y,z>3?.6f+(z-3):z>1?.09f:-.16f).normalized;
                float back=SmoothStep(0,1,InverseLerp(-.46f,-.13f,y+.032f*Sin(z*12)));
                Color colour=Color.Lerp(C(0xc4d7d9),C(0x254b68,1f,1f),back);
                V(p,n,colour,z*.66f,a*.63662f);
            });
            // Mouth slit wraps around the flattened front edge.
            Grid(1,32,(row,j)=>{
                float u=j/16f-1f;
                V(new Vector3(u*.72f,-.12f+.038f*(1-u*u)-row*.035f,
                    3.672f-.19f*Pow(Abs(u),4)),forward,C(0x081321));
            });
            foreach(float d in new[]{-1f,1f})
            {
                var eye=new Vector3(.801f*d,.005f,3.20f);
                Oval(eye,new Vector3(.062f,.063f,.083f),C(0xb58c50));
                Oval(eye+right*(d*.033f),new Vector3(.043f,.045f,.058f),C(0x07101b));
                Oval(eye+new Vector3(d*.073f,.017f,.012f),one*.012f,C(0xd8fffe),8);
                for(int k=0;k<5;k++)
                {
                    float z=2.31f-.141f*k;
                    Grid(1,14,(i,j)=>{
                        float t=j/14f;
                        float a=Lerp(.98f,2.04f-.06f*k,t);
                        V(new Vector3(d*(.92f-.011f*Max(k-2,0))*Sin(a),
                            .018f+(.59f+k*.018f)*Cos(a),z-.097f*Sin(t*PI)+i*.035f*Sin(t*PI)),right*d,C(0x142e42));
                    });
                }
                Fin(up,
                    (new(d*.62f,-.19f,1.57f),new(d*.56f,-.22f,.19f),.135f),
                    (new(d*1.13f,-.28f,1.30f),new(d*1.14f,-.29f,.16f),.117f),
                    (new(d*1.63f,-.40f,.92f),new(d*1.64f,-.40f,.03f),.079f),
                    (new(d*2.12f,-.48f,.37f),new(d*2.11f,-.48f,-.18f),.043f),
                    (new(d*2.38f,-.51f,-.10f),new(d*2.38f,-.51f,-.26f),.016f),
                    (new(d*2.45f,-.52f,-.36f),new(d*2.45f,-.52f,-.37f),.002f));
                Fin(up,(new(d*.25f,-.22f,-.96f),new(d*.31f,-.23f,-1.61f),.064f),
                    (new(d*.72f,-.32f,-1.68f),new(d*.72f,-.32f,-1.76f),.012f));
            }
            Fin(right,(new(0,.47f,.16f),new(0,.37f,-1.35f),.174f),
                (new(0,.78f,-.19f),new(0,.77f,-1.04f),.126f),
                (new(0,1.12f,-.55f),new(0,1.12f,-.98f),.089f),
                (new(0,1.37f,-.94f),new(0,1.37f,-1.07f),.039f),
                (new(0,1.39f,-1.13f),new(0,1.39f,-1.14f),.002f));
            Fin(right,(new(0,.23f,-2.25f),new(0,.18f,-2.97f),.06f),
                (new(0,.56f,-2.71f),new(0,.56f,-2.82f),.015f));
            Fin(right,(new(0,-1.02f,-4.47f),new(0,-1.02f,-4.48f),.01f),
                (new(0,-.84f,-4.12f),new(0,-.84f,-4.39f),.034f),
                (new(0,-.5f,-3.72f),new(0,-.50f,-4.19f),.07f),
                (new(0,-.09f,-3.38f),new(0,-.09f,-3.96f),.101f),
                (new(0,.21f,-3.24f),new(0,.21f,-3.92f),.109f),
                (new(0,.65f,-3.54f),new(0,.65f,-4.06f),.078f),
                (new(0,1.20f,-4.05f),new(0,1.20f,-4.36f),.056f),
                (new(0,1.68f,-4.58f),new(0,1.68f,-4.71f),.032f),
                (new(0,1.94f,-4.95f),new(0,1.94f,-4.97f),.003f));
            return Finish(1.7f);
        }

        public Mesh Manta()
        {
            Grid(48,24,(i,j)=>{
                float s=(i-24)/24f, x=Abs(s),a=j*PI/12;
                float leading=.98f-.92f*Pow(x,1.38f)-.24f*Exp(-x*x*64);
                float trailing=-.85f+1.02f*x-.23f*x*x;
                var p=new Vector3(s*2.22f, (.175f*Exp(-x*x*18)+.058f)*(1-x)*Sin(a),
                    Lerp(leading,trailing,.5f-.5f*Cos(a)));
                var n=new Vector3(.15f*s,Sin(a),.14f*Cos(a)).normalized;
                bool belly=Sin(a)<0 && x<.87f && j>13 && j<24;
                var paint=C(belly?0xc5dddd: x>.14f && x<.51f && j<=4 ? 0x688395:0x11283c);
                V(p,n,paint*(1-.56f*x));
            });
            foreach(float s in new[]{-1f,1f})
            {
                Oval(new Vector3(.31f*s,.02f,1f),new Vector3(.077f,.09f,.32f),C(0x345771));
                Oval(new Vector3(.43f*s,.047f,.879f),one*.061f,C(0x07121e));
            }
            Oval(new Vector3(0,0,-1.46f),new Vector3(.018f,.016f,.87f),C(0x102838));
            return Finish(1.24f);
        }

        public Mesh School(int count,float scale)
        {
            for(int k=0;k<count;k++)
            {
                float a=Rand(-1,1);
                float radius=Rand(9.4f,12.2f);
                float phase=Rand(0,35), size=scale*Rand(.13f,.32f);
                float angle=.96f+a*.82f;
                var side=Radial(angle);
                var along=Cross(side,up);
                var center=side*radius+up*(4.92f+1.34f*Sin(a*3)+Rand(-1,1)*(1.14f-.7f*Abs(a)));
                var tint=C(k%13==0 ? 0xf5c47a : 0xafdeeb,Rand(.66f,1.11f));
                int F(float x,float y,float z,Vector3 n,float brightness)
                    =>V(center+size*(along*x+up*y+side*z),n,tint*brightness,0,0,Clamp01(-x*1.8f),phase);
                int nose=F(.49f,0,0,along,1),top=F(.06f,.16f,0,up,.84f),
                    belly=F(.05f,-.148f,0,down,1),tail=F(-.35f,0,0,-along,.77f);
                for(int sign=-1;sign<=1;sign+=2)
                {
                    int mid=F(.064f,0,sign*.084f,side*sign,1.15f);
                    Quad(nose,top,tail,mid);Quad(nose,mid,tail,belly);
                }
                Tri(tail,F(-.59f,.142f,0,up,1),F(-.52f,0,0,up,.72f));
                Tri(tail,points.Count-1,F(-.59f,-.142f,0,up,1));
            }
            return Finish(.46f);
        }
    }
}
