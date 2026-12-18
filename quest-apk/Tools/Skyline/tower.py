"""Rebuild the seated tower, flight deck, light fields and sightline checks."""
import gzip
import struct

from forms import *
from lounge import lounge
from flight import flight_deck
from irradiance import bake, verify

rim = 6.47


def skyline():
    # Most pixels go into the forward 132 degrees. Hide the two returns behind
    # the structural ribs, reusing only the distant (eastern) part of the vista.
    for a,b,u0,u1 in ((-142,-66,.99,.414),(-66,66,0,1),(66,142,1,.424)):
        def longitude(u):
            # Keep the crown clear of the hammer and the screen at the seat.
            return u0+(u1-u0)*u+(.022*sin(pi*u*2) if a==-66 else 0)
        def weather(u):
            # Side windows reuse only quiet clouds, never a second column of light.
            x = longitude(u)
            if a == -66:
                return (x, 1, 0, 0)
            return (.60+.40*(x-.414)/.586, 0, 0, 0)
        def point(u,v):
            d = direction(radians(a+(b-a)*u))
            h = (.533-v)*.795
            city.vert(eye+170*(d+Y*h),(longitude(u),v),cue=weather(u))
        city.grid(56,1,point)
        # A high strip fills the top panes beyond the photographed field.
        def upper(u,v):
            d = direction(radians(a+(b-a)*u))
            city.vert(eye+170*(d+Y*(.533*.795+v*1.1)),(longitude(u),0),color=(1-v*.82,)*3,cue=weather(u))
        city.grid(38,1,upper)


def ribs():
    for deg in (0,14,28,66,81,99,118,133):
        for sign in ((1,) if deg==0 else (-1,1)):
            a = radians(deg*sign)
            d, t = direction(a), direction(a+pi/2)
            w = .036 if deg < 45 else (.44 if deg==66 else .082)
            box(d*rim+2.09*Y, t*w, Y*5.22, d*.122, color=ink)
            box(d*(rim-.064)+2.09*Y, Y*5.22, t*w*.22, d*.009, steps=6, color=steel)
    for h, thick, width, color in ((-.52,.145,.22,ink),(-.436,.017,.23,gold),(3.81,.026,.041,ink),
                                   (4.07,.052,.095,steel),(4.38,.58,.33,ink),(4.1,.039,.36,gold)):
        for start in range(-136,136,4):
            d=direction(radians(start+2))
            t=direction(radians(start+92))
            box(d*(rim*cos(radians(2)))+Y*h, t*(2*rim*sin(radians(2))+.013), Y*thick, d*width, color=color)
    # Structural forks and their split collars frame the view, without a glass
    # transparency pass over the sky. Inset bolts catch the practical lights.
    for angle in (-123,-66,66,123):
        d,t=direction(radians(angle)), direction(radians(angle+90))
        foot=5.88*d
        height=1.53 if abs(angle)==66 else 2.49
        join=5.95*d+Y*height
        tube(foot-.55*Y,join,.197,18,.262,color=steel)
        for side in (-1,1):
            arc=38 if abs(angle)==66 and angle*side<0 else 35
            top = direction(radians(angle+side*arc))*5.8 + Y*4.47
            axis=unit(top-join)
            tube(join,top,.221,16,.17,color=steel)
            for h in (.27,np.linalg.norm(top-join)-.35):
                tube(join+axis*h,join+axis*(h+.046),.235 if h < 1 else .204,16,color=gold)
            end = d*2.3 + t*.87*side + Y*4.79
            tube(top-.17*Y,end,.145,10,tip=.08,color=steel)
        for y in (.014,height-.31,height-.06):
            p=foot+(join-foot)*(y/height)
            radius=.22+.07*y/height
            tube(p,p+Y*.125,radius,20,cap=True,color=gold)
            for a in (-.68,0,.68):
                n = -d*cos(a)+t*sin(a)
                tube(p+.063*Y+n*(radius-.003),p+.063*Y+n*(radius+.011),.023,6,cap=True,color=silver)


