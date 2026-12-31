BINDING_HEADER_WETYPECHAT = "微信语音快聊"
local mac = IsMacClient and IsMacClient()
BINDING_NAME_WETYPECHAT_HOLD = "按住说话（默认 Alt+S）"

local driver = CreateFrame("Frame")
local db, current, testNext, lastAlt, pendingBinding
local lastTrigger = "尚未收到按键"
local KEY, ACTION = "ALT-S", "WETYPECHAT_HOLD"
local SETTLE, EMPTY_TIMEOUT, MAX_HOLD = 0.70, 3.5, 65
local labels = {
    PARTY="小队", RAID="团队", GUILD="公会", OFFICER="官员",
    INSTANCE_CHAT="副本", WHISPER="密语", BN_WHISPER="战网密语",
    SAY="说话", YELL="大喊", CHANNEL="公共频道",
    SMART_WHISPER="密语", EMOTE="表情", RAID_WARNING="团队警报",
    COMMUNITIES_CHANNEL="社区频道", VOICE_TEXT="语音频道文字",
}
local function note(s)
    print("|cff75dbc6[语音快聊]|r "..s)
end
local function report(s)
    lastTrigger = s
    note(s)
end

local bar = CreateFrame("Frame", nil, UIParent)
bar:SetFrameStrata("DIALOG")
bar:SetPoint("CENTER", UIParent, "CENTER", 0, 145)
bar:SetHeight(32)
local bg = bar:CreateTexture(nil, "BACKGROUND")
bg:SetAllPoints()
bg:SetColorTexture(0.03, 0.06, 0.10, 0.93)
local title = bar:CreateFontString(nil, "OVERLAY", "GameFontNormal")
title:SetPoint("CENTER")
bar:Hide()

local function hint(s, manual)
    if s == bar.message then return end
    bar.message = s
    title:SetText(s)
    if manual then title:SetTextColor(1, 0.82, 0.42)
    else title:SetTextColor(0.53, 0.95, 0.83) end
    bar:SetWidth(title:GetStringWidth() + 32)
    bar:Show()
end

local function stop()
    current = nil
    driver:SetScript("OnUpdate", nil)
    bar.message = nil
    bar:Hide()
end

local function secret(v)
    return issecretvalue and issecretvalue(v)
end

local function focused(box)
    return not box:IsForbidden() and box:IsVisible() and box:HasFocus()
        and ChatFrameUtil.GetActiveWindow() == box
end

local function locked()
    return C_ChatInfo.InChatMessagingLockdown and C_ChatInfo.InChatMessagingLockdown()
end

local Paste = {}
local ready = CreateFrame("Frame",nil,UIParent)
ready:SetSize(12,12)
ready:SetPoint("CENTER",UIParent,"CENTER",0,0)
ready:SetFrameStrata("TOOLTIP")
local dot = ready:CreateTexture(nil,"OVERLAY")
dot:SetAllPoints()
ready:Hide()
local function indicate(r,g,b)
    if mac then return end
    dot:SetColorTexture(r/255,g/255,b/255,1)
    ready:Show()
    local untilTime = GetTime()+0.38
    ready:SetScript("OnUpdate", function(self)
        if GetTime() >= untilTime then self:SetScript("OnUpdate",nil) self:Hide() end
    end)
end
do
local pending
local WINDOW = 1.15
local native

-- A deliberate click can confirm restricted public messages. No Enter binding.
local card = CreateFrame("Button", nil, UIParent)
card:SetFrameStrata("DIALOG")
card:SetPoint("CENTER", UIParent, "CENTER", 0, 145)
local bg = card:CreateTexture(nil, "BACKGROUND")
bg:SetAllPoints()
bg:SetColorTexture(0.03, 0.06, 0.10, 0.93)
local title = card:CreateFontString(nil, "OVERLAY", "GameFontNormal")
title:SetPoint("CENTER")
title:SetWidth(390)
card:Hide()
local function preview(s, click)
    card:EnableMouse(click == true)
    title:SetText(s)
    if click then title:SetTextColor(1, 0.82, 0.42)
    else title:SetTextColor(0.53, 0.95, 0.83) end
    card:SetSize(412, title:GetStringHeight()+16)
    card:Show()
end

-- Only this transparent editor receives IME text. Never use the chat draft.
local receiver = CreateFrame("EditBox", nil, UIParent)
receiver:SetAutoFocus(false)
receiver:SetFontObject(ChatFontNormal)
receiver:SetSize(280, 24)
receiver:SetPoint("BOTTOM", UIParent, "BOTTOM", 0, 80)
receiver:EnableMouse(false)
receiver:SetAlpha(0)
receiver:SetMaxBytes(512)
receiver:Hide()
local function detach()
    if receiver:HasFocus() then receiver:ClearFocus() end
    receiver:Hide()
    receiver:SetText("")
end
local function dismiss(reason)
    local trial = pending and pending.mac and pending.test
    pending = nil
    ready:Hide()
    card:SetScript("OnUpdate", nil)
    card:Hide()
    title:SetText("")
    detach()
    if reason then lastTrigger = reason end
    if reason and trial then note("试说 · "..reason) end
end
local function cancelPaste(reason)
    local report = pending and pending.test
    dismiss(reason)
    if report then note(reason) end
end

