-- An absent external profile keeps the Workshop's placement biases.
CCB_StartRules = CCB_StartRules or {}
local R = CCB_StartRules
R.Version = "v1.1-20261224"
R.Radius = 6
-- Mutation fields, not free resources: a feature + resource costs two.
R.MaxEdits = 50
R.AdditionalEdits = 20
R.Tolerance = 0.05
R.MinBudget = 12
R.EditsPerTile = 0.30
R.Richness = 2
-- Test-only explicit override. Live network games consume synchronized lobby data.
R.SlotOrder = {}
R.Bands = {
    { { food = 1.55, prod = 1.15 }, { food = 1.45, prod = 1.05 }, editsPerTile = 0.25 },
    { { food = 1.65, prod = 1.25 }, { food = 1.55, prod = 1.15 }, editsPerTile = 0.30 },
    { { food = 1.75, prod = 1.35 }, { food = 1.65, prod = 1.25 }, editsPerTile = 0.35 }
}
R.Profiles = {}
R.CivilizationProfiles = {}
R.RelaxationSteps = {}

function R.Profile(leader, civilization)
    return R.Profiles[leader] or R.CivilizationProfiles[civilization]
end

function R.Load()
    R.woodZones, R.edges, R.tryDry = nil, nil, false
    if not DB or not DB.Query then return end
    local profiles = DB.Query("SELECT Scope, Subject, ReplaceTerrain FROM CCB_StartProfiles ORDER BY Scope, Subject")
    if not profiles then return end
    for _, row in ipairs(profiles) do
        local list = row.Scope == "LEADER" and R.Profiles or R.CivilizationProfiles
        list[row.Subject] = { replaceTerrain = tonumber(row.ReplaceTerrain) == 1, conditions = {}, resources = {} }
    end
    local steps = {}
    local rows = DB.Query([[SELECT Scope, Subject, RuleType, Target, Radius, Minimum,
        Core, RelaxAt, RelaxRadius, RelaxMinimum, RelaxTarget
        FROM CCB_StartConditions ORDER BY Scope, Subject, RuleID]])
    for _, row in ipairs(rows or {}) do
        local list = row.Scope == "LEADER" and R.Profiles or R.CivilizationProfiles
        local profile = list[row.Subject]
        if profile then
            local rule = { kind = row.RuleType, type = row.Target, radius = tonumber(row.Radius),
                minimum = tonumber(row.Minimum), core = tonumber(row.Core) == 1 }
            if rule.kind == "RESOURCE" then
                rule.sea = rule.type:sub(1,4) == "SEA:"
                rule.choices = {}
                for item in rule.type:gsub("^SEA:", ""):gmatch("[^|]+") do
                    rule.choices[#rule.choices+1] = item
                end
            end
            if not rule.core then
                rule.relaxAt, rule.relaxRadius, rule.relaxMinimum =
                    tonumber(row.RelaxAt), tonumber(row.RelaxRadius), tonumber(row.RelaxMinimum)
                rule.relaxTarget = row.RelaxTarget
                if rule.relaxAt then steps[rule.relaxAt] = true end
            end
            local rules = rule.kind == "RESOURCE" and profile.resources or profile.conditions
            rules[#rules + 1] = rule
        end
    end
    R.RelaxationSteps = {}
    for step in pairs(steps) do R.RelaxationSteps[#R.RelaxationSteps + 1] = step end
    table.sort(R.RelaxationSteps)
end

function R.Requirement(rule, stage)
    if rule.relaxAt and stage >= rule.relaxAt then
        return rule.relaxRadius, rule.relaxMinimum, rule.relaxTarget or rule.type
    end
    return rule.radius, rule.minimum, rule.type
end

function R.HasTerrainFamily(civ, family)
    local profile = R.Profile(civ.CivilizationLeader, civ.CivilizationName)
    for _, rule in ipairs(profile and profile.conditions or {}) do
        local _, minimum, target = R.Requirement(rule, civ.CCBRelaxation or 0)
        if minimum > 0 and (rule.kind == "TERRAIN" or rule.kind == "ANY") and
            (target == family or target:find(family .. "|",1,true) or target:sub(1, #family + 1) == family .. "_") then return true end
    end
    return false
end

-- Iterator shaped like GameInfo. Explicit profiles replace civilization biases.
function R.Rows(civ, tableName)
    local profile = R.Profile(civ.CivilizationLeader, civ.CivilizationName)
    if not profile or profile.replaceTerrain == false then return GameInfo[tableName]() end
    local rows = {}
    if tableName == "StartBiasTerrains" then
        for _, terrain in ipairs(profile.terrain or {}) do
            rows[#rows + 1] = { CivilizationType = civ.CivilizationName,
                TerrainType = terrain, Tier = 1 }
        end
    end
    local i = 0
    return function() i = i + 1; return rows[i] end
end

function R.LegacyExtras(civ, rows)
    local profile = R.Profile(civ.CivilizationLeader, civ.CivilizationName)
    if profile and profile.replaceTerrain ~= false then return {} end
    return rows
end

-- Multi-target fields are exact alternatives. Prefix matching remains exclusive
-- to legacy TERRAIN conditions. Keep all decisions deterministic across clients.
local function terrainName(p)
    local row = GameInfo.Terrains[p:GetTerrainType()]
    return row and row.TerrainType or ""
end

local function sea(p)
    return p:IsWater() and not (p.IsLake and p:IsLake())
end
R.Sea = sea

local function exact(p, target)
    local terrain = terrainName(p)
    local feature = GameInfo.Features[p:GetFeatureType()]
    for name in target:gmatch("[^|]+") do
        if name == terrain or (feature and name == feature.FeatureType)
            or (name == "MOUNTAIN" and terrain:sub(-9) == "_MOUNTAIN")
            or (name == "HILLS" and terrain:sub(-6) == "_HILLS")
            or (name == "SEA" and sea(p)) then return true end
    end
    return false
end

local function woods(p)
    local f = GameInfo.Features[p:GetFeatureType()]
    return f and (f.FeatureType == "FEATURE_FOREST" or f.FeatureType == "FEATURE_JUNGLE")
end
local function zone(p)
    local _, height = Map.GetGridSize()
    return math.floor(math.abs(2*p:GetY()+1-height)*6/height)
end
local function forestable(p)
    if p:IsWater() or p:IsImpassable() or p:IsNaturalWonder() then return false end
    if woods(p) then return true end
    local f = GameInfo.Features.FEATURE_FOREST
    local j = GameInfo.Features.FEATURE_JUNGLE
    return p:GetFeatureType() == -1 and ((f and TerrainBuilder.CanHaveFeature(p,f.Index))
        or (j and TerrainBuilder.CanHaveFeature(p,j.Index)))
end
local function baseline()
    if R.woodZones then return R.woodZones end
    local zones = {}
    for i=0,Map.GetPlotCount()-1 do
        local p = Map.GetPlotByIndex(i)
        if forestable(p) then
            local k = zone(p)
            local v = zones[k] or {0,0}
            v[1] = v[1] + 1
            if woods(p) then v[2] = v[2] + 1 end
            zones[k] = v
        end
    end
    R.woodZones = zones
    return zones
end

-- A cold boundary is a tundra land cell with an adjacent warmer land cell
-- toward the equator. Distances are hex steps, including horizontal wrapping.
local function edgeDistance(p)
    if not R.edges then
        R.edges = {}
        local _, height = Map.GetGridSize()
        for i=0,Map.GetPlotCount()-1 do
            local t = Map.GetPlotByIndex(i)
            if exact(t,"TERRAIN_TUNDRA|TERRAIN_TUNDRA_HILLS") then
                for d=0,5 do
                    local q = Map.GetAdjacentPlot(t:GetX(),t:GetY(),d)
                    if q and not q:IsWater() and not terrainName(q):find("TUNDRA")
                       and not terrainName(q):find("SNOW")
                       and math.abs(2*q:GetY()+1-height) < math.abs(2*t:GetY()+1-height) then
                        R.edges[#R.edges+1] = t
                        break
                    end
                end
            end
        end
    end
    local closest
    local _, h = Map.GetGridSize()
    for _, t in ipairs(R.edges) do
        if (2*p:GetY()+1-h)*(2*t:GetY()+1-h)>=0 and
            math.abs(2*p:GetY()+1-h)<math.abs(2*t:GetY()+1-h) then
            local dist = Map.GetPlotDistance(p:GetX(),p:GetY(),t:GetX(),t:GetY())
            if not closest or dist < closest then closest = dist end
        end
    end
    return closest
end

local function special(hex, name, radius, minimum)
    if name=="SALTY" then return true end
    if name=="INLAND" then name="SEA" end
    local start=hex.Plot
    if name=="TUNDRA_EDGE" then
        local d=edgeDistance(start)
        if not d or d<radius or terrainName(start):find("TUNDRA") then return false end
    end
    local count, eligible=0,0
    for ring=1,radius do
        for _,h in ipairs(hex.AllRing6Map[ring] or {}) do
            local p=h.Plot
            if name=="TUNDRA_EDGE" then
                if ring<radius and exact(p,"TERRAIN_TUNDRA|TERRAIN_TUNDRA_HILLS") then return false end
            elseif name=="DEEP_TUNDRA" then
                local t=terrainName(p)
                if not p:IsWater() and not t:find("TUNDRA") and not t:find("SNOW") then count=count+1 end
            elseif name=="SEA" then
                if sea(p) then return false end
            elseif name=="WOODS" then
                if forestable(p) then
                    eligible=eligible+1
                    if woods(p) then count=count+1 end
                end
            elseif name=="CLEAR" or name=="HOLY_COAST" then
                if not p:IsWater() and not p:IsImpassable() and not p:IsNaturalWonder()
                   and p:GetResourceType()==-1 and not woods(p)
                   and (name=="CLEAR" or (p:IsCoastalLand() and p:GetFeatureType()==-1
                        and not (p.IsVolcano and p:IsVolcano()))) then count=count+1 end
            else return false end
        end
    end
    if name=="WOODS" then
        local v=baseline()[zone(start)]
        return v~=nil and eligible>0 and count>=math.ceil(eligible*v[2]*minimum/(100*v[1]))
    end
    if name=="DEEP_TUNDRA" then return count<=3 and exact(start,"TERRAIN_TUNDRA|TERRAIN_TUNDRA_HILLS") end
    if name=="TUNDRA_EDGE" or name=="SEA" then return true end
    return count>=minimum
end

-- Lock one site before the legacy balancing pass can fill it with a resource.
function R.ReserveSite(civ)
    local profile=R.Profile(civ.CivilizationLeader,civ.CivilizationName)
    local hex=civ.StartingHex
    for _,rule in ipairs(profile and profile.conditions or {}) do
        if rule.kind=="SPECIAL" and (rule.type=="HOLY_COAST" or rule.type=="CLEAR") then
            for ring=rule.radius,1,-1 do
                for _,h in ipairs(hex.AllRing6Map[ring]) do
                    local p=h.Plot
                    if not p:IsWater() and not p:IsImpassable() and not p:IsNaturalWonder()
                        and p:GetResourceType()==-1 and not woods(p)
                        and (rule.type=="CLEAR" or (p:IsCoastalLand() and p:GetFeatureType()==-1)) then
                        h.CCBReservedSite=true
                        h:SetTaggedAsMinimum(true)
                        print("[CCB_RESERVED_SITE]",civ.CCBPlayerID,rule.type,p:GetIndex())
                        return
                    end
                end
            end
        end
    end
end

function R.Score(civ, hex)
    local profile=R.Profile(civ.CivilizationLeader,civ.CivilizationName)
    local score=0
    for _,rule in ipairs(profile and profile.conditions or {}) do
        if rule.kind=="SPECIAL" and rule.type=="TUNDRA_EDGE" then
            score=score-math.max(0,(edgeDistance(hex.Plot) or 99)-rule.radius)*8
        elseif rule.kind=="ANY" and (rule.type:find("TERRAIN_DESERT") or rule.type:find("TERRAIN_TUNDRA"))
            and exact(hex.Plot,rule.type) then score=score+80 end
    end
    -- With a tundra preference, favor the forested side of the snow line.
    -- Do not dilute a profile that explicitly requests deep tundra.
    if not civ.IsDeepTundra and R.HasTerrainFamily(civ,"TERRAIN_TUNDRA")
        and MapConfiguration and (tonumber((MapConfiguration.GetValue("resources")))==3
            or MapConfiguration.GetValue("MAP_SCRIPT")=="Highlands_XP2.lua") then
        local snow=0
        for ring=1,6 do
            for _,other in ipairs(hex.AllRing6Map[ring] or {}) do
                if terrainName(other.Plot):find("TERRAIN_SNOW",1,true) then snow=snow+1 end
            end
        end
        score=score-3*math.max(0,snow-12)
    end
    return score
end

local function matches(plot, kind, target)
    if kind=="ANY" or kind=="AVOID" then return exact(plot,target) end
    if kind == "TERRAIN" then
        local terrain = GameInfo.Terrains[plot:GetTerrainType()]
        return terrain and (terrain.TerrainType == target or
            terrain.TerrainType:sub(1, #target + 1) == target .. "_")
    end
    if kind == "FEATURE" then
        local feature = GameInfo.Features[plot:GetFeatureType()]
        return feature and feature.FeatureType == target
    end
    if kind == "COAST" then return plot:IsCoastalLand() end
    if kind == "RIVER" then return plot:IsRiver() end
    if kind == "FRESH_WATER" then return plot:IsFreshWater() end
    return false
end

-- Last placement pass only. Mark an empty temperate plot as preparable.
-- The candidate is provisional until a budgeted edit passes the live audit.
function R.DrySite(p)
    if p:GetFeatureType()~=-1 or p:GetResourceType()~=-1 or p:IsNaturalWonder()
        or not exact(p,"TERRAIN_PLAINS|TERRAIN_GRASS|TERRAIN_PLAINS_HILLS|TERRAIN_GRASS_HILLS") then
        return false
    end
    for d=0,5 do
        local q=Map.GetAdjacentPlot(p:GetX(),p:GetY(),d)
        if q and (terrainName(q):find("TUNDRA") or terrainName(q):find("SNOW")) then return false end
    end
    return true
end

function R.Preparable(rule)
    return rule.core and rule.kind=="ANY" and rule.type=="TERRAIN_DESERT|TERRAIN_DESERT_HILLS"
        and rule.minimum==1 and rule.radius==3
end

local function hasDrySite(hex)
    for ring=3,1,-1 do
        for _,h in ipairs(hex.AllRing6Map[ring]) do
            if not h.IsTaggedAsMinimum and R.DrySite(h.Plot) then return true end
        end
    end
    return false
end

function R.TestCondition(hex,rule,stage)
    local radius, minimum, target = R.Requirement(rule, stage)
    if minimum > 0 then
        if rule.kind == "SPECIAL" then
            if not special(hex,target,radius,minimum) then return false end
        elseif rule.kind == "CONTINENT_SPLIT" then
            if not hex:HasContinentInWalkableRange(radius) then return false end
        else
            local count = matches(hex.Plot, rule.kind, target) and 1 or 0
            for ring = 1, radius do
                for _, neighbor in ipairs(hex.AllRing6Map[ring] or {}) do
                    if matches(neighbor.Plot, rule.kind, target) then count = count + 1 end
                end
            end
            if rule.kind=="AVOID" then
                if count>=minimum then return false end
            elseif count < minimum and not (R.tryDry and R.Preparable(rule) and hasDrySite(hex)) then
                return false
            end
        end
    end
    return true
end

function R.AcceptTerrain(civ, hex)
    local profile = R.Profile(civ.CivilizationLeader, civ.CivilizationName)
    for _,rule in ipairs(profile and profile.conditions or {}) do
        if not R.TestCondition(hex,rule,civ.CCBRelaxation or 0) then return false end
    end
    if not profile or not profile.forest then return true end
    local forest = GameInfo.Features["FEATURE_FOREST"]
    if not forest then return false end
    local count, head = 0, 1
    local start = hex.Plot or Map.GetPlot(hex.x, hex.y)
    local queue, seen = { start }, { [start:GetIndex()] = true }
    while head <= #queue do
        local p = queue[head]; head = head + 1
        for direction = 0, 5 do
            local q = Map.GetAdjacentPlot(p:GetX(), p:GetY(), direction)
            if q and not seen[q:GetIndex()] and Map.GetPlotDistance(hex.x, hex.y, q:GetX(), q:GetY()) <= 2 then
                seen[q:GetIndex()] = true; queue[#queue + 1] = q
                if q:GetFeatureType() == forest.Index then count = count + 1 end
            end
        end
    end
    return count >= profile.forest
end
