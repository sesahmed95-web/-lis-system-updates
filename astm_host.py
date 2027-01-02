"""
astm_host.py
============
Host Interface (Server) that receives results from lab analyzers using the
ASTM E1381 / E1394 low-level protocol over TCP/IP (the protocol used by
Beckman Coulter analyzers such as the DxH 520, and by most CBC/Chemistry
analyzers that support "LIS connectivity").

This module runs a small background TCP server that:
 1. Speaks the ASTM low-level handshake (ENQ/ACK/NAK, STX...ETX/ETB frames,
    checksum, EOT) so the analyzer's "Host Transmission Error" stops.
 2. Parses the ASTM records it receives (H, P, O, R, L).
 3. Matches each result's test code against the `mapcodes` table
    (Master Definitions -> Mapcodes, "Machine Code" column) to find the
    matching internal test_parameter.
 4. Matches the Specimen ID sent by the analyzer against the barcode that
    was printed for that sample (Samples Accession / Print Barcode) to find
    the correct order_test row.
 5. Inserts/updates the `results` table exactly like manual result entry,
    including computing Low/High/Critical flags from `reference_ranges`.
 6. Logs every raw message into `host_interface_log` (visible on the
    Master Definitions -> Host Interface page) so failures can be diagnosed.

Every incoming message is logged even if nothing could be matched, so a
supervisor can see exactly what the analyzer sent and adjust the Mapcodes
table or the analyzer's Specimen ID entry accordingly.
"""

import re
import socket
import threading
import time
from datetime import datetime, timedelta

from database import get_db, get_setting, set_setting, find_reference_range

ENQ = 0x05
ACK = 0x06
NAK = 0x15
STX = 0x02
ETX = 0x03
ETB = 0x17
EOT = 0x04
CR = 0x0D
LF = 0x0A

# كود الطلب الذي يفهمه جهاز Beckman DxH لتحليل CBC (يظهر بخانة Test بشاشة Worklist).
# لو أردت الرجوع للسلوك القديم (إرسال أكواد الـMapcodes) اجعلها "".
ORDER_CODE_FOR_CBC = "CD"

_server_thread = None
_server_socket = None
_stop_flag = threading.Event()


def _checksum(data: bytes) -> str:
    total = sum(data) % 256
    return f"{total:02X}"


def log_message(direction, raw_message, status, parsed_summary=""):
    try:
        db = get_db()
        db.execute(
            "INSERT INTO host_interface_log (direction, raw_message, parsed_summary, status, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (direction, raw_message, parsed_summary, status, datetime.now().isoformat(timespec="seconds")),
        )
        db.commit()
        db.close()
    except Exception:
        pass


def _split_frame(frame_bytes: bytes):
    """Extract the record text out of one ASTM frame: STX seq TEXT (ETX|ETB) CS1 CS2 CR LF"""
    if not frame_bytes or frame_bytes[0] != STX:
        return None
    try:
        end_idx = frame_bytes.index(ETX)
        is_final = True
    except ValueError:
        end_idx = frame_bytes.index(ETB)
        is_final = False
    text = frame_bytes[2:end_idx]  # skip STX + sequence number
    checksum_expected = frame_bytes[end_idx + 1:end_idx + 3].decode(errors="ignore")
    checksum_actual = _checksum(frame_bytes[1:end_idx + 1])
    ok = checksum_expected.upper() == checksum_actual.upper()
    return text.decode(errors="ignore"), is_final, ok


def _normalize_test_code_candidates(field: str):
    """An ASTM Universal Test ID field usually looks like '^^^WBC' or '^^^WBC^1'.
    Returns a list of candidate strings to compare against Mapcodes.machine_code."""
    candidates = [field.strip()]
    parts = [p for p in field.split("^") if p.strip()]
    if parts:
        candidates.append(parts[-1].strip())
        candidates.append(parts[0].strip())
    return [c for c in candidates if c]



def _normalize_component_delim(records):
    """v259: بعض الأجهزة (Beckman DxH 520 حسب سجل الجهاز) ترسل ! بدل ^ كفاصل مكوّنات
    (^^^WBC تصل !!!WBC، والعينة 004^ تصل 004!). نقرأ الفاصل المعلن بسجل H (الحرف الرابع: H|\\^&)،
    ولو ما اتضح نكتشفه من أكواد R التي تبدأ بـ !!! ثم نحوّله إلى ^ ليمر على نفس منطق المطابقة. آمن للتكرار."""
    comp = None
    for rec in records:
        if rec[:1].upper() == "H" and len(rec) >= 5:
            c = rec[3]
            if c not in "^|\\&.,;: \t" and not c.isalnum():
                comp = c
            break
    if comp is None:
        for rec in records:
            if rec[:1].upper() == "R":
                f = rec.split("|")
                if len(f) > 2 and f[2].startswith("!!!"):
                    comp = "!"
                    break
    if comp:
        return [r if r[:1].upper() == "H" else r.replace(comp, "^") for r in records]
    return records


# ----------------------------------------------------------------------------
# مطابقة العينة + المريض + الأعلام (تحسينات هذي النسخة)
# ----------------------------------------------------------------------------
def _clean_id(value):
    return (value or "").strip().strip("*").strip()


def _id_variants(sid):
    """كل الصيغ الممكنة للـSpecimen ID الممسوح: الأصلي، ثم الجزء قبل | أو ، أو فاصلة (باركود الريكويست
    القديم كان 19011|BF,CBC)، ثم رقم التسجيل لو كان باركود أنبوب (19011T1)."""
    import re as _re
    sid = _clean_id(sid)
    out = [sid] if sid else []
    head = _re.split(r"[|,;\s]", sid, maxsplit=1)[0].strip() if sid else ""
    if head and head not in out:
        out.append(head)
    m = _re.fullmatch(r"(\d+)[Tt]\d+", head or "")
    if m and m.group(1) not in out:
        out.append(m.group(1))
    return out


