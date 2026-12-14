#include "UnityCustomRenderTexture.cginc"
sampler2D _Tex;
float _StereoLayout;
float _SourceIsGamma;

float2 ABPlayerBorder(float t, float margin) {
    float x = frac(t) * 4;
    float s = frac(x);
    float2 uv = x < 1 ? float2(0, s) : x < 2 ? float2(s, 1) : x < 3 ? float2(1, 1-s) : float2(1-s, 0);
    return lerp(margin, 1-margin, uv);
}

half4 SampleVideoBorder(float t, float margin) {
    float2 center = ABPlayerBorder(t, margin);
    float4 total = 0;
    for (int ring = 0; ring < 4; ++ring) {
        for (int j = 0; j < 8; ++j) {
            float a = j * UNITY_PI / 4 + UNITY_PI / 7;
            float2 p = center + .015 * (ring + 1) * float2(cos(a), sin(a));
            if (_StereoLayout == 1) p.x *= .5;
            if (_StereoLayout == 2) p.y = (p.y + 1) * .5;
            float4 sampleColor = tex2Dlod(_Tex, float4(p, 0, 0));
            if (_SourceIsGamma > .5) sampleColor.rgb = GammaToLinearSpace(sampleColor.rgb);
            total += sampleColor * ((6 - ring) / 144.0);
        }
    }
    return total;
}

half4 SmoothBorder(float t, float stepSize) {
    float4 total = 0;
    for (int j = -15; j <= 15; ++j)
        total += (22 - abs(j)) * tex2Dlod(_Tex, float4(frac(t + j * stepSize), .5, 0, 0));
    return total / 442;
}
