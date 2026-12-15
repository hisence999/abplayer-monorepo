Shader "Unlit/SpatialVideoGlowing"
{
    Properties
    {
        _FilteredSmooth32Tex ("Filtered Smooth 32 Tex", 2D) = "black" {}
        _HalfWidth ("Half screen width", Float) = .96
        _HalfHeight ("Half screen height", Float) = .54
        _HorizontalDisparityAdjustment ("Horizontal disparity", Float) = .015
        _Immersive ("Immersion", Range(0, 1)) = 0
        _SliderValue ("Intensity", Range(0, 1)) = .4
        _RelightBlend ("Immersive relight blend", Range(0, 1)) = 0
        _OutwardFeatherMode ("Outward Feather Mode", Range(0, 1)) = 0
        _OutwardPadMetres ("Outward Pad Metres", Float) = 0
        _UIParentSize ("Panel scale", Float) = 1
        _ResolutionPaywallAlpha ("Resolution Paywall Alpha", Range(0, 1)) = 1
        [HideInInspector] _GlowSrcBlend ("Glow Src Blend", Float) = 1
        [HideInInspector] _GlowDstBlend ("Glow Dst Blend", Float) = 0
        [HideInInspector] _GlowZWrite ("Glow ZWrite", Float) = 1
        [HideInInspector] _PortalMask ("Portal Stencil Mask", Float) = 0
        [HideInInspector] _PortalComp ("Portal Stencil Comp", Float) = 8
    }
    SubShader
    {
        Tags { "Queue"="Geometry" "RenderType"="Opaque" }
        Cull Back
        ZWrite [_GlowZWrite]
        Blend [_GlowSrcBlend] [_GlowDstBlend], [_GlowSrcBlend] [_GlowDstBlend]
        Stencil { Ref 64 ReadMask [_PortalMask] WriteMask 0 Comp [_PortalComp] }
        Pass
        {
            CGPROGRAM
            #pragma vertex ABPlayerVideoVert
            #pragma multi_compile_instancing
            #pragma fragment frag
            #include "ABPlayerVideoSampling.cginc"
            sampler2D _FilteredSmooth32Tex;
            float _ResolutionPaywallAlpha, _HalfWidth, _HalfHeight;
            float _HorizontalDisparityAdjustment, _Immersive, _SliderValue, _RelightBlend;
            float _OutwardFeatherMode, _OutwardPadMetres;
            fixed4 frag(ABPlayerVideoVaryings i) : SV_Target {
                float2 p = 60 * (i.uv - .5);
                float immersive = saturate(_Immersive);
                float slider = saturate(_SliderValue);
                float relight = saturate(_RelightBlend);
                float A = lerp(.4, .3, immersive);
                float k = lerp(16.0, 1.5 + 3.5 * (1.0 - slider), immersive);
                float f0 = lerp(0.26, 0.34, immersive);
                float kRel = lerp(18.0, 6.0 + 6.0 * (1.0 - slider), immersive);

                float d;
                float F;
                float alpha;
                if (_OutwardFeatherMode > 0.5) {
                    // Pure averaged-color outward mode: zero video pixel stretching.
                    // Narrow 2.2cm inward blend preserves >95% interior video while smoothly handing off
                    // into _FilteredSmooth32Tex (32-sector double-smoothed border mean color) outside d > 0.
                    float effHalfW = max(_HalfWidth * (1.0 - _HorizontalDisparityAdjustment), 0.001);
                    float r = min(0.022, min(effHalfW, _HalfHeight) * 0.45);
                    float2 qBox = abs(p) - float2(effHalfW - r, _HalfHeight - r);
                    d = length(max(qBox, 0.0)) + min(max(qBox.x, qBox.y), 0.0) - r;
                    float wIn = 0.022;
                    if (d <= -wIn) return fixed4(0.0, 0.0, 0.0, 0.0);
                    float s = 1.0 - saturate(-d / wIn);
                    float fEdge = lerp(0.76, 0.82, immersive);
                    float kOut = lerp(11.0, 1.5 + 3.5 * (1.0 - slider), immersive);
                    float FOrig = d > 0.0 ? fEdge / (1.0 + kOut * d) : (1.0 - (1.0 - fEdge) * s * s);
                    float f0Out = lerp(0.32, 0.42, immersive);
                    float kRelOut = lerp(14.0, 5.5 + 5.5 * (1.0 - slider), immersive);
                    float FRel = d > 0.0 ? f0Out / (1.0 + kRelOut * d) : (1.0 - (1.0 - f0Out) * s * s);
                    F = lerp(FOrig, FRel, relight);
                    alpha = F * s * s * s * (4.0 - 3.0 * s) * saturate(_ResolutionPaywallAlpha);
                } else {
                    float a = abs(p.y) - (_HalfHeight - .08);
                    float b = abs(p.x) + _HorizontalDisparityAdjustment * _HalfWidth - (_HalfWidth - .08);
                    float delta = b-a;
                    float outer = length(max(float2(a,b), 0)) - .08;
                    float inner = abs(delta) < .08 ? .5 * (a+b-sqrt(max(0,.0128-delta*delta)))
                                                     : -min(abs(a-.08),abs(b-.08));
                    d = outer > 0 ? outer : inner;
                    float w = lerp(.084, .2, immersive) * lerp(1.0, 0.64, relight);
                    float t = -2.0 * A / (k * (1.0 - A));
                    float x = d + t * immersive * (.4 + .6 * slider);
                    float q = k * x * (1.0 - A) + 2.0 * A;
                    float FOrig = saturate(x > 0.0 ? (1.0 - A) / (1.0 + k * x) : (x < t ? 1.0 : 1.0 - q * q / (4.0 * A)));
                    float s = 1.0 - saturate(-d / w);
                    float FRel = d > 0.0 ? f0 / (1.0 + kRel * d) : (1.0 - (1.0 - f0) * s * s);
                    F = lerp(FOrig, FRel, relight);
                    alpha = F * s * s * s * (4.0 - 3.0 * s) * saturate(_ResolutionPaywallAlpha);
                }
                float2 scaled = float2(p.x*(_HalfHeight+.0001)/max(_HalfWidth,.0001),p.y);
                float2 ab = abs(scaled);
                float z = sign(scaled.x)*sign(scaled.y)*min(ab.x,ab.y)/max(max(ab.x,ab.y),.0001);
                float u = ab.y<ab.x ? (scaled.x<0?.125:.625)-.125*z : (scaled.y>0?.375:.875)+.125*z;
                float3 color = tex2D(_FilteredSmooth32Tex, float2(u,.5)).rgb;
                if (_OutwardFeatherMode > 0.5 && d > 0.0) {
                    // Suppress grey/black outer smudge when the video border is pitch black (letterbox).
                    float edgePeak = max(color.r, max(color.g, color.b));
                    float outerPresence = lerp(0.20, 1.0, smoothstep(0.003, 0.035, edgePeak));
                    alpha *= lerp(1.0, outerPresence, smoothstep(0.0, 0.025, d));
                }
                float h = d - 3.0 / 70.0;
                float v = 7.0 * h + .6;
                float B = h > 0.0 ? .7 / (1.0 + 10.0 * h) : (h < -3.0 / 35.0 ? 1.0 : 1.0 - v * v * (5.0 / 6.0));
                float luma = 1.0 + color.r + color.g + 2.0 * min(color.r, color.g);
                return float4(color * alpha * (1.0 - (1.0 - 1.0 / luma) * (1.0 - .6 * lerp(F, B, immersive))), alpha);
            }
            ENDCG
        }
    }
}