local function destination(bridge, prepared)
    local box = ChatFrameUtil.ChooseBoxForSend()
    if not box or box:IsForbidden() or box.isGM or box.disableActivate then
        return nil, "游戏暂未提供可用的聊天频道"
    end
    local draft = box:GetText()
    if secret(draft) then return nil, "聊天框内容受保护" end
    -- An inactive editor can retain a draft or an unapplied setText flag
    -- until it is shown again. The bridge uses a separate control and never
    -- reads that draft into its message or changes the native editor.
    if prepared then
        if draft ~= prepared or box.setText == 1 then return nil, "文字已变" end
    elseif (draft ~= "" or box.setText == 1) and not (bridge and box:IsVisible() == false) then
        return nil, "聊天框有草稿，未改动原文"
    end
    local kind = box:GetChatType()
    if secret(kind) then return nil, "游戏正在保护频道信息，未发送。" end
    if (not kind or kind == "") and box.GetStickyType then kind = box:GetStickyType() end
    if secret(kind) then return nil, "游戏正在保护聊天目标，未发送。" end
    if type(kind) ~= "string" or kind == "" then return nil, "游戏还没有选中聊天频道。" end
    if not labels[kind] then return nil, "游戏未提供可发送的目标（"..kind.."）。" end
    local peer, name
    if kind == "WHISPER" or kind == "BN_WHISPER" or kind == "SMART_WHISPER" then
        peer = box:GetTellTarget()
        if secret(peer) or type(peer) ~= "string" or peer == "" then return nil, "密语对象不可用" end
        if kind == "SMART_WHISPER" then
            local resolve = ChatFrameUtil.GetCharacterWhisperTargetIfTitleFriend
            local character = resolve and resolve(peer)
            if secret(character) then return nil, "密语对象受保护" end
            if character then kind, peer = "WHISPER", character
            elseif BNet_GetBNetIDAccount and BNet_GetBNetIDAccount(peer) then kind = "BN_WHISPER"
            else kind = "WHISPER" end
        end
        if kind == "BN_WHISPER" then
            name = BNet_GetBNetIDAccount and BNet_GetBNetIDAccount(peer)
            if secret(name) or not name or name == 0 then return nil, "战网好友暂不可用，未发送。" end
        end
    elseif kind == "CHANNEL" then
        peer = box:GetChannelTarget()
        if secret(peer) or not peer or peer == 0 then return nil, "当前公共频道尚未加入。" end
        local id
        id, name = GetChannelName(peer)
        if secret(name) or secret(id) or id ~= peer or not name or name == "" then return nil, "公共频道已变化。" end
    elseif kind == "COMMUNITIES_CHANNEL" or kind == "VOICE_TEXT" then
        local info = ChatTypeInfo and ChatTypeInfo[kind]
        name = info and info.channelName
        peer = box.chatFrame
        if secret(name) or not peer or (kind == "COMMUNITIES_CHANNEL" and not name) then
            return nil, "游戏没有提供具体的频道目标。"
        end
    end
    return box, kind, peer, name
end
local function valid(s, prepared)
    local box, kind, peer, name = destination(s.bridge, prepared)
    return box == s.box and kind == s.kind and peer == s.peer and name == s.name
end
local function sendDirect(s, text)
    if s.kind == "BN_WHISPER" then return C_BattleNet.SendWhisper(s.name, text) end
    return C_ChatInfo.SendChatMessage(text, s.kind, s.box.languageID, s.peer)
end
local function canPost(kind)
    if kind == "PARTY" then return IsInGroup(LE_PARTY_CATEGORY_HOME) end
    if kind == "RAID" then return IsInRaid(LE_PARTY_CATEGORY_HOME) end
    if kind == "INSTANCE_CHAT" then return IsInGroup(LE_PARTY_CATEGORY_INSTANCE) end
    if kind == "GUILD" or kind == "OFFICER" then return IsInGuild() end
    return true
end

local function acceptPaste(self, user)
    local s = pending
    if not user or not s or s.text then return end
    if s.bridge then
        s.changed = GetTime()
        ready:Hide()
        return
    end
    local text = self:GetText()
    if secret(text) or not text:find("%S") or #text >= 255 or text:find("[|%z\1-\31\127]")
       or text:match("^%s*/") or not text:find("[\228-\233][\128-\191][\128-\191]") then
        return cancelPaste("请粘贴一条不超过 254 字节的中文普通消息。")
    end
    s.text, s.expire = text, GetTime()+10
    detach()
    lastTrigger = "已接收文字"
    if s.test then
        testNext = nil
        preview("试说  ·  不会发送  ·  "..s.label.."\n"..text, false)
    else
        preview(s.label.."  ·  点击发送  ·  右键取消\n"..text, true)
    end
end
receiver:SetScript("OnTextChanged", function(self, user)
    if not pcall(acceptPaste, self, user) then dismiss("接收文字失败") end
end)
receiver:SetScript("OnEditFocusLost", function()
    if pending and not pending.text then dismiss("焦点已变化") end
end)
receiver:SetScript("OnEscapePressed", function() dismiss("已取消") end)
receiver:SetScript("OnEnterPressed", function() dismiss("已取消") end)
receiver:SetScript("OnKeyDown", function(_, key)
    if not pending or not pending.bridge then return end
    if pending.mac then
        if key == pending.modifier or (pending.modifier == "LMETA" and key == "META") then return end
        if key == "S" and not pending.up then
            pending.fallback = false
            return
        end
        return dismiss("检测到其他按键，已取消")
    end
    if key == "W" or key == "A" or key == "S" or key == "D" or key == "SPACE"
        or key:match("^%d$") or key == "TAB" then
        dismiss("操作角色，已停止接字")
    end
end)
local function restrictedChannel(kind)
    if kind == "CHANNEL" or kind == "COMMUNITIES_CHANNEL" or kind == "VOICE_TEXT"
        or kind == "EMOTE" or kind == "RAID_WARNING" then return true end
    if kind ~= "SAY" and kind ~= "YELL" then return false end
    local inside, location = IsInInstance()
    return not (inside and (location == "party" or location == "raid"))
