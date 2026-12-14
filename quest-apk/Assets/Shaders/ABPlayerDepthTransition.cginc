#ifndef ABPLAYER_DEPTH_TRANSITION_INCLUDED
#define ABPLAYER_DEPTH_TRANSITION_INCLUDED

// 2D <-> 3D sculpted optical lens depth wave for stereo video (v2).
// Mirrors depthWave() in glsl/FlatVideo.frag line-for-line.

// 0 = full depth, 1 = both eyes show _FxMonoEye. Send linearly; the shader eases it.
float _Flatten;
// Wave origin relative to the screen centre, in eye UV (Unity UV, y grows upwards).
float4 _FxOriginOffset;
float _FxBand, _FxGlow, _FxRefract, _FxChroma, _FxPop, _FxShape, _FxMonoEye;
float4 _FxTint;

// Screen-space symmetric wave front: zero false stereo disparity.
//   depth     local stereo amount, for scaling a per-eye shift
//   blend     weights the mono eye (0) against the pixel's own eye (1)
//   aura      soft trailing spatial glow behind the crest
//   crest     sharp translucent lens highlight & chromatic split mask
//   radialDir normalized aspect-corrected direction from wave origin
// Returns ripple + spatial-pop UV displacement to subtract from sampleUV.
float2 ABPlayerDepthWave(float2 eyeUV, float aspect, out float depth, out float blend, out float aura, out float crest, out float2 radialDir)
{
    float phase = 1.0 - saturate(_Flatten);
    float smoothP = phase * phase * (3.0 - 2.0 * phase);
    float invP = 1.0 - phase;
    float cubicOut = 1.0 - invP * invP * invP;
    float eased = lerp(smoothP, cubicOut, 0.35);

    float2 origin = 0.5 + _FxOriginOffset.xy;
    float2 k = float2(aspect, 1.0 - _FxShape);
    float2 q = (eyeUV - origin) * k;
    float r = length(q);
    radialDir = q / max(r, 0.0001);

    float band = max(_FxBand, 0.02);
    float front = eased * (length((abs(origin - 0.5) + 0.5) * k) + band);
    float x = saturate((front - r) / band);

    depth = x * x * (3.0 - 2.0 * x);
    blend = smoothstep(0.22, 0.68, x);

    float bell = 4.0 * x * (1.0 - x);
    float fadeIn = smoothstep(0.0, 0.45 * band, front);
    float cPos = (x - 0.24) / 0.068;
    float sharpCrest = exp(-cPos * cPos) * min(12.0 * bell, 1.0);
    crest = fadeIn * sharpCrest;
    aura = fadeIn * bell * bell;

    float centerFade = smoothstep(0.0, 0.38 * band, r);
    float ripple = sin(6.28318530718 * x) * bell * centerFade;
    float pop = -_FxPop * bell * centerFade;
    return radialDir * (_FxRefract * ripple + pop) / float2(aspect, 1.0);
}

// Same packing as ABPlayerVideoEyeUV in ABPlayerVideoSampling.cginc: side by side keeps
// the left eye in the left half, top-bottom keeps it in the top half.
float2 ABPlayerFxEyeUV(float2 uv, float eye, float layout, float2 texel)
{
    float2 inset = min(0.25, abs(texel) * 0.5);
    uv = saturate(uv);
    if (layout == 1)
        uv.x = eye * 0.5 + clamp(uv.x * 0.5, inset.x, 0.5 - inset.x);
    if (layout == 2)
        uv.y = (1.0 - eye) * 0.5 + clamp(uv.y * 0.5, inset.y, 0.5 - inset.y);
    return uv;
}
#endif
