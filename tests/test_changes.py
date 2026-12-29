# -*- coding: utf-8 -*-
"""اختبارات تعديلات v459/v460. التشغيل من مجلد البرنامج:  python -m unittest discover tests"""
import ast, os, sqlite3, unittest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py")
with open(APP, encoding="utf-8") as f:
    TREE = ast.parse(f.read())


def load(name):
    """يأخذ الدالة وحدها من app.py بدون تشغيل البرنامج."""
    node = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {}
    exec(compile(ast.Module([node], []), APP, "exec"), ns)
    return ns[name]


class Completion(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE TABLE results (order_test_id, value_numeric, value_text)")
        self.status = load("_lis_status_after_save")

    def test_all_cleared_is_pending(self):
        self.db.execute("INSERT INTO results VALUES (1, NULL, '  ')")
        self.assertEqual(self.status(self.db, 1), "In-progress")

    def test_zero_is_a_result(self):
        self.db.execute("INSERT INTO results VALUES (1, 0, NULL)")
        self.assertEqual(self.status(self.db, 1), "Completed")

    def test_image_only_is_completed(self):
        self.db.execute("CREATE TABLE lis_result_images (order_test_id)")
        self.db.execute("INSERT INTO lis_result_images VALUES (1)")
        self.assertEqual(self.status(self.db, 1), "Completed")


class Origin(unittest.TestCase):
    def test_rules(self):
        f = load("_lis_foreign_origin")
        host = ["192.168.1.5:9090"]
        self.assertFalse(f("POST", "http://192.168.1.5:9090", host))
        self.assertFalse(f("POST", None, host))
        self.assertFalse(f("GET", "http://other.example", host))
        self.assertTrue(f("POST", "http://other.example", host))
        self.assertTrue(f("DELETE", "null", host))


class Login(unittest.TestCase):
    def test_lock_and_release(self):
        f, fails = load("_lis_login_wait"), {}
        for i in range(4):
            self.assertEqual(f(fails, "a", 100 + i, failed=True), 0)
        self.assertGreater(f(fails, "a", 104, failed=True), 0)
        self.assertEqual(f(fails, "b", 104), 0)
        self.assertEqual(f(fails, "a", 200), 0)


if __name__ == "__main__":
    unittest.main()
