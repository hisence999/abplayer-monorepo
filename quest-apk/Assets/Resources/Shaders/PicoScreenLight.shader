Shader "Hidden/ABPlayer/PicoScreenLight"
{
    Properties { _MainTex ("Source", 2D) = "black" {} }
    SubShader
    {
        Cull Off ZWrite Off ZTest Always Blend One Zero
        CGINCLUDE
        #include "UnityCG.cginc"
        sampler2D _MainTex;
        float4 _MainTex_TexelSize;
        float _Layout;
        float4 _Grid;   // columns, rows, reciprocal columns and rows
        float3 source(float2 uv)
        {
            // The AHB has the original packing and transfer function. Combine
            // the eyes AFTER decoding, never as adjacent emitters on one panel.
            float2 stride = float2(_Layout == 1 ? .5 : 1, _Layout == 2 ? .5 : 1);
            float2 guard = .5 * abs(_MainTex_TexelSize.xy);
            float2 p = clamp(uv*stride,guard,stride-guard);
            float3 c = GammaToLinearSpace(tex2Dlod(_MainTex,float4(p,0,0)).rgb);
            if (_Layout > .5)
                c = .5*(c + GammaToLinearSpace(tex2Dlod(_MainTex,float4(p + (1.0-stride),0,0)).rgb));
            // Remove the measured video black pedestal before integrating.
            return max(0, c-.0045) * 1.00452;
        }

        // A rigid lattice misses narrow moving highlights completely at
        // some positions. Stratify in both axes inside each footprint with
        // 32 different x and y offsets. Nothing varies with time.
        float4 prefilter(v2f_img i) : SV_Target
        {
            float3 flux = 0;
            float2 stepUV = _Grid.zw / 8.0;
            [loop] for (int j=0; j<4; ++j) {
                [unroll] for (int k=0; k<8; ++k) {
                    float2 offset = float2((j+.5)*.25, ((k*3)%8+.5)*.125);
                    float2 s = (float2(k,j)+offset)*float2(.125,.25);
                    flux += source(i.uv+(s-.5)*stepUV);
                }
            }
            return float4(flux/32.0,1);
        }

        // Distribute each small footprint to the surrounding four emitters.
        // Mirroring folds the edge weights back onto the display. Total flux
        // and the centre of a moving spot stay continuous across cell borders.
        // A bilinear lookup combines each 2x2 block of the 16x16 tent.
        float4 panels(v2f_img i) : SV_Target
        {
            float3 flux = 0;
            [loop] for (int j=0; j<8; ++j) {
                [unroll] for (int k=0; k<8; ++k) {
                    float2 p = 2.0*float2(k,j)-7.5;
                    float2 b = 1.0-abs(p+1.0)*.125;
                    float2 w = 1.0-abs(p)*.125+b;
                    float2 uv = i.uv+(p+b/w)*(.125*_Grid.zw);
                    uv = 1.0-abs(1.0-abs(uv));
                    flux += tex2Dlod(_MainTex,float4(uv,0,0)).rgb*(w.x*w.y);
                }
            }
            return float4(flux/64.0,1);
        }

        // Screen local, in metres. +Z points away from the viewer.
        float4 _Size; // half-size, inverse area sample count, softening radius squared
        float3 _Observer;
        float4 _Plane[64], _BaryU[64], _BaryV[64];
        int _Triangles, _TopCount;

        float3 decodeDir(float2 uv)
        {
            float2 f = uv*2-1;
            float3 v = float3(f,1.0-abs(f.x)-abs(f.y));
            v.xy -= clamp(-v.z,0.0,1.0) * (step(0.0, v.xy)*2.0-1.0);
            return normalize(v);
        }

        // The proxy is a room around the display, fixed in panel coordinates.
        // There is no head-facing film quad and no abrupt boundary at its edge.
        float receiver(float3 ray, out float3 N)
        {
            float2 margin = max(float2(1.2,1.05), .8*_Size.xy);
            float3 extent = float3(_Size.xy+margin,clamp(.48*_Size.y,.16,.45));
            float3 opposite = float3(-extent.xy,-max(3.8,3.0*_Size.y));
            // Allow leaning outside the nominal room.
            extent = max(extent, _Observer+.25);
            opposite = min(opposite, _Observer-.25);
            float3 sides = step(0.0,ray);
            float3 dist = abs(lerp(opposite,extent,sides)-_Observer) / max(abs(ray),.00001);
            float proxy = min(dist.x,min(dist.y,dist.z));
            N = normalize((1-2*sides)*saturate(1.0-(dist-proxy)*5.0));
            float nearest = 50;
            [loop] for(int i=0; i<_Triangles; ++i) {
                float3 n = _Plane[i].xyz;
                float den = dot(n,ray);
                if (abs(den) < .0001) continue;
                float distanceToPlane = -dot(_Plane[i],float4(_Observer,1))/den;
                if (distanceToPlane < .06 || distanceToPlane >= nearest) continue;
                float4 hit = float4(_Observer+ray*distanceToPlane,1);
                float2 b = float2(dot(hit,_BaryU[i]),dot(hit,_BaryV[i]));
                if (min(min(b.x,b.y),1.0-b.x-b.y) < -.0001) continue;
                nearest = distanceToPlane;
                N = den < 0 ? n : -n;
            }
            return nearest < 50 ? nearest : proxy;
        }

        float4 incident(float3 ray, float3 N, float t)
        {
            float3 p = _Observer + ray*t;
            float3 energy = 0;
            // A virtual panel radiates towards both the viewer and its backing
            // wall. Integrate finite patches rather than a second perimeter
            // light. A small effective separation keeps a flush wall continuous
            // when the user drags the screen through the measured plane.
            float front = 1.0-smoothstep(-.20,.02,p.z);
            float depth = sqrt(p.z*p.z + _Size.w);
            float contact = (depth-abs(p.z))*abs(N.z);
            float back = lerp(.80,1.0,front);
            float area = 4.0*_Size.x*_Size.y*_Size.z;
            [loop] for(int y=0;y<(int)_Grid.y;++y) {
                [loop] for(int x=0;x<(int)_Grid.x;++x) {
                    float2 uv = (float2(x,y)+.5)*_Grid.zw;
                    float3 l = float3((uv*2-1)*_Size.xy-p.xy,-p.z);
                    float r2 = dot(l,l) + _Size.w;
                    float invR = rsqrt(r2);
                    float cosOut = depth*invR;
                    float cosIn = saturate((dot(N,l)+contact)*invR);
                    // Preserve the direction of incident light. In particular,
                    // a bright top edge should not illuminate the floor with
                    // the same strength as a nearby ceiling.
                    float weight = back * (.10+.90*cosOut) * (.055+.945*cosIn);
                    float3 flux = tex2Dlod(_MainTex,float4(uv,0,0)).rgb;
                    energy += flux * (weight/r2);
                }
            }
            return float4(energy*(area/UNITY_PI), t);
        }

        float4 solve(v2f_img i) : SV_Target
        {
            float3 ray = decodeDir(i.uv);
            float3 N;
            float t = receiver(ray,N);
            // Furniture is an approximate oriented box. Fade the top into the
            // underlying receiver instead of painting a hard-edged silhouette.
            float nearT = t, blend = 0;
            float3 topN = N;
            [loop] for(int j=_Triangles; j<_Triangles+_TopCount; ++j) {
                float3 n = _Plane[j].xyz;
                float den = dot(n,ray);
                if (den >= -.04) continue;
                float d = -dot(_Plane[j],float4(_Observer,1))/den;
                if (d < .06 || d >= nearT) continue;
                float4 hit = float4(_Observer+ray*d,1);
                float2 b = float2(dot(hit,_BaryU[j]),dot(hit,_BaryV[j]));
                float2 inset = min(b,1.0-b);
                float fade = smoothstep(0.0,.12,min(inset.x,inset.y))*smoothstep(.04,.18,-den);
                if (fade <= 0) continue;
                blend = fade;
                nearT = d;
                topN = n;
            }
            if (blend >= 1) { t = nearT; N = topN; }
            float4 light = incident(ray,N,t);
            [branch] if (blend > 0 && blend < 1)
                return lerp(light,incident(ray,topN,nearT),blend);
            return light;
        }

        // Soften the low-resolution receiver boundary only. A bilinear tap
        // between two just-touching surfaces otherwise produces a moving
        // staircase at the bottom of a table. Never filter the video here.
        float4 diffuse(v2f_img i) : SV_Target
        {
            float4 total = 0;
            [unroll] for (int y=-1; y<=1; y++) {
                [unroll] for (int x=-1; x<=1; x++) {
                    float2 p = i.uv + 1.5*float2(x,y)*_MainTex_TexelSize.xy;
                    total += tex2Dlod(_MainTex,float4(p,0,0))*((2-abs(x))*(2-abs(y)));
                }
            }
            return total*(1.0/16.0);
        }
        ENDCG
        Pass
        {
            CGPROGRAM
            #pragma target 3.5
            #pragma vertex vert_img
            #pragma fragment prefilter
            ENDCG
        }

        Pass
        {
            CGPROGRAM
            #pragma target 3.5
            #pragma vertex vert_img
            #pragma fragment solve
            ENDCG
        }
        Pass
        {
            CGPROGRAM
            #pragma target 3.5
            #pragma vertex vert_img
            #pragma fragment panels
            ENDCG
        }
        Pass
        {
            CGPROGRAM
            #pragma target 3.5
            #pragma vertex vert_img
            #pragma fragment diffuse
            ENDCG
        }

    }
}
