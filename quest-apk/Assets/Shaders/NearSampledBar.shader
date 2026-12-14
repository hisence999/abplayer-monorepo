Shader "ABPlayer/NearSampledBar"
{
    Properties
    {
        _Color ("Color", Color) = (1,1,1,1)
        _Tex ("Tex", 2D) = "black" {}
        _StereoLayout ("Stereo layout", Float) = 0
        _SourceIsGamma ("Source Is Gamma", Float) = 0
    }
    SubShader
    {
        Cull Off ZWrite Off ZTest Always
        Pass
        {
            CGPROGRAM
            #pragma vertex CustomRenderTextureVertexShader
            #pragma target 3.0
            #pragma fragment frag
            #include "ABPlayerEdgeSamples.cginc"
            
            half4 frag(v2f_customrendertexture i) : SV_Target {
                return SampleVideoBorder(i.localTexcoord.x, .06);
            }
            ENDCG
        }
    }
}
