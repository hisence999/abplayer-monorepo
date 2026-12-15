using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class SeaGeometry
    {
        void Branch(Vector3 start,Vector3 dir,float length,float width,int step,Vector3 facing)
        {
            Vector3 end=start+dir*length;
            Vector3 side=Cross(dir,facing).normalized*width;
            float shade=.34f+.46f*Clamp01(end.y*.65f);
            int a=V(start-side,facing,C(0x65372c,shade)), b=V(start+side,facing,C(0xc96231,shade));
            if(step==0)
            {
                Tri(a,b,V(end,facing,C(0xff8862,shade)));
                return;
            }
            int c=V(end+side*.74f,facing,C(0xff8862,shade)), d=V(end-side*.74f,facing,C(0xbd423e,shade));
            Quad(a,b,c,d);
            Branch(end,Quaternion.AngleAxis(Rand(8,35),facing)*dir,length*Rand(.58f,.89f),width*.74f,step-1,facing);
            Branch(end,Quaternion.AngleAxis(-Rand(9,35),facing)*dir,length*Rand(.68f,.84f),width*.76f,step-1,facing);
        }
        public Mesh Coral()
        {
            for(int j=0;j<9;j++)
            {
                float a=(j==0?-.72f:j==1?.72f:1.21f+(j-2)*.63f);
                var side=Radial(a);
                var origin=side*Rand(6.55f,8.5f)+up*Rand(-.89f,-.19f);
                for(int k=0;k<11;k++)
                {
                    float size=Rand(.67f,1.62f);
                    var rock=origin+Radial(Rand(0,6.28f))*Rand(.2f,1.52f)-up*Rand(-.16f,1.4f);
                    Grid(5,8,(y,x)=>{
                        float e=(y/5f-.5f)*PI;
                        Vector3 n=Radial(x*PI/4)*Cos(e)+up*Sin(e);
                        var p=rock+Scale(n,new Vector3(1,.86f,.88f))*size;
                        float f=Mathf.PerlinNoise(p.x*3+p.z,p.y*2);
                        V(p+n*((f-.5f)*.46f),n,C(0xffffff, (.15f+.62f*Clamp01(n.y))*(.33f+f)),
                            .144f+.103f*Dot(p-rock,Cross(side,up))/size,.391f+.158f*(p.y-rock.y)/size,1f);
                    });
                }
                for(int k=0;k<4;k++)
                {
                    var foot=origin+Cross(side,up)*Rand(-1.35f,1.35f)-up*.26f;
                    Branch(foot,(up+Cross(side,up)*Rand(-.36f,.36f)).normalized,
                        Rand(.27f,.56f),Rand(.034f,.066f),7,-side);
                    for(int l=0;l<5;l++)
                    {
                        var center=foot+new Vector3(Rand(-.64f,.64f),Rand(-.31f,.65f),Rand(-.45f,.45f));
                        float r=Rand(.13f,.51f);
                        int hub=V(center,up,C(0x354143));
                        for (int v=0;v<8;v++)
                        {
                            float angle=v*PI/4;
                            var delta=Radial(angle)*r+up*(.126f+.036f*Sin(angle*2));
                            int mid=V(center+delta*.5f,up,C(0x354143));
                            V(center+delta,up,C(0xb48660));
                            int prev=v==0 ? mid+14 : mid-2;
                            Tri(hub,prev,mid);
                            Quad(prev,prev+1,mid+1,mid);
                        }
                    }
                }
            }
            return Finish();
        }
    }
}
