import json, re, sys, threading, time, urllib.request
from pathlib import Path
from PyQt6.QtCore import *
from PyQt6.QtGui import *
from PyQt6.QtWidgets import *
import core_manager as cm
import updater
from database import DB
from parser import fetch_sub, parse_text, unwrap

BG, CARD, ACCENT, BLUE, OK = "#0b0e19", "#151a2b", "#b3c3f0", "#3b82e0", "#52d6a4"
QSS = f"""QWidget#unused{{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1a2342,stop:0.55 {BG})}}
QStackedWidget,QStackedWidget>QWidget{{background:transparent}}
QWidget{{background:transparent;color:#e8ebf7;font-family:'Segoe UI Variable','Segoe UI';font-size:13px}}
QLabel,QCheckBox{{background:transparent}}
QPushButton,QLineEdit,QComboBox{{background:{CARD};border:0;border-radius:14px;padding:11px 14px}}
QPushButton:hover{{background:#222a45}} QPushButton#main{{background:{BLUE};font-weight:600}}
QPushButton#nav{{background:transparent;color:#7f87a8}} QPushButton#nav:checked{{background:{CARD};color:{ACCENT}}}
QPushButton#card{{text-align:left;padding:16px;font-size:14px}}
QListWidget{{border:0;outline:0;background:transparent;padding:0}}
QScrollArea,QScrollArea>QWidget>QWidget,Power,Graph,ServerCard,Toggle{{background:transparent}}
QScrollBar:vertical{{background:transparent;width:6px}} QScrollBar::handle:vertical{{background:#333c60;border-radius:3px;min-height:30px}}
QScrollBar::add-line,QScrollBar::sub-line,QScrollBar::add-page,QScrollBar::sub-page{{height:0;background:transparent}}
QMenu{{border-radius:12px;background:{CARD};border:1px solid #2c3453;padding:6px}} QMenu::item{{padding:8px 18px}} QMenu::item:selected{{background:{BLUE}}}
QPushButton#main:hover{{background:#559aef}} QLineEdit:focus{{border:1px solid {BLUE}}}"""

class Bridge(QObject):
    call = pyqtSignal(object)

