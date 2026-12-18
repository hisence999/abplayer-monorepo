Shader "Crystal Grotto/Pool"
{
    Properties
    {
        [NoScaleOffset] _RippleTex ("Ripple slopes", 2D) = "gray" {}
        [NoScaleOffset] _NoiseTex ("Noise", 2D) = "gray" {}
        _PoolShape ("Pool centre (xy) and radii (zw), m", Vector) = (0, 5.6, 6.5, 4.6)
        _Ripple ("Surface ripples", Range(0, 0.2)) = 0.025
        _Drops ("Drip rings", Range(0, 1)) = 0.7
        _Mirror ("Mirror", Range(0, 1)) = 0.5
        _Blur ("Cave reflection blur (mip)", Range(0, 6)) = 0.6
        [Header(Film reflection)]
        _FilmReflect ("Brightness", Range(0, 1)) = 0.6
        _FilmBlur ("Blur (rad)", Range(0, 0.3)) = 0.03
        _FilmMinLod ("Minimum mip", Range(0, 7)) = 2.5
        _FilmCover ("Max cover", Range(0, 1)) = 0.5
        [Header(Bioluminescence)]
        _Deep ("Deep water", Color) = (0.0, 0.05, 0.07, 1)
        [HDR] _Shallow ("Shallow glow", Color) = (0.0, 0.35, 0.33, 1)
        [HDR] _Shore ("Shoreline glow", Color) = (0.2, 1.0, 0.85, 1)
        _ShoreWidth ("Shoreline width (m)", Range(0.005, 0.3)) = 0.025
        [HDR] _Plankton ("Plankton", Color) = (0.35, 1.0, 1.0, 1)
        _PlanktonDensity ("Plankton density", Range(0, 1)) = 0.15
    }
    SubShader
    {
        // Mask the submerged floor before its triplanar rock shading runs.
        Tags { "Queue"="Geometry+3" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "GrottoCommon.cginc"

            sampler2D _RippleTex, _NoiseTex;
            float4 _PoolShape;
            float _Ripple, _Drops, _Mirror, _Blur, _FilmReflect, _FilmBlur, _FilmMinLod, _FilmCover, _ShoreWidth, _PlanktonDensity;
            half4 _Deep, _Shallow, _Shore, _Plankton;

            // uv.x: water depth at the vertex in metres, negative where the rock is above the water.
            struct Vertex { float4 vertex : POSITION; float4 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster
            {
                float4 pos : SV_POSITION;
                float3 world : TEXCOORD0;
                float depth : TEXCOORD1;
                half4 fog : TEXCOORD2;
                half4 incidentWave : TEXCOORD3;
                half4 diffuseLevel : TEXCOORD4;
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
                o.depth = v.uv.x;
                half wave = GrottoWave(o.world);
                o.fog = GrottoFog(o.world, wave);
                o.incidentWave = half4(GrottoIncident(o.world), wave);
                o.diffuseLevel = half4(GrottoFilmIrradiance(o.world, float3(0, 1, 0)), GrottoGlowLevel(0.4, wave));
                return o;
            }

            // Drips from the roof. Each ring stirs the plankton it passes, so it glows.
            float2 Drops(float2 xz, float t, out half crest)
            {
                float2 slope = 0;
                crest = 0;
                [unroll] for (int k = 0; k < 3; k++)
                {
                    float phase = t / (3.1 + k * 1.7) + k * 0.41;
                    float age = frac(phase);
                    float2 h = GrottoHash22(float2(floor(phase), k * 13.0 + 5.0));
                    float2 o = xz - (_PoolShape.xy + (h * 2 - 1) * _PoolShape.zw * 0.6);
                    // Outside the ring the Gaussian is below 0.000001.
                    float bound = age * 1.8 + 0.85;
                    UNITY_BRANCH if (dot(o, o) > bound * bound) continue;
                    float d = length(o) + 1e-4;
                    float x = d - age * 1.8;
                    float ring = exp(-x * x * 20.0) * (1 - age) * (1 - age);
                    slope += o / d * (sin(x * 26.0) * ring);
                    crest += ring * smoothstep(0.0, 0.05, age);
                }
                return slope * 0.06;
            }

            // Specks of plankton that drift and blink. Each one is widened to at least a pixel and
            // dimmed to match, so they do not shimmer.
            half Plankton(float2 xz, float t)
            {
                float2 g = xz * 5.0 + float2(t * 0.05, t * 0.03);
                float pixel = length(fwidth(g));
                float2 cell = floor(g);
                float h = GrottoHash12(cell);
                float2 o = g - cell - (GrottoHash22(cell + 7.0) * 0.7 + 0.15);
                float r2 = 0.0025;
                float w2 = r2 + pixel * pixel * 0.5;
                half blink = 0.5h + 0.5h * sin(t * (0.7 + h * 3.0) + h * 40.0);
                return step(h, _PlanktonDensity) * blink * blink * (r2 / w2) * exp(-dot(o, o) / w2);
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float t = _GrottoTime;
                float2 xz = i.world.xz;
                float2 slope = ((tex2D(_RippleTex, xz * 0.21 + t * float2(0.012, 0.007)).xy * 2 - 1) * 0.6
                             + (tex2D(_RippleTex, xz * 0.57 + t * float2(-0.010, 0.016)).xy * 2 - 1) * 0.4) * _Ripple;
                half crest;
                slope += Drops(xz, t, crest) * _Drops;
                float3 N = normalize(float3(-slope.x, 1, -slope.y));

                float3 view = i.world - _WorldSpaceCameraPos;
                float dist = length(view);
                float3 V = view / dist;
                float3 R = reflect(V, N);
                R = normalize(float3(R.x, max(R.y, 0.005), R.z));
                float cosT = saturate(-dot(V, N));
                half fres = 0.02h + 0.98h * pow(1 - cosT, 5);
                fres = lerp(fres, 1, _Mirror);

                half level = i.diffuseLevel.a;
                half3 env = GrottoEnvironment(R, _Blur + dist * 0.05) * level;
                half4 film = GrottoScreenStreak(i.world, R, _FilmBlur + length(slope) * 0.8, _FilmMinLod, 0.9, 0.3);
                half3 reflection = env * (1 - film.a * _FilmCover) + film.rgb * _FilmReflect;

                half depth = max(i.depth, 0);
                half3 incident = i.incidentWave.rgb;
                half3 body = _Deep.rgb * 0.05h + GrottoLitTint(_Shallow.rgb, incident) * (exp(-depth * 6.0) * 0.04h * level)
                           + i.diffuseLevel.rgb * 0.03h;
                half3 c = body * (1 - fres) + reflection * fres;

                half n = tex2D(_NoiseTex, xz * 0.6 + t * 0.02).r;
                half shore = exp(-depth / _ShoreWidth) * (0.4h + n);
                half stir = 0.25h + crest * 4.0h + i.incidentWave.a * 3.0h + _GrottoPulse.y * 2.0h;
                c += GrottoLitTint(_Shore.rgb, incident) * (shore * level * 0.35h)
                   + GrottoLitTint(_Plankton.rgb, incident) * (Plankton(xz, t) * stir * _GrottoGlow.x);
                return GrottoOutput(c, i.fog);
            }
            ENDCG
        }
    }
}
