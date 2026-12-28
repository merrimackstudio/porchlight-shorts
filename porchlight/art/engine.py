"""A tiny, headless, instanced 3D renderer. World units are metres. Y is up."""

from functools import lru_cache
from math import cos, radians, sin, tan

import moderngl as gl
import numpy as np
from PIL import Image


def unit(x):
    return x / np.linalg.norm(x)


def view(eye, at):
    z = unit(np.subtract(eye, at))
    x = unit(np.cross([0, 1, 0], z))
    m = np.eye(4)
    m[:3, :3] = x, np.cross(z, x), z
    m[:3, 3] = -m[:3, :3] @ eye
    return m


def proj(fov, ratio):
    f = 1 / tan(radians(fov) * 0.5)
    return np.array([[f / ratio, 0, 0, 0], [0, f, 0, 0], [0, 0, -1.002, -0.2002], [0, 0, -1, 0]])


@lru_cache(4096)
def color(t):
    return np.array(list(bytes.fromhex(t)), dtype="f") / 255


def tr(x=0, y=0, z=0, rx=0, ry=0, rz=0, k=1):
    a, b, c, d, e, f = cos(rx), sin(rx), cos(ry), sin(ry), cos(rz), sin(rz)
    return np.array(
        [
            [k * (c * e + d * b * f), k * (-c * f + d * b * e), k * d * a, x],
            [k * a * f, k * a * e, -k * b, y],
            [k * (-d * e + c * b * f), k * (d * f + c * b * e), k * c * a, z],
            [0, 0, 0, 1],
        ],
        dtype="f",
    )


class Stage:
    def __init__(self):
        self.objects = []
        self.meshes = {}
        self.camera = ((0.0, 2.0, 8.0), (0.0, 2.0, 0.0), 48)

    def box(self, parent, x, y, z, w, h, d, paint, rx=0, ry=0, rz=0, glow=0, r=0.05):
        if min(w, h, d) < 0.0001:
            return
        model = parent @ tr(x, y, z, rx, ry, rz)
        self.objects.append(
            (*model[:3].flat, w, h, d, min(r, min(w, h, d) * 0.35), *color(paint), glow)
        )

    def mesh(self, name, vertices, pose, paint, glow=0):
        # Native triangles use the existing instanced shading layout with
        # unit scale and zero bevel; one reusable buffer per geometry.
        if name not in self.meshes:
            self.meshes[name] = (vertices, [])
        self.meshes[name][1].append((*pose[:3].flat, 2.0, 2.0, 2.0, 0.0, *color(paint), glow))

    def cam(self, eye, look, fov=48):
        self.camera = eye, look, fov


def bevel():
    # Corner positions are expanded in the shader. Each edge gets its own facet.
    data = []

    def quad(points, normal):
        for i in (0, 1, 2, 0, 2, 3):
            v = points[i]
            data.append((*v[0], *v[1], *normal))

    def basis(i):
        return np.eye(3)[i]

    for i in range(3):
        u, v, w = basis(i), basis((i + 1) % 3), basis((i + 2) % 3)
        for a in [-1, 1]:
            n = u * a
            quad([(n + v * b + w * c, n) for b, c in [(-1, -1), (1, -1), (1, 1), (-1, 1)]], n)
            for b in [-1, 1]:
                m = v * b
                quad([(n + m + w * c, s) for c, s in [(-1, n), (-1, m), (1, m), (1, n)]], unit(n + m))
    for a in (-1, 1):
        for b in (-1, 1):
            for c in (-1, 1):
                p = np.array([a, b, c])
                for j in range(3):
                    data.append((*p, *(p * basis(j)), *unit(p)))
    return np.asarray(data, "f")


