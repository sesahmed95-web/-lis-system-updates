# -*- coding: utf-8 -*-
"""
catalog_sync.py (v160) — مزامنة تعريفات التحاليل (البارامترات + الوحدات + المدى) من جهاز المصمم إلى العملاء.
الحل الجذري لمشكلة «تحليل بلا حقول» (PT/PTT/TSH/FT4...): التحديث ينقل الكود فقط، أما التعريفات فهي ببيانات القاعدة
فكانت لا تصل. الآن: المصمم يولّد catalog_pack_data.py من قاعدته (tools/make_catalog_pack.py) فيدخل بحزمة التحديث،
وعند العميل يُطبَّق تلقائياً مرة لكل نسخة بيانات.
قواعد الأمان: لا يحذف ولا يعدّل أي نتيجة/مريض/سعر/اسم. فقط يضيف الناقص:
  - تحليل غير موجود (بالرمز ثم بالاسم)  -> يُضاف بكل باراميتراته ومداه.
  - تحليل موجود ينقصه بارامتر (بالاسم)  -> يُضاف البارامتر.
  - بارامتر موجود بلا مدى مرجعي        -> يُضاف المدى. ووحدة فارغة -> تُملأ.
"""
import base64
import hashlib
import json
import zlib

SKIP_TD = {"id"}
SKIP_TP = {"id", "test_definition_id"}
SKIP_RR = {"id", "test_parameter_id"}


def _cols(db, table):
    return [r[1] for r in db.execute("PRAGMA table_info(%s)" % table).fetchall()]


def _norm(s):
    return " ".join(str(s or "").lower().split())


def export_pack(db):
    tdc, tpc, rrc = _cols(db, "test_definitions"), _cols(db, "test_parameters"), _cols(db, "reference_ranges")
    tdk = [c for c in tdc if c not in SKIP_TD and c != "section_id"]
    tpk = [c for c in tpc if c not in SKIP_TP]
    rrk = [c for c in rrc if c not in SKIP_RR]
    out = []
    for td in db.execute("SELECT * FROM test_definitions").fetchall():
        d = {k: td[k] for k in tdk}
        d["parameters"] = []
        for tp in db.execute("SELECT * FROM test_parameters WHERE test_definition_id=? ORDER BY sort_order, id", (td["id"],)).fetchall():
            p = {k: tp[k] for k in tpk}
            p["ranges"] = [{k: r[k] for k in rrk} for r in
                           db.execute("SELECT * FROM reference_ranges WHERE test_parameter_id=?", (tp["id"],)).fetchall()]
            d["parameters"].append(p)
        out.append(d)
    return {"format": "lis-catalog-pack", "tests": out}


def pack_to_py(pack):
    raw = zlib.compress(json.dumps(pack, ensure_ascii=False, default=str).encode("utf-8"), 9)
    b = base64.b64encode(raw).decode("ascii")
    lines = [b[i:i + 100] for i in range(0, len(b), 100)]
    return ("# -*- coding: utf-8 -*-\n# مولَّد تلقائياً بواسطة tools/make_catalog_pack.py — لا تعدّله يدوياً\nPACK_B64 = (\n"
            + "\n".join('    "%s"' % ln for ln in lines) + "\n)\n")


def load_pack():
    try:
        import catalog_pack_data as d
        return json.loads(zlib.decompress(base64.b64decode(d.PACK_B64)).decode("utf-8"))
    except Exception:
        return None


def pack_hash(pack):
    return hashlib.sha1(json.dumps(pack, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:12]


def _insert(db, table, rec, skip):
    cols = [c for c in _cols(db, table) if c in rec and c not in skip]
    cur = db.execute("INSERT INTO %s (%s) VALUES (%s)" % (table, ",".join(cols), ",".join("?" * len(cols))),
                     [rec[c] for c in cols])
    return cur.lastrowid


def apply_pack(db, pack):
    res = {"tests_added": 0, "params_added": 0, "ranges_added": 0, "units_filled": 0, "tests_seen": 0}
    by_code, by_name = {}, {}
    for r in db.execute("SELECT id, code, name FROM test_definitions").fetchall():
        if r["code"]:
            by_code[_norm(r["code"])] = r["id"]
        by_name[_norm(r["name"])] = r["id"]
    td_cols = _cols(db, "test_definitions")
    for t in pack.get("tests", []):
        res["tests_seen"] += 1
        tid = by_code.get(_norm(t.get("code"))) or by_name.get(_norm(t.get("name")))
        if not tid:
            rec = {k: v for k, v in t.items() if k != "parameters" and k in td_cols}
            if not rec.get("name"):
                continue
            tid = _insert(db, "test_definitions", rec, SKIP_TD)
            res["tests_added"] += 1
            by_name[_norm(t.get("name"))] = tid
            if t.get("code"):
                by_code[_norm(t.get("code"))] = tid
        have = {}
        for r in db.execute("SELECT id, name, unit FROM test_parameters WHERE test_definition_id=?", (tid,)).fetchall():
            have[_norm(r["name"])] = r
        for p in t.get("parameters", []):
            key = _norm(p.get("name"))
            if not key:
                continue
            if key in have:
                pid = have[key]["id"]
                if p.get("unit") and not (have[key]["unit"] or "").strip():
                    db.execute("UPDATE test_parameters SET unit=? WHERE id=?", (p["unit"], pid))
                    res["units_filled"] += 1
            else:
                rec = dict(p)
                rec["test_definition_id"] = tid
                pid = _insert(db, "test_parameters", rec, {"id"})
                res["params_added"] += 1
            if not db.execute("SELECT 1 FROM reference_ranges WHERE test_parameter_id=? LIMIT 1", (pid,)).fetchone():
                for rg in (p.get("ranges") or []):
                    rr = dict(rg)
                    rr["test_parameter_id"] = pid
                    _insert(db, "reference_ranges", rr, {"id"})
                    res["ranges_added"] += 1
    return res


def auto_apply(db, get_setting, set_setting):
    """يُطبَّق مرة لكل نسخة بيانات. يرجّع None إن لا يوجد شي جديد."""
    pack = load_pack()
    if not pack:
        return None
    h = pack_hash(pack)
    if get_setting(db, "catalog_pack_applied", "") == h:
        return None
    res = apply_pack(db, pack)
    set_setting(db, "catalog_pack_applied", h)
    db.commit()
    res["hash"] = h
    return res


def report(db, names=("PT", "PTT", "TSH", "FT4", "INR")):
    """تقرير تشخيصي: لكل تحليل اسمه/رمزه يحوي أحد الكلمات: عدد البارامترات ونوع نتيجتها."""
    out = []
    for r in db.execute("SELECT id, code, name FROM test_definitions").fetchall():
        txt = ((r["code"] or "") + " " + (r["name"] or "")).upper()
        if any(n in txt for n in names):
            ps = db.execute("SELECT name, unit, result_type FROM test_parameters WHERE test_definition_id=?", (r["id"],)).fetchall()
            out.append({"id": r["id"], "code": r["code"], "name": r["name"], "n_params": len(ps),
                        "params": [[p["name"], p["unit"], p["result_type"]] for p in ps]})
    return out
