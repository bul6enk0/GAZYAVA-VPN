"""Local audiovisual experiences. No external audio uploads."""
import math, time, random
from audio_fx import synth, hard_tune, convert
from PyQt6.QtCore import Qt, QTimer, QPointF, QRectF, QUrl, QByteArray, QBuffer, QIODevice
from PyQt6.QtGui import QPainter, QColor, QPen, QPixmap, QImage, QLinearGradient, QImageReader
from PyQt6.QtWidgets import QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QDialog, QColorDialog, QFileDialog
from PyQt6.QtMultimedia import QAudioFormat, QAudioSink, QAudioSource, QMediaDevices
from PyQt6.QtNetwork import QNetworkRequest, QNetworkReply
from theme import button, label

ALIASES = {'dayyakav':'city','invite':'vultures','1nv1te':'vultures','posha':'posha','kepochkaa13':'cap','кепочка13':'cap','dragonhud':'draw','asperlove':'voice'}

def fmt(rate=24000):
    f=QAudioFormat(); f.setSampleRate(rate); f.setChannelCount(1); f.setSampleFormat(QAudioFormat.SampleFormat.Int16); return f

class Sound:
    def __init__(self,parent,pcm,rate=24000):
        device=QMediaDevices.defaultAudioOutput(); f=fmt(rate)
        if device.isNull(): raise RuntimeError('Нет устройства вывода')
        if not device.isFormatSupported(f):
            f=device.preferredFormat(); pcm=convert(pcm,rate,f.sampleRate(),f.channelCount(),f.sampleFormat().name)
        self.buf=QBuffer(parent); self.buf.setData(QByteArray(pcm)); self.buf.open(QIODevice.OpenModeFlag.ReadOnly)
        self.sink=QAudioSink(device,f,parent); self.sink.setVolume(.45); self.sink.start(self.buf)
    def stop(self):
        self.sink.stop(); self.buf.close(); self.sink.deleteLater(); self.buf.deleteLater()

class Drawing(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent); self.setFixedSize(312,280); self.image=QImage(self.size(),QImage.Format.Format_RGB32); self.image.fill(QColor('#ffffff')); self.ink=QColor('#202632'); self.last=None
    def paintEvent(self,e):
        p=QPainter(self); p.drawImage(0,0,self.image)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton: self.last=e.position()
    def mouseMoveEvent(self,e):
        if self.last is not None and e.buttons() & Qt.MouseButton.LeftButton:
            p=QPainter(self.image); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setPen(QPen(self.ink,5,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap)); p.drawLine(self.last,e.position()); p.end(); self.last=e.position(); self.update()
    def mouseReleaseEvent(self,e): self.last=None
    def clear(self): self.image.fill(QColor('white')); self.update()
    def save(self):
        path,_=QFileDialog.getSaveFileName(self,'Сохранить рисунок','dragonhud.png','PNG (*.png)')
        if path: self.image.save(path)
    def choose(self):
        c=QColorDialog.getColor(self.ink,self)
        if c.isValid(): self.ink=c

