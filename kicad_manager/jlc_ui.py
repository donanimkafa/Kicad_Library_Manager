"""In-window asset selection for a single LCSC part."""

from concurrent.futures import ThreadPoolExecutor, wait
import tkinter as tk
from tkinter import messagebox, ttk

from . import jlc_import, jlc_previews
from .import_targets import ImportTargets
from .model_pose import read_pose
from .model_pose_ui import ModelPoseEditor
from .preview_viewer import attach_preview


ASSETS = {"symbol": "Şematik", "footprint": "Footprint", "model_3d": "3B model"}


def release_download(download, jobs):
    # A user may go back before a renderer has finished reading its input.
    wait(jobs)
    if download and not download.cancelled() and download.exception() is None:
        download.result()[0].cleanup()


class JlcPreview(ImportTargets, ttk.Frame):
    def __init__(self, parent, libraries, product, on_back, *, preferred=None, category=None):
        super().__init__(parent)
        self.product = product
        self.libraries = libraries
        self.on_back = on_back
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.timer = self.download = self.row = None
        self.jobs = {}
        self.pose = self.alignment = None
        self.readers = set()
        self.available = set()
        self.transferred = set()
        self.preferred = preferred
        self.saved_assets = {}
        self.status = tk.StringVar(self)
        self.models_dir = libraries.registry.native_root / "models"
        self.use_catalog = tk.BooleanVar(self, value=bool(preferred and preferred.name == "parts.sqlite"))

        self.content = ttk.Frame(self)
        self.content.pack(fill="both", expand=True)
        head = tk.Frame(self.content, bg="#103c40", padx=14, pady=10)
        head.pack(fill="x", pady=(0, 10))
        self.back_button = ttk.Button(head, text="‹  Geri", command=self.back)
        self.back_button.pack(side="left", padx=(0, 14))
        self.select_button = ttk.Button(head, text="Tümünü seç", command=self.select_all)
        self.select_button.pack(side="right", padx=(14, 0))
        self.progress = ttk.Progressbar(head, mode="indeterminate", length=80)
        self.retry = ttk.Button(head, text="Yeniden dene", command=self.fetch)
        tk.Label(head, text="JLC2KiCadLib", bg="#103c40", fg="#b1dbce",
                 font=("Segoe UI", 10)).pack(side="right")
        self.title = tk.Label(head, text=product.code, bg="#103c40", fg="white", anchor="w", width=1,
                              font=("Segoe UI", 15, "bold"))
        self.title.pack(side="left", fill="x", expand=True)

        bottom = ttk.Frame(self.content)
        bottom.pack(side="bottom", fill="x", pady=(4, 0))
        self.submit = ttk.Button(bottom, text="Seçilenleri aktar", style="Accent.TButton",
                                 command=self.start_import)
        self.submit.pack(side="right")
        note = ttk.Label(bottom, textvariable=self.status, foreground="#254a53", justify="left")
        note.pack(side="left", fill="x", expand=True, padx=(0, 8))
        note.bind("<Configure>", lambda e: note.configure(wraplength=max(200, e.width - 4)))

        area = ttk.Frame(self.content)
        area.pack(fill="both", expand=True)
        area.rowconfigure(0, weight=1)
        self.selected, self.checks, self.tiles, self.names, self.enlarge = {}, {}, {}, {}, {}
        for i, (key, label) in enumerate(ASSETS.items()):
            area.columnconfigure(i, weight=1, uniform="asset")
            card = tk.Frame(area, bg="white", highlightthickness=1, highlightbackground="#d5dfe6")
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if not i else 5, 0 if i == 2 else 5))
            top = ttk.Frame(card, padding=(8, 6))
            top.pack(fill="x")
            self.selected[key] = tk.BooleanVar(self)
            check = self.checks[key] = ttk.Checkbutton(top, text=label, variable=self.selected[key],
                                                       command=self.target_changed)
            check.pack(side="left")
            self.enlarge[key] = ttk.Button(top, text="Büyüt", width=5, padding=(5, 5), state="disabled")
            self.enlarge[key].pack(side="right")
            if key == "model_3d":
                self.align_button = ttk.Button(top, text="Hizala", state="disabled", width=6, padding=(5, 5),
                                               command=self.edit_pose, style="Accent.TButton")
                self.align_button.pack(side="right", padx=(0, 4))
            name = self.names[key] = tk.Label(card, bg="white", fg="#506578", padx=4, pady=7, width=1)
            name.pack(side="bottom", fill="x")
            tile = self.tiles[key] = tk.Label(card, bg="white", fg="#506578", width=1, height=1,
                                              text="Dosya bekleniyor…", wraplength=165)
            tile.pack(fill="both", expand=True)

        modes = ttk.Frame(self.content)
        modes.pack(fill="x", pady=(10, 6))
        ttk.Label(modes, text="Hedef", font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 18))
        self.radios = []
        for value, label in ((False, "KiCad kütüphaneleri"), (True, "Database Lib")):
            button = ttk.Radiobutton(modes, text=label, variable=self.use_catalog,
                                     value=value, command=self.target_changed)
            button.pack(side="left", padx=(0, 16))
            self.radios.append(button)
        self.hint = ttk.Label(modes, foreground="#506578")
        self.hint.pack(side="left")
        self.build_targets(self.content)
        self.refresh_targets(preferred)
        if category:
            self.category.set(category)
        self.category.bind("<KeyRelease>", self.update_submit)
        self.category.bind("<<ComboboxSelected>>", self.update_submit)

    def target_busy(self):
        return "save" in self.jobs

    def edit_pose(self):
        if self.alignment or self.target_busy() or "model_3d" not in self.available:
            return
        row = self.row
        try:
            original = read_pose(row.local_fp.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError) as error:
            self.status.set(str(error))
            return

        def finished(pose):
            self.track_reader(self.alignment.job)
            self.alignment = None
            self.content.pack(fill="both", expand=True)
            if pose is None:
                return
            self.pose = None if pose == original else pose
            self.track_reader(self.jobs.pop("model_3d", None))
            tile = self.tiles["model_3d"]
            tile.unbind("<Configure>")
            tile.unbind("<Double-1>")
            tile.unbind("<Return>")
            tile.configure(image="", text="Önizleme güncelleniyor…", cursor="")
            self.enlarge["model_3d"].configure(state="disabled")
            self.jobs["model_3d"] = self.pool.submit(jlc_previews.render_pose, row, pose, "iso")
            self.status.set("Hizalama hazır. Kaydetmek için footprint ve 3B modeli birlikte aktarın."
                            if self.pose else "Modelin ilk konumu ve dönüşü geri yüklendi.")
            self.target_changed()
            self.schedule()

        self.alignment = ModelPoseEditor(self, self.names["model_3d"].cget("text"), self.pose or original,
                                         lambda pose, view: jlc_previews.render_pose(row, pose, view),
                                         finished, original_pose=original)
        self.content.pack_forget()
        self.alignment.pack(fill="both", expand=True)

    def track_reader(self, job):
        # A superseded PNG job may still be reading the temporary STEP.
        self.readers = {reader for reader in self.readers if not reader.done()}
        if job is not None and not job.done() and not job.cancel():
            self.readers.add(job)

    def fetch(self):
        if self.jobs or self.row:
            return
        install = not jlc_import.command()
        if install and not messagebox.askyesno("JLC2KiCadLib kurulumu",
                f"{jlc_import.PACKAGE} ve bağımlılıkları uygulamaya özel klasöre kurulsun mu?", parent=self):
            self.back()
            return
        self.retry.pack_forget()
        self.progress.pack(side="right", padx=8)
        self.progress.start(14)
        self.status.set("JLC2KiCadLib kuruluyor…" if install else "Şematik, footprint ve STEP alınıyor…")
        self.download = self.pool.submit(jlc_import.download, self.product.code, self.product, install_missing=install)
        self.jobs["download"] = self.download
        self.schedule()

    def schedule(self):
        if self.jobs and self.timer is None:
            self.timer = self.after(70, self.poll)

    def poll(self):
        self.timer = None
        for key, future in list(self.jobs.items()):
            if not future.done():
                continue
            del self.jobs[key]
            if key in ("download", "save"):
                self.progress.stop()
                self.progress.pack_forget()
                try:
                    result = future.result()
                    if key == "download":
                        _, (rows, _, _) = result
                        self.loaded(rows[0])
                    else:
                        self.transferred.update(self.saving_paths)
                        # Keep separate transfers from the same preview, but never
                        # use a different database's private aliases in this form.
                        if self.pending_import["catalog"] in (None, self.preferred):
                            for field in ("symbol", "footprint"):
                                if field in self.pending_assets:
                                    self.saved_assets.pop(field + "_library", None)
                            self.saved_assets.update(self.pending_assets)
                        self.status.set(f"Aktarıldı · {result}")
                except jlc_import.ReplacementRequired as conflict:
                    title = self.product.code
                    if self.use_catalog.get():
                        title += f" · {self.boxes['catalog'].get()}"
                    prompt = (f"{title}\n{conflict}\n\n"
                              "Bu kayıtları seçtiğiniz dosyalarla güncellemek istiyor musunuz?")
                    if messagebox.askyesno("Mevcut kaydı değiştir", prompt, parent=self, default=messagebox.NO):
                        self.save(approved=conflict.targets)
                    else:
                        self.status.set("Aktarım iptal edildi. Mevcut kayıtlar korundu.")
                except Exception as error:
                    self.status.set(str(error))
                    if key == "download":
                        self.retry.pack(side="right", padx=8)
                        for tile in self.tiles.values():
                            tile.configure(text="Dosya alınamadı")
                self.target_changed()
            else:
                try:
                    title = f"{self.product.code} · {ASSETS[key]}"
                    show = attach_preview(self.tiles[key], future.result(), title)
                    self.enlarge[key].configure(state="normal", command=show)
                except Exception as error:
                    text = str(error) if isinstance(error, ValueError) else "Önizleme oluşturulamadı."
                    self.tiles[key].configure(text=text + " Dosya aktarılabilir.")
        self.schedule()

    def loaded(self, row):
        models = jlc_previews.models(row)
        self.row = row
        self.title.configure(text=f"{row.reference}  ·  {row.values['mpn'] or row.values['resistance']}")
        names = {"symbol": row.values["symbol"].partition(":")[2], "footprint": row.local_fp.stem,
                 "model_3d": models[0].name if models else ""}
        for key, name in names.items():
            if not name:
                self.tiles[key].configure(text="STEP modeli bulunamadı")
                continue
            self.available.add(key)
            self.names[key].configure(text=name)
            self.tiles[key].configure(text="Önizleme hazırlanıyor…")
            self.jobs[key] = self.pool.submit(jlc_previews.render, row, key)
        self.status.set("Hedefleri kontrol edip seçilen dosyaları aktarın." if models else
                        "STEP bulunamadı. Şematik ve footprint aktarılabilir.")
        self.select_all()

    def select_all(self):
        for key, var in self.selected.items():
            var.set(key in self.available)
        self.target_changed()

    def target_changed(self, *_):
        db = self.use_catalog.get()
        busy = self.target_busy()
        if db and self.row:
            self.selected["symbol"].set(True)
        self.kinds = ("catalog",) if db else tuple(kind for key, kind in
            (("symbol", "symbols"), ("footprint", "footprints")) if self.selected[key].get())
        self.show_targets(self.kinds)
        hint = "3B model → models klasörü" if self.selected["model_3d"].get() else ""
        missing_pair = self.pose and not (self.selected["footprint"].get() and self.selected["model_3d"].get())
        self.hint.configure(text="Hizalama için footprint ve 3B model seçin." if missing_pair else
                            "Şematik zorunlu" if db else hint)
        self.align_button.state(["disabled" if busy or "model_3d" not in self.available else "!disabled"])
        for key, check in self.checks.items():
            locked = busy or key not in self.available or (db and key == "symbol")
            check.state(["disabled" if locked else "!disabled"])
        for control in (*self.radios, *self.buttons.values(), *self.boxes.values(), self.category, self.back_button):
            control.state(["disabled" if busy else "!disabled"])
        self.select_button.state(["disabled" if busy or not self.row else "!disabled"])
        self.update_submit()

    def update_submit(self, *_):
        selected = [k for k, var in self.selected.items() if var.get()]
        ready = (self.row and selected and not self.target_busy() and all(self.selected_path(k) for k in self.kinds)
                 and (not self.use_catalog.get() or self.category.get().strip()))
        self.submit.state(["!disabled" if ready else "disabled"])

    def start_import(self):
        self.update_submit()
        if self.alignment or self.submit.instate(["disabled"]):
            return
        db = self.use_catalog.get()
        paths = {k: self.selected_path(k) for k in self.kinds}
        self.saving_paths = set(paths.values())
        models = self.models_dir if self.selected["model_3d"].get() else None
        self.pending_import = dict(
            catalog=paths.get("catalog"),
            symbol=True if db else paths.get("symbols"),
            footprint=self.selected["footprint"].get() if db else paths.get("footprints"),
            models=models, category=self.category.get().strip() if db else "",
            model_pose=self.pose if models and self.selected["footprint"].get() else None)
        self.save()

    def save(self, *, approved=None):
        self.pending_assets = {}
        self.jobs["save"] = self.pool.submit(jlc_import.transfer_selected, self.row,
                                             approved=approved, saved_assets=self.pending_assets, **self.pending_import)
        self.status.set("Seçilen dosyalar aktarılıyor…")
        self.progress.pack(side="right", padx=8)
        self.progress.start(14)
        self.target_changed()
        self.schedule()

    def back(self):
        if self.alignment:
            self.alignment.cancel()
            return False
        if self.target_busy():
            return False
        self.destroy()
        self.on_back(self.transferred)
        return True

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        self.progress.stop()
        for job in self.jobs.values():
            job.cancel()
        if self.alignment:
            self.track_reader(self.alignment.job)
        if self.download:
            self.pool.submit(release_download, self.download, (*self.jobs.values(), *self.readers))
        self.pool.shutdown(wait=False)
        super().destroy()
        # Tk variables and images must be released on the UI thread, even if
        # a later import collects the page's cyclic widget references.
        self.selected.clear()
        self.tiles.clear()
        self.status = self.use_catalog = None
