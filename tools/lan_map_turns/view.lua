-- LLQA_MULTI_TURN
local last
return function(id,initial)
    local turn=Game.GetCurrentGameTurn()
    if not Players[id]:IsTurnActive() or last==turn then return nil end
    if turn~= (last and last+1 or initial) then return false end
    local observed=ExposedMembers.CCBMapReceipt(room)
    if not observed then return nil end
    print("[CCB_LAN_TURN]",id,observed)
    last=turn
    if turn==initial+2 then return observed end
    if UI.RequestAction(ActionTypes.ACTION_ENDTURN,{REASON="UserForced"})==false then return false end
end
