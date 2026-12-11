"""Searchable catalog overview and part inspector for the desktop workspace."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .catalog_data import registry_snapshot
from .catalog_dialogs import AlternativesDialog
from .common import kicad_share
from .kicad_assets import find_asset_library
from .previews import render_footprint_3d, render_library_entry
from .storage_layout import asset_root
from .part_list import PartList
from .preview_viewer import PreviewImage, PreviewViewer


NAVY = "#172b3c"
TEAL = "#087e74"
PAPER = "#f2f5f3"
INK = "#172c3e"
MUTED = "#506578"
LINE = "#d5dfe6"


def label(parent, text="", *, size=10, bold=False, color=INK, **options):
    return tk.Label(parent, text=text, font=("Segoe UI", size, "bold" if bold else "normal"),
                    bg=parent.cget("bg"), fg=color, anchor="w", **options)


def card(parent):
    return tk.Frame(parent, bg="white", highlightbackground=LINE, highlightthickness=1)


class CatalogBrowser(tk.Frame):
    def __init__(self, parent, database, edit, add, import_project, supplier, usage):
        super().__init__(parent, bg=PAPER)
        self.database, self.edit, self.supplier = database, edit, supplier
        self.worker = ThreadPoolExecutor(max_workers=2)
        self.timer = None
        self.jobs = {}
        self.current = None
        self.sort_key = "id"
        self.descending = False
        banner = tk.Canvas(self, height=98, bg="#103c40", highlightthickness=0)
        banner.pack(fill="x", pady=(0, 14))
        def draw_banner(event):
            banner.delete("traces")
            for i in range(9):
                x = event.width * .5 + i*14
                y = 5 + i*9
                banner.create_line(x-58, 105, x+4, y, x+50, y, x+70, y-20, x+105, y-20,
                                   fill="#235857", width=1.5, tags="traces")
                banner.create_oval(x+103, y-22, x+107, y-18, outline="#519087", tags="traces")
            banner.tag_lower("traces")
            banner.coords(actions_id, event.width-18, event.height/2)
        banner.create_text(20, 37, anchor="w", text="Parça Kataloğu", fill="white", font=("Segoe UI", 24, "bold"))
        self.summary_id = banner.create_text(22, 72, anchor="w", fill="#b1dbce", font=("Segoe UI", 10))
        self.banner = banner
        header = tk.Frame(banner, bg="#103c40")
        actions_id = banner.create_window(0, 0, anchor="e", window=header)
        banner.bind("<Configure>", draw_banner)
        ttk.Button(header, text="＋  Parça ekle", style="Accent.TButton",
                   command=lambda: add(self.category.get() if self.category.current() > 0 else None)).pack(side="right")
        ttk.Button(header, text="İçe aktar", command=import_project).pack(side="right", padx=8)

        panels = tk.PanedWindow(self, orient="horizontal", bg=PAPER, bd=0, sashwidth=9)
        panels.pack(fill="both", expand=True)
        left, right = card(panels), card(panels)
        self.panels, self.inspector = panels, right
        panels.add(left, minsize=290, stretch="always")
        panels.add(right, minsize=250, width=520, stretch="never")
        filters = tk.Frame(left, bg="white", padx=13, pady=12)
        filters.pack(fill="x")
        filters.columnconfigure(0, weight=2)
        filters.columnconfigure(1, weight=1)
        self.query = tk.StringVar(self)
        search = tk.Frame(filters, bg="#f1f5f3", padx=10, pady=7)
        search.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        icon = tk.Canvas(search, bg="#f1f5f3", width=24, height=20, highlightthickness=0)
        icon.pack(side="left")
        icon.create_oval(2, 2, 13, 13, outline=MUTED, width=2)
        icon.create_line(12, 12, 18, 18, fill=MUTED, width=2)
        entry = tk.Entry(search, textvariable=self.query, bg="#f1f5f3", fg=INK, relief="flat", font=("Segoe UI", 11))
        entry.pack(side="left", fill="x", expand=True)
        hint = label(entry, "MPN, IPN veya değer ara…", color=MUTED)
        hint.configure(bg="#f1f5f3", cursor="xterm")
        hint.place(x=2, rely=.5, anchor="w")
        hint.bind("<Button-1>", lambda _: entry.focus_set())
        entry.bind("<FocusIn>", lambda _: hint.place_forget())
        entry.bind("<FocusOut>", lambda _: hint.place(x=2, rely=.5, anchor="w") if not self.query.get() else None)
        self.query.trace_add("write", lambda *_: hint.place_forget() if self.query.get() else None)
        self.category = ttk.Combobox(filters, state="readonly", width=11)
        self.maker = ttk.Combobox(filters, state="readonly", width=10)
        for col, box in enumerate((self.category, self.maker), 1):
            box.grid(row=1, column=col-1, sticky="ew", padx=(0, 4))
            box.bind("<<ComboboxSelected>>", self.filter)
        chips = tk.Frame(left, bg="white")
        chips.pack(fill="x", padx=10, pady=(0, 10))
        self.scope = "Tümü"
        self.chips = {}
        for title in ("Tümü", "Kaynak eksik", "Tanımlı"):
            control = tk.Button(chips, relief="flat", borderwidth=0, padx=8, pady=3,
                                font=("Segoe UI", 9), activebackground="#daf0eb",
                                command=lambda value=title: self.set_scope(value))
            control.pack(side="left", padx=(0, 4))
            self.chips[title] = control
        self.count = label(left, color=MUTED, size=9)
        self.count.pack(side="bottom", anchor="w", padx=12, pady=5)
        grid = tk.Frame(left, bg="white")
        grid.pack(fill="both", expand=True)
        self.table = PartList(grid, self.inspect, self.open_part, self.sort)
        self.table.pack(fill="both", expand=True)
        self.empty = tk.Frame(grid, bg="white")
        sketch = tk.Canvas(self.empty, width=108, height=78, bg="white", highlightthickness=0)
        sketch.pack()
        sketch.create_oval(20, 5, 90, 75, fill="#edf6f2", outline="")
        for offset in (32, 39, 46):
            sketch.create_line(36, offset, 25, offset, 19, offset-6, 10, offset-6, fill="#80b6a8", width=2)
            sketch.create_line(70, offset, 81, offset, 87, offset+6, 97, offset+6, fill="#80b6a8", width=2)
        sketch.create_rectangle(36, 23, 71, 56, fill="#174d4b", outline="")
        for x in (43, 50, 57, 64):
            sketch.create_line(x, 18, x, 23, fill=TEAL, width=2)
            sketch.create_line(x, 56, x, 61, fill=TEAL, width=2)
        sketch.create_oval(41, 28, 45, 32, fill="#a1e4c9", outline="")
        self.empty_heading = label(self.empty, size=15, bold=True)
        self.empty_heading.pack(pady=(6, 2))
        self.empty_note = label(self.empty, color=MUTED, size=10, wraplength=230, justify="center")
        self.empty_note.pack()

        self.title = label(right, size=19, bold=True, wraplength=295, justify="left")
        self.title.pack(fill="x", padx=14, pady=(14, 0))
        self.subtitle = label(right, color=MUTED)
        self.subtitle.pack(fill="x", padx=14, pady=(0, 10))
        footer = tk.Frame(right, bg="white")
        footer.pack(side="bottom", fill="x", padx=12, pady=10)
        footer.columnconfigure((0, 1), weight=1, uniform="action")
        self.edit_button = ttk.Button(footer, text="Düzenle", style="Accent.TButton", command=self.open_part)
        self.edit_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.usage_button = ttk.Button(footer, text="Nerede kullanılıyor?", command=lambda: usage(self.current))
        self.usage_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self.detail = tk.Frame(right, bg="white")
        self.detail.pack(fill="both", expand=True, padx=12)
        self.query.trace_add("write", self.filter)

    def reload(self):
        self.snap = registry_snapshot(self.database)
        if self.snap.parts and str(self.inspector) not in map(str, self.panels.panes()):
            self.panels.add(self.inspector, minsize=250, width=520, stretch="never")
        elif not self.snap.parts and str(self.inspector) in map(str, self.panels.panes()):
            self.panels.forget(self.inspector)
        for box, first, values in (
                (self.category, "Tüm kategoriler", self.snap.cats),
                (self.maker, "Tüm üreticiler", sorted({p["maker"] for p in self.snap.parts.values() if p["maker"]}, key=str.casefold))):
            previous = box.get() if box.current() > 0 else None
            box.configure(values=(first, *values))
            box.current(values.index(previous) + 1 if previous in values else 0)
        self.banner.itemconfigure(self.summary_id, text=f"{len(self.snap.parts)} parça   ·   {len(self.snap.cats)} kategori")
        self.filter()

    def sort(self, key):
        self.descending = self.sort_key == key and not self.descending
        self.sort_key = key
        self.filter()

    def set_scope(self, value):
        self.scope = value
        self.filter()

    def filter(self, *_):
        terms = self.query.get().casefold().split()
        rows = []
        totals = dict.fromkeys(self.chips, 0)
        for ipn, p in self.snap.parts.items():
            if self.category.current() > 0 and p["category"] != self.category.get():
                continue
            if self.maker.current() > 0 and p["maker"] != self.maker.get():
                continue
            hay = " ".join(str(p.get(k) or "") for k in ("id", "mpn", "resistance", "maker", "description",
                           "category", "part_code", "lcsc", "mouser", "digikey", "footprint")).casefold()
            if all(term in hay for term in terms):
                state = next((s for k, s in (("symbol", "Sembol eksik"), ("footprint", "Footprint eksik"),
                                             ("model_3d", "3B eksik")) if not p[k]), "Tanımlı")
                scope = "Tanımlı" if state == "Tanımlı" else "Kaynak eksik"
                totals["Tümü"] += 1
                totals[scope] += 1
                if self.scope in ("Tümü", scope):
                    rows.append((ipn, p["mpn"] or p["resistance"] or "—", p["category"], state,
                                 p["description"] or p["maker"] or ipn))
        for title, control in self.chips.items():
            control.configure(text=f"{title} ({totals[title]})",
                              bg=TEAL if self.scope == title else "#edf3f6",
                              fg="white" if self.scope == title else INK)
        keys = ("id", "name", "category", "status")
        rows.sort(key=lambda r: str(r[keys.index(self.sort_key)]).casefold(), reverse=self.descending)
        self.table.set_rows(rows, self.current, (self.sort_key, self.descending))
        self.count.configure(text=f"{len(rows)} / {len(self.snap.parts)} parça" if rows or self.snap.parts else "Katalogda henüz parça yok")
        if rows:
            self.empty.place_forget()
        else:
            self.empty_heading.configure(text="Sonuç bulunamadı" if self.snap.parts else "Kataloğunuz boş")
            self.empty_note.configure(text="Aramayı veya seçili filtreleri değiştirin." if self.snap.parts else
                                      "İlk parçanızı ekleyin veya bir KiCad projesinden içe aktarın.")
            self.empty.place(relx=.5, rely=.45, anchor="center")
        self.inspect(rows[self.table.index][0] if rows else None, force=True)

    def open_part(self, _event=None):
        if self.current:
            self.edit(self.snap.parts[self.current]["category"], self.current)

    def inspect(self, ipn, force=False):
        if ipn == self.current and not force:
            return
        self.cancel_previews()
        self.current = ipn
        for child in self.detail.winfo_children():
            child.destroy()
        p = self.snap.parts.get(ipn)
        self.edit_button.state(["!disabled" if p else "disabled"])
        self.usage_button.state(["!disabled" if p else "disabled"])
        self.title.configure(text=(p["mpn"] or p["resistance"] or ipn) if p else "Parça ayrıntıları")
        self.subtitle.configure(text=(p["maker"] or p["category"]) if p else "Listeden bir parça seçin.")
        if not p:
            return
        tabs = tk.Frame(self.detail, bg="white")
        tabs.pack(fill="x")
        general_page = tk.Frame(self.detail, bg="white")
        resources = tk.Frame(self.detail, bg="white", padx=8, pady=8)
        switches = {}
        def show(page):
            for target, (button, line) in switches.items():
                target.pack_forget()
                button.configure(fg=TEAL if target == page else MUTED)
                line.configure(bg=TEAL if target == page else "#e3eae8")
            page.pack(fill="both", expand=True)
        for page, title in ((general_page, "Genel"), (resources, "Kaynaklar")):
            tab = tk.Frame(tabs, bg="white")
            tab.pack(side="left")
            button = tk.Button(tab, text=title, relief="flat", bd=0, bg="white", activebackground="#eff7f4",
                               font=("Segoe UI", 10, "bold"), padx=13, pady=5, command=lambda target=page: show(target))
            button.pack()
            line = tk.Frame(tab, height=2)
            line.pack(fill="x")
            switches[page] = button, line
        show(general_page)
        tk.Button(tabs, text="Alternatifler", relief="flat", bd=0, bg="white", fg=MUTED,
                  font=("Segoe UI", 10, "bold"), padx=8, pady=5,
                  command=lambda: AlternativesDialog(self.winfo_toplevel(), self.database, ipn)).pack(side="left")
        canvas = tk.Canvas(general_page, bg="white", highlightthickness=0, width=1, height=1)
        scroll = ttk.Scrollbar(general_page, command=canvas.yview)
        scroll.pack(side="right", fill="y")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(fill="both", expand=True)
        general = tk.Frame(canvas, bg="white", padx=6, pady=6)
        content = canvas.create_window(0, 0, window=general, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(content, width=e.width))
        general.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        strip = tk.Frame(general, bg="white")
        strip.pack(fill="x", pady=(0, 8))
        strip.columnconfigure((0, 1), weight=1, uniform="drawing")
        self.tiles = {}
        assets = (("model_3d", "3B önizleme"), ("symbol", "Sembol"), ("footprint", "Footprint"))
        self.model_tools = []
        for index, (field, title) in enumerate(assets):
            hero = field == "model_3d"
            bg = "#edf1f5" if hero else "#fafbfd"
            frame = tk.Frame(strip, bg=bg, height=222 if hero else 140,
                             highlightbackground=LINE, highlightthickness=1)
            frame.grid(row=0 if hero else 2, column=max(0, index-1), columnspan=2 if hero else 1,
                       sticky="ew", padx=(0, 4) if index == 1 else (4, 0) if index == 2 else 0)
            frame.pack_propagate(False)
            head = tk.Frame(frame, bg=bg)
            head.pack(fill="x", padx=7, pady=(5, 0))
            label(head, title, size=9, bold=True).pack(side="left")
            if hero:
                for caption in ("Sığdır", "+", "−", "Büyüt"):
                    button = tk.Button(head, text=caption, state="disabled", relief="flat", bd=0,
                                       font=("Segoe UI", 9), bg="white", fg=INK, padx=4, pady=0)
                    self.model_tools.append(button)
                for button in reversed(self.model_tools):
                    button.pack(side="right", padx=1)
            tile = label(frame, "Hazırlanıyor…" if p[field] else "Atanmamış", color=MUTED, size=9)
            tile.configure(anchor="center")
            tile.pack(fill="both", expand=True)
            self.tiles[field] = tile
            if hero:
                hero_frame = frame
        metadata = tk.Frame(strip, bg="white")
        metadata.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)
        metadata.columnconfigure((0, 1), weight=1, uniform="meta")
        footprint_name = (p["footprint"] or "").split(":")[-1]
        metadata_values = []
        for col, (name, value) in enumerate((("IPN", ipn), ("Footprint", footprint_name or "—"))):
            cell = tk.Frame(metadata, bg="white")
            cell.grid(row=0, column=col, sticky="nsew", padx=4)
            label(cell, name, color=MUTED, size=9).pack(anchor="w")
            item = label(cell, value, size=9, bold=True, justify="left", wraplength=100)
            item.pack(fill="x")
            metadata_values.append(item)
        def size_cards(event):
            hero_frame.configure(height=max(165, min(285, round(event.width * .55))))
            for item in metadata_values:
                item.configure(wraplength=max(60, event.width // 2 - 20))
        canvas.bind("<Configure>", size_cards, add="+")
        for name, value in (("Açıklama", p["description"]), ("Kategori", p["category"]), ("Değer", p["resistance"])):
            if value:
                label(resources, name, size=9, color=MUTED).pack(fill="x")
                label(resources, value, wraplength=240, justify="left").pack(fill="x", pady=(0, 5))
        label(general, "Tedarikçiler", bold=True, size=11).pack(fill="x")
        for field, name in (("lcsc", "LCSC"), ("mouser", "Mouser"), ("digikey", "DigiKey")):
            row = tk.Frame(general, bg="white")
            row.pack(fill="x", pady=2)
            tk.Button(row, text="Ara ↗", bd=0, relief="flat", bg="white", fg=TEAL, activebackground="#e1f1eb",
                      font=("Segoe UI", 10, "bold"), cursor="hand2",
                      command=lambda f=field: self.supplier(f, p)).pack(side="right")
            label(row, name, bold=True, width=7).pack(side="left")
            label(row, p[field] or "—", color=MUTED).pack(side="left")
        for field, name in assets:
            row = tk.Frame(resources, bg="#f1f6f7", padx=6, pady=4)
            row.pack(fill="x", pady=(0, 5))
            label(row, name, bold=True).pack(anchor="w")
            label(row, str(p[field] or "Atanmamış"), color=MUTED, wraplength=220,
                  justify="left").pack(anchor="w")
        def start_previews():
            for field in self.tiles:
                if p[field]:
                    self.jobs[field] = self.worker.submit(self.preview, field, p, self.snap.libs)
            self.poll_previews()
        self.timer = self.after(350, start_previews)

    def preview(self, field, part, libraries):
        kind = "symbols" if field == "symbol" else "footprints"
        ref = part["symbol" if field == "symbol" else "footprint"]
        alias, _, name = ref.partition(":")
        if not alias or not name or Path(name).name != name:
            return None
        if alias in libraries:
            _, filename = libraries[alias]
            library = asset_root(self.database.parent) / kind / Path(filename).name
        else:
            library = find_asset_library(alias, kind, None, kicad_share())
        if not library or not library.exists():
            return None
        entry = f"{library.stem}:{name}"
        if field == "model_3d":
            return render_footprint_3d(library.parent, entry, part[field], self.database.parent, catalog=True)
        return render_library_entry(library.parent, entry, field, catalog=True)[0]

    def show_thumbnail(self, tile, png, field):
        artwork = PreviewImage(self.winfo_toplevel(), png)
        last_size = None
        magnification = 1
        def fit(_event=None):
            nonlocal last_size
            size = tile.winfo_width(), tile.winfo_height()
            if size == last_size:
                return
            last_size = size
            scale = artwork.fit(size[0]-14, size[1]-14) * magnification
            tile.image = artwork.scaled(scale)
            tile.configure(image=tile.image, text="")
        name = {"symbol": "Sembol", "footprint": "Footprint", "model_3d": "3B model"}[field]
        title = f"{self.title.cget('text')} · {name}"
        def open_view(_event=None):
            PreviewViewer(self.winfo_toplevel(), title, artwork)
        def magnify(factor):
            nonlocal magnification, last_size
            magnification = max(.5, min(3, magnification * factor)) if factor else 1
            last_size = None
            fit()
        if field == "model_3d":
            for button, command in zip(self.model_tools, (lambda: magnify(0), lambda: magnify(1.25),
                                                         lambda: magnify(.8), open_view)):
                button.configure(state="normal", command=command)
        tile.configure(cursor="hand2", takefocus=True)
        tile.bind("<Double-1>", open_view)
        tile.bind("<Return>", open_view)
        tile.bind("<Configure>", fit)
        fit()

    def poll_previews(self):
        self.timer = None
        for field, job in list(self.jobs.items()):
            if not job.done():
                continue
            tile = self.tiles[field]
            try:
                png = job.result()
                if not png:
                    raise ValueError()
                self.show_thumbnail(tile, png, field)
            except Exception:
                tile.configure(text="Önizleme yok")
            del self.jobs[field]
        if self.jobs:
            self.timer = self.after(100, self.poll_previews)

    def cancel_previews(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        for job in self.jobs.values():
            job.cancel()
        self.jobs.clear()

    def destroy(self):
        self.cancel_previews()
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()
