# -*- coding: utf-8 -*-
"""خيار pt، وستايل النخاع بدون إطارات."""
import re
import unittest
import test_medical


class FontsStyles(test_medical.Medical):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        test_medical.Medical.n = 1100

    def page(self, code, unit, style):
        A, db = self.A, self.db()
        uid = db.execute("SELECT id FROM users WHERE username='t_admin'").fetchone()[0]
        client = A.app.test_client()
        with client.session_transaction() as s:
            s.update(user_id=uid, role="admin", interface="both")
        client.get("/")        # ترحيلات المرة الواحدة
        save, result, params = self.visit(code)
        for k, v in (("result_value_font_size", "18"), ("result_value_font_size_v271", "1"), ("test_name_font_size", "18"),
                     ("font_unit_pt", unit), ("rs_active_" + {"BMA": "bma", "BMBIOPSY": "bmb"}[code], style)):
            A.set_setting(db, k, v)
        db.commit()
        ot = db.execute("SELECT MAX(id) FROM order_tests").fetchone()[0]
        return client.get("/reports/print/%d" % ot, follow_redirects=True).get_data(as_text=True)

    def test_unit_off_keeps_px(self):
        self.assertIn("font-size:18px; color:#000", self.page("BMA", "0", "bma:classic"))

    def test_unit_on_is_word_points(self):
        self.assertIn("font-size:24px; color:#000", self.page("BMA", "1", "bma:classic"))

    def test_plain_styles(self):
        self.assertIn(".bm2 .bm2-box, .bm2 .bm2-row { border:0", self.page("BMA", "0", "bma:plain"))
        self.assertIn('.bmb-wrap > div[style*="border"] { border:0', self.page("BMBIOPSY", "0", "bmb:plain"))
        self.assertNotIn(".bm2 .bm2-box, .bm2 .bm2-row { border:0", self.page("BMA", "0", "bma:classic"))


for _n in [n for n in dir(test_medical.Medical) if n.startswith("test_") and n not in vars(FontsStyles)]:
    setattr(FontsStyles, _n, None)
del _n
