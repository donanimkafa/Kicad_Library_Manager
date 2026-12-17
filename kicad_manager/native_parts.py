"""Read and write part fields in native KiCad libraries."""

from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from uuid import uuid4
import json

from .common import HOME, apply_files, content_hash, digest, kicad_share, kid, need, q
from .custom_properties import read_properties, update_properties
from .geometry import symbol_source
from .kicad_assets import file_version, find_asset_library
from .library_tables import env_for, expand
from .model_pose import read_pose, with_pose
from .sexpr import ch, drop, edit, field, one, parse, prop, raw, sub, symtext, v
from .symbol_library import SymbolLibrary, append_nodes, property_text
from .storage_layout import workspace_model


PROPERTIES = {"resistance": "Value", "maker": "Manufacturer", "mpn": "MPN", "lcsc": "LCSC",
              "digikey": "DigiKey", "mouser": "Mouser", "part_code": "Part Code", "datasheet": "Datasheet"}


def is_native(path):
    return path is not None and Path(path).suffix.lower() in (".kicad_sym", ".pretty")


def native_snapshot(path):
    store = NativeParts(path)
    parts = {key: dict(row, id=key, category=path.stem, display_name=key if store.symbols else "")
             for key, row in store.records.items()}
    return SimpleNamespace(cat=digest(str(path.resolve()).casefold())[:20], parts=parts,
                           cats=[path.stem], src={}, libs={})


def native_asset(path, kind, alias):
    if not alias or Path(alias).name != alias or ":" in alias:
        return None
    suffix = ".kicad_sym" if kind == "symbols" else ".pretty"
    candidate = path.parent.parent / kind / (alias + suffix)
    return candidate if candidate.exists() else None


def _alternative_names(value, key):
    links = json.loads(value or "[]")
    need(isinstance(links, list) and all(isinstance(item, str) for item in links),
         f"Geçersiz alternatif parça listesi: {key}")
    return set(links)


def _alternative_change(node, links):
    value = json.dumps(sorted(links), ensure_ascii=False)
    existing = prop(node, "KPM Alternatives")
    if existing:
        return sub(existing[2], value)
    pos = node.end - 1
    return pos, pos, "\n" + property_text("KPM Alternatives", value) + "\n"


