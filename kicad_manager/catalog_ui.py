"""KiCad Manager — catalog ui."""

from contextlib import closing
from pathlib import Path
from tkinter import filedialog
from tkinter import messagebox
from tkinter import ttk
import json
import math
import os
import sqlite3
import tkinter as tk

from .catalog_assets import populate_missing_models
from .catalog_data import FIELDS, TECHNICAL_TEMPLATES
from .catalog_records import delete_record, merge_technical, read_record, save_record
from .catalog_dialogs import AlternativesDialog, LibraryPicker
from .catalog_paths import installed
from .common import kicad_share
from .kicad_assets import footprint_model, stock_footprints, stock_symbols
from .portable import refresh_portable
from .supplier_ui import FIELD_SUPPLIERS, choose_supplier_code
from .supplier_fields import product_fields, symbol_defaults
from .widgets import action_menu, asset_warning


EDITOR_FIELDS = FIELDS[:6] + (("maker", "Üretici"),) + FIELDS[6:]


class CatalogWindow:
    standard_libraries = {}

    def __init__(self, window, database, dbl, category, registry=None, audit_editor=False, on_back=None,
                 back_label=None, library_name=None, read_only=False):
        self.window = window.winfo_toplevel()
        self.database = database
        self.dbl = dbl
        self.category = category
        self.selected = None
        self.original_record = None
        editor_fields = EDITOR_FIELDS
        if database is None and dbl.suffix.lower() == ".kicad_sym":
            editor_fields = (*editor_fields, ("reference", "Referans öneki"))
        self.fields = {column: tk.StringVar() for column, _ in editor_fields}
        template = None
        if database is not None:
            with closing(sqlite3.connect(database)) as connection:
                template = connection.execute("SELECT template FROM categories WHERE name = ?", (category,)).fetchone()
        self.technical_spec = TECHNICAL_TEMPLATES.get(template[0], ()) if template else ()
        self.technical_fields = {key: tk.StringVar() for key, _, _ in self.technical_spec}
        self.search = tk.StringVar()
        self.ipn = tk.StringVar()
        self.status = tk.StringVar()
        if window is self.window:
            window.title(f"KiCad Parça Yöneticisi · {library_name or category or 'Tüm parçalar'}")
            window.geometry("1080x680")
            window.minsize(880, 650)
        body = self.body = ttk.Frame(window, padding=16)
        body.pack(fill="both", expand=True)
        toolbar = ttk.Frame(body)
        toolbar.pack(fill="x", pady=(0, 12))
        def back():
            if audit_editor:
                window.destroy()
            else:
                if on_back is not None:
                    on_back()
                else:
                    body.destroy()

        ttk.Button(toolbar, text=back_label or ("Kontrole dön" if audit_editor else "Kategorilere dön"), command=back).pack(
            side="left", padx=(0, 12)
        )
        if database is None:
            ttk.Button(toolbar, text="Parça içe aktar", command=self.import_native).pack(side="left", padx=(0,12))
        ttk.Label(toolbar, text="Parça ara").pack(side="left")
        ttk.Entry(toolbar, textvariable=self.search, width=10).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Button(toolbar, text="KiCad dosya yolunu kopyala",
                   command=lambda: self.copy_path(dbl)).pack(side="right")
        panel = ttk.Panedwindow(body, orient="horizontal")
        panel.pack(fill="both", expand=True)
        listing = ttk.Frame(panel)
        editor = ttk.Frame(panel, padding=(14, 0))
        listing.configure(width=290)
        panel.add(listing, weight=2)
        panel.add(editor, weight=2)
        columns = ("IPN", "Kategori", "Değer", "MPN", "LCSC")
        horizontal = ttk.Scrollbar(listing, orient="horizontal")
        horizontal.pack(side="bottom", fill="x")
        self.table = ttk.Treeview(listing, columns=columns, show="headings", selectmode="browse")
        horizontal.configure(command=self.table.xview)
        self.table.configure(xscrollcommand=horizontal.set)
        if category is None:
            self.table.configure(displaycolumns=("IPN", "Değer", "MPN", "LCSC"))
        scrollbar = ttk.Scrollbar(listing, command=self.table.yview)
        self.table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        for column, width in zip(columns, (125, 80, 55, 110, 80)):
            self.table.heading(column, text=column)
            self.table.column(column, width=width)
        self.table.bind("<<TreeviewSelect>>", self.load_selection)
        sections = ttk.Notebook(editor, width=400, height=260)
        sections.pack(fill="both", expand=True)
        general, cad, suppliers = [ttk.Frame(sections, padding=8) for _ in range(3)]
        for page, title in ((general, "Parça"), (cad, "KiCad"), (suppliers, "Tedarikçiler")):
            sections.add(page, text=title)
            page.columnconfigure(1, weight=1)
        ttk.Label(general, text="Parça adı" if database is None else "IPN").grid(row=0, column=0, sticky="w")
        self.id_entry = ttk.Entry(general, textvariable=self.ipn, state="normal" if database is None else "readonly")
        self.id_entry.grid(row=0, column=1, sticky="ew")
        if database is None:
            self.table.heading("IPN", text="Parça adı")
        for index, (column, label) in enumerate(editor_fields, start=1):
            if column == "category" and category is None:
                continue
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
        if database is None and dbl.suffix.lower() == ".pretty":
            self.build_model_editor(cad, len(editor_fields) + 1)
        if self.technical_spec:
            technical = ttk.LabelFrame(general, text="Teknik alanlar", padding=(8, 3))
            technical.grid(row=len(EDITOR_FIELDS) + 1, columnspan=3, sticky="ew")
            technical.columnconfigure(1, weight=1)
            for row, (key, label, _) in enumerate(self.technical_spec):
                ttk.Label(technical, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8))
                ttk.Entry(technical, textvariable=self.technical_fields[key]).grid(row=row, column=1, sticky="ew", pady=2)
        buttons = ttk.Frame(editor)
        if not read_only:
            buttons.pack(side="bottom", fill="x", pady=(8, 0), before=sections)
        ttk.Button(buttons, text="Yeni parça", command=self.clear).pack(side="left")
        actions = [("Taslak kopyala", self.duplicate), ("Parçayı sil", self.delete_part)]
        if database is not None:
            actions.insert(1, ("Alternatifler", self.open_alternatives))
        action_menu(buttons, "Parça işlemleri", actions).pack(side="left", padx=6)
        ttk.Button(buttons, text="Kaydet", command=self.save).pack(side="right")
        ttk.Label(body, textvariable=self.status).pack(side="bottom", fill="x", pady=(10, 0), before=panel)
        self.search.trace_add("write", self.refresh)
        self.clear()
        try:
            if not read_only and category is not None:
                populate_missing_models(database, category)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.set(f"Eski 3B model yolları tamamlanamadı: {error}")
        self.refresh()
        self.clean_state = self.form_state()

    def form_state(self):
        return (self.ipn.get(), *(v.get() for v in self.fields.values()),
                *(v.get() for v in self.technical_fields.values()),
                *(v.get() for v in getattr(self, "extra_models", ())))

    def search_supplier(self, field):
        query = next((self.fields[key].get().strip() for key in ("mpn", field, "resistance")
                      if self.fields[key].get().strip()), "")
        choose_supplier_code(self.window, field, query, lambda product: self.apply_product(field, product),
                             self.apply_footprint)

    def supplier_matches(self, field, product):
        if field not in FIELD_SUPPLIERS:
            raise ValueError("Bilinmeyen tedarikçi.")
        with closing(sqlite3.connect(self.database)) as connection:
            rows = connection.execute(
                f"SELECT id FROM resistors WHERE (trim({field}) = ? COLLATE NOCASE AND ? <> '') "
                "OR (trim(mpn) = ? COLLATE NOCASE AND ? <> '')",
                ((product.code or "").strip(),) * 2 + ((product.mpn or "").strip(),) * 2,
            )
            return [row[0] for row in rows]

    def receive_product(self, field, product):
        matches = self.supplier_matches(field, product)
        if len(matches) > 1:
            messagebox.showwarning("Birden fazla eşleşme",
                                   "Ürün birden fazla kayıtla eşleşiyor: " + ", ".join(matches),
                                   parent=self.window)
            return
        if matches:
            self.table.selection_set(matches[0])
            self.table.see(matches[0])
            self.load_selection(None)
        self.apply_product(field, product)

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
                    "WHERE (? IS NULL OR r.category = ? COLLATE NOCASE) ORDER BY r.id",
                    (self.category, self.category),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT id, category, resistance, mpn, lcsc, part_code, mouser, digikey, description "
                    "FROM resistors WHERE (? IS NULL OR category = ? COLLATE NOCASE) ORDER BY id",
                    (self.category, self.category),
                ).fetchall()
        for row in rows:
            if any(needle in str(value or "").casefold() for value in row):
                self.table.insert("", "end", iid=row[0], values=row[:5])
        if self.selected and self.table.exists(self.selected):
            self.table.selection_set(self.selected)
            self.table.see(self.selected)
        elif self.selected:
            self.clear()
            self.original_record = None
            self.status.set("Seçili parça listede görünmediği için seçim temizlendi.")


    def load_selection(self, _event):
        selection = self.table.selection()
        if not selection or selection[0] == self.selected:
            return
        with closing(sqlite3.connect(self.database)) as connection:
            row = read_record(connection, selection[0])
        if row:
            self.original_record = row
            self.saved_technical_json = row[-2]
            self.supplier_mpn = None
            self.selected = selection[0]
            self.ipn.set(self.selected)
            for (column, _), value in zip(FIELDS, row):
                self.fields[column].set(value)
            self.fields["maker"].set(row[-1])
            try:
                technical_data = json.loads(row[-2] or "{}")
            except (ValueError, TypeError):
                technical_data = {}
            if not isinstance(technical_data, dict):
                technical_data = {}
            for key, field in self.technical_fields.items():
                field.set(technical_data.get(key, ""))

        self.clean_state = self.form_state()

    def clear(self):
        self.duplicate()
        for field in self.fields.values():
            field.set("")
        for field in self.technical_fields.values():
            field.set("")
        self.fields["category"].set(self.category or "Genel")
        self.saved_technical_json = "{}"
        self.clean_state = self.form_state()

    def duplicate(self):
        self.supplier_mpn = None
        self.selected = None
        self.ipn.set("Kaydederken atanır")
        self.table.selection_remove(*self.table.selection())
        self.status.set("Yeni parça taslağı")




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
        if ipn != self.selected:
            self.load_selection(None)
        expected = self.original_record if self.selected == ipn else None
        if not messagebox.askyesno(
            "Parçayı sil",
            f"{ipn} kodlu parçayı katalogdan silmek istediğine emin misin?\n"
            "Bu işlem geri alınamaz.",
            default=messagebox.NO,
            parent=self.window,
        ):
            return
        try:
            delete_record(self.database, ipn, expected)
        except (sqlite3.Error, ValueError) as error:
            messagebox.showerror("Parça silinemedi", str(error), parent=self.window)
            return
        self.clear()
        self.refresh()
        self.status.set(f"{ipn} silindi.")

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
        ipn = self.selected
        try:
            technical_json = merge_technical(self.saved_technical_json, self.technical_fields, technical_data)
            ipn, snapshot, missing = save_record(
                self.database, self.category, ipn, self.original_record, values, maker,
                technical_json, self.supplier_mpn,
            )
        except (OSError, ValueError, sqlite3.Error) as error:
            messagebox.showerror("Kayıt hatası", str(error), parent=self.window)
            return
        self.original_record = snapshot
        self.saved_technical_json = technical_json
        self.selected = ipn
        self.ipn.set(ipn)
        self.fields["symbol"].set(snapshot[2])
        self.fields["footprint"].set(snapshot[3])
        self.fields["model_3d"].set(snapshot[4])
        message=refresh_portable(self.database)
        if message and installed(self.database):
            with closing(sqlite3.connect(self.database)) as c:
                updated = read_record(c, ipn)
                if updated and updated[:4] + updated[5:] == snapshot[:4] + snapshot[5:]:
                    self.fields["model_3d"].set(updated[4])
                    self.original_record = updated
        self.refresh()
        self.clean_state = self.form_state()
        self.status.set(f"{ipn} kaydedildi. KiCad'de bu kodla ara." + asset_warning(missing)+message)