VERT = """#version 330
in vec3 corner, edge, normal;
in vec4 a,b,c,dim,paint;
uniform mat4 vp;
out vec3 world, n;
out vec4 tint;
void main(){
  mat3 rot=transpose(mat3(a.xyz,b.xyz,c.xyz));
  world=rot*(corner*(dim.xyz*.5-dim.w)+edge*dim.w)+vec3(a.w,b.w,c.w);
  n=rot*normal; tint=paint;
  gl_Position=vp*vec4(world,1.);
}"""
FRAG = """#version 330
in vec3 world,n;
in vec4 tint;
out vec4 col;
uniform vec3 eye;
uniform mat4 light;
uniform sampler2DShadow sm;
uniform vec3 mist,key;
void main(){
  vec3 N=normalize(n), V=normalize(eye-world), L=normalize(vec3(-5.,8.,5.));
  vec3 p=(light*vec4(world+N*.014,1.)).xyz*.5+.5;
  float shadow=0.;
  if(max(abs(p.x-.5),abs(p.y-.5))<.499){
    for(int i=-1;i<=1;i++)for(int j=-1;j<=1;j++)
        shadow+=texture(sm,p+vec3(float(i)*.00074,float(j)*.00074,-.00045))/9.;
  }else shadow=1.;
  float diff=max(dot(N,L),0.)*shadow;
  vec3 albedo=tint.rgb;
  vec3 fill=vec3(.59,.60,.78)+vec3(.11,.15,.17)*N.y+vec3(.12,.065,.03)*N.z;
  vec3 rgb=albedo*(fill+key*diff);
  float rim=pow(max(0.,1.-abs(dot(N,V))),3.);
  rgb+=rim*vec3(.16,.14,.23)+.09*pow(max(dot(normalize(V+L),N),0.),28.)*shadow;
  rgb=mix(rgb,albedo*1.13,clamp(tint.a,0.,1.));
  rgb=mix(rgb,mist,smoothstep(7.,40.,distance(world,eye))*.84);
  col=vec4(rgb,tint.a);
}"""
SCREEN = """#version 330
out vec2 uv;
void main(){
  vec2 q=vec2((gl_VertexID<<1)&2,gl_VertexID&2);
  uv=q; gl_Position=vec4(q*2.-1.,0.,1.);
}"""
GRADE = """#version 330
uniform sampler2D frame,depth;
uniform vec3 sky, horizon;
uniform float tilt;
in vec2 uv; out vec4 col;
float hash(vec2 p){return fract(52.982*fract(dot(p,vec2(.06711056,.00583715))));}
void main(){
  vec4 base=texture(frame,uv);
  vec3 rgb=base.rgb;
  float z=texture(depth,uv).r;
  vec2 ratio=vec2(1.,.5625);
  vec3 bloom=vec3(0.);
  float occ=0.;
  for(int i=0;i<8;i++){
    float a=float(i)*2.39996;
    vec2 delta=vec2(cos(a),sin(a))*ratio;
    vec2 off=delta*(.004+float(i)*.0025);
    vec4 b=textureLod(frame,uv+off,3.);
    bloom+=b.rgb*b.a;
    float d=(z-texture(depth,uv+off*.59).r)/max(.0001,1.-z);
    occ+=smoothstep(.004,.035,d)*(1.-smoothstep(.05,.21,d));
  }
  rgb*=1.-.34*occ/8.;
  if(z>.999999){
    float t=smoothstep(-.08,.63,uv.y-.5+tilt);
    rgb=mix(horizon,sky,t);
    vec2 st=uv*vec2(40.,71.);
    float star=step(.94,hash(floor(st)))*(1.-smoothstep(.003,.064,length(fract(st)-.5)));
    rgb+=t*star*.84;
  }
  rgb+=.047*bloom;
  rgb=(rgb-.34)*1.10+.34;
  rgb*=1.-.25*dot(uv-.5,uv-.5);
  col=vec4(rgb,1.);
}"""
PALETTES = {
    "lantern": ("3f3b93", "ffb099", "9c82ac", "97623f"),
    "sunny": ("4ca6fb", "fff4cc", "b7daf7", "90814c"),
    "neon": ("100c47", "ec6dba", "7b609a", "7045b1"),
}


