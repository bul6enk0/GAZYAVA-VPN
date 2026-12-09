"""GAZYAVA VPN 2.4.0 -- Windows / PyQt6 desktop application."""
import json
import ast
import os
import re
import sys
import threading
import time
import urllib.request
import uuid
from queue import Queue, Empty
from pathlib import Path

from PyQt6.QtCore import (QObject, pyqtSignal, pyqtSlot, Qt, QTimer, QPropertyAnimation, QEasingCurve,
                          QDir, QLockFile, QSize, QUrl)
from PyQt6.QtGui import QIcon, QFont, QDesktopServices, QSessionManager
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget,
    QFrame, QScrollArea, QLineEdit, QComboBox, QListWidget, QListWidgetItem, QAbstractItemView, QMenu,
    QSystemTrayIcon, QStyle, QFileDialog, QGraphicsOpacityEffect, QLayout, QLabel, QSizePolicy, QDialog, QCheckBox, QInputDialog)

import core_manager as cm
import updater
from database import DB, DATA
from parser import fetch_sub, parse_text, unwrap, fingerprint
from theme import (P, palette, Shell, Power, Segmented, Toggle, Graph, ServerCard, ServerDelegate,
                   TitleBar, label, button, dialog)
from promocodes import Promocodes


class Bridge(QObject):
    call = pyqtSignal(object)
    traffic = pyqtSignal(object, object, object)
    def __init__(self,parent=None):
        super().__init__(parent); self.call.connect(self.dispatch,Qt.ConnectionType.QueuedConnection)
    @pyqtSlot(object)
    def dispatch(self,fn): fn()


def frame():
    f=QFrame(); f.setObjectName('card'); return f


def row(spacing=6):
    r=QHBoxLayout(); r.setContentsMargins(0,0,0,0); r.setSpacing(spacing); return r


def valid(s): return bool(s and s.get('out') and not s.get('error'))


def human_bytes(n):
    n=max(0,float(n))
    if n>=2**30: return f'{n/2**30:.2f} ГБ'
    if n>=2**20: return f'{n/2**20:.1f} МБ'
    if n>=1024: return f'{n/1024:.1f} КБ'
    return f'{int(n)} Б'