def _today_sql():
    """تاريخ اليوم كنص SQL (دالة منفصلة ليسهل اختبارها)."""
    return "date('now','localtime')"


def _find_specimen_order_tests(db, specimen_id):
    """كل صفوف order_tests العائدة لهذا الـSpecimen ID. الترتيب:
    1) tube_barcode (مثل 19011T1)  2) barcode التحليل  3) رقم تسجيل الزيارة
    4) بادئة LIKE كاحتياط أخير. يجرّب كل صيغ _id_variants بالترتيب."""
    base = ("SELECT ot.* FROM order_tests ot JOIN orders o ON o.id = ot.order_id ")
    tail = " ORDER BY ot.created_at DESC, ot.id DESC"
    for sid in _id_variants(specimen_id):
        attempts = (
            ("WHERE ot.tube_barcode=?", (sid,)),
            ("WHERE ot.barcode=?", (sid,)),
            ("WHERE EXISTS (SELECT 1 FROM visits v WHERE v.id=o.visit_id "
             "AND CAST(v.registration_number AS TEXT)=?)", (sid,)),
        )
        for where, params in attempts:
            rows = db.execute(base + where + tail, params).fetchall()
            if rows:
                return rows
    # v264: رقم العينة اليومي (Sample No. مثل 004) — الجهاز يرسل هذا الرقم كـSpecimen ID. يتكرر كل يوم،
    # فنأخذ زيارات اليوم فقط (والأحدث أولاً) حتى لا نكتب على مريض يوم سابق.
    for sid in _id_variants(specimen_id):
        if not sid or not sid.isdigit():
            continue
        rows = db.execute(
            base + "WHERE EXISTS (SELECT 1 FROM visits v WHERE v.id=o.visit_id AND v.sample_no IS NOT NULL "
            "AND v.sample_no<>'' AND CAST(v.sample_no AS INTEGER)=CAST(? AS INTEGER) "
            "AND substr(v.created_at,1,10)=" + _today_sql() + ")" + tail, (sid,)).fetchall()
        if rows:
            return rows
    sid = _clean_id(specimen_id)
    if sid:
        rows = db.execute(base + "WHERE ot.tube_barcode LIKE ? OR ot.barcode LIKE ?" + tail,
                          (sid + "%", sid + "%")).fetchall()
        if rows:
            return rows
    return []


def _stale_visit_date(db, order_test_id):
    """v225: يرجع تاريخ الزيارة (YYYY-MM-DD) لو كانت أقدم من المسموح، وإلا None.
    الإعداد host_stale_guard_days (افتراضي 0 = زيارة اليوم فقط). -1 = تعطيل الحماية."""
    try:
        days = int(get_setting(db, "host_stale_guard_days", "0") or 0)
    except Exception:
        days = 0
    if days < 0:
        return None
    row = db.execute(
        "SELECT v.created_at AS c FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
        "JOIN visits v ON v.id=o.visit_id WHERE ot.id=?", (order_test_id,)).fetchone()
    vd = str(row["c"] or "")[:10] if row else ""
    if not vd:
        return None
    limit = (datetime.now().date() - timedelta(days=days)).isoformat()
    return vd if vd < limit else None


def _patient_for_order_test(db, order_test_id):
    return db.execute(
        "SELECT p.id AS pid, p.full_name, p.full_name_en, p.gender, COALESCE(NULLIF(v.age,''), p.age) AS age, "
        "COALESCE(NULLIF(v.age_unit,''), p.age_unit) AS age_unit, p.birth_date "
        "FROM order_tests ot JOIN orders o ON o.id = ot.order_id "
        "JOIN visits v ON v.id = o.visit_id JOIN patients p ON p.id = v.patient_id "
        "WHERE ot.id=?", (order_test_id,)
    ).fetchone()


def _dob_for_astm(pat):
    """تاريخ الميلاد بصيغة ASTM (YYYYMMDD) لحقل P.8 — الجهاز يحسب منه العمر ويختار
    المدى الطبيعي. لو التاريخ مسجّل نستخدمه، وإلا نشتقه من العمر ووحدته (تقريبي:
    للسنوات يُستخدم 1 يناير حتى يطلع العمر نفسه المكتوب بالزيارة)."""
    if not pat:
        return ""
    try:
        bd = pat["birth_date"] or ""
    except (KeyError, IndexError):
        bd = ""
    digits = "".join(str(int(ch)) for ch in str(bd) if ch.isdecimal())   # أرقام إنكليزية فقط
    if len(digits) >= 8:
        return digits[:8]
    try:
        age = int(float(pat["age"]))
    except (TypeError, ValueError, KeyError):
        return ""
    unit = (pat["age_unit"] or "Years").strip().lower()
    unit = {"سنة": "years", "سنه": "years", "شهر": "months", "اسبوع": "weeks", "أسبوع": "weeks", "يوم": "days"}.get(unit, unit)
    today = datetime.now().date()
    try:
        if unit.startswith("y"):
            return f"{today.year - age:04d}0101"
        if unit.startswith("m"):
            total = today.year * 12 + (today.month - 1) - age
            return f"{total // 12:04d}{total % 12 + 1:02d}{min(today.day, 28):02d}"
        if unit.startswith("w"):
            return (today - timedelta(weeks=age)).strftime("%Y%m%d")
        if unit.startswith("d"):
            return (today - timedelta(days=age)).strftime("%Y%m%d")
    except (ValueError, OverflowError):
        return ""
    return ""


