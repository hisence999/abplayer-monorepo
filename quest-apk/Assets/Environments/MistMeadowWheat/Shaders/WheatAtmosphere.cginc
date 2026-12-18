#ifndef WHEAT_MEADOW_ATMOSPHERE_INCLUDED
#define WHEAT_MEADOW_ATMOSPHERE_INCLUDED
#include "UnityCG.cginc"
#include "../../EnvironmentFilmLight.cginc"

float _WheatTime;
float _WheatWindSpeed;
float _WheatWindStrength;
float _WheatFogDensity;
float _WheatGoldenMix;
float _WheatExposure;
float4 _WheatScreenTint;    // rgb: linear film tint, a: blend weight (0..1)
float4 _WheatScreenCenter;  // xyz: world center, w: spatial light strength
float4 _WheatScreenRight;   // xyz: half-width vector
float4 _WheatScreenUp;      // xyz: half-height vector
sampler2D _WheatScreenEdgeTex;

inline half WheatExposure()
{
    return _WheatExposure > 0.001 ? (half)_WheatExposure : 1.0h;
}

inline half3 WheatSampleScreenDirColor(float3 rel, float3 rDir, float3 uDir, float rLen, float uLen)
{
    float lx = dot(rel, rDir);
    float ly = dot(rel, uDir);
    float2 scaled = float2(lx * (uLen + 0.0001) / max(rLen, 0.05), ly);
    float2 ab = abs(scaled);
    float denom = max(max(ab.x, ab.y), 0.0001);
    float z = sign(scaled.x) * sign(scaled.y) * min(ab.x, ab.y) / denom;
    float u = ab.y < ab.x
        ? (scaled.x < 0.0 ? 0.125 : 0.625) - 0.125 * z
        : (scaled.y > 0.0 ? 0.375 : 0.875) + 0.125 * z;
    half3 edgeCol = tex2Dlod(_WheatScreenEdgeTex, float4(u, 0.5, 0.0, 0.0)).rgb;
    half edgePeak = max(edgeCol.r, max(edgeCol.g, edgeCol.b));
    half radial = smoothstep(0.15, 0.90, length(float2(lx / max(rLen, 0.1), ly / max(uLen, 0.1))));
    half3 baseCol = _WheatScreenTint.rgb;
    return lerp(baseCol, max(edgeCol, baseCol * 0.45h), radial * 0.72h * saturate(edgePeak * 4.0h));
}

inline half3 WheatFilmGroundLight(float3 worldPos, half3 surfaceAlbedo)
{
    if (_WheatScreenCenter.w <= 0.001) return 0;
    UNITY_BRANCH if (ABPFilmActive())
        return ABPFilmDiffuse(worldPos,float3(0,1,0)) * (surfaceAlbedo*1.85h+.04h) * _WheatScreenCenter.w;
    float3 right = _WheatScreenRight.xyz;
    float3 up = _WheatScreenUp.xyz;
    float rLen = max(length(right), 0.1);
    float uLen = max(length(up), 0.1);
    float3 rDir = right / rLen;
    float3 uDir = up / uLen;
    float3 sn = normalize(cross(rDir, uDir));
    float3 front = dot(_WorldSpaceCameraPos - _WheatScreenCenter.xyz, sn) > 0 ? sn : -sn;
    float3 rel = worldPos - _WheatScreenCenter.xyz;
    float2 cl = clamp(float2(dot(rel, rDir), dot(rel, uDir)), -float2(rLen, uLen), float2(rLen, uLen));
    float3 closest = _WheatScreenCenter.xyz + rDir * cl.x + uDir * cl.y;
    float3 toScreen = closest - worldPos;
    float dist2 = dot(toScreen, toScreen);
    float dist = sqrt(max(dist2, 0.04));
    float areaScale = max(0.85, rLen * uLen * 4.0);
    float atten = (areaScale / (dist2 + 1.15 + areaScale * 0.35)) * exp(-dist / 22.0);
    float frontLobe = lerp(0.55, 1.0, smoothstep(-0.55, 0.35, dot(-toScreen / dist, front)));
    half3 filmCol = WheatSampleScreenDirColor(rel, rDir, uDir, rLen, uLen);
    return filmCol * (surfaceAlbedo * 1.95h + 0.05h) * (half)(atten * frontLobe * _WheatScreenCenter.w);
}

