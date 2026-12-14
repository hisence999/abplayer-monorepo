using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        void Banquet()
        {
            Shadow(0,0,1.13f,1.51f);
            Shell();
            // Pleated backcloth across the proscenium. The painted rose sprays face inwards.
            for(int i=-1;i<=1;i+=2)
            {
                Face(new Vector3(i*3.53f,2.31f,4.20f),right*2.52f,up*4.42f,Drape,16,24,i<0);
                Box(i*2.235f,1.84f,4.17f,.021f,3.46f,.06f,Lamp);
                for(int j=0;j<5;j++)
                {
                    float x = i*(2.45f+j*.49f);
                    Turn(x,.39f,3.71f,Gold,12,(.126f,0),(.084f,.061f),(.04f,.514f),(.10f,.61f),(0,.62f));
                    Oval(new Vector3(x,1.04f,3.71f),new Vector3(.072f,.16f,.072f),Lamp);
                    Bouquet(x,.52f,3.41f,.174f,j);
                }
                for(int j=0;j<11;j++)
                {
                    float x = i*(.18f+j*.36f);
                    Bouquet(x,3.47f+Abs(x)*.138f,3.84f,.178f,j);
                    Rod(new Vector3(x,3.53f+Abs(x)*.138f,3.85f),new Vector3(x,4.45f,4f),.007f,Gold);
                }
                At(0,0,0,90*i);
                for(int j=-2;j<=2;j++)
                {
                    float x=j*1.83f;
                    Frame(x,2.69f,4.75f,1.73f,2.91f,.062f,.073f,Gold);
                    Face(new Vector3(x,2.69f,4.79f),right*1.69f,up*2.88f,Drape,5,7,j%2==0);
                    Box(x+.92f,2.5f,4.74f,.095f,3.88f,.14f,Bronze);
                    Box(x+.92f,2.5f,4.65f,.033f,3.31f,.066f,Lamp);
                }
                At();
            }
            for(int i=0;i<3;i++)
            {
                Box(0,.065f+i*.13f,3.914f+i*.11f,9.34f,.13f,1.47f-i*.22f,Wine);
                Box(0,.111f+i*.13f,3.17f+i*.22f,9.35f,.018f,.019f,Gold);
                Box(0,.029f+i*.13f,3.17f+i*.22f,9.35f,.011f,.02f,Lamp);
            }
            for(int j=-2;j<=2;j++)
                Face(new Vector3(j*1.94f,2.55f,-4.52f),left*1.93f,up*3.73f,Drape,6,8);
            for(int j=-3;j<=3;j++)
            {
                Box(0,4.57f,1.33f*j,10.1f,.19f,.077f,Gold);
                Box(1.33f*j,4.56f,0,.077f,.19f,9.5f,Bronze);
                Box(1.33f*j+.054f,4.575f,0,.029f,.06f,9.5f,Lamp);
            }
            Chandelier(0,3.92f,3.12f,.93f);
            Chandelier(-2.82f,3.23f,1.79f,.65f);
            Chandelier(2.82f,3.23f,1.79f,.65f);
            Chandelier(0,3.12f,-2.83f,.71f);

            for(int j=-1;j<=1;j++)
            for(int i=-1;i<=1;i++)
            {
                if (j==1 && i==0) continue;
                float x = i*3.19f, z = j*2.93f-1.08f;
                if (j==-1) continue;
                At(x,0,z);
                Table(false);
                Bouquet(0,1.10f,0,.234f,j+2);
                Turn(0,.765f,0,Gold,12,(.109f,0),(.031f,.21f),(.118f,.3f));
                for (int n=0;n<7;n++) Seat(x,z,360f*n/7f,false);
            }
            At(0,0,1.13f);
            Table(true);
            // Leave the far side of table 8 open to both lower screen corners.
            for(int side=-1;side<=1;side+=2)
            {
                Seat(0,1.13f,side*45f,true);
                Seat(0,1.13f,side*90f,true);
            }

            At();
            Shadow(-.36f,.756f,.726f,.096f);
            Shadow(.373f,.756f,.655f,.139f);
            Shadow(.545f,.756f,.91f,.16f);
            // The central turntable is opaque, with baked warm reflections and a polished rim.
            Turn(0,.757f,1.13f,Bronze,48,(0,0),(.30f,0),(.30f,.031f));
            Turn(0,.788f,1.13f,Glass,64,(.52f,0),(.527f,.013f),(.52f,.021f),(0,.021f));
            Turn(0,.789f,1.13f,Gold,64,(.528f,0),(.528f,.005f));
            for(int j=0;j<6;j++)
            {
                float t=j*PI/3+.28f;
                Plate(.36f*Sin(t),.811f,1.13f+.36f*Cos(t),.107f);
            }
            Plate(0,.811f,1.13f,.144f);
            for(int i=-1;i<=1;i+=2)
            {
                Plate(i*.702f,.757f,1.166f,.112f);
                Plate(i*.415f,.757f,1.645f,.102f);
                Stem(i*.667f,.758f,1.453f);
                for(int k=0;k<2;k++)
                {
                    Box(i*(.651f+k*.017f),.769f,.905f,.009f,.01f,.226f,0xb31722);
                    Box(i*(.651f+k*.017f),.769f,.991f,.01f,.011f,.013f,Gold);
                }
            }
            At(.555f,.757f,.87f,26f);
            Box(0,.089f,0,.152f,.174f,.008f,Wine);
            Frame(0,.09f,-.005f,.14f,.161f,.003f,.002f,Gold);
            Box(0,.008f,0,.171f,.016f,.067f,Gold);
            Digit(8,0,.095f,-.007f,.107f,Gold);
            At(.369f,.757f,.65f,-12f);
            Favor();
            At(-.36f,.757f,.706f,0);
            Drink();
            At(-.477f,.757f,.866f,0);
            Stem(0,0,0);
            At(.006f,.757f,.425f,-4f);
            // This saucer is close to the observer. Keep a continuous pattern
            // under the bowl, including the far half that only one eye sees.
            var saucer=new Finish(0xe8f4ff,6,.25f,false,1.58f,Mapping.Local);
            Turn(0,0,0,saucer,48,(.069f,0),(.126f,.023f),(.115f,.025f),(.077f,.012f),(0,.012f));
            var bowl=new Finish(0xe3f3ff,-6,.48f,false,1.78f);
            Revolve(0,.013f,0,bowl,48,true,(.028f,0),(.033f,.002f),(.034f,.011f),(.044f,.018f),
                (.052f,.028f),(.059f,.043f),(.063f,.058f),(.066f,.075f),(.065f,.077f),
                (.062f,.077f),(.060f,.061f),(.057f,.047f),(.052f,.035f),(.045f,.027f),
                (.036f,.022f),(.027f,.020f),(0,.020f));
            Turn(0,.089f,0,new Finish(0xe7b16b,-6,.66f),48,(.066f,0),(.066f,.002f),(.063f,.002f));
            for(int i=0;i<2;i++)
            {
                Box(.162f+i*.017f,.017f,0,.009f,.01f,.25f,0xc91a23);
                Box(.162f+i*.017f,.017f,-.085f,.011f,.012f,.014f,Gold);
            }
            Box(.17f,.005f,.065f,.062f,.01f,.017f,Gold);
            At(-.191f,.758f,.434f,14);
            Favor();
            At(-.90f,0,.18f,-34);
            Box(0,.814f,0,.514f,.386f,.119f,Leather);
            Box(.166f,.628f,-.087f,.139f,.7f,.12f,0x212234,-8);
            Box(-.173f,.651f,-.078f,.126f,.699f,.128f,0x272837,6);
            Box(0,.979f,-.037f,.34f,.066f,.11f,0x303342);
        }

        void Digit(int number,float x,float y,float z,float h,Finish mat)
        {
            Box(x,y+h*.5f,z,h*.64f,h*.084f,.002f,mat);
            if (number == 7)
            {
                Box(x,y,z,h*.089f,h*1.035f,.002f,mat,-23);
                return;
            }
            if (number==8) Box(x,y,z,h*.553f,h*.079f,.002f,mat);
            Box(x,y-h*.5f,z,h*.54f,h*.077f,.002f,mat);
            for(int i=-1;i<=1;i+=2) Box(x+i*h*.265f,y,z,h*.091f,h,.002f,mat);
        }

        void Chandelier(float x,float y,float z,float radius)
        {
            Rod(new Vector3(x,y,z),new Vector3(x,4.65f,z),.018f,Gold);
            for(int i=0;i<3;i++)
            {
                float r = radius*(1f-.262f*i), top=y-.143f*i;
                Turn(x,top,z,Gold,32,(r-.04f,0),(r,.01f),(r,.071f),(r-.04f,.075f),(r-.04f,0));
                int count = 26-i*6;
                for(int k=0;k<count;k++)
                {
                    float t = k*2*PI/count;
                    float a=x+Cos(t)*r, b=z+Sin(t)*r;
                    Rod(new Vector3(a,top,b),new Vector3(a,top-.12f,b),.005f,Gold,5);
                    Oval(new Vector3(a,top-.127f,b),new Vector3(.034f,.091f,.034f),
                        k%3==1?Porcelain:Lamp,5,3);
                    if(i==0 && k%4==0) Rod(new Vector3(a,top,b),new Vector3(x,y+.535f,z),.008f,Bronze,5);
                }
            }
        }

        void Bouquet(float x,float y,float z,float r,int seed)
        {
            var center = new Vector3(x,y,z);
            Oval(center,new Vector3(1.24f,.84f,.66f)*r,Roses,16,9);
            for(int i=0;i<4;i++)
            {
                float t = i*PI*.5f+seed;
                Vector3 offset = new Vector3(Cos(t),Sin(t)*.7f,-.12f);
                Oval(center+offset*r,one*(r*.33f),Roses,8,4);
                var end = center + (offset*1.32f+up*.36f)*r;
                Rod(center+offset*r*.91f,end,.003f,Gold,5);
                Oval(end,new Vector3(.014f,.024f,.012f),Bronze,5,3);
            }
        }

        void Seat(float x,float z,float angle,bool near)
        {
            At(x-Sin(angle*Deg2Rad)*1.105f,0,z-Cos(angle*Deg2Rad)*1.105f,angle);
            Box(0,.461f,0,.481f,.113f,.419f,Silk);
            Box(0,.712f,-.192f,.485f,.618f,.081f,Silk);
            Box(0,.808f,-.193f,.49f,.124f,.088f,Wine);
            Box(0,.858f,-.193f,.495f,.009f,.091f,Gold);
            Box(0,.218f,0,.442f,.436f,.38f,Silk);
            if (!near) return;
            Oval(new Vector3(0,.802f,-.254f),new Vector3(.108f,.068f,.05f),Wine);
            Box(.047f,.652f,-.251f,.058f,.314f,.032f,Wine,12);
            Box(-.047f,.652f,-.251f,.058f,.314f,.032f,Wine,-12);
        }

        void Table(bool near)
        {
            int n=near?120:48;
            for(int i=0;i<n;i++)
            {
                float t=(i+.5f)*2*PI/n, mid=.858f+(i%2==0?.014f:-.014f);
                float w=2*PI*.884f/n;
                Face(new Vector3(mid*Cos(t),.377f,mid*Sin(t)),
                    new Vector3(-Sin(t),0,Cos(t))*w+new Vector3(Cos(t),0,Sin(t))*(i%2==0?.031f:-.031f),
                    up*.739f,Wine);
            }
            Turn(0,.738f,0,Gold,n,(.882f,0),(.882f,.014f),(.86f,.014f));
            Turn(0,.752f,0,near ? TableCloth : Brocade,n,(.866f,0),(.863f,.004f),(0,.004f));
            Turn(0,.757f,0,Wine,n,(.815f,0),(.804f,0));
        }

        void Plate(float x,float y,float z,float r)
        {
            Turn(x,y-.0003f,z,0x180c12,24,(r*.94f,0),(0,0));
            Turn(x,y,z,China,28,(r*.55f,0),(r,.023f),(r*.91f,.025f),(r*.61f,.012f),(0,.012f));
            Turn(x,y+.0255f,z,Gold,24,(r*.965f,0),(r*.936f,0));
        }

        void Stem(float x,float y,float z)
        {
            Finish crystal = new(0x802423,0,1f);
            Turn(x,y,z,crystal,16,(.042f,0),(.042f,.002f),(.005f,.007f),(.004f,.096f),
                (.039f,.115f),(.045f,.146f),(.034f,.195f),(.031f,.195f),(.039f,.145f),(0,.111f));
            Turn(x,y+.193f,z,Gold,16,(.035f,0),(.035f,.003f));
        }

        void Drink()
        {
            Turn(0,0,0,new Finish(0xf49218,0,.42f),28,(.033f,0),(.042f,.117f),(0,.117f));
            Turn(0,.1175f,0,new Finish(0xffb83b,0,.74f),28,(.041f,0),(.039f,.005f),(0,.005f));
            Turn(0,0,0,Porcelain,28,(.036f,0),(.036f,.011f),(0,.011f));
            Turn(0,.121f,0,Gold,28,(.042f,0),(.042f,.003f),(.039f,.003f));
            for(int i=0;i<16;i++)
            {
                var d = new Vector3(Sin(PI*i/8),0,Cos(PI*i/8));
                Rod(d*.0345f+up*.01f,d*.042f+up*.12f,.0013f,Porcelain,5);
            }
        }

        void Favor()
        {
            Box(0,.049f,0,.11f,.098f,.104f,Brocade);
            Box(0,.099f,0,.116f,.025f,.11f,0xc32430);
            Box(0,.086f,0,.117f,.004f,.111f,Gold);
            Box(0,.056f,0,.012f,.114f,.113f,Gold);
            Box(0,.112f,0,.116f,.003f,.012f,Gold);
            for(int i=-1;i<=1;i+=2)
            {
                Oval(new Vector3(i*.016f,.123f,0),new Vector3(.018f,.009f,.009f),Gold);
                Box(i*.019f,.119f,-.013f,.011f,.005f,.031f,Gold,i*14);
            }
        }
    }
}
