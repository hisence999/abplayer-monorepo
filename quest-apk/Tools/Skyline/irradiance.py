"""Offline direct, ambient and reflected lighting for this one seat. No runtime rays."""
from itertools import product

import numpy as np
from embreex import rtcore_scene
from embreex.mesh_construction import TriangleMesh
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates

from forms import OUT, HERE, eye, lamp, sun, unit, props, metal, window_lights


def rays(scene, origin, delta):
    return scene.run(np.ascontiguousarray(origin,'f'), np.ascontiguousarray(delta,'f'),query='DISTANCE')


def verify():
    scene=rtcore_scene.EmbreeScene()
    mesh=TriangleMesh(scene,np.array(props.pos,'f')[props.tri])
    # All screen sizes fit the 16:9 case. Include canted head poses and both eyes.
    xx,yy=np.meshgrid(np.linspace(-2.70,2.70,97),np.linspace(-1.51875,1.51875,55))
    target=np.stack((xx,yy,xx*0),axis=-1).reshape(-1,3)+sun
    for x,y,z in product((-.20,0,.20),(-.14,0,.14),(-.12,0,.12)):
        for pupil in (-.034,.034):
            o=np.broadcast_to(eye+[x+pupil,y,z],target.shape)
            hits=rays(scene,o,target-o)
            if (hits<1).any():
                j=hits.argmin()
                raise ValueError(f"Screen blocked at {o[j]+(target[j]-o[j])*hits[j]} from {o[j]}")
    print("54 eye positions, 16:9 screen clearance OK",flush=True)


def visibility(scene, origin, delta):
    return rays(scene,origin,delta)>.995


def ao(scene,p,n,count):
    total=np.zeros(len(p),'f')
    for j in range(count):
        y=(j+.52)/count
        r=np.sqrt(1-y*y)
        d=np.array([r*np.cos(j*2.4),y,r*np.sin(j*2.4)],'f')
        vec=unit(n*.74+d*np.where((n@d)>0,1.,-1.)[:,None].astype('f'))
        length=rays(scene,p,vec)
        total+=np.minimum(length*1.75,1)**.47
    return .095+.905*(total/count)**1.5


def soft(scene,p,n,center,radius,count):
    total=np.zeros(len(p),'f')
    for j in range(count):
        a=j*2.4
        target=center+np.array([np.cos(a),2*(j+.5)/count-1,np.sin(a)])*radius
        delta=target.astype('f')-p
        total+=np.maximum(0,(unit(delta)*n).sum(1))*visibility(scene,p,delta)
    return total/count


def props_bake(scene):
    p=np.array(props.pos,'f')
    n=unit(np.array(props.norm,'f'))
    o=p+n*.003
    gloss,outer,mat,_=np.array(props.cue,'f').T
    base=np.array(props.color,'f')[:,:3]**2.2
    ambient=ao(scene,o,n,18)
    view=unit(eye-p)
    facing=np.maximum(.0,(n*view).sum(1))
    refl=2*facing[:,None]*n-view
    # Broad cool sky, low amber city rim and warm bounce from the brass coves.
    sky=np.maximum(0,n@unit(np.array([.26,.54,.83])))
    frost=ambient*(.086+.16*sky+.082*np.abs(n[:,0]))
    frost+=outer*(.18+.78*sky)
    warm=ambient*(.05+.11*np.maximum(0,n[:,1])+.11*np.maximum(0,-n[:,2]))
    warm*=1-outer
    highlight=np.zeros(len(p))
    for center,power,spread in ((lamp-.033*np.array([0,1,0]),.375,.063),([2.61,2.87,-4.0],1.53,.36),
                                 ([-2.3,2.67,-4.15],1.22,.51),([4.8,3.9,1.03],2.08,.34),
                                 ([-4.85,3.98,1.65],1.89,.34),([.4,4.46,-1.97],1.47,.37)):
        delta=np.array(center)-p
        dd=(delta*delta).sum(1)
        strength=power/(.071+dd)
        shade=soft(scene,o,n,center,spread,9)
        warm+=strength*(shade+.115*ambient)*(1-outer)
        alignment=np.maximum(0,(refl*unit(delta)).sum(1))
        highlight+=alignment**(9+gloss*37)*power/(.35+dd)*(.09+.77*gloss)*(1-outer)
    # Wide metal arcs catch broken window reflections. Bake at design eye for
    # the rough lobe, preserving a separate response to the actual movie.
    rim=(1-facing)**3
    band=np.exp(-np.square((refl[:,1]-.03)*6))
    glint=(.047+.151*band+.121*rim)*(.36+.64*np.maximum(0,refl[:,2]))
    s=gloss*(.28+.72*gloss)*glint*ambient
    metalness=mat==metal
    cold=base*frost[:,None]*[.33,.57,.98]
    cold+=s[:,None]*[.37,.58,.94]*np.where(metalness[:,None],base*.87+.52,.72)
    amber=base*warm[:,None]*[1.05,.52,.211]
    amber+=highlight[:,None]*[1.,.549,.21]*(base+.4)
    trim=gloss**2*(rim*.27+band*.135)*(.38+.62*base.mean(1))*ambient
    amber+=(trim*(1-outer))[:,None]*[1.,.553,.217]
    # Warm grazing light along the upper frame and the polished tabletop.
    beam=(np.abs(p[:,0])>2.4) & (p[:,2]>1.75) & (p[:,1]>1.35)
    amber+=(beam*gloss*ambient*(.055+.46*band)*(.41+rim))[:,None]*[.9,.44,.146]
    top=(np.abs(p[:,1]-.541)<.0001) & (n[:,1]>.99)
    if top.any():
        mirrored=eye.copy()
        mirrored[1]=2*.541-eye[1]
        delta=lamp-mirrored
        reflection=mirrored+delta*((.541-mirrored[1])/delta[1])
        q=p[top]-reflection
        sheen=np.exp(-((q[:,0]+q[:,2]*.72)/.104)**2-(q[:,2]/.235)**2)
        amber[top]+=(sheen*ambient[top])[:,None]*[2.15,.97,.341]
    movie=unit(sun-p)
    face=np.maximum(0,(movie*n).sum(1))
    flash=(np.maximum(0,(refl*movie).sum(1))**12)*gloss
    spill=ambient*(.08+face*.72+flash)*(.4+.6*base.mean(1))*(1-outer)
    spill*=np.clip((p[:,2]+3.2)*.253,0,1)*np.clip((6.38-np.abs(p[:,0]))*.31,0,1)
    props.color=np.column_stack([np.maximum(cold,0)**(1/2.2),spill])
    # One scalar stores a positive roughness response and the exterior flag.
    # Decoded per vertex so the flag cannot bleed between nearby objects.
    gloss*=np.where((p[:,1]>3.37) | (np.abs(p[:,0])>3.6),.28,1.)
    gloss*=np.where(outer>0,.5,1.)
    props.cue=np.column_stack([amber,outer*2+gloss])


