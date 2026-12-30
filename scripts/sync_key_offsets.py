"""Blender 4.5 LTS, background only. Copy reviewed corrective offsets between matching cages in memory."""
import bpy
import numpy as np

def require(cond,msg):
    if not cond:raise ValueError(msg)

def points(k):
    a=np.empty(len(k.data)*3,dtype=np.float32)
    k.data.foreach_get('co',a)
    return a.reshape(-1,3)

def sync(source,target,keys,*,limit_mm,rest_limit_mm,apply=False):
    """Both objects must have identical indexed faces and local axes. Existing relative-to-Basis keys only."""
    require(bpy.app.background and bpy.context.mode=='OBJECT','Use a background copy in Object mode')
    require(source!=target and source.type==target.type=='MESH' and source.data!=target.data,'Use distinct meshes')
    a,b=source.data,target.data
    require(not b.library and not target.library and b.users==1 and not target.override_library,'Need a local, single-user destination')
    require(a.shape_keys and b.shape_keys and a.shape_keys.use_relative and b.shape_keys.use_relative,'Relative shape keys required')
    require(isinstance(keys,(list,tuple)) and keys and len(set(keys))==len(keys) and all(isinstance(k,str) and k for k in keys),'Supply distinct existing key names')
    require(0<limit_mm and 0<rest_limit_mm and np.isfinite([limit_mm,rest_limit_mm]).all(),'Set finite limits in mm')
    require(len(a.vertices)==len(b.vertices)>0 and len(a.polygons)==len(b.polygons)>0 and all(tuple(x.vertices)==tuple(y.vertices)for x,y in zip(a.polygons,b.polygons)),'Mismatch in indexed faces')
    M,N=[np.array(o.matrix_world.to_3x3(),dtype=float) for o in (source,target)]
    require(np.isfinite(M).all() and abs(np.linalg.det(M))>1e-12 and np.allclose(M,N,atol=1e-6,rtol=1e-6),'Axes or scale mismatch')
    A,B=a.shape_keys.key_blocks,b.shape_keys.key_blocks
    X,Y=points(A[0]),points(B[0])
    def mm(d):return float(np.linalg.norm(d@M.T,axis=1).max()*1000*bpy.context.scene.unit_settings.scale_length)
    gap=mm(X-Y)
    require(gap<=rest_limit_mm,'Basis offset exceeds reviewed limit')
    todo={};peaks={}
    for name in keys:
        for groups in [A,B]:
            require(name in groups and groups[name]!=groups[0] and groups[name].relative_key==groups[0] and not groups[name].vertex_group,'Only unmasked, direct Basis offsets are supported')
        require(not getattr(B[name],'lock_shape',False),'Protected key')
        todo[name]=Y+(points(A[name])-X)
        peaks[name]=mm(todo[name]-points(B[name]))
        require(peaks[name]<=limit_mm,'Offset exceeds reviewed limit: '+name)
    if apply:
        for k,co in todo.items():B[k].data.foreach_set('co',co.ravel())
        b.update()
    return dict(applied=bool(apply),basis_peak_mm=gap,peak_mm=peaks)
