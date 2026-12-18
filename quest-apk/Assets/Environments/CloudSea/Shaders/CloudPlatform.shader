Shader "Cloud Sea/Platform"
{
    Properties
    {
        [NoScaleOffset] _ShapeTex ("Noise (a: stone mottling)", 2D) = "gray" {}
        _PlatformRadius ("Platform radius (m)", Float) = 2
        _StoneColor ("Stone", Color) = (0.86, 0.84, 0.82, 1)
        _RockColor ("Underside rock", Color) = (0.30, 0.26, 0.30, 1)
        _Polish ("Polish", Range(0, 1)) = 0.6
        _Inlay ("Inlay rings", Range(0, 1)) = 0.5
        [HDR] _RimColor ("Rim light", Color) = (1.0, 0.72, 0.5, 1)
        _RimFilm ("Rim follows film", Range(0, 1)) = 0.7
    }
    SubShader
    {
        Tags { "Queue"="Geometry" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "CloudCommon.cginc"

            sampler2D _ShapeTex;
            float _PlatformRadius, _Polish, _Inlay, _RimFilm;
            half4 _StoneColor, _RockColor, _RimColor;

            struct Vertex { float4 vertex : POSITION; float3 normal : NORMAL; half4 color : COLOR; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster
            {
                float4 pos : SV_POSITION;
                float3 world : TEXCOORD0;
                float3 normal : TEXCOORD1;
                float3 local : TEXCOORD2;
                half tag : TEXCOORD3;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.world = mul(unity_ObjectToWorld, v.vertex).xyz;
                o.normal = UnityObjectToWorldNormal(v.normal);
                o.local = v.vertex.xyz;
                o.tag = v.color.r;
                return o;
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float3 n = normalize(i.normal);
                float3 v = normalize(_WorldSpaceCameraPos - i.world);
                float3 L = _CloudSunDir.xyz;
                half house = ABPHouseLight(.035h);
                half linked = _CloudScreenCenter.w > 0.5 ? 1 : 0;

                if (i.tag > 0.25 && i.tag < 0.75)
                {
                    half3 film = ABPFilmActive() ? ABPFilmSpill(i.world) * _CloudScreenParams.x : CloudFilmAverage();
                    half3 rim = lerp(_RimColor.rgb*house, film * 2.2 + _RimColor.rgb*house * 0.15, _RimFilm * linked);
                    return half4(rim, 1);
                }

                if (i.tag >= 0.75)
                {
                    float wrap = saturate((dot(n, L) + 0.3) / 1.3);
                    float below = saturate(-n.y);
                    half3 light = _CloudSunColor.rgb * (wrap * 0.8) + _CloudShade.rgb * (0.35 + 0.65 * below) + _CloudSunColor.rgb * (0.12 * below);
                    half3 rock = _RockColor.rgb * light * house + CloudFilmIrradiance(i.world, n) * _RockColor.rgb;
                    float depth = saturate(-i.local.y / 2.4);
                    return half4(lerp(rock, _CloudShade.rgb * 0.7 * house, depth * depth * 0.5), 1);
                }

                float r = length(i.local.xz);
                half mottle = tex2D(_ShapeTex, i.world.xz * 0.12).a;
                half veins = tex2D(_ShapeTex, i.world.xz * 0.045 + 0.3).a;
                half3 albedo = _StoneColor.rgb * (0.82 + 0.4 * (mottle - 0.5)) * (1 - 0.35 * smoothstep(0.62, 0.7, veins) * (1 - smoothstep(0.7, 0.78, veins)));
                float groove = max(1 - smoothstep(0.0, 0.012, abs(r - 0.95)), 1 - smoothstep(0.0, 0.012, abs(r - (_PlatformRadius - 0.22))));
                albedo *= 1 - groove * _Inlay * 0.55;
                half3 ambient = _CloudZenith.rgb * 0.7 + _CloudHorizonAway.rgb * 0.45 + _CloudHorizonSun.rgb * 0.25;
                half3 light = (_CloudSunColor.rgb * saturate(dot(n, L) + 0.05) + ambient) * house + CloudFilmIrradiance(i.world, n);
                float3 rd = reflect(-v, n);
                half fresnel = 0.04 + 0.96 * pow(1 - saturate(dot(n, v)), 5);
                half3 col = albedo * light + CloudSkyGradient(rd) * (fresnel * _Polish * house);
                UNITY_BRANCH if (groove > 0 && linked > 0)
                {
                    half3 film = ABPFilmActive() ? ABPFilmSpill(i.world) * _CloudScreenParams.x : CloudFilmAverage();
                    col += film * (groove * _Inlay * 0.6 * linked);
                }
                return half4(col, 1);
            }
            ENDCG
        }
    }
}
