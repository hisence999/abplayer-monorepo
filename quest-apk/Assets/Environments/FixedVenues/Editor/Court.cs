using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        void Court()
        {
            Shadow(.345f,.76f,.76f,.125f);
            Shadow(-.46f,.76f,.848f,.18f);
            Shadow(-.13f,.76f,.63f,.23f);
            Shadow(0,0,.7f,1.24f);
            Shell();
            for (int i=-1;i<=1;i+=2)
            {
                // Fluted pilasters and the raised platform.
                Box(3.59f*i,2.16f,4.44f,2.43f,4.33f,.38f,Dark);
                for(int k=0;k<24;k++)
                    Box((2.42f+k*.10f)*i,2.28f,4.21f,.063f,4.16f,.12f,k%3==0?Oak:Walnut);
                Box(2.34f*i,2.17f,4.17f,.144f,4.34f,.23f,Oak);
                Box(2.34f*i,2.17f,4.04f,.024f,4.33f,.04f,Gold);
                Box(3.25f*i,.125f,3.32f,2.04f,.25f,1.83f,Walnut);
                Box(3.25f*i,.075f,2.25f,2.08f,.15f,.32f,Dark);
                Box(3.25f*i,.147f,2.13f,2.08f,.012f,.06f,Bronze);
                Box(3.25f*i,1.03f,2.74f,2.17f,1.58f,.58f,Walnut);
                Box(3.25f*i,1.83f,2.74f,2.23f,.098f,.72f,Oak);
                Box(3.25f*i,1.747f,2.441f,2.20f,.018f,.08f,Gold);
                for (int j=0;j<3;j++)
                {
                    float x=i*(2.575f+j*.68f);
                    Box(x,1.03f,2.437f,.59f,1.18f,.045f,Dark);
                    Frame(x,1.03f,2.405f,.624f,1.22f,.045f,.06f,Oak);
                    Frame(x,1.03f,2.395f,.518f,1.106f,.009f,.029f,Bronze);
                }
                // Warm sconces are recessed between the ribbed oak strips.
                for(int j=0;j<2;j++)
                {
                    float x=i*(2.73f+j*1.49f);
                    Box(x,2.82f,4.05f,.19f,.91f,.13f,Bronze);
                    Turn(x,2.49f,3.94f,Lamp,12,(.074f,0),(.074f,.67f));
                    for (int s=0;s<2;s++)
                        Turn(x,2.46f+s*.69f,3.94f,Gold,12,(0,0),(.084f,0),(.084f,.038f),(0,.038f));
                }
            }
            Box(0,3.71f,4.37f,4.52f,1.12f,.37f,Stone);
            Box(0,3.23f,4.15f,4.51f,.037f,.047f,Bronze);
            Box(0,.23f,4.24f,4.53f,.46f,.32f,Walnut);
            for (int i=-2;i<=2;i++) Frame(i*.875f,.252f,4.041f,.829f,.33f,.031f,.04f,Oak);
            Scales(0,3.66f,4.08f);
            for(int i=-1;i<=1;i+=2)
            {
                for (int j=0;j<2;j++)
                {
                    At((2.86f+.87f*j)*i,1.25f,3.57f);
                    CourtChair();
                    At((2.78f+.81f*j)*i,1.886f,2.73f);
                    Microphone();
                }
                At(0,0,0,90*i);
                for(int j=-2;j<=2;j++)
                {
                    float x=j*1.78f;
                    Frame(x,2.72f,4.87f,1.69f,2.82f,.105f,.19f,Dark);
                    Box(x,2.72f,4.94f,1.53f,2.62f,.024f,
                        i<0?new Finish(0xffedce,0,0,true,1.2f):Stone);
                    if (i<0)
                    {
                        for (int t=0;t<24;t++)
                            Box(x,1.48f+t*.108f,4.82f,1.5f,.022f,.113f,Oak,0,24f);
                        Box(x,2.72f,4.75f,.04f,2.62f,.045f,Walnut);
                    }
                    else
                    {
                        Box(x,2.73f,4.85f,.15f,1.46f,.15f,Bronze);
                        Box(x,2.73f,4.73f,.18f,1.23f,.15f,Lamp);
                    }
                }
            }
            At();
            for(int k=-3;k<=3;k++)
            {
                Box(k*1.4f,4.57f,0,.15f,.18f,9.1f,Oak);
                Box(0,4.56f,k*1.33f,10,.17f,.15f,Walnut);
                if(k%2==0) Box(k*1.4f+.68f,4.62f,0,.081f,.024f,9.2f,Lamp);
            }
            for (int i=-1;i<=1;i+=2)
            {
                At(2.35f*i,0,.34f,-i*42);
                Box(0,.39f,0,1.65f,.78f,.7f,Walnut);
                Box(0,.8f,0,1.76f,.065f,.79f,Oak);
                Frame(0,.39f,-.36f,1.51f,.6f,.035f,.047f,Bronze);
                for(int j=-1;j<=1;j+=2)
                {
                    At((2.7f+j*.48f)*i,0,.16f-j*.4f,-i*44f);
                    CourtChair();
                }
            }
            At();
            for(int i=-1;i<=1;i+=2)
            {
                Box(i*2.45f,.98f,-1.41f,3.5f,.095f,.14f,Oak);
                Box(i*2.45f,.15f,-1.41f,3.5f,.1f,.15f,Walnut);
                for(int j=0;j<17;j++)
                    Box(i*(.79f+j*.21f),.56f,-1.41f,.07f,.8f,.07f,Dark);
            }
            for(int i=0;i<3;i++)
            for(int j=-3;j<=3;j++)
            {
                if(j==0) continue;
                At(j*1.12f,0,-2.13f-i*1.00f,180);
                CourtChair();
            }
            At();
            Box(0,.352f,.88f,2.15f,.70f,.13f,Walnut);
            Box(0,.702f,.635f,2.27f,.108f,.78f,Dark);
            Face(new Vector3(0,.76f,.635f),right*2.27f,forward*.78f,DeskTop,42,20);
            Box(0,.745f,1.022f,2.28f,.09f,.051f,DeskRail);
            Box(0,.792f,1.022f,2.28f,.006f,.036f,new Finish(0xa16b3c,0,.65f,mapping:Mapping.Desk));
            Box(0,.721f,.244f,2.27f,.008f,.004f,Bronze);
            At(-.46f,.762f,.848f,22);
            Microphone();
            At(.345f,.762f,.76f,-8);
            Tea();
            At(-.134f,.762f,.61f,9);
            Dossier();
            At(.235f,.762f,.588f,-22);
            Rod(new Vector3(0,.007f,-.08f),new Vector3(0,.007f,.07f),.0068f,Black,12);
            Box(0,.012f,.044f,.004f,.005f,.057f,Gold);
            Box(0,.007f,.019f,.014f,.013f,.004f,Gold);
            At(.62f,.762f,.93f,22);
            Box(0,.078f,0,.25f,.156f,.009f,0xf2d085);
            Box(0,.005f,-.035f,.267f,.01f,.082f,Solid(0x38201a,.16f));
            Box(0,.014f,-.035f,.258f,.008f,.076f,Solid(0x503026,.36f));
            Box(0,.0105f,-.0735f,.254f,.001f,.001f,Solid(0xc59259,.64f));
            Frame(0,.08f,-.005f,.233f,.135f,.002f,.001f,Bronze);
            Digit(0,-.049f,.081f,-.007f,.1f,Black);
            Digit(7,.048f,.081f,-.007f,.1f,Black);
        }

        void CourtChair()
        {
            Box(0,.50f,0,.64f,.125f,.58f,Leather);
            Box(0,.92f,.26f,.68f,1.03f,.11f,Walnut);
            Box(0,.96f,.178f,.552f,.82f,.124f,Leather);
            Frame(0,.96f,.137f,.62f,.9f,.026f,.052f,Oak);
            Box(0,1.454f,.24f,.71f,.061f,.18f,Oak);
            for (int i=-1;i<=1;i+=2)
            {
                Box(i*.29f,.37f,-.24f,.061f,.74f,.061f,Walnut);
                Box(i*.29f,.30f,.23f,.061f,.6f,.061f,Walnut);
                Box(i*.29f,.745f,-.024f,.087f,.065f,.58f,Oak);
                for (int j=0;j<6;j++) Box(i*.234f,.617f+j*.129f,.11f,.014f,.014f,.012f,Bronze);
            }
        }

        void Scales(float x,float y,float z)
        {
            Rod(new Vector3(x,y-.295f,z),new Vector3(x,y+.35f,z),.031f,Bronze,16);
            Oval(new Vector3(x,y+.31f,z),one*.066f,Gold);
            Box(x,y-.31f,z,.49f,.062f,.07f,Bronze);
            Box(x,y-.264f,z,.29f,.042f,.056f,Gold);
            for(int i=-1;i<=1;i+=2)
            {
                var a = new Vector3(x+i*.415f,y+.185f,z);
                Rod(new Vector3(x,y+.118f,z),a,.024f,Bronze);
                Oval(a,one*.041f,Gold);
                for(int j=-1;j<=1;j+=2) Rod(a,a+new Vector3(j*.155f,-.32f,0),.011f,Gold);
                Turn(a.x,y-.216f,z,Gold,16,(0,0),(.105f,.028f),(.175f,.09f),(0,.09f));
            }
        }

        void Microphone()
        {
            Box(0,.017f,0,.147f,.032f,.116f,Black);
            Box(0,.035f,-.029f,.058f,.005f,.023f,Leather);
            var a = new Vector3(0,.034f,.016f);
            var b = new Vector3(0,.245f,.056f);
            var c = new Vector3(0,.317f,-.118f);
            Rod(a,b,.0074f,Black,12);
            Rod(b,c,.0074f,Black,12);
            Rod(c,c+back*.062f,.015f,Leather,14);
            Rod(c+back*.008f,c+back*.019f,.016f,new Finish(0xff1c19,0,0,true,2f),14);
            Oval(c+back*.064f,new Vector3(.017f,.017f,.026f),Black,14);
        }

        void Tea()
        {
            Turn(0,0,0,Porcelain,28,(0,0),(.033f,0),(.045f,.009f),(.047f,.119f),(.044f,.123f),(0,.123f));
            Turn(0,.120f,0,Gold,28,(.0475f,0),(.0475f,.003f));
            Turn(0,.124f,0,Porcelain,28,(.051f,0),(.05f,.005f),(.021f,.014f),(.009f,.015f),(.011f,.023f),(0,.025f));
            Vector3 Pt(float a) => new Vector3(.043f+.035f*Sin(a),.066f+.043f*Cos(a),0);
            for(int i=0;i<12;i++) Rod(Pt(i*PI/12),Pt((i+1)*PI/12),.006f,Porcelain);
        }

        void Dossier()
        {
            Box(0,.006f,0,.421f,.012f,.32f,0xb88852);
            Box(-.045f,.014f,0,.22f,.005f,.303f,0xfff8e7);
            Box(-.045f,.0168f,.122f,.119f,.0004f,.005f,Black);
            for(int j=0;j<22;j++)
            {
                float w = j%5==4?.10f:.17f+.005f*(j%3);
                Box(-.135f+w*.5f,.017f,.097f-j*.009f,w,.0005f,.0015f,0x7d7976);
            }
            Turn(.018f,.0175f,-.104f,0xb92a22,24,(.024f,0),(.021f,0));
            Box(-.046f,.019f,.146f,.057f,.007f,.025f,Black);
            Box(-.046f,.023f,.137f,.048f,.002f,.003f,Gold);
            Box(.122f,.015f,0,.085f,.006f,.28f,0xdab27b);
        }
    }
}
