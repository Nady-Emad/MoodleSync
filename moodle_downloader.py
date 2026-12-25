#!/usr/bin/env python3
"""
Moodle sync downloader - learnms.sut.edu.eg

كل مرة تشغّله ينزل الجديد بس، ويكتب ملخص بالجديد في:
    <out>/last_sync_new.txt   (آخر مزامنة)
    <out>/sync.log            (سجل كل التشغيلات)

التثبيت:
    py -m pip install requests beautifulsoup4

الدخول (Microsoft + OTP) عن طريق Firefox:
    py -m pip install selenium
    py moodle_downloader.py --browser-login
    (يفتح Firefox، تسجّل دخول وتدخل الـ OTP، والسكربت يلقط الجلسة لوحده)
    أو يدوي: py moodle_downloader.py --session "قيمة MoodleSession"  (مرة واحدة)

التشغيل العادي:
    py moodle_downloader.py

جدولة تلقائية بدون تيرمنل (Windows):
    py moodle_downloader.py --install-schedule 20:00
    (مزامنة يومية + مراقبة كل 15 دقيقة عبر مزودج المهام: تبقّي الجلسة حيّة وتنبّهك قبل مواعيد التسليم)

واجهة بالأزرار بدون تيرمنل: دبل كليك على moodle_gui.pyw

التنبيهات (Windows toast):
    - لما ينزل ملف جديد أو يتحدّث
    - قبل موعد تسليم لم تسلّمه (افتراضي: قبلها بـ 48 و 24 و 6 ساعات)
    - لما الجلسة تنتهي وتحتاج تسجّل دخول
    - عند حدوث خطأ في الشبكة

خيارات:
    --cookie-file cookies.txt   بدل MOODLE_SESSION
    --ping                      نبضة خفيفة: تبقّي الجلسة حيّة وتفحص مواعيد التسليم
    --watch                     تشغيل في وضع المراقبة (للجدولة التلقائية)
    --watch-interval-min N      فترة المراقبة بالدقائق (تجاوز إعدادات التطبيق)
    --remind-hours 48,24,6      قبل كام ساعة من التسليم ينبّهك
    --no-notify                 من غير تنبيهات
    --test-notify               جرّب التنبيه
    --show-deadlines            اعرض التسليمات اللي لسه ما سلّمتها
    --courses 48,49             مواد معينة فقط
    --list                      اعرض المواد فقط
    --check-updates             افحص لو الدكتور عدّل ملف قديم وحمّله تاني
    --rename-existing           غيّر أسماء الملفات القديمة لعنوان النشاط (مرة واحدة)
    --force                     حمّل كل حاجة من الأول
    --out Moodle_Downloads      فولدر الحفظ
    --install-schedule HH:MM    جدولة تشغيل يومي (Windows)
    --uninstall-schedule        حذف المهام المجدولة
    --data-dir                  مسار مجلد بيانات الأسكربت (افتراضياً: .moodle_data)
"""
import argparse
import base64
import datetime
import hashlib
import html as html_lib
import json
import os
import shutil
import re
import subprocess
import sys
import time
import threading
import uuid
_LOCK = threading.Lock()
_IO_LOCK = threading.RLock()   # يسلسل كتابة ملفات JSON من أكتر من thread
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        import msvcrt
    except Exception:
        msvcrt = None
else:
    msvcrt = None
import traceback
from http.cookiejar import MozillaCookieJar
from urllib.parse import urljoin, urlparse, unquote, quote

import requests
from bs4 import BeautifulSoup

BASE = "https://learnms.sut.edu.eg"
HOST = urlparse(BASE).hostname
KINDS = ["resource", "folder", "url", "page", "assign", "book"]
MOD_RE = re.compile(r"/mod/(" + "|".join(KINDS) + r")/view\.php\?id=(\d+)")
STATE_NAME = ".sync_state.json"
NOTIFY_NAME = ".notify_state.json"
DEADLINES_NAME = ".deadlines.json"
DEADLINE_PREFS_NAME = "deadline_prefs.json"   # تسليمات المستخدم قال إنها مش مطلوبة منه
NOTIFICATIONS_NAME = "notifications.json"
APP_SETTINGS_NAME = "app_settings.json"
WATCH_LOCK_NAME = "watch.lock"
TASK_SYNC = "MoodleSync"
TASK_WATCH = "MoodleWatch"
TASK_PING = "MoodleKeepAlive"

AUMID = "SUT.MoodleSync"

# داخل exe: الملفات الدائمة جنب البرنامج، مش في مجلد PyInstaller المؤقت
FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))

USER_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "MoodleSync") if FROZEN else APP_DIR
if os.name == "nt":
    import hashlib
    suffix = hashlib.sha256(os.path.normcase(os.path.expanduser("~")).encode()).hexdigest()[:16]
    TASK_SYNC += "-" + suffix
    TASK_WATCH += "-" + suffix
    TASK_PING += "-" + suffix

s = requests.Session()
s.headers["User-Agent"] = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

ARGS = None
STATE = {"items": {}}
CLAIMED = {}          # relpath -> key (يمنع تصادم الأسماء بين أنشطة مختلفة)
NEW_FILES = []        # (status, relpath) للملخص
STATS = {"new": 0, "updated": 0, "skipped": 0, "failed": 0}
DEADLINE_UPDATES = {}  # in-memory deadline updates, flushed to .deadlines.json
_watch_lock_fd = None  # file descriptor for the exclusive --watch lock
_progress_state = {"done": 0, "total": 0, "bytes": 0, "label": ""}


def _progress(phase, label="", done=None, total=None, bytes=0, file_bytes=0):
    """Emit a machine-readable @@PROGRESS@@ line for the GUI status bar."""
    with _LOCK:
        if done is not None:
            _progress_state["done"] = done
        if total is not None:
            _progress_state["total"] = total
        if bytes:
            _progress_state["bytes"] += bytes
        _progress_state["file_bytes"] = file_bytes
        _progress_state["label"] = label
        payload = dict(_progress_state)
        payload["phase"] = phase
    try:
        print(f"@@PROGRESS@@:{json.dumps(payload, ensure_ascii=False)}", flush=True)
    except Exception:
        pass


def sanitize_out_dir(path):
    """
    Sanitize output directory path for safe use in Windows scheduler commands.
    Removes or escapes characters that could break out of quoted strings.
    """
    if not path:
        return ""
    dangerous_chars = ['"', '&', '|', '>', '<', '^']
    result = path
    for char in dangerous_chars:
        result = result.replace(char, f'^{char}')
    return result


def validate_and_normalize_path(path, base_dir=None):
    if not path:
        return ""
    normalized = os.path.normpath(path)
    if '..' in normalized.replace("\\", "/").split("/"):
        return ""
    if base_dir:
        abs_base = os.path.abspath(base_dir)
        # مسارات الـ state نسبية لمجلد التنزيلات (مش لمجلد التشغيل)
        abs_path = normalized if os.path.isabs(normalized) else os.path.join(abs_base, normalized)
        try:
            if os.path.commonpath([os.path.normcase(os.path.abspath(abs_path)),
                                   os.path.normcase(abs_base)]) != os.path.normcase(abs_base):
                return ""
        except ValueError:
            return ""
    # نفس صيغة rel(): شرطة مائلة عادية، عشان المفاتيح تتطابق على ويندوز
    return normalized.replace("\\", "/")


# ---------------------------------------------------------------- shared settings (Phase 0)
APP_SETTINGS_DEFAULTS = {
    "version": 1,
    "out_dir": os.path.join(USER_DIR, "Moodle_Downloads"),
    "watch_interval_min": 30,
    "daily_sync_time": "20:00",
    "remind_hours": [48, 24, 6],
    "overdue_repeat_h": 24,
    "courses": "",
    "channels": {
        "windows_toast": True,
        "sound": "urgent_and_files",
        "in_app_toast": True
    },
    "minimize_to_tray": True,
    "browser": "firefox",
    "threads": 4,
    "max_size_mb": 0,
    "skip_exts": "",
    "ask_filter": True,
    "check_updates": False,
    "auto_open": True
}


