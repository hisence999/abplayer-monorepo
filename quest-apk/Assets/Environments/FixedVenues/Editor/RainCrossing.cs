using UnityEngine;
using static UnityEngine.Vector3;

namespace ABPlayer.Editor
{
    sealed partial class VenueGeometry
    {
        void RainCrossing()
        {
            Interior(3.31f,3.08f,.724f,4.21f);
            modelScale=FixedVenueAdapter.StreetScale;
            ScreenHousing(Anodised);
            // Only the far facades receive the calibrated image. The sidewalk,
            // vehicles and the road have independent surfaces all the way under
            // the window. Scaling about the eye keeps the reference framing.
            Slab(407,-318,1110,528,4.23f,.28f,Brick);
            Slab(1109,-265,1820,528,4.48f,.33f,Steel);
            Slab(-610,-300,405,527,6.1f,.5f,Anodised);
            Slab(-790,-980,2010,545,8.21f,.45f,new Finish(0x8497a1,0,0,true));
            for(int i=0;i<5;i++)
            {
                float x=449+i*131;
                Slab(x,64,x+118,137,4.17f,.074f,Anodised);
                Slab(x+3,69,x+115,131,4.15f,.024f,Black);
                Slab(x,-44,x+118,19,4.17f,.074f,Anodised);
            }
            for(int i=0;i<4;i++)
            {
                Slab(944,73+i*112,1088,136+i*112,4.145f,.11f,Steel);
                Slab(949,78+i*112,1083,132+i*112,4.12f,.03f,i==2 ? Amber : Black);
            }
            Slab(438,423,1114,526,4.148f,.087f,Anodised);
            Slab(458,437,749,518,4.134f,.016f,Amber);
            Slab(943,392,1115,427,4.087f,.09f,Steel);
            Slab(1105,249,1134,373,3.99f,.22f,Porcelain);
            Slab(790,475,855,541,3.92f,.28f,Steel);
            foreach(var p in new[]{new Vector2(884,114),new Vector2(955,125),new Vector2(951,252),
                new Vector2(943,337),new Vector2(946,361),new Vector2(1055,359),new Vector2(882,7),new Vector2(950,7)})
                Slab(p.x,p.y,p.x+33,p.y+25,4.023f,.144f,Stone);
            for(int i=0;i<6;i++)
            {
                float x=50+i*58;
                Slab(x,173+i*22,x+49,432-i*6,4.02f+i*.259f,.36f,Anodised);
                Slab(x,386,x+56,414,3.96f+i*.242f,.44f,i%2==0 ? Lamp : Steel);
            }
            Face(new Vector3(0,-.52f,3.55f),right*20,forward*6.85f,
                new Finish(0x414955,-4,0,true));
            // Let the side street run behind the left-hand corner instead of
            // a pavement spanning the alley and cutting off the parked cars.
            Box(2.64f,-.517f,4.36f,10.42f,.094f,1.25f,Solid(0x5c6571));
            Print(new Vector3(2.64f,-.468f,4.36f),right*10.42f,forward*1.25f,537,524,780,547,1,1,0,.86f);
            Box(2.64f,-.497f,3.738f,10.42f,.054f,.045f,Ink(0x3f3938));
            Print(new Vector3(2.64f,-.496f,3.714f),right*10.42f,up*.05f,431,547,804,552);
            for (int i=-16;i<=16;i++)
                if(i>=-5) Box(.44f*i,-.496f,3.713f,.003f,.049f,.002f,Rubber);
            Slab(487,426,502,462,3.79f,.081f,Black);
            Slab(505,414,511,552,3.81f,.033f,Anodised);
            Slab(1179,222,1185,538,3.86f,.044f,Steel);
            Slab(372,324,378,514,4.37f,.04f,Steel);
            Slab(1220,189,1232,203,3.84f,.073f,Lamp);
            Slab(94,427,406,528,4.39f,.12f,Anodised);
            // A full shutter behind the taxi instead of its baked roofline.
            Slab(935,418,1094,528,4.076f,.04f,Rubber);
            var top=plate.At(937,422,4.073f);
            var bottom=plate.At(1092,526,4.073f);
            Print((top+bottom)*.5f,right*(bottom.x-top.x),up*(top.y-bottom.y),953,439,1054,499);
            Taxi();
            modelScale=1f;
            Cafe();
        }

