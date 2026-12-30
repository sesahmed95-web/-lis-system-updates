# -*- coding: utf-8 -*-
"""المساعد الذكي (مفصول من app.py بدون تغيير بالمنطق)."""
import os
import re
import json
import sys
from flask import redirect
from flask import url_for
import astm_host

_core = None


def _from_app(name):
    def call(*args, **kwargs):
        return getattr(_core, name)(*args, **kwargs)
    return call


_astm_persist_now = _from_app("_astm_persist_now")
_check_delete_password = _from_app("_check_delete_password")
_culture_clean = _from_app("_culture_clean")
_delete_visit_cascade = _from_app("_delete_visit_cascade")
_ensure_partner_labs = _from_app("_ensure_partner_labs")
_expand_abbr = _from_app("_expand_abbr")
_pl_match_rows = _from_app("_pl_match_rows")
_pl_parse_cost = _from_app("_pl_parse_cost")
_portal_collect = _from_app("_portal_collect")
_post_save_background = _from_app("_post_save_background")
_sym_gloss_prompt = _from_app("_sym_gloss_prompt")
_v221_prompt_hint = _from_app("_v221_prompt_hint")
find_or_create_doctor = _from_app("find_or_create_doctor")
find_or_create_referral_center = _from_app("find_or_create_referral_center")
get_test_price = _from_app("get_test_price")
log_action = _from_app("log_action")
next_registration_number = _from_app("next_registration_number")
resolve_visit_sample_no = _from_app("resolve_visit_sample_no")
save_order_test_results = _from_app("save_order_test_results")
sync_test_sections = _from_app("sync_test_sections")
unique_test_code = _from_app("unique_test_code")


