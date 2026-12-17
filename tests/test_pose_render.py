"""Exercise editor rendering with a simulated KiCad process and real temporary files."""

from pathlib import Path
from subprocess import CalledProcessError
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from kicad_manager import jlc_previews, previews
from kicad_manager.model_pose import read_pose
from kicad_manager.project_import import Component


class PoseRenderTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.fp = root / "Converted.pretty" / "Pkg.kicad_mod"
        self.fp.parent.mkdir()
        self.step = root / "R0805.step"
        self.step.write_bytes(b"ISO-10303-21;")
        self.fp.write_text(f'(footprint "Pkg" (model "{self.step.as_posix()}" '
                           '(offset (xyz -1 0 0)) (scale (xyz 1 1 1))))', "utf8")
        self.row = Component("C123", root / "Converted.kicad_sym", {}, "", local_fp=self.fp)
        self.pose = (0.1, 0, 0, 0, 0, 90)
        self.addCleanup(previews._render_3d.cache_clear)

    def test_jlc_and_native_stage_only_the_proposed_pose_and_cache_by_view(self):
        original = self.fp.read_bytes(), self.step.read_bytes()
        copies, cameras = [], []

        def simulate(args, **options):
            if args[1] == "-c":
                library, name, step, board = args[-4:]
                copy = Path(library) / (name + ".kicad_mod")
                self.assertNotEqual(copy, self.fp)
                self.assertEqual(Path(step), self.step)
                self.assertEqual(read_pose(copy.read_text("utf8")), self.pose)
                self.assertEqual(self.fp.read_bytes(), original[0])
                copies.append(copy)
                Path(board).touch()
            else:
                self.assertEqual(args[1:3], ["pcb", "render"])
                self.assertNotIn("--perspective", args)
                cameras.append((args[args.index("--side") + 1],
                                args[args.index("--rotate") + 1] if "--rotate" in args else None))
                Path(args[args.index("--output") + 1]).write_bytes(b"png")

        with mock.patch.object(previews.subprocess, "run", side_effect=simulate):
            for view in ("top", "side", "iso"):
                self.assertEqual(jlc_previews.render_pose(self.row, self.pose, view), b"png")
                self.assertEqual(previews.render_model_pose(self.fp, self.step, list(self.pose), view), b"png")
        self.assertEqual(cameras, [("top", None), ("front", None), ("top", "-35,0,30")])
        self.assertTrue(all(not copy.exists() for copy in copies))
        self.assertEqual((self.fp.read_bytes(), self.step.read_bytes()), original)

    def test_failed_render_does_not_change_the_original_or_leave_a_staged_file(self):
        before = self.fp.read_bytes()
        with mock.patch.object(previews.subprocess, "run", side_effect=CalledProcessError(1, "pcb")) as run:
            with self.assertRaisesRegex(ValueError, "oluşturulamadı"):
                jlc_previews.render_pose(self.row, self.pose, "side")
        self.assertFalse(Path(run.call_args.args[0][-4]).exists())
        self.assertEqual(self.fp.read_bytes(), before)

    def test_invalid_input_never_launches_kicad(self):
        with mock.patch.object(previews.subprocess, "run") as run:
            for pose, view in ((self.pose, "unknown"), ((1, 2, 3), "top")):
                with self.assertRaises(ValueError):
                    jlc_previews.render_pose(self.row, pose, view)
            self.step.unlink()
            with self.assertRaisesRegex(ValueError, "STEP"):
                jlc_previews.render_pose(self.row, self.pose, "iso")
            run.assert_not_called()
