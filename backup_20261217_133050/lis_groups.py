"""v295: قوائم التحاليل المنسدلة والشاملة (تُحفظ بإعداد test_groups_json)."""
import json, re
from flask import request, jsonify

# اسم العرض | أسماء بديلة (للمطابقة مع الموجود حتى ما يتكرر)
SEED = [
 ("Renal Function Test", ["Blood Urea|Urea", "S. Creatinine|Serum Creatinine|Creatinine|Creat", "Uric Acid|Serum Uric Acid|UA", "S. Calcium|Total Serum Calcium|Calcium|Ca", "Corrected S. Calcium|Corrected Calcium", "S. Albumin|Serum Albumin|Albumin|Alb", "S. Protein|Total Serum Protein|Total Protein", "ACR (Albumin/Creatinine Ratio)|Urine Albumin / Creatinine Ratio|ACR", "PCR (Protein/Creatinine Ratio)|Urine Protein / Creatinine Ratio|PCR Ratio"], ["RFT", "Renal Function Tests", "KFT"]),
 ("Diabetic Profile", ["FBS|Fasting Blood Glucose|Fasting Blood Sugar", "RBS|Random Blood Glucose|Random Blood Sugar", "HbA1c|Glycated Hemoglobin", "Insulin|Serum Insulin|Fasting Insulin", "HOMA-IR|HOMO IR", "GTT (Glucose Tolerance Test)|Glucose Tolerance Test|GTT"], []),
 ("Lipid Profile", ["Triglycerides|TG|S. Triglycerides", "Cholesterol|Total Cholesterol|Chol", "HDL|HDL Cholesterol", "LDL|LDL Cholesterol", "VLDL|S. VLDL|VLDL Cholesterol"], ["Lipid", "Lipid Panel"]),
 ("Liver Function Test", ["ALT|Alanine Aminotransferase|SGPT", "AST|Aspartate Aminotransferase|SGOT", "ALP|Alkaline Phosphatase", "TSB|Total Serum Bilirubin|Total Bilirubin", "Direct TSB|Direct Serum Bilirubin|Direct Bilirubin", "Indirect TSB|Indirect Serum Bilirubin|Indirect Bilirubin", "GGT|Gamma-Glutamyl Transferase"], ["LFT", "Liver Function Tests"]),
 ("Iron Study", ["S. Iron|Serum Iron|Iron", "TIBC|Total Iron Binding Capacity", "S. Ferritin|Ferritin|Serum Ferritin", "S. Ferritin Saturation|Transferrin Saturation|TSAT"], ["S.Iron Study", "Iron Studies", "Iron Profile"]),
]
COMPREHENSIVE = ["التحليل الشامل الذهبي", "التحليل الشامل الفضي", "التحليل الشامل البسيط"]


def _n(s):
    return re.sub(r"[^a-z0-9\u0600-\u06ff]", "", (s or "").lower())


def install(app, d):
    get_db, login_required = d["get_db"], d["login_required"]

    def seed(db):
        index = {}
        for r in db.execute("SELECT id, code, name, short_name FROM test_definitions WHERE is_active=1"):
            for k in (r["name"], r["short_name"], r["code"]):
                index.setdefault(_n(k), r["id"])
        groups = []
        for title, members, comp in SEED:
            ids = []
            for m in members:
                alts = m.split("|")
                tid = next((index[_n(a)] for a in alts if _n(a) in index), None)
                if tid is None:
                    code = "G_" + _n(alts[0]).upper()[:20]
                    row = db.execute("SELECT id FROM test_definitions WHERE code=?", (code,)).fetchone()
                    if row:
                        tid = row["id"]
                        db.execute("UPDATE test_definitions SET is_active=1 WHERE id=?", (tid,))
                    else:
                        tid = db.execute("INSERT INTO test_definitions (code, name, short_name, department, report_group, sample_type, price, is_active, is_examining_test) VALUES (?,?,?,?,?,?,0,1,0)",
                                         (code, alts[0], alts[0], "Biochemistry", "Biochemistry Tests", "Serum")).lastrowid
                if title == "Iron Study":
                    db.execute("UPDATE test_definitions SET department='Biochemistry', report_group='Biochemistry Tests' WHERE id=?", (tid,))
                ids.append(tid)
            groups.append({"name": title, "tests": ids, "aliases": comp, "price": None})
        groups += [{"name": n, "tests": [], "aliases": [], "price": None} for n in COMPREHENSIVE]
        return groups

    @app.route("/api/test-groups", methods=["GET", "POST"])
    @login_required
    def api_test_groups():
        db = get_db()
        if request.method == "POST":
            groups = (request.get_json(silent=True) or {}).get("groups")
            if not isinstance(groups, list):
                return jsonify(ok=False), 400
        else:
            raw = d["get_setting"](db, "test_groups_json", "")
            if raw:
                groups = json.loads(raw)
                return jsonify(ok=True, groups=groups)
            groups = seed(db)
        d["set_setting"](db, "test_groups_json", json.dumps(groups, ensure_ascii=False))
        db.commit()
        return jsonify(ok=True, groups=groups, created=request.method == "GET")
