"""Tests never write Excel files. Changed decisions use in-memory typed rows."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import ccb_intake as intake


def sample():
    book = {tab:{6:{"B":"表头"}} for tab in intake.TABS}
    book["领袖设计"].update({
        7:dict(B="马里",C="穆萨",K="LEADER_MANSA_MUSA",L="CIVILIZATION_MALI"),
        8:dict(B="芬兰",C="曼纳海姆",K="LEADER_MER_MANNERHEIM",L="CIVILIZATION_MER_FINLAND"),
        9:dict(B="高卢",C="安比",K="LEADER_AMBIORIX",L="CIVILIZATION_GAUL"),
        10:dict(B="罗马",C="图拉真",K="LEADER_TRAJAN",L="CIVILIZATION_ROME"),
    })
    for n,r in intake.data(book, "领袖设计"):
        book["对象索引"][n] = dict(B=r["B"]+"／"+r["C"],C=r["K"],D="领袖")
        book["对象索引"][n+4] = dict(B=r["B"]+"／全文明",C=r["L"],D="文明")
    for n,(name,target) in enumerate([("沙漠","TERRAIN_DESERT"),("冻土","TERRAIN_TUNDRA"),
                                      ("鹿","RESOURCE_DEER"),("石头","RESOURCE_STONE")],7):
        book["生效记录"][n] = dict(D=name,F=target)
    return book


class Intake(unittest.TestCase):
    def setUp(self):
        self.ref = sample()
        self.book = deepcopy(self.ref)
        self.main = self.book["领袖设计"]
        self.rows = self.book["条件明细"]

    def collect(self, **kwargs):
        return intake.collect(self.book,self.ref,**kwargs)

    def pending(self):
        result, draft = self.collect()
        self.assertTrue(result["pending"])
        self.assertIsNone(draft)

    def test_empty_and_keep(self):
        self.assertEqual(self.collect()[0]["status"],"empty")
        self.main[7]["H"]="沿用"
        self.assertEqual(self.collect()[0]["status"],"unchanged")
        self.assertIsNone(self.collect()[1])

    def test_all_profiles_and_zero(self):
        for n in (7,8,9):
            self.main[n]["H"]="替换"
        self.main[10]["H"]="清空"
        self.rows[7]=dict(B="马里／穆萨",C="地形",D="沙漠",E=0,F=1,G="核心")
        self.rows[8]=dict(B="芬兰／曼纳海姆",C="地形",D="冻土",E="0",F=1,G="核心")
        self.rows[9]=dict(B="芬兰／曼纳海姆",C="资源",D="鹿",E="3",F=1,G="核心")
        self.rows[10]=dict(B="高卢／安比",C="资源",D="石头",E=3,F=1,G="次要",H=1,I=4,J=0)
        result, draft = self.collect()
        self.assertEqual(result["status"],"draft")
        self.assertEqual(len(result["profiles"]),4)
        self.assertIn("'RESOURCE_STONE',3,1,0,1,4,0,NULL",draft)
        self.assertIn("'TERRAIN_DESERT',0,1,1",draft)
        self.assertEqual(draft.count("INSERT INTO CCB_StartConditions"),4)

    def test_original_order_not_required(self):
        self.main[7]["H"]="清空"
        self.main[7],self.main[8]=self.main[8],self.main[7]
        draft=self.collect()[1]
        self.assertIn("LEADER_MANSA_MUSA",draft)
        self.assertNotIn("MANNERHEIM",draft)

    def test_id_mismatch(self):
        self.main[7]["K"]="LEADER_TRAJAN"
        with self.assertRaises(ValueError):
            self.collect()

    def test_duplicate_index_not_resolved(self):
        self.ref["对象索引"][8]["B"]=self.ref["对象索引"][7]["B"]
        with self.assertRaises(ValueError):
            intake.collect(self.ref,self.ref)

    def test_free_text_preserved_no_partial_sql(self):
        self.main[10]["H"]="清空"
        self.main[8].update(H="待讨论",I="尽量多一点")
        self.rows[7]=dict(B="马里／穆萨",C="扩展需求",L="三选二")
        result,draft=self.collect()
        self.assertIsNone(draft)
        self.assertEqual(result["decisions"][0]["values"]["I"],"尽量多一点")
        self.assertEqual(result["conditions"][0]["values"]["L"],"三选二")

    def test_contradiction_and_missing_fields(self):
        self.main[7]["H"]="替换"
        self.pending()
        self.rows[7]=dict(B="马里／穆萨",C="地形",D="沙漠",F=1,G="核心")
        self.pending()
        self.rows[7]["E"]=0
        self.main[7]["H"]="清空"
        self.pending()
        self.main[7]["H"]="替换"
        self.rows[7]["D"]="沙漠或冻土"
        self.pending()

    def test_civ_mode_and_legacy_conflict(self):
        self.rows[7]=dict(B="罗马／全文明",C="沿海",E=0,F=1,G="核心")
        self.pending()
        modes={"CIVILIZATION_ROME":"叠加"}
        self.assertIn("'CIVILIZATION','CIVILIZATION_ROME',0",self.collect(modes=modes)[1])
        self.main[10]["H"]="沿用"
        self.assertIsNone(self.collect(modes=modes)[1])

    def test_duplicate_civ_mode(self):
        with self.assertRaisesRegex(ValueError, "重复"):
            intake.unique_keys([("CIVILIZATION_ROME","替换"),("CIVILIZATION_ROME","叠加")])

    def test_unknown_zero_is_not_blank(self):
        self.main[7]["H"]="叠加"
        self.rows[7]=dict(B="马里／穆萨",C="沿海",D=0,E=0,F=1,G="核心")
        self.pending()

    def test_impossible_conditions(self):
        self.main[7]["H"]="替换"
        self.rows[7]=dict(B="马里／穆萨",C="地形",D="沙漠",E=0,F=1,G="核心")
        self.rows[8]=dict(B="马里／穆萨",C="地形",D="冻土",E=0,F=1,G="核心")
        report,draft=self.collect()
        self.assertIsNone(draft)
        self.assertTrue(report["errors"])

    def test_formula_rejected(self):
        xml=ET.fromstring('<worksheet><sheetData><row><c r="H7"><f>1+1</f><v>2</v></c></row></sheetData></worksheet>')
        with self.assertRaisesRegex(ValueError,"H7"):
            intake.read_rows(xml, [], "领袖设计")

    def test_cli_exclusive_draft(self):
        self.main[7]["H"]="清空"
        with TemporaryDirectory() as folder, redirect_stdout(StringIO()):
            path=Path(folder)/"review.sql"
            argv=["ccb_intake.py","returned.xlsx","--draft",str(path)]
            with patch("sys.argv",argv),patch.object(intake,"workbook",side_effect=[self.book,self.ref]*2):
                self.assertEqual(intake.main(),0)
                original=path.read_bytes()
                self.assertEqual(intake.main(),1)
                self.assertEqual(original,path.read_bytes())

    @unittest.skipUnless(intake.TEMPLATE.is_file(),"archived CCB template unavailable")
    def test_real_template(self):
        book=intake.workbook(intake.TEMPLATE)
        report,draft=intake.collect(book,book)
        self.assertEqual((report["blank"],report["status"],draft),(97,"empty",None))
        self.assertEqual(len(intake.names(book,book)),161)
        book["领袖设计"][68]["H"]="替换"
        book["条件明细"][7]=dict(B="马里／曼萨·穆萨",C="地形",D="沙漠",E=0,F=1,G="核心")
        result,draft=intake.collect(book,intake.workbook(intake.TEMPLATE))
        self.assertEqual(result["status"],"draft")
        self.assertIn("LEADER_MANSA_MUSA",draft)


if __name__ == "__main__":
    unittest.main()