class NativeParts:
    def __init__(self, path):
        self.path = Path(path)
        self.symbols = SymbolLibrary(path) if self.path.suffix.lower() == ".kicad_sym" else None
        self.kind = "symbol" if self.symbols else "footprint"
        self.properties = dict(PROPERTIES)
        self.properties["alternatives"] = "KPM Alternatives"
        if self.symbols:
            self.properties.update(footprint="Footprint", description="Description", model_3d="3D Model", reference="Reference")
        else:
            need(self.path.is_dir(), "Footprint kütüphanesi bulunamadı.")
            self.properties["symbol"] = "Symbol"
        self.records = {}
        self.files = {}
        self.file_versions = {}
        self.reload()

    def direct_properties(self, node):
        direct = {item[1].casefold(): item[2] for item in ch(node, "property") if len(item) > 2}
        return {key: direct[label.casefold()] for key, label in self.properties.items()
                if label.casefold() in direct}

    def reload(self):
        if not self.symbols:
            self.reload_footprints()
            return
        records = {}
        visiting = set()

        def resolve(key):
            if key in records:
                return records[key]
            need(key not in visiting, f"Döngüsel sembol kalıtımı: {key}")
            visiting.add(key)
            node = self.symbols.symbols[key]
            parent = v(node, "extends")
            if parent:
                need(parent in self.symbols.symbols, f"Temel sembol bulunamadı: {parent}")
                values = resolve(parent).copy()
                values["alternatives"] = ""
            else:
                values = dict.fromkeys(self.properties, "")
            values.update(self.direct_properties(node))
            values["symbol"] = f"{self.path.stem}:{key}"
            values["custom_properties"] = read_properties(node)
            visiting.remove(key)
            records[key] = values
            return values

        self.records = {key: resolve(key) for key in self.symbols.symbols}

    def reload_footprints(self):
        records, files, versions = {}, {}, {}
        for path in sorted(self.path.glob("*.kicad_mod")):
            key = path.name
            versions[key] = file_version(path)
            if self.file_versions.get(key) == versions[key]:
                files[key], records[key] = self.files[key], self.records[key]
                continue
            files[key] = path.read_bytes()
            node = parse(files[key].decode("utf-8-sig"))
            need(node and node[0] == "footprint", f"Geçersiz footprint: {path}")
            values = dict.fromkeys(self.properties, "")
            values.update(self.direct_properties(node))
            values.update(footprint=f"{self.path.stem}:{path.stem}",
                          description=v(node, "descr"), model_3d=v(node, "model"),
                          models=tuple(model[1] for model in ch(node, "model")))
            records[key] = values
        self.records, self.files, self.file_versions = records, files, versions

    def source_path(self, ref, choice=None):
        alias, sep, name = ref.partition(":")
        need(sep and alias and name and not any(c in alias+name for c in '/\\:') and alias not in (".", ".."),
             "Kaynak kütüphaneyi Kütüphane:Parça biçiminde seçin.")
        folder = choice.library if choice else self.path.parent / (alias + self.path.suffix)
        if choice:
            need(choice.ref == ref and folder.suffix.lower() == self.path.suffix.lower(),
                 "Seçilen kaynak kütüphane değişti. Yeniden seçin.")
        elif not folder.exists():
            folder = find_asset_library(alias, "symbols" if self.symbols else "footprints", self.path.parent, kicad_share())
        need(folder and folder.exists(), f"Kaynak kütüphane bulunamadı: {alias}")
        return folder if self.symbols else folder / (name + ".kicad_mod")

    def render(self, selected, name, values, *, duplicate=False, model_files=None, choice=None):
        need(name and name == name.strip() and name not in (".", "..") and not name.endswith(".") and
             not PureWindowsPath(name).is_reserved() and not any(c in '<>:"/\\|?*' or ord(c)<32 for c in name),
             "Geçerli bir parça adı girin.")
        key = name if self.symbols else name + ".kicad_mod"
        need(selected is None or selected in self.records, "Seçili parça bulunamadı. Kütüphaneyi yeniden açın.")
        need(self.symbols or selected in (None, key), "Kayıtlı footprint dosyasının adı değiştirilemez.")
        need(selected == key or key not in self.records, "Bu parça adı zaten kullanılıyor.")
        previous = self.records.get(selected, {})
        ref = values.get(self.kind, previous.get(self.kind, ""))
        source = None
        if selected and choice:
            # A confirmed drawing replacement keeps the target's local alternative links.
            values = dict(values, alternatives=previous.get("alternatives", ""))
            selected = None
        if selected:
            need(ref == previous[self.kind] or (self.symbols and ref == f"{self.path.stem}:{name}"),
                 "Mevcut parçanın çizimini değiştirmek için yeni bir taslak açın.")
            if self.symbols:
                original = self.symbols.symbols[selected]
                text = (raw(self.symbols.text, original) if key == selected
                        else symtext(self.symbols.text, original, name))
            else:
                text = self.files[key].decode("utf-8-sig")
        elif ref:
            source = self.source_path(ref, choice)
            if self.symbols:
                if source.resolve() != self.symbols.path:
                    self.symbols.check_source_version(SymbolLibrary(source))
                text, node = symbol_source(source, ref.partition(":")[2])
                text = symtext(text, node, name)
            else:
                text = source.read_text(encoding="utf-8-sig")
                text = edit(text, [sub(parse(text)[1], name)])
        elif self.symbols:
            text = (f'(symbol {q(name)} (in_bom yes) (on_board yes) ' + property_text("Reference", "U")
                    + f' (symbol {q(name+"_1_1")}))')
        else:
            text = f'(footprint {q(name)} (version 20260206) (generator "kicad_manager") (layer "F.Cu"))'
        node = parse(text)
        changes, additions = [], []
        for k, label in self.properties.items():
            if k == "alternatives" and k not in values:
                continue
            value = values.get(k, "")
            if selected and (k not in values or value == previous[k]):
                continue
            old = prop(node, label)
            if not selected and not value and old and (not duplicate or k not in values):
                continue
            if old:
                changes.append(sub(old[2], value))
            elif value or (selected and self.symbols and v(node, "extends")):
                additions.append(property_text(label, value) if self.symbols else
                                 f'(property {q(label)} {q(value)} (at 0 0) (layer "F.Fab") (hide yes) (effects (font (size 1 1))))')
        if not self.symbols:
            for tag, key_name in (("descr", "description"), ("model", "model_3d")):
                if tag == "model" and "models" in values:
                    models = list(ch(node, "model"))
                    paths = values["models"]
                    for index, model in enumerate(models):
                        path = paths[index] if index < len(paths) else ""
                        if not path:
                            changes.append(drop(model))
                        elif path != model[1]:
                            changes.append(sub(model[1], path))
                    additions.extend(f"(model {q(path)})" for path in paths[len(models):] if path)
                    continue
                if selected and key_name not in values:
                    continue
                value = values.get(key_name, "")
                old = one(node, tag)
                if not selected and not value and old and (not duplicate or key_name not in values):
                    continue
                if old and value != old[1]:
                    changes.append(sub(old[1], value) if value else drop(old))
                elif not old and value:
                    additions.append(f'({tag} {q(value)})')
        if additions:
            changes.append((node.end-1, node.end-1, "\n"+"\n".join(additions)+"\n"))
        updated = edit(text, changes)
        if self.symbols and "custom_properties" in values:
            updated = update_properties(updated, values["custom_properties"],
                                        original=previous.get("custom_properties", {}))
        if "model_pose" in values:
            need(selected and not self.symbols and v(parse(updated), "model") == self.records[key]["model_3d"],
                 "Footprint veya 3B model değişti. Önce kaydedip yeniden hizalayın.")
            updated = with_pose(updated, values["model_pose"])
        if not self.symbols and source and source.parent.resolve() != self.path.resolve():
            updated = self.collect_relative_models(source, updated, model_files if model_files is not None else {})
        return key, updated

    def _renamed_symbol(self, selected, name, updated):
        """Rewrite local dependencies alongside the renamed drawing, in one library write."""
        lib = self.symbols
        edited = parse(updated)
        outgoing = _alternative_names(field(edited, "KPM Alternatives"), selected)
        renamed_links = outgoing - {selected, name}
        changes = []
        for other, node in lib.symbols.items():
            if other == selected:
                continue
            if v(node, "extends") == selected:
                changes.append(sub(one(node, "extends")[1], name))
            links = self.alternatives(other)
            if selected not in links and other not in outgoing:
                continue
            # AlternativesDialog stores each pair on the lexicographically first symbol.
            revised = links - {selected}
            if other < name:
                revised.add(name)
                renamed_links.discard(other)
            else:
                renamed_links.add(other)
            if revised != links:
                changes.append(_alternative_change(node, revised))
        if outgoing != renamed_links:
            updated = edit(updated, [_alternative_change(edited, renamed_links)])
        old = lib.symbols[selected]
        changes.append((old.start, old.end, updated))
        return edit(lib.text, changes)

    def save(self, selected, name, values, *, duplicate=False, choice=None):
        model_files = {}
        key, updated = self.render(selected, name, values, duplicate=duplicate, model_files=model_files, choice=choice)
        if self.symbols:
            lib = self.symbols
            if selected and selected != key:
                content = self._renamed_symbol(selected, key, updated)
            elif selected:
                original = lib.symbols[selected]
                content = edit(lib.text, [(original.start, original.end, updated)])
            else:
                content = append_nodes(lib.text, lib.root, [updated])
            lib._save(content)
        else:
            encoding = "utf-8-sig" if self.files.get(key, b"").startswith(b"\xef\xbb\xbf") else "utf-8"
            self.write_file(key, updated.encode(encoding), model_files)
        self.reload()
        return key

    def footprint_changes(self, source):
        target = self.path / source.name
        need(not target.exists(), "Footprint zaten var.")
        data = source.read_bytes()
        text = data.decode("utf-8-sig")
        files = {}
        updated = self.collect_relative_models(source, text, files)
        files[target] = updated.encode("utf8") if updated != text else data
        return files

    def import_footprint(self, source):
        files = self.footprint_changes(source)
        apply_files(files, HOME / "footprint-backups" / uuid4().hex)
        self.reload()
        return source.name

    def collect_relative_models(self, source, text, files):
        node = parse(text)
        need(node[0] == "footprint", "Geçerli bir footprint seçin.")
        edits = []
        for model in ch(node, "model"):
            need(len(model) > 1 and isinstance(model[1], str), "Geçersiz 3B model bağlantısı.")
            reference = model[1]
            if not reference or "${" in reference or reference.startswith("kicad-embed://") or Path(reference).is_absolute():
                continue
            origin = (source.parent / reference.replace("\\", "/")).resolve()
            need(origin.is_file(), f"Kaynak 3B model bulunamadı: {origin}")
            checksum = content_hash(origin)
            destination = self.path.parent.parent / "models" / checksum / origin.name
            if destination.exists():
                need(content_hash(destination) == checksum, f"Hedef 3B model değişmiş: {destination}")
            else:
                files[destination] = origin
            edits.append(sub(model[1], destination.resolve().as_posix()))
        return edit(text, edits)

    def model_path(self, key, reference, env=None):
        owner = self.path if self.symbols else self.path / key
        root = self.path.parent.parent
        path = workspace_model(reference, owner, root)
        if "${" in str(path):
            if env is None:
                env, _ = env_for(root, kid())
            path = expand(reference, env, owner.parent)
        return path

    def model_for_alignment(self, key):
        need(key in self.files, "Önce kayıtlı bir footprint seçin.")
        footprint = self.path / key
        need(footprint.read_bytes() == self.files[key], "Footprint değişti. Kütüphaneyi yeniden açın.")
        reference = self.records[key]["model_3d"]
        need(reference and not reference.startswith("kicad-embed://"), "Önce bir 3B model dosyası bağlayıp kaydedin.")
        model = self.model_path(key, reference)
        need(model.is_file(), f"3B model dosyası bulunamadı · {model.name}")
        return footprint, model, read_pose(self.files[key].decode("utf-8-sig"))

    def missing_models(self):
        root = self.path.parent.parent
        env, _ = env_for(root, kid())
        issues = []
        for key, row in self.records.items():
            references = ([row["model_3d"]] if self.symbols else
                          [item[1] for item in ch(parse(self.files[key].decode("utf-8-sig")), "model")])
            for reference in references:
                if not reference or reference.startswith("kicad-embed://"):
                    continue
                if not self.model_path(key, reference, env).is_file():
                    issues.append(f"{key} · 3B model bulunamadı: {reference}")
        return issues

    def alternatives(self, key):
        return _alternative_names(self.records[key].get("alternatives"), key)

    def write_file(self, key, data, model_files):
        target = self.path / key
        current = target.read_bytes() if target.exists() else None
        need(current == self.files.get(key), "Footprint dosyası değişti. Kütüphaneyi yeniden açın.")
        apply_files({**model_files, target: data}, HOME / "footprint-backups" / uuid4().hex)

    def remove(self, key):
        linked = {}
        for other in self.records.keys() - {key}:
            links = self.alternatives(other)
            if key in links:
                linked[other] = json.dumps(sorted(links - {key}), ensure_ascii=False)
        if self.symbols:
            lib = self.symbols
            need(not any(v(node, "extends") == key for node in lib.symbols.values()),
                 "Bu sembolden türetilen semboller var.")
            changes = [drop(lib.symbols[key])]
            for other, value in linked.items():
                changes.append(sub(prop(lib.symbols[other], "KPM Alternatives")[2], value))
            lib._save(edit(lib.text, changes))
        else:
            changes = {self.path / key: None}
            for other, value in linked.items():
                text = self.files[other].decode("utf-8-sig")
                item = prop(parse(text), "KPM Alternatives")
                changes[self.path / other] = edit(text, [sub(item[2], value)]).encode()
            current = {p.name for p in self.path.glob("*.kicad_mod")}
            need(current == self.files.keys() and all((self.path / name).read_bytes() == data
                 for name, data in self.files.items()), "Kütüphane değişti. Yeniden açın.")
            apply_files(changes, HOME / "footprint-backups" / uuid4().hex)
        self.reload()
