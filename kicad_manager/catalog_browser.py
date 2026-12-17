"""Searchable catalog overview and part inspector for the desktop workspace."""

from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from tkinter import messagebox
import tkinter as tk
from tkinter import ttk

from .catalog_data import registry_snapshot
from .catalog_dialogs import AlternativesDialog
from .common import kicad_share
from .kicad_assets import find_asset_library, footprint_model
from .previews import render_footprint_3d, render_library_entry
from .storage_layout import asset_root, workspace_model
from .part_list import CatalogList
from .favorites import Favorites
import sqlite3
from .equivalents import demo_parts, suggest
from .native_parts import is_native, native_asset
from .preview_viewer import attach_preview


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


def part_title(part):
    return part.get("display_name") or part["mpn"] or part["resistance"] or part["id"]


def resolve_library(database, kind, alias, libraries):
    if not alias or Path(alias).name != alias or alias in (".", ".."):
        return None
    local = native_asset(database, kind, alias) if is_native(database) else None
    if local:
        return local
    if alias in libraries:
        _, filename = libraries[alias]
        return asset_root(database.parent) / kind / Path(filename).name
    return find_asset_library(alias, kind, None, kicad_share())


def footprint_models(database, libraries):
    """Resolve each linked footprint once per source and scan."""
    @cache
    def library_for(alias):
        return resolve_library(database, "footprints", alias, libraries)

    @cache
    def lookup(ref):
        alias, _, name = ref.partition(":")
        if not name or Path(name).name != name:
            return ""
        try:
            library = library_for(alias)
            if library:
                model = footprint_model(library.parent, f"{library.stem}:{name}")
                return model if isinstance(model, str) else ""
        except (OSError, ValueError, IndexError, TypeError):
            # A broken link must not hide the component or the rest of its library.
            return ""
        return ""

    return lookup


def combined_snapshot(sources):
    parts, categories, errors, loaded = {}, set(), [], []
    for database, name, archived in sources:
        if database.suffix.lower() == ".pretty":
            continue
        try:
            if not database.exists():
                raise FileNotFoundError(database)
            snapshot = registry_snapshot(database)
            model_for = footprint_models(database, snapshot.libs)
            source_parts = {}
            for key, part in snapshot.parts.items():
                if not all(field in part for field in ("category", "maker", "mpn", "resistance", "symbol",
                                                       "footprint", "model_3d", "description", "lcsc", "mouser", "digikey")):
                    raise ValueError("Katalog alanları eksik")
                if (part["symbol"] or "").strip() in ("", "~"):
                    continue
                row = dict(part, source=database, library=name, archived=archived, aliases=snapshot.libs)
                if row["footprint"] and not row["model_3d"]:
                    row["model_3d"] = model_for(row["footprint"])
                source_parts[database, key] = row
            categories.update(p["category"] or "" for p in source_parts.values())
            parts.update(source_parts)
            loaded.append(name)
        except Exception as error:
            errors.append(f"{name} · {error}")
    return SimpleNamespace(parts=parts, cats=sorted(categories, key=str.casefold), libs={},
                           sources=loaded, errors=errors)


