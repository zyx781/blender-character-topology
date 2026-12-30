"""Inventory packed textures and projection risks in a native Blender portrait.
Run Blender with --disable-autoexec. Checks dependencies and known projection
paths, not the artistic origin of an arbitrary UV texture or vertex colors.
"""
import bpy, argparse, sys, json, hashlib, re
from pathlib import Path

def audit(args):
    data=bpy.data
    report=dict(file=Path(data.filepath).name,images={},risks=[],objects={},routes={})
    risks=report['risks']
    allowed=json.loads(args.manifest.read_text('utf-8-sig')) if args.manifest else {}
    for im in data.images:
        if im.type in {'RENDER_RESULT','COMPOSITING'}:continue
        h=hashlib.sha256(im.packed_file.data).hexdigest() if im.packed_file else None
        report['images'][im.name]=dict(sha256=h,size=list(im.size),users=im.users)
        if not h or allowed.get(im.name)!=h:risks.append(['unverified image',im.name])
    if args.manifest:
        for name in allowed.keys()-report['images'].keys():risks.append(['missing image',name])
    active=set()
    for obj in data.objects:
        if obj.type=='EMPTY' and obj.empty_display_type=='IMAGE':risks.append(['image empty',obj.name])
        for mod in obj.modifiers:
            if mod.type=='UV_PROJECT':risks.append(['projection modifier',obj.name])
        slots=[s for s in obj.material_slots if s.material]
        active.update(s.material.name for s in slots)
        if obj.name in args.require:
            report['objects'][obj.name]=[[s.link,s.material.name] for s in slots]
            if not slots:risks.append(['no assigned material',obj.name])
    for key in set(args.require)-report['objects'].keys():risks.append(['missing object',key])
    for sc in data.scenes:
        if sc.use_nodes and sc.render.use_compositing:risks.append(['inspect compositor',sc.name])
        if sc.render.use_sequencer and sc.sequence_editor:risks.append(['inspect sequencer',sc.name])
    seen=set()
    def walk(tree):
        if not tree or tree.as_pointer() in seen:return
        seen.add(tree.as_pointer())
        for n in tree.nodes:
            if n.type=='GROUP':walk(n.node_tree)
            if n.type=='TEX_COORD' and any(o.is_linked and o.identifier in ('Window','Camera') for o in n.outputs):
                risks.append(['view coordinates',tree.name,n.name])
            if n.type in ('CAMERA','SCRIPT'):risks.append(['inspect view or script',tree.name,n.name])
            if n.type=='TEX_IMAGE' and not n.image:risks.append(['empty texture',tree.name,n.name])
            if re.search(r'定妆|正面投影|screen.?project',n.name+' '+n.label,re.I):risks.append(['review portrait node',tree.name,n.name])
    def paths(node,found,visited):
        if not node or node.as_pointer() in visited:return
        visited.add(node.as_pointer())
        if node.type=='TEX_IMAGE' and node.image:found.add(node.image.name)
        if node.type=='GROUP' and node.node_tree:
            for n in node.node_tree.nodes:
                if n.type=='GROUP_OUTPUT':paths(n,found,visited)
        for socket in node.inputs:
            for link in socket.links:paths(link.from_node,found,visited)
    for mat in data.materials:
        walk(mat.node_tree)
        if mat.name not in active or not mat.use_nodes or not mat.node_tree:continue
        found=set()
        for n in mat.node_tree.nodes:
            if n.type=='OUTPUT_MATERIAL' and n.is_active_output:paths(n,found,set())
        if found:report['routes'][mat.name]=sorted(found)
    for world in data.worlds:walk(world.node_tree)
    for g in data.node_groups:walk(g)
    report['status']='REVIEW' if risks else 'PASS'
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf8') as out:json.dump(report,out,ensure_ascii=False,indent=2)
    print(report['status'],len(report['images']),len(risks),risks[:2])
    if risks and args.strict:raise RuntimeError('Review native material inventory')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,help='reviewed JSON mapping packed image names to SHA256')
    p.add_argument('--require',action='append',default=[])
    p.add_argument('--strict',action='store_true')
    p.add_argument('--out',type=Path,required=True)
    audit(p.parse_args(sys.argv[sys.argv.index('--')+1:]))
