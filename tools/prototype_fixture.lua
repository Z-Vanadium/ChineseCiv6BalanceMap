-- Deliberately small engine double. It proves rule behavior, not Civ6 runtime equivalence.
g_YIELD_FOOD, g_YIELD_PRODUCTION = 0, 1
GameInfo, Map, TerrainBuilder, ResourceBuilder, Players, PlayerManager = {}, {}, {}, {}, {}, {}
Game = { properties = {}, SetProperty = function(self, k, v) self.properties[k] = v end }
local function rows(list, field)
    local t = {}
    for i, row in ipairs(list) do row.Index = i - 1; t[i - 1] = row; t[row[field]] = row end
    return setmetatable(t, { __call = function()
        local i = 0; return function() i = i + 1; return list[i] end
    end })
end
local terrains = {}
for _, climate in ipairs({ "GRASS", "PLAINS", "DESERT", "TUNDRA", "SNOW" }) do
    for _, suffix in ipairs({ "", "_HILLS", "_MOUNTAIN" }) do
        terrains[#terrains + 1] = { TerrainType = "TERRAIN_" .. climate .. suffix }
    end
end
terrains[#terrains + 1] = { TerrainType = "TERRAIN_COAST" }
terrains[#terrains + 1] = { TerrainType = "TERRAIN_OCEAN" }
GameInfo.Terrains = rows(terrains, "TerrainType")
GameInfo.Features = rows({ { FeatureType = "FEATURE_FOREST" }, { FeatureType = "FEATURE_JUNGLE" },
    { FeatureType = "FEATURE_FLOODPLAINS" } }, "FeatureType")
local resources, yields = {}, {}
for _, name in ipairs({ "WHEAT", "RICE", "CATTLE", "BANANAS", "STONE", "DEER", "IRON", "LEY_LINE", "SHEEP", "FISH" }) do
    local class = name == "IRON" and "STRATEGIC" or name == "LEY_LINE" and "LEY_LINE" or "BONUS"
    resources[#resources + 1] = { ResourceType = "RESOURCE_" .. name, ResourceClassType = "RESOURCECLASS_" .. class,
        PrereqTech = name == "IRON" and "TECH_BRONZE_WORKING" or nil }
    yields[#yields + 1] = { ResourceType = "RESOURCE_" .. name,
        YieldType = (name == "STONE" or name == "DEER" or name == "IRON" or name == "LEY_LINE") and "YIELD_PRODUCTION" or "YIELD_FOOD", YieldChange = 1 }
end
GameInfo.Resources = rows(resources, "ResourceType")
GameInfo.Resource_YieldChanges = function()
    local i = 0; return function() i = i + 1; return yields[i] end
end
GameInfo.Resource_ValidFeatures = rows({
    { ResourceType = "RESOURCE_BANANAS", FeatureType = "FEATURE_JUNGLE" },
    { ResourceType = "RESOURCE_DEER", FeatureType = "FEATURE_FOREST" }
}, "ResourceType")
for _, name in ipairs({ "StartBiasResources", "StartBiasFeatures", "StartBiasTerrains", "StartBiasRivers" }) do
    GameInfo[name] = function() local done = false; return function()
        if not done then done = true; return { CivilizationType = "LEGACY", TerrainType = "TERRAIN_GRASS", Tier = 5 } end
    end end
end
local W, H = 26, 18
local plots, hexes, majors, minors = {}, {}, {}, {}
local P = {}
P.__index = P
function P:GetIndex() return self.id end
function P:GetX() return self.id % W end
function P:GetY() return math.floor(self.id / W) end
function P:GetTerrainType() return self.t end
function P:GetFeatureType() return self.f end
function P:GetResourceType() return self.r end
function P:GetResourceCount() return self.r == -1 and 0 or self.n end
function P:GetContinentType() return self.continent or (self:IsWater() and -1 or 0) end
function P:IsWOfRiver() return self.westRiver == true end
function P:IsNWOfRiver() return false end
function P:IsNEOfRiver() return false end
function P:IsWOfCliff() return false end
function P:IsNWOfCliff() return false end
function P:IsNEOfCliff() return false end
function P:IsWater() return self.t >= 15 end
function P:IsImpassable() return self.t < 15 and self.t % 3 == 2 end
function P:IsNaturalWonder() return self.wonder == true end
function P:IsCoastalLand()
    if self:IsWater() then return false end
    for direction = 0, 5 do
        local neighbor = Map.GetAdjacentPlot(self:GetX(), self:GetY(), direction)
        if neighbor and neighbor:IsWater() then return true end
    end
    return false
end
function P:GetYield(kind)
    local terrain = GameInfo.Terrains[self.t].TerrainType
    local food, prod = 0, 0
    if terrain:find("GRASS") then food = 2 elseif terrain:find("PLAINS") then food, prod = 1, 1
    elseif terrain:find("TUNDRA") then food = 1 end
    if terrain:find("HILLS") then prod = prod + 1 end
    if self.f == 0 then prod = prod + 1 elseif self.f == 1 then food = food + 1 end
    if self.r ~= -1 then
        for _, row in ipairs(yields) do
            if GameInfo.Resources[self.r].ResourceType == row.ResourceType then
                if row.YieldType == "YIELD_FOOD" then food = food + row.YieldChange else prod = prod + row.YieldChange end
            end
        end
    end
    return kind == 0 and food or prod
end
function Map.GetPlotCount() return W * H end
function Map.GetGridSize() return W, H end
function Map.GetPlotByIndex(i) return plots[i] end
function Map.GetPlot(x, y)
    if y < 0 or y >= H or x < 0 or x >= W then return nil end
    return plots[y * W + x]
end
function Map.GetPlotDistance(x, y, u, v)
    local q, s = x - math.floor(y / 2), u - math.floor(v / 2)
    return math.max(math.abs(q - s), math.abs(y - v), math.abs(q + y - s - v))
end
function Map.GetAdjacentPlot(x, y, dir)
    local offsets = { {1,0}, {1,-1}, {0,-1}, {-1,0}, {-1,1}, {0,1} }
    local q, r = x - math.floor(y / 2) + offsets[dir + 1][1], y + offsets[dir + 1][2]
    return Map.GetPlot(q + math.floor(r / 2), r)
end
function TerrainBuilder.GetRandomNumber(n) return 0 end
AreaBuilder = { Recalculate = function() end }
TerrainBuilder.AnalyzeChokepoints = function() end
function TerrainBuilder.SetTerrainType(p, t) p.t = t end
function TerrainBuilder.SetContinentType(p, continent) p.continent = continent end
function TerrainBuilder.SetFeatureType(p, f) p.f = f end
function TerrainBuilder.CanHaveFeature(p, f)
    if p.blockFeature then return false end
    return p.f == -1 and not p:IsWater() and not p:IsImpassable()
        and (f == 0 and p.t < 6 or f == 0 and (p.t == 9 or p.t == 10) or f == 1 and p.t == 3)
end
function ResourceBuilder.CanHaveResource(p, r)
    local name = GameInfo.Resources[r].ResourceType
    if p.blockResource or p.r ~= -1 or p:IsImpassable() then return false end
    if p:IsWater() then return name == "RESOURCE_FISH" and p.t == 15 end
    if name == "RESOURCE_FISH" then return false end
    if name == "RESOURCE_BANANAS" then return p.f == 1 end
    if name == "RESOURCE_DEER" then return p.f == 0 end
    if name == "RESOURCE_SHEEP" then return p.f == -1 and p.t % 3 == 1 and p.t < 12 end
    return p.f == -1 and p.t < 6
end
function ResourceBuilder.SetResourceType(p, r, n)
    if p.silentFailure and r ~= -1 then return end
    p.r, p.n = r, n or 1
end
HexResource = { new = function(r) return { ResourceType = r } end }
Fixture = { plots = plots, hexes = hexes, majors = majors, minors = minors }
Fixture.hexMap = { GetHexInMap = function(self, x, y) return hexes[y * W + x] end }
function Fixture.addPlayer(id, x, y, leader, minor)
    local start = Map.GetPlot(x, y)
    Players[id] = { GetStartingPlot = function() return start end }
    local list = minor and minors or majors; list[#list + 1] = id
    local rings = { {}, {}, {}, {}, {}, {} }
    for _, plot in ipairs(plots) do
        local ring = Map.GetPlotDistance(x, y, plot:GetX(), plot:GetY())
        if ring > 0 and ring <= 6 then rings[ring][#rings[ring] + 1] = { Plot = plot } end
    end
    return { PlayerIndex = id, CivilizationLeader = leader, CivilizationName = "FIXTURE",
        StartingHex = { Plot = start, x = x, y = y, AllRing6Map = rings }, IsBiasRespected = function() return true end }
end
function PlayerManager.GetAliveMajorIDs() return majors end
function PlayerManager.GetAliveMinorIDs() return minors end
for i = 0, W * H - 1 do
    plots[i] = setmetatable({ id = i, t = 3, f = -1, r = -1, n = 1 }, P)
    hexes[i] = { IsTaggedAsMinimum = false, IsCivStartingPlot = false,
        UpdateYields = function() end, SetTaggedAsMinimum = function(self, value) self.IsTaggedAsMinimum = value end }
end
