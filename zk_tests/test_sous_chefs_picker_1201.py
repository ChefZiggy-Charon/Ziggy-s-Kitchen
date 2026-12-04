"""Sous Chefs' heads-up picker tray (user, 2026-12-01: mockup D, plain click swaps).

Layout and hit tests, Shy Mode fold, stacking above The Cleaver's tray, click = add / swap /
Shift adds, drop into the scene (surface under the mouse, Sous Chefs looked through, a Cleaver cut
respected, facing the view), the shipped pictures, and the overhead rule: nothing installed until
the panel is drawn, everything taken out again once it is closed. Headless: no GPU, so drawing is
replayed through stubs (render_tray() can turn it into a PIL picture for a look)."""
import hashlib
import math
import os
import sys
import tempfile
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
from mathutils import Quaternion, Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import chefs_tray as T  # noqa: E402
    from ziggys_kitchen import cleaver as C  # noqa: E402
    from ziggys_kitchen import core  # noqa: E402
    from ziggys_kitchen import dpad  # noqa: E402
    from ziggys_kitchen import sous_chefs as S  # noqa: E402
except Exception:
    zk = None


def md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


class Stubs:
    """Replace the GPU drawing with recorders (and, for render_tray, PIL)."""

    def __init__(self, image=None):
        self.calls = []
        self.image = image

    def __enter__(self):
        self.saved = (dpad._fill, dpad._text, T.draw_figure, C.text_width)
        calls, image = self.calls, self.image

        def fill(tris, col):
            calls.append(("fill", len(tris), tuple(col)))
            if image is not None:
                from PIL import ImageDraw
                d = ImageDraw.Draw(image, "RGBA")
                c = tuple(int(max(0, min(1, v)) * 255) for v in col)
                hgt = image.height
                for i in range(0, len(tris) - 2, 3):
                    d.polygon([(p[0], hgt - p[1]) for p in tris[i:i + 3]], fill=c)

        def text(x, y, msg, col, size, centre=False):
            calls.append(("text", msg))
            if image is not None:
                from PIL import ImageDraw, ImageFont
                try:
                    font = ImageFont.truetype("DejaVuSans.ttf", size)
                except OSError:
                    font = ImageFont.load_default()
                d = ImageDraw.Draw(image, "RGBA")
                w = d.textlength(msg, font=font)
                if centre:
                    x, y = x - w / 2, y - size * 0.36
                d.text((x, image.height - y - size), msg, font=font,
                       fill=tuple(int(max(0, min(1, v)) * 255) for v in col))

        def figure(race_id, pose, cx, floor_y, height, sc, alpha=1.0):
            calls.append(("figure", race_id, pose, round(height, 2)))
            arr = T.pictures().get(f"{race_id}_{pose}")
            if image is not None and arr is not None:
                from PIL import Image
                im = Image.fromarray(arr[::-1].copy(), "RGBA")
                w = max(1, int(round(im.width * height / im.height)))
                im = im.resize((w, max(1, int(round(height)))), Image.LANCZOS)
                image.alpha_composite(im, (int(cx - w / 2), int(image.height - floor_y - im.height)))

        dpad._fill, dpad._text, T.draw_figure = fill, text, figure
        C.text_width = lambda msg, size: len(msg) * size * 0.55
        return self

    def __exit__(self, *exc):
        dpad._fill, dpad._text, T.draw_figure, C.text_width = self.saved


def render_tray(path, scale=2.0, size=(1000, 560), lines=None, selected_race=None, hover=None):
    """A picture of the tray as Blender would draw it (for looking at, not asserted)."""
    from PIL import Image
    img = Image.new("RGBA", size, (58, 58, 60, 255))
    s = S.settings_of(bpy.context)
    tray = T.Tray()
    if hover:
        tray.hover, tray.hover_since = hover, 0.0
    with Stubs(img):
        tray.draw(s, (0, 0, size[0], size[1]), scale, lines or T.readout(bpy.context, s, hover), (), selected_race)
    img.save(path)
    return img


