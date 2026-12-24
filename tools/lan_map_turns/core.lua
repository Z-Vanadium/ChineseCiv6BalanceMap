-- Private LAN check. Start coordinates come from each peer's own gameplay state.
ExposedMembers.CCBMapReceipt = function(challenge)
    if challenge~=room then return nil end
    local a,b=Players[0]:GetStartingPlot(),Players[1]:GetStartingPlot()
    if not a or not b then return nil end
    return table.concat({Game.GetCurrentGameTurn(),a:GetIndex(),b:GetIndex()},",")
end
