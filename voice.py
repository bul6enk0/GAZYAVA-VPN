"""Short local recordings, voiced-frame pitch correction and playback."""
import math
import threading
import numpy as np
from PyQt6.QtCore import QByteArray, QBuffer, QIODevice, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudioFormat, QMediaDevices, QAudioSource, QAudioSink
from PyQt6.QtWidgets import QWidget, QVBoxLayout
from theme import button, label


def autotune(samples, rate):
    """Align overlapping pitch periods to a semitone grid, with a fifth above."""
    voice = np.asarray(samples, dtype=np.float64)
    hop = max(1, round(.012 * rate))
    radius = round(.026 * rate)
    stride = max(1, rate // 10000)
    low = max(2, int(rate / stride / 550))
    high = int(rate / stride / 75)
    periods = []
    for center in range(0, len(voice), hop):
        probe = voice[max(0, center-radius):center+radius:stride].copy()
        probe -= probe.mean()
        corr = np.correlate(probe, probe, 'full')[len(probe)-1:]
        peaks = [i for i in range(low, min(high+1,len(corr)-1))
                 if corr[i] > corr[i-1] and corr[i] >= corr[i+1]]
        period = 0.
        if peaks and corr[0] > 1e-8:
            best = max(corr[i] for i in peaks)
            lag = next(i for i in peaks if corr[i] >= best*.93)
            if corr[lag] > .45*corr[0]:
                a,b,c = corr[lag-1:lag+2]
                offset = .5*(a-c)/(a-2*b+c) if a-2*b+c else 0
                period = (lag+offset)*stride
        periods.append(period)

    def synthesize(interval):
        output = np.zeros_like(voice)
        weights = np.zeros_like(voice)
        mark = 0.
        while mark < len(voice):
            center = int(mark)
            period = periods[center//hop]
            if not period:
                mark = (center//hop+1)*hop
                continue
            width = max(1, round(period))
            # The positive peak anchors every grain at a consistent waveform phase.
            left = max(0, center-width//2)
            right = min(len(voice), center+width//2+1)
            source = left + int(np.argmax(voice[left:right]))
            offsets = np.arange(max(-width, -center, -source),
                                min(width+1,len(voice)-center,len(voice)-source))
            taper = .5 + .5*np.cos(np.pi*offsets/width)
            output[center+offsets] += voice[source+offsets]*taper
            weights[center+offsets] += taper
            note = round(69+12*math.log2(rate/(period*440)))+interval
            mark += rate/(440*2**((note-69)/12))
        return (output + voice*np.maximum(0,1-weights))/np.maximum(1,weights)

    tuned = .78*synthesize(0) + .22*synthesize(7)
    return np.clip(tuned,-32767,32767).astype('<i2').tobytes()



class Voice(QWidget):
    rendered = pyqtSignal(bytes, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.source = self.sink = self.buffer = None
        self.raw = bytearray()
        self.audio = b''
        self.format = QAudioFormat()
        self.format.setChannelCount(1)
        self.format.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self.status = label('Запишите до 12 секунд голоса.','muted')
        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        self.record = button('Записать', self.toggle, 'primary')
        self.play = button('Послушать', self.playback)
        self.play.setEnabled(False)
        layout.addWidget(self.record)
        layout.addWidget(self.play)
        self.rendered.connect(self.ready)
        self.limit = QTimer(self, singleShot=True)
        self.limit.timeout.connect(self.finish)

    def toggle(self):
        if self.source:
            self.finish()
            return
        self.stop()
        device = QMediaDevices.defaultAudioInput()
        for rate in (48000, 44100, 16000):
            self.format.setSampleRate(rate)
            if not device.isNull() and device.isFormatSupported(self.format):
                break
        else:
            self.status.setText('Нет доступного микрофона с поддержкой моно PCM.')
            return
        self.raw.clear()
        self.source = QAudioSource(device, self.format, self)
        stream = self.source.start()
        if stream is None:
            self.stop()
            self.status.setText('Откройте доступ к микрофону в настройках Windows.')
            return
        def read():
            data = bytes(stream.readAll())
            limit = self.format.sampleRate()*24
            self.raw.extend(data[:max(0, limit-len(self.raw))])
        stream.readyRead.connect(read)
        self.limit.start(12000)
        self.status.setText('Идёт запись…')
        self.record.setText('Завершить запись')
        self.play.setEnabled(False)

    def finish(self):
        if not self.source:
            return
        self.stop()
        self.record.setText('Записать ещё')
        rate = self.format.sampleRate()
        if len(self.raw) < rate//2:
            self.status.setText('Запись слишком короткая. Попробуйте ещё раз.')
            return
        samples = np.frombuffer(bytes(self.raw[:len(self.raw)//2*2]), dtype='<i2')
        self.raw.clear()
        self.record.setEnabled(False)
        self.status.setText('Настраиваем высоту тона…')
        def render():
            try:
                audio, error = autotune(samples, rate), ''
            except (ValueError, ArithmeticError):
                audio, error = b'', 'Не удалось обработать запись.'
            try:
                self.rendered.emit(audio, error)
            except RuntimeError:
                pass  # Dialog closed while processing.
        threading.Thread(target=render, daemon=True).start()

    def ready(self, audio, error):
        self.audio = audio
        self.play.setEnabled(bool(audio))
        self.record.setEnabled(True)
        self.status.setText(error or 'Голос с автотюном готов.')

    def playback(self):
        self.stop()
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull() or not device.isFormatSupported(self.format):
            self.status.setText('Устройство вывода не поддерживает формат записи.')
            return
        self.buffer = QBuffer(self)
        self.buffer.setData(QByteArray(self.audio))
        self.buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self.sink = QAudioSink(device, self.format, self)
        self.sink.start(self.buffer)

    def stop(self):
        self.limit.stop()
        for name in ('source', 'sink'):
            obj = getattr(self, name)
            if obj:
                obj.stop()
                obj.deleteLater()
                setattr(self, name, None)
        if self.buffer:
            self.buffer.close()
            self.buffer.deleteLater()
            self.buffer = None