inline half3 WheatFilmMistLight(float3 worldPos, float3 viewDir)
{
    if (_WheatScreenCenter.w <= 0.001) return 0;
    UNITY_BRANCH if (ABPFilmActive())
    {
        float3 toPanel = _WheatScreenCenter.xyz - _WorldSpaceCameraPos;
        half align = saturate(dot(viewDir,toPanel)*rsqrt(max(dot(toPanel,toPanel),.001)));
        return ABPFilmSpill(worldPos) * ((.17h+.28h*align*align)*_WheatScreenCenter.w);
    }
    float3 right = _WheatScreenRight.xyz;
    float3 up = _WheatScreenUp.xyz;
    float rLen = max(length(right), 0.1);
    float uLen = max(length(up), 0.1);
    float3 rDir = right / rLen;
    float3 uDir = up / uLen;
    float3 rel = worldPos - _WheatScreenCenter.xyz;
    float2 cl = clamp(float2(dot(rel, rDir), dot(rel, uDir)), -float2(rLen, uLen), float2(rLen, uLen));
    float3 closest = _WheatScreenCenter.xyz + rDir * cl.x + uDir * cl.y;
    float3 toScreen = closest - worldPos;
    float dist2 = dot(toScreen, toScreen);
    float dist = sqrt(max(dist2, 0.04));
    float mistAtten = (2.25 / (1.0 + dist2 * 0.065)) * exp(-dist / 22.0);
    float3 toCenter = normalize(_WheatScreenCenter.xyz - _WorldSpaceCameraPos);
    float forwardScatter = 0.48 + 0.52 * pow(saturate(dot(viewDir, toCenter)), 2.2);
    half3 filmCol = WheatSampleScreenDirColor(rel, rDir, uDir, rLen, uLen);
    return filmCol * (half)(mistAtten * forwardScatter * _WheatScreenCenter.w * 0.42);
}

inline half3 WheatFilmSkyGlow(float3 worldDir)
{
    if (_WheatScreenCenter.w <= 0.001) return 0;
    float3 right = _WheatScreenRight.xyz;
    float3 up = _WheatScreenUp.xyz;
    float rLen = max(length(right), 0.1);
    float uLen = max(length(up), 0.1);
    float3 rDir = right / rLen;
    float3 uDir = up / uLen;
    float3 toCenter = normalize(_WheatScreenCenter.xyz - _WorldSpaceCameraPos);
    float align = saturate(dot(worldDir, toCenter));
    half glow = (half)(pow(align, 3.0) * 0.22 + pow(align, 10.0) * 0.12);
    half3 filmCol = ABPFilmActive() ? ABPFilmSample(float2(dot(worldDir,rDir),dot(worldDir,uDir)),2.0) :
        WheatSampleScreenDirColor(worldDir * 6.0, rDir, uDir, rLen, uLen);
    // Keep the far horizon in shadow. Scatter above the panel without
    // cutting a glowing line between the sky and unlit grass.
    half haze = lerp(1,.065h*smoothstep(-.035,.22,worldDir.y),_ABPFilmImmersion);
    return filmCol * (glow * (half)_WheatScreenCenter.w) * haze;
}

inline half3 WheatApplyRuntimeAtmosphere(half3 col)
{
    half3 c = col * WheatExposure() * ABPHouseLight(.041h);
    if (!ABPFilmActive() && _WheatScreenTint.a > 0.001)
    {
        half lum = dot(c, half3(0.2126h, 0.7152h, 0.0722h));
        half3 relit = c * 0.58h + _WheatScreenTint.rgb * max(lum * 1.10h, 0.015h);
        c = lerp(c, relit, saturate((half)_WheatScreenTint.a) * 0.50h);
    }
    return c;
}

inline half3 WheatSoftClamp(half3 c)
{
    return c / (1.0h + max(c, 0.0h) * 0.14h);
}

inline half3 WheatSRGB(half r, half g, half b)
{
    #ifdef UNITY_COLORSPACE_GAMMA
        return half3(r, g, b);
    #else
        return pow(max(half3(r, g, b), 0.0001h), 2.2h);
    #endif
}

// Gentle filmic shoulder so sunlit tips glow creamy gold instead of clipping harshly in Built-in pipeline.
inline half3 WheatToneMap(half3 c)
{
    c = max(c, 0.0h);
    #ifdef UNITY_COLORSPACE_GAMMA
        return c / (1.0h + c * 0.22h);
    #else
        half3 a = c * (2.51h * c + 0.03h);
        half3 b = c * (2.43h * c + 0.59h) + 0.14h;
        return saturate(a / b);
    #endif
}

