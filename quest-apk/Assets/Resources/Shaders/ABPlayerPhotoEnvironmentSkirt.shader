Shader "Hidden/ABPlayer/PhotoEnvironmentSkirt"
{
    Properties
    {
        _ScreenAspect ("Screen Aspect", Float) = 1.7777778
        _QuadScale ("Quad Pad Scale", Vector) = (1, 1, 0, 0)
        _CornerRNorm ("Corner Radius Norm", Float) = 0.022
        _FeatherWidth ("Feather Width", Float) = 0.022
        _OutwardPad ("Outward Pad Norm", Float) = 0
        _HoleAlpha ("Hole Alpha", Range(0, 1)) = 1
        _FilteredSmooth32Tex ("Filtered Smooth 32 Tex", 2D) = "black" {}
        _GlowStrength ("Ambient Halo Strength", Range(0, 2)) = 0.18
        _GlowReach ("Ambient Halo Reach", Range(0.05, 0.85)) = 0.38
    }
    SubShader
    {
        // Strictly after virtual environments (<=2750) and transition dome (2860),
        // and strictly before Photo screen (SpatialVideo, Queue=Transparent-100 = 2900).
        // Draws behind Photo screen with smooth interior attenuation (1 - photoMask) so both opaque
        // steady display and translucent drag/swipe transitions stay C2 continuous with zero inner seam.
        Tags { "Queue"="Transparent-120" "RenderType"="Transparent" "IgnoreProjector"="True" }
        Cull Off
        ZWrite Off
        ZTest LEqual

        CGINCLUDE
        #include "UnityCG.cginc"

        struct appdata
        {
            float4 vertex : POSITION;
            float2 uv : TEXCOORD0;
            UNITY_VERTEX_INPUT_INSTANCE_ID
        };

        struct v2f
        {
            float4 pos : SV_POSITION;
            float2 uv : TEXCOORD0;
            UNITY_VERTEX_OUTPUT_STEREO
        };

        sampler2D _FilteredSmooth32Tex;
        float _ScreenAspect;
        float4 _QuadScale;
        float _CornerRNorm;
        float _FeatherWidth;
        float _OutwardPad;
        float _HoleAlpha;
        float _GlowStrength;
        float _GlowReach;

        v2f vert(appdata v)
        {
            v2f o;
            UNITY_SETUP_INSTANCE_ID(v);
            UNITY_INITIALIZE_OUTPUT(v2f, o);
            UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
            o.pos = UnityObjectToClipPos(v.vertex);
            o.uv = v.uv;
            return o;
        }

        float PhotoRoundedSdf(float2 uv, out float2 p, out float aspect)
        {
            aspect = max(_ScreenAspect, 0.005);
            float halfW = 0.5 * aspect;
            float2 qScale = max(_QuadScale.xy, float2(1.0, 1.0));
            float2 local = (uv - 0.5) * qScale;
            p = float2(local.x * aspect, local.y);
            float r = clamp(_CornerRNorm, 0.002, min(halfW, 0.5) * 0.95);
            float2 q = abs(p) - float2(halfW - r, 0.5 - r);
            return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
        }

        float PhotoPerimeterU(float2 p, float aspect)
        {
            float2 scaled = float2(p.x / max(aspect, 0.001), p.y);
            float2 ab = abs(scaled);
            float z = sign(scaled.x) * sign(scaled.y) * min(ab.x, ab.y) / max(max(ab.x, ab.y), 0.0001);
            return ab.y < ab.x
                ? (scaled.x < 0.0 ? 0.125 : 0.625) - 0.125 * z
                : (scaled.y > 0.0 ? 0.375 : 0.875) + 0.125 * z;
        }
        ENDCG

        // Pass 1: Outward averaged-color feather skirt (active only when _OutwardPad > 0.5).
        Pass
        {
            Blend SrcAlpha OneMinusSrcAlpha
            ColorMask RGB

            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 3.0
            #pragma multi_compile_instancing

            fixed4 frag(v2f i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                if (_OutwardPad <= 0.5) return fixed4(0.0, 0.0, 0.0, 0.0);
                float holeAlpha = saturate(_HoleAlpha);
                if (holeAlpha <= 0.001) return fixed4(0.0, 0.0, 0.0, 0.0);

                float2 p;
                float aspect;
                float dist = PhotoRoundedSdf(i.uv, p, aspect);

                const float skirtReach = 0.135;
                if (dist >= skirtReach) return fixed4(0.0, 0.0, 0.0, 0.0);

                // Match EnvironmentScreenHole Pass 1+2 algebraically:
                // Photo foreground composites with alpha = A*M on top of this pass (SrcAlpha OneMinusSrcAlpha),
                // yielding Final = (A*M)*Photo + (A*(1-M)*S)*EdgeMean + (1 - A*M - A*(1-M)*S)*Env.
                const float safeInset = 0.0025;
                float geomMask = 0.0;
                if (dist < -safeInset)
                {
                    float feather = max(_FeatherWidth, 0.008);
                    float depthIn = -(dist + safeInset);
                    float g = 1.0 - saturate(depthIn / feather);
                    float g2 = g * g;
                    geomMask = 1.0 - (4.0 * g2 * g - 3.0 * g2 * g2);
                }
                float geomRemain = 1.0 - geomMask;
                if (geomRemain <= 0.0005) return fixed4(0.0, 0.0, 0.0, 0.0);

                float dOut = max(dist, 0.0);
                float uFade = saturate(1.0 - dOut / skirtReach);
                float u2 = uFade * uFade;
                float s = 0.72 * (u2 * u2 * uFade);

                float u = PhotoPerimeterU(p, aspect);
                float3 edgeCol = tex2Dlod(_FilteredSmooth32Tex, float4(u, 0.5, 0.0, 0.0)).rgb;
                float edgePeak = max(edgeCol.r, max(edgeCol.g, edgeCol.b));
                float lumGate = lerp(0.18, 1.0, smoothstep(0.008, 0.09, edgePeak));
                s *= lerp(1.0, lumGate, smoothstep(0.0, 0.03, dOut));

                float skirtContrib = holeAlpha * geomRemain * s;
                if (skirtContrib <= 0.0005) return fixed4(0.0, 0.0, 0.0, 0.0);

                float photoAlpha = saturate(geomMask * holeAlpha);
                float wEff = saturate(skirtContrib / max(1.0 - photoAlpha, 1e-4));
                return fixed4(edgeCol, wEff);
            }
            ENDCG
        }

        // Pass 2: Purely additive ambient photo halo (matches EnvironmentScreenHole Pass 3).
        Pass
        {
            Blend One One
            ColorMask RGB

            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 3.0
            #pragma multi_compile_instancing

            fixed4 frag(v2f i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float strength = _GlowStrength * saturate(_HoleAlpha);
                if (strength <= 0.001) return fixed4(0.0, 0.0, 0.0, 0.0);

                float2 p;
                float aspect;
                float dist = PhotoRoundedSdf(i.uv, p, aspect);

                float reach = clamp(_GlowReach, 0.05, 0.80);
                if (dist >= reach) return fixed4(0.0, 0.0, 0.0, 0.0);

                float feather = max(_FeatherWidth, 0.008);
                float dOut = 0.5 * (dist + sqrt(dist * dist + 0.0005));
                float uFade = saturate(1.0 - dOut / reach);
                float u2 = uFade * uFade;
                float outerDecay = u2 * u2 * uFade;
                float innerFade = _OutwardPad > 0.5
                    ? smoothstep(0.0, 0.08, dist)
                    : smoothstep(-feather * 0.90, feather * 0.16, dist);
                float halo = outerDecay * innerFade * strength;
                if (halo <= 0.0001) return fixed4(0.0, 0.0, 0.0, 0.0);

                float u = PhotoPerimeterU(p, aspect);
                half3 edgeCol = tex2D(_FilteredSmooth32Tex, float2(u, 0.5)).rgb;
                half edgeLuma = dot(edgeCol, half3(0.2126, 0.7152, 0.0722));
                half3 softCol = edgeCol / (1.0 + 1.55 * edgeLuma);
                return fixed4(softCol * halo, 0.0);
            }
            ENDCG
        }
    }
}
