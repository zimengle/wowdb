local addon, ns = ...
local AH = C_AuctionHouse
local frame = CreateFrame("Frame")
local format, now = string.format, GetServerTime
local COOLDOWN, TIMEOUT = 900, 90
local db, scan, available, open, dirty, notice
local lastCount = 0

local function say(text)
    print("|cffffcc66[无限拍卖]|r " .. text)
end

local function showPanel()
    if ns.ShowPanel then
        local ok, err = pcall(ns.ShowPanel)
        if not ok then
            say("面板加载失败，仍可用 /fah 扫描。 " .. tostring(err))
            ns.ShowPanel = nil
        end
    end
end

local function checkAPI()
    for _, name in ipairs({"ReplicateItems", "GetNumReplicateItems", "GetReplicateItemInfo"}) do
        if not AH or type(AH[name]) ~= "function" then return "缺少 C_AuctionHouse." .. name end
    end
    if not ns.eventOK then return "无法注册 REPLICATE_ITEM_LIST_UPDATE" end
end

local function count()
    if not AH or not AH.GetNumReplicateItems then return end
    local ok, n = pcall(AH.GetNumReplicateItems)
    if ok and type(n) == "number" and n >= 0 and n % 1 == 0 then return n end
end

local function rule(name)
    local id = Enum and Enum.GameRule and Enum.GameRule[name]
    if id and C_GameRules and C_GameRules.IsGameRuleActive then
        local ok, value = pcall(C_GameRules.IsGameRuleActive, id)
        if ok then return value end
    end
end

local function market()
    local version, build, _, interface = GetBuildInfo()
    local pvp, rp, hc = rule("PvPRuleset"), rule("RPRuleset"), rule("HardcoreRuleset")
    local rules = pvp == nil and "Unknown" or (pvp and "PvP" or "PvE")
    if rp then rules = "RP-" .. rules end
    if hc then rules = "HC-" .. rules end
    local region = GetCurrentRegion and GetCurrentRegion() or 0
    local realm = GetRealmName() or "Unknown"
    local faction = UnitFactionGroup("player") or "Unknown"
    return {
        key = table.concat({region, rules, realm, faction}, "/"),
        region = region, realm = realm, realmID = GetRealmID and GetRealmID(),
        faction = faction, ruleset = rules, locale = GetLocale(), currency = "copper",
        version = version, build = build, interface = interface, zone = GetRealZoneText and GetRealZoneText(),
    }
end

local function cooldown()
    return math.max(0, (db.lastResponse or 0) + COOLDOWN - now())
end

local function remaining(seconds)
    return format("%d 分 %02d 秒", math.floor(seconds / 60), seconds % 60)
end

local function stop(message)
    if not scan then return end
    local job = scan
    scan = nil
    frame:SetScript("OnUpdate", nil)
    notice = message
    db.lastAttempt = {status = "stopped", reason = message, at = now(), phase = job.phase,
        rows = job.work and job.work.snapshot.meta.rows or 0, expected = job.total}
    say(message .. "。已保留上次快照。")
end

local syncedSession
local auctionatorSource = {}
local PRICE_ROW = "^(%d+),[^,]*,[^,]*,[^,]*,([^,]*),[^,]*,[^,]*,[^,]*,([^,]*)"

local function parsePriceRow(line)
    local idStr, unitsStr, minStr = line:match(PRICE_ROW)
    if not idStr then return end
    local id = tonumber(idStr)
    local rawPrice = tonumber(minStr)
    if not (id and id > 0 and rawPrice and rawPrice > 0 and rawPrice < math.huge) then return end
    local price = math.max(1, math.floor(rawPrice))
    local available = tonumber(unitsStr) or 0
    if not (available >= 0 and available < math.huge) then
        available = 0
    else
        available = math.floor(available)
    end
    return idStr, price, available
end

