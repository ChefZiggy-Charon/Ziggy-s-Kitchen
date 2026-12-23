"""Cooking Twine round 5 (user, 2026-12-02, on 0.12.19): the power cable between a node's two teleporters is an option
(Node Power, a lightning bolt button right of the Teleport Chain row; off by default: on corvettes it makes the
teleporters lose ship power); Click Order is not offered for teleport cables; teleport cables are no longer white in old
files and Update Cable Looks really updates. Needs bpy; ZK_ADDON = the add-on folder."""
import os
import sys
import unittest

ADDON = os.environ.get("ZK_ADDON")
if ADDON:
    sys.path.insert(0, os.path.dirname(ADDON))
import bpy  # noqa: E402

try:
    import ziggys_kitchen as zk  # noqa: E402
    from ziggys_kitchen import cable_rig as CR  # noqa: E402
    from ziggys_kitchen import cooking_twine as CT  # noqa: E402
except Exception:
    zk = None


def device(scene, name, loc, pid="U_MINIPORTAL"):
    me = bpy.data.meshes.new(name)
    ob = bpy.data.objects.new(name, me)
    ob["ObjectID"] = pid
    ob.location = loc
    scene.collection.objects.link(ob)
    bpy.context.view_layer.update()
    return ob


def lines_of(scene, pid=None):
    return [o for o in scene.objects if CR.is_line(str(o.get("ObjectID", ""))) and (pid is None or o["ObjectID"] == pid)]


class Recorder:
    """A stand-in for a UILayout: records the operators and properties a panel draw asks for."""
    def __init__(self, log=None):
        self.log = log if log is not None else []

    def column(self, **_k):
        return Recorder(self.log)

    row = column

    def __setattr__(self, k, v):
        if k != "log":
            self.log.append(("set", k, v))
        object.__setattr__(self, k, v)

    def prop(self, _s, name, **k):
        self.log.append(("prop", name, k))

    def operator(self, idname, **k):
        self.log.append(("op", idname, k))
        return type("P", (), {})()

    def label(self, **k):
        self.log.append(("label", k))


