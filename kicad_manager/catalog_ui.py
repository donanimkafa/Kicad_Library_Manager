"""KiCad Manager — catalog ui."""

from contextlib import closing, nullcontext
from pathlib import Path
from tkinter import filedialog
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk
import json
import math
import os
import sqlite3
import tempfile
import tkinter as tk

from .catalog_assets import collect_catalog_assets, populate_missing_models, require_catalog_assets, staged_catalog_assets
from .catalog_data import (
    FIELDS,
    TECHNICAL_TEMPLATES,
    duplicate_code,
    next_ipn,
    remember_part_sources,
    set_manufacturer,
)
from .catalog_dialogs import AlternativesDialog, LibraryPicker
from .catalog_paths import installed
from .common import kicad_share
from .kicad_assets import footprint_model, stock_footprints, stock_symbols
from .portable import refresh_portable
from .schematic_import_ui import GitHubImportDialog, SchematicImportDialog
from .supplier_ui import FIELD_SUPPLIERS, choose_supplier_code
from .supplier_fields import product_fields, symbol_defaults
from .widgets import action_menu, asset_warning, noteview


EDITOR_FIELDS = FIELDS[:6] + (("maker", "Üretici"),) + FIELDS[6:]


class CatalogWindow:
    standard_libraries = {}

    def __init__(self, window, database, dbl, category, registry=None, audit_editor=False, on_back=None, on_project=None,
                 back_label=None):
        self.window = window
        self.database = database
        self.dbl = dbl
        self.category = category
        self.selected = None
        self.columns = ", ".join(column for column, _ in FIELDS)
        self.fields = {column: tk.StringVar() for column, _ in EDITOR_FIELDS}
        with closing(sqlite3.connect(database)) as connection:
            template = connection.execute("SELECT template FROM categories WHERE name = ?", (category,)).fetchone()
        self.technical_spec = TECHNICAL_TEMPLATES.get(template[0], ()) if template else ()
        self.technical_fields = {key: tk.StringVar() for key, _, _ in self.technical_spec}
        self.search = tk.StringVar()
        self.ipn = tk.StringVar()
        self.status = tk.StringVar()
        window.title(f"KiCad Parça Yöneticisi · {category}")
        window.geometry("1080x680")
        window.minsize(880, 650)
        body = self.body = ttk.Frame(window, padding=16)
        self.on_project = on_project
        body.pack(fill="both", expand=True)
        toolbar = ttk.Frame(body)
        toolbar.pack(fill="x", pady=(0, 12))
        def back():
            if audit_editor:
                window.destroy()
            else:
                body.destroy()
                if on_back is not None:
                    on_back()

        ttk.Button(toolbar, text=back_label or ("Kontrole dön" if audit_editor else "Kategorilere dön"), command=back).pack(
            side="left", padx=(0, 12)
        )
        if not audit_editor:
            action_menu(toolbar, "Parça içe aktar", (
                ("KiCad projesinden parça al", self.import_schematic),
                ("GitHub’dan proje al", self.import_github_project),
            )).pack(side="left", padx=(0, 12))
        ttk.Label(toolbar, text="Parça ara").pack(side="left")
        ttk.Entry(toolbar, textvariable=self.search, width=32).pack(side="left", padx=8)
        ttk.Button(toolbar, text="KiCad dosya yolunu kopyala",
                   command=lambda: self.copy_path(dbl)).pack(side="right")
        panel = ttk.Panedwindow(body, orient="horizontal")
        panel.pack(fill="both", expand=True)
        listing = ttk.Frame(panel)
        editor = ttk.Frame(panel, padding=(14, 0))
        panel.add(listing, weight=3)
        panel.add(editor, weight=2)
        columns = ("IPN", "Kategori", "Değer", "MPN", "LCSC")
        self.table = ttk.Treeview(listing, columns=columns, show="headings", selectmode="browse")
        scrollbar = ttk.Scrollbar(listing, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        for column, width in zip(columns, (125, 80, 55, 110, 80)):
            self.table.heading(column, text=column)
            self.table.column(column, width=width)
        self.table.bind("<<TreeviewSelect>>", self.load_selection)
        sections = ttk.Notebook(editor)
        sections.pack(fill="both", expand=True)
        general, cad, suppliers = [ttk.Frame(sections, padding=8) for _ in range(3)]
        for page, title in ((general, "Parça"), (cad, "KiCad"), (suppliers, "Tedarikçiler")):
            sections.add(page, text=title)
            page.columnconfigure(1, weight=1)
        ttk.Label(general, text="IPN").grid(row=0, column=0, sticky="w")
        ttk.Entry(general, textvariable=self.ipn, state="readonly").grid(row=0, column=1, sticky="ew")
        for index, (column, label) in enumerate(EDITOR_FIELDS, start=1):
            page = general
            if column in ("symbol", "footprint", "model_3d"):
                page = cad
            elif column in FIELD_SUPPLIERS:
                page = suppliers
            ttk.Label(page, text=label).grid(row=index, column=0, sticky="w", padx=(0, 8))
            state = "readonly" if column == "category" else "normal"
            ttk.Entry(page, textvariable=self.fields[column], state=state).grid(row=index, column=1, sticky="ew", pady=4)
            if column in ("symbol", "footprint"):
                ttk.Button(page, text="Seç", command=lambda field=column: self.choose_library_entry(field)).grid(
                    row=index, column=2, padx=(6, 0)
                )
            elif column in FIELD_SUPPLIERS:
                ttk.Button(page, text="Ara", command=lambda field=column: self.search_supplier(field)).grid(
                    row=index, column=2, padx=(6, 0)
                )
            elif column == "model_3d":
                ttk.Button(page, text="Gözat", command=self.choose_model).grid(
                    row=index, column=2, padx=(6, 0)
                )
        if self.technical_spec:
            technical = ttk.LabelFrame(general, text="Teknik alanlar", padding=(8, 3))
            technical.grid(row=len(EDITOR_FIELDS) + 1, columnspan=3, sticky="ew")
            technical.columnconfigure(1, weight=1)
            for row, (key, label, _) in enumerate(self.technical_spec):
                ttk.Label(technical, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8))
                ttk.Entry(technical, textvariable=self.technical_fields[key]).grid(row=row, column=1, sticky="ew", pady=2)
        buttons = ttk.Frame(editor)
        buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Yeni parça", command=self.clear).pack(side="left")
        action_menu(buttons, "Parça işlemleri", (
            ("Taslak kopyala", self.duplicate), ("Alternatifler", self.open_alternatives),
            ("Parçayı sil", self.delete_part),
        )).pack(side="left", padx=6)
        ttk.Button(buttons, text="Kaydet", command=self.save).pack(side="right")
        ttk.Label(body, textvariable=self.status).pack(fill="x", pady=(10, 0))
        self.search.trace_add("write", self.refresh)
        self.clear()
        try:
            populate_missing_models(database, category)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.set(f"Eski 3B model yolları tamamlanamadı: {error}")
        self.refresh()

    def search_supplier(self, field):
        query = next((self.fields[key].get().strip() for key in ("mpn", field, "resistance")
                      if self.fields[key].get().strip()), "")
        choose_supplier_code(self.window, field, query, lambda product: self.apply_product(field, product),
                             self.apply_footprint)

    def apply_product(self, field, product):
        values = product_fields(product, field)
        self.supplier_mpn = values.get("mpn")
        directory = Path(os.environ.get("KICAD10_SYMBOL_DIR") or kicad_share() / "symbols")
        fp_dir = Path(os.environ.get("KICAD10_FOOTPRINT_DIR") or kicad_share() / "footprints")
        note = ""
        if values.get("mpn"):
            try:
                if "symbol" not in self.standard_libraries:
                    self.standard_libraries["symbol"] = stock_symbols(directory)
                defaults = symbol_defaults(directory, self.standard_libraries["symbol"], values["mpn"])
                current_symbol = self.fields["symbol"].get().strip()
                if current_symbol and defaults.get("symbol") != current_symbol:
                    defaults = {}
                for key, value in defaults.items():
                    values.setdefault(key, value)
            except (OSError, UnicodeError, ValueError) as exc:
                note = f" KiCad kütüphanesi okunamadı: {exc}"
        for key, value in values.items():
            if key in (field, "mpn") or not self.fields[key].get().strip():
                if key == "footprint":
                    self.apply_footprint(fp_dir, value)
                else:
                    self.fields[key].set(value)
        self.status.set("Ürün bilgileri forma aktarıldı. Kaydetmeden önce kontrol edin." + note)

    def choose_library_entry(self, field):
        label, variable, folder, index = {
            "symbol": ("Sembol", "KICAD10_SYMBOL_DIR", "symbols", stock_symbols),
            "footprint": ("Footprint", "KICAD10_FOOTPRINT_DIR", "footprints", stock_footprints),
        }[field]
        directory = Path(os.environ.get(variable) or (kicad_share() / folder))
        if field not in self.standard_libraries:
            try:
                entries = index(directory)
            except (OSError, UnicodeError) as error:
                messagebox.showerror(f"{label} kütüphanesi", str(error), parent=self.window)
                return
            if not entries:
                messagebox.showwarning(f"{label} kütüphanesi",
                                       f"Standart KiCad 10 kütüphanesi bulunamadı.\n{directory}",
                                       parent=self.window)
                return
            self.standard_libraries[field] = entries
        selection = LibraryPicker(self.window, self.standard_libraries[field], label, directory, field).result
        if selection:
            if field == "footprint":
                self.apply_footprint(directory, selection)
            else:
                self.fields[field].set(selection)

    def apply_footprint(self, directory, selection):
        current = self.fields["model_3d"].get().strip()
        old_default = footprint_model(directory, self.fields["footprint"].get().strip())
        if not current or current == old_default or (old_default and (
                current.replace("\\", "/").endswith("/models/" + Path(old_default).name)
                or current == f"models/{Path(old_default).name}")):
            self.fields["model_3d"].set(footprint_model(directory, selection))
        self.fields["footprint"].set(selection)
        self.status.set(f"Footprint seçildi: {selection}. Parçaya işlemek için Kaydet’e basın.")

    def choose_model(self):
        path = filedialog.askopenfilename(
            parent=self.window, title="3B model dosyasını seç",
            filetypes=[("KiCad 3B modelleri", ("*.step", "*.stp", "*.wrl")), ("Tüm dosyalar", "*")],
        )
        if path:
            self.fields["model_3d"].set(path)

    def copy_path(self, dbl):
        self.window.clipboard_clear()
        self.window.clipboard_append(str(dbl))
        self.status.set("KiCad bağlantı dosyasının yolu kopyalandı.")

    def refresh(self, *_):
        needle = self.search.get().strip().casefold()
        self.table.delete(*self.table.get_children())
        with closing(sqlite3.connect(self.database)) as connection:
            has_makers = bool(
                connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'kpm_manufacturers'").fetchone()
            )
            if has_makers:
                rows = connection.execute(
                    "SELECT r.id, r.category, r.resistance, r.mpn, r.lcsc, r.part_code, "
                    "r.mouser, r.digikey, r.description, COALESCE(m.manufacturer, '') "
                    "FROM resistors r LEFT JOIN kpm_manufacturers m ON m.id = r.id "
                    "WHERE r.category = ? COLLATE NOCASE ORDER BY r.id",
                    (self.category,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT id, category, resistance, mpn, lcsc, part_code, mouser, digikey, description "
                    "FROM resistors WHERE category = ? COLLATE NOCASE ORDER BY id",
                    (self.category,),
                ).fetchall()
        for row in rows:
            if any(needle in str(value or "").casefold() for value in row):
                self.table.insert("", "end", iid=row[0], values=row[:5])
        if self.selected and self.table.exists(self.selected):
            self.table.selection_set(self.selected)
            self.table.see(self.selected)

    def load_selection(self, _event):
        selection = self.table.selection()
        if not selection or selection[0] == self.selected:
            return
        with closing(sqlite3.connect(self.database)) as connection:
            row = connection.execute(
                f"SELECT {self.columns}, technical_data FROM resistors WHERE id = ?", selection
            ).fetchone()
            maker = ""
            if row and connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'kpm_manufacturers'").fetchone():
                maker_row = connection.execute(
                    "SELECT manufacturer FROM kpm_manufacturers WHERE id = ?", selection
                ).fetchone()
                maker = maker_row[0] if maker_row else ""
        if row:
            self.supplier_mpn = None
            self.selected = selection[0]
            self.ipn.set(self.selected)
            for (column, _), value in zip(FIELDS, row):
                self.fields[column].set(value)
            self.fields["maker"].set(maker)
            try:
                technical_data = json.loads(row[-1] or "{}")
            except (ValueError, TypeError):
                technical_data = {}
            if not isinstance(technical_data, dict):
                technical_data = {}
            for key, field in self.technical_fields.items():
                field.set(technical_data.get(key, ""))

    def clear(self):
        self.duplicate()
        for field in self.fields.values():
            field.set("")
        for field in self.technical_fields.values():
            field.set("")
        self.fields["category"].set(self.category)

    def duplicate(self):
        self.supplier_mpn = None
        self.selected = None
        self.ipn.set("Kaydederken atanır")
        self.table.selection_remove(*self.table.selection())
        self.status.set("Yeni parça taslağı")

    def import_schematic(self):
        path = filedialog.askopenfilename(
            parent=self.window, title="KiCad proje dosyasını veya ana şemayı seç",
            filetypes=[("KiCad projesi veya şeması", ("*.kicad_pro", "*.kicad_sch"))],
        )
        if not path:
            return
        if self.on_project is not None:
            self.body.destroy()
            self.on_project(Path(path), self.category)
            return
        schematic = Path(path).with_suffix(".kicad_sch")
        if not schematic.is_file():
            messagebox.showwarning("Ana şema bulunamadı", f"Beklenen dosya:\n{schematic}", parent=self.window)
            return
        self.open_import(schematic)

    def import_github_project(self):
        url = simpledialog.askstring("GitHub’dan proje al", "Herkese açık GitHub depo veya KiCad dosyası bağlantısı",
                                     parent=self.window)
        if not url:
            return
        with tempfile.TemporaryDirectory(prefix="kicad-github-project-") as folder:
            selected = GitHubImportDialog(self.window, url, Path(folder)).result
            if selected:
                remote, schematic = selected
                self.open_import(schematic, remote)

    def open_import(self, schematic, remote=None):
        dialog = SchematicImportDialog(self.window, self.database, self.category, schematic, remote, dbl=self.dbl)
        result = dialog.result
        if result is not None:
            added, skipped, missing = result
            refresh_portable(self.database)
            self.refresh()
            self.status.set(f"{added} parça eklendi · {skipped} kayıt atlandı." + asset_warning(missing))
            if dialog.alerts:
                noteview(self.window, "Aktarım özeti", "\n\n".join(dialog.alerts))

    def open_alternatives(self):
        selection = self.table.selection()
        if not selection:
            self.status.set("Alternatifleri görmek için kayıtlı bir parça seç.")
            return
        AlternativesDialog(self.window, self.database, selection[0])

    def delete_part(self):
        selection = self.table.selection()
        if not selection:
            self.status.set("Silmek için listeden bir parça seç.")
            return
        ipn = selection[0]
        if not messagebox.askyesno(
            "Parçayı sil",
            f"{ipn} kodlu parçayı katalogdan silmek istediğine emin misin?\n"
            "Bu işlem geri alınamaz.",
            default=messagebox.NO,
            parent=self.window,
        ):
            return
        try:
            with closing(sqlite3.connect(self.database)) as connection, connection:
                connection.execute("PRAGMA foreign_keys = ON")
                cursor = connection.execute(
                    "DELETE FROM resistors WHERE id = ? AND category = ? COLLATE NOCASE",
                    (ipn, self.category),
                )
        except sqlite3.Error as error:
            messagebox.showerror("Parça silinemedi", str(error), parent=self.window)
            return
        self.clear()
        self.refresh()
        self.status.set(f"{ipn} silindi." if cursor.rowcount else f"{ipn} katalogda bulunamadı.")

    def save(self):
        values = [self.fields[column].get().strip() for column, _ in FIELDS]
        maker = self.fields["maker"].get().strip()
        if not all(values[:3]) or ":" not in values[2] or (values[3] and ":" not in values[3]):
            messagebox.showwarning("Parça bilgileri",
                                   "Kategori, değer ve Kütüphane:Sembol gerekli. "
                                   "Footprint girilirse Kütüphane:Footprint biçimini kullan.",
                                   parent=self.window)
            return
        technical_data = {}
        for key, label, kind in self.technical_spec:
            raw = self.technical_fields[key].get().strip()
            if not raw:
                continue
            try:
                value = kind(raw if kind is str else raw.replace(",", "."))
                if kind is not str and not math.isfinite(value):
                    raise ValueError
            except (ValueError, OverflowError):
                messagebox.showwarning("Teknik alan", f"{label} için geçerli bir sayı gir.", parent=self.window)
                return
            technical_data[key] = value
        technical_json = json.dumps(technical_data, ensure_ascii=False)
        ipn = self.selected
        missing = set()
        try:
            with closing(sqlite3.connect(self.database)) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                if not connection.execute("SELECT 1 FROM categories WHERE name = ?", (self.category,)).fetchone():
                    raise sqlite3.DatabaseError("Kategori değişti. Kategori ekranına dönüp yeniden aç.")
                part = dict(zip((column for column, _ in FIELDS), values))
                original = part.copy()
                fields = ("symbol", "footprint", "model_3d")
                codes = ("mpn", "lcsc", "mouser", "digikey")
                saved = None
                if ipn:
                    row = connection.execute(
                        f"SELECT {', '.join((*fields, *codes))} FROM resistors WHERE id = ?", (ipn,)
                    ).fetchone()
                    if row is None:
                        raise ValueError("Parça kaydı bulunamadı.")
                    saved = dict(zip((*fields, *codes), row))
                changed_codes = {key: part[key] for key in codes if saved is None or part[key] != saved[key]}
                duplicate = duplicate_code(connection, changed_codes, ipn)
                if duplicate:
                    raise ValueError(duplicate)
                change_assets = saved is None or any(part[key] != saved[key] for key in fields)
                new_record = not ipn
                if new_record:
                    mpn = original["mpn"] if original["mpn"] == getattr(self, "supplier_mpn", None) else ""
                    ipn = next_ipn(connection, original["category"], original["resistance"],
                                   original["footprint"], original["symbol"], mpn=mpn)
                with (staged_catalog_assets(self.database, connection) if change_assets else nullcontext()) as stage:
                    if change_assets:
                        part["id"] = ipn
                        missing = collect_catalog_assets(self.database, part, connection=connection, destination=stage)
                        require_catalog_assets(missing, explicit_model=bool(original["model_3d"]))
                    values = [part[column] for column, _ in FIELDS]
                    if not new_record:
                        assignments = ", ".join(f"{column} = ?" for column, _ in FIELDS)
                        connection.execute(
                            f"UPDATE resistors SET {assignments}, technical_data = ? WHERE id = ?",
                            (*values, technical_json, ipn)
                        )
                    else:
                        placeholders = ", ".join("?" for _ in range(len(values) + 2))
                        connection.execute(
                            f"INSERT INTO resistors (id, {self.columns}, technical_data) VALUES ({placeholders})",
                            (ipn, *values, technical_json),
                        )
                    set_manufacturer(connection, ipn, maker)
                    remember_part_sources(connection, ipn, original, part)
        except (OSError, ValueError, sqlite3.Error) as error:
            messagebox.showerror("Kayıt hatası", str(error), parent=self.window)
            return
        self.selected = ipn
        self.ipn.set(ipn)
        self.fields["symbol"].set(values[2])
        self.fields["footprint"].set(values[3])
        self.fields["model_3d"].set(values[4])
        message=refresh_portable(self.database)
        if message and installed(self.database):
            with closing(sqlite3.connect(self.database)) as c:
                self.fields["model_3d"].set(c.execute("SELECT model_3d FROM resistors WHERE id=?",(ipn,)).fetchone()[0])
        self.refresh()
        self.status.set(f"{ipn} kaydedildi. KiCad'de bu kodla ara." + asset_warning(missing)+message)
