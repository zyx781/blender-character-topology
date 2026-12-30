"""Blender static export helper for a specific row-major, closed strip cage.
Input has an outward winding and only Subdivision then simple Solidify, inward.
The returned evaluated copy contains four separate charts, one per surface.
The caller owns the returned mesh and decides whether to use it.
"""
import bpy, numpy as np

def unwrap_evaluated_band(source, segments, seam):
    if source.type!='MESH' or source.mode!='OBJECT':raise ValueError('Expected an object-mode mesh')
    mods=list(source.modifiers)
    if [m.type for m in mods]!=['SUBSURF','SOLIDIFY'] or not all(m.show_viewport for m in mods):raise ValueError('Require visible subdivision then solidify')
    sub,sol=mods
    if sol.solidify_mode!='EXTRUDE' or sol.thickness<=0 or sol.offset!=-1.0 or not sol.use_rim or sol.use_rim_only or sol.use_flip_normals: raise ValueError('Unsupported modifier configuration')
    if source.data.uv_layers or source.data.shape_keys: raise ValueError('Need a static untextured source')
    n=segments
    if not 0<=seam<n or n<4 or len(source.data.vertices)%n:raise ValueError('Invalid row size or seam column')
    rows=len(source.data.vertices)//n
    if rows<2 or len(source.data.polygons)!=(rows-1)*n: raise ValueError('Incorrect grid size')
    for face in source.data.polygons:
        p=face.index
        q=p+1 if (p+1)%n else p+1-n
        if tuple(face.vertices)!=(p,q,q+n,p+n):raise ValueError('Not a row-major wrapped strip')
    ob=source.copy();ob.data=source.data.copy();base=ob.data
    bpy.context.scene.collection.objects.link(ob)
    out=None
    try:
        grid=np.array([(ob.matrix_world@v.co)[:] for v in base.vertices]).reshape(rows,n,3)
        grid=np.roll(grid,-seam,axis=1)
        du=np.linalg.norm(np.roll(grid,-1,axis=1)-grid,axis=2).mean(0)
        dv=np.linalg.norm(np.diff(grid,axis=0),axis=2).mean(1)
        if min(du.min(),dv.min())<=1.e-9: raise ValueError('Degenerate metric')
        u=np.r_[0.,np.cumsum(du)]/du.sum();v=np.r_[0.,np.cumsum(dv)]/dv.sum()
        uv=base.uv_layers.new(name='UVMap').data
        for face in base.polygons:
            row,col=divmod(face.index,n);col=(col-seam)%n
            for i,s,t in zip(face.loop_indices,[col,col+1,col+1,col],[row,row,row+1,row+1]):
                uv[i].uv=(u[s],v[t])
        ob.modifiers[0].uv_smooth='NONE'
        ob.modifiers[1].show_viewport=False
        bpy.context.view_layer.update()
        dg=bpy.context.evaluated_depsgraph_get()
        surface=ob.evaluated_get(dg).data
        nv,nf=len(surface.vertices),len(surface.polygons)
        ob.modifiers[1].show_viewport=True
        bpy.context.view_layer.update()
        out=bpy.data.meshes.new_from_object(ob.evaluated_get(dg),preserve_all_data_layers=True,depsgraph=dg)
        assert len(out.vertices)==2*nv and len(out.polygons)==2*nf+2*n*2**sub.levels
        dest=out.uv_layers.active.data
        start=np.empty((len(dest),2),np.float32)
        dest.foreach_get('uv',start.ravel())
        final=np.zeros_like(start)
        for p in out.polygons:
            loops=list(p.loop_indices)
            assert len(loops)==4
            ids=np.array(p.vertices)
            if p.index<2*nf:
                inside=p.index>=nf
                if not np.all((ids>=nv)==inside): raise RuntimeError('Unexpected Shell order')
                s,t=start[loops].T
                final[loops,0]=1-s if inside else s
                final[loops,1]=(.55 if inside else .04)+.41*t
            else:
                cols=ids%nv
                front=ids<nv
                # UVs of a rim can be inherited from just one edge or collapsed.
                # Reconstruct the varying coordinate from exposed boundary vertices.
                if p.index==2*nf:
                    coord={}
                    for f in out.polygons[:nf]:
                        for li in f.loop_indices:
                            vi=out.loops[li].vertex_index
                            a,h=start[li]
                            if h<1.e-5 or h>1-1.e-5:coord[vi]=(float(a),round(float(h)))
                a=np.array([coord[j][0] for j in cols]);t=np.array([coord[j][1] for j in cols])
                if a.max()-a.min()>.5:
                    if np.isclose(a.min(),0.0):a=np.where(a<1e-6,1.,a)
                    elif np.isclose(a.max(),1.):a=np.where(a>1.-1e-6,0.,a)
                    else:raise RuntimeError('Undefined seam coordinate')
                if not np.all(t==t[0]) or a.max()-a.min()>.5:raise RuntimeError('Rim seam error')
                final[loops,0]=a
                final[loops,1]=(.511+.022*(1-front)) if t[0]==1 else (.467+.022*front)
        if final.min() < -1.e-5 or final.max()>1.00001 or not np.isfinite(final).all():raise RuntimeError('UV outside atlas')
        dest.foreach_set('uv',final.ravel())
        out.update();out.calc_loop_triangles()
        ids=np.array([tri.loops[:] for tri in out.loop_triangles])
        p0,p1,p2=final[ids].transpose(1,0,2).astype(np.float64)
        a=p1-p0;b=p2-p0;areas=.5*(a[:,0]*b[:,1]-a[:,1]*b[:,0])
        if np.any(areas<=1.e-12) or abs(areas.sum()-.864)>1.e-5:
            raise RuntimeError(f'Invalid signed areas: {areas.min()} {areas.sum()} {sum(areas<=1.e-12)}')
        return out,dict(viewport_level=sub.levels,render_level=sub.render_levels,triangles=len(ids),min_area=float(areas.min()),area=float(areas.sum()),girth_mm=float(du.sum()*1000),length_mm=float(dv.sum()*1000),seam=seam)
    except Exception:
        if out is not None and not out.users:bpy.data.meshes.remove(out)
        raise
    finally:
        bpy.data.objects.remove(ob,do_unlink=True)
        if not base.users:bpy.data.meshes.remove(base)

