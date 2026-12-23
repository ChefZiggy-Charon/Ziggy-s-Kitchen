"""Fondant: whole, shaded parts in the viewport without making any objects (2026-12-22, user: the
wireframe preview is too confusing with complex objects).

Shape is a part's own triangles with their normals; Drawing is that shape at many places. The
graphics card gets the triangles once and draws them at every place (instancing); the places, sizes
and colors are a small texture. So nothing is added to the scene, the file or an export, and no
other add-on's handlers see anything.

Every part gets a slightly different tone, so parts that lie flush in one plane still read as single
parts. Everything is drawn a hair nearer to the eye than it is (the outer faces lie only 4 mm over
the target), and a part raised over its neighbors (fondant_mix.step_heights) a hair nearer still.

Background cost (overhead rule): nothing by itself. A drawing's buffers are made at its first draw
and used until it is dropped; a redraw is one draw call. At most MOST_TRIANGLES are drawn per
redraw: past that the part is drawn from a coarser copy of itself (simplified).
"""

from math import ceil

import numpy as np

MOST_TRIANGLES = 6_000_000   # per redraw, for all parts together
STEPS = (96, 64, 48, 32, 24, 16, 12, 8, 6, 5, 4)    # grids of the coarser copies, fine to coarse
TONES = 5                    # different shades of one color
WIDE = 256                   # places per row of the texture
NEARER = 0.002               # share of the distance everything is drawn nearer ...
LEVEL = 0.0004               # ... and each height step more
_shader = None               # None: not made yet, False: this graphics card can't
_stats = {"drawings": 0, "draws": 0}

VERTEX = """
void main()
{
  ivec2 at = ivec2((gl_InstanceID % WIDE) * 4, gl_InstanceID / WIDE);
  vec4 x = texelFetch(places, at, 0);
  vec4 y = texelFetch(places, at + ivec2(1, 0), 0);
  vec4 z = texelFetch(places, at + ivec2(2, 0), 0);
  vec4 look = texelFetch(places, at + ivec2(3, 0), 0);
  vec4 local = vec4(pos, 1.0);
  vec4 world = vec4(dot(x, local), dot(y, local), dot(z, local), 1.0);
  vec4 eye = vec4(dot(view_x, world), dot(view_y, world), dot(view_z, world), 1.0);
  float nearer = NEARER + LEVEL * look.w;
  if (window[3][3] == 0.0) {
    eye.xyz *= 1.0 - nearer;
  }
  else {
    eye.z += nearer * away;
  }
  gl_Position = window * eye;
  vec3 turned = vec3(dot(x.xyz, nrm), dot(y.xyz, nrm), dot(z.xyz, nrm));
  normal_ = vec3(dot(view_x.xyz, turned), dot(view_y.xyz, turned), dot(view_z.xyz, turned));
  toward = window[3][3] == 0.0 ? -eye.xyz : vec3(0.0, 0.0, 1.0);
  color = look.rgb;
}
"""

FRAGMENT = """
void main()
{
  vec3 n = normalize(normal_), eye = normalize(toward);
  n = dot(n, eye) < 0.0 ? -n : n;
  float key = max(dot(n, vec3(-0.42, 0.62, 0.66)), 0.0);
  float fill = max(dot(n, vec3(0.75, -0.10, 0.65)), 0.0);
  float shade = 0.26 + 0.62 * key + 0.22 * fill;
  float shine = pow(max(dot(n, normalize(vec3(-0.42, 0.62, 0.66) + eye)), 0.0), 40.0);
  vec3 shown = clamp(color * shade + 0.10 * shine, 0.0, 1.0);
  if (srgbTarget) {                                // (the viewport's own buffer is linear)
    shown = mix(shown / 12.92, pow((shown + 0.055) / 1.055, vec3(2.4)), step(vec3(0.04045), shown));
  }
  out_color = vec4(shown, 1.0);
}
"""


class Shape:
    """A part's triangles: corners (3m, 3) and the normals there (3m, 3), in any frame."""

    def __init__(self, corners, normals):
        self.corners = np.asarray(corners, np.float32).reshape(-1, 3)
        self.normals = np.asarray(normals, np.float32).reshape(-1, 3)
        self._coarser = {}

    @property
    def triangles(self):
        return len(self.corners) // 3

    def within(self, most):
        """(the finest copy with at most this many triangles, or the coarsest; is it a copy)"""
        if self.triangles <= most:
            return self, False
        for steps in STEPS:
            if steps not in self._coarser:
                self._coarser[steps] = self._clustered(steps)
            copy = self._coarser[steps]
            if copy.triangles <= most:
                break
        return copy, True

    def _clustered(self, steps):
        """A coarser copy: corners snapped to a steps^3 grid over the part and merged per cell,
        with flat shading."""
        low = self.corners.min(0)
        size = np.maximum(self.corners.max(0) - low, 1e-9)
        cell = np.minimum(((self.corners - low) / size * steps).astype(np.int64), steps - 1)
        keys, group = np.unique((cell[:, 0] * steps + cell[:, 1]) * steps + cell[:, 2],
                                return_inverse=True)
        middle = np.stack([np.bincount(group, self.corners[:, k], len(keys)) for k in range(3)], 1)
        middle /= np.bincount(group, minlength=len(keys))[:, None]
        T = group.reshape(-1, 3)
        T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
        T = T[np.unique(np.sort(T, 1), axis=0, return_index=True)[1]]
        corners = middle[T]
        flat = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        flat /= np.maximum(np.linalg.norm(flat, axis=1), 1e-12)[:, None]
        return Shape(corners, np.repeat(flat, 3, 0))


