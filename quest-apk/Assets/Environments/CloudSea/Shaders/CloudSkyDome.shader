Shader "Cloud Sea/Sky And Clouds"
{
    Properties
    {
        [NoScaleOffset] _ShapeTex ("Billows (r height, gb slope, a mist)", 2D) = "gray" {}
        [NoScaleOffset] _DetailTex ("Detail (r height, gb slope, a cirrus)", 2D) = "gray" {}
        [HideInInspector] _SlopeScale ("Slope encoding", Vector) = (8, 8, 0, 0)
        [Header(Cloud sea)]
        _CloudTop ("Top (m)", Float) = -12
        _CloudBase ("Base (m)", Float) = -52
        _ShapeScale ("Billow size (m)", Float) = 900
        _DetailScale ("Detail size (m)", Float) = 160
        _DetailAmount ("Detail amount", Range(0, 1)) = 0.3
        _DetailReach ("Detail fade distance (m)", Float) = 500
        _Coverage ("Coverage", Range(0, 1)) = 0.45
        _Softness ("Edge softness (m)", Range(0.5, 20)) = 6
        _Density ("Density per metre", Range(0.02, 2)) = 0.3
        _Wind ("Wind m/s (xy billows, zw detail)", Vector) = (1.2, 0.35, 2.2, 0.7)
        _Haze ("Haze distance (m)", Float) = 1300
        [Header(Sun on clouds)]
        _SunWrap ("Wrap", Range(0, 1)) = 0.5
        _SelfShadow ("Self shadow", Range(0, 1)) = 0.75
        _SilverLining ("Silver lining", Range(0, 4)) = 1.6
        [Header(Near mist)]
        _MistHeight ("Height (m)", Float) = -6
        _MistScale ("Size (m)", Float) = 70
        _MistAmount ("Opacity", Range(0, 1)) = 0.4
        _MistReach ("Fade distance (m)", Float) = 140
        [Header(High cirrus)]
        _CirrusHeight ("Height (m)", Float) = 1800
        _CirrusScale ("Size (m)", Float) = 3200
        _CirrusAmount ("Amount", Range(0, 1)) = 0.65
        [Header(Distant peaks)]
        _PeakDistance ("Distance (m)", Float) = 4000
        _PeakColor ("Rock", Color) = (0.10, 0.08, 0.16, 1)
        _PeakHaze ("Haze", Range(0, 1)) = 0.5
        _Alpenglow ("Alpenglow", Range(0, 2)) = 0.8
        [Header(Film light)]
        _FilmReach ("Reach (m)", Float) = 40
        _FilmStrength ("Strength", Range(0, 10)) = 6
        _FilmLod ("Blur mip", Range(0, 8)) = 4.5
        _FilmHaze ("Glow around the screen", Range(0, 1)) = 0.25
    }
    SubShader
    {
        Tags { "Queue"="Geometry+25" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            Cull Off ZWrite Off
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "CloudCommon.cginc"

            // Height samples per ray. Only potential cloud hits need the detail texture.
            #define CLOUD_STEPS 8

            sampler2D _ShapeTex, _DetailTex;
            float4 _SlopeScale, _Wind;
            float _CloudTop, _CloudBase, _ShapeScale, _DetailScale, _DetailAmount, _DetailReach, _Coverage, _Haze, _Softness, _Density;
            float _SunWrap, _SelfShadow, _SilverLining;
            float _MistHeight, _MistScale, _MistAmount, _MistReach;
            float _CirrusHeight, _CirrusScale, _CirrusAmount;
            float _PeakDistance, _PeakHaze, _Alpenglow;
            half4 _PeakColor;
            float _FilmReach, _FilmStrength, _FilmLod, _FilmHaze;

            struct Vertex { float4 vertex : POSITION; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster { float4 pos : SV_POSITION; float3 view : TEXCOORD0; UNITY_VERTEX_OUTPUT_STEREO };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.view = mul(unity_ObjectToWorld, v.vertex).xyz - _WorldSpaceCameraPos;
                return o;
            }

            // Coverage bends the height curve instead of clipping it, so tops never go flat.
            float CoverageGamma() { return lerp(2.6, 0.45, _Coverage); }

            float2 Lods(float footprint)
            {
                return log2(max(1.0, footprint * 256.0 / float2(_ShapeScale, _DetailScale)));
            }

            float DetailAt(float t) { return _DetailAmount * exp(-t / _DetailReach); }

            float ShapeOnlyY(float2 xz, float lod)
            {
                float a = tex2Dlod(_ShapeTex, float4((xz + _Wind.xy * _CloudTime) / _ShapeScale, 0, lod)).r;
                return lerp(_CloudBase, _CloudTop, pow(max(lerp(a, 0.5, _DetailAmount), 1e-3), CoverageGamma()));
            }

            // Soft-edged cloud layer: each sample turns depth below the billow surface
            // into density, so edges thin out over _Softness metres instead of cutting.
            half3 CloudSea(float3 d, float3 eye, float pixel, half3 horizon)
            {
                float dy = max(-d.y, 1e-4);
                float tTop = (eye.y - _CloudTop) / dy;
                float tBot = (eye.y - _CloudBase) / dy;
                if (tTop / _Haze > 5.3) return horizon;
                float k = pixel * rsqrt(dy);
                float stepT = (tBot - tTop) / CLOUD_STEPS;
                float span = _CloudTop - _CloudBase;
                float gamma = CoverageGamma();
                float3 L = _CloudSunDir.xyz;
                float phase = pow(saturate(dot(d, L)), 5);

                half3 sunAcc = 0, ambAcc = 0;
                float T = 1, weight = 0, tSum = 0;
                [loop] for (int s = 0; s < CLOUD_STEPS; s++)
                {
                    float t = tTop + stepT * (s + 0.5);
                    float3 p = eye + d * t;
                    float detail = DetailAt(t);
                    float2 lods = Lods(t * k);
                    float4 a = tex2Dlod(_ShapeTex, float4((p.xz + _Wind.xy * _CloudTime) / _ShapeScale, 0, lods.x));
                    // Even a white detail texel cannot raise this sample into the cloud.
                    // For gamma >= 1, pow(h, gamma) <= h throughout [0,1].
                    float upper = max(lerp(a.r, 1.0, detail), 1e-3);
                    UNITY_BRANCH if (gamma >= 1 && lerp(_CloudBase, _CloudTop, upper) + 0.001 < p.y) continue;
                    float4 b = tex2Dlod(_DetailTex, float4((p.xz + _Wind.zw * _CloudTime) / _DetailScale, 0, lods.y));
                    float h = max(lerp(a.r, b.r, detail), 1e-3);
                    float y = lerp(_CloudBase, _CloudTop, pow(h, gamma));
                    if (y <= p.y) continue;
                    float2 gh = lerp((a.gb * 2 - 1) * (_SlopeScale.x / _ShapeScale), (b.gb * 2 - 1) * (_SlopeScale.y / _DetailScale), detail);
                    float2 g = gh * (span * gamma * pow(h, gamma - 1));
                    float inside = (y - p.y) * rsqrt(1 + dot(g, g));
                    float density = saturate(inside / _Softness);
                    if (density <= 0) continue;
                    float alpha = 1 - exp(-density * stepT * _Density);
                    float3 n = normalize(float3(-g.x, 1, -g.y));
                    float hN = saturate((p.y - _CloudBase) / span);
                    float wrap = saturate((dot(n, L) + _SunWrap) / (1 + _SunWrap));
                    float lit = wrap * (0.8 + 0.35 * hN * hN) * exp(-max(inside, 0) / (_Softness * 3));
                    float rim = pow(1 - saturate(dot(n, -d)), 3);
                    float lining = _SilverLining * phase * (rim + (1 - density) * 0.8);
                    half3 ambient = _CloudShade.rgb * (lerp(0.22, 1.0, pow(hN, 0.7)) * (0.75 + 0.25 * n.y)) + _CloudZenith.rgb * (0.25 * n.y);
                    float w = T * alpha;
                    sunAcc += _CloudSunColor.rgb * ((lit + lining) * w);
                    ambAcc += ambient * w;
                    tSum += t * w;
                    weight += w;
                    T *= 1 - alpha;
                    if (T < 0.03) break;
                }

                float tRep = weight > 1e-4 ? tSum / weight : tBot;
                float3 pRep = eye + d * tRep;
                float lh = max(length(L.xz), 1e-3);
                float2 toSun = L.xz / lh;
                float rise = L.y / lh;
                float lod = Lods(tRep * k).x;
                float yRep = pRep.y + _Softness * 0.5;
                float shadow = 1;
                shadow *= saturate(1 - (ShapeOnlyY(pRep.xz + toSun * (_ShapeScale * 0.06), lod + 0.5) - (yRep + rise * _ShapeScale * 0.06)) / (span * 0.2));
                shadow *= saturate(1 - (ShapeOnlyY(pRep.xz + toSun * (_ShapeScale * 0.2), lod + 1.0) - (yRep + rise * _ShapeScale * 0.2)) / (span * 0.2));
                shadow = lerp(1, shadow, _SelfShadow) * smoothstep(-0.04, 0.03, L.y);

                half3 col = (sunAcc * shadow + ambAcc)*ABPHouseLight(.035h) + CloudFilmLight(pRep, float3(0, 1, 0), _FilmReach, _FilmLod) * (_FilmStrength * weight);
                col += _CloudShade.rgb * (0.45 * T)*ABPHouseLight(.035h);
                col = lerp(col, horizon, 1 - exp(-tRep / _Haze));

                if (eye.y > _MistHeight)
                {
                    float tm = (eye.y - _MistHeight) / dy;
                    if (tm < tRep)
                    {
                        float2 mp = eye.xz + d.xz * tm;
                        float mlod = log2(max(1.0, tm * k * 256.0 / _MistScale));
                        float m = tex2Dlod(_ShapeTex, float4((mp + _Wind.zw * (_CloudTime * 1.5)) / _MistScale + 0.37, 0, mlod)).a;
                        half mist = smoothstep(0.5, 0.85, m) * _MistAmount * exp(-tm / _MistReach);
                        UNITY_BRANCH if (mist > 0)
                        {
                            half3 mc = (_CloudShade.rgb * 0.9 + _CloudSunColor.rgb * 0.3)*ABPHouseLight(.035h)
                                     + CloudFilmLight(float3(mp.x, _MistHeight, mp.y), float3(0, 1, 0), _FilmReach, _FilmLod) * (_FilmStrength * 1.3);
                            col = lerp(col, lerp(mc, horizon, 1 - exp(-tm / _Haze)), mist);
                        }
                    }
                }
                return col;
            }
            half3 UpperSky(float3 d, float3 eye, float pixel)
            {
                half3 c = CloudSkyGradient(d);
                half amount = 0;
                UNITY_BRANCH if (d.y > 0.015 && d.y < 0.95)
                {
                    float t = (_CirrusHeight - eye.y) / max(d.y, 0.01);
                    float2 p = eye.xz + d.xz * t + _Wind.xy * (_CloudTime * 4.0);
                    float lod = log2(max(1.0, t * pixel * rsqrt(max(d.y, 0.02)) * 256.0 / _CirrusScale));
                    float s = tex2Dlod(_DetailTex, float4(p / _CirrusScale, 0, lod)).a;
                    amount = smoothstep(0.48, 0.82, s) * _CirrusAmount * smoothstep(0.015, 0.14, d.y) * (1 - smoothstep(0.55, 0.95, d.y));
                    float toward = CloudTowardSun(d);
                    half3 lit = lerp(_CloudHorizonAway.rgb * 1.15, _CloudSunColor.rgb * 0.85, toward * toward) + CloudSunGlow(d) * 0.6;
                    c = lerp(c, lit, amount);
                }
                float angle = sqrt(max(2.0 * (1.0 - dot(d, _CloudSunDir.xyz)), 0.0));
                half disc = 1 - smoothstep(0.0115 - pixel, 0.0115 + pixel, angle);
                c += _CloudSunColor.rgb * (5.0 * disc * (1 - amount * 0.6));
                return c;
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float3 d = normalize(i.view);
                float3 eye = _WorldSpaceCameraPos;
                float pixel = max(length(fwidth(d)), 1e-4);
                float el = asin(clamp(d.y, -1, 1));
                float aa = max(fwidth(el), 1e-4);
                float base = -atan((eye.y - _CloudTop) / _PeakDistance);
                // Highest peak (0.095 rad) plus 0.0077 rad of ridge detail and the AA fringe.
                bool inRidge = el > base - 0.002 && el < 0.103 + aa;
                half3 horizon = 0;
                UNITY_BRANCH if (d.y < 0 || inRidge)
                    horizon = CloudHorizonColor(d)*ABPHouseLight(.035h);
                half3 c;
                UNITY_BRANCH if (d.y >= 0)
                    c = UpperSky(d, eye, pixel)*ABPHouseLight(.035h);
                else
                    c = CloudSea(d, eye, pixel, horizon);

                UNITY_BRANCH if (inRidge)
                {
                    float az = atan2(d.x, d.z);
                    // CloudPeakElevation leaves a gap between -0.68 and 0.53 radians.
                    float top = -1;
                    UNITY_BRANCH if (az < -0.67 || az > 0.52) top = CloudPeakElevation(az);
                    half peak = (1 - smoothstep(top - aa, top + aa, el)) * smoothstep(base - 0.002, base + 0.008, el);
                    if (peak > 0)
                    {
                        float rel = saturate((el - base) / max(top - base, 1e-4));
                        float away = 1 - CloudTowardSun(d);
                        half3 rock = (_PeakColor.rgb + _CloudHorizonAway.rgb * (_Alpenglow * away * smoothstep(0.35, 1.0, rel)))*ABPHouseLight(.035h);
                        rock = lerp(rock, horizon, _PeakHaze * (1 - 0.6 * rel));
                        c = lerp(c, rock, peak);
                    }
                }

                float3 panel = _CloudScreenCenter.xyz - eye;
                UNITY_BRANCH if (_CloudScreenCenter.w > 0.5 && dot(d, panel) > 0 && (!ABPFilmActive() || _ABPFilmFront.w != 0))
                {
                    float range = max(length(panel),.001);
                    half3 haze = ABPFilmActive()
                        ? ABPFilmSample(ABPFilmCoords(eye+d*range).xy, 2.1) * (.60h*ABPHouseLight(.32h)*_CloudScreenParams.x)
                        : CloudFilmAverage();
                    c += haze * (_FilmHaze * pow(saturate(dot(d, panel/range)), 6.0));
                }
                return half4(c, 1);
            }
            ENDCG
        }
    }
}
