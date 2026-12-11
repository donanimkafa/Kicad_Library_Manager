"""KiCad Manager — libraries ui."""

from pathlib import Path
import os
from tkinter import filedialog
from tkinter import messagebox
from tkinter import ttk
from uuid import uuid4
import sqlite3
import subprocess
import tkinter as tk

from .catalog_dialogs import CatalogAuditDialog, NewLibraryDialog
from .catalog_paths import installed
from .catalog_store import bind_catalog_project
from .portable import install_portable, package_catalog, portable_bind
from .widgets import action_menu, noteview


class LibrariesTab(ttk.Frame):
    def __init__(self, parent, registry, activate):
        super().__init__(parent, padding=12)
        self.registry = registry
        self.activate = activate
        buttons = ttk.Frame(self)
        buttons.pack(fill="x", pady=(0, 8))
        ttk.Button(buttons, text="Yeni kütüphane", command=self.create).pack(side="left")
        self.activate_button = ttk.Button(buttons, text="Aktif et", command=self.use)
        self.archive_button = ttk.Button(buttons, text="Arşivle", command=self.archive)
        for control in (
            self.activate_button,
            action_menu(buttons, "KiCad bağlantıları", (
                ("KiCad projesine bağla", self.bind_project), ("Bu PC’ye global bağla", self.setup_portable),
                ("KiCad yolunu kopyala", self.copy_path))),
            action_menu(buttons, "Kütüphane araçları", (
                ("Kütüphane kontrolü", self.audit), ("Taşınabilir ZIP oluştur", self.export_portable),
                ("Ana kütüphane klasörünü aç", self.open_storage))),
            self.archive_button,
        ):
            control.pack(side="left", padx=(6, 0))
        self.table = ttk.Treeview(self, columns=("name", "status"), show="headings", selectmode="browse")
        self.table.heading("name", text="Kütüphane")
        self.table.heading("status", text="Durum")
        self.table.column("status", width=135, stretch=False)
        self.table.pack(fill="both", expand=True)
        self.paths = tk.StringVar()
        ttk.Label(self, textvariable=self.paths, wraplength=980, justify="left").pack(anchor="w", pady=(8, 0))
        self.table.bind("<<TreeviewSelect>>", self.show_paths)
        self.status = tk.StringVar()
        ttk.Label(self, textvariable=self.status).pack(anchor="w", pady=(8, 0))
        self.refresh()

    def refresh(self, selected=None):
        self.table.delete(*self.table.get_children())
        for key, item in self.registry.state["libraries"].items():
            state = "Arşivde" if item["archived"] else "Aktif" if key == self.registry.state["active"] else "Hazır"
            self.table.insert("", "end", iid=key, values=(item["name"], state))
        self.table.selection_set(selected or self.registry.state["active"])
        self.show_paths()

    def show_paths(self, _event=None):
        selection = self.table.selection()
        self.activate_button.state(["disabled"])
        self.archive_button.state(["disabled"])
        if selection:
            key = selection[0]
            archived = self.registry.state["libraries"][key]["archived"]
            self.archive_button.configure(text="Arşivden çıkar" if archived else "Arşivle",
                                          command=self.restore if archived else self.archive)
            if key != self.registry.state["active"]:
                self.archive_button.state(["!disabled"])
                if not archived:
                    self.activate_button.state(["!disabled"])
            self.paths.set(
                f"Ana kütüphane klasörü  {self.registry.base}\n"
                f"Katalog dosyaları  {self.registry.folder(key)}\n"
                f"SQLite veritabanı  {self.registry.folder(key) / 'parts.sqlite'}"
            )

    def open_storage(self):
        if hasattr(os, "startfile"):
            os.startfile(str(self.registry.base))
        else:
            self.status.set(str(self.registry.base))

    def selected(self):
        selection = self.table.selection()
        if not selection:
            self.status.set("Önce bir kütüphane seç.")
            return None
        return selection[0]

    def create(self):
        result = NewLibraryDialog(self, self.registry.base).result
        if not result:
            return
        name = result
        entries = self.registry.state["libraries"]
        if any(item["name"].casefold() == name.casefold() for item in entries.values()):
            self.status.set("Bu adla bir kütüphane zaten var.")
            return
        key = uuid4().hex
        try:
            if self.registry.folder(key).exists():
                raise OSError("Hedef katalog klasörü zaten var.")
            entries[key] = {"name": name, "archived": False}
            self.registry.open(key, creating=True)
            self.registry.save()
        except (OSError, sqlite3.Error) as error:
            entries.pop(key, None)
            self.status.set(f"Kütüphane oluşturulamadı: {error}")
            return
        self.refresh(key)
        self.status.set(f"{name} oluşturuldu. Kullanmak için Aktif et'e bas.")

    def use(self):
        key = self.selected()
        if not key:
            return
        if self.registry.state["libraries"][key]["archived"]:
            self.status.set("Önce kütüphaneyi arşivden çıkar.")
            return
        if key != self.registry.state["active"]:
            try:
                database, dbl = self.registry.open(key)
                previous = self.registry.state["active"]
                self.registry.state["active"] = key
                try:
                    self.registry.save()
                except OSError:
                    self.registry.state["active"] = previous
                    raise
            except (OSError, ValueError, sqlite3.Error) as error:
                self.status.set(f"Kütüphane açılamadı: {error}")
                return
            self.activate(database, dbl)

    def archive(self):
        key = self.selected()
        if not key:
            return
        if key == self.registry.state["active"]:
            self.status.set("Önce başka bir kütüphaneyi aktif et.")
            return
        item = self.registry.state["libraries"][key]
        if not item["archived"] and messagebox.askyesno(
            "Kütüphaneyi arşivle", f'{item["name"]} arşive alınsın mı? Dosyaları saklanacak.',
            default=messagebox.NO, parent=self,
        ):
            self.set_archived(key, True)

    def restore(self):
        key = self.selected()
        if key and self.registry.state["libraries"][key]["archived"]:
            self.set_archived(key, False)

    def set_archived(self, key, archived):
        item = self.registry.state["libraries"][key]
        old = item["archived"]
        item["archived"] = archived
        try:
            self.registry.save()
        except OSError as error:
            item["archived"] = old
            self.status.set(str(error))
            return
        self.refresh(key)
        self.status.set("Kütüphane arşivlendi." if archived else "Kütüphane arşivden çıkarıldı.")

    def audit(self):
        key = self.selected()
        if not key:
            return
        database = self.registry.folder(key) / "parts.sqlite"
        if not database.is_file():
            self.status.set("SQLite katalog dosyası bulunamadı.")
            return
        dbl = self.registry.connection_folder(key) / "ParcaKatalogu.kicad_dbl"
        CatalogAuditDialog(self, database, dbl)

    def setup_portable(self):
        key=self.selected()
        if not key:return
        if not messagebox.askokcancel('KiCad global bağlantısı','Önce KiCad’i kapatın. Seçili katalog bu bilgisayarda global olarak tanımlanacak. Aynı katalog kimliğinin önceki konumu değişebilir. Mevcut ayarlar ve değişen model yolları yedeklenecek.\n\n'+str(self.registry.folder(key)),parent=self):return
        try:
            db,dbl=self.registry.open(key);msg=install_portable(db,dbl)
            self.show_paths();self.status.set('Global bağlantılar kuruldu. KiCad’i yeniden açın.')
            noteview(self,'KiCad global bağlantısı',msg)
        except Exception as e:messagebox.showerror('Global bağlantı',str(e),parent=self)
    def export_portable(self):
        key=self.selected()
        if not key:return
        output=filedialog.asksaveasfilename(parent=self,title='Program, katalog ve çizimler',defaultextension='.zip',initialfile='KiCad_Katalog.zip',filetypes=[('ZIP','*.zip')])
        if not output:return
        try:
            db,dbl=self.registry.open(key);notes=package_catalog(db,Path(output))
            self.status.set('Taşınabilir paket hazır • '+output)
            noteview(self,'Taşınabilir paket',output+'\n\nZIP’i diğer bilgisayara çıkarın. KiCad’i kapatın. Paketteki programı açıp Kütüphaneler > KiCad bağlantıları > Bu PC’ye global bağla seçeneğini çalıştırın.\n\n'+'\n'.join(notes))
        except Exception as e:messagebox.showerror('Taşınabilir paket',str(e),parent=self)
    def bind_project(self):
        key = self.selected()
        if not key:
            return
        path = filedialog.askopenfilename(
            parent=self, title="Bağlanacak KiCad projesini seç (proje KiCad'de kapalı olmalı)",
            filetypes=[("KiCad projesi", "*.kicad_pro")],
        )
        if not path:
            return
        try:
            database, dbl = self.registry.open(key)
            missing = portable_bind(database,dbl,Path(path)) if installed(database) else bind_catalog_project(database,dbl,Path(path))
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
            self.status.set(f"KiCad projesi bağlanamadı: {error}")
            return
        self.status.set("KiCad proje kütüphaneleri kaydedildi." +
                        (f" {missing} parçada kaynak dosya eksik." if missing else ""))

    def copy_path(self):
        key = self.selected()
        if not key:
            return
        path = self.registry.connection_folder(key) / "ParcaKatalogu.kicad_dbl"
        if not path.is_file():
            self.status.set("Bağlantı dosyası bulunamadı. Kütüphaneyi aktif et.")
            return
        self.clipboard_clear()
        self.clipboard_append(str(path))
        self.status.set("KiCad bağlantı yolu kopyalandı.")