class Power(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.state, self.phase, self.hover = 0, 0, 0.0
        self.setFixedSize(220, 220)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fade = QVariantAnimation(self, duration=200)
        self.fade.valueChanged.connect(lambda v: setattr(self, "hover", v))
        timer = QTimer(self); timer.timeout.connect(self.tick); timer.start(16)

    def tick(self):
        self.phase = (self.phase + 1) % 120
        self.update()

    def animate(self, to):
        self.fade.stop(); self.fade.setStartValue(self.hover); self.fade.setEndValue(to); self.fade.start()

    def enterEvent(self, e): self.animate(1.0)
    def leaveEvent(self, e): self.animate(0.0)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor([ACCENT, BLUE, OK][self.state])
        center, k = QPointF(110, 110), self.phase / 120
        if self.state == 2:  # пульсация
            ring = QColor(color); ring.setAlpha(int(120 * (1 - k)))
            p.setPen(QPen(ring, 3)); p.drawEllipse(center, 82 + 26 * k, 82 + 26 * k)
        g = QRadialGradient(center, 85)
        g.setColorAt(0, QColor("#27304f").lighter(int(100 + 30 * self.hover))); g.setColorAt(1, QColor(CARD))
        p.setBrush(g); ring = QConicalGradient(center, -self.phase * 3); ring.setColorAt(0, color); ring.setColorAt(0.5, QColor(BLUE)); ring.setColorAt(1, color)
        p.setPen(QPen(QBrush(ring), 5)); p.drawEllipse(center, 82, 82)
        if self.state == 1:
            p.setPen(QPen(QColor(ACCENT), 5)); p.drawArc(QRectF(15, 15, 190, 190), -self.phase * 144, 1440)
        p.setPen(QPen(color, 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(78, 80, 64, 64), 125 * 16, 290 * 16); p.drawLine(110, 70, 110, 106)

def label(text="", style=""):
    w = QLabel(text); w.setAlignment(Qt.AlignmentFlag.AlignCenter); w.setWordWrap(True); w.setStyleSheet(style)
    return w

def button(text, fn):
    b = SoftButton(text); b.clicked.connect(lambda _: fn()); return b

NAMES = {"de": "german герман", "nl": "nether нидерланд голланд", "fi": "finland финлянд", "se": "sweden швеци",
         "us": "usa united states сша америк", "gb": "united kingdom britain британ англи", "fr": "france франц",
         "pl": "poland польш", "tr": "turkey турци", "kz": "kazakh казах", "ru": "russia росси", "ch": "switzerland швейцар",
         "at": "austria австри", "lv": "latvia латви", "lt": "lithuania литв", "ee": "estonia эстони", "jp": "japan япони",
         "sg": "singapore сингапур", "hk": "hong kong гонконг", "ae": "emirates оаэ дубай", "ca": "canada канад",
         "es": "spain испани", "it": "italy итали", "cz": "czech чехи", "am": "armenia армени", "ge": "georgia грузи"}

def flag(name):
    cc = "".join(chr(ord(c) - 0x1F1E6 + 97) for c in name if 0x1F1E6 <= ord(c) <= 0x1F1FF)[:2]
    clean = "".join(c for c in name if not 0x1F1E6 <= ord(c) <= 0x1F1FF).strip()
    low = clean.lower()
    cc = cc or next((k for k, v in NAMES.items() if any(w in low for w in v.split())), "")
    cc = cc or next((w.lower() for w in re.findall(r"\b[A-Z]{2}\b", clean) if w.lower() in NAMES), "")
    return cc, clean

def draw_server(p, rect, s, ms, fav, active):
    p.save(); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    r = QRectF(rect).adjusted(1, 1, -1, -1)
    p.setPen(QPen(QColor(BLUE if active else "#262e4a"), 1.5)); p.setBrush(QColor("#1b2948" if active else CARD))
    p.drawRoundedRect(r, 18, 18)
    cc, name = flag(s["name"]) if s else ("", "Добавьте подписку")
    icon = QRectF(r.left() + 14, r.center().y() - 20, 40, 40)
    clip = QPainterPath(); clip.addEllipse(icon)
    pix = QPixmap(str(cm.RES / "flags" / f"{cc}.png"))
    p.save(); p.setClipPath(clip)
    if pix.isNull(): pix = QPixmap(str(cm.RES / "logo.png"))
    side = min(pix.width(), pix.height())
    p.drawPixmap(icon, pix, QRectF((pix.width() - side) / 2, (pix.height() - side) / 2, side, side))
    p.restore(); p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor(255, 255, 255, 40), 1)); p.drawEllipse(icon)
    pill = "" if ms == "" else "UDP" if ms is None else "нет связи" if ms == -1 else f"{ms} мс"
    width = r.width() - 70 - (96 if pill else 16)
    font = QFont("Segoe UI"); font.setPixelSize(14); font.setWeight(QFont.Weight.DemiBold); p.setFont(font)
    title = ("★ " if fav else "") + name
    p.setPen(QColor("#eef1fb"))
    p.drawText(QPointF(r.left() + 68, r.center().y() - 3), p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(width)))
    font.setPixelSize(11); font.setWeight(QFont.Weight.Normal); p.setFont(font); p.setPen(QColor("#8b93b5"))
    p.drawText(QPointF(r.left() + 68, r.center().y() + 16), s["out"]["type"].upper() if s else "Нажмите, чтобы начать")
    if pill:
        color = QColor("#8b93b5" if ms is None else "#ef6f7a" if ms < 0 else OK if ms < 150 else "#f0c46c")
        box = QRectF(r.right() - 86, r.center().y() - 12, 72, 24)
        back = QColor(color); back.setAlpha(35)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(back); p.drawRoundedRect(box, 12, 12)
        p.setPen(color); p.drawText(box, Qt.AlignmentFlag.AlignCenter, pill)
    p.restore()

class ServerDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index): return QSize(100, 72)

    def paint(self, p, option, index):
        s, ms, fav, current = index.data(Qt.ItemDataRole.UserRole + 1)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        draw_server(p, option.rect.adjusted(0, 0, 0, -8), s, ms, fav, current or hover)

class ServerCard(QAbstractButton):
    info = (None, "", False)

    def __init__(self):
        super().__init__(); self.setFixedHeight(70); self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, e):
        draw_server(QPainter(self), self.rect(), *self.info, self.underMouse())

class Toggle(QCheckBox):
    def hitButton(self, pos): return self.rect().contains(pos)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(CARD)); p.drawRoundedRect(r, 16, 16)
        p.setPen(QColor("#e8ebf7"))
        p.drawText(r.adjusted(16, 0, -70, 0), Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap, self.text())
        track = QRectF(r.right() - 56, r.center().y() - 11, 42, 22)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(BLUE if self.isChecked() else "#2c3453")); p.drawRoundedRect(track, 11, 11)
        p.setBrush(QColor("white")); p.drawEllipse(QPointF(track.left() + (31 if self.isChecked() else 11), track.center().y()), 8, 8)

class Graph(QWidget):
    def __init__(self):
        super().__init__(); self.data = [0] * 60; self.setFixedHeight(54)

    def push(self, v):
        self.data = self.data[1:] + [v]; self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h, top = self.width(), self.height(), max(max(self.data), 102400)
        path = QPainterPath(QPointF(0, h))
        for i, v in enumerate(self.data): path.lineTo(i * w / 59, h - 2 - v / top * (h - 6))
        path.lineTo(w, h)
        fill = QColor(BLUE); fill.setAlpha(70)
        p.setBrush(fill); p.setPen(QPen(QColor(ACCENT), 2)); p.drawPath(path)

def mix(a, b, t):
    a, b = QColor(a), QColor(b)
    return QColor(*(int(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))

def painter(widget):
    p = QPainter(widget); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setPen(Qt.PenStyle.NoPen)
    return p

def tween(widget, attr, to, ms):
    a = getattr(widget, "_anim", None)
    if a: a.stop()
    a = widget._anim = QVariantAnimation(widget, duration=ms)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)
    a.setStartValue(float(getattr(widget, attr))); a.setEndValue(float(to))
    a.valueChanged.connect(lambda v: (setattr(widget, attr, v), widget.update()))
    a.start()

