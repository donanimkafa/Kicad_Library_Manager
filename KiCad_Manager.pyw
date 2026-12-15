"""Open KiCad Library Manager on Windows."""
import traceback


def main():
    try:
        from kicad_manager.app import launch

        launch()
    except Exception:
        from tkinter import messagebox

        messagebox.showerror("Başlatma hatası", traceback.format_exc())


if __name__ == "__main__":
    main()
