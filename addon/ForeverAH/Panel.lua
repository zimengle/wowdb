local _, ns = ...
local panel
local captions = {scan = "全量扫描", stop = "停止扫描", wait = "暂不可用", cache = "读取缓存", save = "重载保存"}

local function createPanel()
    local f = CreateFrame("Frame", nil, UIParent)
    f:SetSize(304, 112)
    f:SetPoint("TOP", UIParent, "TOP", 0, -36)
    f:SetFrameStrata("DIALOG")
    f:SetClampedToScreen(true)
    f:SetMovable(true)
    f:EnableMouse(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", function(self) self:StartMoving() end)
    f:SetScript("OnDragStop", function(self) self:StopMovingOrSizing() end)
    local bg = f:CreateTexture(nil, "BACKGROUND")
    bg:SetAllPoints()
    bg:SetColorTexture(0.04, 0.055, 0.075, 0.97)
    local edge = f:CreateTexture(nil, "BORDER")
    edge:SetPoint("TOPLEFT")
    edge:SetPoint("TOPRIGHT")
    edge:SetHeight(2)
    edge:SetColorTexture(0.87, 0.65, 0.31, 1)
    local close = CreateFrame("Button", nil, f, "UIPanelCloseButton")
    close:SetPoint("TOPRIGHT", 0, 0)
    close:SetScript("OnClick", function() f:Hide() end)

    local function label(font, y, width)
        local text = f:CreateFontString(nil, "OVERLAY", font)
        text:SetPoint("TOPLEFT", 14, y)
        text:SetWidth(width)
        text:SetJustifyH("LEFT")
        text:SetWordWrap(false)
        return text
    end
    local title = label("GameFontNormal", -12, 248)
    title:SetText("无限拍卖快照")
    local status = label("GameFontHighlight", -37, 276)
    local detail = label("GameFontHighlightSmall", -83, 180)
    detail:SetTextColor(0.78, 0.84, 0.92)
    local track = f:CreateTexture(nil, "ARTWORK")
    track:SetPoint("TOPLEFT", 14, -61)
    track:SetSize(276, 5)
    track:SetColorTexture(0.18, 0.22, 0.27, 1)
    local fill = f:CreateTexture(nil, "OVERLAY")
    fill:SetPoint("TOPLEFT", track, "TOPLEFT")
    fill:SetHeight(5)
    fill:SetColorTexture(0.28, 0.82, 0.67, 1)
    local button = CreateFrame("Button", nil, f, "UIPanelButtonTemplate")
    button:SetPoint("BOTTOMRIGHT", -10, 10)
    button:SetSize(94, 26)
    local elapsed, action = 0
    function f:Refresh()
        local line, note, fraction, nextAction = ns.Status()
        status:SetText(line)
        detail:SetText(note)
        fill:SetWidth(math.max(0.01, 276 * fraction))
        fill:SetShown(fraction > 0)
        action = nextAction
        button:SetText(captions[action])
        button:SetEnabled(action ~= "wait")
    end
    button:SetScript("OnClick", function()
        if action == "save" then
            if InCombatLockdown() then
                print("请脱离战斗后再输入 /reload 保存拍卖快照。")
            elseif C_UI and C_UI.Reload then C_UI.Reload()
            else ReloadUI() end
        elseif action == "stop" then ns.Cancel()
        elseif action == "scan" or action == "cache" then ns.Start() end
        f:Refresh()
    end)
    f:SetScript("OnUpdate", function(self, dt)
        elapsed = elapsed + dt
        if elapsed >= 0.25 then
            elapsed = 0
            self:Refresh()
        end
    end)
    return f
end

function ns.ShowPanel()
    if not panel then panel = createPanel() end
    panel:Show()
    panel:Refresh()
end

function ns.HidePanel()
    if panel then panel:Hide() end
end
