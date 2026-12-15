import tempfile
import unittest
from pathlib import Path

from kicad_manager.common import apply_files
from kicad_manager.library_tables import library_table


class ReviewRegressions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)



    def test_table_comment_does_not_hide_existing_entry(self):
        path = self.root / "sym-lib-table"
        asset = self.root / "test.kicad_sym"
        source = f'(sym_lib_table\n; old )\n(lib (name "Test") (uri "{asset.as_posix()}")))'
        path.write_text(source)
        self.assertEqual(library_table(path, "sym_lib_table", [("Test", "KiCad", asset)]), source)


    def test_rollback_preserves_external_edit_and_restores_other_files(self):
        first, second = self.root / "first", self.root / "second"
        first.write_bytes(b"old")

        def failing_commit():
            second.write_bytes(b"external edit")
            raise ValueError("commit failed")

        with self.assertRaisesRegex(ValueError, "second"):
            apply_files({first: b"updated", second: b"new"}, self.root / "backup", commit=failing_commit)
        self.assertEqual(first.read_bytes(), b"old")
        self.assertEqual(second.read_bytes(), b"external edit")
