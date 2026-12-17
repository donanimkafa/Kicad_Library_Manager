"""JLC preview sources must work before any asset is saved or registered."""

from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from kicad_manager import jlc_previews
from kicad_manager.project_import import Component


class JlcPreviewTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.sym = self.root / "Converted.kicad_sym"
        self.sym.write_text('(kicad_symbol_lib (symbol "IC1"))', "utf8")
        self.fp = self.root / "Converted.pretty" / "Pkg.kicad_mod"
        self.fp.parent.mkdir()
        self.step = self.root / "JLC.pretty" / "packages3d" / "JLC.step"
        self.step.parent.mkdir(parents=True)
        self.step.write_bytes(b"ISO-10303-21;\n")
        self.fp.write_text(f'(footprint "Pkg" (model "{self.step.as_posix()}"))', "utf8")
        self.row = Component("C123", self.sym, {"symbol": "JLC:IC1", "footprint": "JLC:Pkg"}, "",
                             local_symbol=self.sym, local_fp=self.fp)

    def test_converted_files_drive_previews_without_registered_aliases(self):
        with mock.patch.object(jlc_previews, "render_library_entry", return_value=(b"png", 1)) as draw:
            self.assertEqual(jlc_previews.render(self.row, "symbol"), b"png")
            draw.assert_called_once_with(self.root, "Converted:IC1", "symbol", catalog=True)
            self.assertEqual(jlc_previews.render(self.row, "footprint"), b"png")
            draw.assert_called_with(self.root, "Converted:Pkg", "footprint", catalog=True)
        self.assertEqual(jlc_previews.models(self.row), (self.step,))
        with mock.patch.object(jlc_previews, "render_footprint_3d", return_value=b"render") as draw:
            self.assertEqual(jlc_previews.render(self.row, "model_3d"), b"render")
            draw.assert_called_once_with(self.root, "Converted:Pkg", str(self.step.resolve()),
                                         self.root, catalog=True)

    def test_missing_step_or_symbol_only_disables_its_own_preview(self):
        self.step.write_bytes(b"Not a STEP file")
        self.assertEqual(jlc_previews.models(self.row), ())
        with self.assertRaisesRegex(ValueError, "STEP"):
            jlc_previews.render(self.row, "model_3d")
        self.sym.unlink()
        with self.assertRaisesRegex(ValueError, "Sembol"):
            jlc_previews.render(self.row, "symbol")
        with mock.patch.object(jlc_previews, "render_library_entry", return_value=(b"png", 1)):
            self.assertEqual(jlc_previews.render(self.row, "footprint"), b"png")

    def test_renderer_errors_are_readable(self):
        for error, message in [(FileNotFoundError(), "Inkscape"),
                               (subprocess.TimeoutExpired("render", 15), "zaman aşımı"),
                               (subprocess.CalledProcessError(1, "render"), "oluşturulamadı")]:
            with self.subTest(error=error), mock.patch.object(jlc_previews, "render_library_entry",
                                                              side_effect=error):
                with self.assertRaisesRegex(ValueError, message):
                    jlc_previews.render(self.row, "footprint")