def register(app, get_db, get_setting, set_setting, core):
    """core هي وحدة app.py: ناخذ منها الدوال وقت الاستدعاء."""
    global _core
    _core = core
    login_required, UPLOAD_DIR = core.login_required, core.UPLOAD_DIR
    import json, re, os, sys, time, uuid, threading, socket
    import urllib.request, urllib.error
    from flask import Blueprint, request, jsonify, session, Response

    bp = Blueprint("lis_ai", __name__)
    _jobs = {}
    _jobs_lock = threading.Lock()
    _model_cache = {"t": 0, "key": "", "model": ""}
    _cfg_cache = {"t": 0, "v": None}

    class _AIErr(Exception):
        pass

    def _base_dir():
        try:
            return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        except Exception:
            return "."

    def _allowed():
        return bool(session.get("designer_id") or ("interface" in session))

    # ---- v-keyfix2: نسخ احتياطية دائمة لإعدادات الذكاء (المفتاح) خارج قاعدة البيانات ومجلد التحديث ----
    # أماكن متعددة: لو ضاع واحد (إعادة تنصيب/استبدال القاعدة/تنظيف) يبقى غيره، ويرجع المفتاح تلقائياً للقاعدة.
    _KEYF = ("key", "provider", "model", "enabled", "vision_provider", "vision_model", "vision_key")

    # ---- تشفير مفاتيح الذكاء المحفوظة خارج القاعدة (DPAPI على ويندوز، وبديل HMAC-stream على غيره) ----
    def _kb_machine_secret():
        import hashlib, platform
        seed = "|".join([os.environ.get("COMPUTERNAME", ""), platform.node(), os.environ.get("PROCESSOR_IDENTIFIER", ""), "LabSystem-ai-v1"])
        return hashlib.sha256(seed.encode("utf-8")).digest()

    def _kb_dpapi(data, protect):
        import ctypes
        from ctypes import wintypes
        class _B(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
        buf = ctypes.create_string_buffer(data, len(data))
        bi = _B(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        bo = _B()
        c32 = ctypes.windll.crypt32
        if protect:
            ok = c32.CryptProtectData(ctypes.byref(bi), None, None, None, None, 0x4, ctypes.byref(bo))   # 0x4 = ربط بالجهاز (أي مستخدم)
        else:
            ok = c32.CryptUnprotectData(ctypes.byref(bi), None, None, None, None, 0x4, ctypes.byref(bo))
        if not ok:
            raise OSError("dpapi")
        try:
            return ctypes.string_at(bo.pbData, bo.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(bo.pbData)

    def _kb_stream(data, nonce):
        import hmac, hashlib
        key, out, i = _kb_machine_secret(), bytearray(), 0
        while len(out) < len(data):
            out += hmac.new(key, nonce + i.to_bytes(4, "big"), hashlib.sha256).digest()
            i += 1
        return bytes(a ^ b for a, b in zip(data, out))

    def _kb_enc(txt):
        if not txt:
            return ""
        import base64
        raw = txt.encode("utf-8")
        if os.name == "nt":
            try:
                return "dp1:" + base64.b64encode(_kb_dpapi(raw, True)).decode("ascii")
            except Exception:
                pass
        nonce = os.urandom(12)
        return "xs1:" + base64.b64encode(nonce + _kb_stream(raw, nonce)).decode("ascii")

    def _kb_dec(val):
        if not val or not isinstance(val, str):
            return val or ""
        import base64
        try:
            if val.startswith("dp1:"):
                return _kb_dpapi(base64.b64decode(val[4:]), False).decode("utf-8")
            if val.startswith("xs1:"):
                b = base64.b64decode(val[4:])
                return _kb_stream(b[12:], b[:12]).decode("utf-8")
        except Exception:
            return ""
        return val      # نسخة قديمة غير مشفّرة (تُرقّى للتشفير عند أول كتابة)

    def _key_backup_paths():
        out = []
        for env in ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA"):
            root = os.environ.get(env)
            if root:
                out.append(os.path.join(root, "LabSystem", "ai_settings.json"))
        if not out:
            out.append(os.path.join(os.path.expanduser("~"), ".config", "LabSystem", "ai_settings.json"))
        try:
            out.append(os.path.join(_base_dir(), "ai_settings.json"))
        except Exception:
            pass
        seen, res = set(), []
        for q in out:
            if q not in seen:
                seen.add(q)
                res.append(q)
        return res

    def _key_backup_read():
        """أول نسخة فيها مفتاح؛ وإلا أول نسخة سليمة؛ وإلا {}."""
        first = {}
        for p in _key_backup_paths():
            try:
                with open(p, encoding="utf-8") as fh:
                    d = json.load(fh)
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            legacy = any(isinstance(d.get(k), str) and d.get(k) and not d.get(k).startswith(("dp1:", "xs1:")) for k in ("key", "vision_key"))
            for k in ("key", "vision_key"):
                if k in d:
                    d[k] = _kb_dec(d.get(k))
            if legacy:
                try: _key_backup_write(d)       # ترقية نسخة قديمة نصّية إلى مشفّرة
                except Exception: pass
            if d.get("key") or d.get("vision_key"):
                return d
            if not first:
                first = d
        return first

    def _key_backup_write(d):
        d = {k: d.get(k) for k in _KEYF if k in d}
        for _sk in ("key", "vision_key"):
            if d.get(_sk):
                d[_sk] = _kb_enc(d[_sk])
        for p in _key_backup_paths():
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                tmp = p + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(d, fh, ensure_ascii=False)
                os.replace(tmp, p)
            except Exception:
                pass

    _key_synced = {"sig": None}

    def _key_backup_sync(c):
        """ادمج إعدادات القاعدة (غير الفارغة فقط) مع النسخة الاحتياطية؛ ما نمسح أبداً قيمة موجودة بالنسخة لأن القاعدة فاضية."""
        try:
            cur = {"key": c.get("key") or "", "provider": c.get("provider") or "", "model": c.get("model") or "",
                   "enabled": bool(c.get("enabled")), "vision_provider": c.get("vprovider") or "",
                   "vision_model": c.get("vmodel") or "", "vision_key": c.get("vkey") or ""}
            sig = tuple(sorted(cur.items()))
            if _key_synced["sig"] == sig:
                return
            bk = _key_backup_read()
            merged = dict(bk)
            for k, v in cur.items():
                if k == "enabled" or v:
                    merged[k] = v
            if merged != bk:
                _key_backup_write(merged)
            _key_synced["sig"] = sig
        except Exception:
            pass

    def _key_restore_if_missing(c):
        """القاعدة ضاع منها المفتاح (استبدال القاعدة/إعادة تنصيب...) لكن توجد نسخة احتياطية => ارجعه للقاعدة."""
        try:
            if c.get("key") and c.get("vkey"):
                return
            bk = _key_backup_read()
            if not (bk.get("key") or bk.get("vision_key")):
                return
            db2 = get_db()
            try:
                if not c.get("key") and bk.get("key"):
                    c["key"] = bk["key"]
                    c["provider"] = (bk.get("provider") or c["provider"]).lower()
                    c["model"] = bk.get("model") or c.get("model") or ""
                    if bk.get("enabled") is not None:
                        c["enabled"] = bool(bk["enabled"])
                    set_setting(db2, "ai_api_key", c["key"])
                    set_setting(db2, "ai_provider", c["provider"])
                    set_setting(db2, "ai_model", c["model"])
                    set_setting(db2, "ai_enabled", "1" if c["enabled"] else "0")
                if not c.get("vkey") and bk.get("vision_key"):
                    c["vkey"] = bk["vision_key"]
                    c["vprovider"] = (bk.get("vision_provider") or c["vprovider"]).lower()
                    c["vmodel"] = bk.get("vision_model") or c.get("vmodel") or ""
                    set_setting(db2, "ai_vision_key", c["vkey"])
                    set_setting(db2, "ai_vision_provider", c["vprovider"])
                    set_setting(db2, "ai_vision_model", c["vmodel"])
                db2.commit()
            finally:
                try: db2.close()
                except Exception: pass
        except Exception:
            pass

    def _file_defaults():
        """v31: ai_defaults.json بجانب البرنامج — يسافر مع ملف التحديث للعميل. يُستعمل فقط للحقول الفاضية بإعدادات العميل
        (ما يكتب فوق شي ضبطه العميل بنفسه). تصديره من صفحة «إعدادات الذكاء» ← «تصدير للتحديثات»."""
        try:
            with open(os.path.join(_base_dir(), "ai_defaults.json"), encoding="utf-8") as fh:
                d = json.load(fh)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _cfg(force=False):
        if not force and _cfg_cache["v"] and time.time() - _cfg_cache["t"] < 20:
            return _cfg_cache["v"]
        fd = _file_defaults()
        db = get_db()
        try:
            c = {
                "enabled": get_setting(db, "ai_enabled", "") != "0" if get_setting(db, "ai_enabled", "") != "" else str(fd.get("enabled", "1")) != "0",
                "provider": ((get_setting(db, "ai_provider", "") or fd.get("provider") or "gemini") or "gemini").strip().lower(),
                "key": (get_setting(db, "ai_api_key", "") or fd.get("key") or "").strip().strip("\"'").strip(),
                "model": (get_setting(db, "ai_model", "") or fd.get("model") or "").strip(),
                # قراءة الصور: مزوّد/مفتاح مستقل (مثلاً الدردشة Groq والصور Gemini) — فاضي = نفس المزوّد الرئيسي
                "vprovider": (get_setting(db, "ai_vision_provider", "") or fd.get("vision_provider") or "gemini").strip().lower(),
                "vkey": (get_setting(db, "ai_vision_key", "") or fd.get("vision_key") or "").strip().strip("\"'").strip(),
                "vmodel": (get_setting(db, "ai_vision_model", "") or fd.get("vision_model") or "").strip(),
            }
            if c["model"].lower() in ("auto", "none", "default"):
                c["model"] = ""
        finally:
            try: db.close()
            except Exception: pass
        # v-keyfix2: القاعدة فيها مفتاح => انسخه احتياطياً؛ ما فيها => ارجعه من النسخة الاحتياطية
        _key_restore_if_missing(c)     # ناقص من القاعدة؟ ارجعه من النسخة الاحتياطية
        _key_backup_sync(c)            # ثم احفظ/ادمج الحالي بالنسخة الاحتياطية
        if not c["key"]:
            c["key"] = (os.environ.get("LIS_AI_KEY", "") or "").strip()
        if not c["key"]:
            try:
                with open(os.path.join(_base_dir(), "ai_key.txt"), encoding="utf-8") as fh:
                    c["key"] = fh.read().strip()
            except Exception:
                pass
        _cfg_cache["v"], _cfg_cache["t"] = c, time.time()
        return c

    # ---------------------------------------------------------------- HTTP
    _UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) LIS-Assistant/1.0"
    _last_net = {"err": ""}

    def _redact(t):
        t = str(t or "")
        t = re.sub(r"(key=)[^&\s'\"]+", r"\1***", t)
        t = re.sub(r"AQ\.[A-Za-z0-9_\-\.]{8,}|AIza[A-Za-z0-9_\-]{10,}|gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9_\-]{10,}", "***", t)
        return t[:220]

    def _net_reason(e):
        """سبب فني مفهوم لفشل الاتصال (بدون أي مفتاح)."""
        r = getattr(e, "reason", e)
        m = str(r)
        low = m.lower()
        if "certificate" in low or "ssl" in low or "tls" in low:
            why = "شهادة الأمان SSL (غالباً برنامج حماية/جدار ناري يعترض الاتصال أو تاريخ الجهاز غلط)"
        elif "timed out" in low or isinstance(r, (socket.timeout, TimeoutError)):
            why = "انتهت المهلة (الإنترنت بطيء أو الاتصال محجوب)"
        elif "getaddrinfo" in low or "name or service" in low or "11001" in low or "dns" in low:
            why = "تعذّر تحديد عنوان الخدمة DNS"
        elif "unknown url type" in low:
            why = "مكتبة SSL ناقصة داخل البرنامج"
        elif "refused" in low or "10061" in low:
            why = "الاتصال مرفوض"
        elif "proxy" in low or "407" in low:
            why = "بروكسي الشبكة يمنع الاتصال"
        elif "reset" in low or "10054" in low or "aborted" in low:
            why = "انقطع الاتصال (reset)"
        else:
            why = "فشل اتصال"
        return "%s [%s: %s]" % (why, type(r).__name__, _redact(m))

    _GHOST = "https://generativelanguage.googleapis.com"
    _relay = {"prefer": False, "t": 0.0, "cfg": None}

    def _relay_cfg():
        """رابط ومفتاح السجل السحابي (ledger) إن كانا مضبوطين: يُستعمل كمرحّل لـGemini عند حجب الاتصال المباشر."""
        if _relay["cfg"] is not None and time.time() - _relay["t"] < 60:
            return _relay["cfg"]
        c = None
        try:
            db = get_db()
            try:
                u = (get_setting(db, "ledger_url", "") or "").strip().rstrip("/")
                k = (get_setting(db, "ledger_key", "") or "").strip()
            finally:
                db.close()
            if u.startswith("https://") and k:
                c = (u, k)
        except Exception:
            c = None
        _relay["cfg"], _relay["t"] = c, time.time()
        return c

    def _relay_req(url, hdr, data, timeout, method):
        """يمرّر طلب Gemini عبر Worker السجل السحابي. يرجع (code, text) أو يرفع استثناء اتصال."""
        rc = _relay_cfg()
        if not rc or not url.startswith(_GHOST):
            return None
        h = dict(hdr)
        h["x-lis-key"] = rc[1]
        req = urllib.request.Request(rc[0] + "/api/relay/gemini" + url[len(_GHOST):], data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.getcode(), r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            try: body = e.read().decode("utf-8", "replace")
            except Exception: body = ""
            return e.code, body

    def _curl_request(url, headers, data, timeout, method):
        """بديل احتياطي: curl.exe (موجود بويندوز 10/11). يرجع (status, text) أو None."""
        import shutil, subprocess, tempfile
        exe = shutil.which("curl") or shutil.which("curl.exe")
        if not exe:
            return None
        cmd = [exe, "-sS", "-m", str(int(timeout)), "-X", method, "-w", "\n__HTTP__%{http_code}", "-A", _UA]
        for k, v in headers.items():
            cmd += ["-H", "%s: %s" % (k, v)]
        tf = None
        try:
            if data is not None:
                tf = tempfile.NamedTemporaryFile(delete=False, suffix=".json")
                tf.write(data); tf.close()
                cmd += ["--data-binary", "@" + tf.name]
            cmd.append(url)
            flags = 0x08000000 if os.name == "nt" else 0
            p = subprocess.run(cmd, capture_output=True, timeout=timeout + 10, creationflags=flags)
            out = p.stdout.decode("utf-8", "replace")
            if "\n__HTTP__" not in out:
                _last_net["err"] = "curl: " + _redact(p.stderr.decode("utf-8", "replace"))
                return None
            body, code = out.rsplit("\n__HTTP__", 1)
            if int(code or 0) == 0:
                _last_net["err"] = "curl: " + _redact(p.stderr.decode("utf-8", "replace"))
                return None
            return int(code), body
        except Exception as e:
            _last_net["err"] = "curl: " + _redact(e)
            return None
        finally:
            if tf:
                try: os.unlink(tf.name)
                except Exception: pass

    _tl = threading.local()   # fast=True: لا تعيد المحاولة على نفس الموديل (ننتقل للموديل البديل فوراً)

    def _http_error(code, msg, attempt):
        if code in (401, 403) or ("API key" in msg and code == 400):
            raise _AIErr("مفتاح الذكاء الصناعي غير صحيح أو غير مفعّل (HTTP %s). %s" % (code, _redact(msg)[:160]))
        if code == 404:
            raise _AIErr("MODEL_404")
        if code in (429, 500, 502, 503, 504, 529) and attempt < 2 and not getattr(_tl, "fast", False):
            return True
        if code == 429:
            raise _AIErr("وصلت للحد المجاني للطلبات (HTTP 429). انتظر دقيقة وأعد المحاولة. %s" % _redact(msg)[:220])
        if code >= 500:
            raise _AIErr("خدمة الذكاء الصناعي مشغولة حالياً (HTTP %s). أعد المحاولة بعد لحظات. %s" % (code, _redact(msg)[:200]))
        raise _AIErr("رفضت الخدمة الطلب (HTTP %s): %s" % (code, _redact(msg)[:200]))

    def _post(url, headers, body, timeout=60):
        data = json.dumps(body).encode("utf-8")
        hdr = dict(headers, **{"Content-Type": "application/json", "User-Agent": _UA, "Accept": "application/json"})
        timeout = min(timeout, 45)
        _relay_to = max(timeout, 45)   # مهلة المرحّل السحابي (طلب يمر عبر Cloudflare ثم Google)
        if len(data) > 250000:
            _relay_to = 100            # v240: صورة كبيرة على إنترنت بطيء (Hotspot) تحتاج وقت رفع أطول
        last = None
        if _relay["prefer"] and _relay_cfg() and url.startswith(_GHOST):
            try:
                res = _relay_req(url, hdr, data, _relay_to, "POST")
                if res and 200 <= res[0] < 300:
                    return json.loads(res[1])
                if res and res[0] == 401:
                    raise _AIErr("مفتاح الربط مع السجل السحابي (LIS_KEY) غير صحيح — صحّحه من صفحة /ledger ثم اختبر.")
                if res and res[0] not in (502, 503, 504, 522, 524):
                    _http_error(res[0], res[1], 2)
            except _AIErr:
                raise
            except Exception:
                _relay["prefer"] = False
        if url.startswith(_GHOST) and _relay_cfg():
            timeout = min(timeout, 12)   # يوجد مرحّل احتياطي: لا داعي لانتظار طويل على الاتصال المباشر
        for _attempt in range(3):
            req = urllib.request.Request(url, data=data, headers=hdr, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                try: msg = e.read().decode("utf-8", "replace")[:400]
                except Exception: msg = ""
                if _http_error(e.code, msg, _attempt):
                    time.sleep(2 * (_attempt + 1)); continue
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError, ValueError) as e:
                last = _net_reason(e)
                break
        if last and url.startswith(_GHOST) and _relay_cfg():
            try:
                res = _relay_req(url, hdr, data, _relay_to, "POST")
                if res and 200 <= res[0] < 300:
                    _relay["prefer"] = True
                    return json.loads(res[1])
                if res and res[0] == 401:
                    raise _AIErr("تعذّر الاتصال المباشر بـGoogle، ومفتاح الربط مع السجل السحابي (LIS_KEY) غير صحيح — صحّحه من صفحة /ledger.")
                if res:
                    _http_error(res[0], res[1], 2)
            except _AIErr:
                raise
            except Exception as e2:
                last += " | relay: " + _redact(type(e2).__name__ + ": " + str(e2))
                try:   # v240: محاولة ثانية عبر المرحّل (غالباً الفشل الأول بسبب بطء الرفع لا حجب)
                    res = _relay_req(url, hdr, data, _relay_to, "POST")
                    if res and 200 <= res[0] < 300:
                        _relay["prefer"] = True
                        return json.loads(res[1])
                except Exception:
                    pass
        if last:
            # محاولة بديلة عبر curl (تتجاوز مشاكل SSL/بروكسي بايثون المضمّن)
            res = _curl_request(url, hdr, data, timeout, "POST")
            if res:
                code, txt = res
                if 200 <= code < 300:
                    try: return json.loads(txt)
                    except Exception: pass
                else:
                    _http_error(code, txt, 2)
            raise _AIErr("تعذّر الاتصال بخدمة الذكاء: " + last + ((" | " + _last_net["err"]) if _last_net["err"] else ""))
        raise _AIErr("ردّ غير متوقع من الخدمة.")

    def _get(url, headers, timeout=15):
        hdr = dict(headers, **{"User-Agent": _UA})
        req = urllib.request.Request(url, headers=hdr, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError:
            return None
        except Exception:
            try:
                rr = _relay_req(url, hdr, None, timeout, "GET")
                if rr and 200 <= rr[0] < 300:
                    return json.loads(rr[1])
            except Exception:
                pass
            res = _curl_request(url, hdr, None, timeout, "GET")
            if res and 200 <= res[0] < 300:
                try: return json.loads(res[1])
                except Exception: return None
            return None

    _BAD = re.compile(r"image|tts|live|audio|vision|embed|robot|imagen|veo|aqa|exp|thinking|computer|native|gemma|learnlm|banana", re.I)

    def _pick_gemini_model(key, forced=""):
        if forced:
            return forced
        if _model_cache["model"] and _model_cache["key"] == key and time.time() - _model_cache["t"] < 6 * 3600:
            return _model_cache["model"]
        best = ""
        j = _get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", {"x-goog-api-key": key})
        cands = []
        for m in (j or {}).get("models", []):
            n = (m.get("name") or "").replace("models/", "")
            if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                continue
            if "flash" not in n or _BAD.search(n):
                continue
            nums = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)", n)[:2]] or [0]
            lite = 1 if "lite" in n else 0
            prev = 1 if "preview" in n else 0
            cands.append((prev, -nums[0], lite, n))   # نفضّل المستقر، الأحدث، ثم Flash قبل Lite
        if cands:
            cands.sort()
            best = cands[0][3]
        best = best or "gemini-flash-latest"
        _model_cache.update({"t": time.time(), "key": key, "model": best})
        return best

    _groq_cache = {"t": 0, "key": "", "model": ""}
    _GROQ_BAD = re.compile(r"whisper|tts|guard|orpheus|playai|distil|embed|safeguard|compound", re.I)
    _GROQ_PREF = ("llama-3.3-70b-versatile", "openai/gpt-oss-120b", "meta-llama/llama-4-scout",
                  "openai/gpt-oss-20b", "qwen/qwen3", "llama-3.1-8b-instant")

    def _pick_groq_model(key, forced="", refresh=False):
        """يختار موديل Groq شغّال فعلاً من قائمة حسابك (الأسماء القديمة تنحذف من Groq فيطلع MODEL_404)."""
        if forced and not refresh:
            return forced
        if (not refresh and _groq_cache["model"] and _groq_cache["key"] == key
                and time.time() - _groq_cache["t"] < 6 * 3600):
            return _groq_cache["model"]
        j = _get("https://api.groq.com/openai/v1/models", {"Authorization": "Bearer " + key})
        ids = []
        for m in (j or {}).get("data", []):
            n = m.get("id") or ""
            if n and m.get("active", True) and not _GROQ_BAD.search(n):
                ids.append(n)
        best = ""
        for pref in _GROQ_PREF:
            for n in ids:
                if n.startswith(pref):
                    best = n
                    break
            if best:
                break
        best = best or (ids[0] if ids else "llama-3.3-70b-versatile")
        _groq_cache.update({"t": time.time(), "key": key, "model": best})
        return best

    def _call_ai(cfg, system, messages):
        key = cfg["key"]
        if not key:
            raise _AIErr("NO_KEY")
        if cfg["provider"] == "anthropic":
            body = {"model": cfg["model"] or "claude-haiku-5-5", "max_tokens": 2048, "system": system,
                    "messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
            j = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, body, 60)
            try:
                txt = "".join(b.get("text", "") for b in j["content"] if b.get("type") == "text").strip()
                if txt:
                    return txt
            except Exception:
                pass
            raise _AIErr("جاء ردّ غير مفهوم من الخدمة.")
        if cfg["provider"] == "groq":
            j = None
            for attempt in range(2):
                model = _pick_groq_model(key, cfg["model"], refresh=(attempt > 0))
                body = {"model": model, "temperature": 0.3, "max_tokens": 2048,
                        "messages": [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in messages]}
                try:
                    j = _post("https://api.groq.com/openai/v1/chat/completions", {"Authorization": "Bearer " + key}, body, 40)
                    break
                except _AIErr as e:
                    if str(e) == "MODEL_404" and attempt == 0:
                        continue
                    if str(e) == "MODEL_404":
                        raise _AIErr("ما لقيت موديل شغّال بحساب Groq. تأكد من المفتاح وأن الحساب مفعّل.")
                    raise
            try:
                return j["choices"][0]["message"]["content"].strip()
            except Exception:
                raise _AIErr("جاء ردّ غير مفهوم من الخدمة.")
        # Gemini
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user" if m["role"] == "user" else "model", "parts": [{"text": m["content"]}]} for m in messages],
                "generationConfig": {"temperature": 0.3, "maxOutputTokens": 4096,
                                 "thinkingConfig": {"thinkingBudget": 0}}}
        # v35: عند 503/ازدحام/429 يجرّب موديلات بديلة بالتتابع (مع فاصل قصير) بدل ما يفشل من أول موديل
        _first = _pick_gemini_model(key, cfg["model"])
        _order = [_first] + [m_ for m_ in ("gemini-2.5-flash", "gemini-flash-latest", "gemini-2.5-flash-lite", "gemini-flash-lite-latest", "gemini-2.0-flash") if m_ != _first]
        _last = None
        _empty = None
        _deadline = time.time() + 90      # سقف كلي: ما ننتظر أكثر من 90 ثانية مهما كثرت الموديلات
        try:
            for _i, model in enumerate(_order):
                if _i:
                    if time.time() > _deadline:
                        break
                    time.sleep(1.5)
                _tl.fast = (_i < len(_order) - 1)
                _url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model
                try:
                    try:
                        j = _post(_url, {"x-goog-api-key": key}, body, 40)
                    except _AIErr as e400:
                        if "HTTP 400" not in str(e400):
                            raise
                        # بعض الموديلات ما تقبل إيقاف التفكير: أعد المحاولة بدونه
                        b2 = json.loads(json.dumps(body))
                        b2["generationConfig"].pop("thinkingConfig", None)
                        j = _post(_url, {"x-goog-api-key": key}, b2, 40)
                except _AIErr as e:
                    _last = e
                    if str(e) == "MODEL_404":
                        _model_cache["t"] = 0
                        continue
                    if "مشغولة" in str(e) or "HTTP 429" in str(e):
                        continue
                    raise
                try:
                    parts = j["candidates"][0]["content"]["parts"]
                    txt = "".join(p.get("text", "") for p in parts).strip()
                    if txt:
                        return txt
                except Exception:
                    pass
                fb = (j.get("promptFeedback") or {}).get("blockReason")
                if fb:
                    raise _AIErr("الخدمة امتنعت عن الرد على هذا الطلب.")
                _empty = _AIErr("جاء ردّ فارغ من الخدمة. أعد المحاولة.")
        finally:
            _tl.fast = False
        _tl.fast = False
        if _last is not None and str(_last) == "MODEL_404":
            raise _AIErr("الموديل المختار غير متاح. امسح خانة الموديل من «إعدادات الذكاء» ليختار البرنامج تلقائياً.")
        if _last is not None and "HTTP 429" in str(_last):
            raise _AIErr("مفتاح Gemini المجاني وصل للحد المسموح (طلبات بالدقيقة أو باليوم) على الموديلات المجرَّبة. انتظر دقيقتين وأعد المحاولة مرة وحدة، وإذا تكرر فالحد يومي ويتجدد تلقائياً؛ أو استخدم مفتاحاً من مشروع آخر. تفاصيل Google: %s" % str(_last)[:260])
        if _last is not None:
            raise _AIErr("جرّبت %d موديلات Gemini وكلها مشغولة حالياً عند Google (ازدحام مؤقت). أعد المحاولة بعد دقائق. آخر رد: %s" % (len(_order), str(_last)[:160]))
        raise _empty or _AIErr("تعذّر الاتصال بالموديل.")

    # ------------------------------------------------ قراءة القيم من صورة جهاز (CBC...)
    def _pick_groq_vision_model(key):
        j = _get("https://api.groq.com/openai/v1/models", {"Authorization": "Bearer " + key})
        ids = [m.get("id") or "" for m in (j or {}).get("data", []) if m.get("active", True)]
        for pref in ("meta-llama/llama-4-scout", "meta-llama/llama-4-maverick"):
            for n in ids:
                if n.startswith(pref):
                    return n
        return ""

    def _call_ai_vision(cfg, prompt, img_b64, mime="image/jpeg"):
        if cfg.get("vkey"):      # v31: مزوّد قراءة الصور المستقل (يتجاوز مزوّد الدردشة لو ما يدعم الصور)
            cfg = {**cfg, "provider": cfg.get("vprovider") or "gemini", "key": cfg["vkey"], "model": cfg.get("vmodel") or ""}
        key = cfg["key"]
        if not key:
            raise _AIErr("NO_KEY")
        if cfg["provider"] == "anthropic":
            body = {"model": cfg["model"] or "claude-haiku-5-5", "max_tokens": 2048,
                    "messages": [{"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": img_b64}},
                        {"type": "text", "text": prompt}]}]}
            j = _post("https://api.anthropic.com/v1/messages", {"x-api-key": key, "anthropic-version": "2023-06-01"}, body, 90)
            txt = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text").strip()
            if txt:
                return txt
            raise _AIErr("جاء ردّ غير مفهوم من الخدمة.")
        if cfg["provider"] == "groq":
            model = _pick_groq_vision_model(key)
            if not model:
                raise _AIErr("حساب Groq ما فيه موديل يقرأ الصور. ضع مفتاح Gemini (مجاني) بخانة «مزوّد قراءة الصور» في إعدادات الذكاء — تبقى الدردشة على Groq والصور تُقرأ تلقائياً بـGemini.")
            body = {"model": model, "temperature": 0, "max_tokens": 2048,
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, img_b64)}}]}]}
            j = _post("https://api.groq.com/openai/v1/chat/completions", {"Authorization": "Bearer " + key}, body, 90)
            try:
                return j["choices"][0]["message"]["content"].strip()
            except Exception:
                raise _AIErr("جاء ردّ غير مفهوم من الخدمة.")
        # v34: قراءة الصور بتجربة عدة موديلات (MODEL_404 / مشغول / الحد المجاني) بدل ما تفشل من أول موديل
        _first = _pick_gemini_model(key, cfg["model"])
        _order = [_first] + [m_ for m_ in ("gemini-2.5-flash", "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-pro") if m_ != _first]
        _last = None
        for model in _order:
            body = {"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": mime, "data": img_b64}}, {"text": prompt}]}],
                    "generationConfig": {"temperature": 0, "maxOutputTokens": 4096, "thinkingConfig": {"thinkingBudget": 0}}}
            url_ = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model
            try:
                try:
                    j = _post(url_, {"x-goog-api-key": key}, body, 90)
                except _AIErr as e400:
                    if "HTTP 400" not in str(e400):
                        raise
                    body["generationConfig"].pop("thinkingConfig", None)
                    j = _post(url_, {"x-goog-api-key": key}, body, 90)
            except _AIErr as e_:
                _last = e_
                if str(e_) == "MODEL_404" or "مشغولة" in str(e_) or "HTTP 429" in str(e_):
                    continue
                raise
            try:
                txt = "".join(p_.get("text", "") for p_ in j["candidates"][0]["content"]["parts"]).strip()
                if txt:
                    return txt
            except Exception:
                pass
            _last = _AIErr("جاء ردّ فارغ من الخدمة. أعد المحاولة.")
        if _last is not None and str(_last) == "MODEL_404":
            raise _AIErr("ما لقيت موديل Gemini متاح لقراءة الصور بهذا المفتاح. امسح خانة «موديل قراءة الصور» وأعد المحاولة.")
        raise _last or _AIErr("جاء ردّ فارغ من الخدمة. أعد المحاولة.")

    @bp.route("/ai/api/extract-image", methods=["POST"])
    def ai_extract_image():
        """يقرأ قيم الباراميترات من صورة نتيجة محفوظة بالتحليل ويرجّعها كاقتراح (ما يحفظ شي — العميل يراجع ويحفظ)."""
        if not _allowed() and not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"]:
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء."), 200
        d = request.get_json(silent=True) or {}
        try:
            ot_id, img_id = int(d.get("order_test_id")), int(d.get("image_id"))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="طلب غير صالح."), 400
        db = get_db()
        row = db.execute("SELECT filename FROM lis_result_images WHERE id=? AND order_test_id=?", (img_id, ot_id)).fetchone()
        if not row:
            return jsonify(ok=False, error="الصورة غير موجودة."), 404
        # v180: كان يستثني الحقول النصية (result_type='Text') فما يقرأ وصف RBC/WBC/Platelets ولا الـConclusion بالـBlood film.
        params = db.execute("SELECT tp.id, tp.name, tp.result_type FROM test_parameters tp JOIN order_tests ot "
                            "ON ot.test_definition_id=tp.test_definition_id WHERE ot.id=? "
                            "ORDER BY tp.sort_order, tp.id", (ot_id,)).fetchall()
        if not params:
            return jsonify(ok=False, error="هذا التحليل ما فيه حقول."), 400
        text_ids = {p_["id"] for p_ in params if str(p_["result_type"] or "").lower() == "text"}
        try:
            from PIL import Image
            import io, base64
            path = os.path.join(UPLOAD_DIR, "result_images", row["filename"])
            _op = path[:-4] + ".orig.jpg"     # v207: الأصل غير المنظَّف إن وُجد
            if os.path.exists(_op):
                path = _op
            from PIL import ImageOps
            im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
            im.thumbnail((1500, 1500) if d.get("small") else (2000, 2000))      # v180: 1600→2000 لتُقرأ الخطوط الصغيرة بورقة التقرير؛ v240: small= محاولة إعادة بصورة أخف
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=80 if d.get("small") else 90)
            b64 = base64.b64encode(buf.getvalue()).decode()
        except Exception as exc:
            return jsonify(ok=False, error="تعذّر قراءة ملف الصورة: %s" % exc), 500
        num_names = [p_["name"] for p_ in params if p_["id"] not in text_ids]
        txt_names = [p_["name"] for p_ in params if p_["id"] in text_ids]
        prompt = ("هذه صورة نتيجة تحليل مختبري: شاشة/ورقة جهاز، أو تقرير مطبوع (مثل Blood Film فيه جدول نسب ثم أسطر RBC / WBC / Platelets / Conclusion). "
                  "استخرج كل ما هو ظاهر بوضوح فقط. "
                  "الحقول الرقمية المطلوبة بالضبط: " + json.dumps(num_names, ensure_ascii=False) + ". القيمة رقم كما يظهر بالصورة بدون وحدة وبدون علامة %. ")
        if txt_names:
            prompt += ("الحقول النصية المطلوبة بالضبط: " + json.dumps(txt_names, ensure_ascii=False) + ". "
                       "للحقل النصي انسخ النص المطبوع حرفياً كما هو بالضبط (نفس الكلمات والحروف الكبيرة/الصغيرة وعلامات الاستفهام والرموز مثل ➔ أو ->)، بدون إضافة أو تلخيص أو تصحيح، وبدون العنوان الذي قبله. الأسطر التي التفّت بسبب عرض الصفحة فقط تُدمج بسطر واحد "
                       "(مثلاً سطر «RBC: hypochromic microcytic with anisocytosis» ← قيمة RBC_desc هي «hypochromic microcytic with anisocytosis»؛ "
                       "وسطر WBC ← WBC_desc، وسطر Platelets ← Platelets_desc). "
                       "حقل Conclusion: انسخ كل نقاطه، نقطة بكل سطر، مفصولة بـ \\n بدون رمز النقطة. ")
        prompt += 'رموز واختصارات خط الطبيب الفاحص (وسّعها بالحقول النصية واكتب المصطلح كاملاً دائماً): «N» وحدها أو «N.N» أو «N.C,N.C» = «Normochromic normocytic»؛ «W» وحدها = «Within normal limits»؛ علامة ✓ بجانب RBCs/WBCs/PLT = طبيعي (اكتب «NORMAL» كقيمة الحقل فقط وسيُستبدل بجملة المختبر الطبيعية)؛ رمز دائرة وبوسطها نقطة = «Target cells»، رمز يشبه السيجار = «Cigar cells»، رمز يشبه قطرة الماء = «Tear drop cells»؛ وإذا كان أمام الرمز سهم نازل ↓ فهذا معناه «Few» قبل المصطلح (مثل «Few target cells»، «Few cigar cells») ولا تكتب السهم نفسه؛ ممنوع أي سهم ↑ ↓ داخل حقول RBC وWBC وPlatelets (الوصف النصي)؛ الاختصار APC = «Anisopoikilocytosis»، وأحياناً يليه بين قوسين رموز السيجار/القطرة فاكتب: «Anisopoikilocytosis (Cigar cells, Tear drop cells)» (كلمة cells اختيارية)؛ رمز المثلث Δ يبدأ قسم الاستنتاج (Conclusion)، وكل جملة فيه تبدأ بسهم أو برمز من الرموز أعلاه وقد تُرقَّم 1 و2…: اكتب كل جملة بسطر مستقل؛ إن بدأت بسهم فاكتب «→ » (إشارة لليمين) ثم أكمل الجملة، وإن بدأت برمز خلية فحوّله لمصطلحه الكامل؛ أي رمز آخر لا تعرفه ولا يوجد بقائمة الرموز المعلَّمة أدناه: لا تخمّنه، اكتب مكانه «[?وصف قصير لشكل الرمز]» (مثل «[?مربع بداخله خط]»). قد تصلك حتى 5 أوراق للمريض الواحد. ' + _sym_gloss_prompt()
        prompt += ("إذا كانت الحقول نسباً مئوية لفلم دموي (Neutrophils, Lymphocytes, ...) فمجموعها يجب أن يساوي 100 تقريباً: "
                   "إن لم يطابق المجموع 100 فأعد قراءة الأرقام بتمعّن (الأرقام المتشابهة مثل 4/2 و 74/76 تتلخبط بسهولة). "
                   "أرجع JSON فقط بالشكل {\"اسم الحقل\": \"القيمة\"} بنفس أسماء الحقول أعلاه. "
                   "لا تخمّن ولا تحسب: لو القيمة غير ظاهرة أو غير واضحة اتركها خارج JSON. لا تكتب أي شرح. "
                   "وأضف مفتاحًا إضافيًا \"__patient_name\" فيه اسم المريض المكتوب على الشاشة/الورقة كما يظهر بالضبط، أو \"\" لو غير ظاهر.")
        try:
            txt = _call_ai_vision(cfg, prompt, b64)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except Exception:
            data = {}
        norm = lambda x: re.sub(r"[^a-z0-9%#]", "", str(x).lower())
        by_name = {norm(p_["name"]): p_["id"] for p_ in params}
        values = {}
        device_name = str(data.pop("__patient_name", "") or "").strip()[:80]
        # مطابقة اسم المريض على شاشة الجهاز مع اسمه (الإنكليزي) بالزيارة — للتأكد أن الصورة لنفس المريض
        expected, name_match = "", None
        try:
            pr = db.execute("SELECT p.full_name, p.full_name_en FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                            "JOIN visits v ON v.id=o.visit_id JOIN patients p ON p.id=v.patient_id WHERE ot.id=?", (ot_id,)).fetchone()
            if pr:
                expected = (pr["full_name_en"] or "").strip() or ((pr["full_name"] or "").strip() if re.search(r"[A-Za-z]", pr["full_name"] or "") else "")
            toks = lambda x: {t for t in re.findall(r"[a-z]+", str(x).lower()) if len(t) > 1}
            a, b = toks(device_name), toks(expected)
            if a and b:
                import difflib as _dl   # v230: تهجئات متقاربة (Zainab/Zaineb، Kadhim/Kasim) تُعدّ نفس الكلمة
                _hit = sum(1 for w in a if any(w == z or _dl.SequenceMatcher(None, w, z).ratio() >= 0.7 for z in b))
                name_match = _hit >= min(2, len(a), len(b))
        except Exception:
            pass
        for k, v in data.items():
            pid = by_name.get(norm(k))
            if not pid:   # WBC ↔ WBCs وما يشابهها
                nk = norm(k)
                pid = by_name.get(nk + "s") or (by_name.get(nk[:-1]) if nk.endswith("s") else None)
            if pid and pid in text_ids:      # v180: حقل نصي — يُقبل النص كما قُرئ (أسطر مفصولة بـ \n)
                if isinstance(v, list):
                    v = "\n".join(str(x_).strip() for x_ in v if str(x_).strip())
                tv = str(v if v is not None else "").replace("\r", "").strip()
                tv = re.sub(r"^(?:[•●\*]|-(?!>))\s*", "", tv, flags=re.M)
                tv = _expand_abbr(tv, k)   # v192
                if tv and tv.lower() not in ("null", "none", "n/a", "-"):
                    values[str(pid)] = tv[:2000]
                continue
            vs = str(v).replace(",", ".").replace("%", "").strip()
            if pid and re.fullmatch(r"-?\d+(\.\d+)?", vs):
                values[str(pid)] = vs
        if not values:
            return jsonify(ok=False, error="ما قدرت أقرأ قيم واضحة من هذه الصورة. جرّب صورة أوضح أو أدخلها يدوياً.")
        return jsonify(ok=True, values=values, count=len(values), device_name=device_name, expected_name=expected, name_match=name_match)

    @bp.route("/ai/api/extract-request", methods=["POST"])
    def ai_extract_request():
        """v185: يقرأ ورقة/أوراق طلب الطبيب من صورة ويرجّع اقتراحاً للمراجعة — ما يحفظ شي."""
        if not _allowed() and not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"] and not cfg.get("vkey"):
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء."), 200
        d = request.get_json(silent=True) or {}
        img = str(d.get("image") or "")
        if not img or len(img) > 7000000:
            return jsonify(ok=False, error="الصورة فارغة أو كبيرة جداً."), 400
        mime = d.get("mime") if d.get("mime") in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"
        known = [str(x)[:80] for x in (d.get("tests") or [])[:250]]
        prompt = ('You read a photo of one or SEVERAL handwritten/printed physician request papers, prescriptions or sticky notes sent to a medical laboratory in Iraq (Arabic and English, often handwritten). The photo may be rotated. '
                  'Each separate paper or sticky note is ONE request. Return JSON only: {"requests":[{"patient_name": string or null, "age": number or null, "age_unit": "Y" or "M" or "D" or null, "gender": "M" or "F" or null, "referring_doctor": string or null, "sample_no": string or null, "tests": [string], "clinical_notes": string or null, "date": string or null}]}. '
                  'patient_name = the patient name exactly as written (keep Arabic as Arabic). age = the number written next to age, age_unit Y for years, M for months, D for days; if only a number is written assume Y. gender from the male/female tick or words; null if unclear. '
                  'tests = ONLY the laboratory tests requested, one string per test, as written (e.g. "CBC", "Retic", "TSH", "Hb electrophoresis", "B.film"). Split lists written on one line into separate items. Do NOT put diagnoses or symptoms in tests; put those in clinical_notes. '
                  'referring_doctor = the requesting doctor shown by a handwritten name, stamp or signature; IGNORE the printed letterhead/logo of the laboratory itself. '
                  'Do NOT expand, translate or rename abbreviations: write every test exactly as it appears on the paper (for example "TFT", "LFT", "RFT", "S.iron", "Viral screen", "TORCH", "Lipid profile", "Coag study", "GOT", "TSB"). Keep a panel name as ONE item (do not list its members). If several abbreviations are written run together without spaces or commas, split them into separate items. '
                  'IMPORTANT: the image may be a SCREENSHOT from WhatsApp/Telegram/a gallery or camera app. Ignore ALL app interface: status bar, clock, battery, signal, the sender/contact name and timestamp in the top bar (for example a name with "yesterday 9:54 PM"), buttons and icons. '
                  'That sender/contact name is NOT the patient and NOT the doctor. The patient name and doctor are ONLY what is handwritten/printed ON the paper itself. The paper may be rotated 90 or 180 degrees: read it as rotated. '
                  'A number written inside a circle or in brackets on the paper (like (3) or a circled 3) is the patient\'s own serial number: return it as sample_no (digits only), never as age or part of the name. Age is the number followed by yr/y/year/سنة. '
                  'referring_doctor must come from the paper only; if no doctor is written on the paper use null. '
                  'Never guess: use null / empty list when something is not legible. A paper with only tests and no name still counts as one request with patient_name null. '
                  'Known test names/abbreviations in this laboratory (only to help read handwriting, do not add tests that are not written): ' + json.dumps(known))
        try:
            txt = _call_ai_vision(cfg, prompt, img, mime)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except Exception:
            data = {}
        out = []
        for r in (data.get("requests") or [])[:12]:
            if not isinstance(r, dict):
                continue
            try:
                age = float(r.get("age")) if r.get("age") not in (None, "") else None
            except (TypeError, ValueError):
                age = None
            out.append({"patient_name": str(r.get("patient_name") or "").strip()[:80] or None,
                        "age": age,
                        "age_unit": r.get("age_unit") if r.get("age_unit") in ("Y", "M", "D") else None,
                        "gender": r.get("gender") if r.get("gender") in ("M", "F") else None,
                        "referring_doctor": str(r.get("referring_doctor") or "").strip()[:80] or None,
                        "sample_no": (re.sub(r"\D", "", str(r.get("sample_no") or ""))[:6] or None),
                        "tests": [str(t).strip()[:60] for t in (r.get("tests") or []) if str(t).strip()][:60],
                        "clinical_notes": str(r.get("clinical_notes") or "").strip()[:300] or None,
                        "date": str(r.get("date") or "").strip()[:30] or None})
        if not out:
            return jsonify(ok=False, error="ما قدرت أقرأ طلباً واضحاً من هذه الصورة. جرّب صورة أوضح أو أدخله يدوياً.")
        return jsonify(ok=True, requests=out)

    @bp.route("/ai/api/extract-abbr", methods=["POST"])
    def ai_extract_abbr():
        """يقرأ المختصرات/صور الخلايا ويرجّعها للمراجعة — لا يحفظ شيئاً."""
        if not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"] or not (cfg["key"] or cfg.get("vkey")):
            return jsonify(ok=False, error="فعّل المساعد وأدخل مفتاح الذكاء من الإعدادات.")
        img = str((request.get_json(silent=True) or {}).get("image") or "")
        if not img or len(img) > 7000000:
            return jsonify(ok=False, error="الصورة فارغة أو كبيرة جداً.")
        prompt = ('This image is from a hematology lab: a list of abbreviations/symbols with meanings, a hand-drawn cell symbol, or a blood cell photo. '
                  'Return JSON only: {"items":[{"field":"RBC|WBC|Platelet|Conclusion|*","code":"","glyph":"","meaning":""}]}. '
                  'Copy written codes and meanings exactly. For a single cell picture or drawing give one item naming the morphology; if unsure return an empty list. Never guess.')
        try:
            m = re.search(r"\{.*\}", _call_ai_vision(cfg, prompt, img, "image/jpeg"), re.S)
            rows = json.loads(m.group(0)).get("items") if m else []
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        except Exception:
            rows = []
        items = [{k: str(r.get(k) or "")[:300] for k in ("field", "code", "glyph", "meaning")} for r in (rows or [])[:60] if isinstance(r, dict)]
        if not items:
            return jsonify(ok=False, error="ما قدرت أقرأ شيئاً واضحاً. اكتب المعنى يدوياً.")
        return jsonify(ok=True, items=items)

    @bp.route("/ai/api/extract-prices", methods=["POST"])
    def ai_extract_prices():
        """v206: يقرأ قائمة أسعار/كلف مختبر شريك من صورة ويرجّع صفوف للمراجعة — ما يحفظ شي."""
        if not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"] and not cfg.get("vkey"):
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء."), 200
        d = request.get_json(silent=True) or {}
        img = str(d.get("image") or "")
        if not img or len(img) > 7000000:
            return jsonify(ok=False, error="الصورة فارغة أو كبيرة جداً."), 400
        mime = d.get("mime") if d.get("mime") in ("image/jpeg", "image/png", "image/webp") else "image/jpeg"
        prompt = ('You read a photo/screenshot of a PRICE LIST sent by a medical laboratory (Arabic/English). Ignore app UI, headers, phone numbers and logos. '
                  'Return JSON only: {"rows":[{"name": test name exactly as written, "cost": number}]}. One row per test with its price. '
                  'cost is the price in the list as a plain number (remove thousands separators and currency words). If two price columns exist, use the one that is the price charged to the sending laboratory (the single/main price column). '
                  'Skip rows without a price. Never invent rows or numbers.')
        try:
            txt = _call_ai_vision(cfg, prompt, img, mime)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except Exception:
            data = {}
        rows = []
        for r in (data.get("rows") or [])[:600]:
            if isinstance(r, dict) and r.get("name"):
                c = _pl_parse_cost(r.get("cost"))
                if c is not None:
                    rows.append({"name": str(r["name"]).strip()[:120], "cost": c})
        if not rows:
            return jsonify(ok=False, error="ما قدرت أقرأ أسعاراً واضحة من الصورة. جرّب صورة أوضح أو ملف Excel.")
        return jsonify(ok=True, rows=_pl_match_rows(get_db(), rows))

    @bp.route("/ai/api/extract-culture", methods=["POST"])
    def ai_extract_culture():
        """v175: يقرأ تقرير الزرع (Vitek/Microbiology Chart) من صورة ويرجّعه كاقتراح للمراجعة — ما يحفظ شي."""
        if not _allowed() and not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"]:
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء."), 200
        d = request.get_json(silent=True) or {}
        try:
            ot_id, img_id = int(d.get("order_test_id")), int(d.get("image_id"))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="طلب غير صالح."), 400
        db = get_db()
        row = db.execute("SELECT filename FROM lis_result_images WHERE id=? AND order_test_id=?", (img_id, ot_id)).fetchone()
        if not row:
            return jsonify(ok=False, error="الصورة غير موجودة."), 404
        try:
            from PIL import Image, ImageOps
            import io, base64
            im = ImageOps.exif_transpose(Image.open(os.path.join(UPLOAD_DIR, "result_images", row["filename"]))).convert("RGB")
            im.thumbnail((2000, 2000))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=90)
            b64 = base64.b64encode(buf.getvalue()).decode()
        except Exception as exc:
            return jsonify(ok=False, error="تعذّر قراءة ملف الصورة: %s" % exc), 500
        prompt = ("This is a photo or screenshot of a microbiology culture & sensitivity report (e.g. bioMerieux Vitek 'Microbiology Chart Report'). "
                  "The photo may be rotated; read it in its correct orientation. Return JSON only, no explanation: "
                  '{"__patient_name": string or null, "specimen": string or null, "source": string or null, "collected": string or null, '
                  '"growth": "growth" or "no_growth", "organisms": [{"name": string, "count": string or null, '
                  '"results": [{"name": antimicrobial name exactly as printed, "r": "S" or "I" or "R", "mic": string or ""}]}]}. '
                  "r must be the printed Interpretation letter; strip any '*' mark. If the interpretation is not S, I or R (e.g. '+'), leave that row out. "
                  "Read both side-by-side columns of the susceptibility table. Never guess or invent values; omit anything not clearly visible. "
                  "specimen = the type of specimen if a ticked/highlighted one is visible (e.g. Urine). __patient_name = patient name exactly as printed.")
        try:
            txt = _call_ai_vision(cfg, prompt, b64)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except Exception:
            data = {}
        device_name = str(data.pop("__patient_name", "") or "").strip()[:80]
        clean = _culture_clean(data)
        if not clean["organisms"] and clean["growth"] != "no_growth":
            return jsonify(ok=False, error="ما قدرت أقرأ بكتيريا ومضادات واضحة من هذه الصورة. جرّب صورة أوضح أو أدخلها يدوياً.")
        expected, name_match = "", None
        try:
            pr = db.execute("SELECT p.full_name, p.full_name_en FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                            "JOIN visits v ON v.id=o.visit_id JOIN patients p ON p.id=v.patient_id WHERE ot.id=?", (ot_id,)).fetchone()
            if pr:
                expected = (pr["full_name_en"] or "").strip() or ((pr["full_name"] or "").strip() if re.search(r"[A-Za-z]", pr["full_name"] or "") else "")
            toks = lambda x: {t for t in re.findall(r"[a-z]+", str(x).lower()) if len(t) > 1}
            a, b = toks(device_name), toks(expected)
            if a and b:
                import difflib as _dl   # v230: تهجئات متقاربة (Zainab/Zaineb، Kadhim/Kasim) تُعدّ نفس الكلمة
                _hit = sum(1 for w in a if any(w == z or _dl.SequenceMatcher(None, w, z).ratio() >= 0.7 for z in b))
                name_match = _hit >= min(2, len(a), len(b))
        except Exception:
            pass
        return jsonify(ok=True, data=clean, device_name=device_name, expected_name=expected, name_match=name_match)

    @bp.route("/ai/api/extract-slip", methods=["POST"])
    def ai_extract_slip():
        """v181: صورة قصاصة/قصاصات كتبها الطبيب (Retic, Corrected Retic, Blood Film, BMA, BMB, سوائل CSF/Ascitic/Synovial...) ← يوزّع كل نص على التحليل والحقل المناسب لهذا المريض. اقتراح فقط — ما يحفظ."""
        if not _allowed() and not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"]:
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء."), 200
        d = request.get_json(silent=True) or {}
        b64 = str(d.get("image") or "")
        if not b64 or len(b64) > 9000000:
            return jsonify(ok=False, error="الصورة فارغة أو كبيرة جداً."), 400
        try:
            ids = [int(x) for x in (d.get("order_test_ids") or [])][:60]
        except (TypeError, ValueError):
            return jsonify(ok=False, error="طلب غير صالح."), 400
        if not ids:
            return jsonify(ok=False, error="لا توجد تحاليل بهذه الصفحة."), 400
        db = get_db()
        tests, by_key = [], {}
        norm = lambda x: re.sub(r"[^a-z0-9%#]", "", str(x).lower())
        for oid in ids:
            tr = db.execute("SELECT td.id AS tdid, td.name FROM order_tests ot JOIN test_definitions td ON td.id=ot.test_definition_id WHERE ot.id=?", (oid,)).fetchone()
            if not tr:
                continue
            ps = db.execute("SELECT id, name, result_type FROM test_parameters WHERE test_definition_id=? ORDER BY sort_order, id", (tr["tdid"],)).fetchall()
            if not ps:
                continue
            tests.append({"ot": oid, "test": tr["name"], "fields": [p_["name"] for p_ in ps]})
            for p_ in ps:
                by_key[(oid, norm(p_["name"]))] = (p_["id"], str(p_["result_type"] or "").lower() == "text", p_["name"])
        if not tests:
            return jsonify(ok=False, error="لا توجد حقول نتائج بهذه الصفحة."), 400
        prompt = ("This is a photo of one or more small slips/notes (handwritten or printed) written by the doctor for ONE patient. Each slip belongs to one lab test "
                  "(e.g. Retic count, Corrected retic count, Blood film (RBC/WBC/Platelets/Conclusion), Bone marrow aspirate BMA, Bone marrow biopsy BMB, fluids such as CSF, ascitic, pleural, synovial). "
                  "Decide which test each piece of text belongs to, using ONLY these tests of this patient: " + json.dumps(tests, ensure_ascii=False) + ". "
                  "Return JSON only: {\"__patient_name\": string or \"\", \"items\": [{\"ot\": number, \"field\": exact field name from that test, \"value\": string}], \"unplaced\": [string]}. "
                  "value: copy the written text VERBATIM (same words, abbreviations, numbers, symbols); numeric fields = the number only, without unit. Multi-line conclusions: one item, lines separated by \\n. "
                  "Put in unplaced any written text that does not clearly belong to one of the listed tests/fields (do not force it). If a word is illegible, skip it. Never invent, never compute. No explanation.")
        try:
            txt = _call_ai_vision(cfg, prompt, b64)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except Exception:
            data = {}
        out = []
        for it in (data.get("items") or []):
            try:
                oid = int(it.get("ot"))
            except (TypeError, ValueError, AttributeError):
                continue
            hit = by_key.get((oid, norm(it.get("field", ""))))
            if not hit:
                continue
            pid, is_text, fname = hit
            v = it.get("value")
            if isinstance(v, list):
                v = "\n".join(str(x_).strip() for x_ in v if str(x_).strip())
            v = str(v if v is not None else "").replace("\r", "").strip()
            if not v or v.lower() in ("null", "none", "n/a", "-"):
                continue
            if is_text:
                v = v[:2000]
            else:
                v = v.replace(",", ".").replace("%", "")
                if not re.fullmatch(r"-?\d+(\.\d+)?", v):
                    continue
            out.append({"ot": oid, "pid": pid, "field": fname, "value": v})
        unplaced = [str(x_).strip()[:300] for x_ in (data.get("unplaced") or []) if str(x_).strip()][:10]
        if not out:
            return jsonify(ok=False, error="ما قدرت أربط النص بتحاليل هذا المريض. تأكد أن التحاليل مضافة للمريض وأن الخط واضح." + (" (نصوص بلا مكان: %s)" % " | ".join(unplaced) if unplaced else ""))
        return jsonify(ok=True, items=out, unplaced=unplaced, device_name=str(data.get("__patient_name") or "").strip()[:80])

    @bp.route("/api/order-tests/<int:ot_id>/device-info")
    def ot_device_info(ot_id):
        """الاسم الإنكليزي والعمر للمريض — يُكتبان بجهاز الـCBC (الجهاز يحسب النسب الطبيعية حسب العمر)."""
        if not session.get("user_id"):
            return jsonify(ok=False), 401
        db = get_db()
        r = db.execute("SELECT p.full_name, p.full_name_en, p.age, p.age_unit, p.gender FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                       "JOIN visits v ON v.id=o.visit_id JOIN patients p ON p.id=v.patient_id WHERE ot.id=?", (ot_id,)).fetchone()
        if not r:
            return jsonify(ok=False), 404
        return jsonify(ok=True, name_en=(r["full_name_en"] or "").strip(), name=(r["full_name"] or "").strip(),
                       age=r["age"], age_unit=r["age_unit"] or "Years", gender=r["gender"] or "")

    @bp.route("/ai/api/crop-image", methods=["POST"])
    def ai_crop_image():
        """قص تلقائي: الذكاء الصناعي يحدد مستطيل المنحنى (Chromatogram) داخل صورة الجهاز، والبرنامج يقصه
        (يبقي أرقام المحاور وأسماء القمم) ويستبدل الصورة المحفوظة. الأصل يبقى بنفس المجلد باسم _orig."""
        if not _allowed() and not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"]:
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء."), 200
        d = request.get_json(silent=True) or {}
        try:
            ot_id, img_id = int(d.get("order_test_id")), int(d.get("image_id"))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="طلب غير صالح."), 400
        db = get_db()
        row = db.execute("SELECT i.filename, ot.status FROM lis_result_images i JOIN order_tests ot "
                         "ON ot.id=i.order_test_id WHERE i.id=? AND i.order_test_id=?", (img_id, ot_id)).fetchone()
        if not row:
            return jsonify(ok=False, error="الصورة غير موجودة."), 404
        if row["status"] == "Verified":
            return jsonify(ok=False, error="النتيجة معتمدة — افتحها للتعديل أولاً."), 400
        try:
            from PIL import Image
            import io, base64
            path = os.path.join(UPLOAD_DIR, "result_images", row["filename"])
            full = Image.open(path).convert("RGB")
            small = full.copy()
            small.thumbnail((1600, 1600))
            buf = io.BytesIO()
            small.save(buf, "JPEG", quality=88)
            b64 = base64.b64encode(buf.getvalue()).decode()
        except Exception as exc:
            return jsonify(ok=False, error="تعذّر قراءة ملف الصورة: %s" % exc), 500
        prompt = ("This is a photo or screenshot of a laboratory instrument screen/printout (hemoglobin electrophoresis, "
                  "protein electrophoresis, HPLC or similar), possibly photographed at an angle. Find the tightest "
                  "quadrilateral that contains the chromatogram/curve plot with its axes and peak labels TOGETHER WITH the "
                  "numeric results table (fractions / peaks / percentages) if there is one. Exclude menus, toolbars, "
                  "buttons, desk, monitor frame and any background. Give the 4 corners of that region exactly as it appears "
                  "in the photo (it may be tilted), as x,y normalized 0-1000 with the origin at the top-left. "
                  "Reply with JSON only: {\"tl\":[x,y],\"tr\":[x,y],\"br\":[x,y],\"bl\":[x,y]}. If there is no plot, reply {}.")
        try:
            txt = _call_ai_vision(cfg, prompt, b64)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            bb = json.loads(m.group(0)) if m else {}
            quad = [(float(bb[k][0]), float(bb[k][1])) for k in ("tl", "tr", "br", "bl")]
        except Exception:
            return jsonify(ok=False, error="ما قدرت أحدد منطقة المنحنى بهذي الصورة. جرّب صورة أوضح.")
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        if min(xs + ys) < -20 or max(xs + ys) > 1020:
            return jsonify(ok=False, error="المنطقة الي حدّدها الذكاء غير منطقية. جرّب صورة أوضح أو اتركها كاملة.")
        # مساحة المضلع (Shoelace) لازم تكون معقولة
        area = abs(sum(quad[k][0] * quad[(k + 1) % 4][1] - quad[(k + 1) % 4][0] * quad[k][1] for k in range(4))) / 2.0
        if area < 0.06 * 1000 * 1000:
            return jsonify(ok=False, error="المنطقة الي حدّدها الذكاء صغيرة جداً. جرّب صورة أوضح أو اتركها كاملة.")
        # هامش صغير للخارج حتى ما ينقص رقم من المحاور
        cx, cy = sum(xs) / 4.0, sum(ys) / 4.0
        quad = [(max(0, min(1000, cx + (x - cx) * 1.02)), max(0, min(1000, cy + (y - cy) * 1.02))) for x, y in quad]
        out_dir = os.path.join(UPLOAD_DIR, "result_images")
        base, _ext = os.path.splitext(row["filename"])
        new_name = base.split("_crop")[0] + "_crop%s.png" % uuid.uuid4().hex[:5]
        try:
            import lab_media
            lab_media.rectify_and_clean(path, os.path.join(out_dir, new_name), quad)
        except Exception as exc:
            return jsonify(ok=False, error="تعذّر معالجة الصورة: %s" % exc), 500
        db.execute("UPDATE lis_result_images SET filename=? WHERE id=?", (new_name, img_id))
        db.commit()
        return jsonify(ok=True, url=url_for("static", filename="uploads/result_images/" + new_name))

    @bp.route("/ai/api/cbc-curve-boxes", methods=["POST"])
    def ai_cbc_curve_boxes():
        """يحدد أماكن منحنيات CBC داخل الصورة فقط (مستطيلات). القص يتم من بكسلات الصورة الأصلية، ولا يُعاد رسم أي منحنى."""
        if not _allowed() and not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"] or not cfg["key"]:
            return jsonify(ok=False, error="المساعد متوقف أو بدون مفتاح. تكدر تحدد المنحنيات يدوياً بالسحب.")
        b64 = str((request.get_json(silent=True) or {}).get("image") or "")
        if not b64 or len(b64) > 4000000:
            return jsonify(ok=False, error="صورة غير صالحة أو كبيرة.")
        prompt = ("This is a CBC hematology analyzer printout or screen. Locate each graph: WBC histogram, RBC histogram, "
                  "PLT histogram, and the DIFF scattergram. Each box must include the whole plot with its axes and title, "
                  "and no text tables or patient details. Coordinates are x1,y1,x2,y2 normalized 0-1000, origin top-left. "
                  "Omit graphs that are not present. Reply with JSON only: "
                  "{\"WBC\":[x1,y1,x2,y2],\"RBC\":[...],\"PLT\":[...],\"DIFF\":[...]}")
        try:
            txt = _call_ai_vision(cfg, prompt, b64)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        boxes = {}
        try:
            raw = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
            for k in ("WBC", "RBC", "PLT", "DIFF"):
                try:
                    x1, y1, x2, y2 = [max(0.0, min(1000.0, float(v))) / 1000 for v in raw[k]]
                except (KeyError, TypeError, ValueError):
                    continue
                if x2 - x1 >= 0.03 and y2 - y1 >= 0.03:
                    boxes[k] = [x1, y1, x2 - x1, y2 - y1]
        except Exception:
            boxes = {}
        if not boxes:
            return jsonify(ok=False, error="ما لكيت منحنيات بالصورة. حددها يدوياً بالسحب.")
        return jsonify(ok=True, boxes=boxes)

    @bp.route("/ai/api/hb-extract", methods=["POST"])
    def ai_hb_extract():
        """يقرأ جدول القمم من صورة Hb Electrophoresis ويرجّعه كاقتراح للمراجعة (ما يحفظ شي).
        الأرقام تُنسخ كما هي مطبوعة؛ أي حقل غير ظاهر يبقى فارغاً."""
        if not _allowed() and not session.get("user_id"):
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"]:
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء (أو أدخل الجدول يدوياً)."), 200
        d = request.get_json(silent=True) or {}
        try:
            ot_id, img_id = int(d.get("order_test_id")), int(d.get("image_id"))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="طلب غير صالح."), 400
        db = get_db()
        row = db.execute("SELECT filename FROM lis_result_images WHERE id=? AND order_test_id=?", (img_id, ot_id)).fetchone()
        if not row:
            return jsonify(ok=False, error="الصورة غير موجودة."), 404
        try:
            from PIL import Image
            import io, base64
            im = Image.open(os.path.join(UPLOAD_DIR, "result_images", row["filename"])).convert("RGB")
            im.thumbnail((1800, 1800))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=90)
            b64 = base64.b64encode(buf.getvalue()).decode()
        except Exception as exc:
            return jsonify(ok=False, error="تعذّر قراءة ملف الصورة: %s" % exc), 500
        prompt = (
            "This is a photo/screenshot of a hemoglobin electrophoresis/HPLC result from a laboratory instrument. "
            "Classify it as one of: \"printout\" (thermal printout with columns Peak/Time/ABS/Area/Result), "
            "\"hplc\" (screen table with Peak Name/RT/Area/Area%/Concentration), "
            "\"capillary\" (capillary electrophoresis screen with fraction values such as Hb A, Hb D or Hb S, Hb A2). "
            "Copy the numbers EXACTLY as printed (keep marks like 0.1*). Never calculate, correct or guess: "
            "a value that is not clearly visible must be an empty string. Do not interpret the result. "
            "Reply with JSON only: {\"source\":\"printout|hplc|capillary\","
            "\"device_line\":\"short device info that is visible, e.g. Run Number / Inj # / Rack / Column temp / Instr. N\","
            "\"peaks\":[{\"name\":\"\",\"rt\":\"\",\"abs\":\"\",\"area\":\"\",\"pct\":\"\",\"conc\":\"\"}],"
            "\"total_area\":\"\"}. "
            "Field meaning: printout -> rt=Time, pct=Result; hplc -> pct=Area %, conc=Concentration; "
            "capillary -> pct=the fraction percentage (rt only if a migration position is printed).")
        try:
            txt = _call_ai_vision(cfg, prompt, b64)
        except _AIErr as e:
            return jsonify(ok=False, error=str(e))
        m = re.search(r"\{.*\}", txt, re.S)
        try:
            import lab_hbcurve as hbc
            data = hbc.normalize(json.loads(m.group(0)) if m else {})
        except Exception:
            data = None
        if not data or not data["peaks"]:
            return jsonify(ok=False, error="ما قدرت أقرأ جدول القمم من هذه الصورة. جرّب صورة أوضح أو أدخل الجدول يدوياً.")
        return jsonify(ok=True, data=data, svg=hbc.curve_svg(data))

    # ---------------------------------------------------------------- context
    def _age_years(age, unit):
        try:
            a = float(age)
        except Exception:
            return None
        u = (unit or "Years").lower()
        return a / 12 if u.startswith("m") else a / 365 if u.startswith("d") else a / 52 if u.startswith("w") else a

    def _to_years(v, unit):
        return _age_years(v, unit) or 0

    def _ref_text(db, tpid, gender, ay):
        try:
            rows = db.execute("SELECT * FROM reference_ranges WHERE test_parameter_id=?", (tpid,)).fetchall()
        except Exception:
            return ""
        g = (gender or "").lower()[:1]
        best = None
        for r in rows:
            rg = (r["gender"] or "Both").lower()[:1]
            if rg not in ("b", g) and not (rg == "b"):
                if rg != g:
                    continue
            if ay is not None:
                lo = _to_years(r["age_from"] or 0, r["age_from_unit"])
                hi = _to_years(r["age_to"] if r["age_to"] is not None else 120, r["age_to_unit"])
                if not (lo <= ay <= hi + 0.999):
                    continue
            best = r
            if rg == g:
                break
        if not best:
            return ""
        if best["range_text"]:
            return str(best["range_text"]).strip()
        if best["low"] is not None and best["high"] is not None:
            return "%g-%g" % (best["low"], best["high"])
        if best["low"] is not None:
            return ">=%g" % best["low"]
        if best["high"] is not None:
            return "<=%g" % best["high"]
        return ""

    def _val(num, txt):
        if num is not None:
            return "%g" % num
        return (txt or "").strip()

    def _visit_context(visit_id):
        db = get_db()
        try:
            v = db.execute("SELECT v.id, v.patient_id, v.fasting, v.created_at, p.gender, p.age, p.age_unit "
                           "FROM visits v JOIN patients p ON p.id=v.patient_id WHERE v.id=?", (visit_id,)).fetchone()
            if not v:
                return None, None
            ay = _age_years(v["age"], v["age_unit"])
            rows = db.execute(
                "SELECT td.name tname, tp.id tpid, tp.name pname, tp.unit unit, r.value_numeric vn, r.value_text vt, r.flag flag "
                "FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                "JOIN test_definitions td ON td.id=ot.test_definition_id "
                "JOIN results r ON r.order_test_id=ot.id JOIN test_parameters tp ON tp.id=r.test_parameter_id "
                "WHERE o.visit_id=? AND (r.value_numeric IS NOT NULL OR (r.value_text IS NOT NULL AND TRIM(r.value_text)<>'')) "
                "ORDER BY ot.id, tp.id LIMIT 220", (visit_id,)).fetchall()
            lines, abn, cur = [], 0, None
            for r in rows:
                if r["tname"] != cur:
                    cur = r["tname"]
                    lines.append("\n[%s]" % cur)
                ref = _ref_text(db, r["tpid"], v["gender"], ay)
                prev = db.execute(
                    "SELECT r.value_numeric vn, r.value_text vt, v.created_at ca FROM results r "
                    "JOIN order_tests ot ON ot.id=r.order_test_id JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id "
                    "WHERE v.patient_id=? AND v.id<? AND r.test_parameter_id=? "
                    "AND (r.value_numeric IS NOT NULL OR (r.value_text IS NOT NULL AND TRIM(r.value_text)<>'')) "
                    "ORDER BY v.id DESC LIMIT 1", (v["patient_id"], visit_id, r["tpid"])).fetchone()
                flag = (r["flag"] or "Normal")
                if flag != "Normal":
                    abn += 1
                s = "- %s: %s %s" % (r["pname"], _val(r["vn"], r["vt"]), r["unit"] or "")
                if ref:
                    s += " | المدى الطبيعي: %s" % ref
                if flag != "Normal":
                    s += " | الحالة: %s" % flag
                if prev:
                    s += " | السابق: %s (%s)" % (_val(prev["vn"], prev["vt"]), (prev["ca"] or "")[:10])
                lines.append(s)
            head = "المريض: %s، العمر: %s %s، الصيام: %s" % (
                {"m": "ذكر", "f": "أنثى"}.get((v["gender"] or "").lower()[:1], v["gender"] or "غير محدد"),
                v["age"] if v["age"] is not None else "غير محدد", v["age_unit"] or "", v["fasting"] or "غير محدد")
            if len(lines) == 0:
                return head, None
            return head, head + "\nعدد النتائج غير الطبيعية: %d\n" % abn + "\n".join(lines)
        finally:
            try: db.close()
            except Exception: pass

    SYSTEM = ("أنت «مساعد المختبر» داخل نظام مختبر تحليلات مرضية. تساعد الفني والطبيب بتفسير النتائج المسجّلة فقط. "
              "التزم بالقواعد: (1) اعتمد على القيم المعطاة ولا تخترع قيماً. (2) النتائج الحالية تُقارن بالمدى الطبيعي المرفق وبالنتيجة السابقة إن وُجدت. "
              "(3) هذا تفسير مخبري مساعد وليس تشخيصاً نهائياً؛ اذكر أن القرار للطبيب المعالج. (4) اكتب بالعربية الواضحة وباختصار ومنظّم بنقاط، "
              "وابدأ بالأهم (القيم الخطرة/غير الطبيعية). (5) لا تذكر أدوية بجرعات. (6) إذا السؤال خارج نطاق المختبر قل ذلك باختصار.")
    ACTIONS = {
        "assess": "قيّم الحالة العامة من النتائج: ما اللافت؟ وما الأنماط التي تجمع عدة نتائج معاً؟",
        "interpret": "فسّر كل النتائج غير الطبيعية: معنى الارتفاع/الانخفاض، والأسباب المحتملة الشائعة بإيجاز.",
        "compare": "قارن النتائج الحالية بالزيارة السابقة: ما الذي تحسّن وما الذي ساء وما الذي ثبت؟ (استخدم عمود السابق).",
        "abnormal": "اذكر النتائج غير الطبيعية فقط مرتبة حسب الأهمية، مع قيمة كل نتيجة ومداها الطبيعي.",
        "extra": "اقترح فحوصات إضافية قد يطلبها الطبيب لتوضيح النتائج غير الطبيعية، مع سبب كل فحص بجملة.",
        "comment": "اكتب تعليقاً مخبرياً قصيراً (3-5 أسطر) مناسباً للطباعة أسفل التقرير، بلغة مهنية محايدة.",
        "summary": "اكتب ملخصاً سريرياً مختصراً للمريض موجهاً للطبيب: أبرز نتائج هذه الزيارة، واتجاه التغيّر عبر الزيارات السابقة (تحسّن/استقرار/تدهور) اعتماداً على سجل الزيارات المرفق، وأهم نقاط المتابعة. إن لم توجد زيارات سابقة قل ذلك.",
        "test": "حلّل الفحص المحدد بالتفصيل: معنى كل معامل غير طبيعي، والعلاقة بين المعاملات ببعضها (مثل الراسب مع المظهر والـpH)، وما الذي يستحق التأكيد أو إعادة الفحص، ثم اذكر باختصار أي ارتباط مهم مع بقية فحوصات الزيارة.",
        "report": "اكتب تقريراً شاملاً منظماً: ملخص، النتائج غير الطبيعية، المقارنة بالسابق، توصيات متابعة عامة.",
    }

    # ---------------------------------------------------------------- jobs
    def _run_job(jid, cfg, system, messages):
        try:
            txt = _call_ai(cfg, system, messages)
            out = {"done": True, "ok": True, "text": txt}
        except _AIErr as e:
            out = {"done": True, "ok": False, "error": str(e)}
        except Exception as e:
            out = {"done": True, "ok": False, "error": "خطأ غير متوقع بالمساعد. البرنامج يشتغل عادي."}
        with _jobs_lock:
            _jobs[jid] = dict(out, t=time.time())

    def _gc():
        with _jobs_lock:
            for k in [k for k, v in _jobs.items() if time.time() - v.get("t", time.time()) > 600]:
                _jobs.pop(k, None)

    @bp.route("/ai/api/chat", methods=["POST"])
    def ai_chat():
        if not _allowed():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد متوقف من الإعدادات."), 403
        if not cfg["key"]:
            return jsonify(ok=False, error="NO_KEY"), 200
        d = request.get_json(silent=True) or {}
        msg = (d.get("message") or "").strip()[:3000]
        action = d.get("action") or ""
        if action in ACTIONS:
            msg = ACTIONS[action]
        if not msg:
            return jsonify(ok=False, error="اكتب سؤالك أولاً."), 400
        ctx_txt, note = "", ""
        try:
            vid = int(d.get("visit_id") or 0)
        except Exception:
            vid = 0
        try:
            otid = int(d.get("order_test_id") or 0)
        except Exception:
            otid = 0
        if action == "summary" and not _plus_flag("ai_summary"):
            return jsonify(ok=False, error="ملخص المريض متوقف من «إعدادات الإضافات»."), 403
        if action == "test" and not _plus_flag("ai_test_btn"):
            return jsonify(ok=False, error="تحليل الفحص متوقف من «إعدادات الإضافات»."), 403
        if otid and not vid:
            vid = _ot_visit(otid)
        extra_ctx = ""
        if action == "summary" and vid:
            extra_ctx = _patient_history(vid)
        elif action == "test" and otid:
            extra_ctx = _ot_focus(otid)
        if vid:
            try:
                head, ctx = _visit_context(vid)
                if ctx and extra_ctx:
                    ctx = ctx + "\n\n" + extra_ctx
                if ctx:
                    ctx_txt = "بيانات الزيارة الحالية (بدون هوية المريض):\n" + ctx
                elif head:
                    note = "هذه الزيارة ما فيها نتائج مدخلة بعد."
            except Exception:
                ctx_txt = ""
        system = SYSTEM + ("\n\n" + ctx_txt if ctx_txt else "\n\n(لا توجد زيارة محددة؛ أجب كسؤال عام بالمختبر.)")
        if note:
            system += "\n" + note
        hist = []
        for m in (d.get("history") or [])[-8:]:
            if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str):
                hist.append({"role": m["role"], "content": m["content"][:4000]})
        while hist and hist[0]["role"] != "user":
            hist.pop(0)
        messages = hist + [{"role": "user", "content": msg}]
        _gc()
        jid = uuid.uuid4().hex
        with _jobs_lock:
            _jobs[jid] = {"done": False, "t": time.time()}
        threading.Thread(target=_run_job, args=(jid, cfg, system, messages), daemon=True).start()
        return jsonify(ok=True, job=jid)

    @bp.route("/ai/api/job/<jid>")
    def ai_job(jid):
        if not _allowed():
            return jsonify(done=True, ok=False, error="سجّل الدخول أولاً."), 401
        with _jobs_lock:
            j = _jobs.get(jid)
        if not j:
            return jsonify(done=True, ok=False, error="انتهت صلاحية الطلب. أعد السؤال.")
        return jsonify({k: v for k, v in j.items() if k != "t"})

    @bp.route("/ai/api/status")
    def ai_status():
        c = _cfg()
        return jsonify(version="LIS-AI v3", enabled=c["enabled"], has_key=bool(c["key"]), provider=c["provider"])

    @bp.route("/ai/api/save-settings", methods=["POST"])
    def ai_save_settings():
        if not _allowed():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        db = get_db()
        try:
            prov = d.get("provider") if d.get("provider") in ("gemini", "groq", "anthropic") else "gemini"
            set_setting(db, "ai_provider", prov)
            set_setting(db, "ai_enabled", "1" if d.get("enabled", True) else "0")
            set_setting(db, "ai_model", re.sub(r"[^A-Za-z0-9._:-]", "", (d.get("model") or ""))[:80])
            k = (d.get("key") or "").strip()
            if k:
                set_setting(db, "ai_api_key", re.sub(r"\s", "", k)[:200])
            if d.get("clear_key"):
                set_setting(db, "ai_api_key", "")
            vp = d.get("vision_provider") if d.get("vision_provider") in ("gemini", "groq", "anthropic") else "gemini"
            set_setting(db, "ai_vision_provider", vp)
            set_setting(db, "ai_vision_model", re.sub(r"[^A-Za-z0-9._:-]", "", (d.get("vision_model") or ""))[:80])
            vk = (d.get("vision_key") or "").strip()
            if vk:
                set_setting(db, "ai_vision_key", re.sub(r"\s", "", vk)[:200])
            if d.get("clear_vision_key"):
                set_setting(db, "ai_vision_key", "")
            db.commit()
            # v-keyfix2: نسخة دائمة خارج القاعدة (تبقى بعد التحديث/إعادة التنصيب/استبدال القاعدة)
            try:
                _bk = _key_backup_read()
                _bk.update({"provider": prov, "enabled": bool(d.get("enabled", True)),
                            "model": re.sub(r"[^A-Za-z0-9._:-]", "", (d.get("model") or ""))[:80],
                            "vision_provider": vp,
                            "vision_model": re.sub(r"[^A-Za-z0-9._:-]", "", (d.get("vision_model") or ""))[:80]})
                if k:
                    _bk["key"] = re.sub(r"\s", "", k)[:200]
                if d.get("clear_key"):
                    _bk["key"] = ""
                if vk:
                    _bk["vision_key"] = re.sub(r"\s", "", vk)[:200]
                if d.get("clear_vision_key"):
                    _bk["vision_key"] = ""
                _key_backup_write(_bk)
                _key_synced["sig"] = None
            except Exception:
                pass
        finally:
            try: db.close()
            except Exception: pass
        _cfg_cache["t"] = 0
        _model_cache["t"] = 0
        return jsonify(ok=True)

    @bp.route("/ai/api/export-defaults")
    def ai_export_defaults():
        """v31: ينزّل ai_defaults.json بكل إعدادات الذكاء الحالية (بما فيها المفاتيح) لتضعه ضمن ملف التحديث للعميل."""
        if not _allowed():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        c = _cfg(True)
        out = {"provider": c["provider"], "model": c["model"], "key": c["key"], "enabled": "1" if c["enabled"] else "0",
               "vision_provider": c["vprovider"], "vision_model": c["vmodel"], "vision_key": c["vkey"]}
        return Response(json.dumps(out, ensure_ascii=False, indent=2), mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=ai_defaults.json"})

    @bp.route("/ai/api/test", methods=["POST"])
    def ai_test():
        if not _allowed():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg(True)
        try:
            t = _call_ai(cfg, "رد بكلمة واحدة فقط.", [{"role": "user", "content": "قل: جاهز"}])
            return jsonify(ok=True, text=t[:60])
        except _AIErr as e:
            return jsonify(ok=False, error="أدخل المفتاح أولاً." if str(e) == "NO_KEY" else str(e))

    @bp.route("/ai/assistant")
    def ai_page():
        if not _allowed():
            return Response("<meta charset=utf-8><body dir=rtl style='font-family:Tahoma;padding:20px'>سجّل الدخول من الشاشة الرئيسية أولاً.</body>", 401, mimetype="text/html")
        return Response(_PAGE, mimetype="text/html")

    @bp.route("/ai/settings")
    def ai_settings_page():
        if not _allowed():
            return Response("<meta charset=utf-8><body dir=rtl style='font-family:Tahoma;padding:20px'>سجّل الدخول من الشاشة الرئيسية أولاً.</body>", 401, mimetype="text/html")
        c = _cfg(True)
        html = _SET_PAGE.replace("__PROV__", c["provider"]).replace("__EN__", "1" if c["enabled"] else "0") \
            .replace("__HASKEY__", "1" if c["key"] else "0").replace("__MODEL__", re.sub(r"[^A-Za-z0-9._:-]", "", c["model"])) \
            .replace("__VPROV__", c["vprovider"]).replace("__VHASKEY__", "1" if c["vkey"] else "0") \
            .replace("__VMODEL__", re.sub(r"[^A-Za-z0-9._:-]", "", c["vmodel"]))
        return Response(html, mimetype="text/html")

    # ---------------------------------------------------------------- floating button
    _FAB = ('<script id="lis-ai-fab">(function(){try{if(window.top!==window.self||document.getElementById("lis-ai-btn"))return;'
            'var m=location.pathname.match(/\\/visits\\/(\\d+)\\/results/)||location.pathname.match(/\\/patient-card\\/(\\d+)/);var vid=m?m[1]:"";var w=location.pathname.match(/\\/workbench\\/result\\/(\\d+)/);var otid=w?w[1]:"";'
            'var b=document.createElement("button");b.id="lis-ai-btn";b.type="button";b.title="مساعد المختبر (AI)";'
            'b.innerHTML="<span style=\\"font-weight:800;letter-spacing:.5px\\">AI</span>";'
            'b.style.cssText="position:fixed;left:18px;bottom:74px;z-index:99998;width:52px;height:52px;border-radius:50%;border:0;cursor:pointer;'
            'background:linear-gradient(135deg,#0f766e,#14b8a6);color:#fff;font-size:15px;box-shadow:0 6px 18px rgba(15,118,110,.45);font-family:Tahoma,sans-serif";'
            'var p=document.createElement("div");p.id="lis-ai-panel";p.style.cssText="position:fixed;left:0;top:0;height:100%;width:min(440px,100vw);z-index:99999;'
            'background:#fff;box-shadow:6px 0 30px rgba(0,0,0,.25);transform:translateX(-105%);transition:transform .25s";'
            'p.innerHTML="<iframe style=\\"width:100%;height:100%;border:0\\" title=\\"AI\\"></iframe>";'
            'var open=false;b.onclick=function(){open=!open;if(open){var f=p.firstChild;if(!f.src||window.__lisAiAuto){f.src="/ai/assistant?embed=1"+(vid?"&visit_id="+vid:"")+(otid?"&ot_id="+otid:"")+(window.__lisAiAuto?"&auto="+window.__lisAiAuto:"");window.__lisAiAuto="";}}'
            'p.style.transform=open?"translateX(0)":"translateX(-105%)";b.style.display=open?"none":"block";};'
            'window.addEventListener("message",function(e){if(e.data==="lis-ai-close"){open=false;p.style.transform="translateX(-105%)";b.style.display="block";}});'
            'var st=document.createElement("style");st.textContent="@media print{#lis-ai-btn,#lis-ai-panel{display:none!important}}";(document.head||document.body).appendChild(st);document.body.appendChild(p);document.body.appendChild(b);}catch(e){}})();</script>').encode("utf-8")

    @app.after_request
    def _lis_ai_inject(resp):
        try:
            if resp.status_code != 200 or resp.mimetype != "text/html" or resp.direct_passthrough:
                return resp
            if request.path.startswith("/ai/"):
                return resp
            data = resp.get_data()
            if b'id="lis-ai-fab"' in data or b"</body>" not in data or b"<html" not in data[:2000].lower():
                return resp
            if not _allowed():
                return resp
            if b"lis-sidebar-hidden" not in data:
                _p = request.path.lower()
                if any(x in _p for x in ("print", "pdf", "barcode", "labels", "/public", "login", "license", "portal", "designer", "/reports/archive/open", "qr")):
                    return resp
            if not _cfg()["enabled"]:
                return resp
            head, _, tail = data.rpartition(b"</body>")
            resp.set_data(head + _FAB + b"</body>" + tail)
        except Exception:
            pass
        return resp

    # ===== LIS-PLUS BEGIN (v1) =====
    # ---------------------------------------------------------------- LIS-PLUS (v1): مخزون / QC / تنبيهات / رسوم / أجهزة / ملخص المريض
    # كل شيء هنا إضافي: جداول جديدة بأسماء plus_* فقط، ولا يغيّر أي جدول أو صفحة موجودة. كل ميزة لها مفتاح إيقاف من /plus/settings.
    _PLUS_FLAGS = ("inventory", "qc", "alerts", "charts", "devices", "ai_summary", "ai_test_btn", "autolearn")

    def _lab_ok():
        return bool(session.get("designer_id")) or session.get("interface") in ("lab", "both")

    def _plus_flag(name):
        try:
            db = get_db()
            try:
                return (get_setting(db, "plus_" + name, "1") or "1") != "0"
            finally:
                try: db.close()
                except Exception: pass
        except Exception:
            return True

    def _plus_flags():
        return {n: _plus_flag(n) for n in _PLUS_FLAGS}

    def _plus_ensure():
        db = get_db()
        try:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS plus_items(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, unit TEXT DEFAULT '',
                base_qty REAL DEFAULT 0, base_at TEXT, min_qty REAL DEFAULT 0, created_at TEXT);
            CREATE TABLE IF NOT EXISTS plus_item_links(id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER NOT NULL,
                test_definition_id INTEGER NOT NULL, per_test REAL DEFAULT 1);
            CREATE TABLE IF NOT EXISTS plus_stock_log(id INTEGER PRIMARY KEY AUTOINCREMENT, item_id INTEGER, delta REAL, reason TEXT, ts TEXT);
            CREATE TABLE IF NOT EXISTS plus_qc_ctrl(id INTEGER PRIMARY KEY AUTOINCREMENT, test TEXT NOT NULL, level TEXT DEFAULT '',
                mean REAL NOT NULL, sd REAL NOT NULL, unit TEXT DEFAULT '', active INTEGER DEFAULT 1);
            CREATE TABLE IF NOT EXISTS plus_qc_runs(id INTEGER PRIMARY KEY AUTOINCREMENT, ctrl_id INTEGER NOT NULL, value REAL NOT NULL,
                ts TEXT, operator TEXT DEFAULT '', status TEXT DEFAULT 'ok', rule TEXT DEFAULT '', note TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS plus_devices(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, brand TEXT, model TEXT,
                profile TEXT DEFAULT '', mapping TEXT DEFAULT '', created_at TEXT);
            """)
            db.commit()
        finally:
            try: db.close()
            except Exception: pass

    def _now():
        return time.strftime("%Y-%m-%d %H:%M:%S")

    def _rows(sql, args=()):
        db = get_db()
        try:
            return [dict(r) for r in db.execute(sql, args).fetchall()]
        finally:
            try: db.close()
            except Exception: pass

    def _exec(sql, args=()):
        db = get_db()
        try:
            cur = db.execute(sql, args)
            db.commit()
            return cur.lastrowid
        finally:
            try: db.close()
            except Exception: pass
            if "plus_devices" in sql or "mapcodes" in sql:
                _astm_persist_now()

    _HAS_RESULT = ("EXISTS(SELECT 1 FROM results r WHERE r.order_test_id=ot.id AND "
                   "(r.value_numeric IS NOT NULL OR TRIM(COALESCE(r.value_text,''))<>''))")

    def _stock_rows():
        out = []
        for it in _rows("SELECT * FROM plus_items ORDER BY name"):
            links = _rows("SELECT l.id lid, l.test_definition_id tid, l.per_test per, td.name tname FROM plus_item_links l "
                          "LEFT JOIN test_definitions td ON td.id=l.test_definition_id WHERE l.item_id=?", (it["id"],))
            used = 0.0
            for l in links:
                try:
                    n = _rows("SELECT COUNT(DISTINCT ot.id) n FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                              "JOIN visits v ON v.id=o.visit_id WHERE ot.test_definition_id=? AND datetime(v.created_at)>=datetime(?) AND "
                              + _HAS_RESULT, (l["tid"], it["base_at"] or "1970-01-01 00:00:00"))[0]["n"]
                except Exception:
                    n = 0
                l["tests_done"] = n
                used += n * float(l["per"] or 0)
            rem = float(it["base_qty"] or 0) - used
            mn = float(it["min_qty"] or 0)
            status = "out" if rem <= 0 else "low" if rem <= mn else "ok"
            out.append({"id": it["id"], "name": it["name"], "unit": it["unit"], "remaining": round(rem, 2), "min": mn,
                        "base_qty": it["base_qty"], "base_at": it["base_at"], "used": round(used, 2), "status": status, "links": links})
        return out

    _CRIT_DEFAULT = "crit,panic,HH,LL"

    def _critical_where():
        db = get_db()
        try:
            raw = get_setting(db, "plus_critical_flags", _CRIT_DEFAULT) or _CRIT_DEFAULT
        finally:
            try: db.close()
            except Exception: pass
        toks = [t.strip().lower() for t in raw.split(",") if t.strip()]
        conds, args = [], []
        for t in toks:
            if len(t) <= 2:
                conds.append("LOWER(TRIM(r.flag))=?"); args.append(t)
            else:
                conds.append("LOWER(r.flag) LIKE ?"); args.append("%" + t + "%")
        return ("(" + " OR ".join(conds) + ")") if conds else "0", args

    def _alerts():
        res = {"critical": [], "pending": [], "stock": [], "qc": []}
        fl = _plus_flags()
        try:
            w, a = _critical_where()
            res["critical"] = _rows(
                "SELECT DISTINCT v.id vid, td.name tname, tp.name pname, r.value_numeric vn, r.value_text vt, r.flag flag "
                "FROM results r JOIN order_tests ot ON ot.id=r.order_test_id JOIN orders o ON o.id=ot.order_id "
                "JOIN visits v ON v.id=o.visit_id JOIN test_definitions td ON td.id=ot.test_definition_id "
                "JOIN test_parameters tp ON tp.id=r.test_parameter_id "
                "WHERE r.flag IS NOT NULL AND " + w + " AND datetime(v.created_at)>=datetime('now','-2 days') LIMIT 30", a)
        except Exception:
            pass
        try:
            res["pending"] = _rows(
                "SELECT v.id vid, td.name tname FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id "
                "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE datetime(v.created_at)<datetime('now','-1 day') "
                "AND datetime(v.created_at)>=datetime('now','-30 days') AND NOT " + _HAS_RESULT + " LIMIT 30")
        except Exception:
            pass
        if fl.get("inventory"):
            try:
                res["stock"] = [{"id": x["id"], "name": x["name"], "remaining": x["remaining"], "unit": x["unit"], "status": x["status"]}
                                for x in _stock_rows() if x["status"] != "ok"]
            except Exception:
                pass
        if fl.get("qc"):
            try:
                res["qc"] = _rows("SELECT c.id cid, c.test, c.level, r.status, r.rule FROM plus_qc_ctrl c JOIN plus_qc_runs r ON r.id="
                                  "(SELECT MAX(id) FROM plus_qc_runs WHERE ctrl_id=c.id) WHERE c.active=1 AND r.status IN ('fail','warn')")
            except Exception:
                pass
        return res

    def _westgard(vals, mean, sd):
        """vals: القيم من الأقدم للأحدث (الأحدث آخرها). يرجع (status, rule)."""
        if not sd or sd <= 0 or not vals:
            return "ok", ""
        z = [(v - mean) / sd for v in vals]
        cur = z[-1]
        if abs(cur) > 3:
            return "fail", "1-3s"
        if len(z) >= 2:
            a, b = z[-2], z[-1]
            if (a > 2 and b > 2) or (a < -2 and b < -2):
                return "fail", "2-2s"
            if (a > 2 and b < -2) or (a < -2 and b > 2):
                return "fail", "R-4s"
        if len(z) >= 4 and (all(x > 1 for x in z[-4:]) or all(x < -1 for x in z[-4:])):
            return "fail", "4-1s"
        if len(z) >= 10 and (all(x > 0 for x in z[-10:]) or all(x < 0 for x in z[-10:])):
            return "fail", "10x"
        if abs(cur) > 2:
            return "warn", "1-2s"
        return "ok", ""

    def _ot_visit(ot_id):
        try:
            r = _rows("SELECT o.visit_id vid FROM order_tests ot JOIN orders o ON o.id=ot.order_id WHERE ot.id=?", (ot_id,))
            return int(r[0]["vid"]) if r else 0
        except Exception:
            return 0

    def _patient_history(visit_id):
        """سجل الزيارات السابقة لنفس المريض (غير الطبيعي فقط) — بدون اسم أو رقم أو هاتف."""
        try:
            pv = _rows("SELECT patient_id pid, created_at ca FROM visits WHERE id=?", (visit_id,))
            if not pv:
                return ""
            vs = _rows("SELECT id, created_at ca FROM visits WHERE patient_id=? AND id<? ORDER BY id DESC LIMIT 6", (pv[0]["pid"], visit_id))
            if not vs:
                return "سجل الزيارات السابقة: لا توجد زيارات سابقة لهذا المريض."
            lines = ["سجل الزيارات السابقة (الأحدث أولاً، النتائج غير الطبيعية فقط):"]
            for v in vs:
                rr = _rows("SELECT td.name tname, tp.name pname, tp.unit unit, r.value_numeric vn, r.value_text vt, r.flag flag "
                           "FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN test_definitions td ON td.id=ot.test_definition_id "
                           "JOIN results r ON r.order_test_id=ot.id JOIN test_parameters tp ON tp.id=r.test_parameter_id "
                           "WHERE o.visit_id=? AND r.flag IS NOT NULL AND r.flag<>'Normal' AND "
                           "(r.value_numeric IS NOT NULL OR TRIM(COALESCE(r.value_text,''))<>'') LIMIT 25", (v["id"],))
                if not rr:
                    lines.append("- %s: كل النتائج المدخلة ضمن الطبيعي." % (v["ca"] or "")[:10])
                    continue
                lines.append("- %s:" % (v["ca"] or "")[:10])
                for r in rr:
                    val = ("%g" % r["vn"]) if r["vn"] is not None else (r["vt"] or "")
                    lines.append("    %s: %s %s (%s)" % (r["pname"], val, r["unit"] or "", r["flag"]))
            return "\n".join(lines)
        except Exception:
            return ""

    def _ot_focus(ot_id):
        try:
            r = _rows("SELECT td.name tname FROM order_tests ot JOIN test_definitions td ON td.id=ot.test_definition_id WHERE ot.id=?", (ot_id,))
            if not r:
                return ""
            return "ركّز التحليل على هذا الفحص تحديداً: [%s]. اربط بين معاملاته ببعضها، ثم بالفحوص الأخرى في الزيارة عند الحاجة." % r[0]["tname"]
        except Exception:
            return ""

    # ---------------------------------------------------------------- جسور الأجهزة: HL7 عبر TCP + ASTM عبر منفذ COM (إضافة لمستمع ASTM/TCP الموجود)
    import socket as _sk
    import threading as _th

    _HL7 = {"thread": None, "sock": None, "stop": _th.Event(), "port": 0}
    _SER = {}   # port -> {"thread":..., "stop": Event, "baud": n, "status": str}

    def _ah():
        import astm_host
        return astm_host

    def _hl7_to_records(msg):
        """يحوّل رسالة HL7 ORU إلى سجلات بنمط ASTM ليمرّ على نفس منطق المطابقة والحفظ الموجود."""
        segs = [x for x in re.split(r"[\r\n]+", msg) if x.strip()]
        pid, sid, ctrl = "", "", ""
        obx = []
        for sg in segs:
            f = sg.split("|")
            t = f[0][:3].upper()
            if t == "MSH" and len(f) > 9:
                ctrl = f[9]
            elif t == "PID" and len(f) > 3:
                pid = f[3].split("^")[0]
            elif t == "OBR":
                for k in (3, 2):
                    if len(f) > k and f[k].split("^")[0].strip():
                        sid = sid or f[k].split("^")[0].strip()
            elif t == "ORC":
                for k in (3, 2):
                    if len(f) > k and f[k].split("^")[0].strip():
                        sid = sid or f[k].split("^")[0].strip()
            elif t == "OBX" and len(f) > 5:
                if (f[2] or "").upper() in ("ED", "RP"):
                    continue
                comp = f[3].split("^")
                code = (comp[0] or (comp[1] if len(comp) > 1 else "")).strip()
                if not code:
                    continue
                unit = (f[6].split("^")[0] if len(f) > 6 else "")
                if (f[2] or "").upper() == "SN":
                    sc = f[5].split("^")
                    val = sc[1] if len(sc) > 1 else sc[0]
                else:
                    val = f[5]
                obx.append((code, val, unit))
        if not sid:
            sid = pid
        ts = time.strftime("%Y%m%d%H%M%S")
        recs = ["H|\\^&|||HL7BRIDGE||||||||P|1|" + ts, "P|1||" + pid, "O|1|" + sid]
        for i, (c, v, u) in enumerate(obx, 1):
            recs.append("R|%d|^^^%s|%s|%s" % (i, c.replace("|", " ").replace("^", " "), v.replace("|", " "), u.replace("|", " ")))
        recs.append("L|1|N")
        return recs, ctrl

    def _hl7_ack(ctrl, ok=True):
        ts = time.strftime("%Y%m%d%H%M%S")
        body = "MSH|^~\\&|LIS||||%s||ACK^R01|%s|P|2.3.1\rMSA|%s|%s\r" % (ts, ctrl or "0", "AA" if ok else "AE", ctrl or "0")
        return b"\x0b" + body.encode("ascii", "ignore") + b"\x1c\x0d"

    def _hl7_handle(conn, addr):
        conn.settimeout(30)
        buf = b""
        ah = _ah()
        try:
            while True:
                d = conn.recv(4096)
                if not d:
                    break
                buf += d
                while b"\x1c" in buf:
                    i = buf.index(b"\x1c")
                    raw, buf = buf[:i], buf[i + 2:]
                    raw = raw.lstrip(b"\x0b")
                    text = raw.decode("utf-8", "ignore")
                    try:
                        recs, ctrl = _hl7_to_records(text)
                        summary, status = ah.process_astm_message(recs)
                        ah.log_message("IN", text.replace("\r", " | "), status, "[HL7] " + summary)
                        conn.sendall(_hl7_ack(ctrl, True))
                    except Exception as e:
                        ah.log_message("IN", text.replace("\r", " | "), "Error", "[HL7] " + str(e))
                        conn.sendall(_hl7_ack("", False))
        except Exception:
            pass
        finally:
            try: conn.close()
            except Exception: pass

    def _hl7_serve(port, stop, holder):
        ah = _ah()
        s = _sk.socket(_sk.AF_INET, _sk.SOCK_STREAM)
        s.setsockopt(_sk.SOL_SOCKET, _sk.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", port)); s.listen(5); s.settimeout(1.0)
            holder["sock"] = s
            ah.log_message("SYSTEM", "", "Started", "HL7 listener on 0.0.0.0:%d" % port)
        except Exception as e:
            ah.log_message("SYSTEM", "", "Error", "HL7 listener failed on port %d: %s" % (port, e))
            return
        while not stop.is_set():
            try:
                c, a = s.accept()
            except _sk.timeout:
                continue
            except OSError:
                break
            _th.Thread(target=_hl7_handle, args=(c, a), daemon=True).start()
        try: s.close()
        except Exception: pass

    def _hl7_stop():
        _HL7["stop"].set()
        if _HL7["sock"]:
            try: _HL7["sock"].close()
            except Exception: pass
        _HL7["thread"], _HL7["sock"], _HL7["port"] = None, None, 0

    def _hl7_start(port):
        if _HL7["thread"] and _HL7["thread"].is_alive() and _HL7["port"] == port:
            return True
        _hl7_stop()
        _HL7["stop"] = _th.Event()
        _HL7["port"] = port
        t = _th.Thread(target=_hl7_serve, args=(port, _HL7["stop"], _HL7), daemon=True)
        _HL7["thread"] = t
        t.start()
        return True

    class _SerialConn:
        """يخلّي منفذ COM يتصرف مثل socket حتى يستخدم نفس معالج ASTM الموجود (ENQ/ACK/STX...)."""
        def __init__(self, ser):
            self.ser = ser
        def settimeout(self, t):
            self.ser.timeout = t
        def recv(self, n):
            d = self.ser.read(1)
            if not d:
                raise _sk.timeout()
            try:
                w = self.ser.in_waiting
            except Exception:
                w = 0
            if w:
                d += self.ser.read(min(w, n - 1))
            return d
        def sendall(self, b):
            self.ser.write(b)
            try: self.ser.flush()
            except Exception: pass
        def close(self):
            pass

    def _serial_loop(port, baud, stop, st):
        ah = _ah()
        import serial
        while not stop.is_set():
            try:
                ser = serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=1)
            except Exception as e:
                st["status"] = "تعذّر فتح %s: %s" % (port, e)
                stop.wait(5)
                continue
            st["status"] = "متصل"
            ah.log_message("SYSTEM", "", "Started", "Serial ASTM on %s @ %d" % (port, baud))
            try:
                while not stop.is_set():
                    ah._handle_connection(_SerialConn(ser), (port, 0))
            except Exception as e:
                st["status"] = "خطأ: %s" % e
            finally:
                try: ser.close()
                except Exception: pass
            stop.wait(2)

    def _serial_start(port, baud):
        try:
            import serial  # noqa: F401
        except Exception:
            return False, "مكتبة pyserial غير متوفرة بهذه النسخة من البرنامج."
        cur = _SER.get(port)
        if cur and cur["thread"].is_alive() and cur["baud"] == baud:
            return True, ""
        _serial_stop(port)
        st = {"stop": _th.Event(), "baud": baud, "status": "جاري الاتصال"}
        st["thread"] = _th.Thread(target=_serial_loop, args=(port, baud, st["stop"], st), daemon=True)
        _SER[port] = st
        st["thread"].start()
        return True, ""

    def _serial_stop(port):
        cur = _SER.pop(port, None)
        if cur:
            cur["stop"].set()

    def _cfg_get(key, default=""):
        db = get_db()
        try:
            return get_setting(db, key, default)
        finally:
            try: db.close()
            except Exception: pass

    def _cfg_set(key, val):
        db = get_db()
        try:
            set_setting(db, key, val)
            db.commit()
        finally:
            try: db.close()
            except Exception: pass
        _astm_persist_now()


    # ---------------------------------------------------------------- تعلّم تلقائي: رموز الجهاز غير المربوطة تُربط بالمعاملات (بالاسم/الأسماء الشائعة) وتُعاد معالجة العينة
    _AUTO = {"thread": None, "stop": _th.Event(), "last": 0}

    def _anorm(c):
        return re.sub(r"[^a-z0-9#%]", "", (c or "").lower())

    def _auto_param_index():
        idx = {}
        for p in _rows("SELECT id, name FROM test_parameters WHERE result_type='Numeric'"):
            for nm in [p["name"]] + _alias_codes(p["name"]):
                k = _anorm(nm)
                if k:
                    idx.setdefault(k, [])
                    if p["id"] not in idx[k]:
                        idx[k].append(p["id"])
        return idx

    def _auto_tick():
        ah = _ah()
        rows = _rows("SELECT id, raw_message rm, parsed_summary ps FROM host_interface_log WHERE direction='IN' AND id>? AND parsed_summary LIKE '%Unmatched:%' ORDER BY id LIMIT 20", (_AUTO["last"],))
        if not rows:
            return
        idx = None
        for r in rows:
            _AUTO["last"] = max(_AUTO["last"], r["id"])
            codes = []
            for part in (r["ps"] or "").split("Unmatched:", 1)[1].split(";"):
                part = part.strip()
                if not part or "(" in part:       # (specimen ...) = مشكلة عينة وليس رمز
                    continue
                fld = part.split("=", 1)[0]
                ps = [x for x in fld.replace("[HL7]", "").split("^") if x.strip()]
                codes.append((ps[-1] if ps else fld).strip())
            sender = ""
            try:
                h = (r["rm"] or "").split(" | ")[0].split("|")
                sender = (h[4].split("^")[0] if len(h) > 4 else "").strip()[:40]
            except Exception:
                pass
            added = []
            db = get_db()
            try:
                for code in codes:
                    if not code or db.execute("SELECT 1 FROM mapcodes WHERE receive_enabled=1 AND machine_code=? COLLATE NOCASE LIMIT 1", (code,)).fetchone():
                        continue
                    idx = idx or _auto_param_index()
                    for pid in idx.get(_anorm(code), [])[:6]:
                        db.execute("INSERT INTO mapcodes (test_parameter_id, machine_name, machine_code, send_enabled, receive_enabled) VALUES (?,?,?,0,1)", (pid, sender or "auto", code))
                        added.append(code)
                db.commit()
            finally:
                try: db.close()
                except Exception: pass
            if added:
                try:
                    recs = [x for x in (r["rm"] or "").replace(" | ", "\r").split("\r")]
                    summary, status = ah.process_astm_message(recs)
                    ah.log_message("IN", "[AUTO] reprocess", status, "[AUTO-LEARN] ربط %s ثم أُعيدت المعالجة: %s" % (", ".join(sorted(set(added))), summary))
                except Exception as e:
                    ah.log_message("IN", "[AUTO] reprocess", "Error", "[AUTO-LEARN] %s" % e)

    def _auto_loop(stop):
        try:
            row = _rows("SELECT COALESCE(MAX(id),0) m FROM host_interface_log")
            _AUTO["last"] = row[0]["m"] if row else 0
        except Exception:
            _AUTO["last"] = 0
        while not stop.is_set():
            try:
                if _plus_flag("autolearn"):
                    _auto_tick()
            except Exception as e:
                print("LIS-PLUS autolearn:", e)
            try:
                iv = float(_cfg_get("plus_autolearn_interval", "4") or 4)
            except Exception:
                iv = 4
            stop.wait(max(0.5, iv))

    def _auto_start():
        if _AUTO["thread"] and _AUTO["thread"].is_alive():
            return
        _AUTO["stop"] = _th.Event()
        _AUTO["thread"] = _th.Thread(target=_auto_loop, args=(_AUTO["stop"],), daemon=True)
        _AUTO["thread"].start()

    def _bridges_boot():
        """يشغّل الجسور المفعّلة عند بدء البرنامج."""
        try:
            _auto_start()
        except Exception as e:
            print("LIS-PLUS autolearn boot:", e)
        try:
            if _cfg_get("plus_hl7_enabled", "0") == "1":
                _hl7_start(int(_cfg_get("plus_hl7_port", "2575") or 2575))
        except Exception as e:
            print("LIS-PLUS hl7 boot:", e)
        try:
            for c in json.loads(_cfg_get("plus_serial_cfg", "[]") or "[]"):
                _serial_start(c["port"], int(c.get("baud") or 9600))
        except Exception as e:
            print("LIS-PLUS serial boot:", e)

    def _local_ip():
        try:
            s = _sk.socket(_sk.AF_INET, _sk.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            try:
                return _sk.gethostbyname(_sk.gethostname())
            except Exception:
                return "127.0.0.1"

    def _local_ips():
        ips = set()
        try:
            ips.update(_sk.gethostbyname_ex(_sk.gethostname())[2])
        except Exception:
            pass
        try:
            ips.add(_local_ip())
        except Exception:
            pass
        ips.discard("127.0.0.1")
        return sorted(ips)

    def _bridge_status():
        ah = _ah()
        th = getattr(ah, "_server_thread", None)
        ser_ok = True
        try:
            import serial  # noqa: F401
        except Exception:
            ser_ok = False
        return {
            "ip": _local_ip(),
            "astm": {"enabled": _cfg_get("host_listener_enabled", "0") == "1", "port": int(_cfg_get("host_listener_port", "5000") or 5000), "alive": bool(th and th.is_alive())},
            "hl7": {"enabled": _cfg_get("plus_hl7_enabled", "0") == "1", "port": int(_cfg_get("plus_hl7_port", "2575") or 2575), "alive": bool(_HL7["thread"] and _HL7["thread"].is_alive())},
            "serial": {"available": ser_ok, "ports": [{"port": p, "baud": v["baud"], "status": v["status"]} for p, v in _SER.items()]},
        }


    # مكتبة أجهزة مدمجة (تعمل بدون إنترنت). معلومات مبدئية من المعرفة العامة — تبقى «تحتاج تحقق» حتى تُجرّب مع الجهاز الفعلي.
    _DEVICE_LIB = [
        {"keys": [r"dxh", r"hx ?5", r"beckman", r"coulter"], "name": "Beckman Coulter DxH", "type": "عدّاد دم كامل (CBC)", "protocol": "ASTM E1381/E1394 عبر TCP/IP", "kind": "astm",
         "default_baud": 0, "default_port": 5000, "direction": "ثنائي الاتجاه (يسأل عن العينة بالباركود)", "confidence": "high",
         "notes_ar": "مدعوم أصلاً بمستمع ASTM في برنامجك. في الجهاز: Setup > LIS Setup: Protocol=TCP/IP، Host Address = IP الحاسبة، Port = منفذ البرنامج، ثم Enable Host + Ethernet، ومن Communication Setup اضغط Transmit Setup."},
        {"keys": [r"mindray.*bc", r"\bbc-?\d{2,4}"], "name": "Mindray BC (دم كامل)", "type": "عدّاد دم كامل (CBC)", "protocol": "HL7 عبر TCP/IP", "kind": "hl7",
         "default_baud": 0, "default_port": 2575, "direction": "أحادي الاتجاه غالباً", "confidence": "medium",
         "notes_ar": "أغلب أجهزة Mindray BC ترسل HL7. في الجهاز: Setup > Communication/LIS، اختر HL7 وأدخل IP الحاسبة والمنفذ."},
        {"keys": [r"mindray.*bs", r"\bbs-?\d{2,4}"], "name": "Mindray BS (كيمياء)", "type": "جهاز كيمياء", "protocol": "ASTM أو HL7 (شبكة أو COM)", "kind": "astm",
         "default_baud": 9600, "default_port": 5000, "direction": "ثنائي الاتجاه غالباً", "confidence": "low",
         "notes_ar": "راجع دليل الجهاز لمعرفة البروتوكول المفعّل (ASTM أو HL7) قبل الاعتماد."},
        {"keys": [r"e ?411", r"cobas ?e"], "name": "Roche cobas e 411", "type": "مناعة/هرمونات", "protocol": "ASTM عبر RS-232 (منفذ COM)", "kind": "serial",
         "default_baud": 9600, "default_port": 0, "direction": "ثنائي الاتجاه (يسأل عن العينة)", "confidence": "medium",
         "notes_ar": "يحتاج كيبل تسلسلي وتفعيل pyserial في نسخة البرنامج. راجع دليل الجهاز للسرعة والتكافؤ."},
        {"keys": [r"cobas", r"c ?green", r"\bpure\b", r"c ?\d{3}"], "name": "Roche cobas (كيمياء)", "type": "جهاز كيمياء", "protocol": "ASTM/HL7 (حسب الإعداد، غالباً عبر وسيط cobas)", "kind": "astm",
         "default_baud": 0, "default_port": 5000, "direction": "ثنائي الاتجاه", "confidence": "low",
         "notes_ar": "بعض أجهزة cobas تحتاج وسيطاً أو ترخيص واجهة LIS من روش. أرسل لي رسالة التقاط حقيقية من الجهاز لأثبّت الإعداد."},
        {"keys": [r"abbott", r"alinity", r"architect", r"\bci ?\d{4}"], "name": "Abbott (Alinity / Architect)", "type": "كيمياء/مناعة", "protocol": "ASTM E1394 عبر TCP/IP", "kind": "astm",
         "default_baud": 0, "default_port": 5000, "direction": "ثنائي الاتجاه", "confidence": "medium",
         "notes_ar": "فعّل واجهة LIS (Host) في الجهاز واكتب IP الحاسبة والمنفذ. بعض الموديلات تتطلب ترخيص LIS."},
        {"keys": [r"alegria", r"orgentec"], "name": "ALEGRIA (Orgentec)", "type": "مناعة/أمراض ذاتية", "protocol": "تسلسلي/ASTM — غير مؤكد", "kind": "serial",
         "default_baud": 9600, "default_port": 0, "direction": "غير معروف", "confidence": "low",
         "notes_ar": "غير مؤكد من هذا الجهاز. أرسل لي دليل واجهة الـLIS أو رسالة التقاط حقيقية لأضبطه."},
    ]

    def _lib_match(brand, model):
        t = ("%s %s" % (brand or "", model or "")).lower()
        for e in _DEVICE_LIB:
            if any(re.search(k, t) for k in e["keys"]):
                return e
        return None

    # أسماء بديلة شائعة لرموز CBC عند أغلب الأجهزة (Beckman/Mindray/Abbott/Sysmex) — تُضاف كأكواد إضافية للمعامل نفسه.
    _ALIASES = {
        "wbcs": ["WBC"], "wbc": ["WBCs"], "ly": ["LY%", "LYM%", "LYMPH%"], "mo": ["MO%", "MON%", "MONO%"], "ne": ["NE%", "NEU%", "GRA%", "GR%", "NEUT%"],
        "eo": ["EO%", "EOS%"], "ba": ["BA%", "BAS%"], "ly#": ["LYM#", "LYMPH#"], "mo#": ["MON#", "MONO#"], "ne#": ["NEU#", "GRA#", "GR#", "NEUT#"],
        "eo#": ["EOS#"], "ba#": ["BAS#"], "hgb": ["HB"], "hct": ["PCV"], "rdw": ["RDW-CV", "RDWCV"], "rdw-sd": ["RDWSD"],
    }
    def _alias_codes(pname):
        return _ALIASES.get((pname or "").strip().lower(), [])

    def _clean_code(c):
        return re.sub(r"[^A-Za-z0-9_.\-/%# +]", "", str(c or "")).strip()[:24]

    def _ai_param_codes(brand, model, params):
        """يرجّع {param_id: (code, confidence)} — الذكاء يقترح الرمز الذي يرسله الجهاز لكل معامل."""
        cfg = _cfg()
        if not cfg["enabled"] or not cfg["key"]:
            return {}, "الذكاء الصناعي غير مفعّل — استُخدمت أسماء المعاملات كرموز مبدئية."
        out, note = {}, ""
        sysm = ("أنت مهندس ربط أجهزة مختبرات. للجهاز المذكور، أعطني رمز الفحص الذي يرسله الجهاز فعلياً (ASTM أو HL7) لكل معامل في القائمة. "
                'أجب بـ JSON فقط: [{"param_id":12,"code":"WBC","confidence":"high|medium|low"}]. '
                "إذا لم تكن متأكداً من رمز معامل اجعل code=null. لا تخترع رموزاً. استخدم الأرقام param_id كما هي.")
        for i in range(0, min(len(params), 160), 40):
            chunk = params[i:i + 40]
            try:
                lst = "\n".join("%s | %s — %s" % (p["id"], p["tname"], p["name"]) for p in chunk)
                txt = _call_ai(cfg, sysm, [{"role": "user", "content": "الجهاز: %s %s\nالمعاملات (param_id | الفحص — المعامل):\n%s" % (brand, model, lst)}])
                ids = {p["id"] for p in chunk}
                for m in _json_from_ai_plain(txt):
                    try:
                        pid = int(m.get("param_id"))
                    except Exception:
                        continue
                    c = _clean_code(m.get("code"))
                    if pid in ids and c:
                        out[pid] = (c, str(m.get("confidence") or "low"))
            except _AIErr as e:
                note = str(e)
                break
            except Exception:
                note = "ردّ الذكاء غير مفهوم لبعض المعاملات."
        return out, note

    def _json_from_ai_plain(txt):
        t = (txt or "").strip()
        t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
        k, l = t.find("["), t.rfind("]")
        return json.loads(t[k:l + 1])

    def _unmatched_codes(limit=60):
        """رموز الجهاز التي وصلت ولم تُطابق (من سجل Host Interface)."""
        rows = _rows("SELECT parsed_summary ps FROM host_interface_log WHERE direction='IN' AND parsed_summary LIKE '%Unmatched:%' ORDER BY id DESC LIMIT ?", (limit,))
        seen, out = set(), []
        for r in rows:
            ps = r["ps"] or ""
            if "Unmatched:" not in ps:
                continue
            for part in ps.split("Unmatched:", 1)[1].split(";"):
                part = part.strip()
                if not part or "specimen" in part.lower():
                    continue
                fld = part.split("=", 1)[0]
                parts = [x for x in fld.replace("[HL7]", "").split("^") if x.strip()]
                code = (parts[-1] if parts else fld).strip()
                if code and code.lower() not in seen:
                    seen.add(code.lower()); out.append(code)
        return out

    def _plus_routes():
        from flask import Blueprint
        bp2 = Blueprint("lis_plus", __name__)
        _fc = {"t": 0, "v": None}

        def _flags_cached():
            if _fc["v"] is None or time.time() - _fc["t"] > 15:
                _fc["v"], _fc["t"] = _plus_flags(), time.time()
            return _fc["v"]

        def _guard(flag=None, page=False):
            if not _lab_ok():
                if page:
                    return Response("<meta charset=utf-8><body dir=rtl style='font-family:Tahoma;padding:20px'>هذه الصفحة لواجهة المختبر فقط — سجّل الدخول بواجهة «مختبر» أو «الاثنين معًا».</body>", 401, mimetype="text/html")
                return jsonify(ok=False, error="متاح لواجهة المختبر فقط."), 401
            if flag and not _plus_flag(flag):
                if page:
                    return Response("<meta charset=utf-8><body dir=rtl style='font-family:Tahoma;padding:20px'>هذه الميزة متوقفة من «إعدادات الإضافات». <a href='/plus/settings'>فتح الإعدادات</a></body>", 403, mimetype="text/html")
                return jsonify(ok=False, error="الميزة متوقفة من الإعدادات."), 403
            try:
                _plus_ensure()
            except Exception:
                pass
            return None

        def _shell(title, body, script=""):
            return ("<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>" + title + "</title>"
                    "<style>*{box-sizing:border-box}body{font-family:Tahoma,Segoe UI,sans-serif;background:#f4f8f7;margin:0;color:#16302b}"
                    ".top{background:#0f766e;color:#fff;padding:10px 18px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}.top a{color:#d6f5ef;text-decoration:none;font-size:14px}.top a:hover{color:#fff}.top b{font-size:17px;margin-inline-end:auto}"
                    ".w{max-width:1100px;margin:18px auto;padding:0 14px}.card{background:#fff;border-radius:12px;padding:16px;margin-bottom:14px;box-shadow:0 2px 10px rgba(0,0,0,.07)}"
                    "h2{margin:0 0 10px;font-size:18px}table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:8px;border-bottom:1px solid #e6eeec;text-align:right;vertical-align:top}th{background:#f0f6f5}"
                    "input,select,textarea{padding:8px;border:1px solid #c8d6d3;border-radius:8px;font:inherit}button{background:#0f766e;color:#fff;border:0;border-radius:8px;padding:8px 14px;cursor:pointer;font:inherit}button.s{background:#e8f1ef;color:#0f4f49}button.d{background:#fde8e8;color:#b42318}"
                    ".row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:6px 0}.b{display:inline-block;padding:2px 10px;border-radius:99px;font-size:12px;color:#fff}.ok{background:#16a34a}.low{background:#d97706}.out{background:#dc2626}.warn{background:#d97706}.fail{background:#dc2626}"
                    ".chip{display:inline-block;background:#e8f1ef;border-radius:99px;padding:2px 10px;margin:2px;font-size:12px}.muted{color:#6b7f7b;font-size:13px}pre{white-space:pre-wrap;background:#f7faf9;padding:10px;border-radius:8px}</style></head><body>"
                    "<div class='top'><b>🧩 " + title + "</b><a href='/'>↩ البرنامج</a><a href='/plus/inventory'>📦 المخزون</a><a href='/plus/qc'>🧪 الجودة</a><a href='/plus/charts'>📈 الرسوم</a><a href='/plus/devices'>🔌 الأجهزة</a><a href='/plus/settings'>⚙ الإعدادات</a></div>"
                    "<div class='w'>" + body + "</div><script>function $(i){return document.getElementById(i)}function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/\"/g,'&quot;')}"
                    "function api(u,b){return fetch(u,b===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}).then(function(r){return r.json()})}" + script + "</script></body></html>")

        def _j():
            return request.get_json(silent=True) or {}

        def _num(v, d=0.0):
            try:
                return float(v)
            except Exception:
                return d

        # ------------------------------------------------------------ settings
        @bp2.route("/plus/api/settings", methods=["GET", "POST"])
        def plus_settings_api():
            g = _guard()
            if g: return g
            if request.method == "POST":
                d = _j()
                db = get_db()
                try:
                    for n in _PLUS_FLAGS:
                        if n in d:
                            set_setting(db, "plus_" + n, "1" if d[n] else "0")
                    if "critical_flags" in d:
                        set_setting(db, "plus_critical_flags", re.sub(r"[^A-Za-z0-9_,\- ]", "", str(d["critical_flags"]))[:120] or _CRIT_DEFAULT)
                finally:
                    try: db.close()
                    except Exception: pass
                _fc["v"] = None
            db = get_db()
            try:
                cf = get_setting(db, "plus_critical_flags", _CRIT_DEFAULT) or _CRIT_DEFAULT
            finally:
                try: db.close()
                except Exception: pass
            return jsonify(ok=True, flags=_plus_flags(), critical_flags=cf)

        @bp2.route("/plus/settings")
        def plus_settings_page():
            g = _guard(page=True)
            if g: return g
            body = ("<div class='card'><h2>إعدادات الإضافات</h2><p class='muted'>أوقف أي ميزة لا تحتاجها؛ الإيقاف يخفيها ولا يحذف بياناتها.</p>"
                    "<div id='fl'></div><div class='row'><label>رموز النتائج الحرجة (تُفصل بفاصلة):</label><input id='cf' size='30'></div>"
                    "<p class='muted'>تُعتبر النتيجة حرجة إذا احتوى رمزها (flag) على أي كلمة من هذه القائمة. إذا ما ظهرت تنبيهات حرجة عندكم، أضف رمز التنبيه الذي يستخدمه برنامجكم.</p>"
                    "<div class='row'><button id='sv'>حفظ</button><a href='/ai/settings'>⚙ إعدادات الذكاء الصناعي</a><span id='r' class='muted'></span></div></div>")
            script = r"""
    var NAMES={inventory:'📦 المخزون ومواد المختبر',qc:'🧪 ضبط الجودة (QC)',alerts:'🔔 تنبيهات الشاشة الرئيسية',charts:'📈 الرسوم البيانية',devices:'🔌 ربط الأجهزة بالذكاء',ai_summary:'🧠 ملخص المريض بالذكاء',ai_test_btn:'🧠 زر تحليل الفحص بالذكاء',autolearn:'🤖 تعلّم تلقائي لرموز الجهاز (يربط الرموز الجديدة ويعيد معالجة العينة)'};
    api('/plus/api/settings').then(function(j){var h='';Object.keys(NAMES).forEach(function(k){h+='<div class="row"><label><input type="checkbox" id="f_'+k+'" '+(j.flags[k]?'checked':'')+'> '+NAMES[k]+'</label></div>'});$('fl').innerHTML=h;$('cf').value=j.critical_flags});
    $('sv').onclick=function(){var b={critical_flags:$('cf').value};Object.keys(NAMES).forEach(function(k){b[k]=$('f_'+k).checked});api('/plus/api/settings',b).then(function(j){$('r').textContent=j.ok?'تم الحفظ ✓ (حدّث الصفحة الرئيسية لتظهر التغييرات)':'فشل الحفظ'})};
    """
            return Response(_shell("إعدادات الإضافات", body, script), mimetype="text/html")

        @bp2.route("/plus/api/tests")
        def plus_tests_api():
            g = _guard()
            if g: return g
            try:
                return jsonify(ok=True, tests=_rows("SELECT id, name FROM test_definitions ORDER BY name"))
            except Exception:
                return jsonify(ok=True, tests=[])

        # ------------------------------------------------------------ inventory
        @bp2.route("/plus/api/inventory")
        def plus_inv_list():
            g = _guard("inventory")
            if g: return g
            return jsonify(ok=True, items=_stock_rows())

        @bp2.route("/plus/api/inventory/<act>", methods=["POST"])
        def plus_inv_act(act):
            g = _guard("inventory")
            if g: return g
            d = _j()
            iid = int(_num(d.get("id")))
            if act == "add":
                name = (d.get("name") or "").strip()[:120]
                if not name:
                    return jsonify(ok=False, error="اكتب اسم المادة.")
                _exec("INSERT INTO plus_items(name,unit,base_qty,base_at,min_qty,created_at) VALUES(?,?,?,?,?,?)",
                      (name, (d.get("unit") or "")[:20], _num(d.get("qty")), _now(), _num(d.get("min")), _now()))
            elif act in ("receive", "count"):
                row = [x for x in _stock_rows() if x["id"] == iid]
                if not row:
                    return jsonify(ok=False, error="المادة غير موجودة.")
                q = _num(d.get("qty"))
                new = row[0]["remaining"] + q if act == "receive" else q
                _exec("UPDATE plus_items SET base_qty=?, base_at=? WHERE id=?", (new, _now(), iid))
                _exec("INSERT INTO plus_stock_log(item_id,delta,reason,ts) VALUES(?,?,?,?)", (iid, q if act == "receive" else new - row[0]["remaining"], act, _now()))
            elif act == "min":
                _exec("UPDATE plus_items SET min_qty=? WHERE id=?", (_num(d.get("min")), iid))
            elif act == "link":
                tid = int(_num(d.get("test_id")))
                if not tid:
                    return jsonify(ok=False, error="اختر فحصاً.")
                _exec("INSERT INTO plus_item_links(item_id,test_definition_id,per_test) VALUES(?,?,?)", (iid, tid, _num(d.get("per_test"), 1)))
            elif act == "unlink":
                _exec("DELETE FROM plus_item_links WHERE id=?", (int(_num(d.get("link_id"))),))
            elif act == "delete":
                _exec("DELETE FROM plus_item_links WHERE item_id=?", (iid,))
                _exec("DELETE FROM plus_items WHERE id=?", (iid,))
            else:
                return jsonify(ok=False, error="إجراء غير معروف."), 400
            return jsonify(ok=True)

        @bp2.route("/plus/inventory")
        def plus_inv_page():
            g = _guard("inventory", page=True)
            if g: return g
            body = ("<div class='card'><h2>➕ إضافة مادة</h2><div class='row'><input id='n' placeholder='اسم المادة (مثال: كاشف الكلوكوز)'><input id='u' placeholder='الوحدة (مل/اختبار/علبة)' size='14'>"
                    "<input id='q' type='number' step='any' placeholder='الكمية الحالية' size='12'><input id='m' type='number' step='any' placeholder='حد التنبيه' size='10'><button id='add'>إضافة</button></div>"
                    "<p class='muted'>الكمية المتبقية تُحسب تلقائياً: الكمية عند آخر جرد/استلام − (عدد الفحوصات المنجزة المرتبطة × الاستهلاك لكل فحص). اعمل «جرد» دورياً لتصحيحها.</p></div>"
                    "<div class='card'><h2>📦 المواد</h2><div id='list'>جاري التحميل…</div></div>")
            script = r"""
    var TESTS=[];
    function load(){api('/plus/api/inventory').then(function(j){if(!j.ok){$('list').textContent=j.error;return}
     var ST={ok:'متوفر',low:'ناقص قريباً',out:'نفد'};
     if(!j.items.length){$('list').innerHTML='<p class="muted">لا توجد مواد بعد.</p>';return}
     var h='<table><tr><th>المادة</th><th>المتبقي</th><th>الحد</th><th>الحالة</th><th>الفحوصات المرتبطة (استهلاك لكل فحص)</th><th></th></tr>';
     j.items.forEach(function(x){var lk='';x.links.forEach(function(l){lk+='<span class="chip">'+esc(l.tname||('#'+l.tid))+' × '+l.per+' <a href="#" data-un="'+l.lid+'">✕</a></span>'});
      h+='<tr><td><b>'+esc(x.name)+'</b><div class="muted">منذ '+esc((x.base_at||'').slice(0,10))+' استُهلك '+x.used+'</div></td><td><b>'+x.remaining+'</b> '+esc(x.unit)+'</td><td>'+x.min+'</td><td><span class="b '+x.status+'">'+ST[x.status]+'</span></td><td>'+lk+
      '<div class="row"><select id="t'+x.id+'"><option value="">— اختر فحص —</option>'+TESTS.map(function(t){return '<option value="'+t.id+'">'+esc(t.name)+'</option>'}).join('')+'</select><input id="p'+x.id+'" type="number" step="any" value="1" size="4" style="width:70px"><button class="s" data-ln="'+x.id+'">ربط</button></div></td>'+
      '<td><button class="s" data-rc="'+x.id+'">استلام +</button> <button class="s" data-ct="'+x.id+'">جرد</button> <button class="s" data-mn="'+x.id+'">الحد</button> <button class="d" data-dl="'+x.id+'">حذف</button></td></tr>'});
     $('list').innerHTML=h+'</table>'})}
    document.addEventListener('click',function(e){var t=e.target,a;
     if(a=t.getAttribute('data-un')){e.preventDefault();api('/plus/api/inventory/unlink',{link_id:a}).then(load)}
     else if(a=t.getAttribute('data-ln')){api('/plus/api/inventory/link',{id:a,test_id:$('t'+a).value,per_test:$('p'+a).value}).then(function(j){if(!j.ok)alert(j.error);load()})}
     else if(a=t.getAttribute('data-rc')){var v=prompt('الكمية المستلمة؟');if(v)api('/plus/api/inventory/receive',{id:a,qty:v}).then(load)}
     else if(a=t.getAttribute('data-ct')){var v2=prompt('الكمية الفعلية الموجودة الآن (جرد)؟');if(v2!==null&&v2!=='')api('/plus/api/inventory/count',{id:a,qty:v2}).then(load)}
     else if(a=t.getAttribute('data-mn')){var v3=prompt('حد التنبيه (ينبّه عند الوصول له)؟');if(v3!==null&&v3!=='')api('/plus/api/inventory/min',{id:a,min:v3}).then(load)}
     else if(a=t.getAttribute('data-dl')){if(confirm('حذف المادة وروابطها؟'))api('/plus/api/inventory/delete',{id:a}).then(load)}});
    $('add').onclick=function(){api('/plus/api/inventory/add',{name:$('n').value,unit:$('u').value,qty:$('q').value,min:$('m').value}).then(function(j){if(!j.ok)alert(j.error);else{$('n').value='';load()}})};
    api('/plus/api/tests').then(function(j){TESTS=j.tests||[];load()});
    """
            return Response(_shell("المخزون ومواد المختبر", body, script), mimetype="text/html")

        # ------------------------------------------------------------ QC
        def _qc_payload():
            out = []
            for c in _rows("SELECT * FROM plus_qc_ctrl WHERE active=1 ORDER BY test, level"):
                runs = _rows("SELECT * FROM plus_qc_runs WHERE ctrl_id=? ORDER BY id DESC LIMIT 30", (c["id"],))
                c["runs"] = list(reversed(runs))
                out.append(c)
            return out

        @bp2.route("/plus/api/qc")
        def plus_qc_list():
            g = _guard("qc")
            if g: return g
            return jsonify(ok=True, controls=_qc_payload())

        @bp2.route("/plus/api/qc/<act>", methods=["POST"])
        def plus_qc_act(act):
            g = _guard("qc")
            if g: return g
            d = _j()
            if act == "ctrl":
                test = (d.get("test") or "").strip()[:80]
                mean, sd = _num(d.get("mean")), _num(d.get("sd"))
                if not test or sd <= 0:
                    return jsonify(ok=False, error="اكتب اسم الفحص والمتوسط والانحراف المعياري (SD أكبر من صفر).")
                _exec("INSERT INTO plus_qc_ctrl(test,level,mean,sd,unit) VALUES(?,?,?,?,?)", (test, (d.get("level") or "")[:20], mean, sd, (d.get("unit") or "")[:20]))
            elif act == "run":
                cid = int(_num(d.get("ctrl_id")))
                c = _rows("SELECT * FROM plus_qc_ctrl WHERE id=?", (cid,))
                if not c or d.get("value") in (None, ""):
                    return jsonify(ok=False, error="اختر المادة الضابطة واكتب القيمة.")
                v = _num(d.get("value"))
                prev = [r["value"] for r in reversed(_rows("SELECT value FROM plus_qc_runs WHERE ctrl_id=? ORDER BY id DESC LIMIT 9", (cid,)))]
                st, rule = _westgard(prev + [v], c[0]["mean"], c[0]["sd"])
                _exec("INSERT INTO plus_qc_runs(ctrl_id,value,ts,operator,status,rule,note) VALUES(?,?,?,?,?,?,?)",
                      (cid, v, _now(), (d.get("operator") or "")[:40], st, rule, (d.get("note") or "")[:200]))
                return jsonify(ok=True, status=st, rule=rule)
            elif act == "delete-ctrl":
                _exec("UPDATE plus_qc_ctrl SET active=0 WHERE id=?", (int(_num(d.get("id"))),))
            elif act == "delete-run":
                _exec("DELETE FROM plus_qc_runs WHERE id=?", (int(_num(d.get("id"))),))
            else:
                return jsonify(ok=False, error="إجراء غير معروف."), 400
            return jsonify(ok=True)

        @bp2.route("/plus/qc")
        def plus_qc_page():
            g = _guard("qc", page=True)
            if g: return g
            body = ("<div class='card'><h2>➕ مادة ضابطة جديدة</h2><div class='row'><input id='t' placeholder='الفحص (مثال: Glucose)'><input id='l' placeholder='المستوى (L1/L2)' size='12'>"
                    "<input id='mn' type='number' step='any' placeholder='المتوسط المستهدف' size='14'><input id='sd' type='number' step='any' placeholder='SD' size='8'><input id='un' placeholder='الوحدة' size='8'><button id='add'>إضافة</button></div>"
                    "<p class='muted'>القواعد المطبّقة (Westgard): 1-2s تحذير، و1-3s / 2-2s / R-4s / 4-1s / 10x فشل. عند الفشل لا تُصدر نتائج الفحص حتى تُعالج السبب.</p></div><div id='list'>جاري التحميل…</div>")
            script = r"""
    function chart(c){var W=520,H=170,P=26,runs=c.runs,n=Math.max(runs.length,2),sd=c.sd,m=c.mean,lo=m-3.5*sd,hi=m+3.5*sd;
     function y(v){return H-P-(Math.max(lo,Math.min(hi,v))-lo)/(hi-lo)*(H-2*P)}function x(i){return P+i*(W-2*P)/(n-1)}
     var s='<svg viewBox="0 0 '+W+' '+H+'" style="width:100%;max-width:560px;background:#fafcfb;border-radius:8px">';
     [[0,'#0f766e',2],[1,'#d97706',1],[-1,'#d97706',1],[2,'#dc2626',1],[-2,'#dc2626',1],[3,'#7f1d1d',1],[-3,'#7f1d1d',1]].forEach(function(l){var yy=y(m+l[0]*sd);s+='<line x1="'+P+'" x2="'+(W-P)+'" y1="'+yy+'" y2="'+yy+'" stroke="'+l[1]+'" stroke-width="'+l[2]+'" stroke-dasharray="'+(l[0]?'4 3':'0')+'"/><text x="2" y="'+(yy+3)+'" font-size="9" fill="#555">'+(l[0]?(l[0]>0?'+':'')+l[0]+'s':'م')+'</text>'});
     var pts=runs.map(function(r,i){return x(i)+','+y(r.value)});if(pts.length>1)s+='<polyline fill="none" stroke="#0f766e" stroke-width="1.5" points="'+pts.join(' ')+'"/>';
     runs.forEach(function(r,i){var col=r.status=='fail'?'#dc2626':r.status=='warn'?'#d97706':'#0f766e';s+='<circle cx="'+x(i)+'" cy="'+y(r.value)+'" r="4" fill="'+col+'"><title>'+r.value+' — '+esc((r.ts||'').slice(0,16))+'</title></circle>'});
     return s+'</svg>'}
    function load(){api('/plus/api/qc').then(function(j){if(!j.ok){$('list').textContent=j.error;return}
     if(!j.controls.length){$('list').innerHTML='<div class="card muted">لا توجد مواد ضابطة بعد.</div>';return}
     var h='';j.controls.forEach(function(c){var last=c.runs[c.runs.length-1],st=last?last.status:'';
      h+='<div class="card"><h2>'+esc(c.test)+' '+esc(c.level)+' '+(st?'<span class="b '+st+'">'+(st=='ok'?'مقبول':st=='warn'?'تحذير '+esc(last.rule):'مرفوض '+esc(last.rule))+'</span>':'')+'</h2>'+
      '<div class="muted">المتوسط '+c.mean+' · SD '+c.sd+' '+esc(c.unit)+' (المقبول '+(c.mean-2*c.sd).toFixed(2)+' – '+(c.mean+2*c.sd).toFixed(2)+')</div>'+chart(c)+
      '<div class="row"><input id="v'+c.id+'" type="number" step="any" placeholder="قيمة القياس"><input id="o'+c.id+'" placeholder="الفني" size="10"><button data-run="'+c.id+'">تسجيل قياس</button><button class="d" data-dc="'+c.id+'">إيقاف المادة</button></div>'+
      '<table><tr><th>الوقت</th><th>القيمة</th><th>الحالة</th><th>الفني</th><th></th></tr>'+c.runs.slice().reverse().slice(0,8).map(function(r){return '<tr><td>'+esc((r.ts||'').slice(0,16))+'</td><td>'+r.value+'</td><td><span class="b '+r.status+'">'+(r.status=='ok'?'مقبول':esc(r.rule))+'</span></td><td>'+esc(r.operator)+'</td><td><a href="#" data-dr="'+r.id+'">حذف</a></td></tr>'}).join('')+'</table></div>'});
     $('list').innerHTML=h})}
    document.addEventListener('click',function(e){var t=e.target,a;
     if(a=t.getAttribute('data-run')){api('/plus/api/qc/run',{ctrl_id:a,value:$('v'+a).value,operator:$('o'+a).value}).then(function(j){if(!j.ok)alert(j.error);else if(j.status=='fail')alert('⚠ القياس مرفوض ('+j.rule+'). لا تُصدر نتائج هذا الفحص حتى تعالج السبب.');load()})}
     else if(a=t.getAttribute('data-dc')){if(confirm('إيقاف هذه المادة؟'))api('/plus/api/qc/delete-ctrl',{id:a}).then(load)}
     else if(a=t.getAttribute('data-dr')){e.preventDefault();api('/plus/api/qc/delete-run',{id:a}).then(load)}});
    $('add').onclick=function(){api('/plus/api/qc/ctrl',{test:$('t').value,level:$('l').value,mean:$('mn').value,sd:$('sd').value,unit:$('un').value}).then(function(j){if(!j.ok)alert(j.error);else{$('t').value='';load()}})};
    load();
    """
            return Response(_shell("ضبط الجودة (QC)", body, script), mimetype="text/html")

        # ------------------------------------------------------------ alerts
        @bp2.route("/plus/api/alerts")
        def plus_alerts_api():
            g = _guard("alerts")
            if g: return g
            return jsonify(ok=True, **_alerts())

        # ------------------------------------------------------------ charts
        @bp2.route("/plus/api/charts")
        def plus_charts_api():
            g = _guard("charts")
            if g: return g
            d1 = re.sub(r"[^0-9\-]", "", request.args.get("from", ""))[:10] or time.strftime("%Y-%m-%d", time.localtime(time.time() - 29 * 86400))
            d2 = re.sub(r"[^0-9\-]", "", request.args.get("to", ""))[:10] or time.strftime("%Y-%m-%d")
            out = {"ok": True, "daily": [], "top": [], "abn": []}
            try:
                vis = {r["d"]: r["n"] for r in _rows("SELECT date(created_at) d, COUNT(*) n FROM visits WHERE date(created_at) BETWEEN ? AND ? GROUP BY d", (d1, d2))}
                tst = {r["d"]: r["n"] for r in _rows("SELECT date(v.created_at) d, COUNT(*) n FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id "
                                                     "WHERE date(v.created_at) BETWEEN ? AND ? GROUP BY d", (d1, d2))}
                for k in sorted(set(vis) | set(tst)):
                    out["daily"].append({"d": k, "visits": vis.get(k, 0), "tests": tst.get(k, 0)})
                out["top"] = _rows("SELECT td.name name, COUNT(*) n FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id "
                                   "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE date(v.created_at) BETWEEN ? AND ? GROUP BY td.id ORDER BY n DESC LIMIT 10", (d1, d2))
                out["abn"] = _rows("SELECT td.name name, COUNT(DISTINCT ot.id) n, COUNT(DISTINCT CASE WHEN r.flag IS NOT NULL AND r.flag<>'Normal' THEN ot.id END) abn "
                                   "FROM order_tests ot JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id JOIN test_definitions td ON td.id=ot.test_definition_id "
                                   "JOIN results r ON r.order_test_id=ot.id WHERE date(v.created_at) BETWEEN ? AND ? GROUP BY td.id HAVING n>=3 ORDER BY n DESC LIMIT 10", (d1, d2))
            except Exception as e:
                out["error"] = "تعذّر قراءة البيانات"
            out["from"], out["to"] = d1, d2
            return jsonify(out)

        @bp2.route("/plus/charts")
        def plus_charts_page():
            g = _guard("charts", page=True)
            if g: return g
            body = ("<div class='card'><div class='row'><label>من</label><input id='a' type='date'><label>إلى</label><input id='b' type='date'><button id='go'>عرض</button>"
                    "<button class='s' data-q='7'>7 أيام</button><button class='s' data-q='30'>30 يوماً</button><button class='s' data-q='90'>90 يوماً</button></div></div>"
                    "<div class='card'><h2>الزيارات والفحوصات يومياً</h2><div id='c1'></div></div><div class='card'><h2>أكثر 10 فحوصات طلباً</h2><div id='c2'></div></div>"
                    "<div class='card'><h2>نسبة النتائج غير الطبيعية لكل فحص</h2><div id='c3'></div></div>")
            script = r"""
    function bars(el,labels,series,colors,names){var W=1000,H=240,P=34,n=labels.length;if(!n){el.innerHTML='<p class="muted">لا توجد بيانات في هذه الفترة.</p>';return}
     var mx=1;series.forEach(function(s){s.forEach(function(v){if(v>mx)mx=v})});var bw=(W-2*P)/n,k=series.length,w=Math.max(2,bw*0.8/k);
     var s='<svg viewBox="0 0 '+W+' '+H+'" style="width:100%;background:#fafcfb;border-radius:8px">';
     for(var g=0;g<=4;g++){var yy=H-P-(H-2*P)*g/4;s+='<line x1="'+P+'" x2="'+(W-P)+'" y1="'+yy+'" y2="'+yy+'" stroke="#e1ebe8"/><text x="4" y="'+(yy+3)+'" font-size="10" fill="#666">'+Math.round(mx*g/4)+'</text>'}
     labels.forEach(function(l,i){series.forEach(function(sr,j){var h=(H-2*P)*sr[i]/mx,xx=P+i*bw+bw*0.1+j*w;s+='<rect x="'+xx+'" y="'+(H-P-h)+'" width="'+w+'" height="'+h+'" fill="'+colors[j]+'" rx="2"><title>'+esc(l)+': '+sr[i]+'</title></rect>'});
      if(n<=31||i%Math.ceil(n/20)==0)s+='<text x="'+(P+i*bw+bw/2)+'" y="'+(H-P+12)+'" font-size="9" fill="#555" text-anchor="middle">'+esc(l.length>10?l.slice(5):l.slice(0,12))+'</text>'});
     s+='</svg><div class="muted">'+names.map(function(nm,j){return '<span style="color:'+colors[j]+'">■</span> '+nm}).join(' &nbsp; ')+'</div>';el.innerHTML=s}
    function load(){var q='?from='+($('a').value||'')+'&to='+($('b').value||'');api('/plus/api/charts'+q).then(function(j){if(!j.ok){$('c1').textContent=j.error;return}
     if(!$('a').value){$('a').value=j.from;$('b').value=j.to}
     bars($('c1'),j.daily.map(function(x){return x.d}),[j.daily.map(function(x){return x.visits}),j.daily.map(function(x){return x.tests})],['#0f766e','#d97706'],['زيارات','فحوصات']);
     bars($('c2'),j.top.map(function(x){return x.name}),[j.top.map(function(x){return x.n})],['#0f766e'],['عدد الطلبات']);
     bars($('c3'),j.abn.map(function(x){return x.name}),[j.abn.map(function(x){return Math.round(100*x.abn/x.n)})],['#dc2626'],['% غير طبيعي (فحوصات فيها 3 نتائج على الأقل)'])})}
    $('go').onclick=load;document.addEventListener('click',function(e){var d=e.target.getAttribute('data-q');if(d){var t=new Date(),f=new Date(Date.now()-(+d-1)*864e5);function fm(x){return x.getFullYear()+'-'+('0'+(x.getMonth()+1)).slice(-2)+'-'+('0'+x.getDate()).slice(-2)}$('a').value=fm(f);$('b').value=fm(t);load()}});load();
    """
            return Response(_shell("الرسوم البيانية", body, script), mimetype="text/html")

        # ------------------------------------------------------------ devices (AI)
        def _json_from_ai(txt):
            t = (txt or "").strip()
            t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
            i, j = t.find("{"), t.rfind("}")
            k, l = t.find("["), t.rfind("]")
            if k != -1 and (i == -1 or k < i):
                i, j = k, l
            return json.loads(t[i:j + 1])

        DEV_SYS = ("أنت مهندس أجهزة مختبرات طبية. أعطني بطاقة اتصال لجهاز التحليل المذكور. أجب بـ JSON فقط بلا أي نص آخر وبهذا الشكل: "
                   '{"type":"نوع الجهاز بالعربية","protocol":"ASTM|HL7|Serial RS-232|TCP/IP|غير معروف","default_baud":9600,"default_port":0,'
                   '"direction":"أحادي الاتجاه|ثنائي الاتجاه","notes_ar":"ملاحظات قصيرة","connection_steps_ar":["خطوة 1","خطوة 2"],'
                   '"common_test_codes":[{"code":"WBC","name":"White Blood Cells"}],"confidence":"high|medium|low"}. '
                   "إذا لم تتأكد من الجهاز اجعل confidence=low وprotocol=غير معروف ولا تخترع معلومات. لا تذكر أرقام منافذ أو سرعات إلا إذا كنت متأكداً من أنها الافتراضية للجهاز.")

        @bp2.route("/plus/api/devices/ports")
        def plus_dev_ports():
            g = _guard("devices")
            if g: return g
            try:
                from serial.tools import list_ports
                return jsonify(ok=True, ports=[{"device": p.device, "desc": p.description, "hwid": p.hwid, "mfr": getattr(p, "manufacturer", "") or ""} for p in list_ports.comports()])
            except Exception:
                return jsonify(ok=False, error="تعذّر قراءة المنافذ (مكتبة pyserial غير متوفرة بهذه النسخة).")

        @bp2.route("/plus/api/devices/identify", methods=["POST"])
        def plus_dev_identify():
            g = _guard("devices")
            if g: return g
            d = _j()
            brand, model = (d.get("brand") or "").strip()[:60], (d.get("model") or "").strip()[:60]
            extra = (d.get("hint") or "").strip()[:200]
            if not (brand or model or extra):
                return jsonify(ok=False, error="اكتب الشركة والموديل (أو اختر منفذاً).")
            e = _lib_match(brand, model)
            if e and not d.get("force_ai"):
                p = {k: e[k] for k in ("type", "protocol", "default_baud", "default_port", "direction", "notes_ar", "confidence", "kind")}
                p["connection_steps_ar"] = ["اربط الجهاز بالشبكة أو بالكيبل المناسب.", "من إعدادات الجهاز (LIS/Host) أدخل عنوان الحاسبة والمنفذ اللذين سيظهران بعد «اربط الجهاز».", "شغّل عينة تجريبية ثم اضغط «تعلّم من رسائل الجهاز»."]
                p["common_test_codes"] = []
                p["source"] = "library"
                return jsonify(ok=True, profile=p, source="مكتبة مدمجة (تعمل بدون إنترنت)")
            cfg = _cfg()
            if not cfg["enabled"] or not cfg["key"]:
                return jsonify(ok=False, error="الجهاز غير موجود بالمكتبة المدمجة، ويحتاج الذكاء الصناعي (إنترنت + مفتاح) للتعرّف عليه.")
            try:
                txt = _call_ai(cfg, DEV_SYS, [{"role": "user", "content": "الشركة: %s\nالموديل: %s\nمعلومة إضافية: %s" % (brand, model, extra)}])
                return jsonify(ok=True, profile=_json_from_ai(txt))
            except _AIErr as e:
                return jsonify(ok=False, error=str(e))
            except Exception:
                return jsonify(ok=False, error="ما قدرت أفهم ردّ الذكاء. أعد المحاولة.")

        @bp2.route("/plus/api/devices", methods=["GET"])
        def plus_dev_list():
            g = _guard("devices")
            if g: return g
            return jsonify(ok=True, devices=_rows("SELECT * FROM plus_devices ORDER BY id DESC"))

        @bp2.route("/plus/api/devices/save", methods=["POST"])
        def plus_dev_save():
            g = _guard("devices")
            if g: return g
            d = _j()
            did = _exec("INSERT INTO plus_devices(name,brand,model,profile,created_at) VALUES(?,?,?,?,?)",
                        ((d.get("name") or d.get("model") or "جهاز")[:80], (d.get("brand") or "")[:60], (d.get("model") or "")[:60], json.dumps(d.get("profile") or {}, ensure_ascii=False), _now()))
            return jsonify(ok=True, id=did)

        @bp2.route("/plus/api/devices/<int:did>/delete", methods=["POST"])
        def plus_dev_delete(did):
            g = _guard("devices")
            if g: return g
            _exec("DELETE FROM plus_devices WHERE id=?", (did,))
            return jsonify(ok=True)

        @bp2.route("/plus/api/devices/<int:did>/mapping", methods=["POST"])
        def plus_dev_mapping(did):
            g = _guard("devices")
            if g: return g
            r = _rows("SELECT * FROM plus_devices WHERE id=?", (did,))
            if not r:
                return jsonify(ok=False, error="الجهاز غير موجود.")
            try:
                prof = json.loads(r[0]["profile"] or "{}")
            except Exception:
                prof = {}
            codes = prof.get("common_test_codes") or []
            if not codes:
                return jsonify(ok=False, error="ما كو رموز فحوصات للجهاز. أعد «تعرّف بالذكاء» أولاً.")
            try:
                names = [x["name"] for x in _rows("SELECT name FROM test_definitions ORDER BY name LIMIT 400")]
            except Exception:
                names = []
            cfg = _cfg()
            if not cfg["enabled"] or not cfg["key"]:
                return jsonify(ok=False, error="فعّل الذكاء الصناعي أولاً.")
            sysm = ("طابق رموز فحوصات الجهاز مع أسماء فحوصات البرنامج. أجب بـ JSON فقط: قائمة كائنات "
                    '[{"device_code":"WBC","program_test":"اسم مطابق بالضبط من القائمة أو null","confidence":"high|medium|low"}]. لا تخترع أسماء غير موجودة بالقائمة.')
            try:
                txt = _call_ai(cfg, sysm, [{"role": "user", "content": "رموز الجهاز:\n" + json.dumps(codes, ensure_ascii=False) + "\n\nفحوصات البرنامج:\n" + "\n".join(names)}])
                mp = _json_from_ai(txt)
                valid = set(names)
                for m in mp:
                    if m.get("program_test") not in valid:
                        m["program_test"] = None
                _exec("UPDATE plus_devices SET mapping=? WHERE id=?", (json.dumps(mp, ensure_ascii=False), did))
                return jsonify(ok=True, mapping=mp)
            except _AIErr as e:
                return jsonify(ok=False, error=str(e))
            except Exception:
                return jsonify(ok=False, error="ما قدرت أفهم ردّ الذكاء. أعد المحاولة.")

        # ------------------------------------------------------------ الربط الذكي للأجهزة (يستخدم mapcodes ومستمع ASTM الموجودين)
        @bp2.route("/plus/api/bridge", methods=["GET"])
        def plus_bridge_status():
            g = _guard("devices")
            if g: return g
            try:
                return jsonify(ok=True, **_bridge_status())
            except Exception as e:
                return jsonify(ok=False, error="تعذّر قراءة حالة الجسور: %s" % e)

        def _bridge_apply(kind, port=None, serial_port=None, baud=None):
            ah = _ah()
            if kind == "astm":
                _cfg_set("host_listener_enabled", "1")
                if port:
                    _cfg_set("host_listener_port", str(int(port)))
                ah.start_listener_if_enabled()
                return True, ""
            if kind == "hl7":
                p = int(port or 2575)
                _cfg_set("plus_hl7_enabled", "1"); _cfg_set("plus_hl7_port", str(p))
                _hl7_start(p)
                return True, ""
            if kind == "serial":
                if not serial_port:
                    return False, "اختر منفذ COM الذي ركّبت عليه الجهاز."
                ok, msg = _serial_start(serial_port, int(baud or 9600))
                if ok:
                    try:
                        cur = json.loads(_cfg_get("plus_serial_cfg", "[]") or "[]")
                    except Exception:
                        cur = []
                    cur = [c for c in cur if c.get("port") != serial_port] + [{"port": serial_port, "baud": int(baud or 9600)}]
                    _cfg_set("plus_serial_cfg", json.dumps(cur))
                return ok, msg
            return False, "نوع اتصال غير معروف."

        @bp2.route("/plus/api/bridge/stop", methods=["POST"])
        def plus_bridge_stop():
            g = _guard("devices")
            if g: return g
            d = _j(); k = d.get("kind")
            if k == "hl7":
                _cfg_set("plus_hl7_enabled", "0"); _hl7_stop()
            elif k == "serial":
                p = d.get("port")
                _serial_stop(p)
                try:
                    cur = [c for c in json.loads(_cfg_get("plus_serial_cfg", "[]") or "[]") if c.get("port") != p]
                    _cfg_set("plus_serial_cfg", json.dumps(cur))
                except Exception:
                    pass
            elif k == "astm":
                _cfg_set("host_listener_enabled", "0")
                try: _ah().stop_listener()
                except Exception: pass
            return jsonify(ok=True)

        def _kind_of(profile, serial_port):
            p = ((profile or {}).get("protocol") or "").lower()
            if serial_port or "serial" in p or "rs-232" in p or "rs232" in p:
                return "serial"
            if "hl7" in p:
                return "hl7"
            return "astm"

        @bp2.route("/plus/api/devices/link", methods=["POST"])
        def plus_dev_link():
            g = _guard("devices")
            if g: return g
            d = _j()
            brand, model = (d.get("brand") or "").strip()[:60], (d.get("model") or "").strip()[:60]
            mname = ((d.get("name") or "") or ("%s %s" % (brand, model))).strip()[:40]
            try:
                tids = [int(x) for x in (d.get("test_ids") or [])][:40]
            except Exception:
                tids = []
            if not mname or not tids:
                return jsonify(ok=False, error="اكتب اسم/موديل الجهاز واختر الفحوصات التي يجريها.")
            marks = ",".join("?" * len(tids))
            params = _rows("SELECT tp.id id, tp.name name, td.name tname FROM test_parameters tp JOIN test_definitions td ON td.id=tp.test_definition_id "
                           "WHERE tp.test_definition_id IN (%s) AND tp.result_type='Numeric' ORDER BY tp.test_definition_id, tp.id" % marks, tids)
            if not params:
                return jsonify(ok=False, error="الفحوصات المختارة ما فيها معاملات رقمية.")
            try:
                ai_codes, note = _ai_param_codes(brand, model, params)
            except Exception:
                ai_codes, note = {}, "لا يوجد اتصال بالذكاء — استُخدمت أسماء المعاملات والأسماء الشائعة (يعمل بدون إنترنت)."
            added = skipped = ai_n = 0
            db = get_db()
            try:
                for p in params:
                    if db.execute("SELECT 1 FROM mapcodes WHERE test_parameter_id=? AND lower(COALESCE(machine_name,''))=lower(?) LIMIT 1", (p["id"], mname)).fetchone():
                        skipped += 1
                        continue
                    code, conf = ai_codes.get(p["id"], (p["name"], "name"))
                    if conf != "name":
                        ai_n += 1
                    seen_c = set()
                    for n_i, cc in enumerate([code] + _alias_codes(p["name"])):
                        if cc.lower() in seen_c:
                            continue
                        seen_c.add(cc.lower())
                        # الكود الأساسي يُرسَل ويُستقبَل (مثل الإضافة الجماعية)؛ الأسماء البديلة للاستقبال فقط حتى لا تدخل بقائمة طلبات الجهاز
                        db.execute("INSERT INTO mapcodes (test_parameter_id, machine_name, machine_code, send_enabled, receive_enabled) VALUES (?,?,?,?,1)", (p["id"], mname, cc, 1 if n_i == 0 else 0))
                    added += 1
                ip = re.sub(r"[^0-9.]", "", (d.get("ip") or ""))[:15]
                if ip:
                    raw = get_setting(db, "analyzer_ip_map", "") or ""
                    parts = [x.strip() for x in raw.replace("\n", ";").split(";") if x.strip() and x.split("=")[0].strip() != ip]
                    parts.append("%s=%s" % (ip, mname))
                    set_setting(db, "analyzer_ip_map", ";".join(parts))
                db.commit()
            finally:
                try: db.close()
                except Exception: pass
            prof = d.get("profile") or {}
            kind = prof.get("kind") if prof.get("kind") in ("astm", "hl7", "serial") else _kind_of(prof, d.get("serial_port"))
            if d.get("serial_port"):
                kind = "serial"
            want = None
            try:
                want = int(re.sub(r"\D", "", str(d.get("port") or ""))) or None
            except Exception:
                want = None
            before = _bridge_status()
            if kind == "astm":
                if want is None and not before["astm"]["enabled"]:
                    want = prof.get("default_port") or None      # أول تفعيل: نستخدم منفذ الجهاز الافتراضي
                # لو المستمع شغّال مسبقاً ولم تطلب منفذاً صراحة نبقي منفذه حتى لا ينقطع غيرك
            elif kind == "hl7":
                want = want or prof.get("default_port") or None
            try:
                ok, bmsg = _bridge_apply(kind, port=(want or None), serial_port=d.get("serial_port"), baud=d.get("baud") or prof.get("default_baud"))
            except Exception as e:
                ok, bmsg = False, "تعذّر تشغيل الاتصال: %s" % e
            restart_needed = bool(kind == "astm" and before["astm"]["alive"] and want and want != before["astm"]["port"])
            hip = re.sub(r"[^0-9.]", "", (d.get("host_ip") or ""))[:15]
            lips = _local_ips()
            _exec("INSERT INTO plus_devices(name,brand,model,profile,mapping,created_at) VALUES(?,?,?,?,?,?)",
                  (mname, brand, model, json.dumps(prof, ensure_ascii=False), json.dumps({"tests": tids, "kind": kind}), _now()))
            st = _bridge_status()
            listen_port = st["astm"]["port"] if kind == "astm" else st["hl7"]["port"] if kind == "hl7" else None
            return jsonify(ok=True, machine_name=mname, kind=kind, added=added, skipped=skipped, ai_codes=ai_n, ai_note=note,
                           bridge_ok=ok, bridge_msg=bmsg, listen_ip=(hip or st["ip"]), listen_port=listen_port, bridges=st,
                           local_ips=lips, host_ip=hip, host_ip_ok=(not hip) or (hip in lips), restart_needed=restart_needed)

        @bp2.route("/plus/api/devices/learn", methods=["POST"])
        def plus_dev_learn():
            g = _guard("devices")
            if g: return g
            d = _j()
            mname = (d.get("name") or "").strip()[:40]
            try:
                tids = [int(x) for x in (d.get("test_ids") or [])][:40]
            except Exception:
                tids = []
            if not mname or not tids:
                return jsonify(ok=False, error="اكتب اسم الجهاز واختر فحوصاته.")
            codes = _unmatched_codes()
            if not codes:
                return jsonify(ok=True, added=[], message="ما كو رموز غير مطابقة في آخر رسائل الجهاز 👍")
            marks = ",".join("?" * len(tids))
            params = _rows("SELECT tp.id id, tp.name name, td.name tname FROM test_parameters tp JOIN test_definitions td ON td.id=tp.test_definition_id "
                           "WHERE tp.test_definition_id IN (%s) AND tp.result_type='Numeric'" % marks, tids)
            cfg = _cfg()
            if not cfg["enabled"] or not cfg["key"]:
                return jsonify(ok=False, error="فعّل الذكاء الصناعي أولاً.")
            sysm = ("طابق رموز الجهاز التالية (وصلت فعلياً من الجهاز) مع معاملات البرنامج. أجب بـ JSON فقط: "
                    '[{"code":"رمز الجهاز كما وصل","param_id":12,"confidence":"high|medium|low"}]. إذا لم تتأكد اجعل param_id=null.')
            try:
                lst = "\n".join("%s | %s — %s" % (p["id"], p["tname"], p["name"]) for p in params)
                txt = _call_ai(cfg, sysm, [{"role": "user", "content": "الجهاز: %s\nرموز وصلت:\n%s\n\nالمعاملات:\n%s" % (mname, "\n".join(codes), lst)}])
                ids = {p["id"] for p in params}
                added = []
                db = get_db()
                try:
                    for m in _json_from_ai_plain(txt):
                        try:
                            pid = int(m.get("param_id"))
                        except Exception:
                            continue
                        c = _clean_code(m.get("code"))
                        if pid not in ids or not c or c not in codes:
                            continue
                        if db.execute("SELECT 1 FROM mapcodes WHERE lower(machine_code)=lower(?) AND lower(COALESCE(machine_name,''))=lower(?)", (c, mname)).fetchone():
                            continue
                        db.execute("INSERT INTO mapcodes (test_parameter_id, machine_name, machine_code, send_enabled, receive_enabled) VALUES (?,?,?,1,1)", (pid, mname, c))
                        added.append({"code": c, "param_id": pid, "confidence": str(m.get("confidence") or "")})
                    db.commit()
                finally:
                    try: db.close()
                    except Exception: pass
                return jsonify(ok=True, added=added, seen=codes)
            except _AIErr as e:
                return jsonify(ok=False, error=str(e))
            except Exception:
                return jsonify(ok=False, error="ما قدرت أفهم ردّ الذكاء. أعد المحاولة.")

        @bp2.route("/plus/api/devices/log")
        def plus_dev_log():
            g = _guard("devices")
            if g: return g
            try:
                return jsonify(ok=True, rows=_rows("SELECT direction d, status s, parsed_summary p, created_at t FROM host_interface_log ORDER BY id DESC LIMIT 12"))
            except Exception:
                return jsonify(ok=True, rows=[])

        @bp2.route("/plus/devices")
        def plus_dev_page():
            g = _guard("devices", page=True)
            if g: return g
            body = ("<div class='card'><h2>🔌 ربط جهاز تحليل جديد (بالذكاء)</h2>"
                    "<div class='row'><input id='br' placeholder='الشركة (مثال: Mindray)'><input id='md' placeholder='الموديل (مثال: BC-30)'><input id='ip' placeholder='IP الجهاز (Analyzer) مثال 10.10.10.100' size='24'><input id='hip' placeholder='IP الحاسبة المكتوب بالجهاز (Host)' size='24'><input id='prt' placeholder='المنفذ (Port) مثال 5200' size='18'>"
                    "<button id='id'>① تعرّف على الجهاز</button><button class='s' id='pt'>اكتشف المنافذ الموصولة</button></div><div id='ports' class='muted'></div><div id='res'></div></div>"
                    "<div class='card'><h2>② اختر الفحوصات التي يجريها الجهاز</h2><input id='flt' placeholder='بحث…' style='width:260px'> <span class='muted' id='cnt'></span><div id='tests' style='max-height:220px;overflow:auto;margin-top:8px'></div>"
                    "<div class='row'><button id='lk'>③ اربط الجهاز تلقائياً</button><span class='muted'>يُنشئ أكواد الجهاز (Mapcodes) ويفعّل الاستقبال، ثم تتحول نتائج العينات تلقائياً للتقارير.</span></div><div id='lres'></div></div>"
                    "<div class='card'><h2>④ بعد أول عينة تجريبية</h2><div class='row'><button class='s' id='ln'>تعلّم من رسائل الجهاز وصحّح الأكواد</button><button class='s' id='rl'>تحديث سجل الجهاز</button></div><div id='lnres'></div><div id='log'></div></div>"
                    "<div class='card'><h2>حالة الاتصالات</h2><div id='br2'></div></div>"
                    "<p class='muted'>⚠ معلومات الذكاء مساعدة وقد تخطئ في رموز بعض الأجهزة؛ لهذا الخطوة ④ تصحح الأكواد من رسائل الجهاز الحقيقية. راجع دليل الجهاز لإعدادات الشبكة/المنفذ.</p>")
            script = r"""
    var CUR=null,ALL=[],SEL={};
    function names(){return ($('br').value+' '+$('md').value).trim()}
    function show(p){CUR=p;if(p.source==='library'){ALL.forEach(function(t){if(/cbc|complete blood/i.test(t.name))SEL[t.id]=true});drawTests()}var h='<table>';[['النوع',p.type],['البروتوكول',p.protocol],['السرعة (baud)',p.default_baud],['المنفذ الافتراضي',p.default_port],['الاتجاه',p.direction],['الثقة',p.confidence],['ملاحظات',p.notes_ar]].forEach(function(r){h+='<tr><th>'+r[0]+'</th><td>'+esc(r[1])+'</td></tr>'});
     h+='</table>';if((p.connection_steps_ar||[]).length)h+='<ol>'+p.connection_steps_ar.map(function(s){return '<li>'+esc(s)+'</li>'}).join('')+'</ol>';$('res').innerHTML=h;
     if(/serial|rs/i.test(p.protocol||''))loadPorts()}
    $('id').onclick=function(){$('res').textContent='جاري التعرّف…';api('/plus/api/devices/identify',{brand:$('br').value,model:$('md').value}).then(function(j){if(j.ok)show(j.profile);else $('res').textContent=j.error})};
    var SP='';
    function loadPorts(){api('/plus/api/devices/ports').then(function(j){if(!j.ok){$('ports').textContent=j.error;return}if(!j.ports.length){$('ports').textContent='ما كو منافذ COM موصولة حالياً.';return}
     $('ports').innerHTML='منفذ COM: <select id="sp"><option value="">— اختر —</option>'+j.ports.map(function(p){return '<option value="'+esc(p.device)+'">'+esc(p.device+' — '+p.desc)+'</option>'}).join('')+'</select> <button class="s" data-hint="1">تعرّف من المنفذ</button>';
     $('sp').onchange=function(){SP=this.value}})}
    $('pt').onclick=loadPorts;
    function drawTests(){var f=($('flt').value||'').toLowerCase(),h='',n=0;ALL.forEach(function(t){if(f&&t.name.toLowerCase().indexOf(f)<0)return;h+='<label style="display:inline-block;width:250px"><input type="checkbox" data-t="'+t.id+'" '+(SEL[t.id]?'checked':'')+'> '+esc(t.name)+'</label>'});$('tests').innerHTML=h;$('cnt').textContent=Object.keys(SEL).filter(function(k){return SEL[k]}).length+' مختار'}
    $('flt').oninput=drawTests;
    api('/plus/api/tests').then(function(j){ALL=j.tests||[];drawTests()});
    function tids(){return Object.keys(SEL).filter(function(k){return SEL[k]}).map(Number)}
    $('lk').onclick=function(){$('lres').textContent='جاري الربط… (قد يستغرق دقيقة)';api('/plus/api/devices/link',{brand:$('br').value,model:$('md').value,name:names(),ip:$('ip').value,host_ip:$('hip').value,port:$('prt').value,test_ids:tids(),profile:CUR,serial_port:SP}).then(function(j){
     if(!j.ok){$('lres').textContent=j.error;return}
     var k={astm:'ASTM عبر الشبكة (TCP)',hl7:'HL7 عبر الشبكة (TCP)',serial:'ASTM عبر منفذ COM'}[j.kind];
     var h='<p>✅ تم: أُضيف <b>'+j.added+'</b> كود (منها '+j.ai_codes+' باقتراح الذكاء) وتُخطّي '+j.skipped+'. نوع الاتصال: <b>'+k+'</b>.</p>';
     if(j.ai_note)h+='<p class="muted">'+esc(j.ai_note)+'</p>';
     if(!j.bridge_ok)h+='<p style="color:#b42318">⚠ '+esc(j.bridge_msg)+'</p>';
     else if(j.kind!='serial')h+='<div class="card" style="background:#f0f9f7"><b>أدخل هذا في إعدادات الجهاز (قسم LIS / Host):</b><br>عنوان الخادم (Host Address): <b>'+esc(j.listen_ip)+'</b> &nbsp; المنفذ (Port): <b>'+j.listen_port+'</b><br><span class="muted">ثم Enable Host + Ethernet وTransmit Setup. إذا ما اتصل الجهاز: اسمح بالمنفذ في جدار حماية ويندوز.</span></div>';
     if(j.restart_needed)h+='<p style="color:#b42318">⚠ غيّرت المنفذ والمستمع كان شغّالاً: أعد تشغيل البرنامج حتى يعتمد المنفذ الجديد (الإعداد انحفظ).</p>';
     if(j.host_ip&&!j.host_ip_ok)h+='<div class="card" style="background:#fff4e5"><b>⚠ عنوان الحاسبة '+esc(j.host_ip)+' غير مضبوط على هذا الكمبيوتر.</b><br>عناوين هذا الكمبيوتر الحالية: '+esc((j.local_ips||[]).join(' ، ')||'—')+'<br>اضبط كارت الشبكة (Ethernet) الموصول بالجهاز على IP ثابت <b>'+esc(j.host_ip)+'</b> وMask <b>255.255.255.0</b> (بدون Gateway)، من: إعدادات الشبكة ← Ethernet ← خصائص IPv4. أو بأمر مدير: <code>netsh interface ip set address name="Ethernet" static '+esc(j.host_ip)+' 255.255.255.0</code></div>';
     else if(j.host_ip)h+='<p>✅ عنوان الحاسبة '+esc(j.host_ip)+' مضبوط على هذا الكمبيوتر.</p>';
     else h+='<div class="card" style="background:#f0f9f7">اضبط الجهاز على الإرسال عبر المنفذ التسلسلي بنفس السرعة (baud) وبروتوكول ASTM.</div>';
     $('lres').innerHTML=h;brs()})};
    document.addEventListener('change',function(e){var t=e.target.getAttribute&&e.target.getAttribute('data-t');if(t){SEL[t]=e.target.checked;$('cnt').textContent=tids().length+' مختار'}});
    document.addEventListener('click',function(e){var t=e.target;
     if(t.getAttribute('data-hint')){$('res').textContent='جاري التعرّف…';var sel=$('sp');api('/plus/api/devices/identify',{brand:$('br').value,model:$('md').value,hint:sel?sel.options[sel.selectedIndex].text:''}).then(function(j){if(j.ok)show(j.profile);else $('res').textContent=j.error})}
     else if(t.getAttribute('data-stop')){api('/plus/api/bridge/stop',{kind:t.getAttribute('data-stop'),port:t.getAttribute('data-port')}).then(brs)}});
    $('ln').onclick=function(){$('lnres').textContent='جاري التحليل…';api('/plus/api/devices/learn',{name:names(),test_ids:tids()}).then(function(j){if(!j.ok){$('lnres').textContent=j.error;return}
     if(!j.added.length){$('lnres').innerHTML='<p>'+esc(j.message||'ما قدرت أطابق رموز جديدة. جرّب إرسال عينة أخرى أو أضف الكود يدوياً من صفحة Mapcodes.')+'</p>';return}
     $('lnres').innerHTML='<p>✅ أُضيفت '+j.added.length+' أكواد من رسائل الجهاز: '+j.added.map(function(a){return '<span class="chip">'+esc(a.code)+'</span>'}).join('')+' — أعد إرسال العينة من الجهاز.</p>'})};
    function log(){api('/plus/api/devices/log').then(function(j){if(!j.ok)return;$('log').innerHTML='<table><tr><th>الوقت</th><th></th><th>الحالة</th><th>الملخص</th></tr>'+j.rows.map(function(r){return '<tr><td>'+esc((r.t||'').slice(5,16))+'</td><td>'+esc(r.d)+'</td><td><span class="b '+(r.s=='Processed'||r.s=='Started'||r.s=='Sent'?'ok':r.s=='Unmatched'?'warn':'fail')+'">'+esc(r.s)+'</span></td><td>'+esc((r.p||'').slice(0,160))+'</td></tr>'}).join('')+'</table>'})}
    $('rl').onclick=log;
    function brs(){api('/plus/api/bridge').then(function(j){if(!j.ok){$('br2').textContent=j.error;return}
     var h='<p>IP هذا الكمبيوتر: <b>'+esc(j.ip)+'</b></p><div class="row"><span class="chip">ASTM/TCP: '+(j.astm.alive?'🟢 يعمل':'⚪ متوقف')+' — المنفذ '+j.astm.port+'</span>'+(j.astm.enabled?'<button class="d" data-stop="astm">إيقاف</button>':'')+
     '<span class="chip">HL7/TCP: '+(j.hl7.alive?'🟢 يعمل':'⚪ متوقف')+' — المنفذ '+j.hl7.port+'</span>'+(j.hl7.enabled?'<button class="d" data-stop="hl7">إيقاف</button>':'')+'</div>';
     h+='<div class="row">COM: '+(j.serial.available?'':'<span class="muted">(pyserial غير متوفرة بهذه النسخة)</span>');j.serial.ports.forEach(function(p){h+='<span class="chip">'+esc(p.port)+' @'+p.baud+' — '+esc(p.status)+'</span><button class="d" data-stop="serial" data-port="'+esc(p.port)+'">إيقاف</button>'});$('br2').innerHTML=h+'</div>'})}
    brs();log();
    """
            return Response(_shell("ربط الأجهزة بالذكاء", body, script), mimetype="text/html")

        # ------------------------------------------------------------ injection (nav + alerts bar + AI buttons)
        @app.after_request
        def _lis_plus_inject(resp):
            try:
                if resp.status_code != 200 or resp.mimetype != "text/html" or resp.direct_passthrough:
                    return resp
                if request.path.startswith(("/plus/", "/ai/")):
                    return resp
                data = resp.get_data()
                if b"lis-sidebar-hidden" not in data or b'id="lis-plus-js"' in data or b"</body>" not in data:
                    return resp
                if not _lab_ok():
                    return resp
                js = _PLUS_JS.replace("__FLAGS__", json.dumps(_flags_cached()))
                head, _, tail = data.rpartition(b"</body>")
                resp.set_data(head + js.encode("utf-8") + b"</body>" + tail)
            except Exception:
                pass
            return resp

        app.register_blueprint(bp2)

    _PLUS_JS = '<script id="lis-plus-js">(function(){try{\nif(window.top!==window.self)return;\nvar F=__FLAGS__,P=location.pathname;\nvar nav=document.querySelector("aside nav");\nif(nav){var L=[["inventory","📦 المخزون ومواد المختبر","/plus/inventory"],["qc","🧪 ضبط الجودة (QC)","/plus/qc"],["charts","📈 رسوم بيانية","/plus/charts"],["devices","🔌 ربط الأجهزة (AI)","/plus/devices"]];\n var g=document.createElement("div");g.className="nav-group";\n L.forEach(function(l){if(F[l[0]]){var a=document.createElement("a");a.className="nav-link";a.href=l[2];a.textContent=l[1];g.appendChild(a)}});\n var s=document.createElement("a");s.className="nav-link";s.href="/plus/settings";s.textContent="🧩 إعدادات الإضافات";g.appendChild(s);nav.appendChild(g)}\nfunction aiOpen(auto){window.__lisAiAuto=auto;var b=document.getElementById("lis-ai-btn");if(b)b.click();else location.href="/ai/assistant?auto="+auto}\nfunction btn(txt,auto){var d=document.createElement("button");d.type="button";d.textContent=txt;\n d.style.cssText="position:fixed;left:18px;bottom:136px;z-index:99997;background:#fff;color:#0f766e;border:2px solid #0f766e;border-radius:99px;padding:8px 14px;cursor:pointer;font:600 13px Tahoma,sans-serif;box-shadow:0 4px 12px rgba(0,0,0,.15)";\n d.onclick=function(){aiOpen(auto)};document.body.appendChild(d)}\nif(F.ai_summary&&/\\/patient-card\\/\\d+/.test(P))btn("🧠 ملخص المريض","summary");\nif(F.ai_test_btn&&/\\/workbench\\/result\\/\\d+/.test(P))btn("🧠 تحليل الفحص بالذكاء","test");\nif(F.alerts&&(P==="/"||P==="/dashboard")){\n var tb=document.querySelector(".main .topbar");if(!tb)return;\n var st=document.createElement("style");st.textContent="@keyframes lisp{0%,100%{opacity:1}50%{opacity:.45}}#lis-alerts{margin:10px 14px;font-family:Tahoma,sans-serif}#lis-alerts .c{display:inline-block;margin:3px;padding:7px 14px;border-radius:99px;color:#fff;cursor:pointer;font-size:14px;font-weight:600}#lis-alerts .p{animation:lisp 1s infinite}#lis-alerts .d{background:#fff;border:1px solid #e0e8e6;border-radius:10px;padding:8px 12px;margin:4px 0;font-size:13px}#lis-alerts a{color:#0f766e;text-decoration:none}";\n document.head.appendChild(st);\n var bar=document.createElement("div");bar.id="lis-alerts";tb.parentNode.insertBefore(bar,tb.nextSibling);\n var open=null,data=null;\n function e(s){return String(s==null?"":s).replace(/&/g,"&amp;").replace(/</g,"&lt;")}\n function snoozed(){try{return Date.now()-(+localStorage.getItem("lisPlusSnooze")||0)<3600000}catch(x){return false}}\n function draw(){if(!data){return}\n  var K=[["critical","⚠ نتائج حرجة","#dc2626",1],["pending","⏳ نتائج ناقصة +24 ساعة","#d97706"],["stock","📦 مخزون ناقص","#ca8a04"],["qc","🧪 فشل ضبط الجودة","#7c3aed"]];\n  var tot=0;K.forEach(function(k){tot+=(data[k[0]]||[]).length});\n  if(!tot){bar.innerHTML="";return}\n  if(snoozed()){bar.innerHTML=\'<span class="c" style="background:#6b7f7b" id="lp-un">🔕 \'+tot+\' تنبيه مؤجل — إظهار</span>\';document.getElementById("lp-un").onclick=function(){try{localStorage.removeItem("lisPlusSnooze")}catch(x){}draw()};return}\n  var h="";K.forEach(function(k){var n=(data[k[0]]||[]).length;if(n)h+=\'<span class="c\'+(k[3]&&n?" p":"")+\'" style="background:\'+k[2]+\'" data-k="\'+k[0]+\'">\'+k[1]+" ("+n+")</span>"});\n  h+=\' <span class="c" style="background:#6b7f7b" id="lp-sn">🔕 تأجيل ساعة</span>\';\n  if(open&&data[open]){h+=\'<div>\';data[open].slice(0,12).forEach(function(x){var t,l;\n   if(open==="critical"){t=e(x.tname)+" — "+e(x.pname)+": "+e(x.vn!=null?x.vn:x.vt)+" ("+e(x.flag)+")";l="/front-desk/visits/"+x.vid+"/results"}\n   else if(open==="pending"){t="زيارة #"+x.vid+" — "+e(x.tname);l="/front-desk/visits/"+x.vid+"/results"}\n   else if(open==="stock"){t=e(x.name)+": المتبقي "+x.remaining+" "+e(x.unit)+(x.status==="out"?" (نفد)":"");l="/plus/inventory"}\n   else{t=e(x.test)+" "+e(x.level)+" — "+e(x.rule);l="/plus/qc"}\n   h+=\'<div class="d"><a href="\'+l+\'">\'+t+"</a></div>"});h+="</div>"}\n  bar.innerHTML=h;\n  bar.querySelectorAll("[data-k]").forEach(function(c){c.onclick=function(){var k=c.getAttribute("data-k");open=open===k?null:k;draw()}});\n  document.getElementById("lp-sn").onclick=function(){try{localStorage.setItem("lisPlusSnooze",Date.now())}catch(x){}draw()}}\n function pull(){fetch("/plus/api/alerts").then(function(r){return r.json()}).then(function(j){if(j&&j.ok){data=j;draw()}}).catch(function(){})}\n pull();setInterval(pull,60000)}\n}catch(x){}})();</script>\n'

    try:
        _plus_routes()
        try:
            astm_host.restore_analyzer_backup()   # v266: استرجاع إعدادات الأجهزة قبل تشغيل الجسور
        except Exception:
            pass
        _bridges_boot()
    except Exception as _pe:   # الإضافات اختيارية: أي خطأ فيها لا يوقف المساعد ولا البرنامج
        print("LIS-PLUS not loaded:", _pe)
    # ===== LIS-PLUS END =====

    # ===== v138: مريض جديد من صورة نتيجة (ورقة وورد/جهاز) =====
    # الصفحة /front-desk/import-image: ترفع صورة ← الذكاء يقرأ بيانات المريض والقيم ← تراجع وتعدّل ← حفظ.
    # الحفظ يستدعي نفس مسار «زيارة جديدة» ثم نفس مسار «إدخال النتائج» داخلياً، فيمر كل شي بنفس المنطق
    # (سجل المرضى، الفاتورة، الأعلام، المزامنة) بدون كود حفظ مكرر.
    def _v138_norm(x):
        return re.sub(r"[^a-z0-9%#]", "", str(x or "").lower())

    def _v138_auth():
        return _allowed() or bool(session.get("user_id"))

    def _v138_params(db, tid):
        return db.execute("SELECT id, name, result_type FROM test_parameters WHERE test_definition_id=? "
                          "ORDER BY sort_order, id", (tid,)).fetchall()

    def _v138_find_test(db, title):
        t = _v138_norm(title)
        if len(t) < 2:
            return None
        rows = db.execute("SELECT id, name, code, COALESCE(short_name,'') AS sn FROM test_definitions WHERE is_active=1").fetchall()
        for r_ in rows:
            if t in (_v138_norm(r_["name"]), _v138_norm(r_["code"]), _v138_norm(r_["sn"])):
                return r_["id"]
        for r_ in rows:
            n_ = _v138_norm(r_["name"])
            if len(t) >= 3 and (n_.startswith(t) or t.startswith(n_) and len(n_) >= 3):
                return r_["id"]
        return None

    def _v138_match(params, pairs):
        """يطابق (label,value) المقروءة مع أسماء حقول التحليل. يرجّع ({param_id: value}, [pairs غير مطابقة])."""
        cand = []
        for p_ in pairs or []:
            if isinstance(p_, dict):
                k_, v_ = _v138_norm(p_.get("label")), str(p_.get("value") or "").strip()
                if k_ and v_:
                    cand.append([k_, v_, str(p_.get("label") or "").strip(), False])
        vals = {}
        for prm in params:
            n_ = _v138_norm(prm["name"])
            if not n_:
                continue
            hit = None
            for c_ in cand:
                if not c_[3] and c_[0] == n_:
                    hit = c_
                    break
            if hit is None and len(n_) >= 3:
                for c_ in cand:
                    if not c_[3] and len(c_[0]) >= 3 and (c_[0].startswith(n_) or n_.startswith(c_[0])):
                        hit = c_
                        break
            if hit is not None:
                hit[3] = True
                v_ = hit[1]
                if str(prm["result_type"] or "").lower() != "text":
                    m_ = re.search(r"-?\d+(?:\.\d+)?", v_)
                    v_ = m_.group(0) if m_ else v_
                vals[prm["id"]] = v_
        return vals, [{"label": c_[2], "value": c_[1]} for c_ in cand if not c_[3]]

    def _v138_params_payload(db, tid, pairs):
        params = _v138_params(db, tid)
        vals, rest = _v138_match(params, pairs)
        return ([{"id": p_["id"], "name": p_["name"], "text": str(p_["result_type"] or "").lower() == "text",
                  "value": vals.get(p_["id"], "")} for p_ in params], rest)

    @bp.route("/ai/api/import-tests")
    def v138_import_tests():
        if not _v138_auth():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        db = get_db()
        rows = db.execute("SELECT id, name FROM test_definitions WHERE is_active=1 ORDER BY name LIMIT 800").fetchall()
        return jsonify(ok=True, tests=[{"id": r_["id"], "name": r_["name"]} for r_ in rows])

    @bp.route("/ai/api/import-match", methods=["POST"])
    def v138_import_match():
        if not _v138_auth():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        try:
            tid = int(d.get("tid"))
        except (TypeError, ValueError):
            return jsonify(ok=False, error="اختر التحليل."), 400
        params, rest = _v138_params_payload(get_db(), tid, d.get("pairs") or [])
        return jsonify(ok=True, params=params, unmatched=rest)

    @bp.route("/ai/api/import-extract", methods=["POST"])
    def v138_import_extract():
        if not _v138_auth():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        cfg = _cfg()
        if not cfg["enabled"]:
            return jsonify(ok=False, error="المساعد الذكي متوقف من الإعدادات."), 403
        if not cfg["key"] and not cfg.get("vkey"):
            return jsonify(ok=False, error="أدخل مفتاح الذكاء الصناعي أولاً من إعدادات الذكاء."), 200
        f_ = request.files.get("image")
        if not f_:
            return jsonify(ok=False, error="ما وصلت صورة."), 400
        try:
            from PIL import Image
            import io, base64
            from PIL import ImageOps
            im = Image.open(f_.stream)
            try:
                im = ImageOps.exif_transpose(im)      # v140: صور الموبايل المقلوبة تُعدَّل حسب EXIF
            except Exception:
                pass
            im = im.convert("RGB")
            try:
                _rot0 = int(request.form.get("rot") or 0) % 360
            except ValueError:
                _rot0 = 0
            if _rot0:
                im = im.rotate(-_rot0, expand=True)     # تدوير يدوي من الصفحة (باتجاه عقارب الساعة)
            im.thumbnail((2000, 2000))
        except Exception as exc:
            return jsonify(ok=False, error="تعذّر قراءة ملف الصورة: %s" % exc), 400

        def _v140_b64(img):
            _b = io.BytesIO()
            img.save(_b, "JPEG", quality=90)
            return base64.b64encode(_b.getvalue()).decode()
        prompt = (
            "This is a photo or screenshot of a laboratory report. Return ONLY one JSON object, no explanation, in this exact shape: "
            '{"patient":{"name_ar":"","name_en":"","sex":"Male or Female or empty","age":"","age_unit":"Years or Months or Days",'
            '"date":"DD/MM/YYYY","doctor":""},"test_title":"","pairs":[{"label":"","value":""}]}. '
            "patient.name_ar = the patient name written in Arabic exactly as printed (next to the Arabic word for patient name). "
            "patient.doctor = the doctor/consultant name printed in the header fields. "
            "test_title = the report title (for example Blood Film, CBC). "
            "pairs = every labelled value in the body of the report, in reading order. label exactly as printed, without the colon, "
            "units or percent sign; value as printed (numbers only without unit or percent sign; for text findings copy the full text, "
            "using \\n between lines; for a Conclusion list join its bullet lines with \\n). Skip labels that have no value. "
            "Do not guess and do not invent anything that is not visible. "
            "The photo may be rotated by 90/180 degrees or taken at an angle: read it anyway. "
            "If it is a printout from a hematology analyzer (tables of WBC, RBC, HGB, HCT, MCV, MCH, MCHC, PLT, MPV, LY, MO, NE, EO, BA, LY#, MO#, NE#, EO#, BA#, RDW, RDW-SD) "
            "set test_title to CBC and take ONLY the Result column (ignore the Low, High, Flags and Units columns, ignore histograms); "
            "keep the '#' in absolute-count labels (for example NE#) so they are different from the percent rows (NE). "
            "For analyzer printouts: name_en = First Name + Last Name as printed; name_ar = the Arabic patient name if it is written anywhere on the sheet (header line after the Arabic words for patient name); "
            "sex and age as printed (for example 'Male', '32 Years')."
        )
        prompt += _v221_prompt_hint()
        data = {}
        _tries = [0] if (im.width <= im.height) else [0, 90, 270]    # صورة أفقية: غالباً ورقة مقلوبة → جرّب التدوير تلقائياً
        for _ri, _rr in enumerate(_tries):
            _img = im if _rr == 0 else im.rotate(-_rr, expand=True)
            try:
                txt = _call_ai_vision(cfg, prompt, _v140_b64(_img))
            except _AIErr as e:
                return jsonify(ok=False, error=str(e))
            m = re.search(r"\{.*\}", txt, re.S)
            try:
                data = json.loads(m.group(0)) if m else {}
            except Exception:
                data = {}
            _np = len([x for x in (data.get("pairs") or []) if isinstance(x, dict) and str(x.get("value") or "").strip()]) if isinstance(data, dict) else 0
            if _np >= 3:
                break
        if not isinstance(data, dict) or not data:
            return jsonify(ok=False, error="ما قدرت أقرأ الصورة. جرّب صورة أوضح، أو استعمل زر التدوير ↻ ثم أعد القراءة.")
        # v140: ورقة جهاز CBC بلا عنوان تقرير: إذا القيم المقروءة تخص CBC نعتبر العنوان CBC
        if not str(data.get("test_title") or "").strip():
            _cbcset = {"wbc", "wbcs", "rbc", "hgb", "hb", "hct", "mcv", "mch", "mchc", "plt", "mpv", "rdw", "rdwsd"}
            _lab = {_v138_norm(p_.get("label")) for p_ in (data.get("pairs") or []) if isinstance(p_, dict)}
            if len(_lab & _cbcset) >= 5:
                data["test_title"] = "CBC"
        pat = data.get("patient") if isinstance(data.get("patient"), dict) else {}
        pairs = data.get("pairs") if isinstance(data.get("pairs"), list) else []
        db = get_db()
        sx = str(pat.get("sex") or "").strip().lower()
        pat_out = {"name_ar": str(pat.get("name_ar") or "").strip()[:120], "name_en": str(pat.get("name_en") or "").strip()[:120],
                   "sex": "Male" if sx.startswith("m") else ("Female" if sx.startswith("f") else ""),
                   "age": re.sub(r"[^0-9.]", "", str(pat.get("age") or ""))[:6],
                   "age_unit": {"months": "Months", "month": "Months", "days": "Days", "day": "Days"}.get(str(pat.get("age_unit") or "").strip().lower(), "Years"),
                   "date": str(pat.get("date") or "").strip()[:10], "doctor": str(pat.get("doctor") or "").strip()[:80]}
        title = str(data.get("test_title") or "").strip()[:80]
        tid = _v138_find_test(db, title)
        params, rest = (_v138_params_payload(db, tid, pairs) if tid else ([], [{"label": str(p_.get("label") or ""), "value": str(p_.get("value") or "")} for p_ in pairs if isinstance(p_, dict) and str(p_.get("value") or "").strip()]))
        existing = []
        nm = pat_out["name_ar"] or pat_out["name_en"]
        if nm:
            for r_ in db.execute("SELECT id, full_name, age FROM patients WHERE full_name=? OR full_name_en=? ORDER BY id DESC LIMIT 5", (nm, nm)).fetchall():
                existing.append({"id": r_["id"], "name": r_["full_name"], "age": r_["age"]})
        return jsonify(ok=True, patient=pat_out, test_title=title, tid=tid, pairs=pairs, params=params, unmatched=rest, existing=existing)

    @bp.route("/ai/api/import-create", methods=["POST"])
    def v138_import_create():
        if not _v138_auth():
            return jsonify(ok=False, error="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        name = str(d.get("name_ar") or d.get("name_en") or "").strip()
        try:
            tid = int(d.get("tid"))
        except (TypeError, ValueError):
            tid = 0
        if not name:
            return jsonify(ok=False, error="اكتب اسم المريض."), 400
        if not tid:
            return jsonify(ok=False, error="اختر التحليل."), 400
        form = {"patient_name": name, "patient_name_en": str(d.get("name_en") or "").strip(),
                "gender": str(d.get("gender") or ""), "age": str(d.get("age") or ""),
                "age_unit": str(d.get("age_unit") or "Years"), "doctor_name": str(d.get("doctor") or "").strip(),
                "sample_collected": "1", "tests": [str(tid)]}
        if d.get("existing_patient_id"):
            form["existing_patient_id"] = str(d.get("existing_patient_id"))
        if d.get("free"):
            form["price_override_%s" % tid] = "0"
        c = app.test_client()
        with c.session_transaction() as s_:
            s_.update(dict(session))
        r1 = c.post("/front-desk/new-visit", data=form, headers={"X-LIS-Ajax": "1"})
        j1 = r1.get_json(silent=True) or {}
        if not j1.get("ok"):
            return jsonify(ok=False, error=j1.get("error") or ("تعذّر إنشاء الزيارة (رمز %s)." % r1.status_code))
        vid = j1.get("visit_id")
        db = get_db()
        ot = db.execute("SELECT ot.id FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                        "WHERE o.visit_id=? AND ot.test_definition_id=? ORDER BY ot.id LIMIT 1", (vid, tid)).fetchone()
        if not ot:
            return jsonify(ok=False, error="أُنشئت الزيارة لكن ما لقيت التحليل بها.", visit_id=vid)
        data = {"shown_ot_ids": str(ot["id"])}
        for pid, val in (d.get("values") or {}).items():
            if str(pid).isdigit() and str(val).strip():
                data["ot%s_param_%s" % (ot["id"], pid)] = str(val).strip()
        saved = False
        if len(data) > 1:
            r2 = c.post("/front-desk/visits/%s/results" % vid, data=data, headers={"X-Requested-With": "fetch"})
            j2 = r2.get_json(silent=True) or {}
            saved = bool(j2.get("saved"))
            if not j2.get("ok"):
                return jsonify(ok=False, error=j2.get("error") or "أُنشئت الزيارة لكن تعذّر حفظ النتائج.", visit_id=vid,
                               results_url="/front-desk/visits/%s/results" % vid)
        try:
            print_url = url_for("print_report", order_test_id=ot["id"])
        except Exception:
            print_url = ""
        return jsonify(ok=True, visit_id=vid, saved=saved, results_url="/front-desk/visits/%s/results" % vid, print_url=print_url)

    @bp.route("/front-desk/import-image")
    def v138_import_page():
        if not _v138_auth():
            return redirect("/")
        return Response(_V138_PAGE, mimetype="text/html")

    _V138_PAGE = r"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>مريض جديد من صورة نتيجة</title>
<style>
body{margin:0;background:#f1f5f9;font-family:Tahoma,Arial,sans-serif;color:#0f172a}
.w{max-width:980px;margin:18px auto;padding:0 12px}
h1{font-size:20px;margin:0 0 12px}
.card{background:#fff;border:1px solid #cbd5e1;border-radius:12px;padding:14px;margin-bottom:12px}
.drop{border:2px dashed #94a3b8;border-radius:12px;min-height:120px;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;color:#475569;text-align:center;padding:10px}
.drop.on{background:#eff6ff;border-color:#2563eb}
.drop img{max-width:100%;max-height:260px}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px}
label{font-size:13px;color:#334155;display:block}
input,select,textarea{width:100%;box-sizing:border-box;padding:8px;border:1px solid #94a3b8;border-radius:8px;font:14px Tahoma;margin-top:3px}
textarea{min-height:60px;resize:vertical}
button{padding:9px 16px;border-radius:9px;border:1px solid #1d4ed8;background:#1d4ed8;color:#fff;font:600 14px Tahoma;cursor:pointer}
button.s{background:#fff;color:#1d4ed8}
.msg{margin:8px 0;font-size:14px}.err{color:#b91c1c}.ok{color:#15803d}
.pr{display:grid;grid-template-columns:200px 1fr;gap:8px;align-items:start;margin-bottom:6px}
.pr b{font-size:13px;padding-top:9px;direction:ltr;text-align:left}
.un{font-size:12px;color:#92400e;background:#fffbeb;border:1px solid #fcd34d;border-radius:8px;padding:8px;margin-top:8px;direction:ltr;text-align:left}
</style></head><body><div class="w">
<h1>مريض جديد من صورة نتيجة</h1>
<div class="card">
 <div class="drop" id="drop"><div id="dtxt">اسحب الصورة هنا، أو الصقها (Ctrl+V)، أو اختر ملفاً</div><img id="pv" style="display:none" alt="">
 <button type="button" class="s" id="pick">📁 اختيار صورة</button><input type="file" id="fi" accept="image/*" style="display:none">
 <div id="rotbar" style="display:none;gap:8px"><button type="button" class="s" id="rotR">↻ تدوير 90° وإعادة القراءة</button><button type="button" class="s" id="rotL">↺ عكس الاتجاه</button></div></div>
 <div class="msg" id="st"></div>
</div>
<div class="card" id="frm" style="display:none">
 <div class="g">
  <label>الاسم بالعربي<input id="nar"></label>
  <label>Patient name (EN)<input id="nen" dir="ltr"></label>
  <label>الجنس<select id="sex"><option value="">—</option><option>Male</option><option>Female</option></select></label>
  <label>العمر<input id="age" dir="ltr"></label>
  <label>وحدة العمر<select id="au"><option>Years</option><option>Months</option><option>Days</option></select></label>
  <label>الدكتور<input id="doc"></label>
  <label>التحليل<select id="tsel"></select></label>
 </div>
 <div id="ex" class="msg" style="display:none"></div>
 <h3 style="font-size:15px;margin:14px 0 8px">النتائج (راجعها وعدّلها)</h3>
 <div id="prm"></div><div id="un" class="un" style="display:none"></div>
 <label style="margin-top:10px"><input type="checkbox" id="free" style="width:auto"> بدون حساب: لا يُحسب مبلغ مالي على هذه الزيارة (سعر التحليل 0). اتركه غير مفعّل لو تريد السعر العادي</label>
 <div class="msg" style="font-size:12px;color:#64748b">ملاحظة: تاريخ الزيارة يكون وقت الحفظ. إذا التحليل يتطلب تحليلاً آخر (مثل CBC لـ Blood film) يُضاف تلقائياً بدون قيم.</div>
 <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px">
  <button type="button" id="b1">💾 حفظ وفتح النتائج</button>
  <button type="button" class="s" id="b2">🖨 حفظ وفتح التقرير للطباعة</button>
 </div>
 <div class="msg" id="st2"></div>
</div></div>
<script>
(function(){
var $=function(i){return document.getElementById(i)};
var PAIRS=[], EXID=null, CURF=null, ROT=0;
function st(t,c){var e=$('st');e.className='msg '+(c||'');e.textContent=t||'';}
function st2(t,c){var e=$('st2');e.className='msg '+(c||'');e.textContent=t||'';}
$('pick').onclick=function(){$('fi').click();};
$('rotR').onclick=function(){if(CURF){ROT=(ROT+90)%360;go(CURF,true);}};$('rotL').onclick=function(){if(CURF){ROT=(ROT+270)%360;go(CURF,true);}};
$('fi').onchange=function(){if(this.files[0])go(this.files[0]);};
var dp=$('drop');
dp.addEventListener('dragover',function(e){e.preventDefault();dp.classList.add('on');});
dp.addEventListener('dragleave',function(){dp.classList.remove('on');});
dp.addEventListener('drop',function(e){e.preventDefault();dp.classList.remove('on');var f=e.dataTransfer.files[0];if(f)go(f);});
document.addEventListener('paste',function(e){var it=(e.clipboardData||{}).items||[];for(var i=0;i<it.length;i++){if(it[i].type.indexOf('image')===0){go(it[i].getAsFile());break;}}});
function tests(sel){
  return fetch('/ai/api/import-tests',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){
    var s=$('tsel');s.innerHTML='<option value="">— اختر التحليل —</option>';
    (j.tests||[]).forEach(function(t){var o=document.createElement('option');o.value=t.id;o.textContent=t.name;s.appendChild(o);});
    if(sel)s.value=sel;});
}
function render(params,un){
  var box=$('prm');box.innerHTML='';
  params.forEach(function(p){
    var row=document.createElement('div');row.className='pr';
    var b=document.createElement('b');b.textContent=p.name;
    var inp=document.createElement(p.text?'textarea':'input');inp.value=p.value||'';inp.dataset.pid=p.id;if(!p.text)inp.dir='ltr';
    row.appendChild(b);row.appendChild(inp);box.appendChild(row);});
  if(!params.length){box.innerHTML='<div class="msg">اختر التحليل لتظهر حقوله.</div>';}
  var u=$('un');
  if(un&&un.length){u.style.display='block';u.textContent='قيم مقروءة لم تتطابق مع حقل: '+un.map(function(x){return x.label+' = '+x.value}).join(' | ');}else{u.style.display='none';}
}
function go(f,keepRot){
  if(!keepRot)ROT=0;CURF=f;
  st('جاري قراءة الصورة…');$('frm').style.display='none';
  var rd=new FileReader();rd.onload=function(){$('pv').src=rd.result;$('pv').style.display='block';$('pv').style.transform='rotate('+ROT+'deg)';$('dtxt').style.display='none';$('rotbar').style.display='flex';};rd.readAsDataURL(f);
  var fd=new FormData();fd.append('image',f,f.name||'result.png');fd.append('rot',String(ROT));
  fetch('/ai/api/import-extract',{method:'POST',body:fd,credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){
    if(!j.ok){st(j.error||'تعذّرت القراءة','err');return;}
    st('تمت القراءة. راجع البيانات قبل الحفظ.','ok');
    var p=j.patient;PAIRS=j.pairs||[];EXID=null;
    $('nar').value=p.name_ar;$('nen').value=p.name_en;$('sex').value=p.sex;$('age').value=p.age;$('au').value=p.age_unit;$('doc').value=p.doctor;
    $('frm').style.display='block';
    var ex=$('ex');ex.innerHTML='';ex.style.display='none';
    if(j.existing&&j.existing.length){
      ex.style.display='block';ex.innerHTML='<b>يوجد مريض بنفس الاسم:</b> ';
      var sel=document.createElement('select');sel.style.width='auto';
      sel.innerHTML='<option value="">إنشاء مريض جديد</option>'+j.existing.map(function(e){return '<option value="'+e.id+'">استعمل: '+e.name+(e.age?' ('+e.age+')':'')+'</option>'}).join('');
      sel.onchange=function(){EXID=sel.value||null;};ex.appendChild(sel);}
    tests(j.tid).then(function(){render(j.params||[],j.unmatched||[]);});
  }).catch(function(){st('تعذّر الاتصال بالبرنامج.','err');});
}
$('tsel').onchange=function(){
  if(!this.value){render([],[]);return;}
  fetch('/ai/api/import-match',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({tid:this.value,pairs:PAIRS})})
  .then(function(r){return r.json()}).then(function(j){if(j.ok)render(j.params,j.unmatched);else st2(j.error,'err');});
};
function save(doPrint){
  var vals={};document.querySelectorAll('#prm [data-pid]').forEach(function(e){if(e.value.trim())vals[e.dataset.pid]=e.value.trim();});
  var body={name_ar:$('nar').value.trim(),name_en:$('nen').value.trim(),gender:$('sex').value,age:$('age').value.trim(),age_unit:$('au').value,
    doctor:$('doc').value.trim(),tid:$('tsel').value,values:vals,free:$('free').checked,existing_patient_id:EXID};
  if(!body.name_ar&&!body.name_en){st2('اكتب اسم المريض.','err');return;}
  if(!body.tid){st2('اختر التحليل.','err');return;}
  st2('جاري الحفظ…');$('b1').disabled=$('b2').disabled=true;
  fetch('/ai/api/import-create',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  .then(function(r){return r.json()}).then(function(j){
    $('b1').disabled=$('b2').disabled=false;
    if(!j.ok){st2(j.error||'تعذّر الحفظ','err');return;}
    st2('تم الحفظ. المريض صار بالـLIS وبسجل المرضى.','ok');
    window.location.href=(doPrint&&j.print_url)?j.print_url:j.results_url;
  }).catch(function(){$('b1').disabled=$('b2').disabled=false;st2('تعذّر الاتصال بالبرنامج.','err');});
}
$('b1').onclick=function(){save(false)};$('b2').onclick=function(){save(true)};
})();
</script></body></html>"""

    app.register_blueprint(bp)
    # ربط «سجل المرضى السحابي» (ledger_sync.py): صفحة /ledger + مزامنة تلقائية. اختياري: أي خطأ لا يوقف البرنامج.
    try:
        import ledger_sync
        ledger_sync.install(app, dict(delete_visit=_delete_visit_cascade, next_reg=next_registration_number, doctor=find_or_create_doctor, center=find_or_create_referral_center, price=get_test_price, sample_no=resolve_visit_sample_no, ensure_partner=_ensure_partner_labs, unique_code=unique_test_code, portal_collect=_portal_collect, save_results=save_order_test_results, post_save=_post_save_background, upload_dir=UPLOAD_DIR))
        try:   # v120: client_config
            import lis_client_config
            lis_client_config.install(app, dict(get_db=get_db, get_setting=get_setting, set_setting=set_setting, login_required=login_required, log_action=log_action))
        except Exception as _e120:
            print('lis_client_config not loaded:', _e120)
        try:   # v106: lis_wipe
            import lis_wipe
            lis_wipe.install(dict(delete_visit=_delete_visit_cascade, log_action=log_action))
        except Exception as _e106:
            print('lis_wipe not loaded:', _e106)
        try:   # v112: استيراد الأسماء من Excel/CSV بعد المسح (اختياري) + شريط الاختيار (استيراد / ابدأ فارغاً)
            import lis_names
            lis_names.install(app, dict(check_pin=_check_delete_password, log_action=log_action, get_db=get_db,
                                        login_required=login_required, set_setting=set_setting, get_setting=get_setting))
        except Exception as _e112:
            print('lis_names not loaded:', _e112)
    except Exception as _le:
        print("ledger_sync not loaded:", _le)
    try:  # v295: قوائم التحاليل
        import lis_groups
        lis_groups.install(app, dict(get_db=get_db, get_setting=get_setting, set_setting=set_setting, login_required=login_required))
    except Exception as _eg:
        print('lis_groups not loaded:', _eg)
    # كتالوج التحاليل الجاهز: يُثبَّت تلقائياً مرة واحدة لكل جهاز (يضيف الناقص فقط؛ الأسعار 0 ويحددها العميل)
    try:
        import lab_catalog
        lab_catalog.auto_install(get_db, lambda _db: (sync_test_sections(_db), _db.commit()))
    except Exception as _ce:
        print("catalog auto-install not loaded:", _ce)

    _PAGE = r'''<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>مساعد المختبر</title><style>
*{box-sizing:border-box}body{margin:0;font-family:Tahoma,"Segoe UI",sans-serif;background:#f4f8f7;color:#16302b;display:flex;flex-direction:column;height:100vh}
header{background:linear-gradient(135deg,#0f766e,#14b8a6);color:#fff;padding:12px 14px;display:flex;align-items:center;gap:8px}
header h1{font-size:16px;margin:0;flex:1}header button,header a{background:rgba(255,255,255,.2);color:#fff;border:0;border-radius:8px;padding:5px 10px;cursor:pointer;font-size:12px;text-decoration:none}
.note{font-size:11px;color:#55706a;padding:6px 14px;background:#e7f3f1}
.acts{display:flex;flex-wrap:wrap;gap:6px;padding:10px 12px;background:#fff;border-bottom:1px solid #dbe8e5}
.acts button{border:1px solid #0f766e;color:#0f766e;background:#f0fbf9;border-radius:16px;padding:5px 11px;font-size:12px;cursor:pointer}
.acts button:hover{background:#0f766e;color:#fff}
#log{flex:1;overflow:auto;padding:12px;display:flex;flex-direction:column;gap:10px}
.m{max-width:94%;padding:9px 12px;border-radius:12px;line-height:1.75;font-size:13.5px;white-space:pre-wrap;word-wrap:break-word}
.u{background:#0f766e;color:#fff;align-self:flex-start;border-bottom-right-radius:3px}
.a{background:#fff;border:1px solid #d6e6e2;align-self:flex-end;border-bottom-left-radius:3px}
.e{background:#fff4f4;border:1px solid #f1b8b8;color:#8a1f1f;align-self:flex-end}
.a b{color:#0b5a53}.a li{margin:2px 0}
form{display:flex;gap:8px;padding:10px;background:#fff;border-top:1px solid #dbe8e5}
textarea{flex:1;resize:none;border:1px solid #bcd3ce;border-radius:10px;padding:8px;font-family:inherit;font-size:13.5px;height:44px}
form button{background:#0f766e;color:#fff;border:0;border-radius:10px;padding:0 18px;cursor:pointer;font-size:14px}
form button:disabled{opacity:.5}.foot{font-size:10.5px;color:#7a908b;text-align:center;padding:0 8px 6px;background:#fff}
</style></head><body>
<header><a id="bk" href="/" onclick="if(history.length>1){history.back();return false}" style="display:none">&#8617; رجوع</a><h1>🧠 مساعد المختبر</h1><button id="clr">محادثة جديدة</button><a href="/ai/settings" target="_blank">إعدادات</a><button id="cls" style="display:none">✕</button></header>
<div class="note" id="ctx">الأسئلة العامة متاحة. افتح صفحة نتائج زيارة ليشتغل التحليل على نتائجها.</div>
<div class="acts" id="acts"></div><div id="log"></div>
<form id="f"><textarea id="q" placeholder="اكتب سؤالك عن النتائج…"></textarea><button id="go">إرسال</button></form>
<div class="foot">يُرسَل للذكاء الصناعي: العمر والجنس والنتائج فقط (بدون الاسم أو الهاتف). تفسير مساعد وليس تشخيصاً.</div>
<script>
var Q=new URLSearchParams(location.search),VID=Q.get("visit_id")||"",OT=Q.get("ot_id")||"",hist=[],busy=false;
var A=[["assess","تقييم الحالة"],["interpret","تفسير النتائج"],["compare","مقارنة السابق"],["abnormal","غير الطبيعية"],["extra","فحوصات إضافية"],["comment","كتابة تعليق"],["summary","ملخص المريض"],["test","تحليل الفحص"],["report","تقرير شامل"]];
var log=document.getElementById("log"),q=document.getElementById("q"),go=document.getElementById("go");
if(Q.get("embed")){var c=document.getElementById("cls");c.style.display="inline-block";c.onclick=function(){parent.postMessage("lis-ai-close","*")}}
if(VID){document.getElementById("ctx").textContent="الزيارة مرتبطة: التحليل يعتمد على نتائج هذه الزيارة ومقارنتها بالسابق."}
var acts=document.getElementById("acts");
A.forEach(function(x){var b=document.createElement("button");b.textContent=x[1];b.onclick=function(){send("",x[0],x[1])};acts.appendChild(b)});
function esc(s){return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")}
function md(s){s=esc(s).replace(/\*\*(.+?)\*\*/g,"<b>$1</b>").replace(/^\s*[-*•]\s+(.+)$/gm,"• $1");return s}
function add(cls,t,html){var d=document.createElement("div");d.className="m "+cls;if(html)d.innerHTML=t;else d.textContent=t;log.appendChild(d);log.scrollTop=log.scrollHeight;return d}
function send(text,action,label){if(busy)return;text=(text||"").trim();if(!text&&!action)return;
 busy=true;go.disabled=true;add("u",label||text);var w=add("a","جاري التفكير والتحليل…");
 fetch("/ai/api/chat",{method:"POST",signal:(window.AbortSignal&&AbortSignal.timeout?AbortSignal.timeout(20000):undefined),headers:{"Content-Type":"application/json"},body:JSON.stringify({message:text,action:action||"",visit_id:VID,order_test_id:OT,history:hist})})
 .then(function(r){return r.json()}).then(function(j){
  if(!j.ok){fin(w,j.error==="NO_KEY"?"ما مفعّل الذكاء بعد. افتح «إعدادات» وأدخل مفتاح Gemini المجاني (مرة وحدة).":(j.error||"خطأ"),true);return}
  poll(j.job,w,text||label,0)}).catch(function(){fin(w,"تعذّر الاتصال بالبرنامج أو تأخّر. أعد المحاولة.",true)})}
function poll(id,w,u,n){if(n>140){fin(w,"تأخّر الرد. أعد المحاولة.",true);return}
 fetch("/ai/api/job/"+id).then(function(r){return r.json()}).then(function(j){
  if(!j.done){setTimeout(function(){poll(id,w,u,n+1)},1000);return}
  if(j.ok){hist.push({role:"user",content:u});hist.push({role:"assistant",content:j.text});fin(w,md(j.text),false,true)}else fin(w,j.error,true)})
 .catch(function(){setTimeout(function(){poll(id,w,u,n+1)},1500)})}
function fin(w,t,err,html){w.className="m "+(err?"e":"a");if(html)w.innerHTML=t;else w.textContent=t;busy=false;go.disabled=false;log.scrollTop=log.scrollHeight}
document.getElementById("f").onsubmit=function(e){e.preventDefault();var t=q.value;q.value="";send(t)};
q.onkeydown=function(e){if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();document.getElementById("f").onsubmit(e)}};
if(!Q.get("embed")){document.getElementById("bk").style.display=""}document.getElementById("clr").onclick=function(){hist=[];log.innerHTML=""};
if(Q.get("auto")){var AU=Q.get("auto");for(var i=0;i<A.length;i++)if(A[i][0]==AU){(function(x){setTimeout(function(){send("",x[0],x[1])},300)})(A[i])}}
</script></body></html>'''

    _SET_PAGE = r'''<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>إعدادات الذكاء الصناعي</title>
<style>body{font-family:Tahoma,sans-serif;background:#f4f8f7;margin:0;padding:24px;color:#16302b}.c{max-width:560px;margin:auto;background:#fff;border-radius:14px;padding:22px;box-shadow:0 4px 18px rgba(0,0,0,.08)}
h2{margin-top:0;color:#0f766e}label{display:block;margin:14px 0 5px;font-weight:700;font-size:13px}input,select{width:100%;padding:9px;border:1px solid #bcd3ce;border-radius:8px;font-size:14px}
button{margin-top:16px;padding:10px 18px;border:0;border-radius:9px;background:#0f766e;color:#fff;cursor:pointer;font-size:14px;margin-left:8px}button.s{background:#e7f3f1;color:#0f766e}
.h{font-size:12px;color:#55706a;line-height:1.8;background:#f0fbf9;padding:10px;border-radius:8px;margin-top:12px}#r{margin-top:12px;font-size:13px}</style></head><body><div class="c">
<a href="/" onclick="if(window.opener){window.close();return false}if(history.length>1){history.back();return false}" style="display:inline-block;margin-bottom:12px;padding:7px 14px;border-radius:9px;background:#e7f3f1;color:#0f766e;text-decoration:none;font-size:14px">&#8617; رجوع للبرنامج</a>
<h2>🧠 إعدادات مساعد الذكاء الصناعي</h2>
<label><input type="checkbox" id="en" style="width:auto"> تفعيل المساعد (إظهار زر AI)</label>
<label>المزوّد</label><select id="pv"><option value="anthropic">Claude (مدفوع حسب الاستخدام — الأدق)</option><option value="gemini">Google Gemini (مجاني)</option><option value="groq">Groq (مجاني)</option></select>
<label>مفتاح API <span id="hk" style="font-weight:400;color:#0f766e"></span></label><input id="key" type="password" placeholder="الصق المفتاح هنا (يُحفظ مرة وحدة)" autocomplete="off">
<label>الموديل (اتركه فارغاً ليختار البرنامج تلقائياً)</label><input id="md" placeholder="auto">
<div class="h" style="margin-top:18px"><b>📷 قراءة القيم من الصور (مزوّد مستقل)</b><br>لو مزوّد الدردشة ما يقرأ الصور (مثل Groq)، حط هنا مفتاح Gemini المجاني: الدردشة تبقى على مزوّدك والصور تُقرأ تلقائياً بهذا المزوّد بدون ما تغيّر شي. فاضي = نفس المزوّد أعلاه.</div>
<label>مزوّد قراءة الصور</label><select id="vpv"><option value="gemini">Google Gemini (مجاني)</option><option value="anthropic">Claude</option><option value="groq">Groq</option></select>
<label>مفتاح قراءة الصور <span id="vhk" style="font-weight:400;color:#0f766e"></span></label><input id="vkey" type="password" placeholder="مفتاح Gemini (يُحفظ مرة وحدة)" autocomplete="off">
<label>موديل قراءة الصور (اختياري)</label><input id="vmd" placeholder="auto">
<div><button id="sv">حفظ</button><button class="s" id="ts">اختبار الاتصال</button><button class="s" id="ex" title="ملف ai_defaults.json يُضاف لملف التحديث فيصل إعداداتك للعميل">📦 تصدير للتحديثات</button></div><div id="r"></div>
<div class="h">للحصول على مفتاح Gemini مجاني: ادخل aistudio.google.com/app/apikey بحساب Google → Create API key. المفتاح المجاني بدون بطاقة، وله حد للطلبات بالدقيقة واليوم.<br>
الخدمة تحتاج إنترنت. الحدّ المجاني قد يسمح لجوجل باستخدام المدخلات لتحسين نماذجها، لذلك البرنامج يرسل النتائج فقط بدون اسم المريض أو هاتفه.</div></div>
<script>var $=function(i){return document.getElementById(i)};$("en").checked="__EN__"==="1";$("pv").value="__PROV__";$("md").value="__MODEL__";$("hk").textContent="__HASKEY__"==="1"?"(مفتاح محفوظ ✓)":"";$("vpv").value="__VPROV__";$("vmd").value="__VMODEL__";$("vhk").textContent="__VHASKEY__"==="1"?"(مفتاح محفوظ ✓)":"";
function save(cb){fetch("/ai/api/save-settings",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({enabled:$("en").checked,provider:$("pv").value,key:$("key").value,model:$("md").value,vision_provider:$("vpv").value,vision_key:$("vkey").value,vision_model:$("vmd").value})}).then(function(r){return r.json()}).then(function(j){if(j.ok){if($("key").value)$("hk").textContent="(مفتاح محفوظ ✓)";if($("vkey").value)$("vhk").textContent="(مفتاح محفوظ ✓)";$("key").value="";$("vkey").value="";cb&&cb()}else $("r").textContent=j.error})}
$("sv").onclick=function(){save(function(){$("r").textContent="تم الحفظ ✓"})};
$("ex").onclick=function(){save(function(){location.href="/ai/api/export-defaults"})};
$("ts").onclick=function(){$("r").textContent="جاري الاختبار…";save(function(){var ac=new AbortController();var tm=setTimeout(function(){ac.abort()},70000);fetch("/ai/api/test",{method:"POST",signal:ac.signal}).then(function(r){return r.json()}).then(function(j){clearTimeout(tm);$("r").textContent=j.ok?"الاتصال شغّال ✓":j.error}).catch(function(e){clearTimeout(tm);$("r").textContent="فشل الاختبار: "+(e&&e.name==="AbortError"?"انتهت المهلة (70 ثانية) — الاتصال بخدمة Google محجوب أو بطيء":(e&&e.message||e))})})};</script></body></html>'''
