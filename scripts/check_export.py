"""Compare this kit's saved GLB and offline view with the evaluated skin in its Blender project."""
from pathlib import Path
import argparse
import base64
import gzip
import json
import struct
import sys
import numpy as np
import bpy
if __package__:
    from . import builder as kit
else:
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import builder as kit

def verify(root,glb):
    glb=Path(glb)
    raw=glb.read_bytes()
    magic,version,count,n,kind=struct.unpack_from('<4sIIII',raw)
    if (magic,version,kind)!=(b'glTF',2,0x4e4f534a) or len(raw)!=count:
        raise ValueError('Invalid GLB')
    doc=json.loads(raw[20:20+n])
    size,tag=struct.unpack_from('<II',raw,20+n)
    block=memoryview(raw)[28+n:]
    if tag!=0x004e4942 or len(block)!=size or doc['buffers']!=[{'byteLength':size}]:
        raise ValueError('Unexpected GLB binary data')
    page=glb.with_suffix('.html').read_bytes()
    packed=page.split(b'<script id="pack" type="application/octet-stream">',1)[1].split(b'</script>',1)[0]
    if gzip.decompress(base64.b64decode(packed,validate=True))!=raw:
        raise ValueError('Offline viewer data differs from GLB')
    skin=kit.body(root)
    bpy.context.view_layer.update()
    evaluated=skin.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh=evaluated.data
    matrix=np.asarray(evaluated.matrix_world)
    joints=kit.positions(mesh)@matrix[:3,:3].T+matrix[:3,3]
    expected=joints[:,[0,2,1]]*np.array([1.,1.,-1.])
    def array(i,ty,kind,fmt,k):
        a=doc['accessors'][i]
        view=doc['bufferViews'][a['bufferView']]
        if a['componentType']!=ty or a['type']!=kind or view.get('byteStride') or view['buffer']!=0:
            raise ValueError('Unexpected character export format')
        start=view.get('byteOffset',0)+a.get('byteOffset',0)
        return np.frombuffer(block,dtype=fmt,count=a['count']*k,offset=start).reshape(-1,k)
    sheets=[m for m in doc['meshes'] if any('_GRID' in q['attributes'] for q in m['primitives'])]
    if len(sheets)!=1 or len(sheets[0]['primitives'])!=1:
        raise ValueError('Expected one indexed skin primitive, including nails')
    q=sheets[0]['primitives'][0]
    pos=array(q['attributes']['POSITION'],5126,'VEC3','<f4',3)
    tri=array(q['indices'],5125,'SCALAR','<u4',1).reshape(-1,3).astype(np.int64)
    if pos.shape!=expected.shape or not np.isfinite(pos).all() or tri.min()<0 or tri.max()>=len(pos):
        raise ValueError('Invalid position or index buffer')
    gap=float(np.linalg.norm(pos-expected,axis=1).max())*1000
    # Each undirected edge must occur twice, with opposite directions.
    edges=np.stack((tri.ravel(),np.roll(tri,-1,axis=1).ravel()),axis=-1)
    fwd=edges[:,0]<edges[:,1]
    records=np.sort(edges,axis=1)
    ids=records[:,0]*len(pos)+records[:,1]
    pairs,n=np.unique(ids,return_counts=True)
    oriented=np.array_equal(np.sort(ids[fwd]),np.sort(ids[~fwd]))
    if np.any(n!=2) or not oriented or gap>.001:
        raise ValueError('Skin edge, winding or displacement check failed')
    # Compare the diagonal-independent quads to the ones reopened in Blender.
    if len(tri)!=len(mesh.polygons)*2 or not np.all(tri[::2,0]==tri[1::2,0]) or not np.all(tri[::2,2]==tri[1::2,1]):
        raise ValueError('The paired triangle layout does not match the quad mesh')
    quads=np.column_stack((tri[::2],tri[1::2,2]))
    face_ids=np.empty(len(mesh.loops),np.int32)
    mesh.loops.foreach_get('vertex_index',face_ids)
    actual=face_ids.reshape(-1,4)
    equal=np.stack([np.all(np.roll(quads,j,axis=1)==actual,axis=1) for j in range(4)]).any(0)
    if not equal.all():
        raise ValueError('Quad correspondence lost')
    # Independent connected components by minimum-index propagation.
    c=np.arange(len(pos))
    for _ in range(len(pos)):
        prev=c.copy()
        np.minimum.at(c,edges[:,0],c[edges[:,1]])
        c=c[c]
        if np.array_equal(c,prev):
            break
    components=len(np.unique(c))
    if components!=1:
        raise ValueError('Disconnected skin in export')
    return dict(result='PASS',file=glb.name,offline_model_identical=True,skin_primitives=1,skin_islands=components,
                vertices=len(pos),triangles=len(tri),paired_edges=len(pairs),source_quads=len(quads),
                unpaired_edges=int((n!=2).sum()),winding_consistent=oriented,
                matches_all_evaluated_face_cycles=True,max_vertex_difference_mm=round(gap,8),
                scope='Generated skin only. The kit viewer embeds the same GLB. Apparel, hair, eyes and prop are separate.',
                scene_camera=bpy.context.scene.camera.get('ct_view') if bpy.context.scene.camera else None)

def write(root,glb):
    file=Path(glb).with_suffix('.export.json')
    report=verify(root,glb)
    with file.open('x',encoding='utf-8') as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    print('Export check:',report['result'],file,flush=True)
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('blend',type=Path)
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:])
    if not bpy.app.background:
        raise RuntimeError('Open in background Blender only')
    bpy.ops.wm.open_mainfile(filepath=str(args.blend.resolve()),load_ui=False,use_scripts=False)
    actor=next(o for o in bpy.context.scene.objects if o.get('ct_version'))
    write(actor,args.blend.with_suffix('.glb'))
