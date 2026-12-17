-- A fresh game restart is requested by the native UI after the map script has finished.
-- The native restart chooses its own seeds and replaces the previous GameConfiguration.
local KEY = "CCBV11MapRetry"
local MAX_RETRIES = 3
local initialized = false
local screenClosed = false

local function retryEnabled()
    local value = GameConfiguration.GetValue("AutoRemap")
    return value == true or value == 1 or value == "1"
end

local function retryFailedMap()
    local status = Game:GetProperty("CCB_RULES_STATUS")
    if not status then return end
    if status ~= "failed" then
        print("[CCB_RETRY] settled", status)
        ExposedMembers[KEY] = nil
        return
    end
    if not Game:GetProperty("CCB_RULES_RETRY_ELIGIBLE") then return end

    local seed = tonumber((MapConfiguration.GetValue("RANDOM_SEED")))
    if not seed then
        print("[CCB_RETRY] unavailable seed")
        return
    end
    local script = MapConfiguration.GetScript()
    local state = ExposedMembers[KEY]
    local attempt = type(state) == "table" and state.script == script and tonumber(state.attempt) or 0
    print("[CCB_RETRY] audited_seed", seed, attempt)
    if attempt >= MAX_RETRIES then
        print("[CCB_RETRY] exhausted", attempt, seed)
        ExposedMembers[KEY] = nil
        return
    end

    local ownsAutoStart = not Automation.IsAutoStartEnabled()
    ExposedMembers[KEY] = { script = script, attempt = attempt + 1, ownsAutoStart = ownsAutoStart }
    if ExposedMembers[KEY] == nil then
        print("[CCB_RETRY] counter unavailable")
        return
    end
    if ownsAutoStart then Automation.SetAutoStartEnabled(true) end
    print("[CCB_RETRY] restarting", attempt + 1, seed)
    Network.RestartGame()
end

local function onLoadScreenClose()
    screenClosed = true
    local state = ExposedMembers[KEY]
    -- The old flag was needed only to pass the next native loading screen.
    if type(state) == "table" and state.ownsAutoStart then
        Automation.SetAutoStartEnabled(false)
        state.ownsAutoStart = false
    end
    if not retryEnabled() or GameConfiguration.IsAnyMultiplayer() or
        GameConfiguration.IsSavedGame() or GameConfiguration:IsWorldBuilderEditor() then
        ExposedMembers[KEY] = nil
    end
end

local function onLocalPlayerTurnBegin()
    if not screenClosed then return end
    if initialized then return end
    initialized = true
    local enabled = GameConfiguration.GetValue("AutoRemap")
    local status = Game:GetProperty("CCB_RULES_STATUS")
    if status == "failed" then
        print("[CCB_RETRY] local_turn", enabled, GameConfiguration.IsAnyMultiplayer(),
            GameConfiguration.IsSavedGame(), Game.GetCurrentGameTurn(), GameConfiguration.GetStartTurn(),
            Automation.IsAutoStartEnabled())
    end
    if not retryEnabled() then return end
    if GameConfiguration.IsAnyMultiplayer() or GameConfiguration.IsSavedGame() or
        GameConfiguration:IsWorldBuilderEditor() or Game.GetCurrentGameTurn() ~= GameConfiguration.GetStartTurn() then return end
    retryFailedMap()
end

Events.LoadScreenClose.Add(onLoadScreenClose)
Events.LocalPlayerTurnBegin.Add(onLocalPlayerTurnBegin)
ContextPtr:SetShutdown(function()
    Events.LoadScreenClose.Remove(onLoadScreenClose)
    Events.LocalPlayerTurnBegin.Remove(onLocalPlayerTurnBegin)
end)
