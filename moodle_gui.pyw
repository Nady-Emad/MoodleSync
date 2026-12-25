# -*- coding: utf-8 -*-
"""
Moodle Sync - Modern GUI built with PyQt6.
Includes: Multi-threading, Course Selection, Files Explorer,
Calendar .ics Export, System Tray, and Session Health Indicator.
"""
import json, os, subprocess, sys, datetime, re, webbrowser, threading, shutil, tempfile
import ctypes
try:
    import winsound
except ImportError:          # non-Windows: sounds silently disabled
    winsound = None
from collections import deque
from pathlib import Path

FROZEN = bool(getattr(sys, 'frozen', False))


def _run_engine():
    """MoodleSync.exe --engine ...  (تستخدمه المهمة المجدولة)."""
    for name, mode in (('stdin', 'r'), ('stdout', 'w'), ('stderr', 'w')):
        if getattr(sys, name) is None:          # exe بدون نافذة
            setattr(sys, name, open(os.devnull, mode, encoding='utf-8'))
    sys.argv = [sys.argv[0]] + sys.argv[2:]
    import moodle_downloader
    try:
        moodle_downloader.main()
    except Exception:
        import traceback
        print(traceback.format_exc())      # بيتسجل في sync.log
        sys.exit(1)


if __name__ == '__main__' and sys.argv[1:2] == ['--engine']:
    _run_engine()
    sys.exit(0)

try:
    from PyQt6.QtCore import (Qt, QEvent, QThread, pyqtSignal, pyqtProperty, QTimer, QSettings,
                              QFileSystemWatcher, QPointF, QPropertyAnimation,
                              QEasingCurve, QRectF, QSize, QLockFile)
    from PyQt6.QtGui import (QColor, QTextCursor, QIcon, QPixmap, QPainter,
                             QFont, QAction, QDesktopServices, QPainterPath, QFontMetrics, QPen,
                             QShortcut, QKeySequence)
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QGridLayout, QPushButton, QLabel, QTextEdit, QProgressBar,
        QTabWidget, QStackedWidget, QSplitter, QStyledItemDelegate, QStyle,
        QTreeWidget, QTreeWidgetItem, QLineEdit, QCheckBox,
        QGroupBox, QFrame, QScrollArea, QSpinBox, QComboBox,
        QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QStatusBar,
        QSystemTrayIcon, QMenu, QHeaderView, QListWidget, QListWidgetItem, QPlainTextEdit,
        QSizePolicy, QFrame as _QFrame
    )
except ImportError:
    if FROZEN:
        raise
    import subprocess as _sp, sys as _s
    try:
        _sp.run([_s.executable, '-m', 'pip', 'install', 'PyQt6', '-q'], check=True,
                creationflags=0x08000000 if os.name == 'nt' else 0)
    except Exception as _e:
        if os.name == 'nt':
            ctypes.windll.user32.MessageBoxW(0, f'PyQt6 install failed:\n{_e}\n\nRun: pip install PyQt6',
                                             'Moodle Sync', 0x10)
        else:
            print('PyQt6 install failed:', _e)
        raise SystemExit(1)
    from PyQt6.QtCore import (Qt, QEvent, QThread, pyqtSignal, pyqtProperty, QTimer, QSettings,
                              QFileSystemWatcher, QPointF, QPropertyAnimation,
                              QEasingCurve, QRectF, QSize, QLockFile)
    from PyQt6.QtGui import (QColor, QTextCursor, QIcon, QPixmap, QPainter,
                             QFont, QAction, QDesktopServices, QPainterPath, QFontMetrics, QPen,
                             QShortcut, QKeySequence)
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QGridLayout, QPushButton, QLabel, QTextEdit, QProgressBar,
        QTabWidget, QStackedWidget, QSplitter, QStyledItemDelegate, QStyle,
        QTreeWidget, QTreeWidgetItem, QLineEdit, QCheckBox,
        QGroupBox, QFrame, QScrollArea, QSpinBox, QComboBox,
        QDialog, QDialogButtonBox, QFileDialog, QMessageBox, QStatusBar,
        QSystemTrayIcon, QMenu, QHeaderView, QListWidget, QListWidgetItem, QPlainTextEdit,
        QSizePolicy, QFrame as _QFrame
    )

HERE      = Path(sys.executable if FROZEN else __file__).parent.resolve()
SCRIPT    = HERE / (("moodle_engine.exe" if os.name == "nt" else "moodle_engine") if FROZEN else "moodle_downloader.py")
USER_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MoodleSync" if FROZEN else HERE
DATA_DIR = USER_DIR / ".moodle_data"
NO_WINDOW = 0x08000000
APP_NAME  = "Moodle Sync"
APP_VER   = "2.5"


def get_data_dir(out_dir=None):
    if DATA_DIR.exists():
        return DATA_DIR
    if out_dir and (Path(out_dir) / '.sync_state.json').exists():
        return Path(out_dir)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR


def python_exe():
    exe = sys.executable
    d, n = os.path.split(exe)
    if n.lower() == "pythonw.exe":
        c = os.path.join(d, "python.exe")
        if os.path.exists(c):
            return c
    return exe


def engine_cmd():
    """أمر تشغيل المحرك: exe مستقل بعد التحويل، أو سكريبت بايثون قبله."""
    return [str(SCRIPT)] if FROZEN else [python_exe(), str(SCRIPT)]


def make_app_icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor('#7C6BFF'))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 14, 14)
    p.setPen(QColor('#FFFFFF'))
    font = QFont('Segoe UI', 30, QFont.Weight.Bold)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, 'M')
    p.end()
    return QIcon(pix)


def ensure_aumid():
    """Register %APPDATA% Start Menu shortcut with AppUserModel.ID = SUT.MoodleSync so toasts attribute correctly."""
    if os.name != 'nt':
        return
    try:
        programs = os.path.join(os.environ.get('APPDATA', ''),
                                'Microsoft', 'Windows', 'Start Menu', 'Programs')
        lnk = os.path.join(programs, 'Moodle Sync.lnk')
        if os.path.exists(lnk) and not FROZEN:
            return
        here = str(HERE)
        gui = str(HERE / 'moodle_gui.pyw')
        pyw = sys.executable
        d, n = os.path.split(pyw)
        if n.lower() == 'pythonw.exe':
            c = os.path.join(d, 'python.exe')
            if os.path.exists(c):
                pyw = c
        args = f'"{gui}"'
        if FROZEN:
            pyw, args = sys.executable, ''
        ps = (f'$WshShell = New-Object -comObject WScript.Shell;'
              f'$sc = $WshShell.CreateShortcut("{lnk}");'
              f'$sc.TargetPath = "{pyw}";'
              f"$sc.Arguments = '{args}';"
              f'$sc.WorkingDirectory = "{here}";'
              f'$sc.Save();'
              f'$shell = New-Object -comObject Shell.Application;'
              f'$folder = $shell.Namespace("{programs}");'
              f'$file = $folder.ParseName("Moodle Sync.lnk");'
              f'$file.Properties("System.AppUserModel.ID") = "SUT.MoodleSync"')
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                        "-ExecutionPolicy", "Bypass", "-Command", ps],
                       capture_output=True, creationflags=0x08000000, timeout=20)
    except Exception:
        pass


_AR = re.compile(r'[\u0600-\u06FF\u0750-\u077F]')


def auto_dir(label, text=None):
    """Right-to-left alignment for Arabic text, left-to-right otherwise (fixes garbled mixed text)."""
    s = text if text is not None else label.text()
    if _AR.search(s or ''):
        label.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    else:
        label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


def parse_due(value):
    """ISO string -> naive local datetime (handles Z / +03:00); None if unusable."""
    try:
        d = datetime.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return None
    if d.tzinfo is not None:
        d = d.astimezone().replace(tzinfo=None)
    return d


def load_deadlines(path):
    """Return {key: dict} with only well-formed entries; never raises."""
    data = _load_json(path, {})
    if not isinstance(data, dict):
        return {}
    out = {}
    for k, v in data.items():
        if isinstance(v, dict) and parse_due(v.get('due')) is not None:
            out[k] = v
    return out


def _prefs_path():
    return DATA_DIR / 'deadline_prefs.json'


def load_ignored():
    """Deadline keys the user marked as NOT required of them (shared with the sync engine)."""
    data = _load_json(_prefs_path(), {})
    ign = data.get('not_required') if isinstance(data, dict) else None
    return set(ign.keys()) if isinstance(ign, dict) else set()


def set_not_required(entries, not_required):
    """entries: {key: {'name':..., 'course':...}}. Atomic read-modify-write."""
    data = _load_json(_prefs_path(), {})
    if not isinstance(data, dict):
        data = {}
    ign = data.get('not_required')
    if not isinstance(ign, dict):
        ign = {}
    for key, meta in entries.items():
        if not_required:
            ign[key] = {'name': meta.get('name', ''), 'course': meta.get('course', ''),
                        'at': datetime.datetime.now().isoformat(timespec='seconds')}
        else:
            ign.pop(key, None)
    data['not_required'] = ign
    _save_json(_prefs_path(), data)


def open_path(path):
    """Open a file/folder with the default app (cross-platform)."""
    path = str(path)
    if os.name == 'nt':
        os.startfile(path)
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', path])
    else:
        subprocess.Popen(['xdg-open', path])


def reveal_path(path, is_dir=False):
    """Show a file selected in the file manager (or open the folder)."""
    path = os.path.normpath(str(path))
    if is_dir or not os.path.isfile(path):
        open_path(path)
    elif os.name == 'nt':
        subprocess.Popen(['explorer', '/select,', path])
    else:
        open_path(os.path.dirname(path))


def recycle_delete(path, hwnd=0):
    """Send a file/folder to the Recycle Bin (Windows); plain delete elsewhere."""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        return True
    if os.name != 'nt':
        try:
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
            return True
        except Exception:
            return False
    FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT = 0x0003, 0x0040, 0x0010, 0x0004

    class SHFILEOPSTRUCT(ctypes.Structure):
        _fields_ = [
            ('hwnd', ctypes.c_void_p),
            ('wFunc', ctypes.c_uint),
            ('pFrom', ctypes.c_wchar_p),
            ('pTo', ctypes.c_wchar_p),
            ('fFlags', ctypes.c_ushort),
            ('fAnyOperationsAborted', ctypes.c_int),
            ('hNameMappings', ctypes.c_void_p),
            ('lpszProgressTitle', ctypes.c_wchar_p),
        ]
    op = SHFILEOPSTRUCT()
    op.hwnd = hwnd or None
    op.wFunc = FO_DELETE
    op.pFrom = os.path.normpath(path) + '\0'      # double-NUL terminated list
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT
    try:
        res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return res == 0 and not op.fAnyOperationsAborted
    except Exception:
        return False


def _load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_json(path, data):
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        Path(tmp).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def _format_size(size_bytes):
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def _fmt_hours(hours):
    if hours < 1:
        return f"{max(1, int(hours * 60))} min"
    if hours < 48:
        return f"{int(round(hours))}h"
    return f"{int(hours // 24)}d"


# ---------- app_settings.json shared state (GUI side, Phase 0)
def _settings_path():
    return DATA_DIR / "app_settings.json"


