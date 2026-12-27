# -*- coding: utf-8 -*-
"""ledger_sync.py — ربط برنامج المختبر (LIS) بـ «سجل المرضى السحابي» (Cloudflare).

يدفع الزيارات (اسم المريض، التحاليل، المبلغ المدفوع، الطبيب/المختبر المرسل) إلى السحابة كل دقيقتين تلقائياً،
فتظهر بالموبايل والحاسبة. بيانات المرضى والحسابات فقط (لا نتائج ولا صور).
- الإعدادات: صفحة /ledger  (الرابط + مفتاح الربط LIS_KEY).
- لا يغيّر أي شيء بقاعدة المختبر (قراءة فقط) عدا مفاتيح إعداداته بجدول settings.
- الفشل (بدون إنترنت/خطأ) لا يوقف البرنامج: يعيد المحاولة بالدورة التالية.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) LIS-Ledger/1.0"
INTERVAL = 30   # v156: كانت 120 ثانية (كل نتيجة من السجل تنتظر حتى دقيقتين قبل أن يلتقطها الـLIS)
_lock = threading.Lock()
_started = {"v": False}
_st = {"syncing": False, "ok_t": 0.0, "err": "", "try_t": 0.0, "incoming": 0}
_H = {}   # دوال البرنامج (رقم التسجيل، الأطباء، السعر...) تُمرَّر من app.py عند التثبيت


# ------------------------------------------------------------------ settings helpers
def _db():
    from database import get_db
    return get_db()


def _get(db, k, d=""):
    r = db.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
    return r["value"] if r and r["value"] is not None else d


def _set(db, k, v):
    if db.execute("SELECT 1 FROM settings WHERE key=?", (k,)).fetchone():
        db.execute("UPDATE settings SET value=? WHERE key=?", (v, k))
    else:
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (k, v))


def cfg(db):
    try:
        back = max(1, min(60, int(_get(db, "ledger_days_back", "3") or 3)))
    except ValueError:
        back = 3
    return {
        "url": (_get(db, "ledger_url") or "").strip().rstrip("/"),
        "key": re.sub(r"[^\x21-\x7e]|[\"']", "", _get(db, "ledger_key") or ""),
        "enabled": _get(db, "ledger_enabled", "0") == "1",
        "back": back,
    }


def _redact(t):
    t = str(t or "")
    return re.sub(r"[A-Za-z0-9_\-]{24,}", "***", t)[:240]


# ------------------------------------------------------------------ data collection
_AGE_UNIT = {"years": "سنة", "year": "سنة", "y": "سنة", "months": "شهر", "month": "شهر", "m": "شهر",
             "days": "يوم", "day": "يوم", "d": "يوم", "سنة": "سنة", "شهر": "شهر", "يوم": "يوم"}


def _gender(g):
    g = (g or "").strip().lower()
    if g in ("m", "male", "ذكر"):
        return "ذكر"
    if g in ("f", "female", "أنثى", "انثى"):
        return "أنثى"
    return ""


_cols_ok = {"v": False}


def _ensure_cols(db):
    if _cols_ok["v"]:
        return
    try:
        db.execute("SELECT expenses_note FROM visits LIMIT 1")
    except Exception:
        try:
            db.execute("ALTER TABLE visits ADD COLUMN expenses_note TEXT")
            db.commit()
        except Exception:
            pass
    _cols_ok["v"] = True


def _num(x):
    try:
        f = float(str(x if x is not None else "").replace(",", "").strip() or 0)
    except ValueError:
        return ""
    if f == 0:
        return ""
    return str(int(f)) if f == int(f) else str(f)


def _sent_str(db, vid):
    """التحاليل المرسلة لمختبر آخر (LIS) بصيغة نص السجل: «t1, t2 — المختبر ؛ t3 — مختبر2»."""
    try:
        rows = db.execute(
            "SELECT td.name AS n, ot.forwarded_lab_name AS lab FROM orders o JOIN order_tests ot ON ot.order_id=o.id "
            "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE o.visit_id=? AND TRIM(COALESCE(ot.forwarded_lab_name,''))<>'' "
            "AND COALESCE(ot.status,'') NOT IN ('Cancelled','Canceled','Rejected') ORDER BY ot.id", (vid,)).fetchall()
    except Exception:
        return ""
    by = {}
    for r in rows:
        by.setdefault(r["lab"].strip(), []).append(r["n"])
    return " ؛ ".join("%s — %s" % (", ".join(v), k) for k, v in by.items())


def _parse_sent(txt):
    """«t1, t2 — Lab ؛ t3» → [(test, lab)]"""
    out = []
    for seg in re.split(r"[؛;\n]+", txt or ""):
        seg = seg.strip()
        if not seg:
            continue
        lab = ""
        for sep in (" — ", " - ", " – "):
            if sep in seg:
                seg, lab = seg.rsplit(sep, 1)
                break
        for t in _split_tests(seg):
            out.append((t, lab.strip()))
    return out


def _apply_sent(db, vid, idx, C_sent, base_sent):
    """يضبط «مرسل لمختبر آخر» على تحاليل الزيارة حسب نص السجل. ما يرجّع إلا عدد التحاليل المتأثرة."""
    try:
        if _H.get("ensure_partner"):
            _H["ensure_partner"](db)       # ينشئ أعمدة forwarded_* إذا ما موجودة
    except Exception:
        pass
    want = {}
    for t, lab in _parse_sent(C_sent):
        tid = _match_test(idx, t)
        if tid:
            want[tid] = lab or "مختبر آخر"
    had = set()
    for t, _lab in _parse_sent(base_sent):
        tid = _match_test(idx, t)
        if tid:
            had.add(tid)
    n = 0
    for r in db.execute("SELECT ot.id, ot.test_definition_id tid, ot.status FROM order_tests ot JOIN orders o ON o.id=ot.order_id WHERE o.visit_id=?", (vid,)).fetchall():
        if (r["status"] or "") in ("Cancelled", "Canceled", "Rejected"):
            continue
        tid = r["tid"]
        try:
            if tid in want:
                lab = want[tid]
                pl = db.execute("SELECT pp.cost FROM partner_labs pl JOIN partner_lab_prices pp ON pp.lab_id=pl.id WHERE pl.name=? AND pp.test_definition_id=?", (lab, tid)).fetchone()
                db.execute("UPDATE order_tests SET forwarded_lab_name=?, forwarded_cost=? WHERE id=?", (lab, float(pl["cost"] or 0) if pl else 0, r["id"]))
                n += 1
            elif tid in had:
                db.execute("UPDATE order_tests SET forwarded_lab_name=NULL, forwarded_cost=0 WHERE id=?", (r["id"],))
                n += 1
        except Exception:
            pass
    return n


def _orig_tests(db, vid, lis_tests):
    """زيارة مستوردة من السجل: نحافظ على أسماء التحاليل كما كتبها العميل بالسجل (ما لم تتغير قائمة التحاليل بالـLIS)."""
    try:
        raw = _get(db, "ledger_orig_v%d" % vid)
        if raw:
            o = json.loads(raw)
            if len(lis_tests) == int(o.get("n", -1)):
                return o["tests"]
    except Exception:
        pass
    return ", ".join(lis_tests)


# ------------------------------------------------------------------ طبيب فاحص لكل تحليل (v99)
def _has_exam_col(db):
    try:
        return any(r[1] == "examining_doctor" for r in db.execute("PRAGMA table_info(order_tests)").fetchall())
    except Exception:
        return False


def _keys_by_tid(db):
    """{test_definition_id: [أسماء/اختصارات يعرفها السجل]} — حتى يطابق السجل تحليله مهما كتبه."""
    keys = {}
    try:
        for r in db.execute("SELECT id, name, short_name, code FROM test_definitions").fetchall():
            ks = [x for x in (r["name"], r["short_name"], r["code"]) if x]
            keys[r["id"]] = list(dict.fromkeys(ks))
        idx = {}
        for tid, ks in keys.items():
            for k in ks:
                idx.setdefault(_nt(k), tid)
        for a, target in _EXTRA_ALIAS.items():
            tid = idx.get(_nt(target))
            if tid and a not in keys[tid]:
                keys[tid].append(a)
    except Exception:
        pass
    return {t: ks[:8] for t, ks in keys.items()}


def _exam_by_tid(db, vid):
    """{tid: الطبيب الفاحص الفعلي} للتحاليل المؤهلة (is_examining_test=1) غير الملغاة."""
    out = {}
    try:
        v = db.execute("SELECT examining_doctor FROM visits WHERE id=?", (vid,)).fetchone()
        default = ((v["examining_doctor"] if v else "") or "").strip()
        sel = "COALESCE(ot.examining_doctor,'')" if _has_exam_col(db) else "''"
        for r in db.execute(
                "SELECT ot.test_definition_id AS tid, " + sel + " AS ed FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE o.visit_id=? AND COALESCE(td.is_examining_test,0)=1 "
                "AND COALESCE(ot.status,'') NOT IN ('Cancelled','Canceled','Rejected') AND (ot.fee_waived IS NULL OR ot.fee_waived=0)", (vid,)).fetchall():
            doc = ((r["ed"] or "").strip() or default)
            if doc:
                out[r["tid"]] = doc
    except Exception:
        pass
    return out


def _td_payload(db, vid, keys):
    out = {}
    for tid, doc in _exam_by_tid(db, vid).items():
        for k in keys.get(tid, []):
            out[k] = doc
    return out


def _td_to_tids(td, idx):
    """{نص تحليل: طبيب} → {str(tid): طبيب}"""
    out = {}
    for k, doc in (td or {}).items():
        tid = _match_test(idx, k) if k else None
        if tid and doc:
            out[str(tid)] = str(doc).strip()
    return out


def _set_test_doctors(db, vid, want, default):
    """يطبّق {str(tid): طبيب} على تحاليل الزيارة المؤهلة. يساوي الافتراضي أو غير موجود = NULL (يتبع طبيب الزيارة)."""
    if not _has_exam_col(db):
        return
    default = (default or "").strip()
    for r in db.execute("SELECT ot.id, ot.test_definition_id AS tid FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                        "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE o.visit_id=? AND COALESCE(td.is_examining_test,0)=1", (vid,)).fetchall():
        d = (want.get(str(r["tid"])) or "").strip()
        db.execute("UPDATE order_tests SET examining_doctor=? WHERE id=?", (d if d and d != default else None, r["id"]))
    try:
        from database import recompute_examining_doctor_fee
        recompute_examining_doctor_fee(db, vid)
    except Exception:
        pass


def _results_payload(db, vid):
    """v116: قيم النتائج المكتملة لزيارة (لتظهر بسجل المرضى كاملة دون إعادة كتابتها).
    يرجع (results[{t,v}], note, done). t = اسم الباراميتر؛ وللتحليل ذي نتيجة واحدة نضيف أيضاً باسم التحليل."""
    out, notes, any_done = [], [], False
    try:
        ots = db.execute(
            "SELECT ot.id, ot.status, td.name AS tname FROM orders o JOIN order_tests ot ON ot.order_id=o.id "
            "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE o.visit_id=? "
            "AND COALESCE(ot.status,'') IN ('Completed','Verified') ORDER BY ot.id", (vid,)).fetchall()
    except Exception:
        return [], "", False
    for ot in ots:
        try:
            rs = db.execute(
                "SELECT tp.name AS pname, r.value_numeric AS vn, r.value_text AS vt FROM results r "
                "JOIN test_parameters tp ON tp.id=r.test_parameter_id WHERE r.order_test_id=? ORDER BY tp.id", (ot["id"],)).fetchall()
        except Exception:
            continue
        vals = []
        for r in rs:
            v = (r["vt"] or "").strip() if r["vt"] not in (None, "") else ("" if r["vn"] is None else str(r["vn"]).rstrip("0").rstrip(".") if "." in str(r["vn"]) else str(r["vn"]))
            if v != "":
                vals.append((r["pname"], v))
        if not vals:
            continue
        any_done = True
        for n, v in vals:
            out.append({"t": n, "v": v})
        if len(vals) == 1 and vals[0][0] != ot["tname"]:
            out.append({"t": ot["tname"], "v": vals[0][1]})
        try:
            nt = db.execute("SELECT comment FROM lis_result_notes WHERE order_test_id=?", (ot["id"],)).fetchone()
            if nt and (nt["comment"] or "").strip():
                notes.append(nt["comment"].strip())
        except Exception:
            pass
    return out, "\n".join(notes), any_done


def collect_day(db, day):
    """صفوف يوم واحد بصيغة السجل السحابي."""
    _ensure_cols(db)
    vs = db.execute(
        "SELECT v.id, v.registration_number, v.sample_no, v.created_at, v.status, v.referral_center_id, v.doctor_id, "
        "v.examining_doctor, v.expenses, v.expenses_note, "
        "p.full_name, p.gender, p.age, p.age_unit, "
        "(SELECT name FROM referral_centers rc WHERE rc.id=v.referral_center_id) AS center, "
        "(SELECT full_name FROM doctors d WHERE d.id=v.doctor_id) AS doctor, "
        "(SELECT COALESCE(SUM(i.paid_amount),0) FROM invoices i WHERE i.visit_id=v.id) AS paid, "
        "(SELECT COALESCE(SUM(i.total_amount-COALESCE(i.discount_amount,0)),0) FROM invoices i WHERE i.visit_id=v.id) AS net "
        "FROM visits v JOIN patients p ON p.id=v.patient_id "
        "WHERE substr(v.created_at,1,10)=? AND COALESCE(v.status,'') NOT IN ('Cancelled','Canceled') "
        "ORDER BY v.id", (day,)).fetchall()
    rows = []
    _kb = _keys_by_tid(db)
    for v in vs:
        tests = [r["name"] for r in db.execute(
            "SELECT td.name FROM orders o JOIN order_tests ot ON ot.order_id=o.id "
            "JOIN test_definitions td ON td.id=ot.test_definition_id "
            "WHERE o.visit_id=? AND COALESCE(ot.status,'') NOT IN ('Cancelled','Canceled','Rejected') "
            "AND COALESCE(ot.hidden_from_log,0)=0 ORDER BY ot.id", (v["id"],)).fetchall() if r["name"]]
        center = (v["center"] or "").strip()
        is_lab = bool(center) and center.lower() not in ("walk-in", "walkin")
        ref = center if is_lab else (v["doctor"] or "").strip()
        # مختبر محيل (يحاسَب بالآجل): نرسل صافي الفاتورة ليظهر بحساب المختبر؛ غيره: المدفوع فعلاً
        paid = float((v["net"] if is_lab else v["paid"]) or 0)
        net_total = float(v["net"] or 0)
        rows.append({
            "lisId": "v%d" % v["id"],
            "lisReg": str(v["registration_number"] or ""),
            "sampleNo": str(v["sample_no"] or ""),
            "name": (v["full_name"] or "").strip(),
            "gender": _gender(v["gender"]),
            "age": "" if v["age"] is None else str(v["age"]),
            "ageUnit": _AGE_UNIT.get(str(v["age_unit"] or "").strip().lower(), "سنة"),
            "refDoctor": ref,
            "priceType": "lab" if is_lab else "patient",
            "paid": int(paid) if paid == int(paid) else paid,
            "total": int(net_total) if net_total == int(net_total) else net_total,
            "tests": _orig_tests(db, v["id"], tests),
            "labDoctor": (v["examining_doctor"] or "").strip(),
            "expenses": _num(v["expenses"]),
            "expNote": (v["expenses_note"] or "").strip(),
            "sentTests": _sent_str(db, v["id"]),
            "testDoctors": _td_payload(db, v["id"], _kb),
            **dict(zip(("results", "resultNote", "resDone"), _results_payload(db, v["id"]))),
            "resApplied": _num(_get(db, "ledger_resapplied_v%d" % v["id"], "0")) or 0,
        })
    return rows


# ------------------------------------------------------------------ transport
def _request(url, key, body, timeout=30):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hdr = {"x-lis-key": key, "User-Agent": _UA, "Accept": "application/json"}
    if data is not None:
        hdr["Content-Type"] = "application/json"
    method = "POST" if data is not None else "GET"
    err = ""
    try:
        req = urllib.request.Request(url, data=data, headers=hdr, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.getcode(), json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            j = {}
        return e.code, j
    except Exception as e:  # SSL/DNS/timeout → جرّب curl
        err = "%s: %s" % (type(e).__name__, _redact(e))
    exe = shutil.which("curl") or shutil.which("curl.exe")
    if exe:
        tf = None
        try:
            cmd = [exe, "-sS", "-m", str(timeout), "-X", method, "-w", "\n__HTTP__%{http_code}", "-A", _UA]
            for k, v in hdr.items():
                cmd += ["-H", "%s: %s" % (k, v)]
            if data is not None:
                tf = tempfile.NamedTemporaryFile(delete=False, suffix=".json")
                tf.write(data)
                tf.close()
                cmd += ["--data-binary", "@" + tf.name]
            cmd.append(url)
            p = subprocess.run(cmd, capture_output=True, timeout=timeout + 10,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            out = p.stdout.decode("utf-8", "replace")
            if "\n__HTTP__" in out:
                body_s, code = out.rsplit("\n__HTTP__", 1)
                if int(code or 0):
                    try:
                        return int(code), json.loads(body_s)
                    except Exception:
                        return int(code), {}
            err += " | curl: " + _redact(p.stderr.decode("utf-8", "replace"))
        except Exception as e:
            err += " | curl: " + _redact(e)
        finally:
            if tf:
                try:
                    os.unlink(tf.name)
                except Exception:
                    pass
    raise ConnectionError(err or "no connection")


def _explain(code, j):
    m = (j or {}).get("message") or (j or {}).get("error") or ""
    if code == 401:
        return "مفتاح الربط غير صحيح (يجب أن يطابق LIS_KEY بالسحابة)."
    if code == 500 and (j or {}).get("code") == "no_lis_key":
        return "السحابة ما عندها LIS_KEY — نفّذ: npx wrangler secret put LIS_KEY"
    if code in (404, 405):
        return ("الرابط يشير لـWorker قديم أو غير Worker السجل (ما يملك مسارات /api/lis). استعمل رابط السجل نفسه "
                "(الذي يفتح السجل بالمتصفح) ثم انشر worker.js الجديد بـ npx wrangler deploy.")
    return "رفضت السحابة الطلب (HTTP %s) %s" % (code, _redact(m))


def test_connection(db):
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"]:
        return False, "أدخل رابط السحابة (https://…) ومفتاح الربط أولاً."
    try:
        code, j = _request(c["url"] + "/api/lis/ping", c["key"], None, 20)
    except Exception as e:
        return False, "تعذّر الاتصال بالسحابة: " + _redact(e)
    if code == 200 and j.get("ok"):
        return True, "الاتصال بالسحابة شغّال ✓"
    return False, _explain(code, j)


# ------------------------------------------------------------------ sync
def sync(db, days=None, force=False):
    _st["syncing"], _st["try_t"] = True, time.time()
    try:
        r = _sync(db, days, force)
    finally:
        _st["syncing"] = False
    if r[0]:
        _st["ok_t"], _st["err"] = time.time(), ""
    else:
        _st["err"] = r[1]
    return r


def _letterhead_payload(db):
    """v123: ترويسة أسماء الأطباء كما تُطبع بتقارير الـLIS (نفس الأطباء بنفس الترتيب اليدوي + إعدادات الخط وموضع الشعار) لتُطبع بسجل المرضى بنفس الشكل."""
    try:
        from database import get_letterhead_doctors, get_setting
        docs = []
        for d in get_letterhead_doctors(db):
            def f(k):
                try:
                    return d[k]
                except Exception:
                    return None
            fs = f("font_size")
            docs.append({"title": (f("title") or "الدكتور"), "name": (f("name") or ""),
                         "degree_ar": (f("degree_ar") or ""), "degree_en": (f("degree_en") or ""),
                         "font_size": int(fs) if str(fs or "").isdigit() else 0})
        if not docs:
            return None
        try:
            fsz = int(float(get_setting(db, "letterhead_font_size", "14") or 14))
        except Exception:
            fsz = 14
        return {"doctors": docs[:12], "fs": fsz,
                "fam": str(get_setting(db, "letterhead_font_family", "Segoe UI, Tahoma, Arial, sans-serif") or ""),
                "logoPos": str(get_setting(db, "logo_position", "right") or "right")}
    except Exception:
        return None


_APP = {"app": None}
_AGE_D = {"hours": 1 / 24.0, "days": 1, "weeks": 7, "months": 30, "years": 365}


def _age_days(v, u):
    try:
        return float(v) * _AGE_D.get(str(u or "Years").strip().lower(), 365)
    except Exception:
        return None


def _cbc_design(db):
    """v158: تصميم CBC كما يطبعه الـLIS (الستايل الفعّال + الصفوف بأسمائها ووحداتها + مدى الأعمار/الجنس) ليرسمه سجل المرضى بنفس الشكل."""
    app = _APP.get("app")
    if app is None:
        return None
    try:
        row = db.execute("SELECT id FROM test_definitions WHERE UPPER(COALESCE(code,''))='CBC' ORDER BY id LIMIT 1").fetchone()
        if not row:
            return None
        tid = row["id"]
        plist = db.execute("SELECT * FROM test_parameters WHERE test_definition_id=? ORDER BY sort_order, id", (tid,)).fetchall()
    except Exception:
        try:
            plist = db.execute("SELECT * FROM test_parameters WHERE test_definition_id=? ORDER BY id", (tid,)).fetchall()
        except Exception:
            return None
    groups = [["WBCs", "NE", "Ly", "MO", "EO", "BA", "NE#", "LY#", "MO#", "EO#", "BA#"],
              ["RBC", "HGB", "HCT", "MCV", "MCH", "MCHC", "RDW", "RDW-SD"], ["PLT", "MPV"]]
    try:
        _m = __import__("__main__")
        groups = list(getattr(_m, "CBC_ROW_GROUPS", groups)) or groups
    except Exception:
        pass
    st = {"id": "lab_table", "opts": {}}
    try:
        with app.test_request_context("/"):
            st = app.config["LAB_STYLES"]["report_style"]("cbc")
    except Exception:
        pass
    o = dict(st.get("opts") or {})
    byname = {p["name"]: p for p in plist}

    def label(p):
        try:
            dl = p["display_label"]
        except Exception:
            dl = None
        return (dl or p["name"] or "").strip()

    def tiers(p):
        out = []
        try:
            rs = db.execute("SELECT * FROM reference_ranges WHERE test_parameter_id=?", (p["id"],)).fetchall()
        except Exception:
            return out
        gen = [r for r in rs if not r["patient_id"] and not r["analyzer"]] if rs and "patient_id" in rs[0].keys() else list(rs)
        for r in (gen or rs):
            g = str(r["gender"] or "Both").strip().lower()
            g = "M" if g.startswith("m") else ("F" if g.startswith("f") else "B")
            a = _age_days(r["age_from"] if r["age_from"] is not None else 0, r["age_from_unit"])
            b = _age_days(r["age_to"] if r["age_to"] is not None else 120, r["age_to_unit"])
            out.append({"g": g, "a": a, "b": b, "lo": r["low"], "hi": r["high"], "t": str(r["range_text"] or "")})
        return out[:24]

    rows, used = [], set()
    for gi, grp in enumerate(groups):
        for n in grp:
            p = byname.get(n)
            if not p:
                continue
            used.add(n)
            hl = 0
            try:
                hl = 1 if p["highlight"] else 0
            except Exception:
                pass
            rows.append({"k": p["name"], "n": label(p), "u": str(p["unit"] or ""), "hl": hl, "g": gi, "tr": tiers(p)})
    if o.get("show_all", 1):
        for p in plist:
            if p["name"] in used:
                continue
            rows.append({"k": p["name"], "n": label(p), "u": str(p["unit"] or ""), "hl": 0, "g": 9, "x": 1, "tr": tiers(p)})
    if not rows:
        return None
    keep = ("line", "section", "abn", "font", "range_note", "show_unit", "unit_col", "title_top", "title_text", "hide")
    return {"style": st.get("id") or "lab_table", "o": {k: o[k] for k in keep if k in o}, "rows": rows[:60]}


def _design_payload(db):
    d = {}
    try:
        c = _cbc_design(db)
        if c:
            d["cbc"] = c
    except Exception:
        pass
    return d


def push_lab_costs(db, force=True):
    """v206: كلف المختبرات الشريكة (partner_lab_prices) إلى السحابة → سجل المرضى يقترحها عند «إرسال لمختبر آخر».
    {مختبر: {اسم/اختصار التحليل (مطبَّع): كلفة}} — بأكثر من اسم لكل تحليل حتى يطابقها السجل مهما كتبه المستخدم."""
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"]:
        return False
    try:
        keys = _keys_by_tid(db)
        out = {}
        for r in db.execute("SELECT pl.name AS lab, pp.test_definition_id AS tid, pp.cost FROM partner_lab_prices pp "
                            "JOIN partner_labs pl ON pl.id=pp.lab_id WHERE pl.is_active=1").fetchall():
            d = out.setdefault(r["lab"], {})
            for k in keys.get(r["tid"], []):
                d[re.sub(r"\s+", " ", str(k).strip()).lower()] = float(r["cost"] or 0)
        h = hashlib.sha1(json.dumps(out, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        if not force and h == _get(db, "ledger_labcosts_hash", ""):
            return True
        code, j = _request(c["url"] + "/api/lis/lab-costs", c["key"], {"labCosts": out}, 30)
        if code == 200 and j.get("ok"):
            _set(db, "ledger_labcosts_hash", h)
            db.commit()
            return True
    except Exception:
        pass
    return False


def _push_rates(db, c):
    """أجور الأطباء الفاحصين (لكل طبيب ولكل تحليل) + ترويسة الأطباء إلى السحابة ليحسب السجل نفس الأجور ويطبع نفس الترويسة. فشلها لا يوقف المزامنة."""
    try:
        push_lab_costs(db, force=False)    # v206: كلف المختبرات الشريكة (تُرسَل فقط إذا تغيّرت)
    except Exception:
        pass
    try:
        keys = _keys_by_tid(db)
        rates = {}
        for r in db.execute("SELECT doctor_name, test_definition_id AS tid, rate FROM examining_doctor_rates WHERE rate>0").fetchall():
            d = rates.setdefault(r["doctor_name"], {})
            for k in keys.get(r["tid"], []):
                d[k] = float(r["rate"])
        lh = _letterhead_payload(db)
        ds = _design_payload(db)
        h = hashlib.sha1(json.dumps([rates, lh, ds], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        if h == _get(db, "ledger_rates_hash", ""):
            return
        body = {"docRates": rates}
        if lh:
            body["letterhead"] = lh   # Worker قديم يتجاهل هذا المفتاح؛ المحدَّث يحفظه بـsettings/acct
        if ds:
            body["designs"] = ds      # v161: تصاميم التقارير (CBC) كما بالـLIS
        code, j = _request(c["url"] + "/api/lis/accounts", c["key"], body, 30)
        if code == 200 and j.get("ok"):
            _set(db, "ledger_rates_hash", h)
            db.commit()
    except Exception:
        pass


def push_ai_key(db, c):
    """v223: يدفع مفتاح Gemini المضبوط بالـLIS للسحابة (مرة واحدة، وعند تغيّره فقط) ليشتغل المساعد الذكي بسجل المرضى."""
    try:
        prov = (_get(db, "ai_vision_provider", "") or _get(db, "ai_provider", "") or "gemini").strip().lower()
        k = (_get(db, "ai_vision_key", "") or (_get(db, "ai_api_key", "") if prov == "gemini" else "") or "").strip().strip("\"'").strip()
        if not k or len(k) < 20:
            return
        h = hashlib.sha1(("%s|%s" % (c["url"], k)).encode("utf-8")).hexdigest()
        if h == _get(db, "ledger_aikey_hash", ""):
            return
        code, j = _request(c["url"] + "/api/lis/ai-key", c["key"], {"key": k}, 20)
        if code == 200 and (j or {}).get("ok"):
            _set(db, "ledger_aikey_hash", h)
            db.commit()
    except Exception:
        pass


def _sync(db, days=None, force=False):
    """يدفع آخر N يوم (الافتراضي من الإعداد). يرجع (ok, رسالة, عدد المحدَّث)."""
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"]:
        return False, "الربط غير مضبوط.", 0
    n = max(1, min(400, int(days or c["back"])))
    today = date.today()
    payload, marks = {}, {}
    for i in range(n):
        d = (today - timedelta(days=i)).isoformat()
        rows = collect_day(db, d)
        ids = sorted(r["lisId"] for r in rows)
        prev_ids = []
        try:
            prev_ids = json.loads(_get(db, "ledger_ids_" + d, "[]") or "[]")
        except Exception:
            pass
        removed = [x for x in prev_ids if x not in ids]
        h = hashlib.sha1(json.dumps([rows, removed], ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
        if not force and h == _get(db, "ledger_hash_" + d, ""):
            continue
        payload[d] = {"rows": rows, "removed": removed}
        marks[d] = (h, ids)
    if not payload:
        _push_rates(db, c)
        push_ai_key(db, c)
        return True, "لا تغييرات جديدة.", 0
    keys = list(payload)
    up = rm = 0
    for i in range(0, len(keys), 10):  # دفعات (حد الخادم 40 يوم بالطلب)
        part = {k: payload[k] for k in keys[i:i + 10]}
        try:
            code, j = _request(c["url"] + "/api/lis/push", c["key"], {"days": part}, 45)
        except Exception as e:
            return False, "تعذّر الاتصال بالسحابة: " + _redact(e), up
        if code != 200 or not j.get("ok"):
            return False, _explain(code, j), up
        up += int(j.get("upserted", 0))
        rm += int(j.get("removed", 0))
        for d in part:
            _set(db, "ledger_hash_" + d, marks[d][0])
            _set(db, "ledger_ids_" + d, json.dumps(marks[d][1]))
    _set(db, "ledger_last_ok", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    _set(db, "ledger_last_err", "")
    db.commit()
    _push_rates(db, c)
    push_ai_key(db, c)
    return True, "تم: %s تحديث، %s حذف (%s يوم)." % (up, rm, len(payload)), up


# ------------------------------------------------------------------ دفعات أُدخلت من السجل السحابي (تحتاج اعتماد موظف)
def pending_payments(db):
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"]:
        return False, "الربط غير مضبوط.", []
    try:
        code, j = _request(c["url"] + "/api/lis/pull?days=7", c["key"], None, 25)
    except Exception as e:
        return False, "تعذّر الاتصال بالسحابة: " + _redact(e), []
    if code != 200 or not j.get("ok"):
        return False, _explain(code, j), []
    items = []
    for it in j.get("items", []):
        m = re.fullmatch(r"v(\d+)", str(it.get("lisId", "")))
        if not m or float(it.get("diff") or 0) <= 0:
            continue
        inv = db.execute("SELECT id, total_amount, discount_amount, paid_amount, is_locked FROM invoices WHERE visit_id=? ORDER BY id DESC LIMIT 1", (int(m.group(1)),)).fetchone()
        if not inv:
            continue
        it["visit_id"] = int(m.group(1))
        it["invoice_paid"] = float(inv["paid_amount"] or 0)
        it["locked"] = bool(inv["is_locked"])
        items.append(it)
    return True, "", items


def approve_payment(db, lis_id, user_id=None):
    """يعتمد دفعة السجل السحابي: يسجّلها كدفعة نقدية بفاتورة الزيارة. المبلغ يُحسب من السحابة (لا يُؤخذ من المتصفح)."""
    ok, msg, items = pending_payments(db)
    if not ok:
        return False, msg
    it = next((x for x in items if x["lisId"] == lis_id), None)
    if not it:
        return False, "لا توجد دفعة معلّقة لهذي الزيارة (ربما اعتُمدت)."
    if it["locked"]:
        return False, "الفاتورة مقفلة — افتحها أولاً من صفحة الفواتير."
    inv = db.execute("SELECT * FROM invoices WHERE visit_id=? ORDER BY id DESC LIMIT 1", (it["visit_id"],)).fetchone()
    amount = float(it["diff"])
    new_paid = float(inv["paid_amount"] or 0) + amount
    status = "Paid" if new_paid >= float(inv["total_amount"] or 0) else "Partial"
    now = datetime.now().isoformat(timespec="seconds")
    db.execute("INSERT INTO payments (invoice_id, amount, method, user_id, paid_at) VALUES (?, ?, 'Cash', ?, ?)", (inv["id"], amount, user_id, now))
    db.execute("UPDATE invoices SET paid_amount=?, status=? WHERE id=?", (new_paid, status, inv["id"]))
    db.commit()
    sync(db, 7, force=True)  # يثبّت المبلغ الجديد بالسحابة فتختفي من المعلّقة
    return True, "تم تسجيل دفعة %s على فاتورة %s." % (int(amount) if amount == int(amount) else amount, it.get("name", ""))


# ------------------------------------------------------------------ مرضى أُدخلوا بالسجل → واردون للـLIS
_EXTRA_ALIAS = {
    "bf": "peripheral blood film", "blood film": "peripheral blood film", "retic": "reticulocyte count",
    "blood group & rh": "abo/rh", "blood group": "abo/rh", "coombs direct": "direct coombs test",
    "coombs indirect": "indirect coombs test", "pt": "coagulation tests", "inr": "coagulation tests",
    "ptt": "activated partial thromboplastin time", "hb electrophoresis": "hemoglobin electrophoresis",
    "esr": "erythrocyte sedimentation rate", "blood sugar (f)": "fasting blood glucose", "blood sugar (r)": "random blood glucose",
    "hba1c": "glycated hemoglobin", "vit.d": "vitamin d (25-hydroxy)", "gue": "general urine examination (gue)", "gse": "general stool examination (gse)",
}


def _nt(x):
    return re.sub(r"[^a-z0-9؀-ۿ]+", "", (x or "").lower())


_SEG_KEYS = set()          # v182: مفاتيح التحاليل المعروفة (يحدّثها _test_index) لتفكيك الكتابة المدمجة مثل «CbcBfReticUreaCreatTsh»
_SEG_SHORT_OK = {"t3", "t4", "e2", "lh", "pt", "bf", "hb", "ca", "fs", "ft"}


def _seg_keys():
    if _SEG_KEYS:
        return _SEG_KEYS
    ks = set()
    try:
        import lab_catalog
        for e in lab_catalog.CATALOG:
            for k in [e["name"], e["short"]] + list(e["aliases"]):
                if _nt(k):
                    ks.add(_nt(k))
    except Exception:
        pass
    for a in list(_EXTRA_ALIAS.keys()) + ["cbc", "esr", "urea", "creat", "creatinine", "tsh", "t3", "t4", "ft3", "ft4", "retic", "bf", "ferritin"]:
        ks.add(_nt(a))
    return ks


def _segment_merged(tok):
    """«cbcbfreticureacreattsh» ← [cbc, bf, retic, urea, creat, tsh] إذا تغطّيها رموز معروفة بالكامل (≥2 قطعة، كل قطعة ≥3 حروف أو رمز قصير معروف)؛ وإلا None."""
    s = _nt(tok)
    if len(s) < 5 or " " in (tok or "").strip():
        return None
    ks = _seg_keys()
    if s in ks:
        return None
    keys = [k for k in ks if (len(k) >= 3 or k in _SEG_SHORT_OK) and not re.search(r"[؀-ۿ]", k)]
    memo = {}

    def go(i):
        if i == len(s):
            return []
        if i in memo:
            return memo[i]
        best = None
        for k in keys:
            if s.startswith(k, i):
                rest = go(i + len(k))
                if rest is not None:
                    cand = [k] + rest
                    if best is None or len(cand) < len(best):
                        best = cand
        memo[i] = best
        return best
    r = go(0)
    return r if r and len(r) >= 2 else None


def _split_tests(txt):
    out = []
    for t in re.split(r"[,،;\n+]+", txt or ""):
        t = t.strip()
        if not t:
            continue
        seg = _segment_merged(t) if re.fullmatch(r"[A-Za-z0-9.\-_/]+", t) else None
        out.extend(seg if seg else [t])
    return out


def _test_index(db):
    idx = {}
    for r in db.execute("SELECT id, name, short_name, code FROM test_definitions WHERE COALESCE(is_active,1)=1").fetchall():
        for k in (r["name"], r["short_name"], r["code"]):
            if k and _nt(k) not in idx:
                idx[_nt(k)] = r["id"]
    try:
        import lab_catalog
        for e in lab_catalog.CATALOG:
            keys = [e["name"], e["short"]] + list(e["aliases"])
            tid = next((idx[_nt(k)] for k in keys if _nt(k) in idx), None)
            if tid:
                for k in keys:
                    idx.setdefault(_nt(k), tid)
    except Exception:
        pass
    for a, target in _EXTRA_ALIAS.items():
        tid = idx.get(_nt(target))
        if tid:
            idx.setdefault(_nt(a), tid)
    _SEG_KEYS.clear()
    _SEG_KEYS.update(k for k in idx if k)
    return idx


def _match_test(idx, name):
    cands = [name, re.sub(r"\([^)]*\)", "", name)]
    cands += re.findall(r"\(([^)]+)\)", name)
    for c in cands:
        k = _nt(c)
        if k and k in idx:
            return idx[k]
    for c in cands:      # مطابقة بداية الاسم إذا كانت وحيدة (مثل Widal Test ← Widal Test (Salmonella...))
        k = _nt(c)
        if len(k) >= 5:
            hits = {v for kk, v in idx.items() if kk.startswith(k)}
            if len(hits) == 1:
                return hits.pop()
    return None


def incoming(db, days=14):
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"]:
        return False, "الربط غير مضبوط.", []
    try:
        code, j = _request(c["url"] + "/api/lis/incoming?days=%d" % max(1, min(400, int(days))), c["key"], None, 25)
    except Exception as e:
        return False, "تعذّر الاتصال بالسحابة: " + _redact(e), []
    if code != 200 or not j.get("ok"):
        return False, _explain(code, j), []
    idx = _test_index(db)
    items = []
    for it in j.get("items", []):
        ok, bad = [], []
        for t in _split_tests(it.get("tests")):
            tid = _match_test(idx, t)
            (ok if tid else bad).append(t)
        it["matched"], it["unmatched"] = ok, bad
        _mk_key = "ledger_imp_%s|%s" % (it.get("date"), it.get("rowId"))
        _mk = _get(db, _mk_key)
        if _mk:
            _m = re.fullmatch(r"v(\d+)", str(_mk))
            if _m and not db.execute("SELECT 1 FROM visits WHERE id=?", (int(_m.group(1)),)).fetchone():
                _set(db, _mk_key, "")       # v129: زيارته انمسحت من الـLIS (مثلاً مسح الأسماء) ← يُستورد من جديد
                db.commit()
            else:
                continue        # مستورد سابقاً (ننتظر تثبيته بالسحابة)
        items.append(it)
    if days <= 30:
        _st["incoming"] = len(items)
    return True, "", items


def _claim(c, it, lis_id, reg):
    try:
        code, j = _request(c["url"] + "/api/lis/claim", c["key"], {"date": it["date"], "rowId": it["rowId"], "lisId": lis_id, "lisReg": reg}, 25)
        return code == 200 and bool(j.get("ok"))
    except Exception:
        return False


def import_item(db, date_s, row_id, user_id=None, branch_id=None, _items=None, _sync_after=True, _days=14):
    """يستورد مريضاً مضافاً بالسجل: مريض + زيارة + تحاليل + فاتورة/دفعة، ثم يربطه بالسحابة (لا يتكرر)."""
    c = cfg(db)
    key = "ledger_imp_%s|%s" % (date_s, row_id)
    prev = _get(db, key)
    if prev:
        _m0 = re.fullmatch(r"v(\d+)", str(prev))
        if _m0 and not db.execute("SELECT 1 FROM visits WHERE id=?", (int(_m0.group(1)),)).fetchone():
            _set(db, key, "")               # v129: الزيارة القديمة محذوفة ← لا نعتبره «مستورداً سابقاً»
            db.commit()
            prev = ""
    if prev:
        reg = ""
        m = re.fullmatch(r"v(\d+)", prev)
        if m:
            r = db.execute("SELECT registration_number FROM visits WHERE id=?", (int(m.group(1)),)).fetchone()
            reg = str(r["registration_number"]) if r else ""
        _claim(c, {"date": date_s, "rowId": row_id}, prev, reg)
        return True, "مستورد سابقاً."
    if _items is None:
        ok, msg, items = incoming(db, _days)
        if not ok:
            return False, msg
    else:
        items = _items
    it = next((x for x in items if x["date"] == date_s and x["rowId"] == row_id), None)
    if not it:
        return False, "هذا المريض لم يعد بالقائمة (ربما اُستورد أو حُذف من السجل)."
    H = _H
    if not H:
        return False, "وظائف الاستيراد غير جاهزة."
    idx = _test_index(db)
    tids = []
    for t in _split_tests(it["tests"]):
        tid = _match_test(idx, t)
        if tid and tid not in tids:
            tids.append(tid)
    now_dt = datetime.now()
    created = now_dt.isoformat(timespec="seconds") if date_s == now_dt.strftime("%Y-%m-%d") else date_s + "T" + now_dt.strftime("%H:%M:%S")
    is_lab = it.get("priceType") == "lab"
    ref = (it.get("refDoctor") or "").strip()
    doctor_id = None if is_lab else H["doctor"](db, ref)
    center_id = H["center"](db, ref) if is_lab else None
    gender = {"ذكر": "Male", "أنثى": "Female"}.get(it.get("gender") or "", "")
    unit = {"سنة": "Years", "شهر": "Months", "يوم": "Days"}.get(it.get("ageUnit") or "", "Years")
    try:
        age = float(it["age"]) if str(it.get("age") or "").strip() else None
        age = int(age) if age is not None and age == int(age) else age
    except ValueError:
        age = None
    name = (it.get("name") or "").strip()
    _en230 = ""
    try:   # v230
        import sys as _sys230
        _tr = _H.get("translit") or getattr(_sys230.modules.get("__main__"), "transliterate_arabic_name", None)
        _en230 = _tr(name) if (_tr and name) else ""
    except Exception:
        _en230 = ""
    pcur = db.execute("INSERT INTO patients (full_name, full_name_en, gender, age, age_unit, branch_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (name, _en230, gender, age, unit, branch_id, created))
    reg = H["next_reg"](db)
    note = "مستورد من سجل المرضى السحابي"
    if it["unmatched"]:
        note += " — تحاليل لم تُطابَق (أضفها يدوياً): " + "، ".join(it["unmatched"])
    vcur = db.execute(
        "INSERT INTO visits (registration_number, patient_id, doctor_id, referral_center_id, visit_type, fasting, notes, status, branch_id, created_by, created_at) "
        "VALUES (?, ?, ?, ?, 'walk-in', 'Undefined', ?, 'Open', ?, ?, ?)",
        (reg, pcur.lastrowid, doctor_id, center_id, note, branch_id, user_id, created))
    vid = vcur.lastrowid
    _ensure_cols(db)
    try:
        db.execute("UPDATE visits SET examining_doctor=?, attending_doctor=?, expenses=?, expenses_note=? WHERE id=?",
                   ((it.get("labDoctor") or "").strip(), (it.get("labDoctor") or "").strip(), float(_num(it.get("expenses")) or 0), (it.get("expNote") or "").strip(), vid))
    except Exception:
        pass
    try:
        db.execute("UPDATE visits SET sample_no=? WHERE id=?", (H["sample_no"](db, None), vid))
    except Exception:
        pass
    oid = db.execute("INSERT INTO orders (visit_id, status, created_at) VALUES (?, 'Open', ?)", (vid, created)).lastrowid
    total = 0.0
    for tid in tids:
        price = H["price"](db, tid, doctor_id, center_id)
        db.execute("INSERT INTO order_tests (order_id, test_definition_id, status, barcode, price, doctor_id, collected_at, created_at, price_missing) "
                   "VALUES (?, ?, 'Collected', ?, ?, ?, ?, ?, ?)",
                   (oid, tid, "%s%03d" % (reg, tid), price if price is not None else 0, doctor_id, created, created, 1 if price is None else 0))
        total += price or 0
    if (it.get("sentTests") or "").strip():
        _apply_sent(db, vid, idx, it.get("sentTests"), "")
    if isinstance(it.get("testDoctors"), dict) and it["testDoctors"]:
        try:
            _set_test_doctors(db, vid, _td_to_tids(it["testDoctors"], idx), (it.get("labDoctor") or "").strip())
        except Exception:
            pass
    paid = 0.0 if is_lab else max(0.0, float(it.get("paid") or 0))
    inv_total = total if is_lab else max(total, paid)    # أسعار الكتالوج 0 افتراضياً: لا نخلي المدفوع أكبر من الفاتورة
    disc = max(0.0, total - inv_total)
    extra = max(0.0, inv_total - total)
    status_ = "Paid" if (inv_total > 0 and paid >= inv_total) else ("Partial" if paid > 0 else ("Paid" if inv_total <= 0 else "Unpaid"))
    icur = db.execute("INSERT INTO invoices (visit_id, total_amount, discount_amount, extra_charges, paid_amount, status, created_by, created_at) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (vid, inv_total, disc, extra, paid, status_, user_id, created))
    if paid > 0:
        db.execute("INSERT INTO payments (invoice_id, amount, method, user_id, paid_at) VALUES (?, ?, 'Cash', ?, ?)",
                   (icur.lastrowid, paid, user_id, created))
    _set(db, key, "v%d" % vid)
    _set(db, "ledger_orig_v%d" % vid, json.dumps({"tests": it["tests"], "n": len(tids)}, ensure_ascii=False))
    db.commit()
    _claim(c, it, "v%d" % vid, str(reg))
    if _sync_after:
        try:
            sync(db, 14, force=True)
        except Exception:
            pass
    msg = "تم استيراد %s (وصل %s)" % (name, reg)
    if it["unmatched"]:
        msg += " — لم تُطابَق: " + "، ".join(it["unmatched"])
    return True, msg


def skip_item(db, date_s, row_id):
    c = cfg(db)
    try:
        code, j = _request(c["url"] + "/api/lis/claim", c["key"], {"date": date_s, "rowId": row_id, "skip": True}, 25)
        return code == 200 and bool(j.get("ok"))
    except Exception:
        return False


_seen = {}   # توقيع كل مريض وارد: لا نستورده إلا إذا ثبت بدون تغيير بين مسحتين (حتى لا نستورد صفاً العميل لسا يكتب تحاليله)


def _auto_import(db):
    """يستورد تلقائياً المرضى المضافين بالسجل بعد ما يثبت صفّهم دورة كاملة (حوالي دقيقتين)."""
    if _get(db, "ledger_auto_import", "1") != "1":
        incoming(db)
        return 0
    ok, msg, items = incoming(db)
    if not ok:
        return 0
    live = set()
    n = 0
    for it in items:
        key = "%s|%s" % (it["date"], it["rowId"])
        live.add(key)
        sig = (it.get("name"), it.get("tests"), it.get("paid"), it.get("refDoctor"), it.get("age"), it.get("gender"), it.get("priceType"))
        if _seen.get(key) == sig and n < 20:
            try:
                r_ok, r_msg = import_item(db, it["date"], it["rowId"], None, None)
                if r_ok:
                    n += 1
                    _seen.pop(key, None)
                    continue
                _st["imp_err"] = r_msg
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                _st["imp_err"] = _redact(e)
        else:
            _seen[key] = sig
    for k in [k for k in _seen if k not in live]:
        _seen.pop(k, None)
    _st["incoming"] = max(0, len(items) - n)
    return n


# ------------------------------------------------------------------ تعديلات السجل على مريض موجود بالـLIS (اتجاه السجل ← LIS)
_CANCELABLE = ("Accepted", "Collected", "Pending", "Received", "Ordered")


def _state(r, idx=None):
    ts, seen = [], set()
    for t in _split_tests(r.get("tests")):
        if _nt(t) not in seen:
            seen.add(_nt(t))
            ts.append(t)
    age = str(r.get("age") if r.get("age") is not None else "").strip()
    if re.fullmatch(r"\d+\.0+", age):
        age = age.split(".")[0]
    st = {"name": (r.get("name") or "").strip(), "gender": r.get("gender") or "", "age": age, "ageUnit": r.get("ageUnit") or "",
            "ref": (r.get("refDoctor") or "").strip(), "lab": (r.get("priceType") == "lab"), "tests": ts,
            "labDoctor": (r.get("labDoctor") or "").strip(), "expenses": _num(r.get("expenses")), "expNote": (r.get("expNote") or "").strip(),
            "sentRaw": (r.get("sentTests") or "").strip(),
            "sent": " | ".join(sorted("%s>%s" % (_nt(t), _nt(l)) for t, l in _parse_sent(r.get("sentTests"))))}
    if idx is not None and isinstance(r.get("testDoctors"), dict):
        st["tdocs"] = _td_to_tids(r.get("testDoctors"), idx)      # غير موجود بالسحابة (صف قديم) = لا نقارن
    return st


def _same(a, b):
    skip = ("tests", "sentRaw")
    common = [k for k in a if k in b and k not in skip]
    ka = {k: a[k] for k in common}
    kb = {k: b[k] for k in common}
    return ka == kb and {_nt(t) for t in a["tests"]} == {_nt(t) for t in b["tests"]}


_NAME_STOP = {"count", "test", "level", "total", "blood", "cell", "cells", "the", "of", "and"}


def _aliases(x):
    x = (x or "").lower().strip()
    out = set()

    def clean(t):
        return " ".join(w for w in re.sub(r"[^a-z0-9\u0600-\u06ff ]+", " ", t).split() if w not in _NAME_STOP)
    for m in re.findall(r"\(([^)]*)\)", x):
        if clean(m):
            out.add(clean(m))
    for c in (clean(re.sub(r"\([^)]*\)", " ", x)), clean(x)):
        if c:
            out.add(c)
    return out


def _pick_param(plist, name):
    """يطابق اسم باراميتر سجل المرضى مع باراميترات تحليل LIS: مطابقة تامة، ثم تطابق أسماء بديلة (Hb ↔ Hemoglobin (Hb)) بشرط أن يكون فريداً."""
    n = _nt(name)
    if not n:
        return None
    low = str(name or "").strip().lower()
    for p in plist:                                   # مطابقة حرفية أولاً (Neutrophils % ≠ Neutrophils #)
        if str(p["name"] or "").strip().lower() == low:
            return p
    same = [p for p in plist if _nt(p["name"]) == n]
    if len(same) == 1:
        return same[0]
    a = _aliases(name)
    hit = [p for p in plist if a & _aliases(p["name"])]
    return hit[0] if len(hit) == 1 else None


def _apply_cloud_results(db, vid, it):
    """v118: قيم كتبها سجل المرضى -> تُحفظ بالـLIS كنتيجة فعلية بنفس دالة حفظ النتائج الأصلية (flag + result_history).
    يرجع (عدد القيم المحفوظة, قائمة غير المطابَقة)."""
    save = _H.get("save_results")
    if not save:
        raise RuntimeError("save_results helper missing")
    res = [x for x in (it.get("results") or []) if isinstance(x, dict) and str(x.get("v", "")).strip() != "" and str(x.get("t", "")).strip() != ""]
    if not res:
        return 0, []
    idx = _test_index(db)
    ots = db.execute(
        "SELECT ot.*, td.name AS test_name, td.code AS test_code, p.id AS patient_id, p.gender, p.age, p.age_unit, "
        "v.id AS visit_id, v.registration_number FROM order_tests ot JOIN test_definitions td ON td.id=ot.test_definition_id "
        "JOIN orders o ON o.id=ot.order_id JOIN visits v ON v.id=o.visit_id JOIN patients p ON p.id=v.patient_id "
        "WHERE v.id=? AND COALESCE(ot.status,'') NOT IN ('Cancelled','Canceled','Rejected') ORDER BY ot.id", (vid,)).fetchall()
    params = {o["id"]: db.execute("SELECT * FROM test_parameters WHERE test_definition_id=? ORDER BY sort_order, id",
                                  (o["test_definition_id"],)).fetchall() for o in ots}

    def find(t):
        t = str(t).strip()
        if "|" in t:
            canon, comp = t.split("|", 1)
            tid = _match_test(idx, canon)
            for o in ots:
                if (tid and o["test_definition_id"] == tid) or _nt(o["test_name"]) == _nt(canon):
                    p = _pick_param(params[o["id"]], comp)
                    if p:
                        return o, p
            t = comp                      # اسم لوحة مختلف عن الـLIS: نبحث بالمكوّن وحده
        for o in ots:
            p = next((q for q in params[o["id"]] if _nt(q["name"]) == _nt(t)), None)
            if p:
                return o, p
        tid = _match_test(idx, t)
        for o in ots:
            if (tid and o["test_definition_id"] == tid) or _nt(o["test_name"]) == _nt(t):
                if len(params[o["id"]]) == 1:
                    return o, params[o["id"]][0]
        for o in ots:
            p = _pick_param(params[o["id"]], t)
            if p:
                return o, p
        return None

    forms, unmatched, seen = {}, [], set()
    for x in res:
        f = find(x["t"])
        if not f:
            unmatched.append(str(x["t"]))
            continue
        o, p = f
        if (o["id"], p["id"]) in seen:
            continue
        seen.add((o["id"], p["id"]))
        forms.setdefault(o["id"], {})["param_%d" % p["id"]] = str(x["v"]).strip()
    n = 0
    for o in ots:
        form = forms.get(o["id"])
        if not form:
            continue
        save(db, o, params[o["id"]], form, None, patient_id=o["patient_id"])
        if (o["status"] or "") != "Verified":
            db.execute("UPDATE order_tests SET status='Completed' WHERE id=?", (o["id"],))
        n += len(form)
    db.commit()
    try:
        ps = _H.get("post_save")
        if ps and forms:
            ps(vid, list(forms.keys()))
    except Exception:
        pass
    return n, unmatched


def _apply_cloud(db, vid, C, base, L):
    """يطبّق تعديل السجل (C) على زيارة LIS: بيانات المريض + الدكتور/المختبر + إضافة/إلغاء تحاليل + تحديث الفاتورة."""
    H = _H
    v = db.execute("SELECT patient_id, registration_number, notes FROM visits WHERE id=?", (vid,)).fetchone()
    if not v:
        return
    notes = []
    sets, vals = [], []
    if C["name"] != L["name"] and C["name"]:
        sets.append("full_name=?"); vals.append(C["name"])
        try:   # v230: الاسم الإنكليزي يتبع العربي الجديد (كان يبقى اسم المريض القديم)
            import sys as _sys230
            _tr = _H.get("translit") or getattr(_sys230.modules.get("__main__"), "transliterate_arabic_name", None)
            if _tr:
                sets.append("full_name_en=?"); vals.append(_tr(C["name"]))
        except Exception:
            pass
    if C["gender"] != L["gender"]:
        sets.append("gender=?"); vals.append({"ذكر": "Male", "أنثى": "Female"}.get(C["gender"], ""))
    if (C["age"], C["ageUnit"]) != (L["age"], L["ageUnit"]):
        try:
            a = float(C["age"]) if C["age"] else None
            a = int(a) if a is not None and a == int(a) else a
        except ValueError:
            a = None
        sets += ["age=?", "age_unit=?"]
        vals += [a, {"سنة": "Years", "شهر": "Months", "يوم": "Days"}.get(C["ageUnit"], "Years")]
    if sets:
        db.execute("UPDATE patients SET %s WHERE id=?" % ", ".join(sets), (*vals, v["patient_id"]))
    if (C["ref"], C["lab"]) != (L["ref"], L["lab"]):
        if C["lab"]:
            db.execute("UPDATE visits SET doctor_id=NULL, referral_center_id=? WHERE id=?", (H["center"](db, C["ref"]), vid))
        else:
            db.execute("UPDATE visits SET doctor_id=?, referral_center_id=NULL WHERE id=?", (H["doctor"](db, C["ref"]), vid))
    if C.get("sent", "") != L.get("sent", ""):
        _apply_sent(db, vid, _test_index(db), C.get("sentRaw", ""), base.get("sentRaw", L.get("sentRaw", "")))
    if (C["labDoctor"], C["expenses"], C["expNote"]) != (L["labDoctor"], L["expenses"], L["expNote"]):
        _ensure_cols(db)
        db.execute("UPDATE visits SET examining_doctor=?, attending_doctor=?, expenses=?, expenses_note=? WHERE id=?",
                   (C["labDoctor"], C["labDoctor"], float(C["expenses"] or 0), C["expNote"], vid))
    if "tdocs" in C and "tdocs" in L and C["tdocs"] != L["tdocs"]:
        _set_test_doctors(db, vid, C["tdocs"], C["labDoctor"])
    elif (C["labDoctor"] != L["labDoctor"]) and "tdocs" in L:
        _set_test_doctors(db, vid, {k: x for k, x in (L.get("tdocs") or {}).items() if x != L["labDoctor"]}, C["labDoctor"])
    # --- التحاليل
    idx = _test_index(db)
    cset = {_nt(t) for t in C["tests"]}
    bset = {_nt(t) for t in base["tests"]}
    c_tids = {x for x in (_match_test(idx, t) for t in C["tests"]) if x}
    oid = db.execute("SELECT id FROM orders WHERE visit_id=? ORDER BY id LIMIT 1", (vid,)).fetchone()
    if not oid:
        oid = db.execute("INSERT INTO orders (visit_id, status, created_at) VALUES (?, 'Open', ?)", (vid, datetime.now().isoformat(timespec="seconds")))
        oid_v = oid.lastrowid
    else:
        oid_v = oid["id"]
    have = {}
    for r in db.execute("SELECT ot.id, ot.test_definition_id tid, ot.status, ot.price FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                        "WHERE o.visit_id=? AND COALESCE(ot.status,'') NOT IN ('Cancelled','Canceled','Rejected')", (vid,)).fetchall():
        have[r["tid"]] = r
    doc_id = db.execute("SELECT doctor_id, referral_center_id FROM visits WHERE id=?", (vid,)).fetchone()
    now = datetime.now().isoformat(timespec="seconds")
    added = removed = 0.0
    for t in [t for t in C["tests"] if _nt(t) not in bset]:
        tid = _match_test(idx, t)
        if not tid:
            notes.append("تحليل لم يُطابَق: " + t)
            continue
        if tid in have:
            continue
        price = H["price"](db, tid, doc_id["doctor_id"], doc_id["referral_center_id"])
        db.execute("INSERT INTO order_tests (order_id, test_definition_id, status, barcode, price, doctor_id, collected_at, created_at, price_missing) "
                   "VALUES (?, ?, 'Collected', ?, ?, ?, ?, ?, ?)",
                   (oid_v, tid, "%s%03d" % (v["registration_number"], tid), price if price is not None else 0, doc_id["doctor_id"], now, now, 1 if price is None else 0))
        added += price or 0
        have[tid] = {"status": "Collected"}
    for t in [t for t in base["tests"] if _nt(t) not in cset]:
        tid = _match_test(idx, t)
        if not tid or tid in c_tids or tid not in have:
            continue
        r = have[tid]
        if (r["status"] or "") in _CANCELABLE:
            db.execute("UPDATE order_tests SET status='Cancelled' WHERE id=?", (r["id"],))
            removed += float(r["price"] or 0)
            have.pop(tid, None)
        else:
            notes.append("لم يُحذف %s لأن نتيجته أُدخلت" % t)
    if added or removed:
        inv = db.execute("SELECT id, total_amount, paid_amount, is_locked FROM invoices WHERE visit_id=? ORDER BY id DESC LIMIT 1", (vid,)).fetchone()
        if inv and not inv["is_locked"]:
            tot = max(0.0, float(inv["total_amount"] or 0) + added - removed)
            paid = float(inv["paid_amount"] or 0)
            st = "Paid" if (tot <= 0 or paid >= tot) else ("Partial" if paid > 0 else "Unpaid")
            db.execute("UPDATE invoices SET total_amount=?, status=? WHERE id=?", (tot, st, inv["id"]))
        elif inv:
            notes.append("الفاتورة مقفلة: لم يتغير مبلغها")
    if C.get("sent", "") != L.get("sent", ""):
        _apply_sent(db, vid, idx, C.get("sentRaw", ""), base.get("sentRaw", L.get("sentRaw", "")))
    if notes:
        db.execute("UPDATE visits SET notes=COALESCE(notes,'') || ? WHERE id=?", ("\n[من السجل] " + "؛ ".join(notes), vid))
    n_active = db.execute("SELECT COUNT(*) FROM order_tests ot JOIN orders o ON o.id=ot.order_id WHERE o.visit_id=? AND COALESCE(ot.status,'') NOT IN ('Cancelled','Canceled','Rejected')", (vid,)).fetchone()[0]
    _set(db, "ledger_orig_v%d" % vid, json.dumps({"tests": ", ".join(C["tests"]), "n": n_active}, ensure_ascii=False))
    db.commit()


_ix_cache = {}


def _after_results_applied(db, vid):
    """v126: بعد أن يطبّق الـLIS نتائج كتبها سجل المرضى:
    - النتيجة مكتملة  → يُرفع PDF النهائي للسحابة فوراً (بدون ضغط أي زر وبدون انتظار الفحص الدوري). السحابة لا تحصل على النهائي إلا من هنا/من الـLIS.
    - غير مكتملة     → تُحدَّث «المسودة» بنفس الدورة (drafts_push).
    لا يرمي أخطاء (أي فشل يُسجَّل بحالة المزامنة ويعيد الفحص الدوري المحاولة)."""
    try:
        coll = _H.get("portal_collect")
        data = coll(db, vid) if coll else None
        if data and _expected_code(data) == "r":
            if _st_get(vid)[1]:
                return                                  # رابط ملغى (revoke): لا نرفعه
            ok, msg = _push_visit(db, vid)
            if not ok:
                _st["imp_err"] = "رفع PDF النهائي: " + _redact(msg)
            return
        _DR["t"] = 0.0                                  # غير مكتملة: حدّث المسودة بأول فرصة
    except Exception as e:
        _st["imp_err"] = "رفع PDF بعد نتائج السجل: " + _redact(e)


def apply_cloud_edits(db):
    """يقارن كل صف مربوط بالسحابة مع الزيارة: إذا عدّل العميل بالسجل ولم يتغير شيء بالـLIS → يطبَّق على الـLIS.
    إذا تعدّل الاثنان معاً يغلب الـLIS (ويُرفع للسجل). يرجع عدد الزيارات المعدّلة."""
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"]:
        return 0
    try:
        code, j = _request(c["url"] + "/api/lis/linked?days=%d" % max(7, c["back"]), c["key"], None, 30)
    except Exception:
        return 0
    if code != 200 or not j.get("ok"):
        return 0
    _ix_cache.clear()
    days_cache, n = {}, 0
    for it in j.get("items", []):
        m = re.fullmatch(r"v(\d+)", str(it.get("lisId", "")))
        if not m:
            continue
        vid = int(m.group(1))
        vr = db.execute("SELECT substr(created_at,1,10) d FROM visits WHERE id=?", (vid,)).fetchone()
        if not vr:
            continue
        if vr["d"] not in days_cache:
            days_cache[vr["d"]] = {r["lisId"]: r for r in collect_day(db, vr["d"])}
        Lrow = days_cache[vr["d"]].get(it["lisId"])
        if not Lrow:
            continue
        # v118: نتائج كتبها سجل المرضى (resAt = وقت الحفظ بالسجل) ولم يطبّقها الـLIS بعد
        try:
            ra = int(it.get("resAt") or 0)
            if ra and ra > int(it.get("resApplied") or 0) and ra > int(_num(_get(db, "ledger_resapplied_" + it["lisId"], "0")) or 0):
                cnt, bad = _apply_cloud_results(db, vid, it)
                _set(db, "ledger_resapplied_" + it["lisId"], str(ra))
                db.commit()
                _st["res_applied"] = _st.get("res_applied", 0) + cnt
                if bad:
                    _st["imp_err"] = "نتائج من السجل: لم تُطابَق %d (%s) — أسماؤها تختلف عن باراميترات الـLIS" % (len(bad), "، ".join(bad[:6]))
                n += 1
                days_cache.pop(vr["d"], None)
                days_cache[vr["d"]] = {r["lisId"]: r for r in collect_day(db, vr["d"])}
                Lrow = days_cache[vr["d"]].get(it["lisId"]) or Lrow
                _after_results_applied(db, vid)          # v126: اكتملت → ارفع PDF النهائي فوراً (تلقائي)
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            _st["imp_err"] = "نتائج من السجل: " + _redact(e)
        _ix = _ix_cache.setdefault("i", _test_index(db))
        Cs, Ls = _state(it, _ix), _state(Lrow, _ix)
        bkey = "ledger_base_" + it["lisId"]
        raw = _get(db, bkey)
        try:
            base = json.loads(raw) if raw else Ls
        except Exception:
            base = Ls
        if _same(Cs, base):
            if not raw or not _same(Ls, base):
                _set(db, bkey, json.dumps(Ls, ensure_ascii=False))
            continue
        if _same(Ls, base):
            try:
                _apply_cloud(db, vid, Cs, base, Ls)
                _set(db, bkey, json.dumps(Cs, ensure_ascii=False))
                n += 1
            except Exception as e:
                try:
                    db.rollback()
                except Exception:
                    pass
                _st["imp_err"] = "تعديل من السجل: " + _redact(e)
        else:
            _set(db, bkey, json.dumps(Ls, ensure_ascii=False))
    db.commit()
    if n:
        try:
            sync(db, max(7, c["back"]), force=True)
        except Exception:
            pass
    return n


_cl_cache = {}


def cloud_logs(db, f, t):
    """صفوف سجل المرضى (السحابة) بين تاريخين للإحصائيات: [{date, rows}] . تخزين مؤقت 25 ثانية. فشلها يرجع [] ."""
    st = cloud_logs.state
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"]:
        st["path"], st["err"] = "", "الربط غير مضبوط"
        return []
    ck = (f, t)
    hit = _cl_cache.get(ck)
    if hit and time.time() - hit[0] < 25:
        return hit[1]
    logs = None
    try:
        code, j = _request(c["url"] + "/api/lis/logs?from=%s&to=%s" % (f, t), c["key"], None, 25)
        if code == 200 and j.get("ok"):
            logs, st["path"], st["err"] = j.get("logs") or [], "logs", ""
        elif code == 404 or (code == 400 and (j or {}).get("code") not in ("too_long",)):
            raise LookupError("نسخة السحابة قديمة")
        else:
            st["err"] = _explain(code, j)
    except Exception as e:
        st["err"] = _redact(e)
    if logs is None:       # سحابة قديمة بدون /api/lis/logs: نقرأ غير المستوردين من /incoming (بدون مبالغ كلية)
        try:
            days = max(1, min(400, (date.today() - date.fromisoformat(f)).days + 2))
            code, j = _request(c["url"] + "/api/lis/incoming?days=%d" % days, c["key"], None, 25)
            if code == 200 and j.get("ok"):
                by = {}
                for it in j.get("items", []):
                    if f <= str(it.get("date")) <= t:
                        by.setdefault(it["date"], []).append(it)
                logs, st["path"], st["err"] = [{"date": d, "rows": r} for d, r in sorted(by.items())], "incoming", ""
        except Exception as e:
            st["err"] = _redact(e)
    logs = logs or []
    _cl_cache[ck] = (time.time(), logs)
    return logs


cloud_logs.state = {"path": "", "err": ""}


def cloud_accounts(db):
    """تسويات الأطباء وأسماؤهم من السجل (قراءة فقط): {'adj': [...], 'doctors': [...]}"""
    hit = _cl_cache.get("acct")
    if hit and time.time() - hit[0] < 25:
        return hit[1]
    c = cfg(db)
    out = {"adj": [], "docAdj": [], "genExp": [], "doctors": []}
    if c["url"].startswith("https://") and c["key"]:
        try:
            code, j = _request(c["url"] + "/api/lis/accounts", c["key"], None, 20)
            if code == 200 and j.get("ok"):
                out = {"adj": j.get("adj") or [], "docAdj": j.get("docAdj") or j.get("adj") or [], "genExp": j.get("genExp") or [], "doctors": j.get("doctors") or []}
        except Exception:
            pass
    _cl_cache["acct"] = (time.time(), out)
    return out


def fetch_accounts(db):
    """واجهة الإحصائيات: {'docAdj': تسويات الأطباء, 'genExp': صرفيات عامة} من السجل السحابي."""
    return cloud_accounts(db)


def import_all_old(db, days, user_id=None, branch_id=None):
    """زر «استيراد بيانات السجل القديمة»: يستورد كل ما أُدخل بالسجل خلال N يوم ولم يصل للـLIS."""
    ok, msg, items = incoming(db, days)
    if not ok:
        return False, msg
    n, bad = 0, []
    for it in items:
        try:
            r_ok, r_msg = import_item(db, it["date"], it["rowId"], user_id, branch_id, _items=items, _sync_after=False)
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            r_ok, r_msg = False, _redact(e)
        if r_ok:
            n += 1
        else:
            bad.append(r_msg)
    try:
        sync(db, min(400, int(days)), force=True)
    except Exception:
        pass
    return True, "تم استيراد %d من %d مريض." % (n, len(items)) + (" فشل: " + " | ".join(bad[:3]) if bad else "")


def _ensure_del_prompts(db):
    db.execute("CREATE TABLE IF NOT EXISTS sync_delete_prompts (id INTEGER PRIMARY KEY AUTOINCREMENT, visit_id INTEGER UNIQUE, "
               "name TEXT, src TEXT, created_at TEXT, status TEXT DEFAULT 'open')")


def notify_deleted(db, items):
    """v199: يُبلّغ سجل المرضى (السحابة) أن مريضاً/زيارة حُذفت من الـLIS ليسأل المستخدم هناك. أفضل جهد، بخيط خلفي."""
    try:
        c = cfg(db)
        if not (c["enabled"] and c["url"].startswith("https://") and c["key"]):
            return
        body = {"items": [{"lisId": "v%d" % int(i), "name": str(n or "")[:80]} for i, n in items]}
        if not body["items"]:
            return
        url, key = c["url"] + "/api/lis/deleted-notify", c["key"]
        threading.Thread(target=lambda: _request(url, key, body, 20), daemon=True).start()
    except Exception:
        pass


def apply_cloud_deletes(db):
    """v101: مريض حُذف من سجل المرضى (بالرقم السري) ← تُحذف زيارته من الـLIS بكل تفاصيلها (طلبات/نتائج/فواتير).
    أول تشغيل يضبط المؤشر على «الآن» فقط (لا يحذف شيئاً من الماضي). يرجع عدد الزيارات المحذوفة."""
    c = cfg(db)
    if not c["url"].startswith("https://") or not c["key"] or not _H.get("delete_visit"):
        return 0
    raw = _get(db, "ledger_del_since", "")
    try:
        code, j = _request(c["url"] + "/api/lis/deleted?since=%d" % int(raw or 0), c["key"], None, 20)
    except Exception:
        return 0
    if code != 200 or not j.get("ok"):
        return 0
    if raw == "":
        _set(db, "ledger_del_since", str(int(j.get("now") or 0)))
        db.commit()
        return 0
    n, last = 0, int(raw)
    for it in j.get("items", []):
        last = max(last, int(it.get("at") or 0))
        m = re.fullmatch(r"v(\d+)", str(it.get("lisId", "")))
        if not m:
            continue
        v = db.execute("SELECT v.*, p.full_name AS _pname FROM visits v LEFT JOIN patients p ON p.id=v.patient_id WHERE v.id=?", (int(m.group(1)),)).fetchone()
        if v:
            # v199: لا نحذف تلقائياً — نسأل المستخدم (نعم/لا) برسالة تظهر بشاشة الـLIS
            try:
                _ensure_del_prompts(db)
                db.execute("INSERT OR IGNORE INTO sync_delete_prompts (visit_id, name, src, created_at, status) VALUES (?,?,?,?, 'open')",
                           (int(v["id"]), str(v["_pname"] or it.get("name") or ""), "registry", time.strftime("%Y-%m-%d %H:%M:%S")))
                db.commit()
                n += 1
            except Exception as e:
                _st["imp_err"] = "حذف من السجل: " + _redact(e)
                return n          # لا نحرّك المؤشر: يُعاد المحاولة بالدورة القادمة
    _set(db, "ledger_del_since", str(last))
    db.commit()
    return n



# ------------------------------------------------------------------ v102: نسخة محلية لنتائج المرضى + ضمان وجودها بالسحابة
# - كل PDF يُولَّد لبوابة النتائج يُحفظ بالحاسبة (مجلد portal_archive بجانب قاعدة البيانات) مع بصمة المحتوى.
# - لو انتهت مدة النتيجة بالسحابة (180 يوم) أو انمسحت: يُعاد رفعها من النسخة المحلية مباشرة بدون إعادة توليد.
# - فحص دوري: أي نتيجة غير مرفوعة أو حالتها بالسحابة أقدم من الحالية (تسجيل/اكتمال) تُرفع تلقائياً.
# - طلبات «إعادة رفع» من سجل المرضى (لنتيجة غير موجودة بالسحابة) تُنفَّذ خلال دقيقتين إذا كان الـLIS شغّالاً.
import sqlite3 as _sq

_PG_LOCK = threading.Lock()
_pg = {"deep_t": 0.0, "last": "", "last_t": 0.0}


def arch_dir():
    from database import DB_PATH
    d = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "portal_archive")
    os.makedirs(d, exist_ok=True)
    return d


def _st_db():
    c = _sq.connect(os.path.join(arch_dir(), "state.db"), timeout=15)
    c.execute("CREATE TABLE IF NOT EXISTS st (vid INTEGER PRIMARY KEY, pdf_h TEXT DEFAULT '', push_h TEXT DEFAULT '', "
              "push_at TEXT DEFAULT '', revoked INTEGER DEFAULT 0)")
    return c


def portal_state_hash(data):
    """بصمة محتوى النتيجة (دون حقل الوقت المتوقع): تتغير فقط عند تغيّر نتيجة/مدى/حالة تحليل."""
    if not data:
        return ""
    core = {k: data.get(k) for k in ("patient_name", "created_at", "tests", "group_order")}
    for _k in ("age", "age_unit", "gender", "report_edits"):   # v234
        if data.get(_k) not in (None, "", {}):
            core[_k] = data.get(_k)
    return hashlib.sha1(json.dumps(core, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def archive_get(vid, h):
    """يرجع bytes للـPDF المحفوظ إذا كان لنفس محتوى النتيجة الحالي، وإلا None."""
    try:
        p = os.path.join(arch_dir(), "v%d.pdf" % int(vid))
        if not h or not os.path.isfile(p):
            return None
        c = _st_db()
        try:
            r = c.execute("SELECT pdf_h FROM st WHERE vid=?", (int(vid),)).fetchone()
        finally:
            c.close()
        if r and r[0] == h:
            with open(p, "rb") as f:
                b = f.read()
            return b if b[:4] == b"%PDF" else None
    except Exception:
        pass
    return None


def archive_save(vid, pdf, h):
    """يحفظ نسخة PDF محلية (كتابة آمنة: ملف مؤقت ثم استبدال). لا يرمي أخطاء."""
    try:
        if not pdf or pdf[:4] != b"%PDF":
            return False
        p = os.path.join(arch_dir(), "v%d.pdf" % int(vid))
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            f.write(pdf)
        os.replace(tmp, p)
        c = _st_db()
        try:
            c.execute("INSERT INTO st (vid, pdf_h) VALUES (?, ?) ON CONFLICT(vid) DO UPDATE SET pdf_h=excluded.pdf_h", (int(vid), h))
            c.commit()
        finally:
            c.close()
        return True
    except Exception:
        return False


def _st_set(vid, **kw):
    try:
        c = _st_db()
        try:
            c.execute("INSERT OR IGNORE INTO st (vid) VALUES (?)", (int(vid),))
            for k, v in kw.items():
                if k in ("push_h", "push_at", "revoked", "pdf_h"):
                    c.execute("UPDATE st SET %s=? WHERE vid=?" % k, (v, int(vid)))
            c.commit()
        finally:
            c.close()
    except Exception:
        pass


def _st_get(vid):
    try:
        c = _st_db()
        try:
            r = c.execute("SELECT push_h, revoked FROM st WHERE vid=?", (int(vid),)).fetchone()
        finally:
            c.close()
        return (r[0] or "", int(r[1] or 0)) if r else ("", 0)
    except Exception:
        return "", 0


def portal_mark_revoked(vid, on=True):
    """عند إلغاء رابط مريض (revoke) لا يعيد الفحص الدوري رفعه، ويُحذف PDF المحلي. عند إصدار QR جديد يُرفع الإلغاء."""
    _st_set(vid, revoked=1 if on else 0)
    if on:
        try:
            os.remove(os.path.join(arch_dir(), "v%d.pdf" % int(vid)))
        except OSError:
            pass


def archive_stats():
    try:
        d = arch_dir()
        n = tot = 0
        for f in os.listdir(d):
            if f.endswith(".pdf"):
                n += 1
                tot += os.path.getsize(os.path.join(d, f))
        return n, tot
    except Exception:
        return 0, 0


def _expected_code(data):
    """الحالة المتوقعة بالسحابة: r جاهزة كاملة، p جزئية، w قيد التحضير."""
    ts = [t for t in (data or {}).get("tests", []) if t.get("status") not in ("Cancelled", "Canceled", "Rejected")]
    if not ts:
        return "w"
    done = [t for t in ts if t.get("status") in ("Completed", "Verified")]
    return "r" if len(done) == len(ts) else ("p" if done else "w")


def _push_visit(db, vid):
    import cloud_sync
    cloud_sync.ensure_token(db, vid)
    ok, msg = cloud_sync.sync_visit(db, vid, force=True)
    if ok:
        try:
            coll = _H.get("portal_collect")
            _st_set(vid, push_h=portal_state_hash(coll(db, vid)) if coll else "", push_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        except Exception:
            pass
    return ok, msg


def portal_guard(db, force=False):
    """يضمن أن كل نتيجة (آخر portal_guard_days يوم، الافتراضي 150) موجودة بالسحابة وبحالتها الصحيحة. يرجع نص ملخّص."""
    c = cfg(db)
    if not (c["enabled"] and c["url"].startswith("https://") and c["key"]):
        return "ربط السجل غير مفعّل."
    if _get(db, "portal_guard", "1") != "1" and not force:
        return "الفحص التلقائي معطّل."
    try:
        import cloud_sync
        if not cloud_sync.get_cfg(db).get("enabled"):
            return "بوابة النتائج (QR) غير مفعّلة بالـLIS."
    except Exception as e:
        return "تعذّر تحميل cloud_sync: %s" % e
    if not _PG_LOCK.acquire(blocking=False):
        return "الفحص يعمل حالياً."
    n = {"resend": 0, "missing": 0, "changed": 0, "fail": 0}
    first_err = ""
    try:
        cap_resend = 40 if force else 10
        cap_missing = 40 if force else 4        # نتائج ناقصة قديمة: دفعات صغيرة حتى لا يُثقل الحاسبة
        cap_changed = 60 if force else 12
        # 1) طلبات «إعادة رفع» القادمة من سجل المرضى
        try:
            code, j = _request(c["url"] + "/api/lis/resend", c["key"], None, 20)
            ids = [x for x in (j.get("ids") or []) if re.fullmatch(r"v\d+", str(x))] if code == 200 else []
        except Exception:
            ids = []
        done = []
        for x in ids[:cap_resend]:
            vid = int(x[1:])
            if not db.execute("SELECT 1 FROM visits WHERE id=?", (vid,)).fetchone():
                done.append(x)                  # الزيارة غير موجودة بالـLIS: أغلق الطلب
                continue
            portal_mark_revoked(vid, False)     # طلب صريح من المستخدم = رفع الإلغاء
            _st_set(vid, pdf_h="")              # v226: تجاهل نسخة PDF المحفوظة محلياً (كانت تُرجع التصميم القديم)
            ok, msg = _push_visit(db, vid)
            _note_add(db, vid, ok, "" if ok else msg)
            if ok:
                done.append(x)
                n["resend"] += 1
            else:
                n["fail"] += 1
                first_err = first_err or str(msg)
        if done:
            try:
                _request(c["url"] + "/api/lis/resend-done", c["key"], {"ids": done}, 20)
            except Exception:
                pass
        # 2) الفحص العميق (كل 5 دقائق أو يدوياً)
        now = time.time()
        if force or now - _pg["deep_t"] >= 300:
            _pg["deep_t"] = now
            try:
                win = max(7, min(365, int(_get(db, "portal_guard_days", "150") or 150)))
            except ValueError:
                win = 150
            cutoff = (date.today() - timedelta(days=win)).isoformat()
            recent_cut = (date.today() - timedelta(days=c["back"])).isoformat()
            rows = db.execute(
                "SELECT v.id AS id, v.portal_token AS tok, substr(v.created_at,1,10) AS d FROM visits v "
                "WHERE substr(v.created_at,1,10)>=? AND EXISTS (SELECT 1 FROM orders o JOIN order_tests ot ON ot.order_id=o.id "
                "WHERE o.visit_id=v.id) ORDER BY v.id DESC LIMIT 6000", (cutoff,)).fetchall()
            toks = [r["tok"] for r in rows if r["tok"]]
            have, missing_set, got, cloud_full = {}, set(), False, False
            for i in range(0, len(toks), 1500):
                try:
                    code, j = _request(c["url"] + "/api/lis/portal-missing", c["key"], {"tokens": toks[i:i + 1500]}, 40)
                except Exception:
                    break
                if code != 200 or not j.get("ok"):
                    break
                got = True
                have.update(j.get("have") or {})
                cloud_full = cloud_full or bool(j.get("full"))
                missing_set.update(j.get("missing") or [])
            if got or not toks:
                coll = _H.get("portal_collect")
                to_miss, to_chg = [], []
                for r in rows:                              # الأحدث أولاً
                    vid = r["id"]
                    _h, rev = _st_get(vid)
                    if rev:
                        continue
                    tok = r["tok"]
                    is_recent = r["d"] >= recent_cut
                    if not tok:
                        if is_recent:                       # تسجيل حديث بلا رمز: يُنشأ الرمز ويُرفع (لا نلمس القديم)
                            to_miss.append(vid)
                        continue
                    if tok in missing_set:
                        if is_recent or not cloud_full:    # السحابة ممتلئة: القديم يُرفع فقط عند طلب صريح من سجل المرضى
                            to_miss.append(vid)
                        continue
                    if not is_recent or not coll:
                        continue
                    try:
                        data = coll(db, vid)
                        h = portal_state_hash(data)
                    except Exception:
                        continue
                    if have.get(tok) != _expected_code(data) or (_h and _h != h):
                        to_chg.append(vid)
                    elif not _h:
                        _st_set(vid, push_h=h)              # مطابقة للسحابة: سجّل البصمة فقط
                for vid in to_chg[:cap_changed]:
                    ok, msg = _push_visit(db, vid)
                    n["changed" if ok else "fail"] += 1
                    if not ok:
                        first_err = first_err or str(msg)
                for vid in to_miss[:cap_missing]:
                    ok, msg = _push_visit(db, vid)
                    n["missing" if ok else "fail"] += 1
                    if not ok:
                        first_err = first_err or str(msg)
                left = max(0, len(to_miss) - cap_missing) + max(0, len(to_chg) - cap_changed)
                if left:
                    _pg["deep_t"] = 0.0                     # تبقّى عمل: كمّل بالدورة التالية
        msg = "رُفع: %d بطلب من السجل، %d ناقصة، %d محدَّثة" % (n["resend"], n["missing"], n["changed"])
        if n["fail"]:
            msg += "، فشل %d (%s)" % (n["fail"], first_err[:120])
        if any(n.values()) or force:
            _pg["last"], _pg["last_t"] = msg, time.time()
        return msg
    finally:
        _PG_LOCK.release()


# ------------------------------------------------------------------ v129: إشعار «سجل المرضى طلب إعادة رفع نتيجة»
def _note_add(db, vid, ok, msg=""):
    try:
        r = db.execute("SELECT p.full_name AS n FROM visits v JOIN patients p ON p.id=v.patient_id WHERE v.id=?", (vid,)).fetchone()
        name = (r["n"] if r else "") or ("زيارة رقم %d" % vid)
        try:
            lst = json.loads(_get(db, "ledger_notes", "[]") or "[]")
        except Exception:
            lst = []
        lst = [x for x in lst if isinstance(x, dict)][-29:]
        lst.append({"at": int(time.time() * 1000), "name": str(name)[:80], "ok": bool(ok), "msg": str(msg or "")[:120]})
        _set(db, "ledger_notes", json.dumps(lst, ensure_ascii=False))
        db.commit()
    except Exception:
        pass


_DR = {"t": 0.0, "ok": 0, "fail": 0, "err": ""}


def _draft_style_salt(db):
    """v172: يدخل حجم الخط/نسخة التصميم ببصمة المسودة، حتى المسودات القديمة (بالحجم القديم) تُعاد وتُرسل للسجل."""
    try:
        return "-s%s.%s.d172u189" % (_get(db, "pdf_font_name", "14"), _get(db, "pdf_font_result", "15"))
    except Exception:
        return "-d172u189"


def drafts_push(db, force=False):
    """v118: مسودة PDF بتصميم الـLIS للمرضى غير المكتملين (فارغة أو جزئية) لتظهر بسجل المرضى للطباعة/الحفظ."""
    c = cfg(db)
    if not (c["enabled"] and c["url"].startswith("https://") and c["key"]):
        return "ربط السجل غير مفعّل."
    if _get(db, "ledger_drafts", "1") != "1" and not force:
        return "المسودات معطّلة."
    if time.time() - _DR["t"] < 120 and not force:
        return ""
    _DR["t"] = time.time()
    try:
        import cloud_sync
        maker = getattr(cloud_sync, "_pdf_maker", None)
    except Exception:
        maker = None
    coll = _H.get("portal_collect")
    if not maker or not coll:
        return "مولّد PDF غير متاح."
    cut = (date.today() - timedelta(days=max(10, min(14, c["back"])))).isoformat()   # v173: كانت 3 أيام فقط → مسودات المرضى الأقدم ما تتجدد
    vids = [r["id"] for r in db.execute(
        "SELECT v.id FROM visits v WHERE substr(v.created_at,1,10)>=? AND COALESCE(v.status,'') NOT IN ('Cancelled','Canceled') "
        "AND EXISTS (SELECT 1 FROM orders o JOIN order_tests ot ON ot.order_id=o.id WHERE o.visit_id=v.id) ORDER BY v.id DESC LIMIT 150", (cut,)).fetchall()]
    cand = {}
    for vid in vids:
        try:
            data = coll(db, vid)
            if not data or _expected_code(data) == "r":
                continue
            if not [t for t in data.get("tests", []) if t.get("status") not in ("Cancelled", "Canceled", "Rejected")]:
                continue
            cand["v%d" % vid] = portal_state_hash(data) + _draft_style_salt(db)   # v172: تغيّر الخط/التصميم ← تُعاد المسودة
        except Exception:
            continue
    if not cand:
        return ""
    try:
        code, j = _request(c["url"] + "/api/lis/draft-have", c["key"], {"ids": list(cand)}, 25)
    except Exception:
        return ""
    if code != 200 or not j.get("ok"):
        return ""
    have = j.get("have") or {}
    todo = [k for k, h in cand.items() if have.get(k) != h][:(25 if force else 8)]
    done = 0
    for k in todo:
        try:
            pdf = maker(int(k[1:]))
            if not pdf or pdf[:4] != b"%PDF":
                raise RuntimeError("لم يُولَّد PDF")
            code, j = _request(c["url"] + "/api/lis/draft-pdf", c["key"],
                               {"lisId": k, "hash": cand[k], "pdf_b64": base64.b64encode(pdf).decode("ascii")}, 90)
            if code == 200 and j.get("ok"):
                done += 1
                _DR["ok"] += 1
            else:
                raise RuntimeError("السحابة رفضت (%s)" % code)
        except Exception as e:
            _DR["fail"] += 1
            _DR["err"] = "%s: %s" % (k, _redact(e))[:200]
    return "مسودات: رُفع %d" % done if done else ""


_MAIN_WAKE = threading.Event()


def kick():
    """v248: يوقظ دورة المزامنة الرئيسية فوراً (بعد حفظ/تعديل نتيجة)."""
    _MAIN_WAKE.set()


def _loop():
    time.sleep(20)
    while True:
        try:
            db = _db()
            try:
                if cfg(db)["enabled"]:
                    try:
                        with _lock:
                            apply_cloud_deletes(db)      # قبل الدفع: حتى لا يُعاد رفع مريض محذوف
                    except Exception:
                        pass
                    with _lock:
                        ok, msg, _n = sync(db)
                    if not ok:
                        _set(db, "ledger_last_err", "%s  %s" % (datetime.now().strftime("%H:%M"), msg))
                        db.commit()
                    else:
                        try:
                            with _lock:
                                _auto_import(db)
                                apply_cloud_edits(db)
                                if _get(db, "ledger_backfill_v1", "") != "1":
                                    ok_b, _m, _n = sync(db, 365)       # مرة وحدة: ارفع كل سجل السنة الماضية للسحابة
                                    if ok_b:
                                        _set(db, "ledger_backfill_v1", "1")
                                        db.commit()
                        except Exception:
                            pass
                        try:
                            portal_guard(db)               # v102: ضمان رفع النتائج للسحابة (خارج قفل المزامنة)
                        except Exception:
                            pass
                        try:
                            drafts_push(db)                # v118: مسودة PDF للمرضى غير المكتملين
                        except Exception:
                            pass
                        try:
                            flags_pull(db)                 # v111: بلاغات النتائج الخاطئة من سجل المرضى
                        except Exception:
                            pass
                        try:
                            reqimg_sync(db)                # v186: صور الريكويست ↔ السحابة
                        except Exception:
                            pass
            finally:
                db.close()
        except Exception:
            pass
        _MAIN_WAKE.wait(INTERVAL)      # v248: يُوقَظ فوراً عند حفظ نتيجة (بدل نوم ثابت 30 ث)
        if _MAIN_WAKE.is_set():
            _MAIN_WAKE.clear()
            time.sleep(1.5)            # تجميع عدة حفظات متتالية بدفعة واحدة


# ------------------------------------------------------------------ v186: مزامنة صور الريكويست (الـLIS ↔ السحابة ↔ سجل المرضى بالحاسبات والموبايل)
# المفتاح بالسحابة: رقم صف السجل (يُربط بالزيارة عبر lisId). البصمة = طول النص + 40 حرفاً من منتصفه (نفس حساب الـWorker).
_ri = {"t": 0.0}


def _ri_fp(b64):
    h = len(b64) // 2
    return "%d:%s" % (len(b64), b64[h:h + 40])


def _ri_fit(raw):
    """يعيد ترميز الصورة لتناسب حد السحابة (أقل من 1.4 مليون حرف base64) بدون خسارة وضوح ملحوظة."""
    try:
        from PIL import Image, ImageOps
        import io
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        for mx, q in ((2000, 86), (1800, 80), (1600, 74), (1400, 70)):
            c = im.copy()
            c.thumbnail((mx, mx))
            buf = io.BytesIO()
            c.save(buf, "JPEG", quality=q)
            b = base64.b64encode(buf.getvalue()).decode()
            if len(b) < 1400000:
                return b
    except Exception:
        pass
    return ""


def reqimg_sync(db, force=False):
    """يدفع صور ريكويست زيارات الـLIS (آخر 14 يوم) للسحابة، ويسحب الصور المضافة من سجل المرضى (حاسبة/موبايل) للزيارات المربوطة."""
    c = cfg(db)
    base = _H.get("upload_dir")
    if not base or not c["url"].startswith("https://") or not c["key"]:
        return
    now = time.time()
    if not force and now - _ri["t"] < 150:
        return
    _ri["t"] = now
    folder = os.path.join(base, "request_images")
    os.makedirs(folder, exist_ok=True)
    db.execute("CREATE TABLE IF NOT EXISTS visit_request_images (id INTEGER PRIMARY KEY AUTOINCREMENT, "
               "visit_id INTEGER NOT NULL, filename TEXT NOT NULL, created_at TEXT)")
    since = (date.today() - timedelta(days=14)).isoformat()

    def pushed_of(vid):
        try:
            return set(json.loads(_get(db, "reqimg_fp_v%d" % vid, "[]") or "[]"))
        except Exception:
            return set()

    def save_pushed(vid, st):
        _set(db, "reqimg_fp_v%d" % vid, json.dumps(sorted(st)))
        db.commit()

    # 1) دفع: صور الـLIS ← السحابة (فقط التي لم تُدفع بعد)
    vids = [r["id"] for r in db.execute(
        "SELECT DISTINCT v.id FROM visits v JOIN visit_request_images i ON i.visit_id=v.id WHERE substr(v.created_at,1,10)>=?",
        (since,)).fetchall()]
    for vid in vids:
        st = pushed_of(vid)
        todo = []
        for r in db.execute("SELECT filename FROM visit_request_images WHERE visit_id=? ORDER BY id", (vid,)).fetchall():
            fpath = os.path.join(folder, os.path.basename(r["filename"]))
            if not os.path.isfile(fpath):
                continue
            with open(fpath, "rb") as fh:
                raw = fh.read()
            b64 = base64.b64encode(raw).decode()
            if len(b64) >= 1400000:
                b64 = _ri_fit(raw)
            if not b64:
                continue
            fp = _ri_fp(b64)
            if fp not in st:
                todo.append((fp, b64))
        for i in range(0, len(todo), 3):
            part = todo[i:i + 3]
            try:
                code, j = _request(c["url"] + "/api/lis/req-img", c["key"], {"lisId": "v%d" % vid, "images": [b for _f, b in part]}, 90)
            except Exception:
                return
            if code != 200 or not j.get("ok") or not j.get("linked"):
                break           # السحابة ما ربطت الزيارة بعد (تنتظر دورة المزامنة القادمة)
            st.update(f for f, _b in part)
            save_pushed(vid, st)

    # 2) سحب: صور السجل ← الـLIS
    try:
        code, j = _request(c["url"] + "/api/lis/req-img-index?days=14", c["key"], None, 40)
    except Exception:
        return
    if code != 200 or not j.get("ok"):
        return
    for it in j.get("items", []):
        m = re.fullmatch(r"v(\d+)", str(it.get("lisId") or ""))
        if not m:
            continue
        vid = int(m.group(1))
        if not db.execute("SELECT 1 FROM visits WHERE id=?", (vid,)).fetchone():
            continue
        st = pushed_of(vid)
        local = set()
        for r in db.execute("SELECT filename FROM visit_request_images WHERE visit_id=?", (vid,)).fetchall():
            fpath = os.path.join(folder, os.path.basename(r["filename"]))
            if os.path.isfile(fpath):
                with open(fpath, "rb") as fh:
                    local.add(_ri_fp(base64.b64encode(fh.read()).decode()))
        for im in it.get("items", []):
            fp = str(im.get("fp") or "")
            if not fp or fp in local or fp in st:
                continue
            try:
                code2, j2 = _request(c["url"] + "/api/lis/req-img?rid=%s&n=%d" % (urllib.request.quote(str(it.get("rid"))), int(im.get("n"))), c["key"], None, 60)
            except Exception:
                return
            b64 = (j2 or {}).get("data") if code2 == 200 else None
            if not b64:
                continue
            try:
                raw = base64.b64decode(b64)
            except Exception:
                continue
            ext = "png" if raw[:4] == b"\x89PNG" else ("webp" if raw[8:12] == b"WEBP" else "jpg")
            if ext == "jpg" and raw[:2] != b"\xff\xd8":
                continue
            fn = "req_%d_%d_%s.%s" % (vid, int(time.time() * 1000), os.urandom(3).hex(), ext)
            with open(os.path.join(folder, fn), "wb") as fh:
                fh.write(raw)
            db.execute("INSERT INTO visit_request_images (visit_id, filename, created_at) VALUES (?,?,datetime('now'))", (vid, fn))
            st.add(fp)
            local.add(fp)
            save_pushed(vid, st)


# ------------------------------------------------------------------ v111: نتائج خاطئة يبلّغ عنها سجل المرضى
_fl = {"t": 0.0}


def flags_get(db):
    try:
        v = json.loads(_get(db, "ledger_flags", "[]") or "[]")
        return v if isinstance(v, list) else []
    except Exception:
        return []


def flags_pull(db):
    """يجلب البلاغات المفتوحة من السحابة ويحفظها محلياً (جرس الـLIS يقرأها). يرجع (ok, عدد الجديد)."""
    c = cfg(db)
    if not (c["enabled"] and c["url"].startswith("https://") and c["key"]):
        return False, 0
    code, j = _request(c["url"] + "/api/lis/flags", c["key"], None, 20)
    if code != 200 or not isinstance(j, dict) or not j.get("ok"):
        return False, 0
    items = []
    for x in (j.get("items") or [])[:200]:
        if not isinstance(x, dict) or not re.match(r"^v\d+$", str(x.get("lisId") or "")):
            continue
        it = {k: str(x.get(k) or "")[:300] for k in ("id", "lisId", "name", "test", "reason", "by")}
        try:
            it["at"] = int(x.get("at") or 0)
        except (TypeError, ValueError):
            it["at"] = 0
        items.append(it)
    old = {f.get("id") for f in flags_get(db)}
    _set(db, "ledger_flags", json.dumps(items, ensure_ascii=False))
    db.commit()
    return True, len([f for f in items if f["id"] not in old])


def flags_fix(db, fid, note=""):
    """المستخدم صحّح النتيجة بالـLIS: نغلق البلاغ بالسحابة ثم نعيد إرسال النتيجة المصححة (بوابة + سجل)."""
    c = cfg(db)
    fl = [f for f in flags_get(db) if f.get("id") == fid]
    if not fl:
        return False, "البلاغ غير موجود (حدّث الصفحة)."
    code, j = _request(c["url"] + "/api/lis/flags-done", c["key"], {"ids": [fid], "note": str(note or "")[:200]}, 25)
    if code != 200:
        return False, _explain(code, j)
    rest = [x for x in flags_get(db) if x.get("id") != fid]
    _set(db, "ledger_flags", json.dumps(rest, ensure_ascii=False))
    db.commit()
    vid = int(fl[0]["lisId"][1:])

    def _push():
        d2 = _db()
        try:
            try:
                import cloud_sync
                if cloud_sync.get_cfg(d2).get("enabled"):
                    cloud_sync.sync_visit(d2, vid, force=True)
            except Exception:
                pass
            try:
                with _lock:
                    sync(d2)
            except Exception:
                pass
        finally:
            d2.close()
    threading.Thread(target=_push, name="flag-resend", daemon=True).start()
    return True, "أُعيد إرسال النتيجة المصححة للسجل ✓"


_NOTES = r"""<script id="lis-notes-js">(function(){try{
if(window.top!==window.self||document.getElementById("lis-notes"))return;
var box=document.createElement("div");box.id="lis-notes";box.setAttribute("dir","rtl");
box.style.cssText="position:fixed;top:14px;left:14px;z-index:99993;display:flex;flex-direction:column;gap:8px;max-width:min(380px,92vw)";
var seen=0,ctx=null;try{seen=+localStorage.getItem("lisNotesSeen")||0}catch(e){}
if(!seen)seen=Date.now()-600000;
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
function fmt(t){try{return new Date(t).toLocaleTimeString("ar-IQ")}catch(e){return""}}
function beep(){try{ctx=ctx||new (window.AudioContext||window.webkitAudioContext)();[660,880].forEach(function(f,i){var o=ctx.createOscillator(),g=ctx.createGain();o.frequency.value=f;o.connect(g);g.connect(ctx.destination);g.gain.setValueAtTime(.15,ctx.currentTime+i*.18);g.gain.exponentialRampToValueAtTime(.001,ctx.currentTime+i*.18+.16);o.start(ctx.currentTime+i*.18);o.stop(ctx.currentTime+i*.18+.18)})}catch(e){}}
function show(n){var d=document.createElement("div");
d.style.cssText="background:#eff6ff;border:1px solid #93c5fd;color:#1e3a8a;border-radius:12px;padding:10px 12px;font:13px Tahoma,sans-serif;box-shadow:0 8px 22px rgba(0,0,0,.2);cursor:pointer";
d.innerHTML='<b>\uD83D\uDCE4 سجل المرضى طلب إعادة رفع نتيجة</b><div style="margin:2px 0">'+esc(n.name)+'</div><div style="color:'+(n.ok?"#15803d":"#b91c1c")+'">'+(n.ok?"تم رفعها للسحابة ✓":"تعذّر الرفع: "+esc(n.msg))+'</div><div style="font-size:11px;color:#64748b">'+fmt(n.at)+'</div>';
d.onclick=function(){d.remove()};box.appendChild(d);setTimeout(function(){if(d.parentNode)d.remove()},25000)}
function load(){fetch("/ledger/notes.json",{cache:"no-store"}).then(function(r){return r.json()}).then(function(j){
var its=(j.items||[]).filter(function(n){return n.at>seen});if(!its.length)return;
its.forEach(show);beep();seen=Math.max.apply(null,its.map(function(n){return n.at}));try{localStorage.setItem("lisNotesSeen",String(seen))}catch(e){}}).catch(function(){})}
function mount(){document.body.appendChild(box);load();setInterval(load,20000)}
if(document.body)mount();else document.addEventListener("DOMContentLoaded",mount);
}catch(e){}})();</script>"""


_BELL = r"""<script id="lis-flag-bell">(function(){try{
if(window.top!==window.self||document.getElementById("lis-fb"))return;
var btn=document.createElement("button");btn.id="lis-fb";btn.type="button";btn.title="نتائج خاطئة بلّغ عنها سجل المرضى";
btn.style.cssText="position:fixed;bottom:14px;right:16px;z-index:99991;display:none;align-items:center;gap:6px;background:#dc2626;color:#fff;border:0;border-radius:22px;padding:8px 14px;font:700 13px Tahoma,sans-serif;cursor:pointer;box-shadow:0 6px 18px rgba(220,38,38,.45)";
var pan=document.createElement("div");pan.id="lis-fp";pan.setAttribute("dir","rtl");
pan.style.cssText="position:fixed;bottom:60px;right:16px;z-index:99992;display:none;width:min(420px,94vw);max-height:70vh;overflow:auto;background:#fff;color:#111;border:1px solid #cbd5e1;border-radius:14px;box-shadow:0 18px 44px rgba(0,0,0,.3);padding:10px;font:13px Tahoma,sans-serif";
var last=-1,ctx=null;
function beep(){try{ctx=ctx||new (window.AudioContext||window.webkitAudioContext)();[880,660,880].forEach(function(f,i){var o=ctx.createOscillator(),g=ctx.createGain();o.frequency.value=f;o.connect(g);g.connect(ctx.destination);g.gain.setValueAtTime(.2,ctx.currentTime+i*.2);g.gain.exponentialRampToValueAtTime(.001,ctx.currentTime+i*.2+.18);o.start(ctx.currentTime+i*.2);o.stop(ctx.currentTime+i*.2+.2)})}catch(e){}}
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]})}
function fmt(t){try{return new Date(t).toLocaleString("ar-IQ")}catch(e){return""}}
function draw(items){
 btn.style.display=items.length?"flex":"none";
 btn.textContent="\uD83D\uDD14 "+items.length+" \u0646\u062A\u064A\u062C\u0629 \u062E\u0627\u0637\u0626\u0629";
 if(!items.length)pan.style.display="none";
 pan.innerHTML='<div style="font-weight:800;margin-bottom:6px">\u26A0 \u0646\u062A\u0627\u0626\u062C \u0628\u0644\u0651\u063A \u0639\u0646\u0647\u0627 \u0633\u062C\u0644 \u0627\u0644\u0645\u0631\u0636\u0649</div>'+items.map(function(f){
  return '<div style="border:1px solid #fecaca;background:#fff7f7;border-radius:10px;padding:8px 10px;margin-top:6px"><b>'+esc(f.name)+'</b>'+(f.test?' \u2014 '+esc(f.test):'')+'<div style="color:#b91c1c;margin:3px 0">\u0627\u0644\u062E\u0637\u0623: '+esc(f.reason)+'</div><div style="color:#64748b;font-size:12px">\u0645\u0646: '+esc(f.by)+' \u2014 '+fmt(f.at)+'</div><div style="display:flex;gap:6px;margin-top:6px;flex-wrap:wrap"><a href="/front-desk/visits/'+esc(String(f.lisId).slice(1))+'/results" style="background:#0f766e;color:#fff;border-radius:8px;padding:5px 10px;text-decoration:none">\u0641\u062A\u062D \u0627\u0644\u0646\u062A\u064A\u062C\u0629 \u0644\u0644\u062A\u0639\u062F\u064A\u0644</a><button data-fix="'+esc(f.id)+'" style="background:#fff;border:1px solid #0f766e;color:#0f766e;border-radius:8px;padding:5px 10px;cursor:pointer">\u2714 \u062A\u0645 \u0627\u0644\u062A\u0635\u062D\u064A\u062D \u2014 \u0623\u0639\u062F \u0627\u0644\u0625\u0631\u0633\u0627\u0644</button></div></div>'}).join("");
 if(last>=0&&items.length>last)beep();
 last=items.length}
