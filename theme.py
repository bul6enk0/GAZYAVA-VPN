"""Shared palette, Qt widgets and painting helpers for both themes."""
import math
from PyQt6.QtCore import Qt, QRectF, QPointF, QSize, QTimer, QVariantAnimation, QEasingCurve
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QFont, QPixmap, QFontMetrics, QRadialGradient
from PyQt6.QtWidgets import (QWidget, QAbstractButton, QPushButton, QLabel, QCheckBox, QStyledItemDelegate,
                             QStyle, QHBoxLayout, QVBoxLayout, QFrame, QDialog, QApplication)
from core_manager import RES

PALETTES = {
    'dark': dict(bg='#0E1118', card='#191E28', border='#303746', accent='#B3C3F0', text='#E5E7EB', muted='#A4AEC1',
                 hover='#252D3A', selected='#29354A', ink='#111722', good='#63C9A0', bad='#E07878', wait='#D0B99F'),
    'light': dict(bg='#F0F2F6', card='#FFFFFF', border='#D5DAE4', accent='#40577F', text='#202632', muted='#586474',
                  hover='#E5EAF1', selected='#DFE7F5', ink='#FFFFFF', good='#176D4D', bad='#A92E39', wait='#805B32'),
}
P = dict(PALETTES['dark'])


def palette(name):
    P.clear(); P.update(PALETTES.get(name, PALETTES['dark']))
    return f"""
QWidget {{color:{P['text']};font-family:'Segoe UI Variable','Segoe UI';font-size:13px;background:transparent;}}
QFrame#card,QWidget#card {{background:{P['card']};border:1px solid {P['border']};border-radius:14px;}}
QLabel#muted {{color:{P['muted']};}}
QLabel#title {{font-size:24px;font-weight:650;}}
QLabel#section {{font-size:12px;font-weight:650;color:{P['muted']};}}
QPushButton,QLineEdit,QComboBox {{background:{P['card']};border:1px solid {P['border']};border-radius:9px;padding:8px 11px;min-height:18px;}}
QPushButton:hover,QComboBox:hover {{background:{P['hover']};}}
QPushButton:pressed {{background:{P['selected']};}}
QPushButton:focus,QLineEdit:focus,QComboBox:focus {{border:1px solid {P['accent']};}}
QPushButton:disabled {{color:{P['muted']};background:{P['bg']};}}
QPushButton#primary {{background:{P['accent']};color:{P['ink']};border:1px solid {P['accent']};font-weight:650;}}
QPushButton#primary:hover {{background:{P['accent']};border:1px solid {P['text']};}}
QPushButton#ghost {{border:0;background:transparent;color:{P['muted']};}}
QPushButton#ghost:hover {{background:{P['hover']};color:{P['text']};}}
QComboBox QAbstractItemView,QMenu {{background:{P['card']};border:1px solid {P['border']};selection-background-color:{P['selected']};color:{P['text']};padding:4px;}}
QMenu::item {{padding:8px 15px;border-radius:5px;}}
QMenu::item:selected {{background:{P['selected']};}}
QListWidget {{border:0;outline:0;background:transparent;}}
QScrollArea {{border:0;background:transparent;}}
QScrollBar:vertical {{background:transparent;width:7px;margin:2px;}}
QScrollBar::handle:vertical {{background:{P['border']};border-radius:3px;min-height:28px;}}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {{background:transparent;}}
QToolTip {{background:{P['card']};color:{P['text']};border:1px solid {P['border']};padding:6px;}}
"""


def color(key):
    return QColor(P[key])


def mix(a, b, t):
    a, b = QColor(a), QColor(b)
    t = min(1., max(0., t))
    return QColor(*(round(x + (y-x)*t) for x,y in zip(a.getRgb(), b.getRgb())))


def rounded(p, rect, fill, border=None, radius=12):
    p.setBrush(fill)
    p.setPen(QPen(border, 1) if border else Qt.PenStyle.NoPen)
    p.drawRoundedRect(rect, radius, radius)


