"""Read and write corvette test ships without Blender.

Formats (see the research project's research_status.md):
  .json     Base Builder / save-editor base export: {Name, ..., Objects:[...]}
  .nmsship  zip with objects.json (bare list of objects), so.json, ccd.json
Each object: {Timestamp, ObjectID '^ID', UserData, Position[3], Up[3], At[3]}.
Scale = |Up|; a line part's length = |At| (other parts have |At| = 1).

Text style (BOM, CRLF, indent) is detected per file on read and reused on write,
so variants look like the source.

    from shiplib import read_ship, write_ship, scale, set_scale, is_line, length
    ship = read_ship(r"path\to\GK3 Gekko AllParts 1x.nmsship")
    for o in ship.objects:
        if not is_line(o):
            set_scale(o, 1.0)
    write_ship(ship, r"...\\GK9_example.nmsship", name="GK9 example")
"""
from __future__ import annotations

import copy
import io
import json
import math
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

BOM = "\ufeff"


@dataclass
class Style:
    bom: bool = False
    crlf: bool = True
    indent: int = 2


@dataclass
class Ship:
    kind: str                      # "json" or "nmsship"
    objects: list
    header: dict | None = None     # json: everything except Objects
    so: dict | None = None         # nmsship
    ccd: dict | None = None        # nmsship
    styles: dict = field(default_factory=dict)  # per inner file name

    @property
    def name(self) -> str:
        if self.kind == "json":
            return (self.header or {}).get("Name", "")
        return (self.so or {}).get("Name", "")


def _detect(text: str) -> Style:
    bom = text.startswith(BOM)
    body = text[1:] if bom else text
    crlf = "\r\n" in body
    indent = 2
    for line in body.splitlines()[1:]:
        stripped = line.lstrip(" ")
        if stripped and len(line) != len(stripped):
            indent = len(line) - len(stripped)
            break
    return Style(bom, crlf, indent)


def _loads(text: str):
    return json.loads(text[1:] if text.startswith(BOM) else text)


def _dumps(data, st: Style) -> str:
    s = json.dumps(data, indent=st.indent, ensure_ascii=False)
    if st.crlf:
        s = s.replace("\n", "\r\n")
    return (BOM if st.bom else "") + s


def read_ship(path) -> Ship:
    path = Path(path)
    if path.suffix.lower() == ".nmsship":
        with zipfile.ZipFile(path) as z:
            texts = {n: z.read(n).decode("utf-8") for n in z.namelist()}
        need = {"objects.json", "so.json", "ccd.json"}
        if not need <= texts.keys():
            raise ValueError(f"{path.name}: expected {sorted(need)}, found {sorted(texts)}")
        return Ship("nmsship", _loads(texts["objects.json"]), so=_loads(texts["so.json"]),
                    ccd=_loads(texts["ccd.json"]), styles={n: _detect(t) for n, t in texts.items()})
    text = path.read_bytes().decode("utf-8")  # bytes: read_text would hide CRLF
    data = _loads(text)
    if isinstance(data, list):
        return Ship("json", data, header={}, styles={"*": _detect(text)})
    objs = data.get("Objects")
    if objs is None:
        raise ValueError(f"{path.name}: no Objects list")
    header = {k: v for k, v in data.items() if k != "Objects"}
    header["__order__"] = list(data.keys())
    return Ship("json", objs, header=header, styles={"*": _detect(text)})


def write_ship(ship: Ship, path, name: str | None = None) -> Path:
    """Write ship to path (.json or .nmsship). name sets the base / ship name."""
    path = Path(path)
    if path.exists():
        raise FileExistsError(path)
    if path.suffix.lower() == ".nmsship":
        if ship.kind != "nmsship":
            raise ValueError("an .nmsship needs so.json/ccd.json: start from an .nmsship source")
        so = copy.deepcopy(ship.so)
        if name is not None:
            so["Name"] = name
        files = {"objects.json": ship.objects, "so.json": so, "ccd.json": ship.ccd}
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n, d in files.items():
                z.writestr(n, _dumps(d, ship.styles.get(n, Style(True, True, 2))).encode("utf-8"))
        path.write_bytes(buf.getvalue())
        return path
    if ship.kind != "json" or ship.header is None:
        raise ValueError("a .json base export needs a .json source (for its header)")
    head = {k: v for k, v in ship.header.items() if k != "__order__"}
    if name is not None:
        head["Name"] = name
    if "LastUpdateTimestamp" in head:
        head["LastUpdateTimestamp"] = int(time.time())
    order = ship.header.get("__order__") or list(head) + ["Objects"]
    out = {k: (ship.objects if k == "Objects" else head[k]) for k in order if k == "Objects" or k in head}
    for k in head:
        out.setdefault(k, head[k])
    out.setdefault("Objects", ship.objects)
    path.write_text(_dumps(out, ship.styles.get("*", Style(False, True, 2))), encoding="utf-8", newline="")
    return path


def _norm(v):
    return math.sqrt(sum(x * x for x in v))


def pid(o) -> str:
    return str(o.get("ObjectID", "")).lstrip("^")


def scale(o) -> float:
    return _norm(o["Up"])


def length(o) -> float:
    return _norm(o["At"])


def set_scale(o, s: float) -> None:
    n = scale(o)
    o["Up"] = [x / n * s for x in o["Up"]]


def is_line(o) -> bool:
    return pid(o).endswith("LINE")


def census(ship: Ship, tol: float = 0.02) -> dict:
    """Quick counts: lines (lengths, longest first), enlarged / shrunk parts.

    Counts every non-line part except the paragon. The research census counted
    structural corvette parts only (needs the collision catalog's ship_structural flag).
    """
    lines = sorted((round(length(o), 1) for o in ship.objects if is_line(o)), reverse=True)
    rest = [o for o in ship.objects if not is_line(o) and pid(o) != "U_PARAGON"]
    return {
        "parts": len(ship.objects),
        "lines": lines,
        "enlarged": sum(scale(o) > 1 + tol for o in rest),
        "shrunk": sum(scale(o) < 1 - tol for o in rest),
        "paragon": any(pid(o) == "U_PARAGON" for o in ship.objects),
    }
