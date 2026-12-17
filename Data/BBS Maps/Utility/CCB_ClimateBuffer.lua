-- Called before resources, features and starting locations are assigned.
CCB_ClimateBuffer = CCB_ClimateBuffer or {}
function CCB_ClimateBuffer.Apply(terrainTypes, width, height)
    local desert, cold = {}, {}
    for _, suffix in ipairs({ "", "_HILLS", "_MOUNTAIN" }) do
        local d = GameInfo.Terrains["TERRAIN_DESERT" .. suffix]
        local p = GameInfo.Terrains["TERRAIN_PLAINS" .. suffix]
        if d and p then desert[d.Index] = p.Index end
        for _, climate in ipairs({ "TUNDRA", "SNOW" }) do
            local t = GameInfo.Terrains["TERRAIN_" .. climate .. suffix]
            if t then cold[t.Index] = true end
        end
    end
    local changed = 0
    for i = 0, width * height - 1 do
        if desert[terrainTypes[i]] then
            local plot = Map.GetPlotByIndex(i)
            for direction = 0, 5 do
                local neighbour = Map.GetAdjacentPlot(plot:GetX(), plot:GetY(), direction)
                if neighbour and cold[terrainTypes[neighbour:GetIndex()]] then
                    terrainTypes[i] = desert[terrainTypes[i]]
                    changed = changed + 1
                    break
                end
            end
        end
    end
    print("[CCB_RULES] climate_buffer_tiles", changed)
    return changed
end