end
-- Public chat uses the game's own editor. Only advertise the exact, unchanged
-- transcript in the original foreground editor, and expire the request once.
local function endNative()
    if not native then return end
    native = nil
    ready:SetScript("OnUpdate",nil)
    ready:Hide()
end
local function nativeTick()
    local s = native
    if not s then return end
    local elapsed = GetTime()-s.opened
    if elapsed > 0.55 or db.off or db.mode ~= "bridge" or CHAT_FOCUS_OVERRIDE or locked()
        or GetCurrentKeyBoardFocus() ~= s.box or not focused(s.box) or not valid(s,s.text)
        or s.box:IsInIMECompositionMode() or not canPost(s.kind)
        or IsKeyDown("ESCAPE") or IsAltKeyDown() or IsControlKeyDown() or IsShiftKeyDown() then
        endNative()
        return
    end
    if elapsed < 0.14 then dot:SetColorTexture(191/255,43/255,227/255,1)
    else dot:SetColorTexture(41/255,205/255,249/255,1) end
end
local function prepareNative(s,text)
    local box = s.box
    if box:GetText() ~= "" or box.setText == 1 or box:IsInIMECompositionMode() then
        return report("聊天框已有内容，已保留草稿。")
    end
    ChatFrameUtil.ActivateChat(box)
    if not focused(box) or not valid(s,"") then return report("频道或输入框已变，未填入语音。") end
    box:SetText(text)
    s.text, s.opened = text, GetTime()
    native = s
    ready:SetScript("OnUpdate",function()
        if not pcall(nativeTick) then endNative() end
    end)
    ready:Show()
    if not pcall(nativeTick) then endNative() end
end
function Paste.nativeLost(box)
    if native and native.box == box then endNative() end
end
local function finish(s)
    local text = receiver:GetText()
    dismiss()
    if secret(text) or not text:find("[\228-\233][\128-\191][\128-\191]") or #text >= 255
       or text:find("[|%z\1-\31\127]") or text:match("^%s*/") or text:match("^%s*／") then
        return report("未收到完整的中文转写，未发送。")
    end
    if s.test then
        testNext = nil
        if s.mac then
            db.macCompat, db.macModifier = s.fallback, s.modifier
            lastTrigger = s.keyName..(s.fallback and " 和转写已收到，已开启兼容模式" or "+S 和转写已收到")
            note(lastTrigger.." · 本次未发送")
        end
        note("试说 · "..s.label.." · "..text)
        if s.mac and restrictedChannel(s.kind) then
            note(s.label.."频道限制自动发送，请先选小队、公会或普通密语等频道。")
        end
        return
    end
    if db.off or (not s.mac and db.mode ~= "bridge") or not valid(s) or locked() or not canPost(s.kind)
        or GetCurrentKeyBoardFocus() or CHAT_FOCUS_OVERRIDE then
        return report("频道、焦点或权限已变，未发送。")
    end
    if restrictedChannel(s.kind) then
        if not mac then return prepareNative(s,text) end
        indicate(250,141,25)
        return report(s.label.."频道限制自动发送，未发出。")
    end
    local ok, result = pcall(sendDirect, s, text)
    if not ok or result == false or (type(result) == "number" and result ~= 0) then
        return report("游戏未接受本次语音，未重试。")
    end
    lastTrigger = "已向"..s.label.."提交转写"
    indicate(68,158,250)
end
-- macOS WeType commits live revisions to a focused editor. The editor is
-- transparent, never seeded from a draft, and only its own changes are sent.
local names = {LALT="左 Option", LMETA="左 Command"}
local bindings = {LALT=KEY, LMETA="META-S"}
local active, pressedAt, attempted, probeUntil, eventMeta
local function commandHeld()
    local sample = IsLeftMetaKeyDown or IsMetaKeyDown
    if sample and sample() and not (IsRightMetaKeyDown and IsRightMetaKeyDown()) then
        -- Once polling sees the key it can also detect a missed key-up.
        eventMeta = nil
        return true
    end
    return eventMeta
end
local function modifier()
    local alt = IsLeftAltKeyDown or IsAltKeyDown
    if alt() then return "LALT" end
    if commandHeld() then return "LMETA" end
end
local function extraModifier(mod)
    return IsControlKeyDown() or IsShiftKeyDown()
        or (mod ~= "LMETA" and commandHeld()) or (mod ~= "LALT" and IsAltKeyDown())
end
local function freeKey(mod)
    local old = GetBindingAction(bindings[mod], true)
    return not old or old == "" or old == ACTION
        or (old == "MOVEBACKWARD" and GetBindingAction("S", true) == old)
end
local function macBlocked(reason)
    lastTrigger = reason
    if testNext then note("试说 · "..reason) end
end
local function beginMac(now, fallback)
    if pending or attempted or not db or db.off then return end
    attempted = true
    if not active or extraModifier(active) then return end
    if not freeKey(active) then return macBlocked(names[active].."+S 已被游戏其他操作占用") end
    if GetCurrentKeyBoardFocus() or CHAT_FOCUS_OVERRIDE or not UIParent:IsVisible() then
        return macBlocked("输入框正被占用，已取消")
    end
    local box, kind, peer, name = destination(true)
    if not box then return macBlocked(kind or "频道不可用") end
    pending = {mac=true, bridge=true, box=box, kind=kind, peer=peer, name=name, label=labels[kind],
        start=pressedAt, expire=now+MAX_HOLD, test=testNext, fallback=fallback, modifier=active, keyName=names[active]}
    lastTrigger = names[active]..(fallback and " 兼容模式等待文字" or "+S 等待转写")
    receiver:Show()
    receiver:SetFocus()
    if not receiver:HasFocus() then dismiss("游戏没有授予输入焦点") end
