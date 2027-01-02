import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import halls
import market
import server


class HallsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = halls.Halls()
        cls.h.ensure_ready()

    def test_bis_vendor_cost_is_visible_and_links_to_merchant(self):
        bis = self.h.gear_bis('PRIEST', 'Discipline', 'p1')
        trinket = next(x for x in bis['slots']['trinket1'] if x['id'] == 272439)
        src = trinket['sources'][0]
        self.assertEqual((src['linkType'], src['linkId']), ('npc', 227853))
        self.assertEqual(src['exchange'], '125 个褪色的安德麦雷亚尔')
        self.assertIn(src['exchange'], src['text'])
        self.assertIn('皮克希·希基克斯', src['text'])
        resolved = self.h.resolve_items([272439, 272406])['items']
        self.assertEqual(resolved[272439]['sources'][0], src)
        self.assertIn(' 或 1 个神圣之光戒指', resolved[272406]['sources'][0]['exchange'])

    def test_bis_score_order_all_specs_and_stages(self):
        data = self.h.ensure_ready()
        for cid, specs in data['gearBis'].items():
            for spec, stages in specs.items():
                drops = data['dungeonLoot']['gear'][cid][spec]
                for stage, groups in stages.items():
                    for slot, rows in groups.items():
                        with self.subTest(cls=cid, spec=spec, stage=stage, slot=slot):
                            scores = [r[2] for r in rows]
                            self.assertEqual(scores, sorted(scores, reverse=True))
                            self.assertEqual(len(rows), len({r[0] for r in rows}))
                            self.assertLessEqual(len(rows), 10)
                            for rank, row in enumerate(rows, 1):
                                position = self.h.item_ranks(row[0])[cid][spec][stage]
                                other = {'main': 'off', 'off': 'main'}.get(slot)
                                other_rank = next((i for i, entry in enumerate(groups.get(other, ()), 1)
                                                   if entry[0] == row[0]), rank)
                                self.assertEqual(position, min(rank, other_rank))
                                if str(row[0]) in drops:
                                    self.assertEqual(drops[str(row[0])][1][stage], position)
        bis = self.h.gear_bis('WARRIOR', 'Arms', 'p1')
        self.assertEqual(bis['defaultLoadout']['main']['itemId'], bis['slots']['main'][0]['id'])
        self.assertNotIn('off', bis['defaultLoadout'])
        self.assertTrue(any(i['procScore'] > 0 for i in bis['slots']['trinket1']))
        self.assertTrue(any(i['hitLoss'] > 0 for group in bis['slots'].values() for i in group))
        self.assertTrue(any(i['setScore'] > 0 for group in bis['slots'].values() for i in group))
        for name in ('TEST Ragnaros Hammer', 'Nax PH Crit Plate Shoulders', 'Sword [PH]', 'Deprecated Staff'):
            self.assertTrue(halls._PLACEHOLDER.search(name))

    def test_item_detail_full_bis_rankings(self):
        term = server.Terminal(refresh=False)

        def detail(iid):
            return term.route('/api/db/detail', dict(type='item', id=str(iid)))

        ranks = detail(12554)['bisRanks']
        for spec in ('Discipline', 'Holy'):
            self.assertEqual(ranks['PRIEST'][spec], {'p1': 8, 'pre': 3})
        # Include eligible specs even when the dungeon's stat filter omits them.
        self.assertGreater(ranks['PRIEST']['Shadow']['p1'], 10)
        self.assertNotIn('WARRIOR', ranks)
        self.assertEqual(set(detail(14154)['bisRanks']), {'PRIEST'})
        self.assertEqual(detail(25)['bisRanks'], {})
        self.assertNotIn('bisRanks', detail(6948))

        # Vendor gear also has full rankings outside the hall's top ten.
        trinket = detail(272439)['bisRanks']
        self.assertEqual({c: set(specs) for c, specs in trinket.items()},
                         {c: {s['id'] for s in specs} for c, specs in halls.SPEC_DEFS.items()})
        self.assertGreater(trinket['WARRIOR']['Arms']['pre'], 10)
        self.assertEqual(set(detail(5191)['bisRanks']['ROGUE']['Combat']), {'lv20', 'lv30'})

    def test_score_set_threshold_and_hit_overflow(self):
        data = dict(sets={7: {'WARRIOR': {'arms': {2: {'HIT_PCT': 2},
                                                    3: {'HIT_PCT': 2, 'ATTACK_POWER': 12}}}}},
                    effects={1: {'WARRIOR': {'arms': {'s': {'ATTACK_POWER': 10},
                                                     'o': {'ATTACK_POWER': 4}}}}})
        arms, fury = halls.SPEC_DEFS['WARRIOR'][:2]
        cls, weights = halls.CLASS_BY_ID['WARRIOR'], {'ap': 0.5, 'hit': 10}
        scoring = halls._BisScoring(cls, arms, weights, data, set())
        item = dict(id=1, inv_type=13, ilvl=60, set_id=7)
        candidate = scoring.candidate(item, 'main', '属性评分', 30, 0)
        self.assertEqual(scoring.candidate(item, 'off', '', 30, 0).proc, 2)
        self.assertEqual(scoring.score(candidate, scoring.context([])), (35, 0, 0))
        first = candidate._replace(iid=2, hit=7)
        # Only one point of the two-piece bonus fits below 8%.
        self.assertEqual(scoring.score(candidate, scoring.context([first])), (45, 20, 10))
        # The three-piece tier includes the previous bonus. Count just the increase.
        other = candidate._replace(iid=3)
        self.assertEqual(scoring.score(candidate, scoring.context([first, other])), (41, 6, 0))
        dual = halls._BisScoring(cls, fury, weights, data, set())
        self.assertEqual(dual.score(candidate._replace(hit=2), dual.context([first]))[2], 5)
        self.assertEqual(halls._hit_caps(halls.CLASS_BY_ID['MAGE'], halls.SPEC_DEFS['MAGE'][2],
                                         {'shit': 10}, {'talentHit': {'mage:frost': {'spell': 6}}}), (11,))

    def test_score_bis_tags_do_not_override_points(self):
        scoring = halls._BisScoring(halls.CLASS_BY_ID['WARRIOR'], halls.SPEC_DEFS['WARRIOR'][0], {}, {}, set())
        curated = halls._Candidate(1, 60, 1, 'BiS精选', 10, 0, 0, 0)
        high = curated._replace(iid=12, tag='属性评分', points=100)
        rows = scoring.rank({'head': [curated._replace(iid=i) for i in range(1, 12)] +
                             [high, high._replace(iid=13, ilvl=61)]}, 'p1')['head']
        self.assertEqual([it.iid for _, it, *_ in rows[:3]], [13, 12, 1])
        self.assertEqual(halls._passive_stats([['装备', '使你的爆击几率提高1.0%。'],
                                               ['使用', '使你的爆击几率提高5%，持续20秒。']]), {'crit': 1})

    def test_enchant_cost_matches_recipe_even_when_scroll_is_cheaper(self):
        term = server.Terminal(refresh=False)
        args = dict(cls='PRIEST', spec='Holy', stage='p1', key='test', ts='1', subcraft='none')
        book = {i: dict(levels=[[100, 20, 1, 2000]], low=100, units=20) for i in (12803, 14344, 16203, 16204)}
        book[273575] = dict(levels=[[1, 1, 1, 1]], low=1, units=1)
        with patch.object(term, 'book', return_value=book):
            bis = term.route('/api/gear/bis', args)
            heal, spirit = bis['enchants']['wrist'][:2]
            self.assertEqual((heal['recipeSpellId'], heal['itemId']), (23802, 273575))
            self.assertEqual(heal['craftCost'], 3200)
            recipe = term.route('/api/db/detail', dict(args, type='spell', id='23802'))
            self.assertEqual(heal['craftCost'], recipe['craftEcon']['unitCost'])
            self.assertIsNone(spirit['craftCost'])
            book[16204].update(levels=[[100, 19, 1, 1900]], units=19)
            self.assertIsNone(term.route('/api/gear/bis', args)['enchants']['wrist'][0]['craftCost'])

    def test_enchant_sources_without_snapshot(self):
        bis = self.h.gear_bis('PRIEST', 'Holy', 'pre')
        self.assertFalse(bis['hasMarket'])
        rows = {e['spellId']: e for group in bis['enchants'].values() for e in group}
        self.assertIsNone(rows[23802]['craftCost'])
        self.assertEqual(rows[1254770]['recipeSpellId'], 1254966)
        self.assertEqual(rows[22844]['questId'], 7484)
        self.assertIsNone(rows[22844]['questCash'])
        self.assertNotIn('craftCost', rows[22844])
        self.assertTrue(all(e['vendorPrice'] and 'craftCost' not in e for e in bis['enchants']['shoulder']))

    def test_enchant_with_reagents_but_no_profession_entry(self):
        book = {i: dict(levels=[[100, 10, 1, 1000]], low=100, units=10) for i in (20725, 16204, 16203, 7082)}
        bis = self.h.gear_bis('HUNTER', 'Marksmanship', book=book)
        agi = next(e for e in bis['enchants']['wrist'] if e['spellId'] == 1217203)
        detail = self.h._enc.detail('spell', str(agi['recipeSpellId']), book=book)
        self.assertEqual(agi['craftCost'], 1600)
        self.assertEqual(agi['craftCost'], detail['craftEcon']['unitCost'])

    def test_gigp1_roundtrip_and_validation(self):
        loadout = {
            'head': {'itemId': 12640, 'enchantId': 2583},
            'chest': {'itemId': 16865, 'enchantId': 1891},
            'main': {'itemId': 17182, 'enchantId': 1900},
            'finger1': {'itemId': 19384, 'enchantId': 0},
        }
        code = halls.encode_gigp1('WARRIOR', 'Arms', loadout, '武器战P1毕业')
        self.assertTrue(code.startswith('GIGP1.WARRIOR.Arms.'))
        dec = halls.decode_gigp1(code)
        self.assertEqual(dec['cls'], 'WARRIOR')
        self.assertEqual(dec['spec'], 'Arms')
        self.assertEqual(dec['name'], '武器战P1毕业')
        self.assertEqual(dec['slots']['head'], {'itemId': 12640, 'enchantId': 2583})
        self.assertEqual(dec['slots']['main'], {'itemId': 17182, 'enchantId': 1900})
        self.assertEqual(dec['slots']['finger1'], {'itemId': 19384, 'enchantId': 0})

        # Tampered checksum must be rejected
        bad_code = code[:-1] + ('0' if code[-1] != '0' else '1')
        with self.assertRaises(ValueError):
            halls.decode_gigp1(bad_code)

        # Authentic GearInsight share URL decoding (?d=<b64url_json>&s=1.<gear_seg>.0.0.0)
        d_b64 = base64.urlsafe_b64encode(json.dumps({'cls': 'WARRIOR', 'n': '分享测试'}).encode()).decode().rstrip('=')
        gear_seg = code.split('.')[3]
        dec_url = halls.decode_gigp1(f'https://gearinsight.example/plan?d={d_b64}&s=1.{gear_seg}.0.0.0')
        self.assertEqual(dec_url['cls'], 'WARRIOR')
        self.assertEqual(dec_url['name'], '分享测试')
        self.assertEqual(dec_url['slots']['chest']['itemId'], 16865)

    def test_gif2_roundtrip_all_classes(self):
        for cdef in halls.CLASS_DEFS:
            cid = cdef['id']
            tc = self.h.talents_class(cid)
            self.assertEqual(len(tc['trees']), 3)
            # Construct a valid synthetic rank matrix (first 2 nodes of each tree)
            ranks = []
            for tr in tc['trees']:
                arr = [0] * len(tr['nodes'])
                if arr:
                    arr[0] = min(2, tr['nodes'][0]['max'])
                if len(arr) > 1:
                    arr[1] = min(1, tr['nodes'][1]['max'])
                ranks.append(arr)
            code = halls.encode_gif2(cid, ranks)
            self.assertTrue(code.startswith(f"GIF2.{cdef['gi']}."))
            dec_cls, dec_ranks = halls.decode_gif2(code)
            self.assertEqual(dec_cls, cid)
            self.assertEqual(dec_ranks, ranks)

    def test_gear_meta_and_all_classes_stages(self):
        meta = self.h.gear_meta()
        self.assertEqual(len(meta['classes']), 9)
        self.assertEqual([s['id'] for s in meta['stages']],
                         ['p1', 'pre', 'pvp', 'pvp_h', 'lv50', 'lv40', 'lv30', 'lv20'])
        self.assertEqual(len(meta['slots']), 17)
        total_specs = sum(len(c['specs']) for c in meta['classes'])
        self.assertEqual(total_specs, 28)

        # Verify P1, Pre-Raid, and Lv30 across all 9 classes
        for cdef in halls.CLASS_DEFS:
            cid = cdef['id']
            sp = halls.SPEC_DEFS[cid][0]['id']
            for stg in ('p1', 'pre', 'lv30'):
                res = self.h.gear_bis(cid, sp, stg)
                self.assertEqual(res['cls'], cid)
                self.assertEqual(res['spec'], sp)
                self.assertEqual(res['stage'], stg)
                # Core armor slots must have items (up to 10)
                for sk in ('head', 'chest', 'legs', 'hands', 'main'):
                    lst = res['slots'].get(sk) or []
                    self.assertGreaterEqual(len(lst), 3, f'{cid}/{sp}/{stg}/{sk} too few items')
                    self.assertLessEqual(len(lst), 10)
                    # Check numeric stats / sources structure and no Lv1 epic transmog leaks on lv30
                    for it in lst:
                        self.assertIn('sources', it)
                        if stg == 'lv30':
                            self.assertFalse(it['quality'] >= 4 and it['reqLv'] <= 5,
                                             f'Transmog leak on lv30: {it["id"]} {it["name"]}')
                # Default GIGP1 code must decode cleanly
                dec = halls.decode_gigp1(res['defaultCode'])
                self.assertEqual(dec['cls'], cid)
                self.assertGreaterEqual(len(dec['slots']), 10)

        # Verify Lionheart Helm craft source shows 锻造
        w_p1 = self.h.gear_bis('WARRIOR', 'Arms', 'p1')
        lion = next((x for x in w_p1['slots']['head'] if x['id'] == 12640), None)
        self.assertIsNotNone(lion)
        self.assertTrue(any('锻造' in s['text'] for s in lion['sources']), lion['sources'])
        self.assertTrue(len(w_p1['enchants'].get('head') or []) >= 1)

    def test_pvp_loadouts_by_faction_and_spec(self):
        for cid, specs in halls.SPEC_DEFS.items():
            for spec in specs:
                for stage, side, insignia in [('pvp', '联盟', 274445), ('pvp_h', '部落', 274444)]:
                    with self.subTest(cls=cid, spec=spec['id'], stage=stage):
                        bis = self.h.gear_bis(cid, spec['id'], stage)
                        slots, plan = bis['slots'], bis['defaultLoadout']
                        self.assertEqual(bis['stage'], stage)
                        self.assertEqual(plan['trinket1']['itemId'], insignia)
                        self.assertNotEqual(plan['trinket1'], plan['trinket2'])
                        self.assertNotEqual(plan['finger1'], plan['finger2'])
                        for slot in ('head', 'chest', 'shoulder', 'legs', 'hands', 'feet'):
                            self.assertEqual([it['rankTag'] for it in slots[slot][:2]], ['史诗军装', '荣誉军装'])
                        self.assertEqual(slots['main'][0]['rankTag'], '军衔 R14')
                        self.assertEqual('off' in plan, slots['main'][0]['invType'] != 17)
                        if spec['style'] == 'dw':
                            self.assertNotEqual(plan['main'], plan['off'])
                        self.assertTrue(all(len(items) <= 10 for items in slots.values()))
                        self.assertTrue(all(it['sources'][0]['kind'] == 'pvp' and it['reqLv'] <= 60
                                            for items in slots.values() for it in items))
                        decoded = halls.decode_gigp1(bis['defaultCode'])
                        self.assertIn(side, decoded['name'])
                        self.assertEqual(decoded['slots'], plan)

    def test_pvp_sets_sources_and_ranking_isolation(self):
        term = server.Terminal(refresh=False)
        for stage, helms in [('pvp', [272787, 272738]), ('pvp_h', [272507, 272480])]:
            res = term.route('/api/gear/bis', dict(cls='WARRIOR', spec='Arms', stage=stage))
            head = res['slots']['head']
            self.assertEqual([it['id'] for it in head], helms)
            self.assertIn('R13', head[0]['sources'][0]['text'])
            self.assertIn('9000 荣誉', head[1]['sources'][0]['text'])
            self.assertIn('奥特兰克山谷', head[1]['sources'][0]['text'])
            self.assertNotIn(stage, halls.STAGE_IDS)
        for spec, helm in [('Holy', 273421), ('Discipline', 273421), ('Shadow', 272818)]:
            res = self.h.gear_bis('PRIEST', spec, 'pvp')
            self.assertEqual(res['defaultLoadout']['head']['itemId'], helm)
            self.assertNotIn(19325, [it['id'] for it in res['slots']['finger1']])

    def test_gear_search_and_resolve(self):
        hits = self.h.search_slot_items('WARRIOR', 'head', '狮心')
        self.assertTrue(any(x['id'] == 12640 for x in hits))
        res = self.h.resolve_items([12640, 17182])
        self.assertIn(12640, res['items'])
        self.assertIn(17182, res['items'])

    def test_talents_all_classes_trees_plans_and_bosses(self):
        meta = self.h.talents_meta()
        self.assertEqual(len(meta['classes']), 9)
        self.assertGreaterEqual(len(meta['raids']), 3)

        total_nodes = 0
        total_plans = 0
        for cdef in halls.CLASS_DEFS:
            cid = cdef['id']
            tc = self.h.talents_class(cid)
            self.assertEqual(len(tc['trees']), 3)
            for tr in tc['trees']:
                self.assertGreater(len(tr['nodes']), 10)
                for nd in tr['nodes']:
                    total_nodes += 1
                    self.assertGreater(nd['icon'], 0, f'{cid} {nd["name"]} missing icon FID')
                    self.assertGreaterEqual(nd['row'], 1)
                    self.assertLessEqual(nd['row'], 7)
                    self.assertGreaterEqual(nd['col'], 1)
                    self.assertLessEqual(nd['col'], 4)
            # Hunter MM aligned to 17 nodes matching GIF2
            if cid == 'HUNTER':
                self.assertEqual([len(tr['nodes']) for tr in tc['trees']], [16, 17, 18])
            # Druid Balance node 10 max=2
            if cid == 'DRUID':
                self.assertEqual(tc['trees'][0]['nodes'][10]['max'], 2)
            # Has both curated DF plans and WCL plans
            cats = {p['category'] for p in tc['plans']}
            self.assertIn('wcl', cats, f'{cid} missing WCL plans')
            self.assertTrue(cats & {'pve', 'leveling'}, f'{cid} missing curated plans')
            total_plans += len(tc['plans'])
            # Every plan GIF2 decodes cleanly and fits within 51 points
            for pl in tc['plans']:
                dcls, dranks = halls.decode_gif2(pl['gif2'])
                self.assertEqual(dcls, cid)
                self.assertLessEqual(sum(sum(r) for r in dranks), 51)
            # Boss WCL builds present
            self.assertGreater(len(tc['bossBuilds']), 0, f'{cid} missing bossBuilds')

        self.assertEqual(total_nodes, 468)
        self.assertGreaterEqual(total_plans, 200)
        self.assertGreaterEqual(len(self.h.talent_icon_ids()), 350)

    def test_prefs_accepts_gear_and_talent_plans(self):
        with tempfile.TemporaryDirectory() as td, patch.object(market, 'HISTORY', Path(td) / 'history.db'):
            market.initialize()
            rev = market.save_prefs({
                'gearPlans': [{'id': 'gp_1', 'name': 'Test Gear', 'cls': 'WARRIOR', 'slots': {'head': {'itemId': 12640}}}],
                'talentPlans': [{'id': 'tp_1', 'name': 'Test Talent', 'cls': 'WARRIOR', 'pts': [31, 20, 0], 'gif2': 'GIF2.Warrior.0-0-0'}],
            })
            self.assertGreater(rev, 0)
            loaded = market.get_prefs()['items']
            self.assertEqual(len(loaded['gearPlans']), 1)
            self.assertEqual(loaded['gearPlans'][0]['name'], 'Test Gear')
            self.assertEqual(len(loaded['talentPlans']), 1)
            self.assertEqual(loaded['talentPlans'][0]['name'], 'Test Talent')

    def test_terminal_cold_halls_init_no_deadlock(self):
        # Cold Terminal calling route('/api/gear/meta') before level_catalog/encyclopedia must never deadlock
        term = server.Terminal(refresh=False)
        meta = term.route('/api/gear/meta', {})
        self.assertEqual(len(meta['classes']), 9)
        tmeta = term.route('/api/talents/meta', {})
        self.assertEqual(len(tmeta['classes']), 9)
        m3d = term.route('/api/gear/3d/meta', {})
        self.assertTrue(m3d['available'])
        self.assertEqual(len(m3d['races']), 16)
        cm = term.route('/api/gear/3d/char', {'race': 'human_m'})
        self.assertTrue(cm['available'])
        self.assertGreater(len(cm['pos']) // 3, 3000)
        self.assertIn(11, cm['att'])
        vis = term.route('/api/gear/3d/visuals', {'race': 'human_m', 'slots': 'head:12640:1,shoulder:16733:3,chest:11726:5,main:12784:17'})
        self.assertTrue(vis['available'])
        self.assertGreaterEqual(len(vis['attachments']), 4)
        self.assertGreaterEqual(len(vis['skinLayers']), 2)

    def test_dungeon_matches_all_specs_and_tokens(self):
        self.assertIsNone(self.h.dungeon_matches(''))
        for cid, specs in halls.SPEC_DEFS.items():
            combined = self.h.dungeon_matches(cid)
            ids = set()
            for s in specs:
                hits = self.h.dungeon_matches(cid, s['id'])
                ids.update(hits)
                self.assertTrue(hits)
                self.assertTrue(all(x['specs'] == [s['name']] for x in hits.values()))
                top = self.h.dungeon_matches(cid, s['id'], '1')
                self.assertEqual(set(top), {k for k, v in hits.items() if 1 <= v['rank'] <= 10})
                for iid, hit in hits.items():
                    ranks = hit['rankings'][s['name']]
                    self.assertEqual(hit['rank'], min(ranks.values(), default=0))
                    self.assertEqual(combined[iid]['rankings'][s['name']], ranks)
                    if iid in top:
                        self.assertEqual(top[iid]['rankings'][s['name']],
                                         {k: v for k, v in ranks.items() if v <= 10})
            self.assertEqual(ids, set(combined))
        # The same helmet token unlocks different sets for a bear, a cat and a mage.
        for cid, spec, helm in [('DRUID', 'Guardian', 280986), ('DRUID', 'Feral', 280992),
                                ('MAGE', 'Fire', 280455)]:
            self.assertEqual(self.h.dungeon_matches(cid, spec)[279031]['rewardIds'], [helm])
        self.assertNotIn(279031, self.h.dungeon_matches('WARRIOR'))
        with self.assertRaises(ValueError):
            self.h.dungeon_matches('MAGE', 'Guardian')

    def test_filtered_dungeon_list_and_boss_loot(self):
        term = server.Terminal(refresh=False)
        args = dict(dclass='WARRIOR', dspec='Fury', dkind='dungeon', q='死亡矿井')
        listing = term.route('/api/db/list', dict(tab='dungeons', **args))
        self.assertEqual(listing['total'], 1)
        card = listing['rows'][0]
        query = dict(type='dungeon', id=card['id'])
        full = term.route('/api/db/detail', query)
        detail = term.route('/api/db/detail', dict(query, **args))
        self.assertEqual(detail['quests'], full['quests'])
        self.assertTrue(all(b['items'] for b in detail['bosses']))
        hits = {i['id'] for b in detail['bosses'] for i in b['items']}
        matches = {i['id']: i['match'] for b in detail['bosses'] for i in b['items']}
        self.assertEqual(card['rankedCount'], sum(1 <= m['rank'] <= 10 for m in matches.values()))
        for preview in card['preview']:
            self.assertEqual(preview['match'], matches[preview['id']])
        self.assertFalse(any('match' in i for b in full['bosses'] for i in b['items']))
        self.assertEqual(len(hits), card['matchCount'])
        self.assertEqual(detail['matchCount'], len(hits))
        self.assertIn(5191, hits)  # 残酷倒钩, one-handed
        self.assertNotIn(872, hits)  # 切石者, two-handed
        arms = term.route('/api/db/detail', dict(query, dclass='WARRIOR', dspec='Arms'))
        arms_ids = {i['id'] for b in arms['bosses'] for i in b['items']}
        self.assertIn(872, arms_ids)
        self.assertNotIn(5191, arms_ids)
        self.assertFalse(term.route('/api/db/list', dict(tab='dungeons', dclass='DRUID',
                                                       dtop='pre', dkind='raid'))['rows'])
        ranked = term.route('/api/db/detail', dict(query, dclass='MAGE', dspec='Fire', dtop='lv20'))
        self.assertGreater(ranked['matchCount'], 0)
        for b in ranked['bosses']:
            for it in b['items']:
                self.assertEqual(it['match']['stage'], '20级')
                self.assertTrue(1 <= it['match']['rank'] <= 10)
                self.assertEqual(it['match']['rankings'], {'火焰': {'20级': it['match']['rank']}})

    def test_raid_ranks_by_spec_and_beyond_top_ten(self):
        hits = self.h.dungeon_matches('SHAMAN')
        gloves = hits[278496]['rankings']
        for spec, name in [('Elemental', '元素'), ('Enhancement', '增强')]:
            hands = self.h.gear_bis('SHAMAN', spec, 'p1')['slots']['hands']
            self.assertEqual(gloves[name], {'P1 团本': next(i['rank'] for i in hands if i['id'] == 278496)})
        detail = server.Terminal(refresh=False).route('/api/db/detail', dict(
            type='dungeon', id='hyjal_summit', dclass='SHAMAN', dspec='Enhancement'))
        ranks = []
        for boss in detail['bosses']:
            group = [it['match']['rank'] for it in boss['items']]
            self.assertEqual(group, sorted(group))
            ranks.extend(group)
        self.assertTrue(all(ranks))
        self.assertGreater(max(ranks), 10)


if __name__ == '__main__':
    unittest.main()
