"""KiCad Manager — libraries ui."""

from collections import Counter
from pathlib import Path, PureWindowsPath
import os
from tkinter import filedialog
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk
from uuid import uuid4
import sqlite3
import tkinter as tk
from .archives import package_native
from .part_list import LibraryList
from .project_links import clipboard_tables, connect_project, global_editor_rows

from .catalog_dialogs import CatalogAuditDialog, NewLibraryDialog
from .portable import install_portable, package_catalog
from .widgets import action_menu, noteview
from .symbol_library import SymbolLibrary
from .native_part_ui import PartEditorPanel
from .native_parts import NativeParts
from .common import HOME, apply_files, kicad_config_dir
from .library_tables import global_native_table, global_paths


class LibrariesTab(ttk.Frame):
    kinds = {"": "Tümü", "Şematik": "Şematik", "Footprint": "Footprint", "Katalog": "Database Lib"}

    def __init__(self, parent, registry, activate, on_catalog_change=None, native_target=None, *, catalog_key=None, show_editor=None, open_catalog=None):
        super().__init__(parent)
        self.open_catalog = open_catalog
        self.show_editor = show_editor
        self.registry = registry
        self.activate = activate
        self.native_target = native_target
        self.catalog_key = catalog_key
        self.on_catalog_change = on_catalog_change
        self.native_root = registry.native_root
        self.status = tk.StringVar(self)
        self.paths = tk.StringVar(self)
        self.query = tk.StringVar(self)
        self.summary = tk.StringVar(self)
        self.selection_name = tk.StringVar(self)
        self.rows = {}
        self.preferred_key = None
        self.build_header()
        card = tk.Frame(self, bg="white", highlightbackground="#d5dfe6", highlightthickness=1)
        card.pack(fill="both", expand=True)
        self.build_filters(card)
        self.build_actions(card)
        self.table = LibraryList(card, self.show_paths, lambda: self.use(open_catalog=True))
        self.table.link_action = self.link_global
        legend = ttk.Frame(card)
        legend.pack(fill="x", padx=10, pady=3)
        ttk.Label(legend, text="●  KiCad global", foreground="#13834c").pack(side="left")
        ttk.Label(legend, text="●  Bağlamak için tıkla", foreground="#bf3030").pack(side="left", padx=14)
        self.editor_mode = tk.BooleanVar(self, False)
        ttk.Checkbutton(legend, text="KiCad açık · panoya kopyala", variable=self.editor_mode,
                        command=self.mode_hint).pack(side="left")
        self.project_button = ttk.Button(legend, text="Projeye kopyala…", command=self.add_to_project)
        self.project_button.pack(side="right", padx=(6, 0))
        ttk.Button(legend, text="Yenile", command=self.refresh_links).pack(side="right")
        self.table.pack(fill="both", expand=True)
        self.empty = tk.Label(self.table.canvas, bg="white", fg="#506578", font=("Segoe UI", 11))
        self.kind.trace_add("write", self.filter_rows)
        self.query.trace_add("write", self.filter_rows)
        self.refresh()

    def build_header(self):
        banner = tk.Canvas(self, height=90, width=1, bg="#103c40", highlightthickness=0)
        banner.pack(fill="x", pady=(0, 12))
        banner.create_text(20, 31, text="Kütüphaneler", anchor="w", fill="white", font=("Segoe UI", 22, "bold"))
        subtitle = tk.Label(banner, textvariable=self.summary, font=("Segoe UI", 10),
                            fg="#b1dbce", bg="#103c40", anchor="w")
        caption = banner.create_window(19, 63, window=subtitle, anchor="w")
        self.create_button = tk.Menubutton(
            banner, text="＋  Yeni kütüphane   ▾", font=("Segoe UI", 10, "bold"),
            fg="white", bg="#087e74", activebackground="#0c9485", activeforeground="white",
            relief="flat", bd=0, padx=15, pady=10, cursor="hand2", takefocus=True)
        menu = tk.Menu(self.create_button, tearoff=False, font=("Segoe UI", 10))
        menu.add_command(label="Yeni katalog", command=self.create)
        menu.add_separator()
        menu.add_command(label="Yeni şematik kütüphanesi", command=lambda: self.create_native("symbols"))
        menu.add_command(label="Yeni footprint kütüphanesi", command=lambda: self.create_native("footprints"))
        self.create_button.configure(menu=menu)
        action = banner.create_window(0, 45, window=self.create_button, anchor="e")

        def resize(event):
            banner.coords(action, event.width - 18, 45)
            boundary = event.width - self.create_button.winfo_reqwidth() - 54
            banner.itemconfigure(caption, width=max(1, boundary - 165 if boundary > 470 else boundary))
            banner.delete("trace")
            if boundary > 470:
                for n in range(6):
                    x = boundary - 100 + n * 13
                    y = 16 + n * 10
                    banner.create_line(x-60, 92, x+16-y, y, x+45, y, fill="#28605e", width=2, tags="trace")
                    banner.create_oval(x+43, y-2, x+47, y+2, outline="#55958a", tags="trace")
                banner.tag_lower("trace")
        banner.bind("<Configure>", resize)

    def build_filters(self, card):
        self.kind = tk.StringVar(self)
        self.kind_tabs = {}
        controls = tk.Frame(card, bg="white")
        controls.pack(fill="x", padx=14, pady=(10, 8))
        tabs = tk.Frame(controls, bg="white")
        tabs.pack(side="left", anchor="w")
        for kind in self.kinds:
            button = tk.Button(tabs, relief="flat", bd=0, padx=14, pady=7, cursor="hand2",
                               font=("Segoe UI", 10, "bold"), activebackground="#e5f4ef",
                               activeforeground="#087e74", highlightthickness=1,
                               highlightcolor="#087e74", highlightbackground="white",
                               command=lambda value=kind: self.kind.set(value))
            button.pack(side="left", padx=(0, 4))
            button.bind("<Left>", lambda _: self.move_tab(-1))
            button.bind("<Right>", lambda _: self.move_tab(1))
            self.kind_tabs[kind] = button
        bar = tk.Frame(controls, bg="white")
        bar.pack(fill="x", expand=True, padx=(8, 0))
        self.state_filter = ttk.Combobox(bar, state="readonly", width=13,
                                         values=("Tüm durumlar", "Aktif", "Hazır", "Arşivde"))
        self.state_filter.current(0)
        self.state_filter.pack(side="right", padx=(8, 0))
        self.state_filter.bind("<<ComboboxSelected>>", self.filter_rows)
        search = tk.Frame(bar, bg="#f1f5f3", padx=9, pady=6)
        search.pack(fill="x", expand=True)
        icon = tk.Canvas(search, bg="#f1f5f3", width=23, height=19, highlightthickness=0)
        icon.pack(side="left")
        icon.create_oval(2, 2, 13, 13, outline="#506578", width=2)
        icon.create_line(12, 12, 18, 18, fill="#506578", width=2)
        entry = tk.Entry(search, textvariable=self.query, width=8, relief="flat", bg="#f1f5f3",
                         fg="#172c3e", font=("Segoe UI", 11))
        self.reset_button = tk.Button(search, text="Temizle", command=self.clear_search, bd=0,
                                      bg="#f1f5f3", fg="#087e74", cursor="hand2")
        entry.pack(side="left", fill="x", expand=True)
        self.hint = tk.Label(entry, text="Kütüphane ara", fg="#506578", bg="#f1f5f3", font=("Segoe UI", 10))
        self.hint.bind("<Button-1>", lambda _: entry.focus_set())
        entry.bind("<FocusIn>", lambda _: self.hint.place_forget())
        entry.bind("<FocusOut>", lambda _: self.update_hint())
        entry.bind("<Escape>", lambda _: self.clear_search())
        entry.bind("<Down>", lambda _: self.table.canvas.focus_set())
        entry.bind("<Return>", lambda _: self.use(open_catalog=True) if self.table.selection() else None)

        def resize(event):
            narrow = event.width < tabs.winfo_reqwidth() + self.state_filter.winfo_reqwidth() + 260
            side = "top" if narrow else "left"
            if tabs.pack_info()["side"] != side:
                tabs.pack_configure(side=side)
                bar.pack_configure(padx=0 if narrow else (8, 0), pady=(6, 0) if narrow else 0)

        controls.bind("<Configure>", resize)

    def build_actions(self, card):
        footer = tk.Frame(card, bg="white")
        footer.pack(side="bottom", fill="x")
        tk.Frame(footer, height=1, bg="#d5dfe6").pack(fill="x")
        bar = tk.Frame(footer, bg="white", padx=12, pady=9)
        bar.pack(fill="x")
        self.activate_button = ttk.Button(bar, text="Katalogda aç", style="Accent.TButton",
                                          command=lambda: self.use(open_catalog=True))
        self.activate_button.pack(side="right")
        self.tools = action_menu(bar, "İşlemler", (
            ("Kütüphane kontrolü", self.audit), ("Taşınabilir ZIP oluştur", self.export_portable),
            ("Dosya konumlarını göster", lambda: noteview(self, "Dosya konumları", self.paths.get())),
            ("Ana kütüphane klasörünü aç", self.open_storage)))
        self.links = action_menu(bar, "KiCad bağlantıları", (
            ("Projeye kopyala (${KIPRJMOD})…", self.add_to_project),
            ("Bu PC'ye global bağla", self.setup_portable), ("KiCad yolunu kopyala", self.copy_path)))
        self.archive_button = ttk.Button(bar, text="Arşivle", command=self.archive)
        for control in (self.tools, self.links, self.archive_button):
            control.pack(side="right", padx=(0, 6))
        tk.Label(bar, textvariable=self.selection_name, bg="white", fg="#172c3e", anchor="w",
                 font=("Segoe UI", 10, "bold")).pack(side="left", fill="x", expand=True)
        self.feedback = tk.Label(footer, bg="white", fg="#506578", anchor="w", font=("Segoe UI", 9))
        self.feedback.pack(fill="x", padx=14, pady=(0, 8))
        self.status.trace_add("write", self.update_feedback)

    def update_feedback(self, *_):
        hint = "Katalogda açmak için çift tıklayın veya Enter tuşuna basın."
        if not self.table.selection():
            if self.query.get() or self.state_filter.current():
                hint = "Arama ve durum filtresini temizleyerek sekmedeki tüm kütüphaneleri görebilirsiniz."
            else:
                hint = "Yeni kütüphane menüsünden bir kütüphane oluşturabilirsiniz."
        elif self.rows[self.table.selection()[0]][2] == "Arşivde":
            hint = "Bu kataloğu açmak için önce arşivden çıkarın."
        self.feedback.configure(text=self.status.get() or hint)

    def update_hint(self):
        if self.query.get() or self.focus_get() == self.hint.master:
            self.hint.place_forget()
        else:
            self.hint.place(x=0, rely=.5, anchor="w")

    def move_tab(self, delta):
        kinds = list(self.kinds)
        kind = kinds[(kinds.index(self.kind.get()) + delta) % len(kinds)]
        self.kind_tabs[kind].focus_set()
        self.kind.set(kind)
        return "break"

    def reset_filters(self, kind=""):
        self.kind.set(kind)
        self.clear_search()

    def clear_search(self):
        self.state_filter.current(0)
        self.query.set("")

    def filter_rows(self, *_, selected=None):
        self.update_hint()
        query = self.query.get().strip().casefold().replace("ı", "i").replace("̇", "")
        kind, state = self.kind.get(), self.state_filter
        matches = {key: row for key, row in self.rows.items()
                   if (not state.current() or row[2] == state.get())
                   and query in (row[0] + " " + row[3]).casefold().replace("ı", "i").replace("̇", "")}
        counts = Counter(row[1] for row in matches.values())
        counts[""] = len(matches)
        for key, button in self.kind_tabs.items():
            button.configure(text=f"{self.kinds[key]}   {counts[key]}",
                             bg="#087e74" if key == kind else "white",
                             fg="white" if key == kind else "#506578")
        visible = {key: row for key, row in matches.items() if not kind or row[1] == kind}
        if query or state.current():
            self.reset_button.pack(side="right")
        else:
            self.reset_button.pack_forget()
        if selected is not None:
            self.preferred_key = selected
        selected = self.preferred_key if self.preferred_key in visible else next(iter(self.table.selection()), None)
        self.table.populate(visible, selected)
        if visible:
            self.empty.place_forget()
        else:
            text = "Eşleşen kütüphane yok" if query or state.current() else "Henüz kütüphane yok"
            self.empty.configure(text=text)
            self.empty.place(relx=.5, rely=.5, anchor="center")
        count = str(len(visible)) if len(visible) == len(self.rows) else f"{len(visible)} / {len(self.rows)}"
        active = next((row[0] for row in self.rows.values() if row[2] == "Aktif"), None)
        self.summary.set(f"{count} kütüphane" + (f"   ·   Aktif kütüphane  {active}" if active else ""))
        self.show_paths()

    def open_part_editor(self, key, supplier=None):
        if key in self.native_paths:
            db = dbl = self.native_paths[key]
            options = {"library_name": db.stem}
        else:
            item = self.registry.state["libraries"][key]
            db = self.registry.folder(key) / "parts.sqlite"
            if not db.is_file():
                self.status.set(f"Katalog dosyası bulunamadı: {db}")
                return
            dbl = self.registry.connection_folder(key) / "ParcaKatalogu.kicad_dbl"
            options = {"library_name": item["name"], "read_only": item["archived"]}
        if self.show_editor:
            return self.show_editor(db, dbl, supplier=supplier, **options)

        def restore():
            if self.on_catalog_change and (db == self.native_target or key == self.catalog_key):
                self.on_catalog_change()

        panel = PartEditorPanel(self, db, dbl, restore, supplier=supplier, registry=self.registry, **options)
        panel.place(x=0, y=0, relwidth=1, relheight=1)
        return panel

    def choose_target(self, parent, accept):
        previous = getattr(self, "target_bar", None)
        if previous is not None and previous.winfo_exists():
            previous.destroy()
        keys = [key for key in self.rows if key in self.native_paths
                or not self.registry.state["libraries"][key]["archived"]]
        if not keys:
            messagebox.showinfo("Hedef kütüphane", "Önce Kütüphaneler ekranında bir kütüphane oluşturun.", parent=self)
            return None
        if len(keys) == 1:
            return accept(keys[0])
        labels = [" · ".join(self.rows[key][:2]) for key in keys]
        initial = next(iter(self.table.selection()), None)
        bar = self.target_bar = ttk.Frame(parent, padding=6)
        bar.pack(fill="x", before=parent.pack_slaves()[0])
        ttk.Label(bar, text="Hedef kütüphane").pack(side="left")
        choice = ttk.Combobox(bar, values=labels, state="readonly")
        choice.current(keys.index(initial) if initial in keys else 0)
        choice.pack(side="left", fill="x", expand=True, padx=8)

        def choose():
            key = keys[choice.current()]
            bar.destroy()
            accept(key)

        ttk.Button(bar, text="Devam", command=choose).pack(side="left")
        ttk.Button(bar, text="İptal", command=bar.destroy).pack(side="left")
        choice.focus_set()

    def refresh(self, selected=None):
        rows = {}
        for key, item in self.registry.state["libraries"].items():
            state = "Aktif" if key == self.catalog_key else "Arşivde" if item["archived"] else "Hazır"
            rows[key] = (item["name"], "Katalog", state, "SQLite  ·  parts.sqlite")
        self.native_paths = {}
        for folder, pattern, label in (("symbols", "*.kicad_sym", "Şematik"), ("footprints", "*.pretty", "Footprint")):
            for path in sorted((self.native_root / folder).glob(pattern)):
                if not (path.is_file() if folder == "symbols" else path.is_dir()):
                    continue
                key = f"{folder}/{path.name}"
                self.native_paths[key] = path
                state = "Aktif" if path == self.native_target else "Hazır"
                rows[key] = (path.stem, label, state, path.name)
        selected = selected or next((k for k,p in self.native_paths.items() if p == self.native_target), None) or self.catalog_key
        self.rows = rows
        self.filter_rows(selected=selected)
        self.refresh_links()

    def refresh_links(self):
        paths, notes = global_paths()
        self.table.linked = {key for key in self.rows if
                             (self.native_paths[key] if key in self.native_paths else
                              self.registry.folder(key) / "parts.sqlite") in paths}
        self.table.draw_rows()
        if notes:
            self.status.set(notes[0])
        elif self.status.get().startswith("KiCad yol değişkeni eksik"):
            self.status.set("")

    def mode_hint(self):
        self.status.set("KiCad tablolarına yazılmaz. Kaydı KiCad’de Ctrl+V ile ekleyin." if self.editor_mode.get()
                        else "Tablolar doğrudan diske yazılır. Bu işlem için KiCad’i kapatın.")

    def add_to_project(self):
        library = self.selected_native()
        if not library:
            self.status.set("Projeye kopyalamak için şematik veya footprint kütüphanesi seçin.")
            return
        project = filedialog.askopenfilename(parent=self, title="Kütüphanenin kopyalanacağı projeyi seçin",
                                             filetypes=[("KiCad projesi", "*.kicad_pro")])
        if not project:
            return
        manual = self.editor_mode.get()
        try:
            rows, external = connect_project(project, library, self.native_root, write_tables=not manual)
        except (OSError, ValueError, IndexError, KeyError) as error:
            messagebox.showerror("Proje bağlantısı", str(error), parent=self)
            return
        if manual:
            self.editor_links(rows, "Project Specific")
        else:
            self.status.set(Path(project).name + " · Proje kopyası hazır. Yollar ${KIPRJMOD} ile tanımlandı.")
        if external:
            noteview(self, "Harici bağımlılıklar", "Şu kaynaklar çalışma alanı dışında kaldığı için "
                     "kopyalanmadı. Hedef bilgisayarda da bulunmaları gerekir.\n\n" + "\n".join(external))

    def editor_links(self, rows, scope):
        tables = clipboard_tables(rows)
        if not tables:
            self.status.set(f"{scope} · Tabloda eksik kayıt yok.")
            return
        panel = tk.Toplevel(self)
        panel.title("Açık KiCad oturumuna ekle")
        panel.transient(self.winfo_toplevel())
        body = ttk.Frame(panel, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=scope, font=("Segoe UI", 13, "bold")).pack(anchor="w")
        ttk.Label(body, wraplength=510, text=(
            f"KiCad’de Preferences menüsünden aşağıdaki tabloyu açın. {scope} sekmesinde "
            "tabloya tek tıklayıp Ctrl+V ile yapıştırın. Eklenen satırları kontrol edip OK ile kaydedin."
            " İki tablo varsa ikinci kayıt grubunu ayrıca kopyalayıp yapıştırın.")).pack(anchor="w", pady=8)
        info = tk.StringVar(panel)

        def copy(kind):
            self.clipboard_clear()
            self.clipboard_append(tables[kind])
            info.set(("Sembol" if kind == "sym" else "Footprint") + " kayıtları panoda.")

        def finish():
            panel.destroy()
            self.refresh_links()

        for kind, title in (("sym", "Manage Symbol Libraries"), ("fp", "Manage Footprint Libraries")):
            if kind not in tables:
                continue
            line = ttk.Frame(body)
            line.pack(fill="x", pady=4)
            ttk.Label(line, text=title).pack(side="left")
            ttk.Button(line, text="Kayıtları kopyala", command=lambda k=kind: copy(k)).pack(side="right")
        ttk.Label(body, textvariable=info, foreground="#087e74").pack(anchor="w", pady=8)
        ttk.Button(body, text="Bitti", command=finish).pack(anchor="e")
        panel.protocol("WM_DELETE_WINDOW", finish)
        copy(next(iter(tables)))
        self.status.set("Kayıtlar hazır. KiCad’de yapıştırıp onaylayın.")

    def link_global(self, key):
        self.refresh_links()
        repeat = key in self.table.linked
        if repeat and not (self.editor_mode.get() and key in self.native_paths):
            self.status.set("Bu kütüphane KiCad global tablosunda zaten tanımlı.")
            return
        if self.rows[key][2] == "Arşivde":
            self.status.set("Önce kataloğu arşivden çıkarın.")
            return
        try:
            if self.editor_mode.get():
                if key in self.native_paths:
                    if repeat and not messagebox.askyesno(
                            "Kayıt zaten diskte", "Bu kütüphane açık KiCad tablosunda görünmüyorsa kaydı "
                            "panoya yeniden alabilirsiniz. Görünüyorsa ikinci kez yapıştırmayın. Kopyalansın mı?",
                            parent=self):
                        return
                    rows = global_editor_rows(self.native_paths[key], repeat_native=repeat)
                else:
                    database, dbl = self.registry.open(key)
                    rows = global_editor_rows(dbl, database)
                self.editor_links(rows, "Global")
                return
            if key in self.native_paths:
                self.bind_native(self.native_paths[key], kicad_config_dir())
            else:
                install_portable(*self.registry.open(key))
            self.refresh_links()
            if key in self.table.linked:
                self.status.set("Global kayıt diskte doğrulandı.")
            else:
                self.status.set("Bağlantı doğrulanamadı. KiCad global tablosunda devre dışı kayıtları kontrol edin.")
        except Exception as error:
            messagebox.showerror("Global bağlantı", str(error), parent=self)

    def show_paths(self, _event=None):
        key = next(iter(self.table.selection()), None)
        if _event is not None:
            self.preferred_key = key
        self.status.set("")
        self.selection_name.set(self.rows[key][0] if key else "")
        native = key in self.native_paths
        archived = bool(key and not native and self.registry.state["libraries"][key]["archived"])
        self.archive_button.configure(text="Arşivden çıkar" if archived else "Arşivle",
                                      command=self.restore if archived else self.archive)
        self.archive_button.state(["disabled"] if not key or native or key == self.catalog_key else ["!disabled"])
        self.activate_button.state(["disabled"] if not key or archived else ["!disabled"])
        self.project_button.state(["!disabled"] if native else ["disabled"])
        for control in (self.tools, self.links):
            control.state(["!disabled"] if key else ["disabled"])
        if native:
            self.paths.set(str(self.native_paths[key]))
        elif key:
            folder = self.registry.folder(key)
            self.paths.set(f"Ana klasör  {self.registry.base}\nKatalog  {folder}\nVeritabanı  {folder / 'parts.sqlite'}")
        else:
            self.paths.set("")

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
        if selection[0] in self.native_paths:
            self.status.set("Bu işlem için bir katalog seçin.")
            return None
        return selection[0]

    def selected_native(self):
        return self.native_paths.get(next(iter(self.table.selection()), None))

    def bind_native(self, library, folder):
        kind = "sym" if library.is_file() else "fp"
        table = folder / (kind + "-lib-table")
        text = global_native_table(table, kind, library)
        apply_files({table: text.encode()}, HOME / "library-table-backups" / uuid4().hex)
        self.status.set(f"{library.stem} bağlandı · {table}")

    def create_native(self, kind, *, activate=True):
        extension = ".kicad_sym" if kind == "symbols" else ".pretty"
        folder = self.native_root / kind
        name = simpledialog.askstring("Yeni kütüphane", f"Kütüphane adı ({extension})\n{folder}", parent=self)
        if name is None:
            return
        name = name.strip()
        if name.lower().endswith(extension):
            name = name[:-len(extension)]
        if (not name or name.endswith((".", " ")) or PureWindowsPath(name).is_reserved()
                or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)):
            self.status.set("Geçerli bir kütüphane adı girin.")
            return
        path = folder / (name + extension)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if kind == "symbols":
                SymbolLibrary.create(path)
            else:
                path.mkdir()
        except FileExistsError:
            self.status.set("Bu adla bir kütüphane zaten var.")
            return
        except (OSError, ValueError) as error:
            self.status.set(f"Kütüphane oluşturulamadı: {error}")
            return
        self.reset_filters("Şematik" if kind == "symbols" else "Footprint")
        self.refresh(f"{kind}/{path.name}")
        if activate and self.catalog_key is None and self.native_target is None:
            self.activate(path, path)
            return
        self.status.set(f"{path.name} oluşturuldu.")

        return path

    def create(self, *, activate=True):
        result = NewLibraryDialog(self, self.registry.base).result
        if not result:
            return
        name = result
        first = not self.registry.state["libraries"]
        try:
            key, db, dbl = self.registry.create(name)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status.set(f"Kütüphane oluşturulamadı: {error}")
            return
        self.reset_filters("Katalog")
        self.refresh(key)
        if first and activate:
            self.activate(db, dbl)
            return
        self.status.set(f"{name} oluşturuldu. Açmak için çift tıklayın.")

        return db

    def use(self, *, open_catalog=False):
        activate = self.open_catalog if open_catalog and self.open_catalog else self.activate
        selection = self.table.selection()
        if selection and selection[0] in self.native_paths:
            path = self.native_paths[selection[0]]
            activate(path, path)
            return
        key = self.selected()
        if not key:
            return
        if self.registry.state["libraries"][key]["archived"]:
            self.status.set("Önce kütüphaneyi arşivden çıkar.")
            return
        if key != self.catalog_key:
            try:
                database, dbl = self.registry.open(key)
                previous = self.registry.state["active"]
                self.registry.state["active"] = key
                try:
                    self.registry.save()
                except (OSError, ValueError, sqlite3.Error):
                    self.registry.state["active"] = previous
                    raise
            except (OSError, ValueError, sqlite3.Error) as error:
                self.status.set(f"Kütüphane açılamadı: {error}")
                return
            activate(database, dbl)
        elif open_catalog:
            folder = self.registry.folder(key)
            activate(folder / "parts.sqlite", self.registry.connection_folder(key) / "ParcaKatalogu.kicad_dbl")

    def archive(self):
        key = self.selected()
        if not key:
            return
        if key == self.catalog_key:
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
        previous_active = self.registry.state["active"]
        if archived and key == previous_active and key != self.catalog_key:
            self.registry.state["active"] = next(
                (other for other, entry in self.registry.state["libraries"].items()
                 if other != key and not entry["archived"]), None)
        item["archived"] = archived
        try:
            self.registry.save()
        except (OSError, ValueError, sqlite3.Error) as error:
            item["archived"] = old
            self.registry.state["active"] = previous_active
            self.status.set(str(error))
            return
        self.refresh(key)
        self.status.set("Kütüphane arşivlendi." if archived else "Kütüphane arşivden çıkarıldı.")

    def audit(self):
        native = self.selected_native()
        if native:
            store = NativeParts(native)
            rows = [f"{key} · {row.get('mpn') or row['resistance']}" for key,row in store.records.items()]
            issues = store.missing_models()
            noteview(self, "Kütüphane kontrolü", f"{native}\n{len(rows)} kayıt okundu.\n" + "\n".join(issues + rows))
            return
        key = self.selected()
        if not key:
            return
        database = self.registry.folder(key) / "parts.sqlite"
        if not database.is_file():
            self.status.set("SQLite katalog dosyası bulunamadı.")
            return
        dbl = self.registry.connection_folder(key) / "ParcaKatalogu.kicad_dbl"
        CatalogAuditDialog(self, database, dbl, read_only=self.registry.state["libraries"][key]["archived"])

    def setup_portable(self):
        if self.editor_mode.get() and self.table.selection():
            self.link_global(self.table.selection()[0])
            return
        native = self.selected_native()
        if native:
            if messagebox.askokcancel("Global bağlantı", f"KiCad’i kapatın. Bu kütüphane global tabloya eklensin mi?\n{native}", parent=self):
                self.bind_native(native, kicad_config_dir())
                self.refresh_links()
            return
        key=self.selected()
        if not key:return
        if not messagebox.askokcancel('KiCad global bağlantısı','Önce KiCad’i kapatın. Seçili katalog bu bilgisayarda global olarak tanımlanacak. Aynı katalog kimliğinin önceki konumu değişebilir. Mevcut ayarlar ve değişen model yolları yedeklenecek.\n\n'+str(self.registry.folder(key)),parent=self):return
        try:
            db,dbl=self.registry.open(key);msg=install_portable(db,dbl)
            self.refresh_links()
            self.show_paths();self.status.set('Global bağlantılar kuruldu. KiCad’i yeniden açın.')
            noteview(self,'KiCad global bağlantısı',msg)
        except Exception as e:messagebox.showerror('Global bağlantı',str(e),parent=self)
    def export_portable(self):
        native = self.selected_native()
        if native:
            output = filedialog.asksaveasfilename(parent=self, defaultextension=".zip", filetypes=[("ZIP","*.zip")], initialfile=native.stem+".zip")
            if not output:
                return
            try:
                notes = package_native(native, self.native_root, output)
            except (OSError, ValueError) as error:
                messagebox.showerror("Kütüphane paketi", str(error), parent=self)
                return
            self.status.set(f"Kütüphane ZIP dosyası hazır · {output}")
            if notes:
                noteview(self, "Paket bağımlılıkları", "\n".join(notes))
            return
        key=self.selected()
        if not key:return
        output=filedialog.asksaveasfilename(parent=self,title='Program, katalog ve çizimler',defaultextension='.zip',initialfile='KiCad_Katalog.zip',filetypes=[('ZIP','*.zip')])
        if not output:return
        try:
            db,dbl=self.registry.open(key);notes=package_catalog(db,Path(output))
            self.status.set('Taşınabilir paket hazır • '+output)
            noteview(self,'Taşınabilir paket',output+'\n\nZIP’i diğer bilgisayara çıkarın. KiCad’i kapatın. Paketteki programı açıp Kütüphaneler > KiCad bağlantıları > Bu PC’ye global bağla seçeneğini çalıştırın.\n\n'+'\n'.join(notes))
        except Exception as e:messagebox.showerror('Taşınabilir paket',str(e),parent=self)

    def copy_path(self):
        native = self.selected_native()
        if native:
            self.clipboard_clear()
            self.clipboard_append(str(native))
            self.status.set("KiCad kütüphane yolu kopyalandı.")
            return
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
