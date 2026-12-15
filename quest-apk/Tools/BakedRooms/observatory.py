"""Bake the Pelagic observation lounge. Run 'python observatory.py' before PelagicBuilder.Build."""
import numpy as np
from scipy.ndimage import gaussian_filter
from PIL import Image
from room import Mesh, ROOT, unit, pigment

out = ROOT/'Pelagic'
mesh = Mesh()
pi = np.pi
rng = np.random.default_rng(1412)
# Tint, surface family, reflectance, caustic response. Luminous inlays use negative families.
steel = ('294052', 0, .62, .34)
lacquer = ('152637', 0, .4, .25)
brass = ('d39756', 0, .91, .56)
gold = ('edc480', 0, .82, .56)
oak = ('99542e', 1, .24, .78)
wood = ('71391e', 1, .31, .53)
slate = ('475467', 3, .22, .47)
cloth = ('1a5260', 2, .09, .52)
cognac = ('b3562e', 2, .12, .7)
linen = ('e3cdaa', 2, .13, .72)
light = ('ffb569', -1, .06, 0)
milk = ('ffe2a1', -2, .09, 0)
bulbs = []


def yaw(theta):
    c, s = np.cos(theta), np.sin(theta)
    return np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])


def radial(t):
    return np.stack((np.sin(t), np.zeros_like(t), np.cos(t)), -1)


def grid(p, n, tex, mat):
    h, w = p.shape[:2]
    b = np.arange(h*w).reshape(h, w)[:-1, :-1].ravel()
    tri = b[:, None] + [0, 1, w, w, 1, w+1]
    i, j = h//2-1, w//2-1
    if np.dot(np.cross(p[i,j+1]-p[i,j], p[i+1,j]-p[i,j]), n[i,j]) < 0:
        tri = tri[:, ::-1]
    tint, kind, polish, water = mat
    uv = np.empty((h,w,4))
    uv[..., :2], uv[..., 2], uv[..., 3] = tex, kind, polish
    mesh.add(p, n, tri, uv, [*pigment(tint), water])


def box(center, size, mat, bevel=0, rot=None, pitch=.23):
    rot = np.eye(3) if rot is None else rot
    dims = np.array(size)*.5
    # Thin brass inlay is read as a highlight at viewing distance.
    bevel = min(bevel, dims.min()*.98) if dims.min() > .012 else 0
    def span(d):
        m = max(1, int(np.ceil((d-bevel)*2/pitch)))
        x = np.linspace(bevel-d, d-bevel, m+1)
        return np.r_[-d, x, d] if bevel else x
    for k in range(3):
        a, b = (k+1)%3, (k+2)%3
        u, v = np.meshgrid(span(dims[a]), span(dims[b]))
        for side in [-1,1]:
            p = np.zeros(u.shape+(3,))
            p[..., k], p[..., a], p[..., b] = side*dims[k], u, v
            if bevel:
                q = np.clip(p, bevel-dims, dims-bevel)
                n = unit(p-q)
                p = q+bevel*n
            else:
                n = np.zeros_like(p)
                n[..., k] = side
            uv = np.stack((u, v) if dims[a] >= dims[b] else (v,u), -1)
            grid(p@rot+center, n@rot, uv+rng.random(2), mat)


def lathe(c, profile, mat, count=18, lo=0., hi=2*pi):
    t = np.linspace(lo, hi, count+1)
    for (r,y), (s,z) in zip(profile,profile[1:]):
        m = max(2, 1+int(abs(z-y)/.18))
        h, a = np.meshgrid(np.linspace(0, 1, m),t,indexing='ij')
        p = radial(a)*(r+(s-r)*h)[...,None]
        p[...,1] = y+h*(z-y)
        n = radial(a)*(z-y)
        n[...,1] = r-s
        grid(p+c, unit(n),np.stack((a*max(r,s),h*np.hypot(s-r,z-y)),-1),mat)


def ring(r,y,w,h,mat,lo=0,hi=2*pi,res=112):
    lathe([0,0,0],[(r+w,y),(r+w,y+h),(r,y+h),(r,y),(r+w,y)],mat,res,lo,hi)


def lamp(at):
    x, y, z = at
    lathe(at,[(.117,0),(.118,.018),(.093,.032),(.03,.043),(.022,.22),(.065,.235)],brass)
    lathe(at,[(.095,.197),(.111,.218),(.111,.355),(.096,.38),(.001,.382)],milk,22)
    lathe(at,[(.113,.202),(.113,.222),(.09,.226)],gold)
    lathe(at,[(.113,.35),(.113,.365),(.096,.386),(.023,.397),(.012,.417),(.001,.42)],brass)
    bulbs.append([x,y+.285,z])


