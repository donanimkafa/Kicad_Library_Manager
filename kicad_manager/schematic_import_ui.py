"""KiCad Manager — schematic import ui."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from tkinter import simpledialog
from tkinter import ttk
import math
import sqlite3
import subprocess
import tkinter as tk
import xml.etree.ElementTree as ET

from .catalog_assets import collect_catalog_assets, require_catalog_assets, staged_catalog_assets
from .catalog_data import FIELDS, duplicate_code, next_ipn, remember_part_sources
from .github_files import GitHubProjectFiles
from .previews import schematic_preview
from .schematic_parts import (
    catalog_part_keys,
    import_status,
    read_schematic_parts,
    schematic_part_keys,
)


class GitHubImportDialog(simpledialog.Dialog):
    def __init__(self, parent, url, root):
        self.url, self.root = url, root
        self.timer = None
        self.worker = ThreadPoolExecutor(max_workers=1)
        try:
            super().__init__(parent, title="GitHub’dan KiCad projesi al")
        finally:
            self.worker.shutdown(wait=True, cancel_futures=True)

    def body(self, frame):
        self.status = tk.StringVar(value="GitHub proje listesi alınıyor…")
        ttk.Label(frame, textvariable=self.status, wraplength=580).pack(anchor="w", pady=8)
        self.listing = tk.Listbox(frame, width=88, height=12, exportselection=False)
        self.listing.pack(fill="both", expand=True)
        self.remote = None
        self.job = self.worker.submit(GitHubProjectFiles, self.url, self.root)
        self.timer = self.after(100, self.poll)
        return self.listing

    def buttonbox(self):
        bar = ttk.Frame(self, padding=8)
        bar.pack()
        self.open_button = ttk.Button(bar, text="Şemayı aç", command=self.load, state="disabled")
        self.open_button.pack(side="left", padx=4)
        ttk.Button(bar, text="Vazgeç", command=self.cancel).pack(side="left")

    def load(self):
        selection = self.listing.curselection()
        if not selection or self.timer is not None:
            return
        self.open_button.configure(state="disabled")
        self.status.set("Ana şema ve alt sayfalar alınıyor…")
        self.job = self.worker.submit(self.remote.stage_schematic, self.remote.projects[selection[0]])
        self.timer = self.after(100, self.poll)

    def poll(self):
        self.timer = None
        if not self.job.done():
            self.timer = self.after(100, self.poll)
            return
        try:
            result = self.job.result()
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.status.set(str(error))
            if self.remote:
                self.open_button.configure(state="normal")
            return
        if self.remote is None:
            self.remote = result
            self.listing.insert(tk.END, *result.projects)
            self.listing.selection_set(0)
            self.status.set("Ana şemayı seç.")
            self.open_button.configure(state="normal")
        else:
            self.result = self.remote, result
            self.cancel()

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        super().destroy()


class SchematicImportDialog(simpledialog.Dialog):
    def __init__(self, parent, database, category, schematic, remote=None):
        self.database, self.category, self.schematic = database, category, schematic
        self.remote = remote
        self.worker = ThreadPoolExecutor(max_workers=3)
        self.timer = None
        self.preview_timer = None
        self.preview_jobs = {}
        self.preview_images = {}
        try:
            super().__init__(parent, title=f"KiCad şemasından parça al · {category}")
        finally:
            self.worker.shutdown(wait=self.remote is not None, cancel_futures=True)

    def body(self, frame):
        self.status = tk.StringVar(value="KiCad şeması okunuyor…")
        ttk.Label(frame, textvariable=self.status).pack(anchor="w", pady=6)
        columns = ("ref", "value", "symbol", "footprint", "mpn", "state")
        preview = ttk.Frame(frame, padding=(10, 0, 0, 0))
        preview.pack(side="right", fill="y")
        self.preview_status = tk.StringVar(value="Önizlemek için bir satır seç.")
        ttk.Label(preview, textvariable=self.preview_status).pack(anchor="w", pady=(0, 4))
        self.preview_canvases = []
        for title in ("Şema", "Footprint", "3B"):
            pane = ttk.LabelFrame(preview, text=title, padding=3)
            pane.pack(fill="x", pady=(0, 4))
            canvas = tk.Canvas(pane, width=300, height=130, background="white", highlightthickness=0)
            canvas.pack()
            self.preview_canvases.append(canvas)
        table_frame = ttk.Frame(frame)
        table_frame.pack(side="left", fill="both", expand=True)
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings", height=15, selectmode="extended")
        scroll = ttk.Scrollbar(table_frame, command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        for col, label, width in zip(columns, ("Referans", "Değer", "Sembol", "Footprint", "MPN", "Durum"),
                                     (95, 63, 110, 140, 95, 120)):
            self.table.heading(col, text=label)
            self.table.column(col, width=width)
        self.table.pack(fill="both", expand=True)
        self.table.bind("<<TreeviewSelect>>", self.schedule_part_preview)
        self.rows = []
        self.job = self.worker.submit(read_schematic_parts, self.schematic, self.category)
        self.timer = self.after(100, self.poll)
        return self.table

    def buttonbox(self):
        bar = ttk.Frame(self, padding=8)
        bar.pack()
        self.add_button = ttk.Button(bar, text="Seçilenleri ekle", command=self.ok, state="disabled")
        self.add_button.pack(side="left", padx=4)
        ttk.Button(bar, text="Vazgeç", command=self.cancel).pack(side="left")
        self.bind("<Escape>", self.cancel)

    def poll(self):
        self.timer = None
        if not self.job.done():
            self.timer = self.after(100, self.poll)
            return
        try:
            self.rows = self.job.result()
            with closing(sqlite3.connect(self.database)) as connection:
                keys = catalog_part_keys(connection)
        except (OSError, ValueError, sqlite3.Error, ET.ParseError, subprocess.SubprocessError):
            self.status.set("Şema okunamadı. KiCad 10 kurulumunu ve ana şema dosyasını kontrol et.")
            return
        new = []
        for index, (part, refs) in enumerate(self.rows):
            status = import_status(part, keys)
            ref_label = ", ".join(refs[:5]) + (f" (+{len(refs) - 5})" if len(refs) > 5 else "")
            self.table.insert("", "end", iid=str(index), values=(
                ref_label, part["resistance"], part["symbol"], part["footprint"], part["mpn"], status or "Yeni"
            ))
            if not status:
                new.append(str(index))
        self.table.selection_set(new)
        self.status.set(f"{len(self.rows)} parça grubu · {len(new)} yeni aday. Ctrl ile seçimi değiştirebilirsin.")
        if new:
            self.add_button.configure(state="normal")

    def validate(self):
        selection = self.table.selection()
        if not selection:
            self.status.set("Önce listeden en az bir parça seç.")
            return False
        added, skipped, missing = 0, 0, set()
        try:
            with closing(sqlite3.connect(self.database)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                if not connection.execute("SELECT 1 FROM categories WHERE name = ?", (self.category,)).fetchone():
                    self.status.set("Kategori artık bulunamadı.")
                    return False
                keys = catalog_part_keys(connection)
                columns = ", ".join(name for name, _ in FIELDS)
                placeholders = ", ".join("?" for _ in range(len(FIELDS) + 1))
                with staged_catalog_assets(self.database, connection) as stage:
                    for index in selection:
                        part, refs = self.rows[int(index)]
                        if import_status(part, keys) or duplicate_code(connection, part):
                            skipped += 1
                            continue
                        if self.remote:
                            self.remote.stage_part(part, 0, self.schematic, refs)
                            self.remote.stage_part(part, 2, self.schematic, refs)
                        ipn = next_ipn(connection, self.category, part["resistance"], part["footprint"], part["symbol"])
                        original = part
                        part = part.copy()
                        original_keys = schematic_part_keys(part)
                        unresolved = collect_catalog_assets(self.database, part, self.schematic, refs, connection, destination=stage)
                        require_catalog_assets(unresolved, explicit_model=bool(original["model_3d"]))
                        missing.update(unresolved)
                        connection.execute(f"INSERT INTO resistors (id, {columns}) VALUES ({placeholders})",
                                           (ipn, *(part[name] for name, _ in FIELDS)))
                        remember_part_sources(connection, ipn, original, part)
                        keys.update(original_keys)
                        added += 1
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
            self.status.set(f"Parçalar kaydedilemedi: {error}")
            return False
        self.result = added, skipped, missing
        return True

    def schedule_part_preview(self, _event=None):
        if self.preview_timer is not None:
            self.after_cancel(self.preview_timer)
            self.preview_timer = None
        for job in self.preview_jobs.values():
            job.cancel()
        self.preview_jobs.clear()
        for canvas in self.preview_canvases:
            canvas.delete("all")
        self.preview_images.clear()
        selection = self.table.selection()
        if not selection:
            self.preview_status.set("Önizlemek için bir satır seç.")
            return
        focus = self.table.focus()
        part, refs = self.rows[int(focus if focus in selection else selection[0])]
        ref = refs[0]
        self.preview_status.set(f"Seçili parça: {ref}")
        for canvas in self.preview_canvases:
            canvas.create_text(150, 65, text="Önizleme hazırlanıyor…")
        self.preview_timer = self.after(200, self.start_part_preview, part, refs)

    def start_part_preview(self, part, refs):
        self.preview_jobs = {
            mode: self.worker.submit(self.render_part_preview, part, mode, refs)
            for mode in range(len(self.preview_canvases))
        }
        self.poll_part_preview()

    def render_part_preview(self, part, mode, refs):
        if self.remote:
            self.remote.stage_part(part, mode, self.schematic, refs)
        return schematic_preview(part, mode, self.schematic, refs)

    def poll_part_preview(self):
        self.preview_timer = None
        for mode, job in list(self.preview_jobs.items()):
            if not job.done():
                continue
            del self.preview_jobs[mode]
            canvas = self.preview_canvases[mode]
            canvas.delete("all")
            try:
                photo = tk.PhotoImage(master=self, data=job.result(), format="png")
                factor = max(1, math.ceil(photo.width() / 300), math.ceil(photo.height() / 130))
                self.preview_images[mode] = photo.subsample(factor) if factor > 1 else photo
                canvas.create_image(150, 65, image=self.preview_images[mode])
            except ValueError as error:
                canvas.create_text(150, 65, text=str(error), width=270, justify="center")
            except (OSError, subprocess.SubprocessError, ET.ParseError, tk.TclError):
                canvas.create_text(150, 65, text="Önizleme oluşturulamadı.")
        if self.preview_jobs:
            self.preview_timer = self.after(80, self.poll_part_preview)

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        if self.preview_timer is not None:
            self.after_cancel(self.preview_timer)
        super().destroy()
