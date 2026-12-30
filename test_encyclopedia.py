"""Tests for the WoW Infinite encyclopedia index builder and query engine."""
import unittest

import encyclopedia as enc


class EncyclopediaTests(unittest.TestCase):
    def test_spellbook_chunks_and_rank_specific_learning(self):
        payload = enc.base64.b64encode(b'{tabs={{name="Test",spells={{id=12,learnLv=6,'
                                        b'ranks={{rank=1,id=11,learn=6},{rank=2,id=12,learn=14}}}}}}}').decode()
        meta = {'X-DFP-TEST': '~2~', 'X-DFP-TEST-1': payload[:20]}
        self.assertEqual(enc._spell_table(meta, 'TEST'), {})
        meta['X-DFP-TEST-2'] = payload[20:]
        spells = {}
        enc._index_class_spells(spells, {'MAGE': enc._spell_table(meta, 'TEST')}, {},
                                {42: {'spells': [11]}}, {})
        self.assertEqual([spells[s]['learn_lv'] for s in (11, 12)], [6, 14])
        self.assertEqual(spells[11]['learning']['quests'], [42])
        self.assertEqual(spells[12]['learning']['kind'], 'trainer')
        self.assertEqual(spells[12]['ranks'], [[1, 6, 11], [2, 14, 12]])

    def test_training_cost_unknown_is_distinct_from_free(self):
        cost = enc.leveling._training_cost
        self.assertIsNone(cost({}, {}))
        self.assertIsNone(cost({'trainingCostCopper': -1}, {}))
        self.assertEqual(cost({'trainingCostCopper': 0}, {'trainingCost': 50}), 0)
        self.assertEqual(cost({}, {'learningRequirements': {'trainingCost': 100}}), 100)

    @unittest.skipUnless(enc.SPELL_TOC.is_file() and enc.CLASS_QUESTS.is_file() and enc.DB.is_file(),
                         'Infinite class data unavailable')
    def test_class_learning_sources_and_factions(self):
        e = enc.Encyclopedia()
        for side, qid, city in [('A', 6001, '暴风城'), ('H', 6002, '雷霆崖')]:
            detail = e.detail('spell', 116, faction=side)
            self.assertEqual(detail['spell']['learnLv'], 4)
            self.assertEqual(detail['spell']['classTag'], 'MAGE')
            source = detail['classSource']
            self.assertTrue(source['observed'])
            self.assertTrue(any(n['zone'] == city and n['coord'] for n in source['trainers']))
            self.assertTrue(all(n['faction'] in (side, 'AH', 'N') for n in source['trainers']))
            quests = e.detail('spell', 5487, faction=side)['classSource']['quests']
            self.assertTrue(any(q['id'] == qid and q['npcId'] and q['coord'] for q in quests))
        portal = e.detail('spell', 3561, faction='A')['classSource']
        self.assertEqual([n['id'] for n in portal['trainers']], [2485])
        self.assertEqual(e.detail('spell', 12472)['classSource']['kind'], 'talent')
        self.assertEqual(e.detail('spell', 10199)['spell']['learnLv'], 54)
        parry = e.detail('spell', 3127)['classSource']['classes']
        levels = {c['tag']: c['level'] for c in parry}
        self.assertEqual((levels['WARRIOR'], levels['ROGUE']), (6, 12))
        for tag in ('WARRIOR', 'ROGUE'):
            self.assertEqual(e.browse('spells', {'q': '3127', 'classTag': tag})['total'], 1)

    @unittest.skipUnless((enc.PROF / 'Sources.lua').is_file() and enc.DB.is_file(), 'Profession data unavailable')
    def test_recipe_learning_quotes_are_npc_specific(self):
        e = enc.Encyclopedia(cat=enc.leveling.Catalog())
        src = e.detail('spell', 2153, faction='H')['recipeSource']
        npc = next(n for n in src['trainers'] if n['id'] == 223)
        self.assertEqual(npc['zone'], '幽暗城')
        self.assertEqual(npc['prices']['5'], 50)
        self.assertEqual(npc['prices']['6'], 45)
        self.assertEqual(src['trainingPrices'], [45, 50])
        row = e.browse('spells', {'q': '2153', 'skind': 'recipe'}, faction='H')['rows'][0]
        self.assertEqual(row['learning']['trainingPrices'], src['trainingPrices'])
        self.assertEqual(row['learning']['npc'], src['trainers'][0]['name'])
        self.assertEqual(row['prof'], '制皮')
        self.assertEqual(row['skill'], 15)

    @unittest.skipUnless(enc.LOOT_TOKENS.is_file(), 'Loot token catalog unavailable')
    def test_item_token_exchanges_include_all_specs_and_reverse_links(self):
        e = enc.Encyclopedia()
        boots = e.detail('item', 279041)
        rewards = boots['exchanges']
        self.assertEqual([r['id'] for r in rewards], [280878, 280914, 280921, 280926, 280932, 280939])
        self.assertEqual([(r['className'], r['spec']) for r in rewards], [
            ('潜行者', '全专精'), ('牧师', '戒律/神圣'), ('牧师', '暗影'),
            ('圣骑士', '惩戒'), ('圣骑士', '神圣'), ('圣骑士', '防护'),
        ])
        self.assertTrue(all(r['icon'] and r['setName'] and r['ilvl'] == 70 for r in rewards))
        self.assertTrue(boots['dungeonLoot'])
        for reward in rewards:
            detail = e.detail('item', reward['id'])
            self.assertEqual([t['id'] for t in detail['exchangeTokens']], [279041])
            self.assertEqual(detail['itemSet']['name'], reward['setName'])
            self.assertFalse(detail['exchanges'])
        self.assertEqual({t['id'] for t in e.detail('item', 18406)['exchangeTokens']}, {18422, 18423})
        self.assertFalse(e.detail('item', 2589)['exchanges'])

    def test_exchange_costs_distinguish_alternatives_and_reject_invalid_quantities(self):
        items = {1: {}, 2: {}, 3: {'name': '旧戒指'}}
        vendor = {'cur': [123, '奖券'], 'groups': [
            ['ring', '戒指', [[1, 75], [1, [3, 1]], [1, 75], [2, 0], [2, [3, -1]], [2]]],
            ['misc', '其他', [[4, 9], [3, [99, 2]]]],
        ]}
        self.assertEqual(enc._gear_exchange_costs(vendor, items), {
            1: '75 个奖券 或 1 个旧戒指', 3: '2 个物品#99',
        })

    @unittest.skipUnless(enc.GEAR_VENDOR_GOODS.is_file(), 'Gear vendor catalog unavailable')
    def test_gear_vendor_actual_price_and_tooltip(self):
        e = enc.Encyclopedia()
        item = e.detail('item', '272439')
        cost = '125 个褪色的安德麦雷亚尔'
        self.assertEqual((item['item']['buy'], item['item']['sell']), (0, 16250))
        v = next(v for v in item['vendors'] if v['id'] == 227853)
        self.assertEqual((v['price'], v['currency']), (0, cost))
        self.assertEqual(item['item']['exchangeCost'], cost)
        self.assertEqual(e.item_extra_for_tooltip(272439)['exchangeCost'], cost)
        offers = {i['id']: i for i in e.detail('npc', 227853)['sells']}
        for iid, n in ((272439, 125), (272393, 100), (272413, 75), (272430, 50), (228175, 15), (17012, 10)):
            with self.subTest(iid=iid):
                self.assertEqual(offers[iid]['currency'], f'{n} 个褪色的安德麦雷亚尔')
                self.assertEqual(offers[iid]['vendorPrice'], 0)
        self.assertEqual(offers[272406]['currency'], '75 个褪色的安德麦雷亚尔 或 1 个神圣之光戒指')

    @unittest.skipUnless((enc.PROF / 'Sources.lua').is_file(), 'Profession vendor catalog unavailable')
    def test_recipe_quotes_stay_with_the_right_merchant(self):
        e = enc.Encyclopedia()
        cat = enc.leveling.Catalog()
        for iid, counts in ((249486, (60, 15)), (250979, (15, 60))):
            detail = e.detail('item', iid, book={}, cat=cat, vendors={})
            summary = detail['item']['exchangeCost']
            learn = enc.leveling.recipe_source(cat, cat.spell_by_teaching_item[iid], 'H', {}, full=False)
            for name, amount in zip(('戈尔哈克', '莫尔卡'), counts):
                expected = f'{amount} 个雕刻半人马图腾'
                self.assertEqual(next(v['currency'] for v in detail['vendors'] if v['name'] == name), expected)
                self.assertIn(f'{name} {expected}', summary)
                self.assertIn(f'{name} {expected}', learn['exchange'])

    def test_cbor_decoder_core_types(self):
        # Basic RFC 8949 encoded fixtures
        self.assertEqual(enc._cbor_loads(b'\x18\x2a'), 42)
        self.assertEqual(enc._cbor_loads(b'\x20'), -1)
        self.assertEqual(enc._cbor_loads(b'\x63abc'), 'abc')
        self.assertEqual(enc._cbor_loads(b'\x42\x01\x02'), b'\x01\x02')
        self.assertEqual(enc._cbor_loads(b'\x83\x01\x02\x03'), [1, 2, 3])
        self.assertEqual(enc._cbor_loads(b'\xa2\x01\xf5\x02\xf4'), {1: True, 2: False})
        self.assertIsNone(enc._cbor_loads(b'\xf6'))

    def test_infinite_faction_and_class_masks(self):
        # Quest #65 uses Classic Alliance bits + Infinite Skyborne Alliance bit 32
        self.assertEqual(enc._quest_faction(77 | (1 << 32)), 'A')
        self.assertEqual(enc._quest_faction(178 | (1 << 33)), 'H')
        self.assertEqual(enc._quest_faction(77 | 178), 'N')
        self.assertEqual(enc._quest_faction(0), 'N')
        self.assertEqual(enc._decode_classes(1 | 128), ['战士', '法师'])
        self.assertEqual(enc._decode_classes(0), [])

    def test_encyclopedia_queries_and_quest_chains(self):
        if not enc.ENCYC_DB.is_file():
            self.skipTest('wow_encyclopedia.sqlite not present')
        e = enc.Encyclopedia(enc.ENCYC_DB)
        ov = e.overview()
        counts = ov['counts']
        for k in ('items', 'gear', 'quests', 'chains', 'npcs', 'objects', 'spells', 'sets', 'dungeons', 'factions'):
            self.assertGreater(counts[k], 0, f'expected non-zero count for {k}')

        # Omni search (multi-token + ID)
        s = e.search('雷霆 剑')
        self.assertTrue(any(it['id'] == 19019 for it in s['groups']['items']))
        s_id = e.search('19019')
        self.assertEqual(s_id['groups']['items'][0]['id'], 19019)

        # Browse all 9 tabs with domain filters
        for tab, extra in [
            ('gear', {'qual': '4', 'slot': '13'}),
            ('items', {'cls': '0'}),
            ('quests', {'chain': '1', 'fac': 'A'}),
            ('npcs', {'rank': '2'}),
            ('objects', {'role': 'drops'}),
            ('spells', {'skind': 'recipe'}),
            ('sets', {'setCat': 'raid_t1'}),
            ('dungeons', {'dkind': 'new'}),
            ('factions', {'side': 'neutral'}),
        ]:
            res = e.browse(tab, extra)
            self.assertGreater(res['total'], 0, f'browse {tab} returned 0')
            self.assertGreater(len(res['rows']), 0, f'browse {tab} rows empty')

        # Item detail (Thunderfury #19019): exact weapon dmg, DPS, numeric stats & proc effect
        it = e.detail('item', '19019')
        self.assertEqual(it['item']['id'], 19019)
        self.assertGreater(it['item']['icon'], 0)
        self.assertEqual((it['item']['dmgMin'], it['item']['dmgMax']), (56, 103))
        self.assertAlmostEqual(it['item']['dps'], 41.8, places=1)
        st_texts = [s['text'] for s in it['item']['stats']]
        self.assertIn('+5 敏捷', st_texts)
        self.assertIn('+8 耐力', st_texts)
        self.assertTrue(any('300点自然伤害' in tx and '12秒' in tx for _, tx in it['item']['effects']))
        self.assertTrue(it['rewardQuests'])

        # Sulfuras (#17182): 2H damage, DPS, primary stats & fire proc + thorns
        sul = e.detail('item', '17182')['item']
        self.assertEqual((sul['dmgMin'], sul['dmgMax']), (223, 372))
        self.assertAlmostEqual(sul['dps'], 80.4, places=1)
        self.assertIn('+12 力量', [s['text'] for s in sul['stats']])
        self.assertTrue(any('273到333点火焰伤害' in tx and '75点伤害' in tx for _, tx in sul['effects']))

        # Armor & Shield & Infinite hotfixed gear from DBCache.bin
        lh = e.detail('item', '12640')['item']  # Lionheart Helm
        self.assertEqual(lh['armor'], 565)
        self.assertIn('+18 力量', [s['text'] for s in lh['stats']])
        self.assertIn('+2.0% 暴击', [s['text'] for s in lh['stats']])

        sh = e.detail('item', '12602')['item']  # Draconian Deflector (hotfix + shield armor)
        self.assertEqual(sh['armor'], 2153)
        self.assertIn('+10 防御技能', [s['text'] for s in sh['stats']])

        t1h = e.detail('item', '280904')['item']  # Infinite T1 荣耀头盔
        self.assertEqual(t1h['armor'], 643)
        self.assertGreater(t1h['icon'], 0)
        self.assertIn('+30 力量', [s['text'] for s in t1h['stats']])
        self.assertIn('+1.0% 急速', [s['text'] for s in t1h['stats']])

        pole = e.detail('item', '278202')['item']  # Infinite 梦境穿刺者 (melee polearm w/ Spirit)
        self.assertEqual((pole['dmgMin'], pole['dmgMax']), (172, 258))
        self.assertAlmostEqual(pole['dps'], 67.1, places=1)
        self.assertGreater(pole['icon'], 0)

        # Quest detail & multi-step quest chain (Defias Brotherhood #65)
        q65 = e.detail('quest', '65')
        self.assertEqual(q65['quest']['faction'], 'A')
        self.assertGreaterEqual(len(q65['chain']), 6)
        self.assertTrue(any(st['isCurrent'] and st['id'] == 65 for st in q65['chain']))
        self.assertTrue(q65['startedBy']['npcs'])

        # NPC, Object, Spell, Set, Dungeon, Faction details
        npc_id = q65['startedBy']['npcs'][0]['id']
        npc = e.detail('npc', str(npc_id))
        self.assertTrue(npc['questStarts'])

        obj_id = e.browse('objects', {'role': 'drops'})['rows'][0]['id']
        obj = e.detail('object', str(obj_id))
        self.assertEqual(obj['object']['id'], obj_id)

        sp_id = e.browse('spells', {'skind': 'recipe'})['rows'][0]['id']
        sp = e.detail('spell', str(sp_id))
        self.assertTrue(sp['spell']['isRecipe'])

        t1 = e.detail('set', '2102')
        self.assertTrue(t1['items'])
        self.assertTrue(t1['set']['bonuses'])

        # Classic set bonuses from ItemSetSpell.db2
        s41 = e.detail('set', '41')
        self.assertTrue(any(n == 2 and '50' in tx for n, tx in s41['set']['bonuses']))
        s181 = e.detail('set', '181')
        self.assertTrue(any(n == 4 and '2%' in tx and '60秒' in tx for n, tx in s181['set']['bonuses']))

        dng = e.detail('dungeon', 'hyjal_summit')
        self.assertTrue(dng['dungeon']['isRaid'])
        self.assertTrue(dng['bosses'])

        fac = e.detail('faction', '59')
        self.assertTrue(fac['tiers'])
        self.assertTrue(fac['repQuests'])

        # Tooltip enrichment (including hotfixed items & exact combat stats)
        tip = e.item_extra_for_tooltip(19019)
        self.assertIsNotNone(tip)
        self.assertGreater(tip['icon'], 0)
        self.assertIn('+8 耐力', [s['text'] for s in tip['stats']])
        self.assertEqual((tip['dmgMin'], tip['dmgMax']), (56, 103))
        self.assertTrue(tip['effects'])

        tip_hf = e.item_extra_for_tooltip(280904)
        self.assertIsNotNone(tip_hf)
        self.assertEqual(tip_hf['armor'], 643)
        self.assertIn('+30 力量', [s['text'] for s in tip_hf['stats']])

    def test_infinite_caster_weapons_and_dynamic_sell_prices(self):
        if not enc.ENCYC_DB.is_file():
            self.skipTest('wow_encyclopedia.sqlite not present')
        e = enc.Encyclopedia(enc.ENCYC_DB)

        # #276404 精工赤红战锤 (Flags[4]=0x500 healer 1H mace + ItemPriceBase dynamic sell price)
        mch = e.item_extra_for_tooltip(276404)
        self.assertIsNotNone(mch)
        self.assertEqual((mch['dmgMin'], mch['dmgMax']), (44, 82))
        self.assertAlmostEqual(mch['dps'], 26.2, places=1)
        self.assertAlmostEqual(mch['speed'], 2.4, places=2)
        self.assertEqual([s['text'] for s in mch['stats']], ['+10 耐力', '+10 精神'])
        self.assertIn(
            ['装备', '使所有法术和魔法效果造成的治疗效果提高最多127点，伤害提高最多42点。'],
            mch['effects'],
        )
        self.assertEqual(mch['sell'], 47692)

        # #22315 新生之锤 (Flags[4]=0x500 ilvl 61 Rare 1H)
        rev = e.item_extra_for_tooltip(22315)
        self.assertEqual((rev['dmgMin'], rev['dmgMax']), (50, 94))
        self.assertAlmostEqual(rev['dps'], 26.6, places=1)
        self.assertIn(
            ['装备', '使所有法术和魔法效果造成的治疗效果提高最多131点，伤害提高最多43点。'],
            rev['effects'],
        )

        # #11923 恩赐之锤 (Flags[4]=0x500 + SpellRange $1300891r -> 40码 + no val=0 stat fallback)
        hg = e.item_extra_for_tooltip(11923)
        self.assertEqual(hg['stats'], [])
        self.assertTrue(any('治疗效果提高最多123点，伤害提高最多41点' in tx for _, tx in hg['effects']))
        self.assertTrue(any('40码内' in tx and '$1300891r' not in tx for _, tx in hg['effects']))

        # #278221 日暮之刃 (Flags[4]=0x300 caster 1H + CombatRatings crit % + stat 136 vs Undead SD)
        ev = e.item_extra_for_tooltip(278221)
        self.assertEqual((ev['dmgMin'], ev['dmgMax']), (53, 98))
        self.assertIn('+1.0% 暴击', [s['text'] for s in ev['stats']])
        self.assertIn('+26 对亡灵法伤', [s['text'] for s in ev['stats']])
        self.assertIn(
            ['装备', '提高法术和魔法效果所造成的伤害和治疗效果，最多98点。'],
            ev['effects'],
        )

        # #18608 祈福 (2H 0x500 caster DPS * 0.80 + unsellable Flags[1]&0x4000 -> sell=0)
        ben = e.item_extra_for_tooltip(18608)
        self.assertAlmostEqual(ben['dps'], 40.7, places=1)
        self.assertEqual(ben['sell'], 0)
        self.assertIn(
            ['装备', '使所有法术和魔法效果造成的治疗效果提高最多195点，伤害提高最多65点。'],
            ben['effects'],
        )

        # Dynamic ItemPriceBase sell prices across Cloth/Leather/Plate T0 belts
        self.assertEqual(e.item_extra_for_tooltip(16702)['sell'], 9023)
        self.assertEqual(e.item_extra_for_tooltip(16716)['sell'], 11369)
        self.assertEqual(e.item_extra_for_tooltip(16736)['sell'], 15881)

        # Verify Halls healer score reflects the +127 heal / +42 sp (was 18.6 before fix)
        import halls
        # The dungeon mace is on the pre-raid list, below the P1 top ten.
        g = halls.Halls().gear_bis('PRIEST', 'Discipline', 'pre')
        mch_rank = next((x for x in g['slots']['main'] if x['id'] == 276404), None)
        self.assertIsNotNone(mch_rank)
        self.assertGreater(mch_rank['score'], 130.0)

    def test_t05_guide_all_9_classes_and_set_linkage(self):
        if not enc.ENCYC_DB.is_file():
            self.skipTest('wow_encyclopedia.sqlite not present')
        e = enc.Encyclopedia(enc.ENCYC_DB)

        # Synthetic depth book covering all 11 AH mats + Rogue 3 BoE T0 pieces
        def _lot(unit_c, qty=50):
            return dict(low=unit_c, units=qty, levels=[(unit_c, qty, 1, unit_c * qty)])

        book = {
            16006: _lot(200000),  # 精密奥金转换器 20g x1
            16203: _lot(30000),   # 强效不灭精华 3g x4 = 12g
            13423: _lot(2000),    # 石鳞鱼油 0.2g x10 = 2g
            9061: _lot(5000),     # 地精火箭燃油 0.5g x4 = 2g
            11371: _lot(40000),   # 黑铁锭 4g x3 = 12g
            12810: _lot(10000),   # 魔化皮 1g x20 = 20g
            14342: _lot(400000),  # 月布 40g x3 = 120g
            15407: _lot(100000),  # 熟化毛皮 10g x4 = 40g
            20520: _lot(10000),   # 黑暗符文 1g x4 = 4g
            14344: _lot(20000),   # 大块魔光碎片 2g x8 = 16g
            13512: _lot(150000),  # 超级能量合剂 15g x1 = 15g
            # Rogue BoE T0: 护腕 2g, 腰带 3g, 手套 5g = 10g
            16710: _lot(20000, 5),
            16713: _lot(30000, 5),
            16712: _lot(50000, 5),
        }
        # Expected AH materials total = 20+12+2+2 + 12+20+120+40+4+16 + 15 = 263g = 2,630,000c
        # Fixed NPC fees = 20g + 40g + 40g + 120g = 220g = 2,200,000c
        g_h = e.t05_guide(book=book, vendors={}, faction='H')
        self.assertTrue(g_h['hasMarket'])
        self.assertEqual(g_h['faction'], 'H')
        self.assertEqual(len(g_h['classes']), 9)
        self.assertEqual(g_h['shared']['fixedCopper'], 2200000)
        self.assertEqual(g_h['shared']['matCopper'], 2630000)
        self.assertEqual(g_h['shared']['questCopper'], 4830000)

        by_id = {c['id']: c for c in g_h['classes']}
        self.assertEqual(set(by_id), {
            'WARRIOR', 'ROGUE', 'MAGE', 'HUNTER', 'WARLOCK', 'PRIEST', 'DRUID', 'PALADIN', 'SHAMAN',
        })
        for cid, c in by_id.items():
            self.assertEqual(len(c['pieces']), 8, cid)
            self.assertEqual(len(c['stages']), 4, cid)
            self.assertTrue(all(p['t0'] and p['t05'] for p in c['pieces']), cid)
            self.assertEqual(sum(1 for p in c['pieces'] if p['isBoe']), 3, cid)
            self.assertEqual(sum(1 for p in c['pieces'] if not p['isBoe'] and p['bopDrop']), 5, cid)
            b4 = c['stages'][3]['branch']
            self.assertIsNotNone(b4)
            self.assertNotEqual(b4['left']['bossId'], b4['right']['bossId'], cid)
            self.assertTrue(c['t05Bonuses'], cid)

        # Rogue live calculation check across milestones
        rog = by_id['ROGUE']
        self.assertEqual(rog['summary']['boeCopper'], 100000)
        self.assertEqual(rog['summary']['totalWithBoeCopper'], 4930000)
        self.assertEqual(rog['stages'][0]['cumTotalWithBoeCopper'], 220000)  # 20g + 2g wrist
        self.assertEqual(rog['stages'][1]['cumBoeCopper'], 100000)           # +3g waist + 5g hands

        # Faction exclusivity & routing check
        self.assertEqual(by_id['PALADIN']['effectiveFaction'], 'A')
        self.assertEqual(by_id['SHAMAN']['effectiveFaction'], 'H')
        self.assertEqual(by_id['WARRIOR']['stages'][0]['quests'][0]['id'], 8920)  # Horde
        g_a = e.t05_guide(book=book, vendors={}, faction='A')
        war_a = next(c for c in g_a['classes'] if c['id'] == 'WARRIOR')
        self.assertEqual(war_a['stages'][0]['quests'][0]['id'], 8912)            # Alliance

        # Set detail cross-linkage for T0 (#184) and T0.5 (#512)
        d_t0 = e.detail('set', 184, book=book, vendors={})
        d_t05 = e.detail('set', 512, book=book, vendors={})
        self.assertEqual(d_t0['t05Link']['tier'], 't0')
        self.assertEqual(d_t0['t05Link']['partnerSetId'], 512)
        self.assertEqual(d_t0['t05Link']['totalWithBoeCopper'], 4930000)
        self.assertEqual(d_t05['t05Link']['tier'], 't05')
        self.assertEqual(d_t05['t05Link']['partnerSetId'], 184)
        self.assertEqual(d_t05['t05Link']['classId'], 'ROGUE')


if __name__ == '__main__':
    unittest.main()
