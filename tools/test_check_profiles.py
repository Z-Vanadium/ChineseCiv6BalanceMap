"""Run with python -B tools/test_check_profiles.py."""
from pathlib import Path
import sqlite3
import tempfile
import unittest

from check_profiles import check, ID_COLUMNS

PROFILE = "INSERT INTO CCB_StartProfiles(Scope, Subject) VALUES ('LEADER','LEADER_ALPHA');"
RULES = """INSERT INTO CCB_StartConditions
(Scope, Subject, RuleID, RuleType, Target, Radius, Minimum) VALUES """
RELAX = """INSERT INTO CCB_StartConditions
(Scope, Subject, RuleID, RuleType, Target, Radius, Minimum, Core,
 RelaxAt, RelaxMinimum, RelaxRadius, RelaxTarget) VALUES """


class CheckProfiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sql = self.root / "input.sql"
        self.roster = self.root / "roster.json"
        self.roster.write_text('{"pairs":[["CIVILIZATION_HOME","LEADER_ALPHA"]]}', "utf8")

    def inspect(self, data, **kw):
        self.sql.write_text(data, encoding="utf-8-sig")
        return check([self.sql], **kw)

    def test_four_profiles(self):
        out = check([Path(__file__).parent / "lan_fixture/Profiles.sql"])
        self.assertFalse(out.errors or out.warnings)
        self.assertEqual({s.split()[1] for s in out.profiles}, {"A", "B", "AB", "无绑定"})

    def test_multiple_files_and_precedence(self):
        self.sql.write_text(PROFILE, "utf8")
        other = self.root / "second.sql"
        other.write_text("""insert into CCB_StartProfiles values ('CIVILIZATION','CIVILIZATION_HOME',0);
            """ + RULES + "('CIVILIZATION','CIVILIZATION_HOME','river','RIVER','',0,1);", "utf8")
        out = check([other, self.sql], roster=self.roster)
        self.assertFalse(out.errors)
        self.assertIn("档案优先", out.warnings[0])
        self.assertIn("无绑定", out.profiles[1])
        with self.assertRaisesRegex(ValueError, "UNIQUE"):
            check([self.sql, other, self.sql])

    def test_roster_typo(self):
        out = self.inspect(PROFILE.replace("ALPHA", "APHA"), roster=self.roster)
        self.assertIn("LEADER_APHA", out.errors[0])

    def test_catalog_is_readonly(self):
        path = self.root / "local snapshot #1.sqlite"
        db = sqlite3.connect(path)
        try:
            for kind, (table, column) in ID_COLUMNS.items():
                db.execute(f"CREATE TABLE {table}({column} TEXT)")
                db.execute(f"INSERT INTO {table} VALUES (?)", (f"{kind}_ALPHA",))
            db.execute("CREATE TABLE CivilizationLeaders (CivilizationType TEXT, LeaderType TEXT)")
            db.commit()
        finally:
            db.close()
        old = path.read_bytes()
        data = PROFILE + RULES + "('LEADER','LEADER_ALPHA','one','RESOURCE','RESOURCE_ALPHA',1,1);"
        self.assertFalse(self.inspect(data, gameplay=path).errors)
        typo = self.inspect(data.replace("RESOURCE_ALPHA", "RESOURCE_ALPA"), gameplay=path)
        self.assertIn("RESOURCE_ALPA", typo.errors[0])
        self.assertEqual(old, path.read_bytes())
        absent = self.root / "missing.sqlite"
        with self.assertRaises(sqlite3.Error):
            self.inspect(data, gameplay=absent)
        self.assertFalse(absent.exists())

    def test_comments_text_and_multiline(self):
        out = self.inspect("/*; PRAGMA */" + PROFILE + "-- test\n" + RULES +
                           "('LEADER','LEADER_ALPHA','a''s; -- /* */ 案','COAST','',0,1)")
        self.assertFalse(out.errors or out.warnings)

    def test_only_bound_data(self):
        unsafe = self.root / "unexpected.sqlite"
        for script in (
            f"ATTACH '{unsafe.as_posix()}' AS tempdb;",
            "PRAGMA foreign_keys=OFF;", "SELECT 1;", "UPDATE CCB_StartProfiles SET Subject='x';",
            "INSERT OR IGNORE INTO CCB_StartProfiles VALUES ('LEADER','A',1);",
            "INSERT INTO CCB_StartProfiles VALUES ('LEADER',randomblob(100000),1);",
            "INSERT INTO CCB_StartProfiles VALUES ('LEADER','ID',1) ON CONFLICT DO NOTHING;",
            "INSERT INTO CCB_StartProfiles (Scope,Subject,Subject) VALUES ('LEADER','A','B');",
            "/* unmatched", "INSERT INTO NotOurTable VALUES (1);",
        ):
            with self.subTest(script=script), self.assertRaises(ValueError):
                self.inspect(PROFILE + script)
        self.assertFalse(unsafe.exists())

    def test_native_schema_errors(self):
        for row in (("'LEADER_OTHER','a','RIVER','',0,1"),
                    ("'LEADER_ALPHA','a','BADTYPE','',0,1"),
                    ("'LEADER_ALPHA','a','COAST','',7,1"),
                    ("'LEADER_ALPHA','a','RESOURCE','RESOURCE_DEER',0,1")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.inspect(PROFILE + RULES + f"('LEADER',{row});")

    def test_integer_affinity_and_unused_target(self):
        for tail in ("'','RIVER','',0,1", "'q','COAST','X',0,1", "'q','RIVER','','0.5',1"):
            out = self.inspect(PROFILE + RULES + f"('LEADER','LEADER_ALPHA',{tail});")
            self.assertTrue(out.errors, tail)

    def test_resource_ring_excludes_center(self):
        out = self.inspect(PROFILE + RULES + """
          ('LEADER','LEADER_ALPHA','a','RESOURCE','RESOURCE_STONE',1,4),
          ('LEADER','LEADER_ALPHA','b','RESOURCE','RESOURCE_DEER',1,3);""")
        self.assertIn("最多 6", out.errors[0])

    def test_terrain_family_and_capacity(self):
        data = PROFILE + RULES + """
          ('LEADER','LEADER_ALPHA','a','TERRAIN','TERRAIN_PLAINS',0,1),
          ('LEADER','LEADER_ALPHA','b','TERRAIN','TERRAIN_PLAINS_HILLS',0,1);"""
        self.assertFalse(self.inspect(data).errors)
        self.assertTrue(self.inspect(data.replace("PLAINS_HILLS", "TUNDRA")).errors)
        first_ring = data.replace(",0,1", ",1,7")
        self.assertFalse(self.inspect(first_ring).errors)

    def test_relaxation_stages(self):
        data = PROFILE + RELAX + """
          ('LEADER','LEADER_ALPHA','a','FEATURE','FEATURE_FOREST',0,1,1,NULL,NULL,NULL,NULL),
          ('LEADER','LEADER_ALPHA','b','FEATURE','FEATURE_JUNGLE',0,1,0,2,1,0,'FEATURE_FOREST');"""
        out = self.inspect(data)
        self.assertFalse(out.errors)
        self.assertIn("阶段 0", out.warnings[0])
        out = self.inspect(data.replace("JUNGLE", "FOREST").replace("0,'FEATURE_FOREST'", "0,'FEATURE_JUNGLE'"))
        self.assertFalse(out.errors)
        self.assertIn("阶段 2", out.warnings[-1])


if __name__ == "__main__":
    unittest.main()
