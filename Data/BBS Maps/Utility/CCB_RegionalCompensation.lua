-- Runs once after existing BBM balancing and city-state placement.
-- All reads are live. No cached yield tables, math.random, or hidden-resource credit.
include "CCB_StartRules"
include "CCB_SlotOrder"
CCB_RegionalCompensation = {}
local C = CCB_RegionalCompensation
local R = CCB_StartRules
local EPSILON = 0.000001
local YIELDS = { "food", "prod" }

local function typeName(tableName, id)
    local row = GameInfo[tableName][id]
    return row and row[tableName == "Terrains" and "TerrainType" or
        tableName == "Features" and "FeatureType" or "ResourceType"] or ""
end
local function index(tableName, name)
    local row = GameInfo[tableName][name]
    return row and row.Index
end
local function distance(a, b)
    return Map.GetPlotDistance(a:GetX(), a:GetY(), b:GetX(), b:GetY())
end
local function snapshot(p)
    return { terrain = p:GetTerrainType(), feature = p:GetFeatureType(),
        resource = p:GetResourceType(), quantity = p:GetResourceCount(),
        continent = p.GetContinentType and p:GetContinentType() }
end
local function restore(p, s)
    ResourceBuilder.SetResourceType(p, -1)
    TerrainBuilder.SetFeatureType(p, -1)
    TerrainBuilder.SetTerrainType(p, s.terrain)
    if s.feature ~= -1 then TerrainBuilder.SetFeatureType(p, s.feature) end
    if s.resource ~= -1 then ResourceBuilder.SetResourceType(p, s.resource, s.quantity) end
end

function C.EffectiveYields(p)
    local food = p:GetYield(g_YIELD_FOOD)
    local prod = p:GetYield(g_YIELD_PRODUCTION)
    local resource = GameInfo.Resources[p:GetResourceType()]
    -- Both SQL NULL and adapter empty strings mean no prerequisite.
    local hidden = resource and ((resource.PrereqTech and resource.PrereqTech ~= "") or
        (resource.PrereqCivic and resource.PrereqCivic ~= ""))
    if resource and (resource.ResourceClassType == "RESOURCECLASS_LEY_LINE" or hidden) then
        for row in GameInfo.Resource_YieldChanges() do
            if row.ResourceType == resource.ResourceType then
                if row.YieldType == "YIELD_FOOD" then food = food - row.YieldChange end
                if row.YieldType == "YIELD_PRODUCTION" then prod = prod - row.YieldChange end
            end
        end
    end
    return math.max(0, food), math.max(0, prod)
end

