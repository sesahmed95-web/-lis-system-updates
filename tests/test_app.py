# -*- coding: utf-8 -*-
"""اختبار البرنامج كامل على نسخة مؤقتة وقاعدة فارغة. ما يلمس lis.db الأصلية.
التشغيل:  python -m unittest discover tests"""
import os, re, shutil, sys, tempfile, unittest

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FullApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix="lis_test_")
        shutil.copytree(SRC, cls.dir, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
            "*.db*", "_bak*", "backup*", "whatsapp_profile", "uploads", "__pycache__", "dist", "build", "venv", "*.zip"))
        sys.path.insert(0, cls.dir)
        for m in ("app", "database"):
            sys.modules.pop(m, None)
        import app as A, database as D
        assert D.DB_PATH.startswith(cls.dir), "الاختبار لازم يشتغل على النسخة المؤقتة فقط"
        cls.A, cls.D = A, D
        A.init_db()
        A.license_manager.check_license = lambda db: {"status": "active"}
        with A.app.app_context():
            db = D.get_db()
            db.execute("DELETE FROM users WHERE username='t_admin'")
            db.execute("INSERT INTO users (username,password_hash,full_name,role,created_at) VALUES ('t_admin',?,'T','admin','x')",
                       (D.hash_password("old-pass-123"),))
            db.commit()

    def setUp(self):
        self.A._LIS_LOGIN_FAILS.clear()
        self.c = self.A.app.test_client()

    def stored(self):
        with self.A.app.app_context():
            return self.D.get_db().execute("SELECT password_hash FROM users WHERE username='t_admin'").fetchone()[0]

    def login(self, pw):
        return self.c.post("/login", data={"username": "t_admin", "password": pw})

    def test_0_fresh_install_is_seeded(self):
        with self.A.app.app_context():
            self.assertIsNotNone(self.D.get_db().execute("SELECT 1 FROM test_definitions WHERE code='CBC'").fetchone())

    def test_0_results_screen_save_and_print(self):
        with self.A.app.app_context():
            db = self.D.get_db()
            pid = db.execute("INSERT INTO patients(full_name,gender,age,age_unit,created_at) VALUES('Test','Female',37,'Years','2026-12-29')").lastrowid
            vid = db.execute("INSERT INTO visits(registration_number,patient_id,created_at) VALUES(999001,?,'2026-12-29')", (pid,)).lastrowid
            oid = db.execute("INSERT INTO orders(visit_id,created_at) VALUES(?,'x')", (vid,)).lastrowid
            td = db.execute("SELECT id FROM test_definitions WHERE code='CBC'").fetchone()[0]
            ot = db.execute("INSERT INTO order_tests(order_id,test_definition_id,status,created_at) VALUES(?,?,'Accepted','x')", (oid, td)).lastrowid
            par = db.execute("SELECT id FROM test_parameters WHERE test_definition_id=? AND name='WBCs'", (td,)).fetchone()[0]
            uid = db.execute("SELECT id FROM users WHERE username='t_admin'").fetchone()[0]
            db.commit()
        with self.c.session_transaction() as s:
            s.update(user_id=uid, role="admin", interface="both")
        url, field = "/front-desk/visits/%d/results" % vid, "ot%d_param_%d" % (ot, par)

        def save(value, **extra):
            r = self.c.post(url, data={field: value, **extra}, headers={"X-Requested-With": "fetch"})
            self.assertEqual(r.status_code, 200)
            with self.A.app.app_context():
                return self.D.get_db().execute("SELECT status FROM order_tests WHERE id=?", (ot,)).fetchone()[0]

        self.assertEqual(save("13.25"), "Completed")
        self.assertEqual(self.c.get(url).status_code, 200)
        page = self.c.get("/reports/print/%d" % ot)
        self.assertEqual(page.status_code, 200)
        self.assertIn("13.25", page.get_data(as_text=True))
        self.assertEqual(save(""), "Completed", "شاشة قديمة فارغة ما تمسح النتيجة")
        self.assertEqual(save("", lis_cleared=field), "In-progress")

    def test_1_old_hash_login_is_upgraded(self):
        self.assertEqual(self.login("old-pass-123").status_code, 302)
        self.assertTrue(self.stored().startswith("pbkdf2$"))
        self.assertEqual(self.login("old-pass-123").status_code, 302)
        self.assertEqual(self.login("wrong").status_code, 200)

    def test_2_change_password(self):
        self.login("old-pass-123")
        data = dict(username="t_admin", current="old-pass-123", new="new-pass-456", confirm="new-pass-456")
        self.assertEqual(self.c.post("/account/password", data=dict(data, current="no")).status_code, 403)
        self.assertEqual(self.c.post("/account/password", data=data).status_code, 200)
        self.assertEqual(self.login("new-pass-456").status_code, 302)

    def test_3_cross_site_and_lockout(self):
        r = self.c.post("/login", data={}, headers={"Origin": "http://other.example"})
        self.assertEqual(r.status_code, 403)
        for _ in range(5):
            self.login("bad")
        self.assertEqual(self.login("bad").status_code, 429)


class Templates(unittest.TestCase):
    def test_every_template_compiles(self):
        from jinja2 import Environment
        env, bad = Environment(), []
        for root, _, files in os.walk(os.path.join(SRC, "templates")):
            for name in files:
                if name.endswith(".html"):
                    with open(os.path.join(root, name), encoding="utf-8") as f:
                        try:
                            env.parse(f.read())
                        except Exception as e:
                            bad.append("%s: %s" % (name, e))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
