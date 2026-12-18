"""Model in Unity metres. Hold positions, normals and finishes until the lighting bake."""
import sys
from pathlib import Path
from math import sin, cos, tau, pi, radians

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from Emberlake.mesh import Batch, unit, X, Y, Z, tile, direction

OUT = HERE.parents[1] / "Assets/Environments/Skyline"
eye = Y * 1.25
sun = np.array([0., 1.95, 5.0625])
lamp = np.array([-1.533, .847, 1.62])
window_lights = [radians(s*a) for s in (-1,1) for a in (14,28,53)]
wood, hide, cloth, metal = range(4)
silver = (.83, .84, .85)
gold = (.90, .64, .35)
steel = (.29, .33, .39)
ink = (.079, .086, .098)
white = (1., 1., 1.)

# Texture slots and the corresponding material branches in Skyline.shader.
props = Batch(0, "Surfaces.png", "Relief.png")
deck = Batch(1, "Surfaces.png", "Floor.png")
city = Batch(2, "Manhattan.jpg", "Storm.jpg")
gallery = Batch(3, "Gallery.png")
bulbs = Batch(4, "")
glints = Batch(6, "", additive=True)
forge = Batch(7, "Forge.png")
batches = [props, deck, gallery, forge, bulbs, city, glints]


def vertex(p, n, uv, mat=metal, color=white, gloss=None, exterior=False):
    if gloss is None:
        gloss = (.21, .37, .02, .8)[mat]
    props.vert(p, tile(mat, *uv), color, (gloss, float(exterior), mat, 0), normal=n)


def plane(p, a, b, n, steps=(1, 1), **kw):
    def point(u, v):
        vertex(p + (u-.5)*a + (v-.5)*b, n, (u, v), **kw)
    props.grid(*steps, point)


def box(p, a, b, c, steps=1, **kw):
    for u, v, w in ((a,b,c), (a,c,b), (c,b,a)):
        m = steps if u is a else 1
        for s in (-1,1):
            plane(p+w*s*.5, u, v, unit(w)*s, steps=(m,1), **kw)


def rounded(p, a, b, c, radius, div=2, sag=0., **kw):
    """Bevel a box with rounded edges and optionally soften the upholstery."""
    axes = np.array([a,b,c])
    length = np.linalg.norm(axes, axis=1)
    ax = axes/length[:,None]
    half = length*.5
    bound = np.maximum(.0001, half-radius)
    def ticks(i):
        t = half[i]
        return np.concatenate(([-t,-t+.36*radius], np.linspace(-bound[i],bound[i],div+1),
                               [t-.36*radius,t]))
    for i,j,k in ((0,1,2),(0,2,1),(2,1,0)):
        xx, yy = ticks(i), ticks(j)
        for s in (-1, 1):
            def point(u,v):
                q = np.zeros(3)
                q[i],q[j],q[k] = xx[round(u*(len(xx)-1))], yy[round(v*(len(yy)-1))], s*half[k]
                inner = np.clip(q,-bound,bound)
                norm = unit(q-inner)
                pt = inner+norm*radius
                if sag:
                    rel = pt/half
                    ripple = sin(pt[0]*23+pt[1]*14)*sin(pt[2]*33+pt[0]*8)
                    pt += norm*sag*(.95-.46*(rel[i]**2+rel[j]**2)+.058*ripple)
                    norm = unit(norm+.085*rel+(.022*ripple))
                vertex(p+pt@ax, norm@ax, (q[i]/length[i]+.5,q[j]/length[j]+.5), **kw)
            props.grid(len(xx)-1,len(yy)-1,point)


def lathe(origin, axis, profile, count=20, glow=None, **kw):
    """Revolve a radius/height section around an arbitrary unit vector."""
    u = unit(np.cross(axis, Z if abs(axis[2]) < .9 else X))
    v = np.cross(axis,u)
    for j,((r,h),(r1,h1)) in enumerate(zip(profile,profile[1:])):
        def point(t,k):
            radial = u*cos(tau*t)+v*sin(tau*t)
            p = origin + axis*(h+(h1-h)*k) + radial*(r+(r1-r)*k)
            n = unit(radial*(h1-h) - axis*(r1-r))
            if glow is None:
                vertex(p,n,(t,(j+k)/(len(profile)-1)),**kw)
            else:
                bulbs.vert(p,(t,k),glow[0],(glow[1],0,0,0))
        (props if glow is None else bulbs).grid(count,1,point)


def tube(start, end, radius, count=8, tip=None, cap=False, **kw):
    tip = radius if tip is None else tip
    length = np.linalg.norm(end-start)
    profile = [(radius,0),(tip,length)]
    if cap:
        profile = [(0,0)] + profile + [(0,length)]
    lathe(start,(end-start)/length,profile,count,**kw)


def wire(path, radius, **kw):
    for p,q in zip(path,path[1:]):
        tube(p,q,radius,**kw)


def halo(p, radius, c, kind=0):
    normal = unit(p-eye)
    tangent = unit(np.cross(normal,Y))
    up = np.cross(normal,tangent)
    p = p-normal*.045
    glints.quad([p+radius*(x*tangent+y*up) for x,y in ((-1,-1),(-1,1),(1,1),(1,-1))],
                [(0,0),(0,1),(1,1),(1,0)],color=c,cue=(kind,0,0,0))


def light(p, a, b, c, kind=0):
    bulbs.quad([p-a*.5-b*.5,p-a*.5+b*.5,p+a*.5+b*.5,p+a*.5-b*.5],
               [(0,0),(0,1),(1,1),(1,0)], color=c,cue=(kind,0,0,0))


def polygon(points, color=steel, **kw):
    p = np.array(points)
    n = unit(np.cross(p[1]-p[0],p[-1]-p[0]))
    if n @ (eye-p.mean(axis=0)) < 0:
        n = -n
    start=len(props.pos)
    for i,pt in enumerate(p):
        vertex(pt,n, (.5+.45*cos(i*tau/len(p)),.5+.45*sin(i*tau/len(p))),color=color,**kw)
        if i>=2:
            props.tri.append((start,start+i-1,start+i))
