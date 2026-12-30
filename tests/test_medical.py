# -*- coding: utf-8 -*-
"""المديات المرجعية والأعلام والحسابات، من خلال شاشة الحفظ الحقيقية على قاعدة مؤقتة."""
import re, sys, unittest
import test_app


class Medical(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_app.FullApp.setUpClass()
        cls.A, cls.D, cls.n = test_app.FullApp.A, test_app.FullApp.D, 0

    def db(self):
        return self.D.get_db()

    def run(self, result=None):
        with self.A.app.app_context():
            return super().run(result)

    # ---------- أدوات ----------
    def visit(self, code, gender="Female", age=37, unit="Years"):
        db = self.db()
        Medical.n += 1
        pid = db.execute("INSERT INTO patients(full_name,gender,age,age_unit,created_at) VALUES(?,?,?,?,'2026-12-29')",
                         ("P%d" % Medical.n, gender, age, unit)).lastrowid
        vid = db.execute("INSERT INTO visits(registration_number,patient_id,created_at) VALUES(?,?,'2026-12-29')",
                         (880000 + Medical.n, pid)).lastrowid
        oid = db.execute("INSERT INTO orders(visit_id,created_at) VALUES(?,'x')", (vid,)).lastrowid
        td = db.execute("SELECT id FROM test_definitions WHERE code=?", (code,)).fetchone()[0]
        ot = db.execute("INSERT INTO order_tests(order_id,test_definition_id,status,created_at) VALUES(?,?,'Accepted','x')",
                        (oid, td)).lastrowid
        params = {r["name"]: r["id"] for r in db.execute("SELECT id,name FROM test_parameters WHERE test_definition_id=?", (td,))}
        uid = db.execute("SELECT id FROM users WHERE username='t_admin'").fetchone()[0]
        db.commit()
        client = self.A.app.test_client()
        with client.session_transaction() as s:
            s.update(user_id=uid, role="admin", interface="both")

        def save(**values):
            data = {"ot%d_param_%d" % (ot, params[k.replace("_", " ")]): v for k, v in values.items()}
            r = client.post("/front-desk/visits/%d/results" % vid, data=data, headers={"X-Requested-With": "fetch"})
            self.assertEqual(r.status_code, 200)

        def result(name):
            return db.execute("SELECT value_numeric AS v, flag FROM results WHERE order_test_id=? AND test_parameter_id=?",
                              (ot, params[name])).fetchone()
        return save, result, params

    # ---------- المدى المرجعي ----------
    def test_age_units(self):
        self.assertEqual(self.D.age_to_days(2, "Years"), 730)
        self.assertIsNone(self.D.age_to_days("", "Years"))

    def test_range_by_gender_and_age(self):
        db = self.db()
        td = db.execute("SELECT id FROM test_definitions WHERE code='CBC'").fetchone()[0]
        prm = db.execute("INSERT INTO test_parameters(test_definition_id,name,result_type) VALUES(?,'T_range','Numeric')", (td,)).lastrowid
        for gender, a, b, lo in (("Male", 15, 120, 13), ("Female", 15, 120, 12), ("Both", 0, 14, 11)):
            db.execute("INSERT INTO reference_ranges(test_parameter_id,gender,age_from,age_from_unit,age_to,age_to_unit,low,high) "
                       "VALUES(?,?,?,'Years',?,'Years',?,20)", (prm, gender, a, b, lo))
        pick = lambda g, age: self.D.find_reference_range(db, prm, g, age, "Years")["low"]
        self.assertEqual((pick("Male", 30), pick("Female", 30), pick("Female", 5)), (13, 12, 11))

    # ---------- الأعلام ----------
    def test_flags(self):
        save, result, p = self.visit("CBC")
        rng = self.A.find_reference_range(self.db(), p["WBCs"], "Female", 37, "Years")
        lo, hi = rng["low"], rng["high"]
        for value, flag in ((lo - 0.1, "Low"), (lo, "Normal"), (hi, "Normal"), (hi + 0.1, "High"), (hi * 2 + 1, "Critical")):
            save(WBCs=str(value))
            self.assertEqual(result("WBCs")["flag"], flag, value)

    # ---------- الحسابات ----------
    def test_lipids_friedewald(self):
        save, result, _ = self.visit("LIPID")
        save(Cholesterol="200", Triglycerides="150", HDL="50", LDL="", VLDL="")
        self.assertEqual((result("VLDL")["v"], result("LDL")["v"]), (30, 120))

    def test_no_friedewald_when_tg_400(self):
        save, result, _ = self.visit("LIPID")
        save(Cholesterol="250", Triglycerides="400", HDL="40", LDL="", VLDL="")
        row = result("LDL")
        self.assertIsNone(row["v"] if row else None)

    def test_typed_ldl_wins(self):
        save, result, _ = self.visit("LIPID")
        save(Cholesterol="200", Triglycerides="150", HDL="50", LDL="99")
        self.assertEqual(result("LDL")["v"], 99)

    def test_inr(self):
        db = self.db()
        self.A.set_setting(db, "inr_isi", "1.2")
        self.A.set_setting(db, "inr_mnpt", "13")
        db.commit()
        save, result, _ = self.visit("COAG")
        save(PT="26", INR="")
        self.assertAlmostEqual(result("INR")["v"], 2 ** 1.2, places=1)


class AiModuleWiring(unittest.TestCase):
    def test_every_function_it_needs_exists_in_app(self):
        test_app.FullApp.setUpClass()
        import lis_ai, inspect
        names = re.findall(r'^\w+ = _from_app\("(\w+)"\)', inspect.getsource(lis_ai), re.M)
        self.assertGreater(len(names), 10)
        self.assertEqual([n for n in names if not callable(getattr(test_app.FullApp.A, n, None))], [])
