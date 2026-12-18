Shader "Crystal Grotto/Coral"
{
    Properties
    {
        _Stem ("Stem", Color) = (0.30, 0.22, 0.36, 1)
        _Glow ("Tip glow", Range(0, 6)) = 1.0
        _Bulb ("Bulb glow", Range(0, 6)) = 0.6
        _Sway ("Sway (m)", Range(0, 0.2)) = 0.05
        _SwaySpeed ("Sway speed", Range(0, 3)) = 0.9
    }
    SubShader
    {
        Tags { "Queue"="Geometry+1" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "GrottoCommon.cginc"

            half4 _Stem;
            half _Glow, _Bulb;
            float _Sway, _SwaySpeed;

            // color: rgb tint, a cluster phase. uv: x height along the tube, y tube seed, z 1 on the tip bulb.
            struct Vertex { float4 vertex : POSITION; float3 normal : NORMAL; half4 color : COLOR; float4 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster
            {
                float4 pos : SV_POSITION;
                float3 view : TEXCOORD0;
                float3 normal : TEXCOORD1;
                half4 tint : TEXCOORD2;
                half2 uv : TEXCOORD3;
                half4 fog : TEXCOORD4;
                half3 stem : TEXCOORD5;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                float3 world = mul(unity_ObjectToWorld, v.vertex).xyz;
                // Tubes bend from the root, as if a slow current moves through the cave.
                float bend = v.uv.x * v.uv.x * _Sway * (1 - _GrottoBake);
                float t = _GrottoTime * _SwaySpeed + v.uv.y * 6.2831853;
                world.xz += float2(sin(t + world.x * 0.7), cos(t * 0.83 + world.z * 0.6)) * bend;
                o.pos = mul(UNITY_MATRIX_VP, float4(world, 1));
                o.view = _WorldSpaceCameraPos - world;
                o.normal = UnityObjectToWorldNormal(v.normal);
                half wave = GrottoWave(world);
                o.tint = half4(GrottoTint(v.color.rgb, world), GrottoGlowLevel(v.color.a, wave));
                o.fog = GrottoFog(world, wave);
                o.stem = _Stem.rgb * (GrottoFilmIrradiance(world, o.normal) + 0.02h);
                o.uv = half2(v.uv.x, v.uv.z);
                return o;
            }

            half4 frag(Raster i) : SV_Target
            {
                half ndv = saturate(dot(normalize(i.normal), normalize(i.view)));
                half h = i.uv.x;
                half3 tint = i.tint.rgb;
                half glow = _Glow * h * h + pow(1 - ndv, 3) * 0.3h * (0.2h + h);
                half3 c = i.stem + (tint * tint * glow + tint * (_Bulb * i.uv.y)) * i.tint.a;
                return GrottoOutput(c, i.fog);
            }
            ENDCG
        }
    }
}
