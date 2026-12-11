"""Scrollable product sheet for supplier search results."""

import tkinter as tk
from tkinter import ttk


class ProductDetail(tk.Frame):
    def __init__(self, parent, open_product):
        super().__init__(parent, bg="white", highlightbackground="#d7e3df", highlightthickness=1)
        self.open_product = open_product
        self.canvas = tk.Canvas(self, bg="white", width=340, height=1, highlightthickness=0)
        self.scroll = ttk.Scrollbar(self, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll_position)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.sheet = tk.Frame(self.canvas, bg="white")
        self.window = self.canvas.create_window(0, 0, anchor="nw", window=self.sheet)
        self.canvas.bind("<Configure>", self.resize)
        self.sheet.bind("<Configure>", lambda _: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.wrap_labels = []
        self.show(None, "")

    def resize(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        for widget, fraction, margin in self.wrap_labels:
            widget.configure(wraplength=max(45, int(event.width * fraction) - margin))

    def scroll_position(self, first, last):
        self.scroll.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scroll.pack_forget()
        elif not self.scroll.winfo_manager():
            self.scroll.pack(side="right", fill="y", before=self.canvas)

    def wheel(self, event):
        self.canvas.yview_scroll(-int(event.delta / 120), "units")
        return "break"

    def text(self, parent, value, size=10, *, bold=False, color="#183537", wrap=None):
        widget = tk.Label(parent, text=value, font=("Segoe UI", size, "bold" if bold else "normal"),
                          bg=parent["bg"], fg=color, anchor="w", justify="left", bd=0)
        if wrap:
            fraction, margin = wrap
            self.wrap_labels.append((widget, fraction, margin))
            widget.configure(wraplength=max(45, int(self.canvas.winfo_width() * fraction) - margin))
        return widget

    def show(self, product, source):
        self.wrap_labels.clear()
        for child in self.sheet.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)
        if not product:
            self.text(self.sheet, "Parça ayrıntıları", 16, bold=True).pack(anchor="w", padx=18, pady=(18, 5))
            self.text(self.sheet, "Listeden bir ürün seçin.", color="#536c70").pack(anchor="w", padx=18)
            return
        header = tk.Frame(self.sheet, bg="#123e42", padx=16, pady=12)
        header.pack(fill="x")
        self.text(header, source.split(" (")[0], 10, bold=True, color="#97e0c9").pack(anchor="w")
        self.text(header, product.mpn or product.code, 17, bold=True, color="white",
                  wrap=(1, 38)).pack(fill="x", pady=(2, 0))
        if product.code and product.mpn:
            self.text(header, f"Tedarikçi kodu  ·  {product.code}", color="#c9e4de",
                      wrap=(1, 38)).pack(fill="x", pady=(3, 0))
        hero = tk.Frame(self.sheet, bg="#f2f6f4", pady=10)
        hero.pack(fill="x")
        self.photo = self.text(hero, "Ürün görseli yükleniyor…", color="#536c70", wrap=(1, 36))
        self.photo.pack()
        body = tk.Frame(self.sheet, bg="white", padx=14, pady=12)
        body.pack(fill="x")
        specs = {k: v for k, v in product.details.items() if k and v is not None and v != ""}
        stock = product.stock
        if isinstance(stock, int) or (isinstance(stock, str) and stock.isdecimal()):
            stock = f"{int(stock):,}".replace(",", ".")
        metrics = [("Stok", stock)]
        package = next((k for k in specs if k.lower().replace(" ", "") in
                        ("kılıf", "package", "package/case", "supplierdevicepackage")), None)
        if package:
            metrics.append(("Kılıf", specs.pop(package)))
        if "Birim fiyat (USD)" in specs:
            price = str(specs.pop("Birim fiyat (USD)")).replace(".", ",")
            metrics.append(("Birim fiyat", f"{price} USD"))
        metrics = [(k, v) for k, v in metrics if v is not None and v != ""]
        cards = tk.Frame(body, bg="white")
        cards.pack(fill="x")
        for col, (key, value) in enumerate(metrics):
            cards.columnconfigure(col, weight=1, uniform="metric")
            box = tk.Frame(cards, bg="#eaf4ef" if key == "Stok" else "#f1f4f6", padx=7, pady=6)
            box.grid(row=0, column=col, sticky="nsew", padx=(0, 3))
            self.text(box, key, 9, color="#50676c").pack(anchor="w")
            self.text(box, value, 11, bold=True, wrap=(1/len(metrics), 29)).pack(fill="x")
        if product.description:
            self.text(body, "Açıklama", 11, bold=True).pack(anchor="w", pady=(13, 3))
            self.text(body, product.description, color="#3f555b", wrap=(1, 34)).pack(fill="x")
        if product.product_url.startswith("https://"):
            tk.Button(body, text="Ürün sayfasını aç  ↗", command=self.open_product, font=("Segoe UI", 10, "bold"),
                      fg="#087e74", bg="white", activebackground="#eaf4ef", relief="flat", bd=0,
                      cursor="hand2", padx=0).pack(anchor="w", pady=(8, 0))
        if specs:
            self.text(body, "Teknik bilgiler", 11, bold=True).pack(anchor="w", pady=(12, 4))
            for key, value in specs.items():
                tk.Frame(body, height=1, bg="#e4ebe8").pack(fill="x")
                row = tk.Frame(body, bg="white", pady=4)
                row.pack(fill="x")
                row.columnconfigure(0, weight=2, uniform="spec")
                row.columnconfigure(1, weight=3, uniform="spec")
                self.text(row, key, 9, color="#51696c", wrap=(.4, 19)).grid(row=0, column=0, sticky="nw")
                self.text(row, value, wrap=(.6, 23)).grid(row=0, column=1, sticky="nw")
        stack = [self.sheet, self.canvas]
        while stack:
            widget = stack.pop()
            widget.bind("<MouseWheel>", self.wheel)
            stack.extend(widget.winfo_children())