class Renderer:
    def __init__(self, width, height, style="lantern", *, fragment_shader=None, grade_shader=None):
        self.wh = (width, height)
        self.g = g = gl.create_standalone_context(backend="egl", require=330)
        self.main = g.program(
            vertex_shader=VERT, fragment_shader=FRAG if fragment_shader is None else fragment_shader
        )
        self.shadow = g.program(
            vertex_shader=VERT,
            fragment_shader="""#version 330
        void main(){}""",
        )
        self.grade = g.program(
            vertex_shader=SCREEN, fragment_shader=GRADE if grade_shader is None else grade_shader
        )
        v = g.buffer(bevel())
        self.inst = g.buffer(reserve=20000 * 20 * 4, dynamic=True)
        self.arrays = [
            g.vertex_array(
                pr,
                [
                    (v, "3f 3f 3f", "corner", "edge", "normal"),
                    (self.inst, "4f 4f 4f 4f 4f /i", "a", "b", "c", "dim", "paint"),
                ],
                skip_errors=True,
            )
            for pr in (self.main, self.shadow)
        ]
        self.mesh_cache = {}
        self.rect = g.vertex_array(self.grade, [])
        self.sun = g.depth_texture((1536, 1536))
        self.sun.repeat_x = self.sun.repeat_y = False
        self.sh_fb = g.framebuffer(depth_attachment=self.sun)
        self.depth = g.depth_texture(self.wh)
        self.depth.compare_func = ""
        self.tex = g.texture(self.wh, 4)
        self.depth.repeat_x = self.depth.repeat_y = self.tex.repeat_x = self.tex.repeat_y = False
        self.fb = g.framebuffer(self.tex, self.depth)
        self.final = g.simple_framebuffer(self.wh, components=4)
        self.light = np.diag([1 / 11, 1 / 11, -1 / 40, 1]) @ view((-10.0, 18.0, 10.0), (0.0, 2.0, 0.0))
        self.main["light"].write(self.light.T.astype("f").tobytes())
        self.main["sm"] = 0
        self.grade["frame"] = 1
        self.grade["depth"] = 2
        sky, horizon, mist, key = map(color, PALETTES[style])
        self.grade["sky"] = tuple(sky)
        self.grade["horizon"] = tuple(horizon)
        self.main["mist"] = tuple(mist)
        self.main["key"] = tuple(key)

    def draw_meshes(self, stage, pass_index):
        for name, (vertices, instances) in stage.meshes.items():
            if name not in self.mesh_cache:
                v = self.g.buffer(vertices)
                buf = self.g.buffer(reserve=20000 * 20 * 4, dynamic=True)
                va = [
                    self.g.vertex_array(
                        pr,
                        [
                            (v, "3f 3f 3f", "corner", "edge", "normal"),
                            (buf, "4f 4f 4f 4f 4f /i", "a", "b", "c", "dim", "paint"),
                        ],
                        skip_errors=True,
                    )
                    for pr in (self.main, self.shadow)
                ]
                self.mesh_cache[name] = (v, buf, va)
            _, buf, va = self.mesh_cache[name]
            buf.write(np.asarray(instances, "f"))
            va[pass_index].render(instances=len(instances))

    def render(self, stage):
        eye, target, fov = stage.camera
        vp = proj(fov, self.wh[0] / self.wh[1]) @ view(eye, target)
        if stage.objects:
            self.inst.write(np.asarray(stage.objects, "f"))
        self.g.enable(gl.DEPTH_TEST)
        self.sh_fb.use()
        self.sh_fb.clear(depth=1.0)
        self.shadow["vp"].write(self.light.T.astype("f").tobytes())
        if stage.objects:
            self.arrays[1].render(instances=len(stage.objects))
        self.draw_meshes(stage, 1)
        self.fb.use()
        self.fb.clear()
        self.sun.use(0)
        self.main["vp"].write(vp.T.astype("f").tobytes())
        self.main["eye"] = tuple(eye)
        if stage.objects:
            self.arrays[0].render(instances=len(stage.objects))
        self.draw_meshes(stage, 0)
        self.g.disable(gl.DEPTH_TEST)
        self.tex.build_mipmaps(max_level=3)
        self.tex.use(1)
        self.depth.use(2)
        self.final.use()
        self.grade["tilt"] = float(unit(np.subtract(target, eye))[1])
        self.rect.render(vertices=3)
        return Image.frombytes(
            "RGB", self.wh, self.final.read(components=3, alignment=1), "raw", "RGB", 0, -1
        )

    def close(self):
        self.g.release()