def lounge():
    # Hardwood planks running the length of the room. The inlaid compass is flush with the floor.
    for index in range(-16,17):
        x = index*.213
        d = np.sqrt(3.64**2-x*x)
        z = -d
        while z < d-.01:
            end = min(z+rng.uniform(1.25,2.8),d)
            u,v = np.meshgrid(np.linspace(x-.1056,x+.1056,3),np.linspace(z,end-.0015,max(2,int((end-z)/.115))))
            p = np.stack((u,0*u,v),-1)
            col = rng.choice(['ae6638','9f572f','a1633e','ac7147','ab6234'])
            grid(p,p*0+[0,1,0],np.stack((v,u),-1)+rng.random(2),(col,1,.29,.95))
            z=end
    ring(.04,-.051,3.6,.036,lacquer)
    for r,w in ((1.07,.012),(1.11,.006),(2.87,.017),(2.92,.006),(3.04,.038)):
        ring(r,.003,w,.003,brass)
    for a in np.linspace(0,2*pi,48,endpoint=False):
        box(radial(a)*1.154+[0,.002,0],(.008,.003,.069 if round(a*24/pi)%4==0 else .023),gold,rot=yaw(a))

    # Stepped reveal, toe lights, slatted oak knee wall, continuous brass sill.
    lathe([0,0,0],[(3.35,.61),(3.35,.18),(3.19,.18),(3.19,.105),(3.11,.105),(3.11,-.05)],wood,112)
    for r,y,w,h,mat in [(3.09,.08,.09,.016,brass),(3.115,.046,.03,.021,light),(3.15,.1,.19,.03,oak),
                         (3.18,.15,.15,.04,steel),(3.26,.19,.12,.027,light),(3.26,.214,.15,.026,brass),
                         (3.21,.512,.25,.064,oak),(3.215,.563,.245,.012,gold),(3.27,.575,.18,.048,lacquer),
                         (3.28,.623,.12,.009,brass),(3.23,.489,.08,.012,light)]:
        ring(r,y,w,h,mat)
    for i in range(108):
        a = i*2*pi/108
        box(radial(a)*3.306+[0,.362,0],(.178,.275,.07),wood,rot=yaw(a))
    # Broad clear front viewing bay. Ribs bend up towards an open overhead oculus.
    for degrees in (-149,-107,-74,-44,44,74,107,149,180):
        a = np.radians(degrees)
        rot = yaw(a)
        for y,w,h,m in ((.7,.245,.15,brass),(.82,.202,.09,steel),(.91,.154,.02,gold),(3.05,.15,.024,brass)):
            box([0,y,3.34]@rot,(w,h,w),m,.007,rot)
        for off,w,thickness,mat in ((0,.132,.16,steel), (0,.066,.175,lacquer),(-.042,.009,.178,brass),(.042,.009,.178,brass)):
            path = np.r_[np.linspace(.61,2.96,12),2.96+1.94*np.linspace(.025,pi/2,21)]
            angle = np.maximum(0,(path-2.96)/1.94)
            z = 3.35-1.94*(1-np.cos(angle))
            y = np.minimum(2.96,path)+1.94*np.sin(angle)
            for side in range(4 if off==0 and w>.1 else 1):
                plus = [(-1,-1),(1,-1),(1,1),(-1,1),(-1,-1)]
                plane = np.array(plus[side:side+2])
                u = np.broadcast_to(plane[:,0]*w/2,(len(z),2))
                v = plane[:,1]*thickness/2
                p = np.stack((off+u,y[:,None]+np.sin(angle)[:,None]*v,z[:,None]+np.cos(angle)[:,None]*v),-1)
                dx,dz = plane.mean(axis=0)
                n = np.stack((0*u+dx,0*u+np.sin(angle)[:,None]*dz,0*u+np.cos(angle)[:,None]*dz),-1)
                grid(p@rot,n@rot,np.stack((u,0*u+path[:,None]),-1),mat)
    for y,r,w,h,mat in ((4.8,1.32,.2,.15,steel),(4.785,1.29,.07,.045,brass),(4.79,1.39,.08,.022,light)):
        ring(r,y,w,h,mat)

    # Pairs of settees and a reading nook; keep the centre line free of props.
    for angle in (-122,-74,74,122,180):
        a = np.radians(angle)
        rot = yaw(a)
        def local(p):
            return (np.asarray(p)+[0,0,2.59])@rot
        def seat(p, dims, m, bevel=.025, tilt=0, roll=0):
            x, z = np.radians((tilt,roll))
            r = np.array([[1,0,0],[0,np.cos(x),np.sin(x)],[0,-np.sin(x),np.cos(x)]])
            t = np.array([[np.cos(z),np.sin(z),0],[-np.sin(z),np.cos(z),0],[0,0,1]])
            box(local(p),dims,m,bevel,t@r@rot)
        seat((0,.146,0),(1.65,.293,.73),wood)
        seat((0,.077,0),(1.69,.023,.755),brass,.006)
        seat((0,.294,0),(1.84,.10,.84),oak)
        seat((0,.685,.34),(1.84,.76,.13),wood,.045,9)
        for j in (-1,1):
            seat((j*.405,.425,-.036),(.807,.184,.765),cloth,.067)
            seat((j*.405,.76,.222),(.817,.605,.221),cloth,.078,12)
            seat((j*.862,.496,0),(.121,.39,.841),wood,.034)
            seat((j*.862,.696,0),(.13,.018,.823),brass,.007)
            seat((j*.597,.696,-.047),(.398,.379,.198),linen if j*a<0 else cognac,.08,21,j*9)
    for deg in (-38,38,-151,151):
        p = radial(np.radians(deg))*(2.71 if abs(deg)>100 else 2.38)
        lathe(p,[(.26,0),(.275,.012),(.222,.027),(.082,.065),(.044,.503),(.233,.545)],brass,24)
        lathe(p,[(.01,.535),(.339,.535),(.356,.547),(.356,.59),(.343,.605),(.0001,.605)],wood,36)
        lathe(p,[(.357,.569),(.357,.58)],gold,36)
        lamp(p+[0,.605,0]+unit(p)*.148)
        for j in range(2):
            b=p-unit(p)*.102+[0,.623+.033*j,0]
            direction = yaw(np.radians(deg+11*j))
            box(b,(.238,.031,.17),cognac if j else cloth,.005,direction)
            box(b+[0,.001,0],(.24,.020,.173),linen,.002,direction)
    # Small markers along the sill.
    for a in np.linspace(-pi,pi,61)[:-1]:
        box(radial(a)*3.273+[0,.264,0],(.021,.021,.013),brass,rot=yaw(a))


