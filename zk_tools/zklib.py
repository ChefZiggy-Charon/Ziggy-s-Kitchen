"""Shared helpers for hold.py and release.py (Ziggy's Kitchen HOLD AND COMMIT).

Layout (relative to the NMS_DEV folder, which is the parent of zk_tools):
    ziggys_kitchen/                         the released add-on source
    ziggys_kitchen-<version>.zip            release zips
    Claude outputs/unreleased/ziggys_kitchen/   held (built, unreleased) files
    Claude outputs/unreleased/held.json     machine-readable list of held files
    Claude outputs/unreleased/HELD.md       human-readable, written from held.json
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
from pathlib import Path

NMS_DEV_DEFAULT = Path(__file__).resolve().parent.parent
ADDON_NAME = "ziggys_kitchen"
SKIP_DIRS = {"__pycache__"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".blend1"}


class ToolError(Exception):
    """A check failed; nothing was written."""


class Paths:
    def __init__(self, nms_dev: Path | str | None = None):
        self.root = Path(nms_dev) if nms_dev else NMS_DEV_DEFAULT
        self.addon = self.root / ADDON_NAME
        self.outputs = self.root / "Claude outputs"
        self.staging = self.outputs / "unreleased"
        self.held_dir = self.staging / ADDON_NAME
        self.held_json = self.staging / "held.json"
        self.held_md = self.staging / "HELD.md"
        self.to_delete = self.outputs / "_to_delete"
        self.backups = self.outputs / "_release_backups"
        self.manifest = self.addon / "blender_manifest.toml"

    def zip_for(self, version: str) -> Path:
        return self.root / f"{ADDON_NAME}-{version}.zip"


def md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


_VERSION_RE = re.compile(r'^(version\s*=\s*")([0-9]+\.[0-9]+\.[0-9]+)(")', re.M)


def read_version(manifest: Path) -> str:
    m = _VERSION_RE.search(manifest.read_text(encoding="utf-8"))
    if not m:
        raise ToolError(f"no version = \"x.y.z\" line in {manifest}")
    return m.group(2)


def write_version(manifest: Path, version: str) -> None:
    raw = manifest.read_bytes()
    text = raw.decode("utf-8")
    new, n = _VERSION_RE.subn(lambda m: m.group(1) + version + m.group(3), text, count=1)
    if n != 1:
        raise ToolError(f"could not set the version in {manifest}")
    manifest.write_bytes(new.encode("utf-8"))


def bump_patch(version: str) -> str:
    a, b, c = (int(x) for x in version.split("."))
    return f"{a}.{b}.{c + 1}"


def addon_files(addon: Path) -> list[Path]:
    """Every file that belongs in the release zip, relative order stable."""
    out = []
    for p in sorted(addon.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(addon).parts):
            continue
        if p.suffix in SKIP_SUFFIXES:
            continue
        out.append(p)
    return out


def load_held(paths: Paths) -> list[dict]:
    if paths.held_json.exists():
        data = json.loads(paths.held_json.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ToolError(f"{paths.held_json} is not a list")
        return data
    # No json yet: only acceptable when HELD.md says nothing is held.
    if paths.held_md.exists():
        lines = paths.held_md.read_text(encoding="utf-8").splitlines()
        body = [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]
        if body and not body[0].lower().startswith("nothing held"):
            raise ToolError(
                "HELD.md lists held work but held.json is missing (held by hand, "
                "before the scripts). Add each file with hold.py first, or merge by hand."
            )
    return []


def save_held(paths: Paths, entries: list[dict], last_release: str | None = None) -> None:
    paths.staging.mkdir(parents=True, exist_ok=True)
    paths.held_json.write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    paths.held_md.write_text(render_held_md(entries, last_release), encoding="utf-8")


def render_held_md(entries: list[dict], last_release: str | None = None) -> str:
    if not entries:
        tail = f" (Last release: {last_release}.)" if last_release else ""
        return f"Nothing held.{tail}\n"
    lines = [
        "# Held for the next release",
        "",
        "Written by zk_tools/hold.py from held.json — edit through the script, not by hand.",
        "",
    ]
    for e in entries:
        base = (
            f"held copy {e['base_md5'][:8]}" if e["base_kind"] == "held"
            else "new file" if e["base_kind"] == "new"
            else f"{e['base_version']} {e['base_md5'][:8]}"
        )
        lines.append(
            f"- {e['file']}  md5 {e['md5'][:8]}  base {base}  task \"{e['task']}\"  "
            f"{e['when']}\n  {e['what']}"
        )
    return "\n".join(lines) + "\n"


def now() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
