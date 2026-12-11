"""User-local supplier API settings, protected by Windows DPAPI."""

import ctypes
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import ttk


FIELDS = ("MOUSER_API_KEY", "DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET")


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def protected_data(data, *, decrypt=False):
    if os.name != "nt":
        raise OSError("Kalıcı API kaydı Windows gerektirir.")
    api = ctypes.WinDLL("crypt32", use_last_error=True)
    operation = api.CryptUnprotectData if decrypt else api.CryptProtectData
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    result = Blob()
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.data))


def settings_path():
    root = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Path(root) / "KiCadLibraryManager" / "supplier-api.dat"


def read_settings():
    try:
        data = settings_path().read_bytes()
    except FileNotFoundError:
        return {}
    saved = json.loads(protected_data(data, decrypt=True))
    if not isinstance(saved, dict) or any(not isinstance(saved.get(k, ""), str) for k in FIELDS):
        raise ValueError("API kaydı okunamadı.")
    return {k: saved[k] for k in FIELDS if saved.get(k)}


def write_settings(values):
    path = settings_path()
    saved = {k: values[k].strip() for k in FIELDS if values.get(k, "").strip()}
    if not saved:
        path.unlink(missing_ok=True)
        return
    data = protected_data(json.dumps(saved).encode("utf-8"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def search_credentials():
    saved = read_settings()
    return {key: saved.get(key) or os.getenv(key, "").strip() for key in FIELDS}


class ApiSettingsTab(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=18)
        ttk.Label(self, text="API Ayarları", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(self, text="Tedarikçi bilgileri bu Windows hesabındaki tüm kataloglarda kullanılır.").pack(
            anchor="w", pady=(3, 14))
        self.status = tk.StringVar(self)
        try:
            saved = read_settings()
        except (OSError, ValueError):
            saved = {}
            self.status.set("Kayıtlı API bilgileri okunamadı. Bilgileri yeniden girip kaydedin.")
        self.values = {key: tk.StringVar(self, saved.get(key, "")) for key in FIELDS}
        for name, fields in (("Mouser", ((FIELDS[0], "Search API Key"),)),
                             ("DigiKey", ((FIELDS[1], "Client ID"), (FIELDS[2], "Client Secret")))):
            card = ttk.LabelFrame(self, text=name, padding=12)
            card.pack(fill="x", pady=(0, 10))
            card.columnconfigure(1, weight=1)
            for row, (key, label) in enumerate(fields):
                ttk.Label(card, text=label, width=15).grid(row=row, column=0, sticky="w")
                ttk.Entry(card, textvariable=self.values[key], show="•").grid(
                    row=row, column=1, sticky="ew", pady=3)
        ttk.Label(self, text="LCSC anahtar gerektirmez. Boş alanlar için varsa ortam değişkenleri kullanılır.").pack(anchor="w")
        ttk.Button(self, text="Ayarları kaydet", style="Accent.TButton", command=self.save).pack(anchor="w", pady=12)
        ttk.Label(self, textvariable=self.status).pack(anchor="w")

    def save(self):
        try:
            write_settings({key: value.get() for key, value in self.values.items()})
        except OSError as error:
            self.status.set(f"API bilgileri kaydedilemedi. {error}")
            return
        self.status.set("API ayarları kaydedildi.")
