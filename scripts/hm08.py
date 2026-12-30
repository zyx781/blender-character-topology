"""Parse local MPFB mesh data without importing an add-on or splitting UV seams."""
from pathlib import Path
from zipfile import ZipFile
import json
from mathutils import Vector

ARCHIVE = Path(__file__).resolve().parents[1]/'assets'/'hm08.zip'


def geometry():
    with ZipFile(ARCHIVE) as source:
        lines = source.read('base.obj').decode('utf-8').splitlines()
    points, uvs, faces, corners = [], [], [], []
    group = None
    for row in lines:
        if row.startswith('v '):
            x, y, z = map(float, row.split()[1:4])
            points.append(Vector((x, -z, y)) * .1)
        elif row.startswith('vt '):
            uvs.append(tuple(map(float,row.split()[1:3])))
        elif row.startswith('g '):
            group = row.split()[1]
        elif group=='body' and row.startswith('f '):
            pairs = [tuple(int(i)-1 for i in pair.split('/')[:2]) for pair in row.split()[1:]]
            indices, tex = zip(*pairs)
            faces.append(indices)
            corners.extend(uvs[i] for i in tex)
    if set(v for f in faces for v in f)!=set(range(13380)) or len(faces)!=13378 or any(len(f)!=4 for f in faces):
        raise ValueError('The expected HM08 body is missing')
    # Joint reference vertices remain available for computing pivots only.
    return points, faces, corners


def joint_data(points):
    with ZipFile(ARCHIVE) as source:
        groups, rig, weights = (json.loads(source.read(file)) for file in
            ('basemesh_vertex_groups.json','rig.default.json','weights.default.json'))
    def joint(bone, end='head'):
        cube = rig[bone][end]['cube_name']
        ids = [i for lo,hi in groups[cube] for i in range(lo,hi+1)]
        return sum((points[i] for i in ids),Vector())/len(ids)
    return joint, weights['weights']


def same_topology(mesh):
    # Allow face order and first-corner changes, while preserving oriented cyclic adjacency.
    def ring(f):
        f = tuple(f)
        start = f.index(min(f))
        return f[start:] + f[:start]
    if len(mesh.vertices)!=13380 or len(mesh.polygons)!=13378:
        return False
    orig = geometry()[1]
    return sorted(ring(p.vertices) for p in mesh.polygons)==sorted(ring(f) for f in orig)
