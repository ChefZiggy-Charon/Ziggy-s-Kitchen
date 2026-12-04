"""Release everything held as ONE version (HOLD AND COMMIT, step "commit").

    python release.py              dry run: checks and prints the plan, writes nothing
    python release.py --apply      do it
    python release.py --apply --version 0.12.0     (default: bump the patch number)
    python release.py --apply --nothing-held-ok    rebuild the zip with no held files

Checks, all run right before anything is written:
  1. held.json matches the held files (md5), so no task changed one unrecorded.
  2. Each held file's base still matches the add-on (another task may have released
     in between). A mismatch stops the release: merge first.
  3. The new version's zip doesn't exist yet.
Then: backs up the add-on folder (Claude outputs/_release_backups/<old version>.zip),
copies the held files in, sets the version in blender_manifest.toml, builds
ziggys_kitchen-<version>.zip (flat, python zipfile), checks md5s and the zip,
moves the held files to Claude outputs/_to_delete/released_<version>/ (nothing is
deleted), resets held.json and HELD.md, and writes zk_tools/releases/<version>.txt.

Still manual afterwards: install test in Blender (or zk_tests/run_all.py), docs.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

from zklib import (Paths, ToolError, addon_files, bump_patch, load_held, md5, now,
                   read_version, save_held, write_version)


def plan(paths: Paths, version: str | None, nothing_held_ok: bool) -> dict:
    if not paths.manifest.exists():
        raise ToolError(f"add-on not found: {paths.manifest}")
    old = read_version(paths.manifest)
    entries = load_held(paths)
    if not entries and not nothing_held_ok:
        raise ToolError("nothing held (use --nothing-held-ok to rebuild the zip anyway)")

    by_file: dict[str, list[dict]] = {}
    for e in entries:
        by_file.setdefault(e["file"], []).append(e)

    problems, files = [], []
    for name, es in by_file.items():
        held = paths.held_dir / name
        if not held.exists():
            problems.append(f"{name}: listed in held.json but missing from {paths.held_dir}")
            continue
        if md5(held) != es[-1]["md5"]:
            problems.append(f"{name}: held file changed since it was recorded (run hold.py on it again)")
        first = es[0]
        live = paths.addon / name
        if first["base_kind"] == "addon":
            if not live.exists():
                problems.append(f"{name}: was built on the add-on's file, which is gone now")
            elif md5(live) != first["base_md5"]:
                problems.append(
                    f"{name}: the add-on's file changed since it was held (base {first['base_version']} "
                    f"{first['base_md5'][:8]}, now {md5(live)[:8]}): merge first"
                )
        elif first["base_kind"] == "new" and live.exists():
            problems.append(f"{name}: held as a new file, but the add-on has one now: merge first")
        files.append(name)
    stray = sorted(p.name for p in paths.held_dir.glob("*") if p.is_file() and p.name not in by_file) \
        if paths.held_dir.exists() else []
    if stray:
        problems.append("files in the staging folder that held.json doesn't list: " + ", ".join(stray))
    if problems:
        raise ToolError("release stopped, nothing written:\n  - " + "\n  - ".join(problems))

    new = version or bump_patch(old)
    if paths.zip_for(new).exists():
        raise ToolError(f"{paths.zip_for(new).name} already exists")
    return {"old": old, "new": new, "files": sorted(files), "entries": entries}


def apply(paths: Paths, p: dict) -> dict:
    old, new = p["old"], p["new"]
    # 1. backup of the add-on as it is now
    paths.backups.mkdir(parents=True, exist_ok=True)
    bk = paths.backups / f"{paths.addon.name}-{old}-before-{new}.zip"
    with zipfile.ZipFile(bk, "w", zipfile.ZIP_DEFLATED) as z:
        for f in addon_files(paths.addon):
            z.write(f, f.relative_to(paths.addon).as_posix())
    # 2. held files in
    for name in p["files"]:
        shutil.copy2(paths.held_dir / name, paths.addon / name)
        if md5(paths.addon / name) != md5(paths.held_dir / name):
            raise ToolError(f"copy check failed for {name}; restore from {bk}")
    # 3. version
    write_version(paths.manifest, new)
    if read_version(paths.manifest) != new:
        raise ToolError(f"version not set; restore from {bk}")
    # 4. zip (flat), written to a temp name then renamed
    out = paths.zip_for(new)
    tmp = out.with_suffix(".zip.part")
    srcs = addon_files(paths.addon)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in srcs:
            z.write(f, f.relative_to(paths.addon).as_posix())
    with zipfile.ZipFile(tmp) as z:
        bad = z.testzip()
        names = z.namelist()
    if bad or len(names) != len(srcs):
        raise ToolError(f"zip check failed ({bad or 'file count'}); add-on backup at {bk}")
    tmp.replace(out)
    # 5. clear staging without deleting anything
    moved = None
    if p["files"]:
        moved = paths.to_delete / f"released_{new}"
        moved.mkdir(parents=True, exist_ok=True)
        for name in p["files"]:
            shutil.move(str(paths.held_dir / name), str(moved / name))
    save_held(paths, [], last_release=new)
    # 6. report
    def rel(path):          # report paths relative to the root: no machine-specific prefix
        try:
            return Path(path).relative_to(paths.root).as_posix()
        except ValueError:
            return str(path)
    md5s = {f.relative_to(paths.addon).as_posix(): md5(f) for f in srcs}
    rep_dir = paths.root / "zk_tools" / "releases"
    rep_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"Ziggy's Kitchen {new} released {now()} (was {old})",
             f"zip: {rel(out)} ({out.stat().st_size:,} bytes, {len(names)} files)",
             f"add-on backup: {rel(bk)}",
             f"held files moved to: {rel(moved)}" if moved else "no held files",
             "", "held entries:"]
    lines += [f"  {e['file']} {e['md5'][:8]} — {e['what']} ({e['task']})" for e in p["entries"]] or ["  none"]
    lines += ["", "md5s:"] + [f"  {k} {v}" for k, v in md5s.items()]
    report = "\n".join(lines) + "\n"
    (rep_dir / f"{new}.txt").write_text(report, encoding="utf-8")
    return {"report": report, "zip": out}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--version", help="new version (default: patch bump)")
    ap.add_argument("--nothing-held-ok", action="store_true")
    ap.add_argument("--nms-dev", type=Path, default=None)
    a = ap.parse_args(argv)
    paths = Paths(a.nms_dev)
    try:
        p = plan(paths, a.version, a.nothing_held_ok)
        print(f"Release {p['old']} -> {p['new']}; held files: {', '.join(p['files']) or 'none'}")
        for e in p["entries"]:
            print(f"  {e['file']}: {e['what']} ({e['task']})")
        n = len(addon_files(paths.addon))
        print(f"Zip will hold {n} files (0.11.4 had 13): check this matches before --apply")
        if not a.apply:
            print("Dry run: all checks passed, nothing written. Add --apply to release.")
            return 0
        r = apply(paths, p)
    except ToolError as err:
        print(f"STOPPED: {err}", file=sys.stderr)
        return 1
    print(r["report"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