def _flag_for(db, param_id, value_numeric, pat, analyzer):
    """نفس منطق شاشة إدخال النتائج: مرجع حسب جنس/عمر المريض (find_reference_range)
    بدل أول صف مرجعي (كان LIMIT 1 بالنسخة القديمة)."""
    try:
        rng = find_reference_range(
            db, param_id, pat["gender"] if pat else None, pat["age"] if pat else None,
            pat["age_unit"] if pat else None, patient_id=pat["pid"] if pat else None,
            analyzer=analyzer)
    except Exception:
        rng = db.execute("SELECT * FROM reference_ranges WHERE test_parameter_id=? LIMIT 1",
                         (param_id,)).fetchone()
    flag = "Normal"
    if rng and rng["low"] is not None and value_numeric < rng["low"]:
        flag = "Low"
    elif rng and rng["high"] is not None and value_numeric > rng["high"]:
        flag = "High"
        if rng["high"] and value_numeric > rng["high"] * 2:
            flag = "Critical"
    return flag


def _auto_match_param_by_name(db, specimen_tests, code_candidates):
    """احتياط لو ما فيه mapcode للرمز: نطابق رمز الجهاز مع اسم الـparameter
    (تطابق تام، بدون حساسية لحالة الأحرف) داخل التحاليل المطلوبة لهذي العينة
    فقط — فما يخلط مع تحاليل ثانية."""
    for ot in specimen_tests:
        for code in code_candidates:
            row = db.execute(
                "SELECT id AS test_parameter_id, result_type, test_definition_id "
                "FROM test_parameters WHERE test_definition_id=? AND lower(name)=lower(?) LIMIT 1",
                (ot["test_definition_id"], code),
            ).fetchone()
            if row:
                return row
    return None


def _ascii_clean(text):
    out = "".join(ch if ord(ch) < 128 else "" for ch in (text or ""))
    for bad in ("|", "^", "\\", "&", "\r", "\n"):
        out = out.replace(bad, " ")
    return " ".join(out.split())


def _english_name(pat):
    """الاسم الإنجليزي للجهاز: full_name_en من سجل المريض، وإلا نحوّل العربي بدالة البرنامج
    (transliterate_arabic_name)، وإلا نتركه فارغ (الجهاز ما يقبل عربي)."""
    if not pat:
        return ""
    try:
        en = (pat["full_name_en"] or "").strip()
    except (KeyError, IndexError):
        en = ""
    if not en:
        import sys as _sys
        for mod in ("app", "__main__"):
            fn = getattr(_sys.modules.get(mod), "transliterate_arabic_name", None)
            if fn:
                try:
                    en = fn(pat["full_name"]) or ""
                    break
                except Exception:
                    pass
    return _ascii_clean(en)


def build_query_response(db, specimen_id, analyzer_name=None):
    """رد الـLIS على استعلام الجهاز (Q record) بعد قراءة الباركود: معلومات
    المريض + التحاليل المطلوبة. لو العينة غير موجودة يُرد بـ"لا معلومات" (X)."""
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    header = "H|\\^&|||LIS||||||||P|1|" + ts
    sid = _clean_id(specimen_id)
    rows = _find_specimen_order_tests(db, sid)
    if not rows:
        return [header, f"Q|1|^{sid}||||||||||X", "L|1|N"]

    pat = _patient_for_order_test(db, rows[0]["id"])
    name = _english_name(pat)
    parts = name.split()
    name_field = (f"{parts[-1]}^{' '.join(parts[:-1])}" if len(parts) > 1 else name)
    sex = {"male": "M", "female": "F", "ذكر": "M", "انثى": "F", "أنثى": "F"}.get(((pat["gender"] if pat else "") or "").strip().lower(), "U")
    pid = _registration_no(db, rows[0]["id"]) or (str(pat["pid"]) if pat else "")

    def_ids = sorted({r["test_definition_id"] for r in rows})
    codes = []
    if def_ids:
        marks = ",".join("?" * len(def_ids))
        # كل جهاز يرجع له فقط التحاليل المربوطة باسمه بصفحة Mapcodes (machine_name).
        # اسم الجهاز يُعرف من حقل المرسل بسجل H أو من عنوان IP (إعداد analyzer_ip_map).
        # لو ما تعرّفنا على الجهاز، أو ما فيه ربط باسمه، نرجع لسلوك قبل (كل الرموز المفعّلة).
        mrows = db.execute(
            "SELECT m.machine_code, m.machine_name FROM mapcodes m "
            "JOIN test_parameters tp ON tp.id = m.test_parameter_id "
            f"WHERE m.send_enabled=1 AND tp.test_definition_id IN ({marks}) "
            "AND m.machine_code IS NOT NULL AND m.machine_code<>'' ORDER BY m.id", def_ids).fetchall()
        import re as _re
        _norm = lambda x: _re.sub(r"[^a-z0-9]", "", (x or "").lower())
        an = _norm(analyzer_name)
        picked = []
        if an:
            for m in mrows:
                mn = _norm(m["machine_name"])
                if mn and (mn == an or mn in an or an in mn):
                    picked.append(m)
        for m in (picked if picked else mrows):
            if m["machine_code"] not in codes:
                codes.append(m["machine_code"])
    # لا نرسل للجهاز إلا ما له Mapcode إرسال (فيرسل CBC فقط ويُهمل Blood Film وغيره)
    # الجهاز يريد كود طلب واحد (CD = CBC + Diff)، مو كود لكل بارامتر (WBC, RBC...).
    # لو الطلب فيه CBC نرسل ^^^CD فقط؛ بقية التحاليل (Blood Film...) تُهمل لأن الجهاز ما يقرأها.
    if ORDER_CODE_FOR_CBC and def_ids:
        marks = ",".join("?" * len(def_ids))
        drows = db.execute(
            f"SELECT name, code, short_name FROM test_definitions WHERE id IN ({marks})", def_ids).fetchall()
        if any("cbc" in " ".join(str(r[k] or "") for k in ("name", "code", "short_name")).lower() for r in drows):
            codes = [ORDER_CODE_FOR_CBC]
    tests = "\\".join(f"^^^{c}" for c in codes)

    o = [""] * 26
    o[0], o[1], o[2], o[4], o[5], o[11], o[25] = "O", "1", "".join(ch for ch in sid if ch not in "|^\\&"), tests, "R", "A", "Q"
    # P.8 = تاريخ الميلاد (YYYYMMDD) حتى الجهاز يحسب العمر ويطبّق المدى الطبيعي المناسب
    p = f"P|1||{pid}||{name_field}||{_dob_for_astm(pat)}|{sex}"
    return [header, p, "|".join(o), "L|1|N"]