end
local function releaseMac(now)
    local s = pending
    if not s or not s.mac or s.up then return end
    if now-s.start < 0.24 then return dismiss("按键时间过短") end
    s.up, s.expire = now, now+3
end
local function startPress(now, mod)
    if active == mod then return end
    local overlap = active ~= nil or pending ~= nil
    active, pressedAt = mod, now
    attempted = overlap or extraModifier(mod) or GetCurrentKeyBoardFocus() ~= nil or CHAT_FOCUS_OVERRIDE
    if pending then dismiss("按键重叠，已取消") end
end
local function endPress(now)
    active, attempted, pressedAt = nil, nil, nil
    releaseMac(now)
end
function Paste.macKey(state)
    if not db or db.off then return end
    local now, mod = GetTime(), modifier()
    if not mod then endPress(now) return end
    if state == "up" then return end
    startPress(now, mod)
    if pending and not pending.up then pending.fallback = false end
    beginMac(now, false)
end
function Paste.macCancel()
    attempted = true
    if pending then dismiss("已取消") end
end
function Paste.macReset()
    active, attempted, pressedAt, eventMeta = nil, nil, nil, nil
    if pending then dismiss("已取消") end
end
local sampleKey = IsKeyDown
function Paste.macUpdate()
    if not db or db.off then return end
    local now, held = GetTime(), modifier()
    if held then
        startPress(now, held)
        if not attempted and not pending then
            -- Some clients report the physical key even if WeType consumed
            -- the normal binding. Sample only S, and only while a voice modifier is held.
            local down
            if sampleKey then
                local ok, value = pcall(sampleKey, "S", true)
                if not ok or secret(value) then sampleKey = nil else down = value end
            end
            if down then
                beginMac(now, false)
            elseif now-pressedAt >= 0.18 and ((testNext and now < probeUntil)
                or (db.macCompat and (not db.macModifier or db.macModifier == held))) then
                -- A local-only trial can learn that WeType consumed S.
                beginMac(now, true)
            end
            if not attempted and now-pressedAt > 0.35 then
                lastTrigger = "只收到 "..names[held].."，未收到 S，请用 /wxv test 试说"
            end
        end
    else
        endPress(now)
    end
    local s = pending
    if testNext and probeUntil > 0 and now >= probeUntil then
        probeUntil = 0
        if not s then
            note("试说还没收到中文 · "..lastTrigger.."。下次有效试说仍不会发送。")
        end
    end
    if not s then return end
    if now >= s.expire or not receiver:HasFocus() or GetCurrentKeyBoardFocus() ~= receiver
        or not UIParent:IsVisible() or CHAT_FOCUS_OVERRIDE or extraModifier(s.modifier) then
        return dismiss("超时或焦点改变，已取消")
    end
    if not s.up or held then return end
    if receiver:IsInIMECompositionMode() then s.composing = now return end
    if not s.changed then
        if now-s.up > 1.5 then
            dismiss("已收到 "..s.keyName..(s.fallback and "" or "+S").."，未收到微信转写")
        end
        return
    end
    if now - math.max(s.changed, s.composing or 0, s.up) >= SETTLE then finish(s) end
