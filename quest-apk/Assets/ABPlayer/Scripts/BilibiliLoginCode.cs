using System;
using System.Collections.Generic;
using System.Text;
using UnityEngine;

namespace ABPlayer
{
    // ISO QR Model 2, version 9-L, byte mode, mask 0. Login URLs stay on the device.
    internal static class BilibiliLoginCode
    {
        const int Side = 53, BlockBytes = 116, CheckBytes = 30;
        public static Texture2D Render(string url)
        {
            var bytes = Encoding.UTF8.GetBytes(url);
            if (bytes.Length > 230) return null;
            var data = new byte[BlockBytes*2]; int bits=0;
            void Write(int value,int count) {
                for(int i=count-1;i>=0;i--,bits++) data[bits/8]|=(byte)((value>>i&1)<<(7-bits%8));
            }
            Write(4,4);Write(bytes.Length,8);
            foreach(byte value in bytes) Write(value,8);
            Write(0,4);
            for(int i=bits/8,pad=0;i<data.Length;i++,pad++) data[i]=(byte)(pad%2==0?0xec:0x11);
            byte[] first=Parity(data,0),second=Parity(data,BlockBytes);
            var stream=new List<byte>(292);
            for(int i=0;i<BlockBytes;i++){stream.Add(data[i]);stream.Add(data[i+BlockBytes]);}
            for(int i=0;i<CheckBytes;i++){stream.Add(first[i]);stream.Add(second[i]);}
            var modules=new bool[Side,Side];var reserved=new bool[Side,Side];
            void Set(int x,int y,bool value){if(x>=0 && x<Side && y>=0 && y<Side){modules[x,y]=value;reserved[x,y]=true;}}
            for(int i=0;i<Side;i++){Set(i,6,i%2==0);Set(6,i,i%2==0);}
            void Square(int x,int y,int radius,bool finder){
                for(int dy=-radius;dy<=radius;dy++)for(int dx=-radius;dx<=radius;dx++){
                    int d=Math.Max(Math.Abs(dx),Math.Abs(dy));
                    Set(x+dx,y+dy,finder ? d!=2 && d!=4 : d!=1);
                }
            }
            Square(3,3,4,true);Square(Side-4,3,4,true);Square(3,Side-4,4,true);
            foreach(int x in new[]{6,26,46})foreach(int y in new[]{6,26,46}){
                if((x==6 && y!=26)||(y==6 && x==46))continue;
                Square(x,y,2,false);
            }
            const int format=0x77c4;
            bool F(int n)=>(format>>n&1)!=0;
            for(int i=0;i<6;i++)Set(8,i,F(i));
            Set(8,7,F(6));Set(8,8,F(7));Set(7,8,F(8));
            for(int i=9;i<15;i++)Set(14-i,8,F(i));
            for(int i=0;i<8;i++)Set(Side-1-i,8,F(i));
            for(int i=8;i<15;i++)Set(8,Side-15+i,F(i));
            Set(8,Side-8,true);
            int rem=9;
            for(int i=0;i<12;i++)rem=(rem<<1)^((rem>>11)*0x1f25);
            int version=(9<<12)|rem;
            for(int i=0;i<18;i++){bool value=(version>>i&1)!=0;int a=Side-11+i%3,b=i/3;Set(a,b,value);Set(b,a,value);}
            int next=0;
            for(int right=Side-1;right>=1;right-=2){
                if(right==6)right=5;
                for(int row=0;row<Side;row++)for(int j=0;j<2;j++){
                    int x=right-j,y=((right+1)&2)==0?Side-1-row:row;
                    if(reserved[x,y])continue;
                    bool bit=next<stream.Count*8 && (stream[next>>3]>>(7-next%8)&1)!=0;
                    modules[x,y]=bit^((x+y)%2==0);next++;
                }
            }
            int size=Side+8;var colors=new Color32[size*size];
            for(int y=0;y<size;y++)for(int x=0;x<size;x++){
                bool black=x>=4&&y>=4&&x<Side+4&&y<Side+4&&modules[x-4,y-4];
                colors[(size-1-y)*size+x]=black?Color.black:Color.white;
            }
            var result=new Texture2D(size,size,TextureFormat.RGBA32,false){filterMode=FilterMode.Point,wrapMode=TextureWrapMode.Clamp};
            result.SetPixels32(colors);result.Apply(false,false);return result;
        }
        static byte Multiply(int a,int b)
        {
            int value=0;
            for(int i=7;i>=0;i--){value=(value<<1)^((value>>7)*0x11d);if((b>>i&1)!=0)value^=a;}
            return (byte)value;
        }
        static byte[] Parity(byte[] data,int start)
        {
            var divisor=new byte[CheckBytes];divisor[CheckBytes-1]=1;byte root=1;
            for(int i=0;i<CheckBytes;i++){
                for(int j=0;j<CheckBytes;j++){divisor[j]=Multiply(divisor[j],root);if(j+1<CheckBytes)divisor[j]^=divisor[j+1];}
                root=Multiply(root,2);
            }
            var ecc=new byte[CheckBytes];
            for(int i=start;i<start+BlockBytes;i++){
                byte lead=(byte)(data[i]^ecc[0]);Array.Copy(ecc,1,ecc,0,CheckBytes-1);ecc[CheckBytes-1]=0;
                for(int j=0;j<CheckBytes;j++)ecc[j]^=Multiply(divisor[j],lead);
            }
            return ecc;
        }
    }
}
