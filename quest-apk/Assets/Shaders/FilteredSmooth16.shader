Shader "ABPlayer/FilteredSmooth16"
{
    Properties
    {
        _PrevFilterSmooth16Tex ("Prev", 2D) = "black" {}
        _Smooth16Tex ("Smooth16", 2D) = "black" {}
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
            sampler2D _PrevFilterSmooth16Tex, _Smooth16Tex;
            half4 frag(v2f_customrendertexture i) : SV_Target {
                return lerp(tex2D(_PrevFilterSmooth16Tex, i.localTexcoord.xy), tex2D(_Smooth16Tex, i.localTexcoord.xy), .25);
            }
            ENDCG
        }
    }
}
