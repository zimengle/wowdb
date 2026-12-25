from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import sync_tips as tips

try:
    from lupa.lua51 import LuaRuntime
except ImportError:
    LuaRuntime = None


class TipsTests(unittest.TestCase):
    def test_sources_and_average(self):
        item = dict(qiandao=dict(min=300, max=1000, mean=487.5, median=325, count=4),
                    local=dict(min=130, max=160, mean=145, count=2),
                    public=dict(mean=180, runs=12, days=30))
        lines = tips.price_lines(item, {'qiandao': dict(weeks=[1, 2, 3, 4], error='offline')})
        self.assertEqual(lines, [['千岛 4周 缓存 · 4笔', '300–1,000 金 · 均价 487.5 金'],
                                 ['本机 30天 · 2笔', '130–160 金 · 均价 145 金'],
                                 ['GearInsight 30天 · 12团', '均价 180 金']])

    def test_preserves_dungeon_stage_and_best_hand(self):
        data = dict(dungeonLoot=dict(gear={'MAGE': {'Fire': {'11': ['法强', {'p1': 17}]}}}),
                    gearBis={'MAGE': {'Fire': {'pre': {'main': [[11], [12]], 'off': [[12]]}}}})
        with patch.object(tips.halls, 'SPEC_DEFS', {'MAGE': [dict(id='Fire', name='火焰')]}):
            self.assertEqual(tips.rankings(data), {11: [['MAGE', 'p1', '火焰 #17']],
                                                   12: [['MAGE', 'pre', '火焰 #1']]})

    def test_installs_only_owned_files(self):
        with TemporaryDirectory() as temp:
            client = Path(temp)
            dest = client / 'Interface' / 'AddOns' / tips.NAME
            dest.mkdir(parents=True)
            other = dest / 'other.txt'
            other.write_bytes(b'test')
            with self.assertRaises(ValueError):
                tips.write_addon({}, client)
            self.assertEqual(list(dest.iterdir()), [other])
            other.unlink()
            tips.write_addon({'count': 1}, client)
            other.write_bytes(b'test')
            tips.write_addon({'count': 2}, client)
            self.assertIn('ns.count=2', (dest / 'Data.lua').read_text())
            self.assertEqual(other.read_bytes(), b'test')
            self.assertFalse((client / 'WTF').exists())

    @unittest.skipUnless(LuaRuntime, 'optional Lua 5.1 integration test requires lupa')
    def test_tooltip_hooks(self):
        data = dict(classes={'MAGE': ['法师', '69ccf0'], 'PRIEST': ['牧师', 'ffffff']},
                    stages={'p1': 'P1 团本'}, ranks={22: [['MAGE', 'p1', '火焰 #1']]},
                    rewards={11: [[22, 'MAGE', '披风', '70级 背部', '+14 智力'],
                                  [23, 'PRIEST', '便鞋', '70级 脚', '']]},
                    tokens={22: [[11, '信物']]}, prices={11: [['千岛', '300–1,000 金 · 均价 487.5 金']]},
                    ah={'normal-horde': ['千岛', 1790000000, {44: [780, 28115]}]},
                    count=1, updated='2026-12-25')
        with TemporaryDirectory() as temp:
            dest = tips.write_addon(data, Path(temp))
            for modern in (True, False):
                with self.subTest(modern=modern):
                    runtime = LuaRuntime()
                    ns = runtime.table()
                    runtime.execute(MOCK, modern)
                    for name in ['Data.lua', 'GoldveinTips.lua']:
                        runtime.execute((dest / name).read_text(encoding='utf-8'), tips.NAME, ns)
                    runtime.execute(CHECKS)


MOCK = r'''
local modern = ...
function UnitClass() return "法师", "MAGE" end
function IsShiftKeyDown() return expanded end
function print() end
SlashCmdList = {}
function CreateFrame()
    return {RegisterEvent=function() end, SetScript=function(f,k,v) login=function() v(f,"PLAYER_LOGIN") end end}
end
GameTooltip = {
    HasScript=function() return true end,
    HookScript=function(t,k,fn) t[k]=fn end,
    GetName=function() return "GameTooltip" end,
    GetItem=function(t) return "", "item:" .. t.id end,
    NumLines=function(t) return #t.lines end,
    Show=function() end, IsShown=function() return true end,
    AddLine=function(t,s)
        local i=#t.lines+1
        t.lines[i]=s
        _G["GameTooltipTextLeft"..i]={GetText=function() return t.lines[i] end,
                                      SetText=function(_,v) t.lines[i]=v end}
    end,
}
if modern then
    Enum={TooltipDataType={Item=0}}
    TooltipDataProcessor={AddTooltipPostCall=function(_,fn) post=fn end}
end
C_Timer={After=function(_,fn) later=fn end}
function show(id)
    local t=GameTooltip
    if t.OnTooltipCleared then t:OnTooltipCleared() end
    t.lines={}
    t.id=id
    t:AddLine("装备名称")
    t:AddLine("|cff33ff99GI|r 60 级 BiS：旧排名")
    t:AddLine("|cff33ff99GI|r 掉落来源")
    local prefix="|TInterface\\AddOns\\DungeonsForever\\Media\\Brand\\DF_Blank.tga:16|t "
    t:AddLine(prefix.."属性评分 +15%")
    local function render()
        if modern then post(t,{id=id}) else t:OnTooltipSetItem() end
    end
    later=nil
    render()
    local n=#t.lines
    render()
    assert(n==#t.lines)
    t:AddLine(prefix.."本专精 · |cfff2c72b团本推荐-最佳|r")
    if later then later() end
    return table.concat(t.lines,"\n")
end
'''

CHECKS = '''
login()
Enum=Enum or {}
Enum.GameRule={PvPRuleset=1, RPRuleset=2}
C_GameRules={IsGameRuleActive=function(k) return false end}
function UnitFactionGroup() return "Horde" end
function time() return 1790000000 end
function date() return "12/25" end
assert(show(44):find("AH 最低 7银80铜") and show(44):find("28115 件"))
function UnitFactionGroup() return "Alliance" end
assert(not show(44):find("AH 最低"))
local a=show(11)
assert(a:find("披风") and a:find("智力") and a:find("火焰 #1") and not a:find("便鞋"))
assert(a:find("均价 487.5") and a:find("掉落来源") and a:find("属性评分"))
assert(not a:find("旧排名") and not a:find("最佳"))
expanded=true
assert(show(11):find("便鞋"))
local b=show(22)
assert(b:find("兑换信物") and b:find("均价 487.5") and b:find("同部位排名"))
assert(show(99):find("旧排名"))
SlashCmdList.GOLDVEINTIPS("old")
assert(show(22):find("旧排名"))
'''