# ----------------------------------------------------------------------------
# v499: تنزيل بيانات المريض لقائمة (Worklist) جهاز DxH 500/520 بدون انتظار سؤال منه
# ----------------------------------------------------------------------------
def _registration_no(db, order_test_id):
    row = db.execute(
        "SELECT v.registration_number AS r FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
        "JOIN visits v ON v.id=o.visit_id WHERE ot.id=?", (order_test_id,)).fetchone()
    return str(row["r"]) if row and row["r"] not in (None, "") else ""


def _analyzer_delims(db):
    """فواصل الجهاز (تكرار، مكوّن، هروب) كما أعلنها بآخر رسالة منه. الافتراضي لأجهزة DxH: \\!~"""
    for row in db.execute(
            "SELECT raw_message FROM host_interface_log WHERE direction='IN' "
            "AND raw_message LIKE 'H|%' ORDER BY id DESC LIMIT 20").fetchall():
        d = (row["raw_message"] or "")[2:5]
        if len(d) == 3 and "|" not in d and not any(c.isalnum() or c.isspace() for c in d):
            return d
    return "\\!~"


def build_download_message(db, order_test_id, delims):
    comp = delims[1]
    pat = _patient_for_order_test(db, order_test_id)
    sid = _registration_no(db, order_test_id)
    if not pat or not sid:
        return None
    parts = [p.replace(comp, " ").replace("~", " ") for p in _english_name(pat).split()]
    if not parts:
        return None
    name = parts[0] if len(parts) == 1 else parts[-1] + comp + " ".join(parts[:-1])
    sex = {"male": "M", "female": "F", "ذكر": "M", "انثى": "F", "أنثى": "F"}.get((pat["gender"] or "").strip().lower(), "U")
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    header = "H|" + delims + "|||LIS|||||||P|LIS2-A|" + ts
    patient = f"P|1||{sid}||{name}||{_dob_for_astm(pat)}|{sex}"
    o = [""] * 26
    o[0], o[1], o[2], o[4], o[5], o[11], o[25] = (
        "O", "1", sid, comp * 3 + (ORDER_CODE_FOR_CBC or "CD"), "R", "A", "O")
    return [header, patient, "|".join(o), "L|1|N"]


def _pending_downloads(db):
    """تحاليل CBC لزيارات اليوم التي ما إلها نتيجة بعد."""
    return db.execute(
        "SELECT ot.id FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
        "JOIN visits v ON v.id=o.visit_id JOIN test_definitions td ON td.id=ot.test_definition_id "
        "WHERE substr(v.created_at,1,10)=" + _today_sql() + " "
        "AND lower(coalesce(td.name,'')||' '||coalesce(td.short_name,'')) LIKE '%cbc%' "
        "AND coalesce(ot.status,'') NOT IN ('Rejected','Completed','Cancelled') "
        "AND NOT EXISTS (SELECT 1 FROM results r WHERE r.order_test_id=ot.id) "
        "ORDER BY ot.id").fetchall()


def _push_pending_orders(conn, addr):
    """يرسل طلباً واحداً جديداً (أو تغيّرت بياناته) بكل مرة، حتى يبقى الاستقبال أولاً."""
    db = get_db()
    try:
        if get_setting(db, "host_push_orders", "1") != "1":
            return
        target = (get_setting(db, "host_push_ip", "192.168.1.104") or "").strip()
        if not addr or addr[0] != target:
            return
        db.execute("CREATE TABLE IF NOT EXISTS host_order_sent "
                   "(order_test_id INTEGER PRIMARY KEY, signature TEXT, sent_at TEXT)")
        db.commit()
        delims = _analyzer_delims(db)
        for row in _pending_downloads(db):
            msg = build_download_message(db, row["id"], delims)
            if not msg:
                continue
            signature = msg[1] + msg[2]
            old = db.execute("SELECT signature FROM host_order_sent WHERE order_test_id=?", (row["id"],)).fetchone()
            if old and old["signature"] == signature:
                continue
            ok = _send_astm_message(conn, msg)
            log_message("OUT", " | ".join(msg), "Sent" if ok else "Error",
                        "Order download" + ("" if ok else " (no ACK from analyzer)"))
            if ok:
                db.execute("INSERT OR REPLACE INTO host_order_sent VALUES (?,?,?)",
                           (row["id"], signature, datetime.now().isoformat(timespec="seconds")))
                db.commit()
            else:
                time.sleep(10)
            return
    finally:
        db.close()


