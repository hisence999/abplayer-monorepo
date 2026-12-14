using UnityEngine;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        void ControlRoom()
        {
            Interior(5.45f,4.04f,4.52f,3.8f);
            Face(new Vector3(0,2.02f,4.51f),right*10.91f,up*4.04f,Felt,24,14);
            ScreenHousing(Anodised);
            for(int side=0;side<2;side++)
            for(int column=0;column<2;column++)
            for(int row=0;row<3;row++)
            {
                float x=(side==0 ? 114:948)+column*148, y=161+row*100;
                Slab(x,y,x+145,y+98,4.061f,.18f,Black);
                Slab(x+5,y+5,x+140,y+85,4.047f,.014f,Anodised);
            }
            // The tally and spectrum meters are part of the room mesh. -2 and
            // -3 identify the live faces to the shader without adding a pass.
            Slab(629,104,728,141,4.14f,.21f,Black);
            Slab(632,107,725,138,4.12f,.021f,new Finish(0x560609,-2,0,true));
            for(int i=0;i<2;i++)
                Slab(277+i*29,329,301+i*29,341,4.044f,.002f,new Finish(0x345249,-3,0,true));
            for(int i=-3;i<=3;i++)
            {
                Box(i*1.43f,4.022f,.3f,.023f,.04f,8.2f,Steel);
                Box(0,4.02f,i*1.14f,10.87f,.045f,.026f,Steel);
            }
            for (int s=-1;s<=1;s+=2)
            {
                for(int i=0;i<3;i++)
                {
                    float x=s*(1.5f+i*.99f);
                    Box(x,1.13f,-3.24f,.88f,2.26f,.81f,Black);
                    Frame(x,1.13f,-2.833f,.89f,2.26f,.04f,.043f,Steel);
                    for(int j=0;j<12;j++)
                    {
                        float y=.18f+.173f*j;
                        Box(x,y,-2.804f,.78f,.156f,.057f,Anodised);
                        Box(x+s*.18f,y,-2.766f,.26f,.038f,.022f,Black);
                        for(int k=0;k<4;k++)
                            Box(x+s*(.26f-.047f*k),y,-2.75f,.016f,.011f,.01f,
                                (i+j+k)%5==0 ? Amber : (i*2+j-k)%3==0 ? Ice : Black);
                    }
                }
                Box(s*2.2f,3.98f,-1.1f,1.13f,.047f,.55f,Ice);
                Box(s*2.45f,3.98f,2.46f,1.1f,.03f,.62f,Steel);
                // Spare operator desks and swivel chairs behind the viewing seat.
                Box(s*2.18f,.771f,-1.74f,2.45f,.086f,.9f,Black);
                Box(s*2.18f,.76f,-1.283f,2.45f,.056f,.054f,Oak);
                for(int j=-1;j<=1;j+=2)
                {
                    float x=s*2.18f+.83f*j;
                    Box(x,.38f,-1.74f,.082f,.76f,.56f,Steel);
                    Box(x,1.15f,-1.65f,.73f,.43f,.074f,Anodised);
                    Box(x,.878f,-1.65f,.053f,.18f,.05f,Steel);
                    Oval(new Vector3(x,.51f,-1.005f),new Vector3(.31f,.073f,.29f),Leather,14,8);
                    Oval(new Vector3(x,.809f,-.75f),new Vector3(.301f,.4f,.077f),Leather,14,8);
                    Rod(new Vector3(x,.03f,-1),new Vector3(x,.5f,-1),.061f,Black);
                    for(int k=0;k<5;k++)
                        Rod(new Vector3(x,.095f,-1),new Vector3(x,.036f,-1)+Quaternion.Euler(0,k*72,0)*forward*.31f,.024f,Black);
                }
            }
            MixerDesk();
        }

        void MixerDesk()
        {
            const float edge=.645f, rear=1.19f;
            Shadow(.789f,Bench,.829f,.099f);
            Shadow(.444f,Bench,.824f,.067f);
            Shadow(.535f,Bench,.768f,.067f);
            Shadow(.644f,Bench,.768f,.067f);
            // Back rail and ventilation slots below the monitor bank.
            Box(0,.132f,4.008f,10.9f,.724f,.138f,Rubber);
            for(int k=0;k<4;k++)
                Box(0,.322f+.031f*k,3.933f,10.9f,.012f,.015f,Metal);
            for(int k=-4;k<=4;k++)
                Box(.77f*k,.237f,3.924f,.072f,.012f,.012f,Ink(k%3==0 ? 0x78bfbb : 0x474c56));
            Box(0,Bench-.039f,.9175f,3.68f,.074f,rear-edge,Rubber);
            Print(new Vector3(0,Bench,.9175f),right*3.68f,forward*(rear-edge),
                59,678,170,702,160,26,0,1.32f,true);
            Box(0,Bench-.027f,edge,3.69f,.054f,.019f,Timber);
            Print(new Vector3(0,Bench-.026f,edge-.0103f),right*3.69f,up*.05f,113,712,506,726);
            Box(0,Bench,edge-.005f,3.69f,.002f,.012f,Solid(0xbb946f,.4f));
            Box(0,.35f,1.11f,3.59f,.70f,.063f,Rubber);
            Box(0,.818f,1.135f,3.46f,.152f,.19f,Rubber);
            // Each rack has a real tilted face. The artwork stops before the
            // foreground cup, headphones and switcher on the original plate.
            var climb=new Vector3(0,.143f,.094f);
            for(int i=-3;i<=3;i++)
            {
                float x=.472f*i;
                float l=i switch {-2=>255,-1=>655,0=>483,1=>846,2=>1057,_=>11};
                float r=i switch {-2=>465,-1=>832,0=>830,1=>1044,2=>1244,_=>204};
                var center=new Vector3(x,.819f,.978f);
                Box(x,.808f,1.024f,.471f,.157f,.074f,Metal,0,33.3f);
                Print(center,right*.458f,climb,l,514,r,i==2?581:591);
                for(int s=-1;s<=1;s+=2)
                {
                    Box(x+s*.232f,.82f,.975f,.009f,.177f,.022f,Rubber,0,33.3f);
                    for(int j=-1;j<=1;j+=2)
                        Oval(center+climb*(j*.417f)+right*(s*.221f)+back*.004f,one*.004f,Trim,6,4);
                }
            }
            Box(0,.902f,1.107f,3.36f,.024f,.207f,Timber);
            Print(new Vector3(0,.915f,1.108f),right*3.32f,forward*.182f,285,490,1165,499);
            Print(new Vector3(0,.902f,1.002f),right*3.36f,up*.024f,245,501,1215,508);
            for(int s=-1;s<=1;s+=2)
            {
                Box(s*.96f,.354f,.963f,.077f,.706f,.32f,Metal);
                Box(s*.96f,.028f,.917f,.092f,.053f,.59f,Rubber);
                Box(s*1.65f,.822f,1.05f,.026f,.173f,.316f,Timber);
                Box(s*1.065f,Bench+.01f,.82f,.32f,.02f,.129f,Rubber);
                for(int row=0;row<5;row++)
                for(int col=0;col<14;col++)
                {
                    if (row==0 && col>=4 && col<=8 && col!=6) continue;
                    float x=s*1.065f+(col-6.5f)*.0213f;
                    float z=.82f+(row-2)*.022f;
                    bool space=row==0 && col==6;
                    Box(x,Bench+.023f,z,space?.104f:.019f,.008f,.019f,Metal);
                    if(!space) Face(new Vector3(x,Bench+.0273f,z),right*.004f,forward*.002f,Ink(0xaaaaaf));
                }
            }
            Switcher();
            At(-.627f,Bench,.79f,9);
            Notebook();
            At(.789f,Bench,.829f,43);
            StudioCup();
            At(.59f,Bench,.771f,28);
            Headphones();
            At();
            Oval(new Vector3(.444f,Bench+.016f,.824f),new Vector3(.035f,.024f,.055f),Solid(0x343438,.34f),20,10);
            Rod(new Vector3(.444f,Bench+.039f,.829f),new Vector3(.444f,Bench+.036f,.851f),.004f,Metal);
            Cable(new Vector3(.444f,Bench+.014f,.87f),new Vector3(.42f,Bench+.006f,.942f),
                new Vector3(.321f,Bench+.007f,.944f),.0021f,Rubber);
        }

        void Switcher()
        {
            const float z=.818f;
            var slope = new Vector3(0,.058f,.202f);
            var center = new Vector3(0,Bench+.056f,z);
            var normal = Cross(slope,right).normalized;
            Box(0,Bench+.01f,z,.757f,.02f,.21f,Rubber);
            Box(0,Bench+.02f,z+.06f,.753f,.04f,.09f,Rubber);
            Box(0,center.y-.0135f,z+.004f,.755f,.026f,slope.magnitude,Metal,0,-16.02f);
            Print(center,right*.738f,slope,443,597,910,678,18,7,40);
            var bank=center+left*.182f-slope*.052f+normal*.0013f;
            Face(bank,right*.32f,slope*.76f,Solid(0x50525a));
            Print(bank+normal*.0004f,right*.31f,slope*.067f,477,641,650,647);
            for (int side=-1;side<=1;side+=2)
                Box(side*.379f,center.y-.012f,z,.015f,.033f,.22f,Rubber,0,-16.02f);
            for(int j=0;j<4;j++)
            for(int i=0;i<15;i++)
            {
                var p=center+right*(-.324f+i*.0203f)+slope*(j<2 ? -.352f+j*.124f : .063f+(j-2)*.13f);
                Box(p.x,p.y+.0018f,p.z,.0188f,.003f,.019f,Rubber,0,-16.02f);
                var cap=Ink(i==1 && j==1 ? 0xff643a : i==5 && j==3 ? 0xf0b454 :
                    j<2 ? 0xb8c6bd : 0xdfe4d9);
                Box(p.x,p.y+.0038f,p.z,.0158f,.003f,.015f,cap,0,-16.02f);
                Box(p.x,p.y+.0054f,p.z,.006f,.0007f,.0012f,Metal,0,-16.02f);
                Box(p.x,p.y+.0039f,p.z-.007f,.0158f,.0014f,.0011f,Ink(0xffefd2),0,-16.02f);
            }
            for(int i=0;i<2;i++)
            {
                var p=center+right*(.175f+i*.071f)-slope*.085f;
                Box(p.x,p.y+.002f,p.z,.035f,.005f,.13f,Rubber,0,-16.02f);
                Box(p.x,p.y+.005f,p.z,.003f,.002f,.126f,Trim,0,-16.02f);
                p+=slope*(i==0?.14f:-.075f);
                Rod(p,p+normal*.038f,.0055f,Metal);
                p+=normal*.038f;
                Rod(p-left*.029f,p+left*.029f,.009f,Trim,14);
                for(int s=-1;s<=1;s+=2)
                    Oval(p+right*(s*.029f),new Vector3(.002f,.009f,.009f),Rubber);
            }
            for(int i=0;i<6;i++)
            {
                var p=center+right*(.023f+i*.029f)+slope*.364f;
                Rod(p,p+normal*.018f,.008f,Rubber,12);
                Oval(p+normal*.018f,new Vector3(.008f,.002f,.008f),Metal);
            }
        }

        void StudioCup()
        {
            var ceramic=new Finish(0xfbe7d7,-9,.19f,false,1.94f);
            Turn(0,0,0,ceramic,44,(.033f,0),(.041f,.005f),(.045f,.021f),(.048f,.113f),
                (.047f,.116f),(.044f,.116f),(.043f,.113f),(.042f,.088f),(0,.088f));
            Turn(0,.114f,0,Ink(0xf5e2c4),44,(.0478f,0),(.047f,.0025f),(.044f,.0025f));
            Turn(0,.103f,0,Solid(0x3e2418,.22f),44,(.043f,0),(.041f,-.001f),(0,-.001f));
            Cable(new Vector3(.044f,.095f,0),new Vector3(.12f,.096f,0),
                new Vector3(.042f,.024f,0),.0063f,Solid(0xc8b79f,.15f),24);
        }

        void Notebook()
        {
            Box(0,.004f,0,.325f,.008f,.199f,Timber);
            for(int s=-1;s<=1;s+=2)
            {
                var p=new Vector3(s*.079f,.016f,0);
                Box(p.x,p.y-.005f,0,.157f,.01f,.19f,Solid(0xd7c39b),-s*3);
                Print(p+up*.001f,new Vector3(.157f,-s*.0082f,0),forward*.189f,
                    s<0?215:219,651,s<0?294:290,678,3,2);
                for(int j=0;j<3;j++)
                    Box(p.x,p.y-.003f-j*.002f,-.0951f,.157f,.0005f,.0004f,Solid(0x90775a),-s*3);
            }
            Rod(new Vector3(.037f,.026f,.067f),new Vector3(.138f,.02f,-.003f),.005f,Rubber,12);
            Rod(new Vector3(.138f,.02f,-.003f),new Vector3(.151f,.018f,-.012f),.0026f,Trim);
            Rod(new Vector3(.039f,.031f,.067f),new Vector3(.066f,.03f,.049f),.0016f,Trim);
        }

        void Headphones()
        {
            var pad=Solid(0x383941,.21f);
            var a=new Vector3(-.068f,.057f,.008f);
            for(int j=1;j<=26;j++)
            {
                float angle=j*Mathf.PI/26;
                var b=new Vector3(-.068f*Mathf.Cos(angle),.057f+.018f*Mathf.Sin(angle),.008f+.128f*Mathf.Sin(angle));
                Rod(a,b,.009f,Rubber);
                Rod(a+up*.009f,b+up*.009f,.0023f,Metal);
                a=b;
            }
            for(int s=-1;s<=1;s+=2)
            {
                var p=new Vector3(s*.059f,.046f,0);
                Oval(p,new Vector3(.023f,.046f,.039f),pad,22,12);
                Oval(p-left*(-s*.018f),new Vector3(.009f,.033f,.026f),Rubber,18,10);
                Oval(p+right*(s*.019f),new Vector3(.01f,.041f,.037f),Solid(0x757576,.49f),20,12);
                Oval(p+right*(s*.025f),new Vector3(.01f,.035f,.032f),Rubber,20,10);
                Oval(p+right*(s*.034f),new Vector3(.002f,.015f,.014f),Metal);
            }
            Cable(new Vector3(-.079f,.034f,-.022f),new Vector3(-.097f,.005f,-.039f),
                new Vector3(-.12f,.003f,-.12f),.002f,Rubber);
            Cable(new Vector3(-.12f,.003f,-.12f),new Vector3(-.16f,.003f,-.14f),
                new Vector3(-.195f,.003f,-.246f),.002f,Rubber);
            Cable(new Vector3(-.195f,.003f,-.246f),new Vector3(-.217f,.003f,-.305f),
                new Vector3(-.235f,-.51f,-.33f),.002f,Rubber);
        }
    }
}
