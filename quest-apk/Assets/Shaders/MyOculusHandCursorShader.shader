Shader "ABPlayer/UI/MyOculusHandCursorShader"
{
    Properties
    {
        _OutlineWidth ("Outline Width", Range(0, 1)) = 0.1
        _CenterSize ("Center Size", Range(0, 1)) = 0.5
        _Color ("Color", Color) = (1,1,1,1)
        _OutlineColor ("Outline Color", Color) = (0,0,0,1)
        _Alpha ("Alpha", Range(0, 1)) = 1
        _RadialGradientIntensity ("Radial Gradient Intensity", Range(0, 1)) = 0.5
        _RadialGradientScale ("Radial Gradient Scale", Range(0, 2)) = 1
        _RadialGradientBackgroundOpacity ("Radial Gradient Background Opacity", Range(0, 1)) = 0.5
        _RadialGradientOpacity ("Radial Gradient Opacity", Range(0, 1)) = 1
        _texcoord ("Texcoord", 2D) = "white" {}
        __dirty ("Dirty", Float) = 1
    }
    SubShader
    {
        Tags { "Queue"="Transparent+10" "RenderType"="Transparent" "IgnoreProjector"="True" }
        Cull Off ZWrite Off Blend SrcAlpha OneMinusSrcAlpha, One OneMinusSrcAlpha
        Pass
        {
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "ABPlayerCursor.cginc"
            ENDCG
        }
    }
}
