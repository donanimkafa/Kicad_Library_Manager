"""Open KiCad Library & Project Manager on Windows."""
import sys
import traceback
from pathlib import Path


def main():
    # KiCad uses its isolated Python interpreter for pcbnew operations.
    if sys.argv[1:2] == ["--native"]:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from kicad_manager.native import native

        native(Path(sys.argv[2]))
        return

    try:
        from kicad_manager.app import launch

        launch()
    except Exception:
        from tkinter import messagebox

        messagebox.showerror("Başlatma hatası", traceback.format_exc())


if __name__ == "__main__":
    main()