def illuminate():
    mesh.finish()
    mesh.trace()
    v = mesh.v
    p,n = v[:,:3], v[:,3:6]
    start = p+.003*n
    sky = np.zeros_like(p)
    # Cosine-weighted sky visibility and a warm diffuse return from the surrounding wood.
    for i in range(80):
        d = unit(n+unit(rng.standard_normal(n.shape,dtype='f')))
        dist = mesh.rays(start,d)
        sky += (np.minimum(1,dist[:,None]*.96)*[.11,.10,.088] +
                (dist[:,None]>6)*(.35+.65*np.maximum(0,d[:,1:2]))*[.34,.94,1.61] +
                ((dist[:,None]<6)*np.minimum(1,dist[:,None]*2))*[.14,.062,.028])/80
    sun = unit(np.array([-.42,.75,.51]))
    for i in range(9):
        d = unit(sun+.032*rng.standard_normal(n.shape)).astype('f')
        sky += (mesh.rays(start,d)[:,None]>6)*np.maximum(0,(d*n).sum(1)[:,None])*[.075,.118,.136]
    for bulb in bulbs:
        delta = bulb-start
        d = unit(delta)
        r = np.linalg.norm(delta,axis=1)
        # Treat the translucent lamp shade as the emitter.
        vis = mesh.rays(start,d) > r-.17
        soft = (.13+.87*vis)*np.maximum(0,(n*d).sum(1)+.10)/(.022+r*r)
        sky += soft[:,None]*[.34,.171,.064]
    radius = np.hypot(p[:,0],p[:,2])
    for r,y,f in [(3.1,.066,1),(3.245,.485,.65),(3.22,.20,.44)]:
        glow = f*np.exp(-8*np.hypot(p[:,1]-y,radius-r))
        sky += glow[:,None]*[1.23,.52,.19]
    lum = v[:,8:9]
    color = v[:,14:17]*np.where(lum<0,.78-.21*lum,sky*.73)
    # Suppress glints beneath furniture and on the undersides of the sill.
    shadow = np.sqrt(np.clip(sky[:,1]*1.63,0,1))
    v[:,17] *= shadow
    v[:,9] *= shadow
    v[:,14:17] = np.sqrt(np.maximum(color,0)*.5)
    # Directional reflection capture taken at the seat. Store as a sphere map of
    # the upper hemisphere for floors, brass and leather. No reflection camera at runtime.
    res = 512
    a,b = (np.mgrid[:res,:res]+.5)/res*2-1
    d = unit(np.stack((b,np.sqrt(np.maximum(1-a*a-b*b,0)),-a),-1).astype('f').reshape(-1,3))
    hits = mesh.rays(np.zeros_like(d)+[0,.34,0],d,'INTERSECT')
    environment = np.where((hits<0)[:,None], (.42+d[:,1:2]*.5)*[.06,.47,.75], color[mesh.f[hits]].mean(axis=1))
    environment = gaussian_filter(environment.reshape(res,res,3),(2,2,0))
    Image.fromarray((np.sqrt(np.clip(environment*.55,0,1))*255).astype('uint8')).save(out/'LoungeReflection.png')
    mesh.write(out/'Lounge.abrmesh')


if __name__ == '__main__':
    lounge()
    illuminate()
