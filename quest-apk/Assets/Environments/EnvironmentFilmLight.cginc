#ifndef ABP_ENVIRONMENT_FILM_LIGHT
#define ABP_ENVIRONMENT_FILM_LIGHT

// Set only for virtual PICO scenes. A zero reciprocal height selects the
// original venue lighting for other players, previews and unlinked media.
sampler2D _ABPFilmRadiance;
float4 _ABPFilmOrigin; // centre, inverse half height
float4 _ABPFilmRight;  // unit right, aspect
float4 _ABPFilmUp;     // unit up, inverse aspect
float4 _ABPFilmFront;  // unit vector towards the audience, emitted intensity

// The film response and the slider's room dimmer are independent.
half _ABPFilmImmersion;
half _ABPHouseDimming;
half ABPHouseLight(half residual) { return lerp(1.0h,residual,_ABPHouseDimming); }

bool ABPFilmActive() { return _ABPFilmOrigin.w > 0; }

float3 ABPFilmCoords(float3 world)
{
    float3 p = (world - _ABPFilmOrigin.xyz) * _ABPFilmOrigin.w;
    return float3(dot(p,_ABPFilmRight.xyz),dot(p,_ABPFilmUp.xyz),dot(p,_ABPFilmFront.xyz));
}

half3 ABPFilmSample(float2 relative, float lod)
{
    float2 uv = saturate(.5 + .5*relative*float2(_ABPFilmUp.w,1));
    return tex2Dlod(_ABPFilmRadiance,float4(uv,0,lod)).rgb * _ABPFilmFront.w;
}

// Approximate the diffuse integral over a finite rectangular emitter. The
// footprint widens towards the far field, where its colour is the film mean.
// Work in half-heights so scaling the room and its screen preserves lighting.
half3 ABPFilmDiffuse(float3 world, float3 normal)
{
    float3 p = ABPFilmCoords(world);
    float2 halfSize = float2(_ABPFilmRight.w,1);
    float2 nearest = clamp(p.xy,-halfSize,halfSize);
    float2 outside = p.xy-nearest;
    float d2 = dot(outside,outside) + p.z*p.z;
    float area = 4*halfSize.x;
    float spread = d2/(d2+area);
    float2 projected = nearest * (.87-.64*spread);
    float3 toLight = (projected.x-p.x)*_ABPFilmRight.xyz +
                     (projected.y-p.y)*_ABPFilmUp.xyz - p.z*_ABPFilmFront.xyz;
    float inverse = rsqrt(dot(toLight,toLight)+.065);
    float cosine = saturate(dot(normal,toLight)*inverse);
    float emission = saturate(abs(p.z)*inverse);
    float front = smoothstep(-.16,.36,p.z);
    float solid = area/(area + UNITY_PI*(d2 + .2*dot(outside,outside)));
    // A small indirect lobe lights the backing around a flush screen.
    float bounce = lerp(.045,.19,1-front) * solid;
    float direct = front * (.16+.84*emission) * (.055+.945*cosine);
    float2 bias = float2(dot(normal,_ABPFilmRight.xyz),dot(normal,_ABPFilmUp.xyz));
    half3 c = ABPFilmSample(projected + .29*bias, .75 + 2.25*spread);
    // A broad, weak second bounce keeps the unlit side of nearby furniture legible.
    float indirect = _ABPFilmImmersion * .041 / (1 + .09*d2);
    return c * (solid*(direct+bounce) + indirect);
}

// A rough reflection uses the reflected eye ray, with a wide footprint and
// a soft aperture. No full-resolution movie samples reach the shiny surface.
half3 ABPFilmSheen(float3 world, float3 normal, float roughness, float3 eye)
{
    float3 p = ABPFilmCoords(world);
    float3 v = world - eye;
    float3 ray = reflect(v * rsqrt(max(dot(v,v),1e-5)),normal);
    float towards = -dot(ray,_ABPFilmFront.xyz);
    half3 sheen = 0;
    UNITY_BRANCH if (towards > 0 && p.z > 0)
    {
        float travel = p.z/max(.04,towards);
        float2 q = p.xy + travel*float2(dot(ray,_ABPFilmRight.xyz),dot(ray,_ABPFilmUp.xyz));
        float blur = .18 + roughness*max(travel,0);
        float2 edge = max(abs(q)-float2(_ABPFilmRight.w,1),0);
        float cover = 1-smoothstep(0,blur*blur,dot(edge,edge));
        UNITY_BRANCH if (cover > 0)
        {
            float weight = saturate(towards*6) * smoothstep(0,.15,p.z) * cover / (1+blur*blur);
            sheen = ABPFilmSample(q, min(3,1.25+blur)) * weight;
        }
    }
    return sheen;
}

half3 ABPFilmSheen(float3 world, float3 normal, float roughness)
{
    return ABPFilmSheen(world,normal,roughness,_WorldSpaceCameraPos);
}

half3 ABPVenueLight(float3 world, half3 normal, half gloss, half3 fallback, float3 eye)
{
    half3 light = fallback;
    UNITY_BRANCH if (ABPFilmActive())
    {
        float3 n = normal * rsqrt(max(dot(normal,normal),.0001));
        light = ABPFilmDiffuse(world,n)*2.35h;
        UNITY_BRANCH if (gloss > .01h)
            light += ABPFilmSheen(world,n,.33-.20*saturate(gloss),eye) * (1.32h*saturate(gloss));
    }
    return light;
}

half3 ABPVenueLight(float3 world, half3 normal, half gloss, half3 fallback)
{
    return ABPVenueLight(world,normal,gloss,fallback,_WorldSpaceCameraPos);
}

// Soft, low-frequency spill for fog, stage accents and scenery without normals.
half3 ABPFilmSpill(float3 world)
{
    float3 p = ABPFilmCoords(world);
    float2 edge = max(abs(p.xy)-float2(_ABPFilmRight.w,1),0);
    float d2 = dot(edge,edge)+p.z*p.z;
    float reach = 1/(1 + .36*d2/max(.1,_ABPFilmRight.w));
    return ABPFilmSample(p.xy*reach, 3-2*reach) * reach;
}
#endif