def _load_json(name, default):
    try:
        with open(os.path.join(data_dir(), name), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _atomic_write_json(path, data, retries=8):
    """كتابة ذرّية آمنة مع threads: ملف مؤقت فريد + قفل + إعادة محاولة (ويندوز/أنتي فايروس)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for attempt in range(retries):
        payload = None
        try:
            payload = json.dumps(data, ensure_ascii=False, indent=1)
        except RuntimeError:             # dictionary changed size during iteration
            time.sleep(0.05)
            continue
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with _IO_LOCK:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(payload)
                os.replace(tmp, path)
            return True
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
            time.sleep(0.1 * (attempt + 1))
    return False


def _save_json(name, data):
    path = os.path.join(data_dir(), name)
    if not _atomic_write_json(path, data):
        print(f"   ! تعذّر حفظ {name} (هيتحفظ في المرة الجاية)")


def load_app_settings():
    """Load application settings from app_settings.json with defaults."""
    return _load_json(APP_SETTINGS_NAME, dict(APP_SETTINGS_DEFAULTS))


def save_app_settings(settings):
    """Save application settings to app_settings.json."""
    if "version" not in settings:
        settings["version"] = 1
    _save_json(APP_SETTINGS_NAME, settings)


def watch_interval_min():
    """Get watch interval from CLI args or app settings."""
    if ARGS and hasattr(ARGS, "watch_interval_min") and ARGS.watch_interval_min is not None:
        return int(ARGS.watch_interval_min)
    settings = load_app_settings()
    return int(settings.get("watch_interval_min", 30))


def remind_ladder():
    """Get remind hours ladder from app settings or CLI args."""
    if ARGS and hasattr(ARGS, "remind_hours") and ARGS.remind_hours:
        try:
            vals = [float(x) for x in str(ARGS.remind_hours).split(",") if x.strip()]
            if vals:
                return sorted(set(vals), reverse=True)
        except ValueError:
            pass
    settings = load_app_settings()
    ladder = settings.get("remind_hours", [48, 24, 6])
    return [float(x) for x in ladder]


def channels():
    """Get notification channels from app settings."""
    settings = load_app_settings()
    return settings.get("channels", {
        "windows_toast": True,
        "sound": "urgent_and_files",
        "in_app_toast": True
    })


def get_out_dir():
    """Get output directory from CLI args or app settings."""
    if ARGS and hasattr(ARGS, "out") and ARGS.out:
        return ARGS.out
    settings = load_app_settings()
    return settings.get("out_dir", os.path.join(
        USER_DIR, "Moodle_Downloads"))


def get_threads():
    """Get thread count from CLI args or app settings."""
    if ARGS and hasattr(ARGS, "threads") and ARGS.threads > 0:
        return ARGS.threads
    settings = load_app_settings()
    return settings.get("threads", 4)


def get_max_size_mb():
    if ARGS and hasattr(ARGS, "max_size_mb") and ARGS.max_size_mb >= 0:
        return ARGS.max_size_mb
    settings = load_app_settings()
    return settings.get("max_size_mb", 0)


def get_skip_exts():
    if ARGS and hasattr(ARGS, "skip_exts"):
        return ARGS.skip_exts
    settings = load_app_settings()
    return settings.get("skip_exts", "")


def get_ask_filter():
    if ARGS and hasattr(ARGS, "no_prompt"):
        return not ARGS.no_prompt
    settings = load_app_settings()
    return settings.get("ask_filter", True)


def get_browser():
    if ARGS and hasattr(ARGS, "browser") and ARGS.browser:
        return ARGS.browser
    settings = load_app_settings()
    return settings.get("browser", "firefox")


def get_daily_sync_time():
    settings = load_app_settings()
    return settings.get("daily_sync_time", "20:00")


def get_overdue_repeat_h():
    settings = load_app_settings()
    return settings.get("overdue_repeat_h", 24)


# ---------------------------------------------------------------- data dir
def data_dir():
    """
    مجلد بيانات الأسكربت (ملفات الـ state، السجلات logs، الجلسات، التنبيهات).
    يقع في e:\\sut\\.moodle_data بعيداً عن مجلد ملفات المواد.
    """
    if ARGS and getattr(ARGS, "data_dir", None):
        d = ARGS.data_dir
    else:
        d = os.path.join(USER_DIR, ".moodle_data")
    os.makedirs(d, exist_ok=True)
    return d


def _migrate_metadata_files():
    d = data_dir()
    if not ARGS or not getattr(ARGS, "out", None):
        return
    metadata_names = [
        STATE_NAME, STATE_NAME + ".tmp", ".session_cookie.json", ".deadlines.json",
        ".notify_state.json", "last_sync_new.txt", "sync.log", "keepalive.log",
        "moodle_deadlines.ics",
    ]
    for fn in metadata_names:
        src = os.path.join(ARGS.out, fn)
        dst = os.path.join(d, fn)
        if os.path.exists(src) and src != dst:
            if not os.path.exists(dst):
                try:
                    shutil.move(src, dst)
                except Exception:
                    pass
            else:
                try:
                    os.remove(src)
                except Exception:
                    pass
    root_dir = APP_DIR
    ff_src = os.path.join(root_dir, ".firefox_profile")
    ff_dst = os.path.join(d, "firefox_profile")
    if os.path.isdir(ff_src) and ff_src != ff_dst:
        if not os.path.exists(ff_dst):
            try:
                shutil.move(ff_src, ff_dst)
            except Exception:
                pass
        else:
            try:
                shutil.rmtree(ff_src)
            except Exception:
                pass


# ---------------------------------------------------------------- helpers
def clean(name, maxlen=120):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "untitled")[:maxlen].rstrip(" .") or "untitled"


def die(msg):
    print(f"\n[!] {msg}")
    sys.exit(1)


def rel(path):
    return os.path.relpath(path, ARGS.out).replace("\\", "/")


def filename_from(resp):
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd, re.I)
    if m:
        return clean(unquote(m.group(1)))
    m = re.search(r'filename="?([^";]+)"?', cd, re.I)
    if m:
        return clean(m.group(1))
    return clean(unquote(os.path.basename(urlparse(resp.url).path)))


class Tee:
    def __init__(self, orig, f):
        self.orig, self.f = orig, f

    def write(self, t):
        if self.orig:
            try:
                self.orig.write(t)
            except Exception:
                pass
        self.f.write(t)
        self.f.flush()

    def flush(self):
        if self.orig:
            try:
                self.orig.flush()
            except Exception:
                pass
        self.f.flush()


def setup_log(name="sync.log"):
    d = data_dir()
    f = open(os.path.join(d, name), "a", encoding="utf-8")
    sys.stdout = Tee(sys.stdout, f)
    print(f"\n######## {datetime.datetime.now():%Y-%m-%d %H:%M:%S} ########")


# ---------------------------------------------------------------- auth
PROVIDED = ""


def session_file():
    return os.path.join(data_dir(), ".session_cookie.json")


def load_saved():
    try:
        with open(session_file(), encoding="utf-8") as f:
            encrypted_data = f.read()
        decrypted_data = _decrypt_session(encrypted_data)
        d = json.loads(decrypted_data)
        return d if d.get("name") and d.get("value") else None
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def store_session(name, value):
    os.makedirs(data_dir(), exist_ok=True)
    session_data = {"name": name, "value": value, "origin_env": PROVIDED}
    session_json = json.dumps(session_data)
    encrypted_data = _encrypt_session(session_json)
    with open(session_file(), "w", encoding="utf-8") as f:
        f.write(encrypted_data)


def save_session():
    if ARGS.cookie_file:
        return
    cur = [c for c in s.cookies
           if c.name.startswith("MoodleSession") and HOST in (c.domain or "")]
    if cur:
        store_session(cur[-1].name, cur[-1].value)


def note_failure(msg):
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(os.path.join(data_dir(), "last_sync_new.txt"), "w", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M}\nفشلت المزامنة: {msg}\n")
    except OSError:
        pass


def init_auth(args):
    """الأولوية: كوكي جديد مُدخل (--session / MOODLE_SESSION) > الكوكي المحفوظ."""
    global PROVIDED
    _migrate_metadata_files()
    if args.cookie_file:
        jar = MozillaCookieJar(args.cookie_file)
        jar.load(ignore_discard=True, ignore_expires=True)
        s.cookies.update(jar)
        return
    PROVIDED = args.session or os.environ.get("MOODLE_SESSION") or ""
    saved = load_saved()
    if PROVIDED and (not saved or saved.get("origin_env") != PROVIDED):
        name, _, v = PROVIDED.partition("=")
        if not v:
            name, v = "MoodleSession", PROVIDED
    elif saved:
        name, v = saved["name"], saved["value"]
    else:
        die("مفيش جلسة محفوظة. شغّل:  py moodle_downloader.py --browser-login\n"
            "   أو استخدم --session / MOODLE_SESSION / --cookie-file")
    s.cookies.set(name, v, domain=HOST, path="/")


# ---------------------------------------------------------------- HTTP (Phase 2 health)
def get(url, **kw):
    r = None
    for attempt in range(3):
        try:
            r = s.get(url, timeout=60, **kw)
            if "/login/index.php" in r.url or "microsoftonline.com" in r.url:
                r.close()
                r = None
                msg = ("الجلسة انتهت. شغّل:  py moodle_downloader.py --browser-login  "
                       "(أو هات كوكي جديد بـ --session). اللي اتحمّل محفوظ وهيكمّل من مكانه.")
                note_failure(msg)
                dispatch({
                    "key": "session_fail",
                    "title": "Moodle: لازم تسجّل دخول",
                    "body": "الجلسة انتهت. افتح moodle_gui واضغط تسجيل الدخول.",
                    "cooldown_h": 12,
                })
                die(msg)
            return r
        except requests.RequestException as e:
            if attempt == 2:
                dispatch({
                    "key": "network_fail",
                    "title": "Moodle: خطأ في الشبكة",
                    "body": f"فشل الاتصال بعد 3 محاولات: {e}",
                    "cooldown_h": 1,
                })
                raise
            print(f"   retry ({e})")
            time.sleep(2)


def ping():
    r = None
    try:
        r = get(f"{BASE}/my/")
        if re.search(r'"sesskey":"\w+"', r.text):
            print("[ping] الجلسة حيّة")
            save_session()
            clear_notice("session_fail")
            check_deadlines(refresh=True)
        else:
            msg = "الصفحة اتفتحت لكن مش باين إنك مسجّل دخول. جدّد الجلسة بـ --browser-login"
            note_failure(msg)
            dispatch({
                "key": "session_fail",
                "title": "Moodle: لازم تسجّل دخول",
                "body": "الجلسة انتهت. افتح moodle_gui واضغط تسجيل الدخول.",
                "cooldown_h": 12,
            })
            die(msg)
    except requests.RequestException as e:
        dispatch({
            "key": "network_fail",
            "title": "Moodle: خطأ في الشبكة",
            "body": str(e)[:200],
            "cooldown_h": 1,
        })
        raise
    finally:
        if r is not None:
            r.close()


# ---------------------------------------------------------------- session encryption
try:
    from cryptography.fernet import Fernet
    _ENCRYPTION_AVAILABLE = True
except ImportError:
    _ENCRYPTION_AVAILABLE = False


def _get_encryption_key():
    if not _ENCRYPTION_AVAILABLE:
        return None
    try:
        import platform
        import hashlib
        machine_id = f"{platform.node()}-{platform.machine()}-{platform.processor()}"
        # sha256 gives 32 bytes → base64url-encode to get a valid 44-char Fernet key
        key_material = hashlib.sha256(machine_id.encode()).digest()  # 32 raw bytes
        import base64
        return base64.urlsafe_b64encode(key_material)  # 44 chars — correct Fernet key
    except Exception:
        return None


def _encrypt_session(data):
    if not _ENCRYPTION_AVAILABLE:
        return data
    key = _get_encryption_key()
    if key is None:
        return data
    try:
        f = Fernet(key)
        return f.encrypt(data.encode()).decode()
    except Exception:
        return data


def _decrypt_session(encrypted_data):
    if not _ENCRYPTION_AVAILABLE:
        return encrypted_data
    key = _get_encryption_key()
    if key is None:
        return encrypted_data
    try:
        f = Fernet(key)
        return f.decrypt(encrypted_data.encode()).decode()
    except Exception:
        return encrypted_data


# ---------------------------------------------------------------- firefox profile
def _find_default_firefox_profile() -> str:
    import configparser
    candidates = []
    if os.name == "nt":
        candidates.append(os.path.join(os.environ.get("APPDATA", ""), "Mozilla", "Firefox"))
    else:
        candidates += [
            os.path.expanduser("~/.mozilla/firefox"),
            os.path.expanduser("~/Library/Application Support/Firefox"),
        ]
    for base in candidates:
        ini = os.path.join(base, "profiles.ini")
        if not os.path.exists(ini):
            continue
        cfg = configparser.ConfigParser()
        try:
            cfg.read(ini, encoding="utf-8")
        except Exception:
            continue
        for section in cfg.sections():
            if not section.startswith("Profile"):
                continue
            if cfg.get(section, "Default", fallback=None) == "1" or \
               cfg.get(section, "Name", fallback="").lower() in ("default", "default-release"):
                path = cfg.get(section, "Path", fallback=None)
                if not path:
                    continue
                is_relative = cfg.get(section, "IsRelative", fallback="1") == "1"
                full = os.path.join(base, path) if is_relative else path
                if os.path.isdir(full):
                    return full
    return None


def _get_firefox_profile_dir() -> str:
    pdir = os.path.join(data_dir(), "firefox_profile")
    os.makedirs(pdir, exist_ok=True)
    for lock in ("parent.lock", "lock", ".parentlock"):
        lp = os.path.join(pdir, lock)
        if os.path.exists(lp):
            try:
                os.remove(lp)
            except Exception:
                pass
    seed_flag = os.path.join(pdir, ".seeded")
    if not os.path.exists(seed_flag):
        try:
            def_prof = _find_default_firefox_profile()
            if def_prof and os.path.isdir(def_prof):
                import shutil
                for fn in ("cookies.sqlite", "logins.json", "key4.db", "cert9.db"):
                    sfp = os.path.join(def_prof, fn)
                    dfp = os.path.join(pdir, fn)
                    if os.path.exists(sfp) and not os.path.exists(dfp):
                        try:
                            shutil.copy2(sfp, dfp)
                        except Exception:
                            pass
            with open(seed_flag, "w", encoding="utf-8") as f:
                f.write("1")
        except Exception:
            pass
    return pdir


def browser_login():
    global PROVIDED
    PROVIDED = ARGS.session or os.environ.get("MOODLE_SESSION") or ""
    try:
        from selenium import webdriver
        from selenium.webdriver.common.by import By
    except ImportError:
        die("محتاج مكتبة selenium:  py -m pip install selenium")

    driver = None
    browser_type = (getattr(ARGS, "browser", None) or "firefox").lower()

    if browser_type == "edge":
        try:
            from selenium.webdriver.edge.options import Options as EdgeOptions
            e_opts = EdgeOptions()
            base = os.environ.get("APPDATA") or os.path.expanduser("~")
            pdir = os.path.join(base, "MoodleSync", "edge_profile")
            os.makedirs(pdir, exist_ok=True)
            e_opts.add_argument(f"--user-data-dir={pdir}")
            print(f"[i] جاري فتح Microsoft Edge (بروفايل: {pdir})...")
            driver = webdriver.Edge(options=e_opts)
        except Exception as e:
            print(f"[!] تعذر فتح Edge ({e}) - جاري التحويل لـ Firefox...")
            browser_type = "firefox"

    elif browser_type == "chrome":
        try:
            from selenium.webdriver.chrome.options import Options as ChromeOptions
            c_opts = ChromeOptions()
            base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or os.path.expanduser("~")
            pdir = os.path.join(base, "MoodleSync", "chrome_profile")
            os.makedirs(pdir, exist_ok=True)
            c_opts.add_argument(f"--user-data-dir={pdir}")
            print(f"[i] جاري فتح Google Chrome (بروفايل: {pdir})...")
            driver = webdriver.Chrome(options=c_opts)
        except Exception as e:
            print(f"[!] تعذر فتح Chrome ({e}) - جاري التحويل لـ Firefox...")
            browser_type = "firefox"

    if driver is None:
        from selenium.webdriver.firefox.options import Options as FFOptions
        profile_dir = _get_firefox_profile_dir()
        print(f"[i] جاري فتح Firefox (نافذة عادية - بروفايل دائم: {profile_dir})")
        try:
            ff_opts = FFOptions()
            ff_opts.add_argument("-profile")
            ff_opts.add_argument(profile_dir)
            driver = webdriver.Firefox(options=ff_opts)
        except Exception as e1:
            print(f"[!] تنبيه: تعذر الفتح بالبروفايل المخصص ({e1}) - جاري الفتح ببروفايل مؤقت...")
            try:
                driver = webdriver.Firefox()
            except Exception as e2:
                die(f"معرفتش أفتح متصفح: {e2}\n"
                    "   تأكد إن المتصفح مثبّت، أو جرّب تشغيل: py moodle_downloader.py --browser-login --browser edge")
    cookies, done, errors = [], False, 0
    try:
        driver.get(f"{BASE}/login/index.php")
        print("سجّل دخول بـ Microsoft وأدخل الـ OTP في نافذة Firefox... (مستنّى لحد 10 دقايق)")
        deadline = time.time() + 600
        while time.time() < deadline and not done and errors < 20:
            time.sleep(1)
            try:
                if not driver.window_handles:
                    break
                curr = driver.current_url
                cur_host = urlparse(curr).hostname
                has_logout = bool(driver.find_elements(By.CSS_SELECTOR, "a[href*='logout.php']"))
                is_inner = bool(cur_host == HOST and ("/my" in curr or "/course" in curr) and ("/login" not in curr))
                done = bool(cur_host == HOST and (has_logout or is_inner))
                errors = 0
            except Exception:
                errors += 1
        if done:
            cookies = [c for c in driver.get_cookies() if c["name"].startswith("MoodleSession")]
    finally:
        try:
            driver.quit()
        except Exception:
            pass
    if not done or not cookies:
        die("ماقدرتش ألقط جلسة. حاول تاني وتأكد إنك وصلت للداشبورد قبل ما تقفل النافذة.")
    c = cookies[-1]
    store_session(c["name"], c["value"])
    clear_notice("session_fail")
    print(f"✔ اتحفظت الجلسة في {session_file()}")
    notify("Moodle", "تم تسجيل الدخول وحفظ الجلسة ✔")


# ---------------------------------------------------------------- state
def state_path():
    return os.path.join(data_dir(), STATE_NAME)


def load_state():
    global STATE
    _migrate_metadata_files()
    if not ARGS.force:
        try:
            with open(state_path(), encoding="utf-8") as f:
                STATE = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            pass
    for key, item in STATE["items"].items():
        files = item.get("files", {})
        validated_files = {}
        for rp, sig in files.items():
            validated_rp = validate_and_normalize_path(rp, ARGS.out if ARGS else None)
            if validated_rp:
                validated_files[validated_rp] = sig
                CLAIMED[validated_rp] = key
        item["files"] = validated_files


def save_state():
    if not _atomic_write_json(state_path(), STATE):
        print("   ! تعذّر حفظ الـ state دلوقتي (هيتحفظ مع النشاط التالي)")


def old_sig(key, relpath):
    return STATE["items"].get(key, {}).get("files", {}).get(relpath)


# ---------------------------------------------------------------- saving files
def changed(old, new):
    if not old:
        return False
    if old.get("size") and new.get("size") and old["size"] != new["size"]:
        return True
    if old.get("lm") and new.get("lm") and old["lm"] != new["lm"]:
        return True
    return False


_FILTER_DECISION = None


def ask_user_to_download(fn, size_mb, reason, course=""):
    global _FILTER_DECISION
    if _FILTER_DECISION == "a":
        return True
    if _FILTER_DECISION == "s":
        return False
    if getattr(ARGS, "no_prompt", False):
        return False
    if os.environ.get("MOODLE_GUI") == "1":
        payload = json.dumps({
            "fn": fn,
            "size_mb": round(size_mb, 1) if size_mb else None,
            "reason": reason,
            "course": course
        }, ensure_ascii=False)
        with _LOCK:
            print(f"@@PROMPT@@:{payload}", flush=True)
            try:
                ans = sys.stdin.readline().strip().lower()
            except Exception:
                ans = "n"
        if ans == "a":
            _FILTER_DECISION = "a"
            return True
        if ans == "s":
            _FILTER_DECISION = "s"
            return False
        return ans in ("y", "yes", "1", "true")
    if sys.stdin and sys.stdin.isatty():
        size_str = f"{size_mb:.1f} MB" if size_mb else "غير محدد"
        prompt_msg = (
            f"\n[?] تم اكتشاف ملف يتطابق مع الفلتر:\n"
            f"    الملف: {fn}\n"
            f"    المادة: {course or 'Moodle'}\n"
            f"    الحجم: {size_str} — {reason}\n"
            f"    هل تريد تنزيله؟ [y: نعم / n: لا / a: نعم للكل / s: تخطي الكل] (افتراضي: n): "
        )
        try:
            choice = input(prompt_msg).strip().lower()
        except (EOFError, KeyboardInterrupt):
            choice = "s"
        if choice == "a":
            _FILTER_DECISION = "a"
            return True
        if choice == "s":
            _FILTER_DECISION = "s"
            return False
        return choice in ("y", "yes", "1")
    return False


def save_response(resp, folder, key, display_name=None):
    os.makedirs(folder, exist_ok=True)
    fn = filename_from(resp)
    if display_name:
        fn = clean(display_name, 120) + os.path.splitext(fn)[1]
    path = os.path.join(folder, fn)
    rp = rel(path)
    with _LOCK:
        owner = CLAIMED.get(rp)
        if owner and owner != key:
            base, ext = os.path.splitext(fn)
            path = os.path.join(folder, f"{base} ({key.split(':')[1]}){ext}")
            rp = rel(path)
        CLAIMED[rp] = key

    cl = resp.headers.get("Content-Length")
    size_mb = (int(cl) / (1024 * 1024)) if (cl and cl.isdigit()) else None
    course_name = os.path.basename(os.path.dirname(os.path.dirname(path))) if os.sep in path else ""

    filter_reason = None
    if size_mb and get_max_size_mb() > 0 and size_mb > get_max_size_mb():
        filter_reason = f"حجم الملف ({size_mb:.1f} MB) يتجاوز الحد الأقصى ({get_max_size_mb()} MB)"
    elif get_skip_exts():
        exts = [e.strip().lower() for e in get_skip_exts().split(",") if e.strip()]
        matched_ext = next((e for e in exts if fn.lower().endswith(e)), None)
        if matched_ext:
            filter_reason = f"امتداد الملف ({matched_ext}) ضمن قائمة التخطي"

    if filter_reason:
        should_download = ask_user_to_download(fn, size_mb, filter_reason, course=course_name)
        if not should_download:
            with _LOCK:
                print(f"   ~ تم تخطي الملف باختيارك: {fn} ({filter_reason})")
            resp.close()
            return None, None
        else:
            with _LOCK:
                print(f"   + [بموافقتك - جاري التنزيل]: {fn} ({filter_reason})")

    sig = {"size": int(cl) if cl and cl.isdigit() else None,
           "lm": resp.headers.get("Last-Modified")}
    exists = os.path.exists(path) and os.path.getsize(path) > 0
    old = old_sig(key, rp)

    if exists and not ARGS.force:
        if not (ARGS.check_updates and changed(old, sig)):
            resp.close()
            with _LOCK:
                STATS["skipped"] += 1
                print(f"   = {os.path.basename(path)}")
            return rp, (old or sig)
        status = "updated"
    else:
        status = "new"

    tmp = path + ".part"
    with open(tmp, "wb") as f:
        for chunk in resp.iter_content(1 << 16):
            f.write(chunk)
    os.replace(tmp, path)
    if not sig["size"]:
        sig["size"] = os.path.getsize(path)
    with _LOCK:
        STATS[status] += 1
        NEW_FILES.append((status, rp))
        print(f"   + {'(محدّث) ' if status == 'updated' else ''}{os.path.basename(path)}")
    _progress("file", label=os.path.basename(path),
              done=STATS["new"] + STATS["updated"], total=0,
              bytes=sig["size"] or 0, file_bytes=sig["size"] or 0)
    resp.close()
    return rp, sig


def write_text(path, content, key):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    rp = rel(path)
    with _LOCK:
        CLAIMED[rp] = key
    h = hashlib.md5(content.encode("utf-8")).hexdigest()
    status = "new"
    if os.path.exists(path) and not ARGS.force:
        with open(path, encoding="utf-8") as f:
            if hashlib.md5(f.read().encode("utf-8")).hexdigest() == h:
                with _LOCK:
                    STATS["skipped"] += 1
                    print(f"   = {os.path.basename(path)}")
                return rp, {"hash": h}
        status = "updated"
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    with _LOCK:
        STATS[status] += 1
        NEW_FILES.append((status, rp))
        print(f"   + {'(محدّث) ' if status == 'updated' else ''}{os.path.basename(path)}")
    return rp, {"hash": h}


def download_links(links, folder, key, files, display_name=None):
    def _fetch_one(u, d_name):
        if d_name is None and not ARGS.force and not ARGS.check_updates:
            guess = os.path.join(folder, clean(unquote(os.path.basename(urlparse(u).path))))
            if os.path.exists(guess) and os.path.getsize(guess) > 0:
                with _LOCK:
                    STATS["skipped"] += 1
                    files[rel(guess)] = old_sig(key, rel(guess)) or {}
                    CLAIMED.setdefault(rel(guess), key)
                return
        try:
            fr = get(u, stream=True)
            if "text/html" in fr.headers.get("Content-Type", ""):
                fr.close()
                return
            try:
                rp, sig = save_response(fr, folder, key, d_name)
                if rp and sig:
                    with _LOCK:
                        files[rp] = sig
            finally:
                fr.close()
        except Exception as err:
            with _LOCK:
                STATS["failed"] += 1
                print(f"   ! خطأ في تحميل {u}: {err}")

    threads = get_threads()
    if len(links) > 1 and threads > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(len(links), threads)) as pool:
            futures = [pool.submit(_fetch_one, u, display_name if (len(links) == 1) else None) for u in links]
            for f in futures:
                try:
                    f.result()
                except Exception:
                    pass
    else:
        for u in links:
            _fetch_one(u, display_name if (len(links) == 1) else None)
            time.sleep(0.1)


# ---------------------------------------------------------------- courses
def list_courses():
    r = get(f"{BASE}/my/courses.php")
    try:
        html = r.text
        courses = {}
    finally:
        r.close()

    m = re.search(r'"sesskey":"(\w+)"', html)
    if m:
        method = "core_course_get_enrolled_courses_by_timeline_classification"
        payload = [{
            "index": 0, "methodname": method,
            "args": {"offset": 0, "limit": 0, "classification": "all",
                     "sort": "fullname", "customfieldname": "",
                     "customfieldvalue": ""},
        }]
        try:
            rr = s.post(
                f"{BASE}/lib/ajax/service.php?sesskey={m.group(1)}&info={method}",
                json=payload, timeout=60)
            data = rr.json()[0]
            if not data.get("error"):
                for c in data["data"]["courses"]:
                    courses[int(c["id"])] = html_lib.unescape(c["fullname"])
        except Exception as e:
            print(f"[i] AJAX فشل ({e}), هجرب scraping")

    if not courses:
        soup = BeautifulSoup(html, "html.parser")
        for a in soup.find_all("a", href=True):
            mm = re.search(r"/course/view\.php\?id=(\d+)", a["href"])
            if mm:
                courses.setdefault(int(mm.group(1)),
                                   a.get_text(strip=True) or f"course_{mm.group(1)}")
    return courses


# ---------------------------------------------------------------- parsing course page
def section_of(a):
    for p in a.parents:
        if not hasattr(p, "get"):
            continue
        n = p.get("data-sectionname")
        if n:
            return n
        classes = p.get("class") or []
        if p.name == "li" and "section" in classes:
            t = p.select_one(".sectionname, h3")
            if t:
                return t.get_text(" ", strip=True)
            if p.get("aria-label"):
                return p["aria-label"]
    return "General"


def parse_course(html):
    soup = BeautifulSoup(html, "html.parser")
    title = None
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(" ", strip=True)

    acts = {}
    for a in soup.find_all("a", href=True):
        m = MOD_RE.search(a["href"])
        if not m:
            continue
        kind, cmid = m.group(1), m.group(2)
        inst = a.select_one(".instancename")
        name = None
        if inst:
            for sp in inst.select(".accesshide"):
                sp.extract()
            name = inst.get_text(" ", strip=True)
        if cmid not in acts:
            acts[cmid] = {"cmid": cmid, "kind": kind,
                          "url": urljoin(BASE, a["href"]),
                          "name": name or a.get_text(" ", strip=True),
                          "section": section_of(a)}
        elif name and not acts[cmid]["name"]:
            acts[cmid]["name"] = name
    return title, list(acts.values())


# ---------------------------------------------------------------- html pages (page / book)
def main_region(soup):
    region = (soup.select_one("#region-main [role=main]")
              or soup.select_one("#region-main")
              or soup.body or soup)
    for t in region.select("script, style, nav, form, button, "
                           ".activity-navigation, .navtop, .navbottom"):
        t.decompose()
    return region


def wrap_html(title, inner):
    return ("<!doctype html>\n<html><head><meta charset='utf-8'>"
            f"<title>{html_lib.escape(title)}</title>"
            "<style>body{max-width:900px;margin:2em auto;padding:0 1em;"
            "font-family:Segoe UI,Arial,sans-serif;line-height:1.6}"
            "img{max-width:100%}table{border-collapse:collapse}"
            "td,th{border:1px solid #ccc;padding:4px 8px}</style></head><body>"
            f"<h1>{html_lib.escape(title)}</h1>{inner}</body></html>")


def localize_images(root, folder, base_name, key, files):
    for img in root.find_all("img"):
        src = img.get("src", "")
        if "pluginfile.php" not in src:
            continue
        fr = get(urljoin(BASE, src.replace("&amp;", "&")), stream=True)
        if "text/html" in fr.headers.get("Content-Type", ""):
            fr.close()
            continue
        rp, sig = save_response(fr, os.path.join(folder, f"{base_name}_files"), key)
        files[rp] = sig
        img["src"] = f"{base_name}_files/{quote(os.path.basename(rp))}"


def handle_page(soup, act, folder, key):
    region = main_region(soup)
    files = {}
    name = clean(act["name"], 120)
    localize_images(region, folder, name, key, files)
    links = [urljoin(BASE, a["href"].replace("&amp;", "&"))
             for a in region.find_all("a", href=True) if "pluginfile.php" in a["href"]]
    download_links(links, folder, key, files)
    inner = re.sub(r"sesskey=\w+", "sesskey=", region.decode_contents())
    rp, sig = write_text(os.path.join(folder, name + ".html"),
                         wrap_html(act["name"], inner), key)
    files[rp] = sig
    return files


def handle_book(soup, act, folder, key):
    cmid, name = act["cmid"], clean(act["name"], 120)
    inner = None
    try:
        pr = get(f"{BASE}/mod/book/tool/print/index.php?id={cmid}")
        try:
            if "text/html" in pr.headers.get("Content-Type", ""):
                reg = main_region(BeautifulSoup(pr.content, "html.parser"))
                if not reg.select(".errorbox, .alert-danger") and len(reg.get_text(strip=True)) > 300:
                    inner = reg.decode_contents()
        finally:
            pr.close()
    except SystemExit:
        raise
    except Exception:
        pass
    if inner is None:
        urls = []
        for a in soup.select("a[href*='mod/book/view.php'][href*='chapterid=']"):
            u = urljoin(BASE, a["href"].replace("&amp;", "&"))
            if u not in urls:
                urls.append(u)
        parts = []
        if urls:
            for u in urls:
                resp = get(u)
                try:
                    cs = BeautifulSoup(resp.content, "html.parser")
                finally:
                    resp.close()
                c = cs.select_one(".book_content") or main_region(cs)
                for t in c.select("script, style"):
                    t.decompose()
                parts.append(c.decode_contents())
                time.sleep(0.2)
        else:
            c = soup.select_one(".book_content") or main_region(soup)
            parts.append(c.decode_contents())
        inner = "<hr>".join(parts)
    files = {}
    frag = BeautifulSoup(f"<div>{inner}</div>", "html.parser")
    localize_images(frag, folder, name, key, files)
    inner = re.sub(r"sesskey=\w+", "sesskey=", frag.div.decode_contents())
    rp, sig = write_text(os.path.join(folder, name + ".html"),
                         wrap_html(act["name"], inner), key)
    files[rp] = sig
    return files


# ---------------------------------------------------------------- activity handling
def file_links(soup):
    region = soup.select_one("#region-main") or soup
    out = []
    for tag in region.find_all(["a", "object", "embed", "iframe", "source", "img"]):
        for attr in ("href", "data", "src"):
            v = tag.get(attr)
            if v and "pluginfile.php" in v and "/theme_" not in v and "/core_" not in v:
                u = urljoin(BASE, v.replace("&amp;", "&"))
                if u not in out:
                    out.append(u)
    return out


def handle_activity(act, folder, key):
    kind, url, name = act["kind"], act["url"], act["name"]
    r = get(url, stream=True)
    if "text/html" not in r.headers.get("Content-Type", ""):
        try:
            rp, sig = save_response(r, folder, key, name if kind == "resource" else None)
            return {rp: sig}
        finally:
            r.close()
    soup = BeautifulSoup(r.content, "html.parser")
    r.close()
    if kind == "assign":
        track_deadline(key, act, parse_assign(soup))
    if kind == "page":
        return handle_page(soup, act, folder, key)
    if kind == "book":
        return handle_book(soup, act, folder, key)
    if kind == "url":
        a = soup.select_one(".urlworkaround a, #region-main a[href^=http]")
        if not a:
            return None
        line = f"{name}: {a['href']}"
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, "links.txt")
        existing = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        if line not in existing:
            with open(p, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            STATS["new"] += 1
            NEW_FILES.append(("new", f"{rel(p)}  <-  {name}"))
            print(f"   + link: {name}")
        else:
            STATS["skipped"] += 1
        return {rel(p): {}}
    links = file_links(soup)
    if not links:
        print(f"   ! مفيش ملفات في ({kind}): {name}")
        return None
    files = {}
    download_links(links, folder, key, files,
                   display_name=name if (kind == "resource" and len(links) == 1) else None)
    return files or None


def rename_existing(key, act):
    item = STATE["items"].get(key)
    if not item or len(item["files"]) != 1:
        return
    old_rel = next(iter(item["files"]))
    old = os.path.join(ARGS.out, old_rel)
    if not os.path.exists(old):
        return
    new = os.path.join(os.path.dirname(old),
                       clean(act["name"], 120) + os.path.splitext(old)[1])
    new_rel = rel(new)
    if new == old or os.path.exists(new) or CLAIMED.get(new_rel, key) != key:
        return
    os.rename(old, new)
    item["files"][new_rel] = item["files"].pop(old_rel)
    CLAIMED.pop(old_rel, None)
    CLAIMED[new_rel] = key
    print(f"   ~ {os.path.basename(old)}  ->  {os.path.basename(new)}")


def fast_skip(key, act):
    if ARGS.force or ARGS.check_updates or act["kind"] != "resource":
        return False
    item = STATE["items"].get(key)
    if not item or not item.get("files"):
        return False
    validated_paths = []
    for p in item["files"]:
        validated_p = validate_and_normalize_path(p, ARGS.out if ARGS else None)
        if validated_p:
            validated_paths.append(validated_p)
    if validated_paths and all(os.path.exists(os.path.join(ARGS.out, p)) for p in validated_paths):
        if ARGS.rename_existing:
            rename_existing(key, act)
        STATS["skipped"] += 1
        return True
    return False


# ---------------------------------------------------------------- notifications (Phase 1)
TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$n = $x.GetElementsByTagName('text')
$n.Item(0).AppendChild($x.CreateTextNode($env:MDL_T)) | Out-Null
$n.Item(1).AppendChild($x.CreateTextNode($env:MDL_B)) | Out-Null
$audio = $x.CreateElement('audio')
$audio.SetAttribute('src', $env:MDL_A)
$x.SelectSingleNode('/toast').AppendChild($audio) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($x)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('SUT.MoodleSync').Show($toast)
"""


def toast(title, body, audio=None):
    """Windows 10/11 toast عن طريق PowerShell (من غير مكتبات، ومن غير نافذة)."""
    if os.name != "nt":
        print(f"[alert] {title} - {body}")
        return True
    if audio is None:
        audio = "ms-winsoundevent:Notification.Reminder"
    enc = base64.b64encode(TOAST_PS.encode("utf-16-le")).decode()
    env = dict(os.environ, MDL_T=title, MDL_B=body, MDL_A=audio)
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-EncodedCommand", enc],
            env=env, stdin=subprocess.DEVNULL, capture_output=True,
            creationflags=0x08000000, timeout=30)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.decode("utf-8", "replace").strip()[:200])
        return True
    except Exception as e:
        print(f"[!] التنبيه فشل: {e}")
        return False


