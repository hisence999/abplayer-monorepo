Shader "ABPlayer/Starsea"
{
    Properties
    {
        _MainTex("Surface", 2D) = "white" {}
        _VenueLighting("Film color and exposure", Vector) = (0,0,0,1)
        _BroadcastLive("Hide idle image", Float) = 0
        _Style("Cue type", Float) = 0
        _Add("Additive", Float) = 0
        _Write("Depth write", Float) = 1
    }
    SubShader
    {
        Tags { "Queue"="Geometry" "RenderType"="Opaque" "DisableBatching"="True" }
        Pass
        {
            Cull Off
            ZWrite [_Write]
            Blend One [_Add]
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 3.0
            #pragma multi_compile_instancing
            #include "UnityCG.cginc"
            #include "StarseaMotion.hlsl"
            sampler2D _MainTex;
            half4 _VenueLighting;
            half _BroadcastLive, _Style, _Add;

            struct Input
            {
                float4 pos : POSITION;
                half4 color : COLOR;
                float2 uv : TEXCOORD0;
                float4 cue : TEXCOORD1;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };
            struct Output
            {
                float4 pos : SV_POSITION;
                float2 uv : TEXCOORD0;
                half3 rgb : TEXCOORD1;
                UNITY_VERTEX_OUTPUT_STEREO
            };
            Output vert(Input v)
            {
                UNITY_SETUP_INSTANCE_ID(v);
                Output o;
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                int style=(int)_Style;
                float3 local=v.pos.xyz;
                // Only the existing smoothed film illumination drives the extra light response.
                half3 light=max(_VenueLighting.rgb,0);
                float energy=saturate(dot(light,half3(.45,.9,.34)));
                float gain=StarseaMotion(local,v.uv,v.cue,_Time.y,energy,style);
                o.pos=UnityObjectToClipPos(float4(local,1));
                o.uv=float2(v.uv.x,1-v.uv.y);
                half3 base=GammaToLinearSpace(v.color.rgb);
                half3 tint=1+light*(style==2 || style==4 ? .62h : .32h);
                // Keep letterboxing black when the live surface is narrower or wider.
                if (style==6) tint=1-_BroadcastLive;
                o.rgb=base*tint*(gain*gain)*_VenueLighting.w;
                return o;
            }
            half4 frag(Output i):SV_Target
            {
                half4 tex=tex2D(_MainTex,i.uv);
                half a=tex.a;
                return half4(i.rgb*tex.rgb*(a*(.84h*a+.16h)),1-_Add);
            }
            ENDCG
        }
    }
}
