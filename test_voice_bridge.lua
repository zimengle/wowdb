-- Run in Lua 5.1 from the repository root. No WoW client or real chat API.
local function noop() end
local frame = {}
for name in ("EnableKeyboard SetPropagateKeyboardInput SetPoint SetHeight SetWidth SetSize SetFrameStrata SetAllPoints SetColorTexture " ..
    "RegisterEvent RegisterForClicks SetAlpha EnableMouse SetMaxBytes SetAutoFocus SetFontObject"):gmatch("%S+") do
    frame[name] = noop
end
local frames, receiver, focus, driver, now, alt, ctrl, submitted = {}, nil, nil, nil, 0, false, false, 0
function CreateFrame(kind)
    local f = setmetatable({kind=kind}, {__index=frame})
    frames[#frames+1] = f
    if kind == "EditBox" then receiver = f end
    driver = driver or f
    return f
end
frame.CreateTexture, frame.CreateFontString = CreateFrame, CreateFrame
function frame:SetScript(k, f) self[k] = f end
function frame:Hide() self.hidden = true end
local macUIShown = false
function frame:SetAlpha(value) self.alpha = value end
function frame:Show()
    self.hidden = false
    if IsMacClient and IsMacClient() and (self ~= receiver or self.alpha ~= 0) then macUIShown = true end
end
function frame:HasFocus() return focus == self end
function frame:SetFocus() focus = self end
function frame:ClearFocus() focus = nil self:OnEditFocusLost() end
function frame:SetText(s) self.text = s end
function frame:GetText() return self.text end
function frame:IsInIMECompositionMode() return self.composing or false end
function GetTime() return now end
function GetCurrentKeyBoardFocus() return focus end
function IsAltKeyDown() return alt end
function IsControlKeyDown() return ctrl end
function IsInGuild() return true end
function IsInInstance() return false, "none" end
IsKeyDown, InCombatLockdown, ClearOverrideBindings = noop, noop, noop
UIParent = {IsVisible=function() return true end}
EventRegistry = {RegisterCallback=noop}
SlashCmdList = {}
local box = {text="", IsForbidden=noop, GetText=frame.GetText, GetChatType=function() return "GUILD" end}
function box:IsVisible() return self.visible == true end
ChatFrameUtil = {ChooseBoxForSend=function() return box end}
C_ChatInfo = {SendChatMessage=function(text, kind)
    assert(text == "收到" and kind == "GUILD")
    submitted = submitted+1
end}
local function tick(count)
    for i=1,count do
        now = now+0.01
        for _,f in ipairs(frames) do
            if not f.hidden and f.OnUpdate then f:OnUpdate(0.01) end
        end
    end
end
local function mod(key, down) driver:OnEvent("MODIFIER_STATE_CHANGED", key, down) end
local function hold()
    alt = true
    mod("LALT",1)
    tick(60)
end
local function release()
    alt = false
    mod("LALT",0)
end
local function pulse(length)
    ctrl = true
    mod("RCTRL",1)
    tick(length or 0)
    ctrl = false
    mod("RCTRL",0)
end
local function commit()
    assert(focus == receiver)
    local before = submitted
    receiver:SetText("收到")
    receiver:OnTextChanged(true)
    tick(170)
    assert(not focus and submitted == before+1)
end
dofile("addon/WeTypeChat/WeTypeChat.lua")
driver:OnEvent("PLAYER_LOGIN")
hold() release() tick(50) pulse() assert(not focus)
hold() release() pulse(20) assert(not focus)
hold() pulse() assert(not focus) tick(3) release() commit()
alt=true tick(70) assert(not focus) alt=false pulse() commit()
hold() mod("LALT",1) release() pulse(9) commit()
box.text = "草稿"
hold() release() pulse() commit() assert(box.text == "草稿")
box.visible = true
hold() release() pulse() assert(not focus and submitted == 4)
box.text = ""
focus = box
hold() release() pulse() assert(focus == box and submitted == 4)
focus = nil
hold() release() pulse() commit()
print("WeTypeChat bridge tests passed")

-- No real keyboard events. Check both phases of the native submission
-- request and invalidate it on an edit, abandoned draft, or channel change.
do
    local before, kind, target, number = submitted, "CHANNEL", "好友", 4
    local active, color
    local prior = frame.SetColorTexture
    function frame:SetColorTexture(r,g,b) color = math.floor(255*r+.5) end
    function box:GetChatType() return kind end
    function box:GetTellTarget() return target end
    function box:GetChannelTarget() return number end
    box.IsInIMECompositionMode, box.HasFocus, box.SetText =
        frame.IsInIMECompositionMode, frame.HasFocus, frame.SetText
    function GetChannelName(id) return id, "世界" end
    function IsShiftKeyDown() return false end
    function ChatFrameUtil.ActivateChat(e)
        active, focus, e.visible = e, e, true
    end
    function ChatFrameUtil.GetActiveWindow() return active end
    local function reset()
        box.visible, box.text, focus, active, color = false, "", nil, nil, nil
        tick(80)
    end
    local function dictate()
        hold() assert(not focus) release() pulse()
        assert(focus == receiver)
        receiver:SetText("收到")
        receiver:OnTextChanged(true)
        tick(12)
    end
    for _,channel in ipairs({"CHANNEL","SAY","YELL","EMOTE","RAID_WARNING"}) do
        kind = channel
        reset() dictate()
        assert(focus == box and box.text == "收到" and color == 191)
        tick(16) assert(color == 41)
        assert(submitted == before)
    end
    kind = "CHANNEL"
    reset() dictate() number = 5 tick(20) assert(color ~= 41)
    reset() dictate() focus = nil tick(20) assert(color ~= 41)
    reset() dictate() box.text = "编辑中" tick(20) assert(color ~= 41)
    reset() box.text = "草稿" dictate() assert(not focus and box.text == "草稿")
    reset() SlashCmdList.WETYPECHAT("test") dictate()
    assert(not focus and submitted == before)
    function BNet_GetBNetIDAccount(name) return name == "好友" and 123 or 456 end
    local bnet = 0
    C_BattleNet = {SendWhisper=function(id, text)
        assert(id == 123 and text == "收到")
        bnet = bnet+1
    end}
    kind = "BN_WHISPER"
    reset() dictate() assert(not focus and bnet == 1)
    kind = "SMART_WHISPER"
    reset() dictate() assert(not focus and bnet == 2)
    reset() hold() release() pulse() target = "其他人"
    receiver:SetText("收到") receiver:OnTextChanged(true) tick(40)
    assert(not focus and bnet == 2 and submitted == before)
    kind = "GUILD"
    reset()
    frame.SetColorTexture = prior
    print("Native channels and Battle.net tests passed")
end

-- Mac uses WeType's live updates. No visible popup, manual Enter or Windows pulse.
frames, receiver, driver, focus = {}, nil, nil, nil
local binding, occupied, n, sHeld = nil, "", submitted, false
WeTypeChatDB.macRight, WeTypeChatDB.mode = true, "classic"
function IsMacClient() return true end
function IsShiftKeyDown() return false end
function IsKeyDown(key)
    if sHeld == nil then error("sampling disabled") end
    return key == "S" and sHeld
end
function GetBindingAction() return occupied end
function SetOverrideBinding(_, _, key, action)
    binding = binding or {}
    binding[key] = action
end
function ClearOverrideBindings() binding = nil end
dofile("addon/WeTypeChat/WeTypeChat.lua")
driver:OnEvent("PLAYER_LOGIN")
assert(binding["ALT-S"] == "WETYPECHAT_HOLD" and binding["META-S"] == "WETYPECHAT_HOLD")
local wx = SlashCmdList.WETYPECHAT
local function begin()
    alt = true
    WeTypeChat_Key("down")
    tick(40)
end
local function edit(text)
    assert(focus == receiver and receiver.alpha == 0)
    receiver:SetText(text)
    receiver:OnTextChanged(true)
end
local function up()
    WeTypeChat_Key("up")
    release()
    tick(2)
end
mod("LMETA",1) tick(100) mod("LMETA",0)
hold() release() tick(50) assert(not focus)
wx("test") begin() edit("收到") up() tick(150)
assert(not focus and submitted == n and not WeTypeChatDB.macCompat)
-- On Macs where WeType eats S the trial learns compatibility only after
-- a successful IME result, never on an empty Option press.
wx("test") hold() release() tick(155)
assert(not focus and submitted == n and not WeTypeChatDB.macCompat)
hold() release() tick(96) edit("收到") tick(85)
assert(not focus and submitted == n and WeTypeChatDB.macCompat)
hold() edit("收到") release() tick(85)
assert(not focus and submitted == n+1)
n = submitted
wx("test") hold() receiver:OnKeyDown("S") edit("收到") release() tick(85)
assert(not focus and submitted == n and not WeTypeChatDB.macCompat)
begin() edit("收") tick(150) assert(submitted == n)
up() tick(50) edit("收到") tick(40) assert(submitted == n)
tick(100) assert(submitted == n+1 and not focus)
n = submitted
alt, sHeld = true, true
tick(55) receiver.composing = true
edit("收到") sHeld = false release() tick(100) assert(submitted == n)
receiver.composing = false tick(80) assert(submitted == n+1)
n = submitted
alt = true driver:OnKeyDown("S") tick(45) up() tick(12) edit("收到") tick(110)
assert(submitted == n+1 and not focus)
n = submitted
for _,text in ipairs({"/run 收到", "／收到", "收到|", "收到\n", string.rep("到",85), "..."}) do
    begin() edit(text) up() tick(100)
    assert(not focus and submitted == n)
end
begin() edit("收到") receiver:OnEscapePressed() up() tick(100)
begin() edit("收到") receiver:OnKeyDown("W") up() tick(100)
begin() edit("收到") receiver:ClearFocus() up() tick(100)
begin() edit("收到") up() driver:OnEvent("PLAYER_LEAVING_WORLD") tick(100)
begin() edit("收到") up() begin() assert(not focus) up() tick(120)
begin() edit("收到") up() tick(100)
assert(submitted == n+1 and not focus)
n = submitted
begin() edit("收到") up()
box.GetChatType = function() return "PARTY" end
tick(100)
box.GetChatType = function() return "SAY" end
begin() edit("收到") up() tick(100)
box.GetChatType = function() return "GUILD" end
focus = box
begin() up() assert(focus == box)
focus = nil
box.visible, box.text = true, "保留草稿"
begin() up() assert(not focus and box.text == "保留草稿")
box.visible, box.text = false, ""
assert(not focus and submitted == n)
wx("compat")
-- Existing Mac config, only the Command edges arrive while WeType consumes S.
local function commandHold()
    mod("LMETA",1)
    tick(55)
end
local function commandUp()
    mod("LMETA",0)
    tick(2)
end
commandHold() edit("收到") commandUp() tick(90)
assert(submitted == n+1 and not focus)
n = submitted
commandHold() receiver:OnKeyDown("V") commandUp() tick(90)
commandHold() edit("收到") driver:OnKeyDown("TAB") commandUp() tick(90)
commandHold() edit("收到") hold() release() commandUp() tick(90)
assert(submitted == n and not focus)
wx("test") commandHold() commandUp() tick(95) edit("收到") tick(85)
assert(WeTypeChatDB.macCompat and WeTypeChatDB.macModifier == "LMETA")
assert(submitted == n and not focus)
driver:OnEvent("PLAYER_LOGOUT")
assert(WeTypeChatDB.macLast.status:find("Command") and not WeTypeChatDB.macLast.status:find("· 收到"))
hold() assert(not focus) release() tick(10)
-- Some clients only expose polling, and never dispatch MODIFIER_STATE_CHANGED.
local meta = false
function IsMetaKeyDown() return meta end
driver:OnKeyDown("LMETA") tick(55) edit("收到") driver:OnKeyUp("LMETA") tick(100)
assert(submitted == n+1 and not focus)
n = submitted
meta = true tick(60) edit("收到") meta = false tick(100)
assert(submitted == n+1 and not focus)
n = submitted
wx("normal")
meta = true tick(55) assert(not focus)
driver:OnKeyDown("S") tick(40) edit("收到") meta = false tick(100)
assert(submitted == n+1 and not focus)
n = submitted
wx("compat")
sHeld = nil
alt = true driver:OnKeyDown("W") tick(50) assert(not focus) release() tick(40)
hold() edit("收到") release() tick(100) assert(submitted == n+1 and not focus)
n = submitted
wx("normal") hold() release() tick(80) assert(not focus)
wx("off") begin() up() assert(not focus and not binding)
occupied = "EXISTING_BINDING"
wx("on") begin() up() assert(not binding and not focus)
assert(submitted == n and not macUIShown)
print("WeTypeChat Mac silent auto-send tests passed")