def notify(title, body):
    if getattr(ARGS, "no_notify", False):
        return
    try:
        toast(title, body)
    except Exception as e:
        print(f"[!] التنبيه فشل: {e}")


def notify_once(key, title, body, cooldown_h=None):
    """Back-compat wrapper: dedupe then dispatch the event (inbox + toast + @@NOTIFY@@)."""
    dispatch({
        "key": key,
        "title": title,
        "body": body,
        "cooldown_h": cooldown_h,
    })


def clear_notice(key):
    st = _load_json(NOTIFY_NAME, {"sent": {}})
    if st.get("sent", {}).pop(key, None) is not None:
        _save_json(NOTIFY_NAME, st)


# ----- file locking helpers (Phase 1)
def _lock_path(name):
    return os.path.join(data_dir(), name + ".lock")


def _locked_json(name, default, fn):
    """Read name via _load_json, run fn(data) -> result, write via _save_json, all under msvcrt lock."""
    def _do():
        data = _load_json(name, default)
        result = fn(data)
        _save_json(name, data)
        return result
    if msvcrt is None:
        return _do()
    lp = _lock_path(name)
    fd = None
    locked = False
    try:
        fd = os.open(lp, os.O_RDWR | os.O_CREAT, 0o644)
        for _ in range(50):               # wait up to ~5s instead of racing the GUI/watcher
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                locked = True
                break
            except OSError:
                time.sleep(0.1)
    except Exception:
        pass
    if not locked:
        if fd is not None:
            try:
                os.close(fd)
            except Exception:
                pass
        return _do()
    try:
        return _do()
    finally:
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