function load(){fetch("/ledger/flags.json?refresh=1",{cache:"no-store"}).then(function(r){return r.json()}).then(function(j){draw(j.items||[])}).catch(function(){})}
btn.addEventListener("click",function(){pan.style.display=pan.style.display==="block"?"none":"block"});
pan.addEventListener("click",function(e){var b=e.target.closest("button[data-fix]");if(!b)return;if(!confirm("\u0647\u0644 \u0635\u062D\u0651\u062D\u062A \u0627\u0644\u0646\u062A\u064A\u062C\u0629 \u0648\u062D\u0641\u0638\u062A\u0647\u0627\u061F \u0633\u064F\u064A\u0639\u0627\u062F \u0625\u0631\u0633\u0627\u0644\u0647\u0627 \u0644\u0644\u0633\u062C\u0644."))return;b.disabled=true;fetch("/ledger/flags/fix",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({id:b.getAttribute("data-fix")})}).then(function(r){return r.json()}).then(function(j){alert(j.message||"");load()}).catch(function(){b.disabled=false;alert("\u062A\u0639\u0630\u0651\u0631 \u0627\u0644\u0627\u062A\u0635\u0627\u0644")})});
function mount(){document.body.appendChild(btn);document.body.appendChild(pan);load();setInterval(load,30000)}
if(document.body)mount();else document.addEventListener("DOMContentLoaded",mount);
}catch(e){}})();</script>"""


# ------------------------------------------------------------------ v225: مسار سريع مستقل
# 1) طلبات «تحديث PDF» من سجل المرضى: كانت تُنفَّذ فقط بعد نجاح المزامنة الكاملة في الدورة (30 ث + مدة المزامنة) فتتأخر أو لا تُنفَّذ.
#    الآن خيط مستقل يفحص الطلبات كل RESEND_POLL ثانية (إعداد ledger_resend_poll، الأدنى 5) ولا يتأثر بفشل بقية المزامنة.
# 2) قاموس الاختصارات: يتزامن مع السحابة (سجل المرضى) بالاتجاهين، الأحدث يفوز، الحذف يصل بعلامة حذف.
RESEND_POLL = 10
_RS = {"lock": threading.Lock(), "err": "", "err_t": 0.0, "ok_t": 0.0, "n": 0}
_WAKE = threading.Event()
_AB = {"err": "", "ok_t": 0.0, "n_in": 0, "n_out": 0}


def abbr_kick():
    """يُستدعى بعد أي تعديل محلي على القاموس لرفعه فوراً (بدل انتظار الدورة)."""
    _WAKE.set()


def resend_fast(db):
    """ينفّذ طلبات «إعادة رفع/تحديث PDF» الواردة من سجل المرضى فوراً. يرجع عدد ما نُفّذ."""
    c = cfg(db)
    if not (c["enabled"] and c["url"].startswith("https://") and c["key"]):
        return 0
    if not _RS["lock"].acquire(blocking=False):
        return 0
    try:
        try:
            code, j = _request(c["url"] + "/api/lis/resend", c["key"], None, 15)
        except Exception as e:
            _RS["err"], _RS["err_t"] = "تعذّر الاتصال: %s" % _redact(e), time.time()
            return 0
        ids = [x for x in (j.get("ids") or []) if re.fullmatch(r"v\d+", str(x))] if code == 200 else []
        if not ids:
            return 0
        done, first_err = [], ""
        for x in ids[:10]:
            vid = int(x[1:])
            if not db.execute("SELECT 1 FROM visits WHERE id=?", (vid,)).fetchone():
                done.append(x)
                continue
            try:
                portal_mark_revoked(vid, False)
                _st_set(vid, pdf_h="")          # v226: طلب صريح = تجاهل نسخة PDF المحفوظة محلياً وتوليد جديد بالتصميم الحالي
                ok, msg = _push_visit(db, vid)
            except Exception as e:
                ok, msg = False, "%s: %s" % (type(e).__name__, _redact(e))
            _note_add(db, vid, ok, "" if ok else msg)
            if ok:
                done.append(x)
            else:
                first_err = first_err or str(msg)
        if done:
            try:
                _request(c["url"] + "/api/lis/resend-done", c["key"], {"ids": done}, 15)
            except Exception:
                pass
            _RS["ok_t"], _RS["n"] = time.time(), _RS["n"] + len(done)
        if first_err:
            _RS["err"], _RS["err_t"] = first_err[:200], time.time()
        else:
            _RS["err"] = ""
        return len(done)
    finally:
        _RS["lock"].release()


def _abbr_tables(db):
    db.execute("CREATE TABLE IF NOT EXISTS abbr_dict (id INTEGER PRIMARY KEY AUTOINCREMENT, field TEXT NOT NULL DEFAULT '*', "
               "code TEXT NOT NULL DEFAULT '', glyph TEXT NOT NULL DEFAULT '', meaning TEXT NOT NULL, image TEXT, "
               "uses INTEGER NOT NULL DEFAULT 0, UNIQUE(field, code, glyph))")
    cols = [r[1] for r in db.execute("PRAGMA table_info(abbr_dict)").fetchall()]
    if "upd" not in cols:
        db.execute("ALTER TABLE abbr_dict ADD COLUMN upd INTEGER NOT NULL DEFAULT 0")
        db.execute("UPDATE abbr_dict SET upd=? WHERE upd=0", (int(time.time() * 1000),))
    db.execute("CREATE TABLE IF NOT EXISTS abbr_dict_del (k TEXT PRIMARY KEY, t INTEGER NOT NULL)")


def _abbr_k(field, code, glyph):
    return "|".join([(field or "*").strip().lower() or "*", (code or "").strip().lower(), (glyph or "").strip()])


def abbr_sync(db):
    """يزامن abbr_dict مع السحابة. الصور تبقى محلية (لا تُرفع). يرجع (واردة، صادرة)."""
    c = cfg(db)
    if not (c["enabled"] and c["url"].startswith("https://") and c["key"]):
        return 0, 0
    _abbr_tables(db)
    code, j = _request(c["url"] + "/api/lis/abbr", c["key"], None, 20)
    if code != 200 or not (j or {}).get("ok"):
        _AB["err"] = "HTTP %s" % code
        return 0, 0
    cloud = {}
    for it in (j.get("items") or []):
        if isinstance(it, dict) and it.get("k"):
            cloud[str(it["k"])] = it
    local = {}
    for r in db.execute("SELECT id, field, code, glyph, meaning, upd FROM abbr_dict").fetchall():
        local[_abbr_k(r["field"], r["code"], r["glyph"])] = r
    tomb = {r["k"]: int(r["t"]) for r in db.execute("SELECT k, t FROM abbr_dict_del").fetchall()}
    push, n_in = [], 0
    for k, it in cloud.items():
        t = int(it.get("t") or 0)
        lrow = local.get(k)
        lt = max(int(lrow["upd"]) if lrow else 0, tomb.get(k, 0))
        if t > lt:                                                   # السحابة أحدث ← طبّق محلياً
            if it.get("del"):
                if lrow:
                    db.execute("DELETE FROM abbr_dict WHERE id=?", (lrow["id"],))
                db.execute("INSERT OR REPLACE INTO abbr_dict_del(k, t) VALUES(?,?)", (k, t))
                n_in += 1
            else:
                fld, cd, gl, mn = (it.get("field") or "*"), (it.get("code") or ""), (it.get("glyph") or ""), (it.get("meaning") or "").strip()
                if not mn or not (cd or gl):
                    continue
                if lrow:
                    db.execute("UPDATE abbr_dict SET meaning=?, upd=? WHERE id=?", (mn, t, lrow["id"]))
                else:
                    db.execute("INSERT OR IGNORE INTO abbr_dict(field, code, glyph, meaning, upd) VALUES(?,?,?,?,?)", (fld, cd, gl, mn, t))
                db.execute("DELETE FROM abbr_dict_del WHERE k=?", (k,))
                n_in += 1
        elif t < lt:                                                 # المحلي أحدث ← ارفعه
            if k in tomb and tomb[k] >= (int(lrow["upd"]) if lrow else 0):
                push.append({"k": k, "del": True, "t": tomb[k]})
            elif lrow:
                push.append({"k": k, "field": lrow["field"], "code": lrow["code"], "glyph": lrow["glyph"], "meaning": lrow["meaning"], "t": int(lrow["upd"])})
    for k, lrow in local.items():                                    # غير موجود بالسحابة
        if k not in cloud:
            push.append({"k": k, "field": lrow["field"], "code": lrow["code"], "glyph": lrow["glyph"], "meaning": lrow["meaning"], "t": int(lrow["upd"]) or int(time.time() * 1000)})
    for k, t in tomb.items():
        if k not in cloud:
            push.append({"k": k, "del": True, "t": t})
    db.commit()
    n_out = 0
    for i in range(0, len(push), 300):
        part = push[i:i + 300]
        code2, j2 = _request(c["url"] + "/api/lis/abbr", c["key"], {"items": part}, 25)
        if code2 == 200 and (j2 or {}).get("ok"):
            n_out += len(part)
        else:
            _AB["err"] = "HTTP %s" % code2
            break
    else:
        _AB["err"] = ""
    _AB["ok_t"], _AB["n_in"], _AB["n_out"] = time.time(), _AB["n_in"] + n_in, _AB["n_out"] + n_out
    return n_in, n_out



# ------------------------------------------------------------------ v228: ترويسة التقرير (H5 + ألوان + العنوان السفلي) تتزامن بين الـLIS وسجل المرضى
# الأحدث يفوز: كل جهة تحتفظ بوقت آخر تعديل؛ أول مزامنة: لو السحابة فيها إعداد من السجل يُطبَّق، وإلا يُرفع ما بالـLIS.
_HDR_MAP = (("style", "report_header_style"), ("accent", "report_header_accent"), ("subtitle", "report_header_subtitle"),
            ("logo_pos", "logo_position"), ("logo_w", "logo_width"), ("title_size", "lab_title_font_size"),
            ("lh_size", "letterhead_font_size"), ("lh_family", "letterhead_font_family"),
            ("band_show", "h5_band_show"), ("band_text", "h5_band_text"), ("c_name", "h5_c_name"), ("c_band", "h5_c_band"),
            ("c_band_text", "h5_c_band_text"), ("c_doc_title", "h5_c_doc_title"), ("c_doc_name", "h5_c_doc_name"),
            ("c_doc_text", "h5_c_doc_text"), ("c_doc_eng", "h5_c_doc_eng"), ("c_line", "h5_c_line"), ("font", "h5_font_family"),
            ("sub_size", "h5_sub_size"), ("band_size", "h5_band_size"), ("logo_side", "h5_logo_side"), ("accred_show", "h5_accred_show"),
            ("f_text", "footer_addr_text"), ("f_size", "footer_addr_size"), ("f_family", "footer_addr_family"),
            ("f_color", "footer_addr_color"), ("f_accent", "footer_addr_accent"))
_HDR_NUM = {"logo_w", "title_size", "lh_size", "sub_size", "band_size", "f_size"}
_HDR_BOOL = {"band_show", "accred_show"}
_HDR = {"err": "", "ok_t": 0.0}


def _hdr_accred_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "uploads")


_HDR_DEF = {"report_header_style": "default", "report_header_accent": "#4FB6E8", "logo_position": "right", "logo_width": "100",
            "lab_title_font_size": "20", "letterhead_font_size": "12", "letterhead_font_family": "Segoe UI, Tahoma, Arial, sans-serif",
            "h5_band_show": "1", "h5_band_text": "SPECIALIZED HEMATOLOGY LAB", "h5_c_name": "#1F4E99", "h5_c_band": "#1B7A8C",
            "h5_c_band_text": "#FFFFFF", "h5_c_doc_title": "#9B1C1C", "h5_c_doc_name": "#1F3B7A", "h5_c_doc_text": "#14213D",
            "h5_c_doc_eng": "#1F3B7A", "h5_c_line": "#1F4E99", "h5_sub_size": "16", "h5_band_size": "13", "h5_logo_side": "left",
            "h5_accred_show": "0", "footer_addr_size": "14", "footer_addr_accent": "#C0392B"}
_HDR_MAYBE_EMPTY = {"subtitle", "band_text", "f_text", "f_family", "f_color", "font"}


def _hdr_build(db):
    cfg_ = {}
    for k, sk in _HDR_MAP:
        v = _get(db, sk, _HDR_DEF.get(sk, ""))
        v = "" if v is None else str(v)
        if v == "" and k not in _HDR_MAYBE_EMPTY and sk in _HDR_DEF:
            v = _HDR_DEF[sk]
        if k in _HDR_NUM:
            if v.strip().lstrip("-").isdigit():
                cfg_[k] = int(v)
        elif k in _HDR_BOOL:
            cfg_[k] = 1 if v == "1" else 0
        else:
            cfg_[k] = v
    cfg_["accred"] = ""
    p = _get(db, "h5_accred_path", "") or ""
    if p:
        fp = os.path.join(_hdr_accred_dir(), os.path.basename(p))
        try:
            if os.path.isfile(fp) and os.path.getsize(fp) <= 180000:
                ext = fp.rsplit(".", 1)[-1].lower()
                mime = {"png": "png", "jpg": "jpeg", "jpeg": "jpeg", "gif": "gif", "webp": "webp"}.get(ext)
                if mime:
                    with open(fp, "rb") as fh:
                        cfg_["accred"] = "data:image/%s;base64,%s" % (mime, base64.b64encode(fh.read()).decode("ascii"))
        except Exception:
            pass
    return cfg_


def _hdr_hash(c_):
    return hashlib.sha1(json.dumps(c_, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _hdr_apply(db, cloud):
    for k, sk in _HDR_MAP:
        if k not in cloud:
            continue
        v = cloud[k]
        if k in _HDR_BOOL:
            v = "1" if v else "0"
        _set(db, sk, str(v))
    if "accred" in cloud:
        a = cloud.get("accred") or ""
        m = re.fullmatch(r"data:image/(png|jpeg|jpg|gif|webp);base64,([A-Za-z0-9+/=]+)", a)
        d = _hdr_accred_dir()
        if m:
            ext = "jpg" if m.group(1) == "jpeg" else m.group(1)
            os.makedirs(d, exist_ok=True)
            for oe in ("png", "jpg", "jpeg", "gif", "webp", "svg"):
                op = os.path.join(d, "accred_logo." + oe)
                if os.path.exists(op):
                    try:
                        os.remove(op)
                    except OSError:
                        pass
            with open(os.path.join(d, "accred_logo." + ext), "wb") as fh:
                fh.write(base64.b64decode(m.group(2)))
            _set(db, "h5_accred_path", "uploads/accred_logo." + ext)
        elif a == "":
            op = _get(db, "h5_accred_path", "") or ""
            if op:
                fp = os.path.join(d, os.path.basename(op))
                if os.path.exists(fp):
                    try:
                        os.remove(fp)
                    except OSError:
                        pass
            _set(db, "h5_accred_path", "")


def hdr_sync(db):
    """يزامن إعدادات الترويسة مع السحابة. يرجع 'in' لو طُبّق إعداد من السجل، 'out' لو رُفع إعداد الـLIS، '' لا تغيير."""
    c = cfg(db)
    if not (c["enabled"] and c["url"].startswith("https://") and c["key"]):
        return ""
    code, j = _request(c["url"] + "/api/lis/hdr", c["key"], None, 20)
    if code != 200 or not (j or {}).get("ok"):
        _HDR["err"] = "HTTP %s" % code
        return ""
    cloud, ct = j.get("cfg"), int(j.get("t") or 0)
    cur = _hdr_build(db)
    h = _hdr_hash(cur)
    last_h = _get(db, "hdr_last_hash", "") or ""
    try:
        lt = int(_get(db, "hdr_cfg_t", "0") or 0)
    except ValueError:
        lt = 0
    res = ""
    if not last_h:                       # أول مرة بهذا الجهاز
        if cloud:
            _hdr_apply(db, cloud)
            lt, res = ct, "in"
        else:
            lt = int(time.time() * 1000)
    elif h != last_h:                    # تعديل محلي بالـLIS منذ آخر مزامنة
        lt = int(time.time() * 1000)
    if res != "in" and ct > lt and cloud:
        _hdr_apply(db, cloud)
        lt, res = ct, "in"
    elif res != "in" and (lt > ct or (not cloud)):
        code2, j2 = _request(c["url"] + "/api/lis/hdr", c["key"], {"cfg": cur, "t": lt}, 25)
        if code2 == 200 and (j2 or {}).get("ok"):
            res = "out"
        else:
            _HDR["err"] = "HTTP %s" % code2
            return ""
    _set(db, "hdr_cfg_t", str(lt))
    _set(db, "hdr_last_hash", _hdr_hash(_hdr_build(db)))
    try:
        db.commit()
    except Exception:
        pass
    _HDR["err"], _HDR["ok_t"] = "", time.time()
    return res


def _fast_loop():
    time.sleep(8)
    last_abbr = 0.0
    while True:
        poll = RESEND_POLL
        try:
            db = _db()
            try:
                try:
                    poll = max(5, min(60, int(_get(db, "ledger_resend_poll", str(RESEND_POLL)) or RESEND_POLL)))
                except Exception:
                    poll = RESEND_POLL
                if cfg(db)["enabled"]:
                    try:
                        resend_fast(db)
                    except Exception as e:
                        _RS["err"], _RS["err_t"] = "%s: %s" % (type(e).__name__, _redact(e)), time.time()
                    if _WAKE.is_set() or time.time() - last_abbr >= 20:
                        _WAKE.clear()
                        last_abbr = time.time()
                        try:
                            abbr_sync(db)
                        except Exception as e:
                            _AB["err"] = "%s: %s" % (type(e).__name__, _redact(e))
                        try:
                            hdr_sync(db)   # v228
                        except Exception as e:
                            _HDR["err"] = "%s: %s" % (type(e).__name__, _redact(e))
            finally:
                db.close()
        except Exception:
            pass
        _WAKE.wait(poll)


def start():
    if _started["v"]:
        return
    _started["v"] = True
    threading.Thread(target=_loop, name="ledger-sync", daemon=True).start()
    threading.Thread(target=_fast_loop, name="ledger-fast", daemon=True).start()   # v225
    # v248: أي cloud_sync.trigger() (يُستدعى بعد كل حفظ نتيجة) يوقظ أيضاً دورة السجل فوراً — بدون تعديل مواضع الاستدعاء
    try:
        import cloud_sync as _cs
        if not getattr(_cs, '_v248_wrapped', False):
            _orig = _cs.trigger
            def _trg(*a, **k):
                try:
                    _MAIN_WAKE.set()
                except Exception:
                    pass
                return _orig(*a, **k)
            _cs.trigger = _trg
            _cs._v248_wrapped = True
    except Exception:
        pass


_BADGE = ('<script id="lis-ledger-badge">(function(){try{if(window.top!==window.self||document.getElementById("lis-lg"))return;'
          'var d=document.createElement("a");d.id="lis-lg";d.href="/ledger";d.title="مزامنة السجل السحابي";'
          'd.style.cssText="position:fixed;bottom:10px;left:8px;z-index:99990;display:none;align-items:center;gap:6px;background:#fff;border:1px solid #cbd5e1;border-radius:20px;padding:3px 10px;font:12px Tahoma,sans-serif;color:#334155;text-decoration:none;box-shadow:0 1px 6px #0002";'
          'var st=document.createElement(\"style\");st.textContent=\"@media print{#lis-lg{display:none!important}}\";(document.head||document.documentElement).appendChild(st);'
          'var c={g:"#16a34a",y:"#eab308",r:"#dc2626"};'
          'function u(){fetch("/ledger/status",{cache:"no-store"}).then(function(r){return r.json()}).then(function(j){'
          'if(j.hide){d.style.display="none";return}d.style.display="flex";'
          'd.innerHTML="<span style=\\"width:10px;height:10px;border-radius:50%;background:"+(j.enabled?c[j.color]:"#94a3b8")+"\\"></span>"+j.label;d.title=j.detail||""}).catch(function(){})}'
          'document.addEventListener("DOMContentLoaded",function(){document.body.appendChild(d);u();setInterval(u,15000)});'
          'if(document.body){document.body.appendChild(d);u();setInterval(u,15000)}}catch(e){}})();</script>')


def status():
    now = time.time()
    if _st["syncing"]:
        return "y", "جاري المزامنة…", ""
    if _st["err"]:
        return "r", "السحابة: غير متصل", _st["err"]
    if _st["ok_t"] and now - _st["ok_t"] < INTERVAL * 3:
        lbl = "السحابة: متزامن ✓" + (" • %d واردة من السجل" % _st["incoming"] if _st.get("incoming") else "")
        det = time.strftime("آخر مزامنة %H:%M:%S", time.localtime(_st["ok_t"]))
        if _RS["err"] and now - _RS["err_t"] < 600:
            det += " | تحديث PDF من السجل فشل: " + _RS["err"]
        if _AB["err"]:
            det += " | القاموس: " + _AB["err"]
        return ("y" if (_st.get("incoming") or (_RS["err"] and now - _RS["err_t"] < 600)) else "g"), lbl, det
    return "y", "بانتظار المزامنة…", ""


# ------------------------------------------------------------------ web page + routes
_PAGE = r'''<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ربط السجل السحابي</title><style>
body{margin:0;font-family:Tahoma,"Segoe UI",sans-serif;background:#f4f8f7;color:#16302b;padding:18px}
.c{max-width:640px;margin:auto;background:#fff;border:1px solid #d6e4e1;border-radius:14px;padding:20px}
h2{margin:0 0 6px}label{display:block;margin:14px 0 4px;font-weight:700}
input[type=text],input[type=password]{width:100%;padding:10px;border:1px solid #b9cfcb;border-radius:9px;font-size:15px;direction:ltr;box-sizing:border-box}
button{padding:10px 16px;border:0;border-radius:9px;background:#0f766e;color:#fff;font-size:15px;cursor:pointer;margin:6px 4px 0 0}
button.g{background:#64748b}.m{margin-top:14px;padding:10px;border-radius:9px;background:#eef6f5;white-space:pre-wrap;min-height:20px}
.s{font-size:13px;color:#475569;margin-top:10px;line-height:1.8}a{color:#0f766e}</style></head><body><div class="c">
<h2>☁ ربط «سجل المرضى السحابي»</h2>
<div class="s">يدفع الزيارات والمبالغ للسحابة كل دقيقتين لتظهر على الموبايل. بيانات المرضى والحسابات فقط.</div>
<label>رابط السحابة</label><input type="text" id="u" placeholder="https://lab-ledger.xxxx.workers.dev" value="__URL__">
<label>مفتاح الربط (LIS_KEY) <span style="font-weight:400;color:#64748b">__HAS__</span></label><input type="password" id="k" placeholder="اتركه فارغاً للإبقاء على المحفوظ" autocomplete="off">
<label><input type="checkbox" id="e" __EN__> تفعيل المزامنة التلقائية</label>
<div><button id="sv">حفظ</button><button id="ts" class="g">اختبار الاتصال</button><button id="sy" class="g">مزامنة الآن</button><button id="bf" class="g">رفع آخر 30 يوم</button><button id="bo" class="g">رفع كل بيانات LIS (سنة)</button><button id="io" class="g">استيراد بيانات السجل القديمة (سنة)</button></div>
<div style="margin-top:10px"><button id="pg" class="g">رفع النتائج الناقصة للسحابة الآن</button><button id="ps" class="g">حالة النتائج</button></div>
<div class="m" id="r">__STAT__</div>
<h3 style="margin:18px 0 6px">مرضى أُدخلوا بالسجل (واردون للـLIS) <button id="ia" class="g" style="padding:4px 10px;font-size:13px">استيراد الكل</button></h3><div id="ii" class="s">جاري التحميل…</div>
<h3 style="margin:18px 0 6px">دفعات أُدخلت من السجل (بانتظار اعتمادك)</h3><div id="pp" class="s">جاري التحميل…</div>
<div class="s">فتح السجل: <a href="__URL__" target="_blank">__URL__</a></div></div>
<script>
var $=function(i){return document.getElementById(i)};
function post(p,b){return fetch(p,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(b||{})}).then(function(r){return r.json()})}
function body(){return {url:$("u").value,key:$("k").value,enabled:$("e").checked}}
function run(p,b,w){$("r").textContent=w;post(p,b).then(function(j){$("r").textContent=j.message||j.error||"تم"}).catch(function(e){$("r").textContent="فشل: "+e})}
$("sv").onclick=function(){run("/ledger/save",body(),"جاري الحفظ…")};
$("pg").onclick=function(){post("/ledger/save",body()).then(function(){run("/ledger/portal-guard",{},"جاري البدء…")})};
$("ps").onclick=function(){run("/ledger/portal-status",{},"جاري القراءة…")};
$("ts").onclick=function(){post("/ledger/save",body()).then(function(){run("/ledger/test",{},"جاري الاختبار…")})};
$("sy").onclick=function(){post("/ledger/save",body()).then(function(){run("/ledger/sync",{days:3},"جاري المزامنة…")})};
$("bf").onclick=function(){post("/ledger/save",body()).then(function(){run("/ledger/sync",{days:30,force:true},"جاري رفع 30 يوم…")})};
$("bo").onclick=function(){post("/ledger/save",body()).then(function(){run("/ledger/sync",{days:365,force:true},"جاري رفع بيانات سنة كاملة… قد ياخذ دقائق")})};
$("io").onclick=function(){if(!confirm("سيُستورد للـLIS كل ما أُدخل بالسجل خلال آخر سنة ولم يصل للـLIS. متأكد؟"))return;post("/ledger/save",body()).then(function(){run("/ledger/import",{old:true,days:365},"جاري الاستيراد… قد ياخذ دقائق")})};
function esc(t){return String(t).replace(/[&<>"]/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function lp(){post("/ledger/pending",{}).then(function(j){if(!j.ok){$("pp").textContent=j.message||"تعذّر التحميل";return}
if(!j.items.length){$("pp").textContent="لا توجد دفعات معلّقة ✓";return}
$("pp").innerHTML=j.items.map(function(i){return '<div style="padding:8px;border:1px solid #d6e4e1;border-radius:9px;margin:6px 0">'+esc(i.name)+' — <b>'+i.diff+'</b> د.ع ('+esc(i.date)+') <button data-id="'+esc(i.lisId)+'">اعتماد</button></div>'}).join("");
Array.prototype.forEach.call($("pp").querySelectorAll("button"),function(b){b.onclick=function(){b.disabled=true;post("/ledger/approve",{lisId:b.getAttribute("data-id")}).then(function(j){$("r").textContent=j.message;lp()})}})}).catch(function(){$("pp").textContent="تعذّر التحميل"})}
function li(){post("/ledger/incoming",{}).then(function(j){if(!j.ok){$("ii").textContent=j.message||"تعذّر التحميل";return}
if(!j.items.length){$("ii").textContent="لا يوجد مرضى جدد بالسجل ✓";return}
$("ii").innerHTML=j.items.map(function(i){var bad=i.unmatched.length?'<div style="color:#b91c1c">لم تُطابَق: '+esc(i.unmatched.join("، "))+'</div>':"";
return '<div style="padding:8px;border:1px solid #d6e4e1;border-radius:9px;margin:6px 0"><b>'+esc(i.name)+'</b> — '+esc(i.date)+(i.priceType==="lab"?" (مختبر: "+esc(i.refDoctor)+")":(i.refDoctor?" (د. "+esc(i.refDoctor)+")":""))+'<div>'+esc(i.tests)+'</div>'+bad+'<div>واصل: <b>'+i.paid+'</b> <button data-d="'+esc(i.date)+'" data-r="'+esc(i.rowId)+'">استيراد</button> <button class="g" data-s="1" data-d="'+esc(i.date)+'" data-r="'+esc(i.rowId)+'">تجاهل</button></div></div>'}).join("");
Array.prototype.forEach.call($("ii").querySelectorAll("button"),function(b){b.onclick=function(){b.disabled=true;post(b.getAttribute("data-s")?"/ledger/skip":"/ledger/import",{date:b.getAttribute("data-d"),rowId:b.getAttribute("data-r")}).then(function(j){$("r").textContent=j.message;li()})}})}).catch(function(){$("ii").textContent="تعذّر التحميل"})}
$("ia").onclick=function(){$("ia").disabled=true;$("r").textContent="جاري الاستيراد…";post("/ledger/import",{all:true}).then(function(j){$("r").textContent=j.message;$("ia").disabled=false;li()})};
li();lp();
</script></body></html>'''



# ------------------------------------------------------------------ v137: حاسبة INR بلوحة إدخال النتائج
_INR_JS = r"""<script id="lis-inr-js">(function(){try{
var all=[].slice.call(document.querySelectorAll('[data-param-name]'));
if(!all.length||window.__lisInr)return;window.__lisInr=1;
function nm(s){return (s||'').toLowerCase().replace(/[^a-z0-9]/g,'');}
var CTL={ptcontrol:1,mnpt:1,ptcontrolmnpt:1,controlpt:1,ptmnpt:1};
var groups={};
all.forEach(function(el){var m=(el.name||'').match(/^(ot\d+)_/);if(!m)return;(groups[m[1]]=groups[m[1]]||[]).push(el);});
var cfg={isi:'',mnpt:''},bars=[];
function post(u,b){return fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},credentials:'same-origin',body:JSON.stringify(b)}).then(function(r){return r.json();});}
var saveT=null;function saveCfg(){clearTimeout(saveT);saveT=setTimeout(function(){post('/api/inr-settings',cfg).catch(function(){});},600);}
function num(v){v=parseFloat(String(v==null?'':v).replace(',','.'));return isNaN(v)?null:v;}
Object.keys(groups).forEach(function(k){
 var g=groups[k],pt=null,ctl=null,inr=null,combo=null,has=false;
 g.forEach(function(el){var n=nm(el.getAttribute('data-param-name'));
  if(n==='pt')pt=el;else if(CTL[n])ctl=el;else if(n==='inr')inr=el;else if(n==='ptinr'||n==='inrpt'||n==='prothrombintime')combo=el;});
 if(!(pt||inr||combo))return;
 var anchor=(inr||pt||combo);var host=anchor.closest('.form-field')||anchor.parentNode;
 var bar=document.createElement('div');bar.className='lis-inr-bar';bar.dir='rtl';
 bar.style.cssText='margin:6px 0;padding:8px 10px;border:1px solid #93c5fd;background:#eff6ff;border-radius:10px;font-size:13px;display:flex;flex-wrap:wrap;gap:8px;align-items:center';
 var ready=!!(pt&&inr);
 if(ready){
  bar.innerHTML='<b>INR</b> = (PT ÷ Control)<sup>ISI</sup> &nbsp; <label>ISI للكت: <input type="text" class="i-isi" dir="ltr" style="width:70px" placeholder="1.1"></label>'
   +(ctl?'':' <label>Control (MNPT): <input type="text" class="i-mn" dir="ltr" style="width:70px" placeholder="13"></label>')
   +' <span class="i-out" dir="ltr" style="font-weight:700;color:#0f172a"></span>'
   +' <button type="button" class="i-re btn small secondary" style="padding:2px 8px;font-size:11px">↻ إعادة الحساب التلقائي</button>'
   +' <span class="muted" style="font-size:11px">تقدر تكتب INR يدوياً — ما ينكتب فوق تعديلك</span>';
 }else{
  bar.innerHTML='<b>INR</b> — هذا التحليل ما عنده حقول PT و INR منفصلة. <button type="button" class="i-mk btn small secondary" style="padding:2px 10px">➕ إنشاء حقول PT / PT Control / INR</button> <span class="i-msg"></span>';
 }
 host.parentNode.insertBefore(bar,host);
 var st={manual:0};
 if(!ready){
  bar.querySelector('.i-mk').onclick=function(){
   var m=(anchor.name||'').match(/^ot(\\d+)_/);if(!m)return;
   if(!confirm('سيتم إنشاء/إعادة تسمية حقول هذا التحليل (PT, PT Control, INR) وإعادة تحميل الصفحة. المتابعة؟'))return;
   post('/api/inr-create',{ot_id:parseInt(m[1],10)}).then(function(r){
    if(r&&r.ok)location.reload();else bar.querySelector('.i-msg').textContent=(r&&r.error)||'فشل';
   }).catch(function(){bar.querySelector('.i-msg').textContent='فشل الاتصال';});
  };
  return;
 }
 var iIsi=bar.querySelector('.i-isi'),iMn=bar.querySelector('.i-mn'),out=bar.querySelector('.i-out');
 bars.push({isi:iIsi,mn:iMn});
 if(inr.value!=='')st.manual=1;
 function calc(){
  var p=num(pt.value),c=ctl?num(ctl.value):num(iMn&&iMn.value),i=num(iIsi.value),v=null;
  if(p&&c&&i&&p>0&&c>0&&i>0)v=Math.pow(p/c,i);
  out.textContent=(v===null)?'':('المحسوب: '+v.toFixed(2));
  if(v!==null&&!st.manual&&inr.value!==v.toFixed(2)){inr.value=v.toFixed(2);inr.dispatchEvent(new Event('input',{bubbles:true}));}
  return v;
 }
 function later(){setTimeout(calc,30);}
 pt.addEventListener('input',later);if(ctl)ctl.addEventListener('input',later);
 inr.addEventListener('input',function(e){if(!e.isTrusted)return;if(inr.value.trim()==='')st.manual=0;else st.manual=1;later();});
 iIsi.addEventListener('input',function(){cfg.isi=iIsi.value.trim().replace(',','.');bars.forEach(function(b){if(b.isi!==iIsi)b.isi.value=iIsi.value;});saveCfg();later();});
 if(iMn)iMn.addEventListener('input',function(){cfg.mnpt=iMn.value.trim().replace(',','.');saveCfg();later();});
 bar.querySelector('.i-re').onclick=function(){st.manual=0;inr.value='';var v=calc();if(v===null)out.textContent='أدخل PT و ISI أولاً';};
 bar._calc=calc;
});
fetch('/api/inr-settings',{credentials:'same-origin'}).then(function(r){return r.json();}).then(function(c){
 cfg.isi=c.isi||'';cfg.mnpt=c.mnpt||'';
 bars.forEach(function(b){if(b.isi)b.isi.value=cfg.isi;if(b.mn)b.mn.value=cfg.mnpt;});
 setTimeout(function(){[].forEach.call(document.querySelectorAll('.lis-inr-bar'),function(b){if(b._calc)b._calc();});},120);
}).catch(function(){});
}catch(e){}})();</script>"""

# ------------------------------------------------------------------ v126: تقرير فارغ
def _blank_btn(page_html):
    """يضيف زر «طباعة تقرير فارغ» بجانب أزرار الزيارة (قبل زر التقرير الشامل) بأي صفحة فيها رابط print/full-report. أي فشل = لا شي."""
    try:
        # v268: الزر يظهر فقط بصفحة الزيارة (إدخال النتائج) وليس بقوائم النتائج/الطلبات/تاريخ المريض
        from flask import request as _rq
        if not re.fullmatch(r"/front-desk/visits/\d+/results/?", _rq.path or ""):
            return ""
        m = re.search(r"/front-desk/visits/(\d+)/print/full-report", page_html)
        if not m or "lisBlankBtn" in page_html:
            return ""
        return ("<script>(function(){try{if(document.getElementById('lisBlankBtn'))return;var vid=%s;"
                "var el=document.querySelector('a[href*=\"/print/full-report\"],[onclick*=\"/print/full-report\"],[data-href*=\"/print/full-report\"]');"
                "if(!el)return;var b=document.createElement('a');b.id='lisBlankBtn';b.className=el.className;b.href='/front-desk/visits/'+vid+'/print/blank-report';"
                "b.target='_blank';b.style.cssText=el.style.cssText;b.textContent='\\uD83D\\uDCC4 \\u0637\\u0628\\u0627\\u0639\\u0629 \\u062A\\u0642\\u0631\\u064A\\u0631 \\u0641\\u0627\\u0631\\u063A';"
                "el.parentNode.insertBefore(b,el);"
                "var c=document.createElement('a');c.id='lisBlankCbc';c.className=el.className;c.href='#';c.style.cssText=el.style.cssText;c.textContent='\\uD83E\\uDE78 \\u062A\\u0642\\u0631\\u064A\\u0631 \\u0641\\u0627\\u0631\\u063A CBC';"
                "c.onclick=function(ev){ev.preventDefault();var u='/front-desk/visits/'+vid+'/print/blank-report?preset=cbc';"
                "var f=document.createElement('iframe');f.style.cssText='position:fixed;right:0;bottom:0;width:1px;height:1px;border:0;opacity:0';f.src=u;f.onload=function(){setTimeout(function(){try{f.contentWindow.focus();f.contentWindow.print();}catch(e){window.open(u,'_blank');}setTimeout(function(){try{f.remove();}catch(e){}},90000);},500);};document.body.appendChild(f);};"
                "el.parentNode.insertBefore(c,el);}catch(e){}})();</script>") % m.group(1)
    except Exception:
        return ""


_BLANK_TPL = """<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>{{ (info.get("name") or "").strip() or "Blank Report" }}</title>
<style>
 body{margin:0;background:#e5e7eb;font-family:'Times New Roman','Segoe UI',Tahoma,Arial,sans-serif}
 .bar{position:sticky;top:0;background:#0f172a;color:#fff;padding:8px 12px;display:flex;gap:10px;align-items:center;z-index:5}
 .bar b{flex:1;font-size:14px}.bar button{background:#15803d;color:#fff;border:0;border-radius:8px;padding:7px 16px;font:inherit;cursor:pointer}
 .bar button.o{background:#334155}
 .pnl{background:#fff;border-bottom:1px solid #94a3b8;padding:10px 14px;font:13px Tahoma,Arial;display:none;direction:rtl}
 .pnl.on{display:block}
 .pnl .grp{margin-bottom:8px}.pnl .grp>b{display:block;margin-bottom:4px;color:#0f172a}
 .pnl label{display:inline-block;margin:2px 12px 2px 0;white-space:nowrap}
 .pnl input[type=number]{width:60px}
 .pnl button{background:#1d4ed8;color:#fff;border:0;border-radius:7px;padding:5px 12px;font:inherit;cursor:pointer;margin-left:6px}
 .pnl button.o{background:#64748b}
 /* v143: الترويسة مطابقة لتقارير مصمم التقارير (لافتة + دكاترة + شعار) والعنوان بالأسفل */
 .page{width:210mm;min-height:297mm;box-sizing:border-box;margin:12px auto;background:#fff;padding:10mm 10mm 22mm;box-shadow:0 6px 24px rgba(0,0,0,.25);position:relative;color:#14213D}
 .lab-title-box{text-align:center;margin:0 auto 10px;border:2px solid var(--lc,#26529C);border-radius:20px;padding:5px 14px;max-width:480px;color:var(--lc,#26529C);font-weight:700;font-size:var(--ls,17px)}
 .lab-title-box.nofr{border-color:transparent}
 .sub{text-align:center;font-size:13px;color:#444;margin:0 0 6px}
 .logo-center-row{text-align:center;margin-bottom:8px}.logo-center-row:empty{display:none}
 .lg{flex:0 0 auto;display:flex;align-items:center;justify-content:center}.lg img{width:{{ logo_width or 100 }}px;height:auto}
 .lg.l{order:-1}
 .doctors-row{display:flex;direction:ltr;align-items:flex-start;justify-content:space-between;border-bottom:2px solid #333;padding-bottom:8px;margin-bottom:10px;gap:4px}
 .docs{flex:1;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px 16px;align-items:start;font-family:{{ letterhead_font_family|default("'Segoe UI', Tahoma, Arial, sans-serif")|safe }}}
 .docs .c{text-align:center;line-height:1.4;font-size:{{ letterhead_font_size or 14 }}px}
 .docs .d,.docs .e{white-space:nowrap;display:table;margin:0 auto;transform-origin:0 0}
 .docs .t{color:#7A1F1F;font-weight:700}.docs .n{color:#1F3B7A;font-weight:700}.docs .d{color:#1F3B7A}.docs .e{color:#1F3B7A;font-style:italic}
 .fwrap{position:absolute;left:10mm;right:10mm;bottom:8mm;background:#fff}
 .ftr{border-top:1px dashed #333;padding-top:4px;font-size:14px;text-align:center;background:#fff}
 .olab{direction:ltr;text-align:left;font-style:italic;font-weight:700;font-size:15px;margin:0 0 6px}
 @media print{.cmt.emp{display:none!important}}
 .fwrap .cmt{margin:0 0 6px}.cmt{display:flex;gap:6px;align-items:flex-start;direction:ltr;text-align:left;font-size:15px;line-height:1.6;margin:0 0 8px;min-height:1.6em;position:relative;z-index:1}.cmt .cl{font-weight:700;margin-right:6px}.cmt .ct{flex:1;min-height:1.6em;outline:none;white-space:pre-wrap}
 .ftr .addr-label{text-decoration:underline;font-weight:700}.ftr .phone{color:#C0392B;font-weight:700}
 /* أنماط الترويسة */
 .st-compact .lab-title-box{font-size:15px;padding:3px 12px;margin-bottom:6px}
 .st-compact .doctors-row{padding-bottom:4px;margin-bottom:6px;border-bottom-width:1px}
 .st-compact .info{grid-template-columns:repeat(4,1fr);font-size:13px}.st-compact .info .k{width:auto;padding:3px 5px}.st-compact .info .v{padding:3px 5px}.st-compact .info .cell{min-height:24px;flex-direction:column}
 .st-word .doctors-row{border-bottom:0}
 .st-word .info{display:grid;grid-template-columns:1fr 1fr 1fr;gap:4px 10px;border:0;font-size:19px;margin:6px 0 10px}
 .st-word .info .cell{border:0;min-height:0}.st-word .info .k{background:none;width:auto;padding:2px 6px 2px 0}.st-word .info .k::after{content:" :"}.st-word .info .v{flex:0 0 auto;padding:2px 4px;white-space:nowrap}.st-word .info .k{white-space:nowrap}.st-word .info .cell{gap:4px}
 .st-word .info [data-k=sex]{order:1;justify-content:flex-start}.st-word .info [data-k=age]{order:2;justify-content:center}.st-word .info [data-k=name_ar]{order:3;justify-content:flex-end}.st-word .info .cell{grid-column:auto}.st-word.is-lines .info .k{width:auto;display:block}
 .lg.wm{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);opacity:var(--lo,.12);z-index:0;pointer-events:none}.lg.wm img{width:320px}
 #hdwrap,.info,.ttl,.body,.fwrap{position:relative;z-index:1}.fwrap{position:absolute}
 .st-logo .doctors-row{justify-content:center;border-bottom:0}.st-logo .lg img{width:150px}
 /* شكل بيانات المريض: سطور مثل التقارير */
 .is-lines .info{border:0;grid-auto-flow:column;gap:2px 28px;font-size:16px}
 .is-lines .info .cell{border:0;min-height:0}
 .is-lines .info .k{background:none;width:40%;padding:3px 4px;color:#14213D;display:flex;justify-content:space-between;white-space:nowrap}.is-lines .info .k::after{content:":"}
 .is-lines .info .v{padding:3px 4px}
 .is-lines .info [data-k=name_ar]{order:1}.is-lines .info [data-k=name_en]{order:2}.is-lines .info [data-k=agesex]{order:3}.is-lines .info [data-k=age]{order:3}.is-lines .info [data-k=sex]{order:4}.is-lines .info [data-k=ref]{order:5}.is-lines .info [data-k=sample]{order:6}.is-lines .info [data-k=reg]{order:7}.is-lines .info [data-k=date]{order:8}.is-lines .info [data-k=time]{order:9}
 .st-compact.is-lines .info,.st-word.is-lines .info{grid-auto-flow:row}
 .info{display:grid;grid-template-columns:1fr 1fr;margin:8px 0;font-size:15px;direction:ltr;border-top:1px solid #333;border-left:1px solid #333}
 .info .cell{display:flex;border-right:1px solid #333;border-bottom:1px solid #333;min-height:30px}
 .info .k{font-weight:700;background:#f3f4f6;padding:5px 8px;width:38%;box-sizing:border-box;text-align:left}
 .info .v{flex:1;padding:5px 8px;text-align:left;unicode-bidi:plaintext;direction:ltr}
 .info .v.ar{direction:rtl;text-align:left;unicode-bidi:plaintext}
 .is-lines .info .v.ar,.st-compact .info .v.ar{text-align:left}
 /* v146: نمط CBC لجهاز بيكمن: ورقة بيضاء، لافتة عالية، سطر مريض واحد، شعار باهت مكان ختم الجهاز، العنوان بالأسفل */
 .st-cbc{padding-top:6mm}
 .st-cbc .lab-title-box{margin:0 auto 6px}
 .st-cbc .doctors-row{border:0;padding:0;margin:0}
 .st-cbc .info{display:grid;grid-template-columns:1.6fr .8fr .8fr 1.1fr;grid-auto-flow:row;gap:0 8px;border:0;font-size:var(--ps,18px);margin:4px 0 8px;direction:rtl;align-items:baseline}
 .st-cbc .info .cell{border:0;min-height:0}.st-cbc .info .k{background:none;width:auto;padding:0 4px 0 0;white-space:nowrap;display:block}.st-cbc .info .k::after{content:" :"}.st-cbc .info .v{padding:0 4px;white-space:nowrap;flex:0 0 auto}
 .st-cbc .info [data-k=name_ar]{order:1}.st-cbc .info [data-k=age]{order:2}.st-cbc .info [data-k=sex]{order:3}.st-cbc .info [data-k=date]{order:4}
 .st-cbc .info .v.ar,.st-cbc .info .v{direction:rtl;text-align:right}
 .st-cbc.cbc-en .info [data-k=age],.st-cbc.cbc-en .info [data-k=sex],.st-cbc.cbc-en .info [data-k=date]{direction:ltr}.st-cbc.cbc-en .info [data-k=age] .v,.st-cbc.cbc-en .info [data-k=sex] .v,.st-cbc.cbc-en .info [data-k=date] .v{direction:ltr;text-align:left}
 .st-cbc .body{border:0;min-height:560px}
 .st-cbc .ftr{border-top:0}
 .st-cbc .lg.wm{top:var(--ly,34mm);left:50%;transform:translate(-50%,0)}.st-cbc .lg.wm img{width:130px}
 .ttl{text-align:center;font-size:22px;font-weight:700;text-decoration:underline;margin:14px 0}
 .body{min-height:440px;border:0;padding:8px;outline:none;font-size:15px;line-height:1.8}
 [contenteditable]:focus{background:#fffbe6}
 @page{size:A4;margin:0}
 @media print{body{background:#fff}.bar,.pnl{display:none!important}.page{margin:0;box-shadow:none;width:auto;min-height:0;padding:10mm 10mm 24mm}.fwrap{position:fixed;left:10mm;right:10mm;bottom:8mm}.body{border:0}[contenteditable]:focus{background:none}}
</style></head><body>
<div class="bar no-print"><button class="o" type="button" onclick="var m=location.pathname.match(/visits\\/(\\d+)/);location.href=m?'/patient-card/'+m[1]:'/front-desk/patients'">→ رجوع لبيانات المريض</button><button class="o" type="button" onclick="location.href='/dashboard'">🏠 الرئيسية</button><b>تقرير فارغ — اضغط على أي نص لتعديله، ومن «ترويسة التقرير» احذف أي جزء ثم اطبع</b>
 <button class="o" id="bCm" type="button">＋ Comment / Note</button><button class="o" id="bCmMv" type="button" title="نقل التعليق للأعلى/للأسفل">⇅ نقل التعليق</button><button class="o" id="bTog" type="button">⚙ ترويسة التقرير</button><button onclick="window.print()">🖨 طباعة</button></div>
<div class="pnl no-print" id="pnl">
 <div class="grp"><b>أجزاء الترويسة (شيل العلامة لحذف الجزء من الطباعة)</b><span id="gHd"></span></div>
 <div class="grp"><b>بيانات المريض</b><span id="gInfo"></span></div>
 <div class="grp"><b>شكل الترويسة</b><label>النمط <select id="sSty"><option value="std">مثل ترويسة بقية التقارير (CBC وغيره) — موحّدة (الافتراضي)</option><option value="classic">مثل التقارير المصممة (لافتة + أطباء + شعار + بيانات)</option><option value="compact">مضغوط (شعار + اسم + بيانات بصف)</option><option value="word">ورقة جهاز CBC (لافتة + اسم/جنس/عمر فقط)</option><option value="cbc">تقرير CBC — جهاز بيكمن (ورقة بيضاء + ترويسة عالية)</option><option value="logo">الشعار + بيانات المريض فقط</option><option value="patient">بيانات المريض فقط (بدون ترويسة)</option></select></label> <label>مكان الشعار <select id="sLp"><option value="auto">كما في التقارير</option><option value="left">يسار</option><option value="right">يمين</option><option value="center">وسط (تحت اسم المختبر)</option><option value="water">خلفية باهتة وسط الصفحة</option></select></label> <label>شفافية الشعار الخلفي % <input type="number" id="nLo" min="3" max="100" step="1"></label> <label><input type="checkbox" id="kEn"> الجنس والعمر والتاريخ بالإنكليزي أيضاً (نمط CBC)</label> <label>حجم خط بيانات المريض (px، 0 = تلقائي) <input type="number" id="nPs" min="0" max="40" step="1"></label> <label>مكان الشعار من الأعلى لنمط CBC (مم، 0 = تلقائي) <input type="number" id="nLy" min="0" max="200" step="1"></label> <label>بيانات المريض <select id="sIs"><option value="lines">سطور (مثل التقارير)</option><option value="table">جدول بحدود</option></select></label> <label>حجم الشعار (px، 0 = الأصلي) <input type="number" id="nLw" min="0" max="400" step="10"></label> <span style="color:#64748b">اختيار النمط يضبط الأجزاء المحذوفة؛ بعدها شيل/ضع العلامات كما تريد.</span></div>
 <div class="grp"><b>تعليق / Note (بالإنكليزي، سطر أو أكثر) — افتراضياً بأسفل الصفحة فوق عنوان المختبر</b><label><input type="checkbox" id="kCm"> إظهار</label> <label>المكان <select id="sCmp"><option value="bottom">أسفل الصفحة (فوق العنوان)</option><option value="top">أعلى الصفحة</option></select></label> <label>العنوان <select id="sCml"><option value="Comment:">Comment:</option><option value="Note:">Note:</option><option value="">بدون عنوان</option></select></label> <span style="color:#64748b">اكتب النص بالورقة نفسها (Enter = سطر جديد)؛ النص لهذا التقرير فقط، والإظهار/العنوان يُحفظان.</span></div>
 <div class="grp"><b>لافتة اسم المختبر (اضغط على النص بالورقة لتعديله)</b><label>لون الكتابة <input type="color" id="cLab"></label> <label>حجم الخط (px، 0 = تلقائي) <input type="number" id="nLs" min="0" max="60" step="1"></label> <label><input type="checkbox" id="kFr"> إطار حول الاسم</label> <span style="color:#64748b">النص واللون والعنوان السفلي يُحفظون بزر «حفظ كإعداد افتراضي».</span></div>
 <div class="grp"><label>حجم الترويسة % <input type="number" id="nScale" min="40" max="130" step="5"></label>
  <label>مسافة فارغة من الأعلى (مم) <input type="number" id="nTop" min="0" max="80" step="1"></label>
  <label>شعار مختلف لهذا التقرير <input type="file" id="fLogo" accept="image/*"></label><button type="button" class="o" id="bLogoX">إلغاء الشعار المخصص</button>
  <button type="button" id="bSave">💾 حفظ كإعداد افتراضي</button><button type="button" class="o" id="bAll">إظهار الكل</button><span id="sMsg" style="color:#15803d"></span></div>
</div>
<div class="page" id="pg"><div class="cmt" id="cmt" dir="ltr" style="display:none"><b class="cl" id="cmtl" contenteditable="false">Comment:</b><span class="ct" id="cmtt" contenteditable="true" spellcheck="true"></span></div>{% set h5 = h5|default({}) %}<div id="stdhdr" style="display:none">{% include "reports/partials/lh_header.html" ignore missing %}</div><div id="hdwrap">
 <div class="lab-title-box" id="nm" data-k="lab" data-l="اسم المختبر (اللافتة)" contenteditable="true">{{ lab_name_ar or brand_name }}</div>
 {% if report_header_subtitle %}<div class="sub" data-k="sub" data-l="العنوان الفرعي" contenteditable="true">{{ report_header_subtitle }}</div>{% endif %}
 <div class="logo-center-row" id="lgc"></div>
 <div class="doctors-row" id="hd">
  <div class="docs" id="docs">{% for d in letterhead_doctors or [] %}<div class="c" data-k="d{{ loop.index0 }}" data-l="{{ d['title'] or 'الدكتور' }}  (d['name']|trim)[2:]|trim if (d['name']|trim).startswith('د.') else d['name'] " contenteditable="true" style="{% if d['font_size'] %}font-size:{{ d['font_size'] }}px{% endif %}"><div class="t">{{ d['title'] or 'الدكتور' }}</div><div class="n">{{ (d['name']|trim)[2:]|trim if (d['name']|trim).startswith('د.') else d['name'] }}</div>
   {% if d['degree_ar'] %}<div class="d">{{ (d['degree_ar'] or '')|e|replace('\\n','<br>'|safe) }}</div>{% endif %}
   {% if d['degree_en'] %}<div class="e">{{ (d['degree_en'] or '')|e|replace('\\n','<br>'|safe) }}</div>{% endif %}</div>{% endfor %}</div>
  <div class="lg" id="lgbox" data-k="logo" data-l="الشعار"><img id="lgi" src="{{ logo_url if (logo_url and logo_position != 'none') else '' }}" alt=""></div>
 </div>
</div>
 <div class="info" id="info" dir="ltr">
  <div class="cell" data-k="name_ar" data-l="الاسم بالعربي"><div class="k" contenteditable="true">اسم المريض</div><div class="v ar" contenteditable="true">{{ info.name }}</div></div>
  <div class="cell" data-k="name_en" data-l="Patient Name (EN)"><div class="k" contenteditable="true">Patient Name</div><div class="v" contenteditable="true">{{ info.name_en }}</div></div>
  <div class="cell" data-k="agesex" data-l="العمر / الجنس (Age / Sex)"><div class="k" contenteditable="true">Age / Sex</div><div class="v" contenteditable="true">{{ (info.age or '')|replace('Years','Year')|replace('Months','Month')|replace('Days','Day') }}{% if info.age and info.sex %} / {% endif %}{{ info.sex }}</div></div>
  <div class="cell" data-k="age" data-l="العمر"><div class="k" contenteditable="true">Age</div><div class="v" contenteditable="true">{{ info.age }}</div></div>
  <div class="cell" data-k="sex" data-l="الجنس"><div class="k" contenteditable="true">Sex</div><div class="v" contenteditable="true">{{ info.sex }}</div></div>
  <div class="cell" data-k="date" data-l="التاريخ"><div class="k" contenteditable="true">Sample Date</div><div class="v" contenteditable="true">{{ info.date }}</div></div>
  <div class="cell" data-k="time" data-l="الوقت"><div class="k" contenteditable="true">Sample Time</div><div class="v" contenteditable="true">{{ info.time }}</div></div>
  {% if not info.other_lab %}<div class="cell" data-k="ref" data-l="الدكتور / Referred from"><div class="k" contenteditable="true">Referred from</div><div class="v" contenteditable="true">{{ info.ref }}</div></div>{% endif %}
  <div class="cell" data-k="reg" data-l="رقم المريض"><div class="k" contenteditable="true">Patient No.</div><div class="v" contenteditable="true">{{ info.reg }}</div></div>
  <div class="cell" data-k="sample" data-l="رقم العينة"><div class="k" contenteditable="true">Sample No.</div><div class="v" contenteditable="true">{{ info.sample }}</div></div>
 </div>
 <div class="ttl" contenteditable="true" data-k="ttl" data-l="عنوان «Laboratory Report»">Laboratory Report</div>
 <div class="body" contenteditable="true" dir="auto"><br></div>
 <div class="fwrap" id="fwrap"><div class="olab" data-k="olab" data-l="عبارة «The sample received from another Lab.» (أسفل الصفحة)" contenteditable="true" dir="ltr"><span style="white-space:nowrap">The sample received from another Lab.</span>{% if info.other_note %}<br>{{ info.other_note }}{% endif %}</div>
 <div class="ftr" id="ftr" data-k="addr" data-l="العنوان والهاتف (أسفل الصفحة)"><span id="addr" contenteditable="true"><span class="addr-label">العنوان</span> : {{ lab_address }}{% if lab_phone %} // للاستفسار: <span class="phone">{{ lab_phone }}</span>{% endif %}</span></div></div>
</div>
<script>
(function(){
var CFG={{ cfg_json|safe }};
var els=[].slice.call(document.querySelectorAll('[data-k]'));
CFG.logo=CFG.logo||'';var lgi=document.getElementById('lgi'),ORIG=lgi?(lgi.getAttribute('src')||''):'';
function hasLogo(){return !!(CFG.logo||ORIG);}
function isHid(k){return CFG.hide.indexOf(k)>=0||(k==='logo'&&!hasLogo());}
function vis(ids){return ids.some(function(k){return !isHid(k);});}
var LPOS0='{{ logo_position if logo_position in ('left','right','center') else 'right' }}';
var DOC=['d0','d1','d2','d3','d4','d5'];
var PRESET={std:{hide:['ttl','age','sex','v289']},classic:{hide:['ttl','age','sex','v289']},compact:{hide:['ttl','sub','addr','agesex','v289'].concat(DOC)},word:{hide:['ttl','sub','name_en','date','time','ref','reg','sample','agesex','v289'].concat(DOC)},logo:{hide:['ttl','lab','sub','addr','agesex','v289'].concat(DOC)},patient:{hide:['ttl','logo','lab','sub','addr','agesex','v289'].concat(DOC)},cbc:{hide:['ttl','sub','name_en','time','ref','reg','sample','agesex','v289'].concat(DOC)}};
var LASTSTY0=null;var OTHER={{ 'true' if info.other_lab else 'false' }};
function fixO(){var i=CFG.hide.indexOf('olab');if(OTHER){if(i>=0)CFG.hide.splice(i,1);}else if(i<0)CFG.hide.push('olab');}fixO();
(function(){var h=CFG.hide;if(h.indexOf('v289')>=0)return;h.push('v289');var sy=CFG.style||'std';if((sy==='std'||sy==='classic')&&h.indexOf('age')<0&&h.indexOf('sex')<0){h.push('age','sex');}else if(h.indexOf('agesex')<0){h.push('agesex');}})();
var AR={name_ar:'اسم المريض',age:'العمر',sex:'الجنس',date:'التاريخ'},ARV={age:function(v){return v.replace(/\\s*Years?/i,' سنة');},sex:function(v){return /^m/i.test(v)?'ذكر':(/^f/i.test(v)?'أنثى':v);}},EN0={},LASTSTY=null;
var nm=document.getElementById('nm'),adr=document.getElementById('addr'),ORIGLAB=nm.innerText.trim(),ORIGADR=adr.innerText.trim();
if(CFG.lt)nm.textContent=CFG.lt;if(CFG.la)adr.textContent=CFG.la;
function fitDocs(){var g=document.getElementById('docs');if(!g)return;var cs=[].slice.call(g.querySelectorAll('.c')),ls=[].slice.call(g.querySelectorAll('.d,.e'));
 ls.forEach(function(e){e.style.transform='none';});g.style.gridTemplateColumns='';var need=[60,60,60];
 cs.forEach(function(c,i){[].forEach.call(c.querySelectorAll('.d,.e'),function(e){need[i%3]=Math.max(need[i%3],e.offsetWidth);});});
 g.style.gridTemplateColumns=need.map(function(w){return 'minmax(0,'+w+'fr)';}).join(' ');
 cs.forEach(function(c){var cw=c.clientWidth;[].forEach.call(c.querySelectorAll('.d,.e'),function(e){var w=e.offsetWidth;if(cw>0&&w>cw){var sc=cw/w;e.style.transform='translateX('+((cw-w*sc)/2)+'px) scaleX('+sc+')';}});});}
window.addEventListener('beforeprint',fitDocs);window.addEventListener('load',fitDocs);
function applyCls(){var pg=document.getElementById('pg');
 var sy=CFG.style||'std';
 var key=sy+'|'+(CFG.en?1:0);
 if(key!==LASTSTY){Object.keys(AR).forEach(function(k){var c=document.querySelector('[data-k='+k+']');if(!c)return;var kk=c.querySelector('.k'),vv=c.querySelector('.v');if(!(k in EN0))EN0[k]=[kk.textContent,vv.textContent];var useAr=(sy==='cbc')&&!(CFG.en&&k!=='name_ar');if(useAr){kk.textContent=AR[k];if(ARV[k])vv.textContent=ARV[k](EN0[k][1]);}else if(LASTSTY!==null||sy!=='cbc'){kk.textContent=EN0[k][0];vv.textContent=EN0[k][1];}});LASTSTY=key;}
 pg.style.setProperty('--ps',(CFG.ps>0?CFG.ps:18)+'px');if(CFG.ly>0)pg.style.setProperty('--ly',CFG.ly+'mm');else pg.style.removeProperty('--ly');
pg.className='page st-'+(CFG.style||'std')+' lp-'+(CFG.lpos||'auto')+' is-'+(CFG.istyle||'lines');pg.classList.toggle('cbc-en',!!CFG.en);if(lgi)lgi.style.width=(CFG.lw>0)?(CFG.lw+'px'):'';
 var box=document.getElementById('lgbox'),pos=(CFG.lpos&&CFG.lpos!=='auto')?CFG.lpos:LPOS0;
 box.classList.toggle('wm',pos==='water');pg.style.setProperty('--lo',((CFG.lo>0?CFG.lo:12)/100));
 if(pos==='water'){pg.appendChild(box);box.classList.remove('l');}else if(pos==='center'){document.getElementById('lgc').appendChild(box);box.classList.remove('l');}else{document.getElementById('hd').appendChild(box);box.classList.toggle('l',pos==='left');}
 nm.style.setProperty('--lc',CFG.lc||'#26529C');nm.style.setProperty('--ls',(CFG.ls>0?CFG.ls:(sy==='cbc'?22:17))+'px');nm.classList.toggle('nofr',CFG.lf===0);}
function apply(){
  applyCls();setTimeout(fitDocs,0);
  if(lgi)lgi.src=CFG.logo||ORIG;
  els.forEach(function(e){e.style.display=isHid(e.getAttribute('data-k'))?'none':'';});
  var sh=document.getElementById('stdhdr'),hw=document.getElementById('hdwrap'),STD=((CFG.style||'std')==='std')&&!!sh&&((sh.textContent||'').trim().length>0);
  if(sh)sh.style.display=STD?'':'none';if(hw)hw.style.display=STD?'none':'';
  if(STD){var lbx=document.getElementById('lgbox');if(lbx)lbx.style.display='none';}
  var cm=document.getElementById('cmt');cm.style.display=CFG.cm?'':'none';
  if(false){var pg0=document.getElementById('pg');if(cm.parentNode!==pg0||pg0.firstChild!==cm)pg0.insertBefore(cm,pg0.firstChild);}else{var ol=document.querySelector('.olab');if(!ol){document.getElementById('fwrap').appendChild(cm);}else if(cm.nextSibling!==ol)ol.parentNode.insertBefore(cm,ol);}document.getElementById('cmtl').textContent=CFG.cml||'';document.getElementById('cmtl').style.display=CFG.cml?'':'none';
  var fw=document.getElementById('fwrap');fw.style.display=(isHid('olab')&&isHid('addr')&&!(CFG.cm&&CFG.cmp!=='top'))?'none':'';
  var hd=document.getElementById('hd'),docs=document.getElementById('docs'),info=document.getElementById('info');
  var hk=els.filter(function(e){return hd.contains(e);}).map(function(e){return e.getAttribute('data-k');});
  if(hd)hd.style.display=vis(hk)?'':'none';
  if(docs){var dk=els.filter(function(e){return docs.contains(e);}).map(function(e){return e.getAttribute('data-k');});docs.style.display=vis(dk)?'':'none';}
  var ik=els.filter(function(e){return info.contains(e);}).map(function(e){return e.getAttribute('data-k');});
  info.style.display=vis(ik)?'':'none';
  var nv=els.filter(function(e){return info.contains(e)&&e.style.display!=='none';}).length,sy=CFG.style||'std';
  info.style.gridTemplateRows=(sy==='std'||sy==='classic'||sy==='logo'||sy==='patient')&&(CFG.istyle||'lines')==='lines'?'repeat('+Math.max(1,Math.ceil(nv/2))+',auto)':'';
  document.getElementById('hdwrap').style.zoom=(CFG.scale/100);
  document.getElementById('hdwrap').style.paddingTop=CFG.top+'mm';
  if(sh){sh.style.zoom=(CFG.scale/100);sh.style.paddingTop=CFG.top+'mm';}
}
function build(){
  var gH=document.getElementById('gHd'),gI=document.getElementById('gInfo');
  els.forEach(function(e){
    var k=e.getAttribute('data-k'),lb=document.createElement('label'),cb=document.createElement('input');
    cb.type='checkbox';cb.checked=CFG.hide.indexOf(k)<0;
    cb.onchange=function(){var i=CFG.hide.indexOf(k);if(cb.checked){if(i>=0)CFG.hide.splice(i,1);}else if(i<0)CFG.hide.push(k);apply();};
    lb.appendChild(cb);lb.appendChild(document.createTextNode(' '+(e.getAttribute('data-l')||k)));
    (document.getElementById('info').contains(e)?gI:gH).appendChild(lb);
  });
  var ns=document.getElementById('nScale'),nt=document.getElementById('nTop');ns.value=CFG.scale;nt.value=CFG.top;
  var ss=document.getElementById('sSty'),sl=document.getElementById('sLp'),nw=document.getElementById('nLw'),si=document.getElementById('sIs'),cl=document.getElementById('cLab'),nl=document.getElementById('nLs'),kf=document.getElementById('kFr');ss.value=CFG.style||'std';sl.value=CFG.lpos||'auto';nw.value=CFG.lw||0;si.value=CFG.istyle||'lines';cl.value=CFG.lc||'#26529C';nl.value=CFG.ls||0;kf.checked=CFG.lf!==0;
  var kc=document.getElementById('kCm'),sc=document.getElementById('sCml');kc.checked=!!CFG.cm;sc.value=(CFG.cml===undefined)?'Comment:':CFG.cml;kc.onchange=function(){CFG.cm=kc.checked?1:0;apply();if(CFG.cm)document.getElementById('cmtt').focus();};sc.onchange=function(){CFG.cml=sc.value;apply();};var sp=document.getElementById('sCmp');sp.value=CFG.cmp==='top'?'top':'bottom';sp.onchange=function(){CFG.cmp=sp.value;apply();};
  var ke=document.getElementById('kEn');ke.checked=!!CFG.en;ke.onchange=function(){CFG.en=ke.checked?1:0;apply();};var np=document.getElementById('nPs'),ny=document.getElementById('nLy');np.value=CFG.ps||0;ny.value=CFG.ly||0;np.oninput=function(){CFG.ps=Math.max(0,Math.min(40,parseInt(np.value)||0));apply();};ny.oninput=function(){CFG.ly=Math.max(0,Math.min(200,parseInt(ny.value)||0));apply();};
  var no=document.getElementById('nLo');no.value=CFG.lo||12;no.oninput=function(){CFG.lo=Math.max(3,Math.min(100,parseInt(no.value)||12));apply();};
  si.onchange=function(){CFG.istyle=si.value;apply();};cl.oninput=function(){CFG.lc=cl.value;apply();};nl.oninput=function(){CFG.ls=Math.max(0,Math.min(60,parseInt(nl.value)||0));apply();};kf.onchange=function(){CFG.lf=kf.checked?1:0;apply();};
  ss.onchange=function(){CFG.style=ss.value;CFG.lpos=(ss.value==='word'||ss.value==='cbc')?'water':((CFG.lpos==='water')?'auto':CFG.lpos);CFG.hide=(PRESET[ss.value]||PRESET.std).hide.slice();fixO();document.getElementById('gHd').innerHTML='';document.getElementById('gInfo').innerHTML='';build();apply();};
  sl.onchange=function(){CFG.lpos=sl.value;apply();};
  nw.oninput=function(){CFG.lw=Math.max(0,Math.min(400,parseInt(nw.value)||0));apply();};
  ns.oninput=function(){CFG.scale=Math.max(40,Math.min(130,parseInt(ns.value)||100));apply();};
  nt.oninput=function(){CFG.top=Math.max(0,Math.min(80,parseInt(nt.value)||0));apply();};
  document.getElementById('bAll').onclick=function(){CFG.logo='';CFG.hide=['age','sex','v289'];fixO();CFG.cm=0;CFG.cml='Comment:';CFG.cmp='bottom';CFG.scale=100;CFG.top=0;CFG.style='std';CFG.lpos='auto';CFG.lw=0;CFG.istyle='lines';CFG.lc='';CFG.ls=0;CFG.lf=1;CFG.lo=12;CFG.ps=0;CFG.ly=0;CFG.en=0;CFG.lt='';CFG.la='';nm.textContent=ORIGLAB;adr.textContent=ORIGADR;gH.innerHTML='';gI.innerHTML='';build();apply();};
  document.getElementById('bSave').onclick=function(){
    var t1=nm.innerText.trim(),t2=adr.innerText.trim();CFG.lt=(t1&&t1!==ORIGLAB)?t1.slice(0,120):'';CFG.la=(t2&&t2!==ORIGADR)?t2.slice(0,300):'';
    fetch('/api/blank-report-cfg',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify(CFG)})
    .then(function(r){return r.json()}).then(function(j){var m=document.getElementById('sMsg');m.textContent=j.ok?' تم الحفظ — يُستعمل كل مرة':' تعذّر الحفظ';setTimeout(function(){m.textContent='';},3000);});
  };
}
document.getElementById('fLogo').onchange=function(){
  var f=this.files[0];if(!f)return;var rd=new FileReader();
  rd.onload=function(){var im=new Image();im.onload=function(){
    var w=Math.min(500,im.width),h=Math.round(im.height*w/im.width),c=document.createElement('canvas');c.width=w;c.height=h;c.getContext('2d').drawImage(im,0,0,w,h);
    var u=c.toDataURL('image/png');if(u.length>600000)u=c.toDataURL('image/jpeg',0.85);
    CFG.logo=u;var i=CFG.hide.indexOf('logo');if(i>=0)CFG.hide.splice(i,1);apply();
    var gh=document.getElementById('gHd');gh.innerHTML='';document.getElementById('gInfo').innerHTML='';build();};im.src=rd.result;};
  rd.readAsDataURL(f);};
document.getElementById('bLogoX').onclick=function(){CFG.logo='';apply();};
document.getElementById('bCm').onclick=function(){CFG.cm=CFG.cm?0:1;document.getElementById('kCm').checked=!!CFG.cm;apply();if(CFG.cm)document.getElementById('cmtt').focus();};
(function(){var t=document.getElementById('cmtt'),c=document.getElementById('cmt');function u(){c.classList.toggle('emp',!(t.textContent||'').trim());}t.addEventListener('input',u);u();window.addEventListener('beforeprint',u);})();
document.getElementById('bCmMv').style.display='none';document.getElementById('bCmMv').onclick=function(){CFG.cmp=(CFG.cmp==='top')?'bottom':'top';if(!CFG.cm){CFG.cm=1;document.getElementById('kCm').checked=true;}document.getElementById('sCmp').value=CFG.cmp;apply();};
document.getElementById('bTog').onclick=function(){document.getElementById('pnl').classList.toggle('on');};
build();apply();
if({{ 'true' if autoprint else 'false' }})setTimeout(function(){try{window.focus();window.print();}catch(e){}},900);
})();
</script></body></html>"""


_BLANK_DEFAULT = {"hide": ["ttl"], "scale": 100, "top": 0, "style": "std", "lpos": "auto", "lw": 0, "istyle": "lines", "lc": "", "ls": 0, "lf": 1, "lt": "", "la": "", "lo": 12, "ps": 0, "ly": 0, "en": 0, "cm": 0, "cml": "Comment:", "cmp": "bottom"}


_BLANK_CBC_HIDE = ["ttl", "sub", "name_en", "time", "ref", "reg", "sample", "d0", "d1", "d2", "d3", "d4", "d5"]


def _blank_logo(x):
    """شعار مخصص للتقرير الفارغ كـdata URL صورة فقط وبحجم محدود؛ غير ذلك = لا شعار مخصص."""
    x = x if isinstance(x, str) else ""
    return x if re.match(r"^data:image/(png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$", x) and len(x) <= 700000 else ""


def _blank_clean(d):
    """تنظيف إعداد التقرير الفارغ (يُستعمل عند الحفظ وعند القراءة). أي قيمة غير صالحة = الافتراضي."""
    d = d if isinstance(d, dict) else {}
    def _i(k, lo, hi, df):
        try:
            return max(lo, min(hi, int(d.get(k, df) or 0)))
        except Exception:
            return df
    hide = [str(x) for x in (d.get("hide") or [])  if re.fullmatch(r"[a-z_0-9]{1,20}", str(x))][:40]
    lc = d.get("lc") if isinstance(d.get("lc"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", d.get("lc")) else ""
    return {"hide": hide, "scale": _i("scale", 40, 130, 100), "top": _i("top", 0, 80, 0),
            "logo": _blank_logo(d.get("logo")),
            "style": d.get("style") if d.get("style") in ("std", "classic", "compact", "word", "logo", "patient", "cbc") else "std",
            "lpos": d.get("lpos") if d.get("lpos") in ("auto", "left", "right", "center", "water") else "auto",
            "lw": _i("lw", 0, 400, 0),
            "istyle": d.get("istyle") if d.get("istyle") in ("lines", "table") else "lines",
            "lc": lc, "ls": _i("ls", 0, 60, 0), "lf": 0 if str(d.get("lf", 1)) in ("0", "False", "false") else 1,
            "lo": _i("lo", 3, 100, 12), "en": 1 if str(d.get("en", 0)) in ("1", "True", "true") else 0, "ps": _i("ps", 0, 40, 0), "ly": _i("ly", 0, 200, 0), "cm": 1 if str(d.get("cm", 0)) in ("1", "True", "true") else 0, "cml": d["cml"] if d.get("cml") in ("Comment:", "Note:", "") else "Comment:", "cmp": "top" if d.get("cmp") == "top" else "bottom", "lt": str(d.get("lt") or "")[:120].strip(), "la": str(d.get("la") or "")[:300].strip()}


def _blank_cfg(db):
    """إعداد التقرير الفارغ المحفوظ. أي خلل = الافتراضي."""
    import json as _j
    try:
        raw = _get(db, "blank_report_cfg", "")
        if not raw:
            return _blank_clean({"hide": list(_BLANK_DEFAULT["hide"])})
        d = _j.loads(raw)
        if "istyle" not in d:
            d["istyle"] = "lines"
        # v288: ترويسة التقرير الفارغ تُوحَّد مع بقية التقارير (CBC وغيره) — مرة واحدة فقط نحوّل الإعداد القديم «classic» إلى «std»؛
        # بعدها يستطيع المستخدم اختيار أي نمط آخر ويُحترم اختياره.
        if _get(db, "blank_std_v288", "") != "1":
            if d.get("style", "classic") == "classic":
                d["style"] = "std"
                d["lpos"] = "auto"
                _set(db, "blank_report_cfg", _j.dumps(_blank_clean(d)))
            _set(db, "blank_std_v288", "1")
            db.commit()
        return _blank_clean(d)
    except Exception:
        return _blank_clean({"hide": list(_BLANK_DEFAULT["hide"])})


# ------------------------------------------------------------------ v138: أزرار صفحة «زيارة جديدة»
_BFAB = r"""<script id="lis-bfab">(function(){try{
if(window.top!==window.self||document.getElementById('lisBfabBtn'))return;
if(/\/print\//.test(location.pathname))return;
/* v169: الزر يظهر فقط داخل نافذة البرنامج (وليس بالمتصفح) وليس بصفحات المصمم */
if(/^\/designer/.test(location.pathname))return;
var _app=!!window.pywebview||(window.matchMedia&&window.matchMedia('(display-mode: standalone)').matches)||(window.locationbar&&window.locationbar.visible===false)||(window.menubar&&window.menubar.visible===false);
if(!_app)return;
var st=document.createElement('style');st.textContent='#lisBfabBtn{background:#b91c1c;color:#fff;border:0;border-radius:999px;padding:7px 14px;font:700 13px Tahoma,Arial;cursor:pointer;white-space:nowrap}'
+'#lisBfabBtn.fl{position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:9000;box-shadow:0 2px 10px rgba(0,0,0,.25)}'
+'#lisBfVeil{position:fixed;inset:0;background:rgba(15,23,42,.55);z-index:99990;display:flex;align-items:flex-start;justify-content:center;padding-top:8vh;direction:rtl}'
+'#lisBf{background:#fff;color:#0f172a;border-radius:14px;width:min(640px,96vw);max-height:80vh;display:flex;flex-direction:column;font:14px Tahoma,Arial;box-shadow:0 12px 40px rgba(0,0,0,.4)}'
+'#lisBf h3{margin:0;padding:14px 18px 6px;font-size:17px}#lisBf .in{padding:6px 18px 10px}#lisBf input{width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid #94a3b8;border-radius:9px;font:15px Tahoma,Arial}'
+'#lisBf .ls{overflow:auto;padding:0 18px 14px}#lisBf .it{border:1px solid #e2e8f0;border-radius:10px;padding:8px 10px;margin-top:8px}'
+'#lisBf .it b{font-size:15px}#lisBf .it small{color:#475569;margin-right:8px}#lisBf .bt{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}'
+'#lisBf .bt button{border:0;border-radius:8px;padding:6px 12px;font:600 13px Tahoma,Arial;color:#fff;cursor:pointer}#lisBf .bt .c{background:#b91c1c}#lisBf .bt .b{background:#15803d}#lisBf .bt .f{background:#1d4ed8}#lisBf .bt button[disabled]{opacity:.4;cursor:default}'
+'#lisBf .x{align-self:flex-end;margin:10px 14px 0;border:0;background:#f1f5f9;border-radius:8px;padding:4px 10px;cursor:pointer}#lisBf .m{color:#64748b;padding:10px 0}';
document.head.appendChild(st);
var btn=document.createElement('button');btn.id='lisBfabBtn';btn.type='button';btn.textContent='🩸 تقرير فارغ لمريض';
var sr=document.querySelector('input[placeholder*="بحث سريع"],input[placeholder*="بحث س"]');
var host=sr&&sr.parentElement&&sr.parentElement.parentElement;
if(host){btn.style.margin='0 8px';host.insertBefore(btn,sr.parentElement.nextSibling);}else{btn.className='fl';document.body.appendChild(btn);}
function esc(t){return String(t==null?'':t).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function printFrame(u){var f=document.createElement('iframe');f.style.cssText='position:fixed;right:0;bottom:0;width:1px;height:1px;border:0;opacity:0';f.src=u;
 f.onload=function(){setTimeout(function(){try{f.contentWindow.focus();f.contentWindow.print();}catch(e){window.open(u,'_blank');}setTimeout(function(){try{f.remove();}catch(e){}},60000);},700);};document.body.appendChild(f);}
function open_(){
 var v=document.createElement('div');v.id='lisBfVeil';
 v.innerHTML='<div id="lisBf"><button class="x" type="button">✕</button><h3>🩸 تقرير فارغ لمريض موجود</h3><div class="in"><input id="lisBfq" placeholder="اكتب اسم المريض أو الهاتف أو رقم التسجيل" autocomplete="off"></div><div class="ls" id="lisBfl"><div class="m">اكتب حرفين على الأقل للبحث.</div></div></div>';
 document.body.appendChild(v);var q=v.querySelector('#lisBfq'),l=v.querySelector('#lisBfl'),t=null,seq=0;q.focus();
 function close(){v.remove();document.removeEventListener('keydown',kd,true);}function kd(e){if(e.key==='Escape'){e.stopPropagation();close();}}document.addEventListener('keydown',kd,true);
 v.addEventListener('click',function(e){if(e.target===v||e.target.closest('.x')){close();return;}
  var b=e.target.closest('button[data-a]');if(!b)return;var id=b.getAttribute('data-id'),a=b.getAttribute('data-a');
  if(a==='cbc')printFrame('/front-desk/patients/'+id+'/print/blank-report?preset=cbc');
  else if(a==='blank')window.open('/front-desk/patients/'+id+'/print/blank-report','_blank');
  else if(a==='full')window.open('/front-desk/visits/'+b.getAttribute('data-v')+'/print/full-report','_blank');});
 function go(){var s=q.value.trim(),my=++seq;if(s.length<2){l.innerHTML='<div class="m">اكتب حرفين على الأقل للبحث.</div>';return;}
  fetch('/api/blank-patient-search?q='+encodeURIComponent(s),{credentials:'same-origin'}).then(function(r){return r.json();}).then(function(j){if(my!==seq)return;
   if(!j.ok||!j.items.length){l.innerHTML='<div class="m">لا توجد نتائج.</div>';return;}
   l.innerHTML=j.items.map(function(p){return '<div class="it"><b>'+esc(p.name)+'</b><small>'+esc(p.age)+' · '+esc(p.sex)+(p.phone?' · '+esc(p.phone):'')+(p.date?' · آخر زيارة '+esc(p.date):'')+'</small>'
    +'<div class="bt"><button class="c" data-a="cbc" data-id="'+p.id+'" type="button">🩸 CBC فارغ (طباعة مباشرة)</button>'
    +'<button class="b" data-a="blank" data-id="'+p.id+'" type="button">📄 تقرير فارغ</button>'
    +'<button class="f" data-a="full" data-v="'+(p.vid||'')+'" type="button"'+(p.vid?'':' disabled')+'>📑 التقرير الكامل (آخر زيارة)</button></div></div>';}).join('');
  }).catch(function(){l.innerHTML='<div class="m">تعذر البحث.</div>';});}
 q.addEventListener('input',function(){clearTimeout(t);t=setTimeout(go,250);});}
btn.onclick=open_;
}catch(e){}})();</script>"""

_NV_JS = r"""<script id="lis-nv-btns">(function(){try{
var pn=document.querySelector('[name="patient_name"]');var f=pn&&pn.form;if(!f||document.getElementById('lisNvBar'))return;
function v(n){var e=f.querySelector('[name="'+n+'"]');return e?(e.value||'').trim():'';}
function age(){var a=v('age');if(a)return a;var b=v('birth_date');if(b){var y=parseInt(b.slice(0,4));if(y>1900)return String(new Date().getFullYear()-y);}return '';}
var bar=document.createElement('div');bar.id='lisNvBar';bar.style.cssText='display:flex;gap:8px;flex-wrap:wrap;margin:8px 0;direction:rtl';
function mk(t,c){var b=document.createElement('button');b.type='button';b.textContent=t;b.style.cssText='padding:8px 14px;border-radius:9px;border:1px solid '+c+';background:#fff;color:'+c+';font:600 14px Tahoma;cursor:pointer';return b;}
var bb=mk('\uD83D\uDCC4 \u0637\u0628\u0627\u0639\u0629 \u062A\u0642\u0631\u064A\u0631 \u0641\u0627\u0631\u063A','#15803d');
var bc=mk('\uD83E\uDE78 \u062A\u0642\u0631\u064A\u0631 \u0641\u0627\u0631\u063A CBC (\u0628\u064A\u0643\u0645\u0646)','#b91c1c');
var bi=mk('\uD83D\uDCF7 \u0645\u0631\u064A\u0636 \u062C\u062F\u064A\u062F \u0645\u0646 \u0635\u0648\u0631\u0629 \u0646\u062A\u064A\u062C\u0629','#1d4ed8');
function lisPrintCbc(u){var f=document.createElement('iframe');f.style.cssText='position:fixed;right:0;bottom:0;width:1px;height:1px;border:0;opacity:0';f.src=u;f.onload=function(){setTimeout(function(){try{f.contentWindow.focus();f.contentWindow.print();}catch(e){window.open(u,'_blank');}setTimeout(function(){try{f.remove();}catch(e){}},90000);},500);};document.body.appendChild(f);}
function missing(){var m=[];if(!v('patient_name'))m.push('\u0627\u0633\u0645 \u0627\u0644\u0645\u0631\u064A\u0636');if(!age())m.push('\u0627\u0644\u0639\u0645\u0631');if(!v('gender'))m.push('\u0627\u0644\u062C\u0646\u0633');return m;}
function refresh(){var ok=missing().length===0;bb.style.opacity=ok?'1':'.45';bb.style.background=ok?'#f0fdf4':'#fff';}
f.addEventListener('input',refresh);f.addEventListener('change',refresh);setInterval(refresh,1500);refresh();
bb.onclick=function(){var m=missing();if(m.length){alert('\u0623\u0643\u0645\u0644 \u0628\u064A\u0627\u0646\u0627\u062A \u0627\u0644\u0645\u0631\u064A\u0636 \u0623\u0648\u0644\u0627\u064B: '+m.join('\u060C '));return;}
 var p=new URLSearchParams({name:v('patient_name'),name_en:v('patient_name_en'),age:age(),age_unit:v('age_unit')||'Years',sex:v('gender'),ref:v('doctor_name'),lab:v('referral_lab_name')});
 window.open('/front-desk/print/blank-report?'+p.toString(),'_blank');};
bc.onclick=function(){var m=missing();if(m.length){alert('\u0623\u0643\u0645\u0644 \u0628\u064A\u0627\u0646\u0627\u062A \u0627\u0644\u0645\u0631\u064A\u0636 \u0623\u0648\u0644\u0627\u064B: '+m.join('\u060C '));return;}
 var p=new URLSearchParams({preset:'cbc',name:v('patient_name'),name_en:v('patient_name_en'),age:age(),age_unit:v('age_unit')||'Years',sex:v('gender'),ref:v('doctor_name'),lab:v('referral_lab_name')});
 lisPrintCbc('/front-desk/print/blank-report?'+p.toString());};
bi.onclick=function(){location.href='/front-desk/import-image';};
bar.appendChild(bb);bar.appendChild(bc);bar.appendChild(bi);f.parentNode.insertBefore(bar,f);
}catch(e){}})();</script>"""


def install(app, helpers=None):
    _APP["app"] = app
    if helpers:
        _H.update(helpers)
    from flask import Blueprint, request, jsonify, session, Response
    import html as _h

    bp = Blueprint("ledger_sync", __name__)

    def allowed():
        return bool(session.get("designer_id") or ("interface" in session))

    @bp.route("/ledger")
    def page():
        if not allowed():
            return Response("<meta charset=utf-8><body dir=rtl style='font-family:Tahoma;padding:20px'>سجّل الدخول من الشاشة الرئيسية أولاً.</body>", 401, mimetype="text/html")
        db = _db()
        try:
            c = cfg(db)
            ok, err = _get(db, "ledger_last_ok", ""), _get(db, "ledger_last_err", "")
            stat = ("آخر مزامنة ناجحة: " + ok if ok else "لم تتم مزامنة بعد.") + (("\nآخر خطأ: " + err) if err else "")
            html = (_PAGE.replace("__URL__", _h.escape(c["url"], True)).replace("__HAS__", "(محفوظ ✓)" if c["key"] else "")
                    .replace("__EN__", "checked" if c["enabled"] else "").replace("__STAT__", _h.escape(stat)))
        finally:
            db.close()
        return Response(html, mimetype="text/html")

    @bp.route("/ledger/save", methods=["POST"])
    def save():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            u = (d.get("url") or "").strip().rstrip("/")
            if u and not u.lower().startswith("https://"):
                return jsonify(ok=False, message="الرابط لازم يبدأ بـ https://"), 400
            _set(db, "ledger_url", u)
            k = re.sub(r"[^\x21-\x7e]|[\"']", "", d.get("key") or "")   # يحذف BOM/مسافات/اقتباس/أي حرف غير مفتاح
            if k:
                _set(db, "ledger_key", k[:200])
            _set(db, "ledger_enabled", "1" if d.get("enabled") else "0")
            db.commit()
            return jsonify(ok=True, message="تم الحفظ ✓")
        finally:
            db.close()

    @bp.route("/ledger/test", methods=["POST"])
    def test():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        db = _db()
        try:
            ok, msg = test_connection(db)
            return jsonify(ok=ok, message=msg)
        finally:
            db.close()

    @bp.route("/ledger/sync", methods=["POST"])
    def do_sync():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            with _lock:
                ok, msg, n = sync(db, d.get("days"), bool(d.get("force")))
            if not ok:
                _set(db, "ledger_last_err", "%s  %s" % (datetime.now().strftime("%H:%M"), msg))
                db.commit()
            return jsonify(ok=ok, message=msg)
        finally:
            db.close()

    @bp.route("/ledger/portal-guard", methods=["POST"])
    def portal_guard_now():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401

        def _run():
            d2 = _db()
            try:
                portal_guard(d2, force=True)
                drafts_push(d2, force=True)
            except Exception as e:
                _pg["last"], _pg["last_t"] = "خطأ: %s" % e, time.time()
            finally:
                d2.close()
        threading.Thread(target=_run, name="portal-guard-now", daemon=True).start()
        return jsonify(ok=True, message="بدأ فحص النتائج ورفع الناقص بالخلفية. اضغط «حالة النتائج» بعد دقيقة.")

    @bp.route("/ledger/portal-status", methods=["POST"])
    def portal_status():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        cnt, size = archive_stats()
        last = _pg["last"] + (time.strftime(" (%H:%M:%S)", time.localtime(_pg["last_t"])) if _pg["last_t"] else "")
        dr = "\nمسودات PDF (للمرضى غير المكتملين): رُفع %d، فشل %d%s\nقيم من سجل المرضى طُبّقت بالـLIS: %d" % (
            _DR["ok"], _DR["fail"], (" — " + _DR["err"]) if _DR["err"] else "", _st.get("res_applied", 0))
        return jsonify(ok=True, message="نسخ PDF محلية: %d ملف (%.1f ميغابايت)\nآخر فحص: %s" % (cnt, size / 1048576.0, last or "—") + dr)

    @bp.route("/ledger/pending", methods=["POST"])
    def pend():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        db = _db()
        try:
            ok, msg, items = pending_payments(db)
            return jsonify(ok=ok, message=msg, items=items)
        finally:
            db.close()

    @bp.route("/ledger/approve", methods=["POST"])
    def approve():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            with _lock:
                ok, msg = approve_payment(db, str(d.get("lisId") or ""), session.get("user_id"))
            return jsonify(ok=ok, message=msg)
        finally:
            db.close()

    @bp.route("/ledger/incoming", methods=["POST"])
    def inc():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        db = _db()
        try:
            ok, msg, items = incoming(db)
            return jsonify(ok=ok, message=msg, items=items)
        finally:
            db.close()

    @bp.route("/ledger/import", methods=["POST"])
    def imp():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            with _lock:
                if d.get("old"):
                    ok, msg = import_all_old(db, int(d.get("days") or 365), session.get("user_id"), session.get("branch_id"))
                    return jsonify(ok=ok, message=msg)
                if d.get("all"):
                    ok, msg, items = incoming(db)
                    if not ok:
                        return jsonify(ok=False, message=msg)
                    n, notes = 0, []
                    for it in items:
                        r_ok, r_msg = import_item(db, it["date"], it["rowId"], session.get("user_id"), session.get("branch_id"))
                        n += 1 if r_ok else 0
                        if not r_ok:
                            notes.append(r_msg)
                    return jsonify(ok=True, message="تم استيراد %d مريض." % n + (" " + " | ".join(notes) if notes else ""))
                ok, msg = import_item(db, str(d.get("date") or ""), str(d.get("rowId") or ""), session.get("user_id"), session.get("branch_id"))
            return jsonify(ok=ok, message=msg)
        except Exception as e:
            try:
                db.rollback()
            except Exception:
                pass
            return jsonify(ok=False, message="فشل الاستيراد: " + _redact(e))
        finally:
            db.close()

    @bp.route("/ledger/skip", methods=["POST"])
    def skp():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            ok = skip_item(db, str(d.get("date") or ""), str(d.get("rowId") or ""))
            return jsonify(ok=ok, message="تم التجاهل." if ok else "تعذّر التجاهل.")
        finally:
            db.close()

    @bp.route("/ledger/status")
    def st():
        if not allowed():
            return jsonify(enabled=False, hide=True)
        db = _db()
        try:
            en = cfg(db)["enabled"]
        finally:
            db.close()
        col, label, detail = status()
        if not en:
            label, detail = "☁ ربط السجل", "اضغط لإعداد الربط مع السجل السحابي"
        return jsonify(enabled=en, color=col, label=label, detail=detail)

    @bp.route("/ledger/notes.json")
    def notes_json():
        if not allowed():
            return jsonify(ok=False, items=[]), 401
        db = _db()
        try:
            try:
                lst = json.loads(_get(db, "ledger_notes", "[]") or "[]")
            except Exception:
                lst = []
            return jsonify(ok=True, items=[x for x in lst if isinstance(x, dict)][-30:])
        finally:
            db.close()

    @bp.route("/ledger/flags.json")
    def flags_json():
        if not allowed():
            return jsonify(ok=False, items=[]), 401
        db = _db()
        try:
            if request.args.get("refresh") == "1" and time.time() - _fl["t"] > 25:
                _fl["t"] = time.time()
                try:
                    flags_pull(db)
                except Exception:
                    pass
            return jsonify(ok=True, items=flags_get(db))
        finally:
            db.close()

    @bp.route("/ledger/flags/fix", methods=["POST"])
    def flags_fix_route():
        if not allowed():
            return jsonify(ok=False, message="سجّل الدخول أولاً."), 401
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            ok, msg = flags_fix(db, str(d.get("id") or ""), str(d.get("note") or ""))
            return jsonify(ok=ok, message=msg)
        finally:
            db.close()

    # ---- v126/v138: تقرير فارغ (ترويسة المختبر + الشعار + أسماء الأطباء + بيانات المريض) قابل للتعديل ثم الطباعة
    # v138: كل جزء بالترويسة وبيانات المريض يُحذف بعلامة (يُحفظ كإعداد افتراضي)، مع حجم الترويسة ومسافة علوية،
    # ويشتغل أيضاً من صفحة «زيارة جديدة» قبل حفظ الزيارة (/front-desk/print/blank-report?name=..&age=..).
    def _blank_render(info):
        import json as _j
        from flask import render_template_string
        db = _db()
        try:
            # v154: الاستشاري: «د.» أمام اسم الطبيب افتراضياً، وبدون استشاري إذا التحليل محال من مختبر آخر
            if info.get("other_lab"):
                info["ref"] = ""
            elif (info.get("ref") or "").strip():
                _r = info["ref"].strip()
                if not re.match(r"^(د\s*\.|د\s+|دكتور|الدكتور|dr\b)", _r, re.I):
                    info["ref"] = "د. " + _r
            # v153: الاسم الإنكليزي يُملأ تلقائياً (نفس تحويل البرنامج) إذا كان فارغاً؛ يُخفى بإلغاء علامته من اللوحة
            if not (info.get("name_en") or "").strip() and (info.get("name") or "").strip():
                try:
                    import sys as _sys
                    _tr = _H.get("translit") or getattr(_sys.modules.get("__main__"), "transliterate_arabic_name", None)
                    if _tr:
                        info["name_en"] = _tr(info["name"], db) or ""
                except Exception:
                    pass
            if (request.args.get("preset") or "") == "cbc":
                try:
                    raw = _get(db, "blank_report_cfg_cbc", "")
                    c_ = _blank_clean(_j.loads(raw)) if raw else None
                except Exception:
                    c_ = None
                if not c_ or c_.get("style") == "cbc":     # v288b: CBC الفارغ = نفس الترويسة الافتراضية لبقية التقارير (القديم style=cbc يتحوّل)
                    c_ = _blank_clean({"hide": ["ttl"], "style": "std"})
            else:
                c_ = _blank_cfg(db)
        finally:
            db.close()
        return Response(render_template_string(_BLANK_TPL, info=info, autoprint=((request.args.get("autoprint") or "") == "1"), cfg_json=_j.dumps(c_).replace("</", "<\\/")), mimetype="text/html")

    _NOAUTH = "<meta charset=utf-8><body dir=rtl style='font-family:Tahoma;padding:20px'>سجّل الدخول من الشاشة الرئيسية أولاً.</body>"

    @bp.route("/front-desk/visits/<int:visit_id>/print/blank-report")
    def blank_report(visit_id):
        if not allowed():
            return Response(_NOAUTH, 401, mimetype="text/html")
        db = _db()
        try:
            v = db.execute(
                "SELECT v.id, v.registration_number, v.sample_no, v.created_at, p.full_name, p.full_name_en, p.gender, p.age, p.age_unit, "
                "(SELECT name FROM referral_centers rc WHERE rc.id=v.referral_center_id) AS center, "
                "(SELECT full_name FROM doctors d WHERE d.id=v.doctor_id) AS doctor "
                "FROM visits v JOIN patients p ON p.id=v.patient_id WHERE v.id=?", (visit_id,)).fetchone()
            if not v:
                return Response("الزيارة غير موجودة", 404)
            au = {"years": "Years", "year": "Years", "months": "Months", "days": "Days"}
            age = ("%s %s" % (v["age"], au.get(str(v["age_unit"] or "").lower(), v["age_unit"] or ""))).strip() if v["age"] not in (None, "") else ""
            dt = str(v["created_at"] or "")
            info = {"name": v["full_name"] or "", "name_en": v["full_name_en"] or "", "age": age, "sex": v["gender"] or "",
                    "reg": v["registration_number"] or "", "sample": v["sample_no"] or "",
                    "date": ("%s/%s/%s" % (dt[8:10], dt[5:7], dt[0:4])) if len(dt) >= 10 else "",
                    "time": dt[11:16], "ref": (v["doctor"] or ""),
                    "other_lab": bool(v["center"]) and str(v["center"]).strip() not in ("", "Walk-in")}
            try:
                _on = db.execute("SELECT other_lab_note FROM visits WHERE id=?", (visit_id,)).fetchone()
                info["other_note"] = ((_on["other_lab_note"] or "").strip() if _on else "")
            except Exception:
                info["other_note"] = ""
        finally:
            db.close()
        return _blank_render(info)

    @bp.route("/front-desk/print/blank-report")
    def blank_report_new():
        if not allowed():
            return Response(_NOAUTH, 401, mimetype="text/html")
        from datetime import datetime as _dt
        g = lambda k, n=120: (request.args.get(k) or "").strip()[:n]
        au = {"years": "Years", "year": "Years", "months": "Months", "days": "Days"}
        a_ = g("age", 6)
        age = ("%s %s" % (a_, au.get(g("age_unit", 10).lower(), "Years"))).strip() if a_ else ""
        now = _dt.now()
        info = {"name": g("name"), "name_en": g("name_en"), "age": age, "sex": g("sex", 10), "reg": "", "sample": "",
                "date": now.strftime("%d/%m/%Y"), "time": now.strftime("%H:%M"), "ref": g("ref"),
                "other_lab": bool(g("lab")) and g("lab").lower() not in ("walk-in", "walk in")}
        return _blank_render(info)

    # ---- v149: تقرير فارغ / CBC فارغ / تقرير كامل لمريض موجود (من البحث بأي صفحة) بنفس ترويسة المصمم
    def _age_txt(age, unit):
        au = {"years": "Years", "year": "Years", "months": "Months", "month": "Months", "days": "Days", "day": "Days"}
        if age in (None, ""):
            return ""
        return ("%s %s" % (age, au.get(str(unit or "").lower(), unit or "Years"))).strip()

    @bp.route("/front-desk/patients/<int:pid>/print/blank-report")
    def blank_report_patient(pid):
        if not allowed():
            return Response(_NOAUTH, 401, mimetype="text/html")
        from datetime import datetime as _dt
        db = _db()
        try:
            p = db.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
            if not p:
                return Response("المريض غير موجود", 404)
            keys = p.keys()
            now = _dt.now()
            info = {"name": p["full_name"] or "", "name_en": (p["full_name_en"] if "full_name_en" in keys else "") or "",
                    "age": _age_txt(p["age"], p["age_unit"]), "sex": p["gender"] or "", "reg": "", "sample": "",
                    "date": now.strftime("%d/%m/%Y"), "time": now.strftime("%H:%M"), "ref": ""}
        finally:
            db.close()
        return _blank_render(info)

    @bp.route("/api/blank-patient-search")
    def blank_patient_search():
        if not allowed():
            return jsonify(ok=False, error="login"), 401
        q = (request.args.get("q") or "").strip()[:60]
        if len(q) < 2:
            return jsonify(ok=True, items=[])
        db = _db()
        try:
            like = "%" + q.replace("%", "").replace("_", "") + "%"
            rows = db.execute(
                "SELECT p.id, p.full_name, p.gender, p.age, p.age_unit, p.phone, "
                "(SELECT v.id FROM visits v WHERE v.patient_id=p.id ORDER BY v.id DESC LIMIT 1) AS vid, "
                "(SELECT v.created_at FROM visits v WHERE v.patient_id=p.id ORDER BY v.id DESC LIMIT 1) AS vdt, "
                "(SELECT v.registration_number FROM visits v WHERE v.patient_id=p.id ORDER BY v.id DESC LIMIT 1) AS reg "
                "FROM patients p WHERE p.full_name LIKE ? OR p.phone LIKE ? "
                "OR p.id IN (SELECT patient_id FROM visits WHERE registration_number LIKE ?) "
                "ORDER BY p.id DESC LIMIT 20", (like, like, like)).fetchall()
            items = [{"id": r["id"], "name": r["full_name"] or "", "sex": r["gender"] or "", "age": _age_txt(r["age"], r["age_unit"]),
                      "phone": r["phone"] or "", "vid": r["vid"], "date": str(r["vdt"] or "")[:10], "reg": r["reg"] or ""} for r in rows]
            return jsonify(ok=True, items=items)
        except Exception as e:
            return jsonify(ok=False, error=str(e)[:120])
        finally:
            db.close()

    @bp.route("/api/blank-report-cfg", methods=["POST"])
    def blank_report_cfg_save():
        if not allowed():
            return jsonify(ok=False, error="login"), 401
        import json as _j
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            cl_ = _blank_clean(d)
            _set(db, "blank_report_cfg_cbc" if cl_.get("style") == "cbc" else "blank_report_cfg", _j.dumps(cl_))
            db.commit()
            return jsonify(ok=True, cfg=_blank_cfg(db))
        finally:
            db.close()

    @bp.route("/api/inr-settings", methods=["GET", "POST"])
    def inr_settings():
        if not allowed():
            return jsonify(ok=False, error="login"), 401
        db = _db()
        try:
            if request.method == "POST":
                d = request.get_json(silent=True) or {}
                for k, f in (("inr_isi", "isi"), ("inr_mnpt", "mnpt")):
                    if f in d:
                        v = re.sub(r"[^0-9.]", "", str(d.get(f) or "").replace(",", "."))[:10]
                        _set(db, k, v)
                db.commit()
            return jsonify(ok=True, isi=_get(db, "inr_isi", ""), mnpt=_get(db, "inr_mnpt", ""))
        finally:
            db.close()

    @bp.route("/api/inr-create", methods=["POST"])
    def inr_create():
        if not allowed():
            return jsonify(ok=False, error="login"), 401
        d = request.get_json(silent=True) or {}
        db = _db()
        try:
            ot = db.execute("SELECT test_definition_id FROM order_tests WHERE id=?", (int(d.get("ot_id") or 0),)).fetchone()
            if not ot:
                return jsonify(ok=False, error="التحليل غير موجود")
            tid = ot["test_definition_id"]
            nm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
            rows = db.execute("SELECT id, name FROM test_parameters WHERE test_definition_id=?", (tid,)).fetchall()
            names = {nm(r["name"]): r for r in rows}
            if "pt" not in names:
                cand = [r for r in rows if nm(r["name"]) in ("ptinr", "inrpt", "prothrombintime", "pt")]
                if cand:
                    db.execute("UPDATE test_parameters SET name='PT', unit=CASE WHEN COALESCE(unit,'')='' THEN 'sec' ELSE unit END WHERE id=?", (cand[0]["id"],))
                else:
                    db.execute("INSERT INTO test_parameters (test_definition_id, name, unit, result_type) VALUES (?, 'PT', 'sec', 'Numeric')", (tid,))
            if not any(k in names for k in ("ptcontrol", "mnpt", "controlpt", "ptmnpt", "ptcontrolmnpt")):
                db.execute("INSERT INTO test_parameters (test_definition_id, name, unit, result_type) VALUES (?, 'PT Control', 'sec', 'Numeric')", (tid,))
            if "inr" not in names:
                db.execute("INSERT INTO test_parameters (test_definition_id, name, unit, result_type) VALUES (?, 'INR', '', 'Numeric')", (tid,))
            db.commit()
            return jsonify(ok=True)
        except Exception as e:
            return jsonify(ok=False, error=str(e)[:120])
        finally:
            db.close()

    @app.after_request
    def _inject(resp):
        try:
            if (resp.status_code == 200 and resp.mimetype == "text/html" and not resp.direct_passthrough
                    and request.method == "GET" and not request.path.startswith(("/ledger", "/ai/assistant", "/api/"))):
                b = resp.get_data(as_text=True)
                if "</body>" in b and "lis-ledger-badge" not in b:
                    resp.set_data(b.replace("</body>", _BADGE + _BELL + _NOTES + _blank_btn(b) + (_BFAB if request.path == "/front-desk/new-visit" else "") + (_NV_JS if request.path == "/front-desk/new-visit" else "") + (_INR_JS if "data-param-name" in b else "") + "</body>", 1))
        except Exception:
            pass
        return resp

    app.register_blueprint(bp)
    start()
