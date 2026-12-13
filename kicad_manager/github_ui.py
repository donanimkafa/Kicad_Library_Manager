"""KiCad Manager — github ui."""

from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime
from queue import Empty, Queue
from threading import Event
from pathlib import Path
from tkinter import filedialog
from tkinter import messagebox
from tkinter import simpledialog
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText
import json
import re
import shutil
import subprocess
import tkinter as tk
import webbrowser

from .github import (
    Comparison,
    compare_catalogs,
    download_github_catalog,
    github_account,
    github_checkout,
    github_repository_url,
    local_checkout,
    load_github_state,
    probe_github_repository,
    publish_github_catalog,
)


class DownloadPreview(simpledialog.Dialog):
    def __init__(self, parent, catalog, url, database, changes):
        self.summary = f"Aktif katalog: {catalog}\nYerel dosya: {database}\nKaynak depo: {url}"
        self.changes = changes
        super().__init__(parent, "Katalog güncellemesini incele")

    def body(self, parent):
        ttk.Label(parent, text=self.summary, wraplength=660).pack(anchor="w")
        listing = ScrolledText(parent, width=75, height=12, wrap="word")
        listing.insert("1.0", "\n".join(self.changes))
        listing.configure(state="disabled")
        listing.pack(fill="both", expand=True, pady=8)

    def buttonbox(self):
        bar = ttk.Frame(self)
        bar.pack(pady=6)
        cancel = ttk.Button(bar, text="Vazgeç", command=self.cancel)
        cancel.pack(side="left", padx=4)
        ttk.Button(bar, text="Güncellemeyi uygula", command=self.ok).pack(side="left")
        self.bind("<Escape>", self.cancel)
        cancel.focus_set()

    def apply(self):
        self.result = True


class ComparisonDialog(DownloadPreview):
    def __init__(self, parent, comparison):
        self.summary = comparison.summary
        self.changes = comparison.lines
        simpledialog.Dialog.__init__(self, parent, "Katalog sürümlerini karşılaştır")

    def buttonbox(self):
        ttk.Button(self, text="Kapat", command=self.cancel).pack(pady=6)
        self.bind("<Escape>", self.cancel)


