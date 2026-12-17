"""In-page editor for a footprint's first 3D model, in KiCad coordinates."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import tkinter as tk
from tkinter import ttk

from .model_pose import validate_pose
from .preview_viewer import PreviewImage


def _display(value):
    return format(Decimal(str(value)), "f").removesuffix(".0").replace(".", ",")


class ModelPoseEditor(ttk.Frame):
    def __init__(self, parent, title, initial_pose, render, on_done, *, original_pose=None):
        super().__init__(parent)
        self.original = validate_pose(original_pose if original_pose is not None else initial_pose)
        self.render, self.on_done = render, on_done
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.job = self.timer = self.poll_timer = None
        self.requested = self.shown = self.artwork = None
        self.values = [tk.StringVar(self, _display(n)) for n in validate_pose(initial_pose)]
        self.view = tk.StringVar(self, "top")
        self.steps = (tk.StringVar(self, "0,1"), tk.StringVar(self, "5"))

        head = tk.Frame(self, bg="#103c40", padx=12, pady=8)
        head.pack(fill="x")
        for key, caption in (("iso", "Açılı"), ("side", "Önden"), ("top", "Üstten")):
            tk.Radiobutton(head, text=caption, value=key, variable=self.view, indicatoron=False,
                           bg="#103c40", selectcolor="#087e74", fg="white", activebackground="#14585c",
                           activeforeground="white", relief="flat", bd=0, padx=9, pady=5,
                           font=("Segoe UI", 10)).pack(side="right", padx=1)
        tk.Label(head, text=f"3B hizalama   /   {title}", anchor="w", width=1, bg="#103c40",
                 fg="white", font=("Segoe UI", 11, "bold")).pack(side="left", fill="x", expand=True)

        bottom = ttk.Frame(self, padding=(0, 7))
        bottom.pack(side="bottom", fill="x")
        self.apply_button = ttk.Button(bottom, text="Uygula", style="Accent.TButton", command=self.apply)
        self.apply_button.pack(side="right")
        ttk.Button(bottom, text="Vazgeç", command=self.cancel).pack(side="right", padx=6)
        ttk.Button(bottom, text="İlk değerlere dön", command=self.reset).pack(side="right")
        self.note = ttk.Label(bottom, width=1, foreground="#254a53")
        self.note.pack(side="left", fill="x", expand=True)
        self.note.bind("<Configure>", lambda e: self.note.configure(wraplength=max(80, e.width - 6)))

        controls = ttk.Frame(self, padding=(12, 6, 0, 0))
        controls.pack(side="right", fill="y")
        style = ttk.Style(self)
        for base in ("TButton", "TEntry", "TCombobox"):
            style.configure("Pose." + base, padding=(5, 2))
        controls.columnconfigure(1, weight=1)
        for index, (caption, steps) in enumerate((
                ("Konum (mm)", ("0,01", "0,05", "0,1", "0,5", "1")),
                ("Dönüş (°)", ("1", "5", "15", "45", "90")))):
            start = 5 * index
            header = ttk.Frame(controls)
            header.grid(row=start, columnspan=4, sticky="ew", pady=(5, 4))
            ttk.Label(header, text=caption, font=("Segoe UI", 10, "bold")).pack(side="left")
            ttk.Combobox(header, width=5, textvariable=self.steps[index], values=steps, style="Pose.TCombobox",
                         state="readonly").pack(side="right")
            ttk.Label(header, text="Adım").pack(side="right", padx=5)
            for i, axis in enumerate("XYZ"):
                k, row = index * 3 + i, start + i + 1
                ttk.Label(controls, text=axis, width=3).grid(row=row, column=0, sticky="w")
                entry = ttk.Entry(controls, width=14, textvariable=self.values[k], justify="right", style="Pose.TEntry")
                entry.grid(row=row, column=1, sticky="ew", pady=2)
                for column, sign, step, key in ((2, "−", -1, "Down"), (3, "+", 1, "Up")):
                    ttk.Button(controls, text=sign, width=3, style="Pose.TButton",
                               command=lambda k=k, d=step: self.nudge(k, d)).grid(
                                   row=row, column=column, padx=(4, 0))
                    entry.bind("<" + key + ">", lambda _, k=k, d=step: self.nudge(k, d))
        ttk.Button(controls, text="X ve Y’yi sıfırla", command=self.zero_xy, style="Pose.TButton").grid(
            row=4, columnspan=4, sticky="ew", pady=4)
        turns = ttk.Frame(controls)
        turns.grid(row=9, columnspan=4, sticky="ew", pady=4)
        for delta in (-90, 90):
            ttk.Button(turns, text=f"Z  {delta:+d}°", width=7, style="Pose.TButton",
                       command=lambda d=delta: self.nudge(5, d, unit=1)).pack(
                           side="left", fill="x", expand=True)
        self.image = tk.Label(self, bg="white", fg="#506578", width=1, height=1,
                              text="KiCad önizlemesi hazırlanıyor…")
        self.image.pack(side="left", fill="both", expand=True, pady=(8, 0))
        self.image.bind("<Configure>", self.draw)
        for var in (*self.values, self.view):
            var.trace_add("write", self.changed)
        self.changed()

    def pose(self):
        return validate_pose([var.get() for var in self.values])

    def nudge(self, index, direction, unit=None):
        if unit is None:
            unit = self.steps[index // 3].get().replace(",", ".")
        try:
            pose = list(self.pose())
            pose[index] = Decimal(str(pose[index])) + direction * Decimal(unit)
            self.values[index].set(_display(validate_pose(pose)[index]))
        except ValueError as error:
            self.note.configure(text=str(error))
        return "break"

    def zero_xy(self):
        for var in self.values[:2]:
            var.set("0")

    def reset(self):
        for var, value in zip(self.values, self.original):
            var.set(_display(value))

    def changed(self, *_):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        try:
            self.requested = (self.pose(), self.view.get())
        except ValueError as error:
            self.requested = None
            self.note.configure(text=str(error))
            self.apply_button.state(["disabled"])
            return
        self.apply_button.state(["!disabled"])
        if self.requested == self.shown:
            self.note.configure(text="Önizleme güncel.")
            return
        self.note.configure(text="KiCad önizlemesi güncelleniyor…")
        self.timer = self.after(300, self.start_render)

    def start_render(self):
        self.timer = None
        if self.job is None and self.requested and self.requested != self.shown:
            request = self.requested
            self.job = self.pool.submit(self.render, *request)
            self.poll_timer = self.after(75, self.poll, request)

    def poll(self, request):
        if not self.job.done():
            self.poll_timer = self.after(75, self.poll, request)
            return
        job, self.job, self.poll_timer = self.job, None, None
        # Slow renders may finish several keystrokes later. Only paint the latest.
        if request != self.requested:
            if self.timer is None:
                self.start_render()
            return
        try:
            self.artwork = PreviewImage(self, job.result())
            self.draw()
            self.shown = request
            self.note.configure(text="Önizleme güncel.")
        except Exception as error:
            self.artwork = self.shown = None
            self.image.configure(image="", text="Önizleme oluşturulamadı.")
            self.note.configure(text=str(error) if isinstance(error, ValueError)
                                else "KiCad kurulumu ve 3B model yolunu kontrol edin.")

    def draw(self, _event=None):
        if self.artwork:
            scale = self.artwork.fit(self.image.winfo_width() - 8, self.image.winfo_height() - 8)
            self.image.image = self.artwork.scaled(scale)
            self.image.configure(image=self.image.image, text="")

    def apply(self):
        if self.requested:
            self.finish(self.requested[0])

    def cancel(self):
        self.finish(None)

    def finish(self, pose):
        self.destroy()
        self.on_done(pose)

    def destroy(self):
        for timer in (self.timer, self.poll_timer):
            if timer is not None:
                self.after_cancel(timer)
        self.pool.shutdown(wait=False, cancel_futures=True)
        super().destroy()
