Shader "Unlit/SelfManagedFloorProjection"
{
    Properties
    {
        _ProjectionColor ("Projection Color", Color) = (0.15, 0.15, 0.2, 0.5)
        _EdgeFeather ("Edge Feather", Range(0, 1)) = 0.35
        _CenterLift ("Center Lift", Range(0, 1)) = 0.15
    }
    SubShader
    {
        Tags { "Queue"="Transparent" "RenderType"="Transparent" }
        Cull Off ZWrite Off Blend SrcAlpha OneMinusSrcAlpha
        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "UnityCG.cginc"
            struct appdata { float4 vertex : POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct v2f { float4 pos : SV_POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_OUTPUT_STEREO };
            float4 _ProjectionColor; float _EdgeFeather; float _CenterLift;
            v2f vert(appdata v) { v2f o; UNITY_SETUP_INSTANCE_ID(v); UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o); o.pos = UnityObjectToClipPos(v.vertex); o.uv = v.uv; return o; }
            fixed4 frag(v2f i) : SV_Target {
                float d = length(i.uv - 0.5) * 2.0;
                float a = 1.0 - smoothstep(1.0 - max(_EdgeFeather, 0.01), 1.0, d);
                return fixed4(_ProjectionColor.rgb * (1.0 + _CenterLift * (1.0 - d)), _ProjectionColor.a * a);
            }
            ENDCG
        }
    }
}
