import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

# Keep all tests away from the real user's settings, microphone and network.
DATA = tempfile.TemporaryDirectory()
os.environ['APPDATA'] = DATA.name
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import numpy as np
from PyQt6.QtCore import QEvent, QLockFile, QTimer
from PyQt6.QtWidgets import QApplication
import core_manager as cm
import main
from database import DB
from external_protocols import xray_config
from parser import parse_text
from voice import autotune

UUID = 'c32189eb-c7f6-4b6a-b0ef-b80b4c3612c2'
PROFILE = 'client\ndev tun\nproto udp\nremote vpn.example 1194\n<ca>\nexample\n</ca>'


class Protocols(unittest.TestCase):
    def test_xhttp_import_roundtrip_and_xray_json(self):
        srv, = parse_text(f'vless://{UUID}@example.org:443?security=tls&fp=HelloChrome_120&type=xhttp&path=%2Fx&mode=packet-up')
        outbound = xray_config(srv['out'], 1081)['outbounds'][0]
        self.assertEqual(outbound['streamSettings']['xhttpSettings'], {'mode':'packet-up','path':'/x'})
        self.assertEqual(outbound['streamSettings']['tlsSettings']['fingerprint'], 'chrome')
        self.assertEqual(parse_text(json.dumps({'outbounds':[outbound]}))[0]['out'], srv['out'])
        db = DB(':memory:')
        self.addCleanup(db.c.close)
        db.save_sub('local','test','',[srv])
        self.assertEqual(db.servers(), [srv])

    def test_openvpn_inline_only(self):
        srv, = parse_text(PROFILE)
        self.assertEqual(srv['out']['server'], 'vpn.example')
        for opt in ('script-security 2', 'auth-user-pass private.txt','config nested.ovpn',
                    'ca private.pem', 'plugin arbitrary', 'dev tap', 'up something'):
            with self.subTest(opt=opt):
                self.assertIn('error', parse_text(PROFILE+'\n'+opt)[0])
        with patch.object(cm, 'executable') as binary:
            self.assertEqual(cm.ping_all([srv]), {})
            binary.assert_not_called()

    def test_native_failure_releases_resources(self):
        core = cm.Core()
        srv, = parse_text(PROFILE)
        with patch('native_openvpn.NativeOpenVPN') as native:
            native.return_value.start.side_effect = RuntimeError('ошибка драйвера')
            with self.assertRaisesRegex(RuntimeError,'драйвера'):
                core.start(srv, True, False)
            native.return_value.close.assert_called_once()
            self.assertIsNone(core.native)

    def test_firewall_cleanup(self):
        with patch.object(cm, 'powershell', side_effect=OSError):
            cm.firewall(False)
            with self.assertRaises(OSError):
                cm.firewall(True)

    def test_audio(self):
        rate = 16000
        samples = np.sin(np.arange(rate)*2*np.pi*229/rate)*11000
        result = np.frombuffer(autotune(samples, rate), dtype='<i2')
        self.assertEqual(result.size, len(samples))
        spectrum = np.abs(np.fft.rfft(result*np.hanning(len(result))))
        self.assertAlmostEqual(np.argmax(spectrum),233,delta=1)
        self.assertGreater(result.std(), 1000)
        self.assertGreater(np.abs(samples-result).mean(), 500)


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.lock = QLockFile(str(Path(DATA.name)/'test.lock'))
        self.assertTrue(self.lock.tryLock(0))
        for target in ('main.App.boot','main.cm.firewall','promocodes.force_shutdown',
                       'main.QSystemTrayIcon.isSystemTrayAvailable'):
            stub = patch(target, return_value=False)
            stub.start()
            self.addCleanup(stub.stop)
        self.window = main.App(self.lock)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.exit_ready = True
        self.window.close()
        self.window.db.c.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        self.lock.unlock()

    def test_minimize_and_close(self):
        self.window.db.set('tray', True)
        with patch.object(self.window.tray, 'isVisible', return_value=True):
            self.window.minimize_window()
            self.assertTrue(self.window.isHidden())
            self.assertFalse(self.window.quit_requested)
            self.window.showNormal()
            watchdog = QTimer(singleShot=True)
            watchdog.timeout.connect(lambda: self.app.exit(99))
            watchdog.start(4000)
            QTimer.singleShot(0,self.window.close)
            self.assertEqual(self.app.exec(), 0)
            watchdog.stop()
        self.assertTrue(self.window.sub_cancel.is_set())
        self.assertTrue(self.window.exit_ready)
        self.assertFalse(self.lock.isLocked())

    def test_promo_window_and_scenes(self):
        self.window.navigate(3)
        menu = self.window.promo_window
        self.assertTrue(menu.isVisible())
        self.assertTrue(menu.isAncestorOf(self.window.promo_input))
        menu.close()
        self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        promos = self.window.promos
        for code in ('dayyakav','invite','1nv1te','posha','dragonhud','asperlove'):
            self.assertTrue(promos.recognizes(code))
            promos.apply(code)
            self.app.processEvents()
            self.assertTrue(promos.dialogs[-1].isVisible())
            promos.dialogs[-1].grab()
            promos.dialogs[-1].close()
            self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        promos.apply('кепочка13')
        self.assertTrue(promos.cap.isVisible())
        promos.apply('kepochkaa13')
        self.assertTrue(promos.cap.isHidden())
        self.assertFalse(self.window.quit_requested)