class Cinematic(QWidget):
    def __init__(self,kind,parent=None):
        super().__init__(parent); self.kind=kind
        if kind!='posha': self.setFixedSize(320,220)
        self.phase=0; self.photo=QImage(); self.grey=QImage(); self.started=None if kind=='posha' else time.monotonic(); self.timer=QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(33)
    def tick(self):
        if self.started is not None: self.phase=time.monotonic()-self.started
        self.update()
    def set_photo(self,im):
        self.photo=im; self.grey=im.convertToFormat(QImage.Format.Format_Grayscale8); self.started=time.monotonic()
    def paintEvent(self,e):
        p=QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.kind=='posha':
            self.paint_posha(p); return
        g=QLinearGradient(0,0,320,220); g.setColorAt(0,QColor('#28344a')); g.setColorAt(1,QColor('#080b12')); p.fillRect(self.rect(),g)
        if self.kind=='city':
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor('#d2b69a')); p.drawEllipse(238,24,39,39)
            for i in range(24):
                x=i*15; h=25+(i*37)%85; p.fillRect(x,160-h,13,h,QColor('#111923'))
                for y in range(166-h,152,12): p.fillRect(x+4,y,3,4,QColor('#d4b68a'))
            p.setPen(QPen(QColor('#9aafc9'),2)); p.drawLine(0,159,320,159)
            for x in (83,237):
                p.drawLine(x,65,x,161); p.drawLine(x-6,65,x+6,65)
                for j in range(0,65,13): p.drawLine(x,75,x+j*(1 if x==83 else -1),159)
            if not self.photo.isNull():
                image=self.photo.scaled(self.size(),Qt.AspectRatioMode.KeepAspectRatioByExpanding,Qt.TransformationMode.SmoothTransformation); p.drawImage((320-image.width())//2,(220-image.height())//2,image); p.fillRect(self.rect(),QColor(4,8,18,65))
            p.setPen(QColor('#e5e7eb')); p.drawText(self.rect().adjusted(10,0,-10,-12),Qt.AlignmentFlag.AlignBottom|Qt.AlignmentFlag.AlignLeft,'ВЛАДИВОСТОК  /  43° N')
        elif self.kind=='vultures':
            p.setPen(QPen(QColor('#d2bda5'),2)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawEllipse(130,20,60,60); p.drawLine(134,49,160,65); p.drawLine(160,65,186,49); p.drawLine(160,65,160,78); p.setPen(QColor('#e8e3da')); font=p.font(); font.setPixelSize(40); font.setBold(True); p.setFont(font); p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,'VULTURES'); p.setPen(QPen(QColor('#b6a48e'),2)); p.drawLine(38,150,282,150)
    def paint_posha(self,p):
        w,h=self.width(),self.height()
        p.fillRect(self.rect(),QColor('black'))
        if not self.photo.isNull():
            factor=min(w/self.photo.width(),h/self.photo.height())
            dw,dh=self.photo.width()*factor,self.photo.height()*factor
            target=QRectF((w-dw)/2,(h-dh)/2,dw,dh)
            source=QRectF(self.photo.rect())
            p.drawImage(target,self.photo,source)
            p.setOpacity(min(1,self.phase/4)); p.drawImage(target,self.grey,source); p.setOpacity(1)
            p.fillRect(self.rect(),QColor(0,0,0,min(235,int(self.phase*19))))
        if self.phase>=5:
            count=str(max(0,math.ceil(10-self.phase)))
            font=p.font(); font.setPixelSize(max(64,min(180,int(h*.16)))); font.setBold(True); p.setFont(font)
            p.setPen(QColor(0,0,0,200)); p.drawText(self.rect().translated(2,3),Qt.AlignmentFlag.AlignCenter,count)
            p.setPen(QColor('#ffffff')); p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,count)


