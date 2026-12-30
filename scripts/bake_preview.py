"""Precompute visibility from a Fibonacci sphere for the real-time materials."""
import moderngl as gl, numpy as np, math
def unit(x):return x/np.linalg.norm(x)
def visibility(geometry):
 ctx=gl.create_standalone_context(require=430)
 xyz=[];nr=[];idx=[];base=0
 for pos,norm,tri in geometry:
  xyz.append(pos);nr.append(norm);idx.append(tri+base);base+=len(pos)
 xyz=np.vstack(xyz).astype('f4');nr=np.vstack(nr).astype('f4')
 pg=ctx.program(vertex_shader="""#version 430 core
 layout(location=0) in vec3 point;
 uniform mat3 R;
 void main(){gl_Position=vec4(R*(point-vec3(0.,.93,.1)),1.);}
 """,fragment_shader="""#version 430 core
 void main(){}""")
 vao=ctx.vertex_array(pg,[(ctx.buffer(xyz.tobytes()),"3f","point")],ctx.buffer(np.concatenate(idx).astype('u4').tobytes()),index_element_size=4)
 sh=ctx.compute_shader("""#version 430 core
 layout(local_size_x=128) in;
 layout(std430,binding=0) readonly buffer P {vec4 pt[];};
 layout(std430,binding=1) readonly buffer N {vec4 normal[];};
 layout(std430,binding=2) buffer A {vec4 energy[];};
 layout(std430,binding=3) buffer B {vec4 incidence[];};
 layout(std430,binding=4) buffer C {vec4 other[];};
 layout(std430,binding=5) buffer D {vec4 oi[];};
 uniform mat3 R; uniform vec3 dir; uniform vec4 weights;
 uniform sampler2D depthTex; uniform uint count;
 void main(){
  uint k=gl_GlobalInvocationID.x;
  if(k>=count)return;
  vec3 n=normal[k].xyz;
  float ct=dot(n,dir);
  vec3 uv=R*(pt[k].xyz-vec3(0.,.93,.1)+sign(ct)*n*.00060)*.5+.5;
  float gap=(uv.z-textureLod(depthTex,uv.xy,0.).r)*2.33;
  float ok=1.-smoothstep(.00032,.00138,gap);
  float ao=max(ok,.22*smoothstep(.07,.49,gap));
  vec4 response=vec4(ao,ok,ok,ok);
  if(ct>0.){incidence[k]+=weights*ct;energy[k]+=response*weights*ct;}
  else{oi[k]+=weights*(-ct);other[k]+=response*weights*(-ct);}
 }
 """)
 sh['count'].value=base;sh['depthTex'].value=0
 def wrap(arr):return ctx.buffer(np.column_stack((arr,np.zeros(len(arr),dtype='f4'))).tobytes())
 bufs=[wrap(xyz),wrap(nr)]+[ctx.buffer(np.zeros((base,4),'f4').tobytes()) for _ in range(4)]
 for i,buf in enumerate(bufs):buf.bind_to_storage_buffer(i)
 depth=ctx.depth_texture((2048,2048));depth.compare_func='';depth.filter=(gl.NEAREST,gl.NEAREST)
 depth.repeat_x=depth.repeat_y=False
 frame=ctx.framebuffer(depth_attachment=depth);frame.use();ctx.enable(gl.DEPTH_TEST)
 light=np.array([unit(p) for p in [[-.59,.56,.69],[.81,.34,.61],[.69,.73,-.69]]])
 count=96
 print('Baking',ctx.info['GL_RENDERER'],base,'vertices',flush=True)
 for i in range(count):
  y=(i+.5)*2/count-1;t=i*2.39996322973;r=math.sqrt(1-y*y)
  d=np.array([r*math.cos(t),y,r*math.sin(t)])
  a=unit(np.cross([0,1,0],d));c=np.cross(d,a)
  R=(np.stack((a,c,-d)).T*.86).astype('f4').tobytes()
  pg['R'].write(R);sh['R'].write(R)
  sh['dir'].value=tuple(d);sh['weights'].value=(1.,*np.exp((light@d-1.)*np.array([15,8,21])))
  depth.use(0);frame.clear(depth=1.0);vao.render(gl.TRIANGLES);ctx.memory_barrier()
  sh.run((base+127)//128);ctx.memory_barrier()
  if i%32==31:ctx.finish()
 def buf(i):return np.frombuffer(bufs[i].read(),'f4').reshape(-1,4)
 A,B,C,D=map(buf,range(2,6))
 face=A[:,0]>C[:,0]
 E=np.where(face[:,None],A,C);I=np.where(face[:,None],B,D)
 V=(E+.012)/(I+.012)
 start=0;result=[]
 for p,n,f in geometry:
  sz=len(p);z=V[start:start+sz];start+=sz
  tri=f.reshape(-1,3)
  l=tri.ravel();r=tri[:,[1,2,0]].ravel()
  weights=np.bincount(l,minlength=sz)[:,None].clip(min=1)
  tmp=np.column_stack([np.bincount(l,weights=z[r,k],minlength=sz) for k in range(4)])
  z=.63*z+.37*tmp/weights
  result.append(np.rint(np.clip(z,0,1)*255).astype('u1'))
 print('AO percentiles',np.percentile(V[:,0],[5,50,95]),flush=True)
 ctx.release()
 return result
