"""Plan part identities and drawing reuse independently."""

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .catalog_data import TECH
from .common import digest, local, norm, read
from .geometry import canonical, fp_rules, geom, safe_model, symbol_ranges, symbol_source
from .library_tables import expand
from .storage_layout import asset_root
from .sexpr import N, ch, parse, v

KINDS = {"sym": ("symbol", "symbols"), "fp": ("footprint", "footprints")}
CODES = ("lcsc", "mouser", "digikey")


def value_key(value):
    return "".join(str(value or "").split()).replace("µ", "u").replace("μ", "u")


def local_ipn(symbol_id, catalog_id, aliases=None):
    library, sep, part = symbol_id.partition(":Parts/")
    if aliases is None:
        aliases = (f"KPY_{catalog_id}_Catalog",)
    if sep and library in aliases:
        return part
    return ""


def symbol_flags(node):
    defaults = {"in_bom": "yes", "on_board": "yes", "in_pos_files": "yes",
                "exclude_from_sim": "no", "duplicate_pin_numbers_are_jumpers": "no"}
    return tuple(v(node, field, default) for field, default in defaults.items())


def drawing_key(kind, node, shape=None):
    if not node:
        return None
    if kind == "sym":
        pins, _, drawing, _ = shape or geom(node, None)
        return (tuple(pins), drawing, symbol_flags(node)) if pins else None
    _, pads, _, drawing = shape or geom(None, node)
    return (tuple(pads), drawing, tuple(fp_rules(node))) if pads else None


def model_transform(node):
    return [canonical(N(model[2:])) for model in ch(node or [], "model")]


class ModelComparison:
    def __init__(self):
        self.hashes = {}

    def hash(self, path):
        path = path.resolve()
        info = path.stat()
        signature = (info.st_mtime_ns, info.st_size)
        if path not in self.hashes or self.hashes[path][0] != signature:
            self.hashes[path] = signature, digest(path.read_bytes())
        return self.hashes[path][1]

    def equal(self, first, second):
        try:
            return (first.resolve() == second.resolve() and first.is_file()) or self.hash(first) == self.hash(second)
        except OSError:
            return False

    def fits(self, row, asset, *, compare_override=False):
        override = getattr(row, "model_override", None)
        if override and not compare_override:
            return False
        expected = list(row.models)
        if override:
            expected[:1] = [(str(override), override)]
        if not expected:
            return not compare_override or not asset.models
        left_transforms = model_transform(row.fp)
        right_transforms = model_transform(asset.node)
        if not (override and not left_transforms and len(right_transforms) == 1 and not right_transforms[0]):
            if left_transforms != right_transforms:
                return False
        if len(expected) != len(asset.models):
            return False
        for (old, left), (new, right) in zip(expected, asset.models):
            if left and right:
                if not self.equal(left, right):
                    return False
            elif left or old.replace("\\", "/") != new.replace("\\", "/"):
                # The source file is missing. A basename alone is insufficient.
                return False
        return True


@dataclass
class Drawing:
    kind: str
    ref: str
    file: Path
    text: str
    node: list
    shape: tuple
    models: list
    central: bool

    @property
    def key(self):
        return drawing_key(self.kind, self.node, self.shape)


@dataclass
class Plan:
    mode: str
    symbol: Drawing | None = None
    footprint: Drawing | None = None
    ipn: str = ""
    repair_fields: tuple = ()
    conflicts: tuple = ()
    missing: tuple = ()
    reason: str = ""
    copy_globals: bool = False

    @property
    def requires_review(self):
        return self.mode == "repair" or bool(self.conflicts)

    def labels(self, row):
        db = {"new": "Yeni IPN", "reuse": "Mevcut IPN", "repair": "Onarım", "blocked": "İncele"}[self.mode]
        if self.ipn:
            db += f" · {self.ipn}"
        def drawing(source, label):
            if source:
                action = "Merkeze al" if self.copy_globals and not source.central else "Kullan"
                return f"{action} · {source.ref}"
            return "Eksik" if label in self.missing else "Projeden ekle"
        if self.mode == "blocked":
            model = "—"
        else:
            models = self.footprint.models if self.footprint else row.models
            states = [safe_model(row.model_override)] if row.model_override else []
            states += [safe_model(path) for _, path in models[(1 if row.model_override else 0):]]
            keep = self.footprint and (self.footprint.central or not self.copy_globals
                                       or (self.mode == "repair" and "footprint" not in self.repair_fields))
            model = "Mevcut bağlantı" if any(states) and keep else (
                "Dosya veya bağlantı" if any(states) else "Eksik" if states else "Yok"
            )
            if any(states) and not all(states):
                model = "Kısmi"
        symbol = drawing(self.symbol, "symbol") if self.mode != "blocked" else "—"
        footprint = drawing(self.footprint, "footprint") if self.mode != "blocked" else "—"
        if self.mode == "repair":
            if "symbol" not in self.repair_fields:
                symbol = "Kullan · " + self.symbol.ref
            if "footprint" not in self.repair_fields:
                footprint = "Kullan · " + self.footprint.ref
        return (", ".join(row.refs), db, symbol, footprint, model, self.reason or " / ".join(self.conflicts))


