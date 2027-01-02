'use strict';

let dbTab = 'overview';
let dbView = '';
let dbId = '';
let dbQuery = '';
let dbPg = 1;
let dbSort = '';
let dbDesc = true;
let dbFilters = {};
let dbOverview = null;
let dbTok = 0;
let dbSearchTimer = null;
let dbDngSub = 'loot'; // 'loot' | 'quests' inside dungeon detail
let dbT05Data = null;
let dbT05Stage = 4;    // 1 | 2 | 3 | 4 target milestone stage
let dbT05BuyBoe = true;
let dbT05ZeroT0 = false;

const DB_TABS = [
  ['overview', '全库总览', null],
  ['gear', '装备', 'gear'],
  ['items', '物品道具', 'items'],
  ['quests', '任务与任务链', 'quests'],
  ['npcs', 'NPC / 怪物', 'npcs'],
  ['objects', '世界物件', 'objects'],
  ['spells', '法术 / 配方', 'spells'],
  ['sets', '套装大全', 'sets'],
  ['t05', 'T0.5 套装攻略', null],
  ['dungeons', '副本 / 团本', 'dungeons'],
  ['raids', '团本攻略', null],
  ['raid-prices', '金团价格', null],
  ['supplies', '团本物资', null],
  ['factions', '声望阵营', 'factions'],
];

const DB_CAT_USAGE_KEY = 'dbCatUsage';

function dbReadCatUsage() {
  const raw = (typeof stored === 'function') ? stored(DB_CAT_USAGE_KEY, {}) : {};
  const out = {};
  if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
    for (const [k, v] of Object.entries(raw)) {
      if (!v || typeof v !== 'object') continue;
      const clicks = Number(v.clicks) > 0 ? Math.floor(Number(v.clicks)) : 0;
      const lastUsed = Number(v.lastUsed) > 0 ? Math.floor(Number(v.lastUsed)) : 0;
      if (clicks > 0 || lastUsed > 0) out[k] = { clicks, lastUsed };
    }
  }
  return out;
}

let dbCatUsage = dbReadCatUsage();

function dbRecordCatClick(tab) {
  if (!tab || tab === 'overview') return;
  if (!DB_TABS.some(([k]) => k === tab)) return;
  let maxTs = 0;
  for (const v of Object.values(dbCatUsage)) {
    if (v.lastUsed > maxTs) maxTs = v.lastUsed;
  }
  const prev = dbCatUsage[tab] || { clicks: 0, lastUsed: 0 };
  dbCatUsage[tab] = {
    clicks: prev.clicks + 1,
    lastUsed: Math.max(Date.now(), maxTs + 1),
  };
  if (typeof writeLocal === 'function') writeLocal(DB_CAT_USAGE_KEY, dbCatUsage);
}

function dbSortByUsage(list, keyFn) {
  return list
    .map((item, idx) => ({ item, idx, key: keyFn(item) }))
    .sort((a, b) => {
      const ua = dbCatUsage[a.key] || { clicks: 0, lastUsed: 0 };
      const ub = dbCatUsage[b.key] || { clicks: 0, lastUsed: 0 };
      if (ub.clicks !== ua.clicks) return ub.clicks - ua.clicks;
      if (ub.lastUsed !== ua.lastUsed) return ub.lastUsed - ua.lastUsed;
      return a.idx - b.idx;
    })
    .map(x => x.item);
}

function dbCatUsageTitle(tab) {
  const u = dbCatUsage[tab];
  if (!u || !u.clicks) return '';
  const ts = u.lastUsed ? new Date(u.lastUsed).toLocaleString('zh-CN', { hour12: false }) : '';
  return ` title="${esc(`点击 ${u.clicks} 次${ts ? ' · 最近使用 ' + ts : ''}`)}"`;
}

const DB_DUNGEON_KEYS = ['dkind', 'dclass', 'dspec', 'dtop'];
const DB_FILTER_KEYS = [
  'raid', 'boss', 'rp',
  'qual', 'cls', 'sub', 'slot', 'bind', 'stat', 'minLv', 'maxLv', 'src', 'onAh',
  'fac', 'zone', 'chain', 'chainRoot', 'dng', 'rew', 'rep', 'repeat',
  'rank', 'friendly', 'role', 'skind', 'prof', 'classTag', 'setCat', 'side', 'allFac', ...DB_DUNGEON_KEYS,
];

const Q_LABELS = { 0: '粗糙', 1: '普通', 2: '优秀', 3: '精良', 4: '史诗', 5: '传说', 6: '神器' };
const FAC_LABELS = { A: '联盟', H: '部落', N: '中立', alliance: '联盟', horde: '部落', neutral: '中立' };
const SET_CAT_LABELS = { raid_t1: '海加尔峰 T1', pvp: 'PvP 军装', classic: '经典套装' };
const PRIMARY_STAT_IDS = new Set([1, 3, 4, 5, 6, 7, 51, 52, 53, 54, 55, 56]);

function dbStatText(s) {
  if (!s) return '';
  return typeof s === 'string' ? s : (s.text || s.name || '');
}

function dbItemCombatBrief(it, maxStats = 3) {
  const bits = [];
  if (it.dmgMax > 0) bits.push(`${it.dmgMin}-${it.dmgMax}伤害${it.dps > 0 ? ` (${Number(it.dps).toFixed(1)} DPS)` : ''}`);
  else if (it.dps > 0) bits.push(`+${Number(it.dps).toFixed(1)} DPS`);
  if (it.armor > 0) bits.push(`${count(it.armor)}护甲`);
  if (it.stats?.length) {
    bits.push(...it.stats.slice(0, maxStats).map(dbStatText).filter(Boolean));
  }
  return bits.join(' · ');
}

function dbApiArgs(extra = {}) {
  const base = (typeof snap !== 'undefined' && snap) ? { key: snap.key, ts: snap.observedAt } : {};
  if (typeof cfg !== 'undefined' && cfg) {
    if (cfg.fee != null) base.fee = cfg.fee;
    if (cfg.subcraft) base.subcraft = cfg.subcraft;
  }
  return { ...base, ...extra };
}

function dbMatPriceHint(m) {
  if (m.source === 'npc' && m.unitCost != null) return `<small class="db-mat-npc">商人 ${exact(m.unitCost)}</small>`;
  if (m.source === 'subcraft' && m.unitCost != null) return `<small class="db-mat-sub">自制 ${exact(m.unitCost)}</small>`;
  if (m.unitCost != null) return `<small class="up">${exact(m.unitCost)}</small>`;
  if (m.ahLow) return `<small class="up">${exact(m.ahLow)}</small>`;
  if (m.missing) return `<small class="down">缺报价</small>`;
  return '';
}

function dbRenderCraftEconBar(ec) {
  if (!ec) return '';
  if (ec.cost == null) {
    if (!ec.hasMarket) {
      return `<div class="db-cecon"><span class="muted">同步 AH 快照后显示实时制作成本与收益</span></div>`;
    }
    const miss = (ec.missingMats || []).map(m => m.name).slice(0, 3).join('、');
    return `<div class="db-cecon">
      <div><small>制作成本</small><b class="muted">缺料报价</b>${miss ? `<small class="muted">（${esc(miss)}）</small>` : ''}</div>
      ${ec.knownCost > 0 ? `<div><small>已知材料小计</small><b>${exact(ec.knownCost)}</b></div>` : ''}
    </div>`;
  }
  const pCls = ec.profit != null ? (ec.profit > 0 ? 'up' : ec.profit < 0 ? 'down' : '') : 'muted';
  const profTxt = ec.profit != null
    ? `<b class="${pCls}">${signed(ec.profit)}${exact(Math.abs(ec.profit))}</b>${ec.roi != null ? `<small class="${pCls}">${ec.roi > 0 ? '+' : ''}${ec.roi}%</small>` : ''}`
    : `<b class="muted">${esc(ec.exitLabel || '暂无报价')}</b>`;
  const revTxt = ec.revenue != null ? exact(ec.revenue) : (ec.isBop ? '拾取绑定自用' : (ec.exit === 'service' ? '附魔/服务' : '暂无 AH 报价'));
  const subTxt = ec.subcraftSave > 0 ? `<small class="db-mat-sub">含自制省 ${exact(ec.subcraftSave)}</small>` : '';
  const unitTxt = ec.yieldMin > 1 && ec.unitCost != null ? `<small class="muted">单件 ${exact(ec.unitCost)}</small>` : '';
  return `<div class="db-cecon">
    <div><small>制作成本${ec.yieldMin > 1 ? `（×${ec.yieldMin}）` : ''}</small><b>${exact(ec.cost)}</b>${unitTxt}${subTxt}</div>
    <div><small>成品收入（${esc(ec.exitLabel || '估算')}）</small><b>${revTxt}</b></div>
    <div><small>预估净利</small>${profTxt}</div>
  </div>`;
}

function dbRenderCraftSidebar(ec, scrollPrice = 0) {
  if (!ec) return '';
  const head = ec.mode === 'recipe' ? '配方制作成本与收益' : '制作成本与收益';
  if (ec.cost == null) {
    const miss = (ec.missingMats || []).map(m => m.name).slice(0, 3).join('、');
    return `<div class="db-section"><h3>${head}</h3>
      ${!ec.hasMarket ? '<p class="muted">同步拍卖行快照后自动计算制作成本与收益</p>'
        : line('制作成本', `<span class="down">缺料报价（${esc(miss || '未知')}）</span>`) +
          (ec.knownCost > 0 ? line('已知材料小计', exact(ec.knownCost)) : '')}
    </div>`;
  }
  const pCls = ec.profit != null ? color(ec.profit) : 'muted';
  const payback = (ec.mode === 'recipe' && scrollPrice > 0 && ec.profit > 0) ? Math.ceil(scrollPrice / ec.profit) : 0;
  return `<div class="db-section">
    <h3>${head}${ec.prof ? `<small class="muted">${esc(ec.prof)}${ec.skill ? ' ' + ec.skill : ''}</small>` : ''}</h3>
    ${ec.mode === 'recipe' && ec.outputName ? line('制造成品', `<button class="plain" data-db-open="item:${ec.outputId}"><b>${esc(ec.outputName)}</b></button>${ec.yieldMin > 1 ? ' ×' + ec.yieldMin : ''}`) : ''}
    ${line(ec.yieldMin > 1 ? `制作成本（单次 ×${ec.yieldMin}）` : '制作成本', `<b>${exact(ec.cost)}</b>`)}
    ${ec.yieldMin > 1 && ec.unitCost != null ? line('单件制作成本', exact(ec.unitCost)) : ''}
    ${ec.subcraftSave > 0 ? line('直购材料对比', `${exact(ec.directCost)} <small class="up">（自制省 ${exact(ec.subcraftSave)}）</small>`) : ''}
    ${ec.ahLow ? line(`成品 AH 税后（扣 ${ec.feePct}% 税）`, `<b class="up">${exact(ec.ahNet)}</b>`) : ''}
    ${ec.vendorRev > 0 ? line(ec.yieldMin > 1 ? `卖店回收（×${ec.yieldMin}）` : '卖店回收', exact(ec.vendorRev)) : ''}
    ${ec.profit != null
      ? line(`预估净利（${esc(ec.exitLabel)}）`, `<b class="${pCls}">${signed(ec.profit)}${exact(Math.abs(ec.profit))}</b>`) +
        (ec.roi != null ? line('制作收益率', `<b class="${pCls}">${ec.roi > 0 ? '+' : ''}${ec.roi}%</b>`) : '')
      : line('出货说明', `<span class="muted">${esc(ec.exitLabel || '暂无报价')}</span>`)}
    ${payback > 0 ? line('图纸回本周期', `<b>约 ${count(payback)} 次制作</b>`) : ''}
  </div>`;
}

function dbIcon(item, mini = false, extraOpts = {}) {
  const r = { id: item.id, icon: item.icon || item.icon_id || 0, quality: item.quality ?? 1 };
  return pic(r, { mini, ...extraOpts });
}

function dbFacBadge(fac) {
  if (!fac || fac === 'N' || fac === 'neutral') return '<span class="badge fac-N" style="--accent:#8a96a8">中立</span>';
  if (fac === 'A' || fac === 'alliance') return '<span class="badge fac-A" style="--accent:#579df8">联盟</span>';
  if (fac === 'H' || fac === 'horde') return '<span class="badge fac-H" style="--accent:#f18c84">部落</span>';
  if (fac === 'AH') return '<span class="badge fac-N" style="--accent:#52d9af">双阵营友善</span>';
  return '';
}

function dbRankBadge(rank, rankName) {
  if (!rank) return '';
  const cols = { 1: '#edbb70', 2: '#c985ff', 3: '#ff942e', 4: '#6ad4e8' };
  return badge(rankName || '精英', cols[rank] || '#c0cada');
}

function dbParentTabForView(v) {
  if (v === 'item' && dbTab === 'raid-prices') return dbTab;
  return ({ item: 'items', quest: 'quests', npc: 'npcs', object: 'objects', spell: 'spells', set: 'sets', dungeon: 'dungeons', faction: 'factions' })[v] || 'overview';
}

