Shader "Mist Meadow/Grassland"
{
    Properties
    {
        [NoScaleOffset] _FieldTex ("Ground cover albedo", 2D) = "gray" {}
        [HideInInspector] _HorizonTex ("Overcast horizon", 2D) = "gray" {}
        _SoilExposure ("Wet ground exposure", Range(0.25,1.5)) = 0.78
    }
    SubShader
    {
        Tags { "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "MeadowFog.cginc"
            sampler2D _FieldTex;
            half _SoilExposure;
            struct Vertex { float4 vertex : POSITION; half4 color : COLOR; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster
            {
                float4 vertex : SV_POSITION;
                float2 field : TEXCOORD0;
                half4 air : TEXCOORD1;
                half4 growth : TEXCOORD2;
                float3 worldPos : TEXCOORD3;
                UNITY_VERTEX_OUTPUT_STEREO
            };
            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.vertex = UnityObjectToClipPos(v.vertex);
                o.field = v.vertex.xz;
                o.air = MeadowAirAt(v.vertex.xyz);
                half canopy = smoothstep(9,36,length(v.vertex.xz-MeadowEye().xz));
                o.growth = half4(v.color.rgb,canopy);
                o.worldPos = mul(unity_ObjectToWorld, v.vertex).xyz;
                return o;
            }
            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                half3 litter = tex2D(_FieldTex, i.field * 0.71).rgb;
                float2 swathUV = float2(dot(i.field,float2(0.90,0.43))*0.081,
                                        dot(i.field,float2(-0.43,0.90))*0.19);
                half3 distant = tex2D(_FieldTex,swathUV+0.37).rgb;
                half3 albedo = lerp(litter, distant, 0.25h);
                half turf = dot(albedo,half3(0.27h,0.64h,0.09h));
                half3 surface = turf * lerp(half3(0.22h,0.75h,0.12h),half3(0.50h,1.26h,0.24h),i.growth.r);
                surface *= (0.75h + 0.40h*i.growth.g)*_SoilExposure;
                // Beyond the individual tufts, the visible surface is the tops
                // of the grasses. Use the same ground sample for fine variation.
                half cover = saturate(0.48h+1.42h*(i.growth.r-0.5h)+0.70h*(i.growth.b-0.5h));
                half3 tops = MeadowGrassTops(cover);
                tops *= 0.88h + 0.43h*dot(distant,half3(0.27h,0.64h,0.09h));
                surface = lerp(surface,tops,i.growth.a);
                half3 baseCol = MeadowApplyAtmosphere(lerp(i.air.rgb, surface, i.air.a));
                half3 screenGround = MeadowFilmGroundLight(i.worldPos, surface) * i.air.a;
                half3 screenMist = MeadowFilmMistLight(i.worldPos, normalize(i.worldPos - _WorldSpaceCameraPos)) * (1.0h - i.air.a) * 0.65h;
                return half4(MeadowSoftClamp(baseCol + screenGround + screenMist), 1);
            }
            ENDCG
        }
    }
}
