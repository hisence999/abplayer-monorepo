using UnityEngine;
using static UnityEngine.Mathf;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        static readonly Finish Maple = new(0xfff9e9,1,.16f);
        static readonly Finish Beech = new(0xe5c6aa,1,.12f);
        static readonly Finish ClothSeat = new(0xf3ffff,3,.06f);
        static readonly Finish Satin = new(0xd8dcd8,0,.43f);
        static readonly Finish Opal = new(0xfff9ea,0,0,true,1.6f);

        void LectureRoom()
        {
            // Clear centre sight line to the board; leave space for the transport controls.
            LectureShell();
            LectureWindows();
            TeachingWall();
            Lectern();
            for (int row=-3;row<=2;row++)
            for (int col=-2;col<=2;col++)
            {
                if (col==0 && row>0) continue;
                float z=.495f+row*1.166f;
                float x=col*1.78f+(col==0 ? 0 : Sign(col)*.46f);
                At(x,0,z);
                StudyDesk(row==0 && col==0);
                for(int side=-1;side<=1;side+=2)
                {
                    if (row==0 && col==0) continue;
                    float jitter=Sin(row*32.2f+col*4.3f+side);
                    At(x+side*.39f,0,z-.53f+jitter*.052f,jitter*7);
                    StudyChair();
                }
            }
            SchoolSupplies();
            At();
        }

        void LectureShell()
        {
            const int plaster=0xefece1, rail=0x656c70;
            Face(new Vector3(0,-.003f,-.29f),right*10.55f,forward*10.4f,0x756e68);
            for(int i=-3;i<=3;i++)
            for(int j=-3;j<=3;j++)
                Face(new Vector3(i*1.5f,0,j*1.48f-.29f),right*1.496f,forward*1.476f,
                    new Finish(0xe4e0d9,4,.09f),9,9,(i+j)%2==0);
            Face(new Vector3(0,4,-.29f),right*10.6f,back*10.42f,0xe6e5df,17,17);
            for(int i=-8;i<=8;i++)
            {
                Box(i*.62f,3.997f,-.29f,.012f,.009f,10.3f,0xa7a7a8);
                Box(0,3.996f,i*.6f-.29f,10.5f,.011f,.013f,0xa7a7a8);
            }
            for(int row=-1;row<=1;row++)
            for(int col=-1;col<=1;col++)
            {
                float x=col*3.1f, z=row*3f-.32f;
                for(int s=-1;s<=1;s+=2)
                    Rod(new Vector3(x+s*.66f,3.68f,z),new Vector3(x+s*.66f,4,z),.008f,Steel,6);
                Box(x,3.67f,z,1.84f,.066f,.306f,Satin);
                Box(x,3.633f,z,1.79f,.012f,.264f,Opal);
                for(int k=-3;k<=3;k++)
                    Box(x,3.624f,z+k*.036f,1.8f,.01f,.007f,Satin);
                if(col==0) continue;
                Box(x*.5f,3.985f,z,.61f,.028f,.59f,Satin);
                Box(x*.5f,3.963f,z,.53f,.018f,.51f,rail);
                for(int k=-6;k<=6;k++)
                    Box(x*.5f,3.947f,z+k*.038f,.55f,.026f,.02f,Satin);
            }
            for(int i=0;i<3;i++)
            {
                At(0,0,0,90*i);
                float z=i==0?4.86f:i==1?5.25f:5.45f;
                Face(new Vector3(0,2,z),right*10.95f,up*4f,plaster,34,18);
                Box(0,.57f,z-.018f,10.92f,1.14f,.034f,Beech);
                for(int k=-10;k<=10;k++)
                    Box(k*.5f,.57f,z-.035f,.008f,1.12f,.007f,0x866d59);
                Box(0,.064f,z-.048f,10.94f,.127f,.055f,rail);
                Box(0,1.13f,z-.046f,10.94f,.041f,.069f,Satin);
                Box(0,3.89f,z-.09f,10.92f,.22f,.19f,0xe4e4dd);
                Box(0,3.78f,z-.055f,10.92f,.034f,.12f,rail);
                if(i==1)
                {
                    foreach (float x in new[]{-3.68f,4.16f})
                    {
                        Box(x,1.22f,z-.086f,1.38f,2.44f,.14f,Anodised);
                        Box(x,1.18f,z-.16f,1.23f,2.34f,.04f,Beech);
                        Frame(x-.31f,1.68f,z-.19f,.27f,1.19f,.028f,.039f,Steel);
                        Box(x-.31f,1.68f,z-.187f,.24f,1.16f,.022f,new Finish(0xbed5db,0,0,true));
                        Box(x+.48f,1.06f,z-.194f,.086f,.216f,.053f,Satin);
                        Box(x+.416f,1.07f,z-.25f,.19f,.026f,.041f,Steel);
                        Box(x,.14f,z-.195f,1.21f,.226f,.024f,Steel);
                        Box(x,2.69f,z-.065f,.61f,.236f,.119f,Anodised);
                        Box(x,2.69f,z-.13f,.55f,.185f,.015f,new Finish(0x30947e,0,0,true));
                        // Lit directional sign above each exit.
                        Box(x,2.69f,z-.142f,.31f,.023f,.01f,Opal);
                        for(int s=-1;s<=1;s+=2)
                            Box(x-.13f*Sign(x),2.69f+s*.03f,z-.143f,.09f,.022f,.01f,Opal,s*41*Sign(x));
                    }
                }
                if(i==0) continue;
                if(i==1)
                {
                    Box(.36f,2.06f,z-.05f,2.46f,1.41f,.095f,Beech);
                    Frame(.36f,2.06f,z-.108f,2.45f,1.4f,.048f,.039f,Satin);
                    Face(new Vector3(.36f,2.06f,z-.101f),right*2.37f,up*1.33f,new Finish(0xffffff,-13),8,5);
                }
                if(i==2)
                {
                    // A second writing surface for group work, with two magnets and a marker tray.
                    Box(-2.4f,2.04f,z-.05f,2.59f,1.32f,.096f,0xf9f9f4);
                    Face(new Vector3(-2.4f,2.04f,z-.102f),right*2.576f,up*1.31f,Porcelain,10,5);
                    Frame(-2.4f,2.04f,z-.104f,2.64f,1.37f,.034f,.048f,Steel);
                    Box(-2.4f,1.38f,z-.148f,2.62f,.03f,.115f,Satin);
                    for(int k=0;k<3;k++)
                    {
                        int ink=k==0?0x134c80:k==1?0xb52c19:0x212a36;
                        Box(-3.36f+k*.195f,1.41f,z-.16f,.148f,.025f,.023f,ink);
                        Oval(new Vector3(-1.33f-k*.084f,2.56f,z-.111f),new Vector3(.029f,.029f,.014f),ink);
                    }
                    for(int k=0;k<6;k++)
                    {
                        float x=.25f+k*.69f;
                        Box(x,1.1f,z-.25f,.685f,2.2f,.47f,Satin);
                        Box(x,1.13f,z-.49f,.666f,2.08f,.032f,0x88a0a1);
                        Box(x-.245f,1.11f,z-.535f,.024f,.22f,.05f,Satin);
                        Box(x,1.89f,z-.51f,.2f,.088f,.014f,Porcelain);
                        for(int j=0;j<4;j++) Box(x,1.59f+j*.043f,z-.51f,.32f,.015f,.011f,Anodised);
                    }
                }
                float ac=i==2?1.65f:-.67f;
                Box(ac,3.31f,z-.183f,1.78f,.416f,.352f,0xf3f1ee);
                Box(ac,3.207f,z-.366f,1.58f,.105f,.024f,Anodised);
                Box(ac,3.20f,z-.39f,1.57f,.074f,.014f,Satin,0,29);
                Box(ac+.721f,3.408f,z-.369f,.046f,.012f,.013f,new Finish(0x50ca8f,0,0,true));
            }
            At();
        }

        void TeachingWall()
        {
            var screen=FixedVenueAdapter.ScreenCenterFor("lecture-301");
            Box(0,2.09f,4.772f,4.55f,3.36f,.158f,Beech);
            for(int i=-31;i<=31;i++)
                Box(i*.072f,2.09f,4.68f,.061f,3.36f,.036f,Maple);
            ScreenHousing(Anodised,screen.y,screen.z);
            Box(0,.865f,4.59f,.24f,.031f,.046f,Black);
            Box(.073f,.863f,4.564f,.016f,.008f,.009f,new Finish(0x66cfc3,0,0,true));
            for(int s=-1;s<=1;s+=2)
            {
                float x=3.56f*s;
                Box(x,2.095f,4.755f,2.56f,1.85f,.184f,Anodised);
                Frame(x,2.095f,4.625f,2.54f,1.82f,.043f,.092f,Satin);
                Box(x,2.098f,4.638f,2.47f,1.76f,.052f,0x24463b);
                Chalkboard(x);
                Box(x,1.173f,4.568f,2.55f,.044f,.196f,Satin);
                Box(x,1.21f,4.479f,2.55f,.045f,.018f,Steel);
                Box(x-.43f,1.212f,4.541f,.161f,.034f,.061f,Black);
                Box(x-.43f,1.243f,4.541f,.161f,.031f,.065f,Beech);
                for(int k=0;k<4;k++)
                    Box(x+.131f*k,1.204f,4.522f,.087f,.016f,.014f,k%2==0?0xfffff4:0xffcf69);
                Box(x,3.17f,4.58f,2.62f,.068f,.31f,Satin);
                Box(x,3.123f,4.438f,2.54f,.027f,.036f,Opal);
                Box(x,3.19f,4.42f,2.65f,.11f,.028f,Anodised);
                float sx=s*4.52f;
                Box(sx,3.511f,4.58f,.382f,.50f,.34f,Black);
                Frame(sx,3.511f,4.402f,.372f,.488f,.018f,.028f,Anodised);
                Face(new Vector3(sx,3.51f,4.398f),right*.341f,up*.45f,new Finish(0x71656a,3));
                Box(sx,3.311f,4.385f,.05f,.023f,.01f,Satin);
            }

            var clock=new Vector3(0,3.697f,4.601f);
            Rod(clock+forward*.076f,clock,.18f,Anodised,48);
            for(int k=0;k<=48;k++)
            {
                float t=k*PI/24;
                var r=left*Sin(t)+up*Cos(t);
                for(int j=0;j<4;j++)
                {
                    Finish m=j<2?Porcelain:Anodised;
                    if(k<48 && j%2==0) Quad(points.Count,4,m);
                    Vertex(clock+r*(j==3?.18f:j==0?0:.166f),back,0,0,m);
                }
            }
            clock+=back*.005f;
            for(int i=0;i<60;i++)
            {
                float t=2*PI*i/60;
                var r=right*Sin(t)+up*Cos(t);
                bool hour=i%5==0;
                Rod(clock+r*(hour?.122f:.143f),clock+r*.156f,hour?.005f:.0017f,Black,4);
            }
            Rod(clock,clock+right*.079f+down*.052f,.008f,Black);
            Rod(clock,clock-right*.094f+up*.085f,.006f,Black);
            Rod(clock+back*.004f,clock+right*.065f+up*.118f,.0028f,0xb02e27);
        }

        void Chalkboard(float x)
        {
            var chalk=new Finish(0xffffff,x<0?-10:-11,0,false,1.22f);
            // Keep the original diagrams. Only use the formula strips for the
            // interference maxima, intensity and Snell's law.
            void Panel(float left,float rightEdge,float bottom,float top,float v0,float v1)
            {
                int cols=CeilToInt((rightEdge-left)*18), rows=CeilToInt((top-bottom)*12);
                for(int row=0;row<=rows;row++)
                for(int col=0;col<=cols;col++)
                {
                    float u=Lerp(left,rightEdge,col/(float)cols), t=row/(float)rows;
                    if(col<cols && row<rows) Quad(points.Count,cols+1,chalk);
                    Vertex(new Vector3(x+2.456f*(u-.5f),1.225f+1.74f*Lerp(bottom,top,t),4.61f),
                        back,u,Lerp(v0,v1,t),chalk);
                }
            }
            if(x<0)
            {
                Panel(.458f,1,0,1,0,1);
                Panel(0,.458f,0,.23f,.004f,.11f);
                Panel(0,.458f,.23f,.635f,.035f,.323f);
                Panel(0,.458f,.635f,1,.7f,1);
            }
            else
            {
                Panel(0,.553f,.224f,1,.224f,1);
                Panel(0,.553f,0,.224f,0,.048f);
                Panel(.553f,1,0,1,0,1);
            }
        }

        void StudyDesk(bool near)
        {
            const float w=1.59f, d=.49f;
            // Chamfered laminate, dark cable tray, modesty panel and cantilever feet.
            Face(new Vector3(0,.745f,0),right*w,forward*d,Maple,near?100:8,near?36:3);
            Face(new Vector3(0,.71f,0),right*w,back*d,Beech);
            for(int i=0;i<4;i++)
            {
                var r=Quaternion.Euler(0,i*90,0);
                float a=(i%2==0?d:w)*.5f,b=(i%2==0?w:d);
                for(int j=0;j<=3;j++)
                for(int k=0;k<2;k++)
                {
                    float lip=j==1 || j==2 ? .004f : 0f;
                    float y=j==0?.71f:j==1?.714f:j==2?.74f:.745f;
                    var n=r*(back+up*(j==3?1:j==0?-1:0)).normalized;
                    if(j<3 && k==0) Quad(points.Count,2,Beech);
                    Vertex(r*new Vector3((2*k-1)*(.5f*b+lip),y,-a-lip),n,k,j/3f,Beech);
                }
            }
            Box(0,.647f,.147f,1.5f,.119f,.065f,Anodised);
            Box(0,.523f,.192f,1.424f,.302f,.026f,Beech);
            Box(0,.377f,.192f,1.432f,.018f,.032f,Steel);
            for(int s=-1;s<=1;s+=2)
            {
                float x=s*.722f;
                Box(x,.04f,0,.066f,.052f,.503f,Anodised);
                Box(x,.374f,.041f,.052f,.65f,.079f,Steel,0,8);
                Box(x,.69f,0,.063f,.041f,.449f,Anodised);
                for(int k=-1;k<=1;k+=2)
                    Box(x,.011f,.212f*k,.061f,.022f,.068f,Black);
            }
            Box(0,.746f,.175f,.218f,.005f,.069f,Steel);
            Box(0,.749f,.175f,.21f,.004f,.061f,Anodised);
            Box(0,.751f,.151f,.074f,.003f,.015f,Black);
        }

        void StudyChair()
        {
            for(int s=-1;s<=1;s+=2)
            {
                var a=new Vector3(s*.212f,.027f,.208f);
                var b=new Vector3(s*.212f,.428f,.135f);
                var c=new Vector3(s*.212f,.428f,-.164f);
                var d=new Vector3(s*.212f,.027f,-.213f);
                Rod(a,b,.017f,Anodised,6);
                Rod(b,c,.017f,Anodised,6);
                Rod(c,d,.017f,Anodised,6);
                Rod(c,new Vector3(s*.207f,.782f,-.233f),.016f,Steel,6);
                Rod(a-up*.027f,a+up*.015f,.02f,Black,6);
                Rod(d-up*.027f,d+up*.015f,.02f,Black,6);
            }
            Box(0,.422f,0,.462f,.032f,.409f,Anodised);
            Box(0,.459f,.004f,.448f,.048f,.416f,ClothSeat);
            // Cross-section of the upholstered back, from the front lip over the top.
            var profile=new (float y,float z,float width,Vector3 n)[] {
                (.568f,-.206f,.218f,forward),(.769f,-.229f,.237f,forward),
                (.833f,-.242f,.226f,(up+forward).normalized),(.843f,-.258f,.218f,up),
                (.834f,-.286f,.224f,(up+back).normalized),(.765f,-.279f,.24f,back),
                (.568f,-.249f,.218f,back),(.568f,-.206f,.218f,down)
            };
            const int n=8;
            Vector3 Point(int k,float u)
            {
                var r=profile[k];
                return new Vector3(u*r.width,r.y-.025f*u*u,r.z+.048f*u*u);
            }
            for(int k=0;k<profile.Length;k++)
            for(int i=0;i<=n;i++)
            {
                float u=1f-2f*i/n;
                var r=profile[k];
                if(i<n && k+1<profile.Length) Quad(points.Count,n+1,ClothSeat);
                Vertex(Point(k,u),(r.n-right*(u*.4f*r.n.z)).normalized,i/(float)n,k/7f,ClothSeat);
            }
            for(int s=-1;s<=1;s+=2)
            for(int k=0;k<=3;k++)
            {
                if(k<3) Quad(points.Count,2,Anodised);
                Vertex(Point(s>0?6-k:k,s),right*s,0,k/3f,Anodised);
                Vertex(Point(s>0?k:6-k,s),right*s,1,k/3f,Anodised);
            }
        }

        void SchoolSupplies()
        {
            // Keep the notebook below the control strip, with a shallow curved gutter.
            At(-.083f,.745f,.467f,-7);
            Box(0,.006f,0,.378f,.011f,.25f,0x334960);
            Box(0,.012f,0,.373f,.009f,.246f,0xe1cfb3);
            for(int s=-1;s<=1;s+=2)
            {
                var paper=new Finish(0xffffff,2,.018f);
                const int steps=20;
                for(int j=0;j<2;j++)
                for(int k=0;k<=steps;k++)
                {
                    float u=k/(float)steps,t=s>0?u:1-u;
                    float y=.017f+.014f*Sin(PI*Pow(t,.51f));
                    if(j==0 && k<steps) Quad(points.Count,steps+1,paper);
                    Vertex(new Vector3(s*t*.186f,y,.244f*(j-.5f)),
                        new Vector3(-s*.17f*Cos(PI*t),1,0).normalized,.64f+u*.35f,s>0?.45f+j*.54f:j*.29f,paper);
                }
                for(int i=0;i<3;i++)
                    Box(s*.092f,.012f+i*.0018f,-.123f,.181f,.0006f,.0004f,0xb3a994);
            }
            At(.193f,.752f,.433f,17);
            var ink=new Finish(0x144368,0,.72f);
            Rod(forward*.068f,back*.055f,.006f,ink,14);
            Oval(forward*.069f,new Vector3(.0064f,.0064f,.002f),Gold,14,4);
            Oval(back*.055f,new Vector3(.006f,.006f,.003f),ink,14,4);
            Rod(back*.055f,back*.069f,.0038f,Satin,12);
            Oval(back*.069f,new Vector3(.0038f,.0038f,.005f),Satin,10,4);
            Rod(back*.072f,back*.075f,.001f,Black);
            Rod(forward*.018f,forward*.021f,.007f,Gold,16);
            Rod(forward*.06f,forward*.069f,.0064f,Gold,16);
            Box(0,.007f,.043f,.004f,.002f,.042f,Gold);
            At(.563f,.745f,.583f);
            Turn(0,0,0,Anodised,28,(.033f,0),(.037f,.005f),(.037f,.018f));
            Turn(0,0,0,new Finish(0x26626c,0,.54f),28,(.037f,.018f),(.037f,.185f),(.034f,.19f));
            Turn(0,0,0,Satin,28,(.034f,.19f),(.034f,.203f),(.038f,.205f),(.038f,.208f));
            Turn(0,0,0,Anodised,28,(.038f,.208f),(.038f,.235f),(.035f,.239f),(0,.239f));
            Turn(0,0,0,Steel,28,(.032f,.239f),(.03f,.241f),(0,.241f));
            At(-.578f,.745f,.5f,8);
            for(int j=0;j<2;j++)
            {
                float y=.041f*j;
                Finish binding=j==0 ? 0x164c5e : 0xba5031;
                Box(0,y+.02f,0,.193f,.038f,.271f,0xeee6d8);
                Box(0,y+.04f,0,.201f,.002f,.277f,binding);
                Box(-.099f,y+.02f,0,.006f,.041f,.277f,binding);
                Box(0,y+.041f,-.1f,.198f,.002f,.009f,0xfaf0df);
                if(j==1)
                {
                    // Detail from the astronomy poster on the corkboard.
                    var print=new Finish(0xffffff,-13,.16f);
                    for(int v=0;v<=1;v++)
                    for(int u=0;u<=1;u++)
                    {
                        if(u==0 && v==0) Quad(points.Count,2,print);
                        Vertex(new Vector3((u-.5f)*.129f,y+.0415f,.011f+(v-.5f)*.177f),
                            up,.713f+u*.117f,.61f+v*.314f,print);
                    }
                }
                At(-.552f,.745f,.518f,-5);
            }
        }

        void Lectern()
        {
            At(-2.94f,0,3.86f,8);
            Box(0,.052f,0,1.32f,.104f,.66f,Anodised);
            Box(0,.524f,0,1.244f,.896f,.61f,Beech);
            Box(0,.585f,-.305f,1.08f,.684f,.022f,Anodised);
            for(int i=-10;i<=10;i++)
                Box(.05f*i,.585f,-.336f,.036f,.688f,.042f,Maple);
            Box(0,.94f,0,1.44f,.052f,.81f,Anodised);
            Box(0,.99f,0,1.46f,.056f,.824f,Maple);
            Box(-.22f,1.03f,.24f,.5f,.021f,.142f,Anodised);
            Box(-.22f,1.048f,-.06f,.32f,.045f,.17f,Black);
            Box(-.22f,1.137f,-.06f,.081f,.184f,.061f,Anodised);
            Box(-.22f,1.284f,-.056f,.628f,.362f,.04f,Black,0,-9);
            Box(-.22f,1.273f,-.083f,.32f,.209f,.053f,Anodised,0,-9);
            for(int i=-6;i<=6;i++)
                Box(-.22f+.019f*i,1.335f,-.103f,.008f,.039f,.012f,Black,0,-9);
            Turn(.453f,1.018f,.055f,Anodised,16,(.076f,0),(.074f,.026f),(.036f,.044f),(0,.044f));
            Vector3 p=new(.453f,1.06f,.055f);
            for(int k=1;k<=10;k++)
            {
                float t=k/10f;
                Vector3 q=new(.453f-.079f*t,1.06f+.369f*Sin(t*1.41f),.055f+.207f*t*t);
                Rod(p,q,.008f,Black);
                p=q;
            }
            Oval(p,new Vector3(.022f,.024f,.053f),Black);
            Box(.453f,1.045f,-.004f,.026f,.008f,.015f,new Finish(0xc64f38,0,0,true));
            At();
        }

        void LectureWindows()
        {
            // The trees are across the courtyard. The sill, frames, track and curtains
            // are local geometry, so the view through the glass changes with head pose.
            Face(new Vector3(-16,2.1f,-.22f),forward*35,up*18,new Finish(0xffffff,-12,0,true,2.25f));
            Box(-5.27f,.41f,-.29f,.22f,.82f,10.38f,0xe4dfd3);
            Box(-5.17f,.825f,-.29f,.48f,.057f,10.38f,Satin);
            Box(-5.27f,3.77f,-.29f,.26f,.46f,10.38f,0xe4dfd3);
            Box(-5.07f,3.72f,-.29f,.27f,.12f,10.38f,Satin);
            for(int j=0;j<=4;j++)
            {
                float z=-5.09f+j*2.4f;
                Box(-5.26f,2.19f,z,.23f,2.74f,.18f,Satin);
                if(j==0 || j==4)
                    Box(-5.22f,2.19f,z+(j==0?-.2f:.2f),.26f,2.74f,.39f,0xe4ded1);
                if(j!=4)
                {
                    Box(-5.25f,2.19f,z+1.2f,.117f,2.74f,.064f,Anodised);
                    Box(-5.25f,2.94f,z+1.2f,.119f,.069f,2.4f,Anodised);
                    Box(-5.25f,.88f,z+1.2f,.134f,.056f,2.4f,Anodised);
                    Box(-5.18f,1.43f,z+1.2f,.055f,.20f,.027f,Steel);
                    for(int k=0;k<5;k++)
                        Box(-5.16f,3.50f-.038f*k,z+1.2f,.155f,.018f,2.4f,Satin);
                }
                // Gathered curtains widen below the tie-back.
                const int folds=50;
                var linen = new Finish(0xd8f4ff,3,0,false,2.05f);
                for(int y=0;y<=12;y++)
                for(int k=0;k<=folds;k++)
                {
                    float u=(float)k/folds,v=y/12f,t=u*10*PI+.34f*Cos(5*v);
                    float r=Abs(v-.37f), w=.22f+r*.58f;
                    if(k<folds && y<12) Quad(points.Count,folds+1,linen);
                    var p=new Vector3(-5.032f+.059f*Sin(t),.19f+3.5f*v,z+(u-.5f)*w);
                    Vertex(p,new Vector3(w,0,-1.86f*Cos(t)).normalized,u,v,linen);
                }
                Box(-5.027f,1.49f,z,.152f,.09f,.25f,0xb6b3a2);
            }
        }
    }
}
