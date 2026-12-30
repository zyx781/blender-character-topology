"""Temporary shader that visualizes original quad corners, with no duplicate surfaces."""
def topology_material(ob):
    # Render original quad edges as a per-face UV grid. This layer is never saved.
    mesh=ob.data
    layer=mesh.uv_layers.new(name='QA_Quads', do_init=False)
    for p in mesh.polygons:
        for li,uv in zip(p.loop_indices,((0,0),(0,1),(1,1),(1,0)),strict=True):
            layer.data[li].uv = uv
    for m in ob.modifiers:
        if m.type=='SUBSURF':
            m.uv_smooth='NONE'
    nt=mesh.materials[0].node_tree
    node=nt.nodes.new
    link=nt.links.new
    uv=node('ShaderNodeUVMap')
    uv.uv_map=layer.name
    split=node('ShaderNodeSeparateXYZ')
    link(uv.outputs['UV'],split.inputs[0])
    mask=node('ShaderNodeMath')
    mask.operation='MINIMUM'
    for i in (0,1):
        d=node('ShaderNodeMath')
        d.operation='PINGPONG'
        d.inputs[1].default_value=.5
        link(split.outputs[i],d.inputs[0])
        link(d.outputs[0],mask.inputs[i])
    ramp=node('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color=(.009,.023,.042,1)
    ramp.color_ramp.elements[0].position=.008
    ramp.color_ramp.elements[1].color=(.42,.66,.68,1)
    ramp.color_ramp.elements[1].position=.027
    link(mask.outputs[0],ramp.inputs[0])
    link(ramp.outputs[0],nt.nodes.get('Principled BSDF').inputs['Base Color'])
