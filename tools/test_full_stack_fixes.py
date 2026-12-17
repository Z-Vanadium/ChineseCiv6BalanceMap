"""Targeted SQL regression on native table schemas, not a complete load replay."""
from pathlib import Path
import json,sqlite3,xml.etree.ElementTree as ET
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT.parent/'CCB新文明WIP/tests'))
from db_replay import xml_database
FIX=ROOT/'compat/full-stack-20261106'
BASE=Path(r'F:\Steam\steamapps\workshop\content\289070')
SCHEMA=ROOT/'prototype-replay/runtime-20261105/isolated8-final/DebugGameplay.sqlite'
checks=[]
def empty():
    c=sqlite3.connect(':memory:')
    source=sqlite3.connect(SCHEMA.as_uri()+'?mode=ro',uri=True)
    for name,sql in source.execute("SELECT name,sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        c.execute(sql)
    source.close();return c
def text(p):return p.read_text('utf-8-sig')
name='sql/Base/Sumer_XP1_or_XP2.sql'
for fixed in (False,True):
    c=empty()
    base=text(BASE/'3556314860/sql/Base/Sumer.sql')
    c.executescript(base[base.index('INSERT INTO RequirementSets(RequirementSetId, RequirementSetType)'):] if 'INSERT INTO RequirementSets(RequirementSetId, RequirementSetType)' in base else base[base.index('INSERT INTO RequirementSets',base.index('CCB_SUMER_INFLUENCE_POINT_PER_ALLIANCE_LEVEL_3')):])
    try:c.executescript(text(FIX/'core'/name if fixed else BASE/'3556314860'/name))
    except sqlite3.IntegrityError as e:
        assert not fixed and 'RequirementSets' in str(e)
    else:assert fixed
    assert c.execute("SELECT COUNT(*) FROM RequirementSets WHERE RequirementSetId LIKE 'BBG_PLAYER_IS_ALLY_EXCLUSIVE_LEVEL_%'").fetchone()==(3,)
checks.append('Sumer baseline duplicate reproduced; candidate reuses all three shared condition sets')
name='Meso/Argentina/sql/SanMartin/Agenda_SanMartin.sql'
for fixed in (False,True):
    c=empty()
    try:c.executescript(text(FIX/'expanded'/name if fixed else BASE/'3556373611'/name))
    except sqlite3.OperationalError as e:assert not fixed and 'INSERT' in str(e)
    else:
        assert fixed
        assert c.execute("SELECT COUNT(*) FROM Requirements WHERE RequirementId IN ('LEU_ARG_REQUIRES_HIGH_MOUNTED','LEU_ARG_REQUIRES_MANY_CAPTURES')").fetchone()==(2,)
        assert c.execute("SELECT ListType FROM AiLists WHERE System='Strategies'").fetchall()==[('AlexanderPreferWar',)]
checks.append('SanMartin syntax failure reproduced; both candidate requirement chains execute')
name='Asia/TibetTrisongDetsen/Core/Suk_Trisong_XP2.sql'
for present in (False,True):
    c=empty()
    c.execute("INSERT INTO Units_XP2(UnitType,ResourceCost) VALUES('UNIT_HUNGARY_BLACK_ARMY',2)")
    if present:c.execute("INSERT INTO Units_XP2(UnitType,ResourceCost,ResourceMaintenanceAmount) VALUES('UNIT_SUK_TIBET_RTA_PA',99,7)")
    if present:
        try:c.executescript(text(BASE/'3556373611'/name))
        except sqlite3.IntegrityError as e:assert 'Units_XP2.UnitType' in str(e)
        else:raise AssertionError('baseline duplicate not reproduced')
        c=empty()
        c.execute("INSERT INTO Units_XP2(UnitType,ResourceCost) VALUES('UNIT_HUNGARY_BLACK_ARMY',2)")
        c.execute("INSERT INTO Units_XP2(UnitType,ResourceCost,ResourceMaintenanceAmount) VALUES('UNIT_SUK_TIBET_RTA_PA',99,7)")
    c.executescript(text(FIX/'expanded'/name))
    expected=(2,7 if present else 0)
    assert c.execute("SELECT ResourceCost,ResourceMaintenanceAmount FROM Units_XP2 WHERE UnitType='UNIT_SUK_TIBET_RTA_PA'").fetchone()==expected
checks.append('Trisong handles absent/present extension row and preserves unrelated maintenance field')
r=ET.parse(FIX/'core/CCB.modinfo').getroot()
a=r.find("InGameActions/AddUserInterfaces[@id='CCB_TajMahal_UI']")
assert [f.text for f in a.findall('File')]==['ui/ccb_tajmahal_popup.xml']
assert (BASE/'3556314860/ui/ccb_tajmahal_popup.lua').is_file()
checks.append('TajMahal registers XML only and retains same-name Lua source')
name='NorthAmerica/CCBThuleWhalemaker/Icons.xml'
for fixed in (False,True):
    c=sqlite3.connect(':memory:');c.execute('PRAGMA foreign_keys=ON')
    c.executescript(Path(r"F:\Steam\steamapps\common\Sid Meier's Civilization VI\Base\Assets\Database\IconManager.sql").read_text('utf-8-sig'))
    try:xml_database(c,FIX/'expanded'/name if fixed else BASE/'3556373611'/name)
    except sqlite3.IntegrityError as e:assert not fixed and 'IconTextureAtlases.Name' in str(e)
    else:
        assert fixed and list(c.execute('PRAGMA foreign_key_check'))==[]
        assert c.execute('SELECT COUNT(*) FROM IconTextureAtlases').fetchone()==(12,)
        assert c.execute('SELECT COUNT(DISTINCT Atlas) FROM IconDefinitions').fetchone()==(2,)
checks.append('Whalemaker duplicate icon atlas reproduced; candidate retains 12 sizes and separates both consumers')
out=ROOT/'prototype-replay/runtime-20261106';out.mkdir(parents=True,exist_ok=True)
(out/'sql-targeted-tests.json').write_text(json.dumps({'scope':'targeted regression only; full native load still required','checks':checks},indent=2),encoding='utf-8')
print('PASS',len(checks),'targeted regressions; full combination not yet verified')
