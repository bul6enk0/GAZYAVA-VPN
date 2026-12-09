"""Artwork and interactive surfaces for the promo window."""
import math
import time
from PyQt6.QtCore import Qt, QPointF, QRectF, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QPainter, QPen, QPolygonF, QFont, QImage,
                         QLinearGradient, QRadialGradient, QPainterPath)
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QFileDialog
from core_manager import RES
from theme import button


class Artwork(QWidget):
    finished = pyqtSignal()

    def __init__(self, kind, parent):
        super().__init__(parent)
        self.kind = kind
        self.start = time.monotonic()
        self.setMinimumHeight(265)
        self.photo = QImage(str(RES / 'assets' / 'posha.jpg')) if kind == 'posha' else QImage()
        self.gray = self.photo.convertToFormat(QImage.Format.Format_Grayscale8) if not self.photo.isNull() else QImage()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)

    def tick(self):
        if self.kind == 'posha' and time.monotonic() - self.start >= 17:
            self.timer.stop()
            self.finished.emit()
            return
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w,h = self.width(),self.height()
        t = time.monotonic() - self.start
        area = QRectF(0,0,w,h)
        clip = QPainterPath()
        clip.addRoundedRect(area, 12, 12)
        p.setClipPath(clip)
        p.fillRect(area,QColor('#0d121d'))
        if self.kind == 'posha':
            if not self.photo.isNull():
                scale = min(w/self.photo.width(),h/self.photo.height()) * (1 + min(t,12)*.004)
                target = QRectF(0,0,self.photo.width()*scale,self.photo.height()*scale)
                target.moveCenter(area.center())
                p.drawImage(target,self.photo)
                p.setOpacity(min(1.,t/7))
                p.drawImage(target,self.gray)
                p.setOpacity(1.)
            p.fillRect(area, QColor(0,0,0,min(195,int(t*14))))
            if t >= 12:
                p.setPen(QColor('#f2e9dd'))
                p.setFont(QFont('Consolas',48,QFont.Weight.Light))
                p.drawText(area,Qt.AlignmentFlag.AlignCenter,str(max(1,17-int(t))))
            return
        if self.kind == 'invite':
            light = QRadialGradient(QPointF(w*(.48+.12*math.sin(t*.6)),h*.4),w*.7)
            light.setColorAt(0,QColor('#604240'))
            light.setColorAt(1,QColor('#141216'))
            p.fillRect(area,light)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor('#f5dbc0'))
            for sign in (-1,1):
                wing = [(0,.12),(.04,-.05),(.27,-.23),(.18,-.07),(.28,-.12),(.14,.02),(.20,0),(.07,.10)]
                p.drawPolygon(QPolygonF([QPointF(w*(.5+sign*x),h*(.41+y)) for x,y in wing]))
            font=QFont('Arial',25,QFont.Weight.Bold)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing,3.)
            p.setFont(font)
            p.setPen(QColor('#f9eee2'))
            p.drawText(QRectF(0,h*.59,w,h*.23),Qt.AlignmentFlag.AlignCenter,'VULTURES')
            return
        sky = QLinearGradient(0,0,0,h)
        for pos,color in [(0,'#14223e'),(.48,'#897987'),(.68,'#edb499'),(.69,'#384b64'),(1,'#111f31')]:
            sky.setColorAt(pos,QColor(color))
        p.fillRect(area,sky)
        p.setPen(Qt.PenStyle.NoPen)
        for row in range(2):
            pts=[QPointF(0,h*.70)]
            for x in range(0,w+8,6):
                elev=.57+.045*math.sin(x*.021+row*2)+.026*math.cos(x*.042-row)
                pts.append(QPointF(x,h*(elev+row*.057)))
            pts.append(QPointF(w+8,h*.71))
            p.setBrush(QColor('#5b586a' if row==0 else '#363d51'))
            p.drawPolygon(QPolygonF(pts))
        deck = h*.64
        for x in (w*.29,w*.73):
            for i in range(1,10):
                for sign in (-1,1):
                    p.setPen(QPen(QColor(241,213,183,165),.85))
                    p.drawLine(QPointF(x,h*.29+i*1.3),QPointF(x+sign*w*.021*i,deck))
            p.setPen(QPen(QColor('#333c4b'),4))
            p.drawLine(QPointF(x-5,deck+8),QPointF(x,h*.28))
            p.drawLine(QPointF(x+5,deck+8),QPointF(x,h*.28))
        p.setPen(QPen(QColor('#273547'),4))
        p.drawLine(QPointF(0,deck),QPointF(w,deck))
        for i in range(42):
            x=(i*67.7+t*2)%w
            y=h*(.74+.23*((i*17)%41)/41)
            p.setPen(QPen(QColor(218,190,166,45),1))
            p.drawLine(QPointF(x,y),QPointF(x+9+7*math.sin(i+t),y))
        p.setFont(QFont('Segoe UI',18,QFont.Weight.DemiBold))
        p.setPen(QColor('#f4eeee'))
        p.drawText(QRectF(16,h-49,w-32,38),Qt.AlignmentFlag.AlignVCenter,'Владивосток')


class Sketch(QWidget):
    def __init__(self,parent):
        super().__init__(parent)
        self.setMinimumHeight(238)
        self.image = QImage(800,600,QImage.Format.Format_RGB32)
        self.image.fill(QColor('#192230'))
        self.ink = QColor('#c3d6fd')
        self.last = None

    def point(self,event):
        point=event.position()
        return QPointF(point.x()*800/self.width(), point.y()*600/self.height())

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.last=self.point(event)
            self.stroke(self.last)

    def mouseMoveEvent(self,event):
        if self.last is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.stroke(self.point(event))

    def stroke(self,point):
        p=QPainter(self.image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(self.ink,6,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawPoint(point) if point==self.last else p.drawLine(self.last,point)
        p.end()
        self.last=point
        self.update()

    def mouseReleaseEvent(self,event):
        self.last=None

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(self.rect(),self.image)


def add_sketch(parent,layout):
    canvas=Sketch(parent)
    layout.addWidget(canvas)
    tools=QHBoxLayout()
    for title,ink in [('Лёд','#c3d6fd'),('Мята','#76dcac'),('Коралл','#ee8584')]:
        tools.addWidget(button(title,lambda c=ink:setattr(canvas,'ink',QColor(c))))
    layout.addLayout(tools)
    def save():
        path,_=QFileDialog.getSaveFileName(parent,'Сохранить рисунок','dragonhud.png','PNG (*.png)')
        if path and not canvas.image.save(path,'PNG'):
            from theme import dialog
            dialog(parent,'Рисунок','Не удалось записать изображение.')
    layout.addWidget(button('Сохранить PNG',save,'primary'))
