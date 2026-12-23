"""أسعار فلم الدم ونخاع العظم (مباشر / مرسل من مختبر / مسحوب بمختبر آخر) وأجور السحب.
الحقل الفارغ = يبقى البرنامج على سعره/أجره الحالي."""
import sys
from datetime import date
from flask import request, redirect, url_for, flash, render_template_string
from database import get_db

COLS = [("bf", "Blood Film"), ("bfr", "Blood Film and Retic Count"), ("a", "BMA"), ("ab", "BMA + BMB")]
ROWS = [("pd", "سعر المريض المباشر"), ("pl", "سعر المرسل من مختبر آخر"), ("po", "سعر النخاع المسحوب بمختبر آخر"),
        ("ed", "أجر الفاحص — مباشر"), ("el", "أجر الفاحص — مرسل من مختبر")]
READY = False


def init(db):
    global READY
    if READY:
        return
    db.execute("CREATE TABLE IF NOT EXISTS bm_rates(k TEXT PRIMARY KEY, val REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS bm_drawers(name TEXT PRIMARY KEY, fee_a REAL, fee_ab REAL)")
    db.execute("CREATE TABLE IF NOT EXISTS bm_exam(visit_id INTEGER, test_id INTEGER, fee REAL, PRIMARY KEY(visit_id,test_id))")
    db.execute("CREATE TABLE IF NOT EXISTS bm_draw(visit_id INTEGER PRIMARY KEY, drawer TEXT, kind TEXT, fee REAL, paid_on TEXT)")
    if not db.execute("SELECT 1 FROM bm_drawers LIMIT 1").fetchone():
        db.execute("INSERT INTO bm_drawers(name) VALUES('د. طارق الموسوي')")
    READY = True


def rates(db):
    init(db)
    return {r[0]: r[1] for r in db.execute("SELECT k, val FROM bm_rates")}


def test_ids(db):
    """{id(str): BF / BMA / BMBIOPSY}"""
    return {str(r[0]): r[1].upper() for r in db.execute(
        "SELECT id, code FROM test_definitions WHERE UPPER(code) IN ('BF','BFRETIC','BMA','BMBIOPSY')")}


def column(db, tid, chosen):
    """(العمود، هل هو السطر الثانوي للبايوبسي مع الاسبريت)"""
    ids = test_ids(db)
    codes = {ids.get(str(x)) for x in chosen}
    code = ids.get(str(tid))
    if code == "BF":
        return "bf", False
    if code == "BFRETIC":
        return "bfr", False
    both = {"BMA", "BMBIOPSY"} <= codes
    if code == "BMA":
        return ("ab" if both else "a"), False
    if code == "BMBIOPSY" and both:
        return "ab", True
    return None, False


def _value(db, row, tid, chosen):
    col, second = column(db, tid, chosen)
    if not col:
        return None
    v = rates(db).get(f"{row}_{col}")
    return 0.0 if second and v is not None else v


def price(db, tid, chosen, form, center_id, current):
    col, _ = column(db, tid, chosen)
    if not col:
        return current
    other = col not in ("bf", "bfr") and form.get("bm_where") == "other"
    if center_id and not other and db.execute(
            "SELECT 1 FROM center_test_prices WHERE center_id=? AND test_definition_id=?", (center_id, tid)).fetchone():
        return current  # سعر خاص لهذا المختبر من «أسعار المختبرات» له الأولوية
    v = _value(db, "po" if other else "pl" if center_id else "pd", tid, chosen)
    return current if v is None else v


def save_visit(db, visit_id, form, chosen, center_id):
    """يثبّت أجور هذه الزيارة وقت التسجيل، حتى تغيير الأسعار لاحقاً ما يغيّر الحسابات القديمة."""
    init(db)
    for tid in chosen:
        fee = _value(db, "el" if center_id else "ed", tid, chosen)
        if fee is not None:
            db.execute("INSERT OR REPLACE INTO bm_exam VALUES(?,?,?)", (visit_id, int(tid), fee))
    ids = test_ids(db)
    codes = {ids.get(str(x)) for x in chosen}
    name = (form.get("bm_drawer") or "").strip()
    if not codes & {"BMA", "BMBIOPSY"} or form.get("bm_where") == "other" or not name:
        return
    kind = "ab" if "BMBIOPSY" in codes else "a"
    r = db.execute("SELECT fee_a, fee_ab FROM bm_drawers WHERE name=?", (name,)).fetchone()
    fee = (r[1] if kind == "ab" else r[0]) if r else None
    db.execute("INSERT OR REPLACE INTO bm_draw VALUES(?,?,?,?,NULL)", (visit_id, name, kind, fee or 0))
    if fee:
        note = f"أجر سحب النخاع: {name}"
        try:
            db.execute("ALTER TABLE visits ADD COLUMN expenses_note TEXT")
        except Exception:
            pass
        db.execute("UPDATE visits SET expenses=COALESCE(expenses,0)+?, expenses_note="
                   "CASE WHEN COALESCE(expenses_note,'')='' THEN ? ELSE expenses_note||' — '||? END WHERE id=?",
                   (fee, note, note, visit_id))