def _extract_query_ids(records):
    ids = []
    for rec in records:
        if rec[:1].upper() == "Q":
            raw = rec.split("|")[2] if len(rec.split("|")) > 2 else ""
            parts = [p.strip() for p in raw.split("^") if p.strip()]
            if parts:
                ids.append(parts[-1])
    return ids


def _read_ack(conn, timeout=5.0):
    conn.settimeout(timeout)
    try:
        while True:
            b = conn.recv(1)
            if not b:
                return None
            if b[0] in (ACK, NAK, ENQ):
                return b[0]
    except socket.timeout:
        return None
    finally:
        conn.settimeout(30)


def _send_astm_message(conn, records):
    """يرسل رسالة ASTM كاملة للجهاز على نفس الاتصال: ENQ -> ACK، ثم إطارات
    (STX seq نص ETX/ETB checksum CR LF) كل إطار ينتظر ACK، ثم EOT."""
    conn.sendall(bytes([ENQ]))
    if _read_ack(conn) != ACK:
        return False
    text = ("\r".join(records) + "\r").encode("ascii", errors="replace")
    chunks = [text[i:i + 240] for i in range(0, len(text), 240)] or [b""]
    for i, chunk in enumerate(chunks):
        seq = str((i + 1) % 8).encode()
        term = bytes([ETX]) if i == len(chunks) - 1 else bytes([ETB])
        body = seq + chunk + term
        frame = bytes([STX]) + body + _checksum(body).encode() + b"\r\n"
        for _attempt in range(3):
            conn.sendall(frame)
            ack = _read_ack(conn)
            if ack == ACK:
                break
        else:
            conn.sendall(bytes([EOT]))
            return False
    conn.sendall(bytes([EOT]))
    return True


def process_astm_message(records):
    """records: list of ASTM record strings (already split on CR), e.g.
    ['H|\\^&|...', 'P|1||009||SALIH ABASS...', 'O|1|009||...', 'R|1|^^^WBC|7.87|10*3/uL|...', 'L|1|N']"""
    records = _normalize_component_delim(records)   # v264: فاصل مكوّنات !
    db = get_db()
    specimen_id = None
    specimen_tests = None      # order_tests العائدة لهذي العينة (تُحمَّل مرة وحدة)
    matched = []
    unmatched = []
    auto_send = get_setting(db, "host_auto_send_to_reception", "0") == "1"

    for rec in records:
        if not rec:
            continue
        fields = rec.split("|")
        rec_type = fields[0][:1].upper() if fields[0] else ""

        if rec_type == "O" and len(fields) > 2 and fields[2].strip():
            specimen_id = _clean_id(fields[2].split("^")[0])
            specimen_tests = None
        elif rec_type == "P" and not specimen_id and len(fields) > 3 and fields[3].strip():
            # fallback: some analyzers only send the ID in the Patient record
            specimen_id = _clean_id(fields[3].split("^")[0])
            specimen_tests = None

        elif rec_type == "R" and len(fields) > 4:
            test_field = fields[2]
            value_field = fields[3].strip()
            if "^" in value_field and re.match(r"^[-+]?\d", value_field):   # v264: 6.82^ h → 6.82 (الجهاز يلصق علَماً بالقيمة)
                value_field = value_field.split("^")[0].strip()
            units_field = fields[4].strip() if len(fields) > 4 else ""
            candidates = _normalize_test_code_candidates(test_field)

            if not specimen_id:
                unmatched.append(f"{test_field}={value_field} (no specimen id yet)")
                continue
            if specimen_tests is None:
                specimen_tests = _find_specimen_order_tests(db, specimen_id)

            mapcode = None
            for code in candidates:
                mapcode = db.execute(
                    "SELECT m.*, tp.id as test_parameter_id, tp.result_type, tp.test_definition_id "
                    "FROM mapcodes m JOIN test_parameters tp ON tp.id = m.test_parameter_id "
                    "WHERE m.receive_enabled=1 AND m.machine_code=? COLLATE NOCASE "
                    "AND tp.test_definition_id IN (SELECT test_definition_id FROM order_tests WHERE id IN ({ids})) "
                    "LIMIT 1".format(ids=",".join(str(int(t["id"])) for t in specimen_tests) or "0"),
                    (code,),
                ).fetchone()
                if mapcode:
                    break
            if not mapcode:
                # الأولوية لرمز مطابق ضمن تحاليل هذي العينة؛ لو ما وُجد نجرب أي mapcode عام
                for code in candidates:
                    mapcode = db.execute(
                        "SELECT m.*, tp.id as test_parameter_id, tp.result_type, tp.test_definition_id "
                        "FROM mapcodes m JOIN test_parameters tp ON tp.id = m.test_parameter_id "
                        "WHERE m.receive_enabled=1 AND m.machine_code=? COLLATE NOCASE LIMIT 1",
                        (code,),
                    ).fetchone()
                    if mapcode:
                        break
            if not mapcode:
                mapcode = _auto_match_param_by_name(db, specimen_tests, candidates)
            if not mapcode:
                unmatched.append(f"{test_field}={value_field}")
                continue

            order_test = next(
                (t for t in specimen_tests if t["test_definition_id"] == mapcode["test_definition_id"]), None)
            if not order_test:
                unmatched.append(f"{test_field}={value_field} (specimen '{specimen_id}' not found/not ordered)")
                continue

            pat = _patient_for_order_test(db, order_test["id"])
            analyzer = order_test["analyzer"] if "analyzer" in order_test.keys() else None
            param_id = mapcode["test_parameter_id"]
            flag = "Normal"
            value_numeric = None
            value_text = None
            if mapcode["result_type"] == "Numeric":
                try:
                    value_numeric = float(value_field)
                    flag = _flag_for(db, param_id, value_numeric, pat, analyzer)
                except ValueError:
                    value_text = value_field
                    # v466: الجهاز يرسل ‎>200 أو ‎<5 — تنعلّم High/Low بدل Normal
                    try:
                        from database import find_reference_range as _frr, lis_text_flag
                        flag = lis_text_flag(value_field, _frr(
                            db, param_id, pat["gender"] if pat else None, pat["age"] if pat else None,
                            pat["age_unit"] if pat else None, patient_id=pat["pid"] if pat else None, analyzer=analyzer))
                    except Exception as exc:
                        print("text flag failed:", exc)
            else:
                value_text = value_field

            now = datetime.now().isoformat(timespec="seconds")
            existing = db.execute(
                "SELECT id, value_numeric, value_text, flag FROM results "
                "WHERE order_test_id=? AND test_parameter_id=?",
                (order_test["id"], param_id),
            ).fetchone()
            if existing:
                if existing["value_numeric"] != value_numeric or existing["value_text"] != value_text:
                    # v225: لا نكتب فوق نتيجة موجودة لزيارة قديمة (سبب ظهور مريض الأمس بتقرير اليوم
                    # عندما يرسل الجهاز Specimen ID يعود لزيارة سابقة). تُسجَّل كغير مطابقة ولا تُحفظ.
                    _stale = _stale_visit_date(db, order_test["id"])
                    if _stale:
                        unmatched.append(f"{test_field}={value_field} (specimen '{specimen_id}' belongs to old visit {_stale} - NOT saved)")
                        continue
                    try:
                        db.execute(
                            "INSERT INTO result_history (result_id, order_test_id, test_parameter_id, "
                            "prev_value_numeric, prev_value_text, prev_flag, changed_by, changed_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                            (existing["id"], order_test["id"], param_id, existing["value_numeric"],
                             existing["value_text"], existing["flag"], None, now),
                        )
                    except Exception:
                        pass
                db.execute(
                    "UPDATE results SET value_numeric=?, value_text=?, flag=?, entered_at=? WHERE id=?",
                    (value_numeric, value_text, flag, now, existing["id"]),
                )
            else:
                db.execute(
                    "INSERT INTO results (order_test_id, test_parameter_id, value_numeric, value_text, flag, entered_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (order_test["id"], param_id, value_numeric, value_text, flag, now),
                )
            db.execute("UPDATE order_tests SET status='Completed' WHERE id=? AND status NOT IN ('Rejected')",
                       (order_test["id"],))
            if auto_send:
                db.execute(
                    "UPDATE order_tests SET sent_to_reception=1, sent_to_reception_at=?, reception_seen=0 "
                    "WHERE id=? AND sent_to_reception=0", (now, order_test["id"]))
            matched.append(f"{test_field}={value_field}{(' ' + units_field) if units_field else ''}")

    db.commit()
    db.close()
    summary = f"Specimen {specimen_id or '?'}: matched={len(matched)} unmatched={len(unmatched)}"
    if unmatched:
        summary += " | Unmatched: " + "; ".join(unmatched)
    status = "Processed" if matched else ("Unmatched" if unmatched else "Empty")
    return summary, status


