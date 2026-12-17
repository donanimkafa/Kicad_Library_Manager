"""User-defined fields on an individual KiCad library symbol."""

from collections.abc import Mapping
from unicodedata import normalize

from .common import need
from .sexpr import ch, drop, edit, one, parse, sub
from .symbol_library import FIELDS, property_text


def _key(name):
    return normalize("NFC", name.strip()).casefold().replace("i\u0307", "i")


_MANAGED = {_key(name) for name in (*FIELDS, "Manufacturer", "MPN", "LCSC", "DigiKey",
                                    "Mouser", "Part Code", "3D Model", "Symbol")}


def _reserved(key):
    return key in _MANAGED or key.startswith(("ki_", "kpm ", "kpm_", "kpy_"))


def _custom_nodes(node):
    # Children representing graphical units and managed fields stay untouched.
    for item in ch(node, "property"):
        if len(item) < 3 or not isinstance(item[1], str) or not isinstance(item[2], str):
            continue
        key = _key(item[1])
        if key and not _reserved(key) and item[1].isprintable():
            yield item


def read_properties(node):
    """Read only the custom properties defined directly on this symbol."""
    return {str(item[1]): str(item[2]) for item in _custom_nodes(node)}


def validate_properties(rows):
    """Validate the ordered rows from the editor before collapsing them to a dict."""
    if isinstance(rows, Mapping):
        rows = rows.items()
    result, seen = {}, set()
    for row in rows:
        need(isinstance(row, (list, tuple)) and len(row) == 2
             and all(isinstance(x, str) for x in row), "Özellik adı ve değeri metin olmalı.")
        name, value = row
        if not name.strip() and not value.strip():
            continue
        need(name.strip() and name.isprintable(), "Geçerli bir özellik adı girin.")
        name = name.strip()
        key = _key(name)
        need(not _reserved(key), f"“{name}” adı KiCad veya uygulama tarafından kullanılıyor.")
        need(key not in seen, f"“{name}” özelliği birden fazla girildi.")
        need("\x00" not in value, f"“{name}” değeri geçersiz bir karakter içeriyor.")
        seen.add(key)
        result[name] = value
    return result


def update_properties(text, properties, *, original=None):
    """Apply a full form. Pass its original fields to preserve unseen fields on a new drawing."""
    node = parse(" " + text[1:] if text.startswith("\ufeff") else text)
    need(len(node) > 1 and node[0] == "symbol", "Bir KiCad sembolü gerekli.")
    desired = {_key(k): (k, v) for k, v in validate_properties(properties).items()}
    previous = {_key(k) for k in original} if original is not None else None
    changes, seen = [], set()
    for item in _custom_nodes(node):
        key = _key(item[1])
        if key not in desired and previous is not None and key not in previous:
            continue
        need(key not in seen, f"Kaynak sembolde “{item[1]}” özelliği birden fazla tanımlı.")
        seen.add(key)
        if key not in desired:
            changes.append(drop(item))
            continue
        name, value = desired[key]
        if item[1].strip() != name:
            changes.append(sub(item[1], name))
        if item[2] != value:
            changes.append(sub(item[2], value))
    additions = [property_text(*pair) for key, pair in desired.items() if key not in seen]
    if additions:
        fields = ch(node, "property")
        pos = (fields[-1] if fields else one(node, "extends") or node[1]).end
        newline = "\r\n" if "\r\n" in text else "\n"
        changes.append((pos, pos, newline + newline.join(additions)))
    return edit(text, changes)