end
if mac then
    local function macFailure(err)
        local line = type(err) == "string" and err:match(":(%d+):") or "?"
        local reason = "插件执行失败，位置 "..line
        if pending then dismiss(reason)
        elseif lastTrigger ~= reason then macBlocked(reason) end
        Paste.macCancel()
    end
    function WeTypeChat_Key(state)
        local ok, err = pcall(Paste.macKey, state)
        if not ok then macFailure(err) end
    end

    local function bindMac()
        if InCombatLockdown() then pendingBinding = true return end
        pendingBinding = nil
        ClearOverrideBindings(driver)
        if db.off then return end
        for mod, binding in pairs(bindings) do
            if freeKey(mod) and GetBindingAction(binding, true) ~= ACTION then
                SetOverrideBinding(driver, false, binding, ACTION)
            end
        end
    end
    driver:RegisterEvent("PLAYER_LOGIN")
    driver:RegisterEvent("PLAYER_LOGOUT")
    driver:RegisterEvent("PLAYER_REGEN_ENABLED")
    driver:RegisterEvent("PLAYER_LEAVING_WORLD")
    driver:RegisterEvent("MODIFIER_STATE_CHANGED")
    driver:SetScript("OnEvent", function(_, event, key, down)
        if event == "PLAYER_LOGIN" then
            WeTypeChatDB = WeTypeChatDB or {}
            db = WeTypeChatDB
            bindMac()
        elseif event == "PLAYER_LOGOUT" and db then
            -- Only local status strings, never the transcript or a player name.
            db.macLast = {version="3.7.0", status=lastTrigger}
        elseif event == "PLAYER_REGEN_ENABLED" and pendingBinding then bindMac()
        elseif event == "PLAYER_LEAVING_WORLD" then
            Paste.macReset()
        elseif event == "MODIFIER_STATE_CHANGED" and names[key] and db and not db.off then
            if key == "LMETA" then eventMeta = down == 1 end
            if down == 1 then startPress(GetTime(), key)
            elseif active == key then endPress(GetTime()) end
        end
    end)
    driver:SetScript("OnUpdate", function()
        local ok, err = pcall(Paste.macUpdate)
        if not ok then macFailure(err) end
    end)
    -- Observe only the requested shortcut; never consume normal game keys.
    driver:EnableKeyboard(true)
    driver:SetPropagateKeyboardInput(true)
    driver:SetScript("OnKeyDown", function(_, key)
        if not db or db.off then return end
        if key == "LMETA" then eventMeta = true end
        if names[key] or key == "META" or key == "ALT" then return end
        local mod = modifier()
        if not mod then return end
        startPress(GetTime(), mod)
        if key == "S" then WeTypeChat_Key("down") else Paste.macCancel() end
    end)
    driver:SetScript("OnKeyUp", function(_, key)
        if key == "LMETA" then eventMeta = nil end
    end)
    SLASH_WETYPECHAT1 = "/wxv"
    SlashCmdList.WETYPECHAT = function(arg)
        local cmd = arg:lower():match("^%s*(%S*)")
        if cmd == "on" or cmd == "off" or cmd == "compat" or cmd == "normal" then
            Paste.macReset()
            db.off = cmd == "off"
            if cmd == "compat" or cmd == "normal" then db.macCompat, db.macModifier = cmd == "compat", nil end
            bindMac()
        elseif cmd == "test" and not db.off then
            Paste.macReset()
            if not freeKey("LALT") and not freeKey("LMETA") then return report("两组语音键均被游戏其他操作占用") end
            testNext, probeUntil = true, GetTime()+30
            lastTrigger = "等待左 Option+S 或左 Command+S 试说"
            return note("请在 30 秒内先按住左 Option 或左 Command 半秒，再按住 S 试说中文。仅本机显示，不发送。")
        end
        note("Mac 3.7.0 · 左 Option+S / 左 Command+S · "..(db.off and "已停用" or db.macCompat and ("兼容模式 "..(names[db.macModifier] or "")) or "松开自动发送").." · "..lastTrigger)
        note("/wxv test 试说 · /wxv compat 微信拦截 S 时使用 · /wxv normal 仅组合键 · /wxv off 关闭 · /wxv on 开启")
    end
    return
end

local function expire()
    local s = pending
    if not s then return end
    if GetTime() >= s.expire then
        dismiss("未收到转写")
        if s.bridge then
            indicate(240,51,80)
            report("已接到松键信号，微信未传入文字。")
        end
        return
    end
    if IsKeyDown("ESCAPE") then return dismiss("已取消") end
    if s.bridge then
        if not receiver:HasFocus() or CHAT_FOCUS_OVERRIDE then
            return dismiss("已取消")
        end
        if s.changed and GetTime()-s.changed >= 0.10 and not receiver:IsInIMECompositionMode() then
            return finish(s)
        end
    end
    if s.text and (CHAT_FOCUS_OVERRIDE or GetCurrentKeyBoardFocus()) then dismiss("焦点已变化") end
end
function Paste.bridge()
    if not db or db.off or db.mode ~= "bridge" then return end
    if pending and pending.bridge and (GetTime() >= pending.expire or not receiver:HasFocus()) then
        dismiss("已清理上次未结束的接收")
    end
    if current or pending then return end
    if GetCurrentKeyBoardFocus() then return report("其他输入框正在使用键盘，未接收语音。") end
    if CHAT_FOCUS_OVERRIDE or not UIParent:IsVisible() then return report("游戏暂时接管了输入，未接收语音。") end
    local box,kind,peer,name = destination(true)
    if not box then return report(kind or "当前频道不可用。") end
    lastTrigger = "已收到松键信号，等待微信文字"
    pending = {bridge=true,box=box,kind=kind,peer=peer,name=name,label=labels[kind],
        test=testNext,expire=GetTime()+1.35}
    card:EnableMouse(false)
    card:SetAlpha(0)
    card:SetScript("OnUpdate",function()
        if not pcall(expire) then
            dismiss()
            report("处理微信文字失败，本次已取消。")
        end
    end)
    card:Show()
    receiver:Show()
    receiver:SetFocus()
    if receiver:HasFocus() then
        ready:SetScript("OnUpdate",nil)
        dot:SetColorTexture(25/255,226/255,162/255,1)
        ready:Show()
    else dismiss() report("游戏未允许接收文字。") end
end
function Paste.begin()
    if current or pending or CHAT_FOCUS_OVERRIDE or GetCurrentKeyBoardFocus()
        or IsAltKeyDown() or IsShiftKeyDown() or not UIParent:IsVisible() then return end
    local box, kind, peer, name = destination()
    if not box then
        lastTrigger = "有草稿或频道不受支持"
        return note(lastTrigger)
    end
    local label = labels[kind]
    if name or peer then label = label.." "..(name or peer) end
    pending = {box=box, kind=kind, peer=peer, name=name, label=label, test=testNext, expire=GetTime()+WINDOW}
    card:SetAlpha(1)
    preview("按 V 粘贴并预览  ·  "..label, false)
    card:SetScript("OnUpdate", expire)
    receiver:Show()
    receiver:SetFocus()
    if not receiver:HasFocus() then dismiss("无法接收粘贴") end
end
function Paste.release()
    if pending and not pending.bridge and not pending.text then dismiss("已松开右 Ctrl") end
