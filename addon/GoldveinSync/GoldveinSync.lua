-- GoldveinSync: WoW Infinite (1.60.1) full character snapshot exporter for Goldvein
-- Exports: profile, gold, equipped gear + enchants, bags, cached bank/mail/auctions,
-- combat stats, C_Traits talents, professions, learned recipes, live cooldowns (Mooncloth,
-- Transmutes, Salt Shaker, etc.), reputations, currencies, and raid lockouts.
-- Format: GVCHAR1.<Base64URL(JSON)>.<DJB24_HEX>

local ADDON_NAME = ...
local VERSION = "1.1.0"
local GETTIME_WRAP = 4294967.296 -- 2^32 / 1000 seconds (~49.71 days; WoW uint32 ms clock rollover)
local MAX_CD_SEC = 86400 * 14    -- No Classic / Infinite trade skill cooldown exceeds 14 days

-- Safe helpers (1.60.1 / modern client secret-value & missing-API safe)
local function isSecret(v)
    return issecretvalue and issecretvalue(v) or false
end

local function snum(v, def)
    if v == nil or isSecret(v) then return def or 0 end
    local n = tonumber(v)
    if not n or n ~= n or n == math.huge or n == -math.huge then return def or 0 end
    return n
end

local function sstr(v)
    if v == nil or isSecret(v) then return "" end
    return tostring(v)
end

local function nowEpoch()
    if GetServerTime then
        local ok, t = pcall(GetServerTime)
        if ok and type(t) == "number" and t > 1000000000 then return math.floor(t) end
    end
    return time and time() or 0
end

local function say(msg)
    print("|cffffcc66[金脉导出]|r " .. tostring(msg))
end

-- ---------- Compact Pure-Lua JSON Serializer ----------
local ESC_MAP = {
    ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b',
    ['\f'] = '\\f', ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t',
}
local function jsonEscape(s)
    return s:gsub('[%z\1-\31\\"]', function(c)
        return ESC_MAP[c] or string.format('\\u%04x', c:byte())
    end)
end

local function isArray(t)
    local n = #t
    if n == 0 then return next(t) == nil end
    local cnt = 0
    for k in pairs(t) do
        if type(k) ~= "number" or k < 1 or k > n or k % 1 ~= 0 then return false end
        cnt = cnt + 1
    end
    return cnt == n
end

