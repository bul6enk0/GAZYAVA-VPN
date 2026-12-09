"""Local audiovisual Easter eggs and user-confirmed Windows power-off."""
import math
import os
import subprocess
import sys
from pathlib import Path
import random
import time
from urllib.parse import quote
from PyQt6.QtCore import (Qt, QObject, QTimer, QPointF, QRectF, QUrl, QPropertyAnimation,
                          QEasingCurve, QByteArray, QBuffer, QIODevice, QEvent)
from PyQt6.QtGui import (QColor, QPainter, QRadialGradient, QPainterPath, QPen, QPolygonF, QFont, QPixmap,
                         QDesktopServices, QImageReader)
from PyQt6.QtWidgets import (QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                             QGraphicsOpacityEffect, QMessageBox)
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from promo_extra import Extra, ALIASES as EXTRA_ALIASES
from theme import Shell, button, label, painter, rounded, color

LINKS = {
    'improv': 'https://ru.wikipedia.org/wiki/' + quote('Импровизаторы_(телешоу)'),
    'tiktok': 'https://www.tiktok.com/@bloodyshina/video/7705399371377970440?is_from_webapp=1&sender_device=pc&web_id=7624507712135955975',
    'note': 'https://bul6enko.s-ul.eu/vqHcxzjl',
    'citrus': 'https://bul6enko.s-ul.eu/8pSoI88p',
}
ALIASES = {
    'kom14no':'watermark', 'nekom14no':'unwatermark', 'skyhous':'shutdown', 'dimadarnisk':'shutdown',
    'viilikk':'trade', 'om3galuuul':'concert', 'reedgn':'vietnam', 'sbrm13':'hair', 'sbrm':'hair',
    'gasvvv':'tractor', 'yqmova':'fuggler', 'ovik':'fuggler', 'prymlan':'blackout',
    'megadildo228':'beads', 'медил':'beads', 'cho_mey':'improv', 'мэй':'improv',
    'korneez':'upgrade', 'motyansky':'upgrade', 'siewru':'milk', 'batonchikp':'vip',
    'ktebat':'gold', 'psinachoo':'bios', 'kulicchh':'pylons', 'кулич':'pylons',
    'shina':'tiktok', 'shina_oh':'tiktok', 'bellshik':'note', 'influccat':'jar', 'инфлюкет':'jar',
    'c1trus':'citrus', 'c1trusss':'citrus', 'цитрус':'citrus',
}

ALIASES.update(EXTRA_ALIASES)

def poly(p, points, fill, stroke=None, width=1):
    p.setBrush(QColor(fill)); p.setPen(QPen(QColor(stroke),width) if stroke else Qt.PenStyle.NoPen)
    p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in points]))


def box(p,x,y,w,h,fill,rad=5,stroke=None): rounded(p,QRectF(x,y,w,h),QColor(fill),QColor(stroke) if stroke else None,rad)


def circle(p,x,y,r,fill,stroke=None,width=1):
    p.setBrush(QColor(fill)); p.setPen(QPen(QColor(stroke),width) if stroke else Qt.PenStyle.NoPen); p.drawEllipse(QPointF(x,y),r,r)


def text(p,x,y,w,h,value,size=14,ink='#ffffff',bold=False,mono=False):
    p.setPen(QColor(ink)); p.setFont(QFont('Consolas' if mono else 'Segoe UI',size,QFont.Weight.Bold if bold else QFont.Weight.Normal))
    p.drawText(QRectF(x,y,w,h),Qt.AlignmentFlag.AlignCenter|Qt.TextFlag.TextWordWrap,str(value))


def star(cx,cy,r,n=5):
    return [(cx+math.sin(i*math.pi/n)*r*(1 if i%2==0 else .42),cy-math.cos(i*math.pi/n)*r*(1 if i%2==0 else .42)) for i in range(n*2)]


def flag_vn(p,x,y,w,h):
    box(p,x,y,w,h,'#da251d',5); poly(p,star(x+w/2,y+h/2,h*.33),'#ffdf00')


