#ifndef ABPLAYER_VIDEO_SAMPLING_INCLUDED
#define ABPLAYER_VIDEO_SAMPLING_INCLUDED
#include "UnityCG.cginc"

struct ABPlayerVideoVertex {
    float4 vertex : POSITION;
    float2 uv : TEXCOORD0;
    UNITY_VERTEX_INPUT_INSTANCE_ID
};
struct ABPlayerVideoVaryings {
    float4 pos : SV_POSITION;
    float2 uv : TEXCOORD0;
    UNITY_VERTEX_OUTPUT_STEREO
};

ABPlayerVideoVaryings ABPlayerVideoVert(ABPlayerVideoVertex v) {
    ABPlayerVideoVaryings o;
    UNITY_SETUP_INSTANCE_ID(v);
    UNITY_INITIALIZE_OUTPUT(ABPlayerVideoVaryings, o);
    UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
    o.pos = UnityObjectToClipPos(v.vertex);
    o.uv = v.uv;
    return o;
}

// A fixed screen and its underlay aperture must agree at the silhouette.
// Keep the one-pixel ramp inside the quad so it cannot expose the layer
// outside the image. Use screen UVs before stereo packing or depth warp.
float ABPlayerFixedScreenCoverage(float2 uv) {
    float2 pixels = min(uv, 1.0 - uv) / max(fwidth(uv), 1e-6);
    return saturate(min(pixels.x, pixels.y));
}

float4 _MainTex_TexelSize;
float2 ABPlayerVideoEyeUV(float2 uv, float eye, float layout) {
    float2 inset = min(0.25, abs(_MainTex_TexelSize.xy) * 0.5);
    if (layout == 1)
        uv.x = eye * 0.5 + clamp(uv.x * 0.5, inset.x, 0.5 - inset.x);
    if (layout == 2)
        uv.y = (1.0 - eye) * 0.5 + clamp(uv.y * 0.5, inset.y, 0.5 - inset.y);
    return uv;
}
#endif