class CatalogBrowser(tk.Frame):
    def __init__(self, parent, database, edit, add, supplier, *, sources=None):
        super().__init__(parent, bg=PAPER)
        self.database, self.edit, self.supplier = database, edit, supplier
        self.sources = sources
        self.favorites = Favorites()
        self.only_favorites = False
        self.scan_timer = None
        self.scan = None
        if sources:
            self.snap = combined_snapshot([])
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
        banner.create_text(20, 37, anchor="w", text="Tüm Parçalar" if sources else "Parça Kataloğu", fill="white", font=("Segoe UI", 24, "bold"))
        self.summary_id = banner.create_text(22, 72, anchor="w", fill="#b1dbce", font=("Segoe UI", 10))
        self.banner = banner
        header = tk.Frame(banner, bg="#103c40")
        actions_id = banner.create_window(0, 0, anchor="e", window=header)
        banner.bind("<Configure>", draw_banner)
        if sources:
            self.refresh_button = ttk.Button(header, text="Yenile", style="Accent.TButton", command=self.scan_sources)
            self.refresh_button.pack(side="right")
            self.warning = ttk.Button(header, command=lambda: messagebox.showwarning(
                "Okunamayan kütüphaneler", "\n".join(self.snap.errors), parent=self.winfo_toplevel()))
        else:
            ttk.Button(header, text="＋  Parça ekle", style="Accent.TButton",
                       command=lambda: add(self.category.get() if self.category.current() > 0 else None)).pack(side="right")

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
        self.entry = entry
        self.favorite_filter = tk.Button(search, text="☆ Favoriler", command=self.toggle_filter,
                                         bg="#f1f5f3", fg=TEAL, relief="flat", bd=0, cursor="hand2")
        self.favorite_filter.pack(side="right")
        entry.configure(width=6)
        entry.pack(side="left", fill="x", expand=True)
        hint = label(entry, "Parça adı, MPN, IPN veya özellik ara…", color=MUTED)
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
        if sources:
            self.library = ttk.Combobox(filters, state="readonly", width=12, values=("Tüm kütüphaneler",))
            self.library.current(0)
            self.library.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(8, 0))
            self.library.bind("<<ComboboxSelected>>", self.filter)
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
        self.table = CatalogList(grid, self.inspect, self.open_part, self.sort, self.context_menu, self.toggle_star)
        self.table.canvas.bind("<Control-c>", lambda _: self.copy_selection())
        self.table.canvas.bind("<Control-d>", lambda _: self.change_favorites())
        self.popup = tk.Menu(self, tearoff=False)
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

        self.demo_button = ttk.Button(self.empty, text="Muadil demosunu dene", command=self.demo)
        self.title = label(right, size=19, bold=True, wraplength=295, justify="left")
        self.title.pack(fill="x", padx=14, pady=(14, 0))
        self.subtitle = label(right, color=MUTED)
        self.subtitle.pack(fill="x", padx=14, pady=(0, 10))
        footer = tk.Frame(right, bg="white")
        footer.pack(side="bottom", fill="x", padx=12, pady=10)
        footer.columnconfigure(0, weight=1, uniform="action")
        self.edit_button = ttk.Button(footer, text="Düzenle", style="Accent.TButton", command=self.open_part)
        self.edit_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.match_button = ttk.Button(footer, text="Muadil bul", command=self.show_matches)
        self.match_button.grid(row=0, column=1, sticky="ew")
        self.detail = tk.Frame(right, bg="white")
        self.detail.pack(fill="both", expand=True, padx=12)
        self.query.trace_add("write", self.filter)

    def scan_sources(self):
        if self.scan is not None:
            return
        sources = self.sources()
        self.refresh_button.state(["disabled"])
        self.edit_button.state(["disabled"])
        self.banner.itemconfigure(self.summary_id, text="Kütüphaneler taranıyor…")
        self.scan = self.worker.submit(combined_snapshot, sources)
        self.scan_timer = self.after(40, self.finish_scan)

    def finish_scan(self):
        if not self.scan.done():
            self.scan_timer = self.after(40, self.finish_scan)
            return
        job, self.scan, self.scan_timer = self.scan, None, None
        self.refresh_button.state(["!disabled"])
        self.reload(job.result())

    def reload(self, snapshot=None):
        self.favorites.reload()
        self.snap = registry_snapshot(self.database) if snapshot is None else snapshot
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
        if self.sources:
            names = self.snap.sources
            previous = self.library.get() if self.library.current() > 0 else None
            self.library.configure(values=("Tüm kütüphaneler", *names))
            self.library.current(names.index(previous) + 1 if previous in names else 0)
            self.banner.itemconfigure(self.summary_id, text=f"{len(self.snap.parts)} parça   ·   {len(names)} kütüphane")
            self.warning.pack_forget()
            if self.snap.errors:
                self.warning.configure(text=f"{len(self.snap.errors)} uyarı")
                self.warning.pack(side="right", padx=6)
        self.filter()

    def favorite_key(self, key):
        part = self.snap.parts[key]
        return self.favorites.key(part.get("source", self.database), part["id"])

    def toggle_filter(self):
        self.only_favorites = not self.only_favorites
        self.favorite_filter.configure(text="★ Favoriler" if self.only_favorites else "☆ Favoriler",
                                       fg="#996008" if self.only_favorites else TEAL)
        self.filter()

    def toggle_star(self, key):
        self.change_favorites({key})

    def change_favorites(self, selected=None):
        keys = self.table.selected if selected is None else selected
        if keys:
            try:
                self.favorites.update([self.favorite_key(key) for key in keys], not keys <= self.table.stars)
            except (OSError, sqlite3.Error) as error:
                messagebox.showerror("Favoriler kaydedilemedi", str(error), parent=self.winfo_toplevel())
            self.filter()
        return "break"

    def copy_selection(self, fields=("id", "mpn", "resistance", "footprint")):
        rows = [self.snap.parts[row[0]] for row in self.table.items if row[0] in self.table.selected]
        if rows:
            self.clipboard_clear()
            self.clipboard_append("\n".join("\t".join(str(p.get(k) or "") for k in fields) for p in rows))
        return "break"

    def context_menu(self, event):
        menu = self.popup
        menu.delete(0, "end")
        selected = self.table.selected
        if len(selected) == 1:
            if not self.snap.parts[self.current].get("archived") and self.scan is None:
                menu.add_command(label="Düzenle", command=self.open_part)
            menu.add_command(label="Muadil bul", command=self.show_matches)
            menu.add_separator()
        action = "Favorilerden çıkar" if selected <= self.table.stars else "Favorilere ekle"
        menu.add_command(label=f"{action} ({len(selected)})", accelerator="Ctrl+D", command=self.change_favorites)
        menu.add_command(label="Satırları kopyala", accelerator="Ctrl+C", command=self.copy_selection)
        for field, text in (("id", "IPN"), ("mpn", "MPN"), ("footprint", "Footprint")):
            menu.add_command(label=f"{text} kopyala", command=lambda k=field: self.copy_selection((k,)))
        menu.add_separator()
        menu.add_command(label="Tümünü seç", accelerator="Ctrl+A", command=self.table.select_all)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def focus_search(self):
        self.scope = "Tümü"
        if self.only_favorites:
            self.toggle_filter()
        for box in (self.category, self.maker, getattr(self, "library", None)):
            if box is not None and box.cget("values"):
                box.current(0)
        self.filter()
        self.entry.focus_set()
        self.entry.selection_range(0, "end")

    def sort(self, key):
        self.descending = self.sort_key == key and not self.descending
        self.sort_key = key
        self.filter()

    def set_scope(self, value):
        self.scope = value
        self.filter()

    def filter(self, *_):
        terms = self.query.get().casefold().split()
        library = self.library.get() if self.sources and self.library.current() > 0 else None
        category = self.category.get() if self.category.current() > 0 else None
        maker = self.maker.get() if self.maker.current() > 0 else None
        rows = []
        totals = dict.fromkeys(self.chips, 0)
        self.table.stars = ({key for key in self.snap.parts if self.favorite_key(key) in self.favorites.keys}
                            if self.favorites.keys else set())
        for ipn, p in self.snap.parts.items():
            if self.only_favorites and ipn not in self.table.stars:
                continue
            if library and p["library"] != library:
                continue
            if category and p["category"] != category:
                continue
            if maker and p["maker"] != maker:
                continue
            hay = " ".join(str(p.get(k) or "") for k in ("id", "mpn", "resistance", "maker", "description",
                          "category", "library", "symbol", "part_code", "lcsc", "mouser", "digikey",
                          "footprint", "display_name", "custom_properties")).casefold()
            if all(term in hay for term in terms):
                state = next((s for k, s in (("symbol", "Sembol eksik"), ("footprint", "Footprint eksik"),
                                             ("model_3d", "3B eksik")) if not p[k]), "Tanımlı")
                scope = "Tanımlı" if state == "Tanımlı" else "Kaynak eksik"
                totals["Tümü"] += 1
                totals[scope] += 1
                if self.scope in ("Tümü", scope):
                    summary = p.get("library") or p["description"] or p["maker"] or p["id"]
                    if self.sources and p["footprint"]:
                        summary = f"{p['footprint']}  ·  {summary}"
                    if p.get("display_name") and p["mpn"] and p["mpn"] != p["display_name"]:
                        summary = f"{p['mpn']}  ·  {summary}"
                    rows.append((ipn, part_title(p), p["category"], state, summary))
        for title, control in self.chips.items():
            control.configure(text=f"{title} ({totals[title]})",
                              bg=TEAL if self.scope == title else "#edf3f6",
                              fg="white" if self.scope == title else INK)
        keys = ("id", "name", "category", "status")
        column = keys.index(self.sort_key)
        rows.sort(key=lambda r: str(self.snap.parts[r[0]]["id"] if column == 0 else r[column]).casefold(),
                  reverse=self.descending)
        self.table.set_rows(rows, self.current, (self.sort_key, self.descending))
        self.count.configure(text=f"{len(rows)} / {len(self.snap.parts)} parça" if rows or self.snap.parts else "Katalogda henüz parça yok")
        self.demo_button.pack_forget()
        if not self.snap.parts:
            self.demo_button.pack(pady=8)
        if rows:
            self.empty.place_forget()
        else:
            self.empty_heading.configure(text="Sonuç bulunamadı" if self.snap.parts else "Kataloğunuz boş")
            self.empty_note.configure(text="Aramayı veya seçili filtreleri değiştirin." if self.snap.parts else
                                      "İlk parçanızı ekleyin.")
            if self.only_favorites:
                self.empty_heading.configure(text="Favori bulunamadı")
                self.empty_note.configure(text="Favoriler filtresini kapatıp satırdaki yıldızı seçin.")
            if self.sources and not self.snap.parts:
                self.empty_heading.configure(text="Parça bulunamadı")
                self.empty_note.configure(text="Kütüphanelerinizi kontrol edin ve listeyi yenileyin.")
            self.empty.place(relx=.5, rely=.45, anchor="center")
        self.inspect(rows[self.table.index][0] if rows else None, force=True)

    def open_part(self, _event=None):
        if self.current and self.scan is None and len(self.table.selected) == 1:
            part = self.snap.parts[self.current]
            if self.sources:
                if not part["archived"]:
                    self.edit(part)
            else:
                self.edit(part["category"], self.current)

    def demo(self):
        self.match_panel(self, demo_parts(), "R-REF", demo=True)

    def show_matches(self):
        if self.current is not None:
            self.match_panel(self.inspector, self.snap.parts, self.current)

    def match_panel(self, parent, parts, key, demo=False):
        if getattr(self, "match_view", None) is not None and self.match_view.winfo_exists():
            self.match_view.destroy()
        matches, note = suggest(parts, key)
        base = parts[key]
        panel = tk.Frame(parent, bg="white", padx=10, pady=8)
        self.match_view = panel
        panel.place(relwidth=1, relheight=1)
        bar = tk.Frame(panel, bg="white")
        bar.pack(fill="x")
        ttk.Button(bar, text="Geri", command=panel.destroy).pack(side="right")
        label(bar, "Muadil demosu" if demo else "Muadil adayları", bold=True, size=12).pack(side="left")
        text = tk.Text(panel, wrap="word", bg="white", fg=INK, bd=0, padx=5, pady=6,
                       font=("Segoe UI", 10), cursor="arrow", width=1, height=1)
        scroll = ttk.Scrollbar(panel, command=text.yview)
        scroll.pack(side="right", fill="y")
        text.configure(yscrollcommand=scroll.set)
        text.pack(fill="both", expand=True)
        text.tag_configure("strong", font=("Segoe UI", 10, "bold"), foreground=TEAL, spacing1=7)
        text.tag_configure("warning", foreground="#84521d", spacing1=4)
        text.tag_configure("muted", foreground=MUTED)
        def line(value, style=""):
            text.insert("end", value + "\n", style)
        if demo:
            line("Örnek veriler · Kütüphaneye kayıt yapılmaz.", "muted")
        else:
            line("Tüm kütüphaneler" if self.sources else "Seçili kütüphane · Daha geniş arama için Tüm Parçalar sekmesini kullanın.", "muted")
        line(f'{base.get("mpn") or base["id"]}  ·  {base.get("resistance") or "—"}', "strong")
        line(base.get("original_footprint") or base.get("footprint") or "Footprint yok")
        line("Ön eleme sonucudur. Pin dizilimini, fiziksel ölçüleri ve çalışma koşullarını veri sayfasından doğrulayın.", "warning")
        if note:
            line(note, "muted")
        for match in matches:
            part = parts[match.key]
            line(f'{part.get("mpn") or part["id"]}  ·  {part["resistance"]}', "strong")
            line("  ·  ".join(str(v) for v in (part.get("library"), part.get("maker"), part["id"]) if v), "muted")
            for comparison in match.comparisons:
                line(comparison)
            if match.missing:
                line("Kontrol gerekli  ·  " + ", ".join(match.missing), "warning")
        if demo:
            line("Elenen örnekler", "strong")
            line("R-C  ·  %5 tolerans, %1 gereksinimini karşılamıyor.")
            line("R-D  ·  0805 footprint, 0603 ile eşleşmiyor.")
        text.configure(state="disabled")
        return panel

    def inspect(self, ipn, force=False):
        if self.snap.parts:
            self.count.configure(text=f"{len(self.table.items)} / {len(self.snap.parts)} parça   ·   {len(self.table.selected)} seçili")
        if ipn == self.current and not force and len(self.table.selected) == 1 and not self.edit_button.instate(["disabled"]):
            return
        self.cancel_previews()
        if getattr(self, "match_view", None) is not None and self.match_view.winfo_exists():
            self.match_view.destroy()
        self.current = ipn
        for child in self.detail.winfo_children():
            child.destroy()
        p = self.snap.parts.get(ipn)
        self.match_button.state(["!disabled" if p else "disabled"])
        archived = bool(p and p.get("archived"))
        self.edit_button.state(["!disabled" if p and not archived and self.scan is None and len(self.table.selected) == 1 else "disabled"])
        if self.sources:
            self.edit_button.configure(text="Arşivde · Salt okunur" if archived else "Kaynağında düzenle")
        self.title.configure(text=part_title(p) if p else "Parça ayrıntıları")
        self.subtitle.configure(text=(p["maker"] or p["category"]) if p else "Listeden bir parça seçin.")
        if not p:
            return
        database = p.get("source", self.database)
        if self.sources:
            self.subtitle.configure(text=p["library"] + "   ·   " + (p["maker"] or p["category"]))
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
                  state="disabled" if archived else "normal",
                  command=lambda: AlternativesDialog(self.winfo_toplevel(), database, p["id"])).pack(side="left")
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
        for col, (name, value) in enumerate((("IPN", p["id"]), ("Footprint", footprint_name or "—"))):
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
        if p.get("display_name") and p["mpn"] and p["mpn"] != p["display_name"]:
            label(general, f"MPN   {p['mpn']}", color=MUTED, wraplength=300, justify="left").pack(fill="x")
        if p.get("custom_properties"):
            label(general, "Ek özellikler", bold=True, size=11).pack(fill="x", pady=(6, 2))
            for key, value in p["custom_properties"].items():
                label(general, f"{key}   ·   {value}", wraplength=300, justify="left").pack(fill="x")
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
                    self.jobs[field] = self.worker.submit(self.preview, field, p, p.get("aliases", self.snap.libs))
            self.poll_previews()
        self.timer = self.after(350, start_previews)

    def preview(self, field, part, libraries):
        database = part.get("source", self.database)
        kind = "symbols" if field == "symbol" else "footprints"
        ref = part["symbol" if field == "symbol" else "footprint"]
        alias, _, name = ref.partition(":")
        if not alias or not name or Path(name).name != name:
            return None
        library = resolve_library(database, kind, alias, libraries)
        if not library or not library.exists():
            return None
        entry = f"{library.stem}:{name}"
        if field == "model_3d":
            root = database.parent.parent if is_native(database) else database.parent
            model = part[field]
            if is_native(database) and not model.startswith(("${", "kicad-embed://")) and not Path(model).is_absolute():
                model = str(workspace_model(model, library / (name + ".kicad_mod"), root))
            return render_footprint_3d(library.parent, entry, model, root, catalog=True)
        return render_library_entry(library.parent, entry, field, catalog=True)[0]

    def show_thumbnail(self, tile, png, field):
        name = {"symbol": "Sembol", "footprint": "Footprint", "model_3d": "3B model"}[field]
        title = f"{self.title.cget('text')} · {name}"
        attach_preview(tile, png, title, self.model_tools if field == "model_3d" else ())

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
        if self.scan_timer is not None:
            self.after_cancel(self.scan_timer)
        self.cancel_previews()
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()
