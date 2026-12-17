"""Tk supplier search tab."""

import os
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import ttk
import webbrowser

from .catalog_dialogs import LibraryPicker
from .library_index import LibraryEntry
from .api_settings import search_credentials
from .common import kicad_share
from .kicad_assets import stock_footprints
from .package_matching import package_candidates
from .product_detail import ProductDetail
from .suppliers import SUPPLIERS, SearchError, product_photo


FIELD_SUPPLIERS = {"lcsc": "LCSC (JLCSearch)", "mouser": "Mouser", "digikey": "DigiKey"}


def choose_supplier_code(parent, field, query, apply_product, apply_footprint=None):
    dialog = tk.Toplevel(parent)
    source = FIELD_SUPPLIERS[field]
    dialog.title(f"{source} · Parça ara")
    dialog.geometry(f"{min(1120, dialog.winfo_screenwidth()-40)}x{min(700, dialog.winfo_screenheight()-90)}")
    dialog.transient(parent)

    def select(product):
        apply_product(product)
        dialog.destroy()

    def assign(product, directory, entry):
        apply_footprint(directory, entry)
        select(product)

    tab = SupplierTab(dialog, source=source, on_select=select,
                      on_footprint=assign if apply_footprint else None)
    tab.pack(fill="both", expand=True)
    dialog.grab_set()
    tab.query.focus_set()
    if query:
        tab.query.insert(0, query)
        tab.search()
    return tab