end
function Paste.clear() endNative() if pending then dismiss() end end
card:RegisterForClicks("LeftButtonUp","RightButtonUp")
card:SetScript("OnClick", function(_, button)
    local s = pending
    if not s or not s.text or s.test or button ~= "LeftButton" or GetTime() >= s.expire then
        return dismiss("已取消")
    end
    dismiss()
    if db.off or locked() or CHAT_FOCUS_OVERRIDE or GetCurrentKeyBoardFocus()
        or not valid(s) or not canPost(s.kind) then
        return note("频道、焦点或聊天权限已变，未发送。")
    end
    if restrictedChannel(s.kind) and s.kind ~= "CHANNEL" and s.kind ~= "SAY" and s.kind ~= "YELL" then
        return note("请使用游戏原生聊天框发送。")
    end
    local ok, result = pcall(sendDirect, s, s.text)
    if not ok or result == false or (type(result) == "number" and result ~= 0) then
        return note("游戏拒绝发送，未重试。")
    end
    lastTrigger = "已提交本次文字"
end)
end

local function usePaste()
    return db.mode == "bridge" or db.mode == "paste" or (db.mode == "combat" and InCombatLockdown())
end

local function allowed(kind, peer)
    if locked() then return false end
    if kind == "PARTY" then return IsInGroup(LE_PARTY_CATEGORY_HOME) end
    if kind == "RAID" then return IsInRaid(LE_PARTY_CATEGORY_HOME) end
    if kind == "INSTANCE_CHAT" then return IsInGroup(LE_PARTY_CATEGORY_INSTANCE) end
    if kind == "GUILD" or kind == "OFFICER" then return IsInGuild() end
    if kind == "WHISPER" then return type(peer) == "string" and peer ~= "" end
    if kind == "SAY" or kind == "YELL" then
        local inside, where = IsInInstance()
        return inside and (where == "party" or where == "raid")
    end
    return false
end

local function review(reason)
    stop()
    note(reason.."，请核对后按回车，Esc 取消。")
end

local function update()
    local s = current
    local box, now = s.box, GetTime()
    if not focused(box) then return stop() end
    local kind = box:GetChatType()
    if secret(kind) or kind ~= s.kind then return review("频道已变化") end
    if kind == "WHISPER" then
        local peer = box:GetTellTarget()
        if secret(peer) or peer ~= s.peer then return review("密语对象已变化") end
    end
    if not s.manual and not allowed(kind, s.peer) then s.manual = true end
    if not s.up and not IsAltKeyDown() then s.up = now end
    if now - s.start > MAX_HOLD then return review("已停止等待语音") end

    local text = box:GetText()
    if secret(text) then return review("当前文字受保护") end
    if box:IsInIMECompositionMode() then
        s.changed = now
        return hint(s.label.."  ·  等待输入法确认", true)
    end
    if text ~= s.text then
        -- A second edit after a separate, settled commit may be a correction.
        if s.up and s.text ~= "" and now - math.max(s.up, s.changed) > 0.25 then
            return review("检测到手动修改或分段输入")
        end
        if text:match("^%s*/") or text:find("[|%z\1-\31\127]") then
            stop()
            return note("检测到命令或特殊字符，未发送。请按 Esc 取消。")
        end
        if text == "" or #text >= 255 then
            return review("内容已编辑或过长")
        end
        s.text, s.changed = text, now
    end
    if not s.up then return end
    if s.up - s.start < (s.side and 0.32 or 0.16) then
        stop()
        if text == "" then box:ClearChat() end
        return
    end
    if not text:find("%S") or text:match("^[wasdWASD ]+$") then
        if now - s.up > EMPTY_TIMEOUT then
            stop()
            lastTrigger = "已开框，未收到转写文字"
            if s.test then note("试说未收到文字，请检查微信输入法是否已上屏。") end
            if text == "" then box:ClearChat() else note("没有识别到有效语音，未自动发送。") end
        else
            hint(s.label.."  ·  等待文字  ·  Esc 取消", s.manual)
        end
        return
    end
    if now - math.max(s.up, s.changed) < SETTLE then
        return hint(s.label..(s.manual and "  ·  仅预览" or "  ·  即将发送").."  ·  Esc 取消", s.manual)
    end
    if s.side and not text:find("[\128-\255]") then s.manual = true end
    if s.test then
        stop()
        lastTrigger = "试说完成，已收到文字"
        return note("试说成功，未自动发送。请按 Esc 清空。")
    end
    if s.manual then return review("此频道、内容或场景需要手动发送") end
    -- One submission only. Do not call SendMessage/ParseText on transcribed text.
    stop()
    local ok, result = pcall(C_ChatInfo.SendChatMessage, text, kind, box.languageID, s.peer)
    if not ok or result == false or (type(result) == "number" and result ~= 0) then
        return note("游戏未接受发送，请核对输入框。")
    end
    if focused(box) and box:GetText() == text then box:ClearChat() end
end

local function tick()
    local ok = pcall(update)
    if not ok then
        stop()
        note("当前无法处理语音，已停止。请检查聊天框。")
    end
end