def flag_kg(p,x,y,w,h):
    box(p,x,y,w,h,'#e62930',5); cx,cy=x+w/2,y+h/2; r=h*.24
    for i in range(40):
        a=i*math.tau/40; b=a+.07
        poly(p,[(cx+math.cos(a-.045)*r,cy+math.sin(a-.045)*r),(cx+math.cos(b)*r*1.35,cy+math.sin(b)*r*1.35),(cx+math.cos(a+.045)*r,cy+math.sin(a+.045)*r)],'#ffda31')
    circle(p,cx,cy,r,'#ffda31'); circle(p,cx,cy,r*.61,'#ffda31','#e62930',2)
    p.setPen(QPen(QColor('#e62930'),2));
    for i in (-1,0,1):
        p.drawLine(QPointF(cx-r*.5,cy+i*r*.22),QPointF(cx+r*.5,cy+i*r*.22+r*.17))
        p.drawLine(QPointF(cx+i*r*.22,cy-r*.5),QPointF(cx+i*r*.22-r*.17,cy+r*.5))


def hair_painter(p,rect):
    """Stylized long red side-swept hair, drawn on the power button."""
    p.save(); p.translate(rect.topLeft()); p.scale(rect.width()/142,rect.height()/142)
    for pts,c in [([(26,53),(22,30),(38,15),(72,9),(106,24),(118,48),(114,104),(100,131),(98,87),(103,53),(78,35),(60,44),(40,47),(37,87),(30,115),(23,100)],'#76251f'),
                  ([(29,45),(27,27),(49,13),(79,12),(104,24),(107,44),(97,67),(96,110),(89,130),(86,97),(93,61),(86,40),(58,48),(41,43),(35,73),(31,105),(24,94)],'#b53d2f'),
                  ([(34,31),(49,18),(83,15),(98,27),(75,30),(57,41),(46,42)],'#dc6547')]:
        poly(p,pts,c)
    p.restore()


class Watermark(QWidget):
    def __init__(self,parent):
        super().__init__(parent); self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents); self.setFixedSize(237,70)
        self.opacity=QGraphicsOpacityEffect(self); self.setGraphicsEffect(self.opacity); self.anim=None; self.hide()
    def paintEvent(self,e):
        p=painter(self); box(p,0,0,self.width(),self.height(),'#1e2532',8,'#929fb5')
        text(p,8,2,221,24,'Активация Windows',12,'#e8eaf0',True)
        text(p,8,26,221,20,'Переведите 5 000 рублей',10,'#c9ced7')
        text(p,8,47,221,18,'Пасхалка • перевод не требуется',8,'#b3c3f0')
    def set_visible(self,on):
        if self.anim: self.anim.stop()
        if on:
            if self.isHidden(): self.opacity.setOpacity(0)
            self.show(); self.raise_()
        self.anim=QPropertyAnimation(self.opacity,b'opacity',self); self.anim.setDuration(300); self.anim.setStartValue(self.opacity.opacity()); self.anim.setEndValue(1 if on else 0)
        if not on: self.anim.finished.connect(self.hide)
        self.anim.start()