class App(QMainWindow):
    def __init__(self,lock):
        super().__init__(); self.lock=lock; self.db=DB(); self.core=cm.Core(); self.bridge=Bridge(self)
        self.bridge.traffic.connect(self.on_traffic,Qt.ConnectionType.QueuedConnection)
        self.migrate_favourites()
        self.pings={}; self.probe_errors={}; self.records=[]; self.since=0.; self.speed=(0,0); self.last_traffic=0.; self.total=int(self.db.get('total',0) or 0)
        self.state=0; self.ready=False; self.boot_busy=False; self.busy=False; self.blocked=False; self.ping_busy=False; self.sub_busy=False; self.health_busy=False
        self.quit_requested=False; self.quitting=False; self.allow_close=False; self.sub_cancel=threading.Event(); self.cleanup_probes=False; self.update_busy=False; self.update_pending=None; self.active=None; self.message=''; self.next_health=0.; self.ping_cancel=threading.Event()
        self.theme=self.db.get('theme','dark'); self.theme=self.theme if self.theme in ('light','dark') else 'dark'
        QApplication.instance().setStyleSheet(palette(self.theme)); self.setWindowTitle('ГАЗЯВА VPN')
        icon=QIcon(str(cm.RES/'logo.png'))
        if icon.isNull(): icon=self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.setWindowIcon(icon); self.setWindowFlags(Qt.WindowType.FramelessWindowHint|Qt.WindowType.Window); self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        screen=QApplication.primaryScreen().availableGeometry(); height=min(696,max(490,screen.height()-30)); width=min(456,max(355,screen.width()-30))
        self.setFixedSize(width,height); self.compact=height<620
        self.root=Shell(); self.setCentralWidget(self.root); outer=QVBoxLayout(self.root); outer.setContentsMargins(12,9,12,12); outer.setSpacing(8)
        outer.addWidget(TitleBar(self)); self.stack=QStackedWidget(); outer.addWidget(self.stack,1)
        self.make_home(); self.make_servers(); self.make_settings(); self.make_promos()
        self.nav=Segmented(['Главная','Серверы','Настройки','Коды'],self.go,0,42); outer.addWidget(self.nav)
        self.promos=Promocodes(self,self.root,self.power,self.quit); self.tray=QSystemTrayIcon(icon,self); self.tray.setToolTip('ГАЗЯВА VPN')
        menu=QMenu(self); self.tray.setContextMenu(menu)
        for t,fn in [('Открыть',self.show_window),('Подключить / отключить',self.toggle),('Выход',self.quit)]: menu.addAction(t).triggered.connect(lambda _,f=fn:f())
        if QSystemTrayIcon.isSystemTrayAvailable(): self.tray.show()
        self.tray.activated.connect(lambda reason:self.show_window() if reason==QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tick_timer=QTimer(self); self.tick_timer.timeout.connect(self.tick); self.tick_timer.start(1000)
        self.refresh_timer=QTimer(self); self.refresh_timer.timeout.connect(self.quiet_update); self.refresh_timer.start(6*3600*1000)
        self.refresh(); self.go(0); self.set_state(0,'Подготовка приложения…'); QTimer.singleShot(0,self.boot)

    def migrate_favourites(self):
        fav=self.db.get('fav',[]) or []; migrated=set(x for x in fav if isinstance(x,str))
        for x in tuple(migrated):
            if x.startswith('{') and len(x)<100_000:
                try:
                    old=ast.literal_eval(x)
                    if isinstance(old,dict): migrated.add(fingerprint({'out':old}))
                except (ValueError,SyntaxError,TypeError,MemoryError,RecursionError): pass
        if migrated!=set(x for x in fav if isinstance(x,str)): self.db.set('fav',sorted(migrated))

    def make_home(self):
        home=QWidget(); self.stack.addWidget(home); lay=QVBoxLayout(home); lay.setContentsMargins(4,0,4,0); lay.setSpacing(5 if self.compact else 8)
        lay.addStretch(1)
        self.power=Power(96 if self.height()<540 else 112 if self.compact else 150); self.power.clicked.connect(self.toggle); lay.addWidget(self.power,alignment=Qt.AlignmentFlag.AlignHCenter)
        self.status=label('Не подключено','title',True); lay.addWidget(self.status)
        self.substatus=label('Выберите сервер и подключитесь','muted',True); self.substatus.setFixedHeight(19); self.substatus.setToolTip('Текущее состояние'); lay.addWidget(self.substatus)
        lay.addStretch(1)
        self.server_panel=frame(); sl=QVBoxLayout(self.server_panel); sl.setContentsMargins(8,3,8,7); sl.setSpacing(2)
        self.card=ServerCard(); self.card.clicked.connect(lambda:self.go(1)); sl.addWidget(self.card)
        self.best_btn=button('Подключить лучший сервер',self.best,'primary'); self.best_btn.setFixedHeight(34); sl.addWidget(self.best_btn); lay.addWidget(self.server_panel)
        self.stats_clip=QWidget(); self.stats_clip.setMinimumHeight(0); self.stats_clip.setMaximumHeight(0)
        clip_lay=QVBoxLayout(self.stats_clip); clip_lay.setContentsMargins(0,0,0,0); clip_lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.stats=frame(); self.stats_height=122 if self.compact else 138; self.stats.setFixedHeight(self.stats_height)
        st=QVBoxLayout(self.stats); st.setContentsMargins(11,7,11,7); st.setSpacing(3)
        top=row(); top.addWidget(label('СЕССИЯ','section')); top.addStretch(); self.timer_label=label('00:00:00','muted'); self.timer_label.setStyleSheet('font-family:Consolas;font-size:12px;'); top.addWidget(self.timer_label); st.addLayout(top)
        rates=row(10)
        self.down=label('0.00'); self.up=label('0.00')
        for title,widget in [('↓  МБ/с',self.down),('↑  МБ/с',self.up)]:
            column=QVBoxLayout(); column.setSpacing(0); column.addWidget(label(title,'muted')); widget.setStyleSheet('font-family:Consolas;font-size:18px;font-weight:600;'); column.addWidget(widget); rates.addLayout(column,1)
        st.addLayout(rates); self.graph=Graph(); self.graph.setMinimumHeight(24 if self.compact else 32); st.addWidget(self.graph,1)
        self.total_label=label('Всего через VPN: '+human_bytes(self.total),'muted'); st.addWidget(self.total_label); clip_lay.addWidget(self.stats); lay.addWidget(self.stats_clip)
        self.stats_opacity=QGraphicsOpacityEffect(self.stats); self.stats_opacity.setOpacity(0); self.stats.setGraphicsEffect(self.stats_opacity)
        self.stats_anim=None; self.fade_anim=None; self.stats_open=False

    def make_servers(self):
        page=QWidget(); self.stack.addWidget(page); lay=QVBoxLayout(page); lay.setContentsMargins(4,3,4,0); lay.setSpacing(7)
        head=row(); head.addWidget(label('Серверы','title')); head.addStretch(); self.count=label('0','muted'); head.addWidget(self.count); lay.addLayout(head)
        top=row(); self.url=QLineEdit(); self.url.setPlaceholderText('Ссылка подписки или ключ'); self.url.returnPressed.connect(lambda:self.add(self.url.text())); top.addWidget(self.url,1)
        top.addWidget(button('Добавить',lambda:self.add(self.url.text()),'primary')); lay.addLayout(top)
        actions=row(4)
        for t,fn in [('Из буфера',lambda:self.add(QApplication.clipboard().text())),('Файл',self.import_file),('Обновить',self.update_subs)]: actions.addWidget(button(t,fn))
        self.ping_btn=button('Пинг',self.ping_all); actions.addWidget(self.ping_btn); lay.addLayout(actions)
        self.info=label('Нет подписок','muted'); self.info.setWordWrap(True); self.info.setMaximumHeight(52); self.info.setToolTip('Информация о подписках'); lay.addWidget(self.info)
        tools=row(); self.search=QLineEdit(); self.search.setPlaceholderText('Поиск по названию или протоколу'); self.search.textChanged.connect(lambda _:self.render_servers()); tools.addWidget(self.search,1)
        self.sort=QComboBox(); self.sort.addItems(['Пинг','Избранное','Название']); self.sort.setFixedWidth(108); self.sort.currentIndexChanged.connect(lambda _:self.render_servers()); tools.addWidget(self.sort); lay.addLayout(tools)
        self.list=QListWidget(); self.list.setItemDelegate(ServerDelegate(self.list)); self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection); self.list.setMouseTracking(True); self.list.itemClicked.connect(self.pick); self.list.itemActivated.connect(self.pick)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu); self.list.customContextMenuRequested.connect(self.server_menu); lay.addWidget(self.list,1)
        foot=label('ПКМ: избранное, сведения, удаление подписки','muted',True); lay.addWidget(foot)

    def make_settings(self):
        area=QScrollArea(); area.setWidgetResizable(True); area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); area.setFrameShape(QFrame.Shape.NoFrame)
        self.stack.addWidget(area); page=QWidget(); area.setWidget(page); lay=QVBoxLayout(page); lay.setContentsMargins(4,3,5,4); lay.setSpacing(9)
        lay.addWidget(label('Настройки','title'))
        def section(title):
            lay.addWidget(label(title.upper(),'section')); f=frame(); b=QVBoxLayout(f); b.setContentsMargins(10,8,10,8); b.setSpacing(5); lay.addWidget(f); return b
        ui=section('Внешний вид'); self.theme_switch=Segmented(['Тёмная','Светлая'],self.set_theme,int(self.theme=='light')); ui.addWidget(self.theme_switch)
        net=section('Подключение и маршрутизация'); net.addWidget(label('Режим работы','muted'))
        self.mode=Segmented(['Прокси','TUN'],lambda v:self.set_option('mode',v),int(bool(self.db.get('mode',0)))); net.addWidget(self.mode)
        self.toggles={}
        def toggle(l,k,t):
            b=Toggle(t,bool(self.db.get(k,False))); b.toggled.connect(lambda v,key=k:self.set_option(key,v)); l.addWidget(b); self.toggles[k]=b; return b
        for key,title in [('kill','Kill Switch'),('failover','Автопереключение при сбое'),('bypass','RU-сайты напрямую'),('ads','Блокировка рекламы')]: toggle(net,key,title)
        note=label('Kill Switch блокирует исходящий трафик после обнаруженного сбоя. Не гарантирует нулевую утечку при старте или смене сервера. Для полного системного охвата используйте TUN.','muted'); note.setWordWrap(True); net.addWidget(note)
        net.addWidget(label('Домены без VPN (через запятую)','muted')); self.direct=QLineEdit(str(self.db.get('direct','') or '')); self.direct.setPlaceholderText('bank.ru, example.com'); self.direct.editingFinished.connect(self.save_direct); net.addWidget(self.direct)
        net.addWidget(label('DNS через VPN','muted')); self.dns=QComboBox(); self.dns.addItems(cm.DNS_OPTIONS); dns=self.db.get('dns',cm.DNS_OPTIONS[0]); self.dns.setCurrentIndex(max(0,self.dns.findText(dns))); self.dns.currentTextChanged.connect(lambda v:self.set_option('dns',v)); net.addWidget(self.dns)
        self.restart_hint=label('Изменения маршрутизации применяются при следующем подключении.','muted'); self.restart_hint.setWordWrap(True); net.addWidget(self.restart_hint)
        sysbox=section('Система')
        for k,t in [('autostart','Автозапуск с Windows'),('tray','Сворачивать в трей'),('auto','Подключаться к лучшему при запуске')]: toggle(sysbox,k,t)
        sysbox.addWidget(button(f'Проверить обновления · {updater.VERSION}',lambda:self.check_update(True)))
        instruments=section('Инструменты'); a=row(); a.addWidget(button('Мой IP',self.check_ip)); a.addWidget(button('Тест скорости',self.speed_test)); instruments.addLayout(a)
        a=row(); a.addWidget(button('Лог ядра',self.open_log)); a.addWidget(button('Папка логов',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA))))); instruments.addLayout(a)
        self.result=label('Результаты инструментов появятся здесь.','muted'); self.result.setWordWrap(True); self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); instruments.addWidget(self.result)
        version=label('GAZYAVA VPN '+updater.VERSION+'  ·  sing-box 1.12.12','muted',True); lay.addWidget(version); lay.addStretch()

    def make_promos(self):
        page=QWidget(); self.stack.addWidget(page); lay=QVBoxLayout(page); lay.setContentsMargins(8,12,8,8); lay.setSpacing(14)
        lay.addWidget(label('GAZYAVA / EXPERIENCE','eyebrow'))
        lay.addWidget(label('Секретная комната','hero'))
        intro=label('Пасхалки, визуальные сцены и звук.','muted'); intro.setWordWrap(True); lay.addWidget(intro)
        panel=frame(); lay.addWidget(panel)
        promo=QVBoxLayout(panel)
        self.promo_warning=label('Некоторые коды реально выключают ПК. Сохраните открытые файлы. Активируя код, вы разрешаете этот эффект без отдельного подтверждения.','muted')
        self.promo_warning.setWordWrap(True); promo.addWidget(self.promo_warning)
        a=row(); self.promo_input=QLineEdit(); self.promo_input.setPlaceholderText('Введите код'); self.promo_input.returnPressed.connect(self.apply_promo); a.addWidget(self.promo_input,1); a.addWidget(button('Активировать',self.apply_promo,'primary')); promo.addLayout(a)
        self.promo_status=label('Секретные пасхалки GAZYAVA','muted'); self.promo_status.setWordWrap(True); promo.addWidget(self.promo_status); promo.addWidget(button('Сбросить эффекты',self.reset_promos))
        self.promo_sound=Toggle('Звуковые эффекты',bool(self.db.get('promo_sound',True))); self.promo_sound.toggled.connect(self.set_promo_sound); lay.addWidget(self.promo_sound)
        lay.addStretch()

    def set_promo_sound(self,value):
        self.db.set('promo_sound',value)
        if not value and hasattr(self,'promos'): self.promos.extra.stop()

    def set_theme(self,index):
        self.theme='light' if index else 'dark'; self.db.set('theme',self.theme); QApplication.instance().setStyleSheet(palette(self.theme))
        for w in self.findChildren(QWidget): w.update()
        self.list.viewport().update(); self.root.update()

    def go(self,i):
        self.stack.setCurrentIndex(i)
        if hasattr(self,'nav') and self.nav.currentIndex()!=i: self.nav.setCurrentIndex(i)

    def show_window(self):
        if self.quit_requested: return
        self.showNormal(); self.raise_(); self.activateWindow()

    def showMinimized(self):
        # TitleBar calls this method; X and Alt+F4 always request a real exit.
        if self.quit_requested: return
        if self.db.get('tray',False) and self.tray.isVisible(): self.hide()
        else: super().showMinimized()

    def bg(self,work,done):
        def job():
            try: result,error=work(),None
            except Exception as e: result,error=None,str(e)
            try: self.bridge.call.emit(lambda:done(result,error))
            except RuntimeError: pass  # Qt may already have destroyed the receiver.
        threading.Thread(target=job,daemon=True).start()

    def boot(self):
        if self.boot_busy or self.ready or self.quit_requested: return
        self.boot_busy=True; self.set_state(0,'Проверка предыдущего сеанса…'); self.power.setEnabled(False)
        legacy_proxy=bool(self.db.get('proxy_on')); legacy_block=bool(self.db.get('blocked')) and not self.db.get('emergency_rule_v23')
        def work():
            cm.cleanup_orphans(); cm.system_proxy(False,legacy=legacy_proxy); cm.firewall(False)
        def done(_,error):
            self.boot_busy=False; self.ready=not error; self.power.setEnabled(True)
            if self.quit_requested: self.maybe_quit(); return
            if error: self.set_state(0,'Ошибка подготовки · нажмите для повтора'); dialog(self,'Подготовка',error); return
            self.db.set('proxy_on',False); self.db.set('blocked',False); self.db.set('emergency_rule_v23',True); self.set_state(0)
            if legacy_block:
                dialog(self,'Старая политика Firewall','Версия 2.2 могла изменить глобальную политику Windows Firewall. Новая версия не меняет её автоматически. Если интернет заблокирован, проверьте исходящую политику всех профилей в wf.msc.')
            self.update_subs(then=self.auto_connect)
            if getattr(sys,'frozen',False): updater.cleanup()
            self.check_update()
        self.bg(work,done)

    def set_state(self,state,message=''):
        self.state=state; self.message=message; self.power.set_state(state)
        status=['Не подключено','Подключение…','Подключено','Интернет заблокирован'][state]
        if state==1 and message.startswith('Отключ'): status='Отключение…'
        self.status.setText(status)
        mode='TUN' if self.db.get('mode',0) else 'системный прокси'
        desc=message or (['Выберите сервер и подключитесь','Запуск защищённого туннеля',f'Активен {mode}','Нажмите кнопку для снятия блокировки'][state])
        self.substatus.setText(self.substatus.fontMetrics().elidedText(desc,Qt.TextElideMode.ElideRight,max(100,self.width()-38))); self.substatus.setToolTip(desc)
        self.show_stats(state==2); self.tray.setToolTip('ГАЗЯВА VPN · '+status)

    def show_stats(self,on):
        if on==self.stats_open: return
        self.stats_open=on
        if self.stats_anim: self.stats_anim.stop(); self.stats_anim.deleteLater()
        if self.fade_anim: self.fade_anim.stop(); self.fade_anim.deleteLater()
        self.stats_anim=QPropertyAnimation(self.stats_clip,b'maximumHeight',self); self.stats_anim.setDuration(270); self.stats_anim.setStartValue(self.stats_clip.maximumHeight()); self.stats_anim.setEndValue(self.stats_height if on else 0); self.stats_anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.fade_anim=QPropertyAnimation(self.stats_opacity,b'opacity',self); self.fade_anim.setDuration(230); self.fade_anim.setStartValue(self.stats_opacity.opacity()); self.fade_anim.setEndValue(1. if on else 0.)
        self.stats_anim.start(); self.fade_anim.start()

    def selected_record(self):
        old=self.db.get('server'); sub=self.db.get('server_sub'); key=self.db.get('server_id') or (fingerprint(old) if isinstance(old,dict) and old.get('out') else None)
        matches=[r for r in self.records if fingerprint(r[3])==key]
        if matches: return next((r for r in matches if r[0]==sub),matches[0])
        return next((r for r in self.records if valid(r[3])), self.records[0] if self.records else None)

    def choose(self,r):
        if r:
            self.db.set('server',r[3]); self.db.set('server_sub',r[0]); self.db.set('server_id',fingerprint(r[3]))
        else:
            self.db.set('server',None); self.db.set('server_sub',None); self.db.set('server_id',None)

    def favourite(self,s):
        fav=self.db.get('fav',[]) or []; return fingerprint(s) in fav or str(s.get('out')) in fav

    def metadata(self,r,active=False):
        if not r: return {'server':None}
        s=r[3]; k=fingerprint(s); err=s.get('error') or self.probe_errors.get(k)
        return {'server':s,'subscription':r[1],'fav':self.favourite(s),'ping':self.pings.get(k),'error':err,'active':active}

    def rank(self,records=None):
        records=list(self.records if records is None else records)
        def latency(r):
            s=r[3]; ms=self.pings.get(fingerprint(s)); return (not valid(s),ms is None or ms<0,ms if ms is not None and ms>=0 else 10**9)
        return sorted(records,key=lambda r:(latency(r),str(r[3].get('name','')).casefold()))

    def refresh(self):
        self.records=list(self.db.records()); self.render_servers()
        text='\n'.join(f'{t} · {i}' if i else t for t,i in self.db.q('SELECT title,info FROM subs')) or 'Нет подписок'
        self.info.setToolTip(text)
        self.info.setText(text if len(text)<150 else text[:147]+'…')
        self.count.setText(f'{sum(valid(r[3]) for r in self.records)} / {len(self.records)}')

    def render_servers(self):
        if not hasattr(self,'list'): return
        s=self.selected_record(); selected=(s[0],fingerprint(s[3])) if s else None
        items=self.rank(); mode=self.sort.currentIndex()
        if mode==1: items=sorted(items,key=lambda r:not self.favourite(r[3]))
        elif mode==2: items=sorted(items,key=lambda r:(not valid(r[3]),str(r[3].get('name','')).casefold()))
        search=self.search.text().casefold().strip(); scrollbar=self.list.verticalScrollBar(); scroll=scrollbar.value(); self.list.clear()
        for r in items:
            srv=r[3]; name=str(srv.get('name','')); kind=str(srv.get('out',{}).get('type',''))
            if search and search not in (name+' '+kind+' '+r[1]).casefold(): continue
            ident=(r[0],fingerprint(srv)); meta=self.metadata(r,ident==selected)
            it=QListWidgetItem(name); it.setData(Qt.ItemDataRole.UserRole,r); it.setData(Qt.ItemDataRole.UserRole+1,meta); it.setToolTip(meta.get('error') or f'{r[1]} · {kind.upper()}'); self.list.addItem(it)
        scrollbar.setValue(scroll)
        card_record=self.active if self.state==2 and self.active else s
        self.card.meta=self.metadata(card_record); self.card.setToolTip(self.card.meta.get('error') or (card_record[1] if card_record else 'Добавить подписку')); self.card.update()

    def pick(self,item):
        r=item.data(Qt.ItemDataRole.UserRole)
        if not r or self.busy or self.quit_requested: return
        err=r[3].get('error')
        if err: dialog(self,'Не поддерживается / Ошибка',err); return
        if self.probe_errors.get(fingerprint(r[3])):
            if not dialog(self,'Ошибка проверки',self.probe_errors[fingerprint(r[3])][:1800]+'\n\nПопробовать подключение?',True,'Подключить'): return
        self.choose(r); self.render_servers(); self.go(0)
        if self.state==2: self.connect_vpn(r)

    def server_menu(self,pos):
        it=self.list.itemAt(pos)
        if not it: return
        r=it.data(Qt.ItemDataRole.UserRole); srv=r[3]; menu=QMenu(self); star=menu.addAction('Убрать из избранного' if self.favourite(srv) else 'В избранное'); details=menu.addAction('Сведения / причина ошибки'); drop=menu.addAction('Удалить эту подписку'); chosen=menu.exec(self.list.viewport().mapToGlobal(pos))
        if chosen==star:
            fav=set(self.db.get('fav',[]) or []); key=fingerprint(srv)
            if self.favourite(srv):
                fav.discard(key); fav.discard(str(srv['out']))
                for legacy in tuple(fav):
                    if isinstance(legacy,str) and legacy.startswith('{'):
                        try:
                            if fingerprint({'out':ast.literal_eval(legacy)})==key: fav.discard(legacy)
                        except (ValueError,SyntaxError,TypeError,MemoryError,RecursionError): pass
            else: fav.add(key)
            self.db.set('fav',sorted(fav)); self.render_servers()
        elif chosen==details:
            err=srv.get('error') or self.probe_errors.get(fingerprint(srv)); dialog(self,'Сведения',f"{srv.get('name','')}\n{r[1]}\n{srv.get('out',{}).get('type','').upper()}\n"+(err or 'Конфигурация распознана.'))
        elif chosen==drop:
            if self.sub_busy: dialog(self,'Подписки','Дождитесь завершения обновления подписок.'); return
            if self.busy: return
            if not dialog(self,'Удалить подписку?',f'«{r[1]}» и все её серверы будут удалены.',True,'Удалить'): return
            was_active=bool(self.active and self.active[0]==r[0]); self.db.delete_sub(r[0]); self.refresh(); self.choose(self.selected_record()); self.render_servers()
            if was_active: self.disconnect_vpn()

    def add(self,text):
        text=str(text).strip()
        if not text or self.quit_requested: return
        urls=[]; local=[]
        if text.startswith(('{','[')) or '://' not in text: local=[text]
        else:
            for line in text.splitlines():
                line=line.strip()
                if not line: continue
                if re.match(r'^https?://',line,re.I):
                    urls.extend(line.split())
                elif line.split('://',1)[0].lower() not in ('vless','vmess','trojan','ss','shadowsocks','hy2','hysteria2','tuic','wg','wireguard','anytls','hysteria','hy','socks','socks4','socks4a','socks5','socks5h','http-proxy','https-proxy','ssh') and ('url=' in line or '://import/' in line or '://add/' in line):
                    try: urls.append(unwrap(line))
                    except ValueError: local.append(line)
                else: local.append(line)
        if urls and self.sub_busy: dialog(self,'Подписки','Идёт другое обновление. Повторите после завершения.'); return
        self.url.clear()
        if local: self.add_local('\n'.join(local),'Мои ключи')
        if urls: self.load(urls)

    def add_local(self,text,title):
        def work():
            servers=parse_text(text)
            if not servers: raise ValueError('Ключи не найдены')
            self.db.save_sub('key:'+uuid.uuid4().hex,title,'',servers)
            return len(servers)
        def done(n,e):
            if self.quit_requested: return
            self.refresh()
            if e: dialog(self,'Импорт',e)
            else: self.go(1)
        self.bg(work,done)

    def import_file(self):
        path,_=QFileDialog.getOpenFileName(self,'Импорт конфигурации','','Конфигурации (*.json *.conf *.txt *.ovpn);;Все файлы (*)')
        if not path: return
        def work():
            p=Path(path)
            if p.stat().st_size>12*1024*1024: raise ValueError('Файл превышает 12 МБ')
            data=p.read_text('utf-8-sig',errors='replace'); servers=parse_text(data)
            if not servers: raise ValueError('Файл пуст')
            self.db.save_sub('file:'+uuid.uuid4().hex,p.name,'',servers)
        def done(_,e):
            if self.quit_requested: return
            self.refresh()
            if e: dialog(self,'Импорт',e)
        self.bg(work,done)

    def load(self,urls,then=None,quiet=False):
        urls=list(dict.fromkeys(urls))
        if not urls:
            if then: then()
            return
        if self.sub_busy:
            if not quiet: dialog(self,'Подписки','Обновление уже выполняется.')
            if then: then()
            return
        if self.quit_requested: return
        self.sub_busy=True; self.info.setText('Загрузка подписок…')
        cancel=self.sub_cancel=threading.Event()
        def one(u):
            if cancel.is_set(): return
            try:
                title,info,servers=fetch_sub(u)
                if cancel.is_set(): return
                if not any(valid(s) for s in servers):
                    old=self.db.q('SELECT servers FROM subs WHERE url=?',u)
                    if old:
                        prior=[s for s in json.loads(old[0][0]) if valid(s)]
                        servers=prior+servers
                        if prior: info=(info+' · ' if info else '')+'Сохранены прежние ключи'
                if cancel.is_set(): return
                self.db.save_sub(u,title,info,servers); return None
            except Exception as e: return str(e)
        def work():
            # Subscription downloads must not hold CPython's executor shutdown open.
            # All threads here are daemon threads; only VPN lifecycle work is joined on exit.
            pending=Queue(); results=Queue()
            for u in urls: pending.put(u)
            def worker():
                while not cancel.is_set():
                    try: u=pending.get_nowait()
                    except Empty: return
                    error=one(u)
                    if error: results.put(error)
            workers=[threading.Thread(target=worker,daemon=True) for _ in range(min(4,len(urls)))]
            for t in workers: t.start()
            for t in workers: t.join()
            errors=[]
            while not results.empty(): errors.append(results.get_nowait())
            return errors
        def done(errors,error):
            self.sub_busy=False
            if self.quit_requested: return
            self.refresh()
            if (errors or error) and not quiet: dialog(self,'Подписки',error or '\n'.join(errors[:5]))
            if then: then()
        self.bg(work,done)

    def update_subs(self,then=None,quiet=False):
        self.load([r[0] for r in self.db.q('SELECT url FROM subs') if r[0].lower().startswith(('http://','https://'))],then,quiet)

    def quiet_update(self):
        if not self.quit_requested: self.update_subs(quiet=True); self.check_update()

    def ping_all(self,then=None,quiet=False):
        if self.ping_busy or self.quit_requested or self.busy: return
        if not self.ready or self.blocked:
            if not quiet: dialog(self,'Пинг','Ядро не готово или включена аварийная блокировка. Снимите блокировку кнопкой питания.')
            return
        servers=[r[3] for r in self.records if valid(r[3])]
        if not servers:
            if not quiet: self.go(1); dialog(self,'Серверы','Нет поддерживаемых ключей. Добавьте подписку.')
            return
        self.ping_busy=True; self.ping_cancel=threading.Event(); self.ping_btn.setEnabled(False); self.best_btn.setEnabled(False); self.ping_btn.setText('Проверка…'); self.best_btn.setText('Измерение задержки…')
        def done(result,error):
            self.ping_busy=False; self.ping_btn.setEnabled(True); self.best_btn.setEnabled(True); self.ping_btn.setText('Пинг'); self.best_btn.setText('Подключить лучший сервер')
            if self.quit_requested:
                self.cleanup_probes=bool(error); self.maybe_quit(); return
            if error:
                if not quiet: dialog(self,'Пинг',error)
                return
            self.pings,self.probe_errors=result; self.render_servers()
            if then: then()
        self.bg(lambda:cm.ping_all(servers,self.ping_cancel,True),done)

    def best(self,quiet=False):
        if self.busy or self.ping_busy: return
        def choose_best():
            good=[r for r in self.rank() if valid(r[3]) and self.pings.get(fingerprint(r[3]),-1)>=0]
            if not good:
                if not quiet: self.go(1); dialog(self,'Серверы','Ни один сервер не ответил за отведённое время. Можно выбрать сервер вручную.')
                return
            self.choose(good[0]); self.render_servers(); self.go(0); self.connect_vpn(good[0])
        self.ping_all(choose_best,quiet)

    def auto_connect(self):
        if self.db.get('auto',False) and self.state==0 and not self.quit_requested: self.best(True)

    def options(self):
        return (bool(self.db.get('mode',0)),bool(self.db.get('bypass',False)),bool(self.db.get('ads',False)),
                cm.domain_list(re.split(r'[,;\s]+',str(self.db.get('direct','') or ''))),self.db.get('dns',cm.DNS_OPTIONS[0]))

    def toggle(self):
        if self.quit_requested: return
        if not self.ready: self.boot(); return
        if self.busy:
            if self.state==1 and not self.message.startswith('Отключ'): self.core.cancel.set(); self.set_state(1,'Отмена подключения…')
            return
        if self.state in (2,3) or self.blocked: self.disconnect_vpn()
        else: self.connect_vpn()

    def connect_vpn(self,record=None,from_failure=False):
        if self.quit_requested or self.busy or not self.ready: return
        if self.ping_busy:
            self.ping_cancel.set(); dialog(self,'Подключение','Измерение задержки отменяется. Повторите подключение после завершения.'); return
        record=record or self.selected_record()
        if not record: self.go(1); return
        if not valid(record[3]): self.go(1); dialog(self,'Ошибка конфигурации',record[3].get('error','Некорректный ключ')); return
        try: opts=self.options()
        except ValueError as e: dialog(self,'Маршрутизация',str(e)); return
        credentials=None
        protocol=record[3].get('out',{}).get('type')
        if protocol=='openvpn':
            if not opts[0] or opts[1] or opts[2] or opts[3]:
                dialog(self,'OpenVPN','Для OpenVPN включите TUN и отключите обход RU/доменов и блокировку рекламы. DNS берётся из профиля.'); return
            if record[3]['out'].get('requires_auth'):
                if from_failure: return
                user,ok=QInputDialog.getText(self,'OpenVPN','Логин:')
                if not ok: return
                password,ok=QInputDialog.getText(self,'OpenVPN','Пароль:',QLineEdit.EchoMode.Password)
                if not ok: return
                credentials=(user,password)
        if protocol=='xhttp' and opts[0]:
            dialog(self,'XHTTP','XHTTP в этой версии работает только в режиме системного прокси.'); return
        was_protected=self.state==2 or self.blocked or from_failure; was_blocked=self.blocked; old=self.active
        kill=bool(self.db.get('kill',False)); failover=bool(self.db.get('failover',False)); self.busy=True; self.core.cancel.clear(); self.set_state(1)
        candidates=[record]
        if failover:
            seen={fingerprint(record[3])}
            if from_failure and old: seen.add(fingerprint(old[3]))
            for r in self.rank():
                k=fingerprint(r[3])
                if valid(r[3]) and k not in seen and r[3].get('out',{}).get('type') not in ('openvpn','xhttp'):
                    candidates.append(r); seen.add(k)
                    if len(candidates)>=4: break
        def work():
            if was_blocked: cm.firewall(False)
            errors=[]; bad={}
            for r in candidates:
                if self.core.cancel.is_set(): break
                try:
                    srv=dict(r[3],_ovpn_credentials=credentials) if r is record and credentials is not None else r[3]
                    generation=self.core.start(srv,*opts); return (r,generation,False,errors,bad)
                except Exception as e:
                    err=str(e); errors.append(str(r[3].get('name','Сервер'))+': '+err[:1100])
                    if err.startswith('sing-box check:'): bad[fingerprint(r[3])]=err
            locked=False
            if kill and was_protected and not self.core.cancel.is_set():
                try: cm.firewall(True); locked=True
                except Exception as e: errors.append(str(e))
            return (None,None,locked,errors,bad)
        def done(result,error):
            self.busy=False
            if self.quit_requested: self.maybe_quit(); return
            if error:
                self.blocked=was_blocked; self.set_state(3 if self.blocked else 0); self.active=None
                if not self.quit_requested: dialog(self,'Подключение',error)
                self.maybe_quit(); return
            used,generation,locked,errors,bad=result; self.blocked=locked; self.probe_errors.update(bad); self.db.set('blocked',locked)
            if used:
                self.active=used; self.choose(used); self.since=time.monotonic(); self.speed=(0,0); self.last_traffic=0.; self.graph.clear(); self.next_health=time.monotonic()+45
                self.db.set('proxy_on',not opts[0]); self.set_state(2,'Активен '+('TUN' if opts[0] else 'системный прокси'))
                if not self.quit_requested:
                    threading.Thread(target=self.core.traffic,args=(lambda d,u:self.bridge.traffic.emit(generation,d,u),generation),daemon=True).start()
            else:
                if self.core.alive() and not locked:
                    self.active=old; self.set_state(2,'Ошибка остановки ядра · попробуйте отключить')
                else:
                    self.active=None; self.since=0.; self.speed=(0,0); self.db.set('proxy_on',False); self.set_state(3 if locked else 0,'Подключение отменено' if self.core.cancel.is_set() else '')
                if errors and not self.quit_requested and not self.core.cancel.is_set(): dialog(self,'Подключение не удалось','\n\n'.join(errors)[:3200])
            self.refresh(); self.maybe_quit()
        self.bg(work,done)

    def disconnect_vpn(self):
        if self.busy or self.quit_requested: return
        self.busy=True; self.core.cancel.set(); self.set_state(1,'Отключение…'); was_blocked=self.blocked
        def work():
            self.core.stop()
            if was_blocked: cm.firewall(False)
        def done(_,error):
            self.busy=False
            if self.quit_requested: self.maybe_quit(); return
            if error:
                self.set_state(3 if was_blocked else 2 if self.core.alive() else 0,'Ошибка отключения');
                if not self.quit_requested: dialog(self,'Отключение',error)
            else:
                self.active=None; self.blocked=False; self.since=0.; self.speed=(0,0); self.db.set('blocked',False); self.db.set('proxy_on',False); self.set_state(0)
            self.render_servers(); self.maybe_quit()
        self.bg(work,done)

    def lost_connection(self):
        if self.busy or self.state!=2 or self.quit_requested: return
        self.busy=True; old=self.active; kill=bool(self.db.get('kill',False)); failover=bool(self.db.get('failover',False)); self.set_state(1,'Соединение потеряно…')
        def work():
            locked=False; errors=[]
            if kill:
                try: cm.firewall(True); locked=True
                except Exception as e: errors.append(str(e))
            try: self.core.stop()
            except Exception as e: errors.append(str(e))
            return locked,errors
        def done(result,error):
            self.busy=False
            if self.quit_requested: self.maybe_quit(); return
            locked,errors=result or (False,[error]); self.blocked=locked; self.speed=(0,0); self.since=0.; self.db.set('proxy_on',False); self.db.set('blocked',locked)
            self.set_state(3 if locked else 0); self.active=old if locked else None; self.render_servers()
            if self.quit_requested: self.maybe_quit(); return
            self.tray.showMessage('ГАЗЯВА VPN','Интернет заблокирован после сбоя' if locked else 'Соединение потеряно')
            if errors: dialog(self,'Сбой соединения','\n'.join(errors))
            # With Kill Switch active, keep the firewall lock until explicit user action.
            if failover and not kill:
                next_r=next((r for r in self.rank() if valid(r[3]) and (not old or fingerprint(r[3])!=fingerprint(old[3]))),None)
                if next_r: self.connect_vpn(next_r,True)
        self.bg(work,done)

    @pyqtSlot(object,object,object)
    def on_traffic(self,generation,down,up):
        if self.state!=2 or generation!=self.core.generation or self.quit_requested: return
        self.speed=(down,up); self.last_traffic=time.monotonic(); self.total+=down+up; self.db.set('total',self.total)

    def tick(self):
        if self.quit_requested: return
        if self.state==2:
            if not self.core.alive(): self.lost_connection(); return
            t=max(0,int(time.monotonic()-self.since)); self.timer_label.setText(f'{t//3600:02}:{t//60%60:02}:{t%60:02}')
            down,up=self.speed if time.monotonic()-self.last_traffic<3 else (0,0)
            self.down.setText(f'{down/2**20:7.2f}'); self.up.setText(f'{up/2**20:7.2f}'); self.graph.push(down,up); self.total_label.setText('Всего через VPN: '+human_bytes(self.total))
            if (self.db.get('failover') or self.db.get('kill')) and time.monotonic()>=self.next_health and not self.health_busy and not self.ping_busy:
                self.health_busy=True; self.next_health=time.monotonic()+45; generation=self.core.generation
                def done(ok,error):
                    self.health_busy=False
                    if self.state!=2 or self.core.generation!=generation or self.quit_requested: return
                    if not ok or error: self.lost_connection()
                self.bg(self.core.healthy,done)

    def set_option(self,key,value):
        old=self.db.get(key,False); self.db.set(key,value)
        if key in ('mode','bypass','ads','dns') and self.state==2: self.restart_hint.setText('Настройки изменены. Переподключитесь для применения.')
        if key=='autostart':
            box=self.toggles[key]; box.setEnabled(False)
            def done(_,error):
                box.setEnabled(True)
                if error:
                    self.db.set(key,old); box.blockSignals(True); box.setChecked(bool(old)); box.position=float(bool(old)); box.blockSignals(False); box.update(); dialog(self,'Автозапуск',error)
            self.bg(lambda:cm.autostart(value),done)

    def save_direct(self):
        try: cm.domain_list(re.split(r'[,;\s]+',self.direct.text()))
        except ValueError as e:
            self.direct.setToolTip(str(e)); self.restart_hint.setText(str(e)); return
        self.direct.setToolTip(''); self.set_option('direct',self.direct.text())
        if self.state==2: self.restart_hint.setText('Домены сохранены. Переподключитесь для применения.')

    def web(self,url):
        if self.blocked: raise RuntimeError('Снимите аварийную блокировку для сетевых инструментов')
        if self.state!=0:
            if self.state!=2 or not self.core.alive(): raise RuntimeError('Соединение не готово для проверки')
            if self.core.native_vpn is None:
                with cm.proxy_request(cm.PORT,url,25) as r: return r.read()
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(url,headers={'User-Agent':'GAZYAVA-VPN/2.4.0'}),timeout=25) as r: return r.read()

    def check_ip(self):
        self.result.setText('Проверка IP…')
        def work():
            j=json.loads(self.web('https://ipinfo.io/json')); return f"IP: {j.get('ip','—')} · {j.get('country','')} {j.get('city','')}"
        self.bg(work,lambda r,e:self.result.setText(r or e))

    def speed_test(self):
        self.result.setText('Тест загрузки (10 МБ)…')
        def work():
            t=time.perf_counter(); size=len(self.web('https://speed.cloudflare.com/__down?bytes=10000000')); return f'Загрузка: {size*8/1e6/max(.001,time.perf_counter()-t):.1f} Мбит/с'
        self.bg(work,lambda r,e:self.result.setText(r or e))

    def open_log(self):
        if cm.LOG.exists(): QDesktopServices.openUrl(QUrl.fromLocalFile(str(cm.LOG)))
        else: self.result.setText('Лог появится после запуска ядра.')

    def apply_promo(self):
        # System effects are authorized only by an explicit activation on the visible Codes page.
        if self.stack.currentIndex()!=3 or not self.promo_warning.isVisible() or self.quit_requested: return
        try: self.promo_status.setText(self.promos.apply(self.promo_input.text(),allow_shutdown=True))
        except Exception as e: self.promo_status.setText('Ошибка эффекта: '+str(e)[:200])
        self.promo_input.clear()
    def reset_promos(self): self.promos.reset(); self.promo_status.setText('Эффекты сброшены')

    def check_update(self,manual=False):
        if self.update_busy or self.quit_requested: return
        if manual and not getattr(sys,'frozen',False): dialog(self,'Обновления','Автообновление работает только в собранном EXE.'); return
        self.update_busy=True
        def done(r,error):
            self.update_busy=False
            if self.quit_requested: return
            if r: self.offer(r)
            elif manual: dialog(self,'Обновления',error or 'У вас последняя версия')
        self.bg(updater.check,done)

    def offer(self,release):
        tag,url,digest,notes=release
        if not dialog(self,'Обновление',f'Доступна версия {tag}\n\n{notes[:600]}\n\nУстановить?',True,'Установить','Позже') or self.quit_requested: return
        self.update_busy=True; self.result.setText('Скачивание обновления…')
        def done(new,error):
            self.update_busy=False
            if self.quit_requested: return
            if error: dialog(self,'Обновление',error); return
            self.update_pending=new; self.quit()
        self.bg(lambda:updater.download(url,digest),done)

    def closeEvent(self,e):
        if self.allow_close:
            e.accept()
            return
        e.ignore()  # only while asynchronous network cleanup is pending
        self.quit()

    def quit(self):
        if self.quit_requested: return
        self.quit_requested=True
        if hasattr(self,'promos'): self.promos.extra.stop()
        self.core.cancel.set(); self.ping_cancel.set(); self.sub_cancel.set()
        self.tick_timer.stop(); self.refresh_timer.stop()
        # Reject existing dialogs (including modal exec loops) before exiting.
        # Do not activate, reset or otherwise change the user's promo handlers.
        for child in self.findChildren(QDialog):
            if child.isVisible(): child.reject()
        self.go(0); self.set_state(1,'Отключение и выход…'); self.power.setEnabled(False)
        self.root.setEnabled(False)
        self.maybe_quit()

    def resume_after_exit_error(self):
        self.quit_requested=False; self.quitting=False; self.allow_close=False
        self.root.setEnabled(True); self.power.setEnabled(True)
        self.tick_timer.start(1000); self.refresh_timer.start(6*3600*1000)
        self.set_state(3 if self.blocked else 2 if self.core.alive() else 0)
        if QSystemTrayIcon.isSystemTrayAvailable(): self.tray.show()
        self.show_window()

    def finish_exit(self,code=0):
        self.allow_close=True
        self.tick_timer.stop(); self.refresh_timer.stop(); self.tray.hide()
        self.close()  # the final close event must be accepted
        if self.lock is not None: self.lock.unlock()
        # This callback is dispatched on the GUI thread. Unlike quit(), exit()
        # cannot be vetoed by another window's closeEvent.
        QApplication.exit(code)

    def maybe_quit(self):
        if not self.quit_requested or self.quitting or self.busy or self.boot_busy or self.ping_busy: return
        self.quitting=True
        def work():
            # Always try to restore the firewall even if core/proxy shutdown fails.
            try:
                self.core.stop()
                if self.cleanup_probes: cm.cleanup_orphans()
            finally: cm.firewall(False)
        def done(_,error):
            if error:
                self.resume_after_exit_error()
                if dialog(self,'Ошибка завершения',error+'\n\nПри выходе сетевые настройки могут остаться изменёнными. Выйти всё равно?',True,'Выйти','Остаться'):
                    self.quit_requested=True; self.quitting=True; self.finish_exit(1)
                return
            self.blocked=False; self.active=None; self.cleanup_probes=False
            try:
                self.db.set('blocked',False); self.db.set('proxy_on',False)
            except Exception as e:
                # Network cleanup succeeded; a storage error must not veto exit.
                if sys.stderr is not None: print('Shutdown state save:',e,file=sys.stderr)
            if self.update_pending:
                if self.lock is not None: self.lock.unlock()
                try: updater.apply(self.update_pending)
                except Exception as e:
                    if self.lock is not None: self.lock.tryLock(100)
                    self.update_pending=None; self.resume_after_exit_error(); dialog(self,'Обновление',str(e)); return
            self.finish_exit()
        self.bg(work,done)

    def session_end(self,_manager):
        # Windows is already ending the user's session; restore only our own settings.
        self.core.cancel.set(); self.ping_cancel.set(); self.sub_cancel.set()
        try:
            self.core.stop(); cm.firewall(False); self.db.set('blocked',False); self.db.set('proxy_on',False)
        except Exception:
            pass


def main():
    if os.name!='nt':
        print('GAZYAVA VPN поддерживает только Windows.',file=sys.stderr); return 1
    app=QApplication(sys.argv); app.setApplicationName('GAZYAVA VPN'); app.setStyle('Fusion'); app.setQuitOnLastWindowClosed(False)
    lock=QLockFile(QDir.tempPath()+'/gazyava.lock')
    if not lock.tryLock(100): return 0
    window=App(lock); window.setWindowOpacity(0); window.show(); intro=QPropertyAnimation(window,b'windowOpacity',window); intro.setDuration(280); intro.setStartValue(0.); intro.setEndValue(1.); intro.start()
    app.commitDataRequest.connect(window.session_end)
    return app.exec()


if __name__=='__main__': sys.exit(main())