def append_notification(event):
    """Add a notification to the inbox (notifications.json) and return the notification dict."""
    def _fn(data):
        items = data.setdefault("items", [])
        notif_id = str(uuid.uuid4()).replace('-', '')[:12]
        event_key = event.get("key", "")
        if event_key.startswith("overdue:"):
            notif_type = "deadline"
            severity = "urgent"
        elif event_key.startswith("due:"):
            notif_type = "deadline"
            try:
                severity = "urgent" if float(event_key.rsplit(":", 1)[1]) <= 6 else "warning"
            except ValueError:
                severity = "info"
        elif event_key.startswith("files:"):
            notif_type = "files"
            severity = "info"
        elif event_key in ("session_fail", "network_fail"):
            notif_type = "health"
            severity = "urgent"
        elif event_key == "health_ok":
            notif_type = "health"
            severity = "info"
        else:
            notif_type = "health"
            severity = "info"
        notification = {
            "id": notif_id,
            "dedupe_key": event_key,
            "type": notif_type,
            "severity": severity,
            "title": event.get("title", "Moodle Sync"),
            "body": event.get("body", ""),
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
            "read": False,
            "course": "",
            "url": "",
            "path": "",
            "actions": [],
            "details": event.get("details", []),
        }
        if notif_type == "deadline":
            # المفتاح: due:<course id>:<cmid>:<date>:...
            parts = event_key.split(":")
            if len(parts) >= 4:
                dval = _load_json(DEADLINES_NAME, {}).get(f"{parts[1]}:{parts[2]}") or {}
                notification["course"] = dval.get("course", "")
                notification["url"] = dval.get("url", "")
        elif notif_type == "files" and event_key.startswith("files:"):
            notification["path"] = get_out_dir()
        if notif_type == "deadline":
            notification["actions"] = ["open_assignment", "mark_read"]
        elif notif_type == "files":
            notification["actions"] = ["open_folder", "mark_read"]
        elif notif_type == "health":
            if event_key == "session_fail":
                notification["actions"] = ["login"]
            elif event_key == "network_fail":
                notification["actions"] = ["open_log"]
            else:
                notification["actions"] = ["mark_read"]
        items.insert(0, notification)
        if len(items) > 100:
            data["items"] = items[:100]
        return notification
    return _locked_json(NOTIFICATIONS_NAME, {"items": []}, _fn)


