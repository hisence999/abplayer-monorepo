Shader "Mist Meadow/Windblown Blades"
{
    Properties
    {
        [NoScaleOffset] _MainTex ("Scanned leaf pigments, moisture and coverage", 2D) = "white" {}
        [HideInInspector] _HorizonTex ("Overcast horizon", 2D) = "gray" {}
        _LeafExposure ("Leaf exposure", Range(0.5,2)) = 1.32
        _Wetness ("Wet leaf sheen", Range(0,1)) = 0.72
        _WindStrength ("Wind strength", Range(0,2)) = 0.78
        _WindSpeed ("Wind speed", Range(0,2)) = 0.73
        [HideInInspector] _WindPhase ("Wind phase", Float) = 0
    }
    SubShader
    {
        Tags { "Queue"="AlphaTest" "RenderType"="TransparentCutout" "IgnoreProjector"="True" }
        Pass
        {
            Cull Off AlphaToMask On ColorMask RGB
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "MeadowWind.cginc"
            #include "MeadowFog.cginc"
            sampler2D _MainTex;
            half _WindStrength, _LeafExposure, _Wetness;
            struct Vertex { float4 vertex : POSITION; float2 uv : TEXCOORD0; float2 atlas : TEXCOORD1; half4 color : COLOR; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster
            {
                float4 vertex : SV_POSITION;
                float2 atlas : TEXCOORD0;
                half4 air : TEXCOORD1;
                half4 tint : TEXCOORD2;
                half2 sheenAndCanopy : TEXCOORD3;
                half3 filmLight : TEXCOORD4;
                UNITY_VERTEX_OUTPUT_STEREO
            };
            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                half height = v.uv.x;
                half gust = MeadowGust(v.vertex.xz);
                float bend = height * height * (0.012 + gust * gust * 0.073) * _WindStrength * abs(v.uv.y);
                v.vertex.xyz += float3(bend, -bend * 0.22, bend * 0.41);
                o.vertex = UnityObjectToClipPos(v.vertex);
                o.atlas = v.atlas;
                o.air = MeadowAirAt(v.vertex.xyz);
                half light = (0.65h + 0.38h * height) * (0.72h + 0.50h * v.color.g) * _LeafExposure;
                light *= v.uv.y < 0 ? 0.68h : 1.0h;
                half photo = step(0.85h,v.color.r);
                half3 tint = lerp(half3(0.28h,1.26h,0.094h),half3(0.58h,1.15h,0.18h),v.color.r);
                o.tint = half4(lerp(tint,half3(0.94h,1.04h,0.20h),photo)*light,photo);
                float3 eyeRay = MeadowEye() - v.vertex.xyz;
                half3 view = normalize(eyeRay);
                half3 normal = normalize(half3(v.color.b*2-1,0.32h+0.43h*height,v.color.a*2-1));
                half f = 1.0h - saturate(abs(dot(normal,view)));
                half3 reflection = reflect(-view,normal);
                half skylight = saturate(0.46h + reflection.y*0.32h + reflection.x*0.18h);
                float range = length(eyeRay);
                o.sheenAndCanopy.x = (0.09h+0.91h*f*f) * skylight * (0.43h+0.57h*height) * _Wetness
                                   * (1-0.77h*smoothstep(4,17,range));
                o.sheenAndCanopy.y = smoothstep(10,42,range)*(1.0h-0.38h*height);
                float3 worldPos = mul(unity_ObjectToWorld, v.vertex).xyz;
                half3 bladeBounce = MeadowFilmGroundLight(worldPos, lerp(half3(0.18h, 0.34h, 0.14h), half3(0.45h, 0.58h, 0.36h), height));
                half3 airBounce = MeadowFilmMistLight(worldPos, normalize(worldPos - _WorldSpaceCameraPos)) * (1.0h - o.air.a) * 0.65h;
                o.filmLight = bladeBounce * o.air.a + airBounce;
                return o;
            }
            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                half4 leaf = tex2D(_MainTex, i.atlas);
                half coverage = saturate((leaf.a-0.38h)/max(fwidth(leaf.a),0.075h)+0.5h);
                clip(min(leaf.a-0.075h,coverage-0.10h));
                half pigment = 0.23h*leaf.r+0.77h*leaf.g;
                half3 surface = half3(lerp(pigment,leaf.r,i.tint.a),leaf.g,pigment)*i.tint.rgb;
                half skyFill = smoothstep(0.095h,0.39h,pigment)*lerp(0.52h,0.13h,i.tint.a);
                surface = lerp(surface,pigment*half3(0.78h,1.03h,0.76h)*i.tint.g,skyFill);
                // The blue channel carries the scanned creases and filtered dew highlights.
                surface += half3(0.31h,0.40h,0.47h) * (leaf.b*leaf.b) * i.sheenAndCanopy.x;
                surface = lerp(surface,MeadowGrassTops(0.45h),i.sheenAndCanopy.y);
                return half4(MeadowSoftClamp(MeadowApplyAtmosphere(lerp(i.air.rgb,surface,i.air.a)) + i.filmLight),coverage);
            }
            ENDCG
        }
    }
}
