Shader "Mist Meadow Wheat/Morning Sky Dome"
{
    Properties
    {
        _CloudCoverage ("Cloud fullness", Range(0, 1)) = 0.56
        _CloudSpeed ("Cloud drift speed", Range(0, 2)) = 0.65
        _MountainVisibility ("Distant hills visibility", Range(0, 1)) = 0.90
    }
    SubShader
    {
        Tags { "Queue"="Geometry+25" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            Cull Front
            ZWrite Off
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "WheatAtmosphere.cginc"

            half _CloudCoverage, _CloudSpeed, _MountainVisibility;

            struct Vertex
            {
                float4 vertex : POSITION;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct Raster
            {
                float4 pos : SV_POSITION;
                float3 ray : TEXCOORD0;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.ray = v.vertex.xyz - WheatLocalEye();
                return o;
            }

            // Layered organic distant mountain ranges (BotW Hyrule peaks + gentle misty foothills).
            float FarRidgeElevation(float az)
            {
                float base = 0.056
                           + 0.024 * sin(az * 2.0 + 0.6)
                           + 0.016 * sin(az * 3.0 - 1.3)
                           + 0.011 * sin(az * 5.0 + 2.0)
                           + 0.007 * sin(az * 8.0 - 0.5)
                           + 0.004 * sin(az * 13.0 + 1.4)
                           + 0.002 * sin(az * 23.0 - 0.8);
                // Add a few gentle iconic peaks using smooth abs-ridge shaping
                float peak = pow(abs(sin(az * 2.0 - 0.4)), 2.4) * 0.024;
                return base + peak;
            }

            float NearRidgeElevation(float az)
            {
                return 0.036
                     + 0.016 * sin(az * 2.0 - 1.8)
                     + 0.011 * sin(az * 4.0 + 0.9)
                     + 0.007 * sin(az * 7.0 - 0.3)
                     + 0.004 * sin(az * 12.0 + 2.2)
                     + 0.002 * sin(az * 21.0 - 1.1);
            }

            float CloudFbm(float2 p)
            {
                float v = 0.0;
                float a = 0.52;
                float2x2 rot = float2x2(0.80, -0.60, 0.60, 0.80);
                [unroll] for (int k = 0; k < 5; k++)
                {
                    v += a * WheatNoise2D(p);
                    p = mul(rot, p) * 2.03 + float2(7.1, 3.4);
                    a *= 0.49;
                }
                return v;
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float3 dir = normalize(i.ray);
                float3 sunDir = WheatSunDir();
                float sunDot = saturate(dot(dir, sunDir));
                half3 sky = WheatSkyColor(dir);

                // Realistic, tasteful morning sun core + soft bloom halo (no giant white orb).
                half sunCore = smoothstep(0.99950, 0.99985, sunDot);
                half sunHalo = pow(sunDot, 42.0h) * 0.42h + pow(sunDot, 9.0h) * 0.14h;
                sky += WheatSRGB(1.00h, 0.95h, 0.80h) * (sunHalo + sunCore * 1.15h);

                // Fluffy Ghibli / BotW cumulus clouds with crisp sunlit billows and cool-blue undersides.
                if (dir.y > 0.01)
                {
                    float t = WheatNow() * 0.016 * _CloudSpeed;
                    float2 windDir = WheatWindDir();
                    float2 cloudUV = dir.xz / (dir.y + 0.22) * 1.05 - windDir * t;

                    // Slight domain warp gives clouds natural billowing tops
                    float2 warp = float2(
                        WheatNoise2D(cloudUV * 0.7 + float2(1.4, 2.8)) - 0.5,
                        WheatNoise2D(cloudUV * 0.7 + float2(-3.2, 5.1)) - 0.5
                    ) * 0.35;
                    float cBase = CloudFbm(cloudUV + warp);
                    float cTowardSun = CloudFbm(cloudUV + warp + sunDir.xz * 0.10);
                    float cDetail = WheatNoise2D(cloudUV * 4.2 - windDir * t * 1.4);

                    float threshold = lerp(0.68, 0.38, _CloudCoverage);
                    float cloudShape = smoothstep(threshold, threshold + 0.16, cBase + (cDetail - 0.5) * 0.08);
                    cloudShape *= smoothstep(0.015, 0.15, dir.y) * (1.0 - smoothstep(0.84, 0.99, dir.y) * 0.3);

                    half litEdge = saturate((cBase - cTowardSun) * 3.6h + 0.56h);
                    half3 cloudShadow = WheatSRGB(0.58h, 0.72h, 0.85h);
                    half3 cloudBright = lerp(WheatSRGB(0.98h, 0.98h, 0.96h), WheatSRGB(1.00h, 0.94h, 0.82h), pow(sunDot, 2.2h) * 0.60h + 0.15h);
                    half3 cloudCol = lerp(cloudShadow, cloudBright, litEdge);
                    // Silver lining near the sun
                    cloudCol += WheatSRGB(1.00h, 0.96h, 0.84h) * (pow(sunDot, 8.0h) * (1.0h - cloudShape * 0.45h) * 0.32h);

                    sky = lerp(sky, cloudCol, cloudShape * 0.92h);
                }

                // Distant hazy layered mountain ranges with valley mist fading from below.
                float az = atan2(dir.x, dir.z);
                float el = asin(clamp(dir.y, -1.0, 1.0));
                float px = max(fwidth(el), 0.0010);

                float farH = FarRidgeElevation(az);
                float farMask = (1.0 - smoothstep(farH - px * 1.5, farH + px * 1.5, el)) * _MountainVisibility;
                if (farMask > 0.001)
                {
                    float belowRidge = saturate((farH - el) * 16.0);
                    float valleyShade = WheatNoise2D(float2(az * 7.5, el * 26.0));
                    half3 farTop = WheatSRGB(0.49h, 0.64h, 0.76h) * (0.92h + 0.14h * valleyShade);
                    half3 farMistBase = WheatSRGB(0.79h, 0.86h, 0.86h);
                    half3 farCol = lerp(farTop, farMistBase, smoothstep(0.0, 0.88, belowRidge));
                    farCol = lerp(farCol, WheatSRGB(0.91h, 0.90h, 0.81h), pow(sunDot, 3.0h) * 0.38h);
                    sky = lerp(sky, farCol, farMask * 0.88h);
                }

                float nearH = NearRidgeElevation(az);
                float nearMask = (1.0 - smoothstep(nearH - px * 1.5, nearH + px * 1.5, el)) * _MountainVisibility;
                if (nearMask > 0.001)
                {
                    float belowRidge = saturate((nearH - el) * 20.0);
                    float hillDetail = WheatNoise2D(float2(az * 11.0 + 3.0, el * 32.0));
                    half3 nearTop = WheatSRGB(0.38h, 0.56h, 0.54h) * (0.90h + 0.16h * hillDetail);
                    half3 nearMistBase = WheatSRGB(0.74h, 0.82h, 0.79h);
                    half3 nearCol = lerp(nearTop, nearMistBase, smoothstep(0.0, 0.92, belowRidge));
                    nearCol = lerp(nearCol, WheatSRGB(0.87h, 0.87h, 0.75h), pow(sunDot, 2.5h) * 0.30h);
                    sky = lerp(sky, nearCol, nearMask * 0.90h);
                }

                half below = 1.0h - smoothstep(-0.02, 0.032, el);
                half3 horizonHaze = WheatSkyColor(normalize(float3(dir.x, 0.02, dir.z)));
                sky = lerp(sky, horizonHaze, below * 0.50h);

                float3 worldDir = normalize(mul((float3x3)unity_ObjectToWorld, dir));
                half3 skyOut = WheatApplyRuntimeAtmosphere(WheatToneMap(sky)) + WheatFilmSkyGlow(worldDir);
                return half4(WheatSoftClamp(skyOut), 1.0h);
            }
            ENDCG
        }
    }
}