def dispatch(event):
    """Dispatch an event: dedupe, append to inbox, show toast, emit @@NOTIFY@@."""
    if "key" in event and "cooldown_h" in event:
        st = _load_json(NOTIFY_NAME, {"sent": {}})
        sent, now = st.setdefault("sent", {}), time.time()
        ts = sent.get(event["key"])
        # cooldown_h=None معناها مرة واحدة بس
        if ts is not None and (event["cooldown_h"] is None or now - ts < event["cooldown_h"] * 3600):
            return None
    notification = append_notification(event)
    ch = channels()
    if ch.get("windows_toast", True) and not getattr(ARGS, "no_notify", False):
        try:
            toast(notification["title"], notification["body"])
        except Exception as e:
            print(f"[!] التنبيه فشل: {e}")
    try:
        notify_json = json.dumps({
            "id": notification["id"],
            "type": notification["type"],
            "severity": notification["severity"],
            "title": notification["title"],
            "body": notification["body"],
            "course": notification["course"],
            "url": notification["url"],
        }, ensure_ascii=False)
        print(f"@@NOTIFY@@:{notify_json}", flush=True)
    except Exception as e:
        print(f"[!] فشل إشعار @@NOTIFY@@: {e}")
    if "key" in event and "cooldown_h" in event:
        st = _load_json(NOTIFY_NAME, {"sent": {}})
        sent, now = st.setdefault("sent", {}), time.time()
        sent[event["key"]] = now
        for k in [k for k, v in sent.items() if now - v > 60 * 86400]:
            del sent[k]
        _save_json(NOTIFY_NAME, st)
    return notification


def notify_new_files():
    """Build one files event after a sync and dispatch it."""
    if not NEW_FILES:
        return
    per = {}
    for _, rp in NEW_FILES:
        c = rp.split("/")[0]
        per[c] = per.get(c, 0) + 1
    n_new = sum(1 for st, _ in NEW_FILES if st == "new")
    n_up = len(NEW_FILES) - n_new
    details = [{"status": st, "relpath": rp} for st, rp in NEW_FILES]
    if len(NEW_FILES) == 1:
        rp = NEW_FILES[0][1]
        body = f"{rp.split('/')[0]} — {os.path.basename(rp)}"
    else:
        body = " • ".join(f"{k[:28]}: {v}" for k, v in per.items())
    title = f"Moodle: {n_new} ملف جديد" + (f" و{n_up} محدّث" if n_up else "")
    dispatch({
        "key": f"files:{datetime.datetime.now():%Y%m%dT%H%M%S}",
        "title": title,
        "body": body[:150],
        "course": "",
        "path": get_out_dir(),
        "details": details,
    })


# ---------------------------------------------------------------- deadlines (Phase 2)
DATE_RE = r"[A-Za-z]+, \d{1,2} [A-Za-z]+ \d{4}, \d{1,2}:\d{2}(?: ?[AaPp][Mm])?"
DATE_FORMATS = ["%A, %d %B %Y, %I:%M %p", "%A, %d %B %Y, %I:%M%p", "%A, %d %B %Y, %H:%M"]


def parse_moodle_date(txt):
    m = re.search(DATE_RE, re.sub(r"\s+", " ", txt or ""))
    if not m:
        return None
    for f in DATE_FORMATS:
        try:
            return datetime.datetime.strptime(m.group(0), f)
        except ValueError:
            continue
    return None


def parse_assign(soup):
    """يطلع موعد التسليم وحالة التسليم من صفحة الـ assignment (واجهة إنجليزي)."""
    info = {"due": None, "submitted": None, "can_submit": False}
    region = soup.select_one("#region-main") or soup
    status_txt = None
    for tr in region.select("tr"):
        th, td = tr.find("th"), tr.find("td")
        if not (th and td):
            continue
        label = th.get_text(" ", strip=True).lower()
        val = td.get_text(" ", strip=True)
        if label.startswith("submission status") and status_txt is None:
            status_txt = val
        elif label.startswith("due date") and info["due"] is None:
            info["due"] = parse_moodle_date(val)
    text = region.get_text(" ", strip=True)
    if info["due"] is None:
        m = re.search(r"Due(?: date)?:?\s*(" + DATE_RE + ")", text)
        if m:
            info["due"] = parse_moodle_date(m.group(1))
    if status_txt:
        low = status_txt.lower()
        if re.search(r"nothing has been submitted|no submission|no attempt|"
                     r"not submitted|draft|reopened", low):
            info["submitted"] = False
        elif "submitted" in low:
            info["submitted"] = True
    info["can_submit"] = bool(
        region.select("a[href*='action=editsubmission'], input[name=action][value=editsubmission]")
        or re.search(r"Add submission|Edit submission", text))
    return info


def track_deadline(key, act, info):
    with _LOCK:
        if info["due"]:
            DEADLINE_UPDATES[key] = {
                "name": act["name"], "course": act.get("course", ""), "url": act["url"],
                "due": info["due"].isoformat(timespec="minutes"),
                "pending": bool(info["submitted"] is False and info["can_submit"])}
        else:
            DEADLINE_UPDATES[key] = None


def flush_deadlines():
    with _LOCK:
        updates = dict(DEADLINE_UPDATES)
        DEADLINE_UPDATES.clear()
    if not updates:
        return
    d = _load_json(DEADLINES_NAME, {})
    for k, v in updates.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    cutoff = datetime.datetime.now() - datetime.timedelta(days=7)
    kept = {}
    for k, v in d.items():
        try:
            if datetime.datetime.fromisoformat(v["due"]) > cutoff:
                kept[k] = v
        except Exception:
            kept[k] = v
    _save_json(DEADLINES_NAME, kept)


def _thresholds():
    if ARGS and hasattr(ARGS, "remind_hours") and ARGS.remind_hours:
        raw = str(ARGS.remind_hours)
        if raw in ("48,6", "48, 6"):
            return [48.0, 24.0, 6.0]
        try:
            vals = sorted({float(x) for x in raw.split(",") if x.strip()}, reverse=True)
            if vals:
                return vals
        except ValueError:
            pass
    return remind_ladder()


def _fmt_remaining(hours):
    if hours < 1:
        return f"{max(1, int(hours * 60))} دقيقة"
    if hours < 48:
        return f"{int(round(hours))} ساعة"
    return f"{int(hours // 24)} يوم"


def load_ignored_deadlines():
    """مفاتيح التسليمات اللي المستخدم علّمها "مش مطلوبة" (من الواجهة)."""
    data = _load_json(DEADLINE_PREFS_NAME, {})
    ign = data.get("not_required", {}) if isinstance(data, dict) else {}
    return set(ign.keys()) if isinstance(ign, dict) else set()


def check_deadlines(refresh=False):
    """ينبّه قبل موعد أي تسليم لسه ما اتسلّمش. refresh=True يعيد فحص الحالة من الموقع."""
    items = _load_json(DEADLINES_NAME, {})
    thr = _thresholds()
    now = datetime.datetime.now()
    dirty = False
    max_thr = max(thr) if thr else 48.0
    ignored = load_ignored_deadlines()
    for key, d in list(items.items()):
        try:
            due = datetime.datetime.fromisoformat(d["due"])
        except Exception:
            continue
        hours = (due - now).total_seconds() / 3600
        is_pending = bool(d.get("pending")) and key not in ignored
        is_overdue = hours <= 0
        if not is_pending:
            for lvl in thr:
                clear_notice(f"due:{key}:{d['due']}:{lvl:g}")
            clear_notice(f"overdue:{key}:{d['due']}:{due:%Y-%m-%d}")
            continue
        if hours > max_thr and not is_overdue:
            continue
        use_cache = False
        if refresh:
            cache_time = d.get("_cache_time", 0)
            if cache_time and (time.time() - cache_time) < 1800 and hours > 6 and not is_overdue:
                use_cache = True
        if use_cache:
            cached_info = d.get("_cache", {})
            if cached_info:
                if cached_info.get("due"):
                    cached_due = datetime.datetime.fromisoformat(cached_info["due"])
                    if cached_due != due:
                        due = cached_due
                        d["due"] = cached_due.isoformat(timespec="minutes")
                        hours = (due - now).total_seconds() / 3600
                        is_overdue = hours <= 0
                d["pending"] = bool(cached_info.get("submitted") is False and cached_info.get("can_submit"))
                is_pending = d["pending"]
                dirty = True
                if not is_pending:
                    continue
        else:
            # Skip invalid URLs (test data, malformed entries)
            url = d.get("url", "")
            if not url or not url.startswith(("http://", "https://")):
                continue
            try:
                resp = get(url)
            except requests.RequestException:
                continue
            try:
                info = parse_assign(BeautifulSoup(resp.content, "html.parser"))
            finally:
                resp.close()
            if info["due"]:
                d["due"] = info["due"].isoformat(timespec="minutes")
                due = info["due"]
                hours = (due - now).total_seconds() / 3600
                is_overdue = hours <= 0
            d["pending"] = bool(info["submitted"] is False and info["can_submit"])
            is_pending = d["pending"]
            d["_cache"] = {"due": d["due"], "submitted": info["submitted"], "can_submit": info["can_submit"]}
            d["_cache_time"] = time.time()
            dirty = True
            if not is_pending:
                continue
        if is_overdue:
            dkey = f"overdue:{key}:{d['due']}:{due:%Y-%m-%d}"
            notify_once(dkey,
                        f"⏰ تم تجاوز الموعد: {d.get('name', '')}"[:60],
                        f"{d.get('course', '')} — تم تجاوز موعد التسليم ({due:%a %d %b %H:%M}) ولسه ما سلّمتش",
                        cooldown_h=int(get_overdue_repeat_h()))
        else:
            level = min(t for t in thr if hours <= t)
            dkey = f"due:{key}:{d['due']}:{level:g}"
            notify_once(dkey,
                        f"⏰ تسليم قريب: {d.get('name', '')}"[:60],
                        f"{d.get('course', '')} — باقي {_fmt_remaining(hours)} "
                        f"(ينتهي {due:%a %d %b %H:%M}) ولسه ما سلّمتش",
                        cooldown_h=None)
    if dirty:
        with _LOCK:
            _save_json(DEADLINES_NAME, items)


