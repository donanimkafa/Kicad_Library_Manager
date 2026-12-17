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

from .catalog_assets import picked_model_path, populate_missing_models
from .catalog_data import FIELDS, TECHNICAL_TEMPLATES
from .catalog_records import delete_record, merge_technical, read_record, save_record
from .catalog_dialogs import AlternativesDialog, LibraryPicker
from .catalog_paths import installed
from .common import kicad_share
from .custom_properties import validate_properties
from .kicad_assets import footprint_model, stock_symbols
from .portable import refresh_portable
from .property_editor import PropertyEditor
from .supplier_ui import FIELD_SUPPLIERS, choose_supplier_code
from .suppliers import Product
from .jlc_import import code_from
from .library_index import LibraryEntry
from .supplier_fields import product_fields, symbol_defaults
from .widgets import action_menu, asset_warning


EDITOR_FIELDS = FIELDS[:6] + (("maker", "Üretici"),) + FIELDS[6:]


def scrollable_part_fields(page):
    """Keep the last fields reachable when the part editor is short."""
    page.rowconfigure(0, weight=1)
    page.columnconfigure(0, weight=1)
    canvas = tk.Canvas(page, width=1, height=1, highlightthickness=0,
                       background=ttk.Style(page).lookup("TFrame", "background"))
    scroll = ttk.Scrollbar(page, command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    body = ttk.Frame(canvas)
    body.columnconfigure(1, weight=1)
    window = canvas.create_window(0, 0, window=body, anchor="nw")
    def resize(_event):
        height = max(canvas.winfo_height(), body.winfo_reqheight())
        width = canvas.winfo_width()
        canvas.itemconfigure(window, width=width, height=height)
        canvas.configure(scrollregion=(0, 0, width, height))
        if height > canvas.winfo_height():
            scroll.grid(row=0, column=1, sticky="ns")
        else:
            scroll.grid_remove()
    canvas.bind("<Configure>", resize)
    body.bind("<Configure>", resize)
    def wheel(event):
        canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
    for widget in (body, canvas):
        widget.bind("<MouseWheel>", wheel)
    return body


class CatalogWindow:
    standard_libraries = {}

    def __init__(self, window, database, dbl, category, registry=None, audit_editor=False, on_back=None,
                 back_label=None, library_name=None, read_only=False, on_jlc=None):
        self.window = window.winfo_toplevel()
        self.database = database
        self.registry = registry
        self.picker = None
        self.picked_libraries = {}
        self.auto_model = ""
        self.dbl = dbl
        self.category = category
        self.selected = None
        self.original_record = None
        editor_fields = EDITOR_FIELDS
        if database is not None:
            editor_fields = (("display_name", "Parça adı"), *editor_fields)
        elif dbl.suffix.lower() == ".kicad_sym":
            editor_fields = (*editor_fields, ("reference", "Referans öneki"))
        self.fields = {column: tk.StringVar() for column, _ in editor_fields}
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
        part_page, cad, suppliers = [ttk.Frame(sections, padding=8) for _ in range(3)]
        for page, title in ((part_page, "Parça"), (cad, "KiCad"), (suppliers, "Tedarikçiler")):
            sections.add(page, text=title)
        for page in (cad, suppliers):
            page.columnconfigure(1, weight=1)
        general = scrollable_part_fields(part_page)
        ttk.Label(general, text="Parça adı" if database is None else "IPN").grid(row=0, column=0, sticky="w")
        self.id_entry = ttk.Entry(general, width=1, textvariable=self.ipn,
                                  state="normal" if database is None else "readonly")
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
            entry = ttk.Entry(page, width=1, textvariable=self.fields[column], state=state)
            entry.grid(row=index, column=1, sticky="ew", pady=4)
            if column in ("symbol", "footprint"):
                ttk.Button(page, text="Seç", command=lambda field=column: self.choose_library_entry(field)).grid(
                    row=index, column=2, padx=(6, 0)
                )
            elif column in FIELD_SUPPLIERS:
                if column == "lcsc":
                    self.lcsc_entry = entry
                ttk.Button(page, text="Ara", command=lambda field=column: self.search_supplier(field)).grid(
                    row=index, column=2, padx=(6, 0)
                )
            elif column == "model_3d":
                ttk.Button(page, text="Gözat", command=self.choose_model).grid(
                    row=index, column=2, padx=(6, 0)
                )
        if on_jlc and not read_only:
            self.jlc_button = ttk.Button(suppliers, text="JLC2KiCadLib ile getir", style="Accent.TButton",
                                         command=lambda: self.fetch_jlc(on_jlc))
            self.jlc_button.grid(row=len(editor_fields) + 1, column=1, columnspan=2, sticky="w", pady=(8, 0))
            self.lcsc_entry.bind("<Return>", lambda _: self.jlc_button.invoke())
        if database is None and dbl.suffix.lower() == ".pretty":
            self.build_model_editor(cad, len(editor_fields) + 1)
        self.technical_panel = ttk.LabelFrame(general, text="Teknik alanlar", padding=(8, 3))
        self.build_technical_fields()
        self.property_editor = None
        if database is not None or dbl.suffix.lower() == ".kicad_sym":
            self.property_editor = PropertyEditor(general)
            row = len(editor_fields) + 2
            general.rowconfigure(row, weight=1, minsize=136)
            self.property_editor.grid(row=row, columnspan=3, sticky="nsew", pady=(8, 0))
        for child in general.winfo_children():
            if isinstance(child, (ttk.Entry, ttk.Label)):
                child.bind("<MouseWheel>", lambda e: general.master.yview_scroll(-1 if e.delta > 0 else 1, "units"))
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

    def build_technical_fields(self):
        template = None
        if self.database is not None and self.category is not None:
            with closing(sqlite3.connect(self.database)) as connection:
                template = connection.execute("SELECT template FROM categories WHERE name = ?", (self.category,)).fetchone()
        self.technical_spec = TECHNICAL_TEMPLATES.get(template[0], ()) if template else ()
        self.technical_fields = {key: tk.StringVar() for key, _, _ in self.technical_spec}
        panel = self.technical_panel
        for widget in panel.winfo_children():
            widget.destroy()
        if not self.technical_spec:
            panel.grid_remove()
            return
        panel.grid(row=len(self.fields) + 1, columnspan=3, sticky="ew")
        panel.columnconfigure(1, weight=1)
        for row, (key, label, _) in enumerate(self.technical_spec):
            ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w", padx=(0, 8))
            ttk.Entry(panel, width=1, textvariable=self.technical_fields[key]).grid(row=row, column=1, sticky="ew", pady=2)

    def fetch_jlc(self, open_preview):
        values = {key: var.get().strip() for key, var in self.fields.items()}
        try:
            code = code_from(values["lcsc"])
        except ValueError as error:
            self.status.set(str(error))
            self.lcsc_entry.focus_set()
            return
        product = Product(code, values["mpn"], values["description"], None,
                          details={"Üretici": values["maker"]}, datasheet=values["datasheet"])
        open_preview(product)

    def form_state(self):
        return (self.ipn.get(), *(v.get() for v in self.fields.values()),
                *(v.get() for v in self.technical_fields.values()),
                *(v.get() for v in getattr(self, "extra_models", ())),
                self.property_editor.rows() if self.property_editor else ())

    def load_properties(self, properties=()):
        if self.property_editor:
            self.property_editor.set_rows(properties)
            self.original_properties = self.property_editor.rows()

    def reload_imported_part(self, key, assets):
        # Load the committed row (including the database edit token) before
        # restoring unsaved user input. Empty defaults must not erase new data.
        variables = self.fields | self.technical_fields
        edits = {name: var.get() for (name, var), old in zip(variables.items(), self.clean_state[1:])
                 if name not in assets and var.get() != old}
        picks = self.picked_libraries.copy()
        draft_name = self.ipn.get() if self.database is None and self.ipn.get() != self.clean_state[0] else ""
        custom = self.property_editor.rows() if self.property_editor else ()
        original = getattr(self, "original_properties", ())
        extras = tuple(var.get() for var in getattr(self, "extra_models", ()))
        keep_extras = extras != getattr(self, "original_extras", ())
        if self.category is not None and "category" in assets and self.category != assets["category"]:
            self.category = assets["category"]
            self.build_technical_fields()
            self.refresh()
        if not self.table.exists(key):
            return
        self.selected = None
        self.table.selection_set(key)
        self.table.see(key)
        self.load_selection(None)
        if draft_name:
            self.ipn.set(draft_name)
        if self.property_editor and custom != original:
            known = {name.casefold() for name, _ in (*original, *custom)}
            added = [(name, value) for name, value in self.original_properties if name.casefold() not in known]
            self.property_editor.set_rows((*custom, *added))
        variables = self.fields | self.technical_fields
        for name, value in edits.items():
            if name in variables:
                variables[name].set(value)
        for field, entry in picks.items():
            if field not in assets and self.fields[field].get() == entry.ref:
                self.picked_libraries[field] = entry
        if keep_extras and "model_3d" not in assets:
            self.reset_models(extras)

    def apply_jlc_import(self, code, assets):
        """Update only the links that were actually transferred for this part."""
        key = assets.get("ipn")
        if key and self.selected not in (None, key):
            self.status.set(f"{code} {key} kaydına aktarıldı. Açık parça değiştirilmedi.")
            return
        if self.database is None:
            kind = self.store.kind
            if assets.get(kind + "_library") == self.dbl:
                name = assets[kind].partition(":")[2]
                if kind == "symbol" or self.selected or self.ipn.get().strip() in ("", name):
                    key = name if kind == "symbol" else name + ".kicad_mod"
        if key and self.selected in (None, key):
            self.reload_imported_part(key, assets)
        for field in ("symbol", "footprint"):
            if field not in assets:
                continue
            self.fields[field].set(assets[field])
            self.picked_libraries.pop(field, None)
            library = assets.get(field + "_library")
            if library and (library != self.dbl or key != self.selected):
                alias, _, name = assets[field].partition(":")
                self.picked_libraries[field] = LibraryEntry(alias, name, library, library.parent.parent, alias)
        if "model_3d" in assets:
            self.auto_model = assets["model_3d"]
            self.fields["model_3d"].set(self.auto_model)
        if self.fields["lcsc"].get().strip().lower().startswith(("https://", "http://")):
            self.fields["lcsc"].set(code)
        self.status.set(f"{code} aktarıldı." + (" Formdaki değişiklikler için Kaydet’e basın."
                                              if self.form_state() != self.clean_state else ""))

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
        if self.picker is not None:
            return
        if self.registry is not None:
            root = self.registry.native_root
            databases = [(self.registry.folder(key) / "parts.sqlite", item["name"])
                         for key, item in self.registry.state["libraries"].items()]
        elif self.database is None:
            root, databases = self.dbl.parent.parent, []
        else:
            folder = self.database.parent
            root = folder.parent.parent if folder.parent.name == "catalogs" else folder / "libraries"
            databases = [(self.database, folder.name)]

        def finish(entry):
            self.picker = None
            self.body.pack(fill="both", expand=True)
            if entry is None:
                return
            if field == "footprint":
                self.apply_footprint(entry.library.parent, entry.ref, entry=entry)
            else:
                self.fields["symbol"].set(entry.ref)
                self.status.set(f"Sembol seçildi · {entry.ref}")
            self.picked_libraries[field] = entry

        self.picker = LibraryPicker(self.body.master, field, finish, native_root=root, databases=databases,
                                    initial=self.fields[field].get().strip())
        self.body.pack_forget()
        self.picker.pack(fill="both", expand=True)
        self.picker.search.focus_set()

    def apply_footprint(self, directory, selection, *, entry=None):
        current = self.fields["model_3d"].get().strip()
        old_ref = self.fields["footprint"].get().strip()
        previous = self.picked_libraries.pop("footprint", None)
        old_folder = self.dbl.parent.parent / "footprints" if self.database is None else directory
        old_default = (footprint_model(previous.library.parent, previous.physical_ref)
                       if previous and previous.ref == old_ref else footprint_model(old_folder, old_ref))
        default = footprint_model(directory, entry.physical_ref if entry else selection)
        if entry and default and not default.startswith(("${KICAD", "kicad-embed://")):
            path = picked_model_path(entry, default, kicad_share())
            if path and path.is_file():
                default = path.resolve().as_posix()
        if not current or current in (old_default, self.auto_model) or (old_default and (
                current.replace("\\", "/").endswith("/models/" + Path(old_default).name)
                or current == f"models/{Path(old_default).name}")):
            self.fields["model_3d"].set(default)
        self.auto_model = default
        self.fields["footprint"].set(selection)
        self.status.set(f"Footprint seçildi: {selection}. Parçaya işlemek için Kaydet’e basın.")

    def reset_picks(self):
        self.picked_libraries.clear()
        self.auto_model = ""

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
                    "r.mouser, r.digikey, r.description, COALESCE(m.manufacturer, ''), r.technical_data "
                    "FROM resistors r LEFT JOIN kpm_manufacturers m ON m.id = r.id "
                    "WHERE (? IS NULL OR r.category = ? COLLATE NOCASE) ORDER BY r.id",
                    (self.category, self.category),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT id, category, resistance, mpn, lcsc, part_code, mouser, digikey, description, technical_data "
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
            self.reset_picks()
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
            self.fields["display_name"].set(technical_data.get("kpm_part_name") or "")
            custom = technical_data.get("kpm_properties")
            self.load_properties(custom.items() if isinstance(custom, dict) else ())
            for key, field in self.technical_fields.items():
                field.set(technical_data.get(key, ""))

        self.clean_state = self.form_state()

    def clear(self):
        self.reset_picks()
        self.duplicate()
        self.load_properties()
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
            display_name = self.fields["display_name"].get().strip()
            if display_name:
                technical_data["kpm_part_name"] = display_name
            custom = validate_properties(self.property_editor.rows())
            if custom:
                technical_data["kpm_properties"] = custom
            edited = (*self.technical_fields, "kpm_part_name", "kpm_properties")
            technical_json = merge_technical(self.saved_technical_json, edited, technical_data)
            ipn, snapshot, missing = save_record(
                self.database, self.category, ipn, self.original_record, values, maker,
                technical_json, self.supplier_mpn, picked_libraries=self.picked_libraries,
            )
        except (OSError, ValueError, sqlite3.Error) as error:
            messagebox.showerror("Kayıt hatası", str(error), parent=self.window)
            return
        self.reset_picks()
        self.original_record = snapshot
        self.saved_technical_json = technical_json
        self.fields["display_name"].set(display_name)
        self.load_properties(custom.items())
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
