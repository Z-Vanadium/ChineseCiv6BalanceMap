"""Four-major-seat fixtures for two real isolated native LAN clients."""
import json
from dataclasses import dataclass
from pathlib import Path


ROSTER = ("LEADER_MANSA_MUSA", "LEADER_MER_MANNERHEIM", "LEADER_AMBIORIX", "LEADER_TRAJAN")


@dataclass(frozen=True)
class Layout:
    name: str
    host: int
    teams: tuple
    team_axis: int = 0

    @property
    def seats(self):
        # Guest remains in the stock remote slot and the host can move out of slot 0.
        return self.host, 1

    @property
    def order(self):
        return (self.host, *(slot for slot in range(len(ROSTER)) if slot != self.host))

    @property
    def leaders(self):
        return [ROSTER[slot] for slot in self.seats]

    def evidence(self):
        return dict(name=self.name, seats=list(self.seats), teams=list(self.teams),
                    order=list(self.order), team_axis=self.team_axis)

    def configure(self, script):
        # The same private fixture and active package verification remain in place.
        first = script.index('local requested={"')
        last = script.index('    g_GameParameters:FullRefresh()', first)
        selection = script[first:last]
        roster_start = selection.index("for id=0,1 do")
        prelude = 'local requested=' + lua_array(ROSTER) + '\n'
        prelude += selection[selection.index('local domain='):roster_start]
        roster = prelude + f"""
local qaTeams={lua_array(self.teams)}
local qaHost={self.host}
local function qaApplyRoster(placed, guestReady)
    for id=0,3 do
        local player=PlayerConfigurations[id]
        local leader=requested[id+1]
        local civ=assert(byName[leader],"Leader unavailable: "..leader)
        local status=SlotStatus.SS_COMPUTER
        if id==(placed and qaHost or 0) or (id==1 and guestReady) then
            status=SlotStatus.SS_TAKEN
        elseif id==1 or (not placed and id==qaHost) then
            status=SlotStatus.SS_OPEN
        end
        local changedStatus=player:GetSlotStatus()~=status
        if changedStatus then player:SetSlotStatus(status) end
        if (changedStatus and status~=SlotStatus.SS_OPEN)
            or player:GetCivilizationLevelTypeID()~=CivilizationLevelTypes.CIVILIZATION_LEVEL_FULL_CIV then
            player:SetMajorCiv()
        end
        player:SetLeaderTypeName(leader)
        player:SetCivilizationTypeName(civ)
        player:SetValue("LEADER_DOMAIN",domain)
        player:SetValue("LEADER_VALUE_DOMAIN",domain)
        player:SetValue("LEADER_VALUES",table.concat(legal,","))
        player:SetTeam(qaTeams[id+1])
    end
end
qaApplyRoster(false)
"""
        script=script[:first]+roster+script[last:]
        for old,new,count in (
            ("SetMaxMajorPlayers(2)", "SetMaxMajorPlayers(4)", 1),
            ("SetParticipatingPlayerCount(2)", "SetParticipatingPlayerCount(4)", 2),
            ('"CITY_STATE_COUNT", 2', '"CITY_STATE_COUNT", 9', 1),
            ("    HideGameSetup()", f'    MapConfiguration.SetValue("BBM_Team_Spawn", {self.team_axis})\n    HideGameSetup()', 1),
        ):
            script = replace(script, old, new, count)
        return script

    def lobby(self, body):
        # Replace only seating. The real host, guest discovery and mod-ready flow remain native.
        lead = "local prepared,swap=false,false"
        body = replace(body, lead, lead + f"""
local expectedHost, expectedGuest = {self.host}, 1
local expectedLeaders = {lua_array(ROSTER)}
local expectedTeams = {lua_array(self.teams)}
local expectedOrder = "{','.join(map(str,self.order))}"
local wantedTeamAxis = {self.team_axis}
local hostMove, rosterReconciled, waitingFor = false, false, nil
local function synchronizedLayout()
    local hostID=Network.GetGameHostPlayerID()
    if hostID ~= expectedHost then return nil, "host:"..tostring(hostID) end
    local axis=tonumber((MapConfiguration.GetValue("BBM_Team_Spawn")))
    if axis ~= wantedTeamAxis then return nil, "axis:"..tostring(axis) end
    local actual = {{}}
    for slot=0,3 do
        local config=PlayerConfigurations[slot]
        if not config then return nil, "missing:"..slot end
        local human=slot==expectedHost or slot==expectedGuest
        local status, leader, team=config:GetSlotStatus(), config:GetLeaderTypeName(), config:GetTeam()
        if status ~= (human and SlotStatus.SS_TAKEN or SlotStatus.SS_COMPUTER)
            or leader ~= expectedLeaders[slot+1] or team ~= expectedTeams[slot+1]
            or config:GetCivilizationLevelTypeID() ~= CivilizationLevelTypes.CIVILIZATION_LEVEL_FULL_CIV then
            return nil, "seat:"..slot..","..tostring(status)..","..tostring(leader)..","..tostring(team)
        end
        actual[#actual+1]=tostring(team)
    end
    local stamp=tostring((MapConfiguration.GetValue("RANDOM_SEED")))..":"..
        tostring((GameConfiguration.GetValue("GAME_SYNC_RANDOM_SEED")))
    local order=GameConfiguration.GetValue("CCB_LOBBY_ORDER_V1")
    if order ~= "v1|"..expectedHost.."|"..stamp.."|"..expectedOrder then return nil, "order:"..tostring(order) end
    return table.concat(actual,",").."|"..order
end""")
        first = body.index("    local taken={}")
        last = body.index('    local msg="STAGE|"', first)
        body = body[:first] + """
    local taken={}
    for _,slot in ipairs(GameConfiguration.GetMultiplayerPlayerIDs()) do
        if (slot==id or Network.IsPlayerConnected(slot))
            and PlayerConfigurations[slot]:GetSlotStatus()==SlotStatus.SS_TAKEN then
            taken[#taken+1]=slot
        end
    end
    table.sort(taken)
    local target=PlayerConfigurations[expectedGuest]
    if host and id~=expectedHost and not hostMove and #taken==1 then
        local destination=PlayerConfigurations[expectedHost]
        if id~=0 or not destination or destination:IsLocked()
            or Network.IsPlayerConnected(expectedHost) then
            return stop("host-slot-unavailable")
        end
        if destination:GetSlotStatus()~=SlotStatus.SS_OPEN then
            destination:SetSlotStatus(SlotStatus.SS_OPEN)
            Network.BroadcastPlayerInfo(expectedHost)
            mark("HOST_TARGET_OPEN|"..expectedHost)
        end
        if destination:GetSlotStatus()~=SlotStatus.SS_OPEN then return stop("host-slot-did-not-open") end
        hostMove=true
        mark("HOST_SWAP|"..id.."|"..expectedHost)
        Network.RequestPlayerIDChange(expectedHost)
        return
    end
    if host and id==expectedHost and not opened and #taken==1 then
        if Network.GetGameHostPlayerID()~=expectedHost then return end
        qaApplyRoster(true)
        for slot=0,3 do Network.BroadcastPlayerInfo(slot) end
        Network.BroadcastGameConfig()
        opened=true
        mark("HOST_SLOT|"..id)
        mark("OPEN|"..tostring(target:GetSlotStatus()==SlotStatus.SS_OPEN))
    end
    if not host and id~=expectedGuest and not swap and #taken==2
        and not target:IsLocked() and target:GetSlotStatus()==SlotStatus.SS_OPEN
        and not Network.IsPlayerConnected(expectedGuest) then
        swap=true
        mark("SWAP|"..id)
        Network.RequestPlayerIDChange(expectedGuest)
        return
    end
""" + body[last:]
        body = replace(body, "Network.IsPlayerConnected(host and 1 or 0)",
                       "Network.IsPlayerConnected(host and expectedGuest or expectedHost)", 2)
        body = replace(body, "    if #taken==2 and taken[1]==0 and taken[2]==1 and id==(host and 0 or 1)",
                       "    if #taken==2 and id==(host and expectedHost or expectedGuest)")
        body = replace(body, "        local a,b=PlayerConfigurations[0],PlayerConfigurations[1]",
                       "        local a,b=PlayerConfigurations[expectedHost],PlayerConfigurations[expectedGuest]")
        body = replace(body, "        if not prepared then\n            local list={}", """
        if host and expectedHost~=0 and not rosterReconciled then
            -- The client can first enter the former host's seat before swapping to its own.
            -- Restore AI seats only after both native participants are in their final seats.
            for slot=0,3 do
                if slot~=expectedHost and slot~=expectedGuest and Network.IsPlayerConnected(slot) then return end
            end
            qaApplyRoster(true,true)
            for slot=0,3 do Network.BroadcastPlayerInfo(slot) end
            Network.BroadcastGameConfig()
            rosterReconciled=true
            mark("HOST_ROSTER|"..id)
            return
        end
        if not prepared then
            local layout,reason=synchronizedLayout()
            if not layout then
                if reason~=waitingFor then
                    waitingFor=reason
                    mark("LAYOUT_WAIT|"..id.."|"..reason)
                end
                return
            end
            mark("LAYOUT|"..id.."|"..layout)
            local list={}""")
        return body

    def core(self):
        return """
ExposedMembers.CCBMapReceipt = function(challenge)
    if challenge~=room then return nil end
    local starts, teams, areas = {Game.GetCurrentGameTurn()}, {}, {}
    for slot=0,3 do
        local player=Players[slot]
        local start=player and player:GetStartingPlot()
        if not start then return nil end
        starts[#starts+1]=start:GetIndex()
        teams[#teams+1]=player:GetTeam()
        areas[#areas+1]=start:GetArea():GetID()
    end
    return table.concat(starts,",")..";"..table.concat(teams,",")..";"..
        tostring(MapConfiguration.GetValue("BBM_Team_Spawn"))..";"..table.concat(areas,",")
end
""".lstrip().encode("utf8")


def lua_array(values):
    return "{" + ",".join(json.dumps(v) for v in values) + "}"


def replace(source, old, new, count=1):
    if source.count(old) != count:
        raise ValueError("Review the LAN fixture around " + old[:100])
    return source.replace(old, new)


LAYOUTS = {
    "ffa": Layout("ffa", 0, (0, 1, 2, 3)),
    "teams": Layout("teams", 0, (0, 1, 0, 1), team_axis=1),
    "host2": Layout("host2", 2, (0, 1, 2, 3)),
}
