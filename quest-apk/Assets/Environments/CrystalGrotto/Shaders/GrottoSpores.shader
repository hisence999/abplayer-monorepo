Shader "Crystal Grotto/Spores"
{
    Properties
    {
        [HDR] _Color ("Colour", Color) = (0.6, 1.0, 0.9, 1)
        _Size ("Size (m)", Range(0.005, 0.08)) = 0.018
        _Rise ("Rise speed (m/s)", Range(0, 0.5)) = 0.07
        _Band ("Rise height (m)", Range(1, 10)) = 4.5
        _Brightness ("Brightness", Range(0, 4)) = 1.2
    }
    SubShader
    {
        // Small additive specks; the mesh keeps them out of the line of sight to the screen.
        Tags { "Queue"="AlphaTest+200" "RenderType"="Transparent" "IgnoreProjector"="True" }
        Pass
        {
            Blend One One
            ZWrite Off
            Cull Off
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "GrottoCommon.cginc"

            half4 _Color;
            float _Size, _Rise, _Band, _Brightness;

            // vertex: spawn point. uv: xy corner (-1..1), z phase, w size scale. color: tint.
            struct Vertex { float4 vertex : POSITION; half4 color : COLOR; float4 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster { float4 pos : SV_POSITION; half3 color : TEXCOORD0; half2 corner : TEXCOORD1; UNITY_VERTEX_OUTPUT_STEREO };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                float t = _GrottoTime;
                float phase = v.uv.z;
                float life = frac(t * _Rise / _Band + phase);
                float3 c = v.vertex.xyz;
                c.y += life * _Band;
                c.x += sin(t * 0.31 + phase * 37.0) * 0.35;
                c.z += cos(t * 0.27 + phase * 53.0) * 0.35;
                float3 world = mul(unity_ObjectToWorld, float4(c, 1)).xyz;
                float3 viewPos = mul(UNITY_MATRIX_V, float4(world, 1)).xyz;
                float depth = -viewPos.z;
                // Never smaller than about two pixels, dimmed to keep the same energy.
                float size = _Size * v.uv.w;
                float shown = max(size, depth * 0.002);
                half fade = sin(life * 3.14159) * saturate((depth - 0.4) * 2.0) * saturate(2.0 - depth / 10.0);
                viewPos.xy += v.uv.xy * shown;
                o.pos = mul(UNITY_MATRIX_P, float4(viewPos, 1));
                half blink = 0.65h + 0.35h * sin(t * (1.3 + phase * 4.0) + phase * 90.0);
                o.color = GrottoTint(v.color.rgb * _Color.rgb, world) * (_Brightness * fade * blink * GrottoGlowLevel(phase, GrottoWave(world)) * (size * size / (shown * shown)));
                o.corner = v.uv.xy;
                return o;
            }

            half4 frag(Raster i) : SV_Target
            {
                half r2 = dot(i.corner, i.corner);
                half a = saturate(1 - r2);
                return half4(i.color * (a * a), 1);
            }
            ENDCG
        }
    }
}
