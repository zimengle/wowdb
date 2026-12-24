local _, ns = ...
local AH = C_AuctionHouse
local format, concat = string.format, table.concat

-- One copy per exact set of display fields. Keep every raw price, including zero.
local columns = {
    auctions = "index,itemID,variantID,count,minBid,minIncrement,buyoutPrice,bidAmount,highBidder,bidderFullName,owner,ownerFullName,saleStatus,hasAllInfo,timeLeft,unitBuyout,issue",
    variants = "variantID,itemID,name,texture,qualityID,usable,level,levelType,itemLink,enchantID,gemID1,gemID2,gemID3,gemID4,suffixID,uniqueID,linkLevel,specializationID,modifiersMask,itemContext,effectiveItemLevel",
    items = "itemID,itemName,baseLink,itemQuality,itemLevel,itemMinLevel,itemType,itemSubType,itemStackCount,itemEquipLoc,itemTexture,sellPrice,classID,subclassID,bindType,expansionID,setID,isCraftingReagent,itemDescription",
    prices = "itemID,auctionCount,totalQuantity,buyoutCount,buyoutQuantity,bidOnlyCount,bidOnlyQuantity,totalBuyout,minUnit,minUnitQuantity,q1Unit,medianUnit,q3Unit,maxUnit,meanUnit",
}

-- Compact delimited strings keep large snapshots out of Lua's table/constant limits.
-- Quotes, control characters and backslashes are escaped before WoW serializes them.
local function escapeByte(c)
    return format("%%%02X", string.byte(c))
end

local function encode(value)
    if value == nil then return "" end
    if value == true then return "1" end
    if value == false then return "0" end
    if type(value) == "number" then return tostring(value) end
    return (tostring(value):gsub('[%%,;"\\%c]', escapeByte))
end

local function row(...)
    local fields = {}
    for i = 1, select("#", ...) do fields[i] = encode((select(i, ...))) end
    return concat(fields, ",")
end

