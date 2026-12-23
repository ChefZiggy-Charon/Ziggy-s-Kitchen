"""RETIRED 2026-12-22: tests the grid planner that cell fitting replaced (test_fondant_cellfit_1222.py).
Kept for reference; not collected (the name does not start with test_).

Fondant D2-5 (2026-12-11, the user's pass on test build 3): the checked Scale left 2 parts
floating on the Serpentine Tube (BUILDLIGHTTABLE, Scale 0.50: 2 parts 0.0322 m off against a
0.0321 m tolerance, tilted at a facet edge, so the curve-only check passed them). A trial Scale
now passes only when NO part floats or sinks; edge-tilted leftovers step the Scale down gently.

Needs bpy. Run in the container with ZK_ADDON pointing at a copy in a folder named ziggys_kitchen."""
import os
import sys
import unittest
from pathlib import Path

ADDON = os.environ.get("ZK_ADDON") or str(Path(__file__).absolute().parents[1] / "ziggys_kitchen")

try:
    import bpy
except ImportError:
    bpy = None


@unittest.skipIf(bpy is None, "needs bpy")
class ScaleCheckCountsEveryPart(unittest.TestCase):
    def setUp(self):
        global zk, tool
        sys.path.insert(0, os.path.dirname(ADDON))
        import ziggys_kitchen as zk
        from ziggys_kitchen import fondant_preview as tool
        bpy.ops.wm.read_factory_settings(use_empty=False)
        zk.register()
        self.saved = tool.fondant_uv.plan_mesh

    def tearDown(self):
        tool.fondant_uv.plan_mesh = self.saved
        tool._stop_scale_check()
        zk.unregister()

    def _search(self, results):
        """Run _scale_trial against canned trial results (info dicts), one per trial."""
        calls = []

        class Result:
            def __init__(self, info):
                self.info = info

        def fake(_obj, _dg, width, _height, **_kw):
            calls.append(width)
            return Result(results[len(calls) - 1])
        tool.fondant_uv.plan_mesh = fake

        class Preview:
            scene = bpy.context.scene
        tool._preview = Preview()
        tool._scale_search.clear()
        tool._scale_search.update(target=None, source=None, plan={}, shape=(1.0, 1.0, None),
                                  base=1.0, scale=1.0, hint=0.5, tries=0, fill_poles=False, left=5)
        while True:
            hint = tool._scale_trial()
            if hint is not None:
                tool._preview = None
                return hint, calls

    @staticmethod
    def info(curved=0, edge=0, worst=0.0, tol=0.0321):
        return {"float_count": curved + edge, "sink_count": 0, "float_curved": curved,
                "sink_curved": 0, "worst_float": worst, "worst_sink": 0.0,
                "worst_curved": worst if curved else 0.0, "tolerance": tol}

    def test_edge_floaters_fail_the_trial(self):
        hint, calls = self._search([self.info(edge=2, worst=0.0322), self.info()])
        self.assertEqual(len(calls), 2)
        self.assertEqual(hint, (0.49, True, 0))     # one gentle step below 0.50

    def test_no_floaters_pass_at_once(self):
        hint, calls = self._search([self.info()])
        self.assertEqual((hint, len(calls)), ((0.5, True, 0), 1))

    def test_edge_floaters_left_after_all_tries_are_reported(self):
        hint, calls = self._search([self.info(edge=2, worst=0.0322)] * tool.SCALE_TRIES)
        self.assertEqual(len(calls), tool.SCALE_TRIES)
        self.assertIs(hint[1], False)
        self.assertEqual(hint[2], 2)


if __name__ == "__main__":
    unittest.main()
