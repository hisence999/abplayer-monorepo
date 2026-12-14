Shader "Hidden/ABPlayer/PassthroughWindowHistory"
{
    Properties
    {
        _MainTex ("Main Tex", 2D) = "black" {}
        _LeftTex ("Left Tex", 2D) = "black" {}
        _RightTex ("Right Tex", 2D) = "black" {}
        _PanoTex ("Pano Tex", 2D) = "black" {}
        _CapturedFrameFeather ("Captured Frame Feather", Float) = 0.02
        _ExtensionScale ("Camera image extension", Float) = 1
        _PanoMode ("Pano Mode", Float) = 0
        _PanoLongitude ("Pano Longitude Radians", Float) = 3.14159265
        _PanoZoom ("Pano Zoom", Float) = 1
        _BlendWeight ("Blend Weight", Range(0.05, 1)) = 0.28
    }
    SubShader
    {
        Cull Off ZWrite Off ZTest Always
        Pass
        {
            CGPROGRAM
            #pragma vertex vert_img
            #pragma fragment frag
            #include "UnityCG.cginc"
            #pragma target 3.0
            sampler2D _MainTex, _LeftTex, _RightTex, _PanoTex;
            float4 _LeftCorners[4], _RightCorners[4], _PanoCorners[4], _Available;
            float _HasPrevious, _CapturedFrameFeather, _ExtensionScale, _BlendWeight;
            float _PanoMode, _PanoLongitude, _PanoZoom;
            float3 projected(float4 a, float4 b, float4 c, float4 d, float2 p)
            {
                return lerp(lerp(a.xyz,d.xyz,p.x),lerp(b.xyz,c.xyz,p.x),p.y);
            }
            float confidence(float3 q, out float2 uv)
            {
                uv=(q.xy/max(q.z,.05)-.5)/max(1,_ExtensionScale)+.5;
                float2 edges=min(uv,1-uv);
                return smoothstep(.08,.22,q.z)*smoothstep(0,max(.00001,_CapturedFrameFeather),min(edges.x,edges.y));
            }
            fixed4 frag(v2f_img i) : SV_Target
            {
                if (_PanoMode > 0.5)
                {
                    float3 dir = projected(_PanoCorners[0], _PanoCorners[1], _PanoCorners[2], _PanoCorners[3], i.uv);
                    float lenSq = dot(dir, dir);
                    float3 v = lenSq > 1e-8 ? (dir * rsqrt(lenSq)) : float3(0.0, 0.0, 1.0);
                    float zoom = clamp(_PanoZoom > 0.01 ? _PanoZoom : 1.0, 0.55, 2.0);
                    float3 q = v;
                    if (abs(zoom - 1.0) > 0.0005)
                    {
                        float d = (1.0 / zoom) - 1.0;
                        float dv = d * v.z;
                        float disc = max(dv * dv + (1.0 - d * d), 0.0);
                        float t = dv + sqrt(disc);
                        q = normalize(t * v - float3(0.0, 0.0, d));
                    }
                    float longitude = _PanoLongitude > 4.0 ? 6.28318530718 : 3.14159265359;
                    float theta = (abs(q.x) + abs(q.z)) > 1e-5 ? atan2(q.x, q.z) : 0.0;
                    float phi = asin(clamp(q.y, -1.0, 1.0));
                    float u = 0.5 + theta / longitude;
                    u = _PanoLongitude > 4.0 ? (u - floor(u)) : saturate(u);
                    float vCoord = saturate(0.5 + phi / 3.14159265359);
                    float domeMask = 1.0;
                    if (_PanoLongitude <= 4.0)
                    {
                        float outRim = smoothstep(0.0, 0.30, asin(saturate(v.z)));
                        float srcRim = q.z <= 0.0 ? 0.0 : smoothstep(0.0, 0.10, asin(saturate(q.z)));
                        domeMask = min(outRim, srcRim);
                    }
                    half3 panoColor = tex2D(_PanoTex, float2(u, vCoord)).rgb * domeMask;
                    half4 currentSample = half4(panoColor, 1.0);
                    return lerp(currentSample, tex2D(_MainTex, i.uv), 0.22 * saturate(_HasPrevious));
                }
                float2 a,b;
                float wl=confidence(projected(_LeftCorners[0],_LeftCorners[1],_LeftCorners[2],_LeftCorners[3],i.uv),a)*_Available.x;
                float wr=confidence(projected(_RightCorners[0],_RightCorners[1],_RightCorners[2],_RightCorners[3],i.uv),b)*_Available.y;
                float coverage=saturate(wl+wr);
                half3 color=(tex2D(_LeftTex,saturate(a)).rgb*wl+tex2D(_RightTex,saturate(b)).rgb*wr)/max(wl+wr,.0001);
                half4 currentSample = half4(color * step(.001, wl + wr), coverage);
                float blend = clamp(_BlendWeight > 0.001 ? _BlendWeight : 0.28, 0.05, 1.0);
                float keepPrev = saturate(_HasPrevious) * (1.0 - blend);
                return lerp(currentSample, tex2D(_MainTex, i.uv), keepPrev);
            }
            ENDCG
        }
    }
}
