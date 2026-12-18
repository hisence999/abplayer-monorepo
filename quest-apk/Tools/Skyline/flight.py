"""Cantilevered pad and an original twin-fin VTOL, seen from the port bow."""
from forms import *


def flight_deck():
    d=direction(radians(49))
    t=direction(radians(139))
    p=22.6*d+.33*Y
    # The inner edge subtends ~26 degrees. Offset its front rail from film edges.
    # Service bridge reaches the rear edge, leaving a clear view under the nose.
    anchor=6.34*direction(radians(86))+.33*Y
    bridge=p-anchor
    cross=unit(np.cross(Y,bridge))
    box((p+anchor)*.5-1.25*Y,bridge,2.44*cross,.85*Y,color=ink,gloss=.09,exterior=True)
    box((p+anchor)*.5-.846*Y,bridge,2.51*cross,.09*Y,color=steel,exterior=True)
    lathe(p,Y,[(2.1,-3.83),(6.52,-1.06),(7.065,-.78),(7.1,-.19),(7.08,-.062),
               (6.98,0),(6.4,.0),(4.,0),(0,0)],56,color=(.163,.182,.205),gloss=.19,exterior=True)
    lathe(p,Y,[(7.105,-.225),(7.14,-.172),(7.105,-.152)],56,color=silver,exterior=True)
    for r in (6.97,5.85,4.14):
        lathe(p+.012*Y,Y,[(r,0),(r-.084,0)],56,glow=((.49,.36,.19),1))
    for i in range(36):
        a = tau*i/36
        q = p + direction(a)*6.971
        q2 = p + direction(a+tau/36)*6.971
        tube(q,q+.42*Y,.027,6,color=steel,exterior=True)
        tube(q+.35*Y,q2+.35*Y,.015,5,color=gold,exterior=True)
        if i%2==0:
            tube(q+.40*Y,q+.47*Y,.04,6,cap=True,glow=((1.,.62,.2),1))
            halo(q+.47*Y,.32,(.61,.26,.049),1)
    for i in range(18):
        v=direction(tau*i/18)
        tube(p+6.82*v-.84*Y,p+2.61*v-3.62*Y,.093,6,color=ink,exterior=True)
    aircraft(p, unit(-t-.32*d))


def aircraft(p,f):
    right=np.cross(Y,f)
    def at(x,y,z):
        return p+x*right+y*Y+z*f

    def plate(coords,c):
        polygon([at(*k) for k in coords],color=c,exterior=True)

    def hull(stations, color, top=False):
        prev=None
        for z,h,width,height in stations:
            ring=[]
            for a in np.linspace(0,tau,17):
                v = max(0,sin(a)) if top else sin(a)
                ring.append((cos(a)*width,h+height*v,z))
            if prev is not None:
                for i in range(8 if top else 16):
                    plate([prev[i],ring[i],ring[i+1],prev[i+1]],color)
            prev = ring
    shell=(.345,.397,.47)
    hull([(6.24,1.48,.017,.018),(4.,1.5,.82,.306),(2.5,1.51,1.09,.63),
          (.7,1.48,1.48,.79),(-1.5,1.38,1.64,.73),(-3.9,1.39,1.27,.49),(-4.76,1.38,.86,.32)],shell)
    hull([(4.7,1.655,.03,.02),(3.18,1.85,.57,.51),(2.28,1.99,.647,.64),
          (1.25,2.02,.716,.42),(.62,1.96,.71,.08)],(.107,.207,.30),True)
    for side in (-1,1):
        def part(points,c=shell):
            plate([(side*x,y,z) for x,y,z in points],c)
        def pos(x,y,z):
            return at(x*side,y,z)
        # Cranked leading edge, folded wing tip, and canted tail.
        for h,c in ((1.56,shell),(1.428,steel)):
            part([(.72,h,3.83),(1.95,h,1.64),(5.52,h,-2.456),(5.21,h,-3.219),(1.12,h,-3.973)],c)
        part([(.72,1.56,3.83),(5.52,1.56,-2.456),(5.52,1.43,-2.456),(.72,1.43,3.83)],silver)
        part([(5.52,1.56,-2.456),(5.76,2.35,-3.63),(5.35,2.1,-3.86),(5.21,1.55,-3.219)])
        part([(1.39,1.63,-1.235),(2.32,3.68,-3.774),(2.39,3.63,-4.83),(1.51,1.53,-4.67)])
        part([(1.931,2.673,-2.914),(2.206,3.305,-3.634),(2.203,3.219,-3.912)],gold)
        for x in (1.589,3.285):
            a=pos(x,1.451,-3.85 if x<2 else -2.69)
            length=5.4 if x<2 else 2.5
            r=.58 if x<2 else .36
            lathe(a,f,[(r*.71,0),(r*1.07,.84),(r,length*.81),(r*.84,length),
                       (r*.635,length),(r*.523,length-.23)],10,color=steel,exterior=True)
            tube(a+f*(length-.28),a+f*(length-.24),r*.629,10,cap=True,color=ink,exterior=True)
        for x,y,z in ((1.79,1.511,2.02),(5.518,1.58,-2.59)):
            q = pos(x,y,z)
            tube(q,q+Y*.045,.06,6,cap=True,glow=((1.,.37,.085),1))
            halo(q,.37,(.67,.25,.06),1)
        wire([pos(.53,1.858,3.25),pos(.599,2.385,2.48),pos(.28,2.56,2.23),
              pos(0,2.627,2.28)],.028,count=6,color=steel,exterior=True)
    for x,z in ((0,3.4),(-1.34,-1.66),(1.34,-1.66)):
        q=at(x,.294,z)
        tube(q,at(x,1.26,z-.2),.078,6,color=steel,exterior=True)
        lathe(q-right*.115,right,[(0,0),(.246,0),(.272,.036),(.272,.18),(.245,.23),(0,.23)],
              12,color=ink,gloss=.04,exterior=True)
        for side in (-1,1):
            tube(q+right*.115*side,q+right*.119*side,.13,12,cap=True,color=steel,exterior=True)
