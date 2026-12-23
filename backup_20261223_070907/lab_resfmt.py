# -*- coding: utf-8 -*-
"""v308: تنسيق نتيجة (غامق/ناعم/خط تحت/محاذاة/؟ !/حجم/خط/لون/تباعد أسطر/تباعد كلمات/تظليل) لكل زيارة ولكل حقل — جدول result_fmt جديد، لا يمس أي جدول قديم."""
import json, re
from flask import request, jsonify
from markupsafe import Markup

FONTS = ["Arial", "Times New Roman", "Tahoma", "Segoe UI", "Calibri", "Verdana", "Georgia", "Courier New"]
_KEY = re.compile(r"^[\w .,'()/+\-%\u0600-\u06FF]{1,60}$")


def clean_entry(d):
    out = {}
    if not isinstance(d, dict):
        return out
    for k in ("bold", "narrow", "under"):
        if d.get(k) in (1, True, "1"):
            out[k] = 1
    if d.get("align") in ("left", "center", "right"):
        out["align"] = d["align"]
    if d.get("mark") in ("?", "!"):
        out["mark"] = d["mark"]
    try:   # v323: التباعد بين الباراميترات (px) — يُخزَّن بالمفتاح الخاص __rowgap ويُطبَّق على كل صفوف التقرير
        g = int(float(d.get("gap")))
        if 0 <= g <= 40:
            out["gap"] = g
    except (TypeError, ValueError):
        pass
    try:   # v322: تباعد الأسطر مثل الوورد (1.0 / 1.15 / 1.5 / 2.0 / 2.5 / 3.0)
        lh = round(float(d.get("lh")), 2)
        if lh in (1.0, 1.15, 1.5, 2.0, 2.5, 3.0):
            out["lh"] = lh
    except (TypeError, ValueError):
        pass
    try:   # v324: التباعد بين الكلمات (px) — سالب يضيّق، موجب يوسّع
        ws = round(float(d.get("ws")), 1)
        if -5 <= ws <= 30:
            out["ws"] = ws
    except (TypeError, ValueError):
        pass
    if isinstance(d.get("bg"), str) and re.match(r"^#[0-9a-fA-F]{6}$", d["bg"]):   # v324: تظليل الحقل (لون الخلفية)
        out["bg"] = d["bg"].lower()
    try:
        sz = int(float(d.get("size")))
        if 8 <= sz <= 40:
            out["size"] = sz
    except (TypeError, ValueError):
        pass
    if d.get("family") in FONTS:
        out["family"] = d["family"]
    if isinstance(d.get("color"), str) and re.match(r"^#[0-9a-fA-F]{6}$", d["color"]):
        out["color"] = d["color"].lower()
    return out


def register(app, get_db, login_required):
    def ensure(db):
        db.execute("CREATE TABLE IF NOT EXISTS result_fmt (visit_id INTEGER NOT NULL, fkey TEXT NOT NULL, fmt TEXT NOT NULL, PRIMARY KEY (visit_id, fkey))")

    def visit_codes(db, visit_id):
        try:
            return {str(r["code"]).lower() for r in db.execute(
                "SELECT td.code AS code FROM order_tests ot JOIN orders o ON o.id=ot.order_id "
                "JOIN test_definitions td ON td.id=ot.test_definition_id WHERE o.visit_id=?", (visit_id,)) if r["code"]}
        except Exception:
            return set()

    def load(visit_id, only_code=None):
        db = get_db()
        try:
            ensure(db)
            own = {r["fkey"]: json.loads(r["fmt"]) for r in db.execute("SELECT fkey, fmt FROM result_fmt WHERE visit_id=?", (visit_id,))}
            if visit_id == 0:
                return own
            # v314b: الافتراضي لكل المرضى يُحفظ لكل (تقرير + اسم حقل) بالمفتاح  رمز_التحليل/اسم_الحقل  فلا يتأثر تقرير ثاني بنفس اسم الحقل
            codes = {only_code.lower()} if only_code else visit_codes(db, visit_id)
            out = {}
            for r in db.execute("SELECT fkey, fmt FROM result_fmt WHERE visit_id=0 AND fkey='__rowgap'"):   # v323: افتراضي عام للتباعد بين الباراميترات
                out["__rowgap"] = json.loads(r["fmt"])
            for r in db.execute("SELECT fkey, fmt FROM result_fmt WHERE visit_id=0"):
                head, sep, rest = r["fkey"].partition("/")
                if sep and head.lower() in codes:
                    out[rest] = json.loads(r["fmt"])
            out.update(own)
            return {k: v for k, v in out.items() if not v.get("_none")}
        except Exception:
            return {}
        finally:
            try: db.close()
            except Exception: pass

    def current_visit():
        va = (request.view_args or {}) if request else {}
        if va.get("visit_id"):
            return int(va["visit_id"])
        if va.get("order_test_id"):
            db = get_db()
            try:
                # v310: رقم الزيارة الحقيقي (orders.visit_id) وليس رقم الطلب order_id — ممكن يختلفون عند العميل
                r = db.execute("SELECT o.visit_id AS vid FROM order_tests ot JOIN orders o ON o.id=ot.order_id WHERE ot.id=?", (va["order_test_id"],)).fetchone()
                return int(r["vid"]) if r and r["vid"] else 0
            except Exception:
                return 0
            finally:
                try: db.close()
                except Exception: pass
        return 0

    def payload():
        try:
            v = current_visit()
            code = None
            va = (request.view_args or {}) if request else {}
            if va.get("order_test_id"):
                _db = get_db()
                try:
                    _r = _db.execute("SELECT td.code AS code FROM order_tests ot JOIN test_definitions td ON td.id=ot.test_definition_id WHERE ot.id=?", (va["order_test_id"],)).fetchone()
                    code = _r["code"] if _r else None
                finally:
                    try: _db.close()
                    except Exception: pass
            return Markup("<script>window.__RESFMT=%s;</script>" % json.dumps(load(v, code) if v else {}, ensure_ascii=False).replace("</", "<\\/"))
        except Exception:
            return Markup("")
    app.jinja_env.globals["resfmt_payload"] = payload

    @app.route("/api/result-fmt/<int:visit_id>", methods=["GET", "POST"], endpoint="lab_resfmt_api")
    @login_required
    def api(visit_id):
        if request.method == "GET":
            return jsonify(ok=True, fmt=load(visit_id, request.args.get("code")))
        d = request.get_json(silent=True) or {}
        key = str(d.get("key") or "").strip().lower()
        if not _KEY.match(key):
            return jsonify(ok=False, error="مفتاح غير صالح"), 400
        e = clean_entry(d.get("fmt"))
        db = get_db()
        try:
            ensure(db)
            if e:
                db.execute("INSERT OR REPLACE INTO result_fmt (visit_id, fkey, fmt) VALUES (?,?,?)", (visit_id, key, json.dumps(e)))
            else:
                has_def = visit_id != 0 and any(db.execute("SELECT 1 FROM result_fmt WHERE visit_id=0 AND fkey=?", (c + "/" + key,)).fetchone() for c in visit_codes(db, visit_id))
                if has_def:   # لهذا المريض بدون تنسيق رغم وجود افتراضي
                    db.execute("INSERT OR REPLACE INTO result_fmt (visit_id, fkey, fmt) VALUES (?,?,?)", (visit_id, key, json.dumps({"_none": 1})))
                else:
                    db.execute("DELETE FROM result_fmt WHERE visit_id=? AND fkey=?", (visit_id, key))
            db.commit()
        finally:
            db.close()
        return jsonify(ok=True, fmt=load(visit_id))
