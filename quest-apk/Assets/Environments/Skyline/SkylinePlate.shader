Shader "ABPlayer/SkylinePlate"
{
    Properties
    {
        _MainTex ("Photographic layer", 2D) = "white" {}
        _Drift ("Lateral, vertical, light response",Vector) = (0,0,0,0)
        _Tint ("Atmospheric tint",Color) = (1,1,1,1)
        _SkyMotion ("Sky drift, exposure and visibility",Vector) = (0,0,1,1)
        _HouseLights ("Lamps, glass, ambient, film",Vector) = (1,1,1,0)
        _VenueLighting ("Film tint and exposure",Vector) = (0,0,0,1)
    }
    SubShader
    {
        Tags { "Queue"="Transparent-450" "RenderType"="Transparent" "DisableBatching"="True" }
        Pass
        {
            ZWrite Off
            Cull Off
            Blend One OneMinusSrcAlpha
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "UnityCG.cginc"
            sampler2D _MainTex;
            float4 _Drift, _SkyMotion;
            half4 _HouseLights, _VenueLighting, _Tint;
            struct Input
            {
                float4 pos : POSITION;
                float2 uv : TEXCOORD0;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };
            struct Output
            {
                float4 pos : SV_POSITION;
                float2 uv : TEXCOORD0;
                half4 tint : TEXCOORD1;
                UNITY_VERTEX_OUTPUT_STEREO
            };
            Output vert(Input i)
            {
                UNITY_SETUP_INSTANCE_ID(i);
                Output o;
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                i.pos.xy += _Drift.xy * _SkyMotion.xy;
                o.pos = UnityObjectToClipPos(i.pos);
                o.uv = i.uv;
                o.tint = _Tint;
                o.tint.rgb *= _VenueLighting.w * _HouseLights.y * lerp(1,_SkyMotion.z,_Drift.z);
                o.tint.a *= (1-_HouseLights.w)*_SkyMotion.w;
                return o;
            }
            half4 frag(Output i) : SV_Target
            {
                half4 c=tex2D(_MainTex,i.uv)*i.tint;
                return half4(c.rgb*c.a,c.a);
            }
            ENDCG
        }
    }
}
