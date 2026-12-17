"""The page for a single game: banner, play bar, achievements, review, details."""
from __future__ import annotations

import datetime as dt
import os
import time

from PySide6.QtCore import QEasingCurve, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor, QFont, QLinearGradient, QPainter, QPixmap, QStandardItem, QStandardItemModel,
)
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListView, QMenu,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QStyle,
    QStyledItemDelegate,
    QVBoxLayout, QWidget,
)

from .. import badges, tracking
from ..platforms import SYSTEMS, Emulators, launch_problem
from ..runner import format_playtime
from ..storage import Achievement, AchievementSet, Game
from . import style
from .flow import FlowLayout
from .fx import animate_progress, fade_in, repolish
from . import badge_art
from .rating import StarRating, format_rating

ROLE_ACH = Qt.UserRole + 1
ROW_H = 80
ICON = 60
SORTS = ["Unlocked first", "Recently unlocked", "Rarest first", "Most common first", "A - Z"]
RATING_WORDS = {1: "Terrible", 2: "Bad", 3: "Poor", 4: "Below average", 5: "Average", 6: "Decent",
                7: "Good", 8: "Great", 9: "Amazing", 10: "Masterpiece"}


def _date(ts: int, with_time: bool = True) -> str:
    if not ts:
        return "-"
    d = dt.datetime.fromtimestamp(ts)
    return d.strftime("%d %b %Y @ %H:%M") if with_time else d.strftime("%d %b %Y")


def _clock(seconds: int) -> str:
    h, rem = divmod(max(seconds, 0), 3600)
    return f"{h}:{rem // 60:02d}:{rem % 60:02d}"


def rarity_color(pct: float | None) -> str:
    if pct is None:
        return style.MUTED
    if pct < 5:
        return style.GOLD
    if pct < 15:
        return "#b78cff"
    if pct < 35:
        return style.ACCENT
    return style.MUTED


def _hint_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(f"color: {style.MUTED}; font-size: 12px;")
    return lbl


def _card(title: str = "") -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setObjectName("Card")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(18, 14, 18, 16)
    lay.setSpacing(10)
    if title:
        t = QLabel(title)
        t.setObjectName("CardTitle")
        lay.addWidget(t)
    return w, lay


# --------------------------------------------------------------------------- #
# Banner
# --------------------------------------------------------------------------- #
def _stamp(path) -> tuple:
    try:
        return (str(path), path.stat().st_mtime_ns)
    except (OSError, AttributeError):
        return (str(path), 0)



TROPHY_COLORS = {"platinum": "#9fb7d9", "gold": "#e5b53b", "silver": "#c3c7cc", "bronze": "#c97b3d"}

class Hero(QWidget):
    """Banner artwork with the game's logo (or its name) in the corner.

    When a game opens, the artwork settles from a slight zoom and the logo
    fades in.
    """

    ZOOM = 1.07

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pm = QPixmap()
        self._scaled = QPixmap()
        self.logo = QPixmap()
        self.title = ""
        self._key = None
        self._t = 1.0                     # 0 -> 1 as the opening animation plays
        self._anim = QVariantAnimation(self, duration=1100, easingCurve=QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._step)

    def _step(self, v):
        self._t = float(v)
        self.update()

    def play_intro(self):
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def set_game(self, game: Game):
        """Load the game's banner and logo; reloads only when the files changed."""
        hero = game.hero_path if game.hero_path.exists() else game.cover_path
        key = (_stamp(hero), _stamp(game.logo_path))
        self.title = game.name
        if key != self._key:
            self._key = key
            self.pm = QPixmap(str(hero)) if hero.exists() else QPixmap()
            self.logo = QPixmap(str(game.logo_path)) if game.logo_path.exists() else QPixmap()
            self._scaled = QPixmap()
            self.play_intro()
        self.update()

    def resizeEvent(self, e):
        self._scaled = QPixmap()
        super().resizeEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect()
        p.fillRect(r, QColor(style.BG_DEEP))
        if not self.pm.isNull():
            if self._scaled.isNull():    # scaled once, a little oversized for the zoom
                big = r.size() * self.ZOOM
                self._scaled = self.pm.scaled(big, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            pm = self._scaled
            zoom = self.ZOOM - (self.ZOOM - 1.0) * self._t          # 1.07 -> 1.0
            w, h = pm.width() * zoom / self.ZOOM, pm.height() * zoom / self.ZOOM
            p.save()
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF((r.width() - w) / 2, (r.height() - h) / 3, w, h), pm, QRectF(pm.rect()))
            p.restore()
        g = QLinearGradient(0, 0, 0, r.height())
        g.setColorAt(0, QColor(0, 0, 0, 30))
        g.setColorAt(0.6, QColor(0, 0, 0, 60))
        g.setColorAt(1, QColor(0, 0, 0, 170))
        p.fillRect(r, g)
        p.setOpacity(min(1.0, 0.2 + self._t * 1.4))     # logo / title fade in
        if not self.logo.isNull():
            max_w = min(r.width() * 0.42, 460)
            max_h = r.height() * 0.5
            lg = self.logo.scaled(int(max_w), int(max_h), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawPixmap(32, r.height() - lg.height() - 22, lg)
        elif self.title:
            f = QFont(self.font())
            f.setPixelSize(40 if r.width() > 900 else 30)
            f.setBold(True)
            p.setFont(f)
            tr = QRect(32, r.height() - 90, r.width() - 64, 70)
            p.setPen(QColor(0, 0, 0, 160))
            p.drawText(tr.translated(0, 2), Qt.AlignLeft | Qt.AlignBottom, self.title)
            p.setPen(QColor("white"))
            p.drawText(tr, Qt.AlignLeft | Qt.AlignBottom, self.title)


class Stat(QWidget):
    def __init__(self, label: str):
        super().__init__()
        self.setObjectName("Stat")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 0, 14, 0)
        lay.setSpacing(2)
        self.label = QLabel(label)
        self.label.setStyleSheet(f"color: {style.MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px;")
        self.value = QLabel()
        self.value.setStyleSheet(f"color: {style.TEXT}; font-size: 13px;")
        self.value.setTextFormat(Qt.RichText)
        lay.addWidget(self.label)
        lay.addWidget(self.value)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedSize(120, 4)
        self.bar.hide()
        lay.addWidget(self.bar)


