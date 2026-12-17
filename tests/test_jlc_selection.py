"""JLC asset selections must survive preview cleanup without changing the download."""
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from unittest import TestCase, mock

from kicad_manager import jlc_import as jlc
from kicad_manager.catalog_data import registry_snapshot
from kicad_manager.catalog_store import prepare_catalog
from kicad_manager.common import content_hash
from kicad_manager.model_pose import read_pose
from kicad_manager.native_part_ui import NativePartWindow
from kicad_manager.sexpr import field, one, parse
from kicad_manager.storage_layout import asset_root, create_workspace
from kicad_manager.symbol_library import SymbolLibrary


class JlcSelectionTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for module in ("jlc_import", "catalog_assets", "native_parts", "symbol_library"):
            patch = mock.patch("kicad_manager." + module + ".HOME", self.root / "backup")
            patch.start()
            self.addCleanup(patch.stop)
        folder = self.root / "download"
        sym, fp = folder / "Converted.kicad_sym", folder / "Converted.pretty" / "Pkg.kicad_mod"
        fp.parent.mkdir(parents=True)
        sym.write_text('(kicad_symbol_lib (version 20251024) (symbol "IC" '
                       '(property "Value" "IC") (property "LCSC" "C123") (property "Footprint" "Original:Pkg")))')
        fp.write_text('(footprint "Pkg" (layer "F.Cu") (tags "Pkg C123") '
                      '(model "packages3d/Pkg.step" (offset (xyz 1 2 3))))')
        self.step = folder / "JLC.pretty" / "packages3d" / "Pkg.step"
        self.step.parent.mkdir(parents=True)
        self.step.write_bytes(b"ISO-10303-21;\nHEADER;")
        with mock.patch.object(jlc, "upgrade", return_value=(sym, fp)):
            rows, _, _ = jlc.prepare(folder, "C123")
        self.row, = rows

    def targets(self, name):
        root = create_workspace(self.root / name)
        sym, fp = root / "symbols" / "New.kicad_sym", root / "footprints" / "Pads.pretty"
        SymbolLibrary.create(sym)
        fp.mkdir()
        return sym, fp, root / "models"

    def test_every_native_selection_is_independent(self):
        original = self.row.local_fp.read_bytes(), self.row.local_symbol.read_bytes()
        for selection in product((True, False), repeat=3):
            if not any(selection):
                continue
            with self.subTest(selection=selection):
                use_sym, use_fp, use_step = selection
                sym, fp, models = self.targets(str(selection))
                links = {}
                result = jlc.transfer_selected(self.row, symbol=sym if use_sym else None,
                                               footprint=fp if use_fp else None,
                                               models=models if use_step else None, saved_assets=links)
                symbols = SymbolLibrary(sym).symbols
                target = fp / "Pkg.kicad_mod"
                saved = models / content_hash(self.step) / self.step.name
                self.assertEqual(links.get("symbol"), "New:IC" if use_sym else None)
                self.assertEqual(links.get("footprint"), "Pads:Pkg" if use_fp else None)
                self.assertEqual(links.get("model_3d"), saved.as_posix() if use_step else None)
                self.assertEqual(bool(symbols), use_sym)
                self.assertEqual(target.exists(), use_fp)
                self.assertEqual(list(models.rglob("*.step")), [saved] if use_step else [])
                if use_step:
                    self.assertEqual(saved.read_bytes(), self.step.read_bytes())
                if use_sym:
                    self.assertEqual(field(symbols["IC"], "Footprint"), "Pads:Pkg" if use_fp else "")
                    if use_step:
                        self.assertEqual(Path(field(symbols["IC"], "3D Model")), saved)
                    else:
                        self.assertFalse(field(symbols["IC"], "3D Model"))
                if use_fp:
                    model = one(parse(target.read_text("utf8")), "model")
                    self.assertEqual(bool(model), use_step)
                    if use_step:
                        self.assertEqual(Path(model[1]), saved)
                        self.assertEqual(one(model, "offset")[1][1:], ["1", "2", "3"])
                if not use_fp and not use_sym:
                    self.assertIn(str(saved), result)
                self.assertEqual((self.row.local_fp.read_bytes(), self.row.local_symbol.read_bytes()), original)

    def test_database_keeps_only_selected_assets(self):
        for use_fp, use_step in product((True, False), repeat=2):
            with self.subTest(footprint=use_fp, step=use_step):
                db, _ = prepare_catalog(self.root / f"DB-{use_fp}-{use_step}")
                links = {}
                jlc.transfer_selected(self.row, catalog=db, category="Sensors", symbol=True,
                                      footprint=use_fp, models=self.root / "models" if use_step else None,
                                      saved_assets=links)
                row, = registry_snapshot(db).parts.values()
                self.assertEqual(links["ipn"], row["id"])
                self.assertEqual(links["symbol"], row["symbol"])
                self.assertEqual(links.get("footprint"), row["footprint"] if use_fp else None)
                self.assertEqual(links.get("model_3d"), row["model_3d"] if use_step else None)
                self.assertEqual(row["lcsc"], "C123")
                self.assertTrue(row["symbol"])
                self.assertEqual(bool(row["footprint"]), use_fp)
                self.assertEqual(bool(row["model_3d"]), use_step)
                assets = asset_root(db.parent)
                self.assertEqual(bool(list(assets.rglob("*.step"))), use_step)
                self.assertEqual(bool(list(assets.rglob("*.kicad_mod"))), use_fp)
                if use_step:
                    self.assertEqual((db.parent / row["model_3d"]).read_bytes(), self.step.read_bytes())
                if use_fp:
                    fp, = assets.rglob("*.kicad_mod")
                    self.assertNotIn(str(self.root / "download").replace("\\", "/"), fp.read_text("utf8"))

    def test_alignment_survives_database_import_and_confirmed_update(self):
        db, _ = prepare_catalog(self.root / "Aligned")
        original = self.row.local_fp.read_bytes()
        opts = dict(catalog=db, category="IC", symbol=True, footprint=True, models=self.root / "models")
        first = (0, .1, .2, 15, 30, 45)
        jlc.transfer_selected(self.row, model_pose=first, **opts)
        def saved_pose():
            snapshot = registry_snapshot(db)
            component, = snapshot.parts.values()
            alias, _, name = component["footprint"].partition(":")
            kind, filename = snapshot.libs[alias]
            fp = asset_root(db.parent) / kind / filename / (name + ".kicad_mod")
            return read_pose(fp.read_text("utf8"))
        self.assertEqual(saved_pose(), first)
        updated = (0, 0, 0, 0, 0, -90)
        with self.assertRaises(jlc.ReplacementRequired) as prompt:
            jlc.transfer_selected(self.row, model_pose=updated, **opts)
        self.assertEqual(saved_pose(), first)
        jlc.transfer_selected(self.row, approved=prompt.exception.targets, model_pose=updated, **opts)
        self.assertEqual(saved_pose(), updated)
        self.assertEqual(self.row.local_fp.read_bytes(), original)

    def test_approved_update_uses_final_step_even_when_already_stored(self):
        sym, fp, models = self.targets("Update")
        jlc.transfer_selected(self.row, symbol=sym, footprint=fp, models=models)
        first = field(SymbolLibrary(sym).symbols["IC"], "3D Model")
        self.step.write_bytes(b"ISO-10303-21;\nHEADER;\nnew version")
        jlc.transfer_selected(self.row, models=models)
        expected = models / content_hash(self.step) / self.step.name
        with self.assertRaises(jlc.ReplacementRequired) as prompt:
            jlc.transfer_selected(self.row, symbol=sym, footprint=fp, models=models)
        jlc.transfer_selected(self.row, symbol=sym, footprint=fp, models=models, approved=prompt.exception.targets)
        self.step.unlink()
        updated = field(SymbolLibrary(sym).symbols["IC"], "3D Model")
        self.assertNotEqual(updated, first)
        self.assertEqual(Path(updated), expected)
        self.assertTrue(expected.is_file())
        self.assertEqual(updated, one(parse((fp / "Pkg.kicad_mod").read_text("utf8")), "model")[1])

    def test_legacy_symbol_uses_footprint_model_without_writing_on_open(self):
        sym, fp, models = self.targets("Legacy")
        sym.write_text('(kicad_symbol_lib (version 20251024) '
                       '(symbol "Buzzer" (property "Footprint" "Pads:Pkg"))'
                       '(symbol "Explicit" (property "Footprint" "Pads:Pkg") (property "3D Model" "custom.step"))'
                       '(symbol "Missing" (property "Footprint" "Pads:Missing")))')
        jlc.transfer_selected(self.row, footprint=fp, models=models)
        saved = models / content_hash(self.step) / self.step.name
        original = sym.read_bytes()
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        self.addCleanup(root.update_idletasks)
        form = NativePartWindow(root, sym, lambda: None)
        for key, expected in (("Buzzer", saved.as_posix()), ("Explicit", "custom.step"), ("Missing", "")):
            form.table.selection_set(key)
            form.load_selection(None)
            self.assertEqual(form.fields["model_3d"].get(), expected)
            self.assertEqual(form.form_state(), form.clean_state)
        self.assertEqual(sym.read_bytes(), original)

    def test_duplicate_symbol_missing_model_and_empty_selection_write_nothing_extra(self):
        sym, fp, models = self.targets("Base")
        jlc.transfer_selected(self.row, symbol=sym)
        before = sym.read_bytes()
        for selection in ({}, {"symbol": sym, "models": models}, {"symbol": sym, "footprint": fp, "models": models}):
            with self.assertRaises(ValueError):
                jlc.transfer_selected(self.row, **selection)
        self.step.unlink()
        self.assertEqual(jlc.model_paths(self.row), ())
        with self.assertRaisesRegex(ValueError, "STEP"):
            jlc.transfer_selected(self.row, footprint=fp, models=models)
        self.assertEqual(sym.read_bytes(), before)
        self.assertFalse(list(fp.iterdir()))
        self.assertFalse(list(models.iterdir()))

    def test_standalone_models_are_reusable_and_never_overwrite_modified_files(self):
        models = self.root / "new" / "models"
        saved = models / content_hash(self.step) / self.step.name
        for _ in range(2):
            jlc.transfer_selected(self.row, models=models)
        self.assertEqual(list(models.rglob("*.step")), [saved])
        saved.write_bytes(b"modified by user")
        with self.assertRaises(ValueError):
            jlc.transfer_selected(self.row, models=models)
        self.assertEqual(saved.read_bytes(), b"modified by user")

    def test_approval_cannot_overwrite_newer_files_or_new_collisions(self):
        sym, fp, models = self.targets("Stale")
        target = fp / "Pkg.kicad_mod"
        target.write_text('(footprint "Pkg" (tags "C123"))')
        with self.assertRaises(jlc.ReplacementRequired) as prompt:
            jlc.transfer_selected(self.row, symbol=sym, footprint=fp, models=models)
        approved = prompt.exception.targets
        target.write_text('(footprint "Pkg" (tags "C123") (descr "edited elsewhere"))')
        with self.assertRaisesRegex(ValueError, "değişti"):
            jlc.transfer_selected(self.row, symbol=sym, footprint=fp, models=models, approved=approved)
        self.assertIn("edited elsewhere", target.read_text())
        self.assertFalse(SymbolLibrary(sym).symbols)
        self.assertFalse(list(models.rglob("*.step")))

    def test_unchanged_symbol_still_updates_paired_footprint_and_keeps_existing_step(self):
        sym, fp, models = self.targets("Paired")
        jlc.transfer_selected(self.row, symbol=sym, footprint=fp, models=models)
        previous = sym.read_bytes()
        target = fp / "Pkg.kicad_mod"
        text = target.read_text("utf8")
        target.write_text(text.replace('(layer "F.Cu")', '(layer "F.Cu") (descr "previous")'), "utf8")
        with self.assertRaises(jlc.ReplacementRequired) as prompt:
            jlc.transfer_selected(self.row, symbol=sym, footprint=fp)
        jlc.transfer_selected(self.row, symbol=sym, footprint=fp, approved=prompt.exception.targets)
        self.assertEqual(sym.read_bytes(), previous)
        changed = parse(target.read_text("utf8"))
        self.assertFalse(one(changed, "descr"))
        self.assertEqual(one(changed, "model"), one(parse(text), "model"))

    def test_reimport_of_shared_package_updates_only_the_code_specific_file(self):
        sym, fp, models = self.targets("Shared")
        other = fp / "Pkg.kicad_mod"
        other.write_text('(footprint "Pkg" (tags "C456"))')
        previous = other.read_bytes()
        jlc.transfer_selected(self.row, footprint=fp)
        target = fp / "Pkg_C123.kicad_mod"
        self.assertTrue(target.is_file())
        with self.assertRaises(jlc.ReplacementRequired) as prompt:
            jlc.transfer_selected(self.row, footprint=fp, models=models)
        self.assertIn("Pkg_C123.kicad_mod", str(prompt.exception))
        jlc.transfer_selected(self.row, footprint=fp, models=models, approved=prompt.exception.targets)
        self.assertTrue(one(parse(target.read_text("utf8")), "model"))
        self.assertEqual(other.read_bytes(), previous)