@unittest.skipIf(zk is None, "add-on not importable")
class PickerTray(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        try:
            zk.unregister()
        except Exception:
            pass

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        try:
            zk.unregister()
        except Exception:
            pass
        zk.register()
        S.forget_figures()
        self.tmp = tempfile.mkdtemp()
        self._dir = S.library_dir
        S.library_dir = lambda: os.path.join(self.tmp, "assets")
        self.ctx = bpy.context
        self.s = S.settings_of(self.ctx)
        T._tray.__init__()

    def tearDown(self):
        S.library_dir = self._dir
        core._open.clear()

    # --- the pictures ----------------------------------------------------
    def test_pictures_shipped_and_current(self):
        """14 pictures, each the figure's true height at 72 px per metre, built from the shipped
        figure and texture files (rebuild with build_picker_pictures.py when those change)."""
        import numpy as np
        addon = os.path.dirname(S.__file__)
        path = T.picker_path()
        self.assertTrue(os.path.isfile(path))
        with np.load(path) as z:
            self.assertEqual(float(z["px_per_m"]), 72.0)
            stamp = str(z["source"])
            pics = {k: z[k] for k in z.files if k not in ("px_per_m", "source")}
        want = (md5(os.path.join(addon, S.FIGURES_FILE))[:8] + ":" +
                md5(os.path.join(addon, S.TEXTURE_ARCHIVE))[:8] + ":" +
                md5(os.path.join(addon, S.PILOT_EXTRAS_FILE))[:8])
        self.assertEqual(stamp, want, "sous_chefs_picker.npz is stale: run build_picker_pictures.py")
        self.assertEqual(len(pics), 14)
        for race in S.RACES:
            for pose in (S.SEATED, S.STANDING):
                a = pics[f"{race[0]}_{pose}"]
                self.assertEqual(a.dtype, np.uint8)
                self.assertEqual(a.shape[2], 4)
                self.assertEqual(a.shape[0], round(T.figure_height(race[0], pose) * 72))
                self.assertLess(a.shape[1], a.shape[0])
                self.assertGreater(a[:, :, 3].max(), 200)        # not empty
                self.assertEqual(a[0, :, 3].max() > 0, True)     # feet on the bottom row
        self.assertLess(os.path.getsize(path), 400_000)
        self.assertEqual(set(T.pictures()), set(pics))

    # --- layout ---------------------------------------------------------------
    def _drawn(self, tray=None, sc=1.0, bounds=(0, 0, 1200, 700), avoid=(), lines=()):
        tray = tray or T._tray
        with Stubs() as st:
            tray.draw(self.s, bounds, sc, list(lines), avoid, None)
        return st.calls

    def test_tiles_and_buttons_hit(self):
        calls = self._drawn()
        x, y, sc = T._tray.last
        self.assertEqual((x, y), ((1200 - T.W) / 2, 28))           # bottom center
        for i, race in enumerate(S.RACES):
            u = T.tile_x(i) + T.TILE_W / 2
            self.assertEqual(T._tray.hit(x + u, y + 50), ('TILE', race[0]))
        for key, p0, p1 in T.header_buttons():
            self.assertEqual(T._tray.hit(x + (p0 + p1) / 2, y + T.H - T.BAR / 2), key)
        self.assertEqual(T._tray.hit(x + 40, y + T.H - 10), ('BAR',))
        self.assertEqual(T._tray.hit(x + 4, y + 50), ('TRAY',))
        self.assertIsNone(T._tray.hit(x - 5, y + 50))
        self.assertIn(('text', "SOUS CHEFS"), calls)
        figs = [c for c in calls if c[0] == "figure"]
        self.assertEqual(len(figs), 7)

    def test_figures_drawn_to_scale(self):
        self.s.pose = S.STANDING
        figs = {c[1]: c[3] for c in self._drawn() if c[0] == "figure"}
        self.assertAlmostEqual(figs['VYKEEN'], T.FIG_MAX, places=1)
        for race in S.RACES:
            self.assertAlmostEqual(figs[race[0]] / figs['VYKEEN'], race[3][2] / 2.066, places=2)
        self.s.pose = S.SEATED
        seated = {c[1]: c[3] for c in self._drawn() if c[0] == "figure"}
        self.assertLess(seated['GEK'], figs['GEK'])
        self.assertAlmostEqual(seated['KORVAX'] / figs['KORVAX'], 1.567 / 1.960, places=2)
        # the same scale at UI scale 2
        self.s.pose = S.STANDING
        big = {c[1]: c[3] for c in self._drawn(T.Tray(), sc=2.0) if c[0] == "figure"}
        self.assertAlmostEqual(big['GEK'], 2 * figs['GEK'], places=1)

    def test_shy_mode_folds_to_the_bar(self):
        self.s.shy = True
        T._tray.folded = True
        calls = self._drawn()
        self.assertFalse([c for c in calls if c[0] == "figure"])
        x, y, sc = T._tray.last
        self.assertEqual(T._tray.hit(x + 40, y + 10), ('BAR',))
        self.assertIsNone(T._tray.hit(x + 40, y + 40))
        T.track_fold(self.s, True)               # mouse back on it: opens
        self.assertFalse(T._tray.folded)
        self.s.shy = False
        T._tray.folded = True
        T.track_fold(self.s, False)              # Shy Mode off: always open
        self.assertFalse(T._tray.folded)

    def test_stacks_above_the_cleavers_tray(self):
        plate = (430.0, 28.0, 430.0 + 330, 28.0 + 130 + 44)
        self._drawn(avoid=[plate])
        x, y, sc = T._tray.last
        self.assertGreaterEqual(y, plate[3] + 8)
        # dragged onto it: still kept clear
        T._tray.pos = (450.0, 60.0)
        self._drawn(avoid=[plate])
        self.assertGreaterEqual(T._tray.last[1], plate[3] + 8)

    def test_obstacles_include_the_cleavers_tray(self):
        class R:
            def as_pointer(self):
                return 77
        cs = C._cleaver(self.ctx.scene)
        cs.on = True
        C._pad.last = (100.0, 30.0, 1.0)
        C._pad_area["region"] = 77
        try:
            out = T.obstacles(self.ctx, R())
        finally:
            cs.on = False
            C._pad.last = None
            C._pad_area["region"] = 0
        self.assertIn((100.0, 30.0, 100.0 + C.W, 30.0 + C._pad.height() + 44), out)

    def test_readout_and_tips(self):
        lines = T.readout(self.ctx, self.s)
        self.assertEqual(len(lines), 1)
        self.assertIn("drag to place", lines[0][0])
        self.s.pose = S.STANDING
        self.assertEqual(T.tip_text(('TILE', 'GEK'), self.s),
                         "Click: add Gek standing (1.45 m) at the 3D cursor · or drag it in")
        self.assertEqual(T.readout(self.ctx, self.s, ('TILE', 'GEK'))[0][0], T.tip_text(('TILE', 'GEK'), self.s))
        o = S.add_reference(self.ctx, 'KORVAX', S.STANDING)
        lines = T.readout(self.ctx, self.s)
        self.assertTrue(lines[0][0].startswith("Korvax standing (selected): height 1.96 m"))
        self.assertIn("Click a figure to swap it", lines[1][0])
        self.assertTrue(T.tip_text(('TILE', 'GEK'), self.s).startswith("Click: swap the selected for Gek"))
        hovered = T.readout(self.ctx, self.s, ('TILE', 'GEK'))
        self.assertTrue(hovered[0][0].startswith("Korvax standing"))
        self.assertTrue(hovered[1][0].startswith("Click: swap the selected for Gek"))
        self.assertIn("Shy Mode", T.tip_text(('EYE',), self.s))
        o.select_set(False)
        self.assertEqual(len(T.readout(self.ctx, self.s)), 1)

    # --- clicks ------------------------------------------------------------------
    def test_click_adds_at_cursor(self):
        self.ctx.scene.cursor.location = (1, 2, 3)
        what, objs = T.click_figure(self.ctx, 'GEK', add=False)
        self.assertEqual(what, 'ADD')
        o = objs[0]
        self.assertEqual(tuple(o.location), (1, 2, 3))
        self.assertEqual(o[S.TAG], f"GEK_{self.s.pose}")
        self.assertEqual(self.s.race, 'GEK')
        self.assertTrue(o.select_get())

    def test_click_swaps_selected_chefs_in_place(self):
        a = S.add_reference(self.ctx, 'KORVAX', S.SEATED)
        a.location, a.rotation_euler, a.scale = (5, 6, 7), (0, 0, 1.2), (1.1, 1.1, 1.1)
        b = S.add_reference(self.ctx, 'GEK', S.SEATED)
        b.name = "Pilot"                           # a name the user chose stays
        part = bpy.data.objects.new("Part", bpy.data.meshes.new("p"))
        self.ctx.scene.collection.objects.link(part)
        for o in (a, b, part):
            o.select_set(True)
        n = len(bpy.data.objects)
        self.s.pose = S.STANDING
        what, objs = T.click_figure(self.ctx, 'VYKEEN', add=False)
        self.assertEqual(what, 'SWAP')
        self.assertEqual(set(objs), {a, b})
        self.assertEqual(len(bpy.data.objects), n)
        for o in (a, b):
            self.assertIs(o.data, S.shared_mesh('VYKEEN', S.STANDING))
            self.assertEqual(o[S.TAG], "VYKEEN_STANDING")
            self.assertTrue(o.select_get())
        self.assertEqual(tuple(round(v, 4) for v in a.location), (5, 6, 7))
        self.assertAlmostEqual(a.rotation_euler.z, 1.2, places=5)
        self.assertAlmostEqual(a.scale.x, 1.1, places=5)
        self.assertEqual(a.name, "Sous Chef Vy'keen Standing")
        self.assertEqual(b.name, "Pilot")
        self.assertNotIn(S.TAG, part)
        self.assertEqual(part.data.name, "p")

    def test_shift_click_adds_even_with_a_chef_selected(self):
        a = S.add_reference(self.ctx, 'KORVAX', S.SEATED)
        what, objs = T.click_figure(self.ctx, 'GEK', add=True)
        self.assertEqual(what, 'ADD')
        self.assertEqual(a[S.TAG], "KORVAX_SEATED")
        self.assertIsNot(objs[0], a)

    def test_swap_operator(self):
        a = S.add_reference(self.ctx, 'KORVAX', S.SEATED)
        self.s.race, self.s.pose = 'TRAVELLER', S.STANDING
        self.assertEqual(bpy.ops.object.zk_chefs_swap(), {'FINISHED'})
        self.assertEqual(a[S.TAG], "TRAVELLER_STANDING")
        a.select_set(False)
        self.assertFalse(bpy.ops.object.zk_chefs_swap.poll())

    def test_panel_no_longer_shows_sizes(self):
        with open(S.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("Height {d.z", src)
        self.assertIn("chefs_tray.panel_drawn(context)", src)

    # --- dropping into the scene ----------------------------------------------------
    def _floor(self, z=2.0, name="Floor"):
        me = bpy.data.meshes.new(name)
        me.from_pydata([(-10, -10, z), (10, -10, z), (10, 10, z), (-10, 10, z)], [], [(0, 1, 2, 3)])
        o = bpy.data.objects.new(name, me)
        self.ctx.scene.collection.objects.link(o)
        return o

    def test_surface_under_skips_sous_chefs(self):
        self._floor(2.0)
        chef = S.add_reference(self.ctx, 'VYKEEN', S.STANDING)
        chef.location = (0, 0, 2)
        self.ctx.view_layer.update()
        dg = self.ctx.evaluated_depsgraph_get()
        loc = T.surface_under(self.ctx.scene, dg, Vector((0.05, 0.05, 20)), Vector((0, 0, -1)))
        self.assertAlmostEqual(loc.z, 2.0, places=4)
        self.assertIsNone(T.surface_under(self.ctx.scene, dg, Vector((50, 50, 20)), Vector((0, 0, -1))))

    def test_surface_under_respects_a_cleaver_cut(self):
        self._floor(2.0, "Lower")
        self._floor(6.0, "Upper")
        self.ctx.view_layer.update()
        dg = self.ctx.evaluated_depsgraph_get()
        ray = (Vector((0, 0, 20)), Vector((0, 0, -1)))
        self.assertAlmostEqual(T.surface_under(self.ctx.scene, dg, *ray).z, 6.0, places=4)
        box = ([-50, -50, -1], [50, 50, 4])                   # the upper deck is cut away
        self.assertAlmostEqual(T.surface_under(self.ctx.scene, dg, *ray, box=box).z, 2.0, places=4)

    def test_view_yaw_faces_the_viewer(self):
        """User, 2026-12-01: new figures face toward the viewer (front +Y turned against the view direction)."""
        class RV:
            pass
        rv = RV()
        # looking along +Y: the figure turns round to face -Y, back at the viewer
        rv.view_rotation = Quaternion((1, 0, 0), math.radians(90))
        yaw = T._view_yaw(rv)
        front = Vector((-math.sin(yaw), math.cos(yaw), 0))
        self.assertAlmostEqual(front.y, -1.0, places=5)
        # looking along +X: front toward -X
        rv.view_rotation = Quaternion((0, 0, 1), math.radians(-90)) @ Quaternion((1, 0, 0), math.radians(90))
        yaw = T._view_yaw(rv)
        front = Vector((-math.sin(yaw), math.cos(yaw), 0))
        self.assertAlmostEqual(front.x, -1.0, places=5)
        # straight down (top view): faces down the screen (against the view's up)
        rv.view_rotation = Quaternion()
        yaw = T._view_yaw(rv)
        front = Vector((-math.sin(yaw), math.cos(yaw), 0))
        self.assertAlmostEqual(front.y, -1.0, places=5)

    def test_drop_places_and_turns(self):
        self.s.pose = S.STANDING
        o = T.drop_figure(self.ctx, 'ANOMALY', Vector((3, 4, 2)), 0.5)
        self.assertEqual(tuple(round(v, 4) for v in o.location), (3, 4, 2))
        self.assertAlmostEqual(o.rotation_euler.z, 0.5 if o.data.get("zk_source") == "data" else 0.5 + math.pi, 5)
        self.assertEqual(o[S.TAG], "ANOMALY_STANDING")
        self.assertTrue(o.select_get())
        self.assertIs(self.ctx.view_layer.objects.active, o)

    def test_ghost_mesh(self):
        co, tris, bright = T._ghost_mesh('GEK', S.SEATED)
        self.assertGreater(len(tris), 3000)
        self.assertEqual(len(bright), len(co))
        self.assertTrue(all(0.44 <= b <= 1.0 for b in bright))
        self.assertIs(T._ghost_mesh('GEK', S.SEATED)[1], tris)          # cached

    # --- the operator's click / drag state machine (fake events) ---------------------
    def _op_setup(self):
        class Region:
            width, height, type = 1200, 700, 'WINDOW'
            def as_pointer(self):
                return 4242
        class Area:
            type = 'VIEW_3D'
            def tag_redraw(self):
                pass
        class Win:
            def cursor_modal_set(self, c):
                pass
            def cursor_modal_restore(self):
                pass
        class WM:
            def modal_handler_add(self, op):
                pass
        real = bpy.context
        class Ctx:
            region, area, window, window_manager = Region(), Area(), Win(), WM()
            def __getattr__(self, name):
                return getattr(real, name)
        class Op:
            reports = []
            _end = T.ZK_OT_chefs_tray._end
            def report(self, kind, msg):
                self.reports.append(msg)
        T._area["region"] = 4242
        self._drawn()                                  # lays the tray out at bottom center
        return Ctx(), Op()

    @staticmethod
    def _ev(kind, value, x, y, shift=False):
        class E:
            pass
        e = E()
        e.type, e.value, e.mouse_region_x, e.mouse_region_y, e.shift = kind, value, x, y, shift
        return e

    def _tile_xy(self, race):
        x, y, sc = T._tray.last
        i = [r[0] for r in S.RACES].index(race)
        return x + (T.tile_x(i) + T.TILE_W / 2) * sc, y + 50 * sc

    def test_operator_click_adds_then_swaps(self):
        ctx, op = self._op_setup()
        O = T.ZK_OT_chefs_tray
        mx, my = self._tile_xy('GEK')
        self.assertEqual(O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', mx, my)), {'RUNNING_MODAL'})
        self.assertEqual(O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', mx + 1, my)), {'FINISHED'})
        gek = [o for o in S.references(self.ctx.scene)]
        self.assertEqual(len(gek), 1)
        self.assertTrue(gek[0][S.TAG].startswith("GEK_"))
        # the new figure is selected: the next click swaps it
        mx, my = self._tile_xy('KORVAX')
        O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', mx, my))
        O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', mx, my))
        refs = S.references(self.ctx.scene)
        self.assertEqual(len(refs), 1)
        self.assertTrue(refs[0][S.TAG].startswith("KORVAX_"))
        # Shift-click adds
        O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', mx, my, shift=True))
        O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', mx, my, shift=True))
        self.assertEqual(len(S.references(self.ctx.scene)), 2)
        self.assertIsNone(T._tray.drag)

    def test_operator_drag_drops_into_the_scene(self):
        ctx, op = self._op_setup()
        O = T.ZK_OT_chefs_tray
        T.drop_point, real = (lambda context, mx, my: (Vector((7, 8, 2)), 0.25)), T.drop_point
        try:
            mx, my = self._tile_xy('VYKEEN')
            O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', mx, my))
            O.modal(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', mx, my + 3))        # not yet a drag
            self.assertFalse(T._tray.drag[4])
            O.modal(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', mx, my + 300))      # out over the scene
            self.assertTrue(T._tray.drag[4])
            self.assertEqual(T._tray.drop[1], 0.25)
            self.assertEqual(O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', mx, my + 300)), {'FINISHED'})
        finally:
            T.drop_point = real
        refs = S.references(self.ctx.scene)
        self.assertEqual(len(refs), 1)
        self.assertEqual(tuple(round(v, 3) for v in refs[0].location), (7, 8, 2))
        self.assertIsNone(T._tray.drop)

    def test_operator_drag_cancels(self):
        ctx, op = self._op_setup()
        O = T.ZK_OT_chefs_tray
        mx, my = self._tile_xy('GEK')
        T.drop_point, real = (lambda context, mx, my: (Vector((0, 0, 0)), 0.0)), T.drop_point
        try:
            for end in (self._ev('ESC', 'PRESS', mx, my + 300), self._ev('RIGHTMOUSE', 'PRESS', mx, my + 300),
                        self._ev('LEFTMOUSE', 'RELEASE', mx, my + 2)):             # let go back on the tray
                O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', mx, my))
                O.modal(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', mx, my + 300))
                O.modal(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', mx, my + 2))
                O.modal(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', mx, my + 300)) if end.type != 'LEFTMOUSE' else None
                self.assertEqual(O.modal(op, ctx, end), {'CANCELLED'})
        finally:
            T.drop_point = real
        self.assertEqual(S.references(self.ctx.scene), [])

    def test_operator_header_buttons_and_tray_drag(self):
        ctx, op = self._op_setup()
        O = T.ZK_OT_chefs_tray
        x, y, sc = T._tray.last
        keys = {k: (p0, p1) for k, p0, p1 in T.header_buttons()}
        self.s.pose = S.SEATED
        p0, p1 = keys[('POSE', S.STANDING)]
        bx, by = x + (p0 + p1) / 2, y + T.H - T.BAR / 2
        O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', bx, by))
        self.assertEqual(self.s.pose, S.SEATED)                 # acts on release
        O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', bx, by))
        self.assertEqual(self.s.pose, S.STANDING)
        p0, p1 = keys[('EYE',)]
        ex = x + (p0 + p1) / 2
        O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', ex, by))
        O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', ex + 200, by))   # let go elsewhere: nothing
        self.assertFalse(self.s.shy)
        O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', ex, by))
        O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', ex, by))
        self.assertTrue(self.s.shy)
        O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', x + 40, by))       # the top bar drags the tray
        O.modal(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', x + 140, by + 100))
        O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', x + 140, by + 100))
        self.assertEqual(T._tray.pos, (x + 100, y + 100))
        # anywhere else the events go on to Blender
        self.assertEqual(O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', 5, 5)), {'PASS_THROUGH'})
        self.assertEqual(O.invoke(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', bx, by)), {'PASS_THROUGH'})

    # --- overhead ----------------------------------------------------------------------
    def test_nothing_installed_until_the_panel_is_drawn(self):
        self.assertFalse(T.installed())
        self.assertFalse(T._keys)
        with open(T.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("handlers.", src)                  # no app handlers
        self.assertEqual(src.count("draw_handler_add("), 2)   # both in set_installed
        reg = src[src.index("def register():"):]
        self.assertNotIn("set_installed(True", reg)
        self.assertNotIn("timers.register", reg)

    def test_installed_while_open_and_removed_when_closed(self):
        core._open[(1, S.KEY)] = True
        T.panel_drawn(self.ctx)                              # background: at once
        self.assertTrue(T.installed())
        self.assertEqual(len(T._handles), 2)
        core._open[(1, S.KEY)] = False
        T.draw_hud()                                         # sees the panel closed
        self.assertFalse(T.installed())
        self.assertFalse(T._keys)
        zk.unregister()
        self.assertFalse(T.installed())
        zk.register()

    def test_keymap_items_only_while_open(self):
        """With a key configuration (not in background Blender), set_installed adds the two items and
        removes them again."""
        kc = bpy.context.window_manager.keyconfigs.addon
        if kc is None:
            self.skipTest("no add-on key configuration in background Blender")
        T.set_installed(True)
        self.assertEqual(len(T._keys), 2)
        T.set_installed(False)
        self.assertFalse(T._keys)

    def test_picture_render(self):
        """Not an assertion on looks: writes a picture of the tray (open, with a selected figure)
        into the temp folder for a look (ZK_PICTURES=<folder> keeps it)."""
        out = os.environ.get("ZK_PICTURES") or self.tmp
        self.s.pose = S.STANDING
        o = S.add_reference(self.ctx, 'KORVAX', S.STANDING)
        self.assertTrue(o.select_get())
        img = render_tray(os.path.join(out, "sous_chefs_tray.png"), selected_race='KORVAX', hover=('TILE', 'GEK'))
        self.assertEqual(img.size, (1000, 560))


if __name__ == "__main__":
    unittest.main()
