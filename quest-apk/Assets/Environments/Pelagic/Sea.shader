Shader "ABPlayer/Pelagic/Sea"
{
    Properties
    {
        _MainTex("Reef",2D)="white"{}
        _Pattern("Caustics and skin",2D)="black"{}
        _Reflection("Lounge reflection",2D)="black"{}
        _Outer("Open sea",2D)="black"{}
        _Cull("Surface culling",Float)=0
        _Portal("Portal test",Int)=8
        _SeaLight("Exposure",Vector)=(0,0,0,1)
        _SeaTime("Clock",Float)=0
        _SeaScreen("Screen",Vector)=(0,0,1,0)
    }
    SubShader
    {
        Tags { "Queue"="Geometry" "RenderType"="Opaque" }
        Pass
        {
            Cull [_Cull] ZWrite On ZTest LEqual
            Stencil { Ref 64 ReadMask 64 WriteMask 0 Comp [_Portal] }
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #pragma multi_compile_local __ PELAGIC_SKY PELAGIC_SHARK PELAGIC_RAY PELAGIC_FISH PELAGIC_DECK PELAGIC_ROCK
            #include "UnityCG.cginc"
            #include "../EnvironmentFilmLight.cginc"
            #if defined(PELAGIC_SKY) || defined(PELAGIC_SHARK) || defined(PELAGIC_RAY) || defined(PELAGIC_FISH) || defined(PELAGIC_ROCK)
                #define PELAGIC_WATER
            #endif
            sampler2D _MainTex, _Pattern, _Reflection, _Outer;
            float _SeaTime;
            half4 _SeaLight, _SeaScreen;
            struct Input
            {
                float4 vertex : POSITION;
                float3 normal : NORMAL;
                float4 uv : TEXCOORD0;
                half4 color : COLOR;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };
            struct Output
            {
                float4 pos : SV_POSITION;
                float4 uv : TEXCOORD0;
                float4 pattern : TEXCOORD1;
                half4 color : COLOR;
                half2 shade : TEXCOORD2;
                #if defined(PELAGIC_DECK) || defined(PELAGIC_ROCK)
                    float3 world : TEXCOORD4;
                    half3 normal : TEXCOORD5;
                #endif
                #if defined(PELAGIC_WATER)
                    half3 spill : TEXCOORD6;
                #endif
                #if defined(PELAGIC_DECK) || defined(PELAGIC_SKY)
                    half3 reflection : TEXCOORD3;
                #endif
                UNITY_VERTEX_OUTPUT_STEREO
            };
            Output vert(Input v)
            {
                Output o;
                UNITY_SETUP_INSTANCE_ID(v);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                float t=_SeaTime;
                float3 p=v.vertex.xyz;
                float3 n=v.normal;
                half3 col=v.color.rgb;
                #if defined(PELAGIC_SHARK)
                    // Travelling bend increases at the caudal peduncle. Keep the head quiet.
                    float h=saturate((2.9-p.z)*.116);
                    float phase=t*2.13 + p.z*.71;
                    float sway=h*h;
                    p.x+=sway*(1.28*sin(phase)+.3) + .035*sin(t*2.13);
                    n.z-=n.x*(sway*.91*cos(phase)-h*.30*sin(phase));
                    p.y+=.055*sin(phase)*saturate(abs(p.x)-.65);
                #elif defined(PELAGIC_RAY)
                    float span=abs(p.x)*.5;
                    p.y+=span*span*1.07*sin(t*2.04-2.4*span+p.z*.9);
                    p.x+=.075*sin(t*2.04+p.z)*saturate(-p.z);
                #elif defined(PELAGIC_FISH)
                    float phase=v.uv.w+t*1.33;
                    p.y+=.22*sin(phase*.57) + .05*cos(phase*1.2);
                    p.x+=.19*sin(phase*.53);
                    p.z+=.04*v.uv.z*sin(phase*6.1);
                    col*=.78+.38*sin(phase*1.51);
                #endif
                float3 world=mul(unity_ObjectToWorld,float4(p,1)).xyz;
                float3 dir=normalize(world-_WorldSpaceCameraPos);
                o.pos=UnityWorldToClipPos(world);
                #if defined(PELAGIC_DECK) || defined(PELAGIC_ROCK)
                    o.world=world;
                    o.normal=UnityObjectToWorldNormal(n);
                #endif
                #if defined(PELAGIC_WATER)
                    // Light the water seen through the glass. Sample once per vertex
                    // at screen distance so the distant reef and passing fish share
                    // the same pool of light instead of fading with the dome radius.
                    o.spill=0;
                    UNITY_BRANCH if (_ABPFilmImmersion>0 && ABPFilmActive())
                    {
                        float range=length(_ABPFilmOrigin.xyz-_WorldSpaceCameraPos);
                        o.spill=ABPFilmSpill(_WorldSpaceCameraPos+dir*range);
                    }
                #endif
                o.uv=v.uv;
                float2 map=(world.xz+world.y*float2(.45,.67))*.18;
                o.pattern=float4(map+t*float2(.021,.009), map.yx*1.2-t*float2(.014,.019));
                half quiet=smoothstep(.48,.91,dot(dir,_SeaScreen.xyz))*_SeaScreen.w;
                #if defined(PELAGIC_SKY)
                    o.reflection=half3(dir.xz*.495+.5, .037h*smoothstep(-.35,.28,-dir.y));
                    float2 shimmer=.0015*float2(sin(1.38*p.y+t*.63),cos(.79*p.x+t*.48));
                    o.uv.xy+=shimmer*smoothstep(.57,.88,v.uv.y);
                    o.pattern.xy=p.xz*.012+.5+shimmer*2.1;
                #elif defined(PELAGIC_DECK)
                    float3 localView=normalize(ObjSpaceViewDir(v.vertex));
                    float3 R=reflect(-localView,n);
                    half glancing=1-saturate(dot(localView,n));
                    o.reflection=half3(.5+.494*R.xz, v.uv.w*(.12+.65*glancing*glancing));
                    col*=col*2;
                #elif defined(PELAGIC_SHARK) || defined(PELAGIC_RAY) || defined(PELAGIC_FISH)
                    half3 N=UnityObjectToWorldNormal(n);
                    half key=saturate(dot(N,half3(-.42,.84,.34)));
                    half edge=1-abs(dot(N,dir));
                    col*=half3(.24,.44,.52)+key*half3(.56,.86,1.04);
                    col+=half3(.014,.07,.088)*edge*edge;
                    #if defined(PELAGIC_SHARK)
                        col*=.57+.43*saturate(.54+N.y*.6-N.z*.35);
                    #endif
                #endif
                o.color=half4(col,_SeaLight.w*(1-.74*quiet));
                o.shade=half2(v.color.a, saturate((length(world-_WorldSpaceCameraPos)-4)*.048));
                return o;
            }
            half4 frag(Output i) : SV_Target
            {
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                half3 c=i.color.rgb;
                half3 filmLight=0;
                #if defined(PELAGIC_SKY)
                    c=tex2D(_MainTex,i.uv.xy).rgb*c;
                    c=lerp(c,tex2D(_Outer,float2(i.uv.w,i.uv.y)).rgb*i.color.rgb,i.shade.x);
                    c=lerp(c,tex2D(_Pattern,i.pattern.xy).rgb,i.uv.z);
                    c+=tex2D(_Reflection,i.reflection.xy).rgb*i.reflection.z;
                #elif defined(PELAGIC_DECK) || defined(PELAGIC_ROCK) || defined(PELAGIC_SHARK) || defined(PELAGIC_RAY)
                    half2 a=tex2D(_Pattern,i.pattern.xy).rg;
                    half b=tex2D(_Pattern,i.pattern.zw).r;
                    half caustic=(a.x+b)*(.2+1.25*min(a.x,b));
                    #if defined(PELAGIC_DECK)
                        // Tiled finishes use the same atlas as the theatre seats.
                        half wood=step(.5,i.uv.z)*(1-step(1.5,i.uv.z));
                        half upholstery=step(1.5,i.uv.z);
                        float2 st=frac(i.uv.yx*float2(.93,.58))*.48+.01;
                        float2 dp=i.uv.yx*float2(.4464,.2784);
                        half grain=tex2Dgrad(_MainTex,st+float2(0,.5*wood),ddx(dp),ddy(dp)).r;
                        c*=clamp(1+wood*(grain-.21)*2.6+upholstery*(grain-.024)*6,.53,1.67);
                        half3 sheen=tex2D(_Reflection,i.reflection.xy).rgb;
                        c+=sheen*sheen*i.reflection.z*(.36+.61*i.uv.w);
                        half3 spill=ABPVenueLight(i.world,i.normal,i.uv.w,_SeaLight.rgb);
                        c+=i.shade.x*half3(.028,.124,.173)*caustic;
                        c+=i.shade.x*.124h*spill*(1-_ABPFilmImmersion);
                        filmLight=(.036h+.20h*i.shade.x)*spill;
                        c=c*(1+.17*c)/(1+.48*c);
                    #elif defined(PELAGIC_ROCK)
                        half3 detail=tex2D(_Outer,i.uv.xy).rgb;
                        c=lerp(c,detail*i.color.r*1.72,i.uv.z);
                        if (ABPFilmActive())
                        {
                            filmLight=ABPFilmDiffuse(i.world,i.normal)*(.06h+.58h*c);
                            c+=filmLight*(1-_ABPFilmImmersion);
                        }
                        c*=.68+caustic*.88;
                        c=lerp(c,half3(.002,.064,.12),.12+i.shade.y*.62);
                    #elif defined(PELAGIC_SHARK)
                        half spots=tex2D(_Pattern,i.uv.xy).g*i.shade.x;
                        half bars=pow(saturate(.5+.5*cos(15.7*i.uv.x+sin(i.uv.y*9))),6);
                        c*=1+spots*5.2+.37*bars*i.shade.x;
                        c+=i.shade.x*caustic*half3(.014,.047,.051);
                        c+=half3(.014,.083,.128)*caustic;
                        c=lerp(c,half3(.004,.105,.19),i.shade.y*.64);
                    #else
                        c*=.87+caustic*.96;
                        c+=half3(.003,.032,.058)*i.shade.y;
                    #endif
                #elif defined(PELAGIC_FISH)
                    c=lerp(c,half3(.004,.11,.25),i.shade.y*.65);
                #else
                    c=c*c;
                #endif
                #if defined(PELAGIC_WATER)
                    // Retain the reef detail and the whale's markings even with
                    // a white frame. A black film contributes no light.
                    filmLight+=(.26h*c+.09h*Luminance(c))*i.spill;
                #endif
                return half4(c*i.color.a*ABPHouseLight(.12h)+filmLight*_ABPFilmImmersion,1);
            }
            ENDCG
        }
    }
}
