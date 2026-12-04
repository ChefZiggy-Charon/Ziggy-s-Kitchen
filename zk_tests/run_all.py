"""Run every test_*.py in this folder:  python run_all.py   (add -v for detail)

Blender tests skip themselves when bpy isn't installed.
"""
import sys
import unittest
from pathlib import Path

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    suite = unittest.defaultTestLoader.discover(str(here), pattern="test_*.py", top_level_dir=str(here))
    verbosity = 2 if "-v" in sys.argv else 1
    sys.exit(0 if unittest.TextTestRunner(verbosity=verbosity).run(suite).wasSuccessful() else 1)