local function start(trigger, side)
    if current or not db or db.off or usePaste() then return end
    lastTrigger = trigger.." 已触发"
    if CHAT_FOCUS_OVERRIDE or GetCurrentKeyBoardFocus() then
        lastTrigger = trigger.." 触发时已有输入框占用焦点"
        return
    end
    local box = ChatFrameUtil.ChooseBoxForSend()
    if not box or box:IsForbidden() or box.isGM or box.disableActivate then
        lastTrigger = "游戏未提供可用的原生聊天框"
        return
    end
    local old = box:GetText()
    if secret(old) or old ~= "" or box.setText == 1 or box:IsInIMECompositionMode() then
        return note("已有草稿，未启动语音快聊。")
    end
    ChatFrameUtil.OpenChat(nil)
    if not focused(box) or box:GetText() ~= "" then
        lastTrigger = "原生聊天框未获得焦点或有草稿"
        return note(lastTrigger)
    end
    lastTrigger = trigger.." 已打开输入框"
    local kind = box:GetChatType()
    if secret(kind) then return review("当前频道受保护") end
    local peer
    if kind == "WHISPER" then peer = box:GetTellTarget() end
    if secret(peer) then return review("密语对象受保护") end
    local now = GetTime()
    local manual = testNext or not allowed(kind, peer)
    local label = (testNext and "试说 · " or "")..(labels[kind] or "聊天")
    current = {box=box, kind=kind, peer=peer, start=now, changed=now,
        text="", manual=manual, label=label, test=testNext, side=side}
    testNext = nil
    hint(label..(manual and "  ·  回车确认" or "  ·  松开后自动发送").."  ·  Esc 取消", manual)
    driver:SetScript("OnUpdate", tick)
end

function WeTypeChat_Key(state, trigger, side)
    if state == "up" then
        if current and not current.up then current.up = GetTime() end
    elseif not pcall(start, trigger or "Alt+S", side) then
        stop()
        lastTrigger = "打开原生聊天框失败"
        note("无法打开原生聊天框，请先关闭其他输入窗口。")
    end
end

-- Do not hook Blizzard's chat scripts or change saved keybindings.
local altBegin, altEnd, signalBegin, signalEnd
local function resetSignal()
    altBegin, altEnd, signalBegin, signalEnd = nil, nil, nil, nil
end
local function completeSignal(now)
    if not altEnd or not signalEnd or now-altEnd > 0.42 or now-signalEnd > 0.09 then return end
    if IsAltKeyDown() or IsControlKeyDown() then return end
    resetSignal()
    if not pcall(Paste.bridge) then
        Paste.clear()
        report("接收语音时出错，本次已取消。")
    end
end
local function altState(held, now)
    if held then
        if not altBegin then
            resetSignal()
            altBegin = now
        end
    elseif altBegin then
        local duration = now-altBegin
        altBegin = nil
        if duration >= 0.25 and duration <= 101 then
            altEnd = now
            completeSignal(now)
        else resetSignal() end
    end
end
local function signal(key,down)
    local now = GetTime()
    if key == "LALT" or key == "RALT" then
        altState(down == 1, now)
    elseif key == "RCTRL" then
        if altBegin and not IsAltKeyDown() then altState(false, now) end
        if not altBegin and (not altEnd or now-altEnd > 0.42) then return end
        if down == 1 then
            signalBegin, signalEnd = now, nil
        elseif down == 0 and signalBegin and now-signalBegin < 0.13 then
            signalBegin, signalEnd = nil, now
            completeSignal(now)
        else
            signalBegin, signalEnd = nil, nil
        end
    end
end
-- WeType can consume an Alt edge. Sample only the modifier, never focus
-- an editor on Alt alone. A short right-Ctrl pair is still mandatory.
local sample = CreateFrame("Frame")
local elapsed = 0
sample:SetScript("OnUpdate", function(_, dt)
    if not db or db.off or db.mode ~= "bridge" then return end
    elapsed = elapsed + dt
    if elapsed < 0.04 and not signalEnd then return end
    elapsed = 0
    local now = GetTime()
    if signalEnd and now-signalEnd > 0.09 then signalEnd = nil end
    altState(IsAltKeyDown(), now)
    if signalEnd then completeSignal(now) end
end)
local function bind()
    if InCombatLockdown() then pendingBinding = true return end
    pendingBinding = nil
    ClearOverrideBindings(driver)
    if db.off or db.mode == "paste" then return end
    if db.mode == "bridge" then return end
    local old = GetBindingAction(KEY, true)
    if old == "" or old == "MOVEBACKWARD" or old == "OPENCHAT" then
        SetOverrideBinding(driver, false, KEY, ACTION)
    elseif old ~= ACTION then
        note("Alt+S 已被占用，未覆盖。可输入 /wxv double 启用备用手势。")
    end
end

local function lost(_, box)
    Paste.nativeLost(box)
    if current and current.box == box then stop() end
