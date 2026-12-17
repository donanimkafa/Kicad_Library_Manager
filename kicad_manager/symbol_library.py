"""Direct editing of KiCad symbol libraries, independent of the catalog."""

from pathlib import Path
from uuid import uuid4

from .common import HOME, apply_files, need, q
from .sexpr import ch, drop, edit, field, parse, prop, raw, sub, v


VERSION = "20251024"
FIELDS = ("Reference", "Value", "Footprint", "Datasheet", "Description")


def property_text(key, value):
    visible = key in ("Reference", "Value")
    height = 2.54 if key == "Reference" else 0
    hidden = "" if visible else " (hide yes)"
    return (f'(property {q(key)} {q(value)} (at 0 {height} 0)'
            f' (effects (font (size 1.27 1.27)){hidden}))')


def append_nodes(text, node, snippets):
    pos = node.end - 1
    return edit(text, [(pos, pos, "\n" + "\n".join(snippets) + "\n")])


class SymbolLibrary:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self._load(self.path.read_bytes())

    @classmethod
    def create(cls, path):
        path = Path(path)
        need(path.suffix.lower() == ".kicad_sym", "Dosya uzantısı .kicad_sym olmalı.")
        with path.open("xb") as stream:
            stream.write(f'(kicad_symbol_lib (version {VERSION}) (generator "kicad_manager")\n)\n'.encode())
        return cls(path)

    def _load(self, data):
        text = data.decode("utf-8-sig")
        root = parse(text)
        need(root and root[0] == "kicad_symbol_lib", "Bu dosya bir KiCad sembol kütüphanesi değil.")
        nodes = ch(root, "symbol")
        symbols = {node[1]: node for node in nodes}
        need(len(symbols) == len(nodes), "Dosyada aynı adda birden fazla sembol var.")
        self.data, self.text, self.root, self.symbols = data, text, root, symbols

    def _save(self, text, files=None):
        need(self.path.read_bytes() == self.data,
             "Dosya başka bir uygulamada değişti. Kütüphaneyi yeniden açın.")
        need("20231120" <= v(self.root, "version") <= VERSION,
             "Bu sürümü düzenlemek için kütüphaneyi KiCad 10 Sembol Editörü ile güncelleyin.")
        encoding = "utf-8-sig" if self.data.startswith(b"\xef\xbb\xbf") else "utf-8"
        data = text.encode(encoding)
        if self.data != data or files:
            apply_files({**(files or {}), self.path: data}, HOME / "symbol-backups" / uuid4().hex)
            self._load(data)

    def add(self, name, values):
        need(name.strip() == name and name and all(c not in ':/\\' and ord(c) >= 32 for c in name),
             "Geçerli bir sembol adı girin.")
        need(name not in self.symbols, "Bu isimde bir sembol zaten var.")
        props = [property_text(key, values.get(key, "")) for key in FIELDS]
        snippet = (f'(symbol {q(name)} (in_bom yes) (on_board yes)\n' +
                   "\n".join(props) + f'\n(symbol {q(name + "_1_1")}))')
        self._save(append_nodes(self.text, self.root, [snippet]))

    def update(self, name, values):
        node = self.symbols[name]
        changes, additions = [], []
        for key in FIELDS:
            if key not in values or values[key] == field(node, key):
                continue
            existing = prop(node, key)
            if existing:
                changes.append(sub(existing[2], values[key]))
            else:
                additions.append(property_text(key, values[key]))
        if additions:
            pos = node.end - 1
            changes.append((pos, pos, "\n" + "\n".join(additions) + "\n"))
        self._save(edit(self.text, changes))

    def remove(self, name):
        dependents = [n for n, node in self.symbols.items() if v(node, "extends") == name]
        need(not dependents, "Bu sembolden türetilen semboller var: " + ", ".join(dependents))
        self._save(edit(self.text, [drop(self.symbols[name])]))

    def check_source_version(self, source):
        need(v(source.root, "version") <= v(self.root, "version"),
             "Kaynak dosya daha yeni. Hedefi önce KiCad Sembol Editörü ile güncelleyin.")

    def import_symbol(self, source, name, *, footprint=None, files=None):
        need(name not in self.symbols, "Bu isimde bir sembol zaten var.")
        self.check_source_version(source)
        snippets, seen = [], set()
        while name:
            need(name not in seen and name in source.symbols, "Kaynak sembolün temel sembol zinciri geçersiz.")
            seen.add(name)
            node = source.symbols[name]
            if name in self.symbols:
                need(self.symbols[name] == node, "Hedefte farklı bir temel sembol var: " + name)
            else:
                snippet = raw(source.text, node)
                if not snippets and footprint:
                    local = parse(snippet)
                    existing = prop(local, "Footprint")
                    if existing:
                        snippet = edit(snippet, [sub(existing[2], footprint)])
                    else:
                        pos = local[1].end
                        snippet = snippet[:pos] + " " + property_text("Footprint", footprint) + snippet[pos:]
                snippets.append(snippet)
            name = v(node, "extends")
        self._save(append_nodes(self.text, self.root, reversed(snippets)), files)