inline float WheatNow()
{
    return _WheatTime > -0.5 ? _WheatTime : _Time.y;
}

inline float WheatWindSpeed()
{
    return _WheatWindSpeed > 0.001 ? _WheatWindSpeed : 1.0;
}

inline float WheatWindStrength()
{
    return _WheatWindStrength > 0.001 ? _WheatWindStrength : 1.0;
}

inline float WheatFogScale()
{
    return _WheatFogDensity > 0.001 ? _WheatFogDensity : 1.0;
}

inline float3 WheatSunDir()
{
    // Pleasant warm morning sun off to the upper right-front, gentle enough not to glare.
    return normalize(float3(0.58, 0.34, 0.74));
}

inline float2 WheatWindDir()
{
    return normalize(float2(0.84, 0.54));
}

inline float3 WheatLocalEye()
{
    return mul(unity_WorldToObject, float4(_WorldSpaceCameraPos, 1.0)).xyz;
}

float WheatHash12(float2 p)
{
    float3 p3 = frac(p.xyx * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return frac((p3.x + p3.y) * p3.z);
}

float WheatNoise2D(float2 p)
{
    float2 i = floor(p);
    float2 f = frac(p);
    float2 u = f * f * (3.0 - 2.0 * f);
    float a = WheatHash12(i);
    float b = WheatHash12(i + float2(1.0, 0.0));
    float c = WheatHash12(i + float2(0.0, 1.0));
    float d = WheatHash12(i + float2(1.0, 1.0));
    return lerp(lerp(a, b, u.x), lerp(c, d, u.x), u.y);
}

float WheatFbm2(float2 p)
{
    return WheatNoise2D(p) * 0.65 + WheatNoise2D(p * 2.07 + 17.3) * 0.35;
}

float WheatFbm3(float2 p)
{
    float2x2 r = float2x2(0.8, -0.6, 0.6, 0.8);
    float v = WheatNoise2D(p) * 0.56;
    p = mul(r, p) * 2.04 + float2(5.2, 1.3);
    v += WheatNoise2D(p) * 0.30;
    p = mul(r, p) * 2.08 + float2(-3.7, 8.1);
    v += WheatNoise2D(p) * 0.14;
    return v;
}

// Macro field variation (0..1): x = golden wheat patches, y = lush emerald moisture patches.
float2 WheatMacroField(float2 xz)
{
    float warm = WheatFbm2(xz * 0.036 + float2(3.1, 7.4));
    float lush = WheatFbm2(xz * 0.062 + float2(-11.2, 5.7));
    return float2(smoothstep(0.22, 0.78, warm), smoothstep(0.18, 0.82, lush));
}

// Organic traveling wind gusts (noise-billow dominant with gentle warped wave fronts, avoiding rigid zebra stripes).
// Returns float3(primaryWave 0..1, fineRipple -1..1, crossSway -1..1).
float3 WheatWindField(float2 xz)
{
    float t = WheatNow() * WheatWindSpeed();
    float2 dir = WheatWindDir();
    float2 perp = float2(-dir.y, dir.x);

    float along = dot(xz, dir);
    float across = dot(xz, perp);

    // Strongly curved organic gust patches drifting along the wind.
    float2 flowA = float2(along * 0.048 - t * 0.36, across * 0.032 + t * 0.04);
    float2 flowB = float2(along * 0.095 - t * 0.58, across * 0.068 - t * 0.06);
    float warp = (WheatNoise2D(xz * 0.038 + float2(t * 0.05, -t * 0.03)) - 0.5) * 11.0;

    float billowA = WheatNoise2D(flowA + float2(warp * 0.05, warp * 0.03));
    float billowB = WheatNoise2D(flowB + float2(3.7, -2.1));
    float swell   = sin((along + warp) * 0.24 - t * 1.85) * 0.5 + 0.5;

    float raw = billowA * 0.46 + billowB * 0.24 + swell * 0.30;
    float primaryWave = smoothstep(0.24, 0.84, raw);
    primaryWave = pow(primaryWave, 1.15);

    float fineRipple = sin(along * 1.35 - across * 0.52 - t * 4.4 + warp * 0.5);
    float crossSway  = sin(across * 0.44 + along * 0.18 - t * 1.55 + billowA * 3.14);
    return float3(primaryWave, fineRipple, crossSway);
}

// Painterly Breath-of-the-Wild morning sky gradient.
half3 WheatSkyColor(float3 dir)
{
    float y = saturate(dir.y);
    float3 sunDir = WheatSunDir();
    float sunDot = saturate(dot(dir, sunDir));

    half3 zenith  = WheatSRGB(0.24h, 0.54h, 0.86h);
    half3 midSky  = WheatSRGB(0.50h, 0.75h, 0.90h);
    half3 horizon = WheatSRGB(0.84h, 0.89h, 0.85h);
    half3 sunWarm = WheatSRGB(0.98h, 0.90h, 0.72h);

    half3 sky = lerp(horizon, midSky, pow(y, 0.44));
    sky = lerp(sky, zenith, smoothstep(0.14, 0.76, y));

    // Gentle sunlit haze toward the morning sun without washing out the whole sky.
    half horizonSun = pow(sunDot, 3.2) * (1.0 - smoothstep(0.0, 0.58, y));
    sky = lerp(sky, sunWarm, horizonSun * 0.48h);
    sky += WheatSRGB(1.00h, 0.93h, 0.76h) * (pow(sunDot, 28.0) * 0.28h);

    if (!ABPFilmActive() && _WheatScreenTint.a > 0.001)
    {
        sky = lerp(sky, sky * 0.68h + _WheatScreenTint.rgb * 0.50h, _WheatScreenTint.a * 0.35h);
    }
    return sky;
}

// Morning mist + aerial perspective, smoothly blending the outer hills into hazy mountain air.
// Returns half4(fogColor, transmittance).
half4 WheatAirAt(float3 localPos)
{
    float3 eye = WheatLocalEye();
    float3 ray = localPos - eye;
    float dist = max(length(ray), 0.001);
    float3 dir = ray / dist;
    float fogScale = WheatFogScale();

    float heightFactor = exp(-max(localPos.y + 0.3, 0.0) * 0.22);
    float distFog = 1.0 - exp(-dist * (0.0050 + 0.0054 * heightFactor) * fogScale);
    float horizonFade = smoothstep(140.0, 255.0, dist);
    float fogAmount = saturate(max(distFog, horizonFade));

    float3 sunDir = WheatSunDir();
    float sunDot = saturate(dot(dir, sunDir));
    half3 coolMist = WheatSRGB(0.75h, 0.86h, 0.88h);
    half3 warmMist = WheatSRGB(0.93h, 0.91h, 0.81h);
    half3 mistColor = lerp(coolMist, warmMist, pow(sunDot, 2.2) * 0.60h + 0.18h);

    half3 skyHorizon = WheatSkyColor(normalize(float3(dir.x, max(dir.y, 0.015), dir.z)));
    mistColor = lerp(mistColor, skyHorizon, smoothstep(28.0, 145.0, dist));

    return half4(mistColor, 1.0h - fogAmount);
}

// Rich Hyrule emerald-green + sunlit wheat-gold palette shared between blades and distant terrain.
void WheatPalette(float2 macroPatch, float goldenMix, out half3 rootCol, out half3 midCol, out half3 tipCol, out half3 crestCol)
{
    half gMix = saturate(goldenMix);
    half patchWarm = macroPatch.x;
    half patchLush = macroPatch.y;

    // Vibrant Hyrule meadow green (lush cool-emerald shadows, fresh sunlit green tips)
    half3 lushRoot   = WheatSRGB(0.14h, 0.31h, 0.13h);
    half3 lushMid    = WheatSRGB(0.25h, 0.55h, 0.19h);
    half3 lushTip    = WheatSRGB(0.56h, 0.76h, 0.27h);
    half3 lushCrest  = WheatSRGB(0.79h, 0.88h, 0.42h);

    // Sunlit harvest wheat gold (warm amber roots, honey-gold mid, bright cream-gold crests)
    half3 goldRoot   = WheatSRGB(0.28h, 0.26h, 0.10h);
    half3 goldMid    = WheatSRGB(0.62h, 0.56h, 0.20h);
    half3 goldTip    = WheatSRGB(0.90h, 0.80h, 0.35h);
    half3 goldCrest  = WheatSRGB(0.98h, 0.91h, 0.54h);

    half warmWeight = saturate(gMix * 0.82h + (patchWarm - 0.35h) * 0.42h - patchLush * 0.14h);
    rootCol  = lerp(lushRoot,  goldRoot,  warmWeight * 0.82h);
    midCol   = lerp(lushMid,   goldMid,   warmWeight);
    tipCol   = lerp(lushTip,   goldTip,   warmWeight);
    crestCol = lerp(lushCrest, goldCrest, warmWeight);
}

#endif
