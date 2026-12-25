local _, ns = ...
local gold, muted, white, reset = "|cffffcc66", "|cff9daec0", "|cfff4f6fc", "|r"
local function line(tt, text)
    tt:AddLine(text, 1, 1, 1, true)
end

local function className(cid)
    local c = ns.classes[cid]
    return c and ("|cff" .. c[2] .. c[1] .. reset .. " ") or ""
end

local function prices(tt, id, token)
    local rows = ns.prices[id]
    if token then
        line(tt, gold .. "金脉 · 兑换信物  " .. reset .. token)
    elseif rows then
        line(tt, gold .. "金脉 · 金团成交  " .. muted .. "最低–最高 / 均价" .. reset)
    end
    for _, row in ipairs(rows or {}) do
        line(tt, muted .. row[1] .. "  " .. reset .. gold .. row[2] .. reset)
    end
end

local function auctionHouse()
    if not ns.ah or not UnitFactionGroup or not C_GameRules or not Enum or not Enum.GameRule then return end
    local function rule(k)
        if Enum.GameRule[k] and C_GameRules.IsGameRuleActive then
            return C_GameRules.IsGameRuleActive(Enum.GameRule[k])
        end
    end
    local pvp, rp = rule("PvPRuleset"), rule("RPRuleset")
    local side = UnitFactionGroup("player")
    if pvp == nil or not side or rule("HardcoreRuleset") then return end
    local pool = rp and (pvp and "rp-pvp" or "rp") or (pvp and "pvp" or "normal")
    local key = pool .. "-" .. side:lower()
    return ns.ah[key], key
end

local function ahLine(tt, house, quote)
    local copper = quote[1]
    local g, s, c = math.floor(copper / 10000), math.floor(copper / 100) % 100, copper % 100
    local price = (g > 0 and g .. "金" or "") .. (s > 0 and s .. "银" or "") .. (c > 0 and c .. "铜" or "")
    local age = time() - house[2]
    local stamp = (age >= 3600 and "|cffff9966" or muted) .. date("%m/%d %H:%M", house[2])
    line(tt, gold .. "AH 最低 " .. price .. reset .. muted .. "  在售 " .. quote[2] .. " 件 · " ..
         house[1] .. " " .. stamp .. reset)
end

-- Rows are sorted by progression stage and then by the best spec rank.
local function rankLine(tt, row)
    line(tt, className(row[1]) .. muted .. ns.stages[row[2]] .. "  " .. reset .. white .. row[3] .. reset)
end