class Extra:
    def __init__(self,owner): self.o=owner; self.audio=None; self.token=0
    def stop(self):
        self.token+=1
        if self.audio: self.audio.stop(); self.audio=None
    def sound(self,dark=False,seconds=1.2):
        self.stop(); token=self.token
        def done(pcm,error):
            if token!=self.token or error or self.o.window.quit_requested: return
            try: self.audio=Sound(self.o,pcm)
            except Exception: self.audio=None
        self.o.window.bg(lambda:synth(seconds,dark),done)
    def play(self,kind):
        o=self.o
        if kind=='cap':
            o.power.cap=not getattr(o.power,'cap',False); o.power.update(); o.window.go(0)
            if o.window.db.get('promo_sound',True): self.sound()
            return
        if kind=='draw':
            d,l=o.card('DRAGONHUD / Studio'); canvas=Drawing(d); l.addWidget(canvas); r=QHBoxLayout()
            for name,fn in [('Цвет',canvas.choose),('Очистить',canvas.clear),('PNG',canvas.save)]: r.addWidget(button(name,fn))
            l.addLayout(r); o.show(d); return
        if kind=='voice': self.voice(); return
        if kind=='posha':
            if not o.confirm_shutdown(): return
            d=QDialog(o.window)
            d.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            d.setWindowFlags(Qt.WindowType.Dialog|Qt.WindowType.FramelessWindowHint)
            d.setWindowModality(Qt.WindowModality.ApplicationModal)
            d.setStyleSheet('QDialog {background:#000;}')
            layout=QVBoxLayout(d); layout.setContentsMargins(0,0,0,0); layout.setSpacing(0)
            scene=Cinematic(kind,d); layout.addWidget(scene,1)
            # Controls are painted over the scene, not beside the photograph.
            overlay=QVBoxLayout(scene); overlay.setContentsMargins(24,18,24,24)
            status=QLabel('Загрузка изображения…',scene); status.setWordWrap(True)
            status.setAlignment(Qt.AlignmentFlag.AlignCenter)
            status.setStyleSheet('color:white;background:rgba(0,0,0,165);border-radius:8px;padding:12px;font-size:15px;')
            overlay.addWidget(status,0,Qt.AlignmentFlag.AlignHCenter); overlay.addStretch(1)
            cancel=QPushButton('Отмена выключения  /  Esc',scene)
            cancel.setStyleSheet('QPushButton {color:white;background:rgba(0,0,0,175);border:1px solid #888;border-radius:12px;padding:12px 24px;font-size:15px;} QPushButton:hover {background:#343943;}')
            cancel.clicked.connect(d.reject); overlay.addWidget(cancel,0,Qt.AlignmentFlag.AlignHCenter)
            o.dialogs.append(d); d.destroyed.connect(lambda *_:o.dialogs.remove(d) if d in o.dialogs else None)
            screen=o.window.screen()
            if screen: d.setGeometry(screen.geometry())
            d.showFullScreen(); d.raise_(); d.activateWindow(); cancel.setFocus()
        else:
            d,l=o.card({'city':'Владивосток','vultures':'VULTURES'}[kind]); scene=Cinematic(kind,d); l.addWidget(scene); status=label('','muted',True); status.setWordWrap(True); l.addWidget(status); l.addWidget(button('Закрыть',d.close)); o.show(d)
        d.finished.connect(lambda _:self.stop())
        d.finished.connect(lambda _:scene.timer.stop())
        if kind!='posha' and o.window.db.get('promo_sound',True): self.sound(True,10)
        if kind=='vultures': return
        url=('https://bul6enko.s-ul.eu/EZHvKkaL' if kind=='posha' else 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dd/Vladivostok_Golden_bridge_night.jpg/960px-Vladivostok_Golden_bridge_night.jpg')
        status.setText('Загрузка изображения…' if kind=='posha' else 'Ночной Золотой мост • Artem Svetlov, CC0')
        req=QNetworkRequest(QUrl(url)); req.setTransferTimeout(12000); req.setRawHeader(b'User-Agent',b'GAZYAVA-VPN/2.4.0'); req.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
        reply=o.network.get(req); data=bytearray(); closed=[False]; large=[False]
        def read():
            if closed[0] or large[0]: return
            data.extend(bytes(reply.readAll()))
            if len(data)>8*1024*1024:
                large[0]=True; data.clear(); reply.abort()
        def done():
            read()
            try:
                if closed[0]: return
                if large[0] or reply.error()!=QNetworkReply.NetworkError.NoError:
                    if kind=='posha': status.setText('Не удалось загрузить фото.'); return
                    status.setText('Стилизованная панорама Владивостока'); return
                buf=QBuffer(); buf.setData(QByteArray(bytes(data))); buf.open(QIODevice.OpenModeFlag.ReadOnly); reader=QImageReader(buf); size=reader.size()
                if not size.isValid() or size.width()*size.height()>20_000_000: status.setText('Изображение слишком большое или не поддерживается'); return
                reader.setAutoTransform(True)
                if kind=='posha':
                    # Decode close to the screen resolution instead of a 640px preview.
                    screen=d.screen(); ratio=screen.devicePixelRatio() if screen else 1
                    # Preserve detail and orientation; never upscale at decode time.
                    max_side=max(1920,min(4096,int(max(scene.width(),scene.height())*ratio)))
                    if max(size.width(),size.height())>max_side:
                        reader.setScaledSize(size.scaled(max_side,max_side,Qt.AspectRatioMode.KeepAspectRatio))
                else: reader.setScaledSize(size.scaled(640,440,Qt.AspectRatioMode.KeepAspectRatio))
                im=reader.read()
                if im.isNull(): status.setText('Не удалось декодировать изображение'); return
                scene.set_photo(im)
                if kind=='posha':
                    status.hide()
                    if o.window.db.get('promo_sound',True): self.sound(True,10)
                    timer=QTimer(d); timer.setSingleShot(True); timer.setTimerType(Qt.TimerType.PreciseTimer)
                    def finish():
                        if closed[0] or not d.isVisible() or o.window.quit_requested: return
                        d.accept(); o.shutdown_windows()
                    timer.timeout.connect(finish); d.finished.connect(lambda _:timer.stop()); timer.start(10000); d._ending=timer
            finally: reply.deleteLater()
        def cleanup(*_):
            closed[0]=True
            try:
                if reply.isRunning(): reply.abort()
            except RuntimeError: pass
        reply.readyRead.connect(read); reply.finished.connect(done); d.finished.connect(cleanup)
    def voice(self):
        o=self.o; d,l=o.card('ASPERLOVE / Voice FX','Запись обрабатывается локально. Нажмите запись, затем остановите и прослушайте.'); status=label('Микрофон не активен','muted'); l.addWidget(status); state={'source':None,'buf':None,'pcm':b'','rate':24000,'closed':False,'job':0}
        def stop():
            timer.stop()
            if state['source']:
                state['source'].stop(); state['pcm']=bytes(state['buf'].data()); state['source'].deleteLater(); state['source']=None; state['buf'].close(); state['buf'].deleteLater(); state['buf']=None
                if not state['closed']: status.setText('Запись завершена')
        def record():
            stop(); self.stop(); state['job']+=1; dev=QMediaDevices.defaultAudioInput(); f=None
            if not dev.isNull():
                for rate in (24000,48000,44100,16000):
                    candidate=fmt(rate)
                    if dev.isFormatSupported(candidate): f=candidate; break
            if f is None: status.setText('Микрофон недоступен или не поддерживает моно PCM.'); return
            buf=QBuffer(d); buf.open(QIODevice.OpenModeFlag.ReadWrite); source=QAudioSource(dev,f,d); state.update(source=source,buf=buf,pcm=b'',rate=f.sampleRate()); source.start(buf); status.setText('Запись… максимум 15 секунд'); timer.start(15000)
        def playback():
            stop(); pcm=state['pcm']; rate=state['rate']
            if not pcm: status.setText('Сначала запишите голос'); return
            self.stop(); state['job']+=1; job=state['job']; status.setText('Обработка голоса…')
            def done(data,error):
                if state['closed'] or job!=state['job'] or o.window.quit_requested: return
                if error: status.setText('Ошибка обработки: '+error); return
                try: self.stop(); self.audio=Sound(o,data,24000); status.setText('Hard Tune / C minor')
                except Exception as e: status.setText(str(e))
            o.window.bg(lambda:hard_tune(convert(pcm,rate,24000)),done)
        timer=QTimer(d); timer.setSingleShot(True); timer.timeout.connect(stop)
        for name,fn in [('Записать',record),('Стоп',stop),('Прослушать FX',playback)]: l.addWidget(button(name,fn))
        def close(*_): state['closed']=True; stop(); self.stop()
        d.finished.connect(close); o.show(d)