def _read_app_settings():
    try:
        import json as _json
        return _json.loads(Path(_settings_path()).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_app_settings(settings):
    try:
        _save_json(_settings_path(), settings)
    except Exception:
        pass


APP_SETTINGS_DEFAULTS = {
    "version": 1,
    "out_dir": str(USER_DIR / "Moodle_Downloads"),
    "watch_interval_min": 30,
    "daily_sync_time": "20:00",
    "remind_hours": [48, 24, 6],
    "overdue_repeat_h": 24,
    "courses": "",
    "channels": {"windows_toast": True, "sound": "urgent_and_files", "in_app_toast": True},
    "minimize_to_tray": True,
    "browser": "firefox",
    "threads": 4,
    "max_size_mb": 0,
    "skip_exts": "",
    "ask_filter": True,
    "check_updates": False,
    "auto_open": True
}


# ---------- Stylesheet ----------
_QSS_PARTS = [
    '* { font-family: "Segoe UI", "Noto Sans Arabic", Arial, sans-serif; font-size: 10pt; color: #E8EAF0; }',
    'QMainWindow, QWidget { background:#0F1117; }',
    'QLabel, QCheckBox, QRadioButton { background:transparent; border:none; }',
    'QFrame#card QWidget, QFrame#statCard QWidget, QGroupBox QWidget { background:transparent; }',
    # ---------- Sidebar ----------
    'QFrame#sidebar { background:#13161F; border-right:1px solid #2A2D3E; }',
    'QFrame#sidebar QLabel { color:#E8EAF0; }',
    'NavButton { background:transparent; border:none; border-radius:8px; text-align:left; padding-left:14px; }',
    'NavButton:checked { background:#2E3360; }',
    'NavButton:checked::indicator { }',
    'NavButton:hover:!checked { background:#1F2235; }',
    'NavButton:pressed { background:#1E2140; }',
    'QLabel#sidebarBrand { color:#7C6BFF; font-weight:800; font-size:13pt; }',
    'QLabel#sidebarBrandSmall { color:#7C6BFF; font-weight:800; font-size:10pt; }',
    'QLabel#sidebarInterval { color:#8B93AD; font-size:8.5pt; }',
    # ---------- Header ----------
    'QWidget#header { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #13161F,stop:.5 #1A1D2F,stop:1 #13161F);border-bottom:1px solid #2A2D3E;}',
    # ---------- Buttons ----------
    'QPushButton { background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #2E3148,stop:1 #252840);'
    '  color:#C8CEEA; border:1px solid #3A3F5C; border-radius:8px; padding:8px 14px; font-weight:600; font-size:10pt; }',
    'QPushButton:hover { background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #3D4270,stop:1 #313560);'
    '  border-color:#7C6BFF; color:#FFF; }',
    'QPushButton:pressed { background:#1E2140; border-color:#5A4FCC; }',
    'QPushButton:disabled { background:#1A1D27; color:#454860; border-color:#252840; }',
    'QPushButton#btn_sync { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #7C6BFF,stop:1 #5A4FCC);'
    '  color:#FFF; border:none; font-size:11pt; padding:10px 22px; }',
    'QPushButton#btn_sync:hover { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9C8FFF,stop:1 #7C70EE); border:none; }',
    'QPushButton#btn_sync:disabled { background:#2E2E4A; color:#5A5A80; }',
    'QPushButton#btn_uninstall { background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #3D1E2A,stop:1 #2E1820);'
    '  border-color:#6B2E3E; color:#E88A9A; }',
    'QPushButton#btn_uninstall:hover { background:#5A2535; border-color:#E06080; color:#FFAABE; }',
    # ---------- Inputs / views ----------
    'QTextEdit { background:#0A0C14; color:#A8C8A0; border:1px solid #2A2D3E; border-radius:8px;'
    '  padding:10px; font-family:"Cascadia Code",Consolas,"Courier New",monospace; font-size:9.5pt; }',
    'QProgressBar { background:#1A1D27; border:1px solid #2A2D3E; border-radius:6px; height:10px; text-align:center; color:#E8EAF0; font-size:8.5pt; }',
    'QProgressBar::chunk { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #7C6BFF,stop:1 #5CE4CA); border-radius:6px; }',
    'QListWidget, QListView { alternate-background-color:#11141F; }',
    'QTreeWidget { background:#0D0F1A; alternate-background-color:#11141F; border:1px solid #2A2D3E; border-radius:8px; padding:4px; outline:none; }',
    'QTreeWidget::item { padding:6px 8px; border-radius:4px; }',
    'QTreeWidget::item:selected { background:#2E3360; color:#FFF; }',
    'QTreeWidget::item:hover:!selected { background:#1E2140; }',
    'QHeaderView::section { background:#1A1D27; color:#8B93AD; border:none; border-bottom:1px solid #2A2D3E;'
    '  padding:7px 12px; font-weight:600; font-size:9pt; }',
    'QLineEdit, QSpinBox, QComboBox { background:#1A1D27; border:1px solid #2A2D3E; border-radius:6px; padding:7px 12px; color:#D0D8F0; font-size:10pt; }',
    'QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color:#7C6BFF; background:#1F2240; }',
    'QComboBox::drop-down { border:none; width:24px; }',
    'QComboBox QAbstractItemView { background:#1A1D27; border:1px solid #2A2D3E; selection-background-color:#2E3360; color:#E8EAF0; }',
    'QListWidget { background:#0D0F1A; border:1px solid #2A2D3E; border-radius:8px; outline:none; padding:4px; }',
    'QListWidget::item { padding:8px 10px; border-radius:6px; border-bottom:1px solid #1A1D27; }',
    'QListWidget::item:selected { background:#2E3360; color:#FFF; }',
    'QListWidget::item:hover:!selected { background:#1E2140; }',
    'QGroupBox { border:1px solid #2A2D3E; border-radius:10px; margin-top:14px; padding:14px 12px 10px 12px;'
    '  font-weight:700; color:#8B93AD; font-size:10pt; }',
    'QGroupBox::title { subcontrol-origin:margin; subcontrol-position:top left; left:14px; top:-1px;'
    '  background:#0F1117; padding:0 6px; }',
    'QFrame[frameShape="4"], QFrame[frameShape="5"] { color:#2A2D3E; }',
    'QCheckBox { spacing:10px; color:#C0C8E0; font-size:10pt; }',
    'QCheckBox::indicator { width:18px; height:18px; border:2px solid #3A3F5C; border-radius:5px; background:#1A1D27; }',
    'QCheckBox::indicator:checked { background:#7C6BFF; border-color:#7C6BFF; image:url(@CHECK@); }',
    'QTreeView::indicator, QListView::indicator { width:16px; height:16px; border:2px solid #3A3F5C; border-radius:4px; background:#1A1D27; }',
    'QTreeView::indicator:checked, QListView::indicator:checked { background:#7C6BFF; border-color:#7C6BFF; image:url(@CHECK@); }',
    'QCheckBox::indicator:hover { border-color:#7C6BFF; }',
    'QStatusBar { background:#0A0C14; border-top:1px solid #2A2D3E; color:#8B93AD; font-size:9pt; padding:2px 8px; }',
    'QStatusBar::item { border:none; }',
    'QLabel#statusFile { color:#C8CEEA; font-size:8.5pt; }',
    'QLabel#statusSpeed { color:#8B93AD; font-size:8.5pt; }',
    'QScrollBar:vertical { background:#0F1117; width:8px; border-radius:4px; }',
    'QScrollBar::handle:vertical { background:#2A2D3E; border-radius:4px; min-height:30px; }',
    'QScrollBar::handle:vertical:hover { background:#3A3F5C; }',
    'QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }',
    'QScrollBar:horizontal { background:#0F1117; height:8px; border-radius:4px; }',
    'QScrollBar::handle:horizontal { background:#2A2D3E; border-radius:4px; min-width:30px; }',
    'QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width:0; }',
    'QToolTip { background:#1F2240; color:#E8EAF0; border:1px solid #7C6BFF; border-radius:6px; padding:6px 10px; }',
    'QMenu { background:#13161F; border:1px solid #2A2D3E; padding:4px; }',
    'QMenu::item { padding:6px 20px; border-radius:4px; color:#D0D8F0; }',
    'QMenu::item:selected { background:#7C6BFF; color:#FFF; }',
    'QMenu::separator { height:1px; background:#2A2D3E; margin:4px 0; }',
]
def _make_check_icon():
    """Write a white check-mark PNG once; the stylesheet needs a file path for it."""
    try:
        d = Path(tempfile.gettempdir()) / 'moodle_sync_ui'
        d.mkdir(parents=True, exist_ok=True)
        f = d / 'check.png'
        if not f.exists():
            pm = QPixmap(32, 32)
            pm.fill(Qt.GlobalColor.transparent)
            pr = QPainter(pm)
            pr.setRenderHint(QPainter.RenderHint.Antialiasing)
            pen = QPen(QColor('#FFFFFF'), 4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pr.setPen(pen)
            pr.drawPolyline([QPointF(7, 17), QPointF(14, 24), QPointF(25, 9)])
            pr.end()
            pm.save(str(f), 'PNG')
        return str(f).replace('\\', '/')
    except Exception:
        return ''


QSS = ' '.join(_QSS_PARTS)


class FilterPromptDialog(QDialog):
    def __init__(self, data, parent=None):
        super().__init__(parent)
        self.setWindowTitle('⚠️  تنبيه: ملف كبير أو تم تصفيته')
        self.setFixedWidth(520)
        self.choice = 'n'
        lay = QVBoxLayout(self)
        lay.setSpacing(14)

        hdr = QLabel('<b>تم اكتشاف ملف يتطابق مع شروط التصفية:</b>')
        hdr.setStyleSheet('color:#7C6BFF; font-size:15px; font-weight:bold;')
        lay.addWidget(hdr)

        box = QFrame()
        box.setObjectName('fbox')
        box.setStyleSheet('QFrame#fbox { background:#1A1D27; border:1px solid #2A2D3E; border-radius:8px; } QLabel { font-size:12px; padding:0; }')
        bl = QVBoxLayout(box)
        bl.setSpacing(7)

        fn = data.get('fn', 'Unknown')
        course = data.get('course', 'Moodle')
        size_mb = data.get('size_mb')
        reason = data.get('reason', '')

        bl.addWidget(QLabel(f'<b>الملف:</b> <span style="color:#FFF;">{fn}</span>'))
        bl.addWidget(QLabel(f'<b>المادة:</b> <span style="color:#B0B8D4;">{course}</span>'))
        if size_mb:
            bl.addWidget(QLabel(f'<b>الحجم:</b> <span style="color:#5CE4CA; font-weight:bold;">{size_mb} MB</span>'))
        bl.addWidget(QLabel(f'<b>السبب:</b> <span style="color:#F0A050;">{reason}</span>'))
        lay.addWidget(box)

        q_lbl = QLabel('ماذا ترغب أن تفعل بهذا الملف؟')
        q_lbl.setStyleSheet('color:#E8EAF0; font-size:13px; font-weight:bold;')
        lay.addWidget(q_lbl)

        grid = QGridLayout()
        grid.setSpacing(10)

        b_yes = QPushButton('⬇  تنزيل هذا الملف')
        b_yes.setMinimumHeight(42)
        b_yes.setStyleSheet('background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #7C6BFF,stop:1 #5A4FCC); color:#FFF; font-weight:bold;')
        b_yes.clicked.connect(lambda: self._choose('y'))

        b_no = QPushButton('⏭  تخطي هذا الملف')
        b_no.setMinimumHeight(42)
        b_no.setStyleSheet('background:#2E3148; color:#C8CEEA; font-weight:bold;')
        b_no.clicked.connect(lambda: self._choose('n'))

        b_all_yes = QPushButton('⬇⬇  تنزيل الكل دائماً')
        b_all_yes.setMinimumHeight(42)
        b_all_yes.setToolTip('تنزيل كل الملفات الكبيرة في هذه الجلسة بدون سؤال')
        b_all_yes.setStyleSheet('background:#223A30; color:#5CE4CA; border:1px solid #305845; font-weight:600;')
        b_all_yes.clicked.connect(lambda: self._choose('a'))

        b_all_no = QPushButton('⏭⏭  تخطي الكل دائماً')
        b_all_no.setMinimumHeight(42)
        b_all_no.setToolTip('تخطي كل الملفات الكبيرة في هذه الجلسة بدون سؤال')
        b_all_no.setStyleSheet('background:#3A2025; color:#FFAABE; border:1px solid #582C35; font-weight:600;')
        b_all_no.clicked.connect(lambda: self._choose('s'))

        grid.addWidget(b_yes, 0, 0)
        grid.addWidget(b_no, 0, 1)
        grid.addWidget(b_all_yes, 1, 0)
        grid.addWidget(b_all_no, 1, 1)
        lay.addLayout(grid)

    def _choose(self, ans):
        self.choice = ans
        self.accept()


# ---------- Worker Threads ----------
def _kill_proc(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()
    except Exception:
        pass


class Worker(QThread):
    line_ready    = pyqtSignal(str)
    finished_ok   = pyqtSignal(int)
    prompt_signal = pyqtSignal(dict)
    notify_signal = pyqtSignal(dict)
    progress_signal = pyqtSignal(dict)

    def __init__(self, args, out_dir):
        super().__init__()
        self.args, self.out_dir = args, out_dir
        self.proc = None
        self._answer_event = threading.Event()
        self._answer = 'n'
        self._stop = False

    def send_answer(self, ans):
        self._answer = ans
        self._answer_event.set()

    def stop(self):
        """Cancel the running sync (kills the child process, unblocks prompts)."""
        self._stop = True
        self._answer = 'n'
        self._answer_event.set()
        _kill_proc(self.proc)

    def run(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", MOODLE_GUI="1")
        flags = NO_WINDOW if os.name == 'nt' else 0
        try:
            self.proc = subprocess.Popen(
                [*engine_cmd(), '--out', self.out_dir, *self.args],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE, env=env, creationflags=flags)
            for raw in iter(self.proc.stdout.readline, b''):
                line = raw.decode('utf-8', 'replace').rstrip('\r\n')
                if line.startswith('@@PROMPT@@:'):
                    try:
                        payload = json.loads(line[len('@@PROMPT@@:'):])
                    except Exception:
                        payload = {}
                    self._answer_event.clear()
                    self.prompt_signal.emit(payload)
                    while not self._answer_event.wait(0.5):
                        if self._stop or self.proc.poll() is not None:
                            break
                    if self._stop:
                        break
                    try:
                        self.proc.stdin.write((self._answer + '\n').encode('utf-8'))
                        self.proc.stdin.flush()
                    except Exception:
                        pass
                elif line.startswith('@@NOTIFY@@:'):
                    try:
                        payload = json.loads(line[len('@@NOTIFY@@:'):])
                    except Exception:
                        payload = {}
                    self.notify_signal.emit(payload)
                elif line.startswith('@@PROGRESS@@:'):
                    try:
                        payload = json.loads(line[len('@@PROGRESS@@:'):])
                    except Exception:
                        payload = {}
                    self.progress_signal.emit(payload)
                else:
                    self.line_ready.emit(line)
            code = self.proc.wait()
        except Exception as exc:
            self.line_ready.emit(f'\n[!] {exc}')
            code = -1
        self.finished_ok.emit(code)


class SessionCheckWorker(QThread):
    status_ready = pyqtSignal(bool)

    def __init__(self, out_dir):
        super().__init__()
        self.out_dir = out_dir

    def run(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        flags = NO_WINDOW if os.name == 'nt' else 0
        try:
            res = subprocess.run(
                [*engine_cmd(), '--out', self.out_dir, '--check-session'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, env=env, creationflags=flags, timeout=15)
            txt = res.stdout.decode('utf-8', 'replace').strip()
            data = json.loads(txt)
            self.status_ready.emit(bool(data.get("valid")))
        except Exception:
            self.status_ready.emit(False)


class CoursesFetchWorker(QThread):
    courses_ready = pyqtSignal(list)

    def __init__(self, out_dir):
        super().__init__()
        self.out_dir = out_dir

    def run(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        flags = NO_WINDOW if os.name == 'nt' else 0
        try:
            res = subprocess.run(
                [*engine_cmd(), '--out', self.out_dir, '--json-courses'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, env=env, creationflags=flags, timeout=20)
            txt = res.stdout.decode('utf-8', 'replace').strip()
            arr = json.loads(txt)
            self.courses_ready.emit(arr if isinstance(arr, list) else [])
        except Exception:
            self.courses_ready.emit([])


class WatchWorker(QThread):
    """Clone of Worker that runs `python moodle_downloader.py --watch` in the background."""
    line_ready  = pyqtSignal(str)
    finished_ok = pyqtSignal(int)
    notify_signal = pyqtSignal(dict)
    progress_signal = pyqtSignal(dict)

    def __init__(self, out_dir):
        super().__init__()
        self.out_dir = out_dir
        self.proc = None

    def stop(self):
        _kill_proc(self.proc)

    def run(self):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", MOODLE_GUI="1")
        flags = NO_WINDOW if os.name == 'nt' else 0
        try:
            self.proc = subprocess.Popen(
                [*engine_cmd(), '--out', self.out_dir, '--watch'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, env=env, creationflags=flags)
            for raw in iter(self.proc.stdout.readline, b''):
                line = raw.decode('utf-8', 'replace').rstrip('\r\n')
                if line.startswith('@@NOTIFY@@:'):
                    try:
                        payload = json.loads(line[len('@@NOTIFY@@:'):])
                    except Exception:
                        payload = {}
                    self.notify_signal.emit(payload)
                elif line.startswith('@@PROGRESS@@:'):
                    try:
                        payload = json.loads(line[len('@@PROGRESS@@:'):])
                    except Exception:
                        payload = {}
                    self.progress_signal.emit(payload)
                else:
                    self.line_ready.emit(line)
            code = self.proc.wait()
        except Exception as exc:
            self.line_ready.emit(f'\n[!] {exc}')
            code = -1
        self.finished_ok.emit(code)


class ExplorerWorker(QThread):
    """Walk the download folder; folder size/mtime aggregated in one linear pass."""
    entries_ready = pyqtSignal(list)

    def __init__(self, root):
        super().__init__()
        self.root = root

    def run(self):
        result = []
        size_map, mtime_map = {}, {}
        try:
            for root, dirs, files in os.walk(self.root, topdown=False):
                tot_size, tot_mtime = 0, 0.0
                for fn in files:
                    p = os.path.join(root, fn)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    result.append({'path': p, 'name': fn, 'is_dir': False,
                                   'size_bytes': st.st_size, 'mtime_epoch': st.st_mtime,
                                   'ext': os.path.splitext(fn)[1].lower()})
                    tot_size += st.st_size
                    tot_mtime = max(tot_mtime, st.st_mtime)
                for d in dirs:
                    p = os.path.join(root, d)
                    tot_size += size_map.get(p, 0)
                    tot_mtime = max(tot_mtime, mtime_map.get(p, 0.0))
                size_map[root], mtime_map[root] = tot_size, tot_mtime
                if root != self.root:
                    result.append({'path': root, 'name': os.path.basename(root), 'is_dir': True,
                                   'size_bytes': tot_size, 'mtime_epoch': tot_mtime, 'ext': ''})
        except Exception:
            pass
        self.entries_ready.emit(result)


class FileDetailsPane(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('detailsPane')
        self.setMinimumWidth(260)
        self.setStyleSheet('QFrame#detailsPane{background:#13161F;border-left:1px solid #2A2D3E;border-radius:0px;}')
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)
        self.path = ''
        self.is_dir = False
        self.type_lbl = QLabel('Type')
        self.type_lbl.setStyleSheet('font-weight:700;color:#8B93AD;font-size:9pt;border:none;')
        lay.addWidget(self.type_lbl)
        self.name_lbl = QLabel('')
        self.name_lbl.setStyleSheet('font-size:13pt;font-weight:800;color:#E8EAF0;border:none;')
        self.name_lbl.setWordWrap(True)
        lay.addWidget(self.name_lbl)
        self.meta_lbl = QLabel('')
        self.meta_lbl.setStyleSheet('color:#A8B0C4;font-size:9.5pt;border:none;')
        self.meta_lbl.setWordWrap(True)
        lay.addWidget(self.meta_lbl)
        self.path_lbl = QLabel('')
        self.path_lbl.setStyleSheet('color:#8B93AD;font-size:9pt;border:none;')
        self.path_lbl.setWordWrap(True)
        self.path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.path_lbl)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText('Preview (text files under 256 KB)')
        self.preview.setStyleSheet('QPlainTextEdit{background:#0A0C14;color:#A8C8A0;border:1px solid #2A2D3E;border-radius:6px;padding:8px;font-family:"Cascadia Code",Consolas,monospace;font-size:9pt;}')
        self.preview.setMaximumHeight(220)
        self.preview.hide()
        lay.addWidget(self.preview)
        lay.addStretch()
        btn_lay = QHBoxLayout()
        self.btn_open = QPushButton('Open')
        self.btn_reveal = QPushButton('Reveal in Explorer')
        self.btn_delete = QPushButton('Delete')
        for b in (self.btn_open, self.btn_reveal, self.btn_delete):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(34)
            b.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #3A3F5C;color:#C8CEEA;border-radius:6px;padding:4px 12px;font-size:9.5pt;}'
                            'QPushButton:hover{border-color:#7C6BFF;color:#FFF;}')
        self.btn_delete.setStyleSheet('QPushButton{background:#3A2025;border:1px solid #582C35;color:#FFAABE;border-radius:6px;padding:4px 12px;font-size:9.5pt;}'
                                      'QPushButton:hover{border-color:#E06070;color:#FFF;}')
        btn_lay.addWidget(self.btn_open)
        btn_lay.addWidget(self.btn_reveal)
        btn_lay.addWidget(self.btn_delete)
        lay.addLayout(btn_lay)
        self.btn_open.clicked.connect(self._open)
        self.btn_reveal.clicked.connect(self._reveal)
        self.btn_delete.clicked.connect(self._delete)

    def set_entry(self, entry):
        self.path = entry.get('path', '')
        self.is_dir = bool(entry.get('is_dir'))
        size = entry.get('size_bytes', 0)
        mtime = entry.get('mtime_epoch', 0)
        ext = entry.get('ext', '')
        mtime_str = datetime.datetime.fromtimestamp(mtime).strftime('%Y-%m-%d %H:%M') if mtime else ''
        if self.is_dir:
            self.type_lbl.setText('Folder')
            self.name_lbl.setText(entry.get('name', ''))
            self.meta_lbl.setText(f'{_format_size(size)}  ·  modified {mtime_str}')
            self.path_lbl.setText(self.path)
            self.preview.hide()
        else:
            self.type_lbl.setText(f'File  ({ext or "no extension"})')
            self.name_lbl.setText(entry.get('name', ''))
            self.meta_lbl.setText(f'{_format_size(size)}  ·  modified {mtime_str}')
            self.path_lbl.setText(self.path)
            self._load_preview()
        self.btn_open.setEnabled(bool(self.path))
        self.btn_reveal.setEnabled(bool(self.path))
        self.btn_delete.setEnabled(bool(self.path))

    def _load_preview(self):
        text_exts = {'.txt', '.md', '.py', '.html', '.htm', '.csv', '.log', '.ini', '.json', '.xml'}
        ext = os.path.splitext(self.path)[1].lower()
        if ext not in text_exts:
            self.preview.hide()
            return
        try:
            if os.path.getsize(self.path) > 256 * 1024:
                self.preview.hide()
                return
            with open(self.path, 'r', encoding='utf-8', errors='replace') as f:
                content = f.read(32 * 1024)
        except Exception:
            self.preview.hide()
            return
        self.preview.setPlainText(content)
        self.preview.show()

    def _open(self):
        if self.path and os.path.exists(self.path):
            try:
                open_path(self.path)
            except Exception as e:
                QMessageBox.warning(self, APP_NAME, f'Could not open:\n{e}')

    def _reveal(self):
        if not self.path:
            return
        try:
            reveal_path(self.path, self.is_dir)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f'Could not reveal:\n{e}')

    deleted = pyqtSignal()

    def _delete(self):
        if not self.path or not os.path.exists(self.path):
            return
        name = os.path.basename(self.path)
        ans = QMessageBox.question(self, APP_NAME,
                                   f'Move "{name}" to the Recycle Bin?',
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        if self._recycle_delete(self.path):
            self.deleted.emit()
        else:
            QMessageBox.warning(self, APP_NAME, 'Could not delete the file.')

    def _recycle_delete(self, path):
        return recycle_delete(path, int(self.winId()) if os.name == 'nt' else 0)


# ---------- Schedule Dialog ----------
class ScheduleDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Set Auto-Sync Schedule')
        self.setFixedSize(360, 180)
        lay = QVBoxLayout(self)
        lay.setSpacing(16)
        lbl = QLabel('Choose daily sync time:')
        lbl.setStyleSheet('color:#C0C8E0;font-size:13px;')
        lay.addWidget(lbl)
        row = QHBoxLayout()
        self.hour = QSpinBox()
        self.hour.setRange(0, 23)
        self.hour.setValue(20)
        self.hour.setSuffix('  h')
        self.hour.setAlignment(Qt.AlignmentFlag.AlignCenter)
        colon = QLabel(':')
        colon.setStyleSheet('font-size:20px;font-weight:bold;color:#7C6BFF;')
        colon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.minute = QSpinBox()
        self.minute.setRange(0, 59)
        self.minute.setValue(0)
        self.minute.setSuffix('  m')
        self.minute.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.hour)
        row.addWidget(colon)
        row.addWidget(self.minute)
        lay.addLayout(row)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def time_str(self):
        return f'{self.hour.value():02d}:{self.minute.value():02d}'


# ---------- Stat Widget ----------
class StatWidget(QWidget):
    def __init__(self, value, label, color):
        super().__init__()
        self.setStyleSheet('background:transparent;border:none;')
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._val = QLabel(value)
        self._val.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._val.setStyleSheet(f'font-size:28px;font-weight:800;color:{color};border:none;')
        txt = QLabel(label)
        txt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        txt.setStyleSheet('font-size:11px;color:#5A6080;border:none;')
        lay.addWidget(self._val)
        lay.addWidget(txt)

    def set_value(self, v):
        self._val.setText(str(v))


# ---------- StatCard (Phase 7)
class StatCard(QFrame):
    clicked = pyqtSignal()

    def __init__(self, value, label, color, icon_char):
        super().__init__()
        self.setObjectName('statCard')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._val = QLabel(value)
        self._val.setStyleSheet(f'font-size:20pt;font-weight:800;color:{color};border:none;')
        cap = QLabel(label)
        cap.setStyleSheet('font-size:9pt;color:#A8B0C4;border:none;')
        icon = QLabel(icon_char)
        icon.setFixedSize(32, 32)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet(f'background:rgba(124,107,255,0.16);color:{color};border-radius:8px;font-size:14pt;font-weight:700;border:none;')
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(10)
        lay.addWidget(icon)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(self._val)
        col.addWidget(cap)
        lay.addLayout(col, 1)
        self.setStyleSheet('QFrame#statCard{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #1A1D2E,stop:1 #141724);'
                           'border:1px solid #2A2D3E;border-radius:12px;} '
                           'QFrame#statCard:hover{border-color:#7C6BFF;}')

    def mousePressEvent(self, event):
        self.clicked.emit()
        super().mousePressEvent(event)

    def set_value(self, v):
        self._val.setText(str(v))


# ---------- Deadline pill delegate (Phase 7)
class DeadlineItem(QTreeWidgetItem):
    """Sorts the Deadline/Remaining columns by real time instead of text."""
    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        if col in (2, 3):
            a, b = self.data(2, Qt.ItemDataRole.UserRole), other.data(2, Qt.ItemDataRole.UserRole)
            if a is not None and b is not None:
                return a < b
        return self.text(col).lower() < other.text(col).lower()


class PillDelegate(QStyledItemDelegate):
    PILL_STYLE = {
        'Overdue':   ('#3A2028', '#FFB4BE'),
        'Pending':   ('#3A2E14', '#F0A050'),
        'Scheduled': ('#1E2440', '#C8CEEA'),
        'Done':      ('#1C2430', '#C5CDDF'),
        'Not required': ('#23262F', '#7F86A0'),
    }

    def paint(self, painter, option, index):
        try:
            status = str(index.data(Qt.ItemDataRole.DisplayRole) or '')
            bg, fg = self.PILL_STYLE.get(status, ('#2A2D3E', '#C8CEEA'))
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            rect = QRectF(option.rect).adjusted(4, 4, -4, -4)
            radius = rect.height() / 2
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(rect, radius, radius)
            painter.setPen(QColor(fg))
            painter.setFont(option.font)
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), status)
            if option.state & QStyle.StateFlag.State_Selected:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor('#7C6BFF'), 1))
                painter.drawRoundedRect(rect, radius, radius)
            painter.restore()
        except Exception:
            try:
                painter.restore()
            except Exception:
                pass

    def sizeHint(self, option, index):
        status = str(index.data(Qt.ItemDataRole.DisplayRole) or '')
        fm = QFontMetrics(option.font)
        return QSize(max(fm.horizontalAdvance(status) + 28, 80), max(fm.height() + 14, 30))


# ---------- In-app toast widget (Phase 5)
class InAppToast(QFrame):
    """Frameless top-right toast, 8s life, stack of three max."""
    def __init__(self, parent, notification):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint |
                            Qt.WindowType.Tool |
                            Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFixedWidth(360)
        self.notification = notification
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        sev = notification.get('severity', 'info')
        dot_color = '#E06070' if sev == 'urgent' else '#F0A050' if sev == 'warning' else '#5CE4CA'
        dot = QFrame()
        dot.setFixedSize(10, 10)
        dot.setStyleSheet(f'background-color:{dot_color}; border-radius:5px;')
        hdr = QHBoxLayout()
        hdr.addWidget(dot)
        title = QLabel(notification.get('title', 'Moodle Sync'))
        title.setStyleSheet('font-weight:700; color:#E8EAF0; font-size:12px;')
        title.setWordWrap(True)
        hdr.addWidget(title, 1)
        close_btn = QPushButton('×')
        close_btn.setFixedSize(20, 20)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet('QPushButton{background:transparent;color:#8890A8;font-size:14px;}'
                                'QPushButton:hover{color:#FFF;}')
        close_btn.clicked.connect(self.close)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)
        body = QLabel(notification.get('body', ''))
        body.setStyleSheet('color:#A8B0C4; font-size:11px;')
        body.setWordWrap(True)
        lay.addWidget(body)
        self.setObjectName('detailsPane')
        self.setStyleSheet('QFrame#detailsPane{background:#1A1D27;border:1px solid #2A2D3E;border-radius:8px;}')
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)
        self._timer.start(8000)

    def showEvent(self, event):
        super().showEvent(event)
        p = self.parentWidget()
        if p:
            self.move(p.width() - self.width() - 16, 60)