def relief_map():
    # Convert the registered tangent and height sources into micro-occlusion,
    # grazing response and roughness. Low frequencies would incorrectly bake
    # shadows (or a second light source) into moving screen illumination.
    if not (HERE/"Normal.jpg").exists() or not (HERE/"Height.jpg").exists():
        raise FileNotFoundError("Supply registered Normal.jpg and Height.jpg")
    n=np.asarray(Image.open(HERE/"Normal.jpg").convert("RGB"),dtype='f')/127.5-1
    h=np.asarray(Image.open(HERE/"Height.jpg").convert("L"),dtype='f')/255
    if n.shape[:2]!=h.shape or h.shape[0]!=h.shape[1]:
        raise ValueError("Mismatched normal/height maps")
    slope=n[:,:,:2]-gaussian_filter(n[:,:,:2],(8,8,0))
    relief=h-gaussian_filter(h,6)
    occ=np.clip(.74+relief*.94-.35*np.linalg.norm(slope,axis=2),0,1)
    print("Surface bake", n.shape, "slope and relief", slope.std(),relief.std())
    data=np.dstack([.5+.68*slope[:,:,0],.5+.68*slope[:,:,1],occ])
    Image.fromarray(np.rint(np.clip(data,0,1)*255).astype('uint8')).save(OUT/"Relief.png")


def floor_bake(scene):
    # World-space visibility and penumbras for the rug, floor and practical.
    # Fourth channel is a prefiltered reflection of the window wall, reusing
    # the actual skyline. No extra camera, film blit or cubemap at runtime.
    size=1024
    result=np.zeros((size,size,4),'f')
    grid=((np.arange(size,dtype='f')+.5)/size-.5)*13
    with Image.open(OUT/"Manhattan.jpg") as source:
        source.draft("L",(960,324))
        lum=np.array(source.convert("L"),dtype='f')/255
    lum=gaussian_filter(lum,(1.9,.79))
    for start in range(0,size,64):
        x,z=[a.ravel() for a in np.meshgrid(grid,grid[start:start+64])]
        p=np.stack([x,np.full_like(x,.022),z],axis=1)
        n=np.zeros_like(p)
        n[:,1]=1
        ambient=ao(scene,p,n,16)
        warm=np.zeros_like(x)
        for q,power,r in ((lamp-.04*np.array([0,1,0]),.583,.13),
                          ([2.65,1.9,-3.97],1.83,.54),([-2.73,2.18,-4.15],1.17,.38)):
            warm+=soft(scene,p,n,q,r,12)*(power/(.12+((p-q)**2).sum(1)))
        mask=soft(scene,p,n,sun,[2.47,1.39,.16],15)
        # Camera mirrored across floor. Mask the interior and soften frames.
        angle=np.arctan2(x,z)
        radius=np.hypot(x,z)
        for a in window_lights:
            along=radius-4.34
            across=(angle-a)*radius
            warm+=.34*np.exp(-((across/.29)**2+(along/.86)**2))
            warm+=.91*np.exp(-((across/.074)**2+(along/.69)**2))
        y=1.228/np.maximum(.001,radius)
        u=angle/np.deg2rad(132)+.5
        v=.533-y/.795
        reflection=map_coordinates(lum,[v*lum.shape[0],u*lum.shape[1]],order=1,mode='nearest')
        for a in (0,14,28,46,50):
            reflection*=1-.72*np.exp(-((np.abs(angle)-np.deg2rad(a))/.02)**2)
        reflection*=(np.clip(1.5-np.abs(angle),0,1)*np.clip((z-1.37)*.52,0,1))
        data=np.stack([ambient, warm,mask,reflection*2.4],axis=1)
        result[start:start+64]=data.reshape(64,size,4)
    result=gaussian_filter(result,(.79,.79,0))
    Image.fromarray(np.rint(np.sqrt(np.clip(result,0,1))*255).astype('uint8')).save(OUT/"Floor.png")


def bake():
    scene=rtcore_scene.EmbreeScene()
    indices=np.array(props.tri)
    mesh=TriangleMesh(scene,np.array(props.pos,'f')[indices])
    props_bake(scene)
    relief_map()
    floor_bake(scene)