def _analyzer_name_for(records, addr, db):
    """اسم الجهاز الذي سأل: 1) من إعداد analyzer_ip_map بصيغة 192.168.1.10=E411;192.168.1.11=Pure
    2) من حقل المرسل بسجل H (H.5). يرجّع "" لو ما انعرف."""
    try:
        ip = addr[0] if addr else ""
        raw = get_setting(db, "analyzer_ip_map", "") or ""
        for part in raw.replace("\n", ";").split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                if k.strip() and k.strip() == ip:
                    return v.strip()
    except Exception:
        pass
    for rec in records:
        if rec[:1].upper() == "H":
            f = rec.split("|")
            if len(f) > 4 and f[4].strip():
                return f[4].split("^")[0].strip()
    return ""


def _handle_connection(conn, addr):
    conn.settimeout(3)
    log_message("SYSTEM", "", "Connected", f"Analyzer connected from {addr[0] if addr else '?'}")
    buffer = b""
    frames_text = []
    got_enq = False
    try:
        while not _stop_flag.is_set():
            try:
                conn.settimeout(3)
                data = conn.recv(4096)
            except socket.timeout:
                if not buffer and not frames_text and not got_enq:
                    try:
                        _push_pending_orders(conn, addr)
                    except (ConnectionError, OSError):
                        raise
                    except Exception as e:
                        log_message("OUT", "", "Error", f"Order download failed: {e}")
                else:
                    got_enq = False
                continue
            if not data:
                break
            buffer += data

            while buffer:
                b0 = buffer[0]
                if b0 == ENQ:
                    got_enq = True
                    conn.sendall(bytes([ACK]))
                    buffer = buffer[1:]
                elif b0 == STX:
                    if ETX in buffer or ETB in buffer:
                        # a full frame needs the terminator plus 2 checksum chars + CR LF
                        idx_etx = buffer.index(ETX) if ETX in buffer else None
                        idx_etb = buffer.index(ETB) if ETB in buffer else None
                        candidates_idx = [i for i in (idx_etx, idx_etb) if i is not None]
                        if not candidates_idx:
                            break
                        end_idx = min(candidates_idx)
                        frame_end = end_idx + 3  # + 2 checksum chars
                        if len(buffer) < frame_end + 2:  # + CR LF
                            break
                        frame = buffer[:frame_end + 2]
                        buffer = buffer[frame_end + 2:]
                        parsed = _split_frame(frame)
                        if parsed is None:
                            conn.sendall(bytes([NAK]))
                            continue
                        text, is_final, ok = parsed
                        if ok:
                            frames_text.append(text)
                            conn.sendall(bytes([ACK]))
                        else:
                            conn.sendall(bytes([NAK]))
                    else:
                        break
                elif b0 == EOT:
                    buffer = buffer[1:]
                    if frames_text:
                        full_text = "".join(frames_text)
                        raw_log = full_text.replace("\r", " | ")
                        records = _normalize_component_delim(full_text.split("\r"))
                        query_ids = _extract_query_ids(records)
                        if query_ids:
                            # الجهاز يسأل عن معلومات عينة (بعد قراءة الباركود) —
                            # نرد على نفس الاتصال بمعلومات المريض والتحاليل.
                            log_message("IN", raw_log, "Query", "Host query: " + ", ".join(query_ids))
                            try:
                                qdb = get_db()
                                _an = _analyzer_name_for(records, addr, qdb)
                                for qid in query_ids:
                                    reply = build_query_response(qdb, qid, _an)
                                    sent = _send_astm_message(conn, reply)
                                    log_message("OUT", " | ".join(reply), "Sent" if sent else "Error",
                                                f"Reply to query {qid}" + ("" if sent else " (no ACK from analyzer)"))
                                qdb.close()
                            except Exception as e:
                                log_message("OUT", "", "Error", f"Query reply failed: {e}")
                        else:
                            try:
                                summary, status = process_astm_message(records)
                            except Exception as e:
                                summary, status = f"Error while processing: {e}", "Error"
                            log_message("IN", raw_log, status, summary)
                        frames_text = []
                    got_enq = False
                else:
                    # unexpected byte, drop it
                    buffer = buffer[1:]
    except socket.timeout:
        pass
    except (ConnectionResetError, OSError):
        pass
    finally:
        log_message("SYSTEM", "", "Disconnected", f"Analyzer disconnected {addr[0] if addr else '?'}")
        conn.close()


