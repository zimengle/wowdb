-- Run in Lua 5.1 from the repository root. No WoW client or real chat API.
local function noop() end
local frame = {}
for name in ("SetPoint SetHeight SetWidth SetSize SetFrameStrata SetAllPoints SetColorTexture " ..
    "RegisterEvent RegisterForClicks SetAlpha EnableMouse SetMaxBytes SetAutoFocus SetFontObject"):gmatch("%S+") do
    frame[name] = noop
end
local frames, receiver, focus, driver, now, alt, ctrl, submitted = {}, nil, nil, nil, 0, false, false, 0
function CreateFrame(kind)
    local f = setmetatable({}, {__index=frame})
    frames[#frames+1] = f
    if kind == "EditBox" then receiver = f end
    driver = driver or f
    return f
end
frame.CreateTexture, frame.CreateFontString = CreateFrame, CreateFrame
function frame:SetScript(k, f) self[k] = f end
function frame:Hide() self.hidden = true end
function frame:Show() self.hidden = false end
function frame:HasFocus() return focus == self end
function frame:SetFocus() focus = self end
function frame:ClearFocus() focus = nil self:OnEditFocusLost() end
function frame:SetText(s) self.text = s end
function frame:GetText() return self.text end
function frame:IsInIMECompositionMode() return false end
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
