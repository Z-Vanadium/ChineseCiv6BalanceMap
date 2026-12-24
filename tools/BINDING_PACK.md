# CCB 地图外部出生绑定接口

地图提供建表、选址、补偿和验收逻辑。实际档案放在配套 Mod 的 InGameActions / UpdateDatabase 中。使用与当前地图一致的 `Gameplay/CCB_StartProfiles.sql` 建表，再执行配置。两个 Mod 均需启用，建议外部数据 LoadOrder 20000001。在启用的整套 Mod 中，每个主体只交给一个配置包维护。旧表的 CHECK 不会因 IF NOT EXISTS 而更新，升级时需配套更新地图并新开一局。

## 最小例子

下列名称为示意，请换成玩法数据库中存在的领袖。先写主档，再写条件。SQL 中的 RuleID 在同一主体内唯一，按文本顺序读取。

```sql
INSERT INTO CCB_StartProfiles(Scope, Subject, ReplaceTerrain) VALUES
('LEADER','LEADER_EXAMPLE',1),
('LEADER','LEADER_NEUTRAL',1);

INSERT INTO CCB_StartConditions
(Scope,Subject,RuleID,RuleType,Target,Radius,Minimum,Core) VALUES
('LEADER','LEADER_EXAMPLE','D1','ANY','TERRAIN_GRASS|TERRAIN_GRASS_HILLS',3,1,1),
('LEADER','LEADER_EXAMPLE','E1','RESOURCE','RESOURCE_CATTLE|RESOURCE_SHEEP',3,2,1);

INSERT INTO CCB_StartConditions
(Scope,Subject,RuleID,RuleType,Target,Radius,Minimum,Core,RelaxAt,RelaxRadius,RelaxMinimum) VALUES
('LEADER','LEADER_EXAMPLE','D2','ANY','FEATURE_FOREST',3,1,0,1,3,0);
```

这个例子要求有草原或草原丘陵，三环内至少有两处牛或两处羊。一牛一羊不能相加。树林优先，放宽后允许没有。第二名领袖明确无绑定，仍接受基础保底和六环补偿。

## 写法和验收

- Scope 可填 LEADER 或 CIVILIZATION。先查领袖，找不到再查文明，都没有才沿用旧偏好。新表用 ReplaceTerrain=1 全量替换旧绑定。只填资源、只填地形、两类都填、只建主档均可。
- Core=1 为 T1，禁止放宽。Core=0 的 T2 需要指定 RelaxAt、RelaxRadius、RelaxMinimum 才会降级。上述示例从第一个降级阶段起免除该项。选址放宽按整局阶段进行。资源按组补足并复核，同一档案的多行分别生效。
- Radius 以出生格为中心，常规写 3。半径 0 用于首格的 COAST、RIVER、FRESH_WATER 和 ANY/HILLS。CONTINENT_SPLIT 检查步行可达的异大陆。RESOURCE 只接受正半径，默认按可达陆地或可用水域检查，SEA: 前缀限制到非湖泊海域。组内用 | 分隔资源 ID，最低数量取同一种的数量。
- ANY 精确匹配一组地形、地貌或 HILLS、MOUNTAIN、SEA。AVOID 的 Minimum 为首次触发排除的数量，写 1 表示不许出现。SEA 含浅海和深海，排除湖泊。TERRAIN 支持同名地形族，FEATURE 为指定地貌。
- SPECIAL 的 CLEAR 要求无资源、无树林和雨林的可通行陆格，HOLY_COAST 进一步要求空地貌、靠海，属于预留用地检查。WOODS 的 Minimum 是同纬度带基准林地率的百分比，125 表示提高四分之一。TUNDRA_EDGE 要求位于本半球冻土边界向赤道一侧，距离至少为 Radius，冻土丘陵计入。DEEP_TUNDRA 要求中心冻土或冻土丘陵，范围内非雪非冻土陆地最多三格。INLAND 避海，SALTY 禁止沿海补河。
- 资源可作为绑定对象，开局未显现的资源收益不进粮锤。最终按 1–3 环、4–6 环分别核算天然陆地均值。选址安全、补偿预算和联机顺序由地图控制。

## 本地检查

```text
python tools/check_profiles.py MyPack/Profiles.sql --roster roster.json --gameplay DebugGameplay.sqlite
python tools/build_binding_pack.py review.xlsx roster.json DebugGameplay.sqlite MyPack
python tools/test_binding_pack.py MyPack
python tools/binding_report.py --pack MyPack --out audit.csv batch1 batch2
```

通用预检可省略名单和已关闭的玩法库快照。后三个命令针对约定格式的完整名册及八人模拟。生成器会校验名单和特例，无法识别的新措辞应先加映射和测试。不要把客户工作簿、生成的档案、游戏数据库或验收日志放进地图源码。实机同时核对已启用列表、玩法库行数、[CCB_PROFILE] 与 [CCB_RULES]，仅看到包名不足以证明实际命中。
