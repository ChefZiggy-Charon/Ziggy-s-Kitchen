"""Copy the Ziggy's Kitchen sources into a GitHub repo folder (HOLD AND COMMIT stays in NMS_DEV).

    python sync_repo.py <repo folder>            dry run: lists what would change
    python sync_repo.py <repo folder> --apply    copy / update / remove

Mirrors these folders from the NMS_DEV folder (the parent of zk_tools) into the repo folder:
    ziggys_kitchen -> ziggys_kitchen    zk_tools -> zk_tools
    zk_tests       -> zk_tests          zk_docs  -> docs   (archive\\ left out; the user guide in the NMS_DEV folder -> docs/user_guide.md)
It never touches .git, README.md, .gitignore, CHANGELOG.md, LICENSE or anything else at the
repo root. Left out: __pycache__, *.pyc, real_floor_meshes.json (third-party models).
Machine-specific path prefixes (/sessions/.../mnt/NMS_DEV/) in zk_tools/releases/*.txt are
removed on the way. Files in a mirrored folder that no longer exist at the source are removed
from the repo folder (git history keeps them).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NMS_DEV = HERE.parent
MAP = {"ziggys_kitchen": "ziggys_kitchen", "zk_tools": "zk_tools", "zk_tests": "zk_tests", "zk_docs": "docs"}
SKIP_DIRS = {"__pycache__", "archive"}
SKIP_NAMES = {"real_floor_meshes.json"}
GUIDE_GLOB = "Ziggys_Kitchen_*_User_Guide.md"      # in the NMS_DEV folder -> docs/user_guide.md
SKIP_SUFFIXES = {".pyc", ".pyo", ".blend1"}
# Scratch copies kept next to the docs (status_r45.md, design_pre_round5.md, rh_r15_before.md ...): not mirrored.
SCRATCH_DOC = re.compile(r"(_r\d+[a-z]?(_|\.)|_pre_|_pre\.|_before|pasted|^rh_|^tp_|^dct_|^plan_r|^release_history_r)")
_PREFIX = re.compile(r"/sessions/[^/\s]+/mnt/NMS_DEV/")

# Repo-only text fixes, reapplied on every sync (the NMS_DEV originals stay untouched).
# Each entry: (old, new); an old text that is not found is reported, not ignored.
PATCHES = {
    "zk_tools/release.py": [
        ("    # 6. report\n",
         "    # 6. report\n"
         "    def rel(path):          # report paths relative to the root: no machine-specific prefix\n"
         "        try:\n"
         "            return Path(path).relative_to(paths.root).as_posix()\n"
         "        except ValueError:\n"
         "            return str(path)\n"),
        ('f"zip: {out} (', 'f"zip: {rel(out)} ('),
        ('f"add-on backup: {bk}"', 'f"add-on backup: {rel(bk)}"'),
        ('f"held files moved to: {moved}"', 'f"held files moved to: {rel(moved)}"'),
    ],
    "zk_tools/shiplib.py": [
        ("D:\\\\NMS_DEV\\\\Test_Data\\\\ZK_test_ships\\\\GK3 Gekko AllParts 1x.nmsship",
         "path\\to\\GK3 Gekko AllParts 1x.nmsship"),
    ],
    "zk_tests/test_broom_round9_1123.py": [
        ('@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")\nclass BroomRound9',
         '@unittest.skipIf(bpy is None, "bpy not installed (pip install bpy)")\n'
         '@unittest.skipUnless((HERE / "real_floor_meshes.json").exists(),\n'
         '                     "real_floor_meshes.json not in the repo (Base Builder models)")\n'
         'class BroomRound9'),
    ],
}
MISSED = []


def source_files(src: Path):
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if not p.is_file() or set(rel.parts[:-1]) & SKIP_DIRS:
            continue
        if p.name in SKIP_NAMES or p.suffix in SKIP_SUFFIXES:
            continue
        if src.name == "zk_docs" and SCRATCH_DOC.search(p.name):
            continue
        yield rel, p


def content(rel: Path, p: Path) -> bytes:
    data = p.read_bytes()
    if rel.parts[:2] == ("releases",) or (p.parent.name == "releases" and p.suffix == ".txt"):
        data = _PREFIX.sub("", data.decode("utf-8")).encode("utf-8")
    return data


def patched(dname: str, rel: Path, data: bytes) -> bytes:
    edits = PATCHES.get(f"{dname}/{rel.as_posix()}")
    if edits:
        text = data.decode("utf-8")
        for old, new in edits:
            if old not in text:
                MISSED.append(f"{dname}/{rel.as_posix()}: {old[:50]!r}")
            else:
                text = text.replace(old, new, 1)
        data = text.encode("utf-8")
    return data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", type=Path)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--nms-dev", type=Path, default=NMS_DEV)
    a = ap.parse_args(argv)
    if not a.repo.is_dir():
        print(f"STOPPED: repo folder not found: {a.repo}", file=sys.stderr)
        return 1
    add = upd = rem = same = 0
    guides = sorted(a.nms_dev.glob(GUIDE_GLOB))
    extra = {"docs/user_guide.md": guides[-1]} if guides else {}
    for sname, dname in MAP.items():
        src, dst = a.nms_dev / sname, a.repo / dname
        if not src.is_dir():
            print(f"STOPPED: missing source folder {src}", file=sys.stderr)
            return 1
        wanted = set()
        for rel, p in source_files(src):
            wanted.add(rel)
            data = patched(dname, rel, content(rel, p))
            target = dst / rel
            if not target.exists():
                add += 1; print(f"  add     {dname}/{rel.as_posix()}")
            elif target.read_bytes() != data:
                upd += 1; print(f"  update  {dname}/{rel.as_posix()}")
            else:
                same += 1; continue
            if a.apply:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        if dname == "docs":
            for name, p in extra.items():
                target = a.repo / name
                if not target.exists() or target.read_bytes() != p.read_bytes():
                    add += 0 if target.exists() else 1; upd += 1 if target.exists() else 0
                    print(f"  {'update' if target.exists() else 'add   '}  {name}")
                    if a.apply:
                        target.write_bytes(p.read_bytes())
        if dst.is_dir():
            for p in sorted(dst.rglob("*")):
                rel = p.relative_to(dst)
                if p.is_file() and rel not in wanted and f"{dname}/{rel.as_posix()}" not in extra:
                    rem += 1; print(f"  remove  {dname}/{rel.as_posix()}")
                    if a.apply:
                        p.unlink()
    for m in MISSED:
        print(f"  WARNING patch not applied: {m}")
    print(f"{'Done' if a.apply else 'Dry run'}: {add} added, {upd} updated, {rem} removed, {same} unchanged.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
