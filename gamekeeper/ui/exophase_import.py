"""Import an achievement or trophy list from an Exophase page opened in a small built-in browser.

Exophase lists Android achievements and PlayStation trophies (PS5, PS4, PS3,
Vita...). You find the game's page yourself, as in any browser; "Import this page"
then reads what's shown on it: name, description, the % of Exophase players who
have it, the icon and, for trophies, the grade (platinum, gold, silver, bronze).
Icons are saved through the same browser, like "Save image as".
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from urllib.parse import quote_plus

from PySide6.QtCore import QUrl, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout

from ..storage import DATA_DIR
from . import style

BROWSER_DIR = DATA_DIR / "browser"
ICON_CACHE = DATA_DIR / "cache" / "exophase"
LOG_FILE = DATA_DIR / "logs" / "browser.log"

# Sony's trophy point values, used for the grade when a page shows points but no grade
POINTS_GRADE = {"15": "bronze", "30": "silver", "90": "gold", "180": "platinum", "300": "platinum"}


def _log(msg: str):
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


# Reads an Exophase achievements / trophies page. Each one is an <li class="award"> with
# data-average (% of players) and data-points; its icon <img> holds "<strong>Name</strong>
# <p>Description</p>" in data-tippy-content (parsed with DOMParser, so nothing in it is loaded
# or run). For trophies, the grade is looked for in the row's classes, data attributes and its
# images' alt / title / class / file names - never in the visible text, where a trophy's name
# or description could say "gold".
READ_PAGE = r"""
(() => {
  const WANT_GRADE = __WANT_GRADE__;
  const parser = new DOMParser();
  const text = el => el ? el.textContent.replace(/\s+/g, ' ').trim() : '';
  const GRADE = /(?:^|[^a-z])(platinum|gold|silver|bronze)(?:[^a-z]|$)/;
  const gradeOf = li => {
    const bits = [li.className];
    for (const a of li.attributes) if (a.name.startsWith('data-')) bits.push(a.name + '=' + a.value);
    li.querySelectorAll('*').forEach(el => {
      bits.push(typeof el.className === 'string' ? el.className : '');
      ['alt', 'title', 'src', 'data-src', 'data-type', 'data-grade'].forEach(n => bits.push(el.getAttribute(n) || ''));
    });
    for (const b of bits) {
      if (b.includes('data-tippy-content')) continue;
      const m = String(b).toLowerCase().match(GRADE);
      if (m) return m[1];
    }
    return '';
  };
  const out = [];
  document.querySelectorAll('li.award').forEach(li => {
    const img = li.querySelector('img.award-image') || li.querySelector('img');
    let name = '', desc = '';
    const tip = img && img.getAttribute('data-tippy-content');
    if (tip) {
      const doc = parser.parseFromString(tip, 'text/html');
      name = text(doc.querySelector('strong'));
      desc = text(doc.querySelector('p'));
    }
    const det = li.querySelector('.award-details');
    if (!name && det) name = text(det.querySelector('.award-title, h3, h4, a, strong'));
    if (!desc && det) desc = text(det.querySelector('.award-description, p'));
    let icon = img ? (img.getAttribute('data-src') || img.currentSrc || img.src || '') : '';
    if (icon) { try { icon = new URL(icon, location.href).href; } catch (e) { icon = ''; } }
    out.push({name: name, description: desc, percent: li.dataset.average || null, icon: icon,
              points: li.dataset.points || '', grade: WANT_GRADE ? gradeOf(li) : '',
              hidden: li.classList.contains('secret') || li.classList.contains('hidden-award')});
  });
  // the game's own artwork: its image at the top of the page, and the biggest background picture
  const abs = u => { try { return new URL(u, location.href).href; } catch (e) { return ''; } };
  const isPic = u => u && !u.startsWith('data:') && !/\.svg(\?|$)/i.test(u);
  let icon = '';
  for (const sel of ['.col-game-information img', '.game-image img', 'img.game-image', 'img[src*="/games/"]',
                     'img[data-src*="/games/"]']) {
    const el = document.querySelector(sel);
    const u = el && (el.getAttribute('data-src') || el.currentSrc || el.src);
    if (isPic(u) && !el.closest('li.award')) { icon = abs(u); break; }
  }
  if (!icon) {
    const og = document.querySelector('meta[property="og:image"]');
    if (og && isPic(og.content)) icon = abs(og.content);
  }
  let background = '', best = 0;
  document.querySelectorAll('body *').forEach(el => {
    if (el.closest('li.award')) return;
    const found = [];
    const bi = getComputedStyle(el).backgroundImage || '';
    for (const m of bi.matchAll(/url\(["']?([^"')]+)["']?\)/g)) found.push(m[1]);
    for (const a of ['data-bg', 'data-background', 'data-background-image']) {
      if (el.getAttribute(a)) found.push(el.getAttribute(a));
    }
    if (!found.length) return;
    const r = el.getBoundingClientRect();
    const area = r.width * r.height;
    if (r.width < 300 || r.height < 120 || area <= best) return;
    const u = found.find(isPic);
    if (u) { best = area; background = abs(u); }
  });
  return JSON.stringify({title: document.title, url: location.href, items: out,
                         art: {icon: icon, background: background}});
})()
"""


def page_script(trophies: bool) -> str:
    return READ_PAGE.replace("__WANT_GRADE__", "true" if trophies else "false")


_PROFILE = None


def _profile():
    """One lasting browser profile for the whole run, so the site remembers you between imports."""
    global _PROFILE
    if _PROFILE is None:
        from PySide6.QtWebEngineCore import QWebEngineProfile
        from PySide6.QtWidgets import QApplication
        BROWSER_DIR.mkdir(parents=True, exist_ok=True)
        _PROFILE = QWebEngineProfile("gamekeeper", QApplication.instance())
        _PROFILE.setPersistentStoragePath(str(BROWSER_DIR / "storage"))
        _PROFILE.setCachePath(str(BROWSER_DIR / "cache"))
    return _PROFILE


def available() -> bool:
    import importlib.util
    try:
        return importlib.util.find_spec("PySide6.QtWebEngineWidgets") is not None
    except (ImportError, ValueError):
        return False


def _is_playstation(platform: str) -> bool:
    return platform.upper().startswith("PS")


class ExophaseImportDialog(QDialog):
    """``entries`` after accept: [{name, description, percent, ext_id, icon_file, grade}].

    ``platform`` is "android", or a PlayStation kind such as "PS5" for trophies.
    """

    def __init__(self, game_name: str = "", platform: str = "android", parent=None):
        super().__init__(parent)
        from PySide6.QtWebEngineCore import QWebEnginePage
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.trophies = _is_playstation(platform)
        self.what = "trophies" if self.trophies else "achievements"
        self.page_hint = ("the game's trophy list (its address ends in /trophies/)" if self.trophies else
                          "the game's achievements page (its address ends in /achievements/)")
        self.setWindowTitle(f"Import {self.what} from Exophase")
        self.resize(1200, 860)
        self.entries: list[dict] = []
        self.art: dict[str, str] = {}             # "icon" / "background" -> saved file
        self._art_urls: dict[str, str] = {}
        self._pending: dict[str, dict] = {}       # icon url -> entry waiting for its file
        lay = QVBoxLayout(self)

        bar = QHBoxLayout()
        back = QPushButton("\u2190")
        back.setFixedWidth(40)
        self.address = QLineEdit()
        self.address.returnPressed.connect(self._go)
        self.import_btn = QPushButton("Import this page")
        self.import_btn.setObjectName("Primary")
        self.import_btn.clicked.connect(self._read)
        bar.addWidget(back)
        bar.addWidget(self.address, 1)
        bar.addWidget(self.import_btn)
        lay.addLayout(bar)
        self.status = QLabel(f"Find the game on Exophase and open {self.page_hint}, then click "
                             "<b>Import this page</b>."
                             + (f" Pick the {platform.upper()} version if the game is on several "
                                "PlayStations." if self.trophies else ""))
        self.status.setStyleSheet(f"color: {style.MUTED};")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        self.profile = _profile()
        self.profile.downloadRequested.connect(self._download)
        self.view = QWebEngineView(self)

        class Page(QWebEnginePage):
            def createWindow(page, _type):      # links that open a new window: open them here instead
                return page

        page = Page(self.profile, self.view)
        self.view.setPage(page)
        page.renderProcessTerminated.connect(self._crashed)
        page.windowCloseRequested.connect(self._close_requested)
        self.view.loadFinished.connect(self._loaded)
        self.view.urlChanged.connect(lambda u: self.address.setText(u.toString()))
        back.clicked.connect(self.view.back)
        lay.addWidget(self.view, 1)

        if game_name:
            words = f"{platform} trophies" if self.trophies else "android achievements"
            self.view.setUrl(QUrl("https://duckduckgo.com/?q=" + quote_plus(f"exophase {game_name} {words}")))
        else:
            self.view.setUrl(QUrl("https://www.exophase.com/platform/" +
                                  ("psn/" if self.trophies else "android/")))

    def _crashed(self, status, code):
        _log(f"Exophase: the page stopped (status {status}, code {code}) at {self.view.url().toString()}")
        self.status.setText(f"<span style='color:{style.GOLD}'>The page stopped working in this window.</span> "
                            "Press Enter in the address bar to try again.")

    def _close_requested(self):
        _log(f"Exophase: the page asked to close itself at {self.view.url().toString()}")
        self.status.setText(f"<span style='color:{style.GOLD}'>The site closed the page in this window.</span> "
                            "Press Enter in the address bar to try again.")

    def _loaded(self, ok: bool):
        _log(f"Exophase: {'loaded' if ok else 'failed to load'} {self.view.url().toString()}")
        if not ok:
            self.status.setText(f"<span style='color:{style.GOLD}'>The page didn't load.</span> "
                                "Check your connection and press Enter in the address bar to try again.")

    def _go(self):
        text = self.address.text().strip()
        if text:
            self.view.setUrl(QUrl.fromUserInput(text))

    # ------------------------------------------------------------------ #
    def _read(self):
        if "exophase.com" not in self.view.url().host():
            self.status.setText(f"Open {self.page_hint} on exophase.com first.")
            return
        self.import_btn.setEnabled(False)
        self.status.setText("Reading the page...")
        self.view.page().runJavaScript(page_script(self.trophies), 0, self._got_page)

    def _got_page(self, result):
        self.import_btn.setEnabled(True)
        try:
            data = json.loads(result or "{}")
        except (TypeError, ValueError):
            data = {}
        items = [i for i in data.get("items", []) if i.get("name")]
        if not items:
            self.status.setText(f"No {self.what} found on this page. Open {self.page_hint}.")
            _log(f"Exophase: nothing found on {self.view.url().toString()}")
            return
        self.entries = []
        for i in items:
            try:
                pct = float(i["percent"]) if i.get("percent") not in (None, "") else None
            except ValueError:
                pct = None
            grade = (i.get("grade") or "").lower()
            if self.trophies and not grade:
                grade = POINTS_GRADE.get(str(i.get("points") or "").strip(), "")
            self.entries.append({"name": i["name"], "description": i.get("description", ""), "percent": pct,
                                 "ext_id": "", "icon_file": "", "icon_url": i.get("icon", ""), "grade": grade})
        self.art = {}
        self._art_urls = {k: v for k, v in (data.get("art") or {}).items() if str(v).startswith("http")}
        _log(f"Exophase: artwork on the page: {self._art_urls or 'none'}")
        if self.trophies:
            graded = sum(1 for e in self.entries if e["grade"])
            _log(f"Exophase: {len(self.entries)} trophies, {graded} with a grade, on {self.view.url().toString()}")
        self._save_icons()

    def _save_icons(self):
        """Save each icon through the browser (its own "Save image as")."""
        ICON_CACHE.mkdir(parents=True, exist_ok=True)
        self._pending = {}
        for e in self.entries:
            url = e["icon_url"]
            if not url.startswith("http"):
                continue
            name = hashlib.md5(url.encode()).hexdigest()[:16] + (Path(QUrl(url).path()).suffix or ".png")
            dest = ICON_CACHE / name
            if dest.exists() and dest.stat().st_size:
                e["icon_file"] = str(dest)
                continue
            self._pending.setdefault(url, {"dest": dest, "entries": []})["entries"].append(e)
        for kind, url in self._art_urls.items():
            dest = ICON_CACHE / ("art_" + hashlib.md5(url.encode()).hexdigest()[:16] +
                                 (Path(QUrl(url).path()).suffix or ".jpg"))
            if dest.exists() and dest.stat().st_size:
                self.art[kind] = str(dest)
                continue
            self._pending.setdefault(url, {"dest": dest, "entries": []}).setdefault("art", []).append(kind)
        if not self._pending:
            self._done()
            return
        self.status.setText(f"Found {len(self.entries)} {self.what}. Saving icons...")
        for url, job in self._pending.items():
            self.view.page().download(QUrl(url), job["dest"].name)

    def _download(self, req):
        url = req.url().toString()
        job = self._pending.get(url)
        if job is None:       # not one of ours (e.g. a link you clicked): don't download it
            req.cancel()
            return
        req.setDownloadDirectory(str(ICON_CACHE))
        req.setDownloadFileName(job["dest"].name)
        req.isFinishedChanged.connect(lambda r=req, u=url: self._downloaded(r, u))
        req.accept()

    def _downloaded(self, req, url: str):
        job = self._pending.pop(url, None)
        if job and job["dest"].exists() and job["dest"].stat().st_size:
            for e in job["entries"]:
                e["icon_file"] = str(job["dest"])
            for kind in job.get("art", []):
                self.art[kind] = str(job["dest"])
        left = len(self._pending)
        if left:
            self.status.setText(f"Saving icons... {left} left")
        else:
            self._done()

    def _done(self):
        icons = sum(1 for e in self.entries if e["icon_file"])
        self.status.setText(f"{len(self.entries)} {self.what}, {icons} icons.")
        if icons < len(self.entries) and QMessageBox.question(
                self, f"Import {self.what}",
                f"Got {len(self.entries)} {self.what}, but only {icons} icons. Import anyway?") != QMessageBox.Yes:
            return
        self.accept()

    def done(self, result):
        self._pending.clear()
        try:
            self.profile.downloadRequested.disconnect(self._download)
        except (RuntimeError, TypeError):
            pass
        super().done(result)


def apply_artwork(game, art: dict[str, str]) -> list[str]:
    """Use a page's artwork for a game: its image as icon and (on a blurred copy) cover, the
    background as the banner. Artwork you set yourself is kept. Returns what was changed."""
    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtGui import QImage

    from ..retroach import compose_cover
    changed = []
    game.folder.mkdir(parents=True, exist_ok=True)
    icon = QImage(art.get("icon", "")) if art.get("icon") else QImage()
    if not icon.isNull():
        if "icon" not in game.custom_art:
            square = icon.scaled(256, 256, _Qt.KeepAspectRatio, _Qt.SmoothTransformation)
            if square.save(str(game.icon_path), "JPG", 92):
                changed.append("icon")
        if "cover" not in game.custom_art and compose_cover(Path(art["icon"]), game.cover_path):
            changed.append("cover")
    bg = QImage(art.get("background", "")) if art.get("background") else QImage()
    if not bg.isNull() and "hero" not in game.custom_art and bg.save(str(game.hero_path), "JPG", 92):
        changed.append("background")
    return changed


def open_import(game_name: str, parent=None, platform: str = "android") -> tuple[list[dict], dict] | None:
    """(the list's entries, the page's artwork files) after "Import this page", or None."""
    if not available():
        QMessageBox.information(parent, "Import from Exophase",
                                "This needs Qt's web browser component. Install it with:\n\n"
                                "py -m pip install PySide6-Addons\n\nthen restart GameKeeper.")
        return None
    dlg = ExophaseImportDialog(game_name, platform, parent)
    dlg.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
    return (dlg.entries, dict(dlg.art)) if dlg.exec() else None
