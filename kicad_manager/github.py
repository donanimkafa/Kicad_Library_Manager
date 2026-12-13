"""KiCad Manager — github."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile

from .catalog_sync import BUNDLE, MANIFEST, apply_bundle, asset_hashes, catalog_digest, fingerprint, managed_files, read_bundle, write_bundle
from .catalog_data import registry_snapshot
from .portable import refresh_portable
from .common import content_hash
from .storage_layout import LAYOUT_MARKER, asset_root


def github_repository_url(value):
    match = re.fullmatch(
        r"(?:https://github\.com/)?([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?",
        value.strip(),
    )
    if not match or match[2] in (".", ".."):
        raise ValueError("GitHub depo adresini veya kullanıcı/depo biçimini gir.")
    return f"https://github.com/{match[1]}/{match[2]}.git"


def local_checkout(directory):
    git = shutil.which("git")
    if not git:
        raise ValueError("Git bulunamadı.")
    options = dict(capture_output=True, text=True, encoding="utf-8", check=True, timeout=5,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    root = subprocess.run([git, "-C", str(directory), "rev-parse", "--show-toplevel"], **options).stdout.strip()
    origin = subprocess.run([git, "-C", root, "remote", "get-url", "origin"], **options).stdout.strip()
    for prefix in ("git@github.com:", "ssh://git@github.com/"):
        if origin.startswith(prefix):
            origin = "https://github.com/" + origin[len(prefix):]
            break
    if not origin.startswith("https://github.com/"):
        raise ValueError("GitHub origin adresi gerekli.")
    return github_repository_url(origin), str(Path(root))


def probe_github_repository(url):
    git = shutil.which("git")
    unchecked = "\nKatalog paketi: kontrol edilemedi."
    if not git:
        return "Depo erişimi: Git bulunamadı. Git for Windows kurulumu gerekiyor." + unchecked
    try:
        result = subprocess.run(
            [git, "ls-remote", "--symref", url, "HEAD"],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
            capture_output=True, check=False, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return "Depo erişimi: bağlantı zaman aşımına uğradı." + unchecked
    except OSError:
        return "Depo erişimi: Git başlatılamadı." + unchecked
    if result.returncode:
        return "Depo erişimi: depo okunamadı. Adresi, bağlantıyı ve GitHub erişimini kontrol et." + unchecked
    if not result.stdout:
        return "Depo erişimi: okunabiliyor.\nKatalog paketi: varsayılan dal yok."
    try:
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([git, "clone", "--depth", "1", "--filter=blob:none", "--no-checkout", "--no-tags", url, folder], **git_options())
            tree = subprocess.run([git, "-C", folder, "ls-tree", "-r", "HEAD", "--", BUNDLE, "parts.sqlite"], **git_options())
            paths = {line.partition(b"\t")[2] for line in tree.stdout.splitlines() if line.startswith(b"100")}
        required = {f"{BUNDLE}/{name}".encode() for name in ("parts.sqlite", MANIFEST, LAYOUT_MARKER, ".gitattributes")}
        if required <= paths:
            package = "Paket dosyaları mevcut."
        elif any(p.startswith(BUNDLE.encode() + b"/") for p in paths):
            package = "Paket dosyaları eksik."
        elif b"parts.sqlite" in paths:
            package = "Eski SQLite aktarımı mevcut."
        else:
            package = "Bulunamadı."
    except (OSError, subprocess.SubprocessError):
        package = "Kontrol tamamlanamadı."
    return f"Depo erişimi: okunabiliyor.\nKatalog paketi: {package}"


def write_github_state(state_file, state, url, remote_hash, local_digest):
    state[url] = {"remote": remote_hash, "local": local_digest,
                  "synced_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    temporary = state_file.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(state_file)


def git_options():
    return {
        "env": {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
        "capture_output": True, "check": True, "timeout": 180,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }


def _format_github_error(phase, error):
    """Append concise subprocess or system error details to the phase message."""
    if isinstance(error, subprocess.CalledProcessError):
        raw = error.stderr or error.stdout or b""
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        detail = lines[-1] if lines else ""
    elif isinstance(error, subprocess.TimeoutExpired):
        detail = "İşlem zaman aşımına uğradı."
    else:
        detail = str(error).strip()
    return f"{phase}: {detail[:300]}" if detail else f"{phase}."


def load_github_state(path):
    if not path.exists():
        return {}
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise ValueError("Yerel GitHub eşitleme kaydı okunamadı.")
    return state


def publish_github_catalog(url, database):
    git = shutil.which("git")
    if not git:
        return "Git bulunamadı. Git for Windows kurulumu gerekiyor."
    state_file = database.parent / "github-publish.local.json"
    phase = "Yerel katalog hazırlanamadı"
    try:
        state = load_github_state(state_file)
        remembered = state.get(url)
        previous = remembered.get("remote") if isinstance(remembered, dict) else remembered
        options = git_options()
        with tempfile.TemporaryDirectory(prefix="kicad-github-") as folder:
            work = Path(folder)
            staged = work / "snapshot"
            baseline = write_bundle(database, staged, work / "backup")
            worktree = work / "repository"
            phase = "GitHub deposu alınamadı"
            subprocess.run([git, "clone", "--depth", "1", "--no-tags", url, str(worktree)], **options)
            remote = worktree / BUNDLE
            legacy = worktree / "parts.sqlite"
            staged_digest = fingerprint(staged / "parts.sqlite")
            same = False
            if remote.exists() or remote.is_symlink():
                remote_digest = fingerprint(read_bundle(remote))
                same = remote_digest == staged_digest
                if not same and remote_digest != previous:
                    return difference_status(remembered, baseline, remote_digest) + " Sürümleri karşılaştır seçeneğini kullan."
            elif legacy.exists() or legacy.is_symlink():
                phase = "Eski GitHub kataloğu doğrulanamadı"
                if legacy.is_symlink() or not legacy.is_file():
                    return f"{phase}."
                if content_hash(legacy) != previous and catalog_digest(legacy) != catalog_digest(database):
                    return "GitHub'daki eski SQLite kataloğu farklı. Üzerine yazılmadı."
            if fingerprint(database) != baseline:
                return "Yerel katalog gönderim sırasında değişti. İşlemi tekrar başlat."
            if not same:
                phase = "Katalog dalı hazırlanamadı"
                head = subprocess.run([git, "-C", str(worktree), "rev-parse", "--verify", "HEAD"],
                                      **{**options, "check": False})
                if head.returncode:
                    subprocess.run([git, "-C", str(worktree), "symbolic-ref", "HEAD", "refs/heads/main"], **options)
                if remote.is_dir():
                    shutil.rmtree(remote)
                shutil.copytree(staged, remote)
                phase = "Git commit oluşturamadı. Git kullanıcı adı ve e-posta ayarlarını kontrol et"
                subprocess.run([git, "-C", str(worktree), "add", "-f", "-A", "--", BUNDLE], **options)
                subprocess.run([git, "-C", str(worktree), "commit", "-m", "Update KiCad catalog and libraries"], **options)
                phase = "Gönderilemedi. GitHub yazma yetkisini ve uzak daldaki değişiklikleri kontrol et"
                subprocess.run([git, "-C", str(worktree), "push", "origin", "HEAD"], **options)
            phase = "Uzak katalog doğrulandı ancak yerel eşitleme bilgisi kaydedilemedi"
            write_github_state(state_file, state, url, staged_digest, baseline)
    except ValueError as error:
        return str(error)
    except (OSError, sqlite3.Error, subprocess.SubprocessError) as error:
        return _format_github_error(phase, error)
    return "GitHub kataloğu zaten güncel." if same else "Katalog ve kütüphane dosyaları GitHub'a gönderildi."


def github_account():
    gh = shutil.which("gh")
    if not gh:
        return "GitHub CLI kurulu değil.", ""
    try:
        result = subprocess.run(
            [gh, "api", "--hostname", "github.com", "user"], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=15,
            env={**os.environ, "GH_PROMPT_DISABLED": "1"},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            detail = result.stderr.casefold()
            if "gh auth login" in detail or "http 401" in detail:
                return "Etkin GitHub CLI oturumu yok. Hesabına giriş yap.", ""
            return "GitHub hesabı doğrulanamadı. Bağlantını kontrol edip yenile.", ""
        user = json.loads(result.stdout)
        login = user["login"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", login):
            raise ValueError("login")
        name = user.get("name")
        return f"Bağlı hesap · @{login}" + (f" ({name})" if name else ""), f"https://github.com/{login}"
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError):
        return "GitHub hesabı doğrulanamadı. Tekrar dene.", ""


def download_github_catalog(url, database, confirm):
    git = shutil.which("git")
    if not git:
        return "Git bulunamadı. Git for Windows kurulumu gerekiyor."
    state_file = database.parent / "github-publish.local.json"
    phase = "GitHub deposu alınamadı"
    try:
        state = load_github_state(state_file)
        remembered = state.get(url)
        with tempfile.TemporaryDirectory(prefix="catalog-download-", dir=database.parent) as folder:
            work = Path(folder)
            worktree = work / "repository"
            subprocess.run([git, "clone", "--depth", "1", "--no-tags", url, str(worktree)], **git_options())
            remote = worktree / BUNDLE
            if not remote.exists() and not remote.is_symlink():
                if (worktree / "parts.sqlite").is_file():
                    return "Depoda eski SQLite aktarımı var. Kaynak bilgisayardan güncel sürümle kataloğu yeniden gönder."
                return "GitHub deposunda katalog paketi bulunamadı."
            phase = "GitHub'daki katalog doğrulanamadı"
            incoming = read_bundle(remote)
            remote_digest = fingerprint(incoming)
            phase = "Yerel katalog kontrol edilemedi"
            local_digest = fingerprint(database)
            same = local_digest == remote_digest
            clean = isinstance(remembered, dict) and remembered.get("local") == local_digest
            if not same and clean and remembered.get("remote") == remote_digest:
                write_github_state(state_file, state, url, remote_digest, local_digest)
                return "GitHub kataloğunda yeni değişiklik yok."
            if not same:
                with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
                    empty = not connection.execute("SELECT EXISTS(SELECT 1 FROM resistors) OR EXISTS(SELECT 1 FROM categories)").fetchone()[0]
                empty = empty and not any(managed_files(asset_root(database.parent)))
                if not empty and not clean:
                    return difference_status(remembered, local_digest, remote_digest) + " Yerel katalog korundu. Sürümleri karşılaştır seçeneğini kullan."
                current = asset_hashes(asset_root(database.parent))
                received = asset_hashes(asset_root(incoming.parent))
                changes = ["Katalog dosyası · " + database.name]
                for name in sorted(current.keys() | received.keys()):
                    if current.get(name) != received.get(name):
                        action = "Eklenecek" if name not in current else "Silinecek" if name not in received else "Güncellenecek"
                        changes.append(f"{action} · {name}")
                if not confirm(url, database, changes):
                    return "İndirme iptal edildi. Yerel katalog korundu."
                phase = "Yerel katalog değiştirilemedi. KiCad açıksa kapatıp tekrar dene"
                local_digest = apply_bundle(incoming, database, local_digest, work)
            phase = "Katalog güncel ancak eşitleme bilgisi kaydedilemedi"
            write_github_state(state_file, state, url, remote_digest, local_digest)
    except ValueError as error:
        return str(error)
    except (OSError, sqlite3.Error, subprocess.SubprocessError) as error:
        return _format_github_error(phase, error)
    if same:
        return "Yerel katalog zaten güncel."
    linked = refresh_portable(database, normalize=False)
    return "Katalog ve kütüphane dosyaları GitHub'dan güncellendi." + (linked or " • KiCad için Bu PC’ye global bağla komutunu kullan.")


def difference_status(remembered, local, remote):
    if not isinstance(remembered, dict) or not all(remembered.get(k) for k in ("local", "remote")):
        return "Kataloglar farklı. Ortak eşitleme kaydı yok."
    local_changed = remembered["local"] != local
    remote_changed = remembered["remote"] != remote
    if local_changed and remote_changed:
        return "Son eşitlemeden beri hem yerel katalog hem GitHub değişti."
    if local_changed:
        return "Son eşitlemeden beri yalnızca yerel katalog değişti."
    if remote_changed:
        return "Son eşitlemeden beri yalnızca GitHub değişti."
    return "Son eşitlemeden beri iki sürüm de güncel."


@dataclass
class Comparison:
    summary: str
    lines: list


def compare_catalogs(url, database, destination):
    if destination.resolve().is_relative_to(database.parent.resolve()):
        raise ValueError("Karşılaştırma kopyası için aktif katalog dışında bir klasör seç.")
    with tempfile.TemporaryDirectory() as temp:
        worktree = Path(temp) / "repository"
        subprocess.run(["git", "clone", "--depth", "1", "--no-tags", url, str(worktree)], **git_options())
        remote = worktree / BUNDLE
        incoming = read_bundle(remote)
        local_hash, remote_hash = fingerprint(database), fingerprint(incoming)
        remembered = load_github_state(database.parent / "github-publish.local.json").get(url)
        summary = "Kataloglar aynı." if local_hash == remote_hash else difference_status(remembered, local_hash, remote_hash)
        left, right = registry_snapshot(database), registry_snapshot(incoming)
        lines = []
        for label, a, b in (("Parça", left.parts, right.parts), ("Kategori", dict.fromkeys(left.cats), dict.fromkeys(right.cats)),
                            ("Kütüphane", left.libs, right.libs), ("Kaynak", left.src, right.src),
                            ("Dosya", asset_hashes(asset_root(database.parent)), asset_hashes(remote))):
            for key in sorted(a.keys() | b.keys()):
                if key not in a:
                    lines.append(f"Yalnız GitHub · {label} · {key}")
                elif key not in b:
                    lines.append(f"Yalnız yerel · {label} · {key}")
                elif a[key] != b[key]:
                    lines.append(f"Farklı · {label} · {key}")
                    if label == "Parça":
                        for field in sorted(a[key].keys() | b[key].keys()):
                            if a[key].get(field) != b[key].get(field):
                                lines.append(f"    {field} · Yerel: {a[key].get(field)} · GitHub: {b[key].get(field)}")
        if fingerprint(database) != local_hash:
            raise ValueError("Yerel katalog karşılaştırma sırasında değişti. Tekrar dene.")
        copy = Path(tempfile.mkdtemp(prefix="github-katalog-", dir=destination))
        try:
            shutil.copytree(remote, copy, dirs_exist_ok=True)
        except OSError:
            shutil.rmtree(copy)
            raise
    return Comparison(f"{summary}\nDepo: {url}\nYerel: {database}\nGitHub kopyası: {copy}",
                      lines or ["Parça, kategori, kütüphane, kaynak ve dosya içeriklerinde fark bulunmadı."])


def github_checkout(command, repository, directory):
    gh = shutil.which("gh")
    if not gh:
        raise ValueError("GitHub CLI bulunamadı. GitHub CLI kurup uygulamayı yeniden aç.")
    options = dict(capture_output=True, text=True, encoding="utf-8", errors="replace",
                   timeout=60, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if command == "create":
        login = subprocess.run([gh, "api", "user", "--jq", ".login"], **options).stdout.strip()
        repository = github_repository_url(f"{login}/{repository}")
        if directory.exists():
            raise ValueError("Bu isimde yerel klasör zaten var. Başka bir klasör seç.")
        subprocess.run([gh, "repo", "create", repository.removeprefix("https://github.com/").removesuffix(".git"),
                        "--private"], **options)
    try:
        subprocess.run([gh, "repo", "clone", repository.removeprefix("https://github.com/").removesuffix(".git"),
                        str(directory)], **options)
    except (OSError, subprocess.SubprocessError):
        if command == "create":
            return f"Özel depo oluşturuldu. Klonlama başarısız. Bu adresle tekrar klonla: {repository}", repository, None
        raise
    return "Depo yerel klasöre klonlandı.", repository, directory