function openDbEntity(type, id, push = true) {
  if (window.hideWowTooltip) hideWowTooltip();
  if (type === 'dungeon' && (page !== 'db' || dbTab !== 'dungeons')) {
    dbTab = 'dungeons';
    dbFilters = {};
    dbQuery = '';
    if (page === 'char' && chData?.profile) {
      dbFilters = {dclass: chData.profile.cls, dspec: chData.profile.activeSpec};
    } else if (page === 'gear') {
      dbFilters = {dclass: ghCls, dspec: ghSpec};
    }
  }
  if (page !== 'db') {
    page = 'db';
    if (typeof syncNavActive === 'function') syncNavActive('db');
    $('title').textContent = pages.db;
    $('highlights').hidden = true;
    $('board').hidden = true;
    $('ledger').hidden = true;
    $('review').hidden = true;
    $('trend').hidden = true;
    $('leveling').hidden = true;
    if ($('gear')) $('gear').hidden = true;
    if ($('talents')) $('talents').hidden = true;
    if ($('keybinds')) $('keybinds').hidden = true;
    if ($('char')) $('char').hidden = true;
    if (typeof ghDispose3D === 'function') ghDispose3D();
    if (typeof chDispose3D === 'function') chDispose3D();
    $('db').hidden = false;
  }
  dbView = type;
  dbId = String(id);
  dbDngSub = 'loot';
  if (push) dbRecordCatClick(dbParentTabForView(type));
  if (push) syncHash('push');
  renderDb();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function switchDbTab(tab, opts = {}) {
  if (window.hideWowTooltip) hideWowTooltip();
  dbTab = tab || 'overview';
  if (opts.track !== false) dbRecordCatClick(dbTab);
  dbView = '';
  dbId = '';
  dbPg = 1;
  dbSort = opts.sort || '';
  dbDesc = opts.desc !== undefined ? opts.desc : true;
  dbFilters = opts.filters ? { ...opts.filters } : {};
  if (opts.q !== undefined) dbQuery = opts.q;
  if (opts.push !== false) syncHash('push');
  renderDb();
}

function renderDbShell() {
  const counts = dbOverview?.counts || {};
  const activeTab = dbView ? dbParentTabForView(dbView) : dbTab;
  const prices = activeTab === 'raid-prices';
  const orderedTabs = [DB_TABS[0], ...dbSortByUsage(DB_TABS.slice(1), t => t[0])];
  return `<div class="box db-top">
    <div class="db-search-row">
      <label class="search db-omni">${icon('search')}<input id="dbOmniInput" type="search" value="${esc(dbQuery)}" placeholder="${prices ? '搜索装备、信物、部位、副本、首领或物品 ID' : '搜索全库：物品、装备、任务、任务链、NPC、副本、套装、法术或 ID（支持空格多词，如 雷霆 剑）'}" autocomplete="off"></label>
      <button id="dbOmniGo" class="gold">${prices ? '查金团价' : '搜索全库'}</button>
      <button id="dbOmniReset" class="plain" ${dbQuery || Object.keys(dbFilters).length ? '' : 'hidden'}>清空</button>
    </div>
    <div class="db-tabs">${orderedTabs.map(([k, lbl, ck]) => {
      const cnt = ck && counts[ck] != null ? `<small>${count(counts[ck])}</small>` : (k === 't05' ? '<small>9职业</small>' : '');
      return `<button class="db-tab ${activeTab === k ? 'active' : ''}" data-db-tab="${k}"${dbCatUsageTitle(k)}>${lbl}${cnt}</button>`;
    }).join('')}</div>
  </div><div id="dbBody"></div>`;
}

function wireDbShell() {
  const inp = $('dbOmniInput');
  if (inp) {
    inp.onkeydown = e => {
      if (e.key === 'Enter') {
        e.preventDefault();
        clearTimeout(dbSearchTimer);
        dbQuery = inp.value.trim();
        dbView = '';
        dbId = '';
        if (['t05', 'raids', 'supplies'].includes(dbTab) && dbQuery) dbTab = 'overview';
        dbPg = 1;
        syncHash('push');
        renderDb();
      }
    };
    inp.oninput = () => {
      clearTimeout(dbSearchTimer);
      dbSearchTimer = setTimeout(() => {
        const next = inp.value.trim();
        if (next === dbQuery && !dbView) return;
        dbQuery = next;
        if (dbView) { dbView = ''; dbId = ''; }
        if (['t05', 'raids', 'supplies'].includes(dbTab) && dbQuery) {
          dbTab = 'overview';
          dbPg = 1;
          syncHash('replace');
          renderDb();
          return;
        }
        dbPg = 1;
        syncHash('replace');
        loadDbContent();
      }, 260);
    };
  }
  if ($('dbOmniGo')) {
    $('dbOmniGo').onclick = () => {
      dbQuery = $('dbOmniInput')?.value.trim() || '';
      dbView = '';
      dbId = '';
      if (['t05', 'raids', 'supplies'].includes(dbTab) && dbQuery) dbTab = 'overview';
      dbPg = 1;
      syncHash('push');
      renderDb();
    };
  }
  if ($('dbOmniReset')) {
    $('dbOmniReset').onclick = () => {
      dbQuery = '';
      dbFilters = {};
      dbView = '';
      dbId = '';
      dbPg = 1;
      syncHash('push');
      renderDb();
    };
  }
}

async function renderDb() {
  const box = $('db');
  if (!box) return;
  if (!dbOverview) {
    box.innerHTML = renderDbShell();
    wireDbShell();
    $('dbBody').innerHTML = `<div class="box">${empty('正在加载魔兽世界无限服本地全库索引…')}</div>`;
    try {
      dbOverview = await api('db/overview', dbApiArgs());
      if (page !== 'db') return;
    } catch (e) {
      if (page === 'db') $('dbBody').innerHTML = `<div class="box">${empty('数据库加载失败：' + esc(e.message))}</div>`;
      return;
    }
  }
  box.innerHTML = renderDbShell();
  wireDbShell();
  await loadDbContent();
}

// Older running servers expose token links only in class-filtered raid loot.
const dbRaidExchanges = new Map();
function dbRaidLinks(raid, cls) {
  const key = raid + ':' + cls;
  if (!dbRaidExchanges.has(key)) {
    const request = api('db/detail', {type: 'dungeon', id: raid, dclass: cls}).then(r =>
      r.bosses.flatMap(b => b.items.filter(t => t.exchanges?.length))
    ).catch(err => { dbRaidExchanges.delete(key); throw err; });
    dbRaidExchanges.set(key, request);
  }
  return dbRaidExchanges.get(key);
}
async function legacyRaidExchanges(d) {
  if (d.type !== 'item' || d.exchanges || !dbOverview?.dungeonClasses?.length) return;
  const raids = ['hyjal_summit', 'onyxias_lair', 'barrow_deeps'];
  const raid = d.dungeonLoot?.find(x => raids.includes(x.dungeonId))?.dungeonId;
  const piece = d.itemSet?.category === 'raid_t1';
  if (!piece && (!raid || d.item.invType)) return;
  const {rows: sets} = await api('db/list', {tab: 'sets', setCat: 'raid_t1', perPage: 60});
  if (piece) {
    const cls = sets.find(s => s.id === d.item.setId)?.classTag;
    if (!cls) return;
    const tokens = (await Promise.all(raids.map(r => dbRaidLinks(r, cls)))).flat();
    d.exchangeTokens = tokens.filter(t => t.exchanges.some(g => g.id === d.item.id))
      .map(t => ({...t, className: ''}));
    return;
  }
  const tokens = (await Promise.all(dbOverview.dungeonClasses.map(c => dbRaidLinks(raid, c.id)))).flat();
  const ids = tokens.filter(t => t.id === d.item.id).flatMap(t => t.exchanges.map(g => g.id));
  if (!ids.length) return;
  const {items} = await api('gear/resolve', {ids: ids.join(',')});
  d.exchanges = sets.flatMap(s => ids.filter(i => items[i]?.setId === s.id).map(i =>
    ({...items[i], className: s.className, spec: s.spec, setName: s.name})));
}

async function loadDbContent(keepDungeon = false) {
  dbDispose3D();
  const tok = ++dbTok;
  const body = $('dbBody');
  if (!body) return;
  if ($('dbOmniReset')) $('dbOmniReset').hidden = !dbQuery && !Object.keys(dbFilters).length;
  // Keep the controls in place on small screens while the filtered drops load.
  if (keepDungeon) body.querySelector('.dg-filter')?.setAttribute('inert', '');
  if (dbView && dbId) {
    if (!keepDungeon) body.innerHTML = `<div class="box">${empty('正在读取详情…')}</div>`;
    try {
      const res = await api('db/detail', dbApiArgs({ type: dbView, id: dbId, ...(dbView === 'dungeon' ? dbFilters : dbView === 'spell' && dbFilters.fac ? {fac: dbFilters.fac} : {}) }));
      if (tok !== dbTok || page !== 'db') return;
      try { await legacyRaidExchanges(res); } catch (err) { console.warn('无法读取团本兑换信息', err); }
      if (tok !== dbTok || page !== 'db') return;
      renderDbDetail(res);
    } catch (e) {
      if (tok === dbTok) body.innerHTML = `<div class="box">${empty('未找到对应记录：' + esc(e.message) + '<br><button data-db-tab="overview">返回数据库首页</button>')}</div>`;
    }
    return;
  }
  if (dbTab === 'overview') {
    if (dbQuery) {
      body.innerHTML = `<div class="box">${empty('正在全库检索 “' + esc(dbQuery) + '”…')}</div>`;
      try {
        const res = await api('db/search', dbApiArgs({ q: dbQuery, limit: 10 }));
        if (tok !== dbTok || page !== 'db') return;
        renderDbOmniResults(res);
      } catch (e) {
        if (tok === dbTok) body.innerHTML = `<div class="box">${empty('检索失败：' + esc(e.message))}</div>`;
      }
    } else {
      // Refresh featured gear AH quotes silently if snap loaded
      renderDbOverview(dbOverview);
    }
    return;
  }
  if (dbTab === 'raids') {
    await loadRaidGuide(tok, body);
    return;
  }
  if (dbTab === 'raid-prices') {
    renderRaidPrices(body);
    return;
  }
  if (dbTab === 'supplies') {
    await loadRaidSupplies(tok, body);
    return;
  }
  if (dbTab === 't05') {
    body.innerHTML = `<div class="box">${empty('正在计算全职业 T0.5 升级路线与实时花费…')}</div>`;
    try {
      const req = dbApiArgs(dbFilters.fac ? { fac: dbFilters.fac } : {});
      const res = await api('db/t05', req);
      if (tok !== dbTok || page !== 'db') return;
      dbT05Data = res;
      renderDbT05(res);
    } catch (e) {
      if (tok === dbTok) body.innerHTML = `<div class="box">${empty('T0.5 攻略加载失败：' + esc(e.message))}</div>`;
    }
    return;
  }
  if (!keepDungeon) {
    body.innerHTML = `<div class="box">${renderDbFilters(dbTab)}${empty('正在查询…')}</div>`;
    wireDbFilters();
  }
  try {
    const req = dbApiArgs({ tab: dbTab, pg: dbPg, perPage: 25, q: dbQuery, sort: dbSort, desc: dbDesc ? '1' : '0', ...dbFilters });
    const res = await api('db/list', req);
    if (tok !== dbTok || page !== 'db') return;
    renderDbList(res);
  } catch (e) {
    if (tok === dbTok) body.innerHTML = `<div class="box">${empty('查询失败：' + esc(e.message))}</div>`;
  }
}

function renderDbOverview(ov) {
  const c = ov.counts || {};
  const f = ov.featured || {};
  const presets = [
    ['史诗 / 传说装备', 'gear', { qual: '4' }],
    ['武器库', 'gear', { cls: '2' }],
    ['当前 AH 在售装备', 'gear', { onAh: '1' }],
    ['经典长任务链', 'quests', { chainRoot: '1' }],
    ['副本专属任务', 'quests', { dng: '1' }],
    ['无限服新增副本', 'dungeons', { dkind: 'new' }],
    ['海加尔峰 T1 套装', 'sets', { setCat: 'raid_t1' }],
    ['PvP 荣誉军装', 'sets', { setCat: 'pvp' }],
    ['稀有精英怪物', 'npcs', { rank: '2' }],
    ['世界首领 / Boss', 'npcs', { rank: '3' }],
    ['专业制作配方', 'spells', { skind: 'recipe' }],
    ['9 职业技能书', 'spells', { skind: 'class' }],
  ];
  const kpis = [
    ['gear', '武器与护甲', c.gear, '按部位/品质/属性筛选'],
    ['items', '全部物品道具', c.items, '消耗品/材料/图纸/任务物'],
    ['quests', '任务与任务链', c.quests, `含 ${count(c.chains || 0)} 条完整任务链`],
    ['npcs', 'NPC 与怪物', c.npcs, '3D 模型、刷新地图、掉落与任务'],
    ['objects', '世界物件', c.objects, '宝箱/矿脉/草药/交互物'],
    ['spells', '法术与配方', c.spells, `含 ${count(c.recipes || 0)} 项制作配方`],
    ['sets', '套装大全', c.sets, '经典 / T1 / PvP 套装'],
    ['t05', '全职业 T0.5 攻略', 9, '获取路线 · 耗时 · 实时估价'],
    ['dungeons', '副本与团本', c.dungeons, 'Boss 掉落 + 副本任务'],
    ['factions', '声望与阵营', c.factions, '阶段奖励 + 军需官'],
  ];
  const sortedPresets = dbSortByUsage([
    { kind: 'tab', tab: 't05', lbl: '全职业 T0.5 套装攻略', gold: true },
    ...presets.map(([lbl, tab, flt], idx) => ({ kind: 'preset', tab, lbl, idx })),
  ], x => x.tab);
  const sortedKpis = dbSortByUsage(kpis, k => k[0]);
  const overviewSections = dbSortByUsage([
    {
      tab: 'quests',
      html: `<div class="db-sec-head"><h3>经典长任务链精选</h3><button class="plain" data-db-preset="3">查看全部任务链 ${icon('go')}</button></div>
    <div class="db-grid">${(f.chains || []).map(ch => `
      <button class="db-card" data-db-open="quest:${ch.id}">
        <div class="db-card-top"><span class="db-card-title">${esc(ch.name)}</span>${badge(ch.chainLen + ' 步链', '#edbb70')}</div>
        <div class="db-card-sub">${dbFacBadge(ch.faction)}<span>${esc(ch.zone || '未知区域')}</span><span>等级 ${ch.lv || '—'}</span><span>#${ch.id}</span></div>
      </button>`).join('')}</div>`,
    },
    {
      tab: 'dungeons',
      html: `<div class="db-sec-head"><h3>副本与团队副本（含无限服新增）</h3><button class="plain" data-db-tab="dungeons">全部 ${count(c.dungeons || 0)} 个副本 ${icon('go')}</button></div>
    <div class="db-grid">${(f.dungeons || []).map(d => `
      <button class="db-card" data-db-open="dungeon:${esc(d.id)}">
        <div class="db-card-top"><span class="db-card-title">${esc(d.name)}</span>
          ${d.isRaid ? badge('团本', '#c985ff') : ''}${d.isNew ? badge('无限服新增', '#52d9af') : ''}</div>
        <div class="db-card-sub"><span>Lv ${d.levelMin}–${d.levelMax}</span><span>${esc(d.zone)}</span><span>${d.bossCount} 首领 · ${d.dropCount} 掉落</span></div>
      </button>`).join('')}</div>`,
    },
    {
      tab: 'gear',
      html: `<div class="db-sec-head"><h3>传说与高装等史诗装备</h3><button class="plain" data-db-preset="0">浏览全部史诗装备 ${icon('go')}</button></div>
    <div class="db-grid">${(f.gear || []).map(it => {
      const brief = dbItemCombatBrief(it, 3);
      return `<button class="db-card" data-db-open="item:${it.id}">
        <div class="db-card-top">${dbIcon(it)}<div style="min-width:0;flex:1"><div class="db-card-title q${it.quality}">${esc(it.name)}</div>
          <div class="db-card-sub"><span>${esc(it.slot || it.className)}</span><span>装等 ${it.ilvl}</span>${it.ahLow ? `<span class="up">AH ${exact(it.ahLow)}</span>` : ''}</div></div></div>
        ${brief ? `<small class="db-brief-stats">${esc(brief)}</small>` : ''}
        ${it.gearSrc ? `<small class="muted">${esc(it.gearSrc.replace(/\|/g, ' · '))}</small>` : ''}
        ${dbExchangeCost(it)}
      </button>`;
    }).join('')}</div>`,
    },
    {
      tab: 'sets',
      html: `<div class="db-sec-head"><h3>海加尔峰 T1 职业套装</h3><button class="plain" data-db-preset="6">查看全部套装 ${icon('go')}</button></div>
    <div class="db-grid">${(f.sets || []).map(st => `
      <button class="db-card" data-db-open="set:${st.id}">
        <div class="db-card-top"><span class="db-card-title q4">${esc(st.name)}</span>${badge(st.armor || '套装', '#c985ff')}</div>
        <div class="db-card-sub"><span>${esc(st.spec || '')}</span><span>${esc(st.sourceNote || '')}</span></div>
      </button>`).join('')}</div>`,
    },
  ], s => s.tab);
  $('dbBody').innerHTML = `
    <div class="box" style="padding:14px 18px;margin-bottom:18px">
      <div class="db-presets"><small style="color:var(--gold);font-weight:600;margin-right:4px">快捷入口</small>
      ${sortedPresets.map(p => p.kind === 'tab'
        ? `<button class="db-preset db-preset-gold" data-db-tab="${p.tab}"${dbCatUsageTitle(p.tab)}>${esc(p.lbl)}</button>`
        : `<button class="db-preset" data-db-preset="${p.idx}"${dbCatUsageTitle(p.tab)}>${esc(p.lbl)}</button>`).join('')}
      </div>
    </div>
    <div class="db-kpis">${sortedKpis.map(([tab, lbl, val, sub]) => `
      <button class="db-kpi" data-db-tab="${tab}"${dbCatUsageTitle(tab)}><small>${lbl}</small><strong>${count(val || 0)}</strong><span>${sub}</span></button>`).join('')}</div>
    ${overviewSections.map(s => s.html).join('')}`;

  $('dbBody').querySelectorAll('[data-db-preset]').forEach(btn => {
    btn.onclick = () => {
      const [, tab, flt] = presets[+btn.dataset.dbPreset];
      switchDbTab(tab, { filters: flt, q: '' });
    };
  });
}

function renderDbOmniResults(res) {
  const g = res.groups || {};
  const specs = [
    ['items', 'items', '物品与装备', r => `<button class="db-srow" data-db-open="item:${r.id}">
      <div class="db-srow-l">${dbIcon(r, true)}<div style="min-width:0"><div class="nm q${r.quality}">${esc(r.name)}</div>
      <small>${esc([r.slot || r.className, r.subName, r.ilvl ? '装等 ' + r.ilvl : '', r.gearSrc?.replace(/\|/g, ' · ')].filter(Boolean).join(' · '))}</small>${dbExchangeCost(r)}</div></div>
      <div class="db-srow-r">${r.ahLow ? `<span class="up">${exact(r.ahLow)}</span>` : '#' + r.id}</div></button>`],
    ['quests', 'quests', '任务与任务链', r => `<button class="db-srow" data-db-open="quest:${r.id}">
      <div class="db-srow-l"><div style="min-width:0"><div class="nm">${esc(r.name)} ${r.chainLen >= 2 ? badge(r.chainLen + '步链', '#edbb70') : ''}</div>
      <small>${esc([r.zone, r.lv ? 'Lv ' + r.lv : '', r.xp ? count(r.xp) + ' XP' : ''].filter(Boolean).join(' · '))}</small></div></div>
      <div class="db-srow-r">${dbFacBadge(r.faction)}</div></button>`],
    ['dungeons', 'dungeons', '副本与团本', r => `<button class="db-srow" data-db-open="dungeon:${esc(r.id)}">
      <div class="db-srow-l"><div style="min-width:0"><div class="nm">${esc(r.name)} ${r.isRaid ? badge('团本', '#c985ff') : ''}${r.isNew ? badge('新增', '#52d9af') : ''}</div>
      <small>${esc(r.zone)} · Lv ${r.levelMin}–${r.levelMax}</small></div></div>
      <div class="db-srow-r">${r.bossCount} 首领</div></button>`],
    ['npcs', 'npcs', 'NPC 与怪物', r => `<button class="db-srow" data-db-open="npc:${r.id}">
      <div class="db-srow-l"><div style="min-width:0"><div class="nm">${esc(r.name)} ${dbRankBadge(r.rank, r.rankName)}</div>
      <small>${esc([r.subname, r.zone, r.maxLv ? 'Lv ' + (r.minLv && r.minLv !== r.maxLv ? r.minLv + '–' + r.maxLv : r.maxLv) : ''].filter(Boolean).join(' · '))}</small></div></div>
      <div class="db-srow-r">#${r.id}</div></button>`],
    ['sets', 'sets', '套装', r => `<button class="db-srow" data-db-open="set:${r.id}">
      <div class="db-srow-l"><div style="min-width:0"><div class="nm q4">${esc(r.name)}</div>
      <small>${esc([r.className, r.spec, r.pieces + ' 件套', r.sourceNote].filter(Boolean).join(' · '))}</small></div></div>
      <div class="db-srow-r">#${r.id}</div></button>`],
    ['spells', 'spells', '法术与配方', r => `<button class="db-srow" data-db-open="spell:${r.id}">
      <div class="db-srow-l"><div style="min-width:0"><div class="nm">${esc(r.name)}${r.subtext ? ' <small>(' + esc(r.subtext) + ')</small>' : ''}</div>
      <small>${esc([r.prof ? r.prof + (r.skill ? ' ' + r.skill : '') : '', craftPerRun(r), r.className, r.learnLv ? r.learnLv + '级学' : ''].filter(Boolean).join(' · ') || '法术 #' + r.id)}</small></div></div>
      <div class="db-srow-r">${r.isRecipe ? badge('配方', '#f3be70') : r.isClassSpell ? badge('技能', '#6ad4e8') : '#' + r.id}</div></button>`],
    ['objects', 'objects', '世界物件与道具', r => `<button class="db-srow" data-db-open="object:${r.id}">
      <div class="db-srow-l"><div style="min-width:0"><div class="nm">${esc(r.name)}</div>
      <small>${esc(r.zone || '未知区域')}</small></div></div>
      <div class="db-srow-r">${r.hasDrops ? '可拾取' : r.hasQuests ? '任务物件' : '#' + r.id}</div></button>`],
    ['factions', 'factions', '声望与阵营', r => `<button class="db-srow" data-db-open="faction:${r.id}">
      <div class="db-srow-l"><div style="min-width:0"><div class="nm">${esc(r.name)}</div>
      <small>${esc(r.grpLabel)}${r.desc ? ' · ' + esc(r.desc.slice(0, 48)) : ''}</small></div></div>
      <div class="db-srow-r">${dbFacBadge(r.side)}</div></button>`],
  ];
  const cards = dbSortByUsage(specs.filter(([k]) => (g[k] || []).length > 0), s => s[1]).map(([k, tab, title, rowFn]) => `
    <section class="box db-sgroup">
      <div class="db-sgroup-head"><h3>${title}（${g[k].length}${g[k].length >= 10 ? '+' : ''}）</h3>
        <button class="plain" data-db-more="${tab}">深入筛选 ${icon('go')}</button></div>
      ${g[k].map(rowFn).join('')}
    </section>`);
  $('dbBody').innerHTML = cards.length
    ? `<div class="db-search-grid">${cards.join('')}</div>`
    : `<div class="box">${empty('没有找到与 “' + esc(res.q) + '” 匹配的物品、任务、NPC、副本或法术')}</div>`;
  $('dbBody').querySelectorAll('[data-db-more]').forEach(b => {
    b.onclick = () => switchDbTab(b.dataset.dbMore, { q: dbQuery });
  });
}

function renderDbFilters(tab) {
  const fc = dbOverview?.facets || {};
  const f = dbFilters;
  const selOpt = (id, label, list, cur) =>
    `<label>${label}<select data-dbf="${id}">${opt('', '全部', !cur)}${list.map(([v, l]) => opt(String(v), l, String(cur || '') === String(v))).join('')}</select></label>`;
  const chk = (id, label) =>
    `<label class="db-check"><input type="checkbox" data-dbchk="${id}" ${f[id] === '1' ? 'checked' : ''}><span>${label}</span></label>`;

  if (tab === 'gear' || tab === 'items') {
    const quals = [[5, '传说 (橙)'], [4, '史诗 (紫)'], [3, '精良 (蓝)'], [2, '优秀 (绿)'], [1, '普通 (白)'], [0, '粗糙 (灰)']];
    const binds = [[1, '拾取绑定'], [2, '装备绑定'], [3, '使用绑定'], [4, '任务物品']];
    const srcs = [['drop', '有怪物/首领掉落'], ['quest', '任务奖励/关联'], ['vendor', '商人出售'], ['craft', '专业制造'], ['set', '属于套装'], ['startq', '可触发任务']];
    const clsList = tab === 'gear' ? [[2, '武器'], [4, '护甲']] : (fc.classes || []);
    return `<div class="db-filters">
      ${selOpt('qual', '品质', quals, f.qual)}
      ${selOpt('cls', '分类', clsList, f.cls)}
      ${tab === 'gear' ? selOpt('slot', '部位', fc.slots || [], f.slot) : ''}
      ${tab === 'gear' ? selOpt('stat', '属性', fc.stats || [], f.stat) : ''}
      ${selOpt('bind', '绑定', binds, f.bind)}
      ${selOpt('src', '来源/用途', srcs, f.src)}
      <label>需求等级<div class="flex" style="gap:4px"><input type="number" data-dbf="minLv" min="0" max="60" placeholder="最低" value="${esc(f.minLv || '')}"><input type="number" data-dbf="maxLv" min="0" max="60" placeholder="最高" value="${esc(f.maxLv || '')}"></div></label>
      ${chk('onAh', '仅看 AH 在售')}
    </div>`;
  }
  if (tab === 'quests') {
    const facs = [['A', '联盟'], ['H', '部落'], ['N', '中立 / 双阵营']];
    const zones = (fc.questZones || []).map(([id, nm, c]) => [id, `${nm} (${c})`]);
    return `<div class="db-filters">
      ${selOpt('fac', '阵营', facs, f.fac)}
      ${selOpt('zone', '地区 / 分类', zones, f.zone)}
      <label>任务等级<div class="flex" style="gap:4px"><input type="number" data-dbf="minLv" min="0" max="65" placeholder="最低" value="${esc(f.minLv || '')}"><input type="number" data-dbf="maxLv" min="0" max="65" placeholder="最高" value="${esc(f.maxLv || '')}"></div></label>
      ${chk('chain', '仅任务链')}
      ${chk('chainRoot', '仅看链起点')}
      ${chk('dng', '副本任务')}
      ${chk('rew', '含物品奖励')}
      ${chk('rep', '含声望奖励')}
      ${chk('repeat', '可重复')}
    </div>`;
  }
  if (tab === 'npcs') {
    const zones = (fc.npcZones || []).map(([id, nm, c]) => [id, `${nm} (${c})`]);
    const fr = [['A', '联盟友善'], ['H', '部落友善'], ['AH', '双阵营友善'], ['hostile', '敌对怪物']];
    const roles = [['drops', '有物品掉落'], ['vendors', '商人出售'], ['quests', '发布/交付任务']];
    return `<div class="db-filters">
      ${selOpt('rank', '级别', fc.ranks || [], f.rank)}
      ${selOpt('zone', '地区', zones, f.zone)}
      ${selOpt('friendly', '阵营倾向', fr, f.friendly)}
      ${selOpt('role', '功能', roles, f.role)}
    </div>`;
  }
  if (tab === 'objects') {
    return `<div class="db-filters">
      ${selOpt('role', '类型', [['drops', '可拾取 / 宝箱 / 矿草'], ['quests', '可接/可交任务物件']], f.role)}
    </div>`;
  }
  if (tab === 'spells') {
    return `<div class="db-filters">
      <label>学习阵营<select data-dbf="fac">${opt('', '默认阵营', !f.fac)}${opt('H', '部落', f.fac === 'H')}${opt('A', '联盟', f.fac === 'A')}</select></label>
      ${selOpt('skind', '类别', [['recipe', '专业制作配方'], ['class', '职业技能书']], f.skind)}
      ${selOpt('prof', '专业', (fc.profs || []).map(p => [p, p]), f.prof)}
      ${selOpt('classTag', '职业', fc.classTags || [], f.classTag)}
    </div>`;
  }
  if (tab === 'sets') {
    return `<div class="db-filters">
      ${selOpt('setCat', '套装来源', [['raid_t1', '海加尔峰 T1'], ['pvp', 'PvP 军装'], ['classic', '经典地下城/团本/世界']], f.setCat)}
      ${selOpt('classTag', '职业', fc.classTags || [], f.classTag)}
    </div>`;
  }
  if (tab === 'dungeons') return renderDungeonFilters(false);
  if (tab === 'factions') {
    return `<div class="db-filters">
      ${selOpt('side', '阵营', [['alliance', '联盟'], ['horde', '部落'], ['neutral', '中立']], f.side)}
      ${chk('allFac', '含全部游戏底层阵营')}
    </div>`;
  }
  return '';
}

function wireDbFilters() {
  const wrap = $('dbBody');
  if (!wrap) return;
  wrap.querySelectorAll('[data-dclass], [data-dspec]').forEach(el => {
    el.onclick = () => {
      const {dclass, dspec} = el.dataset;
      if (dclass !== undefined) {
        if (dclass) dbFilters.dclass = dclass;
        else { delete dbFilters.dclass; delete dbFilters.dtop; }
        delete dbFilters.dspec;
      } else if (dspec) dbFilters.dspec = dspec;
      else delete dbFilters.dspec;
      dbPg = 1;
      syncHash('push');
      loadDbContent(true);
    };
  });
  wrap.querySelectorAll('[data-dbf]').forEach(el => {
    el.onchange = () => {
      const k = el.dataset.dbf, v = el.value.trim();
      if (v) dbFilters[k] = v; else delete dbFilters[k];
      dbPg = 1;
      syncHash('push');
      loadDbContent(DB_DUNGEON_KEYS.includes(k));
    };
  });
  wrap.querySelectorAll('[data-dbchk]').forEach(el => {
    el.onchange = () => {
      const k = el.dataset.dbchk;
      if (el.checked) dbFilters[k] = '1'; else delete dbFilters[k];
      dbPg = 1;
      syncHash('push');
      loadDbContent();
    };
  });
}

function dbPagination(total, pg, perPage) {
  const totalPages = Math.max(1, Math.ceil(total / perPage));
  const first = Math.max(1, Math.min(pg - 2, totalPages - 4));
  const nums = Array.from({ length: Math.min(totalPages, 5) }, (_, i) => first + i);
  return `<div class="db-foot"><span>共 ${count(total)} 条记录 · 第 ${pg} / ${totalPages} 页</span>
    <div class="pages">
      <button data-db-pg="${pg - 1}" ${pg <= 1 ? 'disabled' : ''} aria-label="上一页">${icon('back')}</button>
      ${nums.map(n => `<button data-db-pg="${n}" class="${pg === n ? 'active' : ''}">${n}</button>`).join('')}
      <button data-db-pg="${pg + 1}" ${pg >= totalPages ? 'disabled' : ''} aria-label="下一页">${icon('go')}</button>
    </div></div>`;
}

function dbSortTh(k, label, cls = '') {
  const active = dbSort === k;
  return `<th class="${cls}"><button class="sort ${active ? 'active' : ''}" data-db-sort="${k}">${label}${icon(active ? (dbDesc ? 'down' : 'up') : 'sort')}</button></th>`;
}

function renderDbList(res) {
  const tab = res.tab, rows = res.rows || [];
  const fltHtml = renderDbFilters(tab);
  let mainHtml = '';

  if (tab === 'dungeons') {
    const selected = dbFilters.dclass;
    mainHtml = rows.length
      ? `<div class="dg-list">
          ${selected ? `<div class="dg-summary"><strong>${rows.length} 个副本</strong>按匹配掉落件数排序，同一物品在每个副本内只计一次</div>` : ''}
          <div class="db-grid">${rows.map(d => `
          <button class="db-card" data-db-open="dungeon:${esc(d.id)}">
            <div class="db-card-top"><span class="db-card-title">${esc(d.name)}</span>
              ${d.isRaid ? badge('团本', '#c985ff') : badge('地下城', '#88b5ff')}${d.isNew ? badge('无限服新增', '#52d9af') : ''}</div>
            <div class="db-card-sub"><span>推荐 Lv ${d.levelMin}–${d.levelMax}</span><span>${esc(d.zone)}</span></div>
            <div class="db-card-sub"><span>${d.bossCount} 首领</span><span>${d.dropCount} 件掉落</span><span>${d.questCount} 个副本任务</span></div>
            ${selected ? `<div class="dg-hits"><div><b>${d.matchCount} 件匹配</b>${!dbFilters.dtop ? `<small>${d.rankedCount} 件进前 10</small>` : ''}</div>
              <div class="db-icons-row">${d.preview.map(dungeonPreview).join('')}</div></div>` : ''}
          </button>`).join('')}</div></div>`
      : empty(selected ? '没有符合条件的副本，可切换配装阶段或天赋' : '没有符合条件的副本');
    $('dbBody').innerHTML = `<div class="box">${fltHtml}${mainHtml}</div>`;
    wireDbFilters();
    return;
  }

  if (!rows.length) {
    $('dbBody').innerHTML = `<div class="box">${fltHtml}${empty('没有符合条件的记录')}</div>`;
    wireDbFilters();
    return;
  }

  if (tab === 'gear' || tab === 'items') {
    mainHtml = `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>物品</th><th>类型 / 部位</th>${dbSortTh('ilvl', '装等')}${dbSortTh('reqLv', '需级')}
      <th>属性 / 来源</th><th>AH 最低价</th>${dbSortTh('sell', '卖店价', 'optional')}
    </tr></thead><tbody>${rows.map(r => {
      const sub = [r.slot || r.className, r.subName, r.bonding].filter(Boolean).join(' · ');
      const brief = dbItemCombatBrief(r, 3);
      const srcTxt = r.gearSrc ? r.gearSrc.replace(/\|/g, ' · ') : '';
      return `<tr tabindex="0" data-db-open="item:${r.id}">
        <td><div class="item">${dbIcon(r)}<div><div class="name q${r.quality}" title="${esc(r.name)}">${esc(r.name)}</div><small>#${r.id}${r.nameEn ? ' · ' + esc(r.nameEn) : ''}</small></div></div></td>
        <td>${esc(sub || '—')}</td>
        <td class="num">${r.ilvl || '—'}</td>
        <td class="num">${r.reqLv || '—'}</td>
        <td style="text-align:left;max-width:290px">
          ${brief ? `<div class="db-brief-stats" title="${esc(brief)}">${esc(brief)}</div>` : ''}
          ${srcTxt ? `<small class="muted" style="display:block;overflow:hidden;text-overflow:ellipsis">${esc(srcTxt)}</small>` : (!brief && !r.exchangeCost ? '<span class="muted">—</span>' : '')}
          ${dbExchangeCost(r)}
        </td>
        <td class="num">${r.ahLow ? `<span class="up">${cash(r.ahLow)}</span><small class="subnum">${count(r.ahUnits)} 件</small>` : '<span class="muted">—</span>'}</td>
        <td class="num optional">${r.noVendorValue ? '不可卖店' : r.sell ? cash(r.sell) : '—'}</td>
      </tr>`;
    }).join('')}</tbody></table></div>`;
  } else if (tab === 'quests') {
    mainHtml = `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>任务名称</th><th>阵营</th><th>地区 / 分类</th>${dbSortTh('lv', '等级')}${dbSortTh('chain', '任务链')}${dbSortTh('xp', '经验', 'optional')}
    </tr></thead><tbody>${rows.map(r => {
      const tags = [
        r.isDungeon ? badge('副本', '#88b5ff') : '',
        r.hasRewards ? badge('含奖励', '#52d9af') : '',
        r.hasRep ? badge('声望', '#edbb70') : '',
        r.repeatable ? badge('可重复', '#c0cada') : '',
        ...(r.classes || []).map(c => badge(c, '#c985ff')),
      ].join('');
      return `<tr class="journal-row" tabindex="0" data-db-open="quest:${r.id}">
        <td><div class="name" title="${esc(r.name)}">${esc(r.name)}</div><small>#${r.id}${tags ? ' ' + tags : ''}</small></td>
        <td>${dbFacBadge(r.faction)}</td>
        <td>${esc(r.zone || '—')}</td>
        <td class="num">${r.lv || '—'}${r.reqLv ? `<small class="subnum">需 ${r.reqLv} 级</small>` : ''}</td>
        <td class="num">${r.chainLen >= 2 ? badge(r.chainLen + ' 步链', '#edbb70') : '<span class="muted">单任务</span>'}</td>
        <td class="num optional">${r.xp ? count(r.xp) : '—'}</td>
      </tr>`;
    }).join('')}</tbody></table></div>`;
  } else if (tab === 'npcs') {
    mainHtml = `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>NPC / 怪物名称</th><th>级别</th>${dbSortTh('lv', '等级')}<th>所在地区</th><th>阵营</th><th>功能</th>
    </tr></thead><tbody>${rows.map(r => {
      const lv = r.maxLv ? (r.minLv && r.minLv !== r.maxLv ? `${r.minLv}–${r.maxLv}` : String(r.maxLv)) : '—';
      const fns = [r.hasDrops ? '掉落' : '', r.hasVendors ? '商人' : '', r.hasQuests ? '任务' : ''].filter(Boolean).join(' · ') || '—';
      return `<tr tabindex="0" data-db-open="npc:${r.id}">
        <td><div class="name">${esc(r.name)}</div><small>#${r.id}${r.subname ? ' · &lt;' + esc(r.subname) + '&gt;' : ''}</small></td>
        <td>${dbRankBadge(r.rank, r.rankName) || '<span class="muted">普通</span>'}</td>
        <td class="num">${lv}</td>
        <td>${esc(r.zone || '—')}</td>
        <td>${r.friendly ? dbFacBadge(r.friendly) : '<span class="muted">敌对</span>'}</td>
        <td><small>${esc(fns)}</small></td>
      </tr>`;
    }).join('')}</tbody></table></div>`;
  } else if (tab === 'objects') {
    mainHtml = `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>物件名称</th><th>英文名</th><th>所在地区</th><th>用途</th>
    </tr></thead><tbody>${rows.map(r => `
      <tr tabindex="0" data-db-open="object:${r.id}">
        <td><div class="name">${esc(r.name)}</div><small>#${r.id}</small></td>
        <td><small>${esc(r.nameEn || '—')}</small></td>
        <td>${esc(r.zone || '—')}</td>
        <td>${r.hasDrops ? badge('可拾取', '#52d9af') : ''} ${r.hasQuests ? badge('任务物件', '#edbb70') : ''}</td>
      </tr>`).join('')}</tbody></table></div>`;
  } else if (tab === 'spells') {
    mainHtml = `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>法术 / 配方名称</th><th>归属</th><th>学习要求</th><th class="db-learn-col">学习地点 / 费用</th><th class="db-learn-col">成品 / 说明</th>
    </tr></thead><tbody>${rows.map(r => `
      <tr tabindex="0" data-db-open="spell:${r.id}">
        <td><div class="item">${r.crafted ? dbIcon(r.crafted, true, { spell: r.id }) : ''}<div><div class="name">${esc(r.name)}${r.subtext ? ' <small>(' + esc(r.subtext) + ')</small>' : ''}</div><small>#${r.id}</small></div></div></td>
        <td>${r.isRecipe ? badge(r.prof || '制作配方', '#f3be70') : r.isClassSpell ? badge(r.className + (r.classTab ? '·' + r.classTab : ''), '#6ad4e8') : '<span class="muted">法术</span>'}
          ${craftPerRun(r) ? `<br><small>${craftPerRun(r)}</small>` : ''}</td>
        <td class="num">${[r.skill ? '技能 ' + r.skill : '', r.learnLv ? (r.learning?.estimated ? '最早 ' : '') + r.learnLv + ' 级' : ''].filter(Boolean).join('<br>') || '—'}</td>
        <td class="db-learn-col">${dbLearnPreview(r)}</td>
        <td style="text-align:left;max-width:360px;overflow:hidden;text-overflow:ellipsis"><small>${r.crafted ? `成品：${esc(r.crafted.name)}` : esc(r.desc || '—')}</small></td>
      </tr>`).join('')}</tbody></table></div>`;
  } else if (tab === 'sets') {
    mainHtml = `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>套装名称</th><th>分类</th><th>职业 / 专精</th><th>件数</th><th>散件预览</th>
    </tr></thead><tbody>${rows.map(r => `
      <tr tabindex="0" data-db-open="set:${r.id}">
        <td><div class="name q4">${esc(r.name)}</div><small>#${r.id}${r.sourceNote ? ' · ' + esc(r.sourceNote) : ''}</small></td>
        <td>${badge(SET_CAT_LABELS[r.category] || '经典套装', r.category === 'raid_t1' ? '#c985ff' : r.category === 'pvp' ? '#f18c84' : '#88b5ff')}</td>
        <td>${esc([r.className, r.spec, r.armor].filter(Boolean).join(' · ') || '通用')}</td>
        <td class="num">${r.pieces} 件</td>
        <td><div class="db-icons-row">${(r.preview || []).map(p => dbIcon(p, true)).join('')}</div></td>
      </tr>`).join('')}</tbody></table></div>`;
  } else if (tab === 'factions') {
    mainHtml = `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>声望 / 阵营</th><th>分组</th><th>阵营归属</th><th>奖励物品</th><th>简介</th>
    </tr></thead><tbody>${rows.map(r => `
      <tr tabindex="0" data-db-open="faction:${r.id}">
        <td><div class="name">${esc(r.name)}</div><small>#${r.id}</small></td>
        <td>${badge(r.grpLabel, '#edbb70')}</td>
        <td>${dbFacBadge(r.side)}</td>
        <td class="num">${r.rewardCount ? count(r.rewardCount) + ' 件' : '—'}</td>
        <td style="text-align:left;max-width:380px;overflow:hidden;text-overflow:ellipsis"><small>${esc(r.desc || '—')}</small></td>
      </tr>`).join('')}</tbody></table></div>`;
  }

  $('dbBody').innerHTML = `<div class="box">${fltHtml}${mainHtml}${dbPagination(res.total, res.pg, res.perPage)}</div>`;
  wireDbFilters();
}

function renderDbDetail(res) {
  const t = res.type;
  const backTab = dbParentTabForView(t);
  const backLabel = (DB_TABS.find(x => x[0] === backTab)?.[1]) || '数据库';
  let content = '';

  if (t === 'item') content = renderItemDetail(res);
  else if (t === 'quest') content = renderQuestDetail(res);
  else if (t === 'npc') content = renderNpcDetail(res);
  else if (t === 'object') content = renderObjectDetail(res);
  else if (t === 'spell') content = renderSpellDetail(res);
  else if (t === 'set') content = renderSetDetail(res);
  else if (t === 'dungeon') content = renderDungeonDetail(res);
  else if (t === 'faction') content = renderFactionDetail(res);

  $('dbBody').innerHTML = `<div class="db-crumb">
    <button data-db-tab="${backTab}" data-db-notrack="1">${icon('back')}返回${backLabel}</button>
    <span class="muted">浏览器后退按钮可逐级返回上一个查看条目</span>
  </div>${content}`;

  if (['quest', 'npc', 'object'].includes(t)) bindAtlas(res);
  if (t === 'item') {
    const buttons = $('dbBody').querySelectorAll('[data-bis-stage]');
    buttons.forEach(btn => {
      btn.onclick = () => {
        buttons.forEach(b => {
          b.classList.toggle('active', b === btn);
          b.setAttribute('aria-pressed', String(b === btn));
        });
        $('dbBody').querySelectorAll('[data-bis-panel]').forEach(panel => {
          panel.hidden = panel.dataset.bisPanel !== btn.dataset.bisStage;
        });
      };
    });
  }
  if (t === 'npc') bindCreature(res.npc);
  if (t === 'spell') wireDbFilters();
  if (t === 'dungeon') {
    wireDbFilters();
    $('dbBody').querySelectorAll('[data-dng-sub]').forEach(b => {
      b.onclick = () => { dbDngSub = b.dataset.dngSub; syncHash('push'); renderDbDetail(res); };
    });
  }
}

function dbExchangeCost(it) {
  return it.exchangeCost ? `<small class="db-exchange-cost">兑换 · ${esc(it.exchangeCost)}</small>` : '';
}

function dbVendorCost(price, currency) {
  const parts = [];
  if (price > 0) parts.push(exact(price));
  if (currency) parts.push(`<strong class="amber">${esc(currency)}</strong>`);
  return parts.join(' + ') || '—';
}

function dbVendorRow(v) {
  return line(
    `<button class="plain" data-db-open="npc:${v.id}"><b>${esc(v.name)}</b></button>${v.subname ? ' <small>&lt;' + esc(v.subname) + '&gt;</small>' : ''}<br><small>${esc(v.zone || '')}${v.rep ? ' · 需' + esc(v.rep) : ''}</small>`,
    `${dbVendorCost(v.price, v.currency)}${v.maxStock > 0 ? `<br><small class="down">限量 ${v.maxStock}</small>` : ''}`
  );
}

function dbExchangeItems(title, entries) {
  return `<div class="db-section"><h3>${title}（${entries.length}）</h3>
    <div class="db-exchanges">${entries.map(p => {
      const who = [p.className, p.spec].filter(Boolean).join(' · ');
      const info = [p.setName || p.slot || '#' + p.id, p.ilvl ? '装等 ' + p.ilvl : ''].filter(Boolean);
      return `<button class="db-loot-btn" data-db-open="item:${p.id}" data-tt-item="${p.id}">
        ${dbIcon(p)}<div class="mid">
          <div class="nm q${p.quality}">${esc(p.name)}</div>
          ${who ? `<small class="db-exchange-spec">${esc(who)}</small>` : ''}
          <small>${esc(info.join(' · '))}</small>
        </div>${icon('go')}</button>`;
    }).join('')}</div></div>`;
}

function dbItemBis(d) {
  const ranks = d.bisRanks;
  if (ranks === undefined) return '';
  const classes = dbOverview.dungeonClasses;
  const stages = dbOverview.dungeonStages.filter(stage =>
    classes.some(c => c.specs.some(s => ranks?.[c.id]?.[s.id]?.[stage.id])));
  if (!stages.length) {
    return `<div class="db-section"><h3>全职业 BiS 排名</h3>
      <span class="muted">${ranks ? '该装备未进入任何阶段的同部位榜单。' : '暂时无法读取配装大厅排名。'}</span></div>`;
  }
  const row = (c, stage) => `<div class="db-bis-row">
    <strong style="color:${c.color}">${esc(c.name)}</strong>
    <div class="db-bis-specs">${c.specs.map(s => {
      const rank = ranks[c.id]?.[s.id]?.[stage.id];
      const tone = !rank ? 'bis-missing' : rank === 1 ? 'bis-first' : rank <= 10 ? 'bis-top' : '';
      return `<span class="${tone}">${esc(s.name)}<b>${rank ? '#' + rank : '—'}</b></span>`;
    }).join('')}</div>
  </div>`;
  return `<div class="db-section db-bis">
    <h3>全职业 BiS 排名
      <span class="gh-stages" role="group" aria-label="配装阶段">${stages.map((stage, i) =>
        `<button class="gh-stg-btn ${i ? '' : 'active'}" data-bis-stage="${stage.id}" aria-pressed="${!i}">${esc(stage.name)}</button>`
      ).join('')}</span>
    </h3>
    ${stages.map((stage, i) => `<div class="db-bis-list" data-bis-panel="${stage.id}" ${i ? 'hidden' : ''}>
      ${classes.map(c => row(c, stage)).join('')}
    </div>`).join('')}
    <small>配装大厅同部位排名${d.item.invType === 13 ? '，主副手取较高名次' : ''} · <b class="bis-first">第 1 名</b> · <b class="bis-top">第 2–10 名</b> · — 未入榜</small>
  </div>`;
}

function renderItemDetail(d) {
  const it = d.item;
  const isSetToken = d.exchanges?.some(p => p.setName);
  const hasMarket = Boolean(typeof items !== 'undefined' && items[it.id] && !items[it.id].offAh);
  const speedStr = it.delayMs > 0 ? (it.delayMs / 1000).toFixed(2) + ' 秒' : '';
  const left = [];

  if (d.exchanges?.length) left.push(dbExchangeItems('可兑换装备', d.exchanges));
  if (d.exchangeTokens?.length) left.push(dbExchangeItems('兑换信物', d.exchangeTokens));

  // Dungeon boss drops
  if (d.dungeonLoot?.length) {
    left.push(`<div class="db-section"><h3>副本 / 团本首领掉落（${d.dungeonLoot.length}）</h3>
      ${d.dungeonLoot.map(x => line(
        `<button class="plain" data-db-open="dungeon:${esc(x.dungeonId)}"><b>${esc(x.dungeonName || x.dungeonId)}</b></button> · ${esc(x.boss)}${x.note ? ' <small>(' + esc(x.note) + ')</small>' : ''}`,
        x.isRaid ? badge('团本', '#c985ff') : badge('地下城', '#88b5ff')
      )).join('')}</div>`);
  }

  // Belonging Item Set
  if (d.itemSet) {
    const st = d.itemSet;
    left.push(`<div class="db-section"><h3>所属套装：<button class="plain q4" data-db-open="set:${st.id}">${esc(st.name)}</button>（${st.items.length} 件）</h3>
      <div class="db-boss-items" style="padding:0">${st.items.map(p => `
        <button class="db-loot-btn" data-db-open="item:${p.id}">${dbIcon(p, true)}<div class="mid"><div class="nm q${p.quality}">${esc(p.name)}</div><small>${esc(p.slot || p.className)}${p.ilvl ? ' · 装等 ' + p.ilvl : ''}</small></div></button>`).join('')}</div>
      ${st.bonuses?.length ? `<div class="db-desc" style="margin-top:10px">${st.bonuses.map(([n, txt]) => `<div class="up">(${n}) 套装：${esc(txt)}</div>`).join('')}</div>` : ''}
    </div>`);
  }

  // Crafted by recipes
  if (d.craftedBy?.length) {
    left.push(`<div class="db-section"><h3>专业制作配方（${d.craftedBy.length}）</h3>
      ${d.craftedBy.map(sp => {
        const ec = sp.econ ? { ...sp.econ, hasMarket: Boolean(d.craftSummary?.hasMarket) } : null;
        return `<div class="lvl-band">
        <div class="split"><button class="plain" data-db-open="spell:${sp.id}"><b>${esc(sp.name)}</b></button>
          <small>${esc(sp.prof)}${sp.skill ? ' (' + sp.skill + ')' : ''}${sp.yieldMin > 1 ? ' · 产 ×' + sp.yieldMin : ''}${craftPerRun(sp) ? ' · ' + craftPerRun(sp) : ''}</small></div>
        ${dbRenderCraftEconBar(ec)}
        ${sp.learn ? `<div style="margin-top:5px"><small>获取：${esc(sp.learn.label)} · <span style="color:${easeColor(sp.learn.ease)}">${esc(sp.learn.ease)}</span>${sp.learn.vendorPrice != null ? ' · 店 ' + exact(sp.learn.vendorPrice) : ''}${sp.learn.ahPrice != null ? ' · AH ' + exact(sp.learn.ahPrice) : ''}</small></div>` : ''}
        <div class="db-chips" style="margin-top:8px">${sp.reagents.map(m => `
          <button class="db-chip link" data-db-open="item:${m.id}">${dbIcon(m, true)}<span class="q${m.quality}">${esc(m.name)} ×${m.qty}</span>${dbMatPriceHint(m)}</button>`).join('')}</div>
      </div>`;
      }).join('')}</div>`);
  }

  // Teaches spell
  if (d.teaches) {
    const t = d.teaches;
    const ec = t.econ ? { ...t.econ, hasMarket: Boolean(d.craftSummary?.hasMarket) } : null;
    left.push(`<div class="db-section"><h3>使用学会配方</h3>
      <div class="lvl-band">
        <div class="split"><button class="plain" data-db-open="spell:${t.id}"><b>${esc(t.name)}</b></button>
          <small>${esc(t.prof || '专业')}${t.skill ? ' (' + t.skill + ')' : ''}${t.yieldMin > 1 ? ' · 产 ×' + t.yieldMin : ''}${craftPerRun(t) ? ' · ' + craftPerRun(t) : ''}</small></div>
        ${dbRenderCraftEconBar(ec)}
        ${t.crafted ? `<div style="margin-top:8px"><button class="db-chip link" data-db-open="item:${t.crafted.id}">${dbIcon(t.crafted, true)}<span class="q${t.crafted.quality}">成品：${esc(t.crafted.name)}</span>${t.crafted.ahLow ? `<small class="up">AH ${exact(t.crafted.ahLow)}</small>` : ''}</button></div>`
          : (t.craftedItem ? `<div style="margin-top:8px"><button class="db-chip link" data-db-open="item:${t.craftedItem}">查看成品物品 #${t.craftedItem} ${icon('go')}</button></div>` : '')}
        ${t.reagents?.length ? `<div class="db-chips" style="margin-top:8px">${t.reagents.map(m => `
          <button class="db-chip link" data-db-open="item:${m.id}">${dbIcon(m, true)}<span class="q${m.quality}">${esc(m.name)} ×${m.qty}</span>${dbMatPriceHint(m)}</button>`).join('')}</div>` : ''}
      </div>
    </div>`);
  }

  // Start quest / Reward quests / Related quests
  if (d.startQuest || d.rewardQuests?.length || d.relatedQuests?.length) {
    const qRow = (q, tag) => line(
      `<button class="plain" data-db-open="quest:${q.id}"><b>${esc(q.name)}</b></button> ${dbFacBadge(q.faction)} ${q.chainLen >= 2 ? badge(q.chainLen + '步链', '#edbb70') : ''}<br><small>${esc(q.zone || '')} · Lv ${q.lv || '—'}</small>`,
      `<small>${tag}</small>`
    );
    left.push(`<div class="db-section"><h3>任务关联</h3>
      ${d.startQuest ? qRow(d.startQuest, '触发此任务') : ''}
      ${(d.rewardQuests || []).map(q => qRow(q, q.isChoice ? '可选奖励' : '必得奖励')).join('')}
      ${(d.relatedQuests || []).map(q => qRow(q, q.role === 'source' ? '任务提供物' : '任务目标物')).join('')}
    </div>`);
  }

  // Vendors
  if (d.vendors?.length) {
    const title = d.vendors.every(v => v.currency) ? '商人兑换' : '商人出售';
    left.push(`<div class="db-section"><h3>${title}（${d.vendors.length}）</h3>
      ${d.vendors.slice(0, 15).map(dbVendorRow).join('')}
      ${d.vendors.length > 15 ? `<details><summary>展开其余 ${d.vendors.length - 15} 位商人</summary>${d.vendors.slice(15).map(dbVendorRow).join('')}</details>` : ''}
    </div>`);
  }

  // NPC drops
  if (d.drops?.length) {
    left.push(`<div class="db-section"><h3>怪物掉落（前 ${d.drops.length} 个来源）</h3>
      ${d.drops.slice(0, 15).map(n => line(
        `<button class="plain" data-db-open="npc:${n.id}"><b>${esc(n.name)}</b></button> ${dbRankBadge(n.rank, n.rankName)}<br><small>${esc(n.zone || '未知区域')}${n.maxLv ? ' · Lv ' + (n.minLv && n.minLv !== n.maxLv ? n.minLv + '–' + n.maxLv : n.maxLv) : ''}</small>`,
        n.rate > 0 ? `<b>${count(n.rate)}%</b>` : '<span class="muted">掉落</span>'
      )).join('')}
      ${d.drops.length > 15 ? `<details><summary>展开其余 ${d.drops.length - 15} 个掉落怪物</summary>${d.drops.slice(15).map(n => line(`<button class="plain" data-db-open="npc:${n.id}">${esc(n.name)}</button> <small>${esc(n.zone || '')}</small>`, n.rate > 0 ? count(n.rate) + '%' : '掉落')).join('')}</details>` : ''}
    </div>`);
  }

  // Object & Container drops
  if (d.objectDrops?.length || d.containers?.length) {
    left.push(`<div class="db-section"><h3>世界物件 / 容器获取</h3>
      ${(d.objectDrops || []).map(o => line(`<button class="plain" data-db-open="object:${o.id}"><b>${esc(o.name)}</b></button><br><small>${esc(o.zone || '')}</small>`, '世界物件')).join('')}
      ${(d.containers || []).map(c => line(`<span class="inline-item">${dbIcon(c, true)}<button class="plain q${c.quality}" data-db-open="item:${c.id}">${esc(c.name)}</button></span>`, '容器开出')).join('')}
    </div>`);
  }

  // Reagent for downstream recipes
  if (d.reagentFor?.length) {
    left.push(`<div class="db-section"><h3>作为材料用于制造（${d.reagentFor.length} 项配方）</h3>
      <div class="db-boss-items" style="padding:0">${d.reagentFor.slice(0, 24).map(sp => `
        <button class="db-loot-btn" data-db-open="spell:${sp.id}">${sp.output ? dbIcon(sp.output, true, { spell: sp.id }) : ''}<div class="mid"><div class="nm">${esc(sp.name)}</div><small>${esc(sp.prof || '配方')}${sp.skill ? ' ' + sp.skill : ''}${craftPerRun(sp) ? ' · ' + craftPerRun(sp) : ''}</small></div></button>`).join('')}</div>
    </div>`);
  }

  const hasStatBox = it.armor > 0 || it.dmgMax > 0 || it.dps > 0 || it.stats?.length || it.effects?.length;
  const statBoxHtml = hasStatBox ? `<div class="db-statbox">
    ${it.dmgMax > 0 ? `<div class="db-combat-row">
      <span class="db-combat-main">${it.dmgMin} - ${it.dmgMax} 伤害</span>
      ${it.delayMs > 0 ? `<span class="muted">速度 ${(it.delayMs / 1000).toFixed(2)}</span>` : ''}
      ${it.dps > 0 ? `<span class="db-combat-dps">每秒伤害 ${Number(it.dps).toFixed(1)}</span>` : ''}
    </div>` : (it.dps > 0 ? `<div class="db-combat-row"><span class="db-combat-main">每秒增加 ${Number(it.dps).toFixed(1)} 点伤害</span></div>` : '')}
    ${it.armor > 0 ? `<div class="db-combat-row"><span class="db-combat-main">${count(it.armor)} 点护甲</span></div>` : ''}
    ${it.stats?.length ? `<div class="db-chips" style="margin-top:${it.armor > 0 || it.dmgMax > 0 || it.dps > 0 ? '8px' : '0'}">${it.stats.map(s => {
      const txt = dbStatText(s);
      const isPrim = typeof s === 'object' && PRIMARY_STAT_IDS.has(s.id);
      return `<span class="db-chip ${isPrim ? 'primary' : 'stat'}">${esc(txt)}</span>`;
    }).join('')}</div>` : ''}
    ${it.effects?.length ? `<div class="db-effects">${it.effects.map(([tr, tx]) => `<div class="db-effect-line"><b>${esc(tr)}：</b>${esc(tx)}</div>`).join('')}</div>` : ''}
  </div>` : '';

  return `<div class="db-detail-grid">
    <section class="box db-pane">
      <div class="db-hero">${dbIcon(it)}<div style="min-width:0;flex:1">
        <h2 class="q${it.quality}">${esc(it.name)}</h2>
        ${raidPriceHint(it.id)}
        <div class="sub">
          <span>#${it.id}</span>
          ${it.nameEn ? `<span>${esc(it.nameEn)}</span>` : ''}
          ${badge(Q_LABELS[it.quality] || '普通', qColors[it.quality] || '#9198a3')}
          ${it.slot ? badge(it.slot, '#88b5ff') : ''}
          ${isSetToken ? badge('套装兑换信物', '#5fdab9') : it.subName && it.subName !== it.slot ? badge(it.subName, '#c0cada') : ''}
          ${it.bonding ? badge(it.bonding, '#edbb70') : ''}
        </div>
      </div>${star(it.id)}</div>
      ${statBoxHtml}
      ${it.description ? `<div class="db-desc db-flavor">${esc(it.description)}</div>` : ''}
      ${dbItemBis(d)}
      ${left.join('') || `<div class="db-section">${empty('暂未收录更多掉落或配方关联')}</div>`}
    </section>
    <aside class="box db-pane">
      ${raidPriceDetail(it.id, d.dungeonLoot?.some(x => x.isRaid) || d.exchangeTokens?.length)}
      <div class="db-section">
        <h3>物品速览</h3>
        ${line('物品等级', it.ilvl || '—')}
        ${line('需要等级', it.reqLv || '无限制')}
        ${line('分类', isSetToken ? '套装兑换信物' : esc([it.className, it.subName].filter(Boolean).join(' · ')))}
        ${it.armor > 0 ? line('护甲', `<b>${count(it.armor)} 点</b>`) : ''}
        ${it.dmgMax > 0 ? line('武器伤害', `<b>${it.dmgMin} - ${it.dmgMax}</b>`) : ''}
        ${it.dps > 0 ? line('每秒伤害', `<b>${Number(it.dps).toFixed(1)} DPS</b>`) : ''}
        ${speedStr ? line('武器速度', speedStr) : ''}
        ${line('最大堆叠', count(it.maxStack || 1))}
        ${line('卖店价', it.noVendorValue ? '不可卖店' : it.sell ? cash(it.sell) : '不可售卖')}
        ${it.buy ? line('商店参考价', cash(it.buy)) : ''}
        ${it.exchangeCost ? line('兑换费用', `<b class="amber">${esc(it.exchangeCost)}</b>`) : ''}
        ${it.gearSrc ? line('主要来源', esc(it.gearSrc.replace(/\|/g, ' · '))) : ''}
      </div>
      <div class="db-section">
        <h3>当前拍卖行行情</h3>
        ${it.ahLow ? line('最低一口价', `<b class="up">${cash(it.ahLow)}</b>`) +
          line('加权中位价', cash(it.ahMedian || null)) +
          line('在售量 / 挂单', `${count(it.ahUnits)} 件 / ${count(it.ahLots || 0)} 单`)
          : '<p class="muted">当前快照拍卖行暂无在售</p>'}
        <div class="actions" style="flex-direction:column;margin-top:12px">
          ${hasMarket ? `<button class="gold" data-item="${it.id}">前往「市场行情」查看挂单深度</button>` : ''}
          ${typeof snap !== 'undefined' && snap ? `<button data-trend="${it.id}">查看「完整价格走势」</button>` : ''}
          ${typeof snap !== 'undefined' && snap ? `<button data-db-opps="${it.id}">在「交易机会」搜相关方案</button>` : ''}
        </div>
      </div>
      ${dbRenderCraftSidebar(d.craftSummary, it.ahLow || (d.vendors?.[0]?.price || 0))}
    </aside>
  </div>`;
}

function renderQuestDetail(d) {
  const q = d.quest;
  const flags = [
    dbFacBadge(q.faction),
    q.dungeon ? badge('副本: ' + q.dungeon.name, '#88b5ff') : '',
    q.chainLen >= 2 ? badge(q.chainLen + ' 步任务链', '#edbb70') : '',
    q.epic ? badge('史诗', '#c985ff') : '',
    q.raid ? badge('团队', '#f18c84') : '',
    q.repeatable ? badge('可重复', '#52d9af') : '',
    q.sharable ? badge('可共享', '#95a1b4') : '',
    ...(q.classes || []).map(c => badge(c, '#c985ff')),
  ].filter(Boolean).join('');

  const linkNpc = n => `<button class="db-chip link" data-db-open="npc:${n.id}"><b>${esc(n.name)}</b><small>${esc([n.zone, n.coord].filter(Boolean).join(' '))}</small></button>`;
  const linkObj = o => `<button class="db-chip link" data-db-open="object:${o.id}"><b>${esc(o.name)}</b><small>${esc([o.zone, o.coord].filter(Boolean).join(' '))}</small></button>`;
  const linkIt = it => `<button class="db-chip link" data-db-open="item:${it.id}">${dbIcon(it, true)}<span class="q${it.quality}">${esc(it.name)}</span></button>`;

  const chainHtml = d.chain?.length ? `<div class="db-section">
    <h3>完整任务链（共 ${d.chain.length} 步${q.chainLen > d.chain.length ? ` · 所属大任务网 ${q.chainLen} 步` : ''}）</h3>
    <div class="db-chain">${d.chain.map(st => `
      <button class="db-cstep ${st.isCurrent ? 'current' : ''}" data-db-open="quest:${st.id}">
        <span class="db-cstep-num">${st.step}</span>
        <div class="db-cstep-main">
          <div class="db-cstep-title">${esc(st.name)}${st.isCurrent ? badge('当前任务', '#edbb70') : ''}${st.isBreadcrumb ? badge('引导', '#6ad4e8') : ''}</div>
          <div class="db-cstep-meta"><span>#${st.id}</span><span>Lv ${st.lv || '—'}</span>${st.zone ? `<span>${esc(st.zone)}</span>` : ''}${st.xp ? `<span>${count(st.xp)} XP</span>` : ''}</div>
        </div>
        ${st.rewards?.length ? `<div class="db-cstep-rews">${st.rewards.map(r => dbIcon(r, true)).join('')}</div>` : ''}
      </button>`).join('')}</div>
  </div>` : '';

  const rewBlock = (title, list) => !list?.length ? '' : `<div class="db-section"><h3>${title}（${list.length}）</h3>
    <div class="db-boss-items" style="padding:0">${list.map(it => `
      <button class="db-loot-btn" data-db-open="item:${it.id}">${dbIcon(it, true)}<div class="mid">
        <div class="nm q${it.quality}">${esc(it.name)}</div>
        <small>${esc([it.slot || it.className, it.ilvl ? '装等 ' + it.ilvl : '', it.ahLow ? 'AH ' + exact(it.ahLow) : ''].filter(Boolean).join(' · '))}</small>
      </div></button>`).join('')}</div></div>`;

  const contact = (source, role, title) => {
    const links = [...source.npcs.map(linkNpc), ...source.objects.map(linkObj), ...(source.items || []).map(linkIt)];
    return `<div class="journal-contact">${mapSymbol(role)}<b>${title}</b><div class="db-chips">${links.join('') || '暂无记录'}</div></div>`;
  };
  return `<div class="field-guide">
    <article class="box journal">
      <div class="journal-bar"><b>任务日志</b><span>${esc(q.zone || '')}　#${q.id}</span></div>
      <div class="journal-paper">
        <div class="journal-heading">${mapSymbol('start')}<div>
          <h2>${esc(q.name)}</h2>
          <div>等级 ${q.lv || '—'}　·　${q.reqLv ? '需要 ' + q.reqLv + ' 级' : '不限等级'}${q.reqSkill ? '　·　' + esc(q.reqSkill) : ''}</div>
        </div></div>
        <div class="journal-flags">${flags}</div>
        <h3>任务目标</h3>
        ${q.objectivesText?.length ? `<p>${q.objectivesText.map(esc).join('\n')}</p>` : ''}
        ${q.note ? `<p>${esc(q.note)}</p>` : ''}
      ${d.objectives?.length ? `<div class="journal-targets">
        <div class="db-chips">${d.objectives.map(o => {
          if (o.kind === 'npc') return `<button class="db-chip link" data-db-open="npc:${o.id}">击杀/交互：<b>${esc(o.name)}</b>${o.zone ? ' <small>' + esc(o.zone) + '</small>' : ''}</button>`;
          if (o.kind === 'object') return `<button class="db-chip link" data-db-open="object:${o.id}">物件：<b>${esc(o.name)}</b>${o.zone ? ' <small>' + esc(o.zone) + '</small>' : ''}</button>`;
          return `<button class="db-chip link" data-db-open="item:${o.id}">${dbIcon(o, true)}<span class="q${o.quality}">${esc(o.name)}</span></button>`;
        }).join('')}</div></div>` : ''}
        ${d.sourceItem ? `<div class="journal-targets">提供道具　${linkIt(d.sourceItem)}</div>` : ''}
        ${q.dungeon ? `<button class="db-chip link" data-db-open="dungeon:${esc(q.dungeon.id)}">副本 · ${esc(q.dungeon.name)} ›</button>` : ''}
        <div class="journal-contacts">
          ${contact(d.startedBy, 'start', '接取')}
          ${contact(d.finishedBy, 'end', '交付')}
        </div>
        ${q.nameEn ? `<div class="journal-en">${esc(q.nameEn)}</div>` : ''}
      </div>
      ${q.xp || q.money || d.rewardsFixed.length || d.rewardsChoice.length || d.repRewards.length ? `
      <div class="journal-rewards">
        <div class="journal-payout"><b>任务奖励</b>${q.xp ? `<span>${count(q.xp)} 经验</span>` : ''}${q.money ? cash(q.money) : ''}</div>
      ${rewBlock('必得物品奖励', d.rewardsFixed)}
      ${rewBlock('可选物品奖励（多选一）', d.rewardsChoice)}
      ${d.repRewards?.length ? `<div class="db-section"><h3>声望奖励</h3>
        <div class="db-chips">${d.repRewards.map(r => `<button class="db-chip link" data-db-open="faction:${r.id}"><b>${esc(r.name)}</b> <span class="${r.value >= 0 ? 'up' : 'down'}">${r.value >= 0 ? '+' : ''}${count(r.value)}</span></button>`).join('')}</div></div>` : ''}
      </div>` : ''}
    </article>
    ${atlasPanel('任务地图')}
  </div>
  ${chainHtml || d.exclusiveTo?.length ? `<section class="box db-pane guide-more">
      ${chainHtml}
      ${d.exclusiveTo?.length ? `<div class="db-section"><h3>互斥任务</h3>
        <div class="db-chips">${d.exclusiveTo.map(eq => `<button class="db-chip link" data-db-open="quest:${eq.id}">${esc(eq.name)} (Lv ${eq.lv || '—'})</button>`).join('')}</div></div>` : ''}
  </section>` : ''}`;
}

function renderNpcDetail(d) {
  const n = d.npc;
  const lv = n.maxLv ? (n.minLv && n.minLv !== n.maxLv ? `${n.minLv}–${n.maxLv}` : String(n.maxLv)) : '—';
  const qList = (title, list) => !list?.length ? '' : `<div class="db-section"><h3>${title}（${list.length}）</h3>
    ${list.map(q => line(
      `<button class="plain" data-db-open="quest:${q.id}"><b>${esc(q.name)}</b></button> ${dbFacBadge(q.faction)} ${q.chainLen >= 2 ? badge(q.chainLen + '步链', '#edbb70') : ''}`,
      `<small>Lv ${q.lv || '—'}</small>`
    )).join('')}</div>`;
  return `<div class="field-guide">
    <section class="box creature-card">
      <div class="db-hero"><div>
        <h2>${esc(n.name)}${n.subname ? ' <small>&lt;' + esc(n.subname) + '&gt;</small>' : ''}</h2>
        <div class="sub"><span>等级 ${lv}</span>${dbRankBadge(n.rank, n.rankName) || '普通'}${n.friendly ? dbFacBadge(n.friendly) : badge('敌对', '#f18c84')}<span>${esc(n.zone || '')}</span></div>
      </div></div>
      ${creaturePanel(n)}
      <div class="creature-id">#${n.id}　${esc(n.nameEn || '')}</div>
    </section>
    ${atlasPanel('位置地图')}
  </div>
  ${[d.sells, d.drops, d.questStarts, d.questEnds, d.questObjectives].some(list => list?.length) ? `
    <section class="box db-pane guide-more">
      ${d.sells?.length ? `<div class="db-section"><h3>出售商品（${d.sells.length}）</h3>
        <div class="db-boss-items" style="padding:0">${d.sells.map(it => `
          <button class="db-loot-btn" data-db-open="item:${it.id}">${dbIcon(it, true)}<div class="mid">
            <div class="nm q${it.quality}">${esc(it.name)}</div>
            <small>${dbVendorCost(it.vendorPrice, it.currency)}${it.maxStock > 0 ? ' · 限量' + it.maxStock : ''}${it.rep ? ' · ' + esc(it.rep) : ''}</small>
          </div></button>`).join('')}</div></div>` : ''}
      ${d.drops?.length ? `<div class="db-section"><h3>掉落物品（${d.drops.length}）</h3>
        <div class="db-boss-items" style="padding:0">${d.drops.map(it => `
          <button class="db-loot-btn" data-db-open="item:${it.id}">${dbIcon(it, true)}<div class="mid">
            <div class="nm q${it.quality}">${esc(it.name)}</div>
            <small>${it.rate > 0 ? '掉率 ' + count(it.rate) + '%' : '掉落'}${it.ahLow ? ' · AH ' + exact(it.ahLow) : ''}</small>
          </div></button>`).join('')}</div></div>` : ''}
      ${qList('发布任务', d.questStarts)}
      ${qList('交付任务', d.questEnds)}
      ${qList('相关击杀 / 交互任务', d.questObjectives)}
    </section>` : ''}`;
}

function renderObjectDetail(d) {
  const o = d.object;
  const qList = (title, list) => !list?.length ? '' : `<div class="db-section"><h3>${title}（${list.length}）</h3>
    ${list.map(q => line(`<button class="plain" data-db-open="quest:${q.id}"><b>${esc(q.name)}</b></button> ${dbFacBadge(q.faction)}`, `Lv ${q.lv || '—'}`)).join('')}</div>`;
  return `<div class="field-guide">
    <section class="box db-pane">
      <div class="db-hero"><div style="min-width:0;flex:1">
        <h2>${esc(o.name)}</h2>
        <div class="sub"><span>物件 #${o.id}</span>${o.nameEn ? `<span>${esc(o.nameEn)}</span>` : ''}${o.zone ? `<span>${esc(o.zone)}</span>` : ''}</div>
      </div></div>
      ${d.drops?.length ? `<div class="db-section"><h3>可拾取 / 开出物品（${d.drops.length}）</h3>
        <div class="db-boss-items" style="padding:0">${d.drops.map(it => `
          <button class="db-loot-btn" data-db-open="item:${it.id}">${dbIcon(it, true)}<div class="mid"><div class="nm q${it.quality}">${esc(it.name)}</div><small>${it.ahLow ? 'AH ' + exact(it.ahLow) : esc(it.className)}</small></div></button>`).join('')}</div></div>` : ''}
      ${qList('可接取任务', d.questStarts)}
      ${qList('可交付任务', d.questEnds)}
      ${qList('任务交互目标', d.questObjectives)}
    </section>
    ${atlasPanel('位置地图')}
  </div>`;
}

function dbLearnPreview(r) {
  const s = r.learning;
  if (!s) return r.isRecipe ? '来源未收录' : '—';
  if (s.kind === 'shared') return `<div class="db-learn-preview">各职业训练师<small>${esc(s.requirements.join(' · '))}</small></div>`;
  const label = s.label || ({ trainer: s.observed ? '职业训练师' : '职业训练师参考', quest: '职业任务', portal: '传送门训练师',
    talent: s.tree + '天赋', talentRank: '天赋进阶', initial: '初始技能' })[s.kind];
  let price = '';
  if (s.kind === 'free') price = '免费';
  else if (s.kind === 'trainer' && s.label) price = trainingPrice(s);
  else if (s.vendorPrice != null) price = exact(s.vendorPrice);
  else if (s.exchange) price = s.exchange;
  else if (s.ahPrice != null) price = '拍卖行 ' + exact(s.ahPrice);
  const place = [s.place, s.npc].filter(Boolean).join(' · ');
  return `<div class="db-learn-preview">${esc(label)}${price ? ' · ' + esc(price) : ''}
    ${place ? `<small>${esc(place)}</small>` : ''}</div>`;
}

function dbClassLearning(sp, src) {
  const trainers = src.trainers || [];
  const teacher = n => line(npcPlace(n, true), trainerQuote(n) || dbFacBadge(n.faction));
  if (src.kind === 'shared') {
    return `<section class="db-section"><h3>按职业学习</h3>${src.classes.map(c => `
      <div class="subhead">${esc(c.name)} · ${c.level} 级</div>
      ${c.trainers.map(teacher).join('') || note('当前阵营未收录对应授课记录。')}`).join('')}</section>`;
  }
  const talent = src.kind === 'talent' || src.kind === 'talentRank';
  const showTrainers = ['trainer', 'portal', 'talentRank'].includes(src.kind);
  const quest = src.kind === 'quest';
  return `<section class="db-section"><h3>技能学习</h3>
    ${line('角色等级', sp.learnLv ? (src.estimated ? '最早 ' : '') + sp.learnLv + ' 级' : '等级未收录')}
    ${src.races ? line('适用种族', esc(src.races)) : ''}
    ${talent ? line('天赋要求', esc(src.tree) + (src.tier ? ' · 第 ' + src.tier + ' 层' : '')) : ''}
    ${src.kind === 'talent' ? note('在天赋树中投入天赋点解锁。' + (src.estimated ? '最早等级按天赋层数推算。' : '')) : ''}
    ${src.kind === 'talentRank' ? note('先解锁对应天赋，再向职业训练师查询后续等级。') : ''}
    ${src.kind === 'initial' ? note('初始技能，先检查角色的技能书。') : ''}
    ${quest ? '<div class="subhead">职业任务 · 接取地点</div>' +
      (src.quests.map(q => learningQuest(q, true)).join('') || note('当前阵营未收录对应任务。')) : ''}
    ${showTrainers ? `<div class="subhead">${src.kind === 'portal' ? '传送门训练师' : esc(sp.className) + '训练师'}</div>
      ${trainers.slice(0, 3).map(teacher).join('') || note('当前阵营未收录对应训练师。')}
      ${trainers.length > 3 ? `<details><summary>其余 ${trainers.length - 3} 位训练师</summary>${trainers.slice(3).map(teacher).join('')}</details>` : ''}
      ${src.observed ? '<p class="muted">无限服授课记录，价格按声望列出。</p>' : src.kind !== 'portal' && trainers.length ? '<p class="muted">未收录本阶授课记录。以上为职业训练师，部分只教授低阶技能。</p>' : ''}` : ''}
  </section>`;
}

function renderSpellDetail(d) {
  const sp = d.spell;
  return `<div class="db-detail-grid">
    <section class="box db-pane">
      <div class="db-hero">${d.crafted ? dbIcon(d.crafted, false, { spell: sp.id }) : ''}<div style="min-width:0;flex:1">
        <h2>${esc(sp.name)}${sp.subtext ? ` <small class="muted">(${esc(sp.subtext)})</small>` : ''}</h2>
        <div class="sub"><span>法术 #${sp.id}</span>
          ${sp.isRecipe ? badge(sp.prof || '制作配方', '#f3be70') : ''}
          ${craftPerRun(sp) ? badge('制作 ' + craftPerRun(sp), '#6ad4e8') : ''}
          ${sp.skill ? badge('需技能 ' + sp.skill, '#52d9af') : ''}
          ${sp.isClassSpell ? badge(sp.className + (sp.classTab ? ' · ' + sp.classTab : ''), '#6ad4e8') : ''}
          ${sp.learnLv ? badge((d.classSource?.estimated ? '最早 ' : '') + sp.learnLv + ' 级学习', '#edbb70') : ''}
        </div>
      </div></div>
      ${sp.description ? `<div class="db-desc">${esc(sp.description)}</div>` : ''}
      ${d.crafted ? `<div class="db-section"><h3>制造成品</h3>
        <div class="db-boss-items" style="padding:0"><button class="db-loot-btn" data-db-open="item:${d.crafted.id}">
          ${dbIcon(d.crafted, true)}<div class="mid"><div class="nm q${d.crafted.quality}">${esc(d.crafted.name)}${sp.yieldMin > 1 ? ' ×' + sp.yieldMin : ''}</div>
          <small>${d.crafted.ahLow ? 'AH 最低 ' + exact(d.crafted.ahLow) : esc(d.crafted.slot || d.crafted.className)}</small></div></button></div></div>` : ''}
      ${d.reagents?.length ? `<div class="db-section"><h3>所需材料（${d.reagents.length} 种）</h3>
        ${dbRenderCraftEconBar(d.craftEcon)}
        <div class="db-boss-items" style="padding:0;margin-top:8px">${d.reagents.map(m => {
          const priceTxt = m.source === 'npc' && m.unitCost != null
            ? `商人单价 ${exact(m.unitCost)} · 小计 ${exact(m.cost)}`
            : m.source === 'subcraft' && m.unitCost != null
            ? `自制均价 ${exact(m.unitCost)} · 小计 ${exact(m.cost)}`
            : m.unitCost != null
            ? `AH 单价 ${exact(m.unitCost)} · 小计 ${exact(m.cost)}`
            : m.ahLow
            ? `AH 单价 ${exact(m.ahLow)} · 小计 ${exact(m.ahLow * m.qty)}`
            : '当前 AH 无在售';
          return `<button class="db-loot-btn" data-db-open="item:${m.id}">${dbIcon(m, true)}<div class="mid">
            <div class="nm q${m.quality}">${esc(m.name)} × ${m.qty}</div>
            <small>${priceTxt}</small>
          </div></button>`;
        }).join('')}</div></div>` : ''}
      ${sp.ranks?.length ? `<div class="db-section"><h3>技能等级一览</h3>
        <div class="tablewrap"><table><thead><tr><th>等级</th><th>学习所需角色等级</th><th>法术 ID</th></tr></thead><tbody>
        ${sp.ranks.map(([rk, lv, id]) => `<tr><td>${rk ? '等级 ' + rk : '—'}</td><td class="num">${lv ? lv + ' 级' : '未收录'}</td><td class="num">${id === sp.id ? `<b class="up">当前 #${id}</b>` : `<button class="plain" data-db-open="spell:${id}">#${id}</button>`}</td></tr>`).join('')}
        </tbody></table></div></div>` : ''}
    </section>
    <aside class="box db-pane">
      ${(sp.isRecipe || sp.isClassSpell) && d.classSource?.kind !== 'portal' ? `<div class="split db-learn-side"><b>学习阵营</b>
        <select data-dbf="fac" aria-label="学习阵营">${opt('H', '部落', d.faction === 'H')}${opt('A', '联盟', d.faction === 'A')}</select></div>` : ''}
      ${d.classSource && !(d.classSource.kind === 'trainer' && d.recipeSource?.kind === 'trainer') ? dbClassLearning(sp, d.classSource) : ''}
      ${d.recipeSource ? renderRecipeSource(d.recipeSource, { db: true, profit: d.craftEcon?.profit || 0, econProfit: d.craftEcon?.profit || 0 }) : ''}
      ${!d.classSource && !d.recipeSource ? `<div class="db-section"><h3>${sp.isRecipe ? '配方获取与学习' : '法术速览'}</h3>
          ${line('法术 ID', '#' + sp.id)}
          ${sp.prof ? line('所属专业', esc(sp.prof)) : ''}
          ${sp.skill ? line('学习点数', sp.skill) : ''}
          ${sp.isRecipe ? note('学习地点和费用暂未收录。') : ''}
        </div>` : ''}
      ${dbRenderCraftSidebar(d.craftEcon)}
    </aside>
  </div>`;
}

function renderSetDetail(d) {
  const st = d.set;
  return `<div class="db-detail-grid">
    <section class="box db-pane">
      <div class="db-hero"><div style="min-width:0;flex:1">
        <h2 class="q4">${esc(st.name)}</h2>
        <div class="sub"><span>套装 #${st.id}</span>
          ${badge(SET_CAT_LABELS[st.category] || '经典套装', st.category === 'raid_t1' ? '#c985ff' : '#88b5ff')}
          ${st.className ? badge(st.className, '#edbb70') : ''}
          ${st.spec ? badge(st.spec, '#6ad4e8') : ''}
          ${st.armor ? badge(st.armor, '#c0cada') : ''}
          <span>共 ${d.items.length} 件</span>
        </div>
      </div></div>
      <div class="db-section"><h3>套装散件（${d.items.length}）</h3>
        <div class="db-boss-items" style="padding:0">${d.items.map(it => `
          <button class="db-loot-btn" data-db-open="item:${it.id}">${dbIcon(it, true)}<div class="mid">
            <div class="nm q${it.quality}">${esc(it.name)}</div>
            <small>${esc([it.slot || it.className, it.ilvl ? '装等 ' + it.ilvl : '', it.gearSrc?.replace(/\|/g, ' · ')].filter(Boolean).join(' · '))}</small>
            ${dbExchangeCost(it)}
          </div></button>`).join('')}</div>
      </div>
    </section>
    <aside class="box db-pane">
      ${d.t05Link ? (() => {
        const lk = d.t05Link;
        const totGold = lk.hasMarket ? exact(lk.totalWithBoeCopper) : '同步快照后显示';
        const qGold = lk.hasMarket ? exact(lk.questCopper) : '含 220 金固定费用';
        return `<div class="db-section"><div class="t05-banner">
          <div class="t05-banner-head">
            <b style="color:${lk.color}">${esc(lk.className)} T0.5 升级攻略</b>
            ${badge(lk.tier === 't0' ? '可升级为 T0.5' : 'T0.5 地下城套装2', lk.color)}
          </div>
          <div style="font-size:12.5px;color:#cfd9e6;line-height:1.55">${esc(lk.highlight)}</div>
          ${line(lk.tier === 't0' ? '对应 T0.5 成品' : '所需 T0 基础套装', `<button class="plain" data-db-open="set:${lk.partnerSetId}"><b class="q4">${esc(lk.partnerSetName)}</b></button>`)}
          ${line('任务线预估花费', `<b class="up">${qGold}</b>`)}
          ${line('含 3 件装绑 T0 合计', `<b style="color:var(--gold)">${totGold}</b>`)}
          ${line('任务线预估耗时', `<b>${lk.questHoursMin}–${lk.questHoursMax} 小时</b>`)}
          <button class="gold" style="width:100%;margin-top:4px" data-db-t05="${esc(lk.classId)}">查看 ${esc(lk.className)} T0.5 完整任务与估价 →</button>
        </div></div>`;
      })() : ''}
      <div class="db-section">
        <h3>套装属性效果</h3>
        ${st.bonuses?.length ? st.bonuses.map(([n, txt]) => `<div class="db-desc" style="margin-top:8px;padding:9px 11px"><b class="up">(${n}) 套装：</b>${esc(txt)}</div>`).join('')
          : '<p class="muted">点击左侧任意装备查看游戏内完整属性与出处。</p>'}
      </div>
      ${st.sourceNote ? `<div class="db-section"><h3>出处说明</h3><p class="muted">${esc(st.sourceNote)}</p></div>` : ''}
    </aside>
  </div>`;
}

function renderDungeonFilters(detail) {
  const f = dbFilters;
  const classes = dbOverview?.dungeonClasses || [];
  const cls = classes.find(c => c.id === f.dclass);
  const stages = dbOverview?.dungeonStages || [];
  const types = [['', '全部副本'], ['raid', '团队副本'], ['dungeon', '5人地下城'], ['new', '无限服新增']];
  const scopes = [['', '全部适用掉落'], ['1', '任一阶段 · 前 10'], ...stages.map(s => [s.id, s.name + ' · 前 10'])];
  const picker = (key, name, values) => `<label class="dg-pick">${name}
    <select data-dbf="${key}">${values.map(([v,label]) => opt(v,label,(f[key] || '') === v)).join('')}</select></label>`;
  return `<div class="dg-filter">
    <div class="dg-row">
      <div class="gh-cls-bar" role="group" aria-label="职业">
        <button class="gh-cls-btn ${!cls ? 'active' : ''}" data-dclass="" aria-pressed="${!cls}">全部职业</button>
        ${classes.map(c => `<button class="gh-cls-btn ${c === cls ? 'active' : ''}" style="--cc:${c.color}" data-dclass="${c.id}" aria-pressed="${c === cls}"><i></i>${esc(c.name)}</button>`).join('')}
      </div>
      ${detail ? '' : picker('dkind','副本类型',types)}
    </div>
    ${cls ? `<div class="dg-row">
      <div class="gh-specs" role="group" aria-label="天赋">
        <button class="gh-spec-btn ${!f.dspec ? 'active' : ''}" data-dspec="" aria-pressed="${!f.dspec}">全部天赋</button>
        ${cls.specs.map(s => `<button class="gh-spec-btn ${f.dspec === s.id ? 'active' : ''}" data-dspec="${s.id}" aria-pressed="${f.dspec === s.id}">${esc(s.name)}<span class="gh-role-tag">${GH_ROLE_ZH[s.role]}</span></button>`).join('')}
      </div>
      ${picker('dtop','配装范围',scopes)}
    </div>` : ''}
    <div class="dg-note">${cls ? '按天赋和阶段列出同部位排名，沿用配装大厅的排序规则。信物显示可兑换装备的最佳名次。' : '选择职业和天赋，查看适用装备、掉落首领和可兑换的套装。'}</div>
  </div>`;
}

function dungeonRanks(it) {
  const m = it.match;
  if (!m) return { attrs: '', lines: [] };
  const cls = dbOverview.dungeonClasses.find(c => c.id === dbFilters.dclass?.toUpperCase());
  if (!cls) return { attrs: '', lines: [] };
  const lines = [];
  if (m.rankings) {
    for (const {name} of dbOverview.dungeonStages) {
      const entries = m.specs.filter(s => m.rankings[s]?.[name])
        .sort((a, b) => m.rankings[a][name] - m.rankings[b][name])
        .map(s => `${s} #${m.rankings[s][name]}`);
      if (entries.length) lines.push(`${name} · ${entries.join(' / ')}`);
    }
    const missing = m.specs.filter(s => !Object.keys(m.rankings[s]).length);
    if (missing.length) lines.push(`${missing.join(' / ')} · 暂无排名`);
  } else {
    // A running server may still only have the best top-ten result.
    lines.push(m.rank ? `${m.stage} · ${m.bestSpec} #${m.rank}` : `${m.specs.join(' / ')} · 未进前 10`);
  }
  const title = `${cls.name} · ${m.rewardIds ? '兑换装备最佳排名' : '同部位排名'}`;
  const attrs = ` data-tt-item="${it.id}" data-tt-ranks="${esc([title, ...lines].join('\n'))}"`;
  return { attrs, lines };
}

function dungeonPreview(it) {
  const { attrs } = dungeonRanks(it);
  return `<span class="dg-preview"${attrs}>${dbIcon(it, true)}
    ${it.match?.rank ? `<b>#${it.match.rank}</b>` : ''}</span>`;
}

function dungeonLootButton(it, exchange = false) {
  const m = it.match;
  const meta = [it.slot || it.className, it.ilvl ? '装等 ' + it.ilvl : '', it.ahLow ? 'AH ' + exact(it.ahLow) : ''].filter(Boolean);
  const { attrs, lines } = dungeonRanks(it);
  const btn = `<button class="db-loot-btn${exchange ? ' dg-exchange' : ''}" data-db-open="item:${it.id}"${attrs}>
    ${dbIcon(it, true)}<div class="mid">
      <div class="nm q${it.quality}">${exchange ? '兑换 · ' : ''}${esc(it.name)}</div>
      ${meta.length ? `<small>${esc(meta.join(' · '))}</small>` : ''}
      ${!exchange ? raidPriceHint(it.id) : ''}
      ${m ? `<small class="dg-reason">${esc(m.reason)}</small>` : ''}
      ${lines.map(line => `<small class="dg-rank">${esc(line)}</small>`).join('')}
    </div></button>`;
  return it.exchanges ? `<div class="dg-token">${btn}${it.exchanges.map(x => dungeonLootButton(x, true)).join('')}</div>` : btn;
}

function renderDungeonDetail(d) {
  const dg = d.dungeon;
  const filtered = d.matchCount != null;
  const subBar = `<div class="pills" style="margin:14px 0">
    <button class="pill ${dbDngSub === 'loot' ? 'active' : ''}" data-dng-sub="loot">${filtered ? '匹配掉落 (' + d.matchCount + ' 件)' : '首领与掉落大全 (' + d.bosses.length + ' 组)'}</button>
    <button class="pill ${dbDngSub === 'quests' ? 'active' : ''}" data-dng-sub="quests">副本专属任务 (${d.quests.length})</button>
    ${dg.isRaid ? `<button class="pill rg-open" data-raid-open="${esc(dg.id)}">团本攻略 · ${dg.bossCount} 首领</button>` : ''}
  </div>`;
  let body = '';
  if (dbDngSub === 'loot') {
    body = renderDungeonFilters(true) + (d.bosses.map(b => `<div class="db-boss">
      <div class="db-boss-head"><div><b>${esc(b.name)}</b>${b.nameEn && b.nameEn !== b.name ? ` <small class="muted">${esc(b.nameEn)}</small>` : ''}${b.note ? ` <small class="muted">· ${esc(b.note)}</small>` : ''}</div>
        <div class="rg-links"><small class="muted">${b.items.length} 件${filtered ? '匹配' : '掉落'}</small>
          ${dg.isRaid && !['未明确归属', '小怪', '图纸'].includes(b.name) ? `<button class="rg-open" data-raid-open="${esc(dg.id)}" data-raid-boss="${esc(b.name)}">首领攻略</button>` : ''}</div></div>
      ${b.items.length ? `<div class="db-boss-items">${b.items.map(it => dungeonLootButton(it)).join('')}</div>` : '<div style="padding:10px 14px" class="muted">暂无独立掉落条目</div>'}
    </div>`).join('') || empty(filtered ? '本副本没有匹配的掉落，可切换天赋或配装范围' : '暂无掉落记录'));
  } else {
    body = d.quests.length ? `<div class="db-grid">${d.quests.map(q => `
      <button class="db-card" data-db-open="quest:${q.id}">
        <div class="db-card-top"><span class="db-card-title">${esc(q.name)}</span>${dbFacBadge(q.faction)}${q.chainLen >= 2 ? badge(q.chainLen + '步链', '#edbb70') : ''}</div>
        <div class="db-card-sub"><span>#${q.id}</span><span>Lv ${q.lv || '—'}${q.reqLv ? ' (需' + q.reqLv + '级)' : ''}</span>${q.xp ? `<span>${count(q.xp)} XP</span>` : ''}</div>
        ${q.note ? `<small class="muted">${esc(q.note.slice(0, 90))}</small>` : ''}
        ${q.rewards?.length ? `<div class="db-icons-row" style="margin-top:4px">${q.rewards.map(r => dbIcon(r, true)).join('')}</div>` : ''}
      </button>`).join('')}</div>` : empty('暂无专属副本任务记录');
  }
  return `<section class="box db-pane">
    <div class="db-hero"><div style="min-width:0;flex:1">
      <h2>${esc(dg.name)}</h2>
      <div class="sub">${dg.nameEn ? `<span>${esc(dg.nameEn)}</span>` : ''}
        ${dg.isRaid ? badge('团队副本', '#c985ff') : badge('5人地下城', '#88b5ff')}
        ${dg.isNew ? badge('无限服新增', '#52d9af') : ''}
        <span>推荐等级 ${dg.levelMin}–${dg.levelMax}</span>
        <span>位置：${esc(dg.zone)}</span>
        <span>${dg.bossCount} 首领 · ${dg.dropCount} 掉落</span>
      </div>
    </div></div>
    ${subBar}${body}
  </section>`;
}

function renderFactionDetail(d) {
  const f = d.faction;
  return `<div class="db-detail-grid">
    <section class="box db-pane">
      <div class="db-hero"><div style="min-width:0;flex:1">
        <h2>${esc(f.name)}</h2>
        <div class="sub"><span>声望 #${f.id}</span>${badge(f.grpLabel, '#edbb70')}${dbFacBadge(f.side)}</div>
      </div></div>
      ${f.desc ? `<div class="db-desc">${esc(f.desc)}</div>` : ''}
      ${d.tiers?.length ? d.tiers.map(tr => `<div class="db-section"><h3>${tr.label}奖励（${tr.items.length}）</h3>
        <div class="db-boss-items" style="padding:0">${tr.items.map(it => `
          <button class="db-loot-btn" data-db-open="item:${it.id}">${dbIcon(it, true)}<div class="mid">
            <div class="nm q${it.quality}">${esc(it.name)}</div>
            <small>${esc([it.slot || it.className, it.ilvl ? '装等 ' + it.ilvl : '', it.ahLow ? 'AH ' + exact(it.ahLow) : ''].filter(Boolean).join(' · '))}</small>
          </div></button>`).join('')}</div></div>`).join('') : '<div class="db-section"><p class="muted">该声望暂无专属阶段奖励物品列表</p></div>'}
      ${d.repQuests?.length ? `<div class="db-section"><h3>奖励该声望的任务（${d.repQuests.length}）</h3>
        ${d.repQuests.map(q => line(
          `<button class="plain" data-db-open="quest:${q.id}"><b>${esc(q.name)}</b></button> ${dbFacBadge(q.faction)} ${q.chainLen >= 2 ? badge(q.chainLen + '步链', '#edbb70') : ''}`,
          `<small>${esc(q.zone || '')} · Lv ${q.lv || '—'}</small>`
        )).join('')}</div>` : ''}
    </section>
    <aside class="box db-pane">
      <div class="db-section"><h3>声望军需官 / 商人</h3>
        ${d.npcs?.length ? d.npcs.map(n => line(`<button class="plain" data-db-open="npc:${n.id}"><b>${esc(n.name)}</b></button>`,
          `<small>${esc([n.zone, n.coord].filter(Boolean).join(' ') || '#' + n.id)}</small>`)).join('')
          : '<p class="muted">无独立军需官条目</p>'}
      </div>
      ${d.specialQuests?.length ? `<div class="db-section"><h3>声望冲级任务</h3>
        ${d.specialQuests.map(q => `<div style="margin-bottom:10px">
          ${q.ids?.length ? `<button class="plain" data-db-open="quest:${q.ids[0]}"><b>任务 #${q.ids[0]}</b></button>` : '<b>声望任务</b>'}
          <small class="muted"> · Lv ${q.lv || '—'}</small>
          ${q.obj ? `<div style="font-size:12px;color:#b8c4d6;margin-top:3px">${esc(q.obj)}</div>` : ''}
        </div>`).join('')}</div>` : ''}
    </aside>
  </div>`;
}

function t05FarmRange(c, stage) {
  if (stage <= 2) return [0, 0];
  if (stage === 3) return [Math.round(c.farmHoursMin * 0.65 * 2) / 2, Math.round(c.farmHoursMax * 0.65 * 2) / 2];
  return [c.farmHoursMin, c.farmHoursMax];
}

function t05CalcFor(c, stage, includeBoe, includeFarm) {
  const st = c.stages[Math.max(0, Math.min(3, stage - 1))];
  const fixed = st.cumFixedCopper;
  const mat = st.cumMatCopper;
  const boe = includeBoe ? st.cumBoeCopper : 0;
  const total = fixed + mat + boe;
  const [fMin, fMax] = includeFarm ? t05FarmRange(c, stage) : [0, 0];
  return {
    fixed, mat, boe, total,
    questTotal: st.cumQuestCopper,
    rawBoe: st.cumBoeCopper,
    missingMats: st.cumMissingMats,
    missingBoe: includeBoe ? st.cumMissingBoe : 0,
    qMin: st.cumHoursMin,
    qMax: st.cumHoursMax,
    fMin, fMax,
    hMin: Math.round((st.cumHoursMin + fMin) * 10) / 10,
    hMax: Math.round((st.cumHoursMax + fMax) * 10) / 10,
  };
}

function renderDbT05(data) {
  const classes = data.classes || [];
  if (!classes.length) {
    $('dbBody').innerHTML = `<div class="box">${empty('暂无 T0.5 套装攻略数据')}</div>`;
    return;
  }
  const curClsId = dbFilters.cls && classes.some(c => c.id === dbFilters.cls) ? dbFilters.cls : classes[0].id;
  dbFilters.cls = curClsId;
  const cur = classes.find(c => c.id === curClsId) || classes[0];
  const stage = dbT05Stage;
  const curCalc = t05CalcFor(cur, stage, dbT05BuyBoe, dbT05ZeroT0);
  const fullFarm = t05FarmRange(cur, stage);
  const milestones = data.milestones || [
    { stage: 1, pieces: 1, short: '1件（护腕）' },
    { stage: 2, pieces: 3, short: '3件（+腰/手）' },
    { stage: 3, pieces: 6, short: '6件（+鞋/腿/肩）' },
    { stage: 4, pieces: 8, short: '8件全套' },
  ];
  const activeMs = milestones.find(m => m.stage === stage) || milestones[3];

  // Build unified shopping list up to selected stage
  const shopFees = [];
  const shopMats = [];
  const shopBoe = [];
  for (const st of cur.stages) {
    if (st.stage > stage) continue;
    for (const f of st.fixedFees) shopFees.push({ ...f, stage: st.stage });
    for (const m of st.ahMaterials) shopMats.push(m);
    if (dbT05BuyBoe) {
      for (const b of st.boeItems) shopBoe.push(b);
    }
  }
  const shopAhRows = [...shopMats, ...shopBoe.map(b => ({ ...b, qty: 1, note: `阶段 ${b.stage} T0 装绑基础件（${b.slot}）` }))];

  const costFmt = (copper, missing) => {
    if (!data.hasMarket) return '<span class="muted">同步快照后显示</span>';
    return exact(copper) + (missing > 0 ? ` <small class="down">（缺${missing}项）</small>` : '');
  };

  $('dbBody').innerHTML = `<div class="t05-wrap">
    <section class="box t05-head">
      <div class="t05-title-row">
        <div>
          <h2>全职业 T0.5（地下城套装 2）获取攻略、耗时与实时估价</h2>
          <p>收录全 9 职业 T0 → T0.5 四阶段升级任务线、装绑 / 副本掉落出处、各职业专属隐藏首领召唤分支，以及基于当前拍卖行快照的实时花费估算。${data.hasMarket ? '' : '<b style="color:var(--gold)">（当前未载入 AH 快照，仅显示固定 NPC 金币 220 金）</b>'}</p>
        </div>
        <div class="t05-ctrl-group">
          <small>任务线阵营</small>
          <button class="t05-pill ${data.faction === 'H' ? 'active' : ''}" data-t05-fac="H">部落 · 莫克瓦尔</button>
          <button class="t05-pill ${data.faction === 'A' ? 'active' : ''}" data-t05-fac="A">联盟 · 德莉亚娜</button>
        </div>
      </div>

      <div class="t05-controls">
        <div class="t05-ctrl-group">
          <small>升级目标</small>
          ${milestones.map(m => `<button class="t05-pill ${stage === m.stage ? 'active' : ''}" data-t05-stage="${m.stage}">${esc(m.label || m.short)}</button>`).join('')}
        </div>
        <label class="db-check"><input type="checkbox" id="t05BuyBoe" ${dbT05BuyBoe ? 'checked' : ''}><span>计入 AH 直购 T0 装绑 3 件</span></label>
        <label class="db-check"><input type="checkbox" id="t05ZeroT0" ${dbT05ZeroT0 ? 'checked' : ''}><span>从零刷齐 T0（计入 5 件拾取本耗时）</span></label>
      </div>

      <div class="t05-class-grid">
        ${classes.map(c => {
          const cc = t05CalcFor(c, stage, dbT05BuyBoe, dbT05ZeroT0);
          const active = c.id === cur.id;
          return `<button class="t05-cls-card ${active ? 'active' : ''}" style="--cls-color:${c.color}" data-t05-cls="${c.id}">
            <div class="t05-cls-top">
              <span class="t05-cls-name">${esc(c.name)}</span>
              <div>
                ${c.factionOnly ? dbFacBadge(c.factionOnly) : ''}
                <span class="badge" style="--accent:#8a96a8">${esc(c.armor)}</span>
              </div>
            </div>
            <div class="t05-cls-sets">${esc(c.t0SetName)} → <b class="q4">${esc(c.t05SetName)}</b></div>
            <div class="t05-cls-meta">
              <span class="t05-cls-cost">${data.hasMarket ? exact(cc.total) : exact(cc.fixed) + '+材料'}</span>
              <span>约 ${cc.hMin}–${cc.hMax} 小时</span>
            </div>
          </button>`;
        }).join('')}
      </div>
    </section>

    <section class="box t05-hero">
      <div class="t05-hero-top">
        <div style="min-width:0;flex:1">
          <div class="t05-hero-title">
            <h3 style="color:${cur.color}">${esc(cur.name)}：${esc(cur.t0SetName)} → ${esc(cur.t05SetName)}</h3>
            ${badge(cur.armor, cur.color)}
            ${cur.factionOnly ? dbFacBadge(cur.factionOnly) : dbFacBadge(cur.effectiveFaction)}
            ${badge(activeMs.label || activeMs.short, '#edbb70')}
          </div>
          <p style="margin:6px 0 0;font-size:13px;color:#cfd9e6;line-height:1.6">${esc(cur.highlight)}</p>
          <p style="margin:4px 0 0;font-size:12px;color:var(--muted);line-height:1.55"><b>前置 T0 拾取 5 件刷本路线：</b>${esc(cur.farmRoute)}</p>
        </div>
        <div class="t05-hero-actions">
          <button class="plain" data-db-open="set:${cur.t0SetId}">查看 T0 ${esc(cur.t0SetName)} #${cur.t0SetId}</button>
          <button class="gold" data-db-open="set:${cur.t05SetId}">查看 T0.5 ${esc(cur.t05SetName)} #${cur.t05SetId}</button>
        </div>
      </div>

      <div class="t05-kpis">
        <div class="t05-kpi gold">
          <small>当前目标预估总花费（${esc(activeMs.short)}）</small>
          <strong>${data.hasMarket ? exact(curCalc.total) : exact(curCalc.fixed) + ' + AH材料'}</strong>
          <span>固定金币 ${exact(curCalc.fixed)} + 材料 ${costFmt(curCalc.mat, curCalc.missingMats)}${dbT05BuyBoe ? ` + T0装绑 ${costFmt(curCalc.boe, curCalc.missingBoe)}` : ''}</span>
        </div>
        <div class="t05-kpi">
          <small>任务线必花（固定金币 + 采购材料）</small>
          <strong>${data.hasMarket ? exact(curCalc.questTotal) : exact(curCalc.fixed) + ' + 材料'}</strong>
          <span>${stage === 4 ? esc(data.shared.npcBreakdown) : `阶段 1–${stage} 累计固定金币 ${exact(curCalc.fixed)}`}</span>
        </div>
        <div class="t05-kpi">
          <small>本职业 T0 装绑 AH 参考价（阶段 1–${Math.min(2, stage)}）</small>
          <strong>${costFmt(curCalc.rawBoe, cur.stages[stage - 1].cumMissingBoe)}</strong>
          <span>护腕 / 腰带 / 手套均为装绑，可 AH 廉价直购或三大本小怪顺路刷</span>
        </div>
        <div class="t05-kpi">
          <small>${dbT05ZeroT0 ? '总预估耗时（含从零刷齐 T0）' : '仅升级任务线预估耗时'}</small>
          <strong>${curCalc.hMin} – ${curCalc.hMax} 小时</strong>
          <span>${fullFarm[1] > 0
            ? `任务线 ${curCalc.qMin}–${curCalc.qMax}h；若从零刷齐拾取 T0 另需约 ${fullFarm[0]}–${fullFarm[1]}h（视掉率）`
            : '阶段 1–2 仅需装绑 T0，无需前置刷 5 人本拾取件'}</span>
        </div>
      </div>

      ${cur.t05Bonuses?.length ? `<div class="t05-bonuses">${cur.t05Bonuses.map(([n, txt]) => `
        <div class="t05-bonus"><b>(${n}) 套装：</b>${esc(txt)}</div>`).join('')}</div>` : ''}
    </section>

    <section class="box t05-section">
      <div class="t05-section-head">
        <h3>8 件套升级对照与基础件出处（${esc(cur.t0SetName)} → ${esc(cur.t05SetName)}）</h3>
        <small class="muted">点击任意装备可查看完整属性与悬浮提示 · 点击副本/首领直达掉落库</small>
      </div>
      <div class="tablewrap">
        <table class="t05-table">
          <thead>
            <tr>
              <th>部位 / 阶段</th>
              <th>T0 基础件与获取出处</th>
              <th></th>
              <th>T0.5 升级成品（装等 / 核心属性）</th>
              <th>交付任务</th>
            </tr>
          </thead>
          <tbody>
            ${cur.pieces.map(p => {
              const t0 = p.t0;
              const t05 = p.t05;
              const dim = p.stage > stage ? 't05-row-dim' : '';
              const srcHtml = p.isBoe
                ? `${badge('装绑 BoE', '#52d9af')} ${p.boePrice != null ? `<span class="up">AH ${exact(p.boePrice)}</span><small class="muted">（在售 ${p.boeAvail}）</small>` : '<small class="muted">AH 暂无在售（三大本小怪/首领掉落）</small>'}`
                : (p.bopDrop
                  ? `${badge('拾取 BoP', '#c985ff')} ${p.bopDrop.dungeonId ? `<button class="plain" data-db-open="dungeon:${esc(p.bopDrop.dungeonId)}"><b>${esc(p.bopDrop.dungeon)}</b></button>` : `<b>${esc(p.bopDrop.dungeon)}</b>`} · <button class="plain" data-db-open="npc:${p.bopDrop.npcId}">${esc(p.bopDrop.boss)}</button>${p.bopDrop.rate ? ` <small class="muted">(${p.bopDrop.rate}%)</small>` : ''}`
                  : badge('拾取 BoP', '#c985ff'));
              const t05Brief = t05 ? dbItemCombatBrief(t05, 4) : '';
              return `<tr class="${dim}">
                <td style="white-space:nowrap">
                  <b>${esc(p.slot)}</b><br>
                  <small class="muted">阶段 ${p.stage}</small>
                </td>
                <td>${t0 ? `<div class="t05-item-cell">${dbIcon(t0, true)}<div style="min-width:0">
                  <button class="plain" data-db-open="item:${t0.id}"><b class="q${t0.quality}">${esc(t0.name)}</b></button>
                  <div class="t05-item-meta">${srcHtml}</div>
                </div></div>` : '—'}</td>
                <td class="t05-arrow">→</td>
                <td>${t05 ? `<div class="t05-item-cell">${dbIcon(t05, true)}<div style="min-width:0">
                  <button class="plain" data-db-open="item:${t05.id}"><b class="q${t05.quality}">${esc(t05.name)}</b></button>
                  <div class="t05-item-meta"><span>装等 ${t05.ilvl}</span>${t05Brief ? `<span class="db-brief-stats">${esc(t05Brief)}</span>` : ''}</div>
                </div></div>` : '—'}</td>
                <td style="white-space:nowrap">${p.turninQuest
                  ? `<button class="t05-qbtn turnin" data-db-open="quest:${p.turninQuest.id}">${esc(p.turninQuest.name)} <small>#${p.turninQuest.id}</small></button>`
                  : '—'}</td>
              </tr>`;
            }).join('')}
          </tbody>
        </table>
      </div>
    </section>

    <section class="box t05-section">
      <div class="t05-section-head">
        <h3>四阶段升级任务流程、职业专属召唤与分阶段花费</h3>
        <small class="muted">点击任务卡片可查看完整任务链、接取 NPC 与任务地图</small>
      </div>
      <div class="t05-stages">
        ${cur.stages.map(st => {
          const isOver = st.stage > stage;
          const stTotal = st.questCopper + (dbT05BuyBoe ? st.boeCopper : 0);
          return `<article class="t05-stage ${isOver ? 'dim' : ''}">
            <div class="t05-stage-head">
              <div class="t05-stage-l">
                <span class="t05-stage-num">${st.stage}</span>
                <h4>${esc(st.title)}</h4>
                ${badge(st.groupSize, st.stage >= 3 ? '#c985ff' : '#52d9af')}
                ${st.slots.map(sl => badge(sl, '#88b5ff')).join('')}
                ${isOver ? badge('超出当前目标', '#8a96a8') : ''}
              </div>
              <div class="t05-stage-r">
                <span>耗时 <b>${st.hoursMin}–${st.hoursMax}h</b></span>
                <span>本阶段 <b style="color:var(--gold)">${data.hasMarket ? exact(stTotal) : exact(st.fixedCopper) + (st.ahMaterials.length ? '+材料' : '')}</b></span>
                <small class="muted">累计 ${st.cumHoursMin}–${st.cumHoursMax}h · ${data.hasMarket ? exact(st.cumQuestCopper + (dbT05BuyBoe ? st.cumBoeCopper : 0)) : exact(st.cumFixedCopper) + '+'}</small>
              </div>
            </div>
            <div class="t05-stage-body">
              <p class="t05-stage-desc">${esc(st.summary)}</p>

              ${st.branch ? `<div class="t05-branch-grid">
                ${[['left', '职业专属 · 瓦塔拉克饰品左瓣'], ['right', '职业专属 · 瓦塔拉克饰品右瓣']].map(([side, ttl]) => {
                  const br = st.branch[side];
                  return `<div class="t05-branch-card">
                    <h5><span>${ttl}</span><button class="plain" data-db-open="dungeon:${esc(br.dungeonId)}" style="color:var(--gold)">${esc(br.dungeon)} →</button></h5>
                    <p><b>1. 野外关键材料：</b><button class="plain" data-db-open="item:${br.matItemId}"><b style="color:#ffd275">${esc(br.matName)}</b></button>（${esc(br.matWhere)}）</p>
                    <p><b>2. 召唤 5 人首领：</b><button class="plain" data-db-open="npc:${br.bossId}"><b style="color:#c985ff">${esc(br.bossName)}</b></button> · ${esc(br.spot)}</p>
                    <div class="t05-quests-flow" style="margin-top:2px">
                      <button class="t05-qbtn branch" data-db-open="quest:${br.matQuestId}">前置材料任务 #${br.matQuestId}</button>
                      <button class="t05-qbtn branch" data-db-open="quest:${br.bossQuestId}">召唤击杀任务 #${br.bossQuestId}</button>
                    </div>
                  </div>`;
                }).join('')}
              </div>` : ''}

              <div>
                <small class="muted" style="display:block;margin-bottom:5px;font-weight:600">核心步骤与要点</small>
                <ul class="t05-task-list">${st.worldTasks.map(t => `<li>${esc(t)}</li>`).join('')}</ul>
              </div>

              <div>
                <small class="muted" style="display:block;margin-bottom:6px;font-weight:600">任务顺序（共 ${st.quests.length} 步）</small>
                <div class="t05-quests-flow">
                  ${st.quests.map((q, idx) => `${idx > 0 ? '<span class="muted">→</span>' : ''}<button class="t05-qbtn ${q.isTurnin ? 'turnin' : q.isBranch ? 'branch' : ''}" data-db-open="quest:${q.id}" title="${esc(q.obj)}">${idx + 1}. ${esc(q.name)}${q.tag ? ` <small>[${esc(q.tag)}]</small>` : ''}</button>`).join('')}
                </div>
              </div>

              ${(st.fixedFees.length || st.ahMaterials.length || (dbT05BuyBoe && st.boeItems.length)) ? `<div>
                <small class="muted" style="display:block;margin-bottom:6px;font-weight:600">本阶段花费明细</small>
                <div class="t05-cost-grid">
                  ${st.fixedFees.map(f => `<div class="t05-fee-chip">
                    <div style="min-width:0">
                      <div>${f.itemId ? `<button class="plain" data-db-open="item:${f.itemId}"><b>${esc(f.label)}</b></button>` : `<b>${esc(f.label)}</b>`}</div>
                      <small class="muted" style="display:block;margin-top:2px">${esc(f.note)}</small>
                    </div>
                    <b>${exact(f.copper)}</b>
                  </div>`).join('')}
                  ${st.ahMaterials.map(m => `<button class="db-loot-btn" data-db-open="item:${m.id}">
                    ${dbIcon(m, true)}
                    <div class="mid">
                      <div class="nm q${m.quality}">${esc(m.name)} × ${m.qty}</div>
                      <small>${m.cost != null ? `单价 ${exact(m.unitCost)} · 小计 <b class="up">${exact(m.cost)}</b>${m.thin ? ' (库存偏紧)' : ''}` : '<span class="down">AH 暂无报价</span>'}</small>
                    </div>
                  </button>`).join('')}
                  ${dbT05BuyBoe ? st.boeItems.map(b => `<button class="db-loot-btn" data-db-open="item:${b.id}">
                    ${dbIcon(b, true)}
                    <div class="mid">
                      <div class="nm q${b.quality}">${esc(b.name)} <small style="display:inline;color:#52d9af">(T0装绑)</small></div>
                      <small>${b.cost != null ? `AH 最低 <b class="up">${exact(b.cost)}</b>（在售 ${b.avail}）` : '<span class="down">AH 暂无在售</span>'}</small>
                    </div>
                  </button>`).join('') : ''}
                </div>
              </div>` : ''}

              ${st.tips ? `<div class="t05-tip"><b>实用提示：</b>${esc(st.tips)}</div>` : ''}
            </div>
          </article>`;
        }).join('')}
      </div>
    </section>

    <section class="box t05-section">
      <div class="t05-section-head">
        <h3>一键采购与花费总账（${esc(cur.name)} · ${esc(activeMs.label || activeMs.short)}）</h3>
        <div class="t05-hero-actions">
          <button id="t05CopyTxt" class="plain">复制文字采购清单</button>
          <button id="t05CopyAuc" class="gold">导出 Auctionator 购物清单</button>
        </div>
      </div>
      <div class="tablewrap">
        <table>
          <thead>
            <tr>
              <th>项目 / 材料</th>
              <th>所属阶段</th>
              <th class="num">数量</th>
              <th class="num">实时单价</th>
              <th class="num">小计</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            ${shopFees.map(f => `<tr>
              <td>${f.itemId ? `<button class="plain" data-db-open="item:${f.itemId}"><b style="color:var(--gold)">${esc(f.label)}</b></button>` : `<b style="color:var(--gold)">${esc(f.label)}</b>`} ${badge('固定金币', '#edbb70')}</td>
              <td>阶段 ${f.stage}</td>
              <td class="num">1</td>
              <td class="num">${exact(f.copper)}</td>
              <td class="num"><b>${exact(f.copper)}</b></td>
              <td><small class="muted">${esc(f.note)}</small></td>
            </tr>`).join('')}
            ${shopAhRows.map(m => `<tr>
              <td><div class="t05-item-cell">${dbIcon(m, true)}<button class="plain" data-db-open="item:${m.id}"><b class="q${m.quality}">${esc(m.name)}</b></button></div></td>
              <td>阶段 ${m.stage}</td>
              <td class="num">× ${m.qty}</td>
              <td class="num">${m.unitCost != null ? exact(m.unitCost) : '<span class="down">缺报价</span>'}</td>
              <td class="num">${m.cost != null ? `<b class="up">${exact(m.cost)}</b>` : '<span class="down">—</span>'}</td>
              <td><small class="muted">${esc(m.note || '')}${m.thin ? ' · 库存偏紧' : ''}</small></td>
            </tr>`).join('')}
          </tbody>
        </table>
      </div>
      <div class="t05-shop-foot">
        <span class="muted">共 ${shopFees.length} 项固定金币 + ${shopAhRows.length} 项拍卖行采购物 · 省钱建议：月布可裁缝自洗、黑暗符文刷通灵头盔时顺路获取、大块魔光碎片分解 60 级蓝装。</span>
        <div style="font-size:15px">合计预估：<b style="color:var(--gold)">${data.hasMarket ? exact(curCalc.total) : exact(curCalc.fixed) + ' + AH材料'}</b></div>
      </div>
    </section>
  </div>`;

  // Bind interactive controls
  $('dbBody').querySelectorAll('[data-t05-cls]').forEach(btn => {
    btn.onclick = () => {
      dbFilters.cls = btn.dataset.t05Cls;
      syncHash('replace');
      renderDbT05(data);
    };
  });
  $('dbBody').querySelectorAll('[data-t05-stage]').forEach(btn => {
    btn.onclick = () => {
      dbT05Stage = +btn.dataset.t05Stage;
      renderDbT05(data);
    };
  });
  $('dbBody').querySelectorAll('[data-t05-fac]').forEach(btn => {
    btn.onclick = () => {
      const f = btn.dataset.t05Fac;
      if (f === data.faction) return;
      dbFilters.fac = f;
      syncHash('replace');
      loadDbContent();
    };
  });
  if ($('t05BuyBoe')) {
    $('t05BuyBoe').onchange = e => {
      dbT05BuyBoe = !!e.target.checked;
      renderDbT05(data);
    };
  }
  if ($('t05ZeroT0')) {
    $('t05ZeroT0').onchange = e => {
      dbT05ZeroT0 = !!e.target.checked;
      renderDbT05(data);
    };
  }
  if ($('t05CopyTxt')) {
    $('t05CopyTxt').onclick = () => {
      const lines = [
        `【${cur.name} T0.5（${cur.t0SetName} → ${cur.t05SetName}）采购清单 · ${activeMs.label || activeMs.short}】`,
        `预估总花费：${data.hasMarket ? exact(curCalc.total) : exact(curCalc.fixed) + ' + 材料'} | 升级任务线耗时：${curCalc.qMin}–${curCalc.qMax} 小时`,
        '',
        '【固定金币费用】',
        ...shopFees.map(f => `- [阶段${f.stage}] ${f.label}: ${exact(f.copper)}`),
      ];
      if (shopAhRows.length) {
        lines.push('', '【拍卖行采购材料 / T0 装绑】');
        for (const m of shopAhRows) {
          lines.push(`- [阶段${m.stage}] ${m.name} x${m.qty}${m.cost != null ? ` ≈ ${exact(m.cost)} (单价 ${exact(m.unitCost)})` : ' (AH暂无报价)'}`);
        }
      }
      copyText(lines.join('\n'), '已复制 T0.5 采购清单到剪贴板', 'T0.5 采购清单');
    };
  }
  if ($('t05CopyAuc')) {
    $('t05CopyAuc').onclick = () => {
      if (!shopAhRows.length) {
        toast('当前阶段无需从拍卖行采购物品');
        return;
      }
      const entries = shopAhRows.map(m => ({
        name: m.name,
        qty: m.qty,
        maxUnit: m.unitCost ? Math.ceil(m.unitCost * 1.15) : 0,
      }));
      const res = auctionatorString(`T0.5-${cur.name}-${activeMs.short}`, entries);
      copyText(res.text, `已复制 Auctionator 购物清单（${res.count} 项），可在游戏内导入`, 'Auctionator 购物清单');
    };
  }
}

// Delegated click & Enter handling inside #db
document.addEventListener('click', e => {
  const el = e.target.closest('#db [data-db-tab], #db [data-db-open], #db [data-db-pg], #db [data-db-sort], #db [data-db-opps], #db [data-db-t05]');
  if (!el || el.disabled) return;
  if (el.dataset.dbT05) {
    switchDbTab('t05', { filters: { cls: el.dataset.dbT05 }, q: '' });
    return;
  }
  if (el.dataset.dbTab) {
    const track = !el.dataset.dbNotrack;
    if (el.dataset.dbTab === 'raid-prices' && dbTab === 'raid-prices' && dbView) {
      if (track) dbRecordCatClick('raid-prices');
      dbView = dbId = '';
      syncHash('push');
      renderDb();
      return;
    }
    if (el.dataset.dbTab === 'supplies') {
      switchDbTab('supplies', {filters: {dclass: dbFilters.dclass, dspec: dbFilters.dspec}, q: '', track});
      return;
    }
    if (el.dataset.dbTab === 'raids') {
      openRaidGuide(dbView === 'dungeon' ? dbId : dbFilters.raid, dbFilters.boss);
      return;
    }
    const keep = el.dataset.dbTab === 'dungeons' && dbView === 'dungeon';
    switchDbTab(el.dataset.dbTab, keep ? {filters: dbFilters, track} : {track});
    return;
  }
  if (el.dataset.dbOpen) {
    const idx = el.dataset.dbOpen.indexOf(':');
    openDbEntity(el.dataset.dbOpen.slice(0, idx), el.dataset.dbOpen.slice(idx + 1));
    return;
  }
  if (el.dataset.dbPg) {
    dbPg = Math.max(1, +el.dataset.dbPg);
    syncHash('push');
    loadDbContent();
    window.scrollTo({ top: 0, behavior: 'smooth' });
    return;
  }
  if (el.dataset.dbSort) {
    const k = el.dataset.dbSort;
    dbDesc = dbSort === k ? !dbDesc : true;
    dbSort = k;
    dbPg = 1;
    syncHash('replace');
    loadDbContent();
    return;
  }
  if (el.dataset.dbOpps) {
    const q = el.dataset.dbOpps;
    if (window.hideWowTooltip) hideWowTooltip();
    page = 'radar';
    reset();
    $('search').value = q;
    risk = '含亏损配方';
    render();
    syncHash('push');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
});
document.addEventListener('keydown', e => {
  if (e.target.matches('#db tr[data-db-open]') && e.key === 'Enter') e.target.click();
});
