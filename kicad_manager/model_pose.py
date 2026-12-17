"""Position (mm) and rotation (degrees) of the first model in a KiCad footprint."""

from decimal import Decimal
import math
import re

from .common import need
from .sexpr import ch, edit, one, parse


_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?")
_FIELDS = ("X konumu", "Y konumu", "Z konumu", "X dönüşü", "Y dönüşü", "Z dönüşü")


def validate_pose(values):
    """Accept six numeric entries, allowing Turkish decimal separators in the UI."""
    error = "Üç konum ve üç dönüş değeri girin."
    need(not isinstance(values, (str, bytes)), error)
    try:
        values = tuple(values)
    except TypeError:
        raise ValueError(error) from None
    need(len(values) == 6, error)
    result = []
    for index, (label, raw) in enumerate(zip(_FIELDS, values)):
        text = str(raw).strip()
        need(_NUMBER.fullmatch(text), f"{label} için geçerli bir sayı girin.")
        value = float(text.replace(",", "."))
        limit, unit = (10000, "mm") if index < 3 else (3600, "°")
        need(math.isfinite(value) and abs(value) <= limit,
             f"{label} −{limit} ile {limit} {unit} arasında olmalı.")
        result.append(value)
    return tuple(result)


def _model_pose(text):
    # A leading BOM counts as a character in the spans used for surgical edits.
    root = parse(" " + text[1:] if text.startswith("\ufeff") else text)
    need(root and root[0] == "footprint", "Geçerli bir KiCad footprint dosyası gerekli.")
    model = one(root, "model")
    need(len(model) >= 2 and isinstance(model[1], str) and model[1].strip(),
         "Footprint içinde 3B model bulunamadı.")
    need(not ch(model, "at"), "Eski 3B model konum biçimi desteklenmiyor. Footprint'i KiCad ile güncelleyin.")
    groups, values = [], []
    for key in ("offset", "rotate"):
        nodes = ch(model, key)
        if not nodes:
            groups.append(())
            values.extend((0, 0, 0))
            continue
        xyz = one(nodes[0], "xyz")
        need(len(nodes) == 1 and len(nodes[0]) == 2 and len(xyz) == 4
             and all(isinstance(atom, str) and "," not in atom for atom in xyz[1:]),
             f"3B modelin {key} alanı geçersiz.")
        groups.append(xyz[1:])
        values.extend(text[atom.start:atom.end] for atom in xyz[1:])
    return model, groups, validate_pose(values)


def read_pose(text: str):
    """Return x, y, z, rx, ry, rz, defaulting missing transforms to zero."""
    return _model_pose(text)[2]


def _number(value):
    # Emit plain, unquoted decimal atoms, including for small offsets.
    return format(Decimal(str(value)), "f").removesuffix(".0") if value else "0"


def with_pose(text: str, pose):
    """Edit only changed coordinates, preserving other model clauses and drawings."""
    desired = validate_pose(pose)
    model, groups, current = _model_pose(text)
    if current == desired:
        return text
    changes = []
    for start, key, atoms in ((0, "offset", groups[0]), (3, "rotate", groups[1])):
        old, new = current[start:start + 3], desired[start:start + 3]
        if old == new:
            continue
        if atoms:
            changes.extend((atom.start, atom.end, _number(value))
                           for atom, prev, value in zip(atoms, old, new) if prev != value)
        else:
            pos = model[1].end if key == "offset" else model[-1].end
            xyz = " ".join(_number(value) for value in new)
            changes.append((pos, pos, f" ({key} (xyz {xyz}))"))
    return edit(text, changes)
