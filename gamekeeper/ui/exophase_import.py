"""Import an achievement list from a page you open in a small built-in browser.

Two sites are understood: Exophase (Android and other achievements) and
PSNProfiles (PlayStation trophies). You find the game's page yourself, as in any
browser; "Import this page" then reads what's shown on it (name, description, the
% of the site's players who have it, the icon and, for trophies, the grade).
Icons are saved through the same browser, like "Save image as".
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.parse import quote_plus

from PySide6.QtCore import QUrl, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout

from ..storage import DATA_DIR
from . import style

BROWSER_DIR = DATA_DIR / "browser"
ICON_CACHE = DATA_DIR / "cache" / "exophase"

# Reads the achievements on an Exophase achievements page. Each one is an <li class="award">
# with data-average (% of players); its icon <img> holds "<strong>Name</strong> <p>Description</p>"
# in data-tippy-content. The text is parsed with DOMParser, so nothing in it is loaded or run.
READ_PAGE = r"""
(() => {
  const parser = new DOMParser();
  const text = el => el ? el.textContent.replace(/\s+/g, ' ').trim() : '';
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
              hidden: li.classList.contains('secret') || li.classList.contains('hidden-award')});
  });
  return JSON.stringify({title: document.title, url: location.href, items: out});
})()
"""

# PSNProfiles trophy list (psnprofiles.com/trophies/<id>-<name>): one table row per trophy, with
# the name as a link to /trophy/..., the description after it, the trophy image, the grade as an
# image titled Platinum/Gold/Silver/Bronze, and the rarity as "12.34%".
READ_PSNP = r"""
(() => {
  const text = el => el ? el.textContent.replace(/\s+/g, ' ').trim() : '';
  const out = [], seen = new Set();
  document.querySelectorAll('tr').forEach(tr => {
    const link = tr.querySelector('a.title') ||
                 Array.from(tr.querySelectorAll('a[href*="/trophy/"]')).find(a => !a.querySelector('img') && text(a));
    if (!link) return;
    const name = text(link);
    const key = (link.getAttribute('href') || '') + name;
    if (!name || seen.has(key)) return;
    seen.add(key);
    const cell = link.closest('td') || tr;
    let desc = text(cell).replace(name, '').trim();
    const pctText = Array.from(tr.querySelectorAll('td, span')).map(text).find(t => /^\d{1,3}(\.\d+)?%$/.test(t))
                    || ((text(tr).match(/\d{1,3}(?:\.\d+)?%/) || [])[0] || '');
    if (pctText) desc = desc.replace(pctText, '').trim();
    let grade = '';
    tr.querySelectorAll('img, span').forEach(el => {
      const t = ((el.getAttribute('title') || '') + ' ' + (el.getAttribute('alt') || '') + ' ' +
                 (el.getAttribute('src') || '') + ' ' + (el.getAttribute('class') || '')).toLowerCase();
      const m = t.match(/platinum|gold|silver|bronze/);
      if (m && !grade) grade = m[0];
    });
    const img = Array.from(tr.querySelectorAll('img')).find(
                  i => /trophies|trophy\//i.test(i.getAttribute('src') || i.getAttribute('data-src') || ''))
                || tr.querySelector('td img');
    let icon = img ? (img.getAttribute('data-src') || img.currentSrc || img.src || '') : '';
    if (icon) { try { icon = new URL(icon, location.href).href; } catch (e) { icon = ''; } }
    out.push({name: name, description: desc, percent: pctText ? pctText.replace('%', '') : null,
              icon: icon, grade: grade, hidden: false});
  });
  return JSON.stringify({title: document.title, url: location.href, items: out});
})()
"""

SITES = {
    "exophase": {"name": "Exophase", "host": "exophase.com", "js": READ_PAGE, "what": "achievements",
                 "page": "the game's achievements page (its address ends in /achievements/)",
                 "home": "https://www.exophase.com/platform/android/",
                 "search": "https://duckduckgo.com/?q={q}", "query": "exophase {name} {platform} achievements"},
    "psnprofiles": {"name": "PSNProfiles", "host": "psnprofiles.com", "js": READ_PSNP, "what": "trophies",
                    "page": "the game's trophy list (its address starts with psnprofiles.com/trophies/)",
                    "home": "https://psnprofiles.com/",
                    "search": "https://psnprofiles.com/search/games?q={q}", "query": "{name}"},
}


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


class ExophaseImportDialog(QDialog):
    """``entries`` after accept: [{name, description, percent, ext_id, icon_file}]."""

    def __init__(self, game_name: str = "", platform: str = "android", parent=None, site: str = "exophase"):
        super().__init__(parent)
        self.site = SITES[site]
        from PySide6.QtWebEngineCore import QWebEnginePage
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.setWindowTitle(f"Import {self.site['what']} from {self.site['name']}")
        self.resize(1200, 860)
        self.entries: list[dict] = []
        self._pending: dict[str, dict] = {}       # icon url -> entry waiting for its file
        lay = QVBoxLayout(self)

        bar = QHBoxLayout()
        back = QPushButton("←")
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
        self.status = QLabel(f"Find the game on {self.site['name']} and open {self.site['page']}, then click "
                             "<b>Import this page</b>.")
        self.status.setStyleSheet(f"color: {style.MUTED};")
        lay.addWidget(self.status)

        self.profile = _profile()
        self.profile.downloadRequested.connect(self._download)
        self.view = QWebEngineView(self)
        self.view.setPage(QWebEnginePage(self.profile, self.view))
        self.view.urlChanged.connect(lambda u: self.address.setText(u.toString()))
        back.clicked.connect(self.view.back)
        lay.addWidget(self.view, 1)

        query = self.site["query"].format(name=game_name, platform=platform).strip()
        self.view.setUrl(QUrl(self.site["search"].format(q=quote_plus(query))) if game_name
                         else QUrl(self.site["home"]))

    def _go(self):
        text = self.address.text().strip()
        if text:
            self.view.setUrl(QUrl.fromUserInput(text))

    # ------------------------------------------------------------------ #
    def _read(self):
        if self.site["host"] not in self.view.url().host():
            self.status.setText(f"Open {self.site['page']} on {self.site['host']} first.")
            return
        self.import_btn.setEnabled(False)
        self.status.setText("Reading the page...")
        self.view.page().runJavaScript(self.site["js"], 0, self._got_page)

    def _got_page(self, result):
        self.import_btn.setEnabled(True)
        try:
            data = json.loads(result or "{}")
        except (TypeError, ValueError):
            data = {}
        items = [i for i in data.get("items", []) if i.get("name")]
        if not items:
            self.status.setText(f"No {self.site['what']} found on this page. Open {self.site['page']}.")
            return
        self.entries = []
        for i in items:
            try:
                pct = float(i["percent"]) if i.get("percent") not in (None, "") else None
            except ValueError:
                pct = None
            self.entries.append({"name": i["name"], "description": i.get("description", ""), "percent": pct,
                                 "ext_id": "", "icon_file": "", "icon_url": i.get("icon", ""),
                                 "grade": (i.get("grade") or "").lower()})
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
        if not self._pending:
            self._done()
            return
        self.status.setText(f"Found {len(self.entries)} {self.site['what']}. Saving icons...")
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
        left = len(self._pending)
        if left:
            self.status.setText(f"Saving icons... {left} left")
        else:
            self._done()

    def _done(self):
        icons = sum(1 for e in self.entries if e["icon_file"])
        what = self.site["what"]
        self.status.setText(f"{len(self.entries)} {what}, {icons} icons.")
        if icons < len(self.entries) and QMessageBox.question(
                self, f"Import {what}",
                f"Got {len(self.entries)} {what}, but only {icons} icons. Import anyway?") != QMessageBox.Yes:
            return
        self.accept()

    def done(self, result):
        self._pending.clear()
        try:
            self.profile.downloadRequested.disconnect(self._download)
        except (RuntimeError, TypeError):
            pass
        super().done(result)


def open_import(game_name: str, parent=None, site: str = "exophase") -> list[dict] | None:
    if not available():
        QMessageBox.information(parent, f"Import from {SITES[site]['name']}",
                                "This needs Qt's web browser component. Install it with:\n\n"
                                "py -m pip install PySide6-Addons\n\nthen restart GameKeeper.")
        return None
    dlg = ExophaseImportDialog(game_name, parent=parent, site=site)
    dlg.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
    return dlg.entries if dlg.exec() else None
