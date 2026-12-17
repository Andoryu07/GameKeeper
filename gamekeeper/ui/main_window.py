"""Main window: sidebar with lists, the library grid and the game page."""
from __future__ import annotations

import os
import subprocess
import sys
import time

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QApplication, QCheckBox, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPushButton, QSlider, QStackedWidget,
    QStyle, QSystemTrayIcon,
    QStyledItemDelegate, QVBoxLayout, QWidget,
)

from .. import android, backup, badges, retroach, shortcut, steam, tracking
from ..platforms import Emulators, launch_problem, supports_ra
from .. import wishlist as wishlist_mod
from ..runner import GameSession
from ..storage import AchievementSet, Game, Library, Settings
from . import style
from .dialogs import AddGameDialog, ArchiveDialog, EditGameDialog, SettingsDialog
from .retro_dialogs import AddAndroidDialog, AddRomDialog, RomScanDialog
from .fx import NavButton, fade_in
from .game_page import GamePage
from .game_tree import GameTree
from .badge_art import badge_image_path, level_name, level_ring
from .badges_page import BadgesPage
from .expenses_page import ChooseDialog, ExpensesPage
from .wishlist_page import AddWishDialog, WishlistPage
from .steam_import import SteamImportDialog
from .icon import app_icon, app_pixmap
from .library_view import LibraryView, icon_pixmap
from .toast import ToastManager
from .workers import run_async

ALL, FAVORITES, RECENT, UNCATEGORIZED = "__all__", "__fav__", "__recent__", "__none__"
SORTS = ["Name", "Recently played", "Most played", "Recently added", "Achievement progress", "Your rating"]
ROLE_COUNT = Qt.UserRole + 2


