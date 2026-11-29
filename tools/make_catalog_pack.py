# -*- coding: utf-8 -*-
"""يولّد catalog_pack_data.py من قاعدة بيانات هذا الجهاز (جهاز المصمم) ليدخل بحزمة التحديث.
التشغيل (من مجلد البرنامج):   python tools\\make_catalog_pack.py
بعده: python tools\\make_update_package.py --version N --notes "..."  ثم انشر من لوحة المصمم."""
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import catalog_sync
from database import DB_PATH

db = sqlite3.connect(DB_PATH)
db.row_factory = sqlite3.Row
pack = catalog_sync.export_pack(db)
n_p = sum(len(t["parameters"]) for t in pack["tests"])
out = os.path.join(ROOT, "catalog_pack_data.py")
open(out, "w", encoding="utf-8").write(catalog_sync.pack_to_py(pack))
print("تم: %d تحليل، %d بارامتر -> %s" % (len(pack["tests"]), n_p, out))
