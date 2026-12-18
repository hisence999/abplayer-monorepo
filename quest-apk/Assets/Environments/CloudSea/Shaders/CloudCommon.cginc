#ifndef CLOUD_SEA_COMMON_INCLUDED
#define CLOUD_SEA_COMMON_INCLUDED
#include "UnityCG.cginc"
#include "../../EnvironmentFilmLight.cginc"

// Globals published by CloudSky.
float _CloudTime;
float4 _CloudSunDir;            // xyz: unit vector toward the sun.
half4 _CloudSunColor;           // Linear, already multiplied by intensity.
half4 _CloudZenith;
half4 _CloudHorizonSun;         // Horizon on the sun's side.
half4 _CloudHorizonAway;        // Pink band above the horizon opposite the sun.
half4 _CloudEarthShadow;        // Blue-grey band right at the horizon opposite the sun.
half4 _CloudShade;              // Cloud colour where the sun does not reach.

// Globals published by CloudScreenLink.
sampler2D _CloudScreenTex;      // Small mipmapped copy of the film frame.
float4 _CloudScreenCenter;      // xyz: world centre, w: 1 while a film is linked.
float4 _CloudScreenRight;       // xyz: half-width vector.
float4 _CloudScreenUp;          // xyz: half-height vector.
float4 _CloudScreenParams;      // x: brightness, y: lod of the average texel, w: texture width.

// 0 opposite the sun, 1 in the sun's azimuth.
float CloudTowardSun(float3 d)
{
    float2 h = d.xz * rsqrt(max(dot(d.xz, d.xz), 1e-8));
    float2 l = _CloudSunDir.xz * rsqrt(max(dot(_CloudSunDir.xz, _CloudSunDir.xz), 1e-8));
    float s = saturate(dot(h, l) * 0.5 + 0.5);
    return s * s;
}

half3 CloudSunGlow(float3 d)
{
    float m = saturate(dot(d, _CloudSunDir.xyz));
    return _CloudSunColor.rgb * (0.28 * pow(m, 5.0) + 0.55 * pow(m, 40.0));
}

// Analytic dusk sky without clouds or the sun disc. Below the horizon it
// returns the horizon colour, which doubles as the haze over the cloud sea.
half3 CloudSkyGradient(float3 d)
{
    float e = saturate(d.y);
    float toward = CloudTowardSun(d);
    half3 horizon = lerp(_CloudHorizonAway.rgb, _CloudHorizonSun.rgb, toward);
    half3 c = lerp(horizon, _CloudZenith.rgb, smoothstep(0.0, 0.8, pow(e, 0.6)));
    // Earth's shadow rises opposite the sun with the pink belt sitting just above it.
    float away = 1 - toward;
    c = lerp(c, _CloudEarthShadow.rgb, away * away * (1 - smoothstep(0.01, 0.10, e)));
    return c + CloudSunGlow(d) * (1 - 0.6 * smoothstep(0.0, 0.5, e));
}

half3 CloudHorizonColor(float3 d)
{
    return CloudSkyGradient(normalize(float3(d.x, 0.0, d.z) + float3(0, 1e-4, 0)));
}

// Elevation in radians of the far summits that rise out of the cloud sea, or -1.
float CloudPeak(float az, float centre, float height, float width)
{
    float x = abs(frac((az - centre) * 0.15915494 + 0.5) - 0.5) * 6.2831853 / width;
    return height * pow(saturate(1 - x), 1.7);
}

float CloudPeakElevation(float az)
{
    float e = CloudPeak(az, -1.95, 0.070, 0.24);
    e = max(e, CloudPeak(az, -1.50, 0.046, 0.14));
    e = max(e, CloudPeak(az, -0.80, 0.030, 0.12));
    e = max(e, CloudPeak(az, 0.66, 0.050, 0.13));
    e = max(e, CloudPeak(az, 0.88, 0.032, 0.10));
    e = max(e, CloudPeak(az, 2.15, 0.095, 0.20));
    e = max(e, CloudPeak(az, 2.50, 0.060, 0.16));
    e = max(e, CloudPeak(az, -2.75, 0.080, 0.26));
    e = max(e, CloudPeak(az, -2.35, 0.050, 0.15));
    float jag = 0.0040 * sin(az * 37.0 + 1.2) + 0.0022 * sin(az * 83.0 + 0.5) + 0.0010 * sin(az * 171.0 + 2.2) + 0.0005 * sin(az * 331.0 + 0.3);
    return e > 1e-4 ? e + jag * saturate(e * 30.0) : -1.0;
}