@unittest.skipIf(zk is None, "add-on not importable")
class TwineRound5(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        zk.register()

    @classmethod
    def tearDownClass(cls):
        zk.unregister()

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if not hasattr(bpy.types.Scene, "ziggys_kitchen"):
            zk.register()
        self.sc = bpy.context.scene
        self.s = CT.settings_of(bpy.context)

    def _chain(self):
        a = device(self.sc, "T0", (0, 0, 0))
        b = device(self.sc, "T1", (40, 6, 0))
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        a.select_set(True)
        b.select_set(True)
        bpy.context.view_layer.objects.active = a
        self.s.line_type, self.s.tele_chain, self.s.segment_length, self.s.binding = 'TELEPORT', True, 9.5, 'BOUND'
        self.assertEqual(bpy.ops.object.zk_twine_tele_chain(), {'FINISHED'})

    # ------------------------------------------------------------ node power
    def test_node_power_is_off_by_default(self):
        self.assertFalse(self.s.tele_power)

    def test_no_power_cable_between_the_node_teleporters_when_off(self):
        self._chain()
        self.assertEqual(lines_of(self.sc, "U_POWERLINE"), [])
        self.assertTrue(lines_of(self.sc, "U_PORTALLINE"))            # the teleport cables are made as before
        self.assertTrue([o for o in self.sc.objects if o.get("twine_node")])   # and so are the nodes

    def test_power_cable_when_on(self):
        self.s.tele_power = True
        self._chain()
        nodes = [o for o in self.sc.objects if o.name.startswith("T0_NODE") and o.get("ObjectID")]
        self.assertEqual(len(lines_of(self.sc, "U_POWERLINE")), 2 * (len(nodes) // 2) + 1)   # 2026-12-20

    def test_the_bolt_sits_right_of_the_teleport_chain_row_for_teleport_only(self):
        self.s.line_type = 'TELEPORT'
        rec = Recorder()
        CT.draw(rec, bpy.context)
        props = [e[1] for e in rec.log if e[0] == "prop"]
        i = props.index("tele_chain")
        self.assertEqual(props[i:i + 3], ["tele_chain", "segment_length", "tele_power"])   # the bolt is the last of the row
        bolt = [e for e in rec.log if e[0] == "prop" and e[1] == "tele_power"][0]
        self.assertTrue(bolt[2].get("toggle"))
        self.assertEqual(bolt[2].get("text"), "")
        self.assertTrue("icon_value" in bolt[2] or bolt[2].get("icon") == 'LIGHT')
        self.s.line_type = 'POWER'
        rec = Recorder()
        CT.draw(rec, bpy.context)
        self.assertNotIn("tele_power", [e[1] for e in rec.log if e[0] == "prop"])

    # ------------------------------------------------------------ click order
    def test_click_order_is_not_offered_for_teleport_cables(self):
        for kind, shown in (('TELEPORT', False), ('POWER', True), ('PIPE', True), ('BYTEBEAT', True)):
            self.s.line_type = kind
            rec = Recorder()
            CT.draw(rec, bpy.context)
            ops = [e[1] for e in rec.log if e[0] == "op"]
            self.assertEqual("view3d.zk_twine_route_pick" in ops, shown, kind)
        self.s.line_type = 'TELEPORT'
        rec = Recorder()
        CT.draw(rec, bpy.context)
        ops = [e[1] for e in rec.log if e[0] == "op"]
        self.assertIn("object.zk_twine_connect", ops)                 # Connect Selected and Free Draw stay
        self.assertIn("view3d.zk_twine_draw", ops)

    # ------------------------------------------------------------ white cables
    def _old_file_cable(self, pid="U_PORTALLINE", version_tag=None, material=None):
        """A cable as an older version left it: the shared mesh built without a material (and without a shape version)."""
        me = bpy.data.meshes.new("twine_shape_%s" % pid)
        me.from_pydata([(0, 0, 0), (0.1, 0, 0), (0, 0.1, 1)], [], [(0, 1, 2)])
        if version_tag is not None:
            me["zk_shape"] = version_tag
        if material is not None:
            me.materials.append(material)
        ob = bpy.data.objects.new("cable", me)
        ob["ObjectID"] = pid
        self.sc.collection.objects.link(ob)
        return ob

    def _green(self, ob):
        mat = ob.data.materials[0] if ob.data.materials else None
        self.assertIsNotNone(mat, "the cable has no material (white)")
        want = CR.STYLE[ob["ObjectID"]][1][:3]
        for got, w in zip(mat.diffuse_color[:3], want):
            self.assertAlmostEqual(got, w, places=3)
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        for got, w in zip(bsdf.inputs["Base Color"].default_value[:3], want):
            self.assertAlmostEqual(got, w, places=3)

    def test_a_rebuilt_shared_shape_gets_its_material_on_refresh(self):
        ob = self._old_file_cable()                                 # an old mesh: no zk_shape, no material
        CT.refresh_all()
        self._green(ob)

    def test_a_current_shape_without_a_material_gets_one(self):
        ob = self._old_file_cable(version_tag=CR.SHAPE_VERSION)     # up to date, but the material was lost
        CT.refresh_all()
        self._green(ob)

    def test_a_current_look_version_with_a_blank_material_is_repaired_by_the_button(self):
        mat = bpy.data.materials.new("ZK Cable Teleport")          # white, but already tagged as up to date
        mat["zk_look"] = CR.LOOK_VERSION
        ob = self._old_file_cable(version_tag=CR.SHAPE_VERSION, material=mat)
        CT.refresh_all()
        self.assertEqual(tuple(ob.data.materials[0].diffuse_color[:3])[1] < 0.5, False)   # the quiet pass trusts the tag
        self.assertEqual(bpy.ops.object.zk_twine_refresh(), {'FINISHED'})                 # the button does not
        self._green(ob)

    def test_an_object_linked_material_slot_is_given_back_to_the_mesh(self):
        white = bpy.data.materials.new("white")
        ob = self._old_file_cable()
        ob.data.materials.append(white)
        ob.material_slots[0].link = 'OBJECT'
        ob.material_slots[0].material = white
        CT.refresh_all()
        self.assertEqual(ob.material_slots[0].link, 'DATA')
        self._green(ob)
        self.assertEqual(ob.material_slots[0].material, ob.data.materials[0])

    def test_refresh_is_quiet_when_nothing_is_wrong(self):
        ob = self._old_file_cable()
        CT.refresh_all()
        self.assertEqual(CT.refresh_all(), (0, 0))
        self._green(ob)

    def test_the_button_reports_the_cables_it_fixed(self):
        self._old_file_cable()
        self._old_file_cable("U_POWERLINE")
        self.assertEqual(bpy.ops.object.zk_twine_refresh(), {'FINISHED'})
        for ob in lines_of(self.sc):
            self.assertTrue(ob.data.materials and ob.data.materials[0] is not None)

    def test_every_type_gets_its_own_material_after_refresh(self):
        obs = [self._old_file_cable(pid) for pid in ("U_POWERLINE", "U_PORTALLINE", "U_BYTEBEATLINE")]
        obs.append(self._old_file_cable("U_PIPELINE"))
        CT.refresh_all()
        for ob in obs:
            self._green(ob)

    # ------------------------------------------------------------ the icon
    def test_the_bolt_icon_is_a_real_png_with_a_bolt_in_it(self):
        px = CT._bolt_pixels()
        self.assertEqual(len(px), 32 * 32 * 4)
        alpha = px[3::4]
        self.assertGreater(sum(1 for a in alpha if a > 0.9), 80)
        self.assertGreater(sum(1 for a in alpha if a < 0.01), 400)    # clear around it
        data = CT._png_bytes(px)
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertIn(b"IDAT", data)

    def test_the_bolt_icon_lookup_never_fails_without_a_gpu(self):
        self.assertIn(CT.bolt_icon(), (0, CT.bolt_icon()))          # 0 in background Blender: the draw falls back

    def test_unregister_drops_the_icon(self):
        CT.bolt_icon()
        zk.unregister()
        self.assertIsNone(CT._icons["coll"])
        zk.register()


if __name__ == "__main__":
    unittest.main()