def shell():
    skyline()
    ribs()
    # Recessed brass lights along the lip of the window step.
    for angle in window_lights:
        d=direction(angle)
        t=direction(angle+pi/2)
        q=4.34*d
        box(q,t*.19,d*.066,Y*.012,color=gold)
        light(q+Y*.009,t*.114,d*.031,(1.,.758,.447))
        halo(q+Y*.023,.134,(.66,.326,.087))
    # One light field covers both the polished floor and low-pile inset rug.
    def circle_floor(u,v):
        radius=(0,4.38,4.413,4.5,5.97,rim+.054)[round(v*5)]
        d=direction(u*tau)
        y=-.52*np.clip((radius-4.38)/.12,0,1)*np.clip((d[2]-.24)*4,0,1)
        p = d*radius+Y*y
        deck.vert(p,(p[0]/13+.5,p[2]/13+.5))
    deck.grid(100,5,circle_floor)
    deck.quad([np.array([x,.016,z]) for x,z in [(-2.81,-2.1),(-2.81,2.93),(2.81,2.93),(2.81,-2.1)]],
              [(0,0),(0,1),(1,1),(1,0)],cue=(1,0,0,0))
    for x in (-2.78,2.78):
        box(X*x+Y*.015+Z*.415,Z*5.0,X*.04,Y*.008,mat=cloth,color=(.63,.5,.35))
    for z in (-2.07,2.90):
        box(Z*z+Y*.015,X*5.54,Z*.04,Y*.008,mat=cloth,color=(.63,.5,.35))
    # Solid ceiling with a recessed elliptical rib and central turbine motif.
    lathe(Y*4.66,Y,[(6.72,0),(5.98,-.13),(5.75,-.13),(5.47,.04),(4.8,.10),
                    (3.21,.06),(3.2,-.02),(2.4,-.19),(2.1,-.24),(1.93,-.06),(0,-.06)],64,color=steel)
    for r,y in ((5.81,4.51),(2.38,4.44),(2.06,4.46)):
        lathe(Y*y,Y,[(r+.023,.02),(r,.0),(r-.04,0)],64,color=gold)
    for i in range(24):
        d=direction(i*tau/24)
        t=direction((i+.35)*tau/24)
        tube(d*2.17+Y*4.49,t*5.6+Y*4.58,.042,6,color=ink)
        if i%2 and (i>=4 and i<=20):
            p=t*4.6+Y*4.49
            tube(p,p-Y*.011,.068,10,glow=((.95,.71,.42),0),cap=True)
            halo(p,.29,(.28,.145,.06))
    for r in (.48,.66,1.77):
        lathe(4.58*Y,Y,[(r+.03,0),(r,-.025),(r-.01,-.025)],48,glow=((.49,.36,.21),0))


def wall():
    # The display is shallow. Its back plate sits behind a real walnut sill and
    # separate projecting shelves, dividers and dark side reveals.
    dist=4.39
    wall=-dist*Z
    plane(wall-.03*Z+Y*2.39,-X*9.93,Y*4.86,Z,(12,4),color=ink)
    gallery.quad([wall+X*x+Y*y for x,y in ((4.3,.205),(4.3,3.075),(-4.3,3.075),(-4.3,.205))],
                 [(0,1),(0,0),(1,0),(1,1)])
    for x in (4.33,1.633,-1.88,-4.33):
        box(wall+X*x+Y*1.64+Z*.15,Y*3.,X*.062,Z*.36,steps=5,color=steel)
        box(wall+X*x+Y*1.64+Z*.335,Y*2.96,X*.016,Z*.009,steps=4,color=gold)
    for h in (.164,3.145):
        box(wall+Y*h+.135*Z,X*8.91,Z*.52,Y*.12,mat=wood,steps=12)
    for y in (.97,1.67,2.33):
        box(wall+X*2.98+Y*y+Z*.09,X*2.62,Z*.23,Y*.044,mat=wood,steps=4)
    for side in (-1,1):
        box(wall+side*4.74*X+Y*1.94+.15*Z,X*.75,Y*4.35,Z*.45,mat=wood)
        for i in range(7):
            box(wall+side*(4.47+i*.09)*X+Y*2.13+.397*Z,Y*4.38,X*.033,Z*.055,steps=4,color=steel)
    for y in (3.33,3.45,4.12):
        box(wall+Y*y+.1*Z,X*9.67,Y*.038,Z*.12,steps=12,color=gold)
    # Recessed entrance and double door to the right, at the skyline seam.
    for s in (-1,1):
        p = s*5.52*X - 3.12*Z
        d = unit(p)
        t = np.cross(d,Y)
        box(p+2.33*Y, t*3.73,Y*4.7,d*.27,color=ink)
        for q in (-1,1):
            box(p+1.52*Y+q*.505*t-d*.12,Y*3.04,t*.995,d*.116,steps=5,color=steel)
            light(p+q*1.047*t+1.49*Y-d*.19,.016*t,Y*2.98,(.72,.415,.164))
        light(p+1.24*t+1.37*Y-.16*d,t*.093,Y*.092,(.31,.58,.69),1)


def main():
    shell()
    wall()
    lounge()
    flight_deck()
    verify()
    bake()
    data = bytearray(struct.pack("<4si",b"SEA3",len(batches)))
    for b in batches:
        data += b.pack()
        data += np.asarray(b.norm,"<f4").tobytes()
    assert sum(len(b.pos) for b in batches) < 65536
    print("Skyline", sum(len(b.pos) for b in batches), "verts",sum(len(b.tri) for b in batches), "tris")
    (OUT/"Skyline.abshow").write_bytes(gzip.compress(data,compresslevel=7,mtime=0))


if __name__ == "__main__":
    main()
