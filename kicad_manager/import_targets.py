"""Library destination controls shared by project import and part creation."""

from contextlib import closing
import sqlite3
from tkinter import ttk


class ImportTargets:
    def build_targets(self, parent=None):
        self.destination = ttk.Frame(parent if parent is not None else self)
        self.destination.pack(fill="x", pady=(0, 8))
        self.lines, self.boxes, self.buttons = {}, {}, {}
        for kind, title in (("symbols", "Şematik"), ("footprints", "Footprint"), ("catalog", "Katalog")):
            line = self.lines[kind] = ttk.Frame(self.destination)
            ttk.Label(line, text=title, width=12).pack(side="left")
            box = self.boxes[kind] = ttk.Combobox(line, state="readonly", width=20)
            box.pack(side="left", fill="x", expand=True, padx=5)
            box.bind("<<ComboboxSelected>>", self.target_changed)
            button = self.buttons[kind] = ttk.Button(line, text="+ Yeni kütüphane",
                                                    command=lambda k=kind: self.create_library(k))
            button.pack(side="right")
        ttk.Label(line, text="Kategori").pack(side="left")
        self.category = ttk.Combobox(line, width=15)
        self.category.pack(side="left", padx=6)
        self.catalog_path = None

    def selected_path(self, kind):
        i = self.boxes[kind].current()
        return self.paths[kind][i] if i >= 0 else None

    def refresh_targets(self, created=None):
        if self.target_busy():
            return
        lib = self.libraries
        self.targets = {k: p if (p := lib.native_paths.get(k)) else lib.registry.folder(k) / "parts.sqlite"
                        for k, row in lib.rows.items() if row[2] != "Arşivde"}
        self.paths = getattr(self, "paths", {})
        for kind, box in self.boxes.items():
            old = self.selected_path(kind) if kind in self.paths else None
            keys = [k for k in self.targets
                    if (k.split("/")[0] if k in lib.native_paths else "catalog") == kind]
            paths = self.paths[kind] = [self.targets[k] for k in keys]
            box.configure(values=[lib.rows[k][0] for k in keys])
            preferred = created if created in paths else old
            if preferred in paths:
                box.current(paths.index(preferred))
            elif paths and old is None:
                box.current(0)
            else:
                box.set("")
        self.target_changed()

    def create_library(self, kind):
        lib = self.libraries
        previous = lib.status.get()
        path = lib.create(activate=False) if kind == "catalog" else lib.create_native(kind, activate=False)
        if path:
            self.refresh_targets(path)
            self.status.set(f"{path.parent.name if kind == 'catalog' else path.name} oluşturuldu ve seçildi.")
        elif previous != lib.status.get():
            self.status.set(lib.status.get())

    def show_targets(self, kinds):
        for line in self.lines.values():
            line.pack_forget()
        for kind in kinds:
            self.lines[kind].pack(fill="x", pady=2)
        path = self.selected_path("catalog")
        if path != self.catalog_path:
            self.catalog_path = path
            self.category.set("Genel")
            self.category.configure(values=())
            if path:
                try:
                    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
                        self.category.configure(values=[r[0] for r in db.execute("SELECT name FROM categories ORDER BY name")])
                except sqlite3.Error as error:
                    self.status.set(str(error))
