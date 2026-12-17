"""Fit, zoom and pan catalog artwork without changing its aspect ratio."""

from fractions import Fraction
from io import BytesIO
import tkinter as tk
from tkinter import ttk


class PreviewImage:
    def __init__(self, master, png):
        self.master = master
        try:
            from PIL import Image
        except ImportError:
            self.source = None
            self.native = tk.PhotoImage(master=master, data=png, format="png")
            self.size = self.native.width(), self.native.height()
        else:
            with Image.open(BytesIO(png)) as image:
                self.source = image.convert("RGBA")
            self.size = self.source.size

    def fit(self, width, height):
        return min(max(1, width) / self.size[0], max(1, height) / self.size[1])

    def scaled(self, scale):
        if self.source is not None:
            from PIL import Image, ImageTk
            size = tuple(max(1, round(s * scale)) for s in self.size)
            return ImageTk.PhotoImage(self.source.resize(size, Image.Resampling.LANCZOS), master=self.master)
        # Tk copies directly into the destination, without an intermediate zoomed bitmap.
        ratio = Fraction(scale).limit_denominator(64)
        result = tk.PhotoImage(master=self.master)
        result.tk.call(str(result), "copy", str(self.native), "-zoom", max(1, ratio.numerator),
                       "-subsample", ratio.denominator)
        return result


class PreviewViewer(tk.Toplevel):
    def __init__(self, parent, title, artwork):
        super().__init__(parent)
        self.title(title)
        self.geometry(f"{min(1150, self.winfo_screenwidth()-64)}x{min(850, self.winfo_screenheight()-96)}")
        self.artwork = artwork
        self.auto_fit = True
        self.scale = 1
        self.timer = None
        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Label(bar, text=title, font=("Segoe UI", 11, "bold")).pack(side="left")
        ttk.Button(bar, text="Sığdır", command=self.fit).pack(side="right")
        ttk.Button(bar, text="+", width=3, command=lambda: self.zoom(1.25)).pack(side="right")
        self.percent = ttk.Label(bar, width=7, anchor="center")
        self.percent.pack(side="right")
        ttk.Button(bar, text="−", width=3, command=lambda: self.zoom(.8)).pack(side="right")
        area = ttk.Frame(self)
        area.pack(fill="both", expand=True)
        area.rowconfigure(0, weight=1)
        area.columnconfigure(0, weight=1)
        self.canvas = c = tk.Canvas(area, bg="#eff5f4", highlightthickness=0, cursor="hand2")
        c.grid(row=0, column=0, sticky="nsew")
        across = ttk.Scrollbar(area, orient="horizontal", command=c.xview)
        down = ttk.Scrollbar(area, command=c.yview)
        across.grid(row=1, column=0, sticky="ew")
        down.grid(row=0, column=1, sticky="ns")
        c.configure(xscrollcommand=across.set, yscrollcommand=down.set)
        self.item = c.create_image(0, 0, anchor="nw")
        c.bind("<Configure>", self.resize)
        c.bind("<ButtonPress-1>", lambda e: c.scan_mark(e.x, e.y))
        c.bind("<B1-Motion>", lambda e: c.scan_dragto(e.x, e.y, gain=1))
        c.bind("<MouseWheel>", self.wheel)
        self.bind("<Escape>", lambda _: self.destroy())
        ttk.Label(self, text="Sürükleyerek kaydır   ·   Ctrl + tekerlek ile yakınlaştır", padding=5).pack(anchor="w")

    def wheel(self, event):
        if event.state & 4:
            self.zoom(1.25 if event.delta > 0 else .8, event.x, event.y)
        else:
            scroll = self.canvas.xview_scroll if event.state & 1 else self.canvas.yview_scroll
            scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def resize(self, _event):
        if self.timer:
            self.after_cancel(self.timer)
        self.timer = self.after(60, self.draw)

    def fit(self):
        self.auto_fit = True
        self.draw()

    def zoom(self, factor, x=None, y=None):
        c = self.canvas
        x = c.winfo_width()/2 if x is None else x
        y = c.winfo_height()/2 if y is None else y
        left, top = c.coords(self.item)
        anchor = ((c.canvasx(x)-left)/self.scale, (c.canvasy(y)-top)/self.scale, x, y)
        self.auto_fit = False
        self.scale = max(.02, min(4, self.scale * factor))
        self.draw(anchor)

    def draw(self, anchor=None):
        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None
        c = self.canvas
        w, h = c.winfo_width(), c.winfo_height()
        if self.auto_fit:
            self.scale = self.artwork.fit(w-32, h-32)
        self.photo = self.artwork.scaled(self.scale)
        iw, ih = self.photo.width(), self.photo.height()
        width, height = max(w, iw+32), max(h, ih+32)
        left, top = (width-iw)/2, (height-ih)/2
        c.coords(self.item, left, top)
        c.itemconfigure(self.item, image=self.photo)
        c.configure(scrollregion=(0, 0, width, height))
        if anchor:
            ax, ay, x, y = anchor
            c.xview_moveto((left+ax*self.scale-x)/width)
            c.yview_moveto((top+ay*self.scale-y)/height)
        self.percent.configure(text=f"%{round(100*self.scale)}")

    def destroy(self):
        if self.timer:
            self.after_cancel(self.timer)
        super().destroy()


def attach_preview(tile, png, title, model_tools=()):
    """Fit an image to its tile and open its full-size viewer on demand."""
    artwork = PreviewImage(tile.winfo_toplevel(), png)
    last_size = None
    magnification = 1
    def fit(_event=None):
        nonlocal last_size
        size = tile.winfo_width(), tile.winfo_height()
        if size == last_size:
            return
        last_size = size
        scale = artwork.fit(size[0]-14, size[1]-14) * magnification
        tile.image = artwork.scaled(scale)
        tile.configure(image=tile.image, text="")
    def open_view(_event=None):
        PreviewViewer(tile.winfo_toplevel(), title, artwork)
    def magnify(factor):
        nonlocal magnification, last_size
        magnification = max(.5, min(3, magnification * factor)) if factor else 1
        last_size = None
        fit()
    if model_tools:
        for button, command in zip(model_tools, (lambda: magnify(0), lambda: magnify(1.25),
                                                     lambda: magnify(.8), open_view)):
            button.configure(state="normal", command=command)
    tile.configure(cursor="hand2", takefocus=True)
    tile.bind("<Double-1>", open_view)
    tile.bind("<Return>", open_view)
    tile.bind("<Configure>", fit)
    fit()
    return open_view