class SupplierTab(ttk.Frame):
    def __init__(self, parent, source=None, on_select=None, on_footprint=None, on_catalog=None, on_jlc=None):
        super().__init__(parent, padding=12)
        self.on_select = on_select
        self.products = {}
        self.on_footprint = on_footprint
        self.footprints = []
        self.photo_request = 0
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=10)
        ttk.Label(bar, text="Parça kodu veya açıklama").pack(side="left")
        self.query = ttk.Entry(bar)
        self.query.pack(side="left", expand=True, fill="x", padx=8)
        self.query.bind("<Return>", self.search)
        self.source = ttk.Combobox(bar, values=("Tümü", *SUPPLIERS), state="readonly", width=18)
        self.source.set(source or "Tümü")
        if source:
            self.source.configure(state="disabled")
        else:
            self.source.pack(side="left")
        self.button = ttk.Button(bar, text="Ara", command=self.search)
        self.button.pack(side="left", padx=6)

        panel = ttk.Panedwindow(self, orient="horizontal")
        panel.pack(fill="both", expand=True)
        frame = ttk.Frame(panel)
        self.detail = ProductDetail(panel, self.open_product)
        panel.add(frame, weight=3)
        panel.add(self.detail, weight=2)
        columns = ("Tedarikçi", "Tedarikçi kodu", "MPN", "Açıklama", "Stok")
        self.table = ttk.Treeview(frame, columns=columns, show="headings", selectmode="browse")
        for heading, width in zip(columns, (95, 110, 115, 140, 80)):
            self.table.heading(heading, text=heading)
            self.table.column(heading, width=width, stretch=heading == "Açıklama")
        scroll = ttk.Scrollbar(frame, command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.pack(side="left", expand=True, fill="both")
        self.table.bind("<<TreeviewSelect>>", self.show_product)
        actions = ttk.Frame(self)
        actions.pack(fill="x", pady=6)
        self.use = ttk.Button(actions, text="Ürün bilgilerini forma aktar" if on_select else "Tedarikçi kodunu kopyala",
                              command=self.copy_code, state="disabled")
        self.use.pack(side="left")
        self.new_part = None
        if on_catalog:
            def open_form():
                product = self.selected_product()
                if product:
                    source_name = self.table.item(self.table.selection()[0], "values")[0]
                    field = next(key for key, name in FIELD_SUPPLIERS.items() if name == source_name)
                    on_catalog(field, product)
            self.new_part = ttk.Button(actions, text="Parça formuna aktar", command=open_form, state="disabled")
            self.new_part.pack(side="left", padx=4)
        self.jlc_button = None
        if on_jlc:
            self.jlc_button = ttk.Button(actions, text="JLC dosyalarını getir", state="disabled",
                                         style="Accent.TButton", command=lambda: on_jlc(self.selected_product()))
            self.jlc_button.pack(side="left", padx=4)
        self.suggest = ttk.Button(actions, text="Footprint öner", command=self.suggest_footprint, state="disabled")
        self.suggest.pack(side="left", padx=6)
        self.status = tk.StringVar(self)
        ttk.Label(self, textvariable=self.status, wraplength=820).pack(anchor="w")
        self.replies = Queue()
        self.pending = 0

    def suggest_footprint(self):
        product = self.selected_product()
        if not product:
            return
        directory = Path(os.environ.get("KICAD10_FOOTPRINT_DIR") or (kicad_share() / "footprints"))
        if not self.footprints:
            try:
                self.footprints = stock_footprints(directory)
            except OSError as error:
                self.status.set(str(error))
                return
        if not self.footprints:
            self.status.set(f"Footprint kütüphanesi bulunamadı: {directory}")
            return
        package, matches = package_candidates(product, self.footprints)
        if not matches:
            self.status.set(f"{package} için footprint önerisi bulunamadı." if package else
                            "Ürün bilgilerinde tanınan bir kılıf bulunamadı.")
            return
        action = "Kodu ve footprint’i forma aktar" if self.on_footprint else "Footprint adını kopyala"
        def finish(choice):
            if choice and self.on_footprint:
                self.on_footprint(product, directory, choice.ref)
            elif choice:
                self.clipboard_clear()
                self.clipboard_append(choice.ref)
                self.status.set(f"Kopyalandı: {choice.ref}")

        choices = [LibraryEntry(alias, name, directory / (alias + ".pretty"), directory.parent, alias)
                   for alias, name in (ref.split(":", 1) for ref in matches)]
        picker = LibraryPicker(self, "footprint", finish, choices=choices, title=f"{package} · Footprint",
                               confirm_text=action)
        picker.place(x=0, y=0, relwidth=1, relheight=1)
        picker.search.focus_set()

    def copy_code(self):
        product = self.selected_product()
        if not product or not product.code:
            return
        if self.on_select:
            self.on_select(product)
        else:
            self.clipboard_clear()
            self.clipboard_append(product.code)
            self.status.set(f"Tedarikçi kodu kopyalandı: {product.code}")

    def selected_product(self):
        selection = self.table.selection()
        return self.products.get(selection[0]) if selection else None

    def open_product(self):
        product = self.selected_product()
        if product and product.product_url.startswith("https://"):
            webbrowser.open(product.product_url)

    def show_product(self, event=None):
        self.photo_request += 1
        product = self.selected_product()
        source = self.table.item(self.table.selection()[0], "values")[0] if product else ""
        self.detail.show(product, source)
        self.use.state(["!disabled" if product and product.code else "disabled"])
        if self.new_part:
            self.new_part.state(["!disabled" if product else "disabled"])
        if self.jlc_button:
            available = product and product.code and source == FIELD_SUPPLIERS["lcsc"]
            self.jlc_button.state(["!disabled" if available else "disabled"])
        self.suggest.state(["!disabled" if product else "disabled"])
        if product:
            self.after(150, self.load_photo, self.photo_request, product)

    def load_photo(self, request_id, product):
        if request_id != self.photo_request:
            return
        result = Queue()

        def fetch():
            try:
                result.put((product_photo(product), ""))
            except ImportError:
                result.put((None, "Görsel için Pillow kurulmalı."))
            except SearchError as error:
                result.put((None, str(error)))
            except Exception:
                result.put((None, "Ürün görseli yüklenemedi."))

        def display():
            if request_id != self.photo_request:
                return
            try:
                image, message = result.get_nowait()
            except Empty:
                self.after(100, display)
                return
            if image is not None:
                from PIL import ImageTk
                self.detail.photo.image = ImageTk.PhotoImage(image, master=self)
                self.detail.photo.configure(image=self.detail.photo.image)
            self.detail.photo.configure(text=message)

        Thread(target=fetch, daemon=True).start()
        self.after(100, display)

    def search(self, event=None):
        if self.pending:
            return
        query = self.query.get().strip()
        if not query:
            self.status.set("Bir parça kodu veya açıklama girin.")
            return
        sources = list(SUPPLIERS) if self.source.get() == "Tümü" else [self.source.get()]
        try:
            credentials = search_credentials() if any(name in ("Mouser", "DigiKey") for name in sources) else {}
        except (OSError, ValueError):
            self.status.set("Kayıtlı bilgiler okunamadı. Ana menüden API Ayarları’nı açın.")
            return
        self.table.delete(*self.table.get_children())
        self.products.clear()
        self.show_product()
        self.pending = len(sources)
        self.messages = []
        self.status.set("Aranıyor…")
        self.button.state(["disabled"])
        for name in sources:
            Thread(target=self.fetch, args=(name, query, credentials), daemon=True).start()
        self.after(100, self.poll)

    def fetch(self, name, query, credentials):
        try:
            rows = SUPPLIERS[name](query, credentials)
            if self.on_select:
                target = query.casefold()
                rows = sorted(rows, key=lambda part: (part.mpn or "").strip().casefold() != target)
            self.replies.put((name, rows, f"{len(rows)} sonuç"))
        except SearchError as error:
            self.replies.put((name, [], str(error)))
        except Exception:
            self.replies.put((name, [], "Servis yanıtı okunamadı."))

    def poll(self):
        while self.pending:
            try:
                name, rows, message = self.replies.get_nowait()
            except Empty:
                self.after(100, self.poll)
                return
            for row in rows:
                values = tuple("—" if v is None or v == "" else v for v in row.summary())
                item = self.table.insert("", "end", values=(name, *values))
                self.products[item] = row
                if len(self.products) == 1:
                    self.table.selection_set(item)
            self.messages.append(f"{name} · {message}")
            self.status.set("   |   ".join(self.messages))
            self.pending -= 1
        self.button.state(["!disabled"])
