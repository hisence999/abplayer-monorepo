"""Export the authored Starsea GLB to Unity's import-time mesh and source maps.
Use Python 3.11 and numpy. Input layout is the Starsea authoring layout, not arbitrary GLTF.
"""
import gzip
import json
from pathlib import Path
import struct
import sys
import numpy as np

OUT = Path(__file__).resolve().parents[2] / 'Assets/Environments/Starsea'
STYLES = ('set', 'people', 'lights', 'wave', 'beam', 'stage', 'video')

def export(path):
    buf = path.read_bytes()
    magic, version, length, size, kind = struct.unpack_from('<4sIIII', buf)
    if (magic, version, length, kind) != (b'glTF', 2, len(buf), 0x4e4f534a):
        raise ValueError('Expected a v2 GLB')
    doc = json.loads(buf[20:20+size])
    data = memoryview(buf)[28+size:]
    def raw(i):
        v = doc['bufferViews'][i]
        return data[v['byteOffset']:v['byteOffset']+v['byteLength']]
    def read(i):
        a = doc['accessors'][i]
        return np.frombuffer(raw(a['bufferView']), {5123:'<u2',5125:'<u4',5126:'<f4'}[a['componentType']]).reshape(a['count'],-1)

    OUT.mkdir(parents=True,exist_ok=True)
    maps = []
    for image in doc['images']:
        name = image['name']
        if name not in ('bloom','beam','rod','bowl','floor','steel','idle'):
            raise ValueError(name)
        file = name + ('.jpg' if image['mimeType']=='image/jpeg' else '.png')
        maps.append(file)
        (OUT/file).write_bytes(raw(image['bufferView']))

    batches = {}
    for mesh in doc['meshes']:
        prim, = mesh['primitives']
        m = doc['materials'][prim['material']]
        style = STYLES.index(m['extras']['style'])
        additive = m['extras'].get('additive',False)
        tex = m['pbrMetallicRoughness'].get('baseColorTexture')
        filename = maps[tex['index']] if tex else ''
        at = prim['attributes']
        pos = read(at['POSITION']).copy()
        pos[:,2] *= -1
        if style == 6:
            pos[:,2] += .024  # behind the live quad, in front of its backing
        color = read(at['COLOR_0']).astype('f')/65535.
        srgb = np.where(color<=.0031308,color*12.92,1.055*color**(1/2.4)-.055)
        rgb8 = np.round(srgb*255).astype('u1')
        uv = read(at['TEXCOORD_0']) if tex else np.zeros((len(pos),2),'f')
        cue = read(at['_CUE']).copy() if '_CUE' in at else np.zeros((len(pos),4),'f')
        cue[:,1] *= -1
        v = np.empty(len(pos),dtype=[('p','<3f'),('c','4u1'),('uv','<2f'),('cue','<4f')])
        v['p'],v['c'],v['uv'],v['cue']=pos,rgb8,uv,cue
        batches.setdefault((additive, style, filename),[]).append((v,read(prim['indices']).flatten()))
    out = bytearray(b'SEA1'+struct.pack('<i',len(batches)))
    for (add,style,filename),parts in sorted(batches.items()):
        out += bytes([add,style,len(filename)])+filename.encode('ascii')
        out += struct.pack('<ii',sum(len(v) for v,i in parts),sum(len(i) for v,i in parts))
        indices=[]
        offset=0
        for v,i in parts:
            indices.append(i.astype('<u4')+offset)
            offset+=len(v)
            out+=v.tobytes()
        out+=np.concatenate(indices).astype('<u4').tobytes()
    (OUT/'Starsea.abshow').write_bytes(gzip.compress(out,compresslevel=6,mtime=0))

if __name__=='__main__':
    export(Path(sys.argv[1]))

