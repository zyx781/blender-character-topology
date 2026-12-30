from pathlib import Path
import bpy as b,sys
sys.path.insert(0,str(Path(__file__).resolve().parent));sys.dont_write_bytecode=True
from sync_key_offsets import sync,points
assert b.app.background and not b.data.filepath
def mock(n,shift,reverse=False):
    m=b.data.meshes.new(n);m.from_pydata([(shift,0,0),(1,0,0),(0,1,0)],[],[(0,2,1) if reverse else (0,1,2)])
    o=b.data.objects.new(n,m);b.context.scene.collection.objects.link(o)
    for k in ['B','回收','fold']:o.shape_key_add(name=k,from_mix=False)
    return o
a=mock('A',0);c=mock('C',.005);f=mock('X',.005,True)
A=a.data.shape_keys.key_blocks;C=c.data.shape_keys.key_blocks
A[1].data[0].co.z=.0006;A[2].data[1].co.z=.004
base=points(C[0]).copy()
def check(o,keys,apply=True):return sync(a,o,keys,limit_mm=1,rest_limit_mm=6,apply=apply)
for o,keys in [(c,['回收','fold']),(f,['回收']),(c,['B']),(c,['no-key'])]:
    try:check(o,keys)
    except ValueError:pass
    else:raise AssertionError('Rejected case passed')
assert not check(c,['回收'],False)['applied'] and (points(C[1])==base).all()
check(c,['回收'])
assert (base==points(C[0])).all() and (base==points(C[2])).all() and abs(points(C[1])[0,2]-.0006)<.000001
assert check(c,['回收'],False)['peak_mm']['回收']<.0001
print('PASS offsets, no partial write, dry run, independent Basis, topology and cap checks')
