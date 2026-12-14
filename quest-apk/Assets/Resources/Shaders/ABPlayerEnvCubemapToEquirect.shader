Shader "Hidden/ABPlayer/EnvCubemapToEquirect"
{
    Properties
    {
        _EnvCube ("Environment Cubemap", CUBE) = "" {}
        _Exposure ("Exposure", Range(0.2, 2.5)) = 1.0
    }
    SubShader
    {
        Cull Off ZWrite Off ZTest Always
        Pass
        {
            CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment frag
            #pragma target 3.0
            #include "UnityCG.cginc"

            samplerCUBE _EnvCube;
            float _Exposure;

            fixed4 frag(v2f_img i) : SV_Target
            {
                // Exact inverse of PassthroughWindowHistory.shader PanoMode=1 (360-deg) mapping:
                // theta = atan2(dir.x, dir.z), u = 0.5 + theta / (2*PI)
                // phi   = asin(dir.y),         v = 0.5 + phi / PI
                float theta = (i.uv.x - 0.5) * 6.28318530718;
                float phi = (i.uv.y - 0.5) * 3.14159265359;
                float cosPhi = cos(phi);
                float3 dir = float3(cosPhi * sin(theta), sin(phi), cosPhi * cos(theta));

                half3 col = texCUBE(_EnvCube, dir).rgb * _Exposure;
                // Gentle highlight rolloff keeps frosted panels legible over bright suns/auroras.
                col = col / (1.0 + col * 0.22);
                return fixed4(saturate(col), 1.0);
            }
            ENDCG
        }
    }
}
