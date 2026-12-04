"""The Broom (broom.py): room planning, building, Sweep Again, the two-storey warning.

Needs bpy (pip install bpy==5.3.*). ZK_ADDON=<folder> tests another copy of the add-on.
Parts are fake meshes with an ObjectID, built in the game's local frame (Y up) like the
Base Builder's: floors centred on their origin, walls standing on theirs.
"""
import importlib
import math
import os
import sys
import unittest
from pathlib import Path

try:
    import bpy
    from mathutils import Matrix, Vector
except Exception:  # pragma: no cover
    bpy = None

ADDON = Path(os.environ.get("ZK_ADDON", Path(__file__).resolve().parent.parent / "ziggys_kitchen"))
GRID = 5.3379
ROOM = "Broom Room"


def _box_mesh(name, lo, hi):
    me = bpy.data.meshes.new(name)
    xs, ys, zs = (lo[0], hi[0]), (lo[1], hi[1]), (lo[2], hi[2])
    verts = [(x, y, z) for x in xs for y in ys for z in zs]
    faces = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    me.from_pydata(verts, [], faces)
    return me


def make_part(pid, kind="floor", where=(1000, 1000, 0)):
    """A placed part: matrix_world = Rx(90) @ game matrix, like the Base Builder's."""
    if kind == "tri":
        side = GRID if not pid.endswith("_Q") else GRID / 2
        r = side / math.sqrt(3)
        me = bpy.data.meshes.new(pid)
        vs = [(r * math.cos(math.radians(a)), y, r * math.sin(math.radians(a))) for y in (-0.15, 0.15)
              for a in (60, 180, 300)]
        me.from_pydata(vs, [], [(0, 1, 2), (3, 5, 4)])
        obj = bpy.data.objects.new(pid, me)
        obj["ObjectID"] = "^" + pid
        bpy.context.scene.collection.objects.link(obj)
        obj.matrix_world = Matrix.Translation(where) @ Matrix.Rotation(math.radians(90), 4, 'X')
        return obj
    if kind == "floor":
        h = GRID / 2 if not pid.endswith("_Q") else GRID / 4
        lo, hi = (-h, -0.15, -h), (h, 0.15, h)
    elif kind == "wall":
        h = GRID / 2 if not pid.endswith("_H") else GRID / 4
        lo, hi = (-h, 0.0, -0.2), (h, 3.33, 0.2)
    else:
        lo, hi = (-0.3, 0.0, -0.3), (0.3, 1.0, 0.3)
    obj = bpy.data.objects.new(pid, _box_mesh(pid, lo, hi))
    obj["ObjectID"] = "^" + pid
    obj["UserData"] = 7
    bpy.context.scene.collection.objects.link(obj)
    obj.matrix_world = Matrix.Translation(where) @ Matrix.Rotation(math.radians(90), 4, 'X')
    return obj


class _Stub:
    """Stand-in for a UI layout: every call returns another stub."""
    def __getattr__(self, name):
        return _Stub()

    def __call__(self, *a, **k):
        return _Stub()

    def __iter__(self):                  # layout.panel() returns (header, body)
        return iter((_Stub(), _Stub()))

    def __setattr__(self, name, value):
        pass


