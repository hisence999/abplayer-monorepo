Shader "Hidden/ABPlayer/PicoRoomComposite"
{
    SubShader
    {
        Tags { "Queue"="Background+500" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Cull Off ZWrite Off ZTest Always Blend One Zero
        Pass
        {
            CGPROGRAM
            #pragma target 3.5
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "UnityCG.cginc"
            #include "../../Shaders/PicoRoomLight.cginc"
            struct v2f {
                float4 pos : SV_POSITION;
                float3 world : TEXCOORD0;
                UNITY_VERTEX_OUTPUT_STEREO
            };
            v2f vert(appdata_base input)
            {
                v2f o;
                UNITY_SETUP_INSTANCE_ID(input);
                UNITY_INITIALIZE_OUTPUT(v2f, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(input.vertex);
                o.world = mul(unity_ObjectToWorld,input.vertex).xyz;
                return o;
            }
            float4 frag(v2f i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                return picoProject(i.world);
            }
            ENDCG
        }
    }
}
