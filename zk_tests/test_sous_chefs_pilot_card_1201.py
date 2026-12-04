"""Sous Chefs pilot card (mockup B) and seating by drag (mockup D), 2026-12-01: card states, hits, actions,
the tray operator's card clicks and seated drags onto cockpits, the drag ghost's seat matrix, hide / show.
GPU drawing is replayed through stubs (render_card() makes a PIL picture for a look)."""
import math
import os
import sys
import tempfile
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402
from mathutils import Euler, Matrix, Vector  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import chefs_tray as T  # noqa: E402
    from ziggys_kitchen import cleaver as C  # noqa: E402
    from ziggys_kitchen import core, dpad  # noqa: E402
    from ziggys_kitchen import sous_chefs as S  # noqa: E402
except Exception:
    zk = None


class Stubs:
    def __init__(self, image=None):
        self.calls, self.image, self.sizes = [], image, []

    def __enter__(self):
        self.saved = (dpad._fill, dpad._text, T.draw_figure, C.text_width, C.draw_icon, T.draw_head)
        calls, image, sizes = self.calls, self.image, self.sizes

        def fill(tris, col):
            calls.append(("fill", len(tris)))
            if image is not None:
                from PIL import ImageDraw
                d = ImageDraw.Draw(image, "RGBA")
                c = tuple(int(max(0, min(1, v)) * 255) for v in col)
                for i in range(0, len(tris) - 2, 3):
                    d.polygon([(p[0], image.height - p[1]) for p in tris[i:i + 3]], fill=c)

        def text(x, y, msg, col, size, centre=False):
            calls.append(("text", msg))
            sizes.append(size)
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
            calls.append(("figure", race_id, pose))
            arr = T.pictures().get(f"{race_id}_{pose}")
            if image is not None and arr is not None:
                from PIL import Image
                im = Image.fromarray(arr[::-1].copy(), "RGBA")
                w = max(1, int(round(im.width * height / im.height)))
                im = im.resize((w, max(1, int(round(height)))), Image.LANCZOS)
                image.alpha_composite(im, (int(cx - w / 2), int(image.height - floor_y - im.height)))

        def icon(key, cx, cy, sc, bg):
            for tris, col in C.icon_tris(key, cx, cy, sc, bg):
                fill(tris, col)

        def head(race_id, x0, y0, x1, y1, sc, alpha=1.0):
            calls.append(("head", race_id, round(min(x1 - x0, y1 - y0), 1)))
            arr = T.heads().get(race_id)
            if image is not None and arr is not None:
                from PIL import Image
                side = int(min(x1 - x0, y1 - y0))
                im = Image.fromarray(arr[::-1].copy(), "RGBA").resize((side, side), Image.LANCZOS)
                image.alpha_composite(im, (int((x0 + x1) / 2 - side / 2), int(image.height - (y0 + y1) / 2 - side / 2)))

        dpad._fill, dpad._text, T.draw_figure, C.draw_icon, T.draw_head = fill, text, figure, icon, head
        C.text_width = lambda msg, size: len(msg) * size * 0.55
        return self

    def __exit__(self, *exc):
        dpad._fill, dpad._text, T.draw_figure, C.text_width, C.draw_icon, T.draw_head = self.saved