def _serve_forever(host, port):
    global _server_socket
    _server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    _server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        _server_socket.bind((host, port))
        _server_socket.listen(5)
        _server_socket.settimeout(1.0)
        log_message("SYSTEM", "", "Started", f"Host Interface listening on {host}:{port}")
    except Exception as e:
        log_message("SYSTEM", "", "Error", f"Could not start listener on {host}:{port} - {e}")
        return

    while not _stop_flag.is_set():
        try:
            conn, addr = _server_socket.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        threading.Thread(target=_handle_connection, args=(conn, addr), daemon=True).start()

    try:
        _server_socket.close()
    except OSError:
        pass


def _v264_fix_mapcodes():
    """v264 (مرة عند كل تشغيل، آمنة للتكرار): (1) حذف أكواد !!!XXX التي أنشأها الربط التلقائي بسبب فاصل ! (كان بينها !!!HCT مربوط بـRetic Count)،
    (2) إضافة LY/MO/NE/EO/BA (نسب بلا %) لأجهزة DxH من أكواد LY%/MO%/NE%/EO%/BA% الموجودة."""
    try:
        db = get_db()
        db.execute("DELETE FROM mapcodes WHERE machine_code LIKE '%!%'")
        for base in ("LY", "MO", "NE", "EO", "BA"):
            db.execute(
                "INSERT INTO mapcodes (test_parameter_id, machine_name, machine_code, send_enabled, receive_enabled) "
                "SELECT m.test_parameter_id, m.machine_name, ?, 0, 1 FROM mapcodes m "
                "WHERE m.machine_code=? AND m.machine_name LIKE '%DxH%' AND NOT EXISTS ("
                "SELECT 1 FROM mapcodes x WHERE x.machine_name=m.machine_name AND x.machine_code=?)",
                (base, base + "%", base))
        db.commit()
        db.close()
    except Exception:
        pass


def start_listener_if_enabled():
    """Call once at application startup. Reads settings and starts the
    background listener thread if the supervisor has enabled it."""
    global _server_thread
    _v264_fix_mapcodes()
    try:
        restore_analyzer_backup()   # v266
    except Exception:
        pass
    try:
        start_persist_thread()      # v266
    except Exception:
        pass
    db = get_db()
    enabled = get_setting(db, "host_listener_enabled", "0") == "1"
    host = get_setting(db, "host_listener_ip", "0.0.0.0")
    port = int(get_setting(db, "host_listener_port", "5000") or 5000)
    db.close()
    if not enabled:
        return
    if _server_thread and _server_thread.is_alive():
        return
    _stop_flag.clear()
    _server_thread = threading.Thread(target=_serve_forever, args=(host, port), daemon=True)
    _server_thread.start()


def stop_listener():
    _stop_flag.set()
    if _server_socket:
        try:
            _server_socket.close()
        except OSError:
            pass


# =====================================================================
# v266: حفظ إعدادات ربط الأجهزة بنسخة احتياطية مستقلة عن قاعدة البيانات
# السبب: عند انطفاء الحاسبة فجأة أو تشغيل البرنامج من مجلد/قاعدة مختلفة كانت إعدادات المستمع
# (التفعيل/المنفذ/IP) واسم الجهاز (analyzer_ip_map) وتعريفات الأجهزة (plus_devices) والرموز (mapcodes)
# تضيع أو ترجع قديمة. الآن تُحفظ كل ٣٠ ثانية وعند كل تغيير بملفّين JSON (بجانب القاعدة + ProgramData)
# مع fsync، وتُسترجع عند كل تشغيل قبل بدء المستمعات. (idempotent؛ لا تكتب فوق شيء أحدث من النسخة).
# =====================================================================
import json as _json
import os as _os

