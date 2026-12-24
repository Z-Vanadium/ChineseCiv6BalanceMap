-- Civ6MapPreview only. Never include this file in CCB Maps.modinfo.
-- SIM.gameData is the preview's DB.Query backing store. The Python launcher
-- supplies the two tables from the fixture after SQLite constraints pass.
local roster = {
    {"LEADER_MANSA_MUSA", "CIVILIZATION_MALI"},
    {"LEADER_MER_MANNERHEIM", "CIVILIZATION_MER_FINLAND"},
    {"LEADER_AMBIORIX", "CIVILIZATION_GAUL"},
    {"LEADER_TRAJAN", "CIVILIZATION_ROME"}
}
for i, entry in ipairs(roster) do
    local cfg = PlayerConfigurations[i - 1]
    cfg.GetLeaderTypeName = function() return entry[1] end
    cfg.GetCivilizationTypeName = function() return entry[2] end
    SIM.civTypes[i] = entry[2]
end

-- Match the real enum directions (required by Continents.GenerateCenterRift)
-- and repair missing YieldType aliases before executing the map.
local adjacent = Map.GetAdjacentPlot
Map.GetAdjacentPlot = function(x, y, direction)
    return adjacent(x, y, direction and (2 - direction) % 6)
end
for row in GameInfo.Yields() do
    GameInfo.Yields[row.YieldType] = row
    _G["g_" .. row.YieldType] = row.Index
end
assert(g_YIELD_FOOD ~= nil and g_YIELD_PRODUCTION ~= nil)
-- The default stub accepts every resource on all land. Restrict this
-- approximation to compensation, never change the actual map script.
local run = CCB_RegionalCompensation.Run
CCB_RegionalCompensation.Run = function(...)
    local old = ResourceBuilder.CanHaveResource
    ResourceBuilder.CanHaveResource = function(p, id)
        local resource = GameInfo.Resources[id]
        if not resource or p:IsImpassable() or p:IsNaturalWonder() or p:GetResourceType() ~= -1 then
            return false
        end
        local feature = GameInfo.Features[p:GetFeatureType()]
        if feature then
            for row in GameInfo.Resource_ValidFeatures() do
                if row.ResourceType == resource.ResourceType and row.FeatureType == feature.FeatureType then
                    return true
                end
            end
        else
            local terrain = GameInfo.Terrains[p:GetTerrainType()]
            for row in GameInfo.Resource_ValidTerrains() do
                if row.ResourceType == resource.ResourceType and row.TerrainType == terrain.TerrainType then
                    return true
                end
            end
        end
        return false
    end
    local result = run(...)
    ResourceBuilder.CanHaveResource = old
    return result
end
-- Distinguish a lack of safe candidates from impossible player spacing.
local calc= CivilizationAssignSpawn.CalculateTotalScores
function CivilizationAssignSpawn:CalculateTotalScores(hexMap)
    local result=calc(self,hexMap)
    local valid, dry = 0,0
    for _,cluster in ipairs(self.CentroidsScore or {}) do
        for _,hex in ipairs(cluster.ValidTiles or {}) do
            valid=valid+1
            local found=false
            for ring=1,3 do
                for _,h in ipairs(hex.AllRing6Map[ring]) do
                    if CCB_StartRules.Sea(h.Plot) then found=true;break end
                end
                if found then break end
            end
            if not found then dry=dry+1 end
        end
    end
    print("[CCB_CANDIDATES]", self.CivilizationLeader, self.TotalValidTiles, valid, dry)
    return result
end
-- loadtest drops most messages after 500 lines. Keep rule evidence only.
SIM.printLog, SIM.printCount = {}, 0
print = function(...)
    local args = {}
    for i = 1, select("#", ...) do args[i] = tostring((select(i, ...))) end
    local line = table.concat(args, "\t")
    if line:find("[CCB_", 1, true) or line:find("fallback", 1, true)
        or line:find("Go to Firaxis", 1, true) or line:find("on try ", 1, true)
        or line:find("Failed try number", 1, true) then
        SIM.printCount = SIM.printCount + 1
        SIM.printLog[SIM.printCount] = line
    end
end
print("[CCB_PREVIEW]", PlayerManager.GetAliveMajorsCount(), g_YIELD_FOOD, g_YIELD_PRODUCTION)