def painter(widget):
    p = QPainter(widget); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    return p


def label(text='', role='', align=False):
    w = QLabel(text); w.setTextFormat(Qt.TextFormat.PlainText)
    if role: w.setObjectName(role)
    if align: w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return w


def button(text, fn, role=''):
    b = QPushButton(text); b.setCursor(Qt.CursorShape.PointingHandCursor)
    if role: b.setObjectName(role)
    b.clicked.connect(lambda _: fn()); return b


def animate(widget, attr, to, duration=220):
    name = '_anim_' + attr
    old = getattr(widget, name, None)
    if old: old.stop(); old.deleteLater()
    a = QVariantAnimation(widget, duration=duration); setattr(widget, name, a)
    a.setStartValue(float(getattr(widget, attr))); a.setEndValue(float(to))
    a.setEasingCurve(QEasingCurve.Type.OutCubic)
    def change(value):
        setattr(widget, attr, float(value)); widget.update()
    a.valueChanged.connect(change); a.start()


class Shell(QWidget):
    def paintEvent(self, e):
        p = painter(self)
        area = QRectF(self.rect()).adjusted(.7,.7,-.7,-.7)
        rounded(p, area, color('bg'), color('border'), 19)
        glow = QRadialGradient(QPointF(area.width()*.5, area.height()*.22), max(1., area.width()*.73))
        tint = color('accent')
        tint.setAlpha(23)
        glow.setColorAt(0, tint)
        tint.setAlpha(0)
        glow.setColorAt(1, tint)
        p.setBrush(glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(area, 19, 19)


class Power(QAbstractButton):
    def __init__(self, size=142):
        super().__init__(); self.state = 0; self.hover = 0.; self.phase = 0; self.hair = False; self.hair_painter = None
        self.setFixedSize(size, size); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName('Подключить или отключить VPN')
        self.timer = QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(33)
    def tick(self):
        if self.state == 1:
            self.phase = (self.phase+9)%360; self.update()
    def enterEvent(self,e): animate(self,'hover',1); super().enterEvent(e)
    def leaveEvent(self,e): animate(self,'hover',0); super().leaveEvent(e)
    def set_state(self,state): self.state = state; self.update()
    def paintEvent(self,e):
        p = painter(self); s = min(self.width(), self.height()); c = QPointF(s/2,s/2); radius = s*.355
        accent = color(('accent','wait','good','bad')[self.state]); fill = mix(color('card'),color('hover'),self.hover)
        halo = QRadialGradient(c, s*.5)
        glow = QColor(accent)
        glow.setAlpha(39 if self.state == 2 else round(16+12*self.hover))
        halo.setColorAt(.62,glow)
        glow.setAlpha(0)
        halo.setColorAt(1,glow)
        p.setBrush(halo)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(c,s*.5,s*.5)
        for i in range(48):
            angle = i*math.tau/48
            radius_outer = s*.465
            radius_inner = radius_outer - (5 if i%4==0 else 2.5)
            tone = QColor(accent if self.state==2 or i%4==0 else color('border'))
            tone.setAlpha(145 if i%4==0 else 85)
            p.setPen(QPen(tone,1.3,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            p.drawLine(c+QPointF(math.cos(angle)*radius_inner,math.sin(angle)*radius_inner),
                       c+QPointF(math.cos(angle)*radius_outer,math.sin(angle)*radius_outer))
        p.setBrush(fill); p.setPen(QPen(color('border'),1)); p.drawEllipse(c,radius+6,radius+6)
        p.setBrush(color('selected') if self.state==2 else fill); p.setPen(QPen(accent,2 if self.state!=1 else 1)); p.drawEllipse(c,radius,radius)
        if self.state==1:
            p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(accent,3,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
            p.drawArc(QRectF(c.x()-radius,c.y()-radius,2*radius,2*radius),self.phase*16,94*16)
        k=s/142; p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(accent,4.4*k,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(c.x()-18*k,c.y()-13*k,36*k,36*k),125*16,290*16)
        p.drawLine(QPointF(c.x(),c.y()-20*k),QPointF(c.x(),c.y()+1*k))
        if self.hasFocus():
            p.setPen(QPen(color('muted'),1,Qt.PenStyle.DotLine)); p.drawEllipse(c,radius+10,radius+10)
        if self.hair and self.hair_painter: self.hair_painter(p,QRectF(self.rect()))


class Segmented(QWidget):
    def __init__(self, items, changed, index=0, height=42):
        super().__init__(); self.items=items; self.changed=changed; self.index=index; self.slide=float(index)
        self.setFixedHeight(height); self.setFocusPolicy(Qt.FocusPolicy.StrongFocus); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(' / '.join(items))
    def currentIndex(self): return self.index
    def setCurrentIndex(self,i):
        self.index=max(0,min(i,len(self.items)-1)); animate(self,'slide',self.index,220)
    def choose(self,i):
        if i!=self.index: self.setCurrentIndex(i); self.changed(i)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton: self.choose(int(e.position().x()*len(self.items)/max(1,self.width())))
    def keyPressEvent(self,e):
        if e.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right): self.choose((self.index+(-1 if e.key()==Qt.Key.Key_Left else 1))%len(self.items))
        else: super().keyPressEvent(e)
    def paintEvent(self,e):
        p=painter(self); r=QRectF(self.rect()).adjusted(.5,.5,-.5,-.5); rounded(p,r,color('card'),color('border'),11)
        w=(self.width()-8)/len(self.items); h=self.height()-8
        rounded(p,QRectF(4+w*self.slide,4,w,h),color('selected'),None,8)
        for i,t in enumerate(self.items):
            p.setPen(color('text') if i==self.index else color('muted')); p.setFont(QFont('Segoe UI',10,QFont.Weight.DemiBold if i==self.index else QFont.Weight.Normal))
            p.drawText(QRectF(4+i*w,4,w,h),Qt.AlignmentFlag.AlignCenter,t)


class Toggle(QCheckBox):
    def __init__(self,text,checked=False):
        super().__init__(text); self.setChecked(checked); self.position=float(checked); self.setMinimumHeight(36)
        self.setCursor(Qt.CursorShape.PointingHandCursor); self.toggled.connect(lambda v:animate(self,'position',int(v),180))
    def hitButton(self,pos): return self.rect().contains(pos)
    def paintEvent(self,e):
        p=painter(self); r=QRectF(self.rect()); track=QRectF(r.right()-45,r.center().y()-10,40,20)
        p.setFont(self.font()); p.setPen(color('text') if self.isEnabled() else color('muted'))
        p.drawText(r.adjusted(3,0,-55,0),Qt.AlignmentFlag.AlignVCenter|Qt.TextFlag.TextWordWrap,self.text())
        rounded(p,track,mix(color('border'),color('accent'),self.position),None,10)
        p.setBrush(mix(color('muted'),color('ink'),self.position)); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(track.left()+10+20*self.position,track.center().y()),7,7)
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(color('accent'),1,Qt.PenStyle.DotLine)); p.drawRoundedRect(r.adjusted(1,1,-1,-1),7,7)


class Graph(QWidget):
    def __init__(self):
        super().__init__(); self.data=[(0,0)]*60; self.setMinimumHeight(32); self.setMaximumHeight(55)
        self.setAccessibleName('График входящего и исходящего трафика')
    def clear(self): self.data=[(0,0)]*60; self.update()
    def push(self,d,u): self.data=self.data[1:]+[(d,u)]; self.update()
    def paintEvent(self,e):
        p=painter(self); w,h=self.width(),self.height(); maxv=max(64*1024,max(max(x) for x in self.data));
        p.setPen(QPen(color('border'),1));
        for i in (.25,.5,.75): p.drawLine(QPointF(0,h*i),QPointF(w,h*i))
        for j,key in ((1,'muted'),(0,'accent')):
            path=QPainterPath()
            for i,v in enumerate(self.data):
                point=QPointF(i*(w-2)/59,h-3-v[j]/maxv*(h-6))
                if i: path.lineTo(point)
                else: path.moveTo(point)
            if j==0:
                fill=QPainterPath(path); fill.lineTo(w-2,h); fill.lineTo(0,h); fill.closeSubpath(); c=color(key); c.setAlpha(25); p.fillPath(fill,c)
            p.setPen(QPen(color(key),1.6)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawPath(path)


NAMES={'de':'german германи','nl':'nether нидерланд голланд','fi':'finland финлянди','se':'sweden швеци',
       'us':'usa united states сша америк','gb':'united kingdom britain британ англи','fr':'france франц','pl':'poland польш',
       'tr':'turkey турци','kz':'kazakh казах','ru':'russia росси','ch':'switzerland швейцар','at':'austria австри',
       'lv':'latvia латви','lt':'lithuania литв','ee':'estonia эстони','jp':'japan япони','sg':'singapore сингапур',
       'hk':'hong kong гонконг','ae':'emirates оаэ дубай','ca':'canada канад','es':'spain испани','it':'italy итали',
       'cz':'czech чехи','am':'armenia армени','ge':'georgia грузи','vn':'vietnam вьетнам','kg':'kyrgyz кыргыз киргиз'}


def flag(name):
    import re
    cc=''.join(chr(ord(c)-0x1F1E6+97) for c in name if 0x1F1E6<=ord(c)<=0x1F1FF)[:2]
    clean=''.join(c for c in name if not 0x1F1E6<=ord(c)<=0x1F1FF).strip()
    low=clean.lower(); cc=cc or next((k for k,v in NAMES.items() if any(x in low for x in v.split())), '')
    cc=cc or next((x.lower() for x in re.findall(r'\b[A-Z]{2}\b',clean) if x.lower() in NAMES),'')
    return cc,clean or name


def draw_icon(p,rect,cc=''):
    pix=QPixmap(str(RES/'flags'/f'{cc}.png')) if cc else QPixmap()
    if pix.isNull(): pix=QPixmap(str(RES/'logo.png'))
    path=QPainterPath(); path.addEllipse(rect); p.save(); p.setClipPath(path)
    if pix.isNull():
        p.fillPath(path,color('selected')); p.setPen(color('accent')); p.setFont(QFont('Segoe UI',12,QFont.Weight.Bold)); p.drawText(rect,Qt.AlignmentFlag.AlignCenter,cc.upper() or 'G')
    else:
        side=min(pix.width(),pix.height()); p.drawPixmap(rect,pix,QRectF((pix.width()-side)/2,(pix.height()-side)/2,side,side))
    p.restore(); p.setPen(QPen(color('border'),1)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawEllipse(rect)


def elide(p,text,w): return p.fontMetrics().elidedText(str(text),Qt.TextElideMode.ElideRight,max(0,int(w)))


def draw_server(p,rect,meta,home=False):
    r=QRectF(rect).adjusted(.5,.5,-.5,-.5); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if not home: rounded(p,r,color('selected') if meta.get('active') else color('card'),color('accent') if meta.get('active') else color('border'),11)
    s=meta.get('server'); cc,name=flag(str(s.get('name',''))) if s else ('','Добавить подписку')
    draw_icon(p,QRectF(r.left()+11,r.center().y()-17,34,34),cc)
    x=r.left()+55; right=r.right()-12; p.setFont(QFont('Segoe UI',10,QFont.Weight.DemiBold)); p.setPen(color('text'))
    if meta.get('fav'): name='★ '+name
    p.drawText(QRectF(x,r.top()+10,right-x-4,19),Qt.AlignmentFlag.AlignVCenter,elide(p,name,right-x-4))
    kind=str(s.get('out',{}).get('type','')).upper() if s else 'НЕТ СЕРВЕРА'
    if s and s.get('out',{}).get('transport',{}).get('type') == 'xhttp': kind += ' · XHTTP'
    err=meta.get('error'); ms=meta.get('ping')
    tail='Ошибка' if err else ('—' if ms is None else 'Нет ответа' if ms<0 else f'{ms} мс')
    p.setFont(QFont('Segoe UI',8)); p.setPen(color('bad') if err or (ms is not None and ms<0) else color('good') if ms is not None else color('muted'))
    tw=p.fontMetrics().horizontalAdvance(tail)+8
    p.drawText(QRectF(right-tw,r.top()+32,tw,17),Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter,tail)
    p.setFont(QFont('Segoe UI',8,QFont.Weight.DemiBold)); kw=min(p.fontMetrics().horizontalAdvance(kind)+12,max(35,right-x-tw-8))
    rounded(p,QRectF(x,r.top()+33,kw,16),color('hover'),None,5); p.setPen(color('muted')); p.drawText(QRectF(x+5,r.top()+33,kw-9,16),Qt.AlignmentFlag.AlignCenter,elide(p,kind,kw-9))
    if home and meta.get('subscription'):
        p.setFont(QFont('Segoe UI',8)); p.setPen(color('muted')); p.drawText(QRectF(x+kw+6,r.top()+32,right-tw-x-kw-8,17),Qt.AlignmentFlag.AlignVCenter,elide(p,meta['subscription'],right-tw-x-kw-8))


class ServerCard(QAbstractButton):
    def __init__(self):
        super().__init__(); self.meta={}; self.setFixedHeight(59); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName('Выбранный сервер')
    def paintEvent(self,e):
        p=painter(self); draw_server(p,self.rect(),self.meta,True)


class ServerDelegate(QStyledItemDelegate):
    def sizeHint(self,option,index): return QSize(100,65)
    def paint(self,p,option,index):
        p.save(); draw_server(p,option.rect.adjusted(1,2,-1,-3),index.data(Qt.ItemDataRole.UserRole+1) or {}); p.restore()


class TitleBar(QWidget):
    def __init__(self,window):
        super().__init__(); row=QHBoxLayout(self); row.setContentsMargins(2,0,0,0); row.setSpacing(7)
        logo=QLabel(); logo.setFixedSize(32,32); pix=QPixmap(str(RES/'logo.png'))
        if pix.isNull(): logo.setText('G'); logo.setStyleSheet('font-size:22px;font-weight:700')
        else: logo.setPixmap(pix.scaled(32,32,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        row.addWidget(logo); name=label('ГАЗЯВА VPN'); name.setFont(QFont('Segoe UI',12,QFont.Weight.Bold)); row.addWidget(name); row.addStretch()
        for t,fn,tip in (('−',window.minimize_window,'Свернуть'),('×',window.close,'Закрыть')):
            b=button(t,fn,'ghost'); b.setFixedSize(33,31); b.setToolTip(tip); b.setAccessibleName(tip); row.addWidget(b)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton and self.window().windowHandle(): self.window().windowHandle().startSystemMove()


def dialog(parent,title,body,ask=False,yes='Продолжить',no='Отмена'):
    d=QDialog(parent); d.setWindowFlags(Qt.WindowType.Dialog|Qt.WindowType.FramelessWindowHint); d.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    outer=QVBoxLayout(d); outer.setContentsMargins(0,0,0,0); shell=Shell(); outer.addWidget(shell); lay=QVBoxLayout(shell); lay.setContentsMargins(22,20,22,18); lay.setSpacing(13)
    heading=label(title,'title'); heading.setWordWrap(True); lay.addWidget(heading)
    text=label(str(body)); text.setWordWrap(True); text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); lay.addWidget(text)
    row=QHBoxLayout(); lay.addLayout(row)
    if ask: row.addWidget(button(no,d.reject))
    row.addWidget(button(yes if ask else 'Понятно',d.accept,'primary')); d.setFixedWidth(370)
    return d.exec()==QDialog.DialogCode.Accepted