_PERSIST_KEY_RE = re.compile(r"^(host_|analyzer_|plus_hl7|plus_serial)")
_persist_thread = None
_persist_last = None


def _persist_paths():
    paths = []
    try:
        from database import DB_PATH
        paths.append(_os.path.join(_os.path.dirname(_os.path.abspath(DB_PATH)), "analyzer_settings_backup.json"))
    except Exception:
        pass
    base = _os.environ.get("PROGRAMDATA") or _os.environ.get("APPDATA") or _os.path.expanduser("~")
    paths.append(_os.path.join(base, "LabSystem", "analyzer_settings_backup.json"))
    return paths


def _persist_collect():
    db = get_db()
    try:
        data = {"v": 1, "saved_at": datetime.now().isoformat(timespec="seconds"), "settings": {}, "devices": [], "mapcodes": []}
        for r in db.execute("SELECT key, value FROM settings").fetchall():
            k = r[0]
            if k and _PERSIST_KEY_RE.match(str(k)):
                data["settings"][k] = r[1]
        try:
            for r in db.execute("SELECT name, brand, model, profile, mapping, created_at FROM plus_devices ORDER BY id").fetchall():
                data["devices"].append(list(r))
        except Exception:
            pass
        try:
            for r in db.execute("SELECT test_parameter_id, machine_name, machine_code, send_enabled, receive_enabled FROM mapcodes").fetchall():
                data["mapcodes"].append(list(r))
        except Exception:
            pass
        return data
    finally:
        try:
            db.close()
        except Exception:
            pass


def save_analyzer_backup(force=False):
    """يكتب نسخة الإعدادات بملفّين (تكتب فقط لو تغيّر المحتوى). يرجّع True إن كتب."""
    global _persist_last
    try:
        data = _persist_collect()
        body = {k: v for k, v in data.items() if k != "saved_at"}
        sig = _json.dumps(body, sort_keys=True, ensure_ascii=False, default=str)
        if not force and sig == _persist_last:
            return False
        txt = _json.dumps(data, ensure_ascii=False, indent=1, default=str)
        ok = False
        for p in _persist_paths():
            try:
                _os.makedirs(_os.path.dirname(p), exist_ok=True)
                tmp = p + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(txt)
                    f.flush()
                    _os.fsync(f.fileno())
                _os.replace(tmp, p)
                ok = True
            except Exception:
                pass
        if ok:
            _persist_last = sig
        return ok
    except Exception:
        return False


def _persist_read():
    """أحدث نسخة سليمة من الملفّين."""
    best = None
    for p in _persist_paths():
        try:
            with open(p, "r", encoding="utf-8") as f:
                d = _json.load(f)
            if isinstance(d, dict) and d.get("settings") is not None:
                if best is None or str(d.get("saved_at", "")) > str(best.get("saved_at", "")):
                    best = d
        except Exception:
            continue
    return best


def restore_analyzer_backup():
    """يسترجع الإعدادات من النسخة الاحتياطية إن كانت قاعدة البيانات ناقصة أو أقدم منها. يرجّع عدد ما استُرجع."""
    d = _persist_read()
    if not d:
        return 0
    n = 0
    db = None
    try:
        db = get_db()
        for k, v in (d.get("settings") or {}).items():
            if not _PERSIST_KEY_RE.match(str(k)):
                continue
            cur = get_setting(db, k, None)
            if cur is None or str(cur) != str(v):
                set_setting(db, k, "" if v is None else str(v))
                n += 1
        try:
            have = db.execute("SELECT COUNT(*) FROM plus_devices").fetchone()[0]
            if have == 0:
                for r in d.get("devices") or []:
                    db.execute("INSERT INTO plus_devices (name, brand, model, profile, mapping, created_at) VALUES (?,?,?,?,?,?)", r)
                    n += 1
        except Exception:
            pass
        try:
            for r in d.get("mapcodes") or []:
                if "!" in str(r[2] or ""):   # v268: أكواد !!!XXX خاطئة (ينظفها التشغيل) لا تُسترجع
                    continue
                x = db.execute("SELECT 1 FROM mapcodes WHERE test_parameter_id=? AND machine_name=? AND machine_code=? COLLATE NOCASE", (r[0], r[1], r[2])).fetchone()
                if not x:
                    db.execute("INSERT INTO mapcodes (test_parameter_id, machine_name, machine_code, send_enabled, receive_enabled) VALUES (?,?,?,?,?)", r)
                    n += 1
        except Exception:
            pass
        db.commit()
    except Exception:
        n = 0
    finally:
        try:
            if db:
                db.close()
        except Exception:
            pass
    if n:
        log_message("SYS", "restore_analyzer_backup", "Restored", f"استُرجع {n} عنصر من نسخة إعدادات الأجهزة")
    return n


def _persist_loop():
    while not _stop_flag.is_set():
        save_analyzer_backup()
        for _ in range(30):
            if _stop_flag.is_set():
                break
            time.sleep(1)


def start_persist_thread():
    global _persist_thread
    if _persist_thread and _persist_thread.is_alive():
        return
    _persist_thread = threading.Thread(target=_persist_loop, daemon=True)
    _persist_thread.start()
