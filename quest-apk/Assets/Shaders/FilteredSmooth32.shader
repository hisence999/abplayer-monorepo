Shader "ABPlayer/FilteredSmooth32"
{
    Properties
    {
        _PrevFilterSmooth32Tex ("Prev", 2D) = "black" {}
        _DoubleSmooth32Tex ("DoubleSmooth32", 2D) = "black" {}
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
            sampler2D _PrevFilterSmooth32Tex, _DoubleSmooth32Tex;
            half4 frag(v2f_customrendertexture i) : SV_Target {
                return lerp(tex2D(_PrevFilterSmooth32Tex, i.localTexcoord.xy), tex2D(_DoubleSmooth32Tex, i.localTexcoord.xy), .25);
            }
            ENDCG
        }
    }
}