class SoftButton(QPushButton):
    glow = 0.0

    def __init__(self, text):
        super().__init__(text); self.setMinimumHeight(42); self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, e): tween(self, "glow", 1, 180)
    def leaveEvent(self, e): tween(self, "glow", 0, 260)

    def paintEvent(self, e):
        p = painter(self); main = self.objectName() == "main"
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(mix(BLUE if main else CARD, "#5aa2f5" if main else "#273154", self.glow))
        p.setPen(QPen(mix("#252d49", ACCENT, self.glow * 0.6), 1))
        p.drawRoundedRect(r, 14, 14); p.setPen(QColor("#eef1fb"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())

class Segmented(QWidget):
    slide = 0.0

    def __init__(self, items, changed):
        super().__init__(); self.items, self.changed, self.index = items, changed, 0
        self.setFixedHeight(46); self.setCursor(Qt.CursorShape.PointingHandCursor)

    def currentIndex(self): return self.index

    def setCurrentIndex(self, i):
        self.index = i; tween(self, "slide", i, 280)

    def mousePressEvent(self, e):
        i = max(0, min(int(e.position().x() * len(self.items) / self.width()), len(self.items) - 1))
        self.setCurrentIndex(i); self.changed(i)

    def paintEvent(self, e):
        p = painter(self); w = (self.width() - 8) / len(self.items)
        p.setBrush(QColor(CARD)); p.drawRoundedRect(QRectF(self.rect()), 23, 23)
        p.setBrush(QColor(BLUE)); p.drawRoundedRect(QRectF(4 + self.slide * w, 4, w, 38), 19, 19)
        for i, text in enumerate(self.items):
            p.setPen(QColor("white" if i == self.index else "#8b93b5"))
            p.drawText(QRectF(4 + i * w, 4, w, 38), Qt.AlignmentFlag.AlignCenter, text)

class Shell(QWidget):
    def paintEvent(self, e):
        p = painter(self); r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = QLinearGradient(r.topLeft(), r.bottomLeft()); g.setColorAt(0, QColor("#1b2545")); g.setColorAt(0.55, QColor(BG))
        p.setBrush(g); p.setPen(QPen(QColor(179, 195, 240, 60), 1.2)); p.drawRoundedRect(r, 26, 26)

class TitleBar(QWidget):
    def __init__(self, window):
        super().__init__(); row = QHBoxLayout(self); row.setContentsMargins(0, 0, 0, 0); row.addStretch()
        for text, fn in (("—", window.showMinimized), ("✕", window.close)):
            b = button(text, fn); b.setFixedSize(38, 30); row.addWidget(b)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton: self.window().windowHandle().startSystemMove()

def soft(menu):
    menu.setWindowFlags(menu.windowFlags() | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    return menu

def notify(parent, title, text, ask=False):
    d = QDialog(parent); d.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
    d.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground); d.setFixedWidth(360)
    outer = QVBoxLayout(d); outer.setContentsMargins(0, 0, 0, 0); box = Shell(); outer.addWidget(box)
    lay = QVBoxLayout(box); lay.setContentsMargins(22, 22, 22, 18); lay.setSpacing(14)
    lay.addWidget(label(title, "font-size:17px;font-weight:700"))
    body = label(); body.setTextFormat(Qt.TextFormat.PlainText); body.setText(str(text)); lay.addWidget(body)
    row = QHBoxLayout(); lay.addLayout(row)
    if ask: row.addWidget(button("Позже", d.reject))
    ok = button("Установить" if ask else "Понятно", d.accept); ok.setObjectName("main"); row.addWidget(ok)
    return d.exec() == 1

class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.db, self.core, self.bridge = DB(), cm.Core(), Bridge()
        self.bridge.call.connect(lambda f: f())
        self.pings, self.since, self.blocked, self.speed, self.beat = {}, 0, False, (0, 0), 0
        if self.db.get("blocked"): self.block(False)
        if self.db.get("proxy_on"): cm.system_proxy(False); self.db.set("proxy_on", False)
        icon = QIcon(str(cm.RES / "logo.png"))
        self.setWindowTitle("ГАЗЯВА VPN"); self.setWindowIcon(icon); self.setWindowFlags(Qt.WindowType.FramelessWindowHint); self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(440, min(880, QApplication.primaryScreen().availableGeometry().height() - 50))
        root = Shell(); outer = QVBoxLayout(root); self.setCentralWidget(root)
        outer.setContentsMargins(14, 12, 14, 14); outer.addWidget(TitleBar(self))
        self.stack = QStackedWidget(); outer.addWidget(self.stack)
        self.nav = Segmented(["Главная", "Серверы", "Настройки"], self.go); outer.addWidget(self.nav)

        home = self.page()
        top = QHBoxLayout(); home.addLayout(top)
        logo = QLabel(); logo.setPixmap(QPixmap(str(cm.RES / "logo.png")).scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        title = QLabel("ГАЗЯВА VPN"); title.setStyleSheet("font-size:22px;font-weight:700")
        top.addWidget(logo); top.addWidget(title); top.addStretch(); home.addStretch()
        self.power = Power(); self.power.clicked.connect(self.toggle)
        home.addWidget(self.power, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.status = label(style="font-size:20px;font-weight:600"); home.addWidget(self.status)
        self.timer_label = label(style="color:#7f87a8"); home.addWidget(self.timer_label); home.addStretch()
        self.card = ServerCard(); self.card.clicked.connect(lambda: self.go(1)); home.addWidget(self.card)
        row = QHBoxLayout(); home.addLayout(row)
        self.down, self.up = (label(style=f"background:{CARD};border-radius:14px;padding:14px") for _ in range(2))
        row.addWidget(self.down); row.addWidget(self.up)
        self.graph = Graph(); home.addWidget(self.graph)
        best = button("⚡ Подключить лучший сервер", self.best); best.setObjectName("main"); home.addWidget(best)
        self.total = label(style="color:#7f87a8"); home.addWidget(self.total)
        row = QHBoxLayout(); home.addLayout(row)
        row.addWidget(button("Мой IP", self.check_ip)); row.addWidget(button("Тест скорости", self.speed_test))
        self.result = label(style="color:#7f87a8"); home.addWidget(self.result)

        page = self.page()
        row = QHBoxLayout(); page.addLayout(row)
        self.url = QLineEdit(placeholderText="Ссылка на подписку или ключ"); row.addWidget(self.url)
        add = button("Добавить", lambda: self.add(self.url.text())); add.setObjectName("main"); row.addWidget(add)
        row = QHBoxLayout(); page.addLayout(row)
        for t, f in (("Из буфера", lambda: self.add(QApplication.clipboard().text())), ("Файл", self.import_file),
                     ("Обновить", self.update_subs), ("Пинг", self.ping_all)):
            row.addWidget(button(t, f))
        self.info = label(style="color:#7f87a8"); page.addWidget(self.info)
        self.search = QLineEdit(placeholderText="Поиск сервера"); self.search.textChanged.connect(lambda _: self.refresh()); page.addWidget(self.search)
        self.list = QListWidget(); self.list.setItemDelegate(ServerDelegate(self.list)); self.list.setMouseTracking(True); self.list.setMinimumHeight(300); self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel); self.list.itemClicked.connect(self.pick); page.addWidget(self.list, 1)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); self.list.customContextMenuRequested.connect(self.server_menu)
        page.addWidget(label("Правая кнопка: избранное, удалить подписку", "color:#7f87a8"))

        page = self.page()
        self.mode = Segmented(["Системный прокси", "TUN-режим"], lambda i: self.db.set("mode", i))
        self.mode.setCurrentIndex(self.db.get("mode", 0))
        page.addWidget(self.mode)
        for key, text in (("bypass", "Российские сайты напрямую"), ("ads", "Блокировать рекламу"), ("kill", "Kill Switch"),
                          ("failover", "Менять сервер при сбое"), ("auto", "Подключаться при запуске к быстрейшему"),
                          ("autostart", "Запускать вместе с Windows"), ("tray", "Сворачивать в трей")):
            box = Toggle(text); box.setFixedHeight(52); box.setChecked(self.db.get(key, False))
            box.toggled.connect(lambda v, k=key: self.set_option(k, v)); page.addWidget(box)
        direct = QLineEdit(self.db.get("direct", ""), placeholderText="Домены без VPN: bank.com, game.net")
        direct.textChanged.connect(lambda t: self.db.set("direct", t)); page.addWidget(direct)
        page.addWidget(button(f"Проверить обновления (версия {updater.VERSION})", lambda: self.check_update(True)))
        page.addWidget(button("Открыть лог ядра", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(cm.DATA / "core.log")))))
        page.addWidget(label("Режим и маршруты применяются при следующем подключении", "color:#7f87a8")); page.addStretch()
        self.tray = QSystemTrayIcon(icon, self); menu = soft(QMenu())
        for t, f in (("Открыть", self.showNormal), ("Подключить / отключить", self.toggle), ("Выход", self.quit)):
            menu.addAction(t).triggered.connect(lambda _, f=f: f())
        self.tray.setContextMenu(menu); self.tray.show()
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.ActivationReason.Trigger and self.showNormal())
        timer = QTimer(self); timer.timeout.connect(self.tick); timer.start(1000)
        self.go(0); self.refresh(); self.tick()
        self.update_subs(then=self.auto_connect)
        updater.cleanup(); self.check_update()
        every = QTimer(self); every.timeout.connect(self.quiet_update); every.start(6 * 3600 * 1000)

    def best(self):
        def go():
            good = [s for s in self.db.servers() if (self.pings.get(str(s["out"])) or -1) >= 0]
            if not good: return self.go(1)
            self.db.set("server", min(good, key=lambda s: self.pings[str(s["out"])]))
            self.refresh(); self.connect_vpn()
        self.ping_all(go)

    def quiet_update(self):
        def work():
            for (url,) in self.db.q("SELECT url FROM subs"):
                if url.startswith("http"):
                    try: self.db.save_sub(url, *fetch_sub(url))
                    except Exception: pass
            return updater.check()
        self.bg(work, lambda r, e: (self.refresh(), r and self.offer(r)))

    def check_update(self, manual=False):
        def done(r, error):
            if r: self.offer(r)
            elif manual: notify(self, "Обновления", error or ("У вас последняя версия" if updater.REPO else "Источник обновлений не настроен"))
        self.bg(updater.check, done)

    def offer(self, release):
        tag, url, digest, notes = release
        if not notify(self, "Обновление", f"Доступна версия {tag}\n\n{notes[:600]}\n\nУстановить?", True): return
        def done(new, error):
            if error: return notify(self, "Обновление", error)
            self.disconnect_vpn(); lock.unlock()
            updater.apply(new); self.quit()
        self.result.setText("Скачиваю обновление...")
        self.bg(lambda: updater.download(url, digest), done)

    def page(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setSpacing(10); lay.setContentsMargins(8, 4, 8, 4)
        area = QScrollArea(); area.setWidgetResizable(True); area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); area.setWidget(w); self.stack.addWidget(area)
        return lay

    def go(self, i):
        self.stack.setCurrentIndex(i)
        self.nav.setCurrentIndex(i)
        w = self.stack.currentWidget(); effect = QGraphicsOpacityEffect(w); w.setGraphicsEffect(effect)
        a = QPropertyAnimation(effect, b"opacity", w); a.setDuration(200); a.setStartValue(0.0); a.setEndValue(1.0)
        a.finished.connect(lambda: w.setGraphicsEffect(None)); a.start()

    def bg(self, work, done):
        def job():
            try: result, error = work(), None
            except Exception as e: result, error = None, str(e)
            self.bridge.call.emit(lambda: done(result, error))
        threading.Thread(target=job, daemon=True).start()

    def selected(self):
        all_ = self.db.servers()
        return next((s for s in all_ if s == self.db.get("server")), all_[0] if all_ else None)

    def meta(self, s):
        key = str(s["out"]) if s else ""
        return s, self.pings.get(key, ""), key in self.db.get("fav", [])

    def ranked(self):
        fav = self.db.get("fav", [])
        def key(s):
            ms = self.pings.get(str(s["out"]))
            return str(s["out"]) not in fav, ms if ms is not None and ms >= 0 else 99999
        return sorted(self.db.servers(), key=key)

    def refresh(self):
        self.list.clear()
        for s in self.ranked():
            if self.search.text().lower() in s["name"].lower():
                item = QListWidgetItem(); item.setData(Qt.ItemDataRole.UserRole, s); item.setData(Qt.ItemDataRole.UserRole + 1, (*self.meta(s), s == self.selected())); self.list.addItem(item)
        s = self.selected()
        self.card.info = self.meta(s); self.card.update()
        self.info.setText("\n".join(f"{t}: {i}" if i else t for t, i in self.db.q("SELECT title,info FROM subs")))

    def server_menu(self, pos):
        item = self.list.itemAt(pos)
        if not item: return
        s = item.data(Qt.ItemDataRole.UserRole); menu = soft(QMenu(self))
        star, drop = menu.addAction("В избранное / убрать"), menu.addAction("Удалить подписку с этим сервером")
        chosen = menu.exec(self.list.mapToGlobal(pos))
        if chosen == star: self.db.set("fav", list(set(self.db.get("fav", [])) ^ {str(s["out"])}))
        if chosen == drop:
            import json
            for url, servers in self.db.q("SELECT url,servers FROM subs"):
                if s in json.loads(servers): self.db.q("DELETE FROM subs WHERE url=?", url)
        self.refresh()

    def pick(self, item):
        self.db.set("server", item.data(Qt.ItemDataRole.UserRole)); self.refresh(); self.go(0)
        if self.core.alive(): self.connect_vpn()

    def load(self, urls, then=None):
        self.info.setText("Загружаю подписки...")
        def work():
            errors = []
            for u in urls:
                try: self.db.save_sub(u, *fetch_sub(u))
                except Exception as e: errors.append(str(e))
            return errors
        def done(errors, error):
            self.refresh()
            if errors or error: notify(self, "Подписка не загрузилась", error or "\n".join(errors))
            if then: then()
        self.bg(work, done)

    def add(self, text):
        text = text.strip()
        if not text: return
        scheme = text.split("://")[0].lower()
        if scheme in ("vless", "vmess", "trojan", "ss", "hy2", "hysteria2", "tuic", "wireguard", "wg") or "://" not in text:
            self.add_local(text, f"key:{time.time()}", "Мой ключ")
        else:
            try: self.load([unwrap(u) for u in text.split()])
            except ValueError as e: return notify(self, "Ссылка", str(e))
        self.url.clear()

    def update_subs(self, then=None):
        self.load([r[0] for r in self.db.q("SELECT url FROM subs") if r[0].startswith("http")], then)

    def add_local(self, text, key, title):
        try:
            found = parse_text(text)
            if not found: raise ValueError("ключи не найдены")
            self.db.save_sub(key, title, "", found); self.refresh()
        except Exception as e:
            notify(self, "Импорт", f"Не удалось импортировать: {e}")

    def import_file(self):
        path = QFileDialog.getOpenFileName(self, "Импорт", "", "Конфиги (*.json *.conf *.txt)")[0]
        if path: self.add_local(Path(path).read_text("utf-8-sig", "replace"), path, Path(path).name)

    def ping_all(self, then=None):
        servers = self.db.servers()
        def work():
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(32) as pool:
                return {str(s["out"]): p for s, p in zip(servers, pool.map(cm.ping, servers))}
        def done(result, error):
            self.pings = result or {}; self.refresh()
            if then: then()
        self.bg(work, done)

    def auto_connect(self):
        if not self.db.get("auto"): return
        def go():
            good = [s for s in self.db.servers() if (self.pings.get(str(s["out"])) or -1) >= 0]
            if good and self.power.state == 0:
                self.db.set("server", min(good, key=lambda s: self.pings[str(s["out"])]))
                self.refresh(); self.connect_vpn()
        self.ping_all(go)

    def block(self, on):
        cm.firewall(on); self.blocked = on; self.db.set("blocked", on)

    def toggle(self):
        if self.power.state == 1: return
        if self.core.alive() or self.blocked: self.disconnect_vpn()
        else: self.connect_vpn()

    def connect_vpn(self):
        s = self.selected()
        if not s: return self.go(1)
        if self.power.state == 1: return
        if self.blocked: self.block(False)
        self.power.state = 1
        tun, bypass, ads = self.mode.currentIndex() == 1, self.db.get("bypass", False), self.db.get("ads", False)
        direct = [d.strip() for d in self.db.get("direct", "").split(",") if d.strip()]
        spare = [x for x in self.ranked() if x != s][:3] if self.db.get("failover") else []
        def work():
            for x in [s] + spare:
                try:
                    self.core.start(x, tun, bypass, ads, direct)
                    return x
                except Exception as e: error = e
            raise error
        def done(used, error):
            if error:
                self.disconnect_vpn(); return notify(self, "Подключение", error)
            self.db.set("server", used); self.refresh()
            self.power.state, self.since = 2, time.time()
            self.db.set("proxy_on", not tun)
            threading.Thread(target=self.core.traffic, args=(lambda d, u: setattr(self, "speed", (d, u)),), daemon=True).start()
        self.bg(work, done)

    def web(self, url):
        proxy = {"https": f"http://127.0.0.1:{cm.PORT}"} if self.core.alive() else {}
        return urllib.request.build_opener(urllib.request.ProxyHandler(proxy)).open(url, timeout=20).read()

    def check_ip(self):
        def work():
            j = json.loads(self.web("https://ipinfo.io/json"))
            return f"{j['ip']}  {j.get('country', '')} {j.get('city', '')}"
        self.result.setText("Проверяю...")
        self.bg(work, lambda r, e: self.result.setText(r or e))

    def speed_test(self):
        def work():
            t = time.time(); size = len(self.web(urllib.request.Request("https://speed.cloudflare.com/__down?bytes=10000000", headers={"User-Agent": "Mozilla/5.0"})))
            return f"Скорость загрузки: {size * 8 / 1e6 / (time.time() - t):.1f} Мбит/с"
        self.result.setText("Измеряю...")
        self.bg(work, lambda r, e: self.result.setText(r or e))

    def disconnect_vpn(self):
        self.core.stop(); self.db.set("proxy_on", False)
        if self.blocked: self.block(False)
        self.power.state, self.since, self.speed = 0, 0, (0, 0)

    def tick(self):
        if self.power.state == 2 and not self.core.alive():
            kill = self.db.get("kill")
            self.core.stop(keep_proxy=kill)
            if kill: self.block(True)
            self.power.state, self.since, self.speed = 0, 0, (0, 0)
            self.tray.showMessage("VPN оборвался", "Интернет заблокирован, нажмите кнопку для снятия" if kill else "Соединение потеряно")
        self.beat += 1
        if self.power.state == 2 and self.db.get("failover") and self.beat % 45 == 0:
            def checked(_, error):
                if error and self.power.state == 2: self.connect_vpn()
            self.bg(lambda: self.core.api("/proxies/proxy/delay?timeout=8000&url=https://www.gstatic.com/generate_204").read(), checked)
        self.status.setText(["Не защищено", "Подключение...", "Защищено"][self.power.state])
        t = int(time.time() - self.since) if self.since else 0
        self.timer_label.setText(f"{t // 3600:02}:{t // 60 % 60:02}:{t % 60:02}")
        for w, arrow, x in ((self.down, "↓ Загрузка", self.speed[0]), (self.up, "↑ Отдача", self.speed[1])):
            w.setText(f"{arrow}\n{x / 1048576:.2f} МБ/с")
        self.graph.push(self.speed[0])
        used = self.db.get("total", 0)
        if self.power.state == 2: used += sum(self.speed); self.db.set("total", used)
        self.total.setText(f"Всего через VPN: {used / 2**30:.2f} ГБ")

    def set_option(self, key, value):
        self.db.set(key, value)
        if key == "autostart": self.bg(lambda: cm.autostart(value), lambda *_: None)

    def closeEvent(self, e):
        if self.db.get("tray", False): e.ignore(); self.hide()
        else: self.quit()

    def quit(self):
        self.disconnect_vpn(); self.tray.hide(); QApplication.quit()

if __name__ == "__main__":
    app = QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(QSS)
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(QDir.tempPath() + "/gazyava.lock")
    if not lock.tryLock(100): sys.exit()
    window = App(); window.setWindowOpacity(0); window.show()
    intro = QPropertyAnimation(window, b"windowOpacity"); intro.setDuration(350); intro.setStartValue(0.0); intro.setEndValue(1.0); intro.start()
    app.commitDataRequest.connect(lambda _: window.disconnect_vpn())
    sys.exit(app.exec())
