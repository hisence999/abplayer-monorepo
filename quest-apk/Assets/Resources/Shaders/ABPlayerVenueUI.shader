Shader "ABPlayer/VenueUI"
{
    Properties
    {
        _MainTex ("Captured UI", 2D) = "black" {}
        _ShowTexture ("Draw captured pixels in eye buffer", Int) = 0
    }
    SubShader
    {
        Tags { "Queue"="Transparent" "RenderType"="Transparent" "IgnoreProjector"="True" }
        // Premultiplied fallback or alpha cutout for the compositor. At alpha
        // zero retain both the scene colour and the previous eye-buffer alpha.
        Cull Off ZWrite Off ZTest Always
        Blend One OneMinusSrcAlpha, [_ShowTexture] OneMinusSrcAlpha
        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "UnityCG.cginc"
            sampler2D _MainTex;
            half _ShowTexture;
            struct Input
            {
                float4 vertex : POSITION;
                float2 uv : TEXCOORD0;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };
            struct Output
            {
                float4 vertex : SV_POSITION;
                float2 uv : TEXCOORD0;
                UNITY_VERTEX_OUTPUT_STEREO
            };
            Output vert(Input v)
            {
                Output o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.vertex = UnityObjectToClipPos(v.vertex);
                o.uv = v.uv;
                return o;
            }
            half4 frag(Output i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                half4 c = tex2D(_MainTex, i.uv);
                return half4(c.rgb * _ShowTexture, c.a);
            }
            ENDCG
        }
    }
}
