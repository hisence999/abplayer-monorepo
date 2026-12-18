Shader "Mist Meadow Wheat/Meadow Terrain"
{
    Properties
    {
        _GoldenMix ("Wheat gold mix (0=lush, 1=golden)", Range(0, 1)) = 0.22
        _WaveHighlight ("Distant wave contrast", Range(0, 1.5)) = 0.85
        _Exposure ("Ground brightness", Range(0.5, 1.6)) = 1.02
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
            #include "WheatAtmosphere.cginc"

            half _GoldenMix, _WaveHighlight, _Exposure;

            struct Vertex
            {
                float4 vertex : POSITION;
                float3 normal : NORMAL;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct Raster
            {
                float4 pos    : SV_POSITION;
                float3 local  : TEXCOORD0;
                float3 normal : TEXCOORD1;
                half4  air    : TEXCOORD2;
                half   canopy : TEXCOORD3;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);

                o.pos = UnityObjectToClipPos(v.vertex);
                o.local = v.vertex.xyz;
                o.normal = normalize(v.normal);
                o.air = WheatAirAt(v.vertex.xyz);

                float dist = length(v.vertex.xz - WheatLocalEye().xz);
                // Transition from rich grass-root shadow near the feet into the sunlit rolling grass canopy beyond 28m.
                o.canopy = smoothstep(18.0, 62.0, dist);
                return o;
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float2 xz = i.local.xz;
                float2 macroPatch = WheatMacroField(xz);
                half golden = saturate(_GoldenMix + _WheatGoldenMix);

                half3 rootCol, midCol, tipCol, crestCol;
                WheatPalette(macroPatch, golden, rootCol, midCol, tipCol, crestCol);

                // Near ground: soft sunlit moss/turf tone matching the blade roots so gaps never read as black voids.
                float turfA = WheatNoise2D(xz * 2.2);
                float turfB = WheatNoise2D(xz * 7.8 + 13.7);
                half turfVar = 0.84h + 0.22h * turfA + 0.12h * turfB;
                half3 nearGround = lerp(rootCol, midCol, 0.28h) * turfVar * 0.68h;

                // Distant hill canopy: layered painterly wind-streaked grass texture + matching traveling wind waves.
                float3 wind = WheatWindField(xz);
                float gust = wind.x;

                float2 dir = WheatWindDir();
                float2 perp = float2(-dir.y, dir.x);
                float2 windSpace = float2(dot(xz, dir), dot(xz, perp));

                // Anisotropic grass-tuft brush strokes so distant hills look richly tufted rather than smooth plastic.
                float tuftLarge = WheatFbm2(windSpace * float2(0.11, 0.24) + float2(4.1, -2.3));
                float tuftFine  = WheatNoise2D(windSpace * float2(0.42, 1.15) + float2(-7.2, 3.8));
                float tuftGrain = WheatNoise2D(xz * 1.45);
                half canopyTex  = 0.76h + 0.24h * tuftLarge + 0.16h * tuftFine + 0.08h * tuftGrain;

                half3 farCanopy = lerp(rootCol, midCol, 0.58h + 0.22h * tuftLarge);
                farCanopy = lerp(farCanopy, tipCol, saturate(0.28h + 0.34h * tuftFine + 0.18h * macroPatch.x));
                farCanopy = lerp(farCanopy, crestCol, saturate(gust * _WaveHighlight * 0.54h));
                farCanopy *= canopyTex * lerp(0.80h, 1.14h, gust);

                half3 albedo = lerp(nearGround, farCanopy, i.canopy);

                // Match blade lighting exactly.
                float3 N = normalize(i.normal);
                float3 sunDir = WheatSunDir();
                half ndl = saturate(dot(N, sunDir) * 0.58h + 0.42h);
                half3 sunLight = WheatSRGB(1.00h, 0.95h, 0.82h) * (0.44h + 0.68h * ndl);
                half3 skyLight = WheatSRGB(0.56h, 0.76h, 0.90h) * (0.34h + 0.20h * saturate(N.y * 0.5h + 0.5h));

                float3 viewDir = normalize(WheatLocalEye() - i.local);
                half backGlow = pow(saturate(dot(-viewDir, sunDir) * 0.72h + 0.28h), 2.5h);
                half3 waveGlow = WheatSRGB(0.96h, 0.91h, 0.46h) * (gust * i.canopy * (0.06h + 0.16h * backGlow) * _WaveHighlight);

                half3 lit = (albedo * (sunLight + skyLight) + waveGlow) * _Exposure;
                if (_WheatScreenTint.a > 0.001)
                {
                    lit = lerp(lit, lit * (0.72h + _WheatScreenTint.rgb * 0.55h), _WheatScreenTint.a * 0.4h);
                }

                half3 blended = lerp(i.air.rgb, lit, i.air.a);
                float3 worldPos = mul(unity_ObjectToWorld, float4(i.local, 1.0)).xyz;
                half3 baseOut = WheatApplyRuntimeAtmosphere(WheatToneMap(blended));
                half3 screenGround = WheatFilmGroundLight(worldPos, albedo) * i.air.a;
                half3 screenMist = WheatFilmMistLight(worldPos, normalize(worldPos - _WorldSpaceCameraPos)) * (1.0h - i.air.a) * 0.60h;
                return half4(WheatSoftClamp(baseOut + screenGround + screenMist), 1.0h);
            }
            ENDCG
        }
    }
}