        void Taxi()
        {
            const float front=3.23f;
            // Paired roof and sill samples form a strip through the wheel
            // arches. Every strip keeps the original UVs, including the glass.
            var profile=new (float x,float roof,float sill,float farX,float farY)[] {
                (905,550,569,885,551),(924,542,571,897,542),(930,541,561,902,541),
                (941,540,555,911,539),(950,539,559,922,537),(957,535,572,933,534),
                (981,521,572,953,521),(999,515,572,972,513),(1023,514,572,994,509),
                (1049,518,572,1024,510),(1057,522,572,1038,512),(1062,525,560,1046,516),
                (1072,531,555,1058,521),(1083,535,560,1077,532),(1089,536,570,1087,534),
                (1102,537,568,1101,536),(1110,543,566,1110,541),(1114,555,560,1114,554) };
            var photo=new Finish(0xffffff,-7,0,true);
            // Wrap the original paint across hood, windscreen and roof. The
            // first and last curves sample the silhouette, not a repeated car.
            const float track=.36f;
            void Skin(float x,float y,float z,Vector3 n)
                => Vertex(plate.At(x,y,z),n,(x-6)/1348f,(1186-y)/1348f,photo);
            for(int j=0;j<3;j++)
            for(int i=0;i<profile.Length;i++)
            {
                var p=profile[i];
                if (j<2 && i+1<profile.Length) Quad(points.Count,profile.Length,photo);
                if(j==2) Skin(p.farX,p.farY,front+track,up);
                else Skin(p.x,j==0?p.sill:p.roof,front,back);
            }
            Quad(points.Count,2,photo);
            Skin(885,562,front+track,left);
            Skin(905,569,front,left);
            Skin(885,551,front+track,left);
            Skin(905,550,front,left);
            var beacon=plate.At(1004,507,front+.25f);
            Oval(beacon,new Vector3(.073f,.033f,.055f),Ink(0xffdb90),14,8);
            foreach(float px in new[]{941f,1072f})
            {
                float x=plate.At(px,566,front).x;
                var center=new Vector3(x,-.408f,front+.007f);
                Rod(center,center+forward*.092f,.112f,Rubber,24);
                Oval(center,new Vector3(.112f,.112f,.019f),Rubber,24,14);
                Oval(center+back*.017f,new Vector3(.077f,.077f,.009f),Metal,24,10);
                for(int j=0;j<9;j++)
                {
                    Vector3 spoke=Quaternion.Euler(0,0,40*j)*up;
                    Rod(center+back*.026f,center+back*.026f+spoke*.069f,.005f,Trim,6);
                }
            }
        }

