"""Create reviewable deltas against Workshop 1.8/2.0; never writes deployment."""
from pathlib import Path
import difflib,hashlib,json,re,xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'compat/full-stack-20261106'
BASE=Path(r'F:\Steam\steamapps\workshop\content\289070')
assert ET.parse(BASE/'3556314860/CCB.modinfo').getroot().get('version')=='1800','requires Workshop CCB 1.8'
assert ET.parse(BASE/'3556373611/CCBExpanded.modinfo').getroot().get('version')=='2000','requires Workshop Expanded 2.0'
entries=[]
def write(kind,workshop,name,transform,reason):
    original=BASE/workshop/name
    data=original.read_bytes();text=data.decode('utf-8-sig').replace('\r\n','\n')
    changed=transform(text)
    assert changed!=text,name
    # Preserve the original BOM/newline convention, not unrelated formatting.
    encoded=changed.replace('\n','\r\n').encode('utf-8') if b'\r\n' in data else changed.encode('utf-8')
    if data.startswith(b'\xef\xbb\xbf'):encoded=b'\xef\xbb\xbf'+encoded
    target=OUTPUT/kind/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(encoded)
    entries.append({'kind':kind,'workshop':workshop,'path':name,'reason':reason,
        'baseline_sha256':hashlib.sha256(data).hexdigest(),
        'candidate_sha256':hashlib.sha256(encoded).hexdigest()})
    return ''.join(difflib.unified_diff(text.splitlines(True),changed.splitlines(True),
        fromfile=kind+'/'+name,tofile=kind+'/'+name))

def sumer(s):
    start=s.index('INSERT INTO RequirementSets(')
    return s[:start]+'-- Shared alliance requirements are defined once in Base/Sumer.sql (LoadOrder 11611).\n'

def sanmartin(s):
    result,count=re.subn(r"('LEU_ARG_REQUIRES_(?:HIGH_MOUNTED|MANY_CAPTURES)'\s*\)),(?=\s*INSERT INTO Requirements)",r'\1;',s)
    assert count==2,count
    # Current native Requirements schema has ProgressWeight (default 1),
    # not the obsolete Progressive column. Both original values are 1.
    assert result.count('Progressive')==2
    result=result.replace('Progressive','ProgressWeight')
    assert result.count('AlewxanderPreferWar')==1
    result=result.replace('AlewxanderPreferWar','AlexanderPreferWar')
    return result

def trisong(s):
    pattern=r"INSERT INTO Units_XP2\s+\(UnitType,\s+ResourceCost\)\s+SELECT\s+'UNIT_SUK_TIBET_RTA_PA',\s+ResourceCost\s+FROM Units_XP2 WHERE UnitType = 'UNIT_HUNGARY_BLACK_ARMY';"
    replacement="""-- XP2's Units trigger may already create this extension row.
-- Update only ResourceCost, preserving its other extension fields.
UPDATE Units_XP2
SET ResourceCost=(SELECT ResourceCost FROM Units_XP2 WHERE UnitType='UNIT_HUNGARY_BLACK_ARMY')
WHERE UnitType='UNIT_SUK_TIBET_RTA_PA';
INSERT INTO Units_XP2(UnitType, ResourceCost)
SELECT 'UNIT_SUK_TIBET_RTA_PA', ResourceCost
FROM Units_XP2 WHERE UnitType='UNIT_HUNGARY_BLACK_ARMY'
AND NOT EXISTS(SELECT 1 FROM Units_XP2 WHERE UnitType='UNIT_SUK_TIBET_RTA_PA');"""
    result,count=re.subn(pattern,lambda _:replacement,s);assert count==1,count
    return result

def taj(s):
    pattern=r'(<AddUserInterfaces id="CCB_TajMahal_UI">.*?)(\s*<File>ui/ccb_tajmahal_popup.lua</File>)(.*?</AddUserInterfaces>)'
    result,count=re.subn(pattern,r'\1\3',s,flags=re.S);assert count==1,count
    return result

def whale(s):
    old='ATLAS_ICON_UNIT_CCB_THULE_WHALEMAKER';count=0;lines=[]
    for line in s.splitlines(True):
        if 'Filename="ICON_UNIT_CCB_THULE_WHALEMAKER_PORTRAITS' in line or 'Name="ICON_UNIT_CCB_THULE_WHALEMAKER_PORTRAIT"' in line:
            assert old in line
            line=line.replace(old,old+'_PORTRAIT');count+=1
        lines.append(line)
    assert count==7,count
    return ''.join(lines)

def guard_common(text):
    # Colors.lua requires UI, which Gameplay does not expose.
    pattern=r'(?m)^include\( *"Civ6Common(?:\.lua)?" *\);?'
    guarded,n=re.subn(pattern,lambda m:'if UI and UI.GetColorValueFromHexLiteral then '+m[0]+' end',text)
    assert n==1,n
    return guarded

patch=''
for args in [
 ('core','3556314860','lua/BBG_Expanded/Finland.lua',guard_common,'avoid UI-only Colors in gameplay'),
 ('core','3556314860','lua/BBG_Expanded/Olympia.lua',guard_common,'avoid UI-only Colors in gameplay'),
 ('core','3556314860','MABC/UI/Common/AdjacencyBonusSupport.lua',guard_common,'avoid UI-only Colors in gameplay'),
 ('expanded','3556373611','Meso/Argentina/lua/District_Estancia.lua',guard_common,'avoid UI-only Colors in gameplay'),
 ('core','3556314860','sql/Base/Sumer_XP1_or_XP2.sql',sumer,'remove duplicate alliance requirements already defined by earlier Sumer.sql'),
 ('expanded','3556373611','Meso/Argentina/sql/SanMartin/Agenda_SanMartin.sql',sanmartin,'fix two dangling commas, obsolete Progressive column and misspelled Alexander AI list; retain native default weight 1'),
 ('expanded','3556373611','Asia/TibetTrisongDetsen/Core/Suk_Trisong_XP2.sql',trisong,'update existing XP2 extension row without resetting other fields; insert only when absent'),
 ('core','3556314860','CCB.modinfo',taj,'AddUserInterfaces accepts only XML; preserve implicit same-name Lua loading'),
 ('expanded','3556373611','NorthAmerica/CCBThuleWhalemaker/Icons.xml',whale,'separate unit and portrait atlases to avoid duplicate Name/IconSize keys; retain all source textures')]:patch+=write(*args)
(OUTPUT/'changes.patch').write_text(patch,encoding='utf-8')
(OUTPUT/'manifest.json').write_text(json.dumps({'baseline':'CCB Workshop 1.8 + Expanded 2.0','files':entries},ensure_ascii=False,indent=2),encoding='utf-8')
print('prepared',len(entries),'source deltas; no deployment changed')
