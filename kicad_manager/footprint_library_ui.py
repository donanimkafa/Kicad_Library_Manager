"""Browse the footprints stored in a single KiCad .pretty directory."""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

from .common import HOME, apply_files, need
from .sexpr import ch, parse, v


def footprint_workspace(parent, path):
    need(path.is_dir(), f"Footprint kütüphanesi bulunamadı: {path}")
    win = tk.Toplevel(parent)
    win.title(f"KiCad Footprint Yöneticisi · {path.stem}")
    win.geometry("760x460")
    body = ttk.Frame(win, padding=12)
    body.pack(fill="both", expand=True)
    ttk.Label(body, text=str(path)).pack(anchor="w")
    query = tk.StringVar(win)
    ttk.Label(body, text="Footprint ara").pack(anchor="w", pady=(8, 0))
    ttk.Entry(body, textvariable=query).pack(fill="x")
    table = ttk.Treeview(body, columns=("name",), show="headings", selectmode="browse")
    table.heading("name", text="Footprint")
    table.pack(fill="both", expand=True, pady=6)
    details = tk.StringVar(win)
    ttk.Label(body, textvariable=details, wraplength=700).pack(anchor="w")

    def refresh(*_):
        table.delete(*table.get_children())
        details.set("")
        for file in sorted(path.glob("*.kicad_mod")):
            if file.is_file() and query.get().casefold() in file.stem.casefold():
                table.insert("", "end", iid=file.name, values=(file.stem,))

    def describe(_):
        if table.selection():
            file = path / table.selection()[0]
            fp = parse(file.read_text(encoding="utf-8-sig"))
            details.set(f"{v(fp, 'descr')}\nPad sayısı: {len(ch(fp, 'pad'))}   ·   {file.name}")

    def add():
        chosen = filedialog.askopenfilename(parent=win, filetypes=[("KiCad footprint", "*.kicad_mod")])
        if not chosen:
            return
        source = Path(chosen)
        data = source.read_bytes()
        fp = parse(data.decode("utf-8-sig"))
        need(source.suffix.lower() == ".kicad_mod" and fp and fp[0] == "footprint", "Geçerli bir .kicad_mod seçin.")
        target = path / source.name
        need(not target.exists(), "Bu footprint kütüphanede zaten var.")
        apply_files({target: data}, HOME / "footprint-backups" / uuid4().hex)
        query.set("")
        table.selection_set(target.name)

    def remove():
        if not table.selection():
            return
        file = path / table.selection()[0]
        if messagebox.askyesno("Footprint kaldır", f"{file.name} kütüphaneden kaldırılsın mı?", parent=win):
            apply_files({file: None}, HOME / "footprint-backups" / uuid4().hex)
            refresh()

    toolbar = ttk.Frame(body)
    toolbar.pack(fill="x", pady=6)
    ttk.Button(toolbar, text="Footprint ekle", command=add).pack(side="left")
    ttk.Button(toolbar, text="Kaldır", command=remove).pack(side="left", padx=6)
    query.trace_add("write", refresh)
    table.bind("<<TreeviewSelect>>", describe)
    refresh()
    return win
