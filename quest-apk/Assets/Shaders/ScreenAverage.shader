Shader "ABPlayer/ScreenAverage"
{
    Properties
    {
        _Color ("Color", Color) = (1,1,1,1)
        _Tex ("Tex", 2D) = "black" {}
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
            #include "UnityCustomRenderTexture.cginc"
            sampler2D _Tex;
            float _SourceIsGamma;
            half4 frag(v2f_customrendertexture i) : SV_Target {
                float4 sum = 0;
                for (int y = 0; y < 32; y++)
                    for (int x = 0; x < 32; x++) {
                        float4 sampleColor = tex2Dlod(_Tex, float4((float2(x, y) + 0.5) / 32.0, 0, 0));
                        if (_SourceIsGamma > .5) sampleColor.rgb = GammaToLinearSpace(sampleColor.rgb);
                        sum += sampleColor;
                    }
                float4 avg = sum / 1024.0;
                float dark = 1 - max(avg.r, max(avg.g, avg.b));
                return avg * (1 + 2 * dark * dark);
            }
            ENDCG
        }
    }
}
