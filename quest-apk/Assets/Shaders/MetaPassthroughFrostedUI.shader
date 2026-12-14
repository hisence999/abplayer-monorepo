Shader "ABPlayer/MetaPassthroughFrostedUI"
{
    Properties
    {
        [PerRendererData] _MainTex ("Sprite Texture", 2D) = "white" {}
        _Color ("Tint", Color) = (1,1,1,1)
        _WindowHistory ("Window History", 2D) = "black" {}
        [HideInInspector] _HasWindowHistory ("Has Camera History", Float) = 0
        _FillColor ("Fill Color", Color) = (0.502, 0.502, 0.502, 0.3)
        _FallbackColor ("No-Camera Dark Fallback", Color) = (0.15, 0.16, 0.2, 0.9)
        _Tint ("Frosted Tint", Color) = (1,1,1,1)
        _TintStrength ("Tint Strength", Range(0, 1)) = 0
        _BlackMix ("Black Mix", Range(0, 1)) = 0
        _PanelSize ("Panel Size", Vector) = (1920, 1080, 0, 0)
        _PanelCornerRadiusPixels ("Panel Corner Radius Pixels", Float) = 60
        _PanelStrokeWidthPixels ("Panel Stroke Width Pixels", Float) = 3

        _StencilComp ("Stencil Comparison", Float) = 8
        _Stencil ("Stencil ID", Float) = 0
        _StencilOp ("Stencil Operation", Float) = 0
        _StencilWriteMask ("Stencil Write Mask", Float) = 255
        _StencilReadMask ("Stencil Read Mask", Float) = 255
        _ColorMask ("Color Mask", Float) = 15
        [Toggle(UNITY_UI_ALPHACLIP)] _UseUIAlphaClip ("Use Alpha Clip", Float) = 0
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
        Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
        ColorMask [_ColorMask]

        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma target 2.0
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

            sampler2D _MainTex;
            sampler2D _WindowHistory;
            fixed4 _Color;
            fixed4 _TextureSampleAdd;
            float4 _ClipRect;
            float4 _FillColor;
            float4 _FallbackColor;
            float4 _Tint;
            float _TintStrength;
            float _BlackMix;
            float _HasWindowHistory;
            float4 _PanelSize;
            float _PanelCornerRadiusPixels;
            float _PanelStrokeWidthPixels;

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

            fixed4 frag(v2f IN) : SV_Target
            {
                float2 panelSz = max(_PanelSize.xy, float2(1.0, 1.0));
                float r = min(_PanelCornerRadiusPixels, min(panelSz.x, panelSz.y) * 0.5);
                float2 p = (IN.texcoord - 0.5) * panelSz;
                float2 q = abs(p) - (panelSz * 0.5 - r);
                float d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;

                float aa = max(fwidth(d), .001);
                float outerAlpha = 1.0 - smoothstep(-aa, aa, d);
                float diagonal = saturate(abs(IN.texcoord.x - IN.texcoord.y));
                float stroke = _PanelStrokeWidthPixels;
                float rim = outerAlpha * smoothstep(-stroke-aa, -stroke+aa, d) * diagonal;
                half4 hist = tex2D(_WindowHistory, IN.texcoord);
                float live = saturate(_HasWindowHistory);
                float3 captured = hist.rgb * lerp(1.0, _Tint.rgb, _TintStrength) * (1-saturate(_BlackMix));
                float glassAlpha = IN.color.a * _Tint.a * saturate(hist.a) * live;
                float4 fill = lerp(_FallbackColor, _FillColor, live);
                float fillAlpha = saturate(IN.color.a * fill.a * _Tint.a);
                float a = glassAlpha * (1-fillAlpha) + fillAlpha;
                float3 baseColor = (captured*glassAlpha*(1-fillAlpha) + fill.rgb*fillAlpha)/max(a,.0001);
                half4 color = half4(IN.color.rgb * lerp(baseColor,.298+.067*diagonal,.5*rim),
                    outerAlpha * max(a,rim * IN.color.a * _Tint.a));
                #ifdef UNITY_UI_CLIP_RECT
                color.a *= UnityGet2DClipping(IN.worldPosition.xy, _ClipRect);
                #endif
                return color;
            }
            ENDCG
        }
    }
}