local function jsonEncode(val)
    local tv = type(val)
    if tv == "nil" then return "null" end
    if tv == "boolean" then return val and "true" or "false" end
    if tv == "number" then
        if val ~= val or val == math.huge or val == -math.huge then return "0" end
        if val % 1 == 0 then return string.format("%.0f", val) end
        return string.format("%.2f", val)
    end
    if tv == "string" then return '"' .. jsonEscape(val) .. '"' end
    if tv == "table" then
        if isArray(val) then
            local parts = {}
            for i = 1, #val do parts[i] = jsonEncode(val[i]) end
            return "[" .. table.concat(parts, ",") .. "]"
        else
            local parts = {}
            for k, v in pairs(val) do
                if v ~= nil then
                    parts[#parts + 1] = '"' .. jsonEscape(tostring(k)) .. '":' .. jsonEncode(v)
                end
            end
            return "{" .. table.concat(parts, ",") .. "}"
        end
    end
    return "null"
end

-- ---------- Pure-Lua Base64URL & DJB24 Checksum (Lua 5.1 safe, no bit32 required) ----------
local B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
local function base64url(data)
    local out = {}
    local len = #data
    local i = 1
    while i <= len do
        local a = data:byte(i) or 0
        local b = data:byte(i + 1)
        local c = data:byte(i + 2)
        local n = a * 65536 + (b or 0) * 256 + (c or 0)
        local c1 = math.floor(n / 262144) % 64 + 1
        local c2 = math.floor(n / 4096) % 64 + 1
        local c3 = math.floor(n / 64) % 64 + 1
        local c4 = n % 64 + 1
        if not b then
            out[#out + 1] = B64:sub(c1, c1) .. B64:sub(c2, c2)
        elseif not c then
            out[#out + 1] = B64:sub(c1, c1) .. B64:sub(c2, c2) .. B64:sub(c3, c3)
        else
            out[#out + 1] = B64:sub(c1, c1) .. B64:sub(c2, c2) .. B64:sub(c3, c3) .. B64:sub(c4, c4)
        end
        i = i + 3
    end
    return table.concat(out)
end

local function djb24(str)
    local h = 5381
    for i = 1, #str do
        h = (h * 33 + str:byte(i)) % 16777216
    end
    return string.format("%06x", h)
end

-- ---------- SavedVariables Character Cache ----------
local function charKey()
    local name = UnitName and sstr(UnitName("player")) or "Unknown"
    local realm = GetRealmName and sstr(GetRealmName()) or "Unknown"
    return realm .. "-" .. name
end

local function ensureDB()
    GoldveinSyncDB = GoldveinSyncDB or { chars = {} }
    GoldveinSyncDB.chars = GoldveinSyncDB.chars or {}
    local ck = charKey()
    local c = GoldveinSyncDB.chars[ck]
    if type(c) ~= "table" then
        c = {}
        GoldveinSyncDB.chars[ck] = c
    end
    c.bank = c.bank or { items = {}, slots = 0, free = 0, at = 0 }
    c.mail = c.mail or { items = {}, gold = 0, count = 0, at = 0 }
    c.auctions = c.auctions or { items = {}, totalBuyout = 0, at = 0 }
    c.recipes = c.recipes or {}   -- [profKey] = { list = {spellID,...}, at = ts }
    c.profCache = c.profCache or {} -- [profKey] = { r = rank, m = max, name = zh }
    c.cdCache = c.cdCache or {}   -- [idKey] = { k="s"|"i", id=..., n=..., readyAt=ts, dur=sec, prof=... }
    c.played = c.played or { total = 0, level = 0, at = 0 }
    return c
end

-- ---------- Known Classic & Infinite 1.60.1 Cooldown Spells & Items ----------
local TRACKED_CD_SPELLS = {
    { id = 18560,   prof = "tailoring",  n = "月布",          dur = 342000 },
    { id = 17187,   prof = "alchemy",    n = "转化：奥金",    dur = 169200 },
    { id = 1317279, prof = "alchemy",    n = "转化：军团石",  dur = 169200 },
    { id = 17559,   prof = "alchemy",    n = "转化：点气成火", dur = 82800 },
    { id = 17560,   prof = "alchemy",    n = "转化：点火成土", dur = 82800 },
    { id = 17561,   prof = "alchemy",    n = "转化：转土成水", dur = 82800 },
    { id = 17562,   prof = "alchemy",    n = "转化：点水成气", dur = 82800 },
    { id = 17563,   prof = "alchemy",    n = "转化：死灵化水", dur = 82800 },
    { id = 17564,   prof = "alchemy",    n = "转化：水转死灵", dur = 82800 },
    { id = 17565,   prof = "alchemy",    n = "转化：生命归土", dur = 82800 },
    { id = 17566,   prof = "alchemy",    n = "转化：土转生命", dur = 82800 },
    { id = 11479,   prof = "alchemy",    n = "点铁成金",      dur = 3600 },
    { id = 11480,   prof = "alchemy",    n = "转化秘银",      dur = 3600 },
    { id = 25146,   prof = "alchemy",    n = "转化：元素火焰", dur = 600 },
}

local TRACKED_CD_SPELL_DUR = {}
for _, sp in ipairs(TRACKED_CD_SPELLS) do
    TRACKED_CD_SPELL_DUR[sp.id] = sp.dur
end

local TRACKED_CD_ITEMS = {
    { id = 15846, prof = "leatherworking", n = "筛盐器（精炼石中盐）", dur = 259200 },
    { id = 17716, prof = "engineering",    n = "雪王9000型",          dur = 86400 },
}

local PROF_MAP = {
    [171] = "alchemy", [164] = "blacksmithing", [333] = "enchanting",
    [202] = "engineering", [182] = "herbalism", [165] = "leatherworking",
    [186] = "mining", [393] = "skinning", [197] = "tailoring",
    [185] = "cooking", [129] = "firstaid", [356] = "fishing",
    ["炼金术"] = "alchemy", ["Alchemy"] = "alchemy",
    ["锻造"] = "blacksmithing", ["Blacksmithing"] = "blacksmithing",
    ["附魔"] = "enchanting", ["Enchanting"] = "enchanting",
    ["工程学"] = "engineering", ["Engineering"] = "engineering",
    ["草药学"] = "herbalism", ["草药采集"] = "herbalism", ["Herbalism"] = "herbalism",
    ["制皮"] = "leatherworking", ["Leatherworking"] = "leatherworking",
    ["采矿"] = "mining", ["Mining"] = "mining",
    ["剥皮"] = "skinning", ["Skinning"] = "skinning",
    ["裁缝"] = "tailoring", ["Tailoring"] = "tailoring",
    ["烹饪"] = "cooking", ["Cooking"] = "cooking",
    ["急救"] = "firstaid", ["First Aid"] = "firstaid",
    ["钓鱼"] = "fishing", ["Fishing"] = "fishing",
}

local function profKeyOf(idOrName)
    if idOrName == nil then return nil end
    return PROF_MAP[tonumber(idOrName) or -1] or PROF_MAP[sstr(idOrName)]
end

-- ---------- Container Scanner (Bags & Bank) ----------
local function getBagNumSlots(bag)
    if C_Container and C_Container.GetContainerNumSlots then
        local ok, n = pcall(C_Container.GetContainerNumSlots, bag)
        if ok and type(n) == "number" then return n end
    end
    if GetContainerNumSlots then
        local ok, n = pcall(GetContainerNumSlots, bag)
        if ok and type(n) == "number" then return n end
    end
    return 0
end

local function getBagFreeSlots(bag)
    if C_Container and C_Container.GetContainerNumFreeSlots then
        local ok, n = pcall(C_Container.GetContainerNumFreeSlots, bag)
        if ok and type(n) == "number" then return n end
    end
    if GetContainerNumFreeSlots then
        local ok, n = pcall(GetContainerNumFreeSlots, bag)
        if ok and type(n) == "number" then return n end
    end
    return 0
end

local function getSlotItem(bag, slot)
    if C_Container and C_Container.GetContainerItemInfo then
        local ok, info = pcall(C_Container.GetContainerItemInfo, bag, slot)
        if ok and type(info) == "table" and info.itemID then
            return snum(info.itemID), snum(info.stackCount, 1), info.isBound and 1 or 0
        end
        return nil
    end
    if GetContainerItemInfo then
        local ok, _, cnt, _, _, _, _, link, _, _, itemID = pcall(GetContainerItemInfo, bag, slot)
        if ok and (itemID or link) then
            local iid = snum(itemID)
            if iid == 0 and type(link) == "string" then
                iid = tonumber(link:match("item:(%d+)")) or 0
            end
            if iid > 0 then return iid, snum(cnt, 1), 0 end
        end
    end
    return nil
end

local function scanBagList(bagIds)
    local agg = {} -- key = iid..":"..bound -> {iid, qty, bound}
    local totalSlots, freeSlots = 0, 0
    for _, bag in ipairs(bagIds) do
        local n = getBagNumSlots(bag)
        if n > 0 then
            totalSlots = totalSlots + n
            freeSlots = freeSlots + getBagFreeSlots(bag)
            for s = 1, n do
                local iid, cnt, bound = getSlotItem(bag, s)
                if iid and iid > 0 and cnt > 0 then
                    local k = iid .. ":" .. bound
                    local e = agg[k]
                    if e then e[2] = e[2] + cnt else agg[k] = { iid, cnt, bound } end
                end
            end
        end
    end
    local items = {}
    for _, e in pairs(agg) do items[#items + 1] = e end
    table.sort(items, function(a, b) return a[1] < b[1] end)
    return items, totalSlots, freeSlots
end

local function scanPlayerBags()
    return scanBagList({ 0, 1, 2, 3, 4, 5 })
end

local function cacheBank()
    local c = ensureDB()
    local bagIds = {}
    local bankMain = (Enum and Enum.BagIndex and Enum.BagIndex.Bank) or -1
    bagIds[#bagIds + 1] = bankMain
    -- Classic bank bags: 5..11 or 6..12 depending on reagent bag
    local startBag = (Enum and Enum.BagIndex and Enum.BagIndex.BankBag_1) or 6
    local endBag = (Enum and Enum.BagIndex and Enum.BagIndex.BankBag_7) or 12
    for b = startBag, endBag do bagIds[#bagIds + 1] = b end
    local items, total, free = scanBagList(bagIds)
    if total > 0 then
        c.bank = { items = items, slots = total, free = free, at = nowEpoch() }
    end
end

local function cacheMail()
    if not (GetInboxNumItems and GetInboxHeaderInfo) then return end
    local c = ensureDB()
    local ok, num = pcall(GetInboxNumItems)
    num = ok and snum(num) or 0
    local gold = 0
    local agg = {}
    for i = 1, num do
        local ok2, _, _, _, _, money, cod, _, hasItem = pcall(GetInboxHeaderInfo, i)
        if ok2 then
            if snum(cod) == 0 then gold = gold + snum(money) end
            if hasItem and hasItem > 0 then
                for a = 1, 16 do
                    local iid, cnt = 0, 0
                    if GetInboxItemLink then
                        local okL, link = pcall(GetInboxItemLink, i, a)
                        if okL and type(link) == "string" then
                            iid = tonumber(link:match("item:(%d+)")) or 0
                        end
                    end
                    if GetInboxItem then
                        local okI, _, itemID, _, count = pcall(GetInboxItem, i, a)
                        if okI then
                            if iid == 0 then iid = snum(itemID) end
                            cnt = snum(count, 1)
                        end
                    end
                    if iid > 0 and cnt > 0 then
                        agg[iid] = (agg[iid] or 0) + cnt
                    end
                end
            end
        end
    end
    local items = {}
    for iid, cnt in pairs(agg) do items[#items + 1] = { iid, cnt, 0 } end
    table.sort(items, function(a, b) return a[1] < b[1] end)
    c.mail = { items = items, gold = gold, count = num, at = nowEpoch() }
end

local function cacheAuctions()
    local c = ensureDB()
    local items = {}
    local totalBuyout = 0
    if C_AuctionHouse and C_AuctionHouse.GetOwnedAuctions then
        local ok, list = pcall(C_AuctionHouse.GetOwnedAuctions)
        if ok and type(list) == "table" then
            for _, a in ipairs(list) do
                if type(a) == "table" and snum(a.status) == 0 then -- 0 = Active
                    local iid = a.itemKey and snum(a.itemKey.itemID) or 0
                    local qty = snum(a.quantity, 1)
                    local buy = snum(a.buyoutAmount)
                    local bid = snum(a.bidAmount)
                    local tl = snum(a.timeLeftSeconds)
                    if iid > 0 then
                        items[#items + 1] = { iid, qty, buy, bid, tl }
                        totalBuyout = totalBuyout + buy * qty
                    end
                end
            end
            c.auctions = { items = items, totalBuyout = totalBuyout, at = nowEpoch() }
            return
        end
    end
    if GetNumAuctionItems and GetAuctionItemInfo then
        local ok, num = pcall(GetNumAuctionItems, "owner")
        num = ok and snum(num) or 0
        for i = 1, num do
            local ok2, _, _, cnt, _, _, _, _, minBid, _, buyout, _, _, _, _, _, saleStatus, itemID = pcall(GetAuctionItemInfo, "owner", i)
            if ok2 and snum(saleStatus) == 0 and snum(itemID) > 0 then
                local q = snum(cnt, 1)
                local b = snum(buyout)
                items[#items + 1] = { snum(itemID), q, b, snum(minBid), 0 }
                totalBuyout = totalBuyout + b
            end
        end
        c.auctions = { items = items, totalBuyout = totalBuyout, at = nowEpoch() }
    end
end

-- ---------- Professions, Learned Recipes & Cooldowns ----------
local function calcCooldownRem(start, dur)
    if start <= 0 or dur <= 1.5 then return 0, 0 end
    local now = GetTime()
    -- WoW's uint32 ms clock underflows when a cooldown started before OS reboot or GetTime() rollover
    if start > now + 60 then
        start = start - GETTIME_WRAP
    end
    local rem = math.floor(start + dur - now)
    if rem <= 0 then return 0, 0 end
    if rem > dur + 60 then
        rem = math.floor(dur)
    end
    return rem, math.floor(dur)
end

local function sanitizeReadyAt(readyAt, dur, nowTs)
    readyAt = snum(readyAt)
    if readyAt <= 0 then return 0 end
    local rem = readyAt - nowTs
    if rem > MAX_CD_SEC + 3600 then
        -- Repair previously cached 32-bit GetTime() rollover (+4294967.296s)
        if rem >= 3500000 and rem <= GETTIME_WRAP + MAX_CD_SEC + 3600 then
            local fixed = math.floor(readyAt - GETTIME_WRAP + 0.5)
            if fixed > nowTs and (fixed - nowTs) <= MAX_CD_SEC + 3600 then
                return fixed
            end
        end
        return 0
    end
    return readyAt > nowTs and readyAt or 0
end

local function readSpellCooldown(spellID)
    local start, dur = 0, 0
    if C_Spell and C_Spell.GetSpellCooldown then
        local ok, info = pcall(C_Spell.GetSpellCooldown, spellID)
        if ok and type(info) == "table" then
            start = snum(info.startTime)
            dur = snum(info.duration)
        end
    elseif GetSpellCooldown then
        local ok, s, d = pcall(GetSpellCooldown, spellID)
        if ok then start, dur = snum(s), snum(d) end
    end
    return calcCooldownRem(start, dur)
end

local function readItemCooldown(itemID)
    local start, dur = 0, 0
    if C_Container and C_Container.GetItemCooldown then
        local ok, s, d = pcall(C_Container.GetItemCooldown, itemID)
        if ok then start, dur = snum(s), snum(d) end
    elseif GetItemCooldown then
        local ok, s, d = pcall(GetItemCooldown, itemID)
        if ok then start, dur = snum(s), snum(d) end
    end
    return calcCooldownRem(start, dur)
end

local function isSpellKnownSafe(spellID)
    if C_SpellBook and C_SpellBook.IsSpellKnown then
        local ok, v = pcall(C_SpellBook.IsSpellKnown, spellID)
        if ok and v then return true end
    end
    if IsSpellKnown then
        local ok, v = pcall(IsSpellKnown, spellID)
        if ok and v then return true end
    end
    if IsPlayerSpell then
        local ok, v = pcall(IsPlayerSpell, spellID)
        if ok and v then return true end
    end
    return false
end

local function hasItemAnywhere(itemID)
    if C_Item and C_Item.GetItemCount then
        local ok, n = pcall(C_Item.GetItemCount, itemID, true)
        if ok and snum(n) > 0 then return true end
    end
    if GetItemCount then
        local ok, n = pcall(GetItemCount, itemID, true)
        if ok and snum(n) > 0 then return true end
    end
    return false
end

local function readProfessions()
    local c = ensureDB()
    local out = {}
    if GetProfessions and GetProfessionInfo then
        local ok, p1, p2, arch, fish, cook, fa = pcall(GetProfessions)
        if ok then
            for _, idx in ipairs({ p1 or false, p2 or false, cook or false, fa or false, fish or false, arch or false }) do
                if idx then
                    local ok2, name, _, rank, maxR, _, _, skillLine = pcall(GetProfessionInfo, idx)
                    if ok2 then
                        local key = profKeyOf(skillLine) or profKeyOf(name)
                        if key then
                            out[key] = { r = snum(rank), m = snum(maxR), n = sstr(name) }
                        end
                    end
                end
            end
        end
    end
    if not next(out) and GetNumSkillLines and GetSkillLineInfo then
        local ok, n = pcall(GetNumSkillLines)
        for i = 1, (ok and snum(n) or 0) do
            local ok2, name, isHeader, _, rank, _, _, maxR = pcall(GetSkillLineInfo, i)
            if ok2 and not isHeader then
                local key = profKeyOf(name)
                if key then out[key] = { r = snum(rank), m = snum(maxR), n = sstr(name) } end
            end
        end
    end
    -- Merge window cache if live read missed any
    for k, v in pairs(c.profCache or {}) do
        if not out[k] then out[k] = v end
    end
    for k, v in pairs(out) do c.profCache[k] = v end
    return out
end

local function cacheTradeSkillWindow()
    if not C_TradeSkillUI then return end
    local c = ensureDB()
    local pkey, pname = nil, ""
    if C_TradeSkillUI.GetBaseProfessionInfo then
        local ok, info = pcall(C_TradeSkillUI.GetBaseProfessionInfo)
        if ok and type(info) == "table" then
            pkey = profKeyOf(info.professionID) or profKeyOf(info.professionName)
            pname = sstr(info.professionName)
            if pkey and snum(info.skillLevel) > 0 then
                c.profCache[pkey] = { r = snum(info.skillLevel), m = snum(info.maxSkillLevel), n = pname }
            end
        end
    end
    if not (C_TradeSkillUI.GetAllRecipeIDs and C_TradeSkillUI.GetRecipeInfo) then return end
    local ok, rids = pcall(C_TradeSkillUI.GetAllRecipeIDs)
    if not (ok and type(rids) == "table" and #rids > 0) then return end

    local learned = {}
    local nowTs = nowEpoch()
    for _, rid in ipairs(rids) do
        local ok2, rinfo = pcall(C_TradeSkillUI.GetRecipeInfo, rid)
        if ok2 and type(rinfo) == "table" and rinfo.learned then
            learned[#learned + 1] = snum(rid)
            if C_TradeSkillUI.GetRecipeCooldown then
                local okC, cdSec = pcall(C_TradeSkillUI.GetRecipeCooldown, rid)
                local rem = okC and snum(cdSec) or 0
                if rem >= 3500000 and rem <= GETTIME_WRAP + MAX_CD_SEC + 3600 then
                    rem = rem - GETTIME_WRAP
                end
                local key = "s:" .. rid
                if rem > 60 and rem <= MAX_CD_SEC + 3600 then
                    local _, spDur = readSpellCooldown(rid)
                    local prevDur = c.cdCache[key] and snum(c.cdCache[key].dur) or 0
                    if prevDur > MAX_CD_SEC then prevDur = 0 end
                    local knownDur = TRACKED_CD_SPELL_DUR[snum(rid)] or 0
                    local totalDur = spDur > 0 and spDur or (knownDur > 0 and knownDur or (prevDur > rem and prevDur or math.floor(rem)))
                    c.cdCache[key] = {
                        k = "s", id = snum(rid), n = sstr(rinfo.name),
                        prof = pkey or "", readyAt = nowTs + math.floor(rem), dur = totalDur,
                    }
                elseif okC and c.cdCache[key] then
                    local fixed = sanitizeReadyAt(c.cdCache[key].readyAt, c.cdCache[key].dur, nowTs)
                    if fixed == 0 then
                        c.cdCache[key] = nil
                    elseif fixed ~= snum(c.cdCache[key].readyAt) then
                        c.cdCache[key].readyAt = fixed
                    end
                end
            end
        end
    end
    if pkey and #learned > 0 then
        table.sort(learned)
        c.recipes[pkey] = { list = learned, at = nowTs }
    end
end

local function buildCooldowns(profs)
    local c = ensureDB()
    local nowTs = nowEpoch()
    local learnedSet = {}
    for _, rec in pairs(c.recipes or {}) do
        for _, sid in ipairs(rec.list or {}) do learnedSet[sid] = true end
    end

    -- Self-heal any previously cached 32-bit GetTime() rollover entries in SavedVariables
    for key, entry in pairs(c.cdCache or {}) do
        if type(entry) == "table" then
            local rawReady = snum(entry.readyAt)
            if rawReady > nowTs then
                local fixed = sanitizeReadyAt(rawReady, entry.dur, nowTs)
                if fixed ~= rawReady then
                    if fixed > 0 then
                        entry.readyAt = fixed
                    else
                        c.cdCache[key] = nil
                    end
                end
            end
        end
    end

    local byKey = {}
    -- 1. Check all tracked CD spells
    for _, sp in ipairs(TRACKED_CD_SPELLS) do
        local hasProf = profs[sp.prof] and profs[sp.prof].r >= 200
        local known = learnedSet[sp.id] or isSpellKnownSafe(sp.id)
        local rem, dur = readSpellCooldown(sp.id)
        if rem > 0 or known or hasProf then
            local key = "s:" .. sp.id
            local cached = c.cdCache[key]
            local readyAt = 0
            local effDur = (dur > 0 and dur <= MAX_CD_SEC) and dur or sp.dur
            if rem > 0 then
                readyAt = nowTs + rem
                c.cdCache[key] = { k = "s", id = sp.id, n = sp.n, prof = sp.prof, readyAt = readyAt, dur = effDur }
            elseif cached then
                readyAt = sanitizeReadyAt(cached.readyAt, effDur, nowTs)
            end
            byKey[key] = {
                k = "s", id = sp.id, n = sp.n, prof = sp.prof,
                known = known and 1 or 0, readyAt = readyAt, dur = effDur,
            }
        end
    end
    -- 2. Check tracked CD items (Salt Shaker, Snowmaster, etc.)
    for _, it in ipairs(TRACKED_CD_ITEMS) do
        local owned = hasItemAnywhere(it.id)
        local hasProf = profs[it.prof] and profs[it.prof].r >= 250
        local rem, dur = readItemCooldown(it.id)
        if rem > 0 or owned or hasProf then
            local key = "i:" .. it.id
            local cached = c.cdCache[key]
            local readyAt = 0
            local effDur = (dur > 0 and dur <= MAX_CD_SEC) and dur or it.dur
            if rem > 0 then
                readyAt = nowTs + rem
                c.cdCache[key] = { k = "i", id = it.id, n = it.n, prof = it.prof, readyAt = readyAt, dur = effDur }
            elseif cached then
                readyAt = sanitizeReadyAt(cached.readyAt, effDur, nowTs)
            end
            byKey[key] = {
                k = "i", id = it.id, n = it.n, prof = it.prof,
                known = owned and 1 or 0, readyAt = readyAt, dur = effDur,
            }
        end
    end
    -- 3. Merge any extra custom Infinite CD recipes captured from trade skill window
    for key, entry in pairs(c.cdCache or {}) do
        if not byKey[key] and type(entry) == "table" and snum(entry.readyAt) > nowTs - 86400 then
            local rawReady = snum(entry.readyAt)
            local readyAt = rawReady > nowTs and sanitizeReadyAt(rawReady, entry.dur, nowTs) or rawReady
            local edur = snum(entry.dur)
            if edur > MAX_CD_SEC then edur = readyAt > nowTs and (readyAt - nowTs) or 86400 end
            byKey[key] = {
                k = entry.k or "s", id = snum(entry.id), n = sstr(entry.n),
                prof = sstr(entry.prof), known = 1, readyAt = readyAt, dur = edur,
            }
        end
    end

    local out = {}
    for _, v in pairs(byKey) do out[#out + 1] = v end
    table.sort(out, function(a, b) return (a.id or 0) < (b.id or 0) end)
    return out
end

-- ---------- Equipped Gear (Slots 1..19) ----------
local INV_SLOT_KEYS = {
    [1] = "head", [2] = "neck", [3] = "shoulder", [4] = "shirt", [5] = "chest",
    [6] = "waist", [7] = "legs", [8] = "feet", [9] = "wrist", [10] = "hands",
    [11] = "finger1", [12] = "finger2", [13] = "trinket1", [14] = "trinket2",
    [15] = "back", [16] = "main", [17] = "off", [18] = "ranged", [19] = "tabard",
}

local function readEquippedGear()
    local gear = {}
    for slotId, sk in pairs(INV_SLOT_KEYS) do
        local iid = GetInventoryItemID and snum(GetInventoryItemID("player", slotId)) or 0
        local link = GetInventoryItemLink and sstr(GetInventoryItemLink("player", slotId)) or ""
        if iid == 0 and link ~= "" then
            iid = tonumber(link:match("item:(%d+)")) or 0
        end
        if iid > 0 then
            local enchId = tonumber(link:match("item:%d+:(%d+)")) or 0
            local curD, maxD = 0, 0
            if GetInventoryItemDurability then
                local ok, a, b = pcall(GetInventoryItemDurability, slotId)
                if ok then curD, maxD = snum(a), snum(b) end
            end
            gear[sk] = { id = iid, e = enchId, d = maxD > 0 and { curD, maxD } or nil }
        end
    end
    return gear
end

-- ---------- Talents (WoW Infinite 1.60.1 C_Traits + Classic Fallback) ----------
local TRAIT_BASE = { 1020, 5020, 9080 }
local function fixCoord(v) return v > 20000 and (v / 10) or v end

local function readTalents()
    local out = {}
    -- 1. Infinite 1.60.1 C_Traits API
    if C_ClassTalents and C_ClassTalents.GetActiveConfigID and C_Traits and C_Traits.GetConfigInfo then
        local ok, cfg = pcall(C_ClassTalents.GetActiveConfigID)
        if ok and cfg then
            local ok2, info = pcall(C_Traits.GetConfigInfo, cfg)
            if ok2 and type(info) == "table" and type(info.treeIDs) == "table" then
                local byCell = {}
                for _, treeID in ipairs(info.treeIDs) do
                    local okN, nodes = pcall(C_Traits.GetTreeNodes, treeID)
                    for _, nid in ipairs((okN and type(nodes) == "table") and nodes or {}) do
                        local okI, ni = pcall(C_Traits.GetNodeInfo, cfg, nid)
                        if okI and type(ni) == "table" and snum(ni.ID) ~= 0 and snum(ni.maxRanks) > 0 then
                            local rk = snum(ni.activeRank)
                            if rk == 0 then rk = snum(ni.ranksPurchased) end
                            if rk > 0 then
                                local x, y = fixCoord(snum(ni.posX)), fixCoord(snum(ni.posY))
                                local ti = x < 4000 and 1 or (x < 8500 and 2 or 3)
                                local col = math.floor((x - TRAIT_BASE[ti]) / 600 + 0.5) + 1
                                local row = math.floor((y - 2130) / 600 + 0.5) + 1
                                local spid = 0
                                local eid = (type(ni.activeEntry) == "table" and ni.activeEntry.entryID)
                                    or (type(ni.entryIDs) == "table" and ni.entryIDs[1])
                                if eid and C_Traits.GetEntryInfo and C_Traits.GetDefinitionInfo then
                                    local okE, ei = pcall(C_Traits.GetEntryInfo, cfg, eid)
                                    if okE and type(ei) == "table" and ei.definitionID then
                                        local okD, di = pcall(C_Traits.GetDefinitionInfo, ei.definitionID)
                                        if okD and type(di) == "table" then spid = snum(di.spellID) end
                                    end
                                end
                                local key = ti .. ":" .. row .. ":" .. col
                                if not byCell[key] or rk > byCell[key][4] then
                                    byCell[key] = { ti, row, col, rk, spid }
                                end
                            end
                        end
                    end
                end
                for _, e in pairs(byCell) do out[#out + 1] = e end
                if #out > 0 then return out end
            end
        end
    end
    -- 2. Legacy Classic fallback
    if GetNumTalentTabs and GetNumTalents and GetTalentInfo then
        local okT, nTabs = pcall(GetNumTalentTabs)
        for ti = 1, (okT and snum(nTabs) or 0) do
            local okN, nTal = pcall(GetNumTalents, ti)
            for ni = 1, (okN and snum(nTal) or 0) do
                local okI, _, _, row, col, rk = pcall(GetTalentInfo, ti, ni)
                if okI and snum(rk) > 0 then
                    out[#out + 1] = { ti, snum(row), snum(col), snum(rk), 0 }
                end
            end
        end
    end
    return out
end

-- ---------- Combat Stats ----------
local function readCombatStats()
    local st = {}
    if UnitHealthMax then st.hp = snum(UnitHealthMax("player")) end
    if UnitPowerMax then
        st.mp = snum(UnitPowerMax("player"))
        st.pt = UnitPowerType and snum(UnitPowerType("player")) or 0
    end
    if UnitStat then
        local _, str = pcall(UnitStat, "player", 1)
        local _, agi = pcall(UnitStat, "player", 2)
        local _, sta = pcall(UnitStat, "player", 3)
        local _, int = pcall(UnitStat, "player", 4)
        local _, spi = pcall(UnitStat, "player", 5)
        st.str, st.agi, st.sta, st.int, st.spi = snum(str), snum(agi), snum(sta), snum(int), snum(spi)
    end
    if UnitArmor then
        local ok, _, eff = pcall(UnitArmor, "player")
        if ok then st.armor = snum(eff) end
    end
    if UnitAttackPower then
        local ok, b, p, n = pcall(UnitAttackPower, "player")
        if ok then st.ap = snum(b) + snum(p) + snum(n) end
    end
    if UnitRangedAttackPower then
        local ok, b, p, n = pcall(UnitRangedAttackPower, "player")
        if ok then st.rap = snum(b) + snum(p) + snum(n) end
    end
    if GetCritChance then
        local ok, v = pcall(GetCritChance)
        if ok then st.crit = math.floor(snum(v) * 100 + 0.5) / 100 end
    end
    if GetRangedCritChance then
        local ok, v = pcall(GetRangedCritChance)
        if ok then st.rcrit = math.floor(snum(v) * 100 + 0.5) / 100 end
    end
    if GetSpellCritChance then
        local best = 0
        for sc = 2, 7 do
            local ok, v = pcall(GetSpellCritChance, sc)
            if ok and snum(v) > best then best = snum(v) end
        end
        st.scrit = math.floor(best * 100 + 0.5) / 100
    end
    if GetSpellBonusDamage then
        local best = 0
        for sc = 2, 7 do
            local ok, v = pcall(GetSpellBonusDamage, sc)
            if ok and snum(v) > best then best = snum(v) end
        end
        st.sp = snum(best)
    end
    if GetSpellBonusHealing then
        local ok, v = pcall(GetSpellBonusHealing)
        if ok then st.heal = snum(v) end
    end
    if GetDodgeChance then local ok, v = pcall(GetDodgeChance); if ok then st.dodge = math.floor(snum(v) * 100 + 0.5) / 100 end end
    if GetParryChance then local ok, v = pcall(GetParryChance); if ok then st.parry = math.floor(snum(v) * 100 + 0.5) / 100 end end
    if GetBlockChance then local ok, v = pcall(GetBlockChance); if ok then st.block = math.floor(snum(v) * 100 + 0.5) / 100 end end
    if UnitResistance then
        local res = {}
        for _, idx in ipairs({ 2, 3, 4, 5, 6 }) do -- Fire, Nature, Frost, Shadow, Arcane
            local ok, _, tot = pcall(UnitResistance, "player", idx)
            res[#res + 1] = ok and snum(tot) or 0
        end
        st.res = res
    end
    return st
end

-- ---------- Reputations, Currencies & Raid Lockouts ----------
local function readReputations()
    local reps = {}
    if C_Reputation and C_Reputation.GetNumFactions and C_Reputation.GetFactionDataByIndex then
        local ok, n = pcall(C_Reputation.GetNumFactions)
        for i = 1, (ok and snum(n) or 0) do
            local ok2, d = pcall(C_Reputation.GetFactionDataByIndex, i)
            if ok2 and type(d) == "table" and not d.isHeader and snum(d.factionID) > 0 then
                reps[#reps + 1] = {
                    snum(d.factionID), sstr(d.name), snum(d.reaction),
                    snum(d.currentStanding) - snum(d.currentReactionThreshold),
                    snum(d.nextReactionThreshold) - snum(d.currentReactionThreshold),
                }
            end
        end
        return reps
    end
    if GetNumFactions and GetFactionInfo then
        local ok, n = pcall(GetNumFactions)
        for i = 1, (ok and snum(n) or 0) do
            local ok2, name, _, standing, barMin, barMax, barVal, _, _, isHeader, _, _, _, _, fid = pcall(GetFactionInfo, i)
            if ok2 and not isHeader and snum(fid) > 0 then
                reps[#reps + 1] = {
                    snum(fid), sstr(name), snum(standing),
                    snum(barVal) - snum(barMin), snum(barMax) - snum(barMin),
                }
            end
        end
    end
    return reps
end

local function readCurrencies()
    local out = {}
    if C_CurrencyInfo and C_CurrencyInfo.GetCurrencyListSize and C_CurrencyInfo.GetCurrencyListInfo then
        local ok, n = pcall(C_CurrencyInfo.GetCurrencyListSize)
        for i = 1, (ok and snum(n) or 0) do
            local ok2, info = pcall(C_CurrencyInfo.GetCurrencyListInfo, i)
            if ok2 and type(info) == "table" and not info.isHeader and snum(info.quantity) > 0 then
                local cid = 0
                if C_CurrencyInfo.GetCurrencyListLink then
                    local okL, link = pcall(C_CurrencyInfo.GetCurrencyListLink, i)
                    if okL and type(link) == "string" then cid = tonumber(link:match("currency:(%d+)")) or 0 end
                end
                out[#out + 1] = { cid, sstr(info.name), snum(info.quantity) }
            end
        end
    end
    return out
end

local function readLockouts()
    local out = {}
    if not (GetNumSavedInstances and GetSavedInstanceInfo) then return out end
    local ok, n = pcall(GetNumSavedInstances)
    local nowTs = nowEpoch()
    for i = 1, (ok and snum(n) or 0) do
        local ok2, name, id, reset, diff, locked, ext, _, isRaid, maxP, diffName, numEnc, encProg = pcall(GetSavedInstanceInfo, i)
        if ok2 and (locked or ext) and snum(reset) > 0 then
            out[#out + 1] = {
                n = sstr(name), id = snum(id), resetAt = nowTs + snum(reset),
                raid = isRaid and 1 or 0, maxP = snum(maxP),
                killed = snum(encProg), total = snum(numEnc), diff = sstr(diffName),
            }
        end
    end
    return out
end

-- ---------- Master Export Builder ----------
local function buildExportPayload()
    local c = ensureDB()
    local _, clsToken = UnitClass("player")
    local _, raceToken = UnitRace("player")
    local faction = UnitFactionGroup and sstr(UnitFactionGroup("player")) or ""
    local guildName = GetGuildInfo and sstr(GetGuildInfo("player")) or ""
    local bagItems, bagSlots, bagFree = scanPlayerBags()
    local profs = readProfessions()
    local cds = buildCooldowns(profs)
    local learnedByProf = {}
    for pk, rec in pairs(c.recipes or {}) do
        if type(rec) == "table" and type(rec.list) == "table" and #rec.list > 0 then
            learnedByProf[pk] = rec.list
        end
    end

    local payload = {
        v = 1,
        ver = VERSION,
        at = nowEpoch(),
        name = sstr(UnitName("player")),
        realm = GetRealmName and sstr(GetRealmName()) or "",
        fac = faction,
        cls = sstr(clsToken),
        race = sstr(raceToken),
        sex = UnitSex and snum(UnitSex("player")) or 2, -- 2=Male, 3=Female
        lvl = UnitLevel and snum(UnitLevel("player")) or 1,
        xp = UnitXP and snum(UnitXP("player")) or 0,
        xpMax = UnitXPMax and snum(UnitXPMax("player")) or 0,
        rested = GetXPExhaustion and snum(GetXPExhaustion()) or 0,
        zone = GetRealZoneText and sstr(GetRealZoneText()) or "",
        guild = guildName,
        gold = GetMoney and snum(GetMoney()) or 0,
        played = c.played and snum(c.played.total) or 0,
        gear = readEquippedGear(),
        stats = readCombatStats(),
        talents = readTalents(),
        bags = { items = bagItems, slots = bagSlots, free = bagFree },
        bank = c.bank,
        mail = c.mail,
        auctions = c.auctions,
        profs = profs,
        recipes = learnedByProf,
        cds = cds,
        reps = readReputations(),
        currencies = readCurrencies(),
        lockouts = readLockouts(),
    }
    local json = jsonEncode(payload)
    local b64 = base64url(json)
    local body = "GVCHAR1." .. b64
    local code = body .. "." .. djb24(body)
    return code, payload
end

-- ---------- Export Window UI ----------
local exportFrame = nil

local function formatGoldText(copper)
    local g = math.floor(copper / 10000)
    local s = math.floor((copper % 10000) / 100)
    local cp = copper % 100
    return string.format("|cffffd700%d金|r |cffc0c0c0%d银|r |cffeda55f%d铜|r", g, s, cp)
end

local function createExportFrame()
    if exportFrame then return exportFrame end
    local f = CreateFrame("Frame", "GoldveinSyncFrame", UIParent, "BackdropTemplate")
    f:SetSize(560, 420)
    f:SetPoint("CENTER")
    f:SetFrameStrata("DIALOG")
    f:SetMovable(true)
    f:EnableMouse(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", f.StartMoving)
    f:SetScript("OnDragStop", f.StopMovingOrSizing)
    f:SetBackdrop({
        bgFile = "Interface\\Tooltips\\UI-Tooltip-Background",
        edgeFile = "Interface\\Tooltips\\UI-Tooltip-Border",
        tile = true, tileSize = 16, edgeSize = 14,
        insets = { left = 4, right = 4, top = 4, bottom = 4 },
    })
    f:SetBackdropColor(0.06, 0.08, 0.11, 0.96)
    f:SetBackdropBorderColor(0.82, 0.65, 0.36, 0.95)
    tinsert(UISpecialFrames, "GoldveinSyncFrame")

    local title = f:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
    title:SetPoint("TOPLEFT", 16, -14)
    title:SetText("|cffffcc66金脉 · 角色全量数据导出|r  |cff8ea0b8v" .. VERSION .. "|r")

    local close = CreateFrame("Button", nil, f, "UIPanelCloseButton")
    close:SetPoint("TOPRIGHT", -6, -6)

    local info = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    info:SetPoint("TOPLEFT", 16, -42)
    info:SetPoint("TOPRIGHT", -16, -42)
    info:SetJustifyH("LEFT")
    info:SetSpacing(3)
    f.infoText = info

    local scroll = CreateFrame("ScrollFrame", "GoldveinSyncScroll", f, "UIPanelScrollFrameTemplate")
    scroll:SetPoint("TOPLEFT", 16, -112)
    scroll:SetPoint("BOTTOMRIGHT", -34, 48)

    local eb = CreateFrame("EditBox", "GoldveinSyncEditBox", scroll)
    eb:SetMultiLine(true)
    eb:SetFontObject(ChatFontNormal)
    eb:SetWidth(500)
    eb:SetAutoFocus(false)
    eb:SetScript("OnEscapePressed", function() f:Hide() end)
    scroll:SetScrollChild(eb)
    f.editBox = eb

    local hint = f:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
    hint:SetPoint("BOTTOMLEFT", 16, 18)
    hint:SetText("按 Ctrl+C 复制字符串，粘贴到金脉网页「我的角色」即可分析赚金与装备提升")

    local btnRefresh = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    btnRefresh:SetSize(96, 24)
    btnRefresh:SetPoint("BOTTOMRIGHT", -16, 14)
    btnRefresh:SetText("刷新并全选")
    btnRefresh:SetScript("OnClick", function() f:ShowExport() end)

    local btnKeys = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    btnKeys:SetSize(118, 24)
    btnKeys:SetPoint("RIGHT", btnRefresh, "LEFT", -8, 0)
    btnKeys:SetText("导入键位 (/gvk)")
    btnKeys:SetScript("OnClick", function()
        f:Hide()
        if GoldveinSync_OpenKeyImporter then GoldveinSync_OpenKeyImporter() end
    end)

    function f:ShowExport()
        local code, p = buildExportPayload()
        local nowTs = nowEpoch()
        local readyCds = 0
        for _, cd in ipairs(p.cds or {}) do
            if snum(cd.readyAt) <= nowTs then readyCds = readyCds + 1 end
        end
        local recProfs = 0
        for _ in pairs(p.recipes or {}) do recProfs = recProfs + 1 end
        local gearCnt = 0
        for _ in pairs(p.gear or {}) do gearCnt = gearCnt + 1 end
        local summary = string.format(
            "角色：|cffffffff%s|r (%s · %d级)    现金：%s\n" ..
            "装备：%d 件  |  背包：%d 种物品 (%d/%d格)  |  银行：%s  |  邮箱：%s  |  拍卖行：%s\n" ..
            "冷却追踪：%d 项 (|cff52d9af%d 项已就绪|r)  |  已缓存专业配方：%d 个专业  |  字符串：%d 字节",
            p.name, p.realm, p.lvl, formatGoldText(p.gold),
            gearCnt, #(p.bags.items or {}), (p.bags.slots or 0) - (p.bags.free or 0), p.bags.slots or 0,
            p.bank.at > 0 and (#(p.bank.items or {}) .. "种") or "|cffaaaaaa未打开缓存|r",
            p.mail.at > 0 and (#(p.mail.items or {}) .. "种") or "|cffaaaaaa未打开缓存|r",
            p.auctions.at > 0 and (#(p.auctions.items or {}) .. "单") or "|cffaaaaaa未打开缓存|r",
            #(p.cds or {}), readyCds, recProfs, #code
        )
        self.infoText:SetText(summary)
        self.editBox:SetText(code)
        self:Show()
        self.editBox:SetFocus()
        self.editBox:HighlightText()
    end

    exportFrame = f
    return f
end

local function openExport()
    local f = createExportFrame()
    f:ShowExport()
end

-- Addon Compartment click hook (minimap drawer in 1.60.1)
function GoldveinSync_OnCompartmentClick()
    openExport()
end

-- ---------- Event Listener (Passive Auto-Caching for Bank, Mail, AH, TradeSkills) ----------
local evFrame = CreateFrame("Frame")
local function tryReg(ev)
    pcall(evFrame.RegisterEvent, evFrame, ev)
end
for _, ev in ipairs({
    "PLAYER_LOGIN", "BANKFRAME_OPENED", "PLAYERBANKSLOTS_CHANGED",
    "MAIL_SHOW", "MAIL_INBOX_UPDATE",
    "AUCTION_HOUSE_SHOW", "OWNED_AUCTIONS_UPDATED", "AUCTION_OWNED_LIST_UPDATE",
    "TRADE_SKILL_SHOW", "TRADE_SKILL_DATA_SOURCE_CHANGED", "TRADE_SKILL_LIST_UPDATE",
    "TIME_PLAYED_MSG",
}) do
    tryReg(ev)
end

evFrame:SetScript("OnEvent", function(_, ev, arg1, arg2)
    if ev == "PLAYER_LOGIN" then
        ensureDB()
        say("已加载 v" .. VERSION .. "。输入 |cffffd700/gv|r 导出角色数据，输入 |cffffd700/gvk|r 一键导入金脉动作条与快捷按键。")
    elseif ev == "BANKFRAME_OPENED" or ev == "PLAYERBANKSLOTS_CHANGED" then
        pcall(cacheBank)
    elseif ev == "MAIL_SHOW" or ev == "MAIL_INBOX_UPDATE" then
        pcall(cacheMail)
    elseif ev == "AUCTION_HOUSE_SHOW" or ev == "OWNED_AUCTIONS_UPDATED" or ev == "AUCTION_OWNED_LIST_UPDATE" then
        pcall(cacheAuctions)
    elseif ev == "TRADE_SKILL_SHOW" or ev == "TRADE_SKILL_DATA_SOURCE_CHANGED" or ev == "TRADE_SKILL_LIST_UPDATE" then
        if C_Timer and C_Timer.After then
            C_Timer.After(0.25, function() pcall(cacheTradeSkillWindow) end)
        else
            pcall(cacheTradeSkillWindow)
        end
    elseif ev == "TIME_PLAYED_MSG" then
        local c = ensureDB()
        c.played = { total = snum(arg1), level = snum(arg2), at = nowEpoch() }
    end
end)

-- ---------- GVKEY1 Keybind & Action Bar Importer (v1.1.0) ----------
local B64_REV = {}
for i = 1, #B64 do
    B64_REV[B64:byte(i)] = i - 1
end
B64_REV[string.byte("+")] = 62
B64_REV[string.byte("/")] = 63

local function base64urlDecode(s)
    local out = {}
    local vals = {}
    for i = 1, #s do
        local v = B64_REV[s:byte(i)]
        if v then vals[#vals + 1] = v end
    end
    local n = #vals
    local i = 1
    while i <= n do
        local a = vals[i] or 0
        local b = vals[i + 1]
        local c = vals[i + 2]
        local d = vals[i + 3]
        if not b then break end
        local num = a * 262144 + b * 4096 + (c or 0) * 64 + (d or 0)
        local b1 = math.floor(num / 65536) % 256
        local b2 = math.floor(num / 256) % 256
        local b3 = num % 256
        if not c then
            out[#out + 1] = string.char(b1)
        elseif not d then
            out[#out + 1] = string.char(b1, b2)
        else
            out[#out + 1] = string.char(b1, b2, b3)
        end
        i = i + 4
    end
    return table.concat(out)
end

local function utf8FromCodepoint(cp)
    if cp < 128 then
        return string.char(cp)
    elseif cp < 2048 then
        return string.char(192 + math.floor(cp / 64), 128 + (cp % 64))
    else
        return string.char(224 + math.floor(cp / 4096), 128 + (math.floor(cp / 64) % 64), 128 + (cp % 64))
    end
end

local function jsonDecode(str)
    local pos = 1
    local len = #str
    local function skipWS()
        while pos <= len do
            local b = str:byte(pos)
            if b == 32 or b == 9 or b == 10 or b == 13 then pos = pos + 1 else break end
        end
    end
    local parseVal
    local function parseStr()
        pos = pos + 1 -- skip "
        local parts = {}
        while pos <= len do
            local ch = str:sub(pos, pos)
            if ch == '"' then
                pos = pos + 1
                return table.concat(parts)
            elseif ch == "\\" then
                pos = pos + 1
                local e = str:sub(pos, pos)
                pos = pos + 1
                if e == '"' or e == "\\" or e == "/" then parts[#parts + 1] = e
                elseif e == "n" then parts[#parts + 1] = "\n"
                elseif e == "r" then parts[#parts + 1] = "\r"
                elseif e == "t" then parts[#parts + 1] = "\t"
                elseif e == "b" then parts[#parts + 1] = "\b"
                elseif e == "f" then parts[#parts + 1] = "\f"
                elseif e == "u" then
                    local hex = str:sub(pos, pos + 3)
                    pos = pos + 4
                    local cp = tonumber(hex, 16)
                    if cp then parts[#parts + 1] = utf8FromCodepoint(cp) end
                end
            else
                local nextEsc = str:find('[\\"]', pos)
                if not nextEsc then error("未闭合的 JSON 字符串") end
                parts[#parts + 1] = str:sub(pos, nextEsc - 1)
                pos = nextEsc
            end
        end
        error("未闭合的 JSON 字符串")
    end
    local function parseNum()
        local s, e = str:find("%-?%d+%.?%d*", pos)
        if s ~= pos then error("无效数字 @" .. pos) end
        local numStr = str:sub(s, e)
        pos = e + 1
        local es, ee = str:find("[eE][%+%-]?%d+", pos)
        if es == pos then
            numStr = numStr .. str:sub(es, ee)
            pos = ee + 1
        end
        return tonumber(numStr)
    end
    local function parseArr()
        pos = pos + 1
        local arr = {}
        skipWS()
        if str:sub(pos, pos) == "]" then pos = pos + 1; return arr end
        while pos <= len do
            arr[#arr + 1] = parseVal()
            skipWS()
            local c = str:sub(pos, pos)
            if c == "]" then pos = pos + 1; return arr
            elseif c == "," then pos = pos + 1
            else error("数组格式错误 @" .. pos) end
        end
        error("未闭合数组")
    end
    local function parseObj()
        pos = pos + 1
        local obj = {}
        skipWS()
        if str:sub(pos, pos) == "}" then pos = pos + 1; return obj end
        while pos <= len do
            skipWS()
            if str:sub(pos, pos) ~= '"' then error("对象键必须为字符串 @" .. pos) end
            local k = parseStr()
            skipWS()
            if str:sub(pos, pos) ~= ":" then error("缺少冒号 @" .. pos) end
            pos = pos + 1
            obj[k] = parseVal()
            skipWS()
            local c = str:sub(pos, pos)
            if c == "}" then pos = pos + 1; return obj
            elseif c == "," then pos = pos + 1
            else error("对象格式错误 @" .. pos) end
        end
        error("未闭合对象")
    end
    parseVal = function()
        skipWS()
        local c = str:sub(pos, pos)
        if c == '"' then return parseStr()
        elseif c == "[" then return parseArr()
        elseif c == "{" then return parseObj()
        elseif c == "t" and str:sub(pos, pos + 3) == "true" then pos = pos + 4; return true
        elseif c == "f" and str:sub(pos, pos + 4) == "false" then pos = pos + 5; return false
        elseif c == "n" and str:sub(pos, pos + 3) == "null" then pos = pos + 4; return nil
        else return parseNum() end
    end
    return parseVal()
end

local function decodeGVKEY1(raw)
    local s = tostring(raw or ""):gsub("^%s+", ""):gsub("%s+$", "")
    local p1, p2, p3 = s:match("^(GVKEY1)%.([A-Za-z0-9_%-%+/=]+)%.([0-9a-fA-F]+)$")
    if not p1 then return nil, "格式无效：需粘贴完整的 GVKEY1... 字符串" end
    local body = p1 .. "." .. p2
    if djb24(body) ~= p3:lower() then
        return nil, "校验失败：导入串不完整或被截断，请重新复制"
    end
    local ok, data = pcall(jsonDecode, base64urlDecode(p2))
    if not ok or type(data) ~= "table" or tonumber(data.v) ~= 1 then
        return nil, "解析失败：导入串内容已损坏"
    end
    return data, nil
end

local BAR_CMD_PREFIX = { [1] = "ACTIONBUTTON", [2] = "MULTIACTIONBAR1BUTTON", [3] = "MULTIACTIONBAR2BUTTON" }
local BAR_SLOT_BASE  = { [1] = 0, [2] = 60, [3] = 48 }

local function resolveRealActionSlot(bar, slot)
    if bar == 1 then
        local btn = _G["ActionButton" .. slot]
        if btn then
            if type(btn.CalculateAction) == "function" then
                local ok, a = pcall(btn.CalculateAction, btn)
                if ok and type(a) == "number" and a > 0 then return a end
            end
            if type(btn.action) == "number" and btn.action > 0 then
                return btn.action
            end
        end
        return slot
    end
    local base = BAR_SLOT_BASE[bar]
    return base and (base + slot) or slot
end

local function buildSpellBookNameMap()
    local map = {} -- [spellName] = { idx = slotIdx, bank = ... } (highest rank wins since spellbook is ordered ascending)
    if C_SpellBook and C_SpellBook.GetNumSpellBookSkillLines and C_SpellBook.GetSpellBookSkillLineInfo and C_SpellBook.GetSpellBookItemName then
        local bank = (Enum and Enum.SpellBookSpellBank and Enum.SpellBookSpellBank.Player) or 0
        local okN, numLines = pcall(C_SpellBook.GetNumSpellBookSkillLines)
        for line = 1, (okN and snum(numLines) or 0) do
            local okL, info = pcall(C_SpellBook.GetSpellBookSkillLineInfo, line)
            if okL and type(info) == "table" then
                local off = snum(info.itemIndexOffset)
                local cnt = snum(info.numSpellBookItems)
                for idx = off + 1, off + cnt do
                    local okI, nm = pcall(C_SpellBook.GetSpellBookItemName, idx, bank)
                    if okI and type(nm) == "string" and nm ~= "" then
                        local isPassive = false
                        if C_SpellBook.IsSpellBookItemPassive then
                            local okP, p = pcall(C_SpellBook.IsSpellBookItemPassive, idx, bank)
                            if okP and p then isPassive = true end
                        end
                        if not isPassive then
                            map[nm] = { idx = idx, bank = bank, modern = true }
                        end
                    end
                end
            end
        end
    elseif GetNumSpellTabs and GetSpellTabInfo and GetSpellBookItemName then
        local okT, nTabs = pcall(GetNumSpellTabs)
        for t = 1, (okT and snum(nTabs) or 0) do
            local okI, _, _, off, cnt = pcall(GetSpellTabInfo, t)
            if okI then
                for idx = snum(off) + 1, snum(off) + snum(cnt) do
                    local okN, nm = pcall(GetSpellBookItemName, idx, "spell")
                    if okN and type(nm) == "string" and nm ~= "" then
                        local passive = IsPassiveSpell and IsPassiveSpell(idx, "spell")
                        if not passive then
                            map[nm] = { idx = idx, modern = false }
                        end
                    end
                end
            end
        end
    end
    return map
end

local function pickupBestSpell(spellID, spellName, bookMap)
    if ClearCursor then pcall(ClearCursor) end
    -- 1. Prefer highest learned rank in player's SpellBook by exact spell name
    if spellName and spellName ~= "" and bookMap and bookMap[spellName] then
        local entry = bookMap[spellName]
        if entry.modern and C_SpellBook and C_SpellBook.PickupSpellBookItem then
            pcall(C_SpellBook.PickupSpellBookItem, entry.idx, entry.bank)
            if GetCursorInfo and GetCursorInfo() then return true end
        elseif PickupSpellBookItem then
            pcall(PickupSpellBookItem, entry.idx, "spell")
            if GetCursorInfo and GetCursorInfo() then return true end
        end
    end
    -- 2. Fallback to PickupSpell by spellID (works for known rank / exact ID)
    if spellID and spellID > 0 then
        if C_Spell and C_Spell.PickupSpell then
            pcall(C_Spell.PickupSpell, spellID)
            if GetCursorInfo and GetCursorInfo() then return true end
        elseif PickupSpell then
            pcall(PickupSpell, spellID)
            if GetCursorInfo and GetCursorInfo() then return true end
        end
    end
    -- 3. Fallback to PickupSpell by spellName string (retail/1.60.1 convenience)
    if spellName and spellName ~= "" then
        if C_Spell and C_Spell.PickupSpell then
            pcall(C_Spell.PickupSpell, spellName)
            if GetCursorInfo and GetCursorInfo() then return true end
        elseif PickupSpell then
            pcall(PickupSpell, spellName)
            if GetCursorInfo and GetCursorInfo() then return true end
        end
    end
    return false
end

local function createOrUpdateCharMacro(name, body)
    if not (CreateMacro and GetMacroIndexByName) then return nil end
    local idx = GetMacroIndexByName(name)
    if idx and idx > 0 and EditMacro then
        local ok = pcall(EditMacro, idx, name, "INV_Misc_QuestionMark", body)
        if ok then return idx end
    else
        local ok, newIdx = pcall(CreateMacro, name, "INV_Misc_QuestionMark", body, true)
        if ok and type(newIdx) == "number" and newIdx > 0 then return newIdx end
        -- Fallback to lookup by name
        local after = GetMacroIndexByName(name)
        if after and after > 0 then return after end
    end
    return nil
end

local function backupCurrentBindings(incomingBindings)
    local c = ensureDB()
    local bak = {
        at = nowEpoch(),
        set = GetCurrentBindingSet and snum(GetCurrentBindingSet(), 2) or 2,
        cmdKeys = {},  -- [cmd] = { key1, key2 }
        keyCmds = {},  -- [key] = oldCmd
    }
    for b = 1, 3 do
        local pref = BAR_CMD_PREFIX[b]
        for s = 1, 12 do
            local cmd = pref .. s
            local k1, k2 = GetBindingKey(cmd)
            if k1 or k2 then
                bak.cmdKeys[cmd] = { k1, k2 }
            end
        end
    end
    for _, pair in ipairs(incomingBindings or {}) do
        local key = pair[2]
        if type(key) == "string" and key ~= "" and GetBindingAction then
            local oldCmd = GetBindingAction(key)
            if type(oldCmd) == "string" and oldCmd ~= "" then
                bak.keyCmds[key] = oldCmd
            end
        end
    end
    c.keyBackup = bak
end

local function restoreLastBackup()
    if InCombatLockdown and InCombatLockdown() then
        say("|cffff6666战斗中无法还原按键，请脱战后输入 /gvk undo。|r")
        return false
    end
    local c = ensureDB()
    local bak = c.keyBackup
    if type(bak) ~= "table" then
        say("没有找到该角色的上次键位备份。")
        return false
    end
    -- Clear current bar 1..3 bindings
    for b = 1, 3 do
        local pref = BAR_CMD_PREFIX[b]
        for s = 1, 12 do
            local cmd = pref .. s
            local k1, k2 = GetBindingKey(cmd)
            if k1 then SetBinding(k1) end
            if k2 then SetBinding(k2) end
        end
    end
    -- Restore overwritten keys
    for key, oldCmd in pairs(bak.keyCmds or {}) do
        if type(key) == "string" and key ~= "" and type(oldCmd) == "string" and oldCmd ~= "" then
            SetBinding(key, oldCmd)
        end
    end
    -- Restore bar command keys
    for cmd, keys in pairs(bak.cmdKeys or {}) do
        if type(keys) == "table" then
            for _, k in ipairs(keys) do
                if type(k) == "string" and k ~= "" then
                    SetBinding(k, cmd)
                end
            end
        end
    end
    if SaveBindings then
        pcall(SaveBindings, bak.set == 1 and 1 or 2)
    end
    say("|cff52d9af已还原导入前的快捷按键设置！|r")
    return true
end

local function applyGVKEY1(data, opts)
    if InCombatLockdown and InCombatLockdown() then
        return false, "战斗中无法修改键位或动作条，请脱战后再导入！"
    end
    opts = opts or {}
    local doKeys   = opts.keys ~= false
    local doBars   = opts.bars ~= false
    local doMacros = opts.macros == true
    local saveSet  = opts.accountWide and 1 or 2

    local boundCnt, placedCnt, macroCnt = 0, 0, 0
    local skipped = {}

    if doKeys and type(data.b) == "table" and SetBinding then
        backupCurrentBindings(data.b)
        -- Clear existing keys bound to target commands first
        for _, pair in ipairs(data.b) do
            local cmd = pair[1]
            if type(cmd) == "string" and cmd ~= "" then
                local k1, k2 = GetBindingKey(cmd)
                if k1 then SetBinding(k1) end
                if k2 then SetBinding(k2) end
            end
        end
        for _, pair in ipairs(data.b) do
            local cmd, key = pair[1], pair[2]
            if type(cmd) == "string" and cmd ~= "" and type(key) == "string" and key ~= "" then
                local ok, res = pcall(SetBinding, key, cmd)
                if ok and res then boundCnt = boundCnt + 1 end
            end
        end
        if SaveBindings then
            pcall(SaveBindings, saveSet)
        end
    end

    if doBars and type(data.a) == "table" and PlaceAction then
        -- Ensure Bar 2 & Bar 3 are toggled on if Blizzard API is present
        if SetActionBarToggles then
            pcall(SetActionBarToggles, true, true, true, true)
        end
        local bookMap = buildSpellBookNameMap()
        local createdMacros = {} -- [1-based macroIdx] = realMacroIndex
        if doMacros and type(data.m) == "table" then
            for mi, mdef in ipairs(data.m) do
                if type(mdef) == "table" and type(mdef[1]) == "string" and type(mdef[2]) == "string" then
                    local realIdx = createOrUpdateCharMacro(mdef[1], mdef[2])
                    if realIdx then
                        createdMacros[mi] = realIdx
                        macroCnt = macroCnt + 1
                    end
                end
            end
        end

        for _, entry in ipairs(data.a) do
            if type(entry) == "table" then
                local bar = snum(entry[1], 1)
                local slot = snum(entry[2], 1)
                local spid = snum(entry[3], 0)
                local nm = sstr(entry[4])
                local midx = snum(entry[5], 0)
                local realSlot = resolveRealActionSlot(bar, slot)
                local placed = false

                if doMacros and midx > 0 and createdMacros[midx] and PickupMacro then
                    if ClearCursor then pcall(ClearCursor) end
                    pcall(PickupMacro, createdMacros[midx])
                    if GetCursorInfo and GetCursorInfo() then
                        pcall(PlaceAction, realSlot)
                        if ClearCursor then pcall(ClearCursor) end
                        placed = true
                        placedCnt = placedCnt + 1
                    end
                end
                if not placed and (spid > 0 or nm ~= "") then
                    if pickupBestSpell(spid, nm, bookMap) then
                        pcall(PlaceAction, realSlot)
                        if ClearCursor then pcall(ClearCursor) end
                        placed = true
                        placedCnt = placedCnt + 1
                    elseif nm ~= "" then
                        skipped[#skipped + 1] = nm
                    end
                end
            end
        end
    end

    local parts = {}
    if doKeys then parts[#parts + 1] = string.format("绑定 %d 个快捷键（%s）", boundCnt, saveSet == 1 and "账号通用" or "角色专属") end
    if doBars then parts[#parts + 1] = string.format("摆放 %d 个动作条格", placedCnt) end
    if doMacros and macroCnt > 0 then parts[#parts + 1] = string.format("创建/更新 %d 个实用宏", macroCnt) end
    local msg = string.format("|cff52d9af导入完成（%s）：|r%s。", sstr(data.n), table.concat(parts, "，"))
    say(msg)
    if #skipped > 0 then
        local preview = {}
        for i = 1, math.min(8, #skipped) do preview[#preview + 1] = skipped[i] end
        local tail = #skipped > 8 and (" 等 " .. #skipped .. " 个") or ""
        say("|cff9daec0未学或天赋未点已跳过：|r" .. table.concat(preview, "、") .. tail)
    end
    if doKeys then
        say("|cff9daec0提示：导入前已自动备份原键位，随时输入 |cffffd700/gvk undo|r 可一键还原。|r")
    end
    return true, msg
end

-- ---------- Keybind Importer Dialog UI (/gvk) ----------
local keyImportFrame = nil

local function makeCheck(parent, label, checked, x, y)
    local cb = CreateFrame("CheckButton", nil, parent, "UICheckButtonTemplate")
    cb:SetSize(24, 24)
    cb:SetPoint("TOPLEFT", x, y)
    cb:SetChecked(checked)
    local txt = cb:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    txt:SetPoint("LEFT", cb, "RIGHT", 4, 0)
    txt:SetText(label)
    cb.labelText = txt
    return cb
end

local function createKeyImportFrame()
    if keyImportFrame then return keyImportFrame end
    local f = CreateFrame("Frame", "GoldveinKeyImportFrame", UIParent, "BackdropTemplate")
    f:SetSize(560, 440)
    f:SetPoint("CENTER")
    f:SetFrameStrata("DIALOG")
    f:SetMovable(true)
    f:EnableMouse(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", f.StartMoving)
    f:SetScript("OnDragStop", f.StopMovingOrSizing)
    f:SetBackdrop({
        bgFile = "Interface\\Tooltips\\UI-Tooltip-Background",
        edgeFile = "Interface\\Tooltips\\UI-Tooltip-Border",
        tile = true, tileSize = 16, edgeSize = 14,
        insets = { left = 4, right = 4, top = 4, bottom = 4 },
    })
    f:SetBackdropColor(0.06, 0.08, 0.11, 0.96)
    f:SetBackdropBorderColor(0.82, 0.65, 0.36, 0.95)
    tinsert(UISpecialFrames, "GoldveinKeyImportFrame")

    local title = f:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
    title:SetPoint("TOPLEFT", 16, -14)
    title:SetText("|cffffcc66金脉 · 动作条与键位一键导入|r  |cff8ea0b8v" .. VERSION .. "|r")

    local close = CreateFrame("Button", nil, f, "UIPanelCloseButton")
    close:SetPoint("TOPRIGHT", -6, -6)

    local sub = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    sub:SetPoint("TOPLEFT", 16, -40)
    sub:SetPoint("TOPRIGHT", -16, -40)
    sub:SetJustifyH("LEFT")
    sub:SetText("从金脉网页「动作条与键位」复制 |cffffd700GVKEY1...|r 字符串并粘贴到下方（脱战使用，自动备份旧键位）")

    local scroll = CreateFrame("ScrollFrame", "GoldveinKeyImportScroll", f, "UIPanelScrollFrameTemplate")
    scroll:SetPoint("TOPLEFT", 16, -66)
    scroll:SetPoint("TOPRIGHT", -34, -66)
    scroll:SetHeight(165)

    local bgBox = CreateFrame("Frame", nil, f, "BackdropTemplate")
    bgBox:SetPoint("TOPLEFT", scroll, -5, 5)
    bgBox:SetPoint("BOTTOMRIGHT", scroll, 22, -5)
    bgBox:SetFrameLevel(f:GetFrameLevel())
    bgBox:SetBackdrop({
        bgFile = "Interface\\Tooltips\\UI-Tooltip-Background",
        edgeFile = "Interface\\Tooltips\\UI-Tooltip-Border",
        tile = true, tileSize = 16, edgeSize = 10,
        insets = { left = 2, right = 2, top = 2, bottom = 2 },
    })
    bgBox:SetBackdropColor(0.03, 0.04, 0.06, 0.95)
    bgBox:SetBackdropBorderColor(0.45, 0.35, 0.2, 0.85)

    local eb = CreateFrame("EditBox", "GoldveinKeyImportEditBox", scroll)
    eb:SetMultiLine(true)
    eb:SetFontObject(ChatFontNormal)
    eb:SetWidth(495)
    eb:SetAutoFocus(false)
    eb:SetScript("OnEscapePressed", function() f:Hide() end)
    scroll:SetScrollChild(eb)
    f.editBox = eb

    local status = f:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
    status:SetPoint("TOPLEFT", 16, -242)
    status:SetPoint("TOPRIGHT", -16, -242)
    status:SetJustifyH("LEFT")
    status:SetText("|cff9daec0等待粘贴 GVKEY1 导入串…|r")
    f.statusText = status

    local cbKeys   = makeCheck(f, "导入快捷按键（动作条 1–3 共 36 键，导入前自动备份）", true, 16, -268)
    local cbBars   = makeCheck(f, "自动摆放动作条技能（智能匹配最高已学等级，未学自动跳过）", true, 16, -296)
    local cbMacros = makeCheck(f, "自动创建并摆放该专精配套实用宏（写入角色专用宏）", true, 16, -324)
    local cbAcct   = makeCheck(f, "写入账号通用按键（不勾选则仅对当前角色生效，推荐不勾选）", false, 16, -352)

    local parsedData = nil
    local function refreshPreview()
        local txt = eb:GetText() or ""
        if txt:match("^%s*$") then
            parsedData = nil
            status:SetText("|cff9daec0等待粘贴 GVKEY1 导入串…|r")
            return
        end
        local data, err = decodeGVKEY1(txt)
        if not data then
            parsedData = nil
            status:SetText("|cffff7766" .. tostring(err) .. "|r")
            return
        end
        parsedData = data
        local _, myCls = UnitClass("player")
        local warn = (myCls and data.c and myCls ~= data.c)
            and ("  |cffff9966(注意：当前角色职业与方案不同，仍可仅导入按键)|r") or ""
        status:SetText(string.format(
            "|cff52d9af已识别方案：|r|cffffd700%s|r  |  %d 个按键 · %d 个技能格 · %d 个宏%s",
            sstr(data.n), #(data.b or {}), #(data.a or {}), #(data.m or {}), warn
        ))
    end
    eb:SetScript("OnTextChanged", refreshPreview)

    local btnApply = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    btnApply:SetSize(120, 26)
    btnApply:SetPoint("BOTTOMRIGHT", -16, 16)
    btnApply:SetText("立即导入")
    btnApply:SetScript("OnClick", function()
        refreshPreview()
        if not parsedData then
            say("|cffff7766请先粘贴有效的 GVKEY1 导入串。|r")
            return
        end
        local ok, msg = applyGVKEY1(parsedData, {
            keys = cbKeys:GetChecked(),
            bars = cbBars:GetChecked(),
            macros = cbMacros:GetChecked(),
            accountWide = cbAcct:GetChecked(),
        })
        if ok then
            status:SetText(msg)
        else
            status:SetText("|cffff6666" .. tostring(msg) .. "|r")
        end
    end)

    local btnUndo = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    btnUndo:SetSize(122, 26)
    btnUndo:SetPoint("RIGHT", btnApply, "LEFT", -8, 0)
    btnUndo:SetText("撤销上次导入")
    btnUndo:SetScript("OnClick", function()
        if restoreLastBackup() then
            status:SetText("|cff52d9af已成功还原上次导入前的快捷按键。|r")
        end
    end)

    local btnClear = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    btnClear:SetSize(72, 26)
    btnClear:SetPoint("BOTTOMLEFT", 16, 16)
    btnClear:SetText("清空")
    btnClear:SetScript("OnClick", function()
        eb:SetText("")
        eb:SetFocus()
    end)

    function f:OpenImport()
        self:Show()
        eb:SetFocus()
        eb:HighlightText()
        refreshPreview()
    end

    keyImportFrame = f
    return f
end

function GoldveinSync_OpenKeyImporter()
    local f = createKeyImportFrame()
    f:OpenImport()
end

-- ---------- Slash Commands ----------
SLASH_GOLDVEINSYNC1 = "/gv"
SLASH_GOLDVEINSYNC2 = "/goldvein"
SlashCmdList["GOLDVEINSYNC"] = function(msg)
    msg = (msg or ""):lower():match("^%s*(.-)%s*$")
    if msg == "key" or msg == "keys" or msg == "k" then
        GoldveinSync_OpenKeyImporter()
        return
    end
    if msg == "undo" or msg == "key undo" then
        restoreLastBackup()
        return
    end
    if msg == "reset" then
        if GoldveinSyncDB and GoldveinSyncDB.chars then
            GoldveinSyncDB.chars[charKey()] = nil
        end
        say("已清空当前角色的本地缓存（银行/邮箱/配方），重新打开对应窗口即可刷新。")
        return
    end
    if msg == "help" then
        say("|cffffd700/gv|r 打开角色数据导出窗口；|cffffd700/gvk|r（或 /gv key）打开动作条与键位一键导入窗口；|cffffd700/gvk undo|r 还原上次导入前的按键；|cffffd700/gv reset|r 清空本地缓存。")
        return
    end
    openExport()
end

SLASH_GOLDVEINKEY1 = "/gvk"
SLASH_GOLDVEINKEY2 = "/gvkey"
SlashCmdList["GOLDVEINKEY"] = function(msg)
    msg = (msg or ""):lower():match("^%s*(.-)%s*$")
    if msg == "undo" or msg == "restore" then
        restoreLastBackup()
        return
    end
    GoldveinSync_OpenKeyImporter()
end