class Scene(QWidget):
    def __init__(self,parent,kind,duration):
        super().__init__(parent); self.kind=kind; self.duration=duration; self.started=time.monotonic(); self.t=0
        self.setGeometry(parent.rect()); self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.interactive=kind == 'bios'; self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents,not self.interactive)
        if self.interactive: self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.rng=random.Random(331); self.particles=[(self.rng.random(),self.rng.random(),self.rng.random(),self.rng.randint(0,5)) for _ in range(64)]
        self.timer=QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(33)
        self.show(); self.raise_()
        if self.interactive: self.setFocus()
    def tick(self):
        self.t=time.monotonic()-self.started
        if self.duration and self.t>=self.duration: self.close_scene()
        else: self.update()
    def close_scene(self): self.timer.stop(); self.hide(); self.deleteLater()
    def keyPressEvent(self,e):
        if e.key()==Qt.Key.Key_Escape: self.close_scene()
        else: super().keyPressEvent(e)
    def mousePressEvent(self,e):
        if self.interactive: self.close_scene()
    def paintEvent(self,e):
        p=painter(self); w,h=self.width(),self.height(); t=self.t; k=self.kind
        fade=min(1,t/.22,(self.duration-t)/.55 if self.duration else 1); p.setOpacity(max(0,fade))
        if k in ('fuggler','gold','vip','milkjar','vietnam','poles'):
            glow=QRadialGradient(QPointF(w*.5,h*.43),max(w,h)*.75)
            glow.setColorAt(0,QColor(75,90,120,58)); glow.setColorAt(.55,QColor(12,16,25,100)); glow.setColorAt(1,QColor(5,7,12,175))
            p.fillRect(self.rect(),glow)
        if k=='bios':
            self.system_scene(p,w,h,t,k); return
        if k=='blackout':
            v=(.22 if .28<t<.42 else min(1,t*3)) if t<.66 else 1 if t<self.duration-.4 else (self.duration-t)*2.5
            p.fillRect(self.rect(),QColor(0,0,0,round(max(0,min(1,v))*255))); return
        if k=='tractor':
            x=-160+(w+340)*min(1,t/self.duration); y=h*.7
            p.save(); p.translate(x,y); p.scale(1.05,1.05)
            box(p,1,7,128,12,'#604938',2); box(p,49,-38,55,49,'#498b41',6,'#264e24'); box(p,11,-17,50,24,'#6fae52',4)
            box(p,60,-31,30,27,'#c4e7ef',3,'#304b49'); box(p,11,-22,5,20,'#313b37',1); box(p,12,-32,7,5,'#4e5455',1)
            for xx,yy,r in ((30,21,17),(98,16,24)):
                circle(p,xx,yy,r,'#24272d','#111318',2); circle(p,xx,yy,r*.54,'#d7c593','#5c574b',2)
                for j in range(8):
                    a=j*math.tau/8+t*4; p.setPen(QPen(QColor('#67716f'),3)); p.drawLine(QPointF(xx+math.cos(a)*r*.77,yy+math.sin(a)*r*.77),QPointF(xx+math.cos(a)*r*.98,yy+math.sin(a)*r*.98))
            text(p,47,-46,60,14,'ГАЗЯВА',8,'#e9edd6',True); p.restore(); return
        if k=='fuggler':
            p.save(); p.translate(w/2,h*.45+math.sin(t*5)*5); p.scale(min(w/400,1.1),min(w/400,1.1))
            for x in (-65,65): circle(p,x,-73,28,'#895d94','#68436c',3)
            box(p,-79,-92,158,186,'#9b72a6',46,'#694573'); box(p,-94,-5,34,72,'#9b72a6',15); box(p,60,-5,34,72,'#9b72a6',15)
            for x in (-43,43):
                circle(p,x,-35,21,'#eee5d2','#473f4a',2)
                for dx in (-5,5):
                    for dy in (-5,5): circle(p,x+dx,-35+dy,2.9,'#483343')
                box(p,x-19,80,38,25,'#9b72a6',10)
            box(p,-49,5,98,45,'#4c2639',16)
            for i in range(7): box(p,-40+i*12,8,10,19+(i%3)*3,'#f8eaca',3,'#bba58c')
            text(p,-100,110,200,30,'FUGGLER!',18,'#ead2ef',True); p.restore(); return
        if k in ('beads','gold'):
            for i,(a,b,c,n) in enumerate(self.particles):
                x=(a*w+math.sin(t*2+i)*12)%w; y=((b*h+t*(95+c*180))%(h+55))-30
                r=5+c*8
                if k=='beads':
                    cols=['#fa7585','#b38ce5','#65c7d7','#ead774','#7bcfa0','#e8eef1']
                    circle(p,x,y,r,cols[n],'#ffffff',.8); circle(p,x-r*.28,y-r*.35,r*.23,'#ffffff')
                    if i%5==0: circle(p,x,y-2*r,r*.65,cols[(n+1)%6])
                elif n<4:
                    circle(p,x,y,r+3,'#e9b33a','#a46c1a',2); circle(p,x,y,r-1,'#f6d46f','#d18d20'); text(p,x-r,y-r,2*r,2*r,'$',9,'#9c671b',True)
                elif n==4: box(p,x-15,y,30,13,'#dbad36',3,'#fff0a0')
                else: box(p,x-16,y,33,16,'#72b98a',2,'#326b4d'); text(p,x-16,y,33,16,'100',8,'#e8f5d6',True)
            return
        if k=='milk':
            progress=min(1,t/2.2); path=QPainterPath(QPointF(0,0)); path.lineTo(w,0)
            for i in range(13,-1,-1):
                x=w*i/13; depth=h*progress*(.46+.47*math.sin(i*1.87+t*.55)**2)
                path.cubicTo(QPointF(x+w/30,depth*.72),QPointF(x+w/30,depth),QPointF(x,depth))
            path.lineTo(0,0); path.closeSubpath(); p.fillPath(path,QColor('#f6f7ee'))
            for i in range(11):
                x=(i+.5)*w/11; y=h*progress*(.66+.23*math.sin(i*1.7)**2); circle(p,x,y,4+i%4,'#fbfff4')
            return
        if k=='vietnam':
            bw=min(w*.7,290); bh=bw*.64; y=h*.45-bh/2+math.sin(t*3)*6; flag_vn(p,(w-bw)/2,y,bw,bh); return
        if k=='vip':
            bw=min(w*.65,260); x=(w-bw)/2; y=h*.48
            flag_kg(p,x,y,bw,bw*.58); cx=w/2; cy=y-63+math.sin(t*3)*5
            poly(p,[(cx-47,cy-15),(cx-23,cy-40),(cx+23,cy-40),(cx+47,cy-15),(cx,cy+42)],'#ed71c7','#ffffff',2)
            poly(p,[(cx-47,cy-15),(cx+47,cy-15),(cx,cy+42)],'#c240a0'); poly(p,[(cx-23,cy-40),(cx+23,cy-40),(cx,cy-15)],'#ffe1f6'); poly(p,[(cx,cy-15),(cx+19,cy-15),(cx,cy+42),(cx-19,cy-15)],'#f5a1dd')
            return
        if k=='jar':
            x=w/2-64; y=h*.46-91+math.sin(t*3)*4
            box(p,x,y,128,190,'#eef5ed',20,'#a9c2c8'); box(p,x+7,y+16,114,165,'#fffef1',15,'#d1e1dc')
            box(p,x+18,y-13,92,25,'#637c9f',5,'#394d69'); box(p,x+13,y+70,102,65,'#d7e8f6',4)
            text(p,x+13,y+72,102,32,'МОЛОКО',14,'#2b4763',True); text(p,x+13,y+104,102,26,'5 ЛИТРОВ',12,'#2b4763',True); return
        if k=='pylons':
            n=min(6,1+int(t/0.85)); p.setPen(QPen(QColor('#b5bdcc'),2))
            for i in range(n):
                x=w*(i+1)/7; y=h*.58; s=22
                p.setPen(QPen(QColor('#b5bdcc'),2))
                p.drawLine(QPointF(x-s*.6,y+62),QPointF(x,y-48)); p.drawLine(QPointF(x+s*.6,y+62),QPointF(x,y-48))
                for j in (0,1,2):
                    yy=y-25+j*28; p.drawLine(QPointF(x-s,yy),QPointF(x+s,yy)); p.drawLine(QPointF(x-s*.5,yy),QPointF(x+s*.5,yy+28)); p.drawLine(QPointF(x+s*.5,yy),QPointF(x-s*.5,yy+28))
                    if i:
                        prev=w*i/7; path=QPainterPath(QPointF(prev+s,yy)); path.quadTo(QPointF((prev+x)/2,yy+11),QPointF(x-s,yy)); p.drawPath(path)
                text(p,x-18,y+68,36,26,str(i+1),14,'#b3c3f0',True,True)
            text(p,0,h*.25,w,45,'Столбы ЛЭП: '+str(n),22,'#ffffff',True,True)
    def system_scene(self,p,w,h,t,k):
        p.fillRect(self.rect(),QColor('#172a8b')); box(p,9,10,w-18,h-20,'#a9b5c7',0,'#eaf0f9'); box(p,12,13,w-24,38,'#263f9d',0)
        text(p,12,13,w-24,38,'GAZYAVA BIOS UTILITY',14,'#ffffff',True,True)
        lines=['Main     Advanced     Boot     Exit','', 'System Information','Processor: GAZYAVA CORE','Memory:  640 KB (шутка)','VPN Core: sing-box 1.12.12','Secure Boot: MEME MODE','', 'No system settings were changed.']
        for i,s in enumerate(lines):
            yy=62+i*24
            if yy<h-38: text(p,15,yy,w-30,24,s,10,'#152c79',i in (0,2),True)
        box(p,12,h-39,w-24,26,'#263f9d',0); text(p,12,h-39,w-24,26,'ESC: Exit  |  CLICK: Return',9,'#ffffff',False,True)