class GitHubTab(ttk.Frame):
    def __init__(self, parent, settings, on_complete, catalog_name=None):
        super().__init__(parent, padding=16)
        self.settings = settings
        self.on_complete = on_complete
        self.repository = tk.StringVar()
        self.checkout_path = tk.StringVar()
        self.checkout_origin = self.checkout_directory = ""
        self.repository.trace_add("write", self.update_checkout_display)
        self.status = tk.StringVar(value="Henüz depo adresi kaydedilmedi.")
        self.last_sync = tk.StringVar(value="Son başarılı eşitleme: depo seçilmedi.")
        self.timer = None
        self.worker = None
        self.catalog_name = catalog_name or settings.parent.name
        self.confirmations = Queue()
        self.closed = Event()
        self.account_worker = ThreadPoolExecutor(max_workers=1)
        self.account_job = self.login_process = self.account_timer = None
        self.profile_url = ""
        self.columnconfigure(1, weight=1)
        ttk.Label(self, text="Katalog deposu").grid(row=0, column=0, sticky="w")
        ttk.Entry(self, textvariable=self.repository).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(self, text="Adresi kaydet", command=self.save).grid(row=0, column=2, padx=4)
        self.test_button = ttk.Button(self, text="Depo ve paketi kontrol et", command=self.test)
        self.test_button.grid(row=0, column=3)
        sync = ttk.Frame(self)
        sync.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(12, 0))
        self.download_button = ttk.Button(sync, text="Güncellemeleri al", command=self.download)
        self.download_button.pack(side="left")
        self.publish_button = ttk.Button(sync, text="Kataloğu gönder", command=self.publish)
        self.publish_button.pack(side="left", padx=8)
        ttk.Button(sync, text="GitHub'da aç", command=self.open_repository).pack(side="left")
        self.compare_button = ttk.Button(sync, text="Sürümleri karşılaştır", command=self.compare)
        self.compare_button.pack(side="left", padx=8)
        ttk.Label(self, textvariable=self.last_sync).grid(row=7, column=0, columnspan=4, sticky="w", pady=6)
        ttk.Label(self,text='SQLite kataloğu ile yönetilen semboller, footprintler ve 3B modeller birlikte aktarılır.',wraplength=800).grid(row=5,column=0,columnspan=4,sticky='w',pady=10)
        setup = ttk.LabelFrame(self, text="GitHub hesabı", padding=12)
        setup.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(16, 0))
        setup.columnconfigure(1, weight=1)
        self.login_button = ttk.Button(setup, text="GitHub hesabına bağlan", command=self.login)
        self.login_button.grid(row=0, column=0, sticky="w")
        account = ttk.Frame(setup)
        account.grid(row=0, column=1, columnspan=2, sticky="w", padx=8)
        self.account_status = tk.StringVar(value="GitHub hesabı kontrol ediliyor…")
        ttk.Label(account, textvariable=self.account_status, wraplength=350).pack(anchor="w")
        actions = ttk.Frame(account)
        actions.pack(anchor="w")
        self.profile = ttk.Button(actions, text="Profili aç", state="disabled",
                                  command=lambda: webbrowser.open(self.profile_url))
        self.profile.pack(side="left")
        self.refresh_account_button = ttk.Button(actions, text="Hesabı yenile", command=self.refresh_account)
        self.refresh_account_button.pack(side="left", padx=4)
        self.bind("<Map>", lambda _: self.refresh_account())
        clones = ttk.LabelFrame(self, text="Yerel klon (isteğe bağlı)", padding=12)
        clones.grid(row=6, column=0, columnspan=4, sticky="ew")
        clones.columnconfigure(1, weight=1)
        ttk.Label(clones, text="Katalog eşitlemesi depo adresini kullanır. Yerel klon, Git ile ayrıca çalışmak içindir.",
                  wraplength=700).grid(row=0, column=0, columnspan=3, sticky="w")
        self.create_button = ttk.Button(clones, text="Özel depo oluştur ve klonla",
                                        command=lambda: self.configure_checkout("create"))
        self.create_button.grid(row=1, column=0, sticky="w", pady=8)
        self.clone_button = ttk.Button(clones, text="Mevcut depoyu klonla",
                                       command=lambda: self.configure_checkout("clone"))
        self.clone_button.grid(row=1, column=1, sticky="w", padx=8)
        ttk.Label(clones, text="Klon klasörü").grid(row=2, column=0, sticky="w")
        ttk.Entry(clones, textvariable=self.checkout_path, state="readonly").grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Button(clones, text="Klasör seç", command=lambda: self.configure_checkout("bind")).grid(row=2, column=2)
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
                self.verify_checkout(saved.get("checkout", ""))
                self.status.set("GitHub adresi kayıtlı.")
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                self.status.set("Kayıtlı adres okunamadı. Adresi tekrar gir.")

    def update_checkout_display(self, *_):
        try:
            url = github_repository_url(self.repository.get())
        except ValueError:
            url = ""
        self.checkout_path.set(self.checkout_directory if url.casefold() == self.checkout_origin.casefold() else "")
        self.update_last_sync(url)

    def update_last_sync(self, url):
        text = "depo seçilmedi."
        if url:
            try:
                entry = load_github_state(self.settings.parent / "github-publish.local.json").get(url)
                if isinstance(entry, dict) and entry.get("synced_at"):
                    text = datetime.fromisoformat(entry["synced_at"]).astimezone().strftime("%d.%m.%Y %H:%M:%S")
                else:
                    text = "geçmiş kaydın tarihi bilinmiyor." if entry else "henüz kayıt yok."
            except (OSError, ValueError, TypeError):
                text = "kayıt okunamadı."
        self.last_sync.set("Son başarılı eşitleme: " + text)

    def verify_checkout(self, directory):
        self.checkout_origin = self.checkout_directory = ""
        if directory:
            try:
                self.checkout_origin, self.checkout_directory = local_checkout(directory)
            except (OSError, ValueError, TypeError, subprocess.SubprocessError):
                pass
        self.update_checkout_display()

    def save(self):
        try:
            url = github_repository_url(self.repository.get())
            self.verify_checkout(self.checkout_directory)
            temporary = self.settings.with_suffix(".tmp")
            temporary.write_text(json.dumps({"repository": url, "checkout": self.checkout_path.get()}, indent=2), encoding="utf-8")
            temporary.replace(self.settings)
        except (OSError, ValueError) as error:
            self.status.set(str(error))
            return False
        self.repository.set(url)
        self.status.set("GitHub adresi kaydedildi.")
        return True

    def login(self):
        gh = shutil.which("gh")
        if not gh:
            self.status.set("GitHub CLI bulunamadı. PowerShell: winget install --id GitHub.cli -e")
            return
        try:
            self.login_process = subprocess.Popen([gh, "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web"],
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except OSError:
            self.status.set("GitHub CLI oturumu başlatılamadı.")
            return
        self.status.set("Açılan GitHub CLI penceresindeki kodla tarayıcıda girişi tamamla.")
        self.account_status.set("GitHub girişi bekleniyor…")
        self.login_button.configure(state="disabled")
        self.refresh_account_button.configure(state="disabled")
        self.profile.configure(state="disabled")
        self.account_timer = self.after(300, self.poll_account)

    def refresh_account(self):
        if self.account_job is not None or self.login_process is not None:
            return
        self.account_status.set("GitHub hesabı kontrol ediliyor…")
        for button in (self.profile, self.login_button, self.refresh_account_button):
            button.configure(state="disabled")
        self.account_job = self.account_worker.submit(github_account)
        self.account_timer = self.after(100, self.poll_account)

    def poll_account(self):
        self.account_timer = None
        if self.login_process is not None:
            if self.login_process.poll() is None:
                self.account_timer = self.after(300, self.poll_account)
                return
            self.status.set("Giriş penceresi kapandı. Hesap kontrol ediliyor.")
            self.login_process = None
            self.refresh_account()
            return
        if not self.account_job.done():
            self.account_timer = self.after(100, self.poll_account)
            return
        message, self.profile_url = self.account_job.result()
        self.account_job = None
        self.account_status.set(message)
        self.login_button.configure(state="normal", text="Hesabı değiştir" if self.profile_url else "GitHub hesabına bağlan")
        self.refresh_account_button.configure(state="normal")
        self.profile.configure(state="normal" if self.profile_url else "disabled")

    def configure_checkout(self, action):
        if self.worker is not None:
            return
        if action == "bind":
            chosen = filedialog.askdirectory(parent=self, title="Yerel Git deposunu seç")
            if not chosen:
                return
            try:
                url, root = local_checkout(chosen)
            except (OSError, ValueError, subprocess.SubprocessError):
                self.status.set("GitHub origin adresi olan bir yerel Git klasörü seç.")
                return
            self.repository.set(url)
            self.checkout_directory = root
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

    def compare(self):
        destination = filedialog.askdirectory(parent=self, title="GitHub karşılaştırma kopyası için üst klasör seç")
        if destination:
            self.run_operation(compare_catalogs, "Katalog sürümleri karşılaştırılıyor…",
                               self.settings.parent / "parts.sqlite", Path(destination))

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
                           self.settings.parent / "parts.sqlite", self.request_confirmation)

    def request_confirmation(self, url, database, changes):
        answer = Future()
        self.confirmations.put((url, database, changes, answer))
        while not self.closed.is_set():
            try:
                return answer.result(timeout=0.25)
            except FutureTimeout:
                continue
        return False

    def run_operation(self, operation, status, *args):
        try:
            url = github_repository_url(self.repository.get())
        except ValueError as error:
            self.status.set(str(error))
            return
        self.start_operation(operation, status, url, *args)

    def set_operation_buttons(self, state):
        for button in (self.test_button, self.publish_button, self.download_button,
                       self.create_button, self.clone_button, self.compare_button):
            button.configure(state=state)

    def start_operation(self, operation, status, *args):
        if self.worker is not None:
            return
        self.worker = ThreadPoolExecutor(max_workers=1)
        try:
            self.job = self.worker.submit(operation, *args)
        except RuntimeError as error:
            self.worker.shutdown(wait=False)
            self.worker = None
            self.status.set(f"GitHub işlemi başlatılamadı: {error}")
            return
        self.set_operation_buttons("disabled")
        self.status.set(status)
        self.poll()

    def poll(self):
        self.timer = None
        if not self.job.done():
            try:
                url, database, changes, answer = self.confirmations.get_nowait()
            except Empty:
                pass
            else:
                try:
                    dialog = DownloadPreview(self, self.catalog_name, url, database, changes)
                    answer.set_result(bool(dialog.result))
                except tk.TclError:
                    answer.set_result(False)
                if self.closed.is_set():
                    return
            self.timer = self.after(100, self.poll)
            return
        try:
            result = self.job.result()
            if isinstance(result, Comparison):
                self.status.set(result.summary)
                ComparisonDialog(self, result)
            elif isinstance(result, tuple):
                result, repository, checkout = result
                self.repository.set(repository)
                self.checkout_directory = str(checkout) if checkout else ""
                if self.save():
                    self.status.set(result + " Depo ayarları kaydedildi.")
                else:
                    self.status.set(f"{result} Ayarlar kaydedilemedi: {self.status.get()}\nAdresi kaydet ile yeniden dene.")
            else:
                self.status.set(result)
            self.update_checkout_display()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            self.status.set(str(error) if isinstance(error, ValueError) else
                            "GitHub işlemi tamamlanamadı. CLI oturumunu, depo adını ve bağlantıyı kontrol et.")
        except Exception as error:
            self.status.set(f"GitHub işlemi sırasında beklenmeyen hata: {error}")
        finally:
            self.worker.shutdown(wait=False)
            self.worker = None
            self.set_operation_buttons("normal")
        self.on_complete()

    def destroy(self):
        self.closed.set()
        if self.account_timer is not None:
            self.after_cancel(self.account_timer)
        self.account_worker.shutdown(wait=False, cancel_futures=True)
        if self.timer is not None:
            self.after_cancel(self.timer)
        if self.worker is not None:
            self.worker.shutdown(wait=False, cancel_futures=True)
        super().destroy()
