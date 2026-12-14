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
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "UnityCG.cginc"
            half _HoleAlpha;
            struct Attributes { float4 vertex:POSITION; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Varyings { float4 position:SV_POSITION; UNITY_VERTEX_OUTPUT_STEREO };
            Varyings vert(Attributes v)
            {
                Varyings o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.position = UnityObjectToClipPos(v.vertex);
                return o;
            }
            half4 frag(Varyings i):SV_Target { return half4(0,0,0,_HoleAlpha); }
            ENDCG
        }
    }
}
