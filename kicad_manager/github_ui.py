"""KiCad Manager — github ui."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk
import json
import re
import shutil
import subprocess
import tkinter as tk
import webbrowser

from .github import (
    download_github_catalog,
    github_checkout,
    github_repository_url,
    probe_github_repository,
    publish_github_catalog,
)


class GitHubTab(ttk.Frame):
    def __init__(self, parent, settings, on_complete):
        super().__init__(parent, padding=16)
        self.settings = settings
        self.on_complete = on_complete
        self.repository = tk.StringVar()
        self.checkout_path = tk.StringVar()
        self.status = tk.StringVar(value="Henüz depo adresi kaydedilmedi.")
        self.timer = None
        self.worker = None
        self.columnconfigure(1, weight=1)
        ttk.Label(self, text="Katalog deposu").grid(row=0, column=0, sticky="w")
        ttk.Entry(self, textvariable=self.repository).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(self, text="Adresi kaydet", command=self.save).grid(row=0, column=2, padx=4)
        self.test_button = ttk.Button(self, text="Bağlantıyı test et", command=self.test)
        self.test_button.grid(row=0, column=3)
        self.publish_button = ttk.Button(self, text="Kataloğu gönder", command=self.publish)
        self.publish_button.grid(row=3, column=0, sticky="w", pady=(12, 0))
        self.download_button = ttk.Button(self, text="Güncellemeleri al", command=self.download)
        self.download_button.grid(row=3, column=2, sticky="w", pady=(12, 0))
        ttk.Button(self, text="GitHub'da aç", command=self.open_repository).grid(
            row=3, column=1, sticky="w", padx=8, pady=(12, 0)
        )
        ttk.Label(self,text='SQLite kataloğu ile yönetilen semboller, footprintler ve 3B modeller birlikte aktarılır.',wraplength=800).grid(row=5,column=0,columnspan=4,sticky='w',pady=10)
        setup = ttk.LabelFrame(self, text="GitHub kurulumu", padding=12)
        setup.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(16, 0))
        setup.columnconfigure(1, weight=1)
        ttk.Button(setup, text="GitHub hesabına bağlan", command=self.login).grid(row=0, column=0, sticky="w")
        self.create_button = ttk.Button(setup, text="Özel depo oluştur ve klonla",
                                        command=lambda: self.configure_checkout("create"))
        self.create_button.grid(row=1, column=0, sticky="w", pady=8)
        self.clone_button = ttk.Button(setup, text="Mevcut depoyu klonla",
                                       command=lambda: self.configure_checkout("clone"))
        self.clone_button.grid(row=1, column=1, sticky="w", padx=8)
        ttk.Label(setup, text="Yerel Git klasörü").grid(row=2, column=0, sticky="w")
        ttk.Entry(setup, textvariable=self.checkout_path, state="readonly").grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Button(setup, text="Klasör seç", command=lambda: self.configure_checkout("bind")).grid(row=2, column=2)
        ttk.Label(self, text="https://github.com/kullanici/depo.git veya kullanici/depo").grid(
            row=1, column=1, sticky="w", padx=8, pady=(4, 10)
        )
        ttk.Label(self, textvariable=self.status, wraplength=580).grid(
            row=2, column=0, columnspan=4, sticky="w"
        )
        if settings.exists():
            try:
                saved = json.loads(settings.read_text(encoding="utf-8"))
                self.repository.set(github_repository_url(saved["repository"]))
                self.checkout_path.set(saved.get("checkout", ""))
                self.status.set("GitHub adresi kayıtlı.")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                self.status.set("Kayıtlı adres okunamadı. Adresi tekrar gir.")

    def save(self):
        try:
            url = github_repository_url(self.repository.get())
            temporary = self.settings.with_suffix(".tmp")
            temporary.write_text(json.dumps({"repository": url, "checkout": self.checkout_path.get()}, indent=2), encoding="utf-8")
            temporary.replace(self.settings)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return
        self.repository.set(url)
        self.status.set("GitHub adresi kaydedildi.")

    def login(self):
        gh = shutil.which("gh")
        if not gh:
            self.status.set("GitHub CLI bulunamadı. PowerShell: winget install --id GitHub.cli -e")
            return
        try:
            subprocess.Popen([gh, "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web"],
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except OSError:
            self.status.set("GitHub CLI oturumu başlatılamadı.")
            return
        self.status.set("Açılan GitHub CLI penceresindeki kodla tarayıcıda girişi tamamla.")

    def configure_checkout(self, action):
        if self.worker is not None:
            return
        if action == "bind":
            chosen = filedialog.askdirectory(parent=self, title="Yerel Git deposunu seç")
            if not chosen:
                return
            git = shutil.which("git")
            try:
                if not git:
                    raise ValueError
                options = dict(capture_output=True, text=True, check=True, timeout=5,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                root = subprocess.run([git, "-C", chosen, "rev-parse", "--show-toplevel"], **options).stdout.strip()
                origin = subprocess.run([git, "-C", root, "remote", "get-url", "origin"], **options).stdout.strip()
                url = github_repository_url(origin)
            except (OSError, ValueError, subprocess.SubprocessError):
                self.status.set("GitHub HTTPS origin adresi olan bir yerel Git klasörü seç.")
                return
            self.repository.set(url)
            self.checkout_path.set(str(Path(root)))
            self.save()
            return
        if action == "create":
            repository = simpledialog.askstring("Özel depo oluştur", "Yeni depo adı", parent=self)
            if repository is None:
                return
            repository = repository.strip()
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}", repository):
                self.status.set("Geçerli bir depo adı gir.")
                return
            name = repository
        else:
            try:
                repository = github_repository_url(self.repository.get())
            except ValueError as error:
                self.status.set(str(error))
                return
            name = repository.rsplit("/", 1)[1].removesuffix(".git")
        parent = filedialog.askdirectory(parent=self, title="Yeni Git klasörünün üst klasörünü seç")
        if not parent:
            return
        directory = Path(parent) / name
        if directory.exists():
            self.status.set("Klasör zaten var. Mevcut klon için Klasör seç'i kullan.")
            return
        if action == "create" and not messagebox.askyesno(
            "Özel depo oluştur", f"Bağlı GitHub hesabında özel {name} deposu oluşturulsun mu?",
            default=messagebox.NO, parent=self,
        ):
            return
        self.start_operation(github_checkout, "GitHub deposu hazırlanıyor…", action, repository, directory)

    def test(self):
        self.run_operation(probe_github_repository, "Depoya erişim kontrol ediliyor…")

    def publish(self):
        try:
            url = github_repository_url(self.repository.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        if messagebox.askyesno(
            "Kataloğu gönder",
            f"Katalog ve yönetilen kütüphane dosyaları bu GitHub deposuna gönderilsin mi?\n{url}",
            default=messagebox.NO, parent=self,
        ):
            self.run_operation(publish_github_catalog, "Katalog gönderiliyor…",
                               self.settings.parent / "parts.sqlite")

    def open_repository(self):
        try:
            url = github_repository_url(self.repository.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        webbrowser.open(url.removesuffix(".git"))

    def download(self):
        self.run_operation(download_github_catalog, "GitHub güncellemeleri kontrol ediliyor…",
                           self.settings.parent / "parts.sqlite")

    def run_operation(self, operation, status, *args):
        try:
            url = github_repository_url(self.repository.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        self.start_operation(operation, status, url, *args)

    def start_operation(self, operation, status, *args):
        self.test_button.configure(state="disabled")
        self.publish_button.configure(state="disabled")
        self.download_button.configure(state="disabled")
        self.create_button.configure(state="disabled")
        self.clone_button.configure(state="disabled")
        for tab in self.master.tabs():
            if tab != str(self):
                self.master.tab(tab, state="disabled")
        self.status.set(status)
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.job = self.worker.submit(operation, *args)
        self.poll()

    def poll(self):
        self.timer = None
        if not self.job.done():
            self.timer = self.after(100, self.poll)
            return
        try:
            result = self.job.result()
            if isinstance(result, tuple):
                result, repository, checkout = result
                self.repository.set(repository)
                self.checkout_path.set(str(checkout) if checkout else "")
                self.save()
            self.status.set(result)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self.status.set(str(error) if isinstance(error, ValueError) else
                            "GitHub işlemi tamamlanamadı. CLI oturumunu, depo adını ve bağlantıyı kontrol et.")
        self.worker.shutdown(wait=False)
        self.worker = None
        self.test_button.configure(state="normal")
        self.publish_button.configure(state="normal")
        self.download_button.configure(state="normal")
        self.create_button.configure(state="normal")
        self.clone_button.configure(state="normal")
        for tab in self.master.tabs():
            self.master.tab(tab, state="normal")
        self.on_complete()

    def destroy(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
        if self.worker is not None:
            self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()