# --------------------------------------------------------------------------- #
# Achievement list (only visible rows are painted)
# --------------------------------------------------------------------------- #
class AchievementDelegate(QStyledItemDelegate):
    def __init__(self, page: "GamePage"):
        super().__init__(page)
        self.page = page
        self._icons: dict[str, QPixmap] = {}

    def clear_cache(self):
        self._icons.clear()

    def _icon(self, ach: Achievement) -> QPixmap | None:
        path = self.page.achset.icon_path(ach) if self.page.achset else None
        if not path:
            return None
        key = str(path)
        if key not in self._icons:
            pm = QPixmap(key)
            self._icons[key] = pm.scaled(ICON, ICON, Qt.KeepAspectRatio, Qt.SmoothTransformation) if not pm.isNull() else pm
        return self._icons[key]

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_H)

    def paint(self, p: QPainter, option, index):
        ach: Achievement = index.data(ROLE_ACH)
        if ach is None:
            return
        page = self.page
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = option.rect.adjusted(0, 2, -6, -2)
        hovered = option.state & QStyle.State_MouseOver
        selected = option.state & QStyle.State_Selected
        locked = not ach.unlocked
        p.fillRect(r, QColor(style.PANEL_2 if hovered or selected else style.PANEL))
        if selected:
            p.fillRect(QRect(r.x(), r.y(), 3, r.height()), QColor(style.ACCENT_2))
        if ach.excluded:
            p.setOpacity(0.55)

        # rarity bar along the bottom
        if ach.global_percent is not None:
            w = int(r.width() * min(ach.global_percent, 100) / 100)
            c = QColor(style.ACCENT)
            c.setAlpha(60)
            p.fillRect(QRect(r.x(), r.bottom() - 2, w, 3), c)

        ir = QRect(r.x() + 10, r.y() + (r.height() - ICON) // 2, ICON, ICON)
        pm = self._icon(ach)
        if pm and not pm.isNull():
            p.drawPixmap(ir, pm)
        else:
            p.fillRect(ir, QColor(style.BG_DEEP))
            f = p.font()
            f.setPixelSize(22)
            p.setFont(f)
            p.setPen(QColor(style.MUTED))
            p.drawText(ir, Qt.AlignCenter, "?" if locked else "★")

        right_w = 200 if r.width() > 600 else 120
        rr = QRect(r.right() - right_w - 14, r.y() + 8, right_w, r.height() - 16)
        small = QFont(p.font())
        small.setPixelSize(12)
        p.setFont(small)
        lines: list[tuple[str, str]] = []
        if ach.excluded:
            lines.append(("excluded", style.MUTED))
        if ach.grade in TROPHY_COLORS:
            lines.append((f"\u25c6 {ach.grade.capitalize()} trophy", TROPHY_COLORS[ach.grade]))
        if ach.unlocked:
            lines.append(("Unlocked " + _date(ach.unlock_time, with_time=right_w > 150), style.TEXT))
            if ach.source in ("steam", "manual"):
                lines.append(({"steam": "imported from Steam", "manual": "unlocked by hand"}[ach.source], style.MUTED))
        elif ach.api_name in page.manual and page.tracked:
            lines.append(("unlock by hand", style.MUTED))
        pts = "" if ach.excluded else f"{badges.achievement_points(ach.global_percent)} pts"
        if ach.global_percent is not None:
            lines.append((f"{ach.global_percent:.1f}% of players" + (f"  \u00b7  {pts}" if pts else ""),
                          rarity_color(ach.global_percent)))
        elif pts:
            lines.append((pts, style.MUTED))
        lh = 17
        y = rr.y() + (rr.height() - lh * len(lines)) // 2
        for text, color in lines:
            p.setPen(QColor(color))
            p.drawText(QRect(rr.x(), y, rr.width(), lh), Qt.AlignRight | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(text, Qt.ElideRight, rr.width()))
            y += lh

        secret = ach.hidden and locked and not page.reveal.isChecked()
        tx = ir.right() + 16
        tw = rr.x() - tx - 10
        title = QFont(p.font())
        title.setPixelSize(15)
        title.setBold(True)
        p.setFont(title)
        p.setPen(QColor(style.MUTED if locked else style.TEXT_BRIGHT))
        t = "Hidden achievement" if secret else ach.title
        p.drawText(QRect(tx, r.y() + 14, tw, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(t, Qt.ElideRight, tw))
        desc = QFont(p.font())
        desc.setPixelSize(13)
        desc.setBold(False)
        p.setFont(desc)
        p.setPen(QColor(style.MUTED))
        d = "Details are revealed once unlocked." if secret else (ach.description or "")
        dr = QRect(tx, r.y() + 37, tw, r.height() - 44)
        p.setClipRect(dr)
        p.drawText(dr, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, d)
        p.restore()


class AchievementList(QListView):
    context = Signal(object, object)       # [Achievement], global pos

    def __init__(self, page: "GamePage"):
        super().__init__(page)
        self.setObjectName("AchList")
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(28)
        # Ctrl+click / Shift+click to pick several, then right-click
        self.setSelectionMode(QListView.ExtendedSelection)
        self.setFocusPolicy(Qt.ClickFocus)
        self.model_ = QStandardItemModel(self)
        self.setModel(self.model_)
        self.delegate = AchievementDelegate(page)
        self.setItemDelegate(self.delegate)

    def set_items(self, items: list[Achievement]):
        self.model_.clear()
        for a in items:
            it = QStandardItem()
            it.setData(a, ROLE_ACH)
            it.setEditable(False)
            self.model_.appendRow(it)

    def contextMenuEvent(self, e):
        idx = self.indexAt(e.pos())
        if not idx.isValid():
            return
        sel = self.selectionModel()
        if not sel.isSelected(idx):          # right-clicking outside the selection picks just that row
            sel.select(idx, sel.SelectionFlag.ClearAndSelect)
        chosen = [i.data(ROLE_ACH) for i in sorted(sel.selectedIndexes(), key=lambda i: i.row())]
        self.context.emit(chosen, e.globalPos())

    def shown(self) -> list[Achievement]:
        return [self.model_.item(i).data(ROLE_ACH) for i in range(self.model_.rowCount())]


# --------------------------------------------------------------------------- #
class GamePage(QWidget):
    back = Signal()
    play = Signal(str)
    edit = Signal(str)
    fetch_data = Signal(str)
    import_steam = Signal(str)
    remove = Signal(str)
    toggle_favorite = Signal(str)
    open_folder = Signal(str)
    achievement_toggled = Signal(str, str, bool)   # game id, api name, unlocked
    reset_achievements = Signal(str, str)          # game id, "manual" | "all"
    achievements_set = Signal(str, list, bool)     # game id, api names, unlocked
    achievements_excluded = Signal(str, list, bool)  # game id, api names, excluded
    achievements_deleted = Signal(str, list)       # game id, api names
    restore_deleted = Signal(str)
    edit_achievements = Signal(str)                # game id: edit your own achievement list
    refresh_exophase = Signal(str)                 # game id: re-import its list from its Exophase page
    review_saved = Signal(str, float, str)         # game id, rating, review text
    notes_saved = Signal(str, str)
    craft_badge = Signal(str)
    set_artwork = Signal(str, str)                 # game id, "cover" | "hero" | "logo" | "icon"
    reset_artwork = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.game: Game | None = None
        self.achset: AchievementSet | None = None
        self.manual: dict[str, str] = {}
        self.tracked = False
        self.session_start_fn = lambda game_id: 0.0
        self._timer = QTimer(self, interval=1000, timeout=self._tick)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- banner ----
        self.hero = Hero()
        hl = QVBoxLayout(self.hero)
        hl.setContentsMargins(20, 14, 20, 14)
        backbtn = QPushButton("‹  Back")
        backbtn.setToolTip("Back to library (Esc)")
        backbtn.setCursor(Qt.PointingHandCursor)
        backbtn.setStyleSheet("QPushButton { background: rgba(0,0,0,120); color: white; padding: 6px 12px; "
                              "border: none; border-radius: 3px; }"
                              "QPushButton:hover { background: rgba(0,0,0,190); }")
        backbtn.clicked.connect(self.back)
        hl.addWidget(backbtn, 0, Qt.AlignLeft)
        hl.addStretch()
        outer.addWidget(self.hero)

        # ---- play bar ----
        self.playbar = QWidget()
        self.playbar.setObjectName("PlayBar")
        pb = QHBoxLayout(self.playbar)
        pb.setContentsMargins(24, 14, 24, 14)
        pb.setSpacing(18)
        self.play_btn = QPushButton("▶  PLAY")
        self.play_btn.setObjectName("Play")
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setMinimumWidth(180)
        self.play_btn.clicked.connect(lambda: self.game and self.play.emit(self.game.id))
        self.locate_btn = QPushButton("LOCATE GAME")
        self.locate_btn.setObjectName("Locate")
        self.locate_btn.setToolTip("The game's files weren't found. Point GameKeeper to their new location.")
        self.locate_btn.setCursor(Qt.PointingHandCursor)
        self.locate_btn.clicked.connect(lambda: self.game and self.edit.emit(self.game.id))
        pb.addWidget(self.play_btn)
        pb.addWidget(self.locate_btn)
        stats = QWidget()
        stats.setObjectName("StatsRow")
        stats.setStyleSheet("#StatsRow { background: transparent; }")
        self.flow = FlowLayout(stats, spacing=14)
        self.stat_last = Stat("LAST PLAYED")
        self.stat_time = Stat("PLAY TIME")
        self.stat_ach = Stat("ACHIEVEMENTS")
        self.stat_rating = Stat("YOUR RATING")
        for w in (self.stat_last, self.stat_time, self.stat_ach, self.stat_rating):
            w.setStyleSheet("#Stat { background: transparent; }")
            self.flow.addWidget(w)
        pb.addWidget(stats, 1)
        self.fav_btn = QPushButton("☆")
        self.fav_btn.setObjectName("IconButton")
        self.fav_btn.setCursor(Qt.PointingHandCursor)
        self.fav_btn.clicked.connect(lambda: self.game and self.toggle_favorite.emit(self.game.id))
        self.more_btn = QPushButton("⚙")
        self.more_btn.setObjectName("IconButton")
        self.more_btn.setToolTip("Manage")
        self.more_btn.setCursor(Qt.PointingHandCursor)
        self.more_btn.clicked.connect(self._manage_menu)
        pb.addWidget(self.fav_btn, 0, Qt.AlignVCenter)
        pb.addWidget(self.more_btn, 0, Qt.AlignVCenter)
        outer.addWidget(self.playbar)

        # ---- tabs ----
        tabs = QWidget()
        tabs.setObjectName("Tabs")
        tl = QHBoxLayout(tabs)
        tl.setContentsMargins(24, 6, 24, 0)
        tl.setSpacing(0)
        self.tab_group = QButtonGroup(self)
        for i, name in enumerate(("ACHIEVEMENTS", "BADGE", "REVIEW", "DETAILS")):
            b = QPushButton(name)
            b.setObjectName("Tab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.tab_group.addButton(b, i)
            tl.addWidget(b)
        tl.addStretch()
        self.tab_group.button(0).setChecked(True)
        self.tab_group.idClicked.connect(self._switch_tab)
        outer.addWidget(tabs)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_achievements())
        self.pages.addWidget(self._build_badge())
        self.pages.addWidget(self._build_review())
        self.pages.addWidget(self._build_details())
        outer.addWidget(self.pages, 1)

    # ------------------------------------------------------------------ #
    def _build_achievements(self) -> QWidget:
        sec = QWidget()
        sl = QVBoxLayout(sec)
        sl.setContentsMargins(24, 14, 18, 0)
        sl.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.ach_title = QLabel()
        self.ach_title.setTextFormat(Qt.RichText)
        top.addWidget(self.ach_title)
        top.addStretch()
        self.tools = QWidget()
        tl = QHBoxLayout(self.tools)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(8)
        seg_box = QWidget()
        seg_box.setObjectName("Segmented")
        sbl = QHBoxLayout(seg_box)
        sbl.setContentsMargins(1, 1, 1, 1)      # the chosen part fills its slot, edge to edge
        sbl.setSpacing(0)
        self.seg = QButtonGroup(self)
        for i, name in enumerate(("All", "Unlocked", "Locked", "Excluded")):
            b = QPushButton(name)
            # never narrower than the label, but take up any spare width and the full height, so the
            # buttons always tile the switch and the chosen part fills its slot edge to edge
            b.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Expanding)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            self.seg.addButton(b, i)
            sbl.addWidget(b)
        self.seg.button(3).setToolTip("Achievements you've left out of this game's list and progress")
        self.seg.button(0).setChecked(True)
        self.seg.idClicked.connect(lambda _: self.refresh_achievements())
        seg_box.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)     # hug its buttons
        tl.addWidget(seg_box)
        self.sort = QComboBox()
        self.sort.addItems(SORTS)
        self.sort.currentIndexChanged.connect(self.refresh_achievements)
        tl.addWidget(self.sort)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find achievement...")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(190)
        self.search.textChanged.connect(self.refresh_achievements)
        tl.addWidget(self.search)
        self.reveal = QCheckBox("Show hidden")
        self.reveal.toggled.connect(lambda _: self.list.viewport().update())
        tl.addWidget(self.reveal)
        top.addWidget(self.tools)
        sl.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        sl.addWidget(self.bar)
        self.notice = QLabel()
        self.notice.setObjectName("Notice")
        self.notice.setWordWrap(True)
        sl.addWidget(self.notice)
        self.notice_btn = QPushButton()
        self.notice_btn.setObjectName("Primary")
        self.notice_btn.clicked.connect(self._notice_action)
        sl.addWidget(self.notice_btn, 0, Qt.AlignLeft)
        self.list = AchievementList(self)
        self.list.context.connect(self._ach_menu)
        sl.addWidget(self.list, 1)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet(f"color: {style.MUTED}; padding: 30px;")
        sl.addWidget(self.empty, 1)
        return sec

    def _build_review(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(24, 16, 24, 24)
        v.setSpacing(14)
        card, cl = _card("YOUR RATING")
        row = QHBoxLayout()
        self.stars = StarRating(28)
        self.stars.changed.connect(self._rating_preview)
        self.rating_word = QLabel()
        self.rating_word.setStyleSheet(f"color: {style.TEXT_BRIGHT}; font-size: 16px; font-weight: 700;")
        row.addWidget(self.stars)
        row.addSpacing(14)
        row.addWidget(self.rating_word)
        row.addStretch()
        cl.addLayout(row)
        v.addWidget(card)

        card2, cl2 = _card("YOUR REVIEW")
        self.review_edit = QPlainTextEdit()
        self.review_edit.setPlaceholderText("What did you think? What stood out, what didn't, would you replay it?")
        self.review_edit.setMinimumHeight(180)
        cl2.addWidget(self.review_edit, 1)
        brow = QHBoxLayout()
        save = QPushButton("Save review")
        save.setObjectName("Primary")
        save.setCursor(Qt.PointingHandCursor)
        save.clicked.connect(self._save_review)
        clear = QPushButton("Delete review")
        clear.clicked.connect(self._delete_review)
        self.review_status = QLabel()
        self.review_status.setStyleSheet(f"color: {style.MUTED}; font-size: 12px;")
        brow.addWidget(save)
        brow.addWidget(clear)
        brow.addSpacing(10)
        brow.addWidget(self.review_status)
        brow.addStretch()
        cl2.addLayout(brow)
        v.addWidget(card2, 1)
        return scroll

    def _build_badge(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(24, 16, 24, 24)
        v.setSpacing(14)

        card, cl = _card("YOUR BADGE")
        top = QHBoxLayout()
        top.setSpacing(20)
        self.badge_big = QLabel()
        self.badge_big.setFixedSize(112, 112)
        self.badge_big.setAlignment(Qt.AlignCenter)
        top.addWidget(self.badge_big)
        info = QVBoxLayout()
        info.setSpacing(6)
        self.badge_title = QLabel()
        self.badge_title.setStyleSheet(f"color: {style.TEXT_BRIGHT}; font-size: 18px; font-weight: 700;")
        self.badge_sub = QLabel()
        self.badge_sub.setStyleSheet(f"color: {style.MUTED};")
        self.badge_points = QLabel()
        self.badge_points.setTextFormat(Qt.RichText)
        self.badge_bar = QProgressBar()
        self.badge_bar.setTextVisible(False)
        self.badge_bar.setFixedHeight(6)
        self.craft_btn = QPushButton()
        self.craft_btn.setObjectName("Play")
        self.craft_btn.setCursor(Qt.PointingHandCursor)
        self.craft_btn.clicked.connect(lambda: self.game and self.craft_badge.emit(self.game.id))
        info.addStretch()
        info.addWidget(self.badge_title)
        info.addWidget(self.badge_sub)
        info.addSpacing(4)
        info.addWidget(self.badge_points)
        info.addWidget(self.badge_bar)
        info.addSpacing(6)
        info.addWidget(self.craft_btn, 0, Qt.AlignLeft)
        info.addStretch()
        top.addLayout(info, 1)
        cl.addLayout(top)
        v.addWidget(card)

        card2, cl2 = _card("BADGE LEVELS")
        row = QHBoxLayout()
        row.setSpacing(10)
        self.badge_slots = []
        for lvl in range(1, badges.MAX_LEVEL + 1):
            slot = QWidget()
            slot.setObjectName("BadgeSlot")
            sl = QVBoxLayout(slot)
            sl.setContentsMargins(8, 10, 8, 10)
            sl.setSpacing(4)
            img = QLabel()
            img.setFixedSize(80, 80)
            img.setAlignment(Qt.AlignCenter)
            name = QLabel()
            name.setAlignment(Qt.AlignCenter)
            name.setWordWrap(True)
            meta = QLabel()
            meta.setAlignment(Qt.AlignCenter)
            meta.setStyleSheet(f"color: {style.MUTED}; font-size: 11px;")
            sl.addWidget(img, 0, Qt.AlignHCenter)
            sl.addWidget(name)
            sl.addWidget(meta)
            row.addWidget(slot, 1)
            self.badge_slots.append((slot, img, name, meta))
        cl2.addLayout(row)
        cl2.addWidget(_hint_label(
            "Points come from this game's achievements: rarer ones are worth more (10 to 50). "
            "Each level costs a fifth of the game's points, so every achievement together is "
            "exactly enough for level 5. Each level you craft gives 100 profile XP."))
        v.addWidget(card2)
        v.addStretch()
        return scroll

    def refresh_badge(self):
        g = self.game
        if not g:
            return
        prog = badges.BadgeProgress(g)
        lvl = prog.level
        if lvl:
            self.badge_big.setPixmap(badge_art.badge_pixmap(g, lvl, 112))
            self.badge_title.setText(badge_art.level_name(g, lvl))
            self.badge_sub.setText(f"Level {lvl} badge  \u00b7  {lvl * badges.XP_PER_LEVEL} XP")
        else:
            self.badge_big.setPixmap(badge_art.badge_pixmap(g, 1, 112, locked=True))
            self.badge_title.setText("No badge yet")
            self.badge_sub.setText("Earn achievement points to craft your first level.")
        if not prog.total:
            self.badge_points.setText(f"<span style='color:{style.MUTED}'>This game has no achievement list yet, "
                                      "so it has no points to earn.</span>")
            self.badge_bar.hide()
            self.craft_btn.hide()
        else:
            self.badge_points.setText(
                f"<b style='color:{style.GOLD}'>{prog.available}</b> points available"
                f"<span style='color:{style.MUTED}'>  \u00b7  earned {prog.earned} of {prog.total}</span>")
            self.badge_bar.show()
            self.craft_btn.show()
            if lvl >= badges.MAX_LEVEL:
                self.badge_bar.setMaximum(1)
                self.badge_bar.setValue(1)
                self.craft_btn.setText("MAX LEVEL")
                self.craft_btn.setEnabled(False)
            else:
                animate_progress(self.badge_bar, max(0, min(prog.available, prog.next_cost)), max(prog.next_cost, 1))
                self.craft_btn.setText(f"CRAFT LEVEL {lvl + 1}  \u00b7  {prog.next_cost} PTS")
                self.craft_btn.setEnabled(prog.can_craft)
                self.craft_btn.setToolTip("" if prog.can_craft else
                                          f"You need {prog.next_cost - prog.available} more points.")
        for i, (slot, img, name, meta) in enumerate(self.badge_slots, start=1):
            crafted = i <= lvl
            img.setPixmap(badge_art.badge_pixmap(g, i, 80, locked=not crafted))
            name.setText(badge_art.level_name(g, i))
            name.setStyleSheet(f"color: {style.TEXT_BRIGHT if crafted else style.MUTED}; font-weight: 600;")
            when = g.badge_crafted[i - 1] if crafted and i - 1 < len(g.badge_crafted) else 0
            meta.setText(f"Level {i}  \u00b7  " + (f"crafted {_date(when, with_time=False)}" if when else
                                                    ("crafted" if crafted else f"{prog.cost_to_reach(i) - prog.cost_to_reach(i - 1)} pts")))
            border = style.GOLD if crafted else (style.ACCENT if i == lvl + 1 and prog.can_craft else style.BORDER)
            slot.setStyleSheet(f"#BadgeSlot {{ background: {style.BG_DEEP}; border: 1px solid {border}; border-radius: 3px; }}")

    def _build_details(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(24, 16, 24, 24)
        v.setSpacing(14)
        card, cl = _card("GAME INFO")
        self.info = QFormLayout()
        self.info.setHorizontalSpacing(24)
        self.info.setVerticalSpacing(8)
        self.info_labels: dict[str, QLabel] = {}
        for key in ("Added", "First played", "Last played", "Played in GameKeeper", "Imported from Steam",
                    "Collections", "Steam app", "Executable", "Folder"):
            val = QLabel()
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            lbl = QLabel(key)
            lbl.setStyleSheet(f"color: {style.MUTED};")
            self.info.addRow(lbl, val)
            self.info_labels[key] = val
        cl.addLayout(self.info)
        brow = QHBoxLayout()
        b1 = QPushButton("Open game folder")
        b1.clicked.connect(lambda: self.game and self.open_folder.emit(self.game.id))
        b2 = QPushButton("Edit game...")
        b2.clicked.connect(lambda: self.game and self.edit.emit(self.game.id))
        brow.addWidget(b1)
        brow.addWidget(b2)
        brow.addStretch()
        cl.addLayout(brow)
        v.addWidget(card)

        card2, cl2 = _card("NOTES")
        self.notes_edit = QPlainTextEdit()
        self.notes_edit.setPlaceholderText("Mod lists, save locations, what you were doing last time...")
        self.notes_edit.setMinimumHeight(120)
        cl2.addWidget(self.notes_edit)
        nrow = QHBoxLayout()
        nsave = QPushButton("Save notes")
        nsave.clicked.connect(lambda: self.game and self.notes_saved.emit(self.game.id, self.notes_edit.toPlainText()))
        nrow.addWidget(nsave)
        nrow.addStretch()
        cl2.addLayout(nrow)
        v.addWidget(card2)
        v.addStretch()
        return scroll

    def _switch_tab(self, i: int):
        if self.pages.currentIndex() != i:
            self.pages.setCurrentIndex(i)
            fade_in(self.pages.currentWidget(), ms=180, rise=8)

    # ------------------------------------------------------------------ #
    # responsive layout
    # ------------------------------------------------------------------ #
    def resizeEvent(self, e):
        super().resizeEvent(e)
        w, h = self.width(), self.height()
        self.hero.setFixedHeight(int(min(300, max(170, h * 0.30))))
        self.search.setVisible(w > 880)     # search matters more: it's how you exclude in bulk
        self.sort.setVisible(w > 1180)

    # ------------------------------------------------------------------ #
    def show_game(self, game: Game):
        changed = self.game is None or self.game.id != game.id
        self.game = game
        if changed:
            self.tab_group.button(0).setChecked(True)
            self.pages.setCurrentIndex(0)
            self.seg.button(0).setChecked(True)
            self.sort.setCurrentIndex(0)
            self.search.clear()
            self.reveal.setChecked(False)
            self.list.delegate.clear_cache()
            self.list.scrollToTop()
            self.load_review()
            self.notes_edit.setPlainText(game.notes)
        self.hero.set_game(game)
        missing = launch_problem(game) is not None
        self.play_btn.setVisible(not missing)
        self.locate_btn.setVisible(missing)
        self.manual = tracking.manual_only(game)
        self.tracked = bool(tracking.describe(game))
        self.refresh_stats()
        self.refresh_details()
        self.refresh_badge()
        self.achset = AchievementSet(game.id)
        self.refresh_achievements()

    def set_running(self, running: bool):
        self.play_btn.setEnabled(not running)
        if running:
            self._timer.start()
            self._tick()
        else:
            self._timer.stop()
            self.play_btn.setText("▶  PLAY")

    def _tick(self):
        start = self.session_start_fn(self.game.id) if self.game else 0.0
        self.play_btn.setText(f"RUNNING  {_clock(int(time.time() - start))}" if start else "STARTING...")

    def refresh_stats(self):
        g = self.game
        if not g:
            return
        self.stat_last.value.setText(_date(g.last_played, with_time=False) if g.last_played else "Never")
        t = format_playtime(g.total_playtime)
        self.stat_time.value.setText(t)
        if g.achievements_total:
            self.stat_ach.value.setText(f"{g.achievements_unlocked}/{g.achievements_total}")
            animate_progress(self.stat_ach.bar, g.achievements_unlocked, g.achievements_total)
            self.stat_ach.bar.show()
            self.stat_ach.show()
        else:
            self.stat_ach.hide()
        if g.rating:
            self.stat_rating.value.setText(f"<span style='color:{style.GOLD}'>★</span> {format_rating(g.rating)}/10")
            self.stat_rating.show()
        else:
            self.stat_rating.hide()
        self.fav_btn.setText("★" if g.favorite else "☆")
        self.fav_btn.setToolTip("Remove from favorites" if g.favorite else "Add to favorites")
        if self.fav_btn.property("fav") != g.favorite:
            self.fav_btn.setProperty("fav", g.favorite)
            repolish(self.fav_btn)
        self.flow.invalidate()

    def refresh_details(self):
        g = self.game
        if not g:
            return
        L = self.info_labels
        L["Added"].setText(_date(g.added, with_time=False))
        L["First played"].setText(_date(g.first_played, with_time=False) if g.first_played else "Never")
        L["Last played"].setText(_date(g.last_played) if g.last_played else "Never")
        L["Played in GameKeeper"].setText(format_playtime(g.playtime))
        L["Imported from Steam"].setText(format_playtime(g.steam_playtime) if g.steam_playtime else "-")
        L["Collections"].setText(", ".join(g.categories) or "-")
        link_lbl = self.info.labelForField(L["Steam app"])
        if g.platform == "retro":
            link_lbl.setText("RetroAchievements")
            L["Steam app"].setOpenExternalLinks(True)
            L["Steam app"].setText(f'<a style="color:{style.ACCENT}" href="https://retroachievements.org/game/'
                                   f'{g.ra_game_id}">Game #{g.ra_game_id}</a>' if g.ra_game_id else "Not linked")
        elif g.platform == "android":
            link_lbl.setText("Google Play")
            L["Steam app"].setOpenExternalLinks(True)
            L["Steam app"].setText(f'<a style="color:{style.ACCENT}" href="https://play.google.com/store/apps/'
                                   f'details?id={g.package}">Store page</a>' if g.package else "-")
        else:
            link_lbl.setText("Steam app")
            L["Steam app"].setText(str(g.appid) if g.appid else "Not linked")
        bad = f"  <span style='color:{style.DANGER}'>(not found)</span>"
        if g.platform == "retro":
            emu = Emulators().get(g.emulator)
            sysname = SYSTEMS[g.system].name if g.system in SYSTEMS else g.system
            L["Executable"].setText(f"{g.rom_path}{'' if os.path.exists(g.rom_path) else bad}<br>"
                                    f"<span style='color:{style.MUTED}'>{sysname} \u00b7 "
                                    f"{emu.name if emu else 'no emulator chosen'}</span>")
        elif g.platform == "android":
            emu = Emulators().get(g.emulator)
            L["Executable"].setText(f"{g.package or '-'}<br><span style='color:{style.MUTED}'>Android \u00b7 "
                                    f"{emu.name if emu else 'no emulator chosen'}</span>")
        else:
            exe_ok = bool(g.exe) and os.path.exists(g.exe)
            L["Executable"].setText(f"<span style='color:{style.MUTED}'>No game files added</span>" if not g.exe else
                                    g.exe + ("" if exe_ok else bad))
        L["Executable"].setTextFormat(Qt.RichText)
        L["Folder"].setText(str(g.game_dir) if g.has_files else "-")

    # ------------------------------------------------------------------ #
    # review
    # ------------------------------------------------------------------ #
    def load_review(self):
        g = self.game
        if not g:
            return
        self.stars.set_value(g.rating)
        self._rating_preview(g.rating)
        self.review_edit.setPlainText(g.review)
        self.review_status.setText(f"Last updated {_date(g.review_updated)}" if g.review_updated else "")

    def _rating_preview(self, v: float):
        word = RATING_WORDS[max(1, min(10, int(v)))]       # 7.5 reads as "Good"
        self.rating_word.setText(f"{format_rating(v)}/10  \u00b7  {word}" if v else "Not rated")

    def _save_review(self):
        if self.game:
            self.review_saved.emit(self.game.id, self.stars.value, self.review_edit.toPlainText().strip())

    def _delete_review(self):
        if self.game:
            self.stars.set_value(0)
            self.review_edit.clear()
            self.review_saved.emit(self.game.id, 0, "")

    # ------------------------------------------------------------------ #
    # achievements
    # ------------------------------------------------------------------ #
    def refresh_achievements(self):
        g, a = self.game, self.achset
        if not g or a is None:
            return
        a.load()
        has = len(a.items) > 0
        for w in (self.bar, self.tools, self.list):
            w.setVisible(has)
        self.reveal.setVisible(has and any(x.hidden for x in a.items))
        self.notice_btn.hide()
        self.empty.hide()

        if not has:
            self.empty.setText("")
            self.empty.show()      # takes up the free space so the notice stays at the top
            self.ach_title.setText(f"<span style='font-size:15px; color:{style.TEXT_BRIGHT}; font-weight:700'>Achievements</span>")
            if g.platform == "android":
                self._notice("Google Play doesn't share achievement lists, so add this game's achievements "
                             "yourself: type them in or paste a list copied from a website.",
                             "Add achievements", "own")
            elif g.platform == "retro" and not g.ra_game_id:
                self._notice("This game isn't linked to RetroAchievements yet. Link it under ⚙ → Edit "
                             "game to get its achievements, or add your own list under ⚙ → Edit "
                             "achievement list.", "Edit game", "edit")
            elif g.platform == "retro":
                self._notice("No achievement data yet. Pull it from RetroAchievements when you're ready.",
                             "Pull from RetroAchievements", "fetch")
            elif g.ps_kind:
                self._notice(f"Add this {g.ps_kind} game's trophies: import the list from Exophase, with "
                             "icons, grades and rarity.", "Add trophies", "own")
            elif not g.appid:
                self._notice("This game isn't linked to Steam, so it has no achievement list. "
                             "Link it under ⚙ → Edit game if it's on Steam, or add your own list "
                             "under ⚙ → Edit achievement list.", "Edit game", "edit")
            else:
                self._notice("No achievement data yet. Pull it from Steam when you're ready to start.",
                             "Pull achievements from Steam", "fetch")
            return

        pct = 100 * a.unlocked_count // a.total if a.total else 100
        excl = (f"&nbsp;&nbsp;\u00b7&nbsp;&nbsp;{a.excluded_count} excluded" if a.excluded_count else "")
        self.ach_title.setText(
            f"<span style='font-size:15px; color:{style.TEXT_BRIGHT}; font-weight:700'>Achievements</span>"
            f"<span style='color:{style.MUTED}'>&nbsp;&nbsp;You've unlocked "
            f"<b style='color:{style.TEXT}'>{a.unlocked_count}</b>/{a.total} ({pct}%){excl}</span>")
        excl_btn = self.seg.button(3)
        excl_btn.setVisible(a.excluded_count > 0)
        excl_btn.setText(f"Excluded ({a.excluded_count})")
        if a.excluded_count == 0 and self.seg.checkedId() == 3:
            self.seg.button(0).setChecked(True)
        animate_progress(self.bar, a.unlocked_count, max(a.total, 1))
        if self.tracked:
            text = "Automatic unlocks: on (" + ", ".join(tracking.describe(g)) + ")."
            if self.manual:
                text += f" {len(self.manual)} marked “unlock by hand” can't be detected; right-click them when earned."
        else:
            text = "Automatic unlocks aren't set up for this game. Right-click an achievement to unlock it by hand, or to exclude ones you won't do."
        self._notice(text)

        mode = self.seg.checkedId()
        items = [x for x in a.items if x.excluded == (mode == 3)]
        if mode == 1:
            items = [x for x in items if x.unlocked]
        elif mode == 2:
            items = [x for x in items if not x.unlocked]
        q = self.search.text().strip().lower()
        if q:
            reveal = self.reveal.isChecked()
            items = [x for x in items
                     if (not x.hidden or x.unlocked or reveal) and (q in x.title.lower() or q in x.description.lower())]
        sort = self.sort.currentText()
        if sort == "Recently unlocked":
            items.sort(key=lambda x: (not x.unlocked, -x.unlock_time))
        elif sort == "Rarest first":
            items.sort(key=lambda x: x.global_percent if x.global_percent is not None else 101)
        elif sort == "Most common first":
            items.sort(key=lambda x: -(x.global_percent or 0))
        elif sort == "A - Z":
            items.sort(key=lambda x: x.title.lower())
        else:
            items.sort(key=lambda x: not x.unlocked)
        self.list.set_items(items)
        if not items:
            self.list.hide()
            self.empty.setText("Nothing here." if not q else f"No achievements match “{q}”.")
            self.empty.show()

    def _notice(self, text: str, button: str = "", action: str = ""):
        self.notice.setText(text)
        self.notice.show()
        if button:
            self.notice_btn.setText(button)
            self.notice_btn.setProperty("action", action)
            self.notice_btn.show()

    def _notice_action(self):
        if self.game:
            {"fetch": self.fetch_data, "edit": self.edit,
             "own": self.edit_achievements}[self.notice_btn.property("action")].emit(self.game.id)

    def _ach_menu(self, chosen: list, pos):
        if not self.game or not chosen:
            return
        gid = self.game.id
        names = [a.api_name for a in chosen]
        n = len(chosen)
        what = "achievement" if n == 1 else f"{n} achievements"
        m = QMenu(self)
        if any(not a.unlocked for a in chosen):
            m.addAction(f"Unlock {what}", lambda: self.achievements_set.emit(gid, names, True))
        if any(a.unlocked for a in chosen):
            m.addAction(f"Lock {what}", lambda: self.achievements_set.emit(gid, names, False))
        m.addSeparator()
        if all(a.excluded for a in chosen):
            m.addAction(f"Include {what} again", lambda: self.achievements_excluded.emit(gid, names, False))
        else:
            m.addAction(f"Exclude {what} from this game",
                        lambda: self.achievements_excluded.emit(gid, names, True))
        m.addAction(f"Delete {what} permanently...", lambda: self.achievements_deleted.emit(gid, names))
        shown = self.list.shown()
        q = self.search.text().strip()
        if self.seg.checkedId() == 3 and len(shown) > n:
            m.addAction(f"Delete all {len(shown)} excluded permanently...",
                        lambda: self.achievements_deleted.emit(gid, [a.api_name for a in shown]))
        elif q and len(shown) > n:
            names_all = [a.api_name for a in shown]
            m.addSeparator()
            if not any(a.excluded for a in shown):
                m.addAction(f"Exclude all {len(shown)} matching \u201c{q}\u201d",
                            lambda: self.achievements_excluded.emit(gid, names_all, True))
            m.addAction(f"Delete all {len(shown)} matching \u201c{q}\u201d permanently...",
                        lambda: self.achievements_deleted.emit(gid, names_all))
        m.addSeparator()
        hint = m.addAction("Tip: Ctrl+click or Shift+click to select several")
        hint.setEnabled(False)
        m.exec(pos)

    def _manage_menu(self):
        g = self.game
        if not g:
            return
        m = QMenu(self)
        m.addAction("Edit game...", lambda: self.edit.emit(g.id))
        m.addAction("Open game folder", lambda: self.open_folder.emit(g.id))
        art = m.addMenu("Artwork")
        for kind, label in (("cover", "cover"), ("hero", "background"), ("logo", "logo"), ("icon", "icon")):
            art.addAction(f"Set custom {label}...", lambda k=kind: self.set_artwork.emit(g.id, k))
        art.addSeparator()
        source = {"retro": "RetroAchievements", "android": "Google Play"}.get(g.platform, "Steam")
        linked = {"retro": bool(g.ra_game_id), "android": bool(g.package)}.get(g.platform, bool(g.appid))
        ra = art.addAction(f"Use {source} artwork again", lambda: self.reset_artwork.emit(g.id))
        ra.setEnabled(bool(g.custom_art) and linked)
        m.addSeparator()
        a1 = m.addAction("Refresh Google Play artwork" if g.platform == "android"
                         else f"Pull / refresh {source} data", lambda: self.fetch_data.emit(g.id))
        a1.setEnabled(linked)
        if g.platform == "pc":
            a2 = m.addAction("Import my unlocks and playtime from Steam", lambda: self.import_steam.emit(g.id))
            a2.setEnabled(bool(g.appid))
        if g.uses_own_achievements:
            m.addAction("Edit achievement list...", lambda: self.edit_achievements.emit(g.id))
            if g.platform == "android" or g.ps_kind or g.exophase_url:
                r = m.addAction("Refresh from Exophase" if g.exophase_url else "Import from Exophase...",
                                lambda: self.refresh_exophase.emit(g.id))
                r.setToolTip("New achievements are added and rarity updated; your unlocks are kept.")
        m.addSeparator()
        if self.achset and self.achset.excluded_count:
            excl = [a.api_name for a in self.achset.items if a.excluded]
            m.addAction(f"Delete the {len(excl)} excluded achievements permanently...",
                        lambda: self.achievements_deleted.emit(g.id, excl))
        if self.achset and self.achset.deleted:
            m.addAction(f"Restore {len(self.achset.deleted)} deleted achievement(s)...",
                        lambda: self.restore_deleted.emit(g.id))
        r1 = m.addAction("Lock achievements unlocked by hand...", lambda: self.reset_achievements.emit(g.id, "manual"))
        r2 = m.addAction("Lock all achievements...", lambda: self.reset_achievements.emit(g.id, "all"))
        has = bool(g.achievements_unlocked)
        r1.setEnabled(has)
        r2.setEnabled(has)
        m.addSeparator()
        m.addAction("Remove from library...", lambda: self.remove.emit(g.id))
        m.exec(self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))
