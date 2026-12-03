"""KiCad Manager — main window."""

from contextlib import closing
from pathlib import Path
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk
import sqlite3
import tkinter as tk

from .catalog_dialogs import NewCategoryDialog
from .catalog_store import openbase
from .catalog_ui import CatalogWindow
from .github_ui import GitHubTab
from .libraries_ui import LibrariesTab
from .projects_ui import ProjectsTab


class CategoryWindow:
    def __init__(self, window, database, dbl, registry=None, show_categories=False):
        self.window, self.database, self.dbl = window, database, dbl
        self.registry = registry
        window.title("KiCad Parça Yöneticisi · Kategoriler")
        window.geometry(f"{min(1480,window.winfo_screenwidth()-40)}x{min(880,window.winfo_screenheight()-90)}")
        window.minsize(880, 520)
        self.body = ttk.Frame(window, padding=20)
        self.body.pack(fill="both", expand=True)
        tabs = ttk.Notebook(self.body)
        tabs.pack(fill="both", expand=True)
        categories = ttk.Frame(tabs, padding=12)
        if registry is not None:
            tabs.add(LibrariesTab(tabs, registry, self.activate_library), text="Kütüphaneler")
            active = registry.state["libraries"][registry.state["active"]]["name"]
            window.title(f"KiCad Library & Project Manager  2.8 Beta · {active}")
        tabs.add(categories, text="Kategoriler")
        self.projects = ProjectsTab(tabs, database, dbl, registry, self.refresh, self.change_catalog)
        tabs.add(self.projects, text="Projeler ve Eşleştirme")
        tabs.add(GitHubTab(tabs, database.parent / "github.local.json", self.refresh), text="GitHub")
        if show_categories:
            tabs.select(categories)
        buttons = ttk.Frame(categories)
        buttons.pack(fill="x", pady=12)
        for title, command in (
            ("Kategori ekle", self.add), ("Yeniden adlandır", self.rename),
            ("Kategori sil", self.remove), ("Kategoriyi aç", self.open),
        ):
            ttk.Button(buttons, text=title, command=command).pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="KiCad dosya yolunu kopyala", command=self.copy_path).pack(side="right")
        self.table = ttk.Treeview(categories, columns=("name", "count"), show="headings", selectmode="browse")
        self.table.heading("name", text="Kategori")
        self.table.heading("count", text="Parça sayısı")
        self.table.column("count", width=120, stretch=False, anchor="center")
        self.table.pack(fill="both", expand=True)
        self.table.bind("<Double-1>", self.open)
        self.table.bind("<Return>", self.open)
        self.status = tk.StringVar()
        ttk.Label(categories, textvariable=self.status).pack(anchor="w", pady=(8, 0))
        self.refresh()

    def change_catalog(self, directory):
        database, connection, registry = openbase(Path(directory))
        self.body.destroy()
        CategoryWindow(self.window, database, connection, registry)

    def refresh(self, selected=None):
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
            self.body.destroy()
            CatalogWindow(
                self.window, self.database, self.dbl, name, self.registry,
                on_back=lambda: CategoryWindow(self.window, self.database, self.dbl, self.registry, show_categories=True),
                on_project=self.open_project_for_transfer,
            )

    def open_project_for_transfer(self, path, category):
        dashboard = CategoryWindow(self.window, self.database, self.dbl, self.registry)
        dashboard.projects.master.select(dashboard.projects)
        dashboard.projects.scan(path, category_hint=category)

    def activate_library(self, database, dbl):
        self.body.destroy()
        CategoryWindow(self.window, database, dbl, self.registry, show_categories=True)

    def copy_path(self):
        self.window.clipboard_clear()
        self.window.clipboard_append(str(self.dbl))
        self.status.set("KiCad bağlantı dosyasının yolu kopyalandı.")