end
driver:RegisterEvent("PLAYER_LOGIN")
driver:RegisterEvent("PLAYER_REGEN_ENABLED")
driver:RegisterEvent("PLAYER_REGEN_DISABLED")
driver:RegisterEvent("PLAYER_LEAVING_WORLD")
driver:RegisterEvent("MODIFIER_STATE_CHANGED")
driver:SetScript("OnEvent", function(_, event, key, down)
    if event == "PLAYER_LOGIN" then
        WeTypeChatDB = WeTypeChatDB or {}
        db = WeTypeChatDB
        if not db.companionV3 then db.mode,db.companionV3 = "bridge",true end
        EventRegistry:RegisterCallback("ChatFrame.OnEditBoxFocusLost", lost, driver)
        EventRegistry:RegisterCallback("ChatFrame.OnEditBoxHide", lost, driver)
        EventRegistry:RegisterCallback("ChatFrame.OnEditBoxPreSendText", lost, driver)
        bind()
        if db.mode == "bridge" and not db.off then note("桌面语音 v3.7.0 已加载 · 按住 Alt+S 说话") end
    elseif event == "PLAYER_REGEN_ENABLED" and pendingBinding then
        bind()
    elseif event == "PLAYER_REGEN_DISABLED" and db and db.mode == "combat" then
        if current then
            local box = current.box
            stop()
            if focused(box) and box:GetText() == "" and not box:IsInIMECompositionMode() then
                box:ClearChat()
            end
        end
    elseif event == "PLAYER_LEAVING_WORLD" then
        resetSignal()
        Paste.clear()
        lastAlt = nil
        stop()
    elseif event == "MODIFIER_STATE_CHANGED" and db and not db.off and db.mode == "bridge" then
        signal(key,down)
    elseif event == "MODIFIER_STATE_CHANGED" and db and not db.off and db.mode ~= "bridge" and key == "RCTRL" then
        if down == 0 then Paste.release()
        elseif usePaste() and not pcall(Paste.begin) then Paste.clear() end
    elseif event == "MODIFIER_STATE_CHANGED" and db and not db.off and not usePaste()
        and (key == "LALT" or key == "RALT") then
        if down == 0 then
            if current and current.side == key and not current.up then current.up = GetTime() end
            return
        end
        if down ~= 1 or current or IsControlKeyDown() or IsShiftKeyDown() then return end
        if db.side == key then
            WeTypeChat_Key("down", key == "RALT" and "右 Alt" or "左 Alt", key)
            return
        end
        if not db.double then return end
        local now = GetTime()
        if lastAlt and now - lastAlt < 0.38 then
            lastAlt = nil
            WeTypeChat_Key("down", "双击 Alt")
        else
            lastAlt = now
        end
    end
end)

SLASH_WETYPECHAT1 = "/wxv"
SlashCmdList.WETYPECHAT = function(arg)
    local cmd = arg:lower():match("^%s*(%S*)")
    if cmd == "bridge" or cmd == "paste" or cmd == "classic" or cmd == "combat" then
        resetSignal()
        Paste.clear()
        stop()
        db.mode, db.off = cmd, false
        lastAlt, testNext = nil, nil
        bind()
        if cmd == "bridge" then note("已连接桌面模式，请按住 Alt+S 说话。")
        elseif cmd == "classic" then note("已恢复开框听写。")
        elseif cmd == "combat" then note("已切换为战斗中粘贴预览，脱战后开框听写。")
        else note("已启用粘贴预览。语音文字复制后按右 Ctrl+V，核对后点击发送。") end
    elseif cmd == "off" or cmd == "on" then
        resetSignal()
        Paste.clear()
        db.off = cmd == "off"
        stop()
        lastAlt, testNext = nil, nil
        bind()
        note((db.off and "已关闭" or "已开启")..(pendingBinding and "，脱战后更新按键。" or "。"))
    elseif cmd == "test" and not db.off then
        testNext = true
        if db.mode == "bridge" then return note("下一条微信语音只预览，不发送。") end
        if usePaste() then return note("下一次仅预览，不发送。复制语音文字后按右 Ctrl+V。") end
        local how = db.side == "RALT" and "先按住右 Alt，看到聊天框再按住 S"
            or db.side == "LALT" and "先按住左 Alt，看到聊天框再按住 S"
            or db.double and "先轻点 Alt，紧接着按住 Alt+S" or "按住 Alt+S"
        note("下一次只预览。"..how.." 说话，松开两键后按 Esc 清空。")
    elseif db.mode == "bridge" then
        note("v3.7.0 · 桌面语音"..(db.off and "已关闭" or "已启用").." · "..lastTrigger)
        note("/wxv off 关闭  ·  /wxv on 开启  ·  /wxv paste 恢复手动粘贴")
    elseif (cmd == "left" or cmd == "right" or cmd == "normal" or cmd == "double") and db.mode == "paste" then
        note("这些按键仅用于开框听写。如需恢复，先输入 /wxv classic。")
    elseif cmd == "left" or cmd == "right" or cmd == "normal" then
        lastAlt, db.double = nil, false
        db.side = ({left="LALT", right="RALT"})[cmd]
        if db.side then
            note("已将"..(cmd == "left" and "左" or "右").." Alt 专用于开框。按住它看到输入框再按 S，松开两键结束。/wxv normal 恢复。")
        else
            note("已恢复只用 Alt+S 开框。")
        end
    elseif cmd == "double" then
        db.side = nil
        db.double, lastAlt = not db.double, nil
        note(db.double and "备用手势已开启。先轻点 Alt，紧接着按住 Alt+S 说话。" or "备用手势已关闭。")
    else
        note("v3.0  ·  "..(db.off and "已停用" or db.mode == "paste" and "粘贴预览" or db.mode == "combat" and "战斗中粘贴预览" or "开框听写"))
        note("/wxv paste 粘贴预览  ·  /wxv combat 战斗中切换  ·  /wxv classic 恢复开框听写")
        if usePaste() then
            note("复制后按右 Ctrl+V，核对后点击发送。/wxv test 试用一次  ·  /wxv off 关闭  ·  /wxv on 开启")
            return
        end
        note((db.off and "已停用" or "已开启").."  ·  Alt+S "..(GetBindingAction(KEY,true) == ACTION and "已绑定" or "未绑定")
            .."  ·  备用手势"..(db.double and "开" or "关"))
        note("提前开框 "..(db.side == "RALT" and "右 Alt" or db.side == "LALT" and "左 Alt" or "关").."  ·  "..lastTrigger)
        note("/wxv test 试说一次  ·  /wxv right 或 left 提前开框  ·  /wxv normal 恢复")
        note("/wxv double 切换备用手势  ·  /wxv off 关闭  ·  /wxv on 开启")
    end
end