def show_deadlines():
    items = _load_json(DEADLINES_NAME, {})
    now = datetime.datetime.now()
    ignored = load_ignored_deadlines()
    rows = sorted(((datetime.datetime.fromisoformat(v["due"]), v) for k, v in items.items()
                   if k not in ignored), key=lambda x: x[0])
    pend = [(d, v) for d, v in rows if v.get("pending") and d > now]
    if not pend:
        print("مفيش تسليمات معلّقة 🎉")
        return
    print("تسليمات لسه ما اتسلّمتش:")
    for d, v in pend:
        h = (d - now).total_seconds() / 3600
        print(f"  {d:%a %d %b %H:%M}  (باقي {_fmt_remaining(h)})  {v['course'][:30]} / {v['name']}")


def _ics_escape(txt):
    return (str(txt or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r", "").replace("\n", "\\n"))


def export_ics(path=None):
    """يصدّر مواعيد التسليم المعلّقة إلى ملف تقويم .ics"""
    items = _load_json(DEADLINES_NAME, {})
    now = datetime.datetime.now()
    out = path or os.path.join(data_dir(), "moodle_deadlines.ics")
    stamp = datetime.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//SUT Moodle Sync//AR", "CALSCALE:GREGORIAN"]
    count = 0
    ignored = load_ignored_deadlines()
    for key, v in items.items():
        if key in ignored:
            continue
        try:
            due = datetime.datetime.fromisoformat(v["due"])
        except Exception:
            continue
        if not v.get("pending") or due < now:
            continue
        start = due - datetime.timedelta(minutes=30)
        uid = hashlib.md5(str(key).encode("utf-8")).hexdigest() + "@moodle-sync"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start:%Y%m%dT%H%M%S}",
            f"DTEND:{due:%Y%m%dT%H%M%S}",
            f"SUMMARY:{_ics_escape('تسليم: ' + v.get('name', ''))}",
            f"DESCRIPTION:{_ics_escape(v.get('course', '') + chr(10) + v.get('url', ''))}",
            "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Reminder",
            "TRIGGER:-PT6H", "END:VALARM",
            "END:VEVENT",
        ]
        count += 1
    lines.append("END:VCALENDAR")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(lines) + "\r\n")
    print(f"تم تصدير {count} موعد إلى: {out}")