# ---------- Top alert banner (Phase 5)
class AlertBanner(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(44)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 0, 16, 0)
        lay.setSpacing(10)
        self.dot = QLabel('●')
        self.dot.setFixedWidth(16)
        lay.addWidget(self.dot)
        self.msg = QLabel('')
        self.msg.setStyleSheet('color:#E8EAF0; font-size:12px; font-weight:600;')
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg, 1)
        self.btn = QPushButton('')
        self.btn.setFixedHeight(30)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.setStyleSheet('QPushButton{background:#7C6BFF;color:#FFF;border:none;border-radius:6px;padding:0 14px;font-weight:600;}'
                               'QPushButton:hover{background:#9C8FFF;}')
        lay.addWidget(self.btn)
        self._slot = None
        self._notif_id = None
        self.btn.clicked.connect(self._on_btn)
        self.hide()

    def _on_btn(self):
        if self._slot:
            try:
                self._slot()
            except Exception:
                pass

    def set_banner(self, kind, title, action_text, slot, notif_id):
        dot_color = '#E06070' if kind in ('session', 'overdue') else '#F0A050'
        self.dot.setStyleSheet(f'color:{dot_color}; font-size:14px; font-weight:bold;')
        self.msg.setText(title)
        self.btn.setText(action_text)
        self._slot = slot
        self._notif_id = notif_id
        self.btn.setVisible(bool(action_text))
        self.show()

    def clear(self):
        self._slot = None
        self._notif_id = None
        self.hide()


# ---------- Sidebar navigation (Phase 6)
class NavButton(QPushButton):
    """Sidebar navigation button: icon + label, collapses to icon-only."""
    def __init__(self, icon_pixmap, label, key, parent=None):
        super().__init__(parent)
        self._key = key
        self._label = label
        self._icon_pixmap = icon_pixmap
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(40)
        self._collapsed = False
        self._badge = ''
        self._update()

    def key(self):
        return self._key

    def setCollapsed(self, collapsed):
        self._collapsed = collapsed
        self._update()

    def _update(self):
        if self._collapsed:
            self.setText('')
            self.setToolTip(self._label)
            self.setFixedWidth(36)
        else:
            self.setText('  ' + self._label + (f'   ●{self._badge}' if getattr(self, '_badge', '') else ''))
            self.setToolTip('')
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setIcon(QIcon(self._icon_pixmap))
        self.setIconSize(self._icon_pixmap.size())


def _draw_icon(kind):
    pix = QPixmap(20, 20)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    if kind == 'home':
        p.setBrush(QColor('#7C6BFF'))
        p.drawPolygon([QPointF(10, 2), QPointF(18, 12), QPointF(10, 10), QPointF(2, 12)])
        p.drawRect(2, 12, 16, 6)
    elif kind == 'bell':
        p.setBrush(QColor('#C8CEEA'))
        p.drawRoundedRect(4, 4, 12, 7, 3, 3)
        p.drawArc(4, 7, 12, 7, 0, 180 * 16)
        p.drawLine(10, 14, 10, 18)
    elif kind == 'book':
        p.setBrush(QColor('#5CE4CA'))
        p.drawRoundedRect(3, 4, 12, 12, 2, 2)
        p.setBrush(QColor('#13161F'))
        p.drawRect(9, 4, 2, 12)
    elif kind == 'folder':
        p.setBrush(QColor('#F0A050'))
        p.drawRoundedRect(3, 6, 14, 7, 2, 2)
        p.drawRect(3, 9, 14, 5)
    elif kind == 'clock':
        p.setBrush(QColor('#E06070'))
        p.drawEllipse(4, 4, 12, 12)
        p.setBrush(QColor('#13161F'))
        p.drawEllipse(9, 9, 2, 2)
        p.drawLine(10, 10, 10, 15)
        p.drawLine(10, 10, 16, 10)
    elif kind == 'list':
        p.setBrush(QColor('#8B93AD'))
        for y in (6, 10, 14):
            p.drawRect(4, y, 12, 2)
    elif kind == 'gear':
        p.setBrush(QColor('#7C6BFF'))
        p.drawEllipse(5, 5, 10, 10)
        p.setBrush(QColor('#13161F'))
        p.drawEllipse(9, 9, 2, 2)
    p.end()
    return pix


class Sidebar(QFrame):
    navigate = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('sidebar')
        self.setFixedWidth(220)
        self._collapsed = False
        self._buttons = {}
        self._page_order = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 12, 0, 12)
        lay.setSpacing(2)

        # Brand
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(12, 0, 12, 0)
        self.brand_icon = QLabel()
        self.brand_icon.setPixmap(_draw_icon('book'))
        self.brand_icon.setFixedSize(24, 24)
        brand_row.addWidget(self.brand_icon)
        self.brand_lbl = QLabel('Moodle')
        self.brand_lbl.setObjectName('sidebarBrand')
        brand_row.addWidget(self.brand_lbl)
        brand_row.addStretch()
        self.btn_collapse = QPushButton('◀')
        self.btn_collapse.setFixedSize(28, 28)
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.setStyleSheet('QPushButton{background:transparent;border:none;color:#8B93AD;font-size:10pt;}'
                                        'QPushButton:hover{color:#7C6BFF;}')
        self.btn_collapse.clicked.connect(self._toggle_collapse)
        brand_row.addWidget(self.btn_collapse)
        lay.addLayout(brand_row)

        lay.addSpacing(10)

        def add(kind, label, key):
            btn = NavButton(_draw_icon(kind), label, key, self)
            btn.clicked.connect(lambda _=False, k=key: self.navigate.emit(k))
            lay.addWidget(btn)
            self._buttons[key] = btn
            self._page_order.append(key)
            return btn

        self.btn_dashboard = add('home', 'Dashboard', 'dashboard')
        self.btn_notifications = add('bell', 'Notifications', 'notifications')
        self.btn_courses = add('book', 'Courses', 'courses')
        self.btn_files = add('folder', 'Files', 'files')
        self.btn_deadlines = add('clock', 'Deadlines', 'deadlines')
        self.btn_log = add('list', 'Log', 'log')
        self.btn_settings = add('gear', 'Settings', 'settings')

        lay.addStretch()

        self.interval_lbl = QLabel('Checking every 30 min')
        self.interval_lbl.setObjectName('sidebarInterval')
        self.interval_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.interval_lbl.setFixedHeight(20)
        lay.addWidget(self.interval_lbl)

    def _toggle_collapse(self):
        self.setCollapsed(not self._collapsed)

    def setCollapsed(self, collapsed):
        self._collapsed = collapsed
        self.setFixedWidth(68 if collapsed else 220)
        self.brand_lbl.setVisible(not collapsed)
        self.btn_collapse.setText('▶' if collapsed else '◀')
        for btn in self._buttons.values():
            btn.setCollapsed(collapsed)

    def setCheckedPage(self, key):
        for k, btn in self._buttons.items():
            btn.setChecked(k == key)

    def setBadge(self, key, count):
        btn = self._buttons.get(key)
        if not btn:
            return
        label = btn._label
        if count:
            btn._badge = '9+' if count > 9 else str(count)
            btn.setText(f'  {label}   ●{btn._badge}')
        else:
            btn._badge = ''
            btn.setText(f'  {label}')

    def setIntervalText(self, text):
        self.interval_lbl.setText(text)


# ---------- Settings widgets (Phase 9)
class ToggleSwitch(QCheckBox):
    """Animated toggle switch: off track #2A2D3E/knob #C8CEEA, on track #7C6BFF/knob #FFFFFF."""
    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._knob_x = 2.0
        self._anim = QPropertyAnimation(self, b'knob_x', self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self.stateChanged.connect(self._animate)
        self._knob_x = 20.0 if self.isChecked() else 2.0

    def _animate(self):
        self._anim.setStartValue(self._knob_x)
        self._knob_x = 20.0 if self.isChecked() else 2.0
        self._anim.setEndValue(self._knob_x)
        self._anim.start()

    def _get_knob_x(self):
        return self._knob_x

    def _set_knob_x(self, v):
        self._knob_x = float(v)
        self.update()

    knob_x = pyqtProperty(float, _get_knob_x, _set_knob_x)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        track_w, track_h = 40, 22
        top = (rect.height() - track_h) / 2
        track_rect = QRectF(2, top, track_w, track_h)
        radius = track_h / 2
        p.setPen(Qt.PenStyle.NoPen)
        on = self.isChecked()
        if not self.isEnabled():
            p.setOpacity(0.45)
        p.setBrush(QColor('#7C6BFF' if on else '#2A2D3E'))
        p.drawRoundedRect(track_rect, radius, radius)
        knob_r = track_h - 4
        p.setBrush(QColor('#FFFFFF' if on else '#C8CEEA'))
        p.drawEllipse(QRectF(self._knob_x, top + 2, knob_r, knob_r))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor('#7C6BFF'), 1))
            p.drawRoundedRect(QRectF(1, top - 1, track_w + 2, track_h + 2), radius + 1, radius + 1)
        if self.text():
            p.setOpacity(1.0 if self.isEnabled() else 0.45)
            p.setPen(QColor('#C0C8E0'))
            p.setFont(self.font())
            p.drawText(QRectF(track_w + 14, 0, rect.width() - track_w - 14, rect.height()),
                       int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text())

    def sizeHint(self):
        fm = QFontMetrics(self.font())
        return QSize(40 + 14 + (fm.horizontalAdvance(self.text()) + 8 if self.text() else 0), 28)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)


class SettingsCard(QFrame):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName('card')
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)
        t = QLabel(title)
        t.setObjectName('cardTitle')
        t.setStyleSheet('font-size:9pt;font-weight:700;color:#A8B0C4;letter-spacing:0.4px;border:none;')
        lay.addWidget(t)
        self.content = QVBoxLayout()
        self.content.setSpacing(8)
        lay.addLayout(self.content)
        self.setStyleSheet('QFrame#card{background:#13161F;border:1px solid #2A2D3E;border-radius:12px;}')

    def addWidget(self, w):
        self.content.addWidget(w)


