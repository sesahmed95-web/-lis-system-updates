# -*- coding: utf-8 -*-
"""صفحة تفاصيل المرضى: عمود الباقي بدل تفصيل الأسعار."""
import unittest
import test_medical
import lis_stats_plus as sp


class StatsPage(test_medical.Medical):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        test_medical.Medical.n = 900

    def test_remaining_column(self):
        db = self.db()
        self.visit("CBC")
        vid = db.execute("SELECT MAX(id) FROM visits").fetchone()[0]
        db.execute("UPDATE visits SET created_at='2031-01-05' WHERE id=?", (vid,))
        db.execute("DELETE FROM invoices WHERE visit_id=?", (vid,))
        db.execute("INSERT INTO invoices(visit_id,total_amount,paid_amount,discount_amount,status,created_at) "
                   "VALUES(?,30000,20000,4000,'Partial','x')", (vid,))
        db.commit()
        html = sp._day_body(db, "2031-01-05", "2031-01-05")
        self.assertNotIn("سعر التحاليل", html)
        self.assertIn("<th>الواصل</th><th>الباقي</th>", html)
        self.assertIn("6,000", html)
        self.assertEqual(html.count("<th>"), 9)


for _n in [n for n in dir(test_medical.Medical) if n.startswith("test_") and n not in vars(StatsPage)]:
    setattr(StatsPage, _n, None)
del _n
