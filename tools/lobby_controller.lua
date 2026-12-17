-- Invisible FrontEnd context: reads native lobby order, writes host-synchronized config.
local busy = false
local elapsed = 0

function CCB_PublishLobbyOrder()
    if busy or not Network.IsInSession() then return end
    if GameStateTypes and GameConfiguration.GetGameState and
        GameConfiguration.GetGameState() ~= GameStateTypes.GAMESTATE_PREGAME then return end
    local host = Network.GetGameHostPlayerID()
    if type(host) ~= "number" or host < 0 or Network.GetLocalPlayerID() ~= host then return end
    local ids = {}
    for _, id in ipairs(GameConfiguration.GetParticipatingPlayerIDs()) do
        local p = PlayerConfigurations[id]
        if p then
            local status = p:GetSlotStatus()
            if (status == SlotStatus.SS_TAKEN or status == SlotStatus.SS_COMPUTER) and
                p:GetCivilizationLevelTypeID() == CivilizationLevelTypes.CIVILIZATION_LEVEL_FULL_CIV and
                p:GetHandicapTypeID() ~= 2021024770 and
                p:GetLeaderTypeName() ~= "LEADER_SPECTATOR" then ids[#ids + 1] = id end
        end
    end
    local value = SlotOrder.Encode(ids, host, SlotOrder.Stamp())
    if value and value ~= GameConfiguration.GetValue(SlotOrder.Key) then
        busy = true
        GameConfiguration.SetValue(SlotOrder.Key, value)
        print("[CCB_RULES] lobby_order", value, "host", host, "local", Network.GetLocalPlayerID())
        Network.BroadcastGameConfig()
        busy = false
    end
end

local function tick(delta)
    elapsed = elapsed + delta
    if elapsed >= 0.25 then elapsed = 0; CCB_PublishLobbyOrder() end
end
local events = { Events.GameConfigChanged, Events.PlayerInfoChanged, Events.MultiplayerHostMigrated }
for _, event in ipairs(events) do event.Add(CCB_PublishLobbyOrder) end
ContextPtr:SetUpdate(tick)
ContextPtr:SetShutdown(function()
    for _, event in ipairs(events) do event.Remove(CCB_PublishLobbyOrder) end
    ContextPtr:ClearUpdate()
end)