def _num(x):
    x = (x or "").replace(",", "").strip()
    try:
        return max(float(x), 0.0) if x else None
    except ValueError:
        return None


PAGE = """{% extends "base.html" %}{% block page_title %}أجور سحب نخاع العظم{% endblock %}{% block content %}
<div class="card" dir="rtl"><form><label>الشهر <input type="month" name="m" value="{{m}}" onchange="this.form.submit()"></label></form>
{% for name, rows in groups.items() %}<h3>{{name}}</h3><table><thead><tr><th>التاريخ</th><th>المريض</th><th>نوع السحب</th><th>الأجر</th><th>التسديد</th></tr></thead><tbody>
{% for r in rows %}<tr><td>{{r['day']}}</td><td>{{r['full_name']}}</td><td>{{'BMA + BMB' if r['kind']=='ab' else 'BMA'}}</td><td>{{'{:,.0f}'.format(r['fee'])}}</td>
<td><form method="post"><input type="hidden" name="m" value="{{m}}"><input type="hidden" name="visit_id" value="{{r['visit_id']}}">
{% if r['paid_on'] %}✓ {{r['paid_on']}} <button class="btn small" name="undo" value="1">تراجع</button>{% else %}<button class="btn small">تم التسديد</button>{% endif %}</form></td></tr>{% endfor %}
</tbody></table><p><b>المجموع: {{'{:,.0f}'.format(rows|sum(attribute='fee'))}} — الباقي: {{'{:,.0f}'.format(rows|rejectattr('paid_on')|sum(attribute='fee'))}}</b></p>
{% else %}<p>ماكو سحوبات بهذا الشهر.</p>{% endfor %}</div>{% endblock %}"""


def register(app, roles_required):
    @app.context_processor
    def bm_context():
        def bm_data():
            db = get_db()
            init(db)
            db.commit()
            return dict(rates=rates(db), cols=COLS, rows=ROWS, ids=test_ids(db),
                        drawers=[dict(r) for r in db.execute("SELECT * FROM bm_drawers ORDER BY rowid")])
        return dict(bm_data=bm_data)

    @app.route("/billing/bm-rates", methods=["POST"])
    @roles_required("admin", "accountant")
    def bm_rates_save():
        db, f = get_db(), request.form
        init(db)
        for row, _ in ROWS:
            for col, _ in COLS:
                k = f"{row}_{col}"
                if k in f:
                    v = _num(f[k])
                    if v is None:
                        db.execute("DELETE FROM bm_rates WHERE k=?", (k,))
                    else:
                        db.execute("INSERT OR REPLACE INTO bm_rates VALUES(?,?)", (k, v))
        for name, a, ab in zip(f.getlist("dname"), f.getlist("dfa"), f.getlist("dfab")):
            if name.strip():
                db.execute("INSERT OR REPLACE INTO bm_drawers VALUES(?,?,?)", (name.strip(), _num(a), _num(ab)))
        db.commit()
        flash("انحفظت أسعار وأجور الفلم والنخاع.")
        return redirect(url_for("rates"))

    @app.route("/billing/bm-drawers", methods=["GET", "POST"])
    @roles_required("admin", "accountant")
    def bm_drawers_page():
        db = get_db()
        init(db)
        m = request.values.get("m") or date.today().isoformat()[:7]
        if request.method == "POST":
            db.execute("UPDATE bm_draw SET paid_on=? WHERE visit_id=?",
                       (None if request.form.get("undo") else date.today().isoformat(), request.form["visit_id"]))
            db.commit()
            return redirect(url_for("bm_drawers_page", m=m))
        groups = {}
        for r in db.execute("""SELECT b.*, substr(v.created_at,1,10) AS day, p.full_name FROM bm_draw b
                JOIN visits v ON v.id=b.visit_id JOIN patients p ON p.id=v.patient_id
                WHERE substr(v.created_at,1,7)=? ORDER BY v.created_at""", (m,)):
            groups.setdefault(r["drawer"], []).append(dict(r))
        return render_template_string(PAGE, m=m, groups=groups)
