"""KiCad Manager — main window."""

from contextlib import closing
from pathlib import Path
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk
import sqlite3
import tkinter as tk

from .catalog_dialogs import NewCategoryDialog
from .catalog_browser import CatalogBrowser, NAVY, TEAL, PAPER, INK, MUTED, LINE, label
from .catalog_store import openbase
from .catalog_ui import CatalogWindow
from .github_ui import GitHubTab
from .api_settings import ApiSettingsTab
from .libraries_ui import LibrariesTab
from .projects_ui import ProjectsTab
from .supplier_ui import FIELD_SUPPLIERS, SupplierTab
from .widgets import action_menu


class CategoryWindow:
    def __init__(self, window, database, dbl, registry=None, show_categories=False):
        self.window, self.database, self.dbl = window, database, dbl
        self.registry = registry
        window.title("KiCad Parça Yöneticisi · Kategoriler")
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
        active = registry.state["libraries"][registry.state["active"]]["name"] if registry else database.parent.name
        workspace = tk.Button(rail, text=active, bg="#243c4d", fg="white", relief="flat", anchor="w",
                              padx=10, pady=7, wraplength=146, command=lambda: self.navigate("Kütüphaneler"))
        workspace.pack(fill="x", padx=10, pady=(5, 20))
        if not registry:
            workspace.configure(state="disabled", disabledforeground="white")
        label(rail, "KiCad Manager  ·  v2.9.0 Beta 1", size=9, color="#acc0ce").pack(side="bottom", padx=15, pady=15)
        main = tk.Frame(self.body, bg=PAPER, padx=14, pady=12)
        main.pack(side="left", fill="both", expand=True)
        self.crumb = label(main, size=10, color=MUTED)
        self.crumb.pack(fill="x", pady=(0, 6))
        footer = tk.Frame(main, bg=PAPER)
        footer.pack(side="bottom", fill="x", pady=(7, 0))
        label(footer, "●  Yerel katalog", color=TEAL, size=9).pack(side="right")
        label(footer, active, color=MUTED, size=9).pack(side="left")
        host = tk.Frame(main, bg=PAPER)
        host.pack(fill="both", expand=True)
        self.pages = {}
        self.nav = {}
        self.nav_icons = {}
        self.catalog = CatalogBrowser(host, database, self.edit_part, self.add_part,
                                      self.import_project, self.search_product, lambda ipn: self.projects.usage(ipn))
        categories = ttk.Frame(host, padding=12)
        self.projects = ProjectsTab(host, database, dbl, registry, self.refresh, self.change_catalog)
        self.suppliers = SupplierTab(host, on_catalog=self.supplier_part)
        self.pages.update({"Katalog": self.catalog, "Projeler": self.projects, "Tedarikçi Arama": self.suppliers})
        if registry is not None:
            self.pages["Kütüphaneler"] = LibrariesTab(host, registry, self.activate_library)
            window.title(f"KiCad Library & Project Manager  2.9.0 Beta 1 · {active}")
        self.pages["Kategoriler"] = categories
        self.pages["GitHub"] = GitHubTab(host, database.parent / "github.local.json", self.refresh, active)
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
        buttons = ttk.Frame(categories)
        buttons.pack(fill="x", pady=12)
        self.open_button = ttk.Button(buttons, text="Kategoriyi aç", command=self.open)
        self.open_button.pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Kategori ekle", command=self.add).pack(side="left", padx=(0, 8))
        self.category_menu = action_menu(buttons, "Kategoriyi düzenle", (
            ("Yeniden adlandır", self.rename), ("Kategori sil", self.remove)))
        self.category_menu.pack(side="left")
        ttk.Button(buttons, text="KiCad dosya yolunu kopyala", command=self.copy_path).pack(side="right")
        self.table = ttk.Treeview(categories, columns=("name", "count"), show="headings", selectmode="browse")
        self.table.heading("name", text="Kategori")
        self.table.heading("count", text="Parça sayısı")
        self.table.column("count", width=120, stretch=False, anchor="center")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", self.open)
        self.table.bind("<Return>", self.open)
        self.table.bind("<<TreeviewSelect>>", self.update_actions)
        self.status = tk.StringVar()
        ttk.Label(categories, textvariable=self.status).pack(anchor="w", pady=(8, 0))
        self.refresh()
        self.navigate("Kategoriler" if show_categories else "Katalog")

    @staticmethod
    def draw_nav_icon(c, name):
        stroke = "#c4e0dc"
        def line(*points):
            c.create_line(*points, fill=stroke, width=1.5, joinstyle="round", capstyle="round")
        if name == "Katalog":
            for x in (3, 12):
                for y in (3, 12):
                    c.create_rectangle(x, y, x+6, y+6, outline=stroke, width=1.5)
        elif name == "Projeler":
            line(2, 17, 2, 5, 8, 5, 10, 8, 20, 8, 20, 18, 2, 18)
        elif name == "Tedarikçi Arama":
            c.create_oval(3, 3, 14, 14, outline=stroke, width=1.5)
            line(13, 13, 20, 20)
        elif name == "Kütüphaneler":
            line(2, 7, 11, 2, 20, 7, 11, 12, 2, 7)
            for y in (11, 15):
                line(2, y, 11, y+5, 20, y)
        elif name == "Kategoriler":
            for y in (5, 11, 17):
                line(3, y, 5, y)
                line(9, y, 19, y)
        elif name == "API Ayarları":
            c.create_oval(2, 3, 12, 13, outline=stroke, width=1.5)
            line(11, 12, 18, 19, 21, 16, 18, 13)
        else:
            line(6, 5, 6, 17)
            line(6, 13, 12, 13, 17, 8, 17, 5)
            for x, y in ((6, 4), (6, 18), (17, 4)):
                c.create_oval(x-2, y-2, x+2, y+2, outline=stroke, width=1.5)

    def navigate(self, name):
        github = self.pages["GitHub"]
        if name != "GitHub" and github.worker is not None:
            self.window.bell()
            return
        for key, page in self.pages.items():
            if key != name:
                page.pack_forget()
            bg = TEAL if key == name else NAVY
            self.nav[key].configure(bg=bg)
            self.nav[key].master.configure(bg=bg)
            self.nav_icons[key].configure(bg=bg)
        self.pages[name].pack(fill="both", expand=True)
        self.crumb.configure(text="Kütüphane   /   " + ("Tüm parçalar" if name == "Katalog" else name))

    def import_project(self):
        self.navigate("Projeler")
        self.projects.choose()

    def search_product(self, field, part):
        self.navigate("Tedarikçi Arama")
        if self.suppliers.pending:
            self.suppliers.status.set("Devam eden aramanın tamamlanmasını bekleyin.")
            return
        self.suppliers.source.set(FIELD_SUPPLIERS[field])
        self.suppliers.query.delete(0, "end")
        self.suppliers.query.insert(0, part[field] or part["mpn"] or part["resistance"])
        self.suppliers.search()

    def supplier_part(self, field, product):
        matches = [p for p in self.catalog.snap.parts.values()
                   if (product.mpn and p["mpn"].casefold() == product.mpn.casefold())
                   or (product.code and p[field] == product.code)]
        if len(matches) == 1:
            part = matches[0]
            self.edit_part(part["category"], part["id"], supplier=(field, product))
        else:
            self.add_part(None, supplier=(field, product))

    def add_part(self, category, supplier=None):
        categories = self.catalog.snap.cats
        if not categories:
            self.add()
            categories = self.catalog.snap.cats
        if category or len(categories) == 1:
            self.edit_part(category or categories[0], supplier=supplier)
        elif categories:
            dialog = tk.Toplevel(self.window)
            dialog.title("Parça ekle")
            dialog.transient(self.window)
            ttk.Label(dialog, text="Yeni parçanın kategorisi").pack(anchor="w", padx=16, pady=(15, 4))
            choice = ttk.Combobox(dialog, values=categories, state="readonly", width=32)
            choice.current(0)
            choice.pack(padx=16)
            def proceed(*_):
                chosen = choice.get()
                dialog.destroy()
                self.edit_part(chosen, supplier=supplier)
            ttk.Button(dialog, text="Devam et", command=proceed).pack(anchor="e", padx=16, pady=12)
            dialog.bind("<Return>", proceed)
            dialog.bind("<Escape>", lambda _: dialog.destroy())
            dialog.grab_set()
            choice.focus_set()

    def edit_part(self, category, ipn=None, supplier=None):
        editor = tk.Toplevel(self.window)
        editor.transient(self.window)
        def close():
            editor.destroy()
            self.refresh()
        def transfer(path, chosen_category):
            close()
            self.navigate("Projeler")
            self.projects.scan(path, category_hint=chosen_category)
        view = CatalogWindow(editor, self.database, self.dbl, category, self.registry, on_back=close,
                             on_project=transfer, back_label="Kapat")
        if ipn and view.table.exists(ipn):
            view.table.selection_set(ipn)
            view.table.see(ipn)
            view.load_selection(None)
        if supplier:
            view.apply_product(*supplier)
        editor.protocol("WM_DELETE_WINDOW", close)
        editor.grab_set()

    def change_catalog(self, directory):
        database, connection, registry = openbase(Path(directory))
        self.body.destroy()
        CategoryWindow(self.window, database, connection, registry)

    def refresh(self, selected=None):
        self.catalog.reload()
        if selected is None and self.table.selection():
            selected = self.table.selection()[0]
        self.table.delete(*self.table.get_children())
        with closing(sqlite3.connect(self.database)) as connection:
            rows = connection.execute(
                "SELECT c.name, COUNT(p.id) FROM categories c LEFT JOIN resistors p "
                "ON c.name = p.category GROUP BY c.name ORDER BY c.name"
            ).fetchall()
        for name, count in rows:
            self.table.insert("", "end", iid=name, values=(name, count))
        if selected and self.table.exists(selected):
            self.table.selection_set(selected)
            self.table.see(selected)
        self.status.set(f"{len(rows)} kategori · {sum(count for _, count in rows)} parça")
        self.update_actions()

    def update_actions(self, _event=None):
        state = ["!disabled"] if self.table.selection() else ["disabled"]
        self.open_button.state(state)
        self.category_menu.state(state)

    def selection(self):
        selected = self.table.selection()
        if selected:
            return selected[0]
        self.status.set("Önce bir kategori seç.")
        return None

    def add(self):
        result = NewCategoryDialog(self.window, title="Yeni kategori").result
        if result:
            self.edit_name(new_category=result)

    def rename(self):
        current = self.selection()
        if current:
            self.edit_name(current)

    def edit_name(self, current=None, new_category=None):
        if new_category:
            name, template = new_category
        else:
            name = simpledialog.askstring("Kategori adı", "Kategori adı", initialvalue=current, parent=self.window)
        if name is None:
            return
        name = name.strip()
        if not name:
            messagebox.showwarning("Kategori adı", "Kategori adı boş olamaz.", parent=self.window)
            return
        try:
            with closing(sqlite3.connect(self.database)) as connection, connection:
                if current is None:
                    connection.execute("INSERT INTO categories (name, template) VALUES (?, ?)", (name, template))
                else:
                    connection.execute("UPDATE categories SET name = ? WHERE name = ?", (name, current))
                    connection.execute("UPDATE resistors SET category = ? WHERE category = ? COLLATE NOCASE", (name, current))
        except sqlite3.IntegrityError:
            messagebox.showwarning("Kategori adı", "Bu adla bir kategori zaten var.", parent=self.window)
            return
        except sqlite3.Error as error:
            messagebox.showerror("Kategori kaydedilemedi", str(error), parent=self.window)
            return
        self.refresh(name)

    def remove(self):
        name = self.selection()
        if not name:
            return
        if int(self.table.item(name, "values")[1]):
            messagebox.showwarning("Kategori dolu", "Yalnızca boş kategoriler silinebilir.", parent=self.window)
            return
        if not messagebox.askyesno("Kategori sil", f"“{name}” kategorisi silinsin mi?", parent=self.window):
            return
        try:
            with closing(sqlite3.connect(self.database)) as connection, connection:
                cursor = connection.execute(
                    "DELETE FROM categories WHERE name = ? AND NOT EXISTS "
                    "(SELECT 1 FROM resistors WHERE category = ? COLLATE NOCASE)", (name, name)
                )
                if cursor.rowcount == 0:
                    self.status.set("Kategori silinemedi. Listeyi yenileyip tekrar dene.")
                    return
        except sqlite3.Error as error:
            messagebox.showerror("Kategori silinemedi", str(error), parent=self.window)
            return
        self.refresh()

    def open(self, event=None):
        if event and event.type == tk.EventType.ButtonPress and not self.table.identify_row(event.y):
            return
        name = self.selection()
        if name:
            self.edit_part(name)

    def activate_library(self, database, dbl):
        self.body.destroy()
        CategoryWindow(self.window, database, dbl, self.registry, show_categories=True)

    def copy_path(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(str(self.dbl))
        self.status.set("KiCad bağlantı dosyasının yolu kopyalandı.")
