#include "UnityCG.cginc"
struct appdata { float4 vertex : POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_INPUT_INSTANCE_ID };
struct v2f { float4 pos : SV_POSITION; float2 uv : TEXCOORD0; UNITY_VERTEX_OUTPUT_STEREO };
float4 _Color, _OutlineColor;
float _Alpha, _CenterSize, _OutlineWidth, _RadialGradientIntensity, _RadialGradientScale;
float _RadialGradientBackgroundOpacity, _RadialGradientOpacity;
v2f vert(appdata v) {
    v2f o;
    UNITY_SETUP_INSTANCE_ID(v);
    UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
    o.pos = UnityObjectToClipPos(v.vertex);
    o.uv = v.uv;
    return o;
}
float ABPlayerDisc(float radius, float limit) {
    return limit > 0 && radius < limit ? 1 - exp(-20 * (1 - radius / limit)) : 0;
}
half4 frag(v2f i) : SV_Target {
    float r = length(i.uv - .5);
    float radius = .16 + .29 * _RadialGradientScale;
    float u = 1 - r / radius;
    float f = u > 0 ? 1 - exp(-70 * u) : 0;
    float envelope = u > 0 ? exp(-(5 - 3.5 * _RadialGradientIntensity) * u) : 1;
    float body = saturate((envelope - (1 - f)) * _RadialGradientOpacity + f * _RadialGradientBackgroundOpacity);
    half4 color = _RadialGradientScale > .1
        ? body + (ABPlayerDisc(r, radius + _OutlineWidth) - f) * _OutlineColor
        : ABPlayerDisc(r, _CenterSize) + ABPlayerDisc(r, _CenterSize + .06) * _OutlineColor;
    color.a *= _Alpha;
    clip(color.a - .01);
    return color * _Color;
}
