"""Furniture and tabletop details. The player can lean over the objects."""
from forms import *


def sofa(p, r, depth, length, cushions, accent=False):
    # r points along the length, depth points to the back.
    rounded(p+.165*Y, r*(length-.065),.23*Y,depth*.965,.075,2,mat=hide,color=(.58,.55,.51))
    rounded(p+.528*Y+depth*.422, r*length,.67*Y,depth*.226,.094,3,mat=hide,sag=.012)
    span = (length-.273)/cushions
    for i in range(cushions):
        q = p + r*span*(i-(cushions-1)*.5)
        rounded(q+.363*Y-.069*depth, r*(span-.009),.238*Y,depth*.87,.081,4,sag=.018,mat=hide)
        rounded(q+.709*Y+.208*depth, r*(span-.014),.68*Y+depth*.143,depth*.245-Y*.052,
                .10,4,sag=.04,mat=hide)
        # Rolled seam on the front of each padded cushion.
        for y in (.324,.409):
            a=q-.505*depth+Y*y
            tube(a-r*(span*.5-.066),a+r*(span*.5-.066),.0046,5,mat=hide,color=(.55,.51,.45))
    for k in (-1,1):
        q=p+r*(length-.152)*.5*k
        rounded(q+Y*.405-.034*depth,r*.165,Y*.51,depth*.958,.08,3,mat=hide,sag=.019)
        for s in (-1,1):
            tube(q+depth*s*.328+.016*Y,q+depth*s*.322+Y*.165,.031,8,tip=.049,color=gold)
    if accent:
        q=p+r*(length*.5-.535)+Y*.747-.06*depth
        a=unit(.91*r-.23*Y+.12*depth)
        b=unit(.86*Y+.24*r+.28*depth)
        rounded(q,.60*a,.54*b,.212*unit(np.cross(a,b)),.10,6,sag=.062,mat=cloth,color=(1.,.84,.66))
        # Woven throw draped over the near arm of the chaise.
        def drape(u,v):
            h = .476+.197*np.exp(-((v-.73)*4.7)**2)-.88*max(0,.29-v)
            wave = .010*sin(39*u+6*v)+.007*sin(62*u-8*v)+.017*sin(22*u+5*v)
            pos = p + r*(length*.5-.816+v*.9) + depth*(-.408+u*.47+.041*v) + Y*(h+wave+.026)
            n = unit(Y + depth*(.29*sin(28*u+v*4)) + r*(v-.6))
            lightness=.93 if .045<u<.08 or .92<u<.96 else .53
            vertex(pos,n,(u,v),mat=cloth,color=(lightness,lightness,lightness*1.12))
        props.grid(36,21,drape)


def hammer(p):
    a = unit(X+.43*Z)
    b = unit(Z-.43*X)
    # A solid chamfered head with darker recessed end panels and two silver collars.
    def section(x,w,h,bevel):
        return [p+x*a+Y*.106+b*z+Y*y for z,y in
                ((-w,-h+bevel),(-w+bevel,-h),(w-bevel,-h),(w,-h+bevel),
                 (w,h-bevel),(w-bevel,h),(-w+bevel,h),(-w,h-bevel))]
    last=None
    for x,scale,c in ((-.166,.80,steel),(-.151,1.,silver),(-.135,1.,steel),(-.119,.94,ink),
                      (-.111,1.,silver),(.111,1.,(.73,.77,.79)),(.119,.94,steel),(.135,1.,ink),
                      (.151,1.,silver),(.166,.8,silver)):
        ring=section(x,.097*scale,.106*scale,.024)
        if last is not None:
            for j in range(8):
                polygon([last[j-1],ring[j-1],ring[j],last[j]],color=c)
        if abs(x)>.165:
            polygon(ring,color=(.61,.65,.67))
        last=ring
    for s in (-1,1):
        c=p+.106*Y+.0985*b*s
        forge.quad([c+Y*y+a*x for x,y in ((-.105,-.081),(-.105,.081),(.105,.081),(.105,-.081))],
                   [(0,1),(0,0),(1,0),(1,1)],normal=b*s)
    base=p+.21*Y
    lathe(base,Y,[(.046,0),(.046,.009),(.022,.018),(.021,.286),(.027,.296),(.025,.31),(0,.312)],16,color=silver)
    for j in range(10):
        h=.019+.027*j
        lathe(base,Y,[(.021,h),(.024,h+.005),(.024,h+.022),(.021,h+.025)],12,
              mat=hide,color=(.55,.4,.36))
    strap = unit(X-Z*1.7)
    loop=[base+(.214+.108*cos(t))*Y+(.068+.032*sin(t)-.029*cos(t))*strap
          for t in np.linspace(-.49,5.49,18)]
    wire([base+.302*Y+.019*strap,*loop,base+.306*Y+.026*strap],.006,count=6,mat=hide)