local function rankings(tt, id, me, expanded)
    local rows = ns.ranks[id]
    if not rows then return false end
    local mine, others, seen = {}, {}, {}
    for _, row in ipairs(rows) do
        local cid = row[1]
        if cid == me then
            mine[#mine+1] = row
        elseif not seen[cid] then
            others[#others+1] = row
            seen[cid] = true
        end
    end
    local limit = expanded and #others or (#mine == 0 and 2 or 0)
    local hint = limit < #others and (muted .. "  Shift 查看其他职业") or ""
    line(tt, gold .. "金脉 · 同部位排名" .. hint .. reset)
    for _, row in ipairs(mine) do rankLine(tt, row) end
    for i = 1, math.min(limit, #others) do rankLine(tt, others[i]) end
    return true
end

local function exchanges(tt, rewards, me, expanded)
    local own, other = {}, {}
    for _, r in ipairs(rewards) do
        local bucket = (r[2] == me or r[2] == "") and own or other
        bucket[#bucket+1] = r
    end
    local showAll = expanded or #own == 0
    local hint = (not showAll and #other > 0) and (muted .. "  Shift 查看全部 " .. #rewards .. " 件") or ""
    line(tt, gold .. "金脉 · 可兑换装备" .. hint .. reset)
    local ranked = false
    local function reward(r, details)
        local cid = r[2] ~= "" and r[2] or me
        line(tt, className(r[2]) .. "|cffcc91ff" .. r[3] .. reset .. muted .. "  " .. r[4] .. reset)
        if details and r[5] ~= "" then line(tt, muted .. r[5] .. reset) end
        for _, row in ipairs(ns.ranks[r[1]] or {}) do
            if row[1] == cid then
                line(tt, gold .. ns.stages[row[2]] .. "  " .. white .. row[3] .. reset)
                ranked = true
                break
            end
        end
    end
    for _, r in ipairs(own) do reward(r, true) end
    if showAll then
        for _, r in ipairs(other) do reward(r, false) end
    end
    return ranked
end

local function secret(value)
    return issecretvalue and issecretvalue(value)
end

local tiers = {["最佳"]=true, ["优异"]=true, ["良好"]=true, ["备选"]=true, ["其他"]=true}
local function oldRank(text)
    if secret(text) or type(text) ~= "string" then return false end
    local plain = text:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")
    if plain:match("^GI%s+60%s*级%s*BiS") or plain:match("^GI%s+Lv60%s*BiS") then return true end
    return plain:find("Interface\\AddOns\\DungeonsForever\\Media\\Brand\\", 1, true)
        and tiers[plain:match("%-([^%s%-]+)%s*$")]
end

-- Only change the displayed recommendation strings. Keep scores, prices and loot sources.
local function hideOld(tt)
    if GoldveinTipsDB.keepOld then return end
    local name = tt:GetName()
    if not name then return end
    for i = 2, tt:NumLines() do
        local fs = _G[name .. "TextLeft" .. i]
        if fs and oldRank(fs:GetText()) then fs:SetText("") end
    end
end

local seen = setmetatable({}, {__mode="k"})
local function clear(tt) seen[tt] = false end
local function append(tt, data)
    if not tt or not tt.AddLine then return end
    local id = data and data.id
    if secret(id) then return end
    if not id and tt.GetItem then
        local _, link = tt:GetItem()
        if secret(link) or not link then return end
        id = tonumber(link:match("item:(%d+)"))
    end
    if not id or seen[tt] == id then return end
    local rewards, tokens = ns.rewards[id], ns.tokens[id]
    local house = auctionHouse()
    local quote = house and house[3][id]
    if not (quote or ns.prices[id] or ns.ranks[id] or rewards or tokens) then return end
    if seen[tt] == nil then tt:HookScript("OnTooltipCleared", clear) end
    seen[tt] = id
    local _, me = UnitClass("player")
    local expanded = IsShiftKeyDown()
    if quote then ahLine(tt, house, quote) end
    prices(tt, id)
    local ranked = rankings(tt, id, me, expanded)
    if rewards then ranked = exchanges(tt, rewards, me, expanded) or ranked end
    if tokens then
        local names = {}
        for _, t in ipairs(tokens) do
            -- Faction variants may have identical names but distinct sale histories.
            local name = t[2]
            if #tokens > 1 and ns.prices[t[1]] then name = name .. " #" .. t[1] end
            if not names[name] then prices(tt, t[1], name) end
            names[name] = true
        end
    end
    if ranked and not GoldveinTipsDB.keepOld then
        hideOld(tt)
        -- Some load-on-demand addons register their tooltip callbacks after login.
        if C_Timer and C_Timer.After then
            C_Timer.After(0, function()
                if seen[tt] == id and tt:IsShown() then pcall(hideOld, tt) end
            end)
        end
    end
    tt:Show()
end

local function inspect(tt, data)
    pcall(append, tt, data)
end

local frame = CreateFrame("Frame")
frame:RegisterEvent("PLAYER_LOGIN")
frame:SetScript("OnEvent", function(self, event, key)
    if event == "MODIFIER_STATE_CHANGED" then
        if (key == "LSHIFT" or key == "RSHIFT") and seen[GameTooltip]
            and GameTooltip:IsShown() and GameTooltip.RefreshData then
            pcall(GameTooltip.RefreshData, GameTooltip)
        end
        return
    end
    GoldveinTipsDB = GoldveinTipsDB or {}
    self:RegisterEvent("MODIFIER_STATE_CHANGED")
    local proc, types = TooltipDataProcessor, Enum and Enum.TooltipDataType
    if proc and proc.AddTooltipPostCall and types and types.Item then
        proc.AddTooltipPostCall(types.Item, inspect)
    else
        for _, name in ipairs({"GameTooltip", "ItemRefTooltip", "ShoppingTooltip1", "ShoppingTooltip2",
                                "ItemRefShoppingTooltip1", "ItemRefShoppingTooltip2"}) do
            local tt = _G[name]
            if tt and tt:HasScript("OnTooltipSetItem") then tt:HookScript("OnTooltipSetItem", inspect) end
        end
    end
end)

SLASH_GOLDVEINTIPS1 = "/gvt"
SlashCmdList.GOLDVEINTIPS = function(msg)
    if msg:lower():match("^%s*old%s*$") then GoldveinTipsDB.keepOld = not GoldveinTipsDB.keepOld end
    print(gold .. "金脉装备参考|r  " .. ns.updated .. " 同步，" .. ns.count .. " 件有金团成交价。")
    local house, key = auctionHouse()
    if house then
        print("AH " .. key .. " · " .. house[1] .. "  " .. date("%m/%d %H:%M", house[2]))
    else
        print("暂无匹配的 AH 行情 " .. (key or ""))
    end
    print("按住 Shift 再查看物品可展开。原排名" .. (GoldveinTipsDB.keepOld and "已保留" or "有金脉排名时隐藏")
          .. "，输入 /gvt old 切换。")
end
