Shader "Hidden/ABPlayer/EnvironmentTransition"
{
    Properties
    {
        _SourceCube ("Outgoing space", Cube) = "" {}
        _Accent ("Destination light", Color) = (0.3,0.8,0.9,1)
        _Progress ("Arrival", Range(0,1)) = 0
        _Profile ("Environment", Float) = 0
        _Mode ("Return / enter / cross", Float) = 0
        _Radiance ("Light gain", Float) = 1
        [HideInInspector] _SrcAlpha ("Source alpha factor", Float) = 1
    }
    SubShader
    {
        // Above the scene (<=2750), below the 2D underlay cutout (2880), 3D mesh and UI.
        // For MR, attenuate RGB and alpha together. Between virtual spaces keep alpha solid.
        Tags { "Queue"="Transparent-140" "RenderType"="Transparent" "IgnoreProjector"="True" }
        Cull Off ZWrite Off ZTest Always
        Blend One OneMinusSrcAlpha, [_SrcAlpha] OneMinusSrcAlpha
        Pass
        {
            CGPROGRAM
            #pragma target 3.5
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #pragma multi_compile_local __ ABP_CODE_RAIN
            #include "UnityCG.cginc"

            samplerCUBE _SourceCube;
            half4 _Accent;
            float4 _Heading; // forward.xz, ground height, optional cave radius
            float3 _Capture;
            float _Progress, _Profile, _Mode;
            half _Radiance;

            struct Vertex { float4 vertex : POSITION; UNITY_VERTEX_INPUT_INSTANCE_ID };
            struct Raster { float4 pos : SV_POSITION; float3 world : TEXCOORD0; UNITY_VERTEX_OUTPUT_STEREO };

            Raster vert(Vertex v)
            {
                Raster o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_OUTPUT(Raster,o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.pos = UnityObjectToClipPos(v.vertex);
                o.world = mul(unity_ObjectToWorld, v.vertex).xyz;
                return o;
            }

            // Per-eye reprojection onto a ground plane and, in the cave, a curved
            // wall. The sky, including the horizon, has no translational parallax.
            float3 outgoingRay(float3 ray, float3 eye)
            {
                float height = max(eye.y - _Heading.z, 0.35);
                float invDepth = max(0.0, -ray.y) / height;
                if (_Heading.w > 0.0) invDepth = max(invDepth, rcp(max(1.0, _Heading.w)));
                return ray + (eye - _Capture) * invDepth;
            }

            // A wide, soft edge with a different order of arrival for each scene.
            // Coordinates are angular and fixed to the room, even if the viewer turns.
            float reveal(float3 d, float p, out half3 glint)
            {
                float f = dot(d.xz, _Heading.xy);
                float x = dot(d.xz, float2(_Heading.y, -_Heading.x));
                float y = d.y;
                float side = abs(x) + 0.45 * (1.0 - f);
                float ripple = sin(7.0*x + 4.0*y + 2.0*f) * 0.021
                             + sin(13.0*y - 3.0*x + 2.5*p) * 0.018;
                float center, width;
                half3 light = _Accent.rgb;
                if (_Mode < -0.5)
                {
                    // Real surroundings first at the sides, screen surround last.
                    center = 0.22 + 0.53 * smoothstep(0.18, 1.0, f);
                    width = 0.24;
                    light *= 0.20h;
                }
                else if (_Profile < 1.5)
                {
                    // Pool first. The two crystal banks catch the pulse a beat apart.
                    center = 0.16 + 0.24*side + 0.32*abs(y+0.24) + 0.07*x;
                    width = 0.215;
                    light = lerp(light, half3(0.72,0.24,0.75), smoothstep(0.2,0.75,abs(x)));
                }
                else if (_Profile < 2.5)
                {
                    // A seam of sunset before the high sky and the lower cloud deck.
                    center = 0.15 + 0.15*side + 0.48*smoothstep(0.0,0.84,abs(y-0.02));
                    width = 0.245;
                    light = half3(1.0,0.49,0.19);
                }
                else if (_Profile < 3.5)
                {
                    // The reflection is visible while the previous sky is still present.
                    center = 0.13 + 0.18*side + 0.10*abs(y+0.33)
                           + 0.37*smoothstep(-0.19,0.10,y) + 0.11*smoothstep(0.10,0.80,y);
                    width = 0.175;
                    light *= lerp(1.0h, 0.32h, smoothstep(-0.25,0.12,y));
                }
                else if (_Profile < 4.5)
                {
                    // A single travelling wind front, followed by the open sky.
                    center = 0.34 + 0.235*x + 0.27*smoothstep(-0.20,0.40,y)
                           + 0.07*(1.0-f) + 0.04*sin(7.0*y+4.0*x);
                    width = 0.22;
                }
                else if (_Profile < 5.5)
                {
                    // A shallow fog bank opens to reveal sharp nearby grass last.
                    center = 0.16 + 0.12*side + 0.49*smoothstep(0.01,0.76,abs(y));
                    width = 0.27;
                    light = half3(0.58,0.71,0.67);
                }
                else if (_Profile < 6.5)
                {
                    // A shaft of window light across the bench.
                    center = 0.42 + 0.30*x - 0.16*y + 0.09*(1.0-f);
                    width = 0.22;
                }
                else if (_Profile < 7.5)
                {
                    // Velvet curtains draw apart from the screen.
                    center = 0.13 + 0.49*side + 0.09*abs(y);
                    width = 0.21;
                }
                else if (_Profile < 8.5)
                {
                    // A single studio line scan from the monitor bank to the desk.
                    center = 0.39 - 0.28*y + 0.14*side + 0.055*(1.0-f);
                    width = 0.16;
                }
                else if (_Profile < 9.5)
                {
                    // Cool window light meets warm reflections low on the crossing.
                    center = 0.14 + 0.36*abs(y+0.16) + 0.24*side + 0.07*(1.0-f);
                    width = 0.23;
                    light = lerp(light, half3(1.0,0.48,0.16), smoothstep(0.17,0.55,-y));
                }
                else
                {
                    // The runway lights up first, then the wave reaches both stands and the roof.
                    float sweep = 1.0 - f;
                    center = 0.16 + 0.32*sweep + 0.21*abs(y+0.14);
                    width = 0.19;
                    light = lerp(half3(1.0,0.51,0.20), light, smoothstep(0.02,0.56,sweep));
                }
                center = clamp(center + ripple, 0.11, 0.86);
                float amount = smoothstep(max(0.0,center-width), min(1.0,center+width), p);
                float edge = 4.0 * amount * (1.0-amount);
                glint = light * (edge * edge * 0.054h * _Radiance);
                return amount;
            }

            #if defined(ABP_CODE_RAIN)
            float hash(float2 p)
            {
                float3 v = frac(p.xyx * float3(0.1031,0.1030,0.0973));
                v += dot(v, v.yzx + 33.33);
                return frac((v.x+v.y)*v.z);
            }

            // 16 hand-packed 3x5 glyphs. Stable columns, no random frame flicker.
            half3 codeRain(float3 d, float p, float amount)
            {
                float2 uv = float2(atan2(d.x,d.z) * 0.15915494 + 0.5,
                                   asin(clamp(d.y,-1.0,1.0)) * 0.31830989 + 0.5);
                float col = floor(uv.x*192.0);
                float seed = hash(float2(col,5.7));
                float wave = 4.0*amount*(1.0-amount);
                float cover = smoothstep(0.0,0.32,p)*(1.0-smoothstep(0.53,0.96,p));
                float density = (0.09 + 0.60*cover) * (0.53 + 0.47*wave);
                float visible = (1.0-smoothstep(density,density+0.08,seed)) *
                    smoothstep(0.0,0.10,p) * (1.0-smoothstep(0.65,0.94,p)) *
                    (1.0-smoothstep(0.88,0.997,abs(d.y))) * smoothstep(-0.75,-0.15,d.y);
                if (visible <= 0.001) return 0;
                float speed = 4.0 + 4.0*hash(float2(col,9.1));
                float2 q = float2(uv.x*192.0,uv.y*58.0 + seed*19.0 + p*speed);
                float train = frac((floor(q.y) - p*speed*0.35)*0.08333);
                const uint glyphs[16] = { 31599u,29850u,29671u,31207u,18925u,31183u,31695u,9383u,31727u,31215u,23530u,15049u,29263u,15211u,29391u,4815u };
                uint digit = min(15u, (uint)(hash(floor(q))*16.0));
                float2 cell = (frac(q)-0.5)*float2(4.8,-6.7)+float2(1.5,2.5);
                float2 px = floor(cell);
                uint bit = (uint)clamp(px.x+px.y*3.0,0.0,14.0);
                float ink = (float)((glyphs[digit] >> bit) & 1u);
                float2 dist = abs(frac(cell)-0.5);
                ink *= (1.0-smoothstep(0.26,0.50,max(dist.x,dist.y)));
                ink *= step(0.0,min(cell.x,cell.y)) * step(max(cell.x-3.0,cell.y-5.0),-0.001);
                half3 green = lerp(half3(0.035,0.68,0.28),half3(0.43,1.0,0.68),1.0-smoothstep(0.0,0.13,train));
                return green * (visible * (0.30+0.70*wave) * (1.0-train) *
                    (0.012+0.65*ink) * _Radiance);
            }
            #endif

            half4 frag(Raster i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                float3 eye = _WorldSpaceCameraPos;
                float3 ray = normalize(i.world - eye);
                // The first draw (and any staged warm-up frames) has no reveal
                // or code rain yet. Only the outgoing world contributes.
                UNITY_BRANCH if (_Progress <= 0.0)
                {
                    if (_Mode > 0.5) return half4(texCUBE(_SourceCube, outgoingRay(ray,eye)).rgb,1);
                    return half4(0,0,0,_Mode < -0.5 ? 0 : 1);
                }
                half3 glint;
                float amount = reveal(ray, _Progress, glint);
                half mask = _Mode < -0.5 ? amount : 1.0 - amount;
                half3 rgb = glint;
                if (_Mode > 0.5)
                    rgb += texCUBE(_SourceCube, outgoingRay(ray, eye)).rgb * mask;
                #if defined(ABP_CODE_RAIN)
                if (_Mode >= 0.0 && _Progress < .94)
                    rgb += codeRain(normalize(ray + (eye - unity_ObjectToWorld._m03_m13_m23) / 9.0), _Progress, amount);
                #endif
                return half4(rgb,mask);
            }
            ENDCG
        }
    }
}
