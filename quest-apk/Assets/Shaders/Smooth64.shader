Shader "ABPlayer/Smooth64"
{
    Properties
    {
        _Color ("Color", Color) = (1,1,1,1)
        _Tex ("Tex", 2D) = "black" {}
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
                return SmoothBorder(i.localTexcoord.x, 1.0/500);
            }
            ENDCG
        }
    }
}
