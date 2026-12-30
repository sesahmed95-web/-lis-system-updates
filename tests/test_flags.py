# -*- coding: utf-8 -*-
"""أعلام النتائج المكتوبة بصيغة > و < والفاصلة، من خلال شاشة الحفظ الحقيقية على قاعدة مؤقتة."""
import unittest
import test_medical


class TextFlags(test_medical.Medical):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        test_medical.Medical.n = 500

    def check(self, typed, flag, gender="Female", age=37):
        db = self.db()
        save, result, params = self.visit("CBC", gender, age)
        name = sorted(params)[0]
        db.execute("DELETE FROM reference_ranges WHERE test_parameter_id=?", (params[name],))
        db.execute("UPDATE test_parameters SET result_type='Numeric' WHERE id=?", (params[name],))
        db.execute("INSERT INTO reference_ranges(test_parameter_id,gender,age_from,age_from_unit,age_to,age_to_unit,low,high) "
                   "VALUES(?,'Both',0,'Years',120,'Years',10,100)", (params[name],))
        db.commit()
        save(**{name.replace(" ", "_"): typed})
        self.assertEqual(result(name)["flag"], flag, typed)

    def test_above(self):
        self.check(">200", "High")

    def test_below(self):
        self.check("<5", "Low")

    def test_thousands(self):
        self.check("11,000", "Critical")

    def test_decimal_comma(self):
        self.check("3,5", "Low")

    def test_unsure_stays_normal(self):
        for typed in (">50", "<50", "Negative", "1,2,3"):
            self.check(typed, "Normal")


for _n in [n for n in dir(test_medical.Medical) if n.startswith("test_") and n not in vars(TextFlags)]:
    setattr(TextFlags, _n, None)
del _n

if __name__ == "__main__":
    unittest.main()