class Roulette(QWidget):
    def __init__(self,parent):
        super().__init__(parent); self.setFixedHeight(104); self.offset=0.; self.win=False; self.timer=QTimer(self); self.timer.timeout.connect(self.tick); self.finished=None
    def spin(self,callback):
        if self.timer.isActive(): return
        self.finished=callback; self.win=random.choice([True,False]); self.start_time=time.monotonic(); self.start_offset=self.offset
        self.target=(24+(0 if self.win else 1))*72+36; self.timer.start(16)
    def tick(self):
        u=min(1,(time.monotonic()-self.start_time)/3.3); self.offset=self.start_offset+(self.target-self.start_offset)*(1-(1-u)**4); self.update()
        if u>=1:
            self.timer.stop(); self.finished(self.win)
    def paintEvent(self,e):
        p=painter(self); w=self.width(); box(p,0,14,w,76,'#18212f',9,'#3a485e'); p.save(); p.setClipRect(QRectF(1,15,w-2,74))
        for i in range(-4,36):
            x=w/2+i*72-self.offset; win=i%2==0
            box(p,x+2,24,68,56,'#275e49' if win else '#612d3a',5)
            text(p,x+2,24,68,56,'WIN' if win else 'LOSE',12,'#e9f2ee',True)
        p.restore(); poly(p,[(w/2-7,7),(w/2+7,7),(w/2,18)],'#f0d7a2'); poly(p,[(w/2-7,98),(w/2+7,98),(w/2,88)],'#f0d7a2')


