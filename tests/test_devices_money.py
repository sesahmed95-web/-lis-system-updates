# -*- coding: utf-8 -*-
"""رسالة جهاز ASTM والحسابات، على قاعدة مؤقتة."""
import sys
import unittest
import test_medical


class DevicesMoney(test_medical.Medical):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        test_medical.Medical.n = 800
        sys.modules.pop("astm_host", None)   # حتى يرتبط بقاعدة الاختبار الحالية

    def send(self, value):
        import astm_host
        db = self.db()
        save, result, params = self.visit("CBC")
        name = sorted(params)[0]
        pid = params[name]
        db.execute("DELETE FROM reference_ranges WHERE test_parameter_id=?", (pid,))
        db.execute("UPDATE test_parameters SET result_type='Numeric' WHERE id=?", (pid,))
        db.execute("INSERT INTO reference_ranges(test_parameter_id,gender,age_from,age_from_unit,age_to,age_to_unit,low,high) "
                   "VALUES(?,'Both',0,'Years',120,'Years',10,100)", (pid,))
        db.execute("DELETE FROM mapcodes WHERE machine_code='ZZT'")
        db.execute("INSERT INTO mapcodes(test_parameter_id,machine_code,receive_enabled) VALUES(?,'ZZT',1)", (pid,))
        reg = 880000 + test_medical.Medical.n
        db.commit()
        astm_host.process_astm_message(["H|\\^&", "P|1", "O|1|%d" % reg, "R|1|^^^ZZT|%s|u" % value, "L|1|N"])
        return result(name)

    def test_device_numbers(self):
        for value, flag in (("50", "Normal"), ("5", "Low"), ("150", "High"), ("250", "Critical")):
            r = self.send(value)
            self.assertEqual((r["v"], r["flag"]), (float(value), flag), value)

    def test_device_text(self):
        for value, flag in ((">200", "High"), ("<5", "Low"), ("----", "Normal")):
            self.assertEqual(self.send(value)["flag"], flag, value)

    def test_invoice_total_and_payments(self):
        A, db = self.A, self.db()
        save, result, params = self.visit("CBC")
        vid = db.execute("SELECT MAX(id) FROM visits").fetchone()[0]
        db.execute("UPDATE order_tests SET price=15000 WHERE id=(SELECT MAX(id) FROM order_tests)")
        db.execute("DELETE FROM invoices WHERE visit_id=?", (vid,))
        db.execute("INSERT INTO invoices(visit_id,total_amount,paid_amount,status,created_at) VALUES(?,0,0,'Unpaid','x')", (vid,))
        A._pc_recalc_invoice(db, vid)
        db.commit()
        client = A.app.test_client()
        uid = db.execute("SELECT id FROM users WHERE username='t_admin'").fetchone()[0]
        with client.session_transaction() as s:
            s.update(user_id=uid, role="admin", interface="both")
        row = lambda: tuple(db.execute("SELECT total_amount,paid_amount,status FROM invoices WHERE visit_id=?", (vid,)).fetchone())
        self.assertEqual(row(), (15000, 0, "Unpaid"))
        url = next(r.rule for r in A.app.url_map.iter_rules() if r.endpoint == "pay_invoice").replace("<int:visit_id>", str(vid))
        client.post(url, data={"amount": "5000"})
        self.assertEqual(row(), (15000, 5000, "Partial"))
        client.post(url, data={"amount": "10000"})
        self.assertEqual(row(), (15000, 15000, "Paid"))


for _n in [n for n in dir(test_medical.Medical) if n.startswith("test_") and n not in vars(DevicesMoney)]:
    setattr(DevicesMoney, _n, None)
del _n
