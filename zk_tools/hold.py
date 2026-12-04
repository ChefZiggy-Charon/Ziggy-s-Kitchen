"""Hold a changed add-on file for the next release (HOLD AND COMMIT, step "hold").

    python hold.py <changed file> --task "Gekko task" --what "scaled-parts line"

- Copies the file into Claude outputs/unreleased/ziggys_kitchen/<same name>.
- Records its md5 and its base in held.json and rewrites HELD.md:
    base = the add-on's current file (version + md5), or the held copy if another
    task already holds that file (the "two tasks, same file" rule), or "new file".
- Never touches the add-on folder, the version or any zip.

If <changed file> already IS the held copy (edited in place), only its md5 is
updated; the base stays as first recorded.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from zklib import Paths, ToolError, load_held, md5, now, read_version, save_held


def hold(src: Path, task: str, what: str, paths: Paths) -> dict:
    src = Path(src).resolve()
    if not src.is_file():
        raise ToolError(f"no such file: {src}")
    name = src.name
    if name.endswith(".zip"):
        raise ToolError("hold the changed source files, not a zip")
    entries = load_held(paths)
    target = paths.held_dir / name
    in_place = target.exists() and target.resolve() == src

    if in_place:
        base_kind = "held"
        base_md5 = md5(target)  # informational; first entry keeps the add-on base
        base_version = ""
    elif target.exists():
        base_kind, base_md5, base_version = "held", md5(target), ""
    elif (paths.addon / name).exists():
        base_kind = "addon"
        base_md5 = md5(paths.addon / name)
        base_version = read_version(paths.manifest)
    else:
        base_kind, base_md5, base_version = "new", "", read_version(paths.manifest)

    paths.held_dir.mkdir(parents=True, exist_ok=True)
    if not in_place:
        shutil.copy2(src, target)
    new_md5 = md5(target)
    if not in_place and new_md5 != md5(src):
        raise ToolError(f"copy check failed for {name}")

    entry = {
        "file": name,
        "md5": new_md5,
        "base_kind": base_kind,
        "base_md5": base_md5,
        "base_version": base_version,
        "task": task,
        "what": what,
        "when": now(),
    }
    entries.append(entry)
    save_held(paths, entries)
    return entry


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", type=Path)
    ap.add_argument("--task", required=True, help="which task / chat built it")
    ap.add_argument("--what", required=True, help="one line: what changed")
    ap.add_argument("--nms-dev", type=Path, default=None, help="NMS_DEV folder (default: parent of zk_tools)")
    a = ap.parse_args(argv)
    try:
        e = hold(a.file, a.task, a.what, Paths(a.nms_dev))
    except ToolError as err:
        print(f"NOT HELD: {err}", file=sys.stderr)
        return 1
    base = {"addon": f"add-on {e['base_version']} md5 {e['base_md5'][:8]}",
            "held": f"the held copy md5 {e['base_md5'][:8]} (another task's work kept)",
            "new": "new file"}[e["base_kind"]]
    print(f"Held {e['file']} md5 {e['md5']}  (base: {base})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