half3 CloudFilmAverage()
{
    if (_CloudScreenCenter.w < 0.5) return 0;
    return tex2Dlod(_CloudScreenTex, float4(0.5, 0.5, 0, _CloudScreenParams.y)).rgb * _CloudScreenParams.x;
}

// Light the screen throws on a distant point: spreads across an angular cone proportional
// to distance so compact floating screens never project a narrow vertical seam onto far clouds.
half3 CloudFilmLight(float3 p, float3 n, float reach, float lod)
{
    if (_CloudScreenCenter.w < 0.5 || (ABPFilmActive() && _ABPFilmFront.w == 0)) return 0;
    float3 right = _CloudScreenRight.xyz, up = _CloudScreenUp.xyz, c = _CloudScreenCenter.xyz;
    float rLen = max(length(right), 0.1);
    float uLen = max(length(up), 0.1);
    float3 rDir = right / rLen;
    float3 uDir = up / uLen;
    float3 sn = normalize(cross(rDir, uDir));
    float3 front = dot(_WorldSpaceCameraPos - c, sn) > 0 ? sn : -sn;
    float3 q = p - c;
    float qDist = length(q);
    float spread = max(qDist * 0.65, 1.5);
    float2 local = clamp(float2(dot(q, rDir), dot(q, uDir)) / float2(max(rLen, spread), max(uLen, spread)), -1, 1);
    half3 col;
    UNITY_BRANCH if (ABPFilmActive())
    {
        // Distance attenuation is already applied below, so widen the colour
        // footprint here without multiplying the falloff a second time.
        float lodFilm = 1.5 + 1.5*saturate(qDist/max(reach,1.0));
        col = ABPFilmSample(local*float2(_ABPFilmRight.w,1),lodFilm)*(.32h*_CloudScreenParams.x);
    }
    else
    {
        float effectiveLod = max(lod, _CloudScreenParams.y - 1.5);
        half3 localCol = tex2Dlod(_CloudScreenTex, float4(local * 0.5 + 0.5, 0, effectiveLod)).rgb * _CloudScreenParams.x;
        col = lerp(localCol, CloudFilmAverage(), saturate(qDist / max(reach * 0.85, 1.0)) * 0.72);
    }
    // Distance to the nearest point of the frame, so the light spreads under its whole width.
    float2 frameLocal = clamp(float2(dot(q, rDir) / rLen, dot(q, uDir) / uLen), -1, 1);
    float3 toFrame = c + right * frameLocal.x + up * frameLocal.y - p;
    float dist = length(toFrame);
    float3 l = toFrame / max(dist, 1e-3);
    // Mostly forward, but the glow also spills down and behind like a lit sheet in fog.
    float facing = 0.5 + 0.5 * saturate(dot(-l, front));
    float wrap = saturate(dot(n, l) * 0.6 + 0.4);
    return col * (facing * wrap * exp(-dist / reach));
}

// The screen treated as one area light at its centre.
half3 CloudFilmIrradiance(float3 p, float3 n)
{
    if (_CloudScreenCenter.w < 0.5 || (ABPFilmActive() && _ABPFilmFront.w == 0)) return 0;
    if (ABPFilmActive()) return ABPFilmDiffuse(p,n) * _CloudScreenParams.x;
    float3 toScreen = _CloudScreenCenter.xyz - p;
    float d2 = dot(toScreen, toScreen);
    float3 l = toScreen * rsqrt(d2);
    float3 sn = normalize(cross(_CloudScreenRight.xyz, _CloudScreenUp.xyz));
    float area = 4.0 * length(_CloudScreenRight.xyz) * length(_CloudScreenUp.xyz);
    return CloudFilmAverage() * (saturate(dot(n, l)) * abs(dot(sn, l)) * area / (3.14159 * (d2 + area * 0.25)));
}
#endif
