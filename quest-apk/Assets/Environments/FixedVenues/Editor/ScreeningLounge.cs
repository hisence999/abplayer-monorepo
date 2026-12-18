using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        internal sealed partial class ScreeningMesh
        {
            // Soft surfaces are stitched along their actual contour so the
            // welts hold up when looking straight down from the seat.
            void Cushion(float x,float y,float z,float w,float h,float d,Surface s,bool upright)
            {
                float r=Min(h,d)*.37f;
                Block(x,y,z,w,h,d,s,r,.056f,.031f);
                // Follow the same rounded rectangle and crown as the cushion,
                // part way around the front roll of the upholstery.
                var piping = new Surface(0x95918d,.83f);
                Vector3 Seam(float t)
                {
                    float a=t*PI*2;
                    var dir=new Vector2(Cos(a),Sin(a));
                    float ex=w*.5f-r, ey=(upright?h:d)*.5f-r;
                    var v=dir*Min(ex/Max(.0001f,Abs(dir.x)),ey/Max(.0001f,Abs(dir.y)));
                    const float roll=.68f;
                    var centre=new Vector2(Clamp(v.x,-ex+.0001f,ex-.0001f),Clamp(v.y,-ey+.0001f,ey-.0001f));
                    Vector2 radial=new Vector2(Sign(v.x)*SmoothStep(0,1,1-(ex-Abs(v.x))/.065f),
                        Sign(v.y)*SmoothStep(0,1,1-(ey-Abs(v.y))/.065f)).normalized;
                    var q=centre+radial*(Sqrt(1-roll*roll)*r+.003f);
                    float offset=(upright?d:h)*.5f-r+roll*r+.0035f;
                    var p=upright?new Vector3(q.x,q.y,offset):new Vector3(q.x,offset,q.y);
                    var n=upright?new Vector3(radial.x*.733f,radial.y*.733f,roll):
                        new Vector3(radial.x*.733f,roll,radial.y*.733f);
                    return new Vector3(x,y,z)+Padded(p,n,new Vector3(w,h,d),.031f);
                }
                Cord(piping,.0051f,112,Seam,upright ? forward:up);
            }

            void Throw(float side)
            {
                // The fabric follows the ottoman crown, turns around both rolled
                // edges, then hangs vertically. The hems never float over the top.
                Move(new(.014f,0,1.147f),-3);
                placement*=Matrix4x4.Translate(right*(side*.593f));
                Vector3 Blanket(float u,float v)
                {
                    float x=.63f*(u-.5f)+.043f*Sin(v*3.7f)+.011f*Sin(v*7+u*4);
                    float t=(v-.48f)*1.311f;
                    float bend=Clamp01((Abs(t)-.306f)/.141f)*PI*.5f;
                    float over=Max(0,Abs(t)-.447f);
                    float a=(u+.032f*Sin(v*4+u*9)+.041f*v)*PI;
                    float fold=.005f*(1+Sin(6*a+1.1f))+.003f*(1+Sin(13*a+v))+.0018f*Sin(24*a);
                    fold*=.16f+.84f*SmoothStep(0,1,Min(u,1-u)*12);
                    float z=Min(.306f,Abs(t));
                    float top=.031f*(1-Pow(x+side*.593f,2))*(1-Pow(z/.39f,2));
                    // Match the cushion bulge at its widest point. The inner edge
                    // follows the crown while the outer hem falls past the piping.
                    float roll=.085f+fold+top+.002f;
                    float drop=.006f+.024f*(1-Pow(x+side*.593f,2));
                    return new Vector3(x,.43f+roll*Cos(bend)-over+.007f*Sin(7*a)*over*5,
                        Sign(t)*(z+(roll+drop*Sin(bend))*Sin(bend)+over*.035f));
                }
                var grey=new Surface(0x757880,1.84f);
                Grid(72,44,Blanket,zero,.63f,1.311f,grey);
                for(int edge=0;edge<=1;edge++)
                {
                    float sign=edge*2-1;
                    foreach(float t in new[] {.023f,.041f,.055f})
                        Cord(Wool,.003f,64,u=>Blanket(u,Abs(edge-t))+sign*forward*.0025f,up,5);
                    for(int i=0;i<44;i++)
                    {
                        float u=(i+.5f)/44;
                        var p=Blanket(u,edge);
                        Cord(grey,.0036f,4,t=>p+new Vector3(.007f*t*Sin(12*i+t*2),-t*(.06f+.011f*Cos(i)),sign*.009f*t),forward,5);
                    }
                }
                Move();
            }
            void Lounge()
            {
                // A plush rug has a recessed bound edge and two fine woven stripes.
                Block(.02f,.016f,1.242f,3.84f,.032f,2.031f,new Surface(0xc0bbb3,1.5f),.015f,.085f);
                for(int side=-1;side<=1;side+=2)
                for(int i=0;i<2;i++)
                    Block(side*(1.732f+i*.052f)+.02f,.032f,1.242f,.012f+i*.008f,.003f,2,Velvet);
                var boucle=new Surface(0xd0ccc4,1.16f);
                Block(0,.141f,-.043f,3.54f,.237f,1.18f,OakGrey,.031f,.16f);
                Block(0,.255f,-.034f,3.682f,.213f,1.242f,Velvet,.08f,.135f);
                for(int seat=-1;seat<=1;seat++)
                {
                    float x=seat*1.133f;
                    Cushion(x,.415f,.038f,1.113f,.231f,1.074f,boucle,false);
                    Move(new(x,.731f,-.492f),0,-12f);
                    Cushion(0,0,0,1.109f,.907f,.278f,boucle,true);
                    Move();
                }
                for(int side=-1;side<=1;side+=2)
                {
                    Move(new(side*1.782f,0,-.015f));
                    Block(0,.458f,0,.287f,.589f,1.177f,boucle,.122f,.101f,.014f);
                    Move(new(side*1.337f,.751f,-.114f),-side*21,-14,side*9);
                    Cushion(0,0,0,.583f,.513f,.23f,new Surface(side==1 ? 0x606068:0xa79886,.7f),true);
                    Move(new(side*2.12f,0,.192f));
                    Spin(zero,up,Iron,32,(.22f,.002f),(.22f,.026f),(.04f,.032f),(.029f,.64f),(.22f,.66f));
                    Spin(zero,up,OakGrey,48,(.284f,.65f),(.292f,.663f),(.292f,.692f),(.28f,.702f),(0,.702f));
                    Spin(zero,up,Brass,48,(.293f,.68f),(.293f,.685f));
                    if(side>0)
                    {
                        // A ceramic coffee cup and a brass-edged coaster.
                        Spin(zero,up,Ash,32,(.111f,.702f),(.11f,.711f),(0,.711f));
                        Spin(zero,up,Pearl,36,(.039f,.711f),(.05f,.723f),(.055f,.815f),(.052f,.817f),(.048f,.813f),(.043f,.754f));
                        Spin(zero,up,new Surface(0x412e22,0,.61f),32,(.049f,.797f),(0,.797f));
                        Cord(Pearl,.008f,22,t=>new Vector3(-.05f-.043f*Sin(t*PI),.767f+.031f*Cos(t*PI),0),forward);
                    }
                    else
                    {
                        Block(0,.719f,0,.252f,.034f,.175f,Wool,.005f);
                        Block(0,.739f,0,.255f,.006f,.176f,OakGrey);
                        Block(0,.763f,.016f,.061f,.039f,.193f,Iron,.01f);
                        Spin(new(0,.783f,.068f),up,Brass,16,(.024f,0),(.024f,.002f),(.017f,.003f));
                    }
                }
                Move(new(.014f,0,1.147f),-3);
                Block(0,.132f,0,1.857f,.176f,.684f,Trim,.039f,.094f);
                Block(0,.266f,0,1.981f,.266f,.756f,Velvet,.107f,.076f,.018f);
                Cushion(0,.403f,0,2.004f,.216f,.777f,boucle,false);
                Throw(1);
            }
        }
    }
}
