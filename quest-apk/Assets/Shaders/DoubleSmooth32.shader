Shader "ABPlayer/DoubleSmooth32"
{
    Properties
    {
        _Color ("Color", Color) = (1,1,1,1)
        _Tex ("Tex", 2D) = "black" {}
        _TexelSize ("Texel Size", Vector) = (0.03125, 1, 0, 0)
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
            float4 _TexelSize;
            half4 frag(v2f_customrendertexture i) : SV_Target {
                float t = i.localTexcoord.x;
                float weights[5] = {2.46, .34, .13, .06, .02};
                float4 total = 0;
                for (int j = -4; j <= 4; ++j)
                    total += weights[abs(j)] * tex2Dlod(_Tex, float4(frac(t + j * _TexelSize.x), .5, 0, 0));
                return total / 3.56;
            }
            ENDCG
        }
    }
}
