"""Fondant preview / Place Parts smoke (bpy, background). Needs bpy; ZK_ADDON = the add-on folder
(named ziggys_kitchen); the Base Builder add-on is taken from <NMS_DEV>/nms-base-builder/src/addons.
Also runs on its own: blender -b --factory-startup --python-exit-code 1 --python test_fondant_blender.py"""

import json
import os
from pathlib import Path
import sys
import unittest

root = Path(__file__).absolute().parents[1]
ADDON = os.environ.get("ZK_ADDON")
sys.path[:0] = [os.path.dirname(ADDON) if ADDON else str(root), str(root / "nms-base-builder/src/addons")]

import bpy  # noqa: E402
from mathutils import Matrix, Vector  # noqa: E402

import ziggys_kitchen as zk  # noqa: E402
from ziggys_kitchen import fondant_preview as tool  # noqa: E402


def run():
    zk.register()
    scene = bpy.context.scene
    mesh = bpy.data.meshes.new("Panel")
    mesh.from_pydata([(0, 0, 0), (3, 0, 0), (3, 2, 0), (0, 2, 0)],
                     [], [(0, 1, 2, 3)])
    target = bpy.data.objects.new("Panel", mesh)
    scene.collection.objects.link(target)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(8, 0, 0))
    source = bpy.context.object
    source["ObjectID"] = "CUBEROOM"
    source["UserData"] = 0
    source["curve_parent"] = "Old controller"
    settings = scene.ziggys_kitchen.fondant
    settings.target, settings.source = target, source
    settings.axis = "-Z"
    area = next(area for area in bpy.context.screen.areas if area.type == 'VIEW_3D')
    with bpy.context.temp_override(area=area):
        assert bpy.ops.zk.fondant_preview() == {'FINISHED'}
        assert tool._preview.anchors and tool._preview.parts.count == len(tool._preview.anchors)
        assert bpy.ops.zk.fondant_clear() == {'FINISHED'}
        assert tool._preview is None and "Fondant Panel" not in bpy.data.collections
        assert bpy.ops.zk.fondant_preview() == {'FINISHED'}
        # Live since the 0.12.25 feedback round: a change replans (after a pause), never clears.
        settings.overlap = 0
        assert tool._preview is not None and bpy.app.timers.is_registered(tool._replan)
        tool.flush()
        assert tool._preview.anchors and not bpy.app.timers.is_registered(tool._replan)
        source.location.x += 1
        bpy.context.view_layer.update()
        assert tool._preview is not None and bpy.app.timers.is_registered(tool._replan)
        tool.flush()
        assert bpy.ops.zk.fondant_commit() == {'FINISHED'}
        assert tool._preview is None
        parts = list(bpy.data.collections["Fondant Panel"].objects)
        assert len(parts) == 6
        for copy in parts:
            assert copy["ObjectID"] == source["ObjectID"] and "curve_parent" not in copy
            assert copy.data != source.data and not copy.hide_select
            assert (copy.matrix_world.to_3x3() @ Vector((0, 0, -1))).z > 0.99
            # cell fitting (2026-12-22): the outer face is flush, the body lies behind the surface
            assert 0 < max((copy.matrix_world @ vertex.co).z for vertex in copy.data.vertices) < 0.012
        parts[0].location.z += 1
        assert parts[1].location.z != parts[0].location.z

        del source["ObjectID"]
        source["GroupID"] = "original-group"
        source["part_count"] = 2
        source["child_cache"] = json.dumps({
            str(i): {"ObjectID": "CUBEROOM", "UserData": 0,
                     "matrix_local": [list(row) for row in Matrix.Translation((i / 4, 0, 0))]}
            for i in range(2)
        })
        assert bpy.ops.zk.fondant_preview() == {'FINISHED'}
        assert tool._preview.part_count == 12
        assert bpy.ops.ed.undo_push(message="Before Fondant groups") == {'FINISHED'}
        assert bpy.ops.zk.fondant_commit() == {'FINISHED'}
        # A whole mesh is on the saved list too (2026-12-23): the second time replaces the first,
        # but not the part moved by hand above.
        here = list(bpy.data.collections["Fondant Panel"].objects)
        groups = [obj for obj in here if "GroupID" in obj]
        assert (len(groups), len(here)) == (6, 7)
        assert len({group["GroupID"] for group in groups}) == 6
        assert all(group["GroupID"] != source["GroupID"] for group in groups)

        from no_mans_sky_base_builder.group import Group
        assert all(len(Group.serialise(group)) == 2 for group in groups)
        assert Group.serialise(groups[0])[0]["Position"] != Group.serialise(groups[1])[0]["Position"]
        assert source["curve_parent"] == "Old controller"
        assert bpy.ops.ed.undo_push(message="After Fondant groups") == {'FINISHED'}
        assert bpy.ops.ed.undo() == {'FINISHED'}
        assert "Fondant Panel.001" not in bpy.data.collections
        back = bpy.data.collections["Fondant Panel"].objects
        assert len(back) == 6 and all("ObjectID" in obj for obj in back)

    zk.unregister()


class FondantSmoke(unittest.TestCase):
    def test_preview_place_groups_undo(self):
        bpy.ops.wm.read_factory_settings(use_empty=False)
        run()


if __name__ == "__main__":
    run()
    print("Fondant Blender smoke test passed")
