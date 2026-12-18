Shader "Hidden/ABPlayer/Screen Depth"
{
    SubShader
    {
        Tags { "Queue"="Geometry-100" "IgnoreProjector"="True" "DisableBatching"="True" }
        Pass
        {
            // Only the fully covered interior. Leave the colour and alpha of
            // the projection layer to the existing video or underlay passes.
            Cull Off ZTest LEqual ZWrite On ColorMask 0
            CGPROGRAM
            #pragma target 3.0
            #pragma multi_compile_instancing
            #pragma vertex vert
            #pragma fragment frag
            #include "UnityCG.cginc"
            struct Input { float4 vertex : POSITION; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Output { float4 pos : SV_POSITION; UNITY_VERTEX_OUTPUT_STEREO };
            Output vert(Input v)
            {
                Output o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Output, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                // Move along each eye ray, preserving the projected silhouette.
                // A coplanar mask can intermittently reject the video itself.
                float3 view = UnityObjectToViewPos(v.vertex.xyz);
                o.pos = mul(UNITY_MATRIX_P, float4(view * 1.003, 1.0));
                return o;
            }
            half4 frag(Output i) : SV_Target { return 0; }
            ENDCG
        }
    }
}
