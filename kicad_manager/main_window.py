"""KiCad Manager — main window."""

from tkinter import ttk
import tkinter as tk

from .catalog_browser import CatalogBrowser, NAVY, TEAL, PAPER, INK, MUTED, LINE, label
from .catalog_data import registry_snapshot
from .common import file_atomic
from .native_parts import NativeParts, is_native
from .jlc_ui import JlcPreview
from .native_part_ui import PartEditorPanel
from .api_settings import ApiSettingsTab
from .libraries_ui import LibrariesTab
from .project_import_ui import ProjectImport
from .supplier_ui import FIELD_SUPPLIERS, SupplierTab


class CategoryWindow:
    def __init__(self, window, database, dbl, registry=None, show_libraries=False, *, snapshot=None,
                 restore_native=True):
        startup_error = ""
        if registry and database is None and restore_native:
            database = dbl = registry.remembered_native()
        if registry and is_native(database) and snapshot is None:
            try:
                snapshot = registry_snapshot(database)
            except (OSError, ValueError, IndexError) as error:
                startup_error = f"{database.name} açılamadı: {error}. Başka bir kütüphane seçebilirsiniz."
                database = dbl = None
                show_libraries = True
        self.window, self.database, self.dbl = window, database, dbl
        self.registry = registry
        window.title("KiCad Parça Yöneticisi")
        window.geometry(f"{min(1480,window.winfo_screenwidth()-40)}x{min(880,window.winfo_screenheight()-90)}")
        window.minsize(880, 520)
        style = ttk.Style(window)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background=PAPER, foreground=INK)
        style.configure("TButton", padding=(10, 6), background="white", bordercolor=LINE,
                        lightcolor="white", darkcolor="white", relief="flat")
        style.configure("TEntry", fieldbackground="white", bordercolor=LINE, lightcolor="white",
                        darkcolor="white", padding=(6, 3))
        style.configure("TCombobox", padding=(7, 3), bordercolor=LINE, lightcolor="white", darkcolor="white")
        style.map("TCombobox", fieldbackground=[("readonly", "white")], background=[("readonly", "white")])
        style.configure("TNotebook.Tab", padding=(11, 6))
        style.map("TNotebook.Tab", foreground=[("selected", TEAL)])
        style.configure("Accent.TButton", background=TEAL, foreground="white", bordercolor=TEAL,
                        font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("disabled", "#bececd"), ("active", "#086c64")],
                  foreground=[("disabled", "#465c60"), ("active", "white")])
        style.configure("Catalog.Treeview", rowheight=39, background="white", fieldbackground="white")
        style.configure("Catalog.Treeview.Heading", background="#eaf0f4", font=("Segoe UI", 10, "bold"))
        style.map("Catalog.Treeview", background=[("selected", "#cceae5")], foreground=[("selected", INK)])
        self.body = tk.Frame(window, bg=PAPER)
        self.body.pack(fill="both", expand=True)
        rail = tk.Frame(self.body, bg=NAVY, width=184)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        brand = tk.Frame(rail, bg=NAVY)
        brand.pack(fill="x", padx=15, pady=(23, 25))
        chip = tk.Canvas(brand, bg=NAVY, width=38, height=40, highlightthickness=0)
        chip.pack(side="left", padx=(0, 8))
        chip.create_rectangle(10, 11, 28, 29, outline="#53c9bb", width=2)
        for n in (14, 20, 26):
            for coords in ((4,n,10,n), (28,n,34,n), (n,5,n,11), (n,29,n,35)):
                chip.create_line(*coords, fill="#53c9bb", width=2)
        label(brand, "KiCad\nManager", size=14, bold=True, color="white", justify="left").pack(side="left")
        label(rail, "Çalışma alanı", size=9, color="#acc0ce").pack(anchor="w", padx=15)
        active = registry.base.name if registry else database.parent.name
        catalog_key = None
        if registry and database and not is_native(database):
            catalog_key = next((key for key in registry.state["libraries"]
                                if registry.folder(key) / "parts.sqlite" == database), None)
        target_name = database.stem if is_native(database) else (
            registry.state["libraries"][catalog_key]["name"] if catalog_key else active)
        workspace = tk.Button(rail, text=target_name, bg="#243c4d", fg="white", relief="flat", anchor="w",
                              padx=10, pady=7, wraplength=146, command=lambda: self.navigate("Kütüphaneler"))
        workspace.pack(fill="x", padx=10, pady=(5, 20))
        if not registry:
            workspace.configure(state="disabled", disabledforeground="white")
        label(rail, "KiCad Manager  ·  v2.9.0 Beta 2", size=9, color="#acc0ce").pack(side="bottom", padx=15, pady=15)
        main = tk.Frame(self.body, bg=PAPER, padx=14, pady=12)
        main.pack(side="left", fill="both", expand=True)
        self.crumb = label(main, size=10, color=MUTED)
        self.crumb.pack(fill="x", pady=(0, 6))
        footer = tk.Frame(main, bg=PAPER)
        footer.pack(side="bottom", fill="x", pady=(7, 0))
        label(footer, "●  Yerel çalışma alanı", color=TEAL, size=9).pack(side="right")
        label(footer, active, color=MUTED, size=9).pack(side="left")
        host = tk.Frame(main, bg=PAPER)
        host.pack(fill="both", expand=True)
        self.host = host
        self.editor = None
        self.jlc_page = None
        self.pages = {}
        self.nav = {}
        self.nav_icons = {}
        if database is not None:
            self.catalog = CatalogBrowser(host, database, self.edit_part, self.add_part, self.search_product)
            self.pages["Katalog"] = self.catalog
        else:
            page = ttk.Frame(host, padding=16)
            ttk.Button(page, text="Çalışılacak kütüphaneyi seç veya oluştur",
                       command=lambda: self.navigate("Kütüphaneler")).pack(anchor="w")
            self.pages["Katalog"] = page
        if registry is not None:
            self.all_parts = CatalogBrowser(host, None, self.edit_source, None, self.search_product,
                                            sources=self.library_sources)
            self.pages["Tüm Parçalar"] = self.all_parts
        self.suppliers = SupplierTab(host, on_catalog=self.supplier_part,
                                     on_jlc=self.fetch_jlc if registry is not None else None)
        self.pages["Tedarikçi Arama"] = self.suppliers
        if registry is not None:
            self.pages["Kütüphaneler"] = LibrariesTab(host, registry, self.activate_library, self.refresh,
                                                      database if is_native(database) else None, catalog_key=catalog_key, show_editor=self.show_editor,
                                                      open_catalog=self.open_catalog)
            self.pages["Projeden Aktar"] = ProjectImport(host, self.pages["Kütüphaneler"])
            window.title(f"KiCad Library Manager  2.9.0 Beta 2 · {active}")
        self.pages["API Ayarları"] = ApiSettingsTab(host)
        for name in self.pages:
            row = tk.Frame(rail, bg=NAVY)
            row.pack(fill="x", padx=7, pady=2)
            icon = tk.Canvas(row, width=22, height=22, bg=NAVY, highlightthickness=0, cursor="hand2")
            icon.pack(side="left", padx=(11, 6))
            self.draw_nav_icon(icon, name)
            icon.bind("<Button-1>", lambda _, n=name: self.navigate(n))
            btn = tk.Button(row, text=name, anchor="w", relief="flat", bd=0, cursor="hand2",
                            font=("Segoe UI", 11), padx=2, pady=9, bg=NAVY, fg="white",
                            activebackground="#235261", activeforeground="white",
                            command=lambda n=name: self.navigate(n))
            btn.pack(side="left", fill="x", expand=True)
            self.nav[name] = btn
            self.nav_icons[name] = icon
        if database is not None:
            self.catalog.reload(snapshot)
        if registry:
            tk.Button(rail, text="Genel arama   Ctrl+K", command=self.global_search, bg="#244353",
                      fg="white", relief="flat", cursor="hand2", pady=7).pack(fill="x", padx=9, pady=12)
            self.body.search_catalog = self.global_search
            if not getattr(window, "_catalog_shortcut", False):
                def dispatch(event):
                    for child in reversed(window.winfo_children()):
                        if hasattr(child, "search_catalog") and child.winfo_manager():
                            return child.search_catalog(event)
                window.bind("<Control-k>", dispatch, add="+")
                window._catalog_shortcut = True
        self.navigate("Kütüphaneler" if show_libraries else "Katalog")
        if startup_error and registry is not None:
            self.pages["Kütüphaneler"].status.set(startup_error)

    @staticmethod
    def draw_nav_icon(c, name):
        stroke = "#c4e0dc"
        def line(*points):
            c.create_line(*points, fill=stroke, width=1.5, joinstyle="round", capstyle="round")
        if name == "Katalog":
            for x in (3, 12):
                for y in (3, 12):
                    c.create_rectangle(x, y, x+6, y+6, outline=stroke, width=1.5)
        elif name == "Tüm Parçalar":
            for y in (5, 11, 17):
                line(3, y, 5, y)
                line(9, y, 19, y)
        elif name == "Tedarikçi Arama":
            c.create_oval(3, 3, 14, 14, outline=stroke, width=1.5)
            line(13, 13, 20, 20)
        elif name == "Kütüphaneler":
            line(2, 7, 11, 2, 20, 7, 11, 12, 2, 7)
            for y in (11, 15):
                line(2, y, 11, y+5, 20, y)
        elif name == "Projeden Aktar":
            line(11, 2, 11, 14)
            line(5, 8, 11, 14, 17, 8)
            line(3, 14, 3, 19, 19, 19, 19, 14)
        elif name == "API Ayarları":
            c.create_oval(2, 3, 12, 13, outline=stroke, width=1.5)
            line(11, 12, 18, 19, 21, 16, 18, 13)

    def global_search(self, event=None):
        self.navigate("Tüm Parçalar")
        if self.editor is None and self.jlc_page is None:
            self.all_parts.focus_search()
        return "break"

    def navigate(self, name):
        if self.jlc_page is not None and not self.jlc_page.back():
            return
        if self.editor is not None and not self.editor.close():
            return
        if self.registry and name != "Tedarikçi Arama":
            bar = getattr(self.pages["Kütüphaneler"], "target_bar", None)
            if bar is not None and bar.winfo_exists():
                bar.destroy()
        if name == "Kütüphaneler":
            self.pages[name].refresh_links()
        if name == "Projeden Aktar":
            self.pages[name].refresh_targets()
        self.current_page = name
        if name == "Katalog" and self.database is not None:
            self.catalog.favorites.reload()
            if self.catalog.table.stars or self.catalog.favorites.keys:
                self.catalog.filter()
        if name == "Tüm Parçalar":
            self.all_parts.scan_sources()
        for key, page in self.pages.items():
            if key != name:
                page.pack_forget()
            bg = TEAL if key == name else NAVY
            self.nav[key].configure(bg=bg)
            self.nav[key].master.configure(bg=bg)
            self.nav_icons[key].configure(bg=bg)
        self.pages[name].pack(fill="both", expand=True)
        self.crumb.configure(text="Kütüphane   /   " + name)


    def library_sources(self):
        sources = []
        for key, item in self.registry.state["libraries"].items():
            label = item["name"] + " · Katalog" + (" · Arşivde" if item["archived"] else "")
            sources.append((self.registry.folder(key) / "parts.sqlite", label, item["archived"]))
        for path in sorted((self.registry.native_root / "symbols").glob("*.kicad_sym")):
            if path.is_file():
                sources.append((path, f"{path.stem} · Şematik", False))
        return sources

    def edit_source(self, part):
        db = part["source"]
        dbl = db if is_native(db) else db.parent / "ParcaKatalogu.kicad_dbl"
        self.show_editor(db, dbl, category=part["category"], ipn=part["id"],
                         library_name=part["library"], after_close=self.all_parts.scan_sources)

    def search_product(self, field, part):
        self.navigate("Tedarikçi Arama")
        if self.suppliers.pending:
            self.suppliers.status.set("Devam eden aramanın tamamlanmasını bekleyin.")
            return
        self.suppliers.source.set(FIELD_SUPPLIERS[field])
        self.suppliers.query.delete(0, "end")
        self.suppliers.query.insert(0, part[field] or part["mpn"] or part["resistance"])
        self.suppliers.search()

    def fetch_jlc(self, product):
        if not product or self.jlc_page is not None:
            return
        previous = self.editor or self.pages[self.current_page]
        crumb = self.crumb.cget("text")
        view = self.editor.view if self.editor else None
        preferred = (view.database or view.dbl) if view else self.database
        libraries = self.pages["Kütüphaneler"]

        def restore(transferred):
            assets = self.jlc_page.saved_assets
            self.jlc_page = None
            previous.pack(fill="both", expand=True)
            self.crumb.configure(text=crumb)
            if self.database in transferred:
                self.refresh()
            if view and preferred in transferred:
                if is_native(preferred):
                    view.store = NativeParts(preferred)
                if view.search.get():
                    view.search.set("")  # The saved row may no longer match the old filter.
                else:
                    view.refresh()
            if view and assets:
                view.apply_jlc_import(product.code, assets)

        self.jlc_page = JlcPreview(self.host, libraries, product, restore,
                                   preferred=preferred, category=view.category if view else None)
        previous.pack_forget()
        self.crumb.configure(text=f"Parça ekle   /   JLC2KiCadLib   /   {product.code}")
        self.jlc_page.pack(fill="both", expand=True)
        self.jlc_page.fetch()

    def supplier_part(self, field, product):
        if self.registry:
            libraries = self.pages["Kütüphaneler"]
            libraries.choose_target(self.suppliers, lambda key: libraries.open_part_editor(key, (field, product)))
            return
        self.add_part(None, supplier=(field, product))

    def add_part(self, category, supplier=None):
        self.edit_part(category, supplier=supplier)

    def edit_part(self, category, ipn=None, supplier=None):
        self.show_editor(self.database, self.dbl, category=category, ipn=ipn, supplier=supplier)

    def show_editor(self, database, dbl, after_close=None, **options):
        if self.editor is not None and not self.editor.close():
            return
        page = self.pages[self.current_page]
        previous_title = self.crumb.cget("text")

        def restore():
            self.editor = None
            page.pack(fill="both", expand=True)
            self.crumb.configure(text=previous_title)
            if database == self.database:
                self.refresh()
            if self.registry:
                libraries = self.pages["Kütüphaneler"]
                libraries.refresh(next(iter(libraries.table.selection()), None))
            if after_close:
                after_close()

        panel = PartEditorPanel(self.host, database, dbl, restore, registry=self.registry,
                                on_jlc=self.fetch_jlc if self.registry else None, **options)
        self.editor = panel
        page.pack_forget()
        panel.pack(fill="both", expand=True)
        title = options.get("library_name") or options.get("category") or database.stem
        action = "Parça" if options.get("ipn") else "Parça ekle"
        self.crumb.configure(text=f"{self.current_page}   /   {title}   /   {action}")
        panel.view.table.focus_set()
        return panel

    def refresh(self):
        if is_native(self.database) and not self.database.exists():
            self.registry.base.joinpath(".kpm-active-library").unlink(missing_ok=True)
            key = self.registry.state["active"]
            db, dbl = self.registry.open(key) if key else (None, None)
            self.activate_library(db, dbl)
            return
        if self.database is not None:
            self.catalog.reload()

    def open_catalog(self, database, dbl):
        if database == self.database:
            self.navigate("Katalog")
        else:
            self.activate_library(database, dbl, show_libraries=False)

    def activate_library(self, database, dbl, *, show_libraries=True):
        pref = self.registry.base / ".kpm-active-library"
        replacement = None
        try:
            snapshot = registry_snapshot(database) if database is not None else None
            replacement = CategoryWindow(self.window, database, dbl, self.registry, show_libraries=show_libraries,
                                         snapshot=snapshot, restore_native=False)
            if is_native(database):
                file_atomic(pref, database.relative_to(self.registry.native_root).as_posix().encode())
            else:
                pref.unlink(missing_ok=True)
        except (OSError, ValueError, IndexError) as error:
            if replacement is not None:
                replacement.body.destroy()
            self.pages["Kütüphaneler"].status.set(f"Kütüphane açılamadı: {error}")
            return
        self.body.destroy()
