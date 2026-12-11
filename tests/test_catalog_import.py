"""Tests for catalog_import and reuse_plan (including copy_footprint regression tests)."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from kicad_manager import catalog_import, catalog_paths, catalog_store, common, reuse_plan, sexpr


FP_WITH_TWO_MODELS = """(footprint "R_0603"
  (layer "F.Cu")
  (property "Reference" "REF**" (at 0 -1.4 0))
  (property "Value" "R_0603" (at 0 1.4 0))
  (pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu"))
  (pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu"))
  (model "${KICAD10_3DMODEL_DIR}/R_0603_A.step" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))
  (model "${KICAD10_3DMODEL_DIR}/R_0603_B.step" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))
)
"""

FP_WITHOUT_MODEL = """(footprint "C_0603"
  (layer "F.Cu")
  (property "Reference" "REF**" (at 0 -1.4 0))
  (property "Value" "C_0603" (at 0 1.4 0))
  (pad "1" smd rect (at -0.8 0) (size 0.8 0.9) (layers "F.Cu"))
  (pad "2" smd rect (at 0.8 0) (size 0.8 0.9) (layers "F.Cu"))
)
"""


class TestCatalogImport(unittest.TestCase):
    def _setup_session(self, root_dir):
        cat_dir = root_dir / "KiCad_Kutuphane"
        catalog_store.create_layout(cat_dir)
        db, dbl = catalog_store.prepare_catalog(cat_dir)
        std_models = root_dir / "kicad_share" / "3dmodels"
        std_models.mkdir(parents=True)
        fake_home = root_dir / "home"
        return cat_dir, db, dbl, std_models, fake_home

    def test_copy_footprint_multiple_models_no_index_shadowing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root_dir = Path(tmp)
            cat_dir, db, _, std_models, fake_home = self._setup_session(root_dir)
            m1 = std_models / "R_0603_A.step"
            m2 = std_models / "R_0603_B.step"
            m1.write_bytes(b"STEP_MODEL_A_DATA")
            m2.write_bytes(b"STEP_MODEL_B_DATA")

            # Place a same-sized file in root/models to force index.models.equal(...) call
            (cat_dir / "models" / "R_0603_A.step").write_bytes(b"STEP_MODEL_A_DATA")
            (cat_dir / "models" / "R_0603_B.step").write_bytes(b"STEP_MODEL_B_DATA")

            fp_file = root_dir / "proj" / "R_0603.kicad_mod"
            fp_file.parent.mkdir()
            fp_file.write_text(FP_WITH_TWO_MODELS, encoding="utf-8")

            session = NS(
                base=cat_dir,
                db=db,
                env={"KICAD10_3DMODEL_DIR": str(std_models)},
                P=NS(libs={"sym": {}, "fp": {}}, root=root_dir / "proj", env={}),
                global_index=NS(
                    env={"KICAD10_3DMODEL_DIR": str(std_models)},
                    paths={"sym": {}, "fp": {}},
                    byname={"sym": {}, "fp": {}},
                ),
                snap=NS(cat="testcat"),
            )
            reuse_idx = reuse_plan.ReuseIndex(session, cat_dir, {}, {})
            row = NS(
                refs=["R1"],
                fid="Local:R_0603",
                fpfile=fp_file,
                models=[("${KICAD10_3DMODEL_DIR}/R_0603_A.step", m1), ("${KICAD10_3DMODEL_DIR}/R_0603_B.step", m2)],
                model_override=None,
            )
            plan = reuse_plan.Plan("new", copy_globals=False)
            alerts = []

            with mock.patch.object(common, "HOME", fake_home), mock.patch.object(catalog_paths, "HOME", fake_home):
                with closing(sqlite3.connect(db)) as conn, conn:
                    ref, folder, recorded = catalog_import.copy_footprint(
                        session, conn, row, plan, "Resistors", cat_dir, reuse_idx, alerts
                    )
            self.assertTrue(ref.endswith(":R_0603"))
            self.assertTrue((folder / "R_0603.kicad_mod").is_file())
            self.assertEqual(alerts, [])
            self.assertIn("models/R_0603_A.step", recorded)

    def test_copy_footprint_model_override_writes_valid_newlines(self):
        with tempfile.TemporaryDirectory() as tmp:
            root_dir = Path(tmp)
            cat_dir, db, _, std_models, fake_home = self._setup_session(root_dir)
            override_model = root_dir / "custom_cap.step"
            override_model.write_bytes(b"CUSTOM_CAP_STEP")

            fp_file = root_dir / "proj" / "C_0603.kicad_mod"
            fp_file.parent.mkdir()
            fp_file.write_text(FP_WITHOUT_MODEL, encoding="utf-8")

            session = NS(
                base=cat_dir,
                db=db,
                env={"KICAD10_3DMODEL_DIR": str(std_models)},
                P=NS(libs={"sym": {}, "fp": {}}, root=root_dir / "proj", env={}),
                global_index=NS(
                    env={"KICAD10_3DMODEL_DIR": str(std_models)},
                    paths={"sym": {}, "fp": {}},
                    byname={"sym": {}, "fp": {}},
                ),
                snap=NS(cat="testcat"),
            )
            reuse_idx = reuse_plan.ReuseIndex(session, cat_dir, {}, {})
            row = NS(
                refs=["C1"],
                fid="Local:C_0603",
                fpfile=fp_file,
                models=[],
                model_override=override_model,
            )
            plan = reuse_plan.Plan("new", copy_globals=False)
            alerts = []

            with mock.patch.object(common, "HOME", fake_home), mock.patch.object(catalog_paths, "HOME", fake_home):
                with closing(sqlite3.connect(db)) as conn, conn:
                    _, folder, _ = catalog_import.copy_footprint(
                        session, conn, row, plan, "Capacitors", cat_dir, reuse_idx, alerts
                    )
            saved_text = (folder / "C_0603.kicad_mod").read_text(encoding="utf-8")
            self.assertNotIn("\\n(model", saved_text)
            self.assertIn("\n(model ", saved_text)
            parsed = sexpr.parse(saved_text)
            self.assertEqual(len(sexpr.ch(parsed, "model")), 1)


if __name__ == "__main__":
    unittest.main()
