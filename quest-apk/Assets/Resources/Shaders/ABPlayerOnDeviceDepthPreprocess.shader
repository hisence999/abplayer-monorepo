Shader "Hidden/ABPlayer/OnDeviceDepthPreprocess"
{
    Properties
    {
        _MainTex ("Video Texture", 2D) = "black" {}
        _SourceIsGamma ("Source Is Gamma", Float) = 0
        _StereoLayout ("Stereo Layout", Float) = 0
    }
    SubShader
    {
        Cull Off ZWrite Off ZTest Always
        Pass
        {
            Name "PreprocessRgb"
            CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment frag
            #include "UnityCG.cginc"

            sampler2D _MainTex;
            float _SourceIsGamma;
            float _StereoLayout;

            fixed4 frag(v2f_img i) : SV_Target
            {
                float2 uv = i.uv;
                if (_StereoLayout > 0.5 && _StereoLayout < 1.5)
                    uv.x *= 0.5;
                else if (_StereoLayout >= 1.5)
                    uv.y = 0.5 + uv.y * 0.5;

                float3 rgb = saturate(tex2D(_MainTex, uv).rgb);
                // Depth Anything V2 Small LiteRT models expect sRGB-encoded [0,1] RGB (ImageNet norm is baked in).
                // On Android AHB (linear:true), tex2D returns raw sRGB bytes directly (_SourceIsGamma == 1).
                // On Desktop/Editor (sRGB texture in Linear project), tex2D returns linear -> convert back to sRGB.
                if (_SourceIsGamma < 0.5)
                {
                    rgb = LinearToGammaSpace(rgb);
                }
                return fixed4(saturate(rgb), 1.0);
            }
            ENDCG
        }
    }
}