def shape_of(mesh, matrix):
    """The Shape of a Blender mesh, moved by a 3 x 3 or 4 x 4 matrix."""
    mesh.calc_loop_triangles()
    count = len(mesh.loop_triangles) * 3
    vertex, loop = np.empty(count, np.int32), np.empty(count, np.int32)
    mesh.loop_triangles.foreach_get("vertices", vertex)
    mesh.loop_triangles.foreach_get("loops", loop)
    co = np.empty(len(mesh.vertices) * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    normal = np.empty(len(mesh.loops) * 3, np.float32)
    mesh.corner_normals.foreach_get("vector", normal)
    matrix = np.array(matrix, np.float64)
    turn = matrix[:3, :3]
    move = matrix[:3, 3] if matrix.shape == (4, 4) else np.zeros(3)
    normal = normal.reshape(-1, 3)[loop] @ np.linalg.inv(turn)
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-12)[:, None]
    return Shape(co.reshape(-1, 3)[vertex] @ turn.T + move, normal)


def tones(color, count):
    """(count, 3): the color in TONES shades, neighbors in the list never the same."""
    shade = 1.0 + 0.24 * (np.arange(count) * 2 % TONES / (TONES - 1) - 0.5)
    return np.clip(np.asarray(color, np.float32)[None, :3] * shade[:, None], 0, 1)


class Drawing:
    """A shape at many places. matrices: (n, 3, 4) or (n, 4, 4); colors: (n, 3); levels: (n,)
    height steps over its neighbors."""

    def __init__(self, shape, matrices, colors, levels=None):
        matrices = np.asarray(matrices, np.float32)
        self.count = len(matrices)
        self.shape, self.simplified = shape.within(MOST_TRIANGLES // max(self.count, 1))
        self.places = np.zeros((ceil(self.count / WIDE) * WIDE, 4, 4), np.float32)
        self.places[:self.count, :3] = matrices[:, :3]
        self.places[:self.count, 3, :3] = colors
        self.places[:self.count, 3, 3] = 0 if levels is None else levels
        self._made = None

    def _make(self, shader):
        import gpu
        from gpu_extras.batch import batch_for_shader
        _stats["drawings"] += 1
        batch = batch_for_shader(shader, 'TRIS', {"pos": self.shape.corners, "nrm": self.shape.normals})
        data = gpu.types.Buffer('FLOAT', self.places.size, self.places.ravel())
        texture = gpu.types.GPUTexture((WIDE * 4, len(self.places) // WIDE), format='RGBA32F', data=data)
        return batch, texture

    def draw(self, region_data=None):
        """Draw into the view that is set up now. False when this graphics card can't."""
        import gpu
        shader = part_shader()
        if not shader or not self.count or not self.shape.triangles:
            return bool(shader)
        if self._made is None:
            self._made = self._make(shader)
        batch, texture = self._made
        _stats["draws"] += 1
        shader.bind()
        view = gpu.matrix.get_model_view_matrix()
        for name, row in zip(("view_x", "view_y", "view_z"), view):
            shader.uniform_float(name, row)
        shader.uniform_float("window", gpu.matrix.get_projection_matrix())
        shader.uniform_float("away", getattr(region_data, "view_distance", 10.0))
        shader.uniform_sampler("places", texture)
        batch.draw_instanced(shader, instance_count=self.count)
        return True


def broken():
    """Has the shader failed on this graphics card?"""
    return _shader is False


def part_shader():
    """The shader, made at the first draw; False when that fails."""
    global _shader
    if _shader is None:
        try:
            _shader = _make_shader()
        except Exception as error:                 # (a driver that won't compile it)
            print("Fondant: no shaded preview on this graphics card:", error)
            _shader = False
    return _shader


def _make_shader():
    import gpu
    info = gpu.types.GPUShaderCreateInfo()
    between = gpu.types.GPUStageInterfaceInfo("zk_fondant_part")
    between.smooth('VEC3', "normal_")
    between.smooth('VEC3', "toward")
    between.flat('VEC3', "color")
    info.define("WIDE", str(WIDE))
    info.define("NEARER", repr(NEARER))
    info.define("LEVEL", repr(LEVEL))
    info.push_constant('MAT4', "window")           # (all of these together stay under 128 bytes)
    for name in ("view_x", "view_y", "view_z"):
        info.push_constant('VEC4', name)
    info.push_constant('FLOAT', "away")
    info.push_constant('BOOL', "srgbTarget")       # (Blender sets it by this name)
    info.sampler(0, 'FLOAT_2D', "places")
    info.vertex_in(0, 'VEC3', "pos")
    info.vertex_in(1, 'VEC3', "nrm")
    info.vertex_out(between)
    info.fragment_out(0, 'VEC4', "out_color")
    info.vertex_source(VERTEX)
    info.fragment_source(FRAGMENT)
    return gpu.shader.create_from_info(info)
