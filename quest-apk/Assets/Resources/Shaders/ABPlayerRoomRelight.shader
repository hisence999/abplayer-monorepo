Shader "Hidden/ABPlayer/RoomRelight3D"
{
    Properties
    {
        _FilteredSmooth32Tex ("Filtered Smooth 32 Tex", 2D) = "black" {}
        _ScreenCenter ("Screen Center", Vector) = (0, 1.5, 2, 0)
        _ScreenRight ("Screen Right", Vector) = (1, 0, 0, 0)
        _ScreenUp ("Screen Up", Vector) = (0, 1, 0, 0)
        _ScreenEmitDir ("Screen Emit Dir", Vector) = (0, 0, -1, 0)
        _ScreenHalfSize ("Screen Half Size", Vector) = (0.96, 0.54, 0, 0)
        _ScreenAmbientColor ("Screen Ambient Color", Color) = (1, 1, 1, 1)
        _DimAmount ("Dim Amount", Range(0, 1)) = 0.6
        _VideoEnergy ("Video Energy", Range(0, 1)) = 0.6
        _MasterWeight ("Master Weight", Range(0, 1)) = 0
        _FarShadowStrength ("Far Shadow Strength", Range(0, 1)) = 0
        _DirectionalBounce ("Directional Bounce", Range(0, 1)) = 0.28
        _UseUvEdgeFeather ("Use UV Edge Feather", Range(0, 1)) = 0
    }
    SubShader
    {
        Tags
        {
            "Queue"="Background+500"
            "RenderType"="Transparent"
            "IgnoreProjector"="True"
        }

        // Renders before SpatialVideoGlowing (Geometry) and OVROverlay underlay punch-outs
        // so scanned-room mesh inaccuracy never occludes video or UI.
        // BlendOp Max makes overlapping mesh triangles idempotent (zero X-ray overdraw seams);
        // Cull Off ensures no semantic ceiling/wall face is dropped by winding differences.
        Cull Off
        ZWrite Off
        ZTest LEqual
        Blend One One
        BlendOp Max

        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "UnityCG.cginc"

            sampler2D _FilteredSmooth32Tex;
            float4 _ScreenCenter;
            float4 _ScreenRight;
            float4 _ScreenUp;
            float4 _ScreenEmitDir;
            float4 _ScreenHalfSize;
            float4 _ScreenAmbientColor;
            float _DimAmount;
            float _VideoEnergy;
            float _MasterWeight;
            float _FarShadowStrength;
            float _DirectionalBounce;
            float _UseUvEdgeFeather;

            struct appdata
            {
                float4 vertex : POSITION;
                float3 normal : NORMAL;
                float2 uv : TEXCOORD0;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };

            struct v2f
            {
                float4 pos : SV_POSITION;
                float3 worldPos : TEXCOORD0;
                float3 worldNormal : TEXCOORD1;
                float2 uv : TEXCOORD2;
                UNITY_VERTEX_OUTPUT_STEREO
            };

            v2f vert(appdata v)
            {
                v2f o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(v2f, o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.worldPos = mul(unity_ObjectToWorld, v.vertex).xyz;
                o.worldNormal = UnityObjectToWorldNormal(v.normal);
                o.uv = v.uv;
                return o;
            }

            fixed4 frag(v2f i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float master = saturate(_MasterWeight);
                if (master <= 0.001) return fixed4(0, 0, 0, 0);

                float halfW = max(_ScreenHalfSize.x, 0.1);
                float halfH = max(_ScreenHalfSize.y, 0.1);

                float3 rel = i.worldPos - _ScreenCenter.xyz;
                float lx = dot(rel, _ScreenRight.xyz);
                float ly = dot(rel, _ScreenUp.xyz);

                float2 clamped = clamp(float2(lx, ly), -float2(halfW, halfH), float2(halfW, halfH));
                float3 closest = _ScreenCenter.xyz + _ScreenRight.xyz * clamped.x + _ScreenUp.xyz * clamped.y;
                float3 toLight = closest - i.worldPos;
                float dist2 = dot(toLight, toLight);
                float dist = sqrt(max(dist2, 1e-4));
                float3 L = toLight / dist;

                float3 N = normalize(i.worldNormal);
                // Keep normal modulation gentle so scanned mesh facets never pop out as sharp polygons.
                float ndotl = saturate(dot(N, L) * 0.28 + 0.72);

                // Broad forward screen emission lobe + soft ambilight spill onto walls behind/beside the screen.
                float cosEmit = dot(-L, _ScreenEmitDir.xyz);
                float emitLobe = lerp(0.55, 1.0, smoothstep(-0.45, 0.35, cosEmit));

                // Smoothly fade spatial bounce to exact zero far from the screen and along each
                // semantic wall/ceiling polygon's outer UV border so finite scan quads never show hard edges.
                float reachFade = smoothstep(3.4, 0.9, dist);
                float edgeX = smoothstep(0.0, 0.24, min(i.uv.x, 1.0 - i.uv.x));
                float edgeY = smoothstep(0.0, 0.24, min(i.uv.y, 1.0 - i.uv.y));
                float edgeFeather = lerp(1.0, edgeX * edgeY, saturate(_UseUvEdgeFeather));
                float areaScale = max(0.45, halfW * halfH * 2.2);
                float atten = areaScale / (dist2 + 0.50 + areaScale * 0.42);
                float irradiance = saturate(atten * ndotl * emitLobe * 2.05) * reachFade * edgeFeather;

                // Match SpatialVideoGlowing.shader border UV layout in _FilteredSmooth32Tex
                // (0.125 = left, 0.375 = top, 0.625 = right, 0.875 = bottom).
                float2 scaled = float2(lx * (halfH + 0.0001) / halfW, ly);
                float2 ab = abs(scaled);
                float denom = max(max(ab.x, ab.y), 0.0001);
                float z = sign(scaled.x) * sign(scaled.y) * min(ab.x, ab.y) / denom;
                float u = ab.y < ab.x
                    ? (scaled.x < 0.0 ? 0.125 : 0.625) - 0.125 * z
                    : (scaled.y > 0.0 ? 0.375 : 0.875) + 0.125 * z;

                // Both _ScreenAmbientColor and edgeCol are already radiance-weighted (0 on pure black),
                // so do NOT multiply by _VideoEnergy again (preserves strong local edge light on dark frames).
                float3 edgeCol = tex2D(_FilteredSmooth32Tex, float2(u, 0.5)).rgb;
                float edgeMix = smoothstep(0.12, 0.80, length(float2(lx / halfW, ly / halfH)));
                float3 dirCol = lerp(_ScreenAmbientColor.rgb, edgeCol, edgeMix * 0.88);
                // Blend a luminous broad-spectrum carrier so primary-color edges read as bright light, not muddy dye.
                float dirLuma = dot(dirCol, float3(0.2126, 0.7152, 0.0722));
                float dirPeak = max(dirCol.r, max(dirCol.g, dirCol.b));
                float3 dirLight = lerp((0.55 * dirLuma + 0.45 * dirPeak).xxx, dirCol, 0.76);

                float dim = saturate(_DimAmount);

                // Pure additive directional screen light only (zero dark shadow-mask cutouts, which would
                // expose jagged scan-mesh holes and overlapping furniture silhouettes when looking away).
                // Dark ambient room tone is already handled seamlessly by PassThroughRelight's LUT + colorScale.
                float bounceGain = irradiance * _DirectionalBounce * lerp(0.35, 1.0, dim);
                float3 glowRgb = dirLight * bounceGain;
                float glowLuma = dot(glowRgb, float3(0.2126, 0.7152, 0.0722));
                float outAlpha = saturate(glowLuma * 0.08) * master;
                return fixed4(glowRgb * master, outAlpha);
            }
            ENDCG
        }
    }
}
