"""Offline meshes for ABPlayer. Use Python 3.11 with the adjacent requirements.txt.
All coordinates in Unity metres. The binary is editor input only, never parsed on device.
"""
from pathlib import Path
import struct
import numpy as np
from embreex.rtcore_scene import EmbreeScene
from embreex.mesh_construction import TriangleMesh

ROOT = Path(__file__).resolve().parents[2] / 'Assets' / 'Environments'


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def pigment(hexcode):
    return (np.frombuffer(bytes.fromhex(hexcode), 'u1') / 255.) ** 2.2


class Mesh:
    def __init__(self):
        self.verts, self.faces, self.size = [], [], 0

    def add(self, xyz, n, idx, uv, color, aux=(0, 0, 0, 0)):
        xyz = np.asarray(xyz).reshape(-1, 3)
        count = len(xyz)
        def columns(v, width):
            return np.broadcast_to(np.asarray(v).reshape(-1, width), (count, width))
        self.verts.append(np.hstack((xyz, columns(n, 3), columns(uv, 4), columns(aux, 4), columns(color, 4))).astype('f'))
        self.faces.append(np.asarray(idx, 'i').reshape(-1, 3) + self.size)
        self.size += count

    def finish(self):
        self.v = np.concatenate(self.verts)
        self.f = np.concatenate(self.faces)
        self.verts.clear()
        self.faces.clear()

    def trace(self, skip=None):
        self.scene = EmbreeScene()
        self.geometry = TriangleMesh(self.scene, self.v[:, :3].copy(), self.f if skip is None else self.f[~skip].copy())

    def rays(self, p, d, query='DISTANCE'):
        return self.scene.run(np.ascontiguousarray(p, 'f'), np.ascontiguousarray(d, 'f'), query=query)

    def write(self, path, aux=False):
        v = self.v
        assert np.isfinite(v).all() and 0 <= self.f.min() <= self.f.max() < len(v)
        # Keep positions and tiled UV precise. Normals and gamma-encoded vertex
        # light are quantized offline. Runtime mesh is non-readable.
        layout = [('p', '<3f'), ('n', '4b'), ('uv', '<4f'), ('c', '4B')]
        if aux:
            layout.append(('aux', '<4f'))
        out = np.zeros(len(v), dtype=layout)
        out['p'] = v[:, :3]
        out['n'][:, :3] = np.rint(np.clip(v[:, 3:6], -1, 1)*127)
        out['uv'] = v[:, 6:10]
        out['c'] = np.rint(np.clip(v[:, 14:18], 0, 1)*255)
        if aux:
            out['aux'] = v[:, 10:14]
        with path.open('wb') as stream:
            stream.write(struct.pack('<4siii', b'ABR1', len(v), self.f.size, int(aux)))
            out.tofile(stream)
            self.f.astype('<i4').tofile(stream)
        print(path.name, len(v), 'vertices', len(self.f), 'triangles', flush=True)
