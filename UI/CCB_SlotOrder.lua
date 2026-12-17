-- Shared pure format, UI publisher, Map Script consumer. No UI APIs in the consumer.
function CCB_CreateSlotOrder()
local S = {}
S.Key = "CCB_LOBBY_ORDER_V1"

function S.Build(ids, host)
    local order, seen = {}, {}
    for _, id in ipairs(ids) do
        if type(id) ~= "number" or id < 0 or id % 1 ~= 0 or seen[id] then return nil end
        seen[id] = true; order[#order + 1] = id
    end
    table.sort(order)
    if seen[host] then
        for i, id in ipairs(order) do if id == host then table.remove(order, i); break end end
        table.insert(order, 1, host)
    end
    return order
end

function S.Stamp()
    return tostring((MapConfiguration.GetValue("RANDOM_SEED"))) .. ":" ..
        tostring((GameConfiguration.GetValue("GAME_SYNC_RANDOM_SEED")))
end

function S.Encode(ids, host, stamp)
    local order = S.Build(ids, host)
    if not order or type(host) ~= "number" or host < 0 or host % 1 ~= 0 then return nil end
    return "v1|" .. host .. "|" .. stamp .. "|" .. table.concat(order, ",")
end

function S.Decode(value, ids, stamp)
    if type(value) ~= "string" then return nil, "missing_lobby_order" end
    local host, savedStamp, list = value:match("^v1|(%d+)|([^|]+)|([%d,]*)$")
    if not host or savedStamp ~= stamp then return nil, "stale_or_invalid_lobby_order" end
    local order = {}
    for part in list:gmatch("[^,]+") do order[#order + 1] = tonumber(part) end
    local expected = S.Build(ids, tonumber(host))
    if not expected or #expected ~= #order or table.concat(order, ",") ~= list then
        return nil, "invalid_lobby_roster"
    end
    for i, id in ipairs(expected) do if id ~= order[i] then return nil, "changed_lobby_roster" end end
    return order
end

function S.Resolve(ids, explicit)
    if explicit and #explicit > 0 then
        local seen = {}; for _, id in ipairs(ids) do seen[id] = true end
        if #explicit ~= #ids then return nil, "invalid_explicit_order" end
        for _, id in ipairs(explicit) do
            if not seen[id] then return nil, "invalid_explicit_order" end
            seen[id] = nil
        end
        return explicit
    end
    local network = GameConfiguration and GameConfiguration.IsNetworkMultiplayer and
        GameConfiguration.IsNetworkMultiplayer()
    local cloud = GameConfiguration and GameConfiguration.IsPlayByCloud and GameConfiguration.IsPlayByCloud()
    if network or cloud then
        return S.Decode(GameConfiguration.GetValue(S.Key), ids, S.Stamp())
    end
    return S.Build(ids, nil)
end

return S
end
CCB_SlotOrder = CCB_CreateSlotOrder()
