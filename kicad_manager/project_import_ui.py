"""Selective import from KiCad projects."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .import_targets import ImportTargets
from .project_import import inspect_project, transfer


class ProjectImport(ImportTargets, ttk.Frame):
    modes = {
        "Şematik + footprint": ("symbols", "footprints"),
        "Sadece şematik": ("symbols",),
        "Sadece footprint": ("footprints",),
        "Veritabanı kataloğu": ("catalog",),
    }

    def __init__(self, parent, libraries=None):
        super().__init__(parent, padding=10)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.timer = None
        self.rows = []
        self.results = {}
        self.project = None
        self.targets = {}
        self.libraries = libraries or parent
        self.checks = []
        head = tk.Frame(self, bg="#103c40", padx=12, pady=10)
        head.pack(fill="x")
        tk.Label(head, text="Projeden aktar", bg="#103c40", fg="white",
                 font=("Segoe UI", 15, "bold")).pack(side="left", padx=12)
        self.browse = ttk.Button(head, text="Proje seç", style="Accent.TButton", command=self.choose)
        self.browse.pack(side="right")
        self.source = tk.StringVar(value="Sembol ve footprint aktarmak için bir KiCad projesi seçin.")
        ttk.Label(self, textvariable=self.source).pack(fill="x", pady=6)
        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=(0, 7))
        ttk.Label(controls, text="Aktarım türü").pack(side="left")
        self.mode = ttk.Combobox(controls, state="readonly", values=list(self.modes), width=24)
        self.mode.current(0)
        self.mode.pack(side="left", padx=8)
        self.mode.bind("<<ComboboxSelected>>", self.target_changed)
        self.build_targets()
        self.submit = ttk.Button(controls, text="Seçilenleri aktar", command=self.start_import,
                                 style="Accent.TButton")
        self.submit.pack(side="right")
        self.progress = ttk.Progressbar(controls, mode="indeterminate", length=86)
        self.query = tk.StringVar()
        search = ttk.Frame(self)
        search.pack(fill="x", pady=(0, 6))
        ttk.Label(search, text="Ara").pack(side="left")
        ttk.Entry(search, textvariable=self.query).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(search, text="Görünenleri seç", command=self.select_visible).pack(side="right")
        self.status = tk.StringVar()
        ttk.Label(self, textvariable=self.status, wraplength=650).pack(side="bottom", fill="x", pady=6)
        self.count = tk.StringVar()
        ttk.Label(self, textvariable=self.count).pack(side="bottom", fill="x")
        area = ttk.Frame(self)
        area.pack(fill="both", expand=True)
        columns = ("Ref", "Değer", "MPN", "Şema", "FP kaynağı", "3B", "Sonuç", "Sembol", "Footprint", "Sayfa")
        self.table = ttk.Treeview(area, columns=columns, show="headings", selectmode="extended")
        for key, width in zip(columns, (90, 80, 105, 65, 85, 75, 145, 120, 140, 85)):
            self.table.heading(key, text=key)
            self.table.column(key, width=width, minwidth=55)
        for axis, side in (("x", "bottom"), ("y", "right")):
            scroll = ttk.Scrollbar(area, orient="horizontal" if axis == "x" else "vertical",
                                   command=getattr(self.table, axis+"view"))
            scroll.pack(side=side, fill=axis)
            self.table.configure(**{axis+"scrollcommand": scroll.set})
        self.table.pack(fill="both", expand=True)
        self.table.tag_configure("done", foreground="#087e74")
        self.table.tag_configure("error", foreground="#a04b20")
        self.table.bind("<<TreeviewSelect>>", self.update_count)
        self.table.bind("<Control-a>", self.select_visible)
        self.query.trace_add("write", self.filter)
        self.refresh_targets()

    def target_busy(self):
        return self.timer is not None

    def target_changed(self, *_):
        self.show_targets(self.modes[self.mode.get()])
        signature = (self.mode.get(), *(self.selected_path(k) for k in self.modes[self.mode.get()]))
        if signature != getattr(self, "signature", None):
            self.signature = signature
            selection = self.table.selection()
            self.results.clear()
            self.filter()
            self.table.selection_set(selection)
            if not all(signature[1:]):
                self.status.set("Eksik hedefi seçin veya + Yeni kütüphane ile oluşturun.")
            elif self.rows:
                self.status.set("Aktarım için satır seçin. Mevcut kayıtlar korunur.")
        self.update_count()

    def clear_source(self):
        self.project = None
        self.rows = []
        self.checks = []
        self.results.clear()
        self.query.set("")

    def choose(self):
        path = filedialog.askopenfilename(parent=self, title="KiCad projesi seç",
            filetypes=[("KiCad", "*.kicad_pro *.kicad_sch *.kicad_pcb")])
        if path:
            self.clear_source()
            self.project = Path(path)
            self.source.set(path)
            self.run(inspect_project, (self.project,), self.loaded)

    def loaded(self, result):
        self.rows, notes = result[:2]
        self.checks = result[2] if len(result) > 2 else []
        self.filter()
        self.status.set(" · ".join(notes[:3]) if notes else "Ctrl veya Shift ile birden fazla parça seçebilirsiniz.")

    def select_visible(self, *_):
        self.table.selection_set(self.table.get_children())
        return "break"

    def filter(self, *_):
        self.table.delete(*self.table.get_children())
        words = self.query.get().casefold().split()
        for i, row in enumerate(self.rows):
            data = row.values
            values = [row.reference, data["resistance"], data["mpn"], data["symbol"], data["footprint"], row.sheet.name]
            hay = " ".join(values + list(data.values())).casefold()
            if all(word in hay for word in words):
                tag, note = self.results.get(i, ("", ""))
                checks = self.checks[i] if self.checks else ("—", "—", "—")
                if not note:
                    kinds = self.modes[self.mode.get()]
                    relevant = (kinds != ("footprints",), kinds != ("symbols",), kinds != ("symbols",))
                    missing = [label for label, state, show in zip(("Şema", "Footprint", "3B"), checks, relevant)
                               if show and state in ("Eksik", "Tanımsız")]
                    note = ", ".join(missing) + " eksik" if missing else "Hazır"
                    tag = "error" if missing else "done"
                self.table.insert("", "end", iid=str(i), values=(*values[:3], *checks, note, *values[3:]), tags=(tag,))
        self.update_count()

    def update_count(self, *_):
        selected = self.table.selection()
        self.count.set(f"{len(self.table.get_children())} / {len(self.rows)} satır   ·   {len(selected)} seçili")
        ready = selected and self.timer is None and all(self.selected_path(k) for k in self.modes[self.mode.get()])
        self.submit.state(["!disabled" if ready else "disabled"])
        if len(selected) == 1 and int(selected[0]) in self.results:
            self.status.set(self.results[int(selected[0])][1])

    def start_import(self):
        indices = [int(i) for i in self.table.selection()]
        kinds = self.modes[self.mode.get()]
        paths = [self.selected_path(k) for k in kinds]
        if not indices or not all(paths) or self.timer is not None:
            return
        category = self.category.get().strip() if "catalog" in kinds else ""
        if "catalog" in kinds and not category:
            self.status.set("Bir kategori seçin veya yazın.")
            return
        summary = "\n".join(str(p) for p in paths)
        if category:
            summary += f"\nKategori: {category}"
        label = f"{len(indices)} satır"
        if not messagebox.askyesno("Kütüphaneye aktar",
                f"{label} · {self.mode.get()}\n{summary}\nMevcut kayıtlar korunacak. Devam edilsin mi?", parent=self):
            return
        self.run(transfer, ([self.rows[i] for i in indices], self.project, paths[0], category,
                            paths[1] if len(paths) == 2 else None),
                 lambda results: self.finished(indices, results))

    def finished(self, indices, results):
        for i, (success, message) in zip(indices, results):
            self.results[i] = ("done", "Aktarıldı · " + message) if success else ("error", message)
        self.filter()
        count = sum(success for success, _ in results)
        self.status.set(f"{count} aktarıldı, {len(results)-count} atlandı. Ayrıntı için satırı seçin.")
        if count and self.libraries.on_catalog_change:
            self.libraries.on_catalog_change()

    def run(self, fn, args, callback):
        self.status.set("Dosyalar işleniyor…")
        controls = (self.browse, self.mode, self.category, *self.buttons.values(), *self.boxes.values())
        self.submit.state(["disabled"])
        for control in controls:
            control.state(["disabled"])
        self.progress.pack(side="left", padx=4)
        self.progress.start(14)
        task = self.pool.submit(fn, *args)

        def poll():
            if not task.done():
                self.timer = self.after(80, poll)
                return
            self.timer = None
            self.progress.stop()
            self.progress.pack_forget()
            for control in controls:
                control.state(["!disabled"])
            try:
                result = task.result()
            except Exception as error:
                self.status.set(str(error))
            else:
                callback(result)
            self.update_count()
        self.timer = self.after(80, poll)

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.progress.stop()
        self.pool.shutdown(wait=False, cancel_futures=False)
        super().destroy()
