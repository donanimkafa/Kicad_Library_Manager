"""Editing a saved footprint's first 3D model from the embedded part editor."""

import gc
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from unittest import TestCase, mock

from kicad_manager.model_pose import read_pose
from kicad_manager.native_part_ui import PartEditorPanel
from kicad_manager.storage_layout import create_workspace


class NativePoseTests(TestCase):
    def setUp(self):
        self.addCleanup(gc.collect)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = create_workspace(Path(temp.name))
        self.lib = self.root / "footprints" / "Demo.pretty"
        self.lib.mkdir()
        self.step = self.root / "models" / "R0805.step"
        self.step.write_bytes(b"original")
        self.path = self.lib / "R0805.kicad_mod"
        self.other = self.lib / "Other.kicad_mod"
        self.other.write_text('(footprint "Other" (model "R0805.step"))', "utf8")
        self.source = ('(footprint "R0805"\r\n (pad "1" smd rect (at -1 0)) (pad "2" smd rect (at 1 0))'
                       ' (model "${KIPRJMOD}/models/R0805.step" (offset (xyz -1.413001979 0 0))'
                       ' (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))'
                       ' (model "second.step" (offset (xyz 9 8 7))))').encode("utf-8-sig")
        self.path.write_bytes(self.source)
        home = mock.patch("kicad_manager.native_parts.HOME", self.root / "backup")
        home.start()
        self.addCleanup(home.stop)
        self.window = tk.Tk()
        self.window.withdraw()
        self.addCleanup(self.window.destroy)
        self.addCleanup(self.window.update_idletasks)
        self.panel = PartEditorPanel(self.window, self.lib, self.lib, lambda: None, ipn=self.path.name)
        self.form = self.panel.view
        mock_render = mock.patch("kicad_manager.native_part_ui.render_model_pose")
        self.render = mock_render.start()
        self.addCleanup(mock_render.stop)

    def open(self):
        self.form.align_button.invoke()
        editor = self.form.pose_editor
        self.assertIsNotNone(editor, self.form.status.get())
        self.assertEqual(editor.winfo_toplevel(), self.window)
        self.assertFalse(self.form.body.winfo_manager())
        return editor

    def test_apply_then_save_changes_only_pose_and_creates_backup(self):
        editor = self.open()
        self.assertFalse(self.panel.close())
        self.assertEqual(editor.pose(), (-1.413001979, 0, 0, 0, 0, 0))
        editor.zero_xy()
        editor.values[5].set("90")
        editor.render(editor.pose(), "top")
        self.render.assert_called_once_with(self.path, self.step, (0, 0, 0, 0, 0, 90), "top")
        editor.apply()
        self.assertEqual(self.path.read_bytes(), self.source)
        self.assertNotEqual(self.form.form_state(), self.form.clean_state)
        self.assertEqual(self.form.body.winfo_manager(), "pack")
        editor = self.open()
        self.assertEqual(editor.pose()[-1], 90)
        editor.reset()
        editor.cancel()
        self.form.save()
        expected = self.source.replace(b"-1.413001979", b"0").replace(
            b"(rotate (xyz 0 0 0))", b"(rotate (xyz 0 0 90))")
        self.assertEqual(self.path.read_bytes(), expected)
        self.assertEqual(self.step.read_bytes(), b"original")
        self.assertEqual(self.form.form_state(), self.form.clean_state)
        backup, = (self.root / "backup").rglob("*_R0805.kicad_mod")
        self.assertEqual(backup.read_bytes(), self.source)

    def test_cancel_reset_and_switching_model_or_footprint(self):
        editor = self.open()
        editor.zero_xy()
        editor.cancel()
        self.assertEqual(self.form.form_state(), self.form.clean_state)
        editor = self.open()
        editor.zero_xy()
        editor.apply()
        editor = self.open()
        editor.reset()
        editor.apply()
        self.assertEqual(self.form.form_state(), self.form.clean_state)
        editor = self.open()
        editor.zero_xy()
        editor.apply()
        self.form.fields["model_3d"].set("replacement.step")
        self.assertIsNone(self.form.pose_draft)
        self.form.align_button.invoke()
        self.assertIsNone(self.form.pose_editor)
        self.form.table.selection_set(self.other.name)
        self.form.load_selection(None)
        editor = self.open()
        editor.values[2].set("0,25")
        editor.apply()
        self.form.table.selection_set(self.path.name)
        self.form.load_selection(None)
        self.assertIsNone(self.form.pose_draft)
        self.assertEqual(self.path.read_bytes(), self.source)

    def test_unsaved_and_missing_models_are_rejected(self):
        self.form.clear()
        self.form.align_button.invoke()
        self.assertIsNone(self.form.pose_editor)
        self.form.table.selection_set(self.path.name)
        self.form.load_selection(None)
        self.step.unlink()
        self.form.align_button.invoke()
        self.assertIsNone(self.form.pose_editor)
        self.assertIn("bulunamadı", self.form.status.get())

    def test_stale_footprint_cannot_overwrite_external_edits(self):
        editor = self.open()
        editor.zero_xy()
        editor.apply()
        self.path.write_bytes(self.source + b"\n")
        with mock.patch("tkinter.messagebox.showerror") as error:
            self.form.save()
            error.assert_called_once()
        self.assertEqual(read_pose(self.path.read_text("utf-8-sig"))[0], -1.413001979)
        self.assertEqual(self.path.read_bytes(), self.source + b"\n")
        self.form.align_button.invoke()
        self.assertIsNone(self.form.pose_editor)
