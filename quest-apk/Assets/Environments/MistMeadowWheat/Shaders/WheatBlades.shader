Shader "Mist Meadow Wheat/Windblown Wheat Blades"
{
    Properties
    {
        _WindStrength ("Wind bend strength", Range(0, 2.0)) = 0.95
        _GoldenMix ("Wheat gold mix (0=lush, 1=golden)", Range(0, 1)) = 0.22
        _WaveHighlight ("Wind wave sheen", Range(0, 1.5)) = 0.85
        _Translucency ("Sun backlight glow", Range(0, 1.5)) = 0.62
        _RootShadow ("Root ambient occlusion", Range(0.2, 0.95)) = 0.56
        _Exposure ("Meadow brightness", Range(0.5, 1.6)) = 1.04
    }
    SubShader
    {
        Tags { "Queue"="Geometry+5" "RenderType"="Opaque" "IgnoreProjector"="True" }
        Pass
        {
            Cull Off
            ZWrite On
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "WheatAtmosphere.cginc"

            half _WindStrength, _GoldenMix, _WaveHighlight, _Translucency, _RootShadow, _Exposure;
            float _WheatArrival;

            struct Vertex
            {
                float4 vertex : POSITION;
                float3 normal : NORMAL;
                float2 uv0    : TEXCOORD0; // x: height t (0..1), y: lateral (-1..1)
                float2 uv1    : TEXCOORD1; // x: blade length (m), y: wheat head mask (0..1)
                half4  color  : COLOR;     // r: warm variance, g: phase, b: clump shade, a: wind flex
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct Raster
            {
                float4 pos    : SV_POSITION;
                half4  air    : TEXCOORD0;
                half4  light  : TEXCOORD1; // rgb: lit linear color, a: height t
                half3  detail : TEXCOORD2; // x: lateral, y: wheatMask, z: gust
                half3  filmLight : TEXCOORD3;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);

                float t = saturate(v.uv0.x);
                float side = v.uv0.y;
                float bladeLen = max(v.uv1.x, 0.14);
                float wheatMask = v.uv1.y;
                float flex = lerp(0.58, 1.32, v.color.a);
                float phase = v.color.g * 6.2831853;

                float3 wind = WheatWindField(v.vertex.xz);
                float gust = wind.x;
                if (_WheatArrival > 0.0 && _WheatArrival < 1.0)
                {
                    // A soft moving front bends stems in the same order as the reveal.
                    float2 radial = v.vertex.xz / max(length(v.vertex.xz), 0.5);
                    float lag = _WheatArrival - (0.49 + 0.235*radial.x + 0.07*(1.0-radial.y));
                    float crest = saturate(1.0 - lag*lag*39.0);
                    gust = saturate(gust + 0.58*crest*crest*(1.0-smoothstep(0.76,1.0,_WheatArrival)));
                }
                float fine = wind.y;
                float crossWave = wind.z;

                float strength = _WindStrength * WheatWindStrength();
                float now = WheatNow() * WheatWindSpeed();

                float flutter = sin(now * (2.5 + v.color.r * 1.4) + phase) * 0.075 + fine * 0.095;

                // Graceful arc-preserving bend that rolls cleanly across the field.
                float bendAngle = clamp((0.10 + gust * 0.78 + flutter * (0.45 + 0.55 * gust)) * strength * flex, -0.20, 1.22);
                float tipCurve = pow(t, 1.65);
                float localAngle = bendAngle * tipCurve;

                float2 wDir = WheatWindDir();
                float2 wPerp = float2(-wDir.y, wDir.x);

                float push = sin(localAngle) * bladeLen * 0.76;
                float drop = (1.0 - cos(localAngle)) * bladeLen * 0.68;
                float sidePush = (crossWave * 0.11 + sin(now * 1.85 + phase * 1.7) * 0.045) * tipCurve * bladeLen * strength * flex;

                float3 pos = v.vertex.xyz;
                pos.xz += wDir * push + wPerp * sidePush;
                pos.y -= drop;

                // Smoothly sink farthest blades past 62m into the distant rolling grass terrain so no seam appears.
                float3 eye = WheatLocalEye();
                float dist = length(pos - eye);
                float farSink = smoothstep(60.0, 82.0, dist);
                pos.y -= farSink * bladeLen * 0.85 * t;

                o.pos = UnityObjectToClipPos(float4(pos, 1.0));

                // Stylised painterly normal: heavily upward-biased and tilted by wind waves.
                float3 bentDir = normalize(float3(wDir.x * sin(localAngle), cos(localAngle), wDir.y * sin(localAngle)));
                float3 geoN = normalize(v.normal);
                float3 N = normalize(lerp(geoN, bentDir, 0.76));

                float3 sunDir = WheatSunDir();
                float3 viewDir = normalize(eye - pos);

                float2 macroPatch = WheatMacroField(v.vertex.xz);
                half golden = saturate(_GoldenMix + _WheatGoldenMix);
                half3 rootCol, midCol, tipCol, crestCol;
                WheatPalette(macroPatch, golden, rootCol, midCol, tipCol, crestCol);

                half bladeWarm = v.color.r;
                half3 warmTint = lerp(WheatSRGB(0.84h, 1.03h, 0.90h), WheatSRGB(1.16h, 1.03h, 0.74h), bladeWarm);
                half3 baseGrad = lerp(rootCol, midCol, smoothstep(0.0, 0.52, t));
                baseGrad = lerp(baseGrad, tipCol, smoothstep(0.45, 1.0, t));
                baseGrad *= warmTint;

                // Plump golden-amber wheat ears rising through the green blades.
                half3 headCol = lerp(WheatSRGB(0.82h, 0.70h, 0.32h), WheatSRGB(0.99h, 0.91h, 0.56h), saturate((t - 0.55h) * 2.1h + bladeWarm * 0.25h));
                half3 albedo = lerp(baseGrad, headCol, wheatMask);

                // Wind wave crest tint: pressed-down blades catch bright warm-gold sky light.
                half crestFactor = gust * smoothstep(0.20, 0.95, t) * _WaveHighlight;
                albedo = lerp(albedo, lerp(crestCol, headCol * 1.12h, wheatMask), saturate(crestFactor * 0.50h));

                // Soft wrapped morning sunlight + rich sky hemisphere fill (keeps roots green, never muddy black).
                half ndl = saturate(dot(N, sunDir) * 0.58h + 0.42h);
                half3 sunLight = WheatSRGB(1.00h, 0.95h, 0.82h) * (0.44h + 0.68h * ndl);
                half3 skyLight = WheatSRGB(0.56h, 0.76h, 0.90h) * (0.34h + 0.20h * saturate(N.y * 0.5h + 0.5h));

                // Subsurface backlit glow across blade tips and wheat ears.
                half backDot = pow(saturate(dot(-viewDir, sunDir) * 0.72h + 0.28h), 2.8h);
                half rimUp = pow(1.0h - saturate(abs(dot(N, viewDir))), 2.2h);
                half sssMask = smoothstep(0.28, 1.0, t) * (0.28h + 0.60h * backDot + 0.28h * rimUp);
                half3 sssColor = WheatSRGB(0.96h, 0.91h, 0.44h) * (sssMask * _Translucency * (0.42h + 0.58h * gust));

                half rootAo = lerp(_RootShadow, 1.0h, smoothstep(0.0, 0.70, t));
                half clumpShade = lerp(0.86h, 1.10h, v.color.b);

                float3 halfVec = normalize(sunDir + viewDir);
                half sheen = pow(saturate(dot(N, halfVec)), 12.0h) * gust * smoothstep(0.38, 1.0, t) * _WaveHighlight * 0.26h;
                half3 sheenCol = WheatSRGB(1.00h, 0.96h, 0.78h) * sheen;

                half3 lit = albedo * (sunLight + skyLight) * rootAo * clumpShade + (sssColor + sheenCol) * rootAo;
                lit *= _Exposure;

                if (_WheatScreenTint.a > 0.001)
                {
                    lit = lerp(lit, lit * (0.72h + _WheatScreenTint.rgb * 0.55h), _WheatScreenTint.a * 0.4h);
                }

                o.light = half4(lit, t);
                o.detail = half3(side, wheatMask, gust);
                o.air = WheatAirAt(pos);
                float3 worldPos = mul(unity_ObjectToWorld, float4(pos, 1.0)).xyz;
                half3 bladeBounce = WheatFilmGroundLight(worldPos, albedo);
                half3 airBounce = WheatFilmMistLight(worldPos, normalize(worldPos - _WorldSpaceCameraPos)) * (1.0h - o.air.a) * 0.60h;
                o.filmLight = bladeBounce * o.air.a + airBounce;
                return o;
            }

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                half3 col = i.light.rgb;
                half side = i.detail.x;
                half wheatMask = i.detail.y;
                half t = i.light.a;

                // Subtle leaf midrib + woven wheat-ear kernel shading.
                half ridge = 1.0h - abs(side) * 0.08h;
                half kernel = lerp(1.0h, 0.88h + 0.20h * sin(t * 58.0h + abs(side) * 4.5h), wheatMask * 0.85h);
                col *= ridge * kernel;

                half3 blended = lerp(i.air.rgb, col, i.air.a);
                return half4(WheatSoftClamp(WheatApplyRuntimeAtmosphere(WheatToneMap(blended)) + i.filmLight), 1.0h);
            }
            ENDCG
        }
    }
}