        void Cafe()
        {
            const float glass=.696f;
            var window=plate.At(99,630,glass+.035f);
            float w=-window.x;
            float lintel=plate.At(680,4,glass+.06f).y+.04f;
            for(int s=-1;s<=1;s+=2)
            {
                Box(s*(w+.024f),1.47f,glass,.049f,2.1f,.07f,Rubber);
                Box(s*(w+.013f),1.47f,glass-.041f,.026f,2.1f,.014f,Metal);
                Box(s*((3.37f+w)*.5f),1.54f,.738f,3.26f-w,3.08f,.11f,Timber);
                Box(s*(w+.092f),1.48f,.58f,.11f,2.96f,.38f,Timber);
                Box(s*(w-.001f),1.46f,glass,.006f,1.98f,.023f,Trim);
            }
            Box(0,lintel+.66f,.729f,2*w+.12f,1.32f,.12f,Timber);
            Box(0,lintel,glass,2*w+.09f,.082f,.092f,Rubber);
            Box(0,Counter-.009f,glass,2*w+.08f,.042f,.06f,Timber);
            Box(0,Counter+.015f,glass,2*w+.08f,.009f,.036f,Rubber);
            Box(0,.379f,glass,2*w+.18f,.75f,.084f,Timber);
            const float lip=.53f;
            Shadow(-.267f,Counter,.578f,.068f);
            Shadow(-.103f,Counter,.608f,.094f);
            Box(0,Counter-.022f,(glass+lip)*.5f,3.9f,.04f,glass-lip,Timber);
            Print(new Vector3(0,Counter,(glass+lip)*.5f),right*3.9f,forward*(glass-lip),
                713,646,1220,705,174,22,0,1.07f,true);
            Box(0,Counter-.021f,lip,3.92f,.044f,.008f,Timber);
            for(int j=0;j<4;j++) Box(0,Counter-.007f-.009f*j,lip-.004f,3.91f,.0018f,.003f,Rubber);
            At(-.267f,Counter,.578f);
            Takeaway();
            At(-.10f,Counter,.608f,11);
            Spectacles();
            At();
            for(int s=-1;s<=1;s+=2)
            {
                for(int j=0;j<3;j++)
                {
                    float x=s*2.42f, z=.015f-j*1.51f;
                    Box(x,.74f,z,1.26f,.062f,.62f,Oak);
                    Box(x,.36f,z,.13f,.72f,.16f,Steel);
                    Box(x,.04f,z,.61f,.063f,.4f,Black);
                    Box(x+s*.34f,.846f,z,.18f,.15f,.116f,Dark);
                    Box(x+s*.34f,.932f,z,.119f,.036f,.047f,Porcelain);
                    for(int k=-1;k<=1;k+=2)
                    {
                        float seat=z+k*.56f;
                        Box(x,.21f,seat,1.29f,.42f,.45f,Dark);
                        Box(x,.466f,seat,1.32f,.12f,.46f,Wine);
                        Box(x,.736f,seat+k*.21f,1.31f,.77f,.136f,Wine);
                        Box(x,1.123f,seat+k*.21f,1.32f,.037f,.15f,Oak);
                    }
                    Rod(new Vector3(x,2.21f,z),new Vector3(x,3.08f,z),.012f,Black);
                    Turn(x,2.04f,z,Black,20,(.223f,0),(.104f,.145f),(.038f,.188f),(0,.188f));
                    Turn(x,2.038f,z,Lamp,20,(0,0),(.216f,0));
                    Box(s*3.244f,1.75f,z,.036f,.74f,.95f,Dark);
                    Box(s*3.22f,1.75f,z,.019f,.66f,.87f,Silk);
                    Box(s*3.2f,1.75f,z,.021f,.51f,.71f,j==1 ? Wine : Anodised);
                }
            }
        }

        void Takeaway()
        {
            var paper=Solid(0xf7e8d0,.04f);
            var sleeve=Solid(0xbd8650,.06f);
            Turn(0,0,0,paper,44,(.027f,0),(.029f,.002f),(.039f,.115f),(.04f,.119f),(.038f,.121f),(0,.121f));
            Turn(0,.025f,0,sleeve,44,(.031f,0),(.033f,.001f),(.039f,.061f),(.037f,.062f));
            Turn(0,.114f,0,Rubber,44,(.038f,0),(.044f,.002f),(.044f,.008f),(.04f,.009f),
                (.039f,.014f),(.035f,.02f),(.03f,.021f),(.029f,.018f),(0,.018f));
            Turn(0,.122f,0,Metal,44,(.044f,0),(.044f,.0013f),(.041f,.0013f));
            Oval(new Vector3(-.008f,.135f,-.03f),new Vector3(.007f,.0012f,.0023f),Rubber);
            for(int s=-1;s<=1;s+=2)
                Cable(new Vector3(.003f*s,.041f,-.034f),new Vector3(.021f*s,.061f,-.033f),
                    new Vector3(.003f*s,.074f,-.0378f),.00135f,paper,10);
        }

        void Spectacles()
        {
            var frame=Solid(0x592e1b,.24f);
            var paper=Solid(0xffefcf);
            Box(0,.002f,0,.154f,.004f,.104f,paper);
            Box(.002f,.0045f,.004f,.151f,.0015f,.101f,Solid(0xfff7ee));
            Rod(new Vector3(-.009f,.026f,-.024f),new Vector3(.009f,.026f,-.024f),.0024f,frame);
            for(int s=-1;s<=1;s+=2)
            {
                Vector3 Lens(float angle) => new Vector3(s*(.035f+.027f*Mathf.Cos(angle)),
                    .027f+.019f*Mathf.Sin(angle),-.021f+.005f*Mathf.Sin(angle));
                for(int j=0;j<30;j++)
                    Rod(Lens(j*Mathf.PI/15),Lens((j+1)*Mathf.PI/15),.0022f,frame,7);
                var hinge=Lens(.25f);
                var tip=new Vector3(-s*.049f,.008f,s*.007f+.014f);
                Rod(hinge,tip,.0016f,frame);
                Rod(hinge,hinge+forward*.008f,.0025f,Trim);
                Cable(tip,tip+forward*.022f,new Vector3(-s*.065f,.009f,.047f),.0028f,frame);
            }
        }
    }
}
