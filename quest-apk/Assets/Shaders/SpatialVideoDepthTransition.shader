// Unlit/SpatialVideo with the v2 2D <-> 3D sculpted optical lens depth wave. Mirrors glsl/FlatVideo.frag.
Shader "ABPlayer/SpatialVideoDepthTransition"
{
    Properties
    {
        [HideInInspector] _ScreenZTest ("Screen depth comparison", Float) = 4
        _MainTex ("Texture", 2D) = "black" {}
        _VideoToneGain ("Video white balance", Vector) = (1,1,1,1)
        _VideoToneOffset ("Video tone offset", Vector) = (0,0,0,0)
        _ResolutionPaywallAlpha ("Resolution Paywall Alpha", Range(0, 1)) = 1
        [Enum(Mono,0,SideBySide,1,TopBottom,2)] _StereoLayout ("Stereo layout", Float) = 0

        [Header(Optical Lens Depth Transition)]
        _Flatten ("Flatten (0 = 3D, 1 = 2D)", Range(0, 1)) = 0
        _FxOriginOffset ("Wave Origin Offset (eye UV)", Vector) = (0, 0, 0, 0)
        _FxAspect ("Screen Aspect (0 = from texture)", Float) = 0
        _FxBand ("Wave Width (screen heights)", Range(0.05, 1.5)) = 0.36
        _FxGlow ("Wave Light", Range(0, 1)) = 0.88
        _FxRefract ("Ripple (screen heights)", Range(0, 0.04)) = 0.026
        _FxChroma ("Lens Crest Dispersion", Range(0, 0.02)) = 0.013
        _FxPop ("Spatial Pop Breath", Range(0, 0.04)) = 0.022
        _FxShape ("Shape (0 = circle, 1 = sideways)", Range(0, 1)) = 0
        _FxTint ("Wave Tint", Color) = (0.46, 0.90, 1, 1)
        [Enum(Left,0,Right,1)] _FxMonoEye ("Eye Shown While Flat", Float) = 0
        _SourceIsGamma ("Source Is Gamma", Float) = 0

        [Header(OnDevice Monocular RGBD 3D)]
        _OnDevice3D ("On-Device 3D Enabled", Range(0, 1)) = 0
        _DepthTex ("Refined Inverse Depth", 2D) = "gray" {}
        _DepthStrength ("Stereo Disparity Strength", Range(0, 0.05)) = 0.024
        _DepthConvergence ("Zero-Parallax Convergence", Range(0.1, 0.9)) = 0.58
        _DepthMix ("Depth Blend Mix", Range(0, 1)) = 1
        _StereoEyeOverride ("Stereo Eye Override (-1=XR, 0=L, 1=R)", Float) = -1

        [Header(Flat Mesh Rounded Corner Feather)]
        _ScreenAspect ("Screen Aspect", Float) = 1.7777778
        _CornerRNorm ("Corner Radius Norm", Float) = 0
        _FeatherWidth ("Feather Width", Float) = 0
        _Immersive ("Immersive", Range(0, 1)) = 0
        _SliderValue ("Relight Slider", Range(0, 1)) = 0.61146724
        _RelightBlend ("Relight Blend", Range(0, 1)) = 0
        _OutwardFeatherMode ("Outward Feather Mode", Range(0, 1)) = 0
        [HideInInspector] _VirtualEnvFeather ("Virtual Environment Pure Feather", Range(0, 1)) = 0
        [HideInInspector] _PhotoFeather ("Feather mono and stereo stills", Float) = 0
    }
    SubShader
    {
        Tags { "Queue"="Transparent-100" "RenderType"="Transparent" }
        ZWrite Off
        ZTest [_ScreenZTest]
        Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
        Pass
        {
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma multi_compile_instancing
            #pragma fragment frag
            #include "UnityCG.cginc"
            #include "ABPlayerDepthTransition.cginc"
            #include "ABPlayerOnDevice3D.cginc"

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

            sampler2D _MainTex;
            float4 _MainTex_TexelSize;
            float4 _VideoToneGain;
            float4 _VideoToneOffset;
            float _ResolutionPaywallAlpha, _StereoLayout, _FxAspect, _FixedVenue, _PhotoFeather;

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

            fixed4 frag(v2f i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float eye = ABPlayerResolveEye(unity_StereoEyeIndex);
                if (_OnDevice3D > 0.5 && _StereoLayout < 0.5)
                {
                    float2 warpedUV = ABPlayerOnDevice3DWarpUV(i.uv, eye);
                    fixed4 dCol = tex2D(_MainTex, warpedUV);
                    if (_SourceIsGamma > 0.5)
                        dCol.rgb = GammaToLinearSpace(dCol.rgb);
                    dCol.rgb = saturate(dCol.rgb * _VideoToneGain.rgb + _VideoToneOffset.rgb);
                    dCol.a *= _ResolutionPaywallAlpha * (_FixedVenue > 0.5 ? 1.0 : ABPlayerFlatMeshCornerAlpha(i.uv));
                    return dCol;
                }
                float2 uv = i.uv;
                float depth = 1.0;
                float blend = 1.0;
                float aura = 0.0;
                float crest = 0.0;
                float2 radialDir = float2(0.0, 0.0);
                float aspect = 1.7777778;
                if (_Flatten >= 1.0) eye = _FxMonoEye;
                bool wave = _StereoLayout > 0.5 && _Flatten > 0.0005 && _Flatten < 1.0;
                if (wave)
                {
                    float eyeShare = _StereoLayout < 1.5 ? 0.5 : 2.0;
                    aspect = _FxAspect > 0.0 ? _FxAspect : _MainTex_TexelSize.z / max(_MainTex_TexelSize.w, 1.0) * eyeShare;
                    uv -= ABPlayerDepthWave(i.uv, aspect, depth, blend, aura, crest, radialDir);
                }
                fixed4 c = tex2D(_MainTex, ABPlayerFxEyeUV(uv, eye, _StereoLayout, _MainTex_TexelSize.xy));
                if (wave)
                {
                    float chromaAmt = _FxChroma * crest;
                    float2 cOff = radialDir * chromaAmt / float2(aspect, 1.0);
                    if (chromaAmt > 0.00025)
                    {
                        c.r = tex2D(_MainTex, ABPlayerFxEyeUV(uv + cOff, eye, _StereoLayout, _MainTex_TexelSize.xy)).r;
                        c.b = tex2D(_MainTex, ABPlayerFxEyeUV(uv - cOff, eye, _StereoLayout, _MainTex_TexelSize.xy)).b;
                    }
                    if (abs(_FxMonoEye - eye) > 0.5 && blend < 0.999)
                    {
                        fixed4 mono = tex2D(_MainTex, ABPlayerFxEyeUV(uv, _FxMonoEye, _StereoLayout, _MainTex_TexelSize.xy));
                        if (chromaAmt > 0.00025)
                        {
                            mono.r = tex2D(_MainTex, ABPlayerFxEyeUV(uv + cOff, _FxMonoEye, _StereoLayout, _MainTex_TexelSize.xy)).r;
                            mono.b = tex2D(_MainTex, ABPlayerFxEyeUV(uv - cOff, _FxMonoEye, _StereoLayout, _MainTex_TexelSize.xy)).b;
                        }
                        c = lerp(mono, c, blend);
                    }
                    #ifdef UNITY_COLORSPACE_GAMMA
                    float3 auraTint = float3(0.40, 0.56, 1.00);
                    #else
                    float3 auraTint = float3(0.1329, 0.2747, 1.0000);
                    #endif
                    float3 auraCol = lerp(_FxTint.rgb, auraTint, 0.38);
                    float3 crestCol = lerp(_FxTint.rgb, float3(0.95, 0.99, 1.00), 0.42);
                    float3 sheen = auraCol * (0.45 * aura) + crestCol * (0.95 * crest);
                    c.rgb = saturate(c.rgb + sheen * (1.0 - 0.28 * c.rgb) * _FxGlow);
                }
                if (_SourceIsGamma > 0.5)
                    c.rgb = GammaToLinearSpace(c.rgb);
                c.rgb = saturate(c.rgb * _VideoToneGain.rgb + _VideoToneOffset.rgb);
                float cornerAlpha = (_PhotoFeather > 0.5 && _FixedVenue < 0.5) ? ABPlayerFlatMeshCornerAlpha(i.uv) : 1.0;
                c.a *= _ResolutionPaywallAlpha * cornerAlpha;
                return c;
            }
            ENDCG
        }
    }
}
