#ifndef MIST_MEADOW_WIND_INCLUDED
#define MIST_MEADOW_WIND_INCLUDED
#include "UnityCG.cginc"

// The wind is evaluated at vertices in prefab space so the ground and stems
// share the same passing gust, even when the prefab is rotated or repositioned.
float _WindSpeed, _WindPhase;

float MeadowGust(float2 position)
{
    float time = _Time.y * _WindSpeed + _WindPhase;
    float bend = sin(dot(position, float2(-0.19, 0.25)) + time * 0.36);
    return 0.5 + 0.5 * sin(dot(position, float2(0.58, 0.22)) - time * 0.87 + bend * 1.55);
}
#endif
