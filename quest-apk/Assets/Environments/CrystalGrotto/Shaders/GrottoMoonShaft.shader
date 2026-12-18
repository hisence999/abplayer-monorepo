Shader "Crystal Grotto/Moon Shaft"
{
    Properties
    {
        [NoScaleOffset] _NoiseTex ("Noise", 2D) = "gray" {}
        [HDR] _Color ("Colour", Color) = (0.45, 0.55, 0.85, 1)
        _Strength ("Strength", Range(0, 1)) = 0.25
    }
    SubShader
    {
        Tags { "Queue"="AlphaTest+210" "RenderType"="Transparent" "IgnoreProjector"="True" }
        Pass
        {
            Blend One One
            ZWrite Off
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "GrottoCommon.cginc"

            sampler2D _NoiseTex;
            half4 _Color;
            half _Strength;

            // uv: x around the shaft, y from the roof (0) to the floor (1).
            struct Vertex { float4 vertex : POSITION; float3 normal : NORMAL; float4 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster { float4 pos : SV_POSITION; float3 world : TEXCOORD0; float3 normal : TEXCOORD1; float2 uv : TEXCOORD2; UNITY_VERTEX_OUTPUT_STEREO };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.world = mul(unity_ObjectToWorld, v.vertex).xyz;
                o.normal = UnityObjectToWorldNormal(v.normal);
                o.uv = v.uv.xy;
                return o;
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float3 V = normalize(_WorldSpaceCameraPos - i.world);
                // Only the front faces are drawn; facing the viewer means looking through the thick middle.
                half thick = saturate(dot(normalize(i.normal), V));
                thick *= thick;
                half ends = smoothstep(0.0h, 0.12h, i.uv.y) * smoothstep(1.0h, 0.55h, i.uv.y);
                half dust = tex2D(_NoiseTex, float2(i.uv.x * 3.0, i.world.y * 0.12 - _GrottoTime * 0.015)).r;
                half3 c = _Color.rgb * (_Strength * _GrottoMoon.w * thick * ends * (0.5h + dust));
                return half4(c * (1 - _GrottoBake), 1);
            }
            ENDCG
        }
    }
}