# ---------------------------------------------------------------- report
def write_report():
    now = f"{datetime.datetime.now():%Y-%m-%d %H:%M}"
    lines = [f"مزامنة {now}",
             f"جديد: {STATS['new']} | محدّث: {STATS['updated']} | "
             f"متخطّى: {STATS['skipped']} | فشل: {STATS['failed']}", ""]
    if NEW_FILES:
        for status, rp in NEW_FILES:
            lines.append(f"[{'محدّث' if status == 'updated' else 'جديد'}] {rp}")
    else:
        lines.append("مفيش جديد.")
    with open(os.path.join(data_dir(), "last_sync_new.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n" + "=" * 50)
    print("\n".join(lines))
    print("=" * 50)


# ---------------------------------------------------------------- scheduler (Windows) (Phase 3)
def _build_task_xml(exe, script, extra_args, trigger_xml):
    arg_str = html_lib.escape(subprocess.list2cmdline(([script] if script else []) + extra_args), quote=False)
    exe = html_lib.escape(exe, quote=False)
    import getpass
    user = html_lib.escape(os.environ.get("USERDOMAIN", "") + "\\" + getpass.getuser(), quote=False)
    return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Moodle Sync background task</Description></RegistrationInfo>
  <Triggers>{trigger_xml}</Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings><StopOnIdleEnd>true</StopOnIdleEnd><RestartOnIdle>false</RestartOnIdle></IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec><Command>{exe}</Command><Arguments>{arg_str}</Arguments></Exec>
  </Actions>
</Task>'''


def _daily_trigger(st_time, today):
    return (f'<CalendarTrigger><StartBoundary>{today}T{st_time}:00</StartBoundary>'
            f'<Enabled>true</Enabled><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>'
            f'</CalendarTrigger>')


def _minutely_trigger(minutes, today):
    return (f'<CalendarTrigger><StartBoundary>{today}T00:00:00</StartBoundary>'
            f'<Repetition><Interval>PT{minutes}M</Interval><Duration>P1D</Duration>'
            f'<StopAtDurationEnd>false</StopAtDurationEnd></Repetition><Enabled>true</Enabled><ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>'
            f'</CalendarTrigger>')


def _write_xml_file(name, xml):
    path = os.path.join(data_dir(), name)
    with open(path, "w", encoding="utf-16") as f:     # لازم يطابق encoding="UTF-16" في الملف
        f.write(xml)
    return path


def _run_schtasks(cmd):
    return subprocess.run(cmd, capture_output=True)


def install_schedule(t):
    if os.name != "nt":
        die("الجدولة التلقائية مدعومة على Windows بس. على Linux/Mac استخدم cron.")
    if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", t):
        die("الوقت لازم يكون بصيغة HH:MM مثل 20:00")
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    script = os.path.abspath(__file__)
    pre = []
    if FROZEN:
        # MoodleSync.exe بدون نافذة، فالمهمة المجدولة ما بتفتحش شاشة سودا
        exe, script, pre = os.path.join(APP_DIR, "MoodleSync.exe"), None, ["--engine"]
    out_dir = os.path.abspath(get_out_dir())
    today = datetime.datetime.now().strftime("%Y-%m-%d")

    # Remove the old hourly keepalive task so it does not linger
    _run_schtasks(["schtasks", "/Delete", "/TN", TASK_PING, "/F"])

    sync_xml = _build_task_xml(exe, script, pre + ["--out", out_dir], _daily_trigger(t, today))
    watch_xml = _build_task_xml(exe, script, pre + ["--watch", "--out", out_dir], _minutely_trigger(15, today))
    sync_path = _write_xml_file("moodle_sync_task.xml", sync_xml)
    watch_path = _write_xml_file("moodle_watch_task.xml", watch_xml)

    ok = True
    if _run_schtasks(["schtasks", "/Create", "/XML", sync_path, "/TN", TASK_SYNC, "/F"]).returncode:
        ok = False
    if _run_schtasks(["schtasks", "/Create", "/XML", watch_path, "/TN", TASK_WATCH, "/F"]).returncode:
        ok = False
    if not ok:
        die("فشل إنشاء المهام. جرّب تفتح PowerShell كـ Administrator.")
    print(f"\n✔ مهمة '{TASK_SYNC}' يومياً الساعة {t}، ومهمة '{TASK_WATCH}' كل 15 دقيقة (مراقبة في الخلفية).")
    print(f"  السجلات: {os.path.abspath(data_dir())}\\sync.log و keepalive.log")
    print(f"  جرّب دلوقتي: schtasks /Run /TN {TASK_SYNC}")


def uninstall_schedule():
    for t in (TASK_SYNC, TASK_WATCH, TASK_PING):
        _run_schtasks(["schtasks", "/Delete", "/TN", t, "/F"])


# ---------------------------------------------------------------- watch lock
def acquire_watch_lock():
    global _watch_lock_fd
    if msvcrt is None:
        return True
    path = os.path.join(data_dir(), WATCH_LOCK_NAME)
    try:
        _watch_lock_fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        msvcrt.locking(_watch_lock_fd, msvcrt.LK_NBLCK, 1)
        return True
    except Exception:
        if _watch_lock_fd is not None:
            try:
                os.close(_watch_lock_fd)
            except Exception:
                pass
        _watch_lock_fd = None
        return False


def release_watch_lock():
    global _watch_lock_fd
    if _watch_lock_fd is not None and msvcrt is not None:
        try:
            msvcrt.locking(_watch_lock_fd, msvcrt.LK_UNLCK, 1)
        except Exception:
            pass
        try:
            os.close(_watch_lock_fd)
        except Exception:
            pass
        _watch_lock_fd = None


# ---------------------------------------------------------------- watch body (Phase 3)
def _write_keepalive_log(line):
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(os.path.join(data_dir(), "keepalive.log"), "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {line}\n")
    except OSError:
        pass


def _run_watch_body(interval):
    ok = False
    new_count = 0
    try:
        init_auth(ARGS)
        r = s.get(f"{BASE}/my/", timeout=60)
        try:
            if "/login/index.php" in r.url or "microsoftonline.com" in r.url:
                dispatch({
                    "key": "session_fail",
                    "title": "Moodle: الجلسة منتهية",
                    "body": "يحتاج تسجيل دخول عبر --browser-login",
                    "cooldown_h": 12,
                })
                return 1
            if re.search(r'"sesskey":"\w+"', r.text):
                save_session()
                clear_notice("session_fail")
        finally:
            r.close()
        load_state()
        check_deadlines(refresh=True)
        new_count = sync_courses()
        save_state()
        save_session()
        flush_deadlines()
        write_report()
        notify_new_files()
        check_deadlines()
        clear_notice("session_fail")
        ok = True
    except requests.RequestException as e:
        dispatch({
            "key": "network_fail",
            "title": "Moodle: خطأ في الشبكة",
            "body": str(e)[:200],
            "cooldown_h": 1,
        })
        ok = False
    except SystemExit:
        raise
    except Exception as e:
        dispatch({
            "key": "network_fail",
            "title": "Moodle: خطأ",
            "body": str(e)[:200],
            "cooldown_h": 1,
        })
        ok = False
    lw = {"finished": datetime.datetime.now().isoformat(timespec="seconds"),
          "ok": ok, "new": new_count}
    _save_json("last_watch.json", lw)
    status = "ok" if ok else "failed"
    _write_keepalive_log(f"watch finished status={status} new_files={new_count}")
    return 0 if ok else 1


def run_watch():
    """Single background watch entry point with interval + heartbeat gates and an exclusive lock."""
    interval = watch_interval_min()
    now = datetime.datetime.now()
    # الواجهة عندها مؤقّتها الخاص: بوابات التخطي للمهمة المجدولة فقط
    from_gui = os.environ.get("MOODLE_GUI") == "1"
    # Heartbeat gate: GUI already covered this window
    try:
        hb = {} if from_gui else _load_json("watch_heartbeat.json", {})
        hb_beat = hb.get("beat")
        if hb_beat:
            hb_time = datetime.datetime.fromisoformat(hb_beat)
            if (now - hb_time).total_seconds() < interval * 60:
                print("[watch] واجهة المستخدم نشطة ونبض القلب حديث، التخطي")
                return 0
    except Exception:
        pass
    # Interval gate
    try:
        lw = {} if from_gui else _load_json("last_watch.json", {})
        lw_finished = lw.get("finished")
        if lw_finished:
            lw_time = datetime.datetime.fromisoformat(lw_finished)
            if (now - lw_time).total_seconds() < interval * 60:
                print("[watch] المراقبة récente، التخطي")
                return 0
    except Exception:
        pass
    if not acquire_watch_lock():
        print("[watch] عملية مراقبة أخرى تحمل القفل، الخروج")
        return 0
    try:
        return _run_watch_body(interval)
    finally:
        release_watch_lock()


# ---------------------------------------------------------------- sync_courses extraction (Phase 3)
def sync_courses():
    """تشغيل دورة المواد المشتركة بين main() ووضع المراقبة. يرجع عدد الملفات الجديدة."""
    new_before = len(NEW_FILES)
    if ARGS.courses == "none":
        print("مفيش مواد متحددة للمزامنة.")
        return 0
    if not STATE.get("dup_repair_v1"):
        try:
            print("\n== فحص وإصلاح المجلدات/الملفات المكررة (مرة واحدة) ==")
            repair_duplicates()
            STATE["dup_repair_v1"] = True
            save_state()
        except Exception as e:
            print(f"   ! تعذّر إصلاح التكرار: {e}")
    if ARGS.courses:
        courses = {int(c): None for c in ARGS.courses.split(",") if c.strip()}
    else:
        courses = list_courses()
        if not courses:
            die("ملقيتش مواد. تأكد من الكوكي أو استخدم --courses 48")
    print(f"عدد المواد: {len(courses)}")
    for cid, nm in courses.items():
        print(f"  [{cid}] {nm or ''}")
    total = len(courses)
    done = 0
    for cid, nm in courses.items():
        done += 1
        _progress("course", label=str(nm or f"course_{cid}"), done=done, total=total)
        r = get(f"{BASE}/course/view.php?id={cid}")
        try:
            title, acts = parse_course(r.text)
            cname = clean(nm or title or f"course_{cid}", 80)
            print(f"\n=== {cname} ({len(acts)} نشاط) ===")
        finally:
            r.close()
        sec_order = []
        for act in acts:
            sec = act["section"]
            if sec not in sec_order:
                sec_order.append(sec)
        sec_folder_map = {}
        course_dir = os.path.join(get_out_dir(), cname)
        taken_folders = set()
        for idx, sec in enumerate(sec_order):
            sec_clean = clean(sec, 60)
            ideal = f"{idx:02d} - {sec_clean}"
            chosen = _resolve_section_folder(course_dir, idx, sec_clean, ideal, taken_folders)
            taken_folders.add(chosen)
            sec_folder_map[sec] = chosen
        quiz_folder = _resolve_quiz_folder(course_dir, sec_order)
        activity_args = []
        for act in acts:
            sec = act["section"]
            folder = os.path.join(get_out_dir(), cname, sec_folder_map[sec])
            act["course"] = cname
            is_quiz = act["kind"] == "quiz" or bool(re.search(r'\b(quiz|quizes|quizzes|كويز)\b', act["name"], re.I) or re.search(r'\b(quiz|quizes|quizzes|كويز)\b', sec, re.I))
            if is_quiz:
                folder = os.path.join(get_out_dir(), cname, quiz_folder)
            elif act["kind"] == "assign":
                folder = os.path.join(folder, clean(act["name"], 120))
            activity_args.append((act, cname, cid, course_dir, sec_folder_map, quiz_folder, ARGS))
        from concurrent.futures import ThreadPoolExecutor, as_completed
        if not activity_args:
            continue
        max_workers = max(1, min(len(activity_args), get_threads() if get_threads() > 0 else 3))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = [executor.submit(process_single_activity, *a) for a in activity_args]
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as e:
                    with _LOCK:
                        STATS["failed"] += 1
                        print(f"   ! فشل في معالجة النشاط: {e}")
    prune_empty_dup_dirs()
    return len(NEW_FILES) - new_before


# ---------------------------------------------------------------- duplicate repair
_DUP_DIR_RE = re.compile(r"^(?P<base>.+?)_(?P<n>\d+)$")
_DUP_FILE_RE = re.compile(r"^(?P<base>.+\.[A-Za-z0-9]{1,6})_(?P<n>\d+)$")


def _unique_copy_name(path):
    base, ext = os.path.splitext(path)
    i = 1
    cand = f"{base} (copy){ext}"
    while os.path.exists(cand):
        i += 1
        cand = f"{base} (copy {i}){ext}"
    return cand


def repair_duplicates(root=None, dry_run=False):
    """يصلح آثار عدّاد الأسماء القديم:
       - file.pdf_1  → file.pdf
       - مجلدات X_1 / X_2 تتدمج في X (لو X موجود)
       الملفات المتطابقة الحجم بتتحذف نسخها، والمختلفة بتتحفظ باسم "(copy)".
       يحدّث state.json بالمسارات الجديدة."""
    root = os.path.abspath(root or ARGS.out)
    if not os.path.isdir(root):
        print("مجلد التنزيلات مش موجود.")
        return {}
    moves = {}
    st = {"files_renamed": 0, "dup_files_removed": 0, "files_moved": 0,
          "dirs_merged": 0, "kept_copies": 0}

    def _rel(p):
        return os.path.relpath(p, root).replace("\\", "/")

    def _place(src, dst):
        """انقل src إلى dst مع التعامل مع التصادم. يرجع المسار النهائي."""
        if not os.path.exists(dst):
            if not dry_run:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                os.replace(src, dst)
            st["files_moved"] += 1
            return dst
        try:
            same = os.path.getsize(src) == os.path.getsize(dst)
        except OSError:
            same = False
        if same:
            if not dry_run:
                os.remove(src)
            st["dup_files_removed"] += 1
            return dst
        alt = _unique_copy_name(dst)
        if not dry_run:
            os.replace(src, alt)
        st["kept_copies"] += 1
        return alt

    # 1) ملفات بامتداد مكسور: name.ext_N
    for cur, dirs, files in os.walk(root):
        for fn in files:
            m = _DUP_FILE_RE.match(fn)
            if not m or fn.endswith(".part"):
                continue
            src = os.path.join(cur, fn)
            dst = os.path.join(cur, m.group("base"))
            final = _place(src, dst)
            moves[_rel(src)] = _rel(final)
            st["files_renamed"] += 1
            print(f"   ~ {_rel(src)} → {_rel(final)}")

    # 2) مجلدات مكررة X_N → X (من الأعمق للأعلى)
    for cur, dirs, files in os.walk(root, topdown=False):
        existing = {d.lower(): d for d in os.listdir(cur) if os.path.isdir(os.path.join(cur, d))}
        for d in sorted(dirs):
            m = _DUP_DIR_RE.match(d)
            if not m:
                continue
            base_actual = existing.get(m.group("base").lower())
            if not base_actual or base_actual == d:
                continue
            src_dir = os.path.join(cur, d)
            dst_dir = os.path.join(cur, base_actual)
            if not os.path.isdir(src_dir):
                continue
            print(f"   ⇢ دمج المجلد: {_rel(src_dir)} → {_rel(dst_dir)}")
            for sub, _sd, sfiles in os.walk(src_dir, topdown=False):
                rel_sub = os.path.relpath(sub, src_dir)
                for fn in sfiles:
                    s = os.path.join(sub, fn)
                    dst = os.path.normpath(os.path.join(dst_dir, rel_sub, fn))
                    final = _place(s, dst)
                    moves[_rel(s)] = _rel(final)
                if not dry_run:
                    try:
                        os.rmdir(sub)
                    except OSError:
                        pass
            st["dirs_merged"] += 1

    # 3) تحديث state
    if moves and not dry_run:
        with _LOCK:
            for ikey, item in STATE.get("items", {}).items():
                files = item.get("files") or {}
                new_files = {}
                for rp, sig in files.items():
                    nrp = moves.get(rp, rp)
                    new_files.setdefault(nrp, sig)
                    if nrp != rp:
                        CLAIMED.pop(rp, None)
                    CLAIMED[nrp] = ikey
                item["files"] = new_files
        save_state()
    tag = " (تجربة فقط - ما اتغيّرش حاجة)" if dry_run else ""
    print(f"\nالنتيجة{tag}: {st['files_renamed']} اسم ملف اتصلّح، "
          f"{st['dirs_merged']} مجلد اتدمج، {st['dup_files_removed']} نسخة مكررة اتشالت، "
          f"{st['kept_copies']} ملف مختلف اتحفظ باسم (copy).")
    return st


def prune_empty_dup_dirs(root=None):
    """يمسح المجلدات الفاضية اللي أسماءها بنمط X_N (بقايا الدمج/النقل)."""
    root = os.path.abspath(root or ARGS.out)
    for cur, dirs, files in os.walk(root, topdown=False):
        for d in dirs:
            if _DUP_DIR_RE.match(d):
                p = os.path.join(cur, d)
                try:
                    if not os.listdir(p):
                        os.rmdir(p)
                except OSError:
                    pass


# ---------------------------------------------------------------- section folder stability
def _resolve_section_folder(course_dir, idx, sec_clean, ideal, taken=None):
    taken = taken if taken is not None else set()
    if not os.path.isdir(course_dir):
        return ideal
    if os.path.isdir(os.path.join(course_dir, ideal)) and ideal not in taken:
        return ideal
    pattern = re.compile(r"^\d{2,3} - " + re.escape(sec_clean) + "$")
    try:
        for entry in sorted(os.listdir(course_dir)):
            if (pattern.match(entry) and entry not in taken
                    and os.path.isdir(os.path.join(course_dir, entry))):
                return entry
    except OSError:
        pass
    return ideal


def _resolve_quiz_folder(course_dir, sec_order):
    if not os.path.isdir(course_dir):
        return "03 - Quiz"
    pattern = re.compile(r"^\d{2,3} - Quiz$", re.I)
    try:
        for entry in os.listdir(course_dir):
            if pattern.match(entry) and os.path.isdir(os.path.join(course_dir, entry)):
                return entry
    except OSError:
        pass
    ideal_idx = None
    for idx, sec in enumerate(sec_order):
        if re.search(r'\b(quiz|quizes|quizzes|كويز)\b', sec, re.I):
            ideal_idx = idx
            break
    if ideal_idx is None:
        used_indices = set()
        for entry in os.listdir(course_dir):
            m = re.match(r"^(\d{2,3}) - ", entry)
            if m:
                used_indices.add(int(m.group(1)))
        for i in range(len(sec_order) + 2):
            if i not in used_indices and i > 0:
                ideal_idx = i
                break
        if ideal_idx is None:
            ideal_idx = len(sec_order)
    ideal = f"{ideal_idx:02d} - Quiz"
    old_plain = os.path.join(course_dir, "Quiz")
    new_ideal = os.path.join(course_dir, ideal)
    if os.path.isdir(old_plain):
        if not os.path.exists(new_ideal):
            try:
                os.rename(old_plain, new_ideal)
                print(f"   ~ ترقيم مجلد الكويزات: Quiz → {ideal}")
                return ideal
            except OSError:
                return "Quiz"
        return ideal
    return ideal


def process_single_activity(act, cname, cid, course_dir, sec_folder_map, quiz_folder, args):
    sec = act["section"]
    folder = os.path.join(args.out, cname, sec_folder_map[sec])
    key = f"{cid}:{act['cmid']}"
    act["course"] = cname
    is_quiz = act["kind"] == "quiz" or bool(re.search(r'\b(quiz|quizes|quizzes|كويز)\b', act["name"], re.I) or re.search(r'\b(quiz|quizes|quizzes|كويز)\b', sec, re.I))
    if is_quiz:
        folder = os.path.join(args.out, cname, quiz_folder)
    elif act["kind"] == "assign":
        folder = os.path.join(folder, clean(act["name"], 120))
    _migrate_activity_files(key, folder)
    if fast_skip(key, act):
        return
    print(f" - [{act['kind']}] {act['name']}")
    try:
        files = handle_activity(act, folder, key)
    except SystemExit:
        save_state()
        raise
    except Exception as e:
        with _LOCK:
            STATS["failed"] += 1
            print(f"   ! فشل: {e}")
        return
    if files:
        with _LOCK:
            STATE["items"][key] = {"name": act["name"], "files": files}
        save_state()
    time.sleep(0.3)


def _migrate_activity_files(key, target_folder):
    item = STATE["items"].get(key)
    if not item or not item.get("files"):
        return
    new_files = {}
    changed = False
    for rp, sig in list(item["files"].items()):
        parts = rp.split("/")
        fn = parts[-1]
        sub = parts[-2] if len(parts) >= 2 and parts[-2].endswith("_files") else None
        target_path = os.path.join(target_folder, sub, fn) if sub else os.path.join(target_folder, fn)
        target_rp = rel(target_path)
        old_path = os.path.join(ARGS.out, rp)
        same_file = (os.path.normcase(os.path.abspath(old_path))
                     == os.path.normcase(os.path.abspath(target_path)))
        if rp != target_rp and not same_file:
            if os.path.exists(old_path):
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                if not os.path.exists(target_path):
                    try:
                        os.rename(old_path, target_path)
                        print(f"   ~ نقل: {fn} → {rel(target_folder)}/")
                    except OSError:
                        new_files[rp] = sig
                        continue
                else:
                    try:
                        same_size = os.path.getsize(old_path) == os.path.getsize(target_path)
                    except OSError:
                        same_size = False
                    if not same_size:          # نسختين مختلفتين: ما نحذفش حاجة
                        new_files[rp] = sig
                        continue
                    try:
                        os.remove(old_path)
                    except OSError:
                        pass
                try:
                    old_dir = os.path.dirname(old_path)
                    if os.path.isdir(old_dir) and not os.listdir(old_dir):
                        os.rmdir(old_dir)
                except OSError:
                    pass
            new_files[target_rp] = sig
            CLAIMED.pop(rp, None)
            CLAIMED[target_rp] = key
            changed = True
        else:
            new_files[rp] = sig
    if changed:
        item["files"] = new_files


# ---------------------------------------------------------------- main
def apply_saved_settings():
    """أي اختيار مش متبعت في سطر الأوامر ييجي من app_settings.json (مهم للمهمة المجدولة والمراقبة)."""
    cfg = load_app_settings()
    if not isinstance(cfg, dict):
        cfg = {}

    def num(v, d):
        try:
            return int(v)
        except (TypeError, ValueError):
            return d

    ARGS.out = ARGS.out or cfg.get("out_dir") or os.path.join(USER_DIR, "Moodle_Downloads")
    if ARGS.threads is None:
        ARGS.threads = num(cfg.get("threads"), 3)
    if ARGS.max_size_mb is None:
        ARGS.max_size_mb = num(cfg.get("max_size_mb"), 0)
    if ARGS.skip_exts is None:
        ARGS.skip_exts = str(cfg.get("skip_exts") or "")
    ARGS.ca_bundle = ARGS.ca_bundle or cfg.get("ca_bundle") or None
    ARGS.browser = ARGS.browser or cfg.get("browser_choice") or cfg.get("browser") or "firefox"
    if ARGS.remind_hours is None:
        ladder = cfg.get("remind_hours") or [48, 24, 6]
        ARGS.remind_hours = ",".join(str(x) for x in ladder) if isinstance(ladder, list) else str(ladder)
    ARGS.courses = ARGS.courses or cfg.get("selected_courses") or None
    ARGS.check_updates = ARGS.check_updates or cfg.get("check_updates") is True
    ARGS.no_notify = ARGS.no_notify or cfg.get("no_notify") is True
    # المراقبة في الخلفية مفيش حد يرد على سؤالها
    ARGS.no_prompt = ARGS.no_prompt or ARGS.watch or cfg.get("ask_filter") is False


def main():
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", help="قيمة MoodleSession أو name=value")
    ap.add_argument("--cookie-file", help="cookies.txt (Netscape)")
    ap.add_argument("--out", default=None)
    ap.add_argument("--courses", help="IDs مفصولة بفاصلة، مثال: 48,49")
    ap.add_argument("--list", action="store_true", help="اعرض المواد فقط")
    ap.add_argument("--check-updates", action="store_true",
                    help="افحص الملفات القديمة لو اتعدلت")
    ap.add_argument("--rename-existing", action="store_true",
                    help="غيّر أسماء ملفات الـ Resource القديمة لعنوان النشاط")
    ap.add_argument("--force", action="store_true", help="حمّل كل حاجة من الأول")
    ap.add_argument("--ping", action="store_true",
                    help="نبضة تبقّي الجلسة حيّة وتفحص مواعيد التسليم")
    ap.add_argument("--remind-hours", default=None,
                    help="قبل كام ساعة من التسليم ينبّهك (افتراضي 48,24,6)")
    ap.add_argument("--no-notify", action="store_true", help="من غير تنبيهات")
    ap.add_argument("--test-notify", action="store_true", help="جرّب التنبيه")
    ap.add_argument("--show-deadlines", action="store_true",
                    help="اعرض التسليمات اللي لسه ما سلّمتها")
    ap.add_argument("--browser-login", action="store_true",
                    help="سجّل دخول (Microsoft+OTP) في متصفح والسكربت يلقط الجلسة")
    ap.add_argument("--browser", choices=["firefox", "edge", "chrome"], default=None,
                    help="المتصفح لتسجيل الدخول: firefox أو edge أو chrome (افتراضي: firefox)")
    ap.add_argument("--threads", type=int, default=None,
                    help="عدد التحميلات المتوازية (افتراضي: 3)")
    ap.add_argument("--max-size-mb", type=int, default=None,
                    help="الحد الأقصى لحجم الملف بالميجابايت (0 = بدون حد)")
    ap.add_argument("--ca-bundle", help="مسار ملف حزمة CA المخصصة للتحقق من شهادات SSL")
    ap.add_argument("--skip-exts", default=None,
                    help="امتدادات لتخطيها مفصولة بفاصلة، مثال: .mp4,.mkv,.iso")
    ap.add_argument("--export-ics", nargs="?", const="default",
                    help="تصدير مواعيد التسليم إلى تقويم .ics")
    ap.add_argument("--repair-duplicates", action="store_true",
                    help="دمج المجلدات المكررة (X_1, X_2) وإصلاح أسماء ملفات مثل file.pdf_1")
    ap.add_argument("--dry-run", action="store_true",
                    help="مع --repair-duplicates: اعرض بس اللي هيتعمل من غير تنفيذ")
    ap.add_argument("--check-session", action="store_true",
                    help="فحص صلاحية الجلسة الحالية وإرجاع النتيجة بتنسيق JSON")
    ap.add_argument("--json-courses", action="store_true",
                    help="عرض المواد بتنسيق JSON للواجهة الرسومية")
    ap.add_argument("--no-prompt", action="store_true",
                    help="تخطي الملفات الكبيرة والمفلترة تلقائياً دون سؤال المستخدم")
    ap.add_argument("--install-schedule", metavar="HH:MM",
                    help="جدولة تشغيل يومي (Windows)")
    ap.add_argument("--uninstall-schedule", action="store_true")
    ap.add_argument("--data-dir", default=None,
                    help="مسار مجلد بيانات الأسكربت (افتراضياً: .moodle_data)")
    ap.add_argument("--watch", action="store_true",
                    help="تشغيل في وضع المراقبة (للجدولة التلقائية)")
    ap.add_argument("--watch-interval-min", type=int, default=None,
                    help="فترة المراقبة بالدقائق (تجاوز إعدادات التطبيق)")
    ARGS = ap.parse_args()
    apply_saved_settings()
    _migrate_metadata_files()

    if ARGS.ca_bundle:
        s.verify = ARGS.ca_bundle

    if ARGS.export_ics:
        p = None if ARGS.export_ics == "default" else ARGS.export_ics
        return export_ics(p)
    if ARGS.repair_duplicates:
        load_state()
        repair_duplicates(dry_run=ARGS.dry_run)
        if not ARGS.dry_run:
            prune_empty_dup_dirs()
            STATE["dup_repair_v1"] = True
            save_state()
        return
    if ARGS.check_session:
        return check_session_status()
    if ARGS.json_courses:
        return export_courses_json()

    if ARGS.install_schedule:
        return install_schedule(ARGS.install_schedule)
    if ARGS.uninstall_schedule:
        return uninstall_schedule()

    if ARGS.test_notify:
        ARGS.no_notify = False
        dispatch({
            "key": "test_notify",
            "title": "Moodle Sync",
            "body": "التنبيهات شغّالة ✔",
            "cooldown_h": 0,
        })
        return print("اتبعت تنبيه تجريبي (لو ما ظهرش، راجع Focus Assist / Do Not Disturb في ويندوز).")
    if ARGS.show_deadlines:
        return show_deadlines()
    if ARGS.browser_login:
        return browser_login()
    if ARGS.ping:
        setup_log("keepalive.log")
        init_auth(ARGS)
        return ping()
    if ARGS.watch:
        setup_log("keepalive.log")
        init_auth(ARGS)
        return run_watch()

    if not ARGS.list:
        setup_log()
    init_auth(ARGS)
    load_state()

    if ARGS.list:
        if ARGS.courses and ARGS.courses != "none":
            courses = {int(c): None for c in ARGS.courses.split(",")}
        else:
            courses = list_courses()
            if not courses:
                die("ملقيتش مواد. تأكد من الكوكي أو استخدم --courses 48")
        print(f"عدد المواد: {len(courses)}")
        for cid, nm in courses.items():
            print(f"  [{cid}] {nm or ''}")
        save_session()
        return

    sync_courses()

    save_state()
    save_session()
    flush_deadlines()
    write_report()
    notify_new_files()
    check_deadlines()
    clear_notice("session_fail")


def check_session_status():
    try:
        init_auth(ARGS)
        r = s.get(f"{BASE}/my/", timeout=10, allow_redirects=False)
        is_valid = False
        if r.status_code == 200 and "/login" not in r.headers.get("Location", ""):
            if re.search(r'"sesskey":"\w+"', r.text) or "logout.php" in r.text:
                is_valid = True
        print(json.dumps({"valid": is_valid}))
        sys.exit(0 if is_valid else 1)
    except Exception as e:
        print(json.dumps({"valid": False, "error": str(e)}))
        sys.exit(1)


def export_courses_json():
    try:
        init_auth(ARGS)
        courses = list_courses()
        arr = [{"id": cid, "name": nm or f"Course {cid}"} for cid, nm in courses.items()]
        print(json.dumps(arr, ensure_ascii=False))
        sys.exit(0)
    except Exception:
        print(json.dumps([]))
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        print(traceback.format_exc())
        raise