class SidebarDelegate(QStyledItemDelegate):
    """Sidebar entry with its game count right-aligned."""

    def paint(self, p, option, index):
        super().paint(p, option, index)
        n = index.data(ROLE_COUNT)
        if n is None:
            return
        p.save()
        selected = bool(option.state & QStyle.State_Selected)
        p.setPen(QColor("white" if selected else style.MUTED))
        f = p.font()
        f.setPixelSize(11)
        p.setFont(f)
        r = option.rect.adjusted(0, 0, -22, 0)
        p.drawText(r, Qt.AlignRight | Qt.AlignVCenter, str(n))
        p.restore()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("GameKeeper")
        self.resize(1280, 820)
        self.setMinimumSize(820, 560)
        self.library = Library()
        self.settings = Settings.load()
        self.sessions: dict[str, GameSession] = {}
        self.toasts = ToastManager()
        self._apply_settings()
        self.current_filter = ALL
        self.emus = Emulators()
        self._art_checked: set[str] = set()

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_topbar())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_library_page())
        self.page = GamePage()
        self._wire_game_page()
        self.stack.addWidget(self.page)
        self.badges_page = BadgesPage()
        self.badges_page.open_badge.connect(self.open_badge_tab)
        self.stack.addWidget(self.badges_page)
        self.wish_page = WishlistPage()
        self.wish_page.set_currency(self.settings.price_currency)
        self.wish_page.add_requested.connect(self.add_to_wishlist)
        self.wish_page.refresh_requested.connect(self.refresh_wish_prices)
        self.wish_page.to_library.connect(self.wish_to_library)
        self.wish_page.removed.connect(self.remove_from_wishlist)
        self.wish_page.currency_changed.connect(self._wish_currency)
        self.stack.addWidget(self.wish_page)            # index 3
        self.exp_page = ExpensesPage()
        self.exp_page.choose_requested.connect(self.choose_expenses)
        self.exp_page.fetch_requested.connect(self.fetch_expense_prices)
        self.exp_page.changed.connect(lambda: self.exp_page.refresh(self.library))
        self.stack.addWidget(self.exp_page)             # index 4
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self.page.session_start_fn = lambda gid: self.sessions[gid].started_at if gid in self.sessions else 0.0
        self.grid.set_cover_size(self.settings.cover_size)
        self.cover_slider.setValue(self.settings.cover_size)
        self.refresh_sidebar()
        self.refresh_grid()
        self._shortcuts()
        self._build_tray()
        self.refresh_level()
        if self.settings.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(self.settings.window_geometry.encode()))
        settings = self.settings
        run_async(lambda: backup.backup_if_due(settings))
        if shortcut.supported() and not self.settings.shortcut_offered:
            QTimer.singleShot(800, self._offer_shortcut)

    def _shortcuts(self):
        QShortcut(QKeySequence("Ctrl+F"), self, self._focus_search)
        QShortcut(QKeySequence("Ctrl+N"), self, self.add_menu)
        QShortcut(QKeySequence("Ctrl+,"), self, self.open_settings)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self._escape)
        QShortcut(QKeySequence(Qt.Key_Backspace), self, self._escape)

    def _focus_search(self):
        if self.stack.currentIndex() == 1:
            self.page.search.setFocus()
        else:
            self.search.setFocus()
            self.search.selectAll()

    def _escape(self):
        if self.focusWidget() in (self.search, self.page.search) and self.focusWidget().text():
            self.focusWidget().clear()
        elif self.stack.currentIndex() in (1, 2, 3, 4):
            self.show_library()

    def _offer_shortcut(self):
        self.settings.shortcut_offered = True
        self.settings.save()
        if QMessageBox.question(
                self, "Desktop shortcut",
                "Create a GameKeeper shortcut on your desktop?\n\n"
                "You can also do this later in Settings.") == QMessageBox.Yes:
            from .icon import ico_file
            try:
                path = shortcut.create("desktop", ico_file())
                self.statusBar().showMessage(f"Shortcut created: {path}", 8000)
            except shortcut.ShortcutError as e:
                QMessageBox.warning(self, "Shortcut", str(e))

    def _switch_page(self, index: int):
        """Change page with a quick fade-in."""
        if self.stack.currentIndex() == index:
            return
        self.stack.setCurrentIndex(index)
        fade_in(self.stack.currentWidget())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = self.width()
        # the top bar: shorten things as the window narrows
        self.wordmark.setVisible(w > 1250)
        self.import_btn.setText("IMPORT FROM STEAM" if w > 1150 else "IMPORT")
        self.level_btn.setText(f"  LEVEL {self._level}" if w > 1050 else "")
        self.add_btn.setText("+  ADD GAME" if w > 1000 else "+  ADD")
        compact = w < 1100
        if compact != getattr(self, "_nav_compact", None):     # restyling resets hover, so only on change
            self._nav_compact = compact
            for b in self.nav.values():
                b.setStyleSheet("#NavLink { font-size: 12px; padding: 14px 5px; letter-spacing: 0px; }"
                                if compact else "")
                b.setMinimumWidth(b.sizeHint().width())
        self.sidebar.setFixedWidth(260 if w > 1100 else 210)
        self.sort.setVisible(w > 900)
        self.cover_slider.setVisible(w > 1000)
        self.size_icon.setVisible(w > 1000)

    # ------------------------------------------------------------------ #
    # layout
    # ------------------------------------------------------------------ #
    def _build_topbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("TopBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 0, 16, 0)
        h.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(app_pixmap(26))
        h.addWidget(logo)
        mark = QLabel("GAMEKEEPER")
        mark.setObjectName("Wordmark")
        self.wordmark = mark
        h.addWidget(mark)
        h.addSpacing(26)
        self.nav: dict[str, QPushButton] = {}
        for key, label, slot in (("library", "LIBRARY", self.show_library),
                                 ("wishlist", "WISHLIST", self.show_wishlist),
                                 ("expenses", "EXPENSES", self.show_expenses),
                                 ("badges", "BADGES", self.show_badges),
                                 ("archive", "ARCHIVE", self.open_archive),
                                 ("settings", "SETTINGS", self.open_settings)):
            b = NavButton(label)
            b.clicked.connect(slot)
            self.nav[key] = b
            h.addWidget(b)
        self.nav["library"].set_active(True)
        h.addStretch()
        self.level_btn = QPushButton()
        self.level_btn.setObjectName("LevelButton")
        self.level_btn.setCursor(Qt.PointingHandCursor)
        self.level_btn.setIconSize(QSize(30, 30))
        self.level_btn.setStyleSheet("#LevelButton { background: transparent; border: none; padding: 4px 10px; "
                                     f"color: {style.TEXT}; font-weight: 700; }}"
                                     f"#LevelButton:hover {{ color: {style.TEXT_BRIGHT}; }}")
        self.level_btn.clicked.connect(self.show_badges)
        h.addWidget(self.level_btn)
        h.addSpacing(8)
        imp = QPushButton("IMPORT FROM STEAM")
        self.import_btn = imp
        imp.setToolTip("Pick games from your Steam account to import, with achievements and playtime")
        imp.setCursor(Qt.PointingHandCursor)
        imp.clicked.connect(self.import_steam_library)
        h.addWidget(imp)
        h.addSpacing(6)
        add = QPushButton("+  ADD GAME")
        self.add_btn = add
        add.setObjectName("Primary")
        add.setToolTip("Add a PC, retro or Android game (Ctrl+N)")
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.add_menu)
        h.addWidget(add)
        return bar

    def _build_sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(260)
        self.sidebar = side
        v = QVBoxLayout(side)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_grid)
        v.addWidget(self.search)

        self.views = QListWidget()
        self.views.setObjectName("SideList")
        self.views.setItemDelegate(SidebarDelegate(self.views))
        self.views.setCursor(Qt.PointingHandCursor)
        self.views.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.views.itemClicked.connect(lambda it: self._select_filter(it.data(Qt.UserRole), self.views))
        v.addWidget(self.views)

        row = QHBoxLayout()
        row.setSpacing(0)
        self.games_label = QLabel("GAMES")
        self.games_label.setObjectName("SectionLabel")
        row.addWidget(self.games_label)
        row.addStretch()
        add = QPushButton("+")
        add.setObjectName("AddCategory")
        add.setToolTip("New collection")
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.new_category)
        row.addWidget(add)
        v.addLayout(row)
        self.tree = GameTree()
        self.tree.collapsed = set(self.settings.collapsed_groups)
        self.tree.open_game.connect(self.open_game)
        self.tree.show_group.connect(lambda key: self._select_filter(key, None))
        self.tree.game_menu.connect(self._game_menu)
        self.tree.group_menu.connect(self._category_menu)
        self.tree.collapsed_changed.connect(self._save_collapsed)
        v.addWidget(self.tree, 1)
        return side

    def _build_library_page(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(26, 18, 16, 0)
        v.setSpacing(12)
        top = QHBoxLayout()
        self.heading = QLabel("ALL GAMES")
        self.heading.setStyleSheet(f"font-size: 14px; font-weight: 700; letter-spacing: 1px; color: {style.TEXT_BRIGHT};")
        self.count = QLabel()
        self.count.setStyleSheet(f"color: {style.MUTED}; font-size: 14px;")
        top.addWidget(self.heading)
        top.addWidget(self.count)
        top.addStretch()
        self.sort = QComboBox()
        self.sort.addItems(SORTS)
        self.sort.setToolTip("Sort by")
        self.sort.currentIndexChanged.connect(self.refresh_grid)
        self.size_icon = QLabel("SIZE")
        self.size_icon.setStyleSheet(f"color: {style.MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        self.cover_slider = QSlider(Qt.Horizontal)
        self.cover_slider.setRange(110, 240)
        self.cover_slider.setFixedWidth(110)
        self.cover_slider.setToolTip("Cover size")
        self.cover_slider.valueChanged.connect(self._cover_size_changed)
        top.addWidget(self.size_icon)
        top.addWidget(self.cover_slider)
        top.addSpacing(14)
        sort_lbl = QLabel("SORT BY")
        sort_lbl.setStyleSheet(f"color: {style.MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        self.sort_label = sort_lbl
        top.addWidget(sort_lbl)
        top.addWidget(self.sort)
        v.addLayout(top)
        line = QWidget()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {style.BORDER};")
        v.addWidget(line)

        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet(f"color: {style.MUTED}; font-size: 15px;")
        v.addWidget(self.empty, 1)
        self.grid = LibraryView()
        self.grid.open_game.connect(self.open_game)
        self.grid.context_requested.connect(self._game_menu)
        v.addWidget(self.grid, 1)
        return page

    def _wire_game_page(self):
        p = self.page
        p.back.connect(self.show_library)
        p.play.connect(self.play)
        p.edit.connect(self.edit_game)
        p.fetch_data.connect(self.fetch_game_data)
        p.edit_achievements.connect(self.edit_achievements)
        p.refresh_exophase.connect(self.import_exophase)
        p.import_steam.connect(self.import_steam)
        p.remove.connect(self.remove_game)
        p.toggle_favorite.connect(self.toggle_favorite)
        p.open_folder.connect(self.open_folder)
        p.achievement_toggled.connect(self.set_achievement)
        p.achievements_set.connect(self.set_achievements)
        p.achievements_excluded.connect(self.exclude_achievements)
        p.achievements_deleted.connect(self.delete_achievements)
        p.restore_deleted.connect(self.restore_deleted)
        p.reset_achievements.connect(self.reset_achievements)
        p.review_saved.connect(self.save_review)
        p.notes_saved.connect(self.save_notes)
        p.craft_badge.connect(self.craft_badge)
        p.set_artwork.connect(self.set_artwork)
        p.reset_artwork.connect(self.reset_artwork)

    # ------------------------------------------------------------------ #
    # sidebar + grid
    # ------------------------------------------------------------------ #
    def refresh_sidebar(self):
        games = self.library.games
        self.views.clear()
        for key, label, n in ((ALL, "All games", len(games)),
                              (RECENT, "Recently played", sum(1 for g in games if g.last_played))):
            it = QListWidgetItem(label)
            it.setData(ROLE_COUNT, n)
            it.setData(Qt.UserRole, key)
            it.setSizeHint(QSize(0, 30))
            self.views.addItem(it)
        self.views.setFixedHeight(self.views.count() * 30 + 4)
        self.views.clearSelection()
        for i in range(self.views.count()):
            if self.views.item(i).data(Qt.UserRole) == self.current_filter:
                self.views.setCurrentRow(i)
        self.refresh_game_list()

    def _groups(self) -> list[tuple[str, str, list[Game]]]:
        games = self.library.games
        favorites = [g for g in games if g.favorite]
        uncategorized = [g for g in games if not g.categories]
        groups = [(FAVORITES, "Favorites", favorites)] if favorites else []
        for c in self.library.categories:      # collections show even while empty
            groups.append((c, c, [g for g in games if c in g.categories]))
        if uncategorized:
            groups.append((UNCATEGORIZED, "Uncategorized", uncategorized))
        return groups

    def refresh_game_list(self, *_):
        """The sidebar's game list, grouped by collection like Steam's library."""
        for g in self.library.games:
            g.missing = launch_problem(g, self.emus) is not None
        current = self.page.game.id if self.stack.currentIndex() == 1 and self.page.game else None
        self.tree.running = set(self.sessions)
        self.tree.active_group = self.current_filter if self.current_filter not in (ALL, RECENT) else ""
        self.tree.populate(self._groups(), self.search.text(), current)
        self.games_label.setText(f"GAMES ({len(self.library.games)})")

    def _save_collapsed(self, keys: list):
        self.settings.collapsed_groups = keys
        self._save_settings_later()

    def _select_filter(self, key: str, source=None):
        self.current_filter = key
        self.show_library()
        self.refresh_sidebar()

    def _filtered(self) -> list[Game]:
        f = self.current_filter
        games = self.library.games
        if f == FAVORITES:
            games = [g for g in games if g.favorite]
        elif f == RECENT:
            games = sorted((g for g in games if g.last_played), key=lambda g: -g.last_played)[:30]
        elif f == UNCATEGORIZED:
            games = [g for g in games if not g.categories]
        elif f != ALL:
            games = [g for g in games if f in g.categories]
        q = self.search.text().strip().lower()
        if q:
            games = [g for g in games if g.matches(q)]
        sort = self.sort.currentText()
        if f == RECENT and sort == "Name":
            return games
        key = {
            "Name": lambda g: g.name.lower(),
            "Recently played": lambda g: -g.last_played,
            "Most played": lambda g: -g.total_playtime,
            "Recently added": lambda g: -g.added,
            "Achievement progress": lambda g: -(g.achievements_unlocked / g.achievements_total if g.achievements_total else -1),
            "Your rating": lambda g: (-g.rating, g.name.lower()),
        }[sort]
        return sorted(games, key=key)

    def refresh_grid(self):
        names = {ALL: "All games", FAVORITES: "Favorites", RECENT: "Recently played", UNCATEGORIZED: "Uncategorized"}
        self.heading.setText(names.get(self.current_filter, self.current_filter).upper())
        for g in self.library.games:     # flag games whose files are gone (shown greyed out)
            g.missing = launch_problem(g, self.emus) is not None
        games = self._filtered()
        self.grid.set_games(games)
        self.refresh_game_list(games)
        self.count.setText(f"({len(games)})")
        if not self.library.games:
            self.empty.setText("Your library is empty.\nClick  \u201c+ ADD GAME\u201d  at the top and pick a game's folder to get started.")
        elif not games:
            self.empty.setText("No games here yet.\nRight-click a game to add it to a collection.")
        self.empty.setVisible(not games)
        self.grid.setVisible(bool(games))

    def _cover_size_changed(self, w: int):
        self.grid.set_cover_size(w)
        self.refresh_grid()
        self.settings.cover_size = w
        self._save_settings_later()

    def _save_settings_later(self):
        if not hasattr(self, "_save_timer"):
            self._save_timer = QTimer(self, singleShot=True, interval=800, timeout=self.settings.save)
        self._save_timer.start()

    def _set_nav(self, key: str):
        for k, b in self.nav.items():
            if b._active != (k == key):
                b.set_active(k == key)

    def show_library(self):
        self._switch_page(0)
        self._set_nav("library")
        self.refresh_grid()
        self.tree.clearSelection()

    # ------------------------------------------------------------------ #
    # wishlist
    # ------------------------------------------------------------------ #
    def show_wishlist(self):
        self.wish_page.reload()
        self._switch_page(3)
        self._set_nav("wishlist")
        self.tree.clearSelection()
        unpriced = [i.appid for i in self.wish_page.wishlist.items if not i.priced_at]
        if unpriced:
            self.refresh_wish_prices(unpriced)

    def add_to_wishlist(self):
        dlg = AddWishDialog(self)
        if not dlg.exec():
            return
        appid, name = dlg.linker.appid, dlg.linker.app_name
        if not appid:
            QMessageBox.information(self, "Add to wishlist", "Search for the game and pick it from the results.")
            return
        owned = next((g for g in self.library.games if g.appid == appid), None)
        if owned and QMessageBox.question(self, "Add to wishlist",
                                          f"{owned.name} is already in your library. Add it anyway?") != QMessageBox.Yes:
            return
        if not self.wish_page.wishlist.add(appid, name):
            QMessageBox.information(self, "Add to wishlist", f"{name} is already on your wishlist.")
            return
        self.wish_page.refresh()
        self.refresh_wish_prices([appid])

    def refresh_wish_prices(self, appids: list):
        wl = self.wish_page.wishlist
        items = [i for i in wl.items if i.appid in set(appids)]
        if not items:
            return

        def job(progress):
            for n, item in enumerate(items, 1):
                wishlist_mod.fetch_details(item)
                progress(n, len(items))
            return len(items)

        def step(done, total):
            self.statusBar().showMessage(f"Getting wishlist prices: {done}/{total}")
            self.wish_page.delegate.forget(items[done - 1].appid)
            self.wish_page.refresh()

        def finished(n):
            wl.save()
            self.wish_page.refresh()
            self.statusBar().showMessage(f"Updated prices for {n} wishlist game(s).", 5000)

        run_async(job, finished, lambda e: self._error("Wishlist prices", e), step)

    def remove_from_wishlist(self, appid: int):
        item = self.wish_page.wishlist.get(appid)
        if item and QMessageBox.question(self, "Remove from wishlist",
                                         f"Remove {item.name} from your wishlist?") == QMessageBox.Yes:
            self.wish_page.wishlist.remove(appid)
            self.wish_page.refresh()

    def wish_to_library(self, appid: int):
        item = self.wish_page.wishlist.get(appid)
        if not item:
            return
        g = next((x for x in self.library.games if x.appid == appid), None)
        if g is None:
            g = Game(name=item.name, exe="", appid=appid)
            self.library.add(g)
        self.wish_page.wishlist.remove(appid)
        self.refresh_sidebar()
        self.refresh_grid()
        self.open_game(g.id)
        self.fetch_steam_data(g.id)
        self.statusBar().showMessage(f"{g.name} moved from your wishlist to your library. Use Locate game "
                                     "once it's installed.", 8000)

    def _wish_currency(self, cur: str):
        self.settings.price_currency = cur
        self._save_settings_later()

    # ------------------------------------------------------------------ #
    # expenses
    # ------------------------------------------------------------------ #
    def show_expenses(self):
        self.exp_page.refresh(self.library)
        self._switch_page(4)
        self._set_nav("expenses")
        self.tree.clearSelection()
        missing = self.exp_page.expenses.missing_prices(self.library)
        tried = getattr(self, "_exp_tried", set())
        todo = [g.id for g in missing if g.appid and g.id not in tried]
        if todo and self.settings.ggdeals_api_key:
            self.fetch_expense_prices(todo, quiet=True)

    def choose_expenses(self):
        e = self.exp_page.expenses
        dlg = ChooseDialog(self.library, e, self)
        if not dlg.exec():
            return
        e.collections, e.game_ids = dlg.chosen()
        e.save()
        self.exp_page.refresh(self.library)
        missing = [g.id for g in e.missing_prices(self.library) if g.appid]
        if missing:
            self.fetch_expense_prices(missing)

    def fetch_expense_prices(self, game_ids: list, quiet: bool = False):
        e = self.exp_page.expenses
        if not self.settings.ggdeals_api_key:
            QMessageBox.information(
                self, "Expenses",
                "Historical lows come from gg.deals, which needs a free API key.\n\n"
                "Create a gg.deals account, get your key at gg.deals/api, and add it under "
                "Settings \u2192 Prices.")
            self.open_settings()
            if not self.settings.ggdeals_api_key:
                return
        if getattr(self, "_exp_fetching", False):
            return
        games = ([self.library.get(i) for i in game_ids if self.library.get(i)] if game_ids
                 else e.missing_prices(self.library))
        games = [g for g in games if g.appid]
        if not games:
            if not quiet:
                QMessageBox.information(self, "Expenses", "The games without a price aren't linked to Steam. "
                                        "Right-click one and choose 'Set price by hand'.")
            return
        self._exp_tried = getattr(self, "_exp_tried", set()) | {g.id for g in games}
        self._exp_fetching = True
        key = self.settings.ggdeals_api_key
        self.statusBar().showMessage(f"Getting historical lows for {len(games)} game(s) from gg.deals...")

        def finished(result):
            self._exp_fetching = False
            e.save()
            self.exp_page.refresh(self.library)
            msg = f"Priced {result['priced']} game(s)."
            if result["not_found"]:
                msg += (f"\n\ngg.deals has no historical low for: {', '.join(result['not_found'][:15])}"
                        + ("..." if len(result["not_found"]) > 15 else "")
                        + "\nRight-click them to set a price by hand.")
            self.statusBar().showMessage(msg.splitlines()[0], 8000)
            if result["not_found"] and not quiet:
                QMessageBox.information(self, "Expenses", msg)

        def failed(msg):
            self._exp_fetching = False
            self._error("Couldn't get prices", msg)

        run_async(lambda: e.fetch_missing(self.library, key, games), finished, failed)

    def show_badges(self):
        self.badges_page.refresh(self.library.games)
        self._switch_page(2)
        self._set_nav("badges")
        self.tree.clearSelection()

    def open_badge_tab(self, game_id: str):
        self.open_game(game_id)
        self.page.tab_group.button(1).click()

    def refresh_level(self):
        level, into, need = badges.profile_level(badges.profile_xp(self.library.games))
        self._level = level
        self.level_btn.setIcon(QIcon(level_ring(level, 30)))
        self.level_btn.setText(f"  LEVEL {level}" if self.width() > 1050 else "")
        self.level_btn.setToolTip(f"GameKeeper level {level}  \u00b7  {need - into} XP to level {level + 1}")

    def craft_badge(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        prog = badges.BadgeProgress(g)
        if not prog.can_craft:
            return
        g.badge_level = prog.level + 1
        g.badge_crafted = (g.badge_crafted + [0] * badges.MAX_LEVEL)[:prog.level] + [int(time.time())]
        self.library.save()
        before = badges.profile_level(badges.profile_xp(self.library.games) - badges.XP_PER_LEVEL)[0]
        after = badges.profile_level(badges.profile_xp(self.library.games))[0]
        self.toasts.show(level_name(g, g.badge_level), f"Level {g.badge_level} badge  \u00b7  {g.name}  \u00b7  +100 XP",
                         badge_image_path(g, g.badge_level), label="BADGE CRAFTED")
        if after > before:
            self.toasts.show(f"You reached level {after}!", "GameKeeper profile level", None, label="LEVEL UP")
        self.refresh_level()
        self._refresh_game(g)

    def open_game(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        self.page.show_game(g)
        self._update_running_ui()
        self._switch_page(1)
        self._set_nav("")
        self.tree.select_game(game_id)
        if game_id not in self.sessions:
            self._sync_unlocks_async(g)
        self._fill_missing_artwork(g)

    def _refresh_game(self, g: Game):
        """Re-render whatever is showing this game."""
        self.library.save()
        self.refresh_sidebar()
        if self.stack.currentIndex() == 2:
            self.badges_page.refresh(self.library.games)
        elif self.stack.currentIndex() == 4:
            self.exp_page.refresh(self.library)
        elif self.stack.currentIndex() == 1 and self.page.game and self.page.game.id == g.id:
            self.page.show_game(g)
        else:
            self.grid.viewport().update()
            self.refresh_grid()

    # ------------------------------------------------------------------ #
    # categories
    # ------------------------------------------------------------------ #
    def new_category(self):
        name, ok = QInputDialog.getText(self, "New collection", "Name (e.g. Retro, Emulated, Backlog):")
        if ok and name.strip():
            if not self.library.add_category(name):
                QMessageBox.information(self, "New collection", "A collection with that name already exists.")
            self.refresh_sidebar()

    def _category_menu(self, key: str, pos):
        """Right-click on a group header in the sidebar."""
        m = QMenu(self)
        if key in (FAVORITES, UNCATEGORIZED):
            m.addAction("New collection...", self.new_category)
            m.exec(pos)
            return
        ren = m.addAction("Rename collection...")
        dele = m.addAction("Delete collection")
        m.addSeparator()
        m.addAction("New collection...", self.new_category)
        act = m.exec(pos)
        if act == ren:
            new, ok = QInputDialog.getText(self, "Rename collection", "New name:", text=key)
            if ok and self.library.rename_category(key, new):
                if self.current_filter == key:
                    self.current_filter = new.strip()
                if key in self.tree.collapsed:      # keep it collapsed under its new name
                    self.tree.collapsed.discard(key)
                    self.tree.collapsed.add(new.strip())
                    self._save_collapsed(sorted(self.tree.collapsed))
        elif act == dele:
            if QMessageBox.question(self, "Delete collection",
                                    f"Delete '{key}'? The games stay in your library.") == QMessageBox.Yes:
                self.library.delete_category(key)
                if self.current_filter == key:
                    self.current_filter = ALL
        self.refresh_sidebar()
        self.refresh_grid()

    def _game_menu(self, game_id: str, pos):
        g = self.library.get(game_id)
        if not g:
            return
        m = QMenu(self)
        m.addAction("▶  Play", lambda: self.play(g.id)).setEnabled(g.id not in self.sessions)
        m.addAction("Open", lambda: self.open_game(g.id))
        m.addSeparator()
        cm = m.addMenu("Collections")
        for c in self.library.categories:
            a = cm.addAction(c)
            a.setCheckable(True)
            a.setChecked(c in g.categories)
            a.toggled.connect(lambda on, c=c: self._set_category(g, c, on))
        if self.library.categories:
            cm.addSeparator()
        cm.addAction("New collection...", lambda: self._new_category_for(g))
        m.addAction("Unfavorite" if g.favorite else "Add to favorites", lambda: self.toggle_favorite(g.id))
        m.addAction("Edit...", lambda: self.edit_game(g.id))
        m.addSeparator()
        m.addAction("Remove from library...", lambda: self.remove_game(g.id))
        m.exec(pos)

    def _set_category(self, g: Game, cat: str, on: bool):
        if on and cat not in g.categories:
            g.categories.append(cat)
        elif not on and cat in g.categories:
            g.categories.remove(cat)
        self.library.save()
        self.refresh_sidebar()
        self.refresh_grid()

    def _new_category_for(self, g: Game):
        name, ok = QInputDialog.getText(self, "New collection", "Name:")
        if ok and name.strip():
            self.library.add_category(name)
            self._set_category(g, name.strip(), True)

    # ------------------------------------------------------------------ #
    # games
    # ------------------------------------------------------------------ #
    def add_menu(self):
        m = QMenu(self)
        m.addAction("PC game...", self.add_game)
        m.addAction("PlayStation game (PC port / emulator)...", lambda: self.add_game("PS5"))
        m.addSeparator()
        m.addAction("Retro game (ROM)...", self.add_rom)
        m.addAction("Import a ROM folder...", self.import_roms)
        m.addSeparator()
        m.addAction("Android game...", self.add_android)
        m.addSeparator()
        m.addAction("Import lists from Exophase (several games)...", self.import_exophase_many)
        btn = self.add_btn
        m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _preset_category(self):
        return self.current_filter if self.current_filter in self.library.categories else None

    def _added(self, g: Game):
        self.library.add(g)
        self.refresh_sidebar()
        self.refresh_grid()
        self.open_game(g.id)

    def add_game(self, ps_kind: str = ""):
        dlg = AddGameDialog(self.library, self._preset_category(), self, ps_kind=ps_kind or "")
        if not dlg.exec() or not dlg.game:
            return
        self._added(dlg.game)
        if dlg.fetch_now:
            self.fetch_steam_data(dlg.game.id)
        elif dlg.game.ps_kind:      # straight on to its trophies
            QTimer.singleShot(250, lambda: self.import_exophase(dlg.game.id))

    def add_rom(self, rom: str = ""):
        dlg = AddRomDialog(self.library, self.settings, self._preset_category(), rom or "", self)
        if not dlg.exec() or not dlg.game:
            return
        self.emus = Emulators()
        self._added(dlg.game)
        if dlg.fetch_now:
            self.fetch_game_data(dlg.game.id)

    def add_android(self):
        dlg = AddAndroidDialog(self.library, self._preset_category(), self)
        if not dlg.exec() or not dlg.game:
            return
        self.emus = Emulators()
        self._added(dlg.game)
        self.fetch_android_data(dlg.game.id, dlg.info)
        QTimer.singleShot(400, lambda: self.import_exophase(dlg.game.id))     # and its achievements

    def import_roms(self):
        if getattr(self, "_importing", False):
            QMessageBox.information(self, "Import ROMs", "An import is already running; see the status bar.")
            return
        dlg = RomScanDialog(self.library, self.settings, self)
        if not dlg.exec() or not dlg.chosen:
            return
        self.emus = Emulators()
        coll = dlg.options["collection"]
        if coll and coll not in self.library.categories:
            self.library.add_category(coll)
        added = []
        for e in dlg.chosen:
            emus = self.emus.for_system(e["system"])
            emu = next((x for x in emus if x.ready), emus[0] if emus else None)
            g = Game(name=e["name"], exe="", platform="retro", system=e["system"], rom_path=e["path"],
                     emulator=emu.id if emu else "", ra_game_id=e["ra"]["id"] if e["ra"] else None,
                     categories=[coll] if coll else [])
            self.library.games.append(g)
            g.folder.mkdir(parents=True, exist_ok=True)
            added.append(g)
        self.library.save()
        self.refresh_sidebar()
        self.refresh_grid()
        no_emu = sum(1 for g in added if not g.emulator)
        msg = f"Added {len(added)} retro game(s)."
        if no_emu:
            msg += (f"\n\n{no_emu} of them have no emulator yet; set one up under Settings \u2192 Manage "
                    "emulators, then pick it under Edit game.")
        linked = [g for g in added if g.ra_game_id]
        if dlg.options["fetch"] and linked:
            msg += f"\n\nDownloading box art and achievements for {len(linked)} game(s) in the background."
            self._run_ra_import(linked)
        QMessageBox.information(self, "Import ROMs", msg)

    def _run_ra_import(self, games: list):
        self._importing = True
        settings, state = self.settings, {"name": ""}

        def job(progress):
            for i, g in enumerate(games):
                state["name"] = g.name
                try:
                    achset = retroach.pull_game(g, settings)
                    g.achievements_total, g.achievements_unlocked = achset.total, achset.unlocked_count
                except retroach.RAError:
                    raise
                except Exception:  # noqa: BLE001 - one game failing shouldn't stop the rest
                    import traceback
                    traceback.print_exc()
                progress(i + 1, len(games))

        def on_progress(done, total):
            self.statusBar().showMessage(f"RetroAchievements: {done}/{total}  \u00b7  {state['name']}")
            if done % 5 == 0 or done == total:
                self.library.save()
                self.refresh_grid()

        def finished(_):
            self._importing = False
            self.library.save()
            self.refresh_grid()
            self.statusBar().showMessage("Retro games are ready.", 8000)

        def failed(msg):
            self._importing = False
            self.library.save()
            self.refresh_grid()
            self._error("RetroAchievements download stopped", msg)

        run_async(job, finished, failed, on_progress)

    def edit_game(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        dlg = EditGameDialog(g, self.library, self)
        if dlg.exec():
            self.emus = Emulators()
            g.missing = launch_problem(g, self.emus) is not None
            self._refresh_game(g)
            if dlg.ra_changed and g.ra_game_id:
                if QMessageBox.question(self, "RetroAchievements link changed",
                                        "Pull box art and achievements for the new link now?") == QMessageBox.Yes:
                    self.fetch_retro_data(g.id)
            if dlg.appid_changed and g.appid:
                if QMessageBox.question(self, "Steam link changed",
                                        "Pull cover art and achievements for the new Steam link now?") == QMessageBox.Yes:
                    self.fetch_steam_data(g.id)

    def toggle_favorite(self, game_id: str):
        g = self.library.get(game_id)
        if g:
            g.favorite = not g.favorite
            self._refresh_game(g)

    def remove_game(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        if QMessageBox.question(
                self, "Remove game",
                f"Remove '{g.name}' from the library?\n\nIts playtime, achievements, rating and review are "
                "kept in the archive (sidebar \u2192 Archived games), so you can restore it any time. "
                "The game's own files are not touched.") != QMessageBox.Yes:
            return
        self.library.remove(g)
        self.refresh_sidebar()
        self.show_library()
        self.statusBar().showMessage(f"{g.name} moved to the archive.", 8000)

    # ------------------------------------------------------------------ #
    # importing a Steam library
    # ------------------------------------------------------------------ #
    def import_steam_library(self):
        if getattr(self, "_importing", False):
            QMessageBox.information(self, "Import from Steam", "An import is already running; see the status bar.")
            return
        if not (self.settings.steam_api_key and self.settings.steam_id):
            QMessageBox.information(
                self, "Import from Steam",
                "Importing needs your Steam Web API key and Steam ID.\n\n"
                "Add them under Settings \u2192 Steam account, and make sure your Steam profile's "
                "'Game details' privacy setting is Public.")
            self.open_settings()
            if not (self.settings.steam_api_key and self.settings.steam_id):
                return
        dlg = SteamImportDialog(self.library, self.settings, self)
        if not dlg.exec() or not dlg.chosen:
            return
        opts = dlg.options
        coll = opts["collection"]
        if coll and coll not in self.library.categories:
            self.library.add_category(coll)
        existing = {g.appid: g for g in self.library.games if g.appid}
        items = []
        for entry in dlg.chosen:
            g = existing.get(entry["appid"])
            is_new = g is None
            if is_new:
                g = Game(name=entry["name"], exe="", appid=entry["appid"],
                         categories=[coll] if coll else [])
                self.library.games.append(g)
                g.folder.mkdir(parents=True, exist_ok=True)
            if opts["playtime"]:
                g.steam_playtime = entry["playtime"]
            if entry["last_played"] > g.last_played:
                g.last_played = entry["last_played"]
            items.append((g, is_new))
        self.library.save()
        self.refresh_sidebar()
        self.refresh_grid()
        self._run_steam_import(items, opts)

    def _run_steam_import(self, items: list, opts: dict):
        self._importing = True
        settings = self.settings
        state = {"name": "", "new": 0, "unlocked": 0, "reviews": 0, "reviews_kept": 0}
        reviews = opts.get("reviews", False)

        def job(progress):
            sid = steam.resolve_steam_id(settings) if (opts["achievements"] or reviews) else ""
            for i, (g, is_new) in enumerate(items):
                state["name"] = g.name
                try:
                    if opts["artwork"]:
                        steam.download_artwork(g)
                        if not AchievementSet(g.id).items:
                            try:
                                steam.fetch_achievements(g, settings)
                            except steam.SteamError:
                                pass             # game has no achievements
                    if opts["achievements"]:
                        state["unlocked"] += len(steam.import_unlocks(g, settings, sid, quiet=True))
                    achset = AchievementSet(g.id)
                    g.achievements_total, g.achievements_unlocked = achset.total, achset.unlocked_count
                    if reviews:
                        if g.review.strip():
                            state["reviews_kept"] += 1      # never overwrite your own review
                        else:
                            found = steam.fetch_review(sid, g.appid)
                            if found:
                                g.review, posted = found
                                g.review_updated = posted or int(time.time())
                                state["reviews"] += 1
                            time.sleep(0.3)                  # go easy on Steam's community site
                except Exception:  # noqa: BLE001 - one game failing shouldn't stop the rest
                    import traceback
                    traceback.print_exc()
                state["new"] += is_new
                progress(i + 1, len(items))
            return state

        def on_progress(done, total):
            self.statusBar().showMessage(f"Importing from Steam: {done}/{total}  \u00b7  {state['name']}")
            if done % 5 == 0 or done == total:
                self.library.save()
                self.grid.viewport().update()
                if self.stack.currentIndex() == 0:
                    self.refresh_grid()

        def finished(result):
            self._importing = False
            self.library.save()
            self.refresh_sidebar()
            self.refresh_grid()
            self.statusBar().showMessage("Steam import finished.", 8000)
            QMessageBox.information(
                self, "Import from Steam",
                f"Imported {len(items)} game(s): {result['new']} new, "
                f"{len(items) - result['new']} updated.\n"
                f"{result['unlocked']} achievement(s) marked as unlocked from Steam.\n"
                + (f"{result['reviews']} review(s) imported"
                   + (f", {result['reviews_kept']} game(s) skipped because they already have a review"
                      if result['reviews_kept'] else "") + ".\n" if reviews else "")
                + "\n"
                "New games have no game files yet; use Locate game on a game's page to add them.")

        def failed(msg):
            self._importing = False
            self.library.save()
            self.refresh_grid()
            self._error("Steam import stopped", msg)

        run_async(job, finished, failed, on_progress)

    def save_review(self, game_id: str, rating: float, text: str):
        g = self.library.get(game_id)
        if not g:
            return
        g.rating, g.review = rating, text
        g.review_updated = int(time.time()) if (rating or text) else 0
        self.library.save()
        if self.page.game and self.page.game.id == g.id:
            self.page.refresh_stats()
            self.page.load_review()
        self.grid.viewport().update()
        self.statusBar().showMessage("Review saved." if (rating or text) else "Review deleted.", 5000)

    def _fill_missing_artwork(self, g: Game):
        """Quietly download any artwork a game is missing (once per run)."""
        if g.id in self._art_checked:
            return
        if g.platform in ("retro", "android"):
            self._art_checked.add(g.id)
            if g.cover_path.exists() or "cover" in g.custom_art:
                return
            if g.platform == "android" and g.package:
                run_async(lambda: android.pull_artwork(g), lambda _: self._artwork_changed(g))
            elif g.ra_game_id and self.settings.ra_username and self.settings.ra_api_key:
                settings = self.settings
                run_async(lambda: retroach.pull_game(g, settings), lambda _: self._artwork_changed(g))
            return
        if not g.appid:
            return
        self._art_checked.add(g.id)
        need_badge = not badges.badge_file(g).exists()
        if need_badge:
            run_async(lambda: badges.fetch_badge(g), lambda _: self._artwork_changed(g))
        if all(g.art_path(k).exists() or k in g.custom_art for k in ("cover", "hero", "logo", "icon")):
            return
        run_async(lambda: steam.download_artwork(g), lambda got: got and self._artwork_changed(g))

    def _artwork_changed(self, g: Game):
        self.refresh_grid()
        if self.page.game and self.page.game.id == g.id:
            self.page.show_game(g)

    def set_artwork(self, game_id: str, kind: str):
        g = self.library.get(game_id)
        if not g:
            return
        names = {"cover": "cover (portrait, e.g. 600x900)", "hero": "background (wide)",
                 "logo": "logo (ideally a transparent PNG)", "icon": "icon (square)"}
        path, _ = QFileDialog.getOpenFileName(self, f"Choose a {names[kind]}", "",
                                              "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if not path:
            return
        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(self, "Artwork", "That file couldn't be opened as an image.")
            return
        g.folder.mkdir(parents=True, exist_ok=True)
        dest = g.art_path(kind)
        img.save(str(dest), "PNG" if dest.suffix == ".png" else "JPG", 92)
        if kind not in g.custom_art:
            g.custom_art.append(kind)
        self.library.save()
        self._artwork_changed(g)

    def reset_artwork(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        kinds, g.custom_art = list(g.custom_art), []
        for k in kinds:
            g.art_path(k).unlink(missing_ok=True)
        self.library.save()
        if g.platform in ("retro", "android"):
            self.fetch_game_data(g.id)
            return
        run_async(lambda: steam.download_artwork(g), lambda _: self._artwork_changed(g))

    def save_notes(self, game_id: str, notes: str):
        g = self.library.get(game_id)
        if g:
            g.notes = notes
            self.library.save()
            self.statusBar().showMessage("Notes saved.", 4000)

    def open_archive(self):
        dlg = ArchiveDialog(self.library, self)
        dlg.exec()
        if dlg.restored:
            self.refresh_sidebar()
            self.refresh_grid()
            self.statusBar().showMessage(f"Restored {len(dlg.restored)} game(s).", 6000)

    def reset_achievements(self, game_id: str, which: str):
        """which: 'manual' = only those unlocked by hand, 'all' = everything."""
        g = self.library.get(game_id)
        if not g:
            return
        achset = AchievementSet(g.id)
        targets = [a for a in achset.items if a.unlocked and (which == "all" or a.source == "manual")]
        if not targets:
            QMessageBox.information(self, "Reset achievements",
                                    "No achievements unlocked by hand." if which == "manual" else "Nothing is unlocked.")
            return
        if which == "manual":
            text = (f"Lock the {len(targets)} achievement(s) you unlocked by hand in {g.name}?\n\n"
                    "Automatic unlocks and ones imported from Steam stay.")
        else:
            text = (f"Lock all {len(targets)} unlocked achievement(s) in {g.name}?\n\n"
                    "Achievements the game's saves still show as earned will unlock again "
                    "the next time GameKeeper checks them.")
        if QMessageBox.question(self, "Reset achievements", text) != QMessageBox.Yes:
            return
        for a in targets:
            achset.lock(a.api_name)
        achset.save()
        self._update_counts(g, achset)
        self._refresh_game(g)
        self.statusBar().showMessage(f"Locked {len(targets)} achievement(s).", 6000)

    def open_folder(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        if not g.has_files:
            QMessageBox.information(self, "Open game folder",
                                    f"{g.name} has no game files yet. Use Locate game to add them.")
            return
        path = str(g.game_dir)
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    # ------------------------------------------------------------------ #
    # playing
    # ------------------------------------------------------------------ #
    def play(self, game_id: str):
        g = self.library.get(game_id)
        if not g or game_id in self.sessions:
            return
        problem = launch_problem(g, self.emus)
        if problem:
            QMessageBox.information(self, "Can't start game", problem)
            return
        if not self._ra_emulator_ok(g):
            return
        self._sync_unlocks(g)
        now = int(time.time())
        g.last_played = now
        g.first_played = g.first_played or now
        self.library.save()
        s = GameSession(g, self)
        s.checkpoint.connect(self._on_checkpoint)
        s.unlocked.connect(self._on_unlock)
        s.old_unlock.connect(lambda gid, name, when: self._apply_unlocks(self.library.get(gid), {name: when})
                             if self.library.get(gid) else None)
        s.ended.connect(self._on_ended)
        s.failed.connect(self._on_failed)
        s.status.connect(lambda _gid, msg: self.statusBar().showMessage(msg, 15000))
        s.needs_admin.connect(self._on_needs_admin)
        s.cancelled.connect(self._on_cancelled)
        self.sessions[game_id] = s
        s.start()
        self._update_running_ui()
        self.statusBar().showMessage(f"Playing {g.name}...")

    def _ra_emulator_ok(self, g: Game) -> bool:
        """A RetroAchievements game in an emulator that can't earn them: say so before playing."""
        if g.platform != "retro" or not g.ra_game_id:
            return True
        emu = self.emus.get(g.emulator)
        if not emu or emu.ra_warning_off or supports_ra(emu) is not False:
            return True
        box = QMessageBox(self)
        box.setWindowTitle("RetroAchievements")
        box.setIcon(QMessageBox.Information)
        box.setText(f"{emu.name} doesn't support RetroAchievements, so {g.name}'s achievements can't be "
                    "unlocked while you play it there.")
        box.setInformativeText("Achievements are earned by the emulator itself. Use one with RetroAchievements "
                               "built in (e.g. BizHawk, RetroArch, DuckStation, PCSX2, Dolphin, PPSSPP) and log "
                               "in to RetroAchievements in it. Pick it under Edit game.")
        play = box.addButton("Play anyway", QMessageBox.AcceptRole)
        box.addButton("Cancel", QMessageBox.RejectRole)
        never = QCheckBox(f"Don't warn me again for {emu.name}")
        box.setCheckBox(never)
        box.exec()
        if never.isChecked():
            emu.ra_warning_off = True
            self.emus.save()
        return box.clickedButton() is play

    def _on_checkpoint(self, game_id: str, secs: int):
        g = self.library.get(game_id)
        if g:
            g.playtime += secs
            self.library.save()

    def _on_ended(self, game_id: str, secs: int):
        s = self.sessions.pop(game_id, None)
        g = self.library.get(game_id)
        if g:
            g.playtime += secs
            g.last_played = int(time.time())
            self._refresh_game(g)
            session_len = int(time.time() - s.started_at) if s else secs
            self.statusBar().showMessage(f"Finished {g.name} - played {session_len // 60} min this session.", 10000)
            if g.platform == "retro":
                QTimer.singleShot(500, lambda: self._check_ra_link(g))
        self._update_running_ui()

    def edit_achievements(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        from .custom_ach_dialog import CustomAchievementsDialog
        dlg = CustomAchievementsDialog(g, self)
        if dlg.exec():
            g.exophase_url = dlg.page_url or g.exophase_url
            g.trophy_set, g.trophy_dir = dlg.trophy_set, dlg.trophy_dir
            self._update_counts(g, dlg.achset)
            self._sync_unlocks(g, refresh=False)       # e.g. trophies already earned in RPCS3 / shadPS4
            art = []
            if dlg.artwork:
                from .exophase_import import apply_artwork
                art = apply_artwork(g, dlg.artwork)
            self._refresh_game(g)
            if art:
                self._artwork_changed(g)
            self.statusBar().showMessage(f"{g.name}: {dlg.achset.total} achievement(s) saved"
                                         + (f", new {', '.join(art)}" if art else "") + ".", 6000)

    def import_exophase(self, game_id: str, batch_label: str = ""):
        """Import (or refresh) a game's list from Exophase without the list window: the page opens on
        the game's saved link, or a search, and is read as soon as it's open. Artwork is used where the
        game has none. Returns the ImportResult (or None)."""
        from .exophase_import import apply_artwork, merge_into, open_import
        g = self.library.get(game_id)
        if not g:
            return None
        res = open_import(g.name, self, g.ps_kind or "android", url=g.exophase_url, batch_label=batch_label)
        if not res.entries:
            return res
        added, updated = merge_into(g, res.entries)
        g.exophase_url = res.page_url or g.exophase_url
        art = apply_artwork(g, res.art, only_missing=True) if res.art else []
        self._update_counts(g, AchievementSet(g.id))
        self._refresh_game(g)
        if art:
            self._artwork_changed(g)
        what = "trophies" if g.ps_kind else "achievements"
        self.statusBar().showMessage(f"{g.name}: {added} new {what}" + (f", {updated} updated" if updated else "")
                                     + (f", new {', '.join(art)}" if art else "") + " from Exophase.", 8000)
        return res

    def import_exophase_many(self):
        """Import the lists of several Android / PlayStation games, one after another."""
        from .exophase_batch import ExophaseBatchDialog
        dlg = ExophaseBatchDialog(self.library, self)
        if not dlg.exec() or not dlg.chosen:
            return
        done = skipped = 0
        for i, gid in enumerate(dlg.chosen, 1):
            g = self.library.get(gid)
            res = self.import_exophase(gid, batch_label=f"Game {i} of {len(dlg.chosen)}: {g.name if g else ''}")
            if res is None or res.stopped:
                break
            if res.entries:
                done += 1
            else:
                skipped += 1
        left = len(dlg.chosen) - done - skipped
        QMessageBox.information(self, "Import from Exophase",
                                f"Imported {done} game(s)" + (f", skipped {skipped}" if skipped else "")
                                + (f", {left} not done (stopped)" if left else "") + ".")

    def _check_ra_link(self, g: Game):
        """Unlocks went to another RetroAchievements game: offer to link this one to it."""
        other = retroach.unlocked_elsewhere(g)
        if not other:
            return
        gid, (title, names) = max(other.items(), key=lambda kv: len(kv[1][1]))
        shown = ", ".join(f"\u201c{n}\u201d" for n in names[:3]) + (" ..." if len(names) > 3 else "")
        if QMessageBox.question(
                self, "RetroAchievements",
                f"While you played {g.name}, your RetroAchievements account unlocked {shown} in "
                f"\u201c{title}\u201d (game #{gid}), but {g.name} is linked to game #{g.ra_game_id}.\n\n"
                f"Your ROM is probably that version of the game. Link {g.name} to \u201c{title}\u201d and "
                "download its achievements?") != QMessageBox.Yes:
            return
        g.ra_game_id = gid
        self.library.save()
        self.fetch_retro_data(g.id)

    def _update_running_ui(self):
        self._update_tray_tooltip()
        self.grid.running = set(self.sessions)
        self.grid.viewport().update()
        self.refresh_game_list(self._filtered())
        if self.page.game:
            self.page.set_running(self.page.game.id in self.sessions)

    def _on_failed(self, game_id: str, msg: str):
        self.sessions.pop(game_id, None)
        self._update_running_ui()
        QMessageBox.warning(self, "Can't start game", msg)

    def _on_needs_admin(self, game_id: str):
        self.sessions.pop(game_id, None)
        self._update_running_ui()
        g = self.library.get(game_id)
        if not g:
            return
        if QMessageBox.question(
                self, "Administrator rights needed",
                f"{g.name} asks to be run as administrator.\n\n"
                "Start it as administrator? Windows will ask for permission each time. "
                "This is remembered for this game (change it under Edit).") == QMessageBox.Yes:
            g.run_as_admin = True
            self.library.save()
            self.play(game_id)

    def _on_cancelled(self, game_id: str):
        self.sessions.pop(game_id, None)
        self._update_running_ui()
        self.statusBar().showMessage("Launch cancelled.", 6000)

    def _on_unlock(self, game_id: str, api_name: str, when: int):
        g = self.library.get(game_id)
        if not g:
            return
        achset = AchievementSet(game_id)
        ach = achset.unlock(api_name, when, source="auto")
        if not ach:
            return
        achset.save()
        self._update_counts(g, achset)
        if not ach.excluded:     # still recorded, but no popup for achievements you excluded
            self.toasts.show(ach.title, g.name, achset.icon_path(ach))
        self._refresh_game(g)

    def exclude_achievements(self, game_id: str, names: list, excluded: bool):
        g = self.library.get(game_id)
        if not g:
            return
        achset = AchievementSet(game_id)
        n = achset.set_excluded(names, excluded)
        if not n:
            return
        achset.save()
        self._update_counts(g, achset)
        self._refresh_game(g)
        self.statusBar().showMessage(
            f"Excluded {n} achievement(s). Find them under the Excluded filter." if excluded
            else f"Included {n} achievement(s) again.", 7000)

    def delete_achievements(self, game_id: str, names: list):
        g = self.library.get(game_id)
        if not g or not names:
            return
        n = len(names)
        if QMessageBox.question(
                self, "Delete permanently",
                f"Permanently delete {n} achievement(s) from {g.name}?\n\n"
                "They disappear from the list and your progress, and won't come back when "
                "refreshing data from Steam.") != QMessageBox.Yes:
            return
        achset = AchievementSet(game_id)
        achset.delete(names)
        achset.save()
        self._update_counts(g, achset)
        self._refresh_game(g)
        self.statusBar().showMessage(f"Deleted {n} achievement(s) from {g.name}.", 7000)

    def restore_deleted(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        achset = AchievementSet(game_id)
        n = len(achset.deleted)
        if not n or QMessageBox.question(
                self, "Restore deleted achievements",
                f"Bring back the {n} achievement(s) you deleted from {g.name}?\n\n"
                "They're downloaded from Steam again.") != QMessageBox.Yes:
            return
        achset.deleted = []
        achset.save()
        self.fetch_steam_data(g.id)

    def set_achievements(self, game_id: str, names: list, unlocked: bool):
        g = self.library.get(game_id)
        if not g:
            return
        achset = AchievementSet(game_id)
        for name in names:
            if unlocked:
                achset.unlock(name, source="manual")
            else:
                achset.lock(name)
        achset.save()
        self._update_counts(g, achset)
        self._refresh_game(g)

    def set_achievement(self, game_id: str, api_name: str, unlocked: bool):
        g = self.library.get(game_id)
        if not g:
            return
        achset = AchievementSet(game_id)
        if unlocked:
            achset.unlock(api_name, source="manual")
        else:
            achset.lock(api_name)
        achset.save()
        self._update_counts(g, achset)
        self._refresh_game(g)

    def _sync_unlocks_async(self, g: Game):
        """Check the game's saves in the background, then apply any new unlocks."""
        if not tracking.describe(g):
            return
        run_async(lambda: tracking.read_unlocks(g), lambda found: self._apply_unlocks(g, found))

    def _apply_unlocks(self, g: Game, found: dict, refresh: bool = True):
        achset = AchievementSet(g.id)
        if not achset.total:
            return
        changed = False
        for name, when in found.items():
            changed |= achset.unlock(name, when or None, source="auto") is not None
        if changed:
            achset.save()
            self._update_counts(g, achset)
            if refresh:
                self._refresh_game(g)
            else:
                self.library.save()

    def _sync_unlocks(self, g: Game, refresh: bool = True):
        """Quietly import unlocks made while GameKeeper wasn't watching
        (e.g. progress from before the game was added)."""
        if tracking.describe(g):
            self._apply_unlocks(g, tracking.read_unlocks(g), refresh)

    @staticmethod
    def _update_counts(g: Game, achset: AchievementSet):
        g.achievements_total = achset.total
        g.achievements_unlocked = achset.unlocked_count

    # ------------------------------------------------------------------ #
    # steam
    # ------------------------------------------------------------------ #
    def fetch_game_data(self, game_id: str):
        """Refresh artwork and achievements from wherever this kind of game gets them."""
        g = self.library.get(game_id)
        if not g:
            return
        if g.platform == "retro":
            self.fetch_retro_data(game_id)
        elif g.platform == "android":
            self.fetch_android_data(game_id)
        else:
            self.fetch_steam_data(game_id)

    def fetch_retro_data(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        if not (self.settings.ra_username and self.settings.ra_api_key):
            QMessageBox.information(self, "RetroAchievements", "Add your RetroAchievements username and Web API "
                                    "key under Settings first.")
            return
        if not g.ra_game_id:
            QMessageBox.information(self, "RetroAchievements", "Link this game to RetroAchievements under "
                                    "Edit game first.")
            return
        self.statusBar().showMessage(f"Pulling RetroAchievements data for {g.name}...")
        settings = self.settings

        def done(achset):
            g.achievements_total, g.achievements_unlocked = achset.total, achset.unlocked_count
            self._refresh_game(g)
            self.statusBar().showMessage(f"{g.name}: box art updated, {achset.total} achievements.", 8000)

        run_async(lambda progress: retroach.pull_game(g, settings, progress), done,
                  lambda e: self._error("Couldn't pull RetroAchievements data", e),
                  lambda d, t: self.statusBar().showMessage(f"Downloading badges for {g.name}... {d}/{t}"))

    def fetch_android_data(self, game_id: str, info: dict | None = None):
        g = self.library.get(game_id)
        if not g or not g.package:
            return
        self.statusBar().showMessage(f"Getting {g.name} from Google Play...")
        run_async(lambda: android.pull_artwork(g, info),
                  lambda _: (self._artwork_changed(g), self.statusBar().showMessage(f"{g.name}: artwork updated.", 6000)),
                  lambda e: self._error("Couldn't get the game from Google Play", e))

    def fetch_steam_data(self, game_id: str):
        g = self.library.get(game_id)
        if not g or not g.appid:
            return
        self.statusBar().showMessage(f"Pulling Steam data for {g.name}...")
        settings = self.settings

        def job(progress):
            steam.download_artwork(g, force=True)
            badges.fetch_badge(g)
            try:
                achset = steam.fetch_achievements(g, settings, progress)
                return achset.total, achset.unlocked_count, None
            except steam.SteamError as e:
                return 0, 0, str(e)

        def done(result):
            total, unlocked, err = result
            if total:
                g.achievements_total, g.achievements_unlocked = total, unlocked
            self._sync_unlocks(g, refresh=False)
            self._refresh_game(g)
            msg = f"{g.name}: cover art updated" + (f", {total} achievements." if total else ".")
            self.statusBar().showMessage(msg, 8000)
            if err:
                QMessageBox.information(self, "Achievements", err)

        def progress(d, t):
            self.statusBar().showMessage(f"Downloading achievement icons for {g.name}... {d}/{t}")

        run_async(job, done, lambda e: self._error("Couldn't pull Steam data", e), progress)

    def import_steam(self, game_id: str):
        g = self.library.get(game_id)
        if not g:
            return
        self.statusBar().showMessage("Importing from Steam...")
        settings = self.settings

        def done(result):
            new, playtime = result
            g.steam_playtime = playtime
            achset = AchievementSet(g.id)
            self._update_counts(g, achset)
            self._refresh_game(g)
            self.statusBar().clearMessage()
            QMessageBox.information(
                self, "Imported from Steam",
                f"{len(new)} achievement(s) newly marked as unlocked.\n"
                f"Steam playtime: {playtime // 3600} h {playtime % 3600 // 60} min "
                "(shown on top of time played here).")

        run_async(lambda: steam.import_progress(g, settings), done,
                  lambda e: self._error("Import failed", e))

    # ------------------------------------------------------------------ #
    def open_settings(self):
        def test(sound, secs, style="trophy", volume=70):
            t = self.toasts
            old = (t.enabled_sound, t.seconds, t.sound_style, t.volume)
            t.enabled_sound, t.seconds, t.sound_style, t.volume = sound, secs, style, volume
            t.show("Test achievement", "This is how unlocks will look")
            t.enabled_sound, t.seconds, t.sound_style, t.volume = old

        if SettingsDialog(self.settings, self, test_popup=test).exec():
            self._apply_settings()

    def _apply_settings(self):
        self.toasts.enabled_sound = self.settings.toast_sound
        self.toasts.seconds = self.settings.toast_seconds
        self.toasts.sound_style = self.settings.toast_sound_style
        self.toasts.volume = self.settings.toast_volume

    def _error(self, title: str, msg: str):
        self.statusBar().clearMessage()
        QMessageBox.warning(self, title, msg)

    # ------------------------------------------------------------------ #
    # system tray
    # ------------------------------------------------------------------ #
    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip("GameKeeper")
        self.tray_menu = QMenu()
        self.tray_menu.aboutToShow.connect(self._fill_tray_menu)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _fill_tray_menu(self):
        m = self.tray_menu
        m.clear()
        m.addAction("Open GameKeeper", self.bring_to_front)
        recent = sorted((g for g in self.library.games if g.last_played), key=lambda g: -g.last_played)[:6]
        if recent:
            m.addSeparator()
            head = m.addAction("PLAY")
            head.setEnabled(False)
            for g in recent:
                label = f"{g.name}  (running)" if g.id in self.sessions else g.name
                a = m.addAction(QIcon(icon_pixmap(g, 16)), label, lambda gid=g.id: self.play(gid))
                a.setEnabled(g.id not in self.sessions)
        m.addSeparator()
        m.addAction("Quit GameKeeper", self.quit_app)

    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.hide()
            else:
                self.bring_to_front()

    def bring_to_front(self):
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    def _update_tray_tooltip(self):
        if self.tray:
            names = [self.library.get(i).name for i in self.sessions if self.library.get(i)]
            self.tray.setToolTip("GameKeeper" + (f" - playing {', '.join(names)}" if names else ""))

    def quit_app(self):
        self._quitting = True
        self.close()

    def closeEvent(self, e):
        self.settings.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.settings.save()
        if self.tray and self.settings.close_to_tray and not getattr(self, "_quitting", False):
            e.ignore()
            self.hide()
            if not self.settings.tray_hint_shown:
                self.settings.tray_hint_shown = True
                self.settings.save()
                self.tray.showMessage("GameKeeper is still running",
                                      "It keeps tracking your games from the tray. Right-click the "
                                      "tray icon to quit.", app_icon(), 6000)
            return
        if self.sessions:
            names = ", ".join(self.library.get(i).name for i in self.sessions if self.library.get(i))
            if QMessageBox.question(
                    self, "Game still running",
                    f"{names} is still running. Quitting GameKeeper stops tracking its playtime "
                    "and achievements for this session.\n\nQuit anyway?") != QMessageBox.Yes:
                e.ignore()
                self._quitting = False
                return
            for gid, s in self.sessions.items():
                s.blockSignals(True)
                s.stop_tracking()
                s.wait(3000)
                g = self.library.get(gid)
                if g and s.last_checkpoint:   # keep the time since the last checkpoint
                    g.playtime += int(time.time() - s.last_checkpoint)
        self.library.save()
        e.accept()
        if self.tray:
            self.tray.hide()
        QApplication.quit()
