# -*- coding: utf-8 -*-
import os, sqlite3, tempfile, unittest
import lis_offsite


def make(path, names, wal=False):
    c = sqlite3.connect(path)
    if wal:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("CREATE TABLE visits(x)")
    c.executemany("INSERT INTO visits VALUES(?)", [(n,) for n in names])
    c.commit()
    return c


def read(path):
    c = sqlite3.connect(path)
    try:
        return [r[0] for r in c.execute("SELECT x FROM visits")]
    finally:
        c.close()


class Backup(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.p = lambda n: os.path.join(self.d, n)
        self.out = tempfile.mkdtemp()
        self.live = make(self.p("lis.db"), ["a", "b"], wal=True)
        self.addCleanup(self.live.close)

    def configure(self, folder):
        with open(self.p("backup_outside.txt"), "w", encoding="utf-8") as f:
            f.write(folder + "\n")

    def test_off_without_config(self):
        self.assertIsNone(lis_offsite.run_once(self.p("lis.db")))

    def test_copy_has_latest_rows_and_once_a_day(self):
        self.configure(self.out)
        copy = lis_offsite.run_once(self.p("lis.db"))
        self.assertEqual(read(copy), ["a", "b"])
        self.assertIsNone(lis_offsite.run_once(self.p("lis.db")))

    def test_missing_folder_is_reported(self):
        self.configure(self.p("no_such"))
        self.assertIsNone(lis_offsite.run_once(self.p("lis.db")))
        self.assertTrue(os.path.isfile(self.p("backup_outside_status.txt")))
        self.assertFalse(os.path.exists(self.p("no_such")))

    def test_restore_over_open_wal_database(self):
        make(self.p("old.db"), ["restored"]).close()
        lis_offsite.copy_db(self.p("lis.db"), self.p("safety.db"))
        lis_offsite.copy_db(self.p("old.db"), self.p("lis.db"))
        self.assertEqual(read(self.p("lis.db")), ["restored"])
        self.assertEqual(read(self.p("safety.db")), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
