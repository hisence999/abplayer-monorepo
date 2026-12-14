Shader "Hidden/ABPlayer/VerifyStereoSampling" {
    Properties { _MainTex("Video", 2D) = "black" {} _Layout("Layout", Float) = 0 _ProbeSeam("Probe inner edges", Float) = 0 }
    SubShader { Pass {
        Cull Off ZWrite Off ZTest Always
        CGPROGRAM
        #pragma vertex vert_img
        #pragma fragment frag
        #include "../Shaders/ABPlayerVideoSampling.cginc"
        sampler2D _MainTex;
        float _Layout, _ProbeSeam;
        fixed4 frag(v2f_img i) : SV_Target {
            float eye = step(0.5, i.uv.x);
            float2 uv = float2(0.5, 0.5);
            if (_ProbeSeam > 0.5) uv = _Layout == 1 ? float2(1-eye,.5) : float2(.5,eye);
            return tex2D(_MainTex, ABPlayerVideoEyeUV(uv, eye, _Layout));
        }
        ENDCG
    }}
}
