-- An absent external profile keeps the Workshop's placement biases.
CCB_StartRules = CCB_StartRules or {}
local R = CCB_StartRules
R.Version = "v1.1-20261119"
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
        if minimum > 0 and rule.kind == "TERRAIN" and
            (target == family or target:sub(1, #family + 1) == family .. "_") then return true end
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

local function matches(plot, kind, target)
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

function R.AcceptTerrain(civ, hex)
    local profile = R.Profile(civ.CivilizationLeader, civ.CivilizationName)
    if profile and profile.conditions then
        for _, rule in ipairs(profile.conditions) do
            local radius, minimum, target = R.Requirement(rule, civ.CCBRelaxation or 0)
            if minimum > 0 then
                if rule.kind == "CONTINENT_SPLIT" then
                    if not hex:HasContinentInWalkableRange(radius) then return false end
                else
                    local count = matches(hex.Plot, rule.kind, target) and 1 or 0
                    for ring = 1, radius do
                        for _, neighbor in ipairs(hex.AllRing6Map[ring] or {}) do
                            if matches(neighbor.Plot, rule.kind, target) then count = count + 1 end
                        end
                    end
                    if count < minimum then return false end
                end
            end
        end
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
