Shader "ABPlayer/FixedScreenHole"
{
    Properties { _HoleAlpha ("Visibility", Range(0,1)) = 1 }
    SubShader
    {
        Tags { "Queue"="Transparent-120" "RenderType"="Transparent" }
        Pass
        {
            Cull Off ZWrite Off ZTest Always
            Blend Zero OneMinusSrcAlpha, Zero OneMinusSrcAlpha
            CGPROGRAM
            #pragma vertex ABPlayerVideoVert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "../../Shaders/ABPlayerVideoSampling.cginc"
            half _HoleAlpha;
            half4 frag(ABPlayerVideoVaryings i):SV_Target
            {
                return half4(0,0,0,_HoleAlpha * ABPlayerFixedScreenCoverage(i.uv));
            }
            ENDCG
        }
    }
}