# ---------- Main Window ----------
class MoodleApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.session_worker = None
        self.courses_worker = None
        self.watch_worker = None
        self.settings = QSettings('MoodleSync', 'GUI')
        self._load_settings()
        # Notification inbox state
        self._notifications = []
        self._unread_count = 0
        self._session_valid = False
        self._session_checked = False
        self._closing = False
        self._speed_samples = deque(maxlen=5)
        self._progress_total = 0
        self._progress_done = 0
        self._dl_filter = 'all'
        self._dl_search = ''
        self._dl_course = 'All courses'
        self._explorer_worker = None
        self._log_model = []
        self._log_level = 'All'
        self._log_search = ''
        self._notif_filter = 'all'
        # Register the SUT.MoodleSync AUMID shortcut so native toasts attribute correctly
        threading.Thread(target=ensure_aumid, daemon=True).start()
        self._build_ui()
        self._init_tray()
        self._refresh_dashboard()
        self._refresh_deadlines()
        self._refresh_explorer()
        self._check_session()
        self._refresh_courses()

        self._stimer = QTimer(self)
        self._stimer.timeout.connect(self._clear_status)

        # Periodic check for session every 10 minutes
        self._session_timer = QTimer(self)
        self._session_timer.timeout.connect(self._check_session)
        self._session_timer.start(600000)

        # Watch heartbeat writer (every 60s) for the scheduler gate
        self._heartbeat_timer = QTimer(self)
        self._heartbeat_timer.timeout.connect(self._write_heartbeat)
        self._heartbeat_timer.start(60000)
        self._write_heartbeat()

        # Watch timer bound to configured interval
        self._watch_timer = QTimer(self)
        self._watch_timer.timeout.connect(self._on_watch_tick)
        self._watch_timer.start(self.watch_interval_min * 60 * 1000)

        # File-system watcher so the open window tracks scheduler-driven changes
        self._watcher = QFileSystemWatcher(self)
        self._watcher_files = []
        self._setup_watcher()

    # -- Settings --
    def _load_settings(self):
        # Load app settings (primary source)
        app_settings = _read_app_settings()

        # Default values
        default_out_dir = str(USER_DIR / 'Moodle_Downloads')

        # Load settings: prefer app_settings.json, fall back to QSettings, and migrate to app_settings.json
        settings_to_save = {}

        # out_dir
        if 'out_dir' in app_settings:
            self.out_dir = app_settings['out_dir']
        else:
            self.out_dir = self.settings.value('out_dir', default_out_dir)
            settings_to_save['out_dir'] = self.out_dir

        # remind_hours (with migration from string to list)
        if 'remind_hours' in app_settings:
            raw_remind_hours = app_settings['remind_hours']
        else:
            raw_remind_hours = self.settings.value('remind_hours', '48,6')
            settings_to_save['remind_hours'] = raw_remind_hours

        # Migrate remind_hours from string format to list format if needed
        if isinstance(raw_remind_hours, str) and raw_remind_hours.strip() == "48,6":
            self.remind_hours = [48, 24, 6]
            settings_to_save['remind_hours'] = self.remind_hours
        else:
            # Handle other formats (already a list, or comma-separated string)
            if isinstance(raw_remind_hours, str):
                try:
                    self.remind_hours = [float(x.strip()) for x in raw_remind_hours.split(',') if x.strip()]
                except ValueError:
                    self.remind_hours = [48, 24, 6]  # fallback to default
            else:
                self.remind_hours = raw_remind_hours if isinstance(raw_remind_hours, list) else [48, 24, 6]
            settings_to_save['remind_hours'] = self.remind_hours

        # auto_open
        if 'auto_open' in app_settings:
            self.auto_open = app_settings['auto_open']
        else:
            self.auto_open = self.settings.value('auto_open', True, type=bool)
            settings_to_save['auto_open'] = self.auto_open

        # check_updates
        if 'check_updates' in app_settings:
            self.check_updates = app_settings['check_updates']
        else:
            self.check_updates = self.settings.value('check_updates', False, type=bool)
            settings_to_save['check_updates'] = self.check_updates

        # no_notify
        if 'no_notify' in app_settings:
            self.no_notify = app_settings['no_notify']
        else:
            self.no_notify = self.settings.value('no_notify', False, type=bool)
            settings_to_save['no_notify'] = self.no_notify

        # browser_choice
        if 'browser_choice' in app_settings:
            self.browser_choice = app_settings['browser_choice']
        else:
            self.browser_choice = self.settings.value('browser_choice', 'firefox')
            settings_to_save['browser_choice'] = self.browser_choice

        # threads
        if 'threads' in app_settings:
            self.threads = app_settings['threads']
        else:
            self.threads = self.settings.value('threads', 4, type=int)
            settings_to_save['threads'] = self.threads

        # max_size_mb
        if 'max_size_mb' in app_settings:
            self.max_size_mb = app_settings['max_size_mb']
        else:
            self.max_size_mb = self.settings.value('max_size_mb', 0, type=int)
            settings_to_save['max_size_mb'] = self.max_size_mb

        # ca_bundle
        if 'ca_bundle' in app_settings:
            self.ca_bundle = app_settings['ca_bundle']
        else:
            self.ca_bundle = self.settings.value('ca_bundle', '')
            settings_to_save['ca_bundle'] = self.ca_bundle

        # skip_exts
        if 'skip_exts' in app_settings:
            self.skip_exts = app_settings['skip_exts']
        else:
            self.skip_exts = self.settings.value('skip_exts', '')
            settings_to_save['skip_exts'] = self.skip_exts

        # minimize_to_tray
        if 'minimize_to_tray' in app_settings:
            self.minimize_to_tray = app_settings['minimize_to_tray']
        else:
            self.minimize_to_tray = self.settings.value('minimize_to_tray', True, type=bool)
            settings_to_save['minimize_to_tray'] = self.minimize_to_tray

        # selected_courses
        if 'selected_courses' in app_settings:
            self.selected_courses = app_settings['selected_courses']
        else:
            self.selected_courses = self.settings.value('selected_courses', '')  # Comma separated IDs
            settings_to_save['selected_courses'] = self.selected_courses

        # ask_filter
        if 'ask_filter' in app_settings:
            self.ask_filter = app_settings['ask_filter']
        else:
            self.ask_filter = self.settings.value('ask_filter', True, type=bool)
            settings_to_save['ask_filter'] = self.ask_filter

        # Watch interval / sync time
        if 'watch_interval_min' in app_settings:
            self.watch_interval_min = int(app_settings['watch_interval_min'])
        else:
            self.watch_interval_min = int(self.settings.value('watch_interval_min', 30, type=int))
            settings_to_save['watch_interval_min'] = self.watch_interval_min

        if 'daily_sync_time' in app_settings:
            self.daily_sync_time = app_settings['daily_sync_time']
        else:
            self.daily_sync_time = self.settings.value('daily_sync_time', '20:00')
            settings_to_save['daily_sync_time'] = self.daily_sync_time

        # Notification channels
        ch = app_settings.get('channels', {}) if isinstance(app_settings.get('channels'), dict) else {}
        if 'windows_toast' in app_settings:
            self.windows_toast = bool(app_settings['windows_toast'])
        else:
            self.windows_toast = bool(ch.get('windows_toast', self.settings.value('windows_toast', True, type=bool)))
            settings_to_save['windows_toast'] = self.windows_toast
        if 'in_app_toast' in app_settings:
            self.in_app_toast = bool(app_settings['in_app_toast'])
        else:
            self.in_app_toast = bool(ch.get('in_app_toast', self.settings.value('in_app_toast', True, type=bool)))
            settings_to_save['in_app_toast'] = self.in_app_toast
        if 'sound_mode' in app_settings:
            self.sound_mode = app_settings['sound_mode']
        else:
            self.sound_mode = ch.get('sound', self.settings.value('sound_mode', 'urgent_and_files'))
            settings_to_save['sound_mode'] = self.sound_mode

        self._coerce_settings()
        # Migrate any settings from QSettings to app_settings.json
        if settings_to_save:
            # Merge with existing app settings
            app_settings.update(settings_to_save)
            _write_app_settings(app_settings)

    def _coerce_settings(self):
        """Guard against hand-edited / corrupt app_settings.json values."""
        def _int(v, d, lo, hi):
            try:
                return max(lo, min(hi, int(float(v))))
            except (TypeError, ValueError):
                return d
        def _bool(v, d):
            if isinstance(v, str):
                return v.strip().lower() in ('1', 'true', 'yes', 'on')
            return bool(v) if v is not None else d
        self.threads = _int(self.threads, 4, 1, 16)
        self.max_size_mb = _int(self.max_size_mb, 0, 0, 100000)
        self.watch_interval_min = _int(self.watch_interval_min, 30, 5, 1440)
        for n in ('auto_open', 'check_updates', 'no_notify', 'minimize_to_tray',
                  'ask_filter', 'windows_toast', 'in_app_toast'):
            setattr(self, n, _bool(getattr(self, n, None), True))
        if not isinstance(self.out_dir, str) or not self.out_dir.strip():
            self.out_dir = str(USER_DIR / 'Moodle_Downloads')
        if not isinstance(self.selected_courses, str):
            self.selected_courses = ''
        if not isinstance(self.remind_hours, (list, tuple)) or not self.remind_hours:
            self.remind_hours = [48, 24, 6]
        if not isinstance(self.daily_sync_time, str) or not re.fullmatch(r'\d{1,2}:\d{2}', self.daily_sync_time):
            self.daily_sync_time = '20:00'

    def _save_settings(self):
        # Save core settings to app_settings.json (authoritative source)
        app_settings = _read_app_settings()
        channels = {
            "windows_toast": self.windows_toast,
            "sound": self.sound_mode,
            "in_app_toast": self.in_app_toast,
        }
        app_settings.update({
            'out_dir':          self.out_dir,
            'remind_hours':     self.remind_hours,
            'auto_open':        self.auto_open,
            'check_updates':    self.check_updates,
            'no_notify':        self.no_notify,
            'browser_choice':   self.browser_choice,
            'threads':          self.threads,
            'max_size_mb':      self.max_size_mb,
            'ca_bundle':        self.ca_bundle,
            'skip_exts':        self.skip_exts,
            'minimize_to_tray': self.minimize_to_tray,
            'selected_courses': self.selected_courses,
            'ask_filter':       self.ask_filter,
            'watch_interval_min': self.watch_interval_min,
            'daily_sync_time':  self.daily_sync_time,
            'channels':         channels,
            'sound_mode':       self.sound_mode,
            'windows_toast':    self.windows_toast,
            'in_app_toast':     self.in_app_toast,
        })
        _write_app_settings(app_settings)

    # -- Build UI --
    def _build_ui(self):
        self.setWindowTitle(f'{APP_NAME}  v{APP_VER}')
        self.setWindowIcon(make_app_icon())
        self.setMinimumSize(960, 680)
        self.resize(self.settings.value('win_w', 1080, type=int),
                    self.settings.value('win_h', 720,  type=int))
        self.setStyleSheet(QSS.replace('@CHECK@', _make_check_icon()))
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._mk_header())
        self.alert_banner = AlertBanner(self)
        root.addWidget(self.alert_banner)

        # Body: collapsible sidebar + stacked pages
        self.body = QWidget()
        body_lay = QHBoxLayout(self.body)
        body_lay.setContentsMargins(0, 0, 0, 0)
        body_lay.setSpacing(0)
        self.sidebar = Sidebar(self)
        body_lay.addWidget(self.sidebar)
        self.stack = QStackedWidget()
        body_lay.addWidget(self.stack, 1)
        root.addWidget(self.body, 1)

        self.page_dashboard = self._mk_dashboard()
        self.page_courses = self._mk_courses()
        self.page_explorer = self._mk_explorer()
        self.page_deadlines = self._mk_deadlines()
        self.page_log = self._mk_log()
        self.page_settings = self._mk_settings()
        self.page_notifications = self._mk_notifications()
        for page in (self.page_dashboard, self.page_courses, self.page_explorer,
                     self.page_deadlines, self.page_log, self.page_settings,
                     self.page_notifications):
            self.stack.addWidget(page)
        self.sidebar.navigate.connect(self._on_navigate)
        self.sidebar.setCheckedPage('dashboard')
        self.stack.setCurrentWidget(self.page_dashboard)

        # Status bar with file / speed / determinate progress
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage('Ready')
        self.status_file = QLabel('')
        self.status_file.setObjectName('statusFile')
        self.status_speed = QLabel('')
        self.status_speed.setObjectName('statusSpeed')
        self.status_progress = QProgressBar()
        self.status_progress.setRange(0, 100)
        self.status_progress.setValue(0)
        self.status_progress.setFixedWidth(140)
        self.status_progress.hide()
        self.status_stop = QPushButton('⏹ Stop')
        self.status_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        self.status_stop.setFixedHeight(22)
        self.status_stop.setToolTip('Cancel the running sync (Esc)')
        self.status_stop.setStyleSheet('QPushButton{background:#3A2028;border:1px solid #5C2530;color:#FFB4BE;'
                                       'border-radius:6px;padding:0 10px;font-size:9pt;}'
                                       'QPushButton:hover{border-color:#E06070;}')
        self.status_stop.clicked.connect(self._stop_sync)
        self.status_stop.hide()
        self.status_bar.addPermanentWidget(self.status_stop)
        self.status_bar.addPermanentWidget(self.status_progress)
        self.status_bar.addPermanentWidget(self.status_speed)
        self.status_bar.addPermanentWidget(self.status_file)
        self._init_shortcuts()
        geo = self.settings.value('geometry')
        if geo is not None:
            try:
                self.restoreGeometry(geo)
            except Exception:
                pass

    def _init_shortcuts(self):
        def sc(seq, fn):
            s = QShortcut(QKeySequence(seq), self)
            s.setContext(Qt.ShortcutContext.WindowShortcut)
            s.activated.connect(fn)
        sc('Ctrl+R', self._run_sync)
        sc('F5', self._refresh_current_page)
        sc('Ctrl+O', self._open_out)
        sc('Ctrl+F', self._focus_search)
        sc('Ctrl+S', self._save_if_dirty)
        sc('Esc', self._on_escape)
        sc('Ctrl+Q', self._quit_app)
        for i, key in enumerate(('dashboard', 'notifications', 'courses', 'files',
                                 'deadlines', 'log', 'settings'), start=1):
            sc(f'Ctrl+{i}', lambda k=key: self._go(k))

    def _refresh_current_page(self):
        cur = self.stack.currentWidget()
        if cur is self.page_explorer:
            self._refresh_explorer()
        elif cur is self.page_deadlines:
            self._refresh_deadlines()
        elif cur is self.page_courses:
            self._refresh_courses()
        elif cur is self.page_notifications:
            self._load_inbox()
            self._update_notification_badge()
        elif cur is self.page_dashboard:
            self._refresh_dashboard()
        self._set_status('Refreshed')

    def _focus_search(self):
        cur = self.stack.currentWidget()
        for page, attr in ((self.page_explorer, 'file_search'), (self.page_deadlines, 'dl_search'),
                           (self.page_courses, 'course_search'), (self.page_log, 'log_search'),
                           (self.page_notifications, 'notif_search')):
            if cur is page:
                w = getattr(self, attr, None)
                if w is not None:
                    w.setFocus()
                    w.selectAll()
                return

    def _save_if_dirty(self):
        if getattr(self, '_dirty', False):
            self._save_settings_from_bar()
            self._set_status('Settings saved')

    def _on_escape(self):
        if self.worker and self.worker.isRunning():
            self._stop_sync()

    def _go(self, page_or_key):
        """Navigate to a page widget or a sidebar key."""
        keys = {'dashboard': self.page_dashboard, 'notifications': self.page_notifications,
                'courses': self.page_courses, 'files': self.page_explorer,
                'deadlines': self.page_deadlines, 'log': self.page_log,
                'settings': self.page_settings}
        if isinstance(page_or_key, str):
            self._on_navigate(page_or_key)
            return
        for k, w in keys.items():
            if w is page_or_key:
                self._on_navigate(k)
                return

    def _on_navigate(self, key):
        if (getattr(self, '_dirty', False) and self.stack.currentWidget() is self.page_settings
                and key != 'settings'):
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setText('You have unsaved settings.')
            b_save = box.addButton('Save', QMessageBox.ButtonRole.AcceptRole)
            b_disc = box.addButton('Discard', QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            c = box.clickedButton()
            if c is b_save:
                self._save_settings_from_bar()
            elif c is b_disc:
                self._load_settings()
                self._push_settings_to_widgets()
                self._dirty = False
                if hasattr(self, '_save_btn'):
                    self._save_btn.setEnabled(False)
                if hasattr(self, '_dirty_lbl'):
                    self._dirty_lbl.setVisible(False)
            else:
                self.sidebar.setCheckedPage('settings')
                return
        page = {
            'dashboard': self.page_dashboard,
            'notifications': self.page_notifications,
            'courses': self.page_courses,
            'files': self.page_explorer,
            'deadlines': self.page_deadlines,
            'log': self.page_log,
            'settings': self.page_settings,
        }.get(key)
        if page:
            self.stack.setCurrentWidget(page)
            self.sidebar.setCheckedPage(key)
            if key == 'notifications':
                self._load_inbox()
                self._update_notification_badge()
            elif key == 'deadlines':
                self._refresh_deadlines()
            elif key == 'courses':
                self._refresh_courses()
            elif key == 'log' and not self._log_model:
                self._load_log_history()

    def _on_progress(self, payload):
        """Update the status bar from engine @@PROGRESS@@ lines."""
        phase = payload.get('phase')
        label = payload.get('label', '')
        done = payload.get('done', 0)
        total = payload.get('total', 0)
        bytes_ = payload.get('bytes', 0)
        now = datetime.datetime.now()
        if phase == 'course':
            self._progress_total = int(total or 0)
            self._progress_done = int(done or 0)
            self.status_file.setText(label or '')
            self.status_progress.setVisible(True)
            if self._progress_total > 0:
                self.status_progress.setRange(0, self._progress_total)
                self.status_progress.setValue(self._progress_done)
                self.status_progress.setFormat(f'{self._progress_done}/{self._progress_total}')
                self.badge.setText(f'●  Syncing {self._progress_done}/{self._progress_total}')
            else:
                self.status_progress.setRange(0, 0)
            self._update_status_speed(bytes_)
        elif phase == 'file':
            self.status_file.setText(label or '')
            self.status_progress.setVisible(True)
            if self._progress_total > 0:
                self.status_progress.setRange(0, self._progress_total)
                self.status_progress.setValue(self._progress_done)
            self._update_status_speed(bytes_)

    def _update_status_speed(self, bytes_):
        now = datetime.datetime.now()
        self._speed_samples.append((now, bytes_))
        cutoff = now - datetime.timedelta(seconds=2)
        total_b = sum(b for t, b in self._speed_samples if t >= cutoff)
        dt = max((now - self._speed_samples[0][0]).total_seconds(), 0.1) if self._speed_samples else 0.1
        bps = total_b / dt
        if bps >= 1024 * 1024:
            self.status_speed.setText(f'{bps / (1024 * 1024):.2f} MB/s')
        elif bps >= 1024:
            self.status_speed.setText(f'{bps / 1024:.2f} KB/s')
        elif bps > 0:
            self.status_speed.setText(f'{bps:.0f} B/s')
        else:
            self.status_speed.setText('')

    def _mk_header(self):
        w = QWidget()
        w.setFixedHeight(70)
        w.setStyleSheet('QWidget{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #13161F,stop:.5 #1A1D2F,stop:1 #13161F);border-bottom:1px solid #2A2D3E;}')
        lay = QHBoxLayout(w)
        lay.setContentsMargins(20, 0, 20, 0)
        tl = QLabel(f'<b>{APP_NAME}</b>')
        tl.setStyleSheet('font-size:22px;color:#7C6BFF;font-weight:800;letter-spacing:1px;background:transparent;border:none;')
        sl = QLabel('Moodle Smart Downloader & Sync - SUT')
        sl.setStyleSheet('color:#454870;font-size:12px;background:transparent;border:none;')
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(tl)
        col.addWidget(sl)
        lay.addLayout(col)
        lay.addStretch()

        self.session_badge = QPushButton('Checking Session...')
        self.session_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.session_badge.clicked.connect(self._on_session_badge_clicked)
        self.session_badge.setStyleSheet('background:#1A1D27;color:#8890A8;border:1px solid #2A2D3E;border-radius:12px;padding:5px 14px;font-size:12px;font-weight:600;margin-right:8px;')
        lay.addWidget(self.session_badge, 0, Qt.AlignmentFlag.AlignVCenter)

        self.badge = QLabel('  Ready')
        self._badge_ready()
        self.badge.setSizePolicy(self.badge.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Fixed)
        lay.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        return w

    def _badge_ready(self):
        self.badge.setStyleSheet('background:#1A2510;color:#5CE48A;border:1px solid #2A4020;border-radius:12px;padding:4px 14px;font-size:12px;font-weight:600;')
        self.badge.setText('●  Ready')

    def _badge_busy(self):
        self.badge.setStyleSheet('background:#1A1520;color:#F0A050;border:1px solid #40301A;border-radius:12px;padding:4px 14px;font-size:12px;font-weight:600;')
        self.badge.setText('●  Running...')

    def _check_session(self):
        if self.session_worker and self.session_worker.isRunning():
            return
        self.session_worker = SessionCheckWorker(self.out_dir)
        self.session_worker.status_ready.connect(self._on_session_status)
        self.session_worker.start()

    def _on_session_status(self, is_valid):
        self._session_valid = is_valid
        self._session_checked = True
        self._evaluate_banner()
        if is_valid:
            self.session_badge.setText('🟢  Session Active')
            self.session_badge.setStyleSheet('background:#102518;color:#5CE48A;border:1px solid #204028;border-radius:12px;padding:5px 14px;font-size:12px;font-weight:600;margin-right:8px;')
            self.session_badge.setToolTip('Moodle session is active and authenticated.')
        else:
            self.session_badge.setText('🔴  Session Expired (Click to Login)')
            self.session_badge.setStyleSheet('background:#2E151B;color:#E06070;border:1px solid #5C2530;border-radius:12px;padding:5px 14px;font-size:12px;font-weight:600;margin-right:8px;')
            self.session_badge.setToolTip('Session has expired. Click here to log in.')

    def _on_session_badge_clicked(self):
        self._run('--browser-login', f'--browser={self.browser_choice}')

    # -- Watch / heartbeat (Phase 4)
    def _write_heartbeat(self):
        hb = {
            "pid": os.getpid(),
            "mode": "gui",
            "interval_min": self.watch_interval_min,
            "beat": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            Path(DATA_DIR / "watch_heartbeat.json").write_text(
                json.dumps(hb, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass

    _WATCHED = ("notifications.json", ".deadlines.json", "last_sync_new.txt", "deadline_prefs.json")

    def _setup_watcher(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        self._watcher.fileChanged.connect(self._on_fs_changed)
        self._watcher.directoryChanged.connect(lambda _p: self._rewatch())
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.timeout.connect(self._apply_fs_changes)
        self._pending_fs = set()
        self._rewatch()

    def _rewatch(self):
        # os.replace() (used for atomic writes) makes Qt forget the file: re-register everything
        want = [str(DATA_DIR)] + [str(DATA_DIR / n) for n in self._WATCHED if (DATA_DIR / n).exists()]
        have = set(self._watcher.files()) | set(self._watcher.directories())
        missing = [w for w in want if w not in have]
        if missing:
            self._watcher.addPaths(missing)

    def _on_fs_changed(self, path):
        self._pending_fs.add(os.path.basename(path))
        self._rewatch()
        self._debounce.start(400)      # coalesce bursts of writes

    def _apply_fs_changes(self):
        names, self._pending_fs = self._pending_fs, set()
        try:
            if "notifications.json" in names:
                self._reload_inbox()
            if ".deadlines.json" in names or "deadline_prefs.json" in names:
                self._refresh_deadlines()
                self._refresh_dashboard()
                self._evaluate_banner()
            if "last_sync_new.txt" in names:
                self._refresh_last_sync()
        except Exception:
            pass

    def _on_watch_tick(self):
        if self.worker and self.worker.isRunning():
            return
        if self.watch_worker and self.watch_worker.isRunning():
            return
        self.watch_worker = WatchWorker(self.out_dir)
        self.watch_worker.line_ready.connect(self._on_line)
        self.watch_worker.notify_signal.connect(self._on_notify)
        self.watch_worker.progress_signal.connect(self._on_progress)
        self.watch_worker.finished_ok.connect(self._on_watch_done)
        self.watch_worker.start()

    def _on_watch_done(self, code):
        self._write_heartbeat()
        self._refresh_dashboard()
        self._refresh_deadlines()
        self._refresh_explorer()

    def _reload_inbox(self):
        """Refresh the inbox counter from notifications.json."""
        self._load_inbox()
        self._update_notification_badge()
        self._evaluate_banner()

    # -- Notification handling (Phase 5)
    def _on_notify(self, payload):
        """Handle an @@NOTIFY@@ payload from the engine: sound, in-app toast, inbox, banner."""
        if not payload:
            return
        self._play_sound(payload.get('severity', 'info'))
        if self.isVisible() and self.in_app_toast:
            self._show_in_app_toast(payload)
        self._load_inbox()
        self._update_notification_badge()
        self._evaluate_banner()

    def _load_inbox(self):
        try:
            data = _load_json(DATA_DIR / "notifications.json", {"items": []})
            self._notifications = data.get("items", []) if isinstance(data, dict) else []
        except Exception:
            self._notifications = []
        self._unread_count = sum(1 for n in self._notifications
                                 if not n.get('read') and not n.get('dismissed'))
        if hasattr(self, 'notifications_list') and self.notifications_list is not None:
            self._populate_notifications_list()

    def _update_notification_badge(self):
        count = self._unread_count
        # Tab badge
        label = '🔔  Notifications'
        if count:
            label += f' ({min(count, 9)}+)' if count > 9 else f' ({count})'
        try:
            self.sidebar.setBadge('notifications', count)
            self.notif_unread_lbl.setText(f'{count} unread')
        except Exception:
            pass
        # Tray tooltip
        try:
            self.tray.setToolTip(f'Moodle Sync — {count} unread')
        except Exception:
            pass

    def _play_sound(self, severity):
        if not getattr(self, 'windows_toast', True):
            return
        sound_mode = getattr(self, 'sound_mode', 'urgent_and_files')
        if sound_mode == 'off':
            return
        sev = severity or 'info'
        want = False
        if sound_mode == 'all':
            want = True
        elif sound_mode == 'urgent_only':
            want = sev == 'urgent'
        elif sound_mode == 'urgent_and_files':
            want = sev in ('urgent', 'warning', 'info')
        if not want:
            return
        if winsound is None:
            return
        try:
            if sev == 'urgent':
                winsound.MessageBeep(winsound.MB_ICONHAND)
            elif sev == 'warning':
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            else:
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass

    def _show_in_app_toast(self, payload):
        if not getattr(self, 'in_app_toast', True):
            return
        # Limit stack to three
        existing = [c for c in self.findChildren(InAppToast)]
        if len(existing) >= 3:
            try:
                existing[0].close()
            except Exception:
                pass
        toast = InAppToast(self, payload)
        toast.show()

    def _evaluate_banner(self):
        """Show the top alert banner based on priority: session > overdue > sub-24h."""
        now = datetime.datetime.now()
        banner = None
        # Check deadlines for overdue / sub-24h
        overdue = 0
        sub24 = None
        _ign3 = load_ignored()
        for k3, d in load_deadlines(DATA_DIR / ".deadlines.json").items():
            if not d.get('pending') or k3 in _ign3:
                continue
            hours = (parse_due(d.get('due')) - now).total_seconds() / 3600
            if hours <= 0:
                overdue += 1
            elif hours <= 24 and sub24 is None:
                sub24 = d
        # Session state
        try:
            session_valid = bool(getattr(self, '_session_valid', False))
        except Exception:
            session_valid = False
        if getattr(self, '_session_checked', False) and not session_valid:
            banner = ('session', 'Session expired. Sign in to keep syncing.',
                      'Login', self._on_session_badge_clicked, None)
        elif overdue:
            banner = ('overdue', f'{overdue} assignment(s) overdue.',
                      'Review', lambda: (self._go('notifications'),
                                         self._filter_notifications('deadline')), None)
        elif sub24:
            banner = ('sub24h', f"{sub24.get('name') or 'An assignment'} is due in {_fmt_hours((parse_due(sub24['due'])-now).total_seconds()/3600)}.",
                      'Open', lambda: self._open_assignment_url(sub24.get('url','')), None)
        if banner:
            kind, title, action_text, slot, notif_id = banner
            self.alert_banner.set_banner(kind, title, action_text, slot, notif_id)
        else:
            self.alert_banner.clear()

    def _open_notification_action(self, n):
        actions = n.get('actions', []) or []
        typ = n.get('type')
        if 'open_assignment' in actions and n.get('url'):
            self._open_assignment_url(n['url'])
            return
        if 'open_folder' in actions and n.get('path'):
            self._open_out()
            return
        if 'login' in actions:
            self._on_session_badge_clicked()
            return
        if 'open_log' in actions:
            self._go('log')
            return

    # -- changeEvent / closeEvent (tray residency, Phase 4)
    def changeEvent(self, event):
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            if self.minimize_to_tray:
                event.ignore()
                self.hide()
                if self.tray.isVisible():
                    self.tray.showMessage(APP_NAME, 'Moodle Sync is running in the system tray.',
                                          QSystemTrayIcon.MessageIcon.Information, 2000)
                return
        super().changeEvent(event)

    def closeEvent(self, ev):
        if self.minimize_to_tray and not self.isHidden():
            ev.ignore()
            self.hide()
            if self.tray.isVisible():
                self.tray.showMessage(APP_NAME, 'Moodle Sync is running in the system tray.',
                                      QSystemTrayIcon.MessageIcon.Information, 2000)
            return
        if self.worker and self.worker.isRunning():
            ans = QMessageBox.question(
                self, APP_NAME, 'A sync is still running. Stop it and quit?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                ev.ignore()
                return
        self._shutdown()
        super().closeEvent(ev)

    def _shutdown(self):
        """Clean quit: stop timers and child processes, drop heartbeat so the scheduler takes over."""
        if getattr(self, '_closing', False):
            return
        self._closing = True
        for name in ('_watch_timer', '_session_timer', '_heartbeat_timer', '_stimer'):
            try:
                getattr(self, name).stop()
            except Exception:
                pass
        for w in (self.worker, self.watch_worker):
            try:
                if w and w.isRunning():
                    w.stop()
            except Exception:
                pass
        for w in (self.worker, self.watch_worker, self.session_worker,
                  self.courses_worker, self._explorer_worker):
            try:
                if w and w.isRunning():
                    w.wait(4000)
            except Exception:
                pass
        try:
            hb_path = DATA_DIR / "watch_heartbeat.json"
            if hb_path.exists():
                hb_path.unlink()
        except Exception:
            pass
        try:
            self.settings.setValue('win_w', self.width())
            self.settings.setValue('win_h', self.height())
            self.settings.setValue('geometry', self.saveGeometry())
            self._save_settings()
        except Exception:
            pass

    def _quit_app(self):
        if self.worker and self.worker.isRunning():
            ans = QMessageBox.question(
                self, APP_NAME, 'A sync is still running. Stop it and quit?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)
            if ans != QMessageBox.StandardButton.Yes:
                return
        self._shutdown()
        QApplication.instance().quit()

    def _repair_duplicates(self):
        if self.worker and self.worker.isRunning():
            return
        ans = QMessageBox.question(
            self, APP_NAME,
            'Merge duplicate folders (e.g. "Lab 1_1" → "Lab 1") and repair file names like "file.pdf_1"?\n\n'
            'Identical copies are removed; different files are kept as "(copy)". Nothing is downloaded.',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ans == QMessageBox.StandardButton.Yes:
            self._run('--repair-duplicates')

    def _stop_sync(self):
        if self.worker and self.worker.isRunning():
            self._stop_requested = True
            self.worker.stop()
            self._set_status('Stopping sync...', False)

    # -- Dashboard Tab --
    def _mk_dashboard(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(16)

        # ---------- Actions (nav shortcuts removed; they live in the sidebar) ----------
        ag = QGroupBox('Actions')
        grid = QGridLayout(ag)
        grid.setSpacing(12)
        self._action_btns = []
        actions = [
            ('🔐  Login',                'btn_login',     lambda: self._run('--browser-login', f'--browser={self.browser_choice}')),
            ('🔄  Sync Now',              'btn_sync',      lambda: self._run_sync()),
            ('📅  Export Calendar (.ics)','btn_ics',       self._export_calendar),
            ('📂  Open Download Folder',  'btn_open',      self._open_out),
        ]
        for i, (lb, ob, fn) in enumerate(actions):
            b = QPushButton(lb)
            b.setObjectName(ob)
            b.setMinimumHeight(56)
            b.setToolTip({'btn_login': 'Open a browser to sign in to Moodle',
                          'btn_sync': 'Download new files and refresh deadlines (Ctrl+R / F5)',
                          'btn_ics': 'Export pending deadlines to a calendar file',
                          'btn_open': 'Open the download folder (Ctrl+O)'}.get(ob, ''))
            b.clicked.connect(fn)
            grid.addWidget(b, i // 4, i % 4)
            self._action_btns.append(b)
        self.btn_stop = QPushButton('⏹  Stop')
        self.btn_stop.setObjectName('btn_stop')
        self.btn_stop.setMinimumHeight(56)
        self.btn_stop.setToolTip('Cancel the running sync (Esc)')
        self.btn_stop.setStyleSheet('QPushButton{background:#3A2028;border:1px solid #5C2530;color:#FFB4BE;'
                                    'border-radius:8px;font-weight:700;}'
                                    'QPushButton:hover{background:#4A2630;border-color:#E06070;}')
        self.btn_stop.clicked.connect(self._stop_sync)
        self.btn_stop.hide()
        grid.addWidget(self.btn_stop, 0, 4)
        for c in range(5):
            grid.setColumnStretch(c, 1)
        lay.addWidget(ag)

        # ---------- Stat cards ----------
        sf = QFrame()
        sf.setObjectName('statStrip')
        sf.setStyleSheet('QFrame#statStrip{background:#13161F;border:1px solid #2A2D3E;border-radius:10px;}')
        sl = QHBoxLayout(sf)
        sl.setContentsMargins(20, 14, 20, 14)
        sl.setSpacing(12)
        self.s_new = StatCard('0', 'New Files', '#7C6BFF', '📄')
        self.s_updated = StatCard('0', 'Updated', '#5CE4CA', '🔄')
        self.s_pending = StatCard('0', 'Pending Tasks', '#F0A050', '⏰')
        self.s_last = StatCard('–', 'Last Sync', '#8B93AD', '🕒')
        for card in (self.s_new, self.s_updated, self.s_pending, self.s_last):
            sl.addWidget(card, 1)
        self.s_new.clicked.connect(lambda: self._on_navigate('files'))
        self.s_updated.clicked.connect(lambda: (self._on_navigate('notifications'),
                                                self._filter_notifications('files')))
        self.s_pending.clicked.connect(lambda: self._on_navigate('deadlines'))
        self.s_last.clicked.connect(lambda: self._on_navigate('log'))
        lay.addWidget(sf)

        # ---------- Recent Activity / Upcoming Deadlines splitter ----------
        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        act_card = QFrame()
        act_card.setObjectName('card')
        act_lay = QVBoxLayout(act_card)
        act_lay.setContentsMargins(14, 12, 14, 12)
        act_lay.setSpacing(8)
        at = QLabel('Recent Activity')
        at.setStyleSheet('font-weight:700;color:#E8EAF0;font-size:11pt;border:none;')
        act_lay.addWidget(at)
        self.act_list = QListWidget()
        self.act_list.setStyleSheet('QListWidget{background:#0D0F1A;border:none;border-radius:6px;outline:none;}'
                                    'QListWidget::item{padding:8px 10px;border-radius:6px;}'
                                    'QListWidget::item:selected{background:#2E3360;color:#FFF;}')
        act_lay.addWidget(self.act_list, 1)
        splitter.addWidget(act_card)

        up_card = QFrame()
        up_card.setObjectName('card')
        up_lay = QVBoxLayout(up_card)
        up_lay.setContentsMargins(14, 12, 14, 12)
        up_lay.setSpacing(8)
        ut = QLabel('Upcoming Deadlines')
        ut.setStyleSheet('font-weight:700;color:#E8EAF0;font-size:11pt;border:none;')
        up_lay.addWidget(ut)
        self.up_list = QListWidget()
        self.up_list.setStyleSheet('QListWidget{background:#0D0F1A;border:none;border-radius:6px;outline:none;}'
                                   'QListWidget::item{padding:8px 10px;border-radius:6px;}'
                                   'QListWidget::item:selected{background:#2E3360;color:#FFF;}')
        self.up_list.itemDoubleClicked.connect(self._on_upcoming_double_clicked)
        up_lay.addWidget(self.up_list, 1)
        all_lnk = QPushButton('All deadlines →')
        all_lnk.setCursor(Qt.CursorShape.PointingHandCursor)
        all_lnk.setStyleSheet('QPushButton{background:transparent;border:none;color:#7C6BFF;text-align:left;padding:4px;font-size:9.5pt;}'
                              'QPushButton:hover{color:#9C8FFF;}')
        all_lnk.clicked.connect(lambda: self._on_navigate('deadlines'))
        up_lay.addWidget(all_lnk)
        splitter.addWidget(up_card)

        lay.addWidget(splitter, 1)
        return w

    # -- Courses Tab --
    def _mk_courses(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        row = QHBoxLayout()
        lbl = QLabel('Select courses to synchronize:')
        lbl.setStyleSheet('color:#C0C8E0;font-weight:600;font-size:13px;')
        row.addWidget(lbl)
        self.course_search = QLineEdit()
        self.course_search.setPlaceholderText('🔍  Search courses')
        self.course_search.textChanged.connect(self._filter_courses)
        row.addWidget(self.course_search)
        row.addStretch()

        b_all = QPushButton('Select All')
        b_all.clicked.connect(lambda: self._set_all_courses_checked(True))
        b_none = QPushButton('Clear')
        b_none.clicked.connect(lambda: self._set_all_courses_checked(False))
        b_ref = QPushButton('🔄  Refresh Courses')
        b_ref.clicked.connect(self._refresh_courses)
        for b in (b_all, b_none, b_ref):
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 36)

        row.addWidget(b_all)
        row.addWidget(b_none)
        row.addWidget(b_ref)
        lay.addLayout(row)

        self.course_tree = QTreeWidget()
        self.course_tree.setColumnCount(3)
        self.course_tree.setHeaderLabels(['Sync', 'Course ID', 'Course Name'])
        self.course_tree.setAlternatingRowColors(True)
        self.course_tree.setRootIsDecorated(False)
        self.course_tree.setColumnWidth(0, 70)
        self.course_tree.setColumnWidth(1, 100)
        self.course_tree.itemChanged.connect(self._on_course_item_changed)
        lay.addWidget(self.course_tree, 1)

        self.course_status_lbl = QLabel('Loading courses...')
        self.course_status_lbl.setStyleSheet('color:#5A6080;font-size:11px;')
        lay.addWidget(self.course_status_lbl)
        return w

    def _refresh_courses(self):
        self.course_status_lbl.setText('Fetching courses from Moodle...')
        if self.courses_worker and self.courses_worker.isRunning():
            return
        self.courses_worker = CoursesFetchWorker(self.out_dir)
        self.courses_worker.courses_ready.connect(self._on_courses_loaded)
        self.courses_worker.start()

    def _on_courses_loaded(self, courses):
        self.course_tree.blockSignals(True)
        self.course_tree.clear()
        selected_set = set(self.selected_courses.split(',')) if self.selected_courses else None

        for c in courses:
            cid = str(c.get('id', ''))
            nm = c.get('name', f'Course {cid}')
            item = QTreeWidgetItem(['', cid, nm])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            is_checked = (cid in selected_set) if selected_set is not None else True
            item.setCheckState(0, Qt.CheckState.Checked if is_checked else Qt.CheckState.Unchecked)
            self.course_tree.addTopLevelItem(item)

        self.course_tree.blockSignals(False)
        count = len(courses)
        self.course_status_lbl.setText(f'Total courses: {count}')
        if count == 0:
            self.course_status_lbl.setText('Could not fetch courses. Make sure you are logged in.')

    def _set_all_courses_checked(self, checked):
        self.course_tree.blockSignals(True)
        st = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.course_tree.topLevelItemCount()):
            self.course_tree.topLevelItem(i).setCheckState(0, st)
        self.course_tree.blockSignals(False)
        self._on_course_item_changed(None, 0)

    def _on_course_item_changed(self, _, __):
        sel = []
        for i in range(self.course_tree.topLevelItemCount()):
            item = self.course_tree.topLevelItem(i)
            if item.checkState(0) == Qt.CheckState.Checked:
                sel.append(item.text(1))
        if len(sel) == self.course_tree.topLevelItemCount():
            self.selected_courses = ''
        else:
            self.selected_courses = ','.join(sel) or 'none'
        self._save_settings()

    def _filter_courses(self, text):
        q = text.strip().lower()
        for i in range(self.course_tree.topLevelItemCount()):
            item = self.course_tree.topLevelItem(i)
            hay = f'{item.text(1)} {item.text(2)}'.lower()
            item.setHidden(q not in hay)

    # -- Files Explorer Tab --
    def _mk_explorer(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        row = QHBoxLayout()
        self.file_search = QLineEdit()
        self.file_search.setPlaceholderText('🔍  Search downloaded files...')
        self.file_search.textChanged.connect(self._filter_explorer)
        row.addWidget(self.file_search, 1)

        self.type_chips = {}
        for chip_label, chip_exts in [('All', []), ('PDF', ['.pdf']),
                                      ('Video', ['.mp4', '.mkv', '.webm', '.avi', '.mov']),
                                      ('Archives', ['.zip', '.rar', '.7z', '.tar', '.gz']),
                                      ('Docs', ['.doc', '.docx', '.ppt', '.pptx', '.xls', '.xlsx', '.txt', '.md', '.html', '.htm'])]:
            b = QPushButton(chip_label)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #2A2D3E;border-radius:6px;color:#C8CEEA;padding:4px 10px;font-size:9.5pt;}'
                            'QPushButton:checked{background:#7C6BFF;color:#FFF;border-color:#7C6BFF;}'
                            'QPushButton:hover:!checked{border-color:#7C6BFF;color:#FFF;}')
            b.clicked.connect(lambda checked, e=chip_exts: self._filter_explorer_type(e))
            self.type_chips[tuple(chip_exts)] = b
            row.addWidget(b)
        self.type_chips[()].setChecked(True)

        b_open = QPushButton('📂  Open in Explorer')
        b_open.clicked.connect(self._open_out)
        b_ref = QPushButton('🔄  Refresh')
        b_ref.clicked.connect(self._refresh_explorer)
        row.addWidget(b_open)
        row.addWidget(b_ref)
        lay.addLayout(row)

        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)

        self.file_tree = QTreeWidget()
        self.file_tree.setColumnCount(3)
        self.file_tree.setHeaderLabels(['Name', 'Size', 'Modified'])
        self.file_tree.setAlternatingRowColors(True)
        self.file_tree.setColumnWidth(0, 340)
        self.file_tree.setColumnWidth(1, 120)
        self.file_tree.setColumnWidth(2, 140)
        self.file_tree.setRootIsDecorated(False)
        self.file_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.file_tree.customContextMenuRequested.connect(self._on_explorer_context_menu)
        self.file_tree.itemSelectionChanged.connect(self._on_explorer_selection_changed)
        self.file_tree.itemDoubleClicked.connect(self._on_file_double_clicked)
        splitter.addWidget(self.file_tree)

        self.details_pane = FileDetailsPane()
        self.details_pane.deleted.connect(self._refresh_explorer)
        splitter.addWidget(self.details_pane)
        lay.addWidget(splitter, 1)

        self.file_count_lbl = QLabel('')
        self.file_count_lbl.setStyleSheet('color:#8B93AD;font-size:9.5pt;')
        lay.addWidget(self.file_count_lbl)
        return w

    def _refresh_explorer(self):
        if self._explorer_worker and self._explorer_worker.isRunning():
            return
        self.file_tree.clear()
        self.details_pane.set_entry({'path': '', 'is_dir': False, 'name': ''})
        p = Path(self.out_dir)
        if not p.exists():
            self.file_count_lbl.setText('Download folder does not exist yet.')
            return
        self._explorer_root = os.path.normpath(str(p))
        self._explorer_worker = ExplorerWorker(self._explorer_root)
        self._explorer_worker.entries_ready.connect(self._on_explorer_finished)
        self._explorer_worker.start()

    def _on_explorer_finished(self, entries):
        self.file_tree.clear()
        root_item = QTreeWidgetItem(['📂  Moodle_Downloads', '', ''])
        root_item.setData(0, Qt.ItemDataRole.UserRole, self.out_dir)
        self.file_tree.addTopLevelItem(root_item)

        root = getattr(self, '_explorer_root', os.path.normpath(self.out_dir))
        root_item.setText(0, '📂  ' + (os.path.basename(root) or root))
        by_parent = {}
        for e in entries:
            by_parent.setdefault(os.path.normpath(os.path.dirname(e['path'])), []).append(e)

        def add_children(parent_path, parent_item):
            kids = sorted(by_parent.get(parent_path, []), key=lambda x: (not x['is_dir'], x['name'].lower()))
            for e in kids:
                name = e['name']
                if e['is_dir']:
                    item = QTreeWidgetItem([f'📁  {name}', self._folder_size_label(e), self._mtime_label(e)])
                else:
                    item = QTreeWidgetItem([f'📄  {name}', _format_size(e['size_bytes']), self._mtime_label(e)])
                    total_files_nonlocal[0] += 1
                    total_size_nonlocal[0] += e['size_bytes']
                item.setData(0, Qt.ItemDataRole.UserRole, e['path'])
                item.setData(0, Qt.ItemDataRole.UserRole + 1, bool(e['is_dir']))
                parent_item.addChild(item)
                if e['is_dir']:
                    add_children(e['path'], item)

        total_files_nonlocal = [0]
        total_size_nonlocal = [0]
        add_children(root, root_item)
        root_item.setExpanded(True)

        self.file_count_lbl.setText(f'Total downloaded: {total_files_nonlocal[0]} files ({_format_size(total_size_nonlocal[0])})')
        self._filter_explorer(self.file_search.text())
        self._apply_explorer_type_filter(getattr(self, '_type_filter', []))

    def _folder_size_label(self, e):
        sz = e.get('size_bytes', 0)
        return _format_size(sz) if sz else '—'

    def _mtime_label(self, e):
        mt = e.get('mtime_epoch', 0)
        return datetime.datetime.fromtimestamp(mt).strftime('%Y-%m-%d %H:%M') if mt else ''

    def _on_explorer_selection_changed(self):
        items = self.file_tree.selectedItems()
        if items:
            path = items[0].data(0, Qt.ItemDataRole.UserRole)
            is_dir = bool(items[0].data(0, Qt.ItemDataRole.UserRole + 1))
            self.details_pane.set_entry({'path': path, 'is_dir': is_dir, 'name': os.path.basename(path)})
        else:
            self.details_pane.set_entry({'path': '', 'is_dir': False})

    def _on_explorer_context_menu(self, pos):
        item = self.file_tree.itemAt(pos)
        if not item:
            return
        path = item.data(0, Qt.ItemDataRole.UserRole)
        is_dir = bool(item.data(0, Qt.ItemDataRole.UserRole + 1))
        menu = QMenu(self)
        a_open = menu.addAction('Open')
        a_reveal = menu.addAction('Reveal in Explorer')
        a_copy = menu.addAction('Copy path')
        a_del = menu.addAction('Delete')
        a_del.setStyleSheet('color:#E06070;')
        action = menu.exec(self.file_tree.mapToGlobal(pos))
        if action == a_open:
            self._open_explorer_path(path, is_dir)
        elif action == a_reveal:
            self._reveal_explorer_path(path, is_dir)
        elif action == a_copy:
            self.file_tree.setFocus()
            QApplication.clipboard().setText(path)
        elif action == a_del:
            self._delete_explorer_path(path, is_dir, item)

    def _open_explorer_path(self, path, is_dir):
        if path and os.path.exists(path):
            try:
                open_path(path)
            except Exception as e:
                QMessageBox.warning(self, APP_NAME, f'Could not open:\n{e}')

    def _reveal_explorer_path(self, path, is_dir):
        if not path:
            return
        try:
            reveal_path(path, is_dir)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f'Could not reveal:\n{e}')

    def _delete_explorer_path(self, path, is_dir, item):
        name = os.path.basename(path)
        ans = QMessageBox.question(self, APP_NAME,
                                   f'Move "{name}" to the Recycle Bin?',
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ans != QMessageBox.StandardButton.Yes:
            return
        if self._recycle_delete(path):
            self._refresh_explorer()
        else:
            QMessageBox.warning(self, APP_NAME, 'Could not delete the file.')

    def _recycle_delete(self, path):
        return recycle_delete(path, int(self.winId()) if os.name == 'nt' else 0)

    def _filter_explorer(self, query):
        q = query.strip().lower()
        def _match(item):
            matched = q in item.text(0).lower()
            child_matched = False
            for i in range(item.childCount()):
                if _match(item.child(i)):
                    child_matched = True
            visible = matched or child_matched or not q
            item.setHidden(not visible)
            if q and child_matched:
                item.setExpanded(True)
            return visible

        for i in range(self.file_tree.topLevelItemCount()):
            _match(self.file_tree.topLevelItem(i))

    def _filter_explorer_type(self, exts):
        self._type_filter = list(exts)
        for chip_exts, btn in self.type_chips.items():
            btn.setChecked(tuple(chip_exts) == tuple(exts))
        self._apply_explorer_type_filter(list(exts))

    def _apply_explorer_type_filter(self, exts):
        if not exts:
            for i in range(self.file_tree.topLevelItemCount()):
                self.file_tree.topLevelItem(i).setHidden(False)
            return
        ext_set = set(exts)

        def _matches(item):
            # file matches if its extension is in the set
            path = item.data(0, Qt.ItemDataRole.UserRole) or ''
            if not item.data(0, Qt.ItemDataRole.UserRole + 1):
                return os.path.splitext(path)[1].lower() in ext_set
            # directory visible if any descendant file matches
            for i in range(item.childCount()):
                if _matches(item.child(i)):
                    return True
            return False

        for i in range(self.file_tree.topLevelItemCount()):
            item = self.file_tree.topLevelItem(i)
            item.setHidden(not _matches(item))
            if not item.isHidden():
                item.setExpanded(True)

    def _on_file_double_clicked(self, item, _):
        path_str = item.data(0, Qt.ItemDataRole.UserRole)
        if path_str and os.path.exists(path_str):
            try:
                open_path(path_str)
            except Exception as e:
                QMessageBox.warning(self, APP_NAME, f'Could not open:\n{e}')

    # -- Deadlines Tab --
    def _mk_deadlines(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        row = QHBoxLayout()

        rb = QPushButton('🔄  Refresh')
        rb.clicked.connect(self._refresh_deadlines)

        b_ics = QPushButton('📅  Export Calendar (.ics)')
        b_ics.clicked.connect(self._export_calendar)

        b_browse = QPushButton('🌐  Open Assignment in Browser')
        b_browse.clicked.connect(self._open_selected_assignment)

        self.btn_req = QPushButton('🚫  Not required from me')
        self.btn_req.setToolTip('Mark the selected assignment(s) as not required of you (e.g. submitted by your group '
                                'or optional). They are excluded from reminders, counters and the calendar.')
        self.btn_req.clicked.connect(self._toggle_required)
        self.btn_req.setEnabled(False)

        row.addWidget(rb)
        row.addWidget(b_ics)
        row.addWidget(b_browse)
        row.addWidget(self.btn_req)
        row.addStretch()
        lay.addLayout(row)

        # ---------- Filter bar ----------
        fl = QHBoxLayout()
        self.dl_search = QLineEdit()
        self.dl_search.setPlaceholderText('🔍  Search course or assignment...')
        self.dl_search.textChanged.connect(self._filter_deadlines)
        fl.addWidget(self.dl_search, 1)
        self.dl_chips = {}
        for chip_label, chip_filter in [('All', 'all'), ('Pending', 'pending'), ('Overdue', 'overdue'), ('Done', 'done'), ('Not required', 'skipped')]:
            b = QPushButton(chip_label)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #2A2D3E;border-radius:6px;color:#C8CEEA;padding:4px 10px;font-size:9.5pt;}'
                            'QPushButton:checked{background:#7C6BFF;color:#FFF;border-color:#7C6BFF;}'
                            'QPushButton:hover:!checked{border-color:#7C6BFF;color:#FFF;}')
            b.clicked.connect(lambda checked, f=chip_filter: self._filter_deadlines_chip(f))
            self.dl_chips[chip_filter] = b
            fl.addWidget(b)
        self.dl_chips['all'].setChecked(True)
        self.dl_course = QComboBox()
        self.dl_course.addItem('All courses')
        self.dl_course.currentIndexChanged.connect(self._filter_deadlines_course)
        fl.addWidget(QLabel('Course:'))
        fl.addWidget(self.dl_course)
        lay.addLayout(fl)

        self.dl_tree = QTreeWidget()
        self.dl_tree.setColumnCount(5)
        self.dl_tree.setHeaderLabels(['Course', 'Assignment', 'Deadline', 'Remaining', 'Status'])
        self.dl_tree.setAlternatingRowColors(True)
        self.dl_tree.setSortingEnabled(True)
        self.dl_tree.setRootIsDecorated(False)
        self.dl_tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.dl_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.dl_tree.customContextMenuRequested.connect(self._on_deadline_context_menu)
        self.dl_tree.itemSelectionChanged.connect(self._update_req_button)
        self.dl_tree.setColumnWidth(0, 200)
        self.dl_tree.setColumnWidth(1, 240)
        self.dl_tree.setColumnWidth(2, 160)
        self.dl_tree.setColumnWidth(3, 100)
        self.dl_tree.setItemDelegateForColumn(4, PillDelegate(self.dl_tree))
        self.dl_tree.itemDoubleClicked.connect(lambda item, _: self._open_assignment_url(item.data(1, Qt.ItemDataRole.UserRole)))
        lay.addWidget(self.dl_tree, 1)

        self.dl_count = QLabel('')
        self.dl_count.setStyleSheet('color:#8B93AD;font-size:9.5pt;')
        lay.addWidget(self.dl_count)
        self._populate_deadline_courses()
        return w

    def _selected_deadlines(self):
        out = {}
        for it in self.dl_tree.selectedItems():
            k = it.data(0, Qt.ItemDataRole.UserRole + 1)
            if k:
                out[k] = {'name': it.text(1), 'course': it.text(0), 'status': it.text(4)}
        return out

    def _update_req_button(self):
        if not hasattr(self, 'btn_req'):
            return
        sel = self._selected_deadlines()
        self.btn_req.setEnabled(bool(sel))
        all_skipped = bool(sel) and all(v['status'] == 'Not required' for v in sel.values())
        self.btn_req.setText('✅  Mark as required' if all_skipped else '🚫  Not required from me')

    def _toggle_required(self):
        sel = self._selected_deadlines()
        if not sel:
            return
        make_not_required = not all(v['status'] == 'Not required' for v in sel.values())
        set_not_required(sel, make_not_required)
        if make_not_required:
            self._dismiss_deadline_notifications(list(sel))
        self._after_required_change()
        n = len(sel)
        self._set_status(f"{n} assignment{'s' if n > 1 else ''} marked "
                         f"{'as not required' if make_not_required else 'as required'}")

    def _after_required_change(self):
        self._refresh_deadlines()
        self._refresh_dashboard()
        self._evaluate_banner()

    def _dismiss_deadline_notifications(self, keys):
        """Hide inbox reminders belonging to assignments that are no longer required."""
        try:
            path = DATA_DIR / 'notifications.json'
            data = _load_json(path, {'items': []})
            changed = False
            for n in data.get('items', []):
                dk = str(n.get('dedupe_key') or '')
                if any(f':{k}:' in dk for k in keys) and not n.get('dismissed'):
                    n['dismissed'] = True
                    changed = True
            if changed:
                _save_json(path, data)
                self._load_inbox()
                self._update_notification_badge()
        except Exception:
            pass

    def _on_deadline_context_menu(self, pos):
        item = self.dl_tree.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.dl_tree.clearSelection()
            item.setSelected(True)
        sel = self._selected_deadlines()
        all_skipped = all(v['status'] == 'Not required' for v in sel.values())
        menu = QMenu(self)
        a_open = menu.addAction('🌐  Open in browser')
        a_req = menu.addAction('✅  Mark as required' if all_skipped else '🚫  Not required from me')
        act = menu.exec(self.dl_tree.viewport().mapToGlobal(pos))
        if act is a_open:
            self._open_assignment_url(item.data(1, Qt.ItemDataRole.UserRole))
        elif act is a_req:
            self._toggle_required()

    def _open_selected_assignment(self):
        item = self.dl_tree.currentItem()
        if item:
            url = item.data(1, Qt.ItemDataRole.UserRole)
            self._open_assignment_url(url)

    def _open_assignment_url(self, url):
        if url:
            webbrowser.open(url)
        else:
            QMessageBox.information(self, APP_NAME, 'No URL found for this assignment.')

    def _export_calendar(self):
        cal_path = get_data_dir(self.out_dir) / 'moodle_deadlines.ics'
        try:
            cal_path.unlink()
        except OSError:
            pass
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            res = subprocess.run(
                [*engine_cmd(), '--out', self.out_dir, f'--export-ics={cal_path}'],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30,
                creationflags=NO_WINDOW if os.name == 'nt' else 0)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, f'Export failed:\n{e}')
            return
        QApplication.restoreOverrideCursor()
        if res.returncode == 0 and cal_path.exists():
            ans = QMessageBox.question(
                self, 'Calendar Exported',
                f'Deadlines exported to:\n{cal_path}\n\nOpen it in your default Calendar app now?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if ans == QMessageBox.StandardButton.Yes:
                try:
                    open_path(cal_path)
                except Exception as e:
                    QMessageBox.warning(self, APP_NAME, f'Could not open:\n{e}')
        else:
            QMessageBox.warning(self, APP_NAME, f'Export failed:\n{(res.stdout or res.stderr or "").strip()[-600:]}')

    # -- Notifications Tab (Phase 5)
    def _mk_notifications(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        # Title row
        title_row = QHBoxLayout()
        self.notif_title_lbl = QLabel('Notifications')
        self.notif_title_lbl.setStyleSheet('font-size:16px;font-weight:800;color:#E8EAF0;')
        title_row.addWidget(self.notif_title_lbl)
        self.notif_unread_lbl = QLabel('0 unread')
        self.notif_unread_lbl.setStyleSheet('color:#F0A050;font-weight:700;')
        title_row.addWidget(self.notif_unread_lbl)
        title_row.addStretch()
        b_mark_all = QPushButton('Mark all read')
        b_mark_all.setCursor(Qt.CursorShape.PointingHandCursor)
        b_mark_all.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #3A3F5C;color:#C8CEEA;border-radius:6px;padding:4px 12px;font-size:11px;}'
                                 'QPushButton:hover{border-color:#7C6BFF;color:#FFF;}')
        b_mark_all.clicked.connect(self._mark_all_read)
        title_row.addWidget(b_mark_all)
        lay.addLayout(title_row)

        # Filter chips
        chip_row = QHBoxLayout()
        self.notif_chips = {}
        for chip_label, chip_filter in [('All', 'all'), ('Unread', 'unread'),
                                        ('Deadlines', 'deadline'), ('Files', 'files'), ('Health', 'health')]:
            b = QPushButton(chip_label)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #2A2D3E;border-radius:6px;color:#C8CEEA;padding:6px 12px;font-size:11px;}'
                            'QPushButton:checked{background:#7C6BFF;color:#FFF;border-color:#7C6BFF;}'
                            'QPushButton:hover:!checked{border-color:#7C6BFF;color:#FFF;}')
            b.clicked.connect(lambda checked, f=chip_filter: self._filter_notifications(f))
            self.notif_chips[chip_filter] = b
            chip_row.addWidget(b)
        self.notif_chips['all'].setChecked(True)
        lay.addLayout(chip_row)

        # Search
        self.notif_search = QLineEdit()
        self.notif_search.setPlaceholderText('🔍  Search title, body, course...')
        self.notif_search.textChanged.connect(self._filter_notifications_search)
        lay.addWidget(self.notif_search)

        # List
        self.notifications_list = QListWidget()
        self.notifications_list.setAlternatingRowColors(True)
        self.notifications_list.setStyleSheet('QListWidget{background:#0D0F1A;alternate-background-color:#11141F;border:1px solid #2A2D3E;border-radius:8px;outline:none;}'
                                              'QListWidget::item{padding:10px 12px;border-bottom:1px solid #1A1D27;}'
                                              'QListWidget::item:selected{background:#2E3360;color:#FFF;}')
        self.notifications_list.itemDoubleClicked.connect(self._on_notification_double_clicked)
        lay.addWidget(self.notifications_list, 1)

        # Empty state
        self.notif_empty = QLabel('No notifications yet. Checks run every %d min.' % self.watch_interval_min)
        self.notif_empty.setStyleSheet('color:#8B93AD;font-size:12px;')
        self.notif_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.notif_empty.hide()
        lay.addWidget(self.notif_empty)

        self._populate_notifications_list()
        return w

    def _populate_notifications_list(self):
        self.notifications_list.clear()
        items = self._notifications
        # apply current filter
        f = getattr(self, '_notif_filter', 'all')
        s = self.notif_search.text().strip().lower()
        shown = 0
        for n in items:
            typ = n.get('type', '')
            if f == 'unread' and (n.get('read') or n.get('dismissed')):
                continue
            if f != 'all' and f != 'unread' and typ != f:
                continue
            if s:
                hay = f"{n.get('title','')} {n.get('body','')} {n.get('course','')}".lower()
                if s not in hay:
                    continue
            item = self._make_notification_row(n)
            shown += 1
        self.notif_empty.setVisible(shown == 0)
        self.notifications_list.setVisible(shown > 0)

    def _make_notification_row(self, n):
        from PyQt6.QtWidgets import QWidget as _QWidget, QHBoxLayout as _QHBoxLayout, QVBoxLayout as _QVBoxLayout
        sev = n.get('severity', 'info')
        dot_color = '#E06070' if sev == 'urgent' else '#F0A050' if sev == 'warning' else '#5CE4CA'
        w = _QWidget()
        w.setObjectName('notifRow')
        w.setAutoFillBackground(False)
        w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        w.setStyleSheet('QWidget#notifRow{background:transparent;}')
        lay = _QHBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(10)
        w.setMinimumHeight(64)
        dot = QLabel('●')
        dot.setStyleSheet(f'color:{dot_color}; font-size:14px; font-weight:bold;')
        dot.setFixedWidth(18)
        lay.addWidget(dot)
        col = _QVBoxLayout()
        col.setSpacing(2)
        title = QLabel(str(n.get('title') or 'Moodle Sync'))
        title.setStyleSheet(f'font-weight:{"700" if not n.get("read") else "600"}; color:#E8EAF0; font-size:13px;')
        title.setWordWrap(True)
        title.setMinimumHeight(20)
        auto_dir(title)
        title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
        col.addWidget(title)
        created = n.get('created', '')
        try:
            dt = datetime.datetime.fromisoformat(created)
            rel = self._relative_time(dt)
        except Exception:
            rel = created
        sub = QLabel(f'{rel}  ·  {n.get("course") or "Moodle"}')
        sub.setStyleSheet('color:#A8B0C4; font-size:11px;')
        sub.setMinimumHeight(16)
        auto_dir(sub)
        sub.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        col.addWidget(sub)
        lay.addLayout(col, 1)
        # quick actions
        actions = n.get('actions', []) or []
        btn_open = QPushButton()
        if n.get('type') == 'deadline':
            btn_open.setText('Open assignment')
        elif n.get('type') == 'files':
            btn_open.setText('Open folder')
        elif n.get('type') == 'health':
            btn_open.setText('Login' if n.get('dedupe_key') == 'session_fail' else 'Open log')
        else:
            btn_open.setText('Open')
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.setFixedSize(128, 30)
        btn_open.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #3A3F5C;color:#C8CEEA;border-radius:6px;padding:4px 8px;font-size:10px;}'
                               'QPushButton:hover{border-color:#7C6BFF;color:#FFF;}')
        btn_open.clicked.connect(lambda _=False, nn=n: self._open_notification_action(nn))
        lay.addWidget(btn_open)
        btn_read = QPushButton('Read' if not n.get('read') else 'Unread')
        btn_read.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_read.setFixedSize(64, 30)
        btn_read.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #3A3F5C;color:#7C6BFF;border-radius:6px;padding:4px 6px;font-size:10px;}'
                               'QPushButton:hover{border-color:#7C6BFF;color:#FFF;}')
        btn_read.clicked.connect(lambda _=False, nn=n: self._toggle_read(nn))
        lay.addWidget(btn_read)
        item = QListWidgetItem()
        item.setSizeHint(QSize(0, max(w.sizeHint().height(), 64) + 6))
        item.setData(Qt.ItemDataRole.UserRole, n.get('id'))
        self.notifications_list.addItem(item)
        self.notifications_list.setItemWidget(item, w)
        return item

    def _relative_time(self, dt):
        delta = datetime.datetime.now() - dt
        sec = int(delta.total_seconds())
        if sec < 60:
            return 'Just now'
        if sec < 3600:
            return f"{sec // 60} min ago"
        if sec < 86400:
            return f"{sec // 3600} h ago"
        return f"{sec // 86400} d ago"

    def _filter_notifications(self, f):
        self._notif_filter = f
        for label, b in self.notif_chips.items():
            b.setChecked(label == f)
        self._populate_notifications_list()

    def _filter_notifications_search(self, text):
        self._populate_notifications_list()

    def _on_notification_double_clicked(self, item):
        nid = item.data(Qt.ItemDataRole.UserRole)
        self._mark_notification_read(nid)
        n = next((x for x in self._notifications if x.get('id') == nid), None)
        if n:
            self._open_notification_action(n)

    def _mark_notification_read(self, nid):
        try:
            data = _load_json(DATA_DIR / "notifications.json", {"items": []})
            for it in data.get('items', []):
                if it.get('id') == nid:
                    it['read'] = True
                    break
            _save_json(DATA_DIR / "notifications.json", data)
        except Exception:
            pass
        self._load_inbox()
        self._update_notification_badge()

    def _toggle_read(self, n):
        nid = n.get('id')
        try:
            data = _load_json(DATA_DIR / "notifications.json", {"items": []})
            for it in data.get('items', []):
                if it.get('id') == nid:
                    it['read'] = not it.get('read', False)
                    break
            _save_json(DATA_DIR / "notifications.json", data)
        except Exception:
            pass
        self._load_inbox()
        self._update_notification_badge()

    def _dismiss_notification(self, n):
        nid = n.get('id')
        try:
            data = _load_json(DATA_DIR / "notifications.json", {"items": []})
            for it in data.get('items', []):
                if it.get('id') == nid:
                    it['dismissed'] = True
                    break
            _save_json(DATA_DIR / "notifications.json", data)
        except Exception:
            pass
        self._load_inbox()
        self._update_notification_badge()
        self._evaluate_banner()

    def _mark_all_read(self):
        try:
            data = _load_json(DATA_DIR / "notifications.json", {"items": []})
            for it in data.get('items', []):
                it['read'] = True
            _save_json(DATA_DIR / "notifications.json", data)
        except Exception:
            pass
        self._load_inbox()
        self._update_notification_badge()

    # -- Log Tab --
    def _mk_log(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)
        row = QHBoxLayout()
        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText('🔍  Search log...')
        self.log_search.textChanged.connect(self._filter_log_search)
        row.addWidget(self.log_search, 1)
        self.log_chips = {}
        for lvl in ('All', 'Info', 'Warning', 'Error'):
            b = QPushButton(lvl)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #2A2D3E;border-radius:6px;color:#C8CEEA;padding:4px 10px;font-size:9pt;}'
                            'QPushButton:checked{background:#7C6BFF;color:#FFF;border-color:#7C6BFF;}'
                            'QPushButton:hover:!checked{border-color:#7C6BFF;color:#FFF;}')
            b.clicked.connect(lambda checked, l=lvl: self._filter_log_level(l))
            self.log_chips[lvl] = b
            row.addWidget(b)
        self.log_chips['All'].setChecked(True)
        row.addStretch()
        b_clear = QPushButton('🗑  Clear view')
        b_clear.clicked.connect(self._clear_log)
        b_hist = QPushButton('📜  Load history')
        b_hist.clicked.connect(self._load_log_history)
        b_open = QPushButton('📂  Open log file')
        b_open.clicked.connect(self._open_log_file)
        b_export = QPushButton('📤  Export')
        b_export.clicked.connect(self._export_log)
        for b in (b_clear, b_hist, b_open, b_export):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setMinimumHeight(30)
            b.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #3A3F5C;color:#C8CEEA;border-radius:6px;padding:4px 10px;font-size:9pt;}'
                            'QPushButton:hover{border-color:#7C6BFF;color:#FFF;}')
            row.addWidget(b)
        self.wrap_chk = QCheckBox('Word Wrap')
        self.wrap_chk.setChecked(True)
        self.wrap_chk.stateChanged.connect(self._toggle_wrap)
        row.addWidget(self.wrap_chk)
        lay.addLayout(row)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.log_view.setPlaceholderText('Operation output will appear here...')
        lay.addWidget(self.log_view, 1)
        return w

    def _format_log_line(self, ts, level, text):
        lcolor = {'ERROR': '#E06070', 'Warning': '#F0A050', 'Error': '#E06070', 'Info': '#A8C8A0'}.get(level, '#A8C8A0')
        esc = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        return f'<span style="color:#8B93AD">{ts}</span> <span style="color:{lcolor};font-weight:700;">[{level}]</span> <span style="color:#E8EAF0">{esc}</span>'

    def _classify_line(self, line):
        low = line.lower()
        m = re.search(r'فشل\s*:\s*(\d+)', line)          # summary line: "فشل: 0" is NOT an error
        if m:
            return 'Error' if int(m.group(1)) > 0 else 'Info'
        if line.startswith('[i]') and 'هجرب' in line:      # recoverable fallback
            return 'Warning'
        if line.startswith('[!]') or 'فشل' in low or 'error code' in low or 'traceback' in low:
            return 'Error'
        if line.startswith('   !') or line.startswith('   ~'):
            return 'Warning'
        return 'Info'

    def _rebuild_log(self):
        self.log_view.clear()
        q = getattr(self, '_log_search', '').strip().lower()
        lvl = getattr(self, '_log_level', 'All')
        for ts, level, text in self._log_model:
            if lvl != 'All' and level != lvl:
                continue
            if q and q not in f'{ts} {level} {text}'.lower():
                continue
            self.log_view.append(self._format_log_line(ts, level, text))
        self.log_view.moveCursor(QTextCursor.MoveOperation.End)

    def _log_visible(self, ts, level, text):
        if getattr(self, '_log_level', 'All') != 'All' and level != self._log_level:
            return False
        q = getattr(self, '_log_search', '').strip().lower()
        return not q or q in f'{ts} {level} {text}'.lower()

    def _append_log(self, ts, level, text, rebuild=True):
        self._log_model.append((ts, level, text))
        if len(self._log_model) > 5000:
            self._log_model = self._log_model[-5000:]
            if rebuild:
                self._rebuild_log()
                return
        if rebuild and self._log_visible(ts, level, text):
            sb = self.log_view.verticalScrollBar()
            at_bottom = sb.value() >= sb.maximum() - 4
            self.log_view.append(self._format_log_line(ts, level, text))
            if at_bottom:                      # don't yank the view if the user scrolled up
                sb.setValue(sb.maximum())

    def _load_log_history(self):
        p = get_data_dir(self.out_dir) / 'sync.log'
        if not p.exists():
            return
        try:
            lines = p.read_text(encoding='utf-8', errors='replace').splitlines()
        except Exception:
            return
        tail = lines[-2000:]
        for ln in tail:
            s = ln.strip()
            if not s:
                continue
            if s.startswith('########'):
                ts = datetime.datetime.now().strftime('%H:%M:%S')
                self._append_log(ts, 'Info', s, rebuild=False)
                continue
            m = re.match(r'^(\d{2}:\d{2}:\d{2})\s*(.*)$', s)
            if m:
                ts, rest = m.group(1), m.group(2)
            else:
                ts = datetime.datetime.now().strftime('%H:%M:%S')
                rest = s
            self._append_log(ts, self._classify_line(rest), rest, rebuild=False)
        self._rebuild_log()

    def _filter_log_search(self, text):
        self._log_search = text
        self._rebuild_log()

    def _filter_log_level(self, lvl):
        self._log_level = lvl
        for label, b in self.log_chips.items():
            b.setChecked(label == lvl)
        self._rebuild_log()

    def _export_log(self):
        q = self._log_search.strip().lower()
        lvl = self._log_level
        out = []
        for ts, level, text in self._log_model:
            if lvl != 'All' and level != lvl:
                continue
            if q and q not in f'{ts} {level} {text}'.lower():
                continue
            out.append(f'{ts} [{level}] {text}')
        path, _ = QFileDialog.getSaveFileName(self, 'Export log', 'moodle_log_export.txt', 'Text Files (*.txt);;All Files (*)')
        if path:
            try:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write('\n'.join(out))
            except Exception as e:
                QMessageBox.warning(self, APP_NAME, f'Export failed:\n{e}')


    # -- Settings Tab --
    def _mk_settings(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(16)
        self._dirty = False

        # ---------- Storage card ----------
        st_card = SettingsCard('Storage')
        st_row = QHBoxLayout()
        self.out_edit = QLineEdit(self.out_dir)
        self.out_edit.textChanged.connect(lambda t: (setattr(self, 'out_dir', t), self._mark_dirty()))
        bb = QPushButton('📁  Browse')
        bb.clicked.connect(self._browse_out)
        st_row.addWidget(self.out_edit, 1)
        st_row.addWidget(bb)
        st_card.content.addLayout(st_row)
        fix_row = QHBoxLayout()
        self.btn_fix_dups = QPushButton('🧹  Fix duplicate folders & files')
        self.btn_fix_dups.setToolTip('Merge folders like "Lab 1_1" into "Lab 1" and repair names like "file.pdf_1"')
        self.btn_fix_dups.clicked.connect(self._repair_duplicates)
        fix_row.addWidget(self.btn_fix_dups)
        fix_row.addStretch()
        st_card.content.addLayout(fix_row)
        lay.addWidget(st_card)

        # ---------- Sign-in card ----------
        si_card = SettingsCard('Sign-in')
        si_row = QHBoxLayout()
        si_row.addWidget(QLabel('Browser for login:'))
        self.browser_combo = QComboBox()
        self.browser_combo.addItems(['Firefox (Recommended)', 'Microsoft Edge', 'Google Chrome'])
        mapping = {'firefox': 0, 'edge': 1, 'chrome': 2}
        self.browser_combo.setCurrentIndex(mapping.get(self.browser_choice, 0))
        self.browser_combo.currentIndexChanged.connect(
            lambda i: (setattr(self, 'browser_choice', {0: 'firefox', 1: 'edge', 2: 'chrome'}.get(i, 'firefox')), self._mark_dirty()))
        si_row.addWidget(self.browser_combo, 1)
        si_card.content.addLayout(si_row)
        lay.addWidget(si_card)

        # ---------- Background checks card ----------
        bc_card = SettingsCard('Background checks')
        bc_lay = QVBoxLayout()
        iv = QHBoxLayout()
        iv.addWidget(QLabel('Check every:'))
        self.interval_combo = QComboBox()
        self.interval_combo.addItems(['15 minutes', '30 minutes', '1 hour', '2 hours'])
        inv = self.watch_interval_min
        self.interval_combo.setCurrentIndex({15: 0, 30: 1, 60: 2, 120: 3}.get(int(inv), 1))
        self.interval_combo.currentIndexChanged.connect(self._on_interval_changed)
        iv.addWidget(self.interval_combo)
        iv.addStretch()
        bc_lay.addLayout(iv)
        st_row2 = QHBoxLayout()
        st_row2.addWidget(QLabel('Daily sync time:'))
        self.daily_time_edit = QLineEdit(getattr(self, 'daily_sync_time', '20:00'))
        self.daily_time_edit.setFixedWidth(90)
        self.daily_time_edit.textChanged.connect(lambda t: (setattr(self, 'daily_sync_time', t), self._mark_dirty()))
        st_row2.addWidget(self.daily_time_edit)
        st_row2.addStretch()
        bc_lay.addLayout(st_row2)
        self.tray_chk = ToggleSwitch('Minimize to system tray (keep running in background)')
        self.tray_chk.setChecked(self.minimize_to_tray)
        self.tray_chk.stateChanged.connect(lambda s: (setattr(self, 'minimize_to_tray', bool(s)), self._mark_dirty()))
        bc_lay.addWidget(self.tray_chk)
        bc_repair = QPushButton('🛠  Repair background task')
        bc_repair.clicked.connect(self._repair_background_task)
        bc_lay.addWidget(bc_repair)
        bc_card.content.addLayout(bc_lay)
        lay.addWidget(bc_card)

        # ---------- Notifications card ----------
        nt_card = SettingsCard('Notifications')
        nt_lay = QVBoxLayout()
        rt_lbl = QLabel('Remind before deadline:')
        rt_lbl.setStyleSheet('color:#C0C8E0;font-size:12px;')
        nt_lay.addWidget(rt_lbl)
        rt = QHBoxLayout()
        self.remind_toggles = {}
        for hrs in (48, 24, 6):
            cb = QCheckBox(f'{hrs}h')
            cb.setChecked(str(hrs) in [str(x) for x in self.remind_hours] if isinstance(self.remind_hours, (list, tuple)) else hrs == 48)
            cb.stateChanged.connect(lambda s, h=hrs: self._on_remind_toggle(h, bool(s)))
            rt.addWidget(cb)
            self.remind_toggles[hrs] = cb
        rt.addStretch()
        nt_lay.addLayout(rt)
        sd = QHBoxLayout()
        sd.addWidget(QLabel('Sound:'))
        self.sound_combo = QComboBox()
        self.sound_combo.addItems(['Off', 'Urgent only', 'Urgent + files', 'All'])
        smap = {'off': 0, 'urgent_only': 1, 'urgent_and_files': 2, 'all': 3}
        self.sound_combo.setCurrentIndex(smap.get(getattr(self, 'sound_mode', 'urgent_and_files'), 2))
        self.sound_combo.currentIndexChanged.connect(self._on_sound_changed)
        sd.addWidget(self.sound_combo)
        sd.addStretch()
        nt_lay.addLayout(sd)
        self.windows_toast_chk = ToggleSwitch('Windows toast notifications')
        self.windows_toast_chk.setChecked(getattr(self, 'windows_toast', self.no_notify is False))
        self.windows_toast_chk.stateChanged.connect(
            lambda s: (setattr(self, 'windows_toast', bool(s)), setattr(self, 'no_notify', not bool(s)), self._mark_dirty()))
        nt_lay.addWidget(self.windows_toast_chk)
        self.in_app_toast_chk = ToggleSwitch('In-app toast popups')
        self.in_app_toast_chk.setChecked(getattr(self, 'in_app_toast', True))
        self.in_app_toast_chk.stateChanged.connect(lambda s: (setattr(self, 'in_app_toast', bool(s)), self._mark_dirty()))
        nt_lay.addWidget(self.in_app_toast_chk)
        ab = QHBoxLayout()
        b_test = QPushButton('🔔  Send test notification')
        b_test.setCursor(Qt.CursorShape.PointingHandCursor)
        b_test.setStyleSheet('QPushButton{background:#7C6BFF;color:#FFF;border:none;border-radius:6px;padding:6px 14px;font-weight:600;}'
                             'QPushButton:hover{background:#9C8FFF;}')
        b_test.clicked.connect(self._send_test_notification)
        ab.addWidget(b_test)
        ab.addStretch()
        nt_lay.addLayout(ab)
        nt_card.content.addLayout(nt_lay)
        lay.addWidget(nt_card)

        # ---------- Performance card ----------
        pf_card = SettingsCard('Performance & filters')
        pf_lay = QGridLayout()
        pf_lay.setSpacing(12)
        pf_lay.addWidget(QLabel('Parallel download threads:'), 0, 0)
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 8)
        self.threads_spin.setValue(self.threads)
        self.threads_spin.valueChanged.connect(lambda v: (setattr(self, 'threads', v), self._mark_dirty()))
        pf_lay.addWidget(self.threads_spin, 0, 1)
        pf_lay.addWidget(QLabel('Max file size limit (MB, 0 = no limit):'), 1, 0)
        self.size_spin = QSpinBox()
        self.size_spin.setRange(0, 5000)
        self.size_spin.setValue(self.max_size_mb)
        self.size_spin.valueChanged.connect(lambda v: (setattr(self, 'max_size_mb', v), self._mark_dirty()))
        pf_lay.addWidget(self.size_spin, 1, 1)
        pf_lay.addWidget(QLabel('Skip file extensions (comma separated):'), 2, 0)
        self.ext_edit = QLineEdit(self.skip_exts)
        self.ext_edit.setPlaceholderText('e.g. .mp4, .mkv, .iso, .zip')
        self.ext_edit.textChanged.connect(lambda t: (setattr(self, 'skip_exts', t), self._mark_dirty()))
        pf_lay.addWidget(self.ext_edit, 2, 1)
        self.ask_filter_chk = QCheckBox('Prompt me before skipping large or filtered files')
        self.ask_filter_chk.setChecked(self.ask_filter)
        self.ask_filter_chk.stateChanged.connect(lambda s: (setattr(self, 'ask_filter', bool(s)), self._mark_dirty()))
        pf_lay.addWidget(self.ask_filter_chk, 3, 0, 1, 2)
        pf_lay.addWidget(QLabel('Custom CA bundle for SSL:'), 4, 0)
        self.ca_bundle_edit = QLineEdit(getattr(self, 'ca_bundle', ''))
        self.ca_bundle_edit.setPlaceholderText('path/to/ca-bundle.crt')
        self.ca_bundle_edit.textChanged.connect(lambda t: (setattr(self, 'ca_bundle', t), self._mark_dirty()))
        pf_lay.addWidget(self.ca_bundle_edit, 4, 1)
        cb_browse = QPushButton('📁  Browse')
        cb_browse.clicked.connect(self._browse_ca_bundle)
        pf_lay.addWidget(cb_browse, 4, 2)
        pf_card.content.addLayout(pf_lay)
        lay.addWidget(pf_card)

        # ---------- Sync behavior card ----------
        sy_card = SettingsCard('Sync behavior')
        sy_lay = QVBoxLayout()
        self.cu_chk = QCheckBox('Check for updates to existing files (--check-updates)')
        self.cu_chk.setChecked(self.check_updates)
        self.cu_chk.stateChanged.connect(lambda s: (setattr(self, 'check_updates', bool(s)), self._mark_dirty()))
        sy_lay.addWidget(self.cu_chk)
        self.ao_chk = QCheckBox('Auto-open download folder after sync')
        self.ao_chk.setChecked(self.auto_open)
        self.ao_chk.stateChanged.connect(lambda s: (setattr(self, 'auto_open', bool(s)), self._mark_dirty()))
        sy_lay.addWidget(self.ao_chk)
        sy_card.content.addLayout(sy_lay)
        lay.addWidget(sy_card)

        # ---------- About card ----------
        ab_card = SettingsCard('About')
        ab_lay = QVBoxLayout()
        ab_lay.addWidget(QLabel(f'<b>{APP_NAME}</b>  v{APP_VER}<br>Moodle Smart Downloader - learnms.sut.edu.eg<br><span style="color:#8B93AD">PyQt6 GUI - Python 3.10+</span>'))
        ab_card.content.addLayout(ab_lay)
        lay.addWidget(ab_card)

        lay.addStretch()
        scroll.setWidget(inner)

        # ---------- Bottom save bar ----------
        bar = QFrame()
        bar.setFixedHeight(56)
        bar.setObjectName('saveBar')
        bar.setStyleSheet('QFrame#saveBar{background:#161926;border-top:1px solid #2A2D3E;}')
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(16, 0, 16, 0)
        self._dirty_lbl = QLabel('Unsaved changes')
        self._dirty_lbl.setStyleSheet('color:#F0A050;font-weight:700;font-size:9.5pt;')
        self._dirty_lbl.setVisible(False)
        bl.addWidget(self._dirty_lbl)
        bl.addStretch()
        self._reset_btn = QPushButton('Reset to defaults')
        self._reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn.setStyleSheet('QPushButton{background:#1A1D27;border:1px solid #3A3F5C;color:#C8CEEA;border-radius:6px;padding:4px 14px;font-size:9.5pt;}'
                                      'QPushButton:hover{border-color:#7C6BFF;color:#FFF;}')
        self._reset_btn.clicked.connect(self._reset_settings)
        self._save_btn = QPushButton('Save')
        self._save_btn.setObjectName('btn_sync')
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self._save_settings_from_bar)
        bl.addWidget(self._reset_btn)
        bl.addWidget(self._save_btn)
        # Append bar to the settings page widget
        page_lay = QVBoxLayout()
        page_lay.setContentsMargins(0, 0, 0, 0)
        page_lay.setSpacing(0)
        page_lay.addWidget(scroll)
        page_lay.addWidget(bar)
        page = QWidget()
        page.setLayout(page_lay)
        return page

    def _mark_dirty(self):
        self._dirty = True
        self._save_btn.setEnabled(True)
        self._dirty_lbl.setVisible(True)

    def _reset_settings(self):
        defaults = {
            'out_dir': str(USER_DIR / 'Moodle_Downloads'),
            'watch_interval_min': 30,
            'daily_sync_time': '20:00',
            'remind_hours': [48, 24, 6],
            'sound': 'urgent_and_files',
            'windows_toast': True,
            'in_app_toast': True,
            'minimize_to_tray': True,
            'threads': 4,
            'max_size_mb': 0,
            'skip_exts': '',
            'ask_filter': True,
            'check_updates': False,
            'auto_open': True,
            'browser': 'firefox',
        }
        self.out_dir = defaults['out_dir']
        self.out_edit.setText(self.out_dir)
        self.watch_interval_min = defaults['watch_interval_min']
        self.interval_combo.setCurrentIndex({15: 0, 30: 1, 60: 2, 120: 3}.get(self.watch_interval_min, 1))
        self.daily_sync_time = defaults['daily_sync_time']
        self.daily_time_edit.setText(self.daily_sync_time)
        self.minimize_to_tray = defaults['minimize_to_tray']
        self.tray_chk.setChecked(self.minimize_to_tray)
        self.remind_hours = defaults['remind_hours']
        for hrs, cb in self.remind_toggles.items():
            cb.setChecked(str(hrs) in [str(x) for x in self.remind_hours])
        self.sound_mode = defaults['sound']
        self.sound_combo.setCurrentIndex({'off': 0, 'urgent_only': 1, 'urgent_and_files': 2, 'all': 3}[self.sound_mode])
        self.windows_toast = defaults['windows_toast']
        self.windows_toast_chk.setChecked(self.windows_toast)
        self.in_app_toast = defaults['in_app_toast']
        self.in_app_toast_chk.setChecked(self.in_app_toast)
        self.browser_choice = defaults['browser']
        self.browser_combo.setCurrentIndex({'firefox': 0, 'edge': 1, 'chrome': 2}[self.browser_choice])
        self.threads = defaults['threads']
        self.threads_spin.setValue(self.threads)
        self.max_size_mb = defaults['max_size_mb']
        self.size_spin.setValue(self.max_size_mb)
        self.skip_exts = defaults['skip_exts']
        self.ext_edit.setText(self.skip_exts)
        self.ask_filter = defaults['ask_filter']
        self.ask_filter_chk.setChecked(self.ask_filter)
        self.ca_bundle = ''
        self.ca_bundle_edit.setText('')
        self.check_updates = defaults['check_updates']
        self.cu_chk.setChecked(self.check_updates)
        self.auto_open = defaults['auto_open']
        self.ao_chk.setChecked(self.auto_open)
        self._mark_dirty()


    def _push_settings_to_widgets(self):
        """Re-sync the Settings page widgets with the current attribute values."""
        self.out_edit.setText(self.out_dir)
        self.interval_combo.setCurrentIndex({15: 0, 30: 1, 60: 2, 120: 3}.get(self.watch_interval_min, 1))
        self.daily_time_edit.setText(self.daily_sync_time)
        self.tray_chk.setChecked(self.minimize_to_tray)
        have = {str(int(float(x))) for x in self.remind_hours}
        for hrs, cb in self.remind_toggles.items():
            cb.setChecked(str(int(float(hrs))) in have)
        self.sound_combo.setCurrentIndex({'off': 0, 'urgent_only': 1, 'urgent_and_files': 2, 'all': 3}.get(self.sound_mode, 2))
        self.windows_toast_chk.setChecked(self.windows_toast)
        self.in_app_toast_chk.setChecked(self.in_app_toast)
        self.browser_combo.setCurrentIndex({'firefox': 0, 'edge': 1, 'chrome': 2}.get(self.browser_choice, 0))
        self.threads_spin.setValue(self.threads)
        self.size_spin.setValue(self.max_size_mb)
        self.ext_edit.setText(self.skip_exts)
        self.ask_filter_chk.setChecked(self.ask_filter)
        self.ca_bundle_edit.setText(self.ca_bundle)
        self.cu_chk.setChecked(self.check_updates)
        self.ao_chk.setChecked(self.auto_open)

    def _on_browser_changed(self, idx):
        rev = {0: 'firefox', 1: 'edge', 2: 'chrome'}
        self.browser_choice = rev.get(idx, 'firefox')
        self._save_settings()

    # -- System Tray --
    def _init_tray(self):
        self.tray = QSystemTrayIcon(make_app_icon(), self)
        menu = QMenu(self)
        a_title = QAction(f'{APP_NAME} v{APP_VER}', self)
        a_title.setEnabled(False)
        menu.addAction(a_title)
        menu.addSeparator()

        a_sync = QAction('🔄  Sync Now', self)
        a_sync.triggered.connect(self._run_sync)
        menu.addAction(a_sync)

        a_open = QAction('📂  Open Downloads', self)
        a_open.triggered.connect(self._open_out)
        menu.addAction(a_open)

        a_show = QAction('💻  Show / Hide Window', self)
        a_show.triggered.connect(self._toggle_window)
        menu.addAction(a_show)

        menu.addSeparator()
        a_exit = QAction('❌  Exit', self)
        a_exit.triggered.connect(self._quit_app)
        menu.addAction(a_exit)

        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _toggle_window(self):
        if self.isVisible():
            self.hide()
        else:
            self.showNormal()
            self.activateWindow()

    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick or reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._toggle_window()

    # -- Run Execution --
    def _run_sync(self):
        if self.worker and self.worker.isRunning():
            return
        if self._session_checked and not self._session_valid:
            box = QMessageBox(self)
            box.setWindowTitle(APP_NAME)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText('Your Moodle session has expired.')
            box.setInformativeText('Sign in first, otherwise the sync will most likely fail.')
            b_login = box.addButton('Sign in', QMessageBox.ButtonRole.AcceptRole)
            b_anyway = box.addButton('Sync anyway', QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            clicked = box.clickedButton()
            if clicked is b_login:
                self._on_session_badge_clicked()
                return
            if clicked is not b_anyway:
                return
        if self.selected_courses == 'none':
            QMessageBox.information(self, APP_NAME, 'No courses selected. Tick at least one course first.')
            return
        extra = []
        if self.selected_courses:
            extra.extend(['--courses', self.selected_courses])
        self._run(*extra)

    def _run(self, *extra):
        if self.worker and self.worker.isRunning():
            return
        if not SCRIPT.exists():
            QMessageBox.critical(self, APP_NAME, f'moodle_downloader.py not found!\n{SCRIPT}')
            return
        args = list(extra)
        if self.no_notify and '--no-notify' not in args:
            args.append('--no-notify')
        if self.check_updates and '--check-updates' not in args:
            args.append('--check-updates')
        if self.remind_hours and '--remind-hours' not in args:
            rh = self.remind_hours
            if isinstance(rh, (list, tuple)):
                rh = ','.join(str(x) for x in rh)
            args += ['--remind-hours', rh]
        if self.threads > 1 and '--threads' not in args:
            args += ['--threads', str(self.threads)]
        if self.max_size_mb > 0 and '--max-size-mb' not in args:
            args += ['--max-size-mb', str(self.max_size_mb)]
        if self.ca_bundle and '--ca-bundle' not in args:
            args += ['--ca-bundle', self.ca_bundle]
        if self.skip_exts and '--skip-exts' not in args:
            args += ['--skip-exts', self.skip_exts]
        if not self.ask_filter and '--no-prompt' not in args:
            args.append('--no-prompt')

        self._go('log')
        self._log_model = []
        self.log_view.clear()
        self._log_hdr(f'moodle_downloader {" ".join(args)}')
        self._set_busy(True)
        Path(self.out_dir).mkdir(parents=True, exist_ok=True)
        self.worker = Worker(args, self.out_dir)
        self.worker.line_ready.connect(self._on_line)
        self.worker.finished_ok.connect(self._on_done)
        self.worker.prompt_signal.connect(self._on_prompt_filter)
        self.worker.notify_signal.connect(self._on_notify)
        self.worker.progress_signal.connect(self._on_progress)
        self.worker.start()

    def _on_prompt_filter(self, data):
        dlg = FilterPromptDialog(data, self)
        dlg.exec()
        if self.worker:
            self.worker.send_answer(dlg.choice)

    def _log_hdr(self, cmd):
        ts = datetime.datetime.now().strftime('%H:%M:%S')
        self._append_log(ts, 'Info', f'▶ {cmd}')

    def _on_line(self, line):
        ts = datetime.datetime.now().strftime('%H:%M:%S')
        self._append_log(ts, self._classify_line(line), line)

    def _on_done(self, code):
        ts = datetime.datetime.now().strftime('%H:%M:%S')
        if code == 0:
            self._append_log(ts, 'Info', '✔ Done successfully')
            self._set_status('Done', True)
            if self.tray.isVisible() and not self.no_notify:
                self.tray.showMessage(APP_NAME, 'Moodle Sync completed successfully! ✔', QSystemTrayIcon.MessageIcon.Information, 3000)
        else:
            self._append_log(ts, 'Error', f'✖ Error code {code}')
            self._set_status(f'Error {code}', False)
            if getattr(self, '_stop_requested', False):
                self._append_log(ts, 'Warning', 'Sync cancelled by user')
            elif not self.isVisible() and self.tray.isVisible():
                self.tray.showMessage(APP_NAME, f'Sync failed (code {code}). Open the log for details.',
                                      QSystemTrayIcon.MessageIcon.Warning, 4000)
        self._stop_requested = False
        self._set_busy(False)
        self._refresh_dashboard()
        self._refresh_deadlines()
        self._refresh_explorer()
        self._check_session()
        try:
            has_new = int(self.s_new._val.text() or 0) > 0 or int(self.s_updated._val.text() or 0) > 0
        except ValueError:
            has_new = False
        if code == 0 and self.auto_open and has_new:
            self._open_out()

    def _set_busy(self, busy):
        for b in self._action_btns:
            b.setEnabled(not busy)
        if hasattr(self, 'btn_stop'):
            self.btn_stop.setVisible(busy)
            self.btn_stop.setEnabled(busy)
        if hasattr(self, 'status_stop'):
            self.status_stop.setVisible(busy)
        self._progress_total = self._progress_done = 0
        self._speed_samples.clear()
        self.status_speed.setText('')
        self.status_file.setText('')
        if busy:
            self._badge_busy()
            self.status_progress.setRange(0, 0)       # indeterminate until the engine reports
            self.status_progress.show()
        else:
            self._badge_ready()
            self.status_progress.hide()

    def _refresh_deadlines(self):
        dl_file = get_data_dir(self.out_dir) / '.deadlines.json'
        data = load_deadlines(dl_file)
        now = datetime.datetime.now()
        self.dl_tree.setSortingEnabled(False)       # sorting while inserting re-sorts every row
        self.dl_tree.clear()
        pending = 0
        overdue = 0
        skipped = 0
        ignored = load_ignored()
        for dkey, item in data.items():
            due = parse_due(item.get('due'))
            hours = (due - now).total_seconds() / 3600
            is_pend = bool(item.get('pending'))
            is_past = due < now
            is_skip = dkey in ignored
            if is_skip:
                sts = 'Not required'
                rem = '—'
                skipped += 1
            elif is_pend and hours <= 0:
                sts = 'Overdue'
                rem = 'Overdue'
                overdue += 1
            elif is_pend and hours <= 48:
                sts = 'Pending'
                rem = f'{int(max(1, round(hours)))}h'
                pending += 1
            elif is_pend:
                sts = 'Scheduled'
                rem = f'{int(hours // 24)}d'
                pending += 1
            else:
                sts = 'Done'
                rem = '—' if is_past else (f'{int(hours // 24)}d' if hours >= 48 else f'{int(max(1, round(hours)))}h')
            course = str(item.get('course') or '')
            name = str(item.get('name') or '(untitled)')
            row = DeadlineItem([course, name, f'{due:%Y-%m-%d %H:%M}', rem, sts])
            row.setData(0, Qt.ItemDataRole.UserRole, course)
            row.setData(1, Qt.ItemDataRole.UserRole, item.get('url') or '')
            row.setData(2, Qt.ItemDataRole.UserRole, due.timestamp())
            row.setData(0, Qt.ItemDataRole.UserRole + 1, dkey)
            row.setToolTip(0, course)
            row.setToolTip(1, name)
            if is_skip:
                f_it = row.font(1)
                f_it.setItalic(True)
                for c in range(5):
                    row.setForeground(c, QColor('#6B7390'))
                    row.setFont(c, f_it)
            elif is_pend and not is_past:
                for c in range(5):
                    row.setForeground(c, QColor('#F0A050') if hours > 6 else QColor('#E06070'))
            elif is_pend and is_past:
                for c in range(5):
                    row.setForeground(c, QColor('#FFB4BE'))
            elif not is_pend:
                for c in range(5):
                    row.setForeground(c, QColor('#7F86A0'))
            self.dl_tree.addTopLevelItem(row)
        self.dl_tree.setSortingEnabled(True)
        self.dl_tree.sortByColumn(2, Qt.SortOrder.AscendingOrder)
        self._update_req_button()
        self._apply_deadline_filter()
        self._populate_deadline_courses()
        total = self.dl_tree.topLevelItemCount()
        self.dl_count.setText(f'Total: {total}  |  Pending: {pending}  |  Overdue: {overdue}  |  Not required: {skipped}'
                              if total else 'No deadlines found yet — run a sync to fetch them.')
        self.s_pending.set_value(str(pending + overdue))

    def _apply_deadline_filter(self):
        q = getattr(self, '_dl_search', '').strip().lower()
        f = getattr(self, '_dl_filter', 'all')
        course_filter = getattr(self, '_dl_course', 'All courses')
        for i in range(self.dl_tree.topLevelItemCount()):
            item = self.dl_tree.topLevelItem(i)
            course = item.data(0, Qt.ItemDataRole.UserRole) or ''
            name = item.text(1)
            sts = item.text(4)
            match = q in f'{course} {name}'.lower()
            if f == 'pending':
                match = match and sts in ('Pending', 'Scheduled')
            elif f == 'skipped':
                match = match and sts == 'Not required'
            elif f == 'overdue':
                match = match and sts == 'Overdue'
            elif f == 'done':
                match = match and sts == 'Done'
            if course_filter != 'All courses':
                match = match and course == course_filter
            item.setHidden(not match)

    def _filter_deadlines(self, text):
        self._dl_search = text
        self._apply_deadline_filter()

    def _filter_deadlines_chip(self, f):
        self._dl_filter = f
        for label, b in self.dl_chips.items():
            b.setChecked(label == f)
        self._apply_deadline_filter()

    def _filter_deadlines_course(self, idx):
        self._dl_course = self.dl_course.itemText(idx)
        self._apply_deadline_filter()

    def _populate_deadline_courses(self):
        self.dl_course.blockSignals(True)
        cur = self.dl_course.currentText()
        self.dl_course.clear()
        self.dl_course.addItem('All courses')
        try:
            data = load_deadlines(DATA_DIR / '.deadlines.json')
            courses = sorted({str(d.get('course')) for d in data.values() if d.get('course')})
            for c in courses:
                self.dl_course.addItem(c)
        except Exception:
            pass
        if self.dl_course.findText(cur) >= 0:
            self.dl_course.setCurrentText(cur)
        else:
            self.dl_course.setCurrentText('All courses')
        self.dl_course.blockSignals(False)

    def _refresh_last_sync(self):
        rep = get_data_dir(self.out_dir) / 'last_sync_new.txt'
        new = upd = '0'
        if rep.exists():
            txt = rep.read_text(encoding='utf-8', errors='replace').strip()
            lines = txt.splitlines()
            for ln in lines:
                if 'new:' in ln.lower() or 'جديد:' in ln:
                    try:
                        parts = [x.split(':') for x in ln.split('|') if ':' in x]
                        vals = [p[1].strip() for p in parts if len(p) > 1]
                        new = vals[0] if vals else '0'
                        upd = vals[1] if len(vals) > 1 else '0'
                    except Exception:
                        pass
        self.s_new.set_value(new)
        self.s_updated.set_value(upd)
        # Last sync: real timestamp from last_watch.json, else the report header
        ts = None
        try:
            lw = _load_json(DATA_DIR / 'last_watch.json', {})
            if lw.get('finished'):
                ts = datetime.datetime.fromisoformat(lw['finished'])
        except Exception:
            ts = None
        if ts is None and rep.exists():
            txt = rep.read_text(encoding='utf-8', errors='replace').strip()
            if txt.splitlines():
                m = re.search(r'\d{2}:\d{2}', txt.splitlines()[0])
                if m:
                    ts = datetime.datetime.strptime(m.group(0), '%H:%M').replace(
                        year=datetime.datetime.now().year,
                        month=datetime.datetime.now().month,
                        day=datetime.datetime.now().day)
        if ts is not None:
            self.s_last.set_value(ts.strftime('%d %b, %H:%M'))
        else:
            self.s_last.set_value('–')

    def _refresh_dashboard(self):
        """Populate stat cards, recent activity and upcoming deadlines."""
        self._refresh_last_sync()
        # Pending count from deadlines
        _ign = load_ignored()
        pend = sum(1 for k, d in load_deadlines(DATA_DIR / '.deadlines.json').items()
                   if d.get('pending') and k not in _ign)
        self.s_pending.set_value(str(pend))

        # Recent activity from latest files notification details, else fallback parse
        self.act_list.clear()
        rows = []
        try:
            notifs = _load_json(DATA_DIR / 'notifications.json', {'items': []})
            files_notif = next((n for n in notifs.get('items', []) if n.get('type') == 'files'), None)
            if files_notif and files_notif.get('details'):
                for d in files_notif['details'][:8]:
                    rows.append((d.get('relpath', ''), d.get('status', 'new')))
        except Exception:
            files_notif = None
        if not rows and get_data_dir(self.out_dir).joinpath('last_sync_new.txt').exists():
            txt = get_data_dir(self.out_dir).joinpath('last_sync_new.txt').read_text(encoding='utf-8', errors='replace')
            for ln in txt.splitlines():
                if ln.strip().startswith('[') and (']' in ln):
                    body = ln.strip().lstrip('[').split(']', 1)
                    if len(body) == 2:
                        rows.append((body[1].strip(), 'محدّث' if 'محدّث' in body[0] else 'جديد'))
        for rp, status in rows[:8]:
            name = rp.split('/')[-1]
            course = rp.split('/')[0] if '/' in rp else ''
            item = QListWidgetItem(f'{name}   ·   {course}')
            item.setData(Qt.ItemDataRole.UserRole, rp)
            item.setToolTip(rp)
            self.act_list.addItem(item)
        if not self.act_list.count():
            ph = QListWidgetItem('No files in the last sync — press Sync Now.')
            ph.setFlags(Qt.ItemFlag.NoItemFlags)
            self.act_list.addItem(ph)

        # Upcoming deadlines: next 5 pending (soonest first, incl. overdue)
        self.up_list.clear()
        now = datetime.datetime.now()
        ups = []
        _ign2 = load_ignored()
        for key, d in load_deadlines(DATA_DIR / '.deadlines.json').items():
            if not d.get('pending') or key in _ign2:
                continue
            due = parse_due(d.get('due'))
            ups.append(((due - now).total_seconds() / 3600, due, d))
        ups.sort(key=lambda x: x[0])
        for hours, due, d in ups[:5]:
            if hours <= 0:
                pill = 'Overdue'; pill_bg = '#3A2028'; pill_fg = '#FFB4BE'; rem = 'Overdue'
            elif hours <= 48:
                pill = 'Pending'; pill_bg = '#3A2E14'; pill_fg = '#F0A050'; rem = f'{int(max(1, round(hours)))}h'
            else:
                pill = 'Scheduled'; pill_bg = '#1E2440'; pill_fg = '#C8CEEA'; rem = f'{int(hours // 24)}d'
            name = str(d.get('name') or '(untitled)')
            item = QListWidgetItem(f'{name}\n{due:%Y-%m-%d %H:%M}  {rem}')
            item.setData(Qt.ItemDataRole.UserRole, d.get('url') or '')
            item.setToolTip(f"{d.get('course') or ''} / {name}")
            item.setData(Qt.ItemDataRole.UserRole + 1, (pill_bg, pill_fg, pill))
            self.up_list.addItem(item)
        if not self.up_list.count():
            ph = QListWidgetItem('No upcoming deadlines 🎉')
            ph.setFlags(Qt.ItemFlag.NoItemFlags)
            self.up_list.addItem(ph)

    def _on_upcoming_double_clicked(self, item):
        url = item.data(Qt.ItemDataRole.UserRole)
        if url:
            self._open_assignment_url(url)


    def _install_schedule(self):
        dlg = ScheduleDialog(self)
        if dlg.exec():
            self._run('--install-schedule', dlg.time_str())

    # -- Notification settings handlers (Phase 5)
    def _on_interval_changed(self, index):
        mins = {0: 15, 1: 30, 2: 60, 3: 120}[index]
        self.watch_interval_min = mins
        self._dirty = True
        self._save_btn.setEnabled(True)
        self._dirty_lbl.setVisible(True)
        # Timer is restarted when Save is pressed; heartbeat refreshed now
        self._write_heartbeat()
        if hasattr(self, 'notif_empty'):
            self.notif_empty.setText(f'No notifications yet. Checks run every {mins} min.')

    def _save_settings_from_bar(self):
        self._save_settings()
        # Restart the watch timer with the new interval
        try:
            self._watch_timer.start(self.watch_interval_min * 60 * 1000)
        except Exception:
            pass
        self._dirty = False
        self._save_btn.setEnabled(False)
        self._dirty_lbl.setVisible(False)

    def _on_remind_toggle(self, hrs, checked):
        ladder = [int(x) for x in self.remind_hours] if isinstance(self.remind_hours, (list, tuple)) else [48, 24, 6]
        if checked and hrs not in ladder:
            ladder.append(hrs)
        elif not checked and hrs in ladder:
            ladder.remove(hrs)
        if not ladder:
            ladder = [48, 24, 6]
        self.remind_hours = sorted(set(ladder), reverse=True)
        self._save_settings()

    def _on_sound_changed(self, index):
        map_sound = {0: 'off', 1: 'urgent_only', 2: 'urgent_and_files', 3: 'all'}
        self.sound_mode = map_sound[index]
        self._save_settings()

    def _send_test_notification(self):
        self._write_heartbeat()
        # Dispatch a test info event via the engine (in-process subprocess) so the inbox gets a row.
        import subprocess as _sp
        try:
            _sp.run([*engine_cmd(), '--out', self.out_dir, '--test-notify'],
                    capture_output=True, creationflags=NO_WINDOW if os.name == 'nt' else 0, timeout=30)
        except Exception as e:
            print(f'[!] Test notification failed: {e}')
        self._load_inbox()
        self._update_notification_badge()
        self._evaluate_banner()

    def _repair_background_task(self):
        dlg = ScheduleDialog(self)
        if dlg.exec():
            self._run('--install-schedule', dlg.time_str())

    def _open_out(self, *_):
        p = Path(self.out_dir)
        p.mkdir(parents=True, exist_ok=True)
        try:
            open_path(p)
        except Exception as e:
            self._set_status(f'Could not open folder: {e}', False)

    def _open_log_file(self):
        p = get_data_dir(self.out_dir) / 'sync.log'
        if p.exists():
            try:
                open_path(p)
            except Exception as e:
                self._set_status(f'Could not open log: {e}', False)
        else:
            self._set_status('No log file yet.', False)

    def _browse_ca_bundle(self):
        f, _ = QFileDialog.getOpenFileName(self, 'Select CA Bundle File', self.ca_bundle,
                                          'Certificate Files (*.crt *.cer *.pem *.der);;All Files (*)')
        if f:
            self.ca_bundle_edit.setText(f)
            self.ca_bundle = f
            self._save_settings()

    def _clear_log(self):
        self._log_model = []
        self.log_view.clear()

    def _toggle_wrap(self, s):
        m = (QTextEdit.LineWrapMode.WidgetWidth
             if s else QTextEdit.LineWrapMode.NoWrap)
        self.log_view.setLineWrapMode(m)

    def _browse_out(self):
        f = QFileDialog.getExistingDirectory(self, 'Choose download folder', self.out_dir)
        if f:
            self.out_dir = f
            self.out_edit.setText(f)
            self._save_settings()
            self._refresh_explorer()

    def _set_status(self, msg, ok=True):
        clr = '#5CE48A' if ok else '#E06070'
        self.status_bar.setStyleSheet(f'color:{clr};')
        self.status_bar.showMessage(msg, 6000)
        self._stimer.start(6500)

    def _clear_status(self):
        self.status_bar.setStyleSheet('')
        self.status_bar.showMessage('Ready')
        self._stimer.stop()

def _install_crash_guard():
    """PyQt6 aborts the whole process on any unhandled exception in a slot/paint.
    Log it and keep the app alive; also log native crashes (faulthandler)."""
    import traceback, faulthandler
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _fh = open(DATA_DIR / 'gui_native_crash.log', 'a', buffering=1)
        faulthandler.enable(_fh)
        globals()['_FH_FILE'] = _fh
    except Exception:
        pass
    state = {'shown': 0}

    def hook(exc_type, exc, tb):
        text = ''.join(traceback.format_exception(exc_type, exc, tb))
        try:
            with open(DATA_DIR / 'gui_crash.log', 'a', encoding='utf-8') as f:
                f.write(f'\n===== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} =====\n{text}')
        except Exception:
            pass
        if state['shown'] < 3 and QApplication.instance() is not None:
            state['shown'] += 1
            try:
                QMessageBox.warning(None, APP_NAME,
                                    'An unexpected error occurred, but the app is still running.\n\n'
                                    f'{exc_type.__name__}: {exc}\n\nDetails: {DATA_DIR / "gui_crash.log"}')
            except Exception:
                pass
    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


def main():
    _install_crash_guard()
    app = QApplication(sys.argv)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(DATA_DIR / 'gui.lock'))
    lock.setStaleLockTime(15000)
    if not lock.tryLock(200):
        lock.removeStaleLockFile()
        if not lock.tryLock(200):
            QMessageBox.information(None, APP_NAME,
                                    'Moodle Sync is already running (check the system tray).')
            return
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VER)
    app.setWindowIcon(make_app_icon())
    app.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    win = MoodleApp()
    win.show()
    code = app.exec()
    lock.unlock()
    sys.exit(code)


if __name__ == '__main__':
    main()