# -*- coding: utf-8 -*-
"""ستايلات النخاع الجديدة تظهر بصفحة ستايلات التقارير."""
import unittest
import test_medical


class StylesPage(test_medical.Medical):
    def test_plain_listed(self):
        A, db = self.A, self.db()
        uid = db.execute("SELECT id FROM users WHERE username='t_admin'").fetchone()[0]
        c = A.app.test_client()
        with c.session_transaction() as s:
            s.update(user_id=uid, role="admin", interface="both")
        url = next(r.rule for r in A.app.url_map.iter_rules() if r.endpoint == "report_styles_page")
        page = c.get(url, follow_redirects=True).get_data(as_text=True)
        self.assertGreaterEqual(page.count("بدون أعمدة ولا إطارات"), 2)


for _n in [n for n in dir(test_medical.Medical) if n.startswith("test_") and n not in vars(StylesPage)]:
    setattr(StylesPage, _n, None)
del _n