def glass(p):
    # Faceted cut glass and amber caustics are baked as opaque facets.
    lathe(p,Y,[(.04,0),(.048,.009),(.049,.028),(.05,.058),(.051,.116),(.048,.116),
               (.047,.059),(.0,.058)],16,color=(.61,.45,.29))
    for j in range(16):
        a = tau*j/16
        c = (.91,.68,.33) if j%2 else (.47,.28,.15)
        polygon([p+direction(a-.19)*.051+Y*.039,p+direction(a)*.052+Y*.015,
                 p+direction(a+.19)*.051+Y*.039,p+direction(a)*.052+Y*.087],color=c)
        # Alternating amber and cool glints on each cut facet.
        side=p+direction(a)*.051
        end=side+Y*(.094 if j%3 else .073)
        tube(side+Y*.013,end,.0011,4,glow=((.85,.58,.31) if j%2 else (.43,.5,.62),0))
        tube(side+Y*.026,p+direction(a+.19)*.052+Y*.054,.00093,4,glow=((.77,.52,.3),0))
    lathe(p,Y,[(.051,.009),(.0525,.014),(.0525,.042),(.051,.055)],16,glow=((.52,.244,.057),0))
    lathe(p,Y,[(.0525,.014),(.053,.016),(.0525,.018)],16,glow=((.94,.56,.14),0))
    lathe(p,Y,[(.047,.06),(0,.06)],16,glow=((.67,.278,.047),0))
    lathe(p,Y,[(.052,.115),(.051,.117),(.048,.117)],24,color=(1.,.89,.67))


def table():
    p = np.array([-1.174,.0,1.602])
    top = p+.541*Y
    lathe(p,Y,[(.333,.017),(.334,.027),(.317,.038),(.126,.067),(.093,.41),
               (.241,.456),(.483,.475),(.516,.5),(.518,.523),(.506,.54)],44,mat=wood)
    lathe(p,Y,[(.516,.498),(.521,.501),(.521,.507),(.516,.512)],44,color=gold)
    def disc(u,v):
        d = direction(tau*u)
        vertex(top+d*v*.507,Y,(.5+.49*d[0]*v,.5+.49*d[2]*v),mat=wood,gloss=.37)
    props.grid(100,35,disc)
    hammer(top+X*.035+Z*.024)
    glass(top+X*.014-Z*.266)
    base=lamp-.306*Y
    lathe(base,Y,[(.128,0),(.129,.01),(.115,.027),(.042,.039),(.034,.067),
                  (.023,.261),(.045,.31)],24,color=(.53,.39,.2))
    lathe(lamp,Y,[(.169,-.009),(.168,.012),(.153,.047),(.131,.071),(.088,.094),(.04,.103),(0,.104)],48,color=(.54,.42,.29))
    lathe(lamp,Y,[(.17,-.01),(.16,-.014),(0,-.014)],32,glow=((1.,.871,.58),0))
    tube(lamp-Y*.052,lamp-Y*.012,.039,12,glow=((1.,.965,.83),0),cap=True)
    halo(lamp-Y*.038,.236,(.46,.246,.045))


def lounge():
    sofa(1.85*X+Z*.97,-Z,X,2.68,3,True)
    sofa(-2.31*X+Z*.026,Z,-X,1.87,2)
    sofa(-Z*1.47,X,-Z,2.81,3)
    table()
    # Low sill console, copper bar rail and stools across the back.
    rounded(Z*-3.52+Y*.78+X*2.694,2.92*X,.83*Y,.72*Z,.078,3,mat=wood)
    rounded(Z*-3.505+Y*1.227+X*2.694,3.11*X,.083*Y,.85*Z,.039,3,color=steel)
    light(Z*-3.154+Y*1.132+X*2.694,2.75*X,.026*Y,(1.,.61,.26))
    tube(Z*-3.11+Y*.386+X*1.37,Z*-3.11+Y*.386+X*4.04,.035,12,color=gold)
    for x in (1.99,3.13):
        p=X*x-2.67*Z
        lathe(p,Y,[(.25,0),(.245,.023),(.122,.057),(.047,.11),(.04,.69),(.194,.73)],16,color=steel)
        lathe(p,Y,[(.224,.703),(.236,.744),(.23,.793),(.208,.816),(0,.823)],20,mat=hide)
        lathe(p,Y,[(.235,.73),(.236,.744)],20,color=gold)
    glass(2.03*X+1.27*Y-3.36*Z)
    glass(2.326*X+1.27*Y-3.61*Z)