class ReuseIndex:
    def __init__(self, session, root, libraries, parts):
        self.session = session
        self.root = root
        self.parts = parts
        self.libraries = libraries
        self.cache = {}
        self.by_shape = defaultdict(list)
        self.by_name = defaultdict(list)
        self.indexed = set()
        self.models = ModelComparison()
        # Index only the managed files here. KiCad's global index already handles stock libraries.
        for alias, (folder_name, file) in libraries.items():
            kind = {"symbols": "sym", "footprints": "fp"}.get(folder_name)
            if not kind or not file or Path(file).name != file:
                continue
            folder = root / folder_name / file
            try:
                names = symbol_ranges(folder) if kind == "sym" else [p.stem for p in folder.glob("*.kicad_mod")]
                for name in names:
                    self.index(self.resolve(kind, f"{alias}:{name}"))
            except (OSError, ValueError):
                continue
        self.commercial = defaultdict(set)
        for ipn, part in parts.items():
            self.add_part(ipn, part)
            for kind, (field, _) in KINDS.items():
                self.index(self.resolve(kind, part[field]))

    def index(self, asset):
        if asset and asset.key:
            token = asset.kind, asset.ref
            if token in self.indexed:
                return
            self.indexed.add(token)
            self.by_shape[asset.kind, asset.key].append(asset)
            self.by_name[asset.kind, asset.ref.partition(":")[2].casefold()].append(asset)

    def add_part(self, ipn, part):
        self.parts[ipn] = part
        self.commercial["ipn", norm(ipn)].add(ipn)
        for field in (*CODES, "mpn"):
            if norm(part.get(field)):
                self.commercial[field, norm(part[field])].add(ipn)

    def add_file(self, kind, reference, folder):
        alias = reference.partition(":")[0]
        self.libraries[alias] = (KINDS[kind][1], folder.name)
        self.cache.pop((kind, reference), None)
        self.index(self.resolve(kind, reference))

    def resolve(self, kind, ref):
        token = kind, ref
        if token in self.cache:
            return self.cache[token]
        alias, separator, name = ref.partition(":")
        managed = self.libraries.get(alias)
        asset = None
        try:
            if not separator or not name:
                return None
            if managed:
                folder, filename = managed
                if folder != KINDS[kind][1] or Path(filename).name != filename:
                    return None
                path = self.root / folder / filename
                if kind == "fp":
                    if Path(name).name != name:
                        return None
                    path = path / (name + ".kicad_mod")
            else:
                path = self.session.global_index.paths[kind].get(ref)
                if not path:
                    return None
                projected = self.session.P.libs[kind].get(alias)
                actual = path if kind == "sym" else path.parent
                if projected and (projected[0] != "KiCad" or projected[1].resolve() != actual.resolve()):
                    return None
            if kind == "sym":
                text, node = symbol_source(path, name)
                models = []
            else:
                text = read(path)
                node = parse(text)
                if node[0] != "footprint":
                    return None
                models = []
                for child in ch(node, "model"):
                    uri = str(child[1])
                    base = self.session.base if managed else self.session.P.root
                    env = self.session.env if managed else self.session.P.env
                    model = expand(uri, env, base).resolve()
                    model_dir = asset_root(self.session.base) / "models"
                    if managed and local(model, model_dir):
                        model = self.root / "models" / model.relative_to(model_dir.resolve())
                    models.append((uri, model if model.is_file() else None))
            asset = Drawing(kind, ref, path, text, node, geom(node, None) if kind == "sym" else geom(None, node), models, bool(managed))
        except (OSError, ValueError, IndexError, KeyError, TypeError):
            pass
        finally:
            self.cache[token] = asset
        return asset

    def compatible(self, row, kind, asset):
        node = row.sym if kind == "sym" else row.fp
        key = drawing_key(kind, node, row.geo)
        return asset and key and key == asset.key and (
            kind == "sym" or self.models.fits(row, asset)
        )

    def part_identity(self, row):
        data = row.data
        hit = set()
        candidate = local_ipn(row.sid, self.session.snap.cat, getattr(self.session, "catalog_aliases", None))
        if candidate:
            hit.update(self.commercial["ipn", norm(candidate)])
        for field in CODES:
            if norm(data.get(field)):
                hit.update(self.commercial[field, norm(data[field])])
        mpns = self.commercial["mpn", norm(data.get("mpn"))]
        maker = norm(data.get("maker"))
        exact = {ipn for ipn in mpns if maker and norm(self.parts[ipn].get("maker")) == maker}
        hit.update(exact)
        if len(hit) > 1:
            return "", "Ticari kimlikler birden fazla IPN gösteriyor • " + ", ".join(sorted(hit))
        if not hit:
            uncertain = [ipn for ipn in mpns if not maker or not norm(self.parts[ipn].get("maker"))]
            if uncertain:
                return "", "MPN mevcut. Üreticiyi doğrulayın • " + ", ".join(sorted(uncertain))
            return "", ""
        ipn = hit.pop()
        part = self.parts[ipn]
        differences = [field for field in ("mpn", "maker", *CODES, *TECH)
                       if norm(data.get(field)) and norm(part.get(field)) and norm(data[field]) != norm(part[field])]
        if value_key(data.get("resistance")) != value_key(part["resistance"]):
            differences.append("değer")
        if differences:
            return ipn, "Mevcut kayıtta bilgi farkı • " + ", ".join(differences)
        return ipn, ""

    def select(self, row, kind, preferred="", *, force_central=False):
        field, _ = KINDS[kind]
        node = row.sym if kind == "sym" else row.fp
        key = drawing_key(kind, node, row.geo)
        original = row.sid if kind == "sym" else row.fid
        selected_ipn = row.use_symbol if kind == "sym" else row.use_fp
        if selected_ipn and selected_ipn in self.parts:
            preferred = self.parts[selected_ipn][field]
        if preferred:
            asset = self.resolve(kind, preferred)
            if self.compatible(row, kind, asset) and (asset.central or not force_central):
                return asset, ""
        known = self.by_shape[kind, key]
        for asset in sorted(known, key=lambda asset: (not asset.central, asset.ref != original, asset.ref)):
            if (asset.central or not force_central) and self.compatible(row, kind, asset):
                return asset, ""
        chosen = row.links.get(kind)
        name = original.partition(":")[2].casefold()
        named = self.session.global_index.byname[kind].get(name, ())
        discovered = [a.ref for a in row.global_hits.get(kind, ())]
        refs = list(dict.fromkeys(filter(None, (preferred, chosen, original, *named, *discovered))))
        candidates = [self.resolve(kind, ref) for ref in refs]
        if force_central:
            candidates.extend(a for a in known if not a.central)
        for asset in candidates:
            if self.compatible(row, kind, asset):
                return asset, ""
        same_name = [a for a in candidates if a and a.ref.partition(":")[2].casefold() == name]
        same_name.extend(self.by_name[kind, name])
        if same_name:
            if kind == "fp" and any(a.key == key for a in same_name):
                return None, "Footprint aynı, 3D yerleşimi veya model bağlantısı farklı"
            return None, ("Sembol" if kind == "sym" else "Footprint") + " adı aynı, çizim farklı"
        return None, ""

    def plan(self, row, *, copy_globals=False):
        missing = tuple(field for field, value in (("symbol", row.sym), ("footprint", row.fp),
                                                     ("değer", row.data.get("resistance"))) if not value)
        if missing:
            reason = "Eksik kaynak • " + ", ".join(missing)
            if row.fp and not row.sym:
                reason += ". Footprint, Yerel onarım ile kurtarılabilir."
            return Plan("blocked", missing=missing, reason=reason)
        ipn, reason = self.part_identity(row)
        if reason:
            return Plan("blocked", ipn=ipn, reason=reason)
        part = self.parts.get(ipn, {})
        repair_fields = []
        drawings = {}
        conflicts = []
        for kind, (field, _) in KINDS.items():
            reference = part.get(field) or ""
            asset = self.resolve(kind, reference) if reference else None
            if ipn and asset:
                if not self.compatible(row, kind, asset):
                    return Plan("blocked", ipn=ipn, reason=f"Mevcut IPN için {field} veya model farkı. Karşılaştırarak inceleyin.")
                drawings[kind] = asset
            else:
                if ipn:
                    repair_fields.append(field)
                drawings[kind], conflict = self.select(row, kind, reference, force_central=copy_globals)
                if conflict:
                    conflicts.append(conflict)
        mode = "repair" if repair_fields else "reuse" if ipn else "new"
        return Plan(mode, drawings["sym"], drawings["fp"], ipn, tuple(repair_fields),
                    tuple(conflicts), copy_globals=copy_globals and mode != "reuse")
