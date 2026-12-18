Shader "Crystal Grotto/Crystal"
{
    Properties
    {
        [NoScaleOffset] _NoiseTex ("Noise", 2D) = "gray" {}
        _Base ("Base glow", Range(0, 1)) = 0.05
        _Core ("Core glow", Range(0, 4)) = 0.9
        _Edge ("Facet seams", Range(0, 2)) = 0.5
        _Tip ("Tip glow", Range(0, 4)) = 1.2
        _Veils ("Inner veils", Range(0, 1)) = 0.6
        _Gloss ("Cave reflection", Range(0, 2)) = 1
        _FilmGlint ("Film on facets", Range(0, 3)) = 1.2
    }
    SubShader
    {
        // Opaque on purpose: the glassy look comes from view-dependent glow, not blending.
        Tags { "Queue"="Geometry" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "GrottoCommon.cginc"

            sampler2D _NoiseTex;
            half _Base, _Core, _Edge, _Tip, _Veils, _Gloss, _FilmGlint;

            // color: rgb facet tint, a cluster phase.
            // uv: x height along the prism (0 base, 1 tip), y prism seed, z across the facet (0 and 1 on its edges), w facet seed.
            struct Vertex { float4 vertex : POSITION; float3 normal : NORMAL; half4 color : COLOR; float4 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster
            {
                float4 pos : SV_POSITION;
                float3 world : TEXCOORD0;
                float3 normal : TEXCOORD1;
                half4 tint : TEXCOORD2;
                float4 uv : TEXCOORD3;
                half4 fog : TEXCOORD4;
                half3 diffuse : TEXCOORD5;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.world = mul(unity_ObjectToWorld, v.vertex).xyz;
                o.normal = UnityObjectToWorldNormal(v.normal);
                half wave = GrottoWave(o.world);
                o.tint = half4(GrottoTint(v.color.rgb, o.world), GrottoGlowLevel(v.color.a, wave));
                o.fog = GrottoFog(o.world, wave);
                UNITY_BRANCH if (_ABPFilmImmersion > 0)
                    o.diffuse = ABPFilmDiffuse(o.world, o.normal) * _ABPFilmImmersion;
                o.uv = v.uv;
                return o;
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float3 view = i.world - _WorldSpaceCameraPos;
                float3 V = -normalize(view);
                float3 N = normalize(i.normal);
                half ndv = saturate(dot(N, V));
                half fres = 0.04h + 0.96h * pow(1 - ndv, 5);
                half h = i.uv.x;
                half level = i.tint.a;
                half3 tint = i.tint.rgb;
                half3 deep = tint * tint;

                // Looking straight into a facet crosses the glowing core; grazing facets stay dark glass.
                float3 inward = refract(-V, N, 0.66);
                float2 q = i.world.xz * 0.7 + i.world.y * 0.5 + i.uv.y * 13.0 + inward.xz * 0.3;
                half veil = lerp(1.0h, tex2D(_NoiseTex, q).r * 1.8h, _Veils);
                half grow = h * h * (3 - 2 * h);
                half core = ndv * ndv;
                half3 inner = lerp(deep, tint, core) * ((_Base + grow * (_Core * core + 0.12h)) * veil * (0.6h + i.uv.w * 0.6h));

                // Bright seams where facets meet, kept about a pixel wide at any distance.
                half across = abs(i.uv.z * 2 - 1);
                half seam = smoothstep(1 - max(fwidth(i.uv.z) * 3.0, 0.08), 1.0h, across);
                inner += tint * (seam * _Edge * (0.25h + grow));
                inner += lerp(tint, half3(1, 1, 1), 0.25h) * (_Tip * pow(h, 10));
                inner *= level;

                float3 R = reflect(-V, N);
                half3 env = GrottoEnvironment(R, 1.5) * _GrottoGlow.x;
                half4 film = GrottoScreenGlint(i.world, R, 0.05, 2.0, 0.4);
                half3 c = inner * (1 - fres) + (env * _Gloss + film.rgb * _FilmGlint) * (fres * 0.9h + 0.06h);
                // Film reflection is independent of the dimmed glow of the crystal.
                c += i.diffuse * (.12h + .42h*tint);
                return GrottoOutput(c, i.fog);
            }
            ENDCG
        }
    }
}
