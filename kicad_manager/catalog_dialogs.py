"""KiCad Manager — catalog dialogs."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk
import math
import sqlite3
import subprocess
import tkinter as tk
import xml.etree.ElementTree as ET

from .catalog_audit import audit_catalog
from .catalog_data import TECHNICAL_TEMPLATES
from .catalog_store import prepare_catalog
from .native_parts import NativeParts, is_native
import json
from .kicad_assets import footprint_geometry
from .previews import render_library_entry
from .preview_viewer import PreviewImage
from .library_index import scan_libraries


class LibraryPicker(ttk.Frame):
    """Browse the selected workspace and KiCad tables in the current editor."""

    def __init__(self, parent, field, on_done, *, native_root=None, databases=(), initial="",
                 choices=None, title=None, confirm_text="Seç"):
        super().__init__(parent, padding=8)
        self.field, self.on_done = field, on_done
        self.native_root, self.databases = native_root, databases
        self.initial = initial
        self.query, self.count = tk.StringVar(self), tk.StringVar(self)
        self.scans, self.sources = {}, {}
        self.matches = []
        self.worker = ThreadPoolExecutor(max_workers=3)
        self.scan_timer = self.preview_timer = self.preview_job = self.artwork = None
        self.tabs = {}
        header = tk.Frame(self, bg="#103c40", padx=14, pady=10)
        header.pack(fill="x", pady=(0, 10))
        ttk.Button(header, text="‹  Geri", command=self.cancel).pack(side="left", padx=(0, 12))
        title = title or ("Şematik sembolü seç" if field == "symbol" else "Footprint seç")
        tk.Label(header, text=title, font=("Segoe UI", 15, "bold"), bg="#103c40",
                 fg="white").pack(side="left")
        filters = ttk.Frame(self)
        filters.pack(fill="x", pady=(0, 8))
        if choices is None:
            self.reload_button = ttk.Button(header, text="Yenile", command=self.reload)
            self.reload_button.pack(side="right")
            for scope in ("Global", "Yerel"):
                button = tk.Button(filters, text=scope, relief="flat", bd=0, padx=14, pady=6, cursor="hand2",
                                   font=("Segoe UI", 10, "bold"), activebackground="#e5f4ef",
                                   command=lambda key=scope: self.select_scope(key))
                button.pack(side="left", padx=(0, 5))
                self.tabs[scope] = button
        else:
            self.sources["Global"] = (choices, [])
        self.group = ttk.Combobox(filters, state="readonly", width=25)
        self.group.pack(side="right")
        self.group.bind("<<ComboboxSelected>>", self.refresh)
        ttk.Label(filters, text="Ara").pack(side="left", padx=(8, 4))
        self.search = ttk.Entry(filters, width=12, textvariable=self.query)
        self.search.pack(side="left", fill="x", expand=True, padx=(0, 8))

        bottom = ttk.Frame(self)
        bottom.pack(side="bottom", fill="x", pady=(8, 0))
        self.confirm = ttk.Button(bottom, text=confirm_text, command=self.ok, style="Accent.TButton")
        self.confirm.pack(side="right")
        ttk.Button(bottom, text="Vazgeç", command=self.cancel).pack(side="right", padx=6)
        ttk.Label(bottom, textvariable=self.count).pack(side="left")
        self.notice = ttk.Label(self, foreground="#975311", anchor="w")
        self.notice.pack(side="bottom", fill="x")
        area = ttk.Frame(self)
        area.pack(fill="both", expand=True)
        area.columnconfigure(0, weight=6, uniform="col")
        area.columnconfigure(1, weight=5, uniform="col")
        area.rowconfigure(0, weight=1)
        left = ttk.Frame(area)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.names = tk.Variable(self, value=())
        self.listing = tk.Listbox(left, listvariable=self.names, width=1, height=1, exportselection=False,
                                  selectmode="browse", activestyle="none", font=("Segoe UI", 10),
                                  bg="white", fg="#172c3e", selectbackground="#087e74", selectforeground="white",
                                  bd=0, highlightbackground="#d5dfe6", highlightthickness=1)
        for axis, side in (("x", "bottom"), ("y", "right")):
            scroll = ttk.Scrollbar(left, orient="horizontal" if axis == "x" else "vertical",
                                   command=getattr(self.listing, axis + "view"))
            self.listing.configure(**{axis+"scrollcommand": scroll.set})
            scroll.pack(side=side, fill=axis)
        self.listing.pack(fill="both", expand=True)
        right = ttk.Frame(area)
        right.grid(row=0, column=1, sticky="nsew")
        self.title = ttk.Label(right, text="", font=("Segoe UI", 11, "bold"), width=1)
        self.title.pack(fill="x", pady=(0, 6))
        self.preview_note = ttk.Label(right, anchor="w", width=1)
        self.preview_note.pack(side="bottom", fill="x")
        self.location = ttk.Label(right, foreground="#506578", width=1)
        self.location.pack(side="bottom", fill="x", pady=4)
        right.bind("<Configure>", lambda e: self.location.configure(wraplength=max(100, e.width - 6)))
        self.preview = tk.Canvas(right, width=1, height=1, background="white", highlightthickness=1,
                                 highlightbackground="#d5dfe6")
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", self.redraw)
        self.listing.bind("<Double-1>", self.ok)
        self.listing.bind("<<ListboxSelect>>", self.schedule_preview)
        for control in (self.listing, self.search, self.confirm):
            control.bind("<Return>", self.ok)
            control.bind("<Escape>", self.cancel)
        self.search.bind("<Down>", self.focus_list)
        self.query.trace_add("write", self.refresh)
        self.select_scope("Global")

    def focus_list(self, _event):
        self.listing.focus_set()
        return "break"

    def reload(self):
        self.sources.pop(self.scope, None)
        self.select_scope(self.scope)

    def select_scope(self, scope):
        self.scope = scope
        for key, button in self.tabs.items():
            button.configure(bg="#087e74" if key == scope else "white",
                             fg="white" if key == scope else "#506578")
        if scope not in self.sources and scope not in self.scans:
            self.scans[scope] = self.worker.submit(scan_libraries, self.field, scope,
                                                   self.native_root, self.databases)
            if self.scan_timer is None:
                self.scan_timer = self.after(60, self.poll_scans)
        self.show_source()

    def poll_scans(self):
        self.scan_timer = None
        for scope, future in list(self.scans.items()):
            if future.done():
                del self.scans[scope]
                try:
                    self.sources[scope] = future.result()
                except Exception as error:
                    self.sources[scope] = ([], [str(error)])
                if scope == self.scope:
                    self.show_source()
        if self.scans:
            self.scan_timer = self.after(60, self.poll_scans)

    def show_source(self):
        entries, notes = self.sources.get(self.scope, ([], []))
        self.entries = [(item, item.ref, (item.ref + " " + item.group).casefold()) for item in entries]
        self.group.configure(values=("Tüm kütüphaneler", *dict.fromkeys(item.group for item in entries)))
        self.group.current(0)
        self.notice.configure(text=(f"{len(notes)} uyarı · {notes[0]}" if notes else ""))
        if self.tabs:
            self.reload_button.state(["disabled" if self.scope in self.scans else "!disabled"])
        self.refresh()

    def refresh(self, *_):
        terms = self.query.get().casefold().split()
        group = self.group.get() if self.group.current() > 0 else None
        self.matches = [(entry, name) for entry, name, text in self.entries
                        if (not group or entry.group == group) and (not terms or all(t in text for t in terms))]
        self.listing.selection_clear(0, "end")
        self.names.set(tuple(name for entry, name in self.matches))
        if self.matches:
            index = next((i for i, (_, name) in enumerate(self.matches) if name == self.initial), 0)
            self.listing.selection_set(index)
            self.listing.activate(index)
            self.listing.see(index)
        self.count.set("Kütüphaneler taranıyor…" if self.scope in self.scans else
                       f"{len(self.matches)} / {len(self.entries)} sonuç")
        self.schedule_preview()

    def current(self):
        selected = self.listing.curselection()
        return self.matches[selected[0]][0] if selected and selected[0] < len(self.matches) else None

    def schedule_preview(self, _event=None):
        if self.preview_timer is not None:
            self.after_cancel(self.preview_timer)
            self.preview_timer = None
        if self.preview_job is not None:
            self.preview_job.cancel()
        self.artwork = None
        self.preview.delete("all")
        entry = self.current()
        self.confirm.state(["!disabled" if entry else "disabled"])
        self.title.configure(text=entry.ref if entry else "")
        self.location.configure(text=str(entry.library) if entry else "")
        self.preview_note.configure(text="Çizim hazırlanıyor…" if entry else "")
        if entry:
            self.preview_timer = self.after(180, self.start_preview, entry)

    def redraw(self, _event=None):
        if self.artwork is not None:
            w, h = self.preview.winfo_width(), self.preview.winfo_height()
            self.preview_image = self.artwork.scaled(self.artwork.fit(w - 16, h - 16))
            self.preview.delete("all")
            self.preview.create_image(w / 2, h / 2, image=self.preview_image)
        elif self.field == "footprint" and self.current():
            self.preview.delete("all")
            try:
                self.draw_footprint(self.current())
            except (OSError, ValueError, IndexError, TypeError):
                pass

    def draw_footprint(self, entry):
        shapes = []
        for node in footprint_geometry(entry.library.parent, entry.physical_ref)[1:]:
            if not isinstance(node, list) or not node:
                continue
            fields = {child[0]: child[1:] for child in node if isinstance(child, list) and child}
            kind = node[0]
            if kind == "pad" and {"at", "size"} <= fields.keys():
                x, y, *rotation = map(float, fields["at"])
                width, height = map(float, fields["size"][:2])
                angle = math.radians(rotation[0] if rotation else 0)
                if node[3] in ("circle", "oval"):
                    radius = min(width, height) / 2
                    corners = [
                        (math.cos(t) * radius + math.copysign(width / 2 - radius, math.cos(t)),
                         math.sin(t) * radius + math.copysign(height / 2 - radius, math.sin(t)))
                        for t in (n * math.tau / 32 for n in range(32))
                    ]
                else:
                    corners = [(-width/2, -height/2), (width/2, -height/2),
                               (width/2, height/2), (-width/2, height/2)]
                points = [(x + a*math.cos(angle) + b*math.sin(angle),
                           y - a*math.sin(angle) + b*math.cos(angle)) for a, b in corners]
                shapes.append(("pad", points, "#a73333"))
            elif kind in ("fp_line", "fp_rect") and {"start", "end"} <= fields.keys():
                layer = fields.get("layer", [""])[0]
                if layer not in ("F.SilkS", "F.Fab", "F.CrtYd"):
                    continue
                x1, y1 = map(float, fields["start"])
                x2, y2 = map(float, fields["end"])
                points = [(x1, y1), (x2, y2)]
                if kind == "fp_rect":
                    points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]
                shapes.append(("line", points, "#8e5689" if layer == "F.CrtYd" else "#555c64"))
        if not shapes:
            return False
        xs, ys = zip(*(point for _, points, _ in shapes for point in points))
        width, height = self.preview.winfo_width(), self.preview.winfo_height()
        scale = min(max(width - 36, 1) / max(max(xs) - min(xs), 0.1), max(height - 36, 1) / max(max(ys) - min(ys), 0.1))
        center_x, center_y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        for kind, points, color in shapes:
            coords = [coord for x, y in points for coord in
                      (width/2 + (x - center_x) * scale, height/2 + (y - center_y) * scale)]
            if kind == "pad":
                self.preview.create_polygon(*coords, fill=color)
            else:
                self.preview.create_line(*coords, fill=color, width=1.5)
        return True

    def start_preview(self, entry):
        if self.field == "footprint":
            self.redraw()
        self.preview_job = self.worker.submit(render_library_entry, entry.library.parent,
                                              entry.physical_ref, self.field, catalog=True)
        self.poll_preview()

    def poll_preview(self):
        self.preview_timer = None
        if not self.preview_job.done():
            self.preview_timer = self.after(60, self.poll_preview)
            return
        try:
            png, units = self.preview_job.result()
            self.artwork = PreviewImage(self, png)
            self.redraw()
        except (OSError, ValueError, subprocess.SubprocessError, ET.ParseError, tk.TclError, IndexError):
            note = "Yalnızca hızlı görünüm" if self.preview.find_all() else "Önizleme oluşturulamadı."
            self.preview_note.configure(text=note)
            return
        self.preview_note.configure(text=f"İlk birim gösteriliyor · {units} birim" if units > 1 else "")

    def destroy(self):
        for timer in (self.preview_timer, self.scan_timer):
            if timer is not None:
                self.after_cancel(timer)
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()

    def ok(self, _event=None):
        entry = self.current()
        if entry:
            self.destroy()
            self.on_done(entry)
        return "break"

    def cancel(self, _event=None):
        self.destroy()
        self.on_done(None)
        return "break"


class NewCategoryDialog(simpledialog.Dialog):
    def body(self, frame):
        self.name = tk.StringVar()
        self.template = tk.StringVar(value="Boş kategori")
        self.details = tk.StringVar()
        ttk.Label(frame, text="Kategori adı").grid(row=0, column=0, sticky="w")
        name = ttk.Entry(frame, textvariable=self.name, width=34)
        name.grid(row=0, column=1, padx=8, pady=5)
        ttk.Label(frame, text="Teknik alan şablonu").grid(row=1, column=0, sticky="w")
        ttk.Combobox(frame, textvariable=self.template, values=list(TECHNICAL_TEMPLATES),
                     width=32, state="readonly").grid(row=1, column=1, padx=8, pady=5)
        ttk.Label(frame, textvariable=self.details, wraplength=360).grid(
            row=2, column=0, columnspan=2, sticky="w", pady=5
        )
        self.template.trace_add("write", self.show_fields)
        self.show_fields()
        return name

    def show_fields(self, *_):
        labels = [label for _, label, _ in TECHNICAL_TEMPLATES[self.template.get()]]
        self.details.set(", ".join(labels) or "Bu şablonda teknik alan yok.")

    def validate(self):
        name = self.name.get().strip()
        if not name:
            messagebox.showwarning("Kategori adı", "Kategori adı boş olamaz.", parent=self)
            return False
        self.result = (name, self.template.get())
        return True


class NewLibraryDialog(simpledialog.Dialog):
    def __init__(self, parent, base):
        self.base = base
        super().__init__(parent, title="Yeni kütüphane")

    def body(self, frame):
        self.name = tk.StringVar()
        ttk.Label(frame, text="Kütüphane adı").grid(row=0, column=0, sticky="w", padx=4)
        name = ttk.Entry(frame, textvariable=self.name, width=42)
        name.grid(row=0, column=1, pady=4)
        ttk.Label(frame, text="Kayıt konumu  " + str(self.base / "catalogs"), wraplength=480).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=4, pady=6
        )
        return name

    def validate(self):
        name = self.name.get().strip()
        if not name:
            messagebox.showwarning("Kütüphane adı", "Bir ad gir.", parent=self)
            return False
        self.result = name
        return True


class CatalogAuditDialog(ttk.Frame):
    def __init__(self, parent, database, dbl, *, read_only=False):
        super().__init__(parent, padding=12)
        self.read_only = read_only
        self.database = database
        self.dbl = dbl
        self.timer = None
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.buttonbox()
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.body(frame)
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.table.focus_set()

    def body(self, frame):
        self.status = tk.StringVar(value="Katalog dosyaları kontrol ediliyor…")
        ttk.Label(frame, textvariable=self.status).pack(anchor="w", pady=(0, 6))
        columns = ("level", "ipn", "category", "detail")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", height=16)
        scroll_y = ttk.Scrollbar(frame, command=self.table.yview)
        scroll_x = ttk.Scrollbar(frame, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        scroll_x.pack(side="bottom", fill="x")
        scroll_y.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        for column, title, width in zip(columns, ("Durum", "IPN", "Kategori", "Bulgular"), (72, 155, 120, 530)):
            self.table.heading(column, text=title)
            self.table.column(column, width=width)
        if not self.read_only:
            self.table.bind("<Double-1>", self.edit_part)
            self.table.bind("<Return>", self.edit_part)
        self.refresh_audit()
        return self.table

    def buttonbox(self):
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Geri", command=self.destroy).pack(side="left")
        ttk.Label(bar, text="Kütüphane kontrolü").pack(side="left", padx=10)
        if not self.read_only:
            ttk.Button(bar, text="Parçayı düzenle", command=self.edit_part).pack(side="right")

    def refresh_audit(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.table.delete(*self.table.get_children())
        self.status.set("Katalog dosyaları kontrol ediliyor…")
        self.job = self.worker.submit(audit_catalog, self.database)
        self.timer = self.after(80, self.poll)

    def edit_part(self, event=None):
        if self.read_only:
            return
        if event is not None and event.type == tk.EventType.ButtonPress:
            row = self.table.identify_row(event.y)
        else:
            selection = self.table.selection()
            row = selection[0] if selection else ""
        if not row:
            if event is None:
                self.status.set("Düzenlemek için listeden bir bulgu seç.")
            return
        _, ipn, _, _ = self.table.item(row, "values")
        try:
            database, dbl = prepare_catalog(self.database.parent, connection_folder=self.dbl.parent)
            with closing(sqlite3.connect(database)) as connection:
                part = connection.execute("SELECT category FROM resistors WHERE id = ?", (ipn,)).fetchone()
            if part is None:
                self.refresh_audit()
                return
            if self.master.show_editor:
                self.master.show_editor(database, dbl, category=part[0], ipn=ipn, after_close=self.refresh_audit)
            else:
                from .native_part_ui import PartEditorPanel
                panel = PartEditorPanel(self, database, dbl, self.refresh_audit, category=part[0], ipn=ipn)
                panel.place(x=0, y=0, relwidth=1, relheight=1)
        except (OSError, ValueError, sqlite3.Error, tk.TclError) as error:
            self.status.set(f"Parça açılamadı: {error}")
            return

    def poll(self):
        self.timer = None
        if not self.job.done():
            self.timer = self.after(80, self.poll)
            return
        try:
            count, issues = self.job.result()
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.set(f"Kontrol tamamlanamadı: {error}")
            return
        for issue in issues:
            self.table.insert("", "end", values=issue)
        self.status.set(f"{count} parça kontrol edildi · {len(issues)} bulgu")

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()


class AlternativesDialog(simpledialog.Dialog):
    def __init__(self, parent, database, ipn):
        self.database = database
        self.ipn = ipn
        super().__init__(parent, title=f"Alternatif parçalar · {ipn}")

    def body(self, frame):
        frame.columnconfigure(0, weight=1)
        self.query = tk.StringVar()
        self.status = tk.StringVar()
        ttk.Label(frame, text="Bağlı alternatifler").grid(row=0, column=0, sticky="w")
        self.linked = self.make_table(frame, 1)
        ttk.Button(frame, text="Bağlantıyı kaldır", command=lambda: self.change(False)).grid(
            row=1, column=1, sticky="n", padx=8
        )
        ttk.Label(frame, text="Aday ara (IPN, değer, MPN veya footprint)").grid(
            row=2, column=0, sticky="w", pady=(10, 0)
        )
        search = ttk.Entry(frame, textvariable=self.query)
        search.grid(row=3, column=0, sticky="ew", pady=4)
        self.candidates = self.make_table(frame, 4)
        ttk.Button(frame, text="Alternatif olarak ekle", command=lambda: self.change(True)).grid(
            row=4, column=1, sticky="n", padx=8
        )
        ttk.Label(frame, textvariable=self.status, wraplength=620).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )
        self.reload()
        self.query.trace_add("write", self.filter_candidates)
        return search

    def make_table(self, frame, row):
        columns = ("IPN", "Değer", "MPN", "Footprint")
        table = ttk.Treeview(frame, columns=columns, show="headings", height=6, selectmode="browse")
        for column, width in zip(columns, (160, 75, 140, 230)):
            table.heading(column, text=column)
            table.column(column, width=width)
        scrollbar = ttk.Scrollbar(frame, command=table.yview)
        scrollbar.grid(row=row, column=0, sticky="nse", padx=(0, 1))
        table.configure(yscrollcommand=scrollbar.set)
        table.grid(row=row, column=0, sticky="ew", padx=(0, 18))
        return table

    def buttonbox(self):
        ttk.Button(self, text="Kapat", command=self.cancel).pack(pady=10)
        self.bind("<Escape>", self.cancel)

    def reload(self):
        if is_native(self.database):
            store = NativeParts(self.database)
            self.parts = [(k, r["resistance"], r["mpn"], r["footprint"]) for k,r in store.records.items() if k != self.ipn]
            self.links = store.alternatives(self.ipn) | {k for k in store.records if self.ipn in store.alternatives(k)}
            self.display_parts()
            return
        with closing(sqlite3.connect(self.database)) as connection:
            links = connection.execute(
                "SELECT CASE WHEN first_id = ? THEN second_id ELSE first_id END "
                "FROM part_alternatives WHERE first_id = ? OR second_id = ?",
                (self.ipn, self.ipn, self.ipn),
            ).fetchall()
            self.parts = connection.execute(
                "SELECT id, resistance, mpn, footprint FROM resistors WHERE id <> ? ORDER BY id",
                (self.ipn,),
            ).fetchall()
        self.links = {row[0] for row in links}
        self.display_parts()

    def display_parts(self):
        self.linked.delete(*self.linked.get_children())
        for part in self.parts:
            if part[0] in self.links:
                self.linked.insert("", "end", iid=part[0], values=part)
        self.filter_candidates()

    def filter_candidates(self, *_):
        query = self.query.get().strip().casefold()
        self.candidates.delete(*self.candidates.get_children())
        for part in self.parts:
            if part[0] not in self.links and any(query in value.casefold() for value in part):
                self.candidates.insert("", "end", iid=part[0], values=part)

    def change(self, add):
        selection = (self.candidates if add else self.linked).selection()
        if not selection:
            self.status.set("Önce ilgili listeden bir parça seç.")
            return
        other = selection[0]
        first, second = sorted((self.ipn, other))
        try:
            if is_native(self.database):
                store = NativeParts(self.database)
                links = store.alternatives(first)
                if add:
                    links.add(second)
                else:
                    links.discard(second)
                store.save(first, first if store.symbols else Path(first).stem,
                           dict(store.records[first], alternatives=json.dumps(sorted(links), ensure_ascii=False)))
                self.reload()
                return
            with closing(sqlite3.connect(self.database)) as connection, connection:
                connection.execute("PRAGMA foreign_keys = ON")
                if add:
                    connection.execute(
                        "INSERT OR IGNORE INTO part_alternatives VALUES (?, ?)", (first, second)
                    )
                else:
                    connection.execute(
                        "DELETE FROM part_alternatives WHERE first_id = ? AND second_id = ?",
                        (first, second),
                    )
        except (OSError, ValueError, sqlite3.Error) as error:
            messagebox.showerror("Alternatif bağlantısı kaydedilemedi", str(error), parent=self)
            return
        self.reload()
        self.status.set(f"{other} bağlandı." if add else f"{other} bağlantısı kaldırıldı.")