-- Reachable land only: no credit for fertile tiles isolated behind mountains/water.
local function reachable(start)
    local seen, queue, out = { [start:GetIndex()] = true }, { start }, {}
    local head = 1
    while head <= #queue do
        local p = queue[head]; head = head + 1
        for direction = 0, 5 do
            local q = Map.GetAdjacentPlot(p:GetX(), p:GetY(), direction)
            if q and not seen[q:GetIndex()] and distance(start, q) <= R.Radius then
                seen[q:GetIndex()] = true
                if not q:IsWater() and not q:IsImpassable() then
                    queue[#queue + 1] = q
                    out[#out + 1] = q
                end
            end
        end
    end
    table.sort(out, function(a, b)
        local da, db = distance(start, a), distance(start, b)
        if da ~= db then return da < db end
        return a:GetIndex() < b:GetIndex()
    end)
    return out
end

function C.Measure(player)
    local zones = { { food = 0, prod = 0, count = 0 }, { food = 0, prod = 0, count = 0 } }
    for _, p in ipairs(player.plots) do
        local z = zones[distance(player.start, p) <= 3 and 1 or 2]
        local food, prod = C.EffectiveYields(p)
        z.food = z.food + food; z.prod = z.prod + prod; z.count = z.count + 1
    end
    for _, z in ipairs(zones) do
        if z.count > 0 then z.food = z.food / z.count; z.prod = z.prod / z.count end
    end
    return zones
end

local function target(zone)
    local band = R.Bands[R.Richness]
    return band[zone]
end
local function deficit(measured, tolerance)
    local gap = 0
    for zone, actual in ipairs(measured) do
        local t = target(zone)
        if actual.count == 0 then gap = gap + 1 end
        for _, yield in ipairs(YIELDS) do
            gap = gap + math.max(0, t[yield] - tolerance - actual[yield])
        end
    end
    return gap
end
-- A group uses the largest single-species count. Never pool different types.
local function countResource(player, requirement, radius)
    local ids, counts, best = requirement.ids, {}, 0
    if not ids then
        ids = {}
        for _, name in ipairs(requirement.choices or {requirement.type}) do
            local id = index("Resources",name)
            if id then ids[id] = true end
        end
        requirement.ids = ids
    end
    local function add(p)
        local id = p:GetResourceType()
        if ids[id] and distance(player.start,p)<=radius then
            counts[id] = (counts[id] or 0)+1
            best = math.max(best, counts[id])
        end
    end
    if not requirement.sea then
        for _,p in ipairs(player.plots) do add(p) end
    end
    for _,p in ipairs(player.nearby) do
        if p:IsWater() and not p:IsImpassable() and (not requirement.sea or R.Sea(p)) then add(p) end
    end
    return best
end
local function resourceRequirement(player, requirement)
    return R.Requirement(requirement, player.relaxedResources[requirement] or 0)
end
local function nearby(start)
    local seen, plots = { [start:GetIndex()] = true }, { start }
    local head = 1
    while head <= #plots do
        local p = plots[head]
        head = head + 1
        for direction = 0, 5 do
            local q = Map.GetAdjacentPlot(p:GetX(), p:GetY(), direction)
            if q and not seen[q:GetIndex()] and distance(start, q) <= R.Radius then
                seen[q:GetIndex()] = true
                plots[#plots + 1] = q
            end
        end
    end
    table.remove(plots, 1)
    return plots
end

local function mutable(ctx, p)
    return not ctx.locked[p:GetIndex()] and not p:IsNaturalWonder() and
        (p:GetResourceType() == -1 or ctx.edited[p:GetIndex()])
end

local function desertCounts(player)
    local desert = { 0, 0 }
    for _, plot in ipairs(player.nearby) do
        local ring = distance(player.start, plot)
        if ring <= 2 and not plot:IsImpassable() and
            typeName("Terrains", plot:GetTerrainType()):find("DESERT", 1, true) then
            desert[ring] = desert[ring] + 1
        end
    end
    return desert
end

local function nonColdCount(player)
    local count = 0
    for _, plot in ipairs(player.nearby) do
        local terrain = typeName("Terrains", plot:GetTerrainType())
        if distance(player.start, plot) <= 3 and not plot:IsWater() and
            not terrain:find("TUNDRA", 1, true) and not terrain:find("SNOW", 1, true) then count = count + 1 end
    end
    return count
end

-- Reserve the last empty harbor for each adjacent start, including Firaxis fallback starts
-- that did not receive a BBM minimum tag. Shared coasts must work for both players.
local function usesLastHarbor(ctx, p, converting)
    if not p:IsWater() then return false end
    if not converting and (p:IsImpassable() or p:GetResourceType() ~= -1 or p:GetFeatureType() ~= -1) then return false end
    for _, player in ipairs(ctx.players) do
        if distance(player.start, p) == 1 then
            local alternative = false
            for direction = 0, 5 do
                local q = Map.GetAdjacentPlot(player.start:GetX(), player.start:GetY(), direction)
                if q and q:GetIndex() ~= p:GetIndex() and q:IsWater() and not q:IsImpassable() and
                    q:GetResourceType() == -1 and q:GetFeatureType() == -1 then
                    alternative = true
                    break
                end
            end
            if not alternative then return true end
        end
    end
    return false
end

local function shoreCanConvert(p)
    if p.IsLake and p:IsLake() then return false end
    local land, waterArcs = false, 0
    local continent
    local neighbors = {}
    for direction = 0, 5 do
        local q = Map.GetAdjacentPlot(p:GetX(), p:GetY(), direction)
        if q and not q:IsWater() and not q:IsImpassable() then
            land = true
            local adjacent = q.GetContinentType and q:GetContinentType()
            if type(adjacent) == "number" and adjacent >= 0 then
                if continent and continent ~= adjacent then return false end
                continent = adjacent
            end
        end
        if q and (q:IsNaturalWonder() or (q.IsRiver and q:IsRiver()) or
            (q.IsNEOfCliff and q:IsNEOfCliff()) or (q.IsNWOfCliff and q:IsNWOfCliff()) or
            (q.IsWOfCliff and q:IsWOfCliff())) then return false end
        neighbors[direction] = q and q:IsWater() or false
    end
    for direction = 0, 5 do
        if neighbors[direction] and not neighbors[(direction + 5) % 6] then waterArcs = waterArcs + 1 end
    end
    -- Avoid cutting a channel, removing the last water tile, or adding open-ocean islands.
    return land and waterArcs == 1, continent
end

local function convertible(p)
    return p:IsWater() or typeName("Terrains", p:GetTerrainType()):sub(-9) == "_MOUNTAIN"
end

-- A trial is atomic, including resource prerequisite changes. Rejected edits restore exactly.
local function attempt(ctx, owner, p, mutation, binding)
    if owner.edits + mutation.cost > owner.budget then return false end
    if mutation.retain then
        -- Terrain-only, preserving the original resource, quantity and feature.
        -- A retained resource never becomes spendable by another player.
        if not mutation.terrain or mutation.resource or mutation.feature or ctx.locked[p:GetIndex()]
            or p:IsNaturalWonder() or p:IsWater() or p:IsImpassable() or p:GetResourceType()==-1
            or not GameInfo.Resources[p:GetResourceType()] then return false end
    elseif not mutable(ctx,p) then return false end
    if usesLastHarbor(ctx, p, mutation.terrain) then return false end
    local topology = mutation.terrain and convertible(p)
    local shore, continent, continentChanged
    if topology and p:IsWater() then
        shore, continent = shoreCanConvert(p)
        if not shore then return false end
    end
    if (p:IsWater() or p:IsImpassable()) and not topology and not (binding and p:IsWater()) then return false end
    local affected = {}
    -- Yield gains cannot override another leader's negative terrain/feature/resource bias.
    for _, other in ipairs(ctx.players) do
        local ring = distance(other.start, p)
        if ring <= 4 then
            for _, bias in ipairs(other.civ.CivilizationBiases or {}) do
                if bias.Value ~= nil and (
                    (bias.Type == "NEGATIVE_FEATURES" and mutation.feature == bias.Value) or
                    (bias.Type == "NEGATIVE_TERRAINS" and mutation.terrain == bias.Value) or
                    (bias.Type == "NEGATIVE_RESOURCES" and mutation.resource == bias.Value)
                ) then return false end
            end
        end
        if ring <= R.Radius then affected[#affected + 1] = { player = other, plots = other.plots } end
    end
    local old = snapshot(p)
    if mutation.resource == old.resource then return false end
    local ownerBefore, ownerAfter
    for _, entry in ipairs(affected) do
        local other = entry.player
        entry.before = C.Measure(other)
        if other == owner then ownerBefore = entry.before end
        entry.terrain = R.AcceptTerrain(other.civ, other.civ.StartingHex)
        entry.resources = {}
        for i, req in ipairs(other.profile and other.profile.resources or {}) do
            local radius, minimum = resourceRequirement(other, req)
            entry.resources[i] = math.min(minimum, countResource(other, req, radius))
        end
    end
    local bindingRadius = binding and resourceRequirement(owner, binding)
    local bindingBefore = binding and countResource(owner, binding, bindingRadius)
    if mutation.terrain then
        if mutation.drainMarsh and (old.resource ~= -1 or old.feature ~= index("Features","FEATURE_MARSH")
            or typeName("Terrains",old.terrain) ~= "TERRAIN_GRASS" or topology) then return false end
        local keepFeature = old.feature ~= -1 and not mutation.drainMarsh
        if keepFeature and p:IsWater() then return false end
        if keepFeature and convertible(p) then return false end
        for _, entry in ipairs(affected) do
            local other = entry.player
            local core = other.profile and other.profile.core
            local legacy = not other.profile or other.profile.inherited or other.profile.replaceTerrain == false
            if (legacy and other.civ.IsDesertBias) or (core == "DESERT" and other.profile.mixedDesert) then
                entry.desert = desertCounts(other)
            elseif legacy and other.civ.IsTundraBias then
                if other.civ.IsDeepTundra then entry.cold = nonColdCount(other) end
            elseif core and distance(other.start, p) <= 3 and
                typeName("Terrains", p:GetTerrainType()):find(core, 1, true) then
                return false
            end
        end
        if old.resource ~= -1 then ResourceBuilder.SetResourceType(p, -1) end
        if keepFeature or mutation.drainMarsh then TerrainBuilder.SetFeatureType(p, -1) end
        TerrainBuilder.SetTerrainType(p, mutation.terrain)
        if keepFeature then
            if not TerrainBuilder.CanHaveFeature(p, old.feature) then restore(p, old); return false end
            TerrainBuilder.SetFeatureType(p, old.feature)
            if p:GetFeatureType() ~= old.feature then restore(p, old); return false end
        end
    end
    local legal = true
    if mutation.feature then
        if old.resource ~= -1 then ResourceBuilder.SetResourceType(p, -1) end
        legal = p:GetFeatureType() == -1 and TerrainBuilder.CanHaveFeature(p, mutation.feature)
        if legal then TerrainBuilder.SetFeatureType(p, mutation.feature) end
    end
    if legal and mutation.resource then
        if old.resource ~= -1 then ResourceBuilder.SetResourceType(p, -1) end
        legal = ResourceBuilder.CanHaveResource(p, mutation.resource)
        if legal then ResourceBuilder.SetResourceType(p, mutation.resource, 1) end
    end
    if legal and old.resource ~= -1 and not mutation.resource then
        legal = ResourceBuilder.CanHaveResource(p, old.resource)
        if legal then
            ResourceBuilder.SetResourceType(p, old.resource, old.quantity)
            legal = p:GetResourceType() == old.resource and p:GetResourceCount() == old.quantity
        end
    end
    -- Readback: a setter that silently did nothing must never satisfy a guarantee.
    legal = legal and (not mutation.drainMarsh or p:GetFeatureType() == -1)
        and (not mutation.terrain or p:GetTerrainType() == mutation.terrain)
        and (not mutation.feature or p:GetFeatureType() == mutation.feature)
        and (not mutation.resource or p:GetResourceType() == mutation.resource)
    if legal and topology then
        legal = not p:IsWater() and not p:IsImpassable()
        if legal then
            if continent and TerrainBuilder.SetContinentType then
                TerrainBuilder.SetContinentType(p, continent)
                continentChanged = true
                legal = p:GetContinentType() == continent
            end
            for _, entry in ipairs(affected) do entry.player.plots = reachable(entry.player.start) end
        end
    end
    if legal then
        for _, entry in ipairs(affected) do
            local other = entry.player
            local after = C.Measure(other)
            if other == owner then ownerAfter = after end
            for zone = 1, 2 do
                local t = target(zone)
                for _, yield in ipairs(YIELDS) do
                    local limit = t[yield] - R.Tolerance
                    local floor = math.min(entry.before[zone][yield], limit)
                    if after[zone][yield] + EPSILON < floor then legal = false end
                end
            end
            for i, req in ipairs(other.profile and other.profile.resources or {}) do
                local radius = resourceRequirement(other, req)
                if countResource(other, req, radius) < entry.resources[i] then legal = false end
            end
            if entry.terrain and not R.AcceptTerrain(other.civ, other.civ.StartingHex) then legal = false end
            if entry.desert then
                local counts = desertCounts(other)
                if counts[1] < math.min(2, entry.desert[1]) or counts[2] < math.min(3, entry.desert[2]) then
                    legal = false
                end
            end
            if entry.cold and nonColdCount(other) > math.max(3, entry.cold) then legal = false end
        end
        if binding then
            if countResource(owner, binding, bindingRadius) <= bindingBefore then legal = false end
        elseif mutation.prepare then
            if not R.AcceptTerrain(owner.civ,owner.civ.StartingHex) then legal=false end
        elseif deficit(ownerAfter, 0) >= deficit(ownerBefore, 0) - EPSILON then
            legal = false
        end
    end
    if not legal then
        restore(p, old)
        if continentChanged and old.continent then
            TerrainBuilder.SetContinentType(p, old.continent)
        end
        for _, entry in ipairs(affected) do entry.player.plots = entry.plots end
        return false
    end
    owner.edits = owner.edits + mutation.cost
    if not mutation.retain then ctx.edited[p:GetIndex()] = true end
    ctx.topologyChanged = ctx.topologyChanged or topology == true
    ctx.changes[#ctx.changes + 1] = { player = owner.id, plot = p:GetIndex(), before = old,
        after = snapshot(p), binding = binding ~= nil, cost = mutation.cost, topology = topology == true }
    -- Ring entries reference these hexes. Preserve original minimum tags, which
    -- are independent of compensation edits and protect the original BBM guarantees.
    local hex = ctx.hexMap:GetHexInMap(p:GetX(), p:GetY())
    if hex then
        hex.TerrainType = p:GetTerrainType(); hex.FeatureType = p:GetFeatureType()
        hex.ResourceType = p:GetResourceType(); hex.HexResource = HexResource.new(hex.ResourceType)
        if p.GetContinentType then hex.IdContinent = p:GetContinentType() end
        hex:UpdateYields()
    end
    return true
end

local FOOD_RESOURCES = { "RESOURCE_WHEAT", "RESOURCE_RICE", "RESOURCE_CATTLE", "RESOURCE_BANANAS", "RESOURCE_SHEEP" }
local PROD_RESOURCES = { "RESOURCE_STONE", "RESOURCE_DEER" }
local BETTER_TERRAIN = {
    TERRAIN_PLAINS = "TERRAIN_GRASS", TERRAIN_PLAINS_HILLS = "TERRAIN_GRASS_HILLS",
    TERRAIN_DESERT = "TERRAIN_PLAINS", TERRAIN_DESERT_HILLS = "TERRAIN_PLAINS_HILLS",
    TERRAIN_TUNDRA = "TERRAIN_PLAINS", TERRAIN_TUNDRA_HILLS = "TERRAIN_PLAINS_HILLS",
    TERRAIN_SNOW = "TERRAIN_PLAINS", TERRAIN_SNOW_HILLS = "TERRAIN_PLAINS_HILLS"
}
local LAND_FORMS = { "TERRAIN_PLAINS_HILLS", "TERRAIN_GRASS_HILLS", "TERRAIN_PLAINS", "TERRAIN_GRASS" }
local COLD_TERRAIN = {
    TERRAIN_TUNDRA = "TERRAIN_GRASS", TERRAIN_TUNDRA_HILLS = "TERRAIN_GRASS_HILLS",
    TERRAIN_SNOW = "TERRAIN_GRASS", TERRAIN_SNOW_HILLS = "TERRAIN_GRASS_HILLS"
}

local function randomStart(list, label)
    return #list > 1 and TerrainBuilder.GetRandomNumber(#list, label) or 0
end

local function resourceFeatures(ctx, name)
    if ctx.resourceFeatures[name] then return ctx.resourceFeatures[name] end
    local features = {}
    -- Avoid inventing river/reef etc. outside this phase. Existing features still
    -- qualify for direct placement via the engine's resource legality check.
    for _, feature in ipairs({ "FEATURE_FOREST", "FEATURE_JUNGLE" }) do
        for row in GameInfo.Resource_ValidFeatures() do
            if row.ResourceType == name and row.FeatureType == feature then
                local id = index("Features", feature)
                if id then features[#features + 1] = id end
                break
            end
        end
    end
    ctx.resourceFeatures[name] = features
    return features
end

local function supplementResource(ctx, player, req)
    local radius, minimum = resourceRequirement(player,req)
    local choices = req.choices or {req.type}
    local function place(phase,name,id)
        for _,p in ipairs(phase == 1 and player.nearby or phase == 2 and player.plots or player.nearby) do
            if distance(player.start,p)<=radius and mutable(ctx,p) and (not req.sea or R.Sea(p)) then
                if phase==1 then
                    if (ctx.edited[p:GetIndex()] or ResourceBuilder.CanHaveResource(p,id))
                        and attempt(ctx,player,p,{resource=id,cost=1},req) then return true end
                elseif phase==2 and p:GetFeatureType()==-1 then
                    for _,f in ipairs(resourceFeatures(ctx,name)) do
                        if TerrainBuilder.CanHaveFeature(p,f)
                            and attempt(ctx,player,p,{feature=f,resource=id,cost=2},req) then return true end
                    end
                elseif phase==3 and convertible(p) then
                    for _,form in ipairs(LAND_FORMS) do
                        local terrain=index("Terrains",form)
                        if attempt(ctx,player,p,{terrain=terrain,resource=id,cost=2},req) then return true end
                        for _,f in ipairs(resourceFeatures(ctx,name)) do
                            if attempt(ctx,player,p,{terrain=terrain,feature=f,resource=id,cost=3},req) then return true end
                        end
                    end
                end
            end
        end
        return false
    end
    while countResource(player,req,radius)<minimum and player.edits<player.budget do
        local changed = false
        local offset = #choices>1 and randomStart(choices,"CCB binding group") or 0
        for phase=1,(req.sea and 1 or 3) do
            for i=1,#choices do
                local name = choices[(i+offset-1)%#choices+1]
                local id=index("Resources",name)
                if id and place(phase,name,id) then changed=true; break end
            end
            if changed then break end
        end
        if not changed then return end
    end
end

local function prepareSite(ctx,player)
    for _,rule in ipairs(player.profile and player.profile.conditions or {}) do
        if R.Preparable(rule) and not R.AcceptTerrain(player.civ,player.civ.StartingHex) then
            local terrain=index("Terrains","TERRAIN_DESERT_HILLS")
            for i=#player.plots,1,-1 do
                local p=player.plots[i]
                if distance(player.start,p)<=rule.radius and R.DrySite(p)
                    and attempt(ctx,player,p,{terrain=terrain,cost=1,prepare=true}) then
                    print("[CCB_PROFILE_PREPARED]",player.id,p:GetIndex(),rule.type)
                    return
                end
            end
        end
    end
end

local function enrich(ctx, player)
    local forest = index("Features", "FEATURE_FOREST")
    local jungle = index("Features", "FEATURE_JUNGLE")
    local marsh = index("Features", "FEATURE_MARSH")
    local banana = index("Resources", "RESOURCE_BANANAS")
    while player.edits < player.budget do
        local measured = C.Measure(player)
        if deficit(measured, 0) < EPSILON then return end
        local belowFloor = deficit(measured, R.Tolerance) > EPSILON
        local function needsZone(z)
            local m, t = measured[z], target(z)
            local margin = belowFloor and R.Tolerance or 0
            return m.food + EPSILON < t.food - margin or m.prod + EPSILON < t.prod - margin
        end

        local changed = false
        local offset = randomStart(player.plots, "CCB compensation plot")
        -- When one yield per edit cannot cover the targets, spend scarce edits
        -- on deficient zones first. Reuse all binding and rollback checks.
        local need = 0
        for z, m in ipairs(measured) do
            for _, yield in ipairs(YIELDS) do
                need = need + math.ceil(math.max(0, target(z)[yield] - m[yield] - EPSILON) * m.count)
            end
        end
        local scarce = need > player.budget - player.edits
        -- Preserve the scarcer yield when available edits can barely fill that
        -- deficit. A cold hill gains food on grass hills without spending prod.
        local foodNeed=0
        for z,m in ipairs(measured) do
            foodNeed=foodNeed+math.ceil(math.max(0,target(z).food-R.Tolerance-m.food-EPSILON)*m.count)
        end
        local foodUrgent=belowFloor and foodNeed>=player.budget-player.edits-1
        -- Improve both yields on a single plot first, keeping woodland intact.
        if foodUrgent then
            for i=1,#player.plots do
                local p=player.plots[(i+offset-1)%#player.plots+1]
                local z=distance(player.start,p)<=3 and 1 or 2
                local m,t=measured[z],target(z)
                local name=typeName("Terrains",p:GetTerrainType())
                if m.food+EPSILON<t.food-R.Tolerance and m.prod+EPSILON<t.prod-R.Tolerance
                    and (name=="TERRAIN_TUNDRA" or name=="TERRAIN_SNOW")
                    and (p:GetFeatureType()==-1 or p:GetFeatureType()==forest)
                    and attempt(ctx,player,p,{terrain=index("Terrains","TERRAIN_GRASS_HILLS"),
                        cost=1,retain=p:GetResourceType()~=-1 and not ctx.edited[p:GetIndex()]}) then
                    changed=true;break
                end
            end
        end
        -- In a food-rich zone a grass flat can recover two production in a
        -- single edit. Do not trade away the food floor or disturb resources.
        local function tradeFoodForProduction(allowHills)
            for i = 1, #player.plots do
                local p = player.plots[(i + offset - 1) % #player.plots + 1]
                local z = distance(player.start, p) <= 3 and 1 or 2
                local m, t = measured[z], target(z)
                if needsZone(z) and m.prod + EPSILON < t.prod and
                    (m.food - t.food + R.Tolerance) * m.count + EPSILON >= 1 and
                    -- mutable excludes all original resources. A resource added
                    -- during compensation must survive attempt's legal readback.
                    mutable(ctx,p) and
                    (p:GetFeatureType() == -1 or p:GetFeatureType() == forest) then
                    local name = typeName("Terrains", p:GetTerrainType())
                    if name == "TERRAIN_GRASS" or (allowHills and name == "TERRAIN_GRASS_HILLS") then
                        local hills = index("Terrains","TERRAIN_PLAINS_HILLS")
                        if hills and attempt(ctx,player,p,{terrain=hills,cost=1}) then return true end
                    end
                end
            end
            return false
        end
        if scarce and not changed then
            for z, m in ipairs(measured) do
                local food = target(z).food - R.Tolerance - m.food
                local prod = target(z).prod - R.Tolerance - m.prod
                if food > EPSILON or prod > EPSILON then
                    for i = 1, #player.plots do
                        local p = player.plots[(i + offset - 1) % #player.plots + 1]
                        if (distance(player.start, p) <= 3 and 1 or 2) == z and mutable(ctx,p)
                            and p:GetFeatureType() == -1 and p:GetResourceType() == -1 then
                            local name = typeName("Terrains", p:GetTerrainType())
                            if (foodUrgent and food>EPSILON and (name=="TERRAIN_TUNDRA_HILLS" or name=="TERRAIN_PLAINS"))
                                or name == "TERRAIN_DESERT" or name == "TERRAIN_SNOW"
                                or name == "TERRAIN_TUNDRA" or name == "TERRAIN_DESERT_HILLS"
                                or name == "TERRAIN_SNOW_HILLS" then
                                local form = (food > prod or (foodUrgent and food>EPSILON)) and "TERRAIN_GRASS_HILLS" or "TERRAIN_PLAINS_HILLS"
                                if attempt(ctx, player, p, {terrain=index("Terrains",form),cost=1}) then
                                    changed = true; break
                                end
                            end
                        end
                    end
                end
                if changed then break end
            end
            if not changed then changed = tradeFoodForProduction(false) end
        end
        -- Low-output deposits can leave no bare plots in a desert start.
        -- Try legal terrain changes under them before converting a mountain or coast.
        local function retainDeposit()
            for i=1,#player.plots do
                local p=player.plots[(i+offset-1)%#player.plots+1]
                local z=distance(player.start,p)<=3 and 1 or 2
                if needsZone(z) and p:GetResourceType()~=-1 and p:GetFeatureType()==-1
                    and not ctx.edited[p:GetIndex()] and not ctx.locked[p:GetIndex()] then
                    local m,t=measured[z],target(z)
                    local first=m.prod+EPSILON<t.prod-R.Tolerance and 1 or 2
                    for j=0,1 do
                        local name=LAND_FORMS[j==0 and first or 3-first]
                        local terrain=index("Terrains",name)
                        if terrain and terrain~=p:GetTerrainType()
                            and attempt(ctx,player,p,{terrain=terrain,cost=1,retain=true}) then
                            return true
                        end
                    end
                end
            end
            return false
        end
        if not changed and belowFloor and scarce then changed = retainDeposit() end
        for i = 1, #player.plots do
            if changed then break end
            local p = player.plots[(i + offset - 1) % #player.plots + 1]
            local z = distance(player.start, p) <= 3 and 1 or 2
            local t, m = target(z), measured[z]
            if mutable(ctx, p) and needsZone(z) then
                local options = {}
                local groups={FOOD_RESOURCES,PROD_RESOURCES}
                if foodUrgent and m.food+EPSILON<t.food-R.Tolerance then groups={FOOD_RESOURCES} end
                for _, group in ipairs(groups) do
                    for _, name in ipairs(group) do
                        local id = index("Resources", name)
                        if id and (p:GetResourceType() ~= -1 or ResourceBuilder.CanHaveResource(p, id)) then
                            options[#options + 1] = { resource = id, cost = 1 }
                        end
                    end
                end
                if not (foodUrgent and m.food+EPSILON<t.food-R.Tolerance)
                    and forest and p:GetFeatureType() == -1 and TerrainBuilder.CanHaveFeature(p, forest) then
                    options[#options + 1] = { feature = forest, cost = 1 }
                end
                if marsh and p:GetFeatureType() == -1 and TerrainBuilder.CanHaveFeature(p, marsh) then
                    options[#options + 1] = { feature = marsh, cost = 1 }
                end
                local terrain = typeName("Terrains", p:GetTerrainType())
                local replacement = BETTER_TERRAIN[terrain]
                if replacement then
                    options[#options + 1] = { terrain = index("Terrains", replacement), cost = 1 }
                end
                if m.food + EPSILON < t.food and COLD_TERRAIN[terrain] then
                    options[#options + 1] = { terrain = index("Terrains", COLD_TERRAIN[terrain]), cost = 1 }
                end
                local optionOffset = randomStart(options, "CCB compensation type")
                for j = 1, #options do
                    if attempt(ctx, player, p, options[(j + optionOffset - 1) % #options + 1]) then
                        changed = true; break
                    end
                end
            end
            if changed then break end
        end
        if not changed and jungle and banana then
            for i = 1, #player.plots do
                local p = player.plots[(i + offset - 1) % #player.plots + 1]
                local z = distance(player.start, p) <= 3 and 1 or 2
                if needsZone(z) and measured[z].food + EPSILON < target(z).food and p:GetFeatureType() == -1 and
                    TerrainBuilder.CanHaveFeature(p, jungle) and
                    attempt(ctx, player, p, { feature = jungle, resource = banana, cost = 2 }) then
                    changed = true; break
                end
            end
        end
        -- Exhaust normal enrichment first. Prefer same-climate hills over shoreline changes.
        if not changed then
            for i = 1, #player.plots do
                local p = player.plots[(i + offset - 1) % #player.plots + 1]
                local z = distance(player.start, p) <= 3 and 1 or 2
                if needsZone(z) and measured[z].prod + EPSILON < target(z).prod and mutable(ctx, p)
                    and not p:IsWater() and not p:IsImpassable()
                    and (p:GetFeatureType() == -1
                        or p:GetFeatureType() == forest or p:GetFeatureType() == jungle) then
                    local base = typeName("Terrains", p:GetTerrainType())
                    local hills = not base:find("_HILLS", 1, true) and index("Terrains", base .. "_HILLS")
                    if hills and attempt(ctx, player, p, { terrain = hills, cost = 1 }) then
                        changed = true; break
                    end
                end
            end
        end
        if not changed and belowFloor and player.civ.IsDeepTundra then
            -- Deep tundra has a strict cap on warm land. Prefer sheep on cold
            -- hills, then native forest food, before reaching for coastal land.
            for _,name in ipairs({"RESOURCE_SHEEP","RESOURCE_FURS","RESOURCE_SALT"}) do
                local id=index("Resources",name)
                if id then
                    for i=1,#player.plots do
                        local p=player.plots[(i+offset-1)%#player.plots+1]
                        local t=typeName("Terrains",p:GetTerrainType())
                        if distance(player.start,p)<=3 and measured[1].food+EPSILON<target(1).food-R.Tolerance
                            and (t=="TERRAIN_TUNDRA" or t=="TERRAIN_TUNDRA_HILLS"
                                or (name=="RESOURCE_FURS" and p:GetFeatureType()==forest))
                            and mutable(ctx,p) and p:GetResourceType()==-1 then
                            local hills=name=="RESOURCE_SHEEP" and t=="TERRAIN_TUNDRA"
                            if attempt(ctx,player,p,{terrain=hills and index("Terrains","TERRAIN_TUNDRA_HILLS") or nil,
                                resource=id,cost=hills and 2 or 1}) then changed=true;break end
                        end
                    end
                end
                if changed then break end
            end
        end
        if not changed then changed = tradeFoodForProduction(true) end
        if not changed and belowFloor and not scarce then changed = retainDeposit() end
        if not changed then
            local nearbyOffset = randomStart(player.nearby, "CCB terrain fallback")
            for i = 1, #player.nearby do
                local p = player.nearby[(i + nearbyOffset - 1) % #player.nearby + 1]
                if convertible(p) and mutable(ctx, p) and needsZone(distance(player.start, p) <= 3 and 1 or 2) then
                    for _, name in ipairs(LAND_FORMS) do
                        local terrain = index("Terrains", name)
                        if attempt(ctx, player, p, { terrain = terrain, cost = 1 }) or
                            (forest and attempt(ctx, player, p, { terrain = terrain, feature = forest, cost = 2 })) then
                            changed = true; break
                        end
                    end
                end
                if changed then break end
            end
        end
        -- Last resort when even legal shore/mountain changes cannot close a
        -- production shortfall. Keep floodplains, deposits and protected tiles.
        if not changed and belowFloor and marsh then
            for i=1,#player.plots do
                local p=player.plots[(i+offset-1)%#player.plots+1]
                local z=distance(player.start,p)<=3 and 1 or 2
                local m,t=measured[z],target(z)
                if m.prod+EPSILON<t.prod-R.Tolerance and p:GetFeatureType()==marsh
                    and p:GetResourceType()==-1 and mutable(ctx,p)
                    and typeName("Terrains",p:GetTerrainType())=="TERRAIN_GRASS"
                    and attempt(ctx,player,p,{terrain=index("Terrains","TERRAIN_GRASS_HILLS"),
                        drainMarsh=true,cost=2}) then
                    if deficit(C.Measure(player),R.Tolerance)<EPSILON then return end
                    changed=true;break
                end
            end
        end
        if not changed then return end
    end
end

-- Capped log lines keep the comparison exact without adding gameplay state or consuming RNG.
local function logSyncPlots(phase)
    local row = {}
    for id = 0, Map.GetPlotCount() - 1 do
        local p = Map.GetPlotByIndex(id)
        local river = (p:IsWOfRiver() and 1 or 0) + (p:IsNWOfRiver() and 2 or 0) +
            (p:IsNEOfRiver() and 4 or 0)
        local cliff = (p:IsWOfCliff() and 1 or 0) + (p:IsNWOfCliff() and 2 or 0) +
            (p:IsNEOfCliff() and 4 or 0)
        row[#row + 1] = table.concat({p:GetTerrainType(), p:GetFeatureType(), p:GetResourceType(),
            p:GetResourceCount() or 0, p:GetContinentType() or -1, river, cliff}, ",")
        if #row == 16 or id == Map.GetPlotCount() - 1 then
            print("[CCB_SYNC] plots", phase, id - #row + 1, table.concat(row, ";"))
            row = {}
        end
    end
end

local function logSyncStarts(kind, ids)
    local sorted = {}
    for _, id in ipairs(ids) do sorted[#sorted + 1] = id end
    table.sort(sorted)
    for _, id in ipairs(sorted) do
        local plot = Players[id]:GetStartingPlot()
        print("[CCB_SYNC] start", kind, id, plot and plot:GetIndex() or -1)
    end
end

function C.Run(hexMap, civs, placementError)
    local ctx = { hexMap = hexMap, players = {}, locked = {}, edited = {}, changes = {},
        resourceFeatures = {}, ok = placementError == nil, status = "target" }
    local syncAudit = GameConfiguration and ((GameConfiguration.IsNetworkMultiplayer and
        GameConfiguration.IsNetworkMultiplayer()) or (GameConfiguration.IsPlayByCloud and
        GameConfiguration.IsPlayByCloud()))
    local majorIDs, minorIDs = PlayerManager.GetAliveMajorIDs(), PlayerManager.GetAliveMinorIDs()
    local ruleCount = 0
    local function logRule(kind, ...)
        ruleCount = ruleCount + 1
        print("[CCB_RULES] " .. kind, ...)
    end
    if syncAudit then
        local width, height = Map.GetGridSize()
        local script = MapConfiguration.GetValue("MAP_SCRIPT")
        print("[CCB_SYNC] begin", "v2", R.Version, tostring(script), CCB_SlotOrder.Stamp(),
            width, height, Map.GetPlotCount(), #majorIDs, #minorIDs)
        logSyncStarts("major", majorIDs)
        logSyncStarts("minor", minorIDs)
        logSyncPlots("before")
    end
    if placementError then logRule("placement_error", placementError) end
    if MapConfiguration then
        local configured = tonumber((MapConfiguration.GetValue("resources")))
        if configured and R.Bands[configured] then R.Richness = configured end
    end
    for _, civ in pairs(civs) do
        if not civ.CCBIsSpectator and civ.CivilizationLeader ~= "LEADER_SPECTATOR" and
            civ.StartingHex and civ.StartingHex.Plot then
            local profile = R.Profile(civ.CivilizationLeader, civ.CivilizationName)
            if not profile and (civ.IsDesertBias or civ.IsTundraBias) then
                profile = { inherited = true, core = civ.IsDesertBias and "DESERT" or "TUNDRA",
                    mixedDesert = civ.IsDesertBias }
            end
            local p = { id = civ.CCBPlayerID or civ.PlayerIndex, leader = civ.CivilizationLeader, civ = civ,
                start = civ.StartingHex.Plot, profile = profile, edits = 0, unmet = {}, relaxedResources = {} }
            p.plots = reachable(p.start)
            p.nearby = nearby(p.start)
            -- BBM may have modified a selected tile during post-placement balancing.
            -- Re-evaluate before locking terrain, allowing only configured secondary rules.
            for _,rule in ipairs(profile and profile.conditions or {}) do
                if rule.relaxAt and not R.TestCondition(civ.StartingHex,rule,civ.CCBRelaxation or 0) then
                    civ.CCBRelaxation=math.max(civ.CCBRelaxation or 0,rule.relaxAt)
                    print("[CCB_RULES] placement_relaxation",p.id,rule.relaxAt,rule.kind,rule.type,"after_balancing")
                end
            end
            ctx.players[#ctx.players + 1] = p
        elseif not civ.CCBIsSpectator and civ.CivilizationLeader ~= "LEADER_SPECTATOR" then
            ctx.ok = false
            logRule("missing_start", civ.CCBPlayerID or civ.PlayerIndex, civ.CivilizationLeader)
        end
    end
    local ids = {}
    for _, p in ipairs(ctx.players) do ids[#ids + 1] = p.id end
    local order, orderError = CCB_SlotOrder.Resolve(ids, R.SlotOrder)
    ctx.orderError = orderError
    if orderError then
        ctx.ok = false
        ctx.status = "failed"
        logRule("order_unverified", orderError)
        if syncAudit then print("[CCB_SYNC] end", "order_unverified", ruleCount, orderError) end
        Game:SetProperty("CCB_RULES_PROTOTYPE_OK", false)
        return ctx -- Never apply a different guessed multiplayer priority on each client.
    end
    if syncAudit then print("[CCB_SYNC] order", table.concat(order, ",")) end
    local ranks = {}
    for position, id in ipairs(order) do ranks[id] = position end
    table.sort(ctx.players, function(a, b)
        local ar, br = ranks[a.id] or (1000 + a.id), ranks[b.id] or (1000 + b.id)
        return ar < br
    end)
    for i = 0, Map.GetPlotCount() - 1 do
        local p = Map.GetPlotByIndex(i)
        local h = hexMap:GetHexInMap(p:GetX(), p:GetY())
        if h and (h.IsTaggedAsMinimum or h.IsCivStartingPlot) then ctx.locked[i] = true end
    end
    -- All actual starts are immutable, including minors and spectator slots.
    for _, id in ipairs(majorIDs) do
        local p = Players[id]:GetStartingPlot(); if p then ctx.locked[p:GetIndex()] = true end
    end
    for _, id in ipairs(minorIDs) do
        local start = Players[id]:GetStartingPlot()
        if start then
            for i = 0, Map.GetPlotCount() - 1 do
                local p = Map.GetPlotByIndex(i)
                if distance(start, p) <= 2 then ctx.locked[i] = true end
            end
        end
    end
    for _, player in ipairs(ctx.players) do
        player.plots = reachable(player.start)
        player.before = C.Measure(player)
        local rate = R.Bands[R.Richness].editsPerTile or R.EditsPerTile
        player.baseBudget = math.min(R.MaxEdits, math.max(R.MinBudget, math.ceil(#player.plots * rate)))
        player.budget = player.baseBudget + R.AdditionalEdits
        prepareSite(ctx,player)
        for _, core in ipairs({true,false}) do
            for _, req in ipairs(player.profile and player.profile.resources or {}) do
                if (req.core ~= false) == core then supplementResource(ctx,player,req) end
            end
        end
        for _, step in ipairs(R.RelaxationSteps) do
            for _, req in ipairs(player.profile and player.profile.resources or {}) do
                if req.relaxAt == step and countResource(player, req, req.radius) < req.minimum then
                    player.relaxedResources[req] = step
                    logRule("resource_relaxation", player.id, step, req.type, req.relaxRadius, req.relaxMinimum)
                    supplementResource(ctx, player, req)
                end
            end
        end
        enrich(ctx, player)
        prepareSite(ctx,player)
    end
    if ctx.topologyChanged then
        AreaBuilder.Recalculate()
        TerrainBuilder.AnalyzeChokepoints()
    end
    for i, a in ipairs(ctx.players) do
        local land = {}
        for _, p in ipairs(a.plots) do land[p:GetIndex()] = true end
        for j = i + 1, #ctx.players do
            local b, overlap = ctx.players[j], 0
            for _, p in ipairs(b.plots) do
                if land[p:GetIndex()] then overlap = overlap + 1 end
            end
            if overlap > 0 then logRule("overlap", a.id, b.id, overlap) end
        end
    end
    -- Final verification re-reads the final map for every slot, not per-slot snapshots.
    for _, player in ipairs(ctx.players) do
        player.plots = reachable(player.start)
        player.after = C.Measure(player)
        for _, req in ipairs(player.profile and player.profile.resources or {}) do
            local radius, minimum = resourceRequirement(player, req)
            local actual = countResource(player, req, radius)
            logRule("binding", player.id, req.type, radius, actual, minimum)
            if actual < minimum then player.unmet[#player.unmet + 1] = req.type .. ":" .. actual .. "/" .. minimum end
        end
        if deficit(player.after, R.Tolerance) > EPSILON then
            player.unmet[#player.unmet + 1] = player.edits >= player.budget and "richness_budget_exhausted" or "richness_legal_space_exhausted"
        elseif ctx.status == "target" and deficit(player.after, 0) > EPSILON then
            ctx.status = "within_tolerance"
        end
        for _,rule in ipairs(player.profile and player.profile.conditions or {}) do
            local original=R.TestCondition(player.civ.StartingHex,rule,0)
            local effective=R.TestCondition(player.civ.StartingHex,rule,player.civ.CCBRelaxation or 0)
            logRule("condition",player.id,rule.kind,rule.type=="" and "-" or rule.type,rule.radius,rule.minimum,
                rule.core and "T1" or "T2",original,effective)
        end
        local terrainOK = R.AcceptTerrain(player.civ, player.civ.StartingHex)
        if not terrainOK then player.unmet[#player.unmet + 1] = "terrain_binding" end
        local profile = player.profile
        print("[CCB_PROFILE]", player.id, player.leader, profile and not profile.inherited and "configured" or "legacy",
            #(profile and profile.conditions or {}), #(profile and profile.resources or {}),
            typeName("Terrains", player.start:GetTerrainType()), terrainOK)
        if #player.unmet > 0 then ctx.ok = false end
        logRule("slot", player.id, player.leader, player.civ.CivilizationName,
            "start", player.start:GetX(), player.start:GetY(), "relaxation", player.civ.CCBRelaxation or 0,
            "edits", player.edits, "budget", player.budget, "base", player.baseBudget,
            "additional_used", math.max(0, player.edits - player.baseBudget), "unmet", table.concat(player.unmet, ","))
        for zone = 1, 2 do
            local z, t, earlier = player.after[zone], target(zone), player.before[zone]
            logRule("audit", player.id, "zone", zone, "tiles", z.count,
                "food", z.food, "prod", z.prod, "target_food", t.food, "target_prod", t.prod,
                "floor_food", t.food - R.Tolerance, "floor_prod", t.prod - R.Tolerance,
                "before_tiles", earlier.count, "before_food", earlier.food, "before_prod", earlier.prod)
        end
    end
    for _, change in ipairs(ctx.changes) do
        local a, b = change.before, change.after
        logRule("edit", change.player, change.plot, change.cost, change.binding, change.topology,
            a.terrain, a.feature, a.resource, b.terrain, b.feature, b.resource)
    end
    -- Audit every map path, including external scripts that bypass our terrain generators.
    ctx.climateContacts = 0
    for i = 0, Map.GetPlotCount() - 1 do
        local p = Map.GetPlotByIndex(i)
        if typeName("Terrains", p:GetTerrainType()):find("DESERT", 1, true) then
            for direction = 0, 5 do
                local q = Map.GetAdjacentPlot(p:GetX(), p:GetY(), direction)
                local name = q and typeName("Terrains", q:GetTerrainType()) or ""
                if name:find("TUNDRA", 1, true) or name:find("SNOW", 1, true) then
                    ctx.climateContacts = ctx.climateContacts + 1
                end
            end
        end
    end
    if not ctx.ok then ctx.status = "failed" end
    logRule("final", ctx.ok, "changes", #ctx.changes, "climate_contacts", ctx.climateContacts,
        "richness", R.Richness, "version", R.Version, "status", ctx.status)
    if syncAudit then
        logSyncPlots("after")
        print("[CCB_SYNC] end", ctx.status, ruleCount)
    end
    Game:SetProperty("CCB_RULES_PROTOTYPE_OK", ctx.ok)
    Game:SetProperty("CCB_RULES_STATUS", ctx.status)
    Game:SetProperty("CCB_RULES_RETRY_ELIGIBLE", not ctx.ok)
    return ctx
end