local function flush(writer)
    if #writer.lines == 0 then return end
    local out = writer.blocks
    out[#out + 1] = writer.prefix .. concat(writer.lines, ";")
    writer.lines, writer.size = {}, 0
end

local function append(writer, line)
    if writer.size + #line > 8192 then flush(writer) end
    writer.lines[#writer.lines + 1] = line
    writer.size = writer.size + #line + 1
end

function ns.NewSnapshot(meta)
    local work = {
        snapshot = { meta = meta }, writers = {}, items = {}, ids = {},
        variants = {}, requested = {}, pending = {},
    }
    meta.rows, meta.invalid, meta.missingInfo, meta.missingLinks, meta.missingItems = 0, 0, 0, 0, 0
    meta.itemCount, meta.variantCount, meta.quantity, meta.withOwner, meta.withTimeLeft = 0, 0, 0, 0, 0
    meta.buyoutCount, meta.bidOnlyCount, meta.readErrors = 0, 0, 0
    local prefix = "FAH1|" .. meta.observedAt .. "|"
    local headers = {}
    for name, fields in pairs(columns) do
        local blocks = {}
        work.snapshot[name] = blocks
        work.writers[name] = {blocks = blocks, prefix = prefix .. name .. "|", lines = {}, size = 0}
        headers[#headers + 1] = name .. "," .. fields
    end
    work.snapshot.header = prefix .. "columns|" .. concat(headers, ";")
    return work
end

local function addPrice(work, id, count, buyout)
    local item = work.items[id]
    if not item then
        item = {n = 0, qty = 0, sales = 0, units = 0, total = 0, depth = {}}
        work.items[id] = item
        work.ids[#work.ids + 1] = id
    end
    local meta = work.snapshot.meta
    meta.quantity = meta.quantity + count
    item.n, item.qty = item.n + 1, item.qty + count
    if buyout == 0 then
        meta.bidOnlyCount = meta.bidOnlyCount + 1
        return
    end
    meta.buyoutCount = meta.buyoutCount + 1
    item.sales, item.units, item.total = item.sales + 1, item.units + count, item.total + buyout
    local unit = buyout / count
    item.depth[unit] = (item.depth[unit] or 0) + count
    return unit
end

local function optional(fn, ...)
    if not fn then return end
    local ok, value = pcall(fn, ...)
    if ok then return value end
end

local function whole(value)
    return type(value) == "number" and value >= 0 and value < math.huge and value % 1 == 0
end

-- Keep the original link as well. Never infer suffixes from localized names.
local function linkDetails(link)
    local payload = link and link:match("|Hitem:([^|]+)")
    local details = {}
    if payload then
        local position = 0
        for token in (payload .. ":"):gmatch("([^:]*):") do
            if position > 0 then details[position] = tonumber(token) end
            position = position + 1
            if position >= 12 then break end
        end
        details[12] = optional(C_Item and C_Item.GetDetailedItemLevelInfo, link)
    end
    return row(unpack(details, 1, 12))
end

-- Retry by zero-based auction index. A row is committed only once, even if
-- the server emits thousands of follow-up cache events for this response.
function ns.ReadAuction(work, index, lastPass)
    local ok, name, texture, count, quality, usable, level, levelType,
        minBid, increment, buyout, bid, highBidder, bidderFull, owner, ownerFull,
        status, id, allInfo = pcall(AH.GetReplicateItemInfo, index)
    local meta = work.snapshot.meta
    local issue
    if not ok then
        if not meta.firstError then meta.firstError = tostring(name) end
        meta.readErrors = meta.readErrors + 1
        name, issue = nil, "api_error"
    elseif not whole(id) or id == 0 then issue = "invalid_item"
    elseif not whole(count) or count == 0 then issue = "invalid_count"
    elseif not whole(buyout) then issue = "invalid_buyout"
    elseif buyout == 0 and not (whole(minBid) and minBid > 0 or whole(bid) and bid > 0) then
        issue = "missing_bid"
    end
    local link = optional(AH.GetReplicateItemLink, index)
    local missing = not name or name == "" or allInfo == false
    if not lastPass and (issue or missing or (AH.GetReplicateItemLink and not link)) then
        if whole(id) and id > 0 and not work.requested[id] then
            work.requested[id] = true
            optional(C_Item and C_Item.RequestLoadItemDataByID, id)
        end
        work.pending[#work.pending + 1] = index
        return
    end

    local timeLeft = optional(AH.GetReplicateItemTimeLeft, index)
    local variantKey = row(id, name, texture, quality, usable, level, levelType, link)
    local variantID = work.variants[variantKey]
    if not variantID then
        variantID = meta.variantCount + 1
        meta.variantCount = variantID
        work.variants[variantKey] = variantID
        append(work.writers.variants, variantID .. "," .. variantKey .. "," .. linkDetails(link))
    end
    local unit
    if issue then
        meta.invalid = meta.invalid + 1
    else
        unit = addPrice(work, id, count, buyout)
    end
    if missing then meta.missingInfo = meta.missingInfo + 1 end
    if not link then meta.missingLinks = meta.missingLinks + 1 end
    if owner or ownerFull then meta.withOwner = meta.withOwner + 1 end
    if timeLeft ~= nil then meta.withTimeLeft = meta.withTimeLeft + 1 end
    append(work.writers.auctions, row(index, id, variantID, count, minBid, increment, buyout,
        bid, highBidder, bidderFull, owner, ownerFull, status, allInfo, timeLeft, unit, issue))
    meta.rows = meta.rows + 1
end

-- Nearest-rank quantiles weighted by available units. Bid-only lots are
-- counted but must never push the lowest buyout down to zero.
local function distribution(item)
    if item.units == 0 then return nil, nil, nil, nil, nil, nil, nil end
    local prices = {}
    for price in pairs(item.depth) do prices[#prices + 1] = price end
    table.sort(prices)
    local q1, median, q3
    local cumulative = 0
    for _, price in ipairs(prices) do
        cumulative = cumulative + item.depth[price]
        if cumulative * 4 >= item.units then q1 = q1 or price end
        if cumulative * 2 >= item.units then median = median or price end
        if cumulative * 4 >= item.units * 3 then q3 = price break end
    end
    return prices[1], item.depth[prices[1]], q1, median, q3, prices[#prices], item.total / item.units
end

function ns.Summarize(work, id)
    local item = work.items[id]
    append(work.writers.prices, row(id, item.n, item.qty, item.sales, item.units, item.n - item.sales,
        item.qty - item.units, item.total, distribution(item)))
    work.items[id] = nil
    local meta = work.snapshot.meta
    meta.itemCount = meta.itemCount + 1
end

function ns.ReadItem(work, id, lastPass)
    local ok, name, link, quality, level, minLevel, class, subclass, stack, equipLoc,
        texture, sellPrice, classID, subclassID, bindType, expansionID, setID, reagent, description =
        pcall(C_Item and C_Item.GetItemInfo or GetItemInfo, id)
    if not ok or not name then
        if not lastPass and C_Item and C_Item.GetItemInfo then
            optional(C_Item.RequestLoadItemDataByID, id)
            work.pending[#work.pending + 1] = id
            return
        end
        work.snapshot.meta.missingItems = work.snapshot.meta.missingItems + 1
        local found, _, kind, subtype, slot, icon, cid, sid = pcall(C_Item and C_Item.GetItemInfoInstant or GetItemInfoInstant, id)
        name = nil
        if found then
            class, subclass, equipLoc, texture, classID, subclassID = kind, subtype, slot, icon, cid, sid
        end
    end
    append(work.writers.items, row(id, name, link, quality, level, minLevel, class, subclass,
        stack, equipLoc, texture, sellPrice, classID, subclassID, bindType, expansionID, setID, reagent, description))
end

function ns.Seal(work)
    local snapshot = work.snapshot
    local meta = snapshot.meta
    assert(meta.rows == meta.expected and meta.rows == meta.buyoutCount + meta.bidOnlyCount + meta.invalid)
    assert(meta.itemCount == #work.ids)
    for _, writer in pairs(work.writers) do flush(writer) end
    meta.complete = meta.invalid == 0
    meta.completedAt = GetServerTime()
    local fields = {}
    for key, value in pairs(meta) do fields[#fields + 1] = row(key, value) end
    snapshot.info = "FAH1|" .. meta.observedAt .. "|meta|" .. concat(fields, ";")
    return snapshot
end