class Promocodes(QObject):
    def __init__(self,window,root,power,quit_fn):
        super().__init__(window); self.window=window; self.root=root; self.power=power; self.quit_fn=quit_fn; self.scenes=[]; self.dialogs=[]
        self.mark=Watermark(root); self.root.installEventFilter(self); self.place(); self.network=QNetworkAccessManager(self)
        power.hair_painter=hair_painter; self.extra=Extra(self); self._shutdown_pending=False
    def place(self):
        self.mark.move(max(0,self.root.width()-self.mark.width()-14),max(0,self.root.height()-self.mark.height()-65))
        for scene in self.scenes: scene.setGeometry(self.root.rect())
    def eventFilter(self,obj,e):
        if obj is self.root and e.type()==QEvent.Type.Resize: self.place()
        return super().eventFilter(obj,e)
    def reset(self):
        self.extra.stop(); self.mark.set_visible(False); self.power.cap=False; self.power.hair=False; self.power.update()
        for scene in list(self.scenes): scene.close_scene()
        for d in list(self.dialogs): d.close()
    def scene(self,kind,duration):
        if len(self.scenes)>=3: self.scenes[0].close_scene()
        s=Scene(self.root,kind,duration); self.scenes.append(s)
        def removed(*_):
            if s in self.scenes: self.scenes.remove(s)
        s.destroyed.connect(removed); return s
    def card(self,title,body=''):
        d=QDialog(self.window); d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose); d.setWindowFlags(Qt.WindowType.Dialog|Qt.WindowType.FramelessWindowHint); d.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        out=QVBoxLayout(d); out.setContentsMargins(0,0,0,0); shell=Shell(); out.addWidget(shell); lay=QVBoxLayout(shell); lay.setContentsMargins(20,18,20,18); lay.setSpacing(12)
        top=QHBoxLayout(); heading=label(title,'title'); heading.setWordWrap(True); top.addWidget(heading,1); x=button('×',d.close,'ghost'); x.setFixedSize(32,32); top.addWidget(x); lay.addLayout(top)
        if body: b=label(body); b.setWordWrap(True); lay.addWidget(b)
        d.setFixedWidth(360); self.dialogs.append(d)
        d.destroyed.connect(lambda *_: self.dialogs.remove(d) if d in self.dialogs else None)
        return d,lay
    def show(self,d):
        d.adjustSize(); d.setWindowOpacity(0); d.show(); d.raise_(); a=QPropertyAnimation(d,b'windowOpacity',d); a.setDuration(280); a.setEasingCurve(QEasingCurve.Type.OutCubic); a.setStartValue(0.); a.setEndValue(1.); a.start(); d._intro=a
    def fake_trade(self,concert=False):
        title='YE • Билет на концерт' if concert else 'Steem • Входящий обмен'; body='Эксклюзивный билет. Шуточная касса, без оплаты.' if concert else 'Вам предлагают обмен на секретный предмет. Локальная пасхалка, не Steam.'
        d,lay=self.card(title,body); result=label('','muted',True); result.setWordWrap(True); lay.addWidget(result)
        def action():
            b.setEnabled(False); result.setText('Концерт отменён.' if concert else 'Ошибка: обмен не состоялся.'); result.setStyleSheet('font-weight:600;color:'+color('bad').name()); timer=QTimer(d); timer.setSingleShot(True); timer.timeout.connect(d.close); timer.start(2300)
        b=button('Купить' if concert else 'Принять',action,'primary'); lay.addWidget(b); self.show(d)
    def link(self,kind):
        title={'improv':'Импровизаторы','tiktok':'shina • TikTok','note':'Записка от bellshik'}[kind]
        d,lay=self.card(title,'Ссылка откроется в браузере.'); b=button('Открыть рисунок' if kind=='note' else 'Открыть страницу',lambda:QDesktopServices.openUrl(QUrl(LINKS[kind])),'primary'); lay.addWidget(b)
        if kind=='note': b.setStyleSheet('background:#eadcc0;color:#453f35;border:1px solid #b5a58b;padding:16px;border-radius:4px;font-weight:600')
        self.show(d)
    def image(self):
        d,lay=self.card('Цитрус'); status=label('Загрузка изображения…','muted',True); status.setWordWrap(True); lay.addWidget(status); image=QLabel(); image.setAlignment(Qt.AlignmentFlag.AlignCenter); lay.addWidget(image)
        lay.addWidget(button('Открыть в браузере',lambda:QDesktopServices.openUrl(QUrl(LINKS['citrus'])))); self.show(d)
        req=QNetworkRequest(QUrl(LINKS['citrus'])); req.setTransferTimeout(15000); req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        reply=self.network.get(req); data=bytearray(); maximum=8*1024*1024; closed=[False]; oversize=[False]
        def cleanup(*_):
            closed[0]=True
            if reply.isRunning(): reply.abort()
        d.destroyed.connect(cleanup)
        def read():
            data.extend(bytes(reply.readAll()))
            if len(data)>maximum and not oversize[0]:
                oversize[0]=True; data.clear()
                if reply.isRunning(): reply.abort()
        def done():
            read()
            try:
                if closed[0]: return
                if oversize[0]: status.setText('Изображение слишком большое (лимит 8 МБ).'); return
                if reply.error()!=QNetworkReply.NetworkError.NoError: status.setText('Не удалось загрузить изображение.'); return
                buf=QBuffer(); buf.setData(QByteArray(bytes(data))); buf.open(QIODevice.OpenModeFlag.ReadOnly); reader=QImageReader(buf)
                size=reader.size()
                if not size.isValid() or size.width()*size.height()>20_000_000: status.setText('Неподдерживаемое или слишком большое изображение.'); return
                reader.setScaledSize(size.scaled(min(316,size.width()),min(390,size.height()),Qt.AspectRatioMode.KeepAspectRatio)); im=reader.read()
                if im.isNull(): status.setText('Не удалось декодировать изображение.'); return
                image.setPixmap(QPixmap.fromImage(im)); status.hide(); d.adjustSize()
            finally: reply.deleteLater()
        # Disconnect the destroyed callback when the reply is no longer alive.
        def finish():
            try: d.destroyed.disconnect(cleanup)
            except (TypeError,RuntimeError): pass
            done()
        reply.readyRead.connect(read); reply.finished.connect(finish)
    def confirm_shutdown(self):
        if self.window.quit_requested or self._shutdown_pending: return False
        if sys.platform != 'win32':
            QMessageBox.warning(self.window,'Выключение Windows','Эта функция доступна только в Windows.')
            return False
        answer=QMessageBox.question(self.window,'Выключение компьютера',
            'После обратного отсчёта Windows действительно выключится. Сохраните открытые документы. Продолжить?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        return answer == QMessageBox.StandardButton.Yes

    def shutdown_windows(self):
        if self.window.quit_requested or self._shutdown_pending or sys.platform != 'win32': return
        self._shutdown_pending=True
        def work():
            # /t 0 deliberately avoids the implicit /f of a nonzero Windows timeout.
            # The cancellable countdown is managed by Qt, not by shutdown.exe.
            executable=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'shutdown.exe'
            result=subprocess.run([str(executable),'/s','/t','0'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:
                raise RuntimeError('shutdown.exe завершился с кодом '+str(result.returncode))
        def done(_,error):
            self._shutdown_pending=False
            if error:
                if not self.window.quit_requested:
                    QMessageBox.warning(self.window,'Не удалось выключить компьютер',error)
        self.window.bg(work,done)

    def shutdown_countdown(self):
        if not self.confirm_shutdown(): return
        d,lay=self.card('Выключение компьютера','Windows будет выключена. Esc или кнопка отменят действие.')
        counter=label('5','title'); counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        counter.setStyleSheet('font-size:48px;font-weight:700;color:#e07878;')
        lay.addWidget(counter); lay.addWidget(button('Отмена',d.reject,'primary'))
        d.setWindowModality(Qt.WindowModality.ApplicationModal)
        deadline=time.monotonic()+5
        timer=QTimer(d); timer.setTimerType(Qt.TimerType.PreciseTimer); timer.setInterval(50)
        def tick():
            if not d.isVisible() or self.window.quit_requested:
                timer.stop(); return
            left=deadline-time.monotonic()
            if left>0:
                counter.setText(str(math.ceil(left))); return
            timer.stop(); d.accept(); self.shutdown_windows()
        timer.timeout.connect(tick); d.finished.connect(lambda _:timer.stop())
        self.show(d); timer.start()
        if self.window.db.get('promo_sound',True): self.extra.sound(True,5)
        d.finished.connect(lambda _:self.extra.stop())

    def upgrade(self):
        d,lay=self.card('GAZYAVA • Upgrade','WIN — выход из VPN-клиента. LOSE — выключение Windows после подтверждения.')
        wheel=Roulette(d); lay.addWidget(wheel); status=label('50 / 50','muted',True); lay.addWidget(status)
        def ended(win):
            status.setText('WIN • Приложение закроется' if win else 'LOSE • Выключение компьютера')
            def close_and_run():
                if not d.isVisible() or self.window.quit_requested: return
                d.close()
                if win: self.quit_fn()
                else: self.shutdown_countdown()
            # Parent-owned timer cancels the effect if the user dismisses the card.
            a=QTimer(d); a.setSingleShot(True); a.timeout.connect(close_and_run); d.finished.connect(lambda _:a.stop()); a.start(1100)
        def start(): spin.setEnabled(False); wheel.spin(ended)
        spin=button('Крутить',start,'primary'); lay.addWidget(spin); self.show(d)
    def apply(self,code):
        kind=ALIASES.get(code.strip().casefold())
        if not kind: return 'Промокод не найден'
        if kind=='shutdown':
            self.shutdown_countdown(); return 'Промокод активирован'
        if kind in EXTRA_ALIASES.values():
            self.extra.play(kind); return 'Промокод активирован'
        if self.window.db.get('promo_sound',True): self.extra.sound(kind in ('blackout','bios'))
        if kind=='watermark': self.mark.set_visible(True)
        elif kind=='unwatermark': self.mark.set_visible(False)
        elif kind=='hair': self.power.hair=not self.power.hair; self.power.update(); self.window.go(0)
        elif kind=='vietnam': self.power.hair=True; self.power.update(); self.window.go(0); self.scene(kind,3.8)
        elif kind=='trade': self.fake_trade()
        elif kind=='concert': self.fake_trade(True)
        elif kind in ('improv','tiktok','note'): self.link(kind)
        elif kind=='citrus': self.image()
        elif kind=='upgrade': self.upgrade()
        else: self.scene(kind,{'tractor':4.5,'fuggler':4.5,'blackout':2.8,'beads':5,'milk':4.5,'vip':4.5,'gold':5,'bios':None,'pylons':6.3,'jar':4.5}[kind])
        return 'Промокод активирован'
