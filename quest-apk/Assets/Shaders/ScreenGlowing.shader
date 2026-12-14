Shader "Unlit/ScreenGlowing"
{
    Properties
    {
        _MainTex ("Texture", 2D) = "black" {}
        _ResolutionPaywallAlpha ("Resolution Paywall Alpha", Range(0, 1)) = 1
        [Enum(Mono,0,SideBySide,1,TopBottom,2)] _StereoLayout ("Stereo layout", Float) = 0
    }
    SubShader
    {
        Tags { "Queue"="Transparent" "RenderType"="Transparent" }
        Cull Off ZWrite Off Blend SrcAlpha OneMinusSrcAlpha
        Pass
        {
            CGPROGRAM
            #pragma vertex ABPlayerVideoVert
            #pragma multi_compile_instancing
            #pragma fragment frag
            #include "ABPlayerVideoSampling.cginc"
            sampler2D _MainTex;
            float _ResolutionPaywallAlpha, _StereoLayout;
            fixed4 frag(ABPlayerVideoVaryings i) : SV_Target {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                fixed4 c = tex2D(_MainTex, ABPlayerVideoEyeUV(i.uv, unity_StereoEyeIndex, _StereoLayout));
                c.a *= _ResolutionPaywallAlpha;
                return c;
            }
            ENDCG
        }
    }
}
