// Progress / completion prism glass frame for frosted uGUI cards and buttons (v2).
// Put it on an Image stretched _GlowPadding beyond the card on every side and
// keep _PanelSize equal to that Image's rect size. All pixel values are canvas units.
// Uses SharedOVROverlayCanvas-compatible straight-alpha blending:
//   Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
// Mirrors glsl/ProgressGlassFrame.frag.
Shader "ABPlayer/UI/ProgressGlassFrame"
{
    Properties
    {
        [PerRendererData] _MainTex ("Sprite Texture", 2D) = "white" {}
        _Color ("Tint", Color) = (1,1,1,1)

        [Header(Geometry)]
        _PanelSize ("Rect Size (glow padding included)", Vector) = (530, 320, 0, 0)
        _GlowPadding ("Glow Padding Pixels", Float) = 28
        _PanelCornerRadiusPixels ("Card Corner Radius Pixels", Float) = 18
        _PanelStrokeWidthPixels ("Base Bevel Width Pixels", Float) = 4.5
        _GlowWidthPixels ("Outer Glow Pixels", Float) = 16
        _InnerGlowPixels ("Inner Glass Bleed Pixels", Float) = 14

        [Header(Optical Glass Look)]
        _ColorBusy ("Busy Color", Color) = (0.18, 0.48, 1.0, 1)
        _ColorDone ("Done Color", Color) = (0.055, 0.855, 0.61, 1)
        _GlowLevel ("Glow Level", Range(0, 1.5)) = 1.05
        _TrackLevel ("Base Glass Rim Level", Range(0, 1)) = 0.20
        _ArcLevel ("Progress Arc Level", Range(0, 1)) = 0.82
        _HotCore ("Specular Glass Filament", Range(0, 1)) = 0.82
        _Prism ("Prism Dispersion", Range(0, 1)) = 0.85
        _RimShadow ("Light-Glass Contrast Groove", Range(0, 1)) = 0.45
        _CometCount ("Travelling Segments", Range(1, 4)) = 2
        _CometLength ("Segment Tail (laps)", Range(0.02, 0.5)) = 0.19
        _Speed ("Laps Per Second", Range(0, 1)) = 0.303
        _FillStrength ("Interior Fill (buttons)", Range(0, 1)) = 0
        _FillSoftPixels ("Fill Edge Softness Pixels", Float) = 12
        _Dither ("Dither", Range(0, 1)) = 1

        [Header(State)]
        _Intensity ("Intensity", Range(0, 1)) = 1
        _Activity ("Activity", Range(0, 1)) = 1
        _Progress ("Progress", Range(0, 1)) = 0
        _Complete ("Complete", Range(0, 1)) = 0

        _StencilComp ("Stencil Comparison", Float) = 8
        _Stencil ("Stencil ID", Float) = 0
        _StencilOp ("Stencil Operation", Float) = 0
        _StencilWriteMask ("Stencil Write Mask", Float) = 255
        _StencilReadMask ("Stencil Read Mask", Float) = 255
        _ColorMask ("Color Mask", Float) = 15
    }

    SubShader
    {
        Tags
        {
            "Queue"="Transparent"
            "IgnoreProjector"="True"
            "RenderType"="Transparent"
            "PreviewType"="Plane"
            "CanUseSpriteAtlas"="True"
        }

        Stencil
        {
            Ref [_Stencil]
            Comp [_StencilComp]
            Pass [_StencilOp]
            ReadMask [_StencilReadMask]
            WriteMask [_StencilWriteMask]
        }

        Cull Off
        Lighting Off
        ZWrite Off
        ZTest [unity_GUIZTestMode]
        // Matches RoundedFeatherRect and SharedOVROverlayCanvas straight-alpha capture contract.
        Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
        ColorMask [_ColorMask]

        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 3.0
            #pragma multi_compile_local _ UNITY_UI_CLIP_RECT
            #include "UnityCG.cginc"
            #include "UnityUI.cginc"

            struct appdata_t
            {
                float4 vertex   : POSITION;
                float4 color    : COLOR;
                float2 texcoord : TEXCOORD0;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct v2f
            {
                float4 vertex   : SV_POSITION;
                fixed4 color    : COLOR;
                float2 texcoord : TEXCOORD0;
                float4 worldPosition : TEXCOORD1;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            fixed4 _Color;
            float4 _ClipRect;
            float4 _PanelSize;
            float _GlowPadding, _PanelCornerRadiusPixels, _PanelStrokeWidthPixels, _GlowWidthPixels, _InnerGlowPixels;
            float4 _ColorBusy, _ColorDone;
            float _GlowLevel, _TrackLevel, _ArcLevel, _HotCore, _Prism, _RimShadow;
            float _CometCount, _CometLength, _Speed, _FillStrength, _FillSoftPixels, _Dither;
            float _Intensity, _Activity, _Progress, _Complete;

            v2f vert(appdata_t v)
            {
                v2f OUT;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(OUT);
                OUT.worldPosition = v.vertex;
                OUT.vertex = UnityObjectToClipPos(OUT.worldPosition);
                OUT.texcoord = v.texcoord;
                OUT.color = v.color * _Color;
                return OUT;
            }

            float PgNoise(float2 p)
            {
                return frac(52.9829189 * frac(dot(p, float2(0.06711056, 0.00583715))));
            }

            void OverLayer(inout float3 accRgb, inout float accA, float3 rgb, float a)
            {
                float ca = saturate(a);
                accRgb = saturate(rgb) * ca + accRgb * (1.0 - ca);
                accA = ca + accA * (1.0 - ca);
            }

            float3 HueShift(float3 col, float angle)
            {
                float c = cos(angle);
                float s = sin(angle);
                float3 k = float3(0.57735027, 0.57735027, 0.57735027);
                return saturate(col * c + cross(k, col) * s + k * dot(k, col) * (1.0 - c));
            }

            float3 PrismPalette(float3 baseTint, float energy, float uCoord, float cs, float prismAmt, float tSec)
            {
                float3 cool = HueShift(baseTint, lerp(-0.56, -0.34, cs));
                float3 deep = HueShift(baseTint, lerp(0.46, 0.26, cs));
                cool = lerp(cool, float3(1.0, 1.0, 1.0), 0.14);

                float wave = 0.5 + 0.5 * sin(6.2831853 * (uCoord * 2.0 - tSec * 0.22));
                float3 dispersed = lerp(deep, baseTint, smoothstep(0.05, 0.52, energy));
                dispersed = lerp(dispersed, cool, smoothstep(0.38, 0.95, energy) * 0.80 + wave * 0.16 * (1.0 - cs));
                return lerp(baseTint, dispersed, saturate(prismAmt));
            }

            float4 frag(v2f IN) : SV_Target
            {
                float2 rect = max(_PanelSize.xy, float2(2.0, 2.0));
                float2 p = (IN.texcoord - 0.5) * rect;
                float2 b = max(rect * 0.5 - _GlowPadding, float2(1.0, 1.0));
                float r = min(_PanelCornerRadiusPixels, min(b.x, b.y));
                float2 h = b - r;
                float2 a = abs(p);
                float2 dd = a - h;
                float d = length(max(dd, 0.0)) + min(max(dd.x, dd.y), 0.0) - r;
                float aa = max(fwidth(d), 0.001);
                float wBase = max(_PanelStrokeWidthPixels, 0.001);

                // Exact arc-length coordinate along the rounded perimeter: 0 at top-centre, clockwise 0..1.
                float quarter = h.x + 1.5707963 * r + h.y;
                float s = (dd.x > 0.0 && dd.y > 0.0) ? h.x + r * atan2(dd.x, dd.y)
                        : (dd.y > dd.x ? a.x : quarter - a.y);
                float len = 4.0 * quarter;
                float u = (p.x >= 0.0 ? (p.y >= 0.0 ? s : 2.0 * quarter - s)
                                      : (p.y < 0.0 ? 2.0 * quarter + s : len - s)) / len;

                float c = saturate(_Complete);
                float cs = c * c * (3.0 - 2.0 * c);
                float pulse = sin(3.14159265 * c);
                pulse *= pulse;
                float pr = saturate(_Progress);
                float notFull = 1.0 - smoothstep(0.985, 1.0, pr);

                float n = max(floor(_CometCount + 0.5), 1.0);
                float t = frac((_Time.y * _Speed - u) * n) / n;
                float tail = max(_CometLength, 0.005) * (1.0 + 7.5 * cs / (1.02 - cs));
                float headLen = max(3.6 * wBase, 8.0) / len;
                float tailBody = exp(-t / tail);
                float headTip = exp(-(1.0 / n - t) / headLen);
                float comet = max(tailBody, headTip);
                float cometCrest = exp(-min(t, 1.0 / n - t) / max(headLen * 0.55, 0.002));

                float aaU = 1.5 * aa / len;
                float arcOn = smoothstep(0.0, 0.004, pr);
                float arcEnd = pr * (1.0 + 2.0 * aaU);
                float arc = arcOn * (1.0 - smoothstep(arcEnd - aaU, arcEnd + aaU, u));
                arc *= lerp(smoothstep(0.0, (wBase + 2.0) / len, u), 1.0, 1.0 - notFull);
                float tip = arcOn * notFull * exp(-abs(u - pr) * len / (2.0 * wBase + 2.0));

                float doneShimmer = 0.88 + 0.12 * sin(6.2831853 * (u * 2.0 - _Time.y * 0.18));
                float ring = max(_TrackLevel, arc * _ArcLevel);
                float dynamicEnergy = saturate(comet * _Activity + 0.7 * tip);
                ring += (1.0 - ring) * dynamicEnergy;
                ring = lerp(ring, doneShimmer, smoothstep(0.35, 1.0, c));

                float swell = 1.0 + 0.26 * (cometCrest * _Activity + 0.5 * tip + 0.55 * pulse);
                float w = wBase * swell;

                float3 accRgb = float3(0.0, 0.0, 0.0);
                float accA = 0.0;

                float inside = 1.0 - smoothstep(-aa, aa, d + 0.4 * wBase);
                if (_FillStrength > 0.001)
                {
                    float fx = (p.x + b.x) / (2.0 * b.x);
                    float soft = max(_FillSoftPixels, aa) / (2.0 * b.x);
                    float fillTo = lerp(pr, 1.0, cs);
                    float fillEnd = fillTo * (1.0 + 2.0 * soft);
                    float fill = smoothstep(0.0, 0.004, fillTo) * (1.0 - smoothstep(fillEnd - soft, fillEnd + soft, fx));
                    float meniscus = arcOn * notFull * (1.0 - cs) * exp(-abs(fx - pr) * 2.0 * b.x / max(_FillSoftPixels * 0.65, 1.0));
                    float caustic = pow(max(sin((p.x + 0.55 * p.y) * 0.032 - _Time.y * 2.4), 0.0), 10.0) * _Activity * (1.0 - cs);
                    float3 fillTint = PrismPalette(lerp(_ColorBusy.rgb, _ColorDone.rgb, cs), 0.65, fx, cs, _Prism * 0.7, _Time.y);
                    float3 fillCol = lerp(fillTint, float3(1.0, 1.0, 1.0), 0.22 + 0.45 * meniscus);
                    float fillA = inside * _FillStrength * saturate(fill * (0.24 + 0.16 * caustic) + 0.42 * meniscus);
                    OverLayer(accRgb, accA, fillCol, fillA);
                }

                float maxOuter = max(_GlowPadding - aa, 0.001);
                float reach = min(max(_GlowWidthPixels, 0.001) * (0.50 + 0.50 * ring + 0.48 * pulse), maxOuter);
                float outerNorm = saturate(d / reach);
                float outerEdgeMask = 1.0 - smoothstep(maxOuter * 0.80, maxOuter, d);
                float outerFalloff = exp(-3.4 * outerNorm) * (1.0 - outerNorm) * outerEdgeMask;

                float innerReach = max(_InnerGlowPixels, 0.001) * (0.65 + 0.35 * ring + 0.35 * pulse);
                float innerNorm = saturate((-d - w) / innerReach);
                float innerFalloff = exp(-3.2 * innerNorm) * (1.0 - innerNorm);

                float haloMask = d >= 0.0 ? outerFalloff : (d < -w ? innerFalloff * 0.78 : 1.0);
                float core = smoothstep(-w - aa, -w + aa, d) * (1.0 - smoothstep(-aa, aa, d));

                float3 baseTint = lerp(_ColorBusy.rgb, _ColorDone.rgb, cs);
                float3 prismCol = PrismPalette(baseTint, ring, u, cs, _Prism, _Time.y);

                float haloAlpha = haloMask * (1.0 - core) * (0.28 * ring + 0.62 * dynamicEnergy + 0.45 * pulse) * clamp(_GlowLevel, 0.0, 1.5);
                float3 haloCol = lerp(prismCol, float3(0.84, 0.96, 1.0), 0.30 * cometCrest * _Activity + 0.25 * pulse);
                OverLayer(accRgb, accA, haloCol, haloAlpha);

                if (_RimShadow > 0.001)
                {
                    float grooveOuter = smoothstep(-w - 1.8 - aa, -w - 0.4 + aa, d) * (1.0 - smoothstep(0.5 - aa, 1.9 + aa, d));
                    float shadowAlpha = grooveOuter * saturate(_RimShadow) * (0.26 + 0.26 * ring);
                    #ifdef UNITY_COLORSPACE_GAMMA
                    float3 darkSlate = float3(0.05, 0.08, 0.15);
                    #else
                    float3 darkSlate = float3(0.004, 0.007, 0.019);
                    #endif
                    float3 shadowCol = lerp(darkSlate, baseTint * 0.16, 0.35);
                    OverLayer(accRgb, accA, shadowCol, shadowAlpha);
                }

                float across = saturate((d + w) / max(w, 0.001));
                float bevelGlass = exp(-pow((across - 0.62) / 0.27, 2.0));
                float specularThread = exp(-pow((across - 0.72) / 0.15, 2.0));
                float topHighlight = 0.86 + 0.14 * clamp(p.y / max(b.y, 1.0), -1.0, 1.0);

                float hotStrength = (bevelGlass * ring * ring * 0.50 + specularThread * (0.25 * ring + 0.85 * cometCrest * _Activity + 0.60 * pulse)) * _HotCore;
                float3 rimCol = lerp(prismCol * lerp(0.52, 1.12, ring) * topHighlight, float3(0.98, 0.996, 1.0), clamp(hotStrength, 0.0, 0.94));
                float rimAlpha = core * smoothstep(0.0, 0.20, ring + 0.12 * _TrackLevel);
                OverLayer(accRgb, accA, rimCol, rimAlpha);

                float outAlpha = saturate(accA * _Intensity * IN.color.a);
                float3 outRgb = accA > 0.0005 ? saturate(accRgb / accA) * IN.color.rgb : float3(0.0, 0.0, 0.0);

                float ditherMask = step(0.001, outAlpha);
                outRgb = saturate(outRgb + (PgNoise(IN.vertex.xy) - 0.5) * (_Dither / 255.0) * ditherMask);

                float4 color = float4(outRgb, outAlpha);
                #ifdef UNITY_UI_CLIP_RECT
                color.a *= UnityGet2DClipping(IN.worldPosition.xy, _ClipRect);
                #endif
                return color;
            }
            ENDCG
        }
    }
}