local function samplePresent(store, blocks, prefix, dayKey)
    local n = #blocks
    if n == 0 then return false end
    local checked = 0
    for _, idx in ipairs({1, math.floor((n + 1) / 2), n}) do
        local block = blocks[idx]
        if type(block) == "string" and block:sub(1, #prefix) == prefix then
            for line in block:sub(#prefix + 1):gmatch("[^;]+") do
                local idStr = parsePriceRow(line)
                if idStr then
                    local rec = store[idStr]
                    if type(rec) ~= "table" or type(rec.h) ~= "table" or rec.h[dayKey] == nil then
                        return false
                    end
                    checked = checked + 1
                    break
                end
            end
        end
    end
    return checked > 0
end

local function markSyncedPersisted()
    if not (db and syncedSession) then return end
    local key = market().key
    local entry = db.markets and db.markets[key]
    if syncedSession.key == key and entry and entry.meta and entry.meta.observedAt == syncedSession.at then
        db.auctionatorSynced = db.auctionatorSynced or {}
        db.auctionatorSynced[key] = syncedSession.at
    end
end

local function notifyAuctionator(A)
    local bus = A.EventBus
    local ev = (A.IncrementalScan and A.IncrementalScan.Events and A.IncrementalScan.Events.PricesProcessed)
        or (A.Search and A.Search.Events and A.Search.Events.PricesProcessed)
    if not (bus and ev and bus.Fire) then return end
    pcall(function()
        if bus.IsSourceRegistered and not bus:IsSourceRegistered(auctionatorSource) and bus.RegisterSource then
            bus:RegisterSource(auctionatorSource, "ForeverAH")
        end
        bus:Fire(auctionatorSource, ev)
    end)
end

local function syncAuctionator(force, verbose)
    local function note(msg)
        if verbose then say(msg) end
    end
    local A = _G.Auctionator
    if not (A and A.State and A.State.Loaded and A.Database and type(A.Database.db) == "table") then
        note("未检测到已就绪的 Auctionator，已跳过同步。")
        return 0
    end
    local cfg = A.Config
    if cfg and cfg.Get and cfg.Options and cfg.Options.NO_PRICE_DATABASE and cfg.Get(cfg.Options.NO_PRICE_DATABASE) then
        note("Auctionator 已禁用价格数据库，已跳过同步。")
        return 0
    end
    local realm = A.State.CurrentRealm
    local root = _G.AUCTIONATOR_PRICE_DATABASE
    local store = A.Database.db
    local day0 = A.Constants and A.Constants.SCAN_DAY_0
    if type(realm) ~= "string" or type(root) ~= "table" or root[realm] ~= store or type(day0) ~= "number" then
        note("Auctionator 当前服务器价格库尚未就绪，已跳过同步。")
        return 0
    end
    local m = market()
    if m.ruleset == "Unknown" or m.faction == "Unknown" then
        note("当前市场标识未知，已跳过同步 Auctionator。")
        return 0
    end
    local entry = db and db.markets and db.markets[m.key]
    local meta = entry and entry.meta
    if not (entry and meta and meta.complete and meta.key == m.key
        and type(meta.observedAt) == "number" and type(entry.prices) == "table") then
        note("当前市场暂无完整快照，请先在拍卖行执行 /fah。")
        return 0
    end
    local observedAt = meta.observedAt
    local nowLocal = time()
    local serverNow = now()
    local drift = (type(serverNow) == "number" and serverNow > 1000000000) and (nowLocal - serverNow) or 0
    local today = math.floor((nowLocal - day0) / 86400)
    local snapDay = math.floor((observedAt + drift - day0) / 86400)
    if snapDay > today then snapDay = today end
    local historyDays = (cfg and cfg.Get and cfg.Options and cfg.Options.PRICE_HISTORY_DAYS
        and cfg.Get(cfg.Options.PRICE_HISTORY_DAYS)) or 21
    local cutoff = today - historyDays
    if snapDay <= cutoff then
        note("当前快照已超过 Auctionator 历史保留天数，已跳过同步。")
        return 0
    end
    local dayKey = tostring(snapDay)
    local prefix = "FAH1|" .. tostring(observedAt) .. "|prices|"
    if not force and db.auctionatorSynced and db.auctionatorSynced[m.key] == observedAt
        and samplePresent(store, entry.prices, prefix, dayKey) then
        return 0
    end

    local updated = 0
    for _, block in ipairs(entry.prices) do
        if type(block) == "string" and block:sub(1, #prefix) == prefix then
            for line in block:sub(#prefix + 1):gmatch("[^;]+") do
                local idStr, price, available = parsePriceRow(line)
                if idStr then
                    local rec = store[idStr]
                    if type(rec) ~= "table" then
                        rec = {l = {}, h = {}, a = {}, m = 0}
                        store[idStr] = rec
                    end
                    local h = rec.h
                    local l = rec.l
                    local a = rec.a
                    if type(h) ~= "table" then h = {}; rec.h = h end
                    if type(l) ~= "table" then l = {}; rec.l = l end
                    if type(a) ~= "table" then a = {}; rec.a = a end

                    local latestDay
                    for d in pairs(h) do
                        local dn = tonumber(d)
                        if dn and dn <= cutoff then
                            h[d] = nil
                        elseif dn and (latestDay == nil or dn > latestDay) then
                            latestDay = dn
                        end
                    end
                    for d in pairs(l) do
                        local dn = tonumber(d)
                        if dn and dn <= cutoff then l[d] = nil end
                    end
                    for d in pairs(a) do
                        local dn = tonumber(d)
                        if dn and dn <= cutoff then a[d] = nil end
                    end

                    if latestDay == nil or snapDay >= latestDay then
                        rec.m = price
                    end
                    local highest = h[dayKey]
                    if highest == nil or price > highest then
                        h[dayKey] = price
                        highest = price
                    end
                    if price < highest then
                        local lowest = l[dayKey]
                        if lowest == nil or price < lowest then
                            l[dayKey] = price
                        end
                    end
                    if available > 0 then
                        local prev = a[dayKey]
                        if prev == nil or available > prev then
                            a[dayKey] = available
                        end
                    end
                    updated = updated + 1
                end
            end
        end
    end

    if updated > 0 then
        -- Auctionator keeps its pre-login serialized table in readyParts until
        -- AUCTION_HOUSE_SHOW; only mark persisted while the AH is open.
        syncedSession = {key = m.key, at = observedAt}
        db.auctionatorSynced = db.auctionatorSynced or {}
        if open then
            db.auctionatorSynced[m.key] = observedAt
        else
            db.auctionatorSynced[m.key] = nil
        end
        notifyAuctionator(A)
        say(format("已同步 %d 种物品价格到 Auctionator（快照 %s）。", updated, date("%m-%d %H:%M", observedAt)))
    else
        note("当前快照中没有有效一口价物品，未写入 Auctionator。")
    end
    return updated
end

local function runSync(force, verbose)
    local ok, err = pcall(syncAuctionator, force, verbose)
    if not ok then say("同步 Auctionator 失败，" .. tostring(err)) end
end

local function scheduleSync(attempt)
    if not (C_Timer and C_Timer.After) then
        runSync(false, false)
        return
    end
    C_Timer.After(attempt == 1 and 0 or 0.5, function()
        if not db then return end
        local A = _G.Auctionator
        if not A then return end
        if not (A.State and A.State.Loaded and A.Database and type(A.Database.db) == "table") then
            if attempt < 10 then scheduleSync(attempt + 1) end
            return
        end
        runSync(false, false)
    end)
end

local function commit(job)
    local result = ns.Seal(job.work)
    local m = result.meta
    assert(m.key == market().key, "扫描期间角色所在市场变化")
    if m.complete then
        db.markets[m.key] = result
        if db.incomplete and db.incomplete.meta.key == m.key then db.incomplete = nil end
        notice = format("完成 · %d 条挂单 · %d 种物品", m.rows, m.itemCount)
    else
        db.incomplete = result
        notice = format("%d 条价格异常，已另存不完整快照", m.invalid)
    end
    db.lastAttempt = {status = m.complete and "complete" or "incomplete", at = now(),
        key = m.key, rows = m.rows, expected = m.expected, invalid = m.invalid}
    dirty = true
    scan = nil
    frame:SetScript("OnUpdate", nil)
    say(notice .. format("。已读取 %d/%d，含 %d 条纯竞拍，%d 条缺链接。", m.rows, m.expected, m.bidOnlyCount, m.missingLinks))
    say("点「重载保存」或输入 |cffffffff/reload|r，游戏会将数据写入 WTF。")
    if m.complete then runSync(true, false) end
end

-- The active scan owns all scratch data. Nothing replaces a published
-- snapshot until the final validation and single table assignment.
local function startPass(job, phase, list, delay)
    job.phase, job.list, job.pos = phase, list, 1
    job.limit = list and #list or job.total
    job.resume = GetTime() + (delay or 0)
    job.work.pending = {}
end

local function endPass(job)
    local work = job.work
    if job.phase == "read" then
        if #work.pending > 0 then
            job.retry = job.retry + 1
            startPass(job, "read", work.pending, job.retry == 1 and 1 or 3)
        else
            work.variants, work.requested = nil, nil
            startPass(job, "items", work.ids)
        end
    elseif job.phase == "items" and #work.pending > 0 then
        startPass(job, "metadata", work.pending, 2)
    else
        commit(job)
    end
end

local function slice(job)
    if job.phase == "wait" then
        if GetTime() - job.started >= TIMEOUT then
            stop(job.sawEmpty and "服务器未返回非空列表" or "等待超时，可能处于其他插件触发的冷却中")
        end
        return
    end
    if GetTime() < job.resume then return end
    if job.phase == "read" and count() ~= job.total then
        available = nil
        stop("读取期间拍卖列表已变化，请重新扫描")
        return
    end
    local start = debugprofilestop and debugprofilestop()
    local limit = math.min(job.limit, job.pos + 299)
    while job.pos <= limit do
        local index = job.list and job.list[job.pos] or job.pos - 1
        if job.phase == "read" then
            ns.ReadAuction(job.work, index, job.retry >= 2)
        else
            if job.phase == "items" then ns.Summarize(job.work, index) end
            ns.ReadItem(job.work, index, job.phase == "metadata")
        end
        job.pos = job.pos + 1
        if start and job.pos % 16 == 0 and debugprofilestop() - start >= 3 then break end
    end
    if job.pos > job.limit then endPass(job) end
end

local function tick()
    if not scan then return end
    local ok, err = pcall(slice, scan)
    if not ok then stop("处理失败，" .. tostring(err)) end
end

local function readBuffer(buffer, source)
    local m = market()
    assert(m.key == buffer.key, "缓存与当前市场不符")
    m.source, m.startedAt, m.observedAt, m.expected = source, scan.requested, buffer.at, buffer.n
    m.zone = buffer.zone
    scan.work, scan.total, scan.retry = ns.NewSnapshot(m), buffer.n, 0
    startPass(scan, "read")
    say(format("%s %d 条挂单，正在分批读取。请保持拍卖行打开。",
        source == "cache" and "复用本次登录缓存，共" or "服务器返回", buffer.n))
end

-- A cache-fill event for the previous scan must not refresh its timestamp.
-- Compare price/quantity samples only when the old and new counts match.
local function sample(n)
    if n == 0 then return end
    local values = {}
    for _, i in ipairs({0, math.floor(n / 2), n - 1}) do
        local ok, _, _, qty, _, _, _, _, minBid, _, buyout, bid, _, _, _, _, _, id =
            pcall(AH.GetReplicateItemInfo, i)
        if not ok then return end
        values[#values + 1] = format("%s/%s/%s/%s/%s", tostring(id), tostring(qty),
            tostring(minBid), tostring(buyout), tostring(bid))
    end
    return table.concat(values, "|")
end

local function onResponse()
    if not open or (scan and scan.phase ~= "wait") then return end
    local n = count()
    if not n or n == 0 then
        if scan then scan.sawEmpty = true end
        return
    end
    if not scan and n == lastCount then return end
    if scan and n == scan.before and sample(n) == scan.oldSample then return end
    local m = market()
    lastCount = n
    available = {n = n, at = now(), key = m.key, zone = m.zone}
    db.lastResponse = available.at
    if scan then
        readBuffer(available, "replicate")
    end
end

local function reusable()
    if not available or cooldown() == 0 or available.key ~= market().key then return false end
    if count() ~= available.n then return false end
    local previous = db.markets[available.key]
    return not previous or previous.meta.observedAt < available.at
end

function ns.Start()
    if scan then say("扫描正在进行，输入 /fah status 查看进度。") return end
    if not open and AuctionHouseFrame and AuctionHouseFrame:IsShown() then open = true end
    if not open then say("请先与拍卖师对话，打开拍卖行。") return end
    local missing = checkAPI()
    if missing then say(missing) return end
    showPanel()
    local cached = reusable()
    if not cached and cooldown() > 0 then
        say("全量请求预计还需等待 " .. remaining(cooldown()) .. "。")
        return
    end
    local n = count() or 0
    local oldSample = not cached and sample(n)
    notice = nil
    scan = {phase = "wait", started = GetTime(), requested = now(), before = n, oldSample = oldSample}
    db.lastAttempt = {at = scan.requested, status = "started"}
    frame:SetScript("OnUpdate", tick)
    if cached then
        readBuffer(available, "cache")
    else
        say("已请求全量挂单，请保持拍卖行打开。")
        local ok, err = pcall(AH.ReplicateItems)
        if not ok then stop("请求失败，" .. tostring(err)) end
    end
end

function ns.Cancel()
    if scan then stop("扫描已停止") else say("当前没有进行中的扫描。") end
end

function ns.Status()
    if scan then
        if scan.phase == "wait" then
            return "等待服务器返回挂单", format("已等待 %d 秒 / %d 秒", GetTime() - scan.started, TIMEOUT), 0, "stop"
        end
        local progress = (scan.pos - 1) / math.max(scan.limit, 1)
        local label
        if scan.phase == "read" then
            label = scan.retry == 0 and "读取挂单" or "补读缓存"
            progress = scan.work.snapshot.meta.rows / scan.total * 0.85
        elseif scan.phase == "items" then
            label, progress = "计算价格", 0.85 + progress * 0.14
        else
            label, progress = "补充物品资料", 0.99
        end
        return format("%s  %d / %d", label, scan.pos - 1, scan.limit), "请保持拍卖行打开", progress, "stop"
    end
    local missing = checkAPI()
    if missing then return "接口不可用", missing, 0, "wait" end
    local m = market()
    local previous = db.markets[m.key]
    local title = notice or (m.realm .. " · " .. m.ruleset .. " · " .. m.faction)
    local detail = previous and format("上次 %s  ·  %d 条挂单", date("%m-%d %H:%M", previous.meta.observedAt), previous.meta.rows) or "读取当前市场全部在售挂单"
    if dirty then return title, "重载后写入 WTF", 1, "save" end
    if reusable() then return title, "可读取本次登录的全量缓存", 0, "cache" end
    local left = cooldown()
    if left > 0 then return title, "预计冷却剩余 " .. remaining(left), 0, "wait" end
    return title, detail, 0, "scan"
end

local function report(check)
    local title, detail = ns.Status()
    say(title .. "，" .. detail)
    if check then
        local _, build, _, interface = GetBuildInfo()
        say(format("客户端 %s / %s，拍卖行%s，接口%s，缓存 %s 条。", build, interface,
            open and "已打开" or "未打开", checkAPI() or "可用", tostring(count() or "未知")))
        say("市场 " .. market().key .. "，预计冷却 " .. remaining(cooldown()) .. "。")
        if db.lastAttempt and db.lastAttempt.reason then say("上次中断原因是" .. db.lastAttempt.reason) end
        if db.incomplete then
            local partial = db.incomplete.meta
            say(format("另存的不完整快照 %s，异常 %d/%d 条。", partial.key, partial.invalid, partial.rows))
        end
    end
    local entry = db.markets[market().key]
    if entry then
        local m = entry.meta
        say(format("最近完整快照 %s，%d/%d 条，物品 %d 种，缺资料 %d 种，含卖家 %d 条。",
            date("%Y-%m-%d %H:%M:%S", m.observedAt), m.rows, m.expected, m.itemCount, m.missingItems, m.withOwner))
    end
end

-- Look up an individual vendor price before committing to a static-data signal.
-- This is independent of the AH request cooldown and does not edit the snapshot.
local function vendorCheck(id, attempt)
    if not id or id < 1 or id > 2147483647 then say("用法 /fah price 物品ID") return end
    local ok, name, _, _, _, _, _, _, _, _, _, copper = pcall(C_Item and C_Item.GetItemInfo or GetItemInfo, id)
    if ok and name and type(copper) == "number" then
        say(format("%s (#%d)  每件卖店价 %d 铜。请再核对实际商人窗口。", name, id, copper))
    elseif attempt < 8 and C_Timer and C_Timer.After then
        if attempt == 0 and C_Item and C_Item.RequestLoadItemDataByID then
            pcall(C_Item.RequestLoadItemDataByID, id)
        end
        C_Timer.After(0.5, function() vendorCheck(id, attempt + 1) end)
    else
        say("物品 #" .. id .. " 暂无缓存，先在游戏中查看物品，再核对商人收购价。")
    end
end

SLASH_FOREVERAH1 = "/fah"
SlashCmdList.FOREVERAH = function(message)
    local cmd = message:lower():match("^%s*(%S*)")
    if cmd == "" or cmd == "scan" then ns.Start()
    elseif cmd == "stop" then ns.Cancel()
    elseif cmd == "sync" then runSync(true, true)
    elseif cmd == "price" then vendorCheck(tonumber(message:match("^%s*%S+%s+(%d+)%s*$")), 0)
    elseif cmd == "status" or cmd == "check" then report(cmd == "check")
    else say("/fah 扫描   /fah stop 停止   /fah sync 同步到 Auctionator   /fah status 进度   /fah check 诊断   /fah price 物品ID 查卖店价   /reload 写盘") end
end

frame:RegisterEvent("ADDON_LOADED")
pcall(frame.RegisterEvent, frame, "SAVED_VARIABLES_TOO_LARGE")
frame:SetScript("OnEvent", function(self, event, name)
    if event == "SAVED_VARIABLES_TOO_LARGE" then
        if name == addon then say("存档过大，游戏未能载入。请尽快备份 WTF 中的 ForeverAH.lua 和 .bak。") end
    elseif event == "ADDON_LOADED" then
        if name ~= addon then return end
        self:UnregisterEvent("ADDON_LOADED")
        ForeverAHDB = ForeverAHDB or {schema = 1, markets = {}}
        db = ForeverAHDB
        self:RegisterEvent("AUCTION_HOUSE_SHOW")
        self:RegisterEvent("AUCTION_HOUSE_CLOSED")
        self:RegisterEvent("PLAYER_LOGOUT")
        self:RegisterEvent("PLAYER_LOGIN")
        local ok, registered = pcall(self.RegisterEvent, self, "REPLICATE_ITEM_LIST_UPDATE")
        ns.eventOK = ok and registered ~= false
        if IsLoggedIn and IsLoggedIn() then scheduleSync(1) end
    elseif event == "PLAYER_LOGIN" then
        scheduleSync(1)
    elseif event == "AUCTION_HOUSE_SHOW" then
        open = true
        markSyncedPersisted()
        lastCount = count() or 0
        showPanel()
    elseif event == "AUCTION_HOUSE_CLOSED" then
        open = false
        if scan and (scan.phase == "wait" or scan.phase == "read") then stop("拍卖行提前关闭") end
        if ns.HidePanel then ns.HidePanel() end
    elseif event == "REPLICATE_ITEM_LIST_UPDATE" then
        local ok, err = pcall(onResponse)
        if not ok then stop("读取响应失败，" .. tostring(err)) end
    elseif event == "PLAYER_LOGOUT" and scan then
        stop("扫描完成前重载或退出")
    end
end)