def _cockpit(oid, order, mw, name=None):
    me = bpy.data.meshes.new(oid)
    me.from_pydata([(-1, 0, -1), (1, 0, -1), (1, 1.2, 3), (-1, 1.2, 3)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new(name or oid, me)
    o["ObjectID"] = "^" + oid
    o["order"] = order
    bpy.context.scene.collection.objects.link(o)
    o.matrix_world = mw
    return o


def _select(obj):
    for o in bpy.context.scene.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


UP = Matrix.Rotation(math.pi / 2, 4, 'X')


@unittest.skipIf(zk is None, "add-on not importable")
class PilotCard(unittest.TestCase):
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
        self.tmp = tempfile.mkdtemp()
        self._dir = S.library_dir
        S.library_dir = lambda: os.path.join(self.tmp, "assets")
        self.ctx = bpy.context
        self.s = S.settings_of(self.ctx)
        T._tray.__init__()
        T._card.__init__()
        self._box = T.card_anchor
        T.card_anchor = lambda context, cockpit: (470.0, 330.0, 470.0, 330.0, 470.0, 330.0)
        self.a = _cockpit("B_COK_A", 1, Matrix.Translation((0, 0, 0)) @ UP)
        self.e = _cockpit("B_COK_E", 5, Matrix.Translation((30, 0, 0)) @ UP)
        bpy.context.view_layer.update()

    def tearDown(self):
        S.library_dir = self._dir
        T.card_anchor = self._box
        core._open.clear()

    def _draw(self, info=None, image=None, bounds=(0, 0, 1200, 700), sc=1.0):
        info = info or T.card_info(self.ctx)
        with Stubs(image) as st:
            T._card.region = 4242
            rect = T.draw_card(self.ctx, info, bounds, sc)
        self.sizes = st.sizes
        return rect, st.calls

    def test_card_text_is_bigger(self):
        """User, 2026-12-01 (0.12.13 feedback): card text too small (0.12.14: 12-14 px, was 9-10.5)."""
        _select(self.a)
        S.seat_pilot(self.ctx, "GEK")
        self._draw()
        self.assertTrue(self.sizes and min(self.sizes) >= 12, self.sizes)
        self.assertGreaterEqual(T.CFOOT, 28.0)

    # --- which card, when ----------------------------------------------------
    def test_card_states(self):
        self.assertIsNone(T.card_info(self.ctx))                 # nothing selected
        _select(self.e)
        self.assertIsNone(T.card_info(self.ctx))                 # not the first cockpit: no card
        _select(self.a)
        info = T.card_info(self.ctx)
        self.assertEqual((info["state"], info["first"]), ('EMPTY', self.a))
        fig = S.seat_pilot(self.ctx, "GEK")
        self.assertEqual(T.card_info(self.ctx)["state"], 'SEATED')   # the pilot is selected
        self.assertEqual(T.card_info(self.ctx)["race"], "GEK")
        _select(fig.parent)
        self.assertEqual(T.card_info(self.ctx)["state"], 'SEATED')   # the rig
        _select(self.a)
        self.assertEqual(T.card_info(self.ctx)["state"], 'SEATED')   # the cockpit
        # the first cockpit changes: the pilot's card says so, the new first cockpit's card too
        self.e["order"] = 0
        T.forget_first()
        _select(fig)
        info = T.card_info(self.ctx)
        self.assertEqual((info["state"], info["cockpit"], info["first"]), ('STALE', self.a, self.e))
        _select(self.e)
        self.assertEqual(T.card_info(self.ctx)["state"], 'STALE')

    def test_bad_scale(self):
        self.a.scale = (1, 2, 1)
        bpy.context.view_layer.update()
        _select(self.a)
        self.assertEqual(T.card_info(self.ctx)["state"], 'BADSCALE')

    def test_first_cockpit_cache_walks_only_on_change(self):
        _select(self.a)
        calls = []
        real = S.first_cockpit
        S.first_cockpit = lambda scene: calls.append(1) or real(scene)
        try:
            T.forget_first()
            for _ in range(20):
                T.card_info(self.ctx)
            self.assertEqual(len(calls), 1)
            _select(self.e)
            T.card_info(self.ctx)
            self.assertEqual(len(calls), 2)
        finally:
            S.first_cockpit = real

    # --- drawing and hits --------------------------------------------------------
    def test_card_layout_and_hits(self):
        _select(self.a)
        rect, calls = self._draw()
        x, y, x1, y1 = rect
        self.assertAlmostEqual(x, 470 + 60)                      # right of the seat, centered on it (0.12.13)
        self.assertAlmostEqual((y + y1) / 2, 330)
        heads = [c for c in calls if c[0] == "head"]
        self.assertEqual([c[1] for c in heads], [r[0] for r in S.RACES])
        self.assertTrue(all(c[2] >= 46 for c in heads))              # 46 px heads at UI scale 1 (50 px chips)
        self.assertIn(("text", "Click a race to seat it in B_COK_A"), calls)
        sc = 1.0
        for i, race in enumerate(S.RACES):
            mx = x + (T.chip_x(i) + T.CHIP_W / 2) * sc
            self.assertEqual(T._card.hit(mx, y + (T.CFOOT + 20) * sc), ('CARD', 'CHIP', race[0]))
        self.assertEqual(T._card.hit(x + 5, y + 5), ('CARD', 'BODY'))
        self.assertIsNone(T._card.hit(x - 5, y + 5))
        # with a pilot: eye and Remove in the footer
        S.seat_pilot(self.ctx, "KORVAX")
        rect, calls = self._draw()
        self.assertIn(("text", "Korvax in B_COK_A · first cockpit"), calls)
        keys = {k[1] for k, *_ in T._card.buttons(T._card.info)}
        self.assertEqual(keys, {'EYE', 'REMOVE'})
        for key, p0, p1, _l in T._card.buttons(T._card.info):
            self.assertEqual(T._card.hit(rect[0] + (p0 + p1) / 2, rect[1] + 11), key)

    def test_card_left_of_cockpit_near_the_right_edge(self):
        _select(self.a)
        rect, _ = self._draw(bounds=(0, 0, 700, 700))
        self.assertAlmostEqual(rect[2], 470 - 60)

    def test_hover_text(self):
        _select(self.a)
        info = T.card_info(self.ctx)
        self.assertEqual(T.card_text(info, ('CARD', 'CHIP', 'GEK'))[0], "Click: seat Gek in B_COK_A")
        S.seat_pilot(self.ctx, "GEK")
        info = T.card_info(self.ctx)
        self.assertEqual(T.card_text(info, ('CARD', 'CHIP', 'VYKEEN'))[0], "Click: swap the pilot to Vy'keen")
        self.assertEqual(T.card_text(info, ('CARD', 'EYE'))[0], "Hide the pilot")
        self.assertEqual(T.card_text(info, ('CARD', 'REMOVE'))[0], "Remove the pilot and its empty")

    # --- actions ---------------------------------------------------------------------
    def test_card_actions(self):
        _select(self.a)
        T.card_action(self.ctx, ('CARD', 'CHIP', 'GEK'))
        figs = [o for o in bpy.data.objects if S.PILOT_TAG in o]
        self.assertEqual(len(figs), 1)
        self.assertEqual(self.s.race, 'GEK')
        T.card_action(self.ctx, ('CARD', 'CHIP', 'AUTOPHAGE'))       # swaps, still one
        figs = [o for o in bpy.data.objects if S.PILOT_TAG in o]
        self.assertEqual((len(figs), figs[0][S.TAG]), (1, "AUTOPHAGE_SEATED"))
        T.card_action(self.ctx, ('CARD', 'EYE'))
        self.assertTrue(figs[0].hide_get())
        self.assertEqual(self.ctx.active_object, self.a)                # card stays up
        self.assertEqual(T.card_info(self.ctx)["state"], 'SEATED')
        T.card_action(self.ctx, ('CARD', 'EYE'))
        self.assertFalse(figs[0].hide_get())
        T.card_action(self.ctx, ('CARD', 'REMOVE'))
        self.assertEqual([o for o in bpy.data.objects if S.PILOT_TAG in o], [])
        self.assertEqual(self.ctx.active_object, self.a)
        self.assertEqual(T.card_info(self.ctx)["state"], 'EMPTY')

    def test_move_pilot(self):
        _select(self.a)
        T.card_action(self.ctx, ('CARD', 'CHIP', 'TRAVELLER'))
        self.e["order"] = 0
        T.forget_first()
        _select([o for o in bpy.data.objects if S.PILOT_TAG in o][0])
        info = T.card_info(self.ctx)
        self._draw(info)
        self.assertEqual({k[1] for k, *_ in T._card.buttons(info)}, {'EYE', 'REMOVE', 'MOVE'})
        T.card_action(self.ctx, ('CARD', 'MOVE'))
        fig = [o for o in bpy.data.objects if S.PILOT_TAG in o][0]
        self.assertEqual(fig.parent.get(S.RIG_COCKPIT), self.e)
        self.assertEqual(fig[S.TAG], "TRAVELLER_SEATED")
        self.assertIsNone(self.a.parent)

    def test_hide_operator_and_figure_name_lookup(self):
        fig = S.seat_pilot(self.ctx, "GEK")
        rig = S.rig_quick(self.ctx.scene)
        self.assertEqual(S.pilot_figure(self.ctx.scene, rig), fig)
        S.swap_references([fig], "KORVAX", S.SEATED)
        self.assertEqual(S.pilot_figure(self.ctx.scene, rig), fig)   # renamed: the rig follows
        self.assertEqual(bpy.ops.object.zk_chefs_pilot_hide(), {'FINISHED'})
        self.assertTrue(fig.hide_get())
        S.remove_pilot(self.ctx.scene)
        self.assertEqual(bpy.ops.object.zk_chefs_pilot_hide(), {'CANCELLED'})

    def test_ghost_matrix_matches_the_pilot(self):
        c = _cockpit("B_COK_D", 0, Matrix.LocRotScale((3, -2, 1), Euler((1.4, 0.2, 0.7)), (1.7, 1.7, 1.7)))
        bpy.context.view_layer.update()
        fig = S.seat_pilot(self.ctx, "VYKEEN")
        bpy.context.view_layer.update()
        base = S.shared_mesh("VYKEEN", S.SEATED)
        W = S.pilot_world(c, "VYKEEN")
        for i in range(0, len(base.vertices), 400):
            a = fig.matrix_world @ fig.data.vertices[i].co
            b = W @ base.vertices[i].co
            self.assertLess((a - b).length, 1e-4)

    # --- the tray operator: card clicks and seated drags ------------------------------
    def _op(self):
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
                self.reports.append((kind, msg))
        T._area["region"] = 4242
        with Stubs():
            T._tray.draw(self.s, (0, 0, 1200, 700), 1.0, [], (), None)
        return Ctx(), Op()

    @staticmethod
    def _ev(kind, value, x, y, shift=False):
        class E:
            pass
        e = E()
        e.type, e.value, e.mouse_region_x, e.mouse_region_y, e.shift = kind, value, x, y, shift
        return e

    def test_operator_click_on_card(self):
        ctx, op = self._op()
        O = T.ZK_OT_chefs_tray
        _select(self.a)
        rect, _ = self._draw()
        i = [r[0] for r in S.RACES].index('KORVAX')
        mx, my = rect[0] + T.chip_x(i) + T.CHIP_W / 2, rect[1] + T.CFOOT + 20
        self.assertEqual(O.invoke(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', mx, my)), {'PASS_THROUGH'})
        self.assertEqual(T._card.hover, ('CARD', 'CHIP', 'KORVAX'))
        self.assertEqual(O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', mx, my)), {'RUNNING_MODAL'})
        self.assertEqual(O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', mx, my)), {'FINISHED'})
        figs = [o for o in bpy.data.objects if S.PILOT_TAG in o]
        self.assertEqual(len(figs), 1)
        self.assertEqual(figs[0][S.TAG], "KORVAX_SEATED")
        # a press on the card body is swallowed and does nothing
        O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', rect[0] + 3, rect[3] - 3))
        self.assertEqual(O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', rect[0] + 3, rect[3] - 3)), {'FINISHED'})
        self.assertEqual(len([o for o in bpy.data.objects if S.PILOT_TAG in o]), 1)

    def _drag(self, ctx, op, race, onto):
        O = T.ZK_OT_chefs_tray
        x, y, sc = T._tray.last
        i = [r[0] for r in S.RACES].index(race)
        mx, my = x + (T.tile_x(i) + T.TILE_W / 2) * sc, y + 50 * sc
        real = T.drop_point

        def fake(context, px, py):
            T._hit["obj"] = onto
            return Vector((5, 5, 0)), 0.0
        T.drop_point = fake
        try:
            O.invoke(op, ctx, self._ev('LEFTMOUSE', 'PRESS', mx, my))
            O.modal(op, ctx, self._ev('MOUSEMOVE', 'NOTHING', mx, my + 300))
            target = T._tray.target
            res = O.modal(op, ctx, self._ev('LEFTMOUSE', 'RELEASE', mx, my + 300))
        finally:
            T.drop_point = real
        return target, res

    def test_drag_seated_onto_first_cockpit_seats_it(self):
        ctx, op = self._op()
        self.s.pose = S.SEATED
        target, res = self._drag(ctx, op, 'GEK', self.a)
        self.assertEqual(target, ('SEAT', self.a))
        self.assertEqual(res, {'FINISHED'})
        figs = [o for o in bpy.data.objects if S.PILOT_TAG in o]
        self.assertEqual(len(figs), 1)
        self.assertEqual(figs[0].parent.get(S.RIG_COCKPIT), self.a)
        self.assertEqual([o for o in S.references(self.ctx.scene) if S.PILOT_TAG not in o], [])   # no loose figure
        self.assertIsNone(T._tray.target)

    def test_drag_onto_another_cockpit_refused(self):
        ctx, op = self._op()
        self.s.pose = S.SEATED
        target, res = self._drag(ctx, op, 'GEK', self.e)
        self.assertEqual(target, ('NOTFIRST', self.e, self.a))
        self.assertEqual(res, {'CANCELLED'})
        self.assertEqual(S.references(self.ctx.scene), [])
        self.assertIn("Only the first cockpit gets a pilot (B_COK_A)", op.reports[-1][1])

    def test_standing_drag_onto_cockpit_just_places(self):
        ctx, op = self._op()
        self.s.pose = S.STANDING
        target, res = self._drag(ctx, op, 'GEK', self.a)
        self.assertIsNone(target)
        self.assertEqual(res, {'FINISHED'})
        refs = S.references(self.ctx.scene)
        self.assertEqual(len(refs), 1)
        self.assertNotIn(S.PILOT_TAG, refs[0])

    def test_surface_hit_returns_the_object(self):
        floor = bpy.data.meshes.new("f")
        floor.from_pydata([(-5, 55, 0), (5, 55, 0), (5, 65, 0), (-5, 65, 0)], [], [(0, 1, 2, 3)])
        fo = bpy.data.objects.new("Floor", floor)
        self.ctx.scene.collection.objects.link(fo)
        bpy.context.view_layer.update()
        loc, obj = T.surface_hit(self.ctx.scene, self.ctx.evaluated_depsgraph_get(), Vector((0, 60, 5)), Vector((0, 0, -1)))
        self.assertEqual(obj, fo)
        self.assertAlmostEqual(loc.z, 0.0, places=4)
        self.assertEqual(T.surface_under(self.ctx.scene, self.ctx.evaluated_depsgraph_get(),
                                         Vector((0, 60, 5)), Vector((0, 0, -1))), loc)

    def test_no_new_handlers(self):
        h = bpy.app.handlers
        before = {n: len(getattr(h, n)) for n in ("depsgraph_update_post", "load_post", "undo_post", "save_pre")}
        S.seat_pilot(self.ctx, "GEK")
        _select(self.a)
        self._draw()
        T.card_action(self.ctx, ('CARD', 'EYE'))
        after = {n: len(getattr(h, n)) for n in before}
        self.assertEqual(before, after)

    def test_picture(self):
        """A PIL picture of the card (ZK_PICTURES=<folder> keeps it)."""
        from PIL import Image
        out = os.environ.get("ZK_PICTURES") or self.tmp
        S.seat_pilot(self.ctx, "GEK")
        T._card.hover = ('CARD', 'CHIP', 'KORVAX')
        img = Image.new("RGBA", (1100, 560), (58, 58, 60, 255))
        self._draw(image=img, sc=2.0, bounds=(0, 0, 1100, 560))
        img.save(os.path.join(out, "sous_chefs_pilot_card.png"))
        self.assertGreater(len(set(img.get_flattened_data())), 50)




@unittest.skipIf(zk is None, "add-on not importable")
class PilotRound2(unittest.TestCase):
    """User, 2026-12-01 (on 0.12.11): Pilot Rig empty type in the preferences (Plain Axes default), pilots carry
    the backpack and extras, the drag snaps to the seat, head chips, new figures face a selected object's Y."""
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
        self.a = _cockpit("B_COK_A", 1, Matrix.Translation((0, 0, 0)) @ UP)
        bpy.context.view_layer.update()

    def tearDown(self):
        S.library_dir = self._dir
        S.forget_figures()

    def test_empty_type_preference(self):
        self.assertEqual(S.pilot_empty_type(), 'PLAIN_AXES')
        fig = S.seat_pilot(self.ctx, "GEK")
        self.assertEqual(fig.parent.empty_display_type, 'PLAIN_AXES')
        import ziggys_kitchen as Z
        self.assertIn("chefs_pilot_empty", Z.KEPT_PREFS)
        self.assertEqual(S.apply_empty_type('CUBE'), 1)
        self.assertEqual(fig.parent.empty_display_type, 'CUBE')
        self.assertEqual({e[0] for e in S.EMPTY_TYPES} >= {'PLAIN_AXES', 'ARROWS', 'CUBE', 'SPHERE'}, True)

    def test_pilot_carries_backpack_and_extras(self):
        ex = S.load_pilot_extras()
        for race in S.RACES:
            self.assertIn(f"{race[0]}_SEATED_v", ex)
        for rid in ("ANOMALY", "AUTOPHAGE", "ARMOURED"):
            base = S.shared_mesh(rid, S.SEATED)
            m = S.pilot_mesh(rid)
            plain = len(S.load_figures()[f"{rid}_SEATED_f"])
            self.assertGreater(len(m.polygons), plain + 2000)             # the figure itself carries the extras now
            self.assertEqual(len(m.polygons), len(base.polygons))
            names = [mat.name for mat in m.materials]
            self.assertTrue(any("backpack" in n.lower() for n in names), names)
            self.assertIs(S.pilot_mesh(rid), m)                       # built once
        auto = [mat.name.lower() for mat in S.pilot_mesh("AUTOPHAGE").materials]       # hood ring + skirt have game textures
        self.assertTrue(any("robotgreeblepom" in n for n in auto), auto)
        self.assertTrue(any("clothtileablepadding" in n for n in auto), auto)
        self.assertNotIn("zk chef pilot extras", auto)
        folder = S.ensure_textures()
        self.assertTrue(os.path.isfile(os.path.join(folder, "backpack_1_base.webp")))
        img = next(n.image for mat in S.pilot_mesh("ANOMALY").materials if "backpack" in mat.name.lower()
                   for n in mat.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image.colorspace_settings.name != 'Non-Color')
        self.assertEqual(tuple(img.size), (1024, 1024))
        # the backpack sits behind the seated figure (the figure faces +Y): its middle has lower y
        import numpy as np
        v = ex["ANOMALY_SEATED_v"]
        fig = S.load_figures()["ANOMALY_SEATED_v"]
        self.assertLess(v[:, 1].mean(), fig[:, 1].mean())
        self.assertGreater(v[:, 2].min(), 0.4)                        # on the back, not on the floor

    def test_card_hangs_off_the_seat_not_the_cockpit(self):
        """User, 2026-12-01 (B_COK_E): the card was far from the seat and anchored to the origin; now it sits beside the
        seat point, centered on it, with the leader running from the seat."""
        from mathutils import Vector
        real = T.seat_screen
        T.seat_screen = lambda context, cockpit: Vector((500, 300))
        try:
            box = T.card_anchor(self.ctx, self.a)
            self.assertEqual(tuple(box), (500, 300, 500, 300, 500, 300))
            for sc in (1.0, 2.0):
                x, y = T.card_origin(box, (0, 0, 1600, 900), sc)
                self.assertAlmostEqual(x, 500 + 60 * sc)               # just right of the seat
                self.assertAlmostEqual(y + T.CH * sc / 2, 300)         # seat at the card's middle
            # no room on the right: it goes to the left of the seat, still beside it
            x, y = T.card_origin((1500, 300, 1500, 300), (0, 0, 1600, 900), 1.0)
            self.assertAlmostEqual(x + T.CW, 1500 - 60)
            T.seat_screen = lambda context, cockpit: None             # seat behind the view: no card
            self.assertIsNone(T.card_anchor(self.ctx, self.a))
        finally:
            T.seat_screen = real

    def test_chips_are_25_percent_bigger(self):
        self.assertEqual(T.CHIP_W, 50.0)                               # was 40
        self.assertEqual(T.CCHIPS, 62.5)                               # was 50
        self.assertEqual(T.CW, 2 * T.CHIP_X0 + 7 * 50 + 6 * T.CHIP_GAP)

    def test_every_figure_carries_the_backpack(self):
        """User, 2026-12-01: rebuild all characters with backpacks (0.12.12): all 14 figures, not only pilots."""
        ex = S.load_pilot_extras()
        plain = S.load_figures()
        for race in S.RACES:
            for pose in (S.SEATED, S.STANDING):
                rid = race[0]
                self.assertIn(f"{rid}_{pose}_v", ex, f"{rid} {pose}")
                m = S.shared_mesh(rid, pose)
                n_plain = len(plain[f"{rid}_{pose}_f"])
                n_extra = len(ex[f"{rid}_{pose}_f"])
                self.assertEqual(len(m.polygons), n_plain + n_extra, f"{rid} {pose}")
                self.assertEqual(m["zk_data"], S.DATA_VERSION)
                names = [mat.name.lower() for mat in m.materials]
                self.assertTrue(any("backpack" in n for n in names) or rid == "AUTOPHAGE", (rid, names))
                # the extras stay inside the figure's height and behind it
                v = ex[f"{rid}_{pose}_v"]
                self.assertLess(v[:, 2].max(), plain[f"{rid}_{pose}_v"][:, 2].max() + 0.08)      # Vy'keen's pack is 5 cm above the head
                self.assertGreater(v[:, 2].min(), 0.3)
                self.assertLess(v[:, 1].mean(), plain[f"{rid}_{pose}_v"][:, 1].mean())

    def test_old_figures_upgrade_in_place_to_the_backpack(self):
        rid = "KORVAX"
        o = S.add_reference(self.ctx, rid, S.STANDING)
        mesh = o.data
        mesh["zk_data"] = 2                                           # a 0.12.11 figure without the backpack
        n_old = len(mesh.polygons)
        S.shared_mesh(rid, S.STANDING)
        self.assertEqual(o.data["zk_data"], S.DATA_VERSION)
        self.assertEqual(o.data.name, S.mesh_name(rid, S.STANDING))
        self.assertEqual(len([m for m in bpy.data.meshes if m.name.startswith(S.mesh_name(rid, S.STANDING))]), 1)

    def test_old_pilot_mesh_upgraded_in_place(self):
        fig = S.seat_pilot(self.ctx, "KORVAX")
        mesh = fig.data
        mesh["zk_pilot_of"] = "old"                                    # a 0.12.11 pilot
        S.pilot_mesh("KORVAX")
        self.assertTrue(fig.data["zk_pilot_of"].endswith(":x2"))       # the figure switched to the new mesh
        self.assertEqual(len([m for m in bpy.data.meshes if m.name.startswith(S.mesh_name("KORVAX", S.SEATED) + " Pilot")]), 1)

    def test_drag_snaps_near_the_seat_any_pose(self):
        T._tray.drag_first = self.a
        T._tray.last = (0, 0, 1.0)
        real = T.seat_screen
        T.seat_screen = lambda context, cockpit: Vector((500, 300))
        try:
            self.assertEqual(T.drag_target(self.ctx, None, S.STANDING, 530, 320), ('SEAT', self.a))
            self.assertIsNone(T.drag_target(self.ctx, None, S.STANDING, 700, 320))
            # a child mesh of the cockpit (an HD model) counts as the cockpit
            hd = bpy.data.objects.new("hd", bpy.data.meshes.new("hd"))
            self.ctx.scene.collection.objects.link(hd)
            hd.parent = self.a
            self.assertEqual(T.drag_target(self.ctx, hd, S.SEATED, 900, 900), ('SEAT', self.a))
            self.assertIsNone(T.drag_target(self.ctx, hd, S.STANDING, 900, 900))
        finally:
            T.seat_screen = real
            T._tray.__init__()

    def test_heads_file(self):
        import hashlib
        import numpy as np
        addon = os.path.dirname(S.__file__)
        path = os.path.join(addon, T.HEADS_FILE)
        with np.load(path) as z:
            stamp = str(z["source"])
            for race in S.RACES:
                a = z[race[0]]
                self.assertEqual(a.shape, (128, 128, 4))
                self.assertGreater((a[:, :, 3] > 0).mean(), 0.15)
        md5 = lambda p: hashlib.md5(open(p, "rb").read()).hexdigest()[:8]
        self.assertEqual(stamp, ":".join(md5(os.path.join(addon, f)) for f in (S.FIGURES_FILE, S.TEXTURE_ARCHIVE, S.PILOT_EXTRAS_FILE)))
        self.assertEqual(set(T.heads()), {r[0] for r in S.RACES})

    def test_facing_selected_object_then_viewer(self):
        import math as m
        ob = bpy.data.objects.new("dir", None)
        self.ctx.scene.collection.objects.link(ob)
        ob.rotation_euler = (0, 0, m.radians(30))
        bpy.context.view_layer.update()
        _select(ob)
        yaw = T.facing_yaw(self.ctx)
        self.assertAlmostEqual(yaw, m.radians(30), places=5)          # figure +Y = the object's Y
        # a Base Builder part (Y up): its Z (forward) decides
        _select(self.a)                                               # Rx(90): Y -> world Z, Z -> world -Y
        yaw = T.facing_yaw(self.ctx)
        front = Vector((-m.sin(yaw), m.cos(yaw), 0))
        self.assertAlmostEqual(front.y, -1.0, places=5)
        # nothing selected, no view: 0; with a view: toward the viewer
        for o in self.ctx.scene.objects:
            o.select_set(False)

        class RV:
            view_rotation = __import__("mathutils").Quaternion((1, 0, 0), m.radians(90))

        class Ctx:
            active_object = None
            selected_objects = []
            region_data = RV()
        yaw = T.facing_yaw(Ctx())
        self.assertAlmostEqual(-m.sin(yaw) * 0 + m.cos(yaw), -1.0, places=5)

    def test_click_add_faces_selection(self):
        import math as m
        ob = bpy.data.objects.new("dir", None)
        self.ctx.scene.collection.objects.link(ob)
        ob.rotation_euler = (0, 0, m.radians(-45))
        bpy.context.view_layer.update()
        _select(ob)
        what, objs = T.click_figure(self.ctx, 'GEK', add=True)
        self.assertEqual(what, 'ADD')
        self.assertAlmostEqual(objs[0].rotation_euler.z, m.radians(-45), places=5)

    def test_head_card_picture(self):
        from PIL import Image
        out = os.environ.get("ZK_PICTURES") or self.tmp
        T._card.__init__()
        T._card.region = 4242
        real = T.card_anchor
        T.card_anchor = lambda context, cockpit: (170.0, 330.0, 170.0, 330.0, 170.0, 330.0)
        _select(self.a)
        S.seat_pilot(self.ctx, "GEK")
        img = Image.new("RGBA", (1100, 500), (58, 58, 60, 255))
        try:
            with Stubs(img):
                T.draw_card(self.ctx, T.card_info(self.ctx), (0, 0, 1100, 500), 2.0)
        finally:
            T.card_anchor = real
        img.save(os.path.join(out, "sous_chefs_pilot_card_heads.png"))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