@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")
class BroomRoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ADDON.parent))
        cls.zk = importlib.import_module(ADDON.name)
        cls.zk.register()
        cls.br = importlib.import_module(ADDON.name + ".broom")

    @classmethod
    def tearDownClass(cls):
        cls.zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_homefile(use_empty=True)
        self.s = bpy.context.scene.ziggys_kitchen.broom
        bpy.context.scene.cursor.location = (0, 0, 0)
        bpy.context.scene.cursor.rotation_euler = (0, 0, 0)

    def plan(self):
        return self.br.make_plan(self.s, self.br.cursor_anchor(bpy.context), bpy.context.scene)

    def roles(self, places):
        out = {}
        for p in places:
            out[p.role] = out.get(p.role, 0) + 1
        return out

    # ------------------------------------------------------------- planning
    def test_family_fills_slots(self):
        self.s.family = 'W'
        self.assertEqual((self.s.floor_part, self.s.wall_part, self.s.window_part, self.s.door_part),
                         ("W_FLOOR", "W_WALL", "W_WALL_WINDOW", "W_DOOR"))
        self.assertEqual((self.s.small_floor_part, self.s.tri_part, self.s.small_tri_part, self.s.half_wall_part,
                          self.s.half_door_part), ("W_FLOOR_Q", "W_TRIFLOOR", "W_TRIFLOOR_Q", "W_WALL_H", "W_DOOR_H"))
        self.s.family = 'CUBE'
        self.assertEqual((self.s.floor_part, self.s.wall_part, self.s.tri_part), ("CUBEFLOOR", "CUBEWALL", ""))

    def test_rect_room(self):
        self.s.family = 'C'
        self.s.size_x, self.s.size_y = 3, 3
        places, info = self.plan()
        r = self.roles(places)
        self.assertEqual(r.get('floor'), 9)
        self.assertEqual(r.get('ceiling'), 9)
        self.assertEqual(r.get('wall'), 12)
        self.assertNotIn('door', r)                    # doors are painted, none by default
        self.assertAlmostEqual(info["pitch"], GRID, 3)
        self.assertAlmostEqual(info["storey"], 3.33, 3)
        self.assertEqual(info["tall"], [])
        self.assertEqual(len(info["corners"]), 4)

    def test_two_storey_warning(self):
        self.s.family = 'M'
        self.s.storeys, self.s.floors_between = 2, False
        self.assertEqual(self.plan()[1]["tall"], [])          # exactly two storeys: allowed
        self.s.storeys = 3
        tall = self.plan()[1]["tall"]
        self.assertEqual(len(tall), 1)
        self.assertAlmostEqual(tall[0][2], 9.99, 2)
        self.s.floors_between = True
        self.assertEqual(self.plan()[1]["tall"], [])
        # bigger pieces: two cuboid storeys are 8 m, over the limit
        self.s.family = 'CUBE'
        self.s.storeys, self.s.floors_between = 2, False
        self.assertAlmostEqual(self.plan()[1]["tall"][0][2], 8.0, 2)
        # no ceiling: open to the sky, not a tall room
        self.s.family = 'M'
        self.s.storeys, self.s.ceiling = 3, False
        self.assertEqual(self.plan()[1]["tall"], [])
        self.assertTrue(self.br.open_top(self.s))

    def test_round_follows_the_curve(self):
        self.s.ring_scale = 1.0          # 0.11.13: Ring Scale defaults to 1.2; these check the plain ring
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 6
        self.s.ceiling = False
        places, info = self.plan()
        r = GRID * 3
        c = Vector((0.0, 0.0))                       # centred on the cursor
        walls = [p for p in places if p.role == 'wall']
        self.assertTrue(walls)
        self.assertTrue(all(p.pid == "C_WALL_H" for p in walls))       # half walls on the curve
        for p in walls:                                               # wall centres on chords of the circle
            x, z = p.game.translation.x, p.game.translation.z
            self.assertAlmostEqual((Vector((x, -z)) - c).length, r, delta=0.2)
        n = len(walls)
        chord = 2 * r * math.sin(math.pi / n)
        self.assertLessEqual(chord, GRID / 2 + 1e-6)                  # pieces never leave gaps...
        self.assertGreater(2 * r * math.sin(math.pi / (n - 1)), GRID / 2)   # ...and one fewer would
        pids = {p.pid for p in places}
        self.assertTrue({"C_FLOOR", "C_TRIFLOOR_Q"} <= pids)
        self.assertLess(info["gap"], 0.01 * info["area"])            # the floor is (almost) closed
        # triangles along the wall have a corner on the circle
        on = 0
        for p in places:
            if p.pid == "C_TRIFLOOR_Q":
                x, z = p.game.translation.x, p.game.translation.z
                t = p.game.to_euler().y
                for v in self.br.tri_vertices(x, -z, GRID / 2, math.degrees(t)):
                    if abs((Vector(v) - c).length - r) < 0.05:
                        on += 1
                        break
        self.assertGreaterEqual(on, n)
        # more overlap asked for: more pieces
        self.s.wall_overlap = 0.8
        self.assertGreater(len([p for p in self.plan()[0] if p.role == 'wall']), n)

    def test_patterns_and_fewest_parts(self):
        self.s.family = 'S'
        self.s.size_x, self.s.size_y = 4, 4
        self.s.ceiling = False
        for pat, n in (('BORDER', 12), ('INLAY', 4), ('CHECKER', 8), ('STRIPES', 8)):
            self.s.floor_pattern = pat
            self.assertEqual(self.roles(self.plan()[0]).get('accent'), n, pat)
        self.s.floor_pattern, self.s.mix = 'RANDOM', 0.0
        self.assertNotIn('accent', self.roles(self.plan()[0]))
        # Fewest Parts: 4x4 tiles become one 4x scaled tile; only One Part / Random patterns
        self.s.floor_pattern = 'CHECKER'
        self.s.fewest_parts = True
        self.assertEqual(self.s.floor_pattern, 'SOLID')
        self.s.walls = False
        places, info = self.plan()
        self.assertEqual(len(places), 1)
        self.assertAlmostEqual(places[0].game.to_scale().x, 4.0, 4)
        self.assertEqual(info["scaled"], 1)
        # the walking surface stays level (0.11.15: the real surface, not the box top)
        top = self.br.floor_surface(places[0].pid, bpy.context.scene, "top")
        self.assertAlmostEqual(places[0].game.translation.y, top - 4 * top, 4)
        self.s.keep_level = 'BOTTOM'
        self.assertAlmostEqual(self.plan()[0][0].game.translation.y, -0.15 + 4 * 0.15, 4)
        self.s.size_x, self.s.max_scale = 5, 2
        sizes = sorted(round(p.game.to_scale().x) for p in self.plan()[0])
        self.assertEqual(sizes, [1, 1, 1, 1, 2, 2, 2, 2])

    def test_wall_styles_and_painting(self):
        self.s.family = 'T'
        self.s.size_x, self.s.size_y = 4, 2
        self.s.storeys = 2
        self.s.wall_style = 'BAND'
        r = self.roles(self.plan()[0])
        self.assertEqual((r.get('wall'), r.get('window')), (12, 12))
        self.s.wall_style = 'SOLID'
        slots = self.plan()[1]["slots"]
        south = [sl for sl in slots if sl.turn == 0.0]
        self.assertEqual(len(south), 4)
        # two doors on the ground storey only, a window column, an opening
        self.s.paint_column = False
        self.br.paint_slot(self.s, self.br.slot_key(0, south[0]), 'DOOR')
        self.br.paint_slot(self.s, self.br.slot_key(0, south[3]), 'DOOR')
        self.br.paint_slot(self.s, self.br.slot_key(0, south[1]), 'WINDOW', column=True)
        self.br.paint_slot(self.s, self.br.slot_key(1, south[2]), 'OPEN')
        r = self.roles(self.plan()[0])
        self.assertEqual(r.get('door'), 2)
        self.assertEqual(r.get('window'), 2)
        self.assertEqual(r.get('wall'), 24 - 2 - 2 - 1)
        # clicking a painted slot again with the same role gives it back to the style
        self.br.paint_slot(self.s, self.br.slot_key(0, south[0]), 'DOOR')
        self.assertEqual(self.roles(self.plan()[0]).get('door'), 1)
        # no window part: windows fall back to walls
        self.s.window_part = ""
        self.assertNotIn('window', self.roles(self.plan()[0]))
        bpy.ops.object.zk_broom_clear_paint()
        self.assertEqual(len(self.s.painted), 0)

    def test_extras(self):
        self.s.family = 'W'
        self.s.size_x, self.s.size_y = 3, 3
        e = self.s.extras.add()
        e.part, e.role, e.every = "bld_light", 'CELLS', 2
        self.assertEqual(e.part, "BLD_LIGHT")
        self.assertEqual(self.roles(self.plan()[0]).get('extra'), 5)
        e.role, e.every = 'CORNERS', 1
        self.assertEqual(self.roles(self.plan()[0]).get('extra'), 4)
        e.role = 'WALLS'
        self.assertEqual(self.roles(self.plan()[0]).get('extra'), 12)

    def test_wall_faces_in(self):
        for shape in ('RECT', 'ROUND'):
            self.s.family = 'W'
            self.s.shape = shape
            self.s.size_x = self.s.size_y = self.s.diameter = 3
            places, _info = self.plan()
            anchor = self.br.cursor_anchor(bpy.context)
            centre = Vector((0, 0, 0))          # rooms are centred on the cursor
            for p in places:
                if p.role not in ('wall', 'door'):
                    continue
                m = self.br.world_matrix(anchor, p.game)
                inside = m.to_3x3() @ Vector((0, 0, -1))
                to_centre = centre - m.translation
                to_centre.z = 0
                self.assertGreater(inside.dot(to_centre), 0, (shape, p.key))
                self.assertAlmostEqual(m.translation.z, 0.0, 4)
                self.assertAlmostEqual((m.to_3x3() @ Vector((0, 1, 0))).z, 1.0, 4)   # stands up

    # ------------------------------------------------------------- building
    def _templates(self, code="W"):
        make_part(f"{code}_FLOOR", "floor")
        make_part(f"{code}_WALL", "wall")
        make_part(f"{code}_DOOR", "wall")

    def test_build_and_sweep_again(self):
        self._templates()
        self.s.family = 'W'
        self.s.size_x, self.s.size_y = 2, 3
        bpy.context.scene.cursor.location = (10, 20, 5)
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        empty = bpy.data.objects[self.s.room]
        coll = self.br.room_collection(empty)
        parts = [o for o in coll.objects if self.br.part_type(o)]
        self.assertEqual(len(parts), 6 + 6 + 10)
        floors = [o for o in parts if self.br.part_type(o) == "W_FLOOR"]
        for f in floors:
            lo, hi = self.br._world_box(f)
            self.assertLess(hi.z - lo.z, 0.5)                    # lying flat
            self.assertEqual(f["UserData"], 7)                   # custom props kept
        zs = sorted({round(f.matrix_world.translation.z, 3) for f in floors})
        self.assertEqual(zs, [5.0, 8.33])
        xs = sorted({round(f.matrix_world.translation.x, 3) for f in floors})
        self.assertEqual(xs, [round(10 - GRID / 2, 3), round(10 + GRID / 2, 3)])   # centred on the cursor
        walls = [o for o in parts if self.br.part_type(o) in ("W_WALL", "W_DOOR")]
        for w in walls:
            lo, hi = self.br._world_box(w)
            self.assertAlmostEqual(hi.z - lo.z, 3.33, 3)          # standing up
        # Sweep Again with a bigger room replaces the parts in place
        empty.location.x += 100
        self.s.size_x = 3
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        parts = [o for o in coll.objects if self.br.part_type(o)]
        self.assertEqual(len(parts), 9 + 9 + 12)
        self.assertGreater(min(o.matrix_world.translation.x for o in parts), 100)
        # Edit Room loads the saved settings back (painting too)
        self.br.paint_slot(self.s, "0|x", 'DOOR')
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        self.s.size_x = 7
        self.s.painted.clear()
        bpy.context.view_layer.objects.active = [o for o in coll.objects if self.br.part_type(o)][0]
        self.assertEqual(bpy.ops.object.zk_broom_edit_room(), {'FINISHED'})
        self.assertEqual(self.s.size_x, 3)
        self.assertEqual(len(self.s.painted), 1)
        self.assertEqual(self.s.room, empty.name)
        bpy.ops.object.zk_broom_new_room()
        self.assertEqual(self.s.room, "")
        # Delete Room removes parts, empty and collection
        bpy.ops.object.zk_broom_edit_room()
        n_coll = len(bpy.data.collections)
        self.assertEqual(bpy.ops.object.zk_broom_delete_room('EXEC_DEFAULT'), {'FINISHED'})
        self.assertEqual(len(bpy.data.collections), n_coll - 1)
        self.assertEqual([o for o in bpy.data.objects if ROOM in o.name], [])
        self.assertEqual(self.s.room, "")
        # Start Over: settings back to their defaults
        self.s.storeys, self.s.shape = 4, 'ROUND'
        self.s.extras.add()
        self.assertEqual(bpy.ops.object.zk_broom_reset('EXEC_DEFAULT'), {'FINISHED'})
        self.assertEqual((self.s.storeys, self.s.shape, self.s.family, self.s.floor_part, len(self.s.extras)),
                         (1, 'RECT', 'NONE', "", 0))

    def test_round_build_with_triangles(self):
        for pid, kind in (("C_FLOOR", "floor"), ("C_FLOOR_Q", "floor"), ("C_TRIFLOOR", "tri"),
                          ("C_TRIFLOOR_Q", "tri"), ("C_WALL_H", "wall")):
            make_part(pid, kind)
        self.s.family = 'C'
        self.s.shape, self.s.diameter = 'ROUND', 4
        self.s.ceiling = False
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        coll = self.br.room_collection(bpy.data.objects[self.s.room])
        tris = [o for o in coll.objects if self.br.part_type(o) == "C_TRIFLOOR_Q"]
        self.assertTrue(tris)
        for t in tris:
            lo, hi = self.br._world_box(t)
            self.assertLess(hi.z - lo.z, 0.5)                    # flat
            self.assertLess(t.matrix_world.translation.z, 0.045)  # at most a few centimetres of lift

    def test_missing_part_and_base_builder(self):
        self.s.family = 'F'
        self.s.size_x = self.s.size_y = 1
        self.s.walls = self.s.ceiling = False
        places, _ = self.plan()
        self.assertEqual(self.br.missing_parts(bpy.context, places), ["F_FLOOR"])
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'CANCELLED'})
        self.assertEqual(len(bpy.data.objects), 0)          # no empty room left behind

        made = []

        class FakeBuild(bpy.types.Operator):
            bl_idname = "object.list_build_operator"
            bl_label = "fake"
            part_id: bpy.props.StringProperty()

            def execute(self, context):
                o = make_part(self.part_id, "floor", (0, 0, 0))
                made.append(o)
                return {'FINISHED'}

        bpy.utils.register_class(FakeBuild)
        try:
            self.s.room = ""
            self.s.size_x = self.s.size_y = 2
            self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        finally:
            bpy.utils.unregister_class(FakeBuild)
        self.assertEqual(len(made), 1)        # one made, the rest are copies of it
        floors = [o for o in bpy.data.objects if self.br.part_type(o) == "F_FLOOR"]
        self.assertEqual(len(floors), 4)
        self.assertIn(made[0], floors)
        # Sweep Again without the Base Builder: the room's own parts are the only
        # examples, so one is kept and reused instead of being deleted first
        self.s.size_x = 3
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        floors = [o for o in bpy.data.objects if self.br.part_type(o) == "F_FLOOR"]
        self.assertEqual(len(floors), 6)
        self.s.size_x = self.s.size_y = 1
        self.assertEqual(bpy.ops.object.zk_broom_build(), {'FINISHED'})
        self.assertEqual(len([o for o in bpy.data.objects if self.br.part_type(o) == "F_FLOOR"]), 1)

    def test_outlines(self):
        self.s.family = 'C'
        self.s.shape = 'OUTLINE'
        # a grid-aligned mesh with a face: exact squares, full walls
        me = bpy.data.meshes.new("outline")
        h = GRID / 2
        me.from_pydata([(-h, -h, 0), (3 * GRID - h, -h, 0), (3 * GRID - h, 2 * GRID - h, 0), (-h, 2 * GRID - h, 0)],
                       [], [(0, 1, 2, 3)])
        ob = bpy.data.objects.new("outline", me)
        bpy.context.scene.collection.objects.link(ob)
        self.s.outline = ob
        places, info = self.plan()
        self.assertEqual(info["cells"], {(i, j) for i in range(3) for j in range(2)})
        self.assertEqual(len([p for p in places if p.pid == "C_WALL"]), 10)
        self.assertEqual(info["gap"], 0.0)
        # a bare edge loop (mesh circle without a face) and a Bezier circle both work
        bpy.ops.mesh.primitive_circle_add(radius=9, vertices=32, fill_type='NOTHING', location=(30, 0, 0))
        ring = bpy.context.active_object
        bpy.ops.curve.primitive_bezier_circle_add(radius=9, location=(0, 40, 0))
        bez = bpy.context.active_object
        for obj in (ring, bez):
            self.assertTrue(self.br._outline_poll(None, obj))
            self.s.outline = obj
            places, info = self.plan()
            self.assertGreater(info["area"], 0.9 * math.pi * 81 - 30)
            self.assertLess(info["gap"], 0.02 * info["area"])
            self.assertTrue(any(p.pid == "C_WALL_H" for p in places))

    def test_check_existing_tall_room(self):
        self._templates("M")
        self.s.family = 'M'
        self.s.size_x, self.s.size_y = 2, 2
        self.s.storeys, self.s.floors_between = 3, False
        bpy.ops.object.zk_broom_build()
        self.assertEqual(bpy.ops.object.zk_broom_check(scope='SCENE'), {'FINISHED'})
        self.assertEqual(len(self.s.tall), 1)            # one room ...
        self.assertEqual(self.s.tall[0].count, 4)          # ... of four floor tiles
        self.assertAlmostEqual(self.s.tall[0].height, 9.99 - 0.3, 2)   # floor top to ceiling underside
        self.assertEqual(len(self.br.row_objects(self.s.tall[0])), 4)
        # a floor at every storey: nothing tall
        bpy.ops.object.zk_broom_edit_room()
        self.s.floors_between = True
        bpy.ops.object.zk_broom_build()
        bpy.ops.object.zk_broom_check(scope='SCENE')
        self.assertEqual(len(self.s.tall), 0)

    def test_report_and_panel_draw(self):
        self.s.family = 'W'
        self.s.storeys, self.s.floors_between = 3, False
        self.s.shape = 'ROUND'
        lines = [t for t, _c in self.br.report_lines(bpy.context)]
        self.assertTrue(any("over two stories" in t for t in lines), lines)
        self.assertTrue(any("Weather on planets" in t for t in lines))
        geo = self.br.preview_geometry(bpy.context)
        self.assertIn(self.br.TALL_TINT, geo)
        self.br.draw(_Stub(), bpy.context)       # panel code runs
        self.s.show_hud = False
        self.br.draw(_Stub(), bpy.context)

    def test_job_part_warning(self):
        self.s.family = 'W'
        e = self.s.extras.add()
        e.part = "B_WALL_KITC0"
        warns = self.plan()[1]["warnings"]
        self.assertTrue(any("job in game" in w for w in warns), warns)


if __name__ == "__main__":
    unittest.main()
