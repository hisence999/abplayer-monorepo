Shader "ABPlayer/Skyline"
{
    Properties
    {
        _MainTex ("Surface",2D)="white"{}
        _Detail ("Baked response or idle sky",2D)="white"{}
        _VenueLighting ("Film tint and exposure",Vector)=(0,0,0,1)
        _HouseLights ("Lamps, glass, ambient, film",Vector)=(1,1,1,0)
        _SkyMotion ("Sky drift and exposure",Vector)=(0,0,1,0)
        _Style ("Batch",Float)=0
        _Write ("Depth write",Float)=1
        _Add ("Additive",Float)=0
    }
    SubShader
    {
        Tags { "Queue"="Geometry" "RenderType"="Opaque" "DisableBatching"="True" }
        Pass
        {
            Cull Off
            ZWrite [_Write]
            Blend One [_Add]
            CGPROGRAM
            #pragma target 3.0
            #pragma vertex vert
            #pragma fragment frag
            #pragma multi_compile_instancing
            #include "UnityCG.cginc"
            #include "../EnvironmentFilmLight.cginc"

            sampler2D _MainTex, _Detail;
            half4 _VenueLighting, _HouseLights;
            half _Style, _Add;
            float4 _SkyMotion;

            struct Input
            {
                float4 pos : POSITION;
                float3 normal : NORMAL;
                half4 color : COLOR;
                float2 uv : TEXCOORD0;
                float4 cue : TEXCOORD1;
                UNITY_VERTEX_INPUT_INSTANCE_ID
            };
            struct Output
            {
                float4 pos : SV_POSITION;
                float4 uv : TEXCOORD0;
                half4 color : TEXCOORD1;
                half4 lighting : TEXCOORD2;
                half3 norm : TEXCOORD3;
                half3 view : TEXCOORD4;
                float3 world : TEXCOORD5;
                float3 eye : TEXCOORD6;
                UNITY_VERTEX_INPUT_INSTANCE_ID
                UNITY_VERTEX_OUTPUT_STEREO
            };

            // The exposure slider controls the authored sky and lamps. A film
            // still illuminates the room when those lights are fully off.
            half FilmExposure()
            {
                return ABPFilmActive() ? max(_VenueLighting.w, .61h + .23h*_ABPFilmImmersion) : _VenueLighting.w;
            }

            Output vert(Input v)
            {
                UNITY_SETUP_INSTANCE_ID(v);
                Output o;
                UNITY_TRANSFER_INSTANCE_ID(v,o);
                UNITY_INITIALIZE_VERTEX_OUTPUT_STEREO(o);
                o.uv = float4(v.uv.x,1-v.uv.y,v.pos.xz);
                o.color = half4(GammaToLinearSpace(v.color.rgb),v.color.a);
                o.lighting = 0;
                o.norm = 0;
                o.view = 0;
                o.world = mul(unity_ObjectToWorld,v.pos).xyz;
                // Avoid dynamic eye-array indexing inside divergent style branches
                // in the Android multiview fragment shader.
                o.eye = _WorldSpaceCameraPos;
                half lamps = _HouseLights.x * ABPHouseLight(.16h);
                half glass = _HouseLights.y * ABPHouseLight(.14h);
                half fill = _HouseLights.z * ABPHouseLight(.10h);
                int style = (int)_Style;
                if (style==0)
                {
                    o.norm = v.normal;
                    o.view = ObjSpaceViewDir(v.pos);
                    half outside=step(1.5h,v.cue.w);
                    o.color.rgb *= lerp(fill,glass,outside);
                    o.color.a = v.cue.w-outside*2;
                    o.lighting.rgb = v.cue.xyz*lamps;
                    half receive = ABPFilmActive() && outside < .5h
                        ? lerp(v.color.a,.35h+1.25h*v.color.a,_ABPFilmImmersion)
                        : v.color.a;
                    o.lighting.w = receive*_HouseLights.w;
                }
                else if (style==1)
                {
                    o.color.a = v.cue.x;
                }
                else if (style==2)
                {
                    o.color.rgb *= glass*half3(.75,.82,.84);
                    o.uv.z = v.cue.x;
                    o.lighting.x = lerp(.46h,.32h,v.cue.y);
                    o.lighting.y = lerp(1,_SkyMotion.z,.83h);
                }
                else if (style==3)
                {
                    o.color.rgb *= lamps*.68h + fill*.09h;
                }
                else if (style==4 || style==6)
                {
                    // Small landing lights retain a warm point through tinted glazing.
                    o.color.rgb *= v.cue.x > .5 ? .18h*ABPHouseLight(.22h)+.82h*glass : lamps;
                    o.color.a = 0;
                }
                else if (style==7)
                {
                    half facing = .7h+.3h*v.uv.y;
                    o.color.rgb = (half3(.061,.109,.168)*fill+half3(.405,.239,.109)*lamps*(1.5h-v.uv.x))*facing;
                    half3 spill = ABPFilmActive() ? ABPFilmSpill(o.world)*(1.35h+1.15h*_ABPFilmImmersion) : _VenueLighting.rgb;
                    o.color.rgb *= _VenueLighting.w;
                    o.color.rgb += spill*_HouseLights.w*.098h*FilmExposure();
                }
                // City, emissives and background have no screen contribution.
                if (style >= 2 && style != 7) o.color.rgb *= _VenueLighting.w;
                o.pos = UnityObjectToClipPos(v.pos);
                return o;
            }

            // Approximate the long window, brass cove and soft-box reflections
            // on brushed metal and leather. No second scene camera or cubemap.
            half3 highlights(Output i, half2 bump, half3 albedo, float3 wn)
            {
                half3 v = normalize(i.view);
                half3 n = normalize(i.norm + half3(bump.x,bump.y,bump.x)*.21h);
                half3 r = reflect(-v,n);
                half edge = 1-saturate(abs(dot(n,v)));
                edge *= edge;
                half metal = step(.5h,i.uv.x)*(1-step(.5h,i.uv.y));
                half hide = step(.5h,i.uv.x)*step(.5h,i.uv.y);
                half gloss = (.012h + 1.02h*metal + .356h*hide)*i.color.a;
                half3 sky = half3(.36,.62,1)*_HouseLights.y*ABPHouseLight(.14h);
                half3 gold = half3(1,.49,.19)*_HouseLights.x*ABPHouseLight(.16h);
                half band = saturate(1-abs(r.y-.07h)*(3+5*metal));
                half frame = saturate(1-abs(r.y-.39h)*(9+28*metal));
                half lamp = saturate(1-abs(r.x+.41h)*(4+10*metal));
                half rim = saturate(1-abs(r.x-.72h)*(6+16*metal));
                half broad = saturate(.52h+.48h*r.z);
                half3 glints = sky*(band*band* (.27h+.4h*edge)+.13h*edge)*broad;
                glints += gold*(frame*frame*.82h + lamp*lamp*.31h + rim*rim*.41h);
                glints *= _VenueLighting.w;
                glints += FilmExposure() * (ABPFilmActive()
                    ? ABPFilmSheen(i.world,wn,.34-.20*saturate(metal+.4*hide),i.eye)*(saturate(i.lighting.w)*(.75h+.85h*_ABPFilmImmersion))
                    : _VenueLighting.rgb*_HouseLights.w*band*broad*.3h);
                return glints * gloss * (.64h+.57h*albedo);
            }

            half4 frag(Output i) : SV_Target
            {
                UNITY_SETUP_INSTANCE_ID(i);
                UNITY_SETUP_STEREO_EYE_INDEX_POST_VERTEX(i);
                int style = (int)_Style;
                float2 uv=i.uv.xy;
                half3 result=0;
                UNITY_BRANCH if (style==0)
                {
                    half3 surface=tex2D(_MainTex,uv).rgb;
                    half3 relief=tex2D(_Detail,uv).rgb;
                    half2 slope=relief.rg-.5h;
                    half occ=relief.b*1.35h;
                    half3 light=i.color.rgb*(occ-.64h*slope.g) + i.lighting.rgb*(occ+slope.r*.91h);
                    float3 wn=UnityObjectToWorldNormal(normalize(i.norm + half3(slope.x,slope.y,slope.x)*.21h));
                    half3 film=_VenueLighting.rgb*i.lighting.w*(.20h+slope.g*.17h);
                    if (ABPFilmActive())
                        film=ABPFilmDiffuse(i.world,wn)*i.lighting.w*(.42h+.58h*_ABPFilmImmersion)*(.85h+slope.g*.25h);
                    light *= _VenueLighting.w;
                    film *= FilmExposure();
                    result=surface*max(0, light+film) + film*.061h + highlights(i,slope,surface,wn)*occ;
                }
                else if (style==1)
                {
                    float2 xz=i.uv.zw;
                    half rug=i.color.a;
                    float2 st=xz*lerp(float2(.42,1.11),float2(1.58,1.58),rug);
                    float2 tile=abs(frac(st*.5)*2-1)*.468+.016;
                    half3 diffuse=tex2D(_MainTex,float2(tile.x,1-tile.y-.5*rug)).rgb;
                    half4 bake=tex2D(_Detail,.5+float2(xz.x,-xz.y)/13);
                    bake*=bake;
                    half grain=saturate(dot(diffuse,half3(1.46,1.96,1.49)));
                    half3 window=half3(.088,.187,.395)*_HouseLights.z*ABPHouseLight(.10h);
                    half3 lamp=half3(1.,.483,.207)*(.174h+bake.g*1.82h)*_HouseLights.x*ABPHouseLight(.16h);
                    half3 spill=_VenueLighting.rgb*_HouseLights.w;
                    half spec=(1-rug)*(.095h+grain*.96h);
                    half reflection=bake.a*spec*_HouseLights.y*ABPHouseLight(.14h)*.27h;
                    half patch=(1-smoothstep(1.48,2.76,abs(xz.x)))*smoothstep(1.47,3.1,xz.y);
                    window *= _VenueLighting.w;
                    lamp *= _VenueLighting.w;
                    reflection *= _VenueLighting.w;
                    spill *= FilmExposure();
                    half3 indirect=window+lamp+spill*bake.b*.62h;
                    half3 floorSpec=spill*spec*patch*.52h;
                    if (ABPFilmActive())
                    {
                        float3 up=UnityObjectToWorldNormal(float3(0,1,0));
                        half3 diff=ABPFilmDiffuse(i.world,up)*_HouseLights.w*(.55h+.65h*_ABPFilmImmersion);
                        half3 sheen=ABPFilmSheen(i.world,up,.30,i.eye)*_HouseLights.w*(.42h+.45h*_ABPFilmImmersion);
                        diff *= FilmExposure();
                        sheen *= FilmExposure();
                        indirect=window+lamp+diff*(.35h+.95h*bake.b);
                        floorSpec=sheen*spec*(.35h+.65h*patch);
                    }
                    result=bake.r*(diffuse*indirect + spec*lamp*(.024h+.19h*bake.g) +
                        reflection*half3(.38,.49,.75) + floorSpec);
                }
                else if (style==2)
                {
                    half3 city = tex2D(_MainTex,uv).rgb;
                    UNITY_BRANCH if (_HouseLights.w < 1)
                    {
                        // The storm is registered to the roofline. Keep the original
                        // foreground streets and fade to the clear plate at showtime.
                        half3 weather = tex2D(_Detail,i.uv.zy).rgb;
                        half sky = smoothstep(i.lighting.x,i.lighting.x+.085h,uv.y);
                        half exposure = lerp(1,i.lighting.y,smoothstep(.42h,.67h,uv.y));
                        city = lerp(city,weather*exposure,sky*(1-_HouseLights.w));
                    }
                    result = city*i.color.rgb;
                }
                else if (style==6)
                {
                    half2 d=uv*2-1;
                    half r=saturate(1-dot(d,d));
                    result=i.color.rgb*r*r*r*r*.56h;
                }
                else if (style==4) result=i.color.rgb*1.4h;
                else result=tex2D(_MainTex,uv).rgb*i.color.rgb;
                return half4(result,1-_Add);
            }
            ENDCG
        }
    }
}
