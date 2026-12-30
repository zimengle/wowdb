'use strict';

const GH_STAGES = ['p1', 'pre', 'pvp', 'pvp_h', 'lv50', 'lv40', 'lv30', 'lv20'];
function ghLoadPref() {
  const s = typeof stored === 'function' ? stored('gearState', null) : null;
  return s && typeof s === 'object' ? s : {};
}
function ghSavePref() {
  if (typeof writeLocal === 'function') {
    writeLocal('gearState', { cls: ghCls, spec: ghSpec, stage: ghStage, mode: ghViewMode });
  }
}
const _ghPref = ghLoadPref();

let ghMeta = null;
let gh3dMeta = null;
let ghCls = typeof _ghPref.cls === 'string' && _ghPref.cls ? _ghPref.cls.toUpperCase() : 'WARRIOR';
let ghSpec = typeof _ghPref.spec === 'string' && _ghPref.spec ? _ghPref.spec : 'Arms';
let ghStage = GH_STAGES.includes(_ghPref.stage) ? _ghPref.stage : 'p1';
let ghSlot = 'head';
let ghRace = 'human_m';
let ghRaceManual = false;
let ghViewMode = _ghPref.mode === 'matrix' ? 'matrix' : 'builder'; // 'builder' | 'matrix'
let ghData = null;          // current /api/gear/bis response
let ghCustom = {};          // {slot: {itemId, enchantId}}
let ghCustomName = '';
let ghActiveSavedId = '';
let ghItemPool = {};        // id -> enriched item (from bis + resolved custom items)
let ghSetPool = {};         // setId -> set info
let ghSearchOpen = false;
let ghSearchQ = '';
let ghSearchResults = [];
let ghTok = 0;
let gh3dViewer = null;

const GH_GIGP_SLOTS = [
  'head', 'neck', 'shoulder', 'chest', 'waist', 'legs', 'feet',
  'wrist', 'hands', 'finger1', 'finger2', 'trinket1', 'trinket2',
  'back', 'main', 'off', 'ranged',
];
const GH_ROLE_ZH = { dps: '输出', tank: '坦克', heal: '治疗' };

// Exact WoW Armory 3-column paperdoll arrangement
const GH_LEFT_SLOTS = [
  { id: 'head', name: '头部' },
  { id: 'neck', name: '项链' },
  { id: 'shoulder', name: '肩部' },
  { id: 'back', name: '背部' },
  { id: 'chest', name: '胸部' },
  { id: 'shirt', name: '衬衫', decor: true },
  { id: 'tabard', name: '战袍', decor: true },
  { id: 'wrist', name: '手腕' },
];
const GH_RIGHT_SLOTS = [
  { id: 'hands', name: '手' },
  { id: 'waist', name: '腰部' },
  { id: 'legs', name: '腿部' },
  { id: 'feet', name: '脚' },
  { id: 'finger1', name: '戒指' },
  { id: 'finger2', name: '戒指' },
  { id: 'trinket1', name: '饰品' },
  { id: 'trinket2', name: '饰品' },
];
const GH_WEAPON_SLOTS = [
  { id: 'main', name: '主手' },
  { id: 'off', name: '副手' },
  { id: 'ranged', name: '远程' },
];
const GH_ARMORY_Q = ['#9d9d9d', '#d8dee9', '#1eff00', '#1e8cff', '#b458ff', '#ff9429'];

function ghApiArgs(extra = {}) {
  const base = (typeof snap !== 'undefined' && snap) ? { key: snap.key, ts: snap.observedAt } : {};
  return { ...base, ...extra };
}

function ghSavedPlans() {
  const arr = stored('gearPlans', []);
  return Array.isArray(arr) ? arr : [];
}

function ghSavePlansList(list) {
  save('gearPlans', list.slice(0, 200));
}

// ---------- Native GearInsight GIGP1 Encoder (100% in-game compatible) ----------
function ghDjb24(str) {
  const bytes = new TextEncoder().encode(str);
  let h = 5381;
  for (let i = 0; i < bytes.length; i++) {
    h = (h * 33 + bytes[i]) % 16777216;
  }
  return h.toString(16).padStart(6, '0');
}

function ghB64UrlEncode(str) {
  if (!str) return '';
  const bytes = new TextEncoder().encode(str);
  let bin = '';
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function ghCleanName(str) {
  return String(str || '').replace(/[\x00-\x1f<>.\|\\]/g, '').trim().slice(0, 24);
}

function ghEncodeGigp1(cls, spec, loadout, name = '') {
  const toks = GH_GIGP_SLOTS.map(sk => {
    const e = loadout[sk];
    const iid = Number(e?.itemId || 0);
    const eid = Number(e?.enchantId || 0);
    if (!(iid > 0)) return '';
    return iid.toString(36) + (eid > 0 ? '_' + eid.toString(36) : '');
  });
  const nm = ghCleanName(name);
  const head = `GIGP1.${String(cls || 'WARRIOR').toUpperCase()}.${spec || ''}.${toks.join('-')}.${ghB64UrlEncode(nm)}`;
  return `${head}.${ghDjb24(head)}`;
}

function ghDefaultPlanName() {
  const stage = ghMeta?.stages.find(s => s.id === ghStage);
  return `${ghData?.className || ghCls}${ghData?.specName || ghSpec}·${stage?.faction ? stage.short : '自定义配装'}`;
}

function ghExportJsonObj() {
  const slotsObj = {};
  for (const sk of GH_GIGP_SLOTS) {
    const e = ghCustom[sk];
    if (e?.itemId > 0) {
      const it = ghItemPool[e.itemId];
      slotsObj[sk] = {
        itemId: e.itemId,
        name: it?.name || '',
        ...(e.enchantId > 0 ? { enchantId: e.enchantId } : {}),
      };
    }
  }
  return {
    type: 'goldvein-gear-plan',
    version: 1,
    cls: ghCls,
    spec: ghSpec,
    stage: ghStage,
    name: ghCustomName || ghDefaultPlanName(),
    gigp1: ghEncodeGigp1(ghCls, ghSpec, ghCustom, ghCustomName || ghDefaultPlanName()),
    slots: slotsObj,
  };
}

function ghDispose3D() {
  if (gh3dViewer) {
    gh3dViewer.dispose();
    gh3dViewer = null;
  }
}

function ghSync3DScene() {
  const canvas = $('gh3dCanvas');
  if (!canvas || !window.Wow3DViewer) return;
  if (!gh3dViewer || gh3dViewer.canvas !== canvas) {
    ghDispose3D();
    gh3dViewer = new window.Wow3DViewer(canvas);
  }
  const slotMap = {};
  for (const sk of GH_GIGP_SLOTS) {
    const e = ghCustom[sk];
    if (e?.itemId > 0) {
      const it = ghItemPool[e.itemId];
      slotMap[sk] = { itemId: e.itemId, invType: it?.invType || 0 };
    }
  }
  const ld = $('gh3dLoading');
  if (ld && !gh3dViewer.charData) ld.hidden = false;
  gh3dViewer.setScene(ghRace, slotMap).then(() => {
    if ($('gh3dLoading')) $('gh3dLoading').hidden = true;
  });
}

function openGearHall(cls, spec, stage, push = true) {
  if (window.hideWowTooltip) hideWowTooltip();
  if (typeof chDispose3D === 'function') chDispose3D();
  if (cls) {
    ghCls = cls.toUpperCase();
    ghRaceManual = false;
  }
  if (spec) ghSpec = spec;
  if (stage) ghStage = stage;
  ghSavePref();
  if (page !== 'gear') {
    page = 'gear';
    if (typeof syncNavActive === 'function') syncNavActive('gear');
    $('title').textContent = pages.gear;
    ['highlights', 'board', 'ledger', 'review', 'trend', 'leveling', 'db', 'talents', 'keybinds', 'char'].forEach(id => {
      if ($(id)) $(id).hidden = true;
    });
    if ($('gear')) $('gear').hidden = false;
  }
  if (push) syncHash('push');
  renderGearHall();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function openGearHallWithCustom(cls, spec, stage, slotsObj, race3d = '', planName = '') {
  if (window.hideWowTooltip) hideWowTooltip();
  if (typeof chDispose3D === 'function') chDispose3D();
  if (cls) ghCls = cls.toUpperCase();
  if (spec) ghSpec = spec;
  if (stage) ghStage = stage;
  if (race3d) { ghRace = race3d; ghRaceManual = true; }
  ghSavePref();
  ghCustom = {};
  const iids = [];
  for (const [sk, v] of Object.entries(slotsObj || {})) {
    const iid = Number(v?.itemId || 0);
    if (iid > 0) {
      ghCustom[sk] = { itemId: iid, enchantId: Number(v.enchantId || 0) };
      iids.push(iid);
    }
  }
  ghCustomName = planName || '';
  ghActiveSavedId = '';
  if (iids.length) {
    try {
      const res = await api('gear/resolve', ghApiArgs({ ids: iids.join(',') }));
      Object.assign(ghItemPool, res.items || {});
      Object.assign(ghSetPool, res.sets || {});
    } catch {}
  }
  if (page !== 'gear') {
    page = 'gear';
    if (typeof syncNavActive === 'function') syncNavActive('gear');
    $('title').textContent = pages.gear;
    ['highlights', 'board', 'ledger', 'review', 'trend', 'leveling', 'db', 'talents', 'keybinds', 'char'].forEach(id => {
      if ($(id)) $(id).hidden = true;
    });
    if ($('gear')) $('gear').hidden = false;
  }
  syncHash('push');
  await renderGearHall(true);
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function renderGearHall(keepCustom = false) {
  const box = $('gear');
  if (!box) return;
  const tok = ++ghTok;
  if (!ghMeta) {
    box.innerHTML = `<div class="box">${empty('正在加载全职业配装大厅…')}</div>`;
    try {
      const [meta, m3d] = await Promise.all([
        api('gear/meta'),
        api('gear/3d/meta').catch(() => ({ available: false, races: [], defaultClassRace: {} })),
      ]);
      ghMeta = meta;
      gh3dMeta = m3d;
      if (tok !== ghTok || page !== 'gear') return;
    } catch (e) {
      if (tok === ghTok) box.innerHTML = `<div class="box">${empty('配装大厅加载失败：' + esc(e.message))}</div>`;
      return;
    }
  }
  const cObj = ghMeta.classes.find(c => c.id === ghCls) || ghMeta.classes[0];
  ghCls = cObj.id;
  if (!cObj.specs.some(s => s.id === ghSpec)) ghSpec = cObj.specs[0].id;
  if (!ghMeta.stages.some(s => s.id === ghStage)) ghStage = 'p1';
  ghSavePref();
  if (!ghRaceManual && gh3dMeta?.defaultClassRace?.[ghCls]) {
    ghRace = gh3dMeta.defaultClassRace[ghCls];
  }

  // Keep existing shell + 3D canvas alive if already mounted!
  if (!$('ghBody')) {
    box.innerHTML = renderGearShell(cObj) + `<div id="ghBody"><div class="box">${empty('正在计算该天赋阶段 Top 10 配装与获取方式…')}</div></div>`;
  } else {
    ghRefreshTop();
  }

  try {
    const res = await api('gear/bis', ghApiArgs({ cls: ghCls, spec: ghSpec, stage: ghStage, subcraft: cfg.subcraft }));
    if (tok !== ghTok || page !== 'gear') return;
    const hadPrev = Boolean(ghData);
    ghData = res;
    ghIndexData(res);
    if (!keepCustom || (!hadPrev && !Object.keys(ghCustom).length)) {
      ghCustom = {};
      for (const [sk, v] of Object.entries(res.defaultLoadout || {})) {
        ghCustom[sk] = { itemId: v.itemId, enchantId: v.enchantId || 0 };
      }
      ghCustomName = '';
      ghActiveSavedId = '';
    }
    renderGearBody(true);
  } catch (e) {
    if (tok === ghTok && $('ghBody')) {
      ghDispose3D();
      $('ghBody').innerHTML = `<div class="box">${empty('加载失败：' + esc(e.message))}</div>`;
    }
  }
}

function ghIndexData(res) {
  for (const list of Object.values(res.slots || {})) {
    for (const it of list) ghItemPool[it.id] = it;
  }
  for (const [sid, st] of Object.entries(res.sets || {})) ghSetPool[sid] = st;
}

function renderGearShell(cObj) {
  const stgObj = ghMeta.stages.find(s => s.id === ghStage) || ghMeta.stages[0];
  const saved = ghSavedPlans();
  let scoreNote = '';
  if (!stgObj.faction && ghData?.stage === ghStage) {
    const first = Object.values(ghData.slots).find(items => items.length)?.[0];
    scoreNote = first && first.hitLoss == null
      ? '当前服务仍在使用旧排名。请关闭旧服务，再运行 Start 脚本加载评分榜。'
      : '按专精评分从高到低排列，精选标签仅标明来源。'
        + (stgObj.lv === 60 ? '以本阶段默认配装估算套装收益和命中溢出，手动换装不改变排名。' : '')
        + '特效仅计入有专精估值的部分。';
  }
  return `<div class="box gh-top">
    <div class="gh-cls-bar">
      ${ghMeta.classes.map(c => `<button class="gh-cls-btn ${c.id === ghCls ? 'active' : ''}" style="--cc:${c.color}" data-gh-cls="${c.id}"><i></i>${esc(c.name)}</button>`).join('')}
    </div>
    <div class="gh-row">
      <div class="gh-specs">
        ${cObj.specs.map(s => `<button class="gh-spec-btn ${s.id === ghSpec ? 'active' : ''}" data-gh-spec="${s.id}">${esc(s.name)}<span class="gh-role-tag">${GH_ROLE_ZH[s.role] || ''}</span></button>`).join('')}
        <button class="plain" data-gh-to-talents="1" style="margin-left:6px;font-size:12.5px">查看该专精天赋 ${icon('go')}</button>
        ${stgObj.faction ? `<button class="plain" data-gh-act="pvpSets">查看 PvP 军装 ${icon('go')}</button>` : `
        <button class="plain" data-gh-act="dungeons">查看适合副本 ${icon('go')}</button>
        <button class="plain" data-gh-act="supplies">团本物资 ${icon('go')}</button>`}
      </div>
      <div class="gh-stages">
        ${ghMeta.stages.map(st => `<button class="gh-stg-btn ${st.id === ghStage ? 'active' : ''}" data-gh-stage="${st.id}" title="${esc(st.desc)}">${esc(st.short)}</button>`).join('')}
      </div>
    </div>
    <div class="gh-stage-note">${esc(stgObj.name)} · ${esc(stgObj.desc)}
      ${scoreNote ? `<br>${esc(scoreNote)}` : ''}
    </div>
    <div class="gh-actions">
      <button class="${ghViewMode === 'builder' ? 'gold' : ''}" data-gh-mode="builder">3D 角色试衣间 & 部位 Top 10</button>
      <button class="${ghViewMode === 'matrix' ? 'gold' : ''}" data-gh-mode="matrix">全 17 部位前 10 一览</button>
      <span style="flex:1"></span>
      <button data-gh-act="fillBis">${stgObj.faction ? '一键填充 PvP 推荐' : '一键填充当前 BiS #1'}</button>
      <button data-gh-act="clear">清空</button>
      <button data-gh-act="save">保存配装</button>
      <button class="gold" data-gh-act="export">${icon('copy')} 导出配装</button>
      <button data-gh-act="import">${icon('download')} 导入配装</button>
    </div>
    ${saved.length ? `<div class="gh-saved-bar"><small class="muted">已保存方案：</small>${saved.map(p => `
      <span class="gh-saved-pill ${p.id === ghActiveSavedId ? 'active' : ''}">
        <button class="plain" data-gh-load-saved="${esc(p.id)}" style="color:inherit;font-size:12px">${esc(p.name)} <small class="muted">(${esc(p.clsZh || p.cls)})</small></button>
        <button class="x" data-gh-del-saved="${esc(p.id)}" title="删除方案" aria-label="删除">×</button>
      </span>`).join('')}</div>` : ''}
  </div>`;
}

function ghRefreshTop() {
  const cObj = ghMeta?.classes?.find(c => c.id === ghCls) || ghMeta?.classes?.[0];
  const topEl = $('gear')?.querySelector('.gh-top');
  if (cObj && topEl) topEl.outerHTML = renderGearShell(cObj);
}

function ghEnchantLookup(enchantId) {
  if (!enchantId || !ghData?.enchants) return null;
  for (const list of Object.values(ghData.enchants)) {
    for (const e of list) {
      if (e.enchantId === enchantId) return e;
    }
  }
  return null;
}

function ghItemStatBrief(it) {
  if (!it) return '';
  const bits = [];
  if (it.dmgMax > 0) bits.push(`${it.dmgMin}-${it.dmgMax}伤害 (${Number(it.dps || 0).toFixed(1)} DPS)`);
  if (it.armor > 0) bits.push(`${count(it.armor)}护甲`);
  if (it.stats?.length) {
    for (const s of it.stats.slice(0, 4)) bits.push(typeof s === 'string' ? s : s.text);
  }
  return bits.join(' · ');
}

function ghComputeSummary() {
  let ilvlSum = 0, equippedCnt = 0, totalArmor = 0, ahTotal = 0, ahCount = 0;
  const statTotals = new Map();
  const setCounts = new Map();
  let mainDps = 0, mainRange = '';

  for (const sk of GH_GIGP_SLOTS) {
    const e = ghCustom[sk];
    if (!e?.itemId) continue;
    const it = ghItemPool[e.itemId];
    if (!it) continue;
    equippedCnt++;
    if (it.ilvl > 0) ilvlSum += it.ilvl;
    if (it.armor > 0) totalArmor += it.armor;
    if (sk === 'main' && it.dmgMax > 0) {
      mainDps = it.dps || 0;
      mainRange = `${it.dmgMin}–${it.dmgMax}`;
    }
    for (const s of it.stats || []) {
      if (s && typeof s === 'object' && s.id && s.val) {
        const prev = statTotals.get(s.id) || { id: s.id, name: s.name, val: 0 };
        prev.val += s.val;
        statTotals.set(s.id, prev);
      }
    }
    if (it.setId > 0) setCounts.set(it.setId, (setCounts.get(it.setId) || 0) + 1);
    if (it.ahLow > 0) { ahTotal += it.ahLow; ahCount++; }
  }
  const avgIlvl = equippedCnt ? (ilvlSum / equippedCnt).toFixed(1) : '0';
  const sortedStats = [...statTotals.values()].sort((a, b) => Math.abs(b.val) - Math.abs(a.val));
  const sets = [];
  for (const [sid, cnt] of setCounts.entries()) {
    const info = ghSetPool[sid];
    if (info && cnt >= 1) sets.push({ ...info, count: cnt });
  }
  sets.sort((a, b) => b.count - a.count);
  return { avgIlvl, equippedCnt, totalArmor, mainDps, mainRange, sortedStats, sets, ahTotal, ahCount };
}

function gearSourceLabel(s) {
  const label = `<b>${esc(s.tag)}</b>`;
  if (!s.exchange) return label + `<span>${esc(s.text)}</span>`;
  return `${label}<strong class="gh-cost">${esc(s.exchange)}</strong><span>${esc(s.vendor)}</span>`;
}

function renderGearSourcePills(it) {
  const srcs = it.sources || [];
  const pills = srcs.map(s => {
    const cls = s.kind === 'raid' ? 'raid' : s.kind === 'dungeon' ? 'dungeon' : s.kind === 'craft' ? 'craft' : s.kind === 'quest' ? 'quest' : '';
    return `<button class="gh-src-pill ${cls}" data-gh-jump="${esc(s.linkType || 'item')}:${esc(s.linkId || it.id)}">${gearSourceLabel(s)}</button>`;
  });
  if (it.ahLow > 0) {
    pills.push(`<span class="gh-src-pill" style="cursor:default"><b>AH</b><span class="up">${exact(it.ahLow)}</span></span>`);
  }
  return pills.join('') || '<span class="muted" style="font-size:11.5px">暂无详细出处</span>';
}

function renderRankCard(it, slotKey, isEq, compact = false) {
  const rk = it.rank || 0;
  const rkCls = rk === 1 ? 'r1' : rk === 2 ? 'r2' : rk === 3 ? 'r3' : '';
  const tagCol = it.sources?.[0]?.kind === 'pvp' ? '#f18c84' : it.rankTag === 'BiS精选' ? '#edbb70' : it.rankTag?.includes('团本') ? '#c985ff' : it.rankTag === '阶段精选' ? '#52d9af' : '#8da2be';
  const brief = ghItemStatBrief(it);
  const adjustments = [
    ['特效', it.procScore], ['套装', it.setScore], ['命中溢出', -it.hitLoss]
  ].filter(([, v]) => v).map(([label, v]) => label + (v > 0 ? ' +' : ' ') + count(v)).join(' · ');
  const eff0 = it.effects?.[0] ? `${it.effects[0][0]}：${it.effects[0][1]}` : '';
  return `<div class="gh-rank-card ${isEq ? 'equipped' : ''}">
    <div class="gh-rk-num ${rkCls}">${rk ? '#' + rk : '搜'}</div>
    <div>${pic({ id: it.id, icon: it.icon || 0, quality: it.quality ?? 1 })}</div>
    <div class="gh-rk-mid">
      <div class="gh-rk-title">
        <button class="nm q${it.quality}" data-gh-jump="item:${it.id}">${esc(it.name)}</button>
        ${it.rankTag ? badge(it.rankTag, tagCol) : ''}
        <small class="muted">装等 ${it.ilvl || '—'}${it.reqLv ? ' · 需 ' + it.reqLv + ' 级' : ''}${it.bonding ? ' · ' + esc(it.bonding) : ''}</small>
      </div>
      ${brief ? `<div class="gh-rk-stats">${esc(brief)}</div>` : ''}
      ${adjustments ? `<small class="muted">评分已计入 ${esc(adjustments)}</small>` : ''}
      ${!compact && eff0 ? `<div class="gh-rk-eff" title="${esc(eff0)}">${esc(eff0)}</div>` : ''}
      <div class="gh-rk-srcs">${renderGearSourcePills(it)}</div>
      ${raidPriceHint(it.id)}
    </div>
    <div class="gh-rk-act">
      <button class="gh-eq-btn ${isEq ? 'on' : ''}" data-gh-equip="${slotKey}:${it.id}">${isEq ? '已穿戴' : '穿戴'}</button>
      ${it.score != null ? `<small class="muted">评分 ${count(it.score)}</small>` : ''}
    </div>
  </div>`;
}

function ghRenderArmorySideSlot(sl) {
  if (sl.decor) {
    return `<div class="gh-aslot decor" aria-hidden="true">
      <span class="gh-aico is-empty"></span>
      <div class="txt"><div class="sl">${esc(sl.name)}</div></div>
    </div>`;
  }
  const eq = ghCustom[sl.id];
  const it = eq?.itemId ? ghItemPool[eq.itemId] : null;
  const ench = eq?.enchantId ? ghEnchantLookup(eq.enchantId) : null;
  const qCol = it ? (GH_ARMORY_Q[it.quality] || '#8f9bb0') : '#3c342b';
  const icoHtml = it
    ? `<span class="articon gh-aico" data-tt-item="${it.id}" style="--q:${qCol}"><img loading="lazy" src="/icons/${it.icon || 0}.png" alt=""></span>`
    : `<span class="gh-aico is-empty"></span>`;
  return `<button type="button" class="gh-aslot ${sl.id === ghSlot ? 'active' : ''}" data-gh-slot="${sl.id}">
    ${icoHtml}
    <div class="txt">
      <div class="sl">${esc(sl.name)}</div>
      <div class="nm ${it ? 'q' + it.quality : 'muted'}">${it ? esc(it.name) : '未装备'}</div>
      ${ench ? `<div class="ench">${esc(ench.effect || ench.name)}</div>` : ''}
    </div>
  </button>`;
}

function ghRenderArmoryWeaponSlot(sl, main2h) {
  const eq = ghCustom[sl.id];
  const it = eq?.itemId ? ghItemPool[eq.itemId] : null;
  const ench = eq?.enchantId ? ghEnchantLookup(eq.enchantId) : null;
  const isBlocked = sl.id === 'off' && main2h && !it;
  const qCol = it ? (GH_ARMORY_Q[it.quality] || '#8f9bb0') : '#3c342b';
  const icoHtml = it
    ? `<span class="articon gh-aico" data-tt-item="${it.id}" style="--q:${qCol}"><img loading="lazy" src="/icons/${it.icon || 0}.png" alt=""></span>`
    : `<span class="gh-aico is-empty"></span>`;
  return `<button type="button" class="gh-wslot ${sl.id === ghSlot ? 'active' : ''}" data-gh-slot="${sl.id}">
    ${icoHtml}
    <div class="sl">${esc(sl.name)}</div>
    ${it ? `<div class="nm q${it.quality}">${esc(it.name)}</div>`
      : isBlocked ? `<div class="blocked">双手武器占用</div>`
        : `<div class="nm muted">未装备</div>`}
    ${ench ? `<div class="ench">${esc(ench.effect || ench.name)}</div>` : ''}
  </button>`;
}

function ghEnchantInfo(e) {
  const link = (type, id, label) => `<button type="button" class="plain" data-gh-jump="${type}:${id}"
    aria-label="${esc(e.name)} · ${label}">${label}${icon('go')}</button>`;
  const missing = ghData.hasMarket ? '材料缺价或不足' : '需同步拍卖行快照';
  let label = '制作成本', amount = e.craftCost, note = '', detail = '';
  if (e.questId) {
    label = '任务花费';
    amount = e.questCash;
    note = e.questMats?.some(m => m.bound) ? ' + 自采' : '';
    detail = link('quest', e.questId, '查看任务');
  } else if (e.vendorPrice) {
    label = '商店参考价';
    amount = e.vendorPrice;
  } else if (e.recipeSpellId || e.scrollId) {
    detail = link('spell', e.recipeSpellId || e.spellId, '查看配方');
  }
  const status = ghData.hasMarket == null ? '请重启服务更新报价' : e.recipeSpellId || e.questId ? missing : '暂无配方';
  return `<div class="gh-ench-info">
    <span>${label} ${amount != null ? `<b>${exact(amount)}${note}</b>` : status}</span>
    ${detail}
    ${e.itemId ? link('item', e.itemId, e.scrollId ? '查看卷轴' : '查看物品') : ''}
  </div>`;
}

function renderGearBody(update3d = false) {
  const body = $('ghBody');
  if (!body || !ghData || !ghMeta) return;
  ghRefreshTop();

  if (ghViewMode === 'matrix') {
    ghDispose3D();
    body.innerHTML = `<div class="gh-matrix">${ghMeta.slots.map(sl => {
      const list = ghData.slots[sl.id] || [];
      const eqId = ghCustom[sl.id]?.itemId || 0;
      const enchs = ghData.enchants?.[sl.id === 'finger1' || sl.id === 'finger2' ? 'finger' : sl.id] || [];
      return `<section class="box gh-mcard">
        <div class="gh-mcard-head">
          <h3>${esc(sl.name)} <small class="muted">Top ${list.length}</small></h3>
          ${enchs.length ? `<div><small class="up">推荐附魔：${esc(enchs[0].effect || enchs[0].name)}（${enchs[0].pct}%）</small>${ghEnchantInfo(enchs[0])}</div>` : ''}
        </div>
        ${list.length ? `<div class="gh-mgrid">${list.map(it => renderRankCard(it, sl.id, it.id === eqId, true)).join('')}</div>`
          : `<p class="muted">该专精在此阶段此部位暂无可用装备（如低等级阶段圣物尚未开放或双手武器占位）。</p>`}
      </section>`;
    }).join('')}</div>`;
    return;
  }

  // Mount persistent Armory 3D Stage once so WebGL canvas NEVER flickers when changing slots/items!
  let need3dSync = update3d;
  if (!$('ghArmoryStage')) {
    const races = gh3dMeta?.races || [{ id: 'human_m', name: '人类男' }];
    body.innerHTML = `
      <section id="ghArmoryStage" class="gh-armory">
        <div class="gh-armory-grid">
          <div id="ghColLeft" class="gh-col left"></div>
          <div class="gh-center">
            <div class="gh-3d-bar">
              <button type="button" id="ghSpinBtn" class="gh-spin-btn" data-gh-spin="1">旋转 3D 模型</button>
              <select id="ghRaceSel" class="gh-race-sel" aria-label="选择角色种族与性别">
                ${races.map(r => `<option value="${esc(r.id)}" ${r.id === ghRace ? 'selected' : ''}>${esc(r.name)}</option>`).join('')}
              </select>
              <button type="button" class="gh-3d-reset" data-gh-reset3d="1" title="重置视角">重置</button>
            </div>
            <div class="gh-3d-stage">
              <canvas id="gh3dCanvas"></canvas>
              <div id="gh3dLoading" class="gh-3d-loading" hidden>正在从本地客户端载入 3D 角色模型…</div>
              <div class="gh-3d-hint">左键拖拽自由旋转 · 滚轮缩放 · 点击两侧部位切换 Top 10 配装</div>
            </div>
            <div id="ghWeaponsRow" class="gh-weapons"></div>
          </div>
          <div id="ghColRight" class="gh-col right"></div>
        </div>
      </section>
      <div id="ghLower" class="gh-lower"></div>
    `;
    const rsel = $('ghRaceSel');
    if (rsel) {
      rsel.onchange = () => {
        ghRace = rsel.value;
        ghRaceManual = true;
        ghSync3DScene();
      };
    }
    need3dSync = true;
  } else {
    const rsel = $('ghRaceSel');
    if (rsel && rsel.value !== ghRace) rsel.value = ghRace;
  }

  const mainIt = ghCustom.main?.itemId ? ghItemPool[ghCustom.main.itemId] : null;
  const main2h = mainIt?.invType === 17;

  // Update the 3 Armory slot regions in place
  $('ghColLeft').innerHTML = GH_LEFT_SLOTS.map(ghRenderArmorySideSlot).join('');
  $('ghColRight').innerHTML = GH_RIGHT_SLOTS.map(ghRenderArmorySideSlot).join('');
  $('ghWeaponsRow').innerHTML = GH_WEAPON_SLOTS.map(sl => ghRenderArmoryWeaponSlot(sl, main2h)).join('');

  if (need3dSync) ghSync3DScene();

  // Lower 2-column workspace: Left Stats Summary, Right Enchants + Top 10
  const sum = ghComputeSummary();
  const slObj = ghMeta.slots.find(s => s.id === ghSlot) || ghMeta.slots[0];
  const rankList = ghData.slots[ghSlot] || [];
  const eqCur = ghCustom[ghSlot] || {};
  const enchPoolKey = ghSlot === 'finger1' || ghSlot === 'finger2' ? 'finger' : ghSlot;
  const enchs = ghData.enchants?.[enchPoolKey] || [];
  const activeEnch = eqCur.enchantId ? enchs.find(e => e.enchantId === eqCur.enchantId) : null;

  const summaryPane = `<section class="box gh-pane">
    <div class="gh-pane-head">
      <h2>${esc(ghData.className)} · ${esc(ghData.specName)}${ghCustomName ? ` · ${esc(ghCustomName)}` : ''}</h2>
      <small class="muted">${sum.equippedCnt} / 17 部位</small>
    </div>
    <div class="gh-sum-kpis">
      <div class="gh-sum-kpi"><small>平均装等</small><strong>${sum.avgIlvl}</strong></div>
      <div class="gh-sum-kpi"><small>总护甲</small><strong>${count(sum.totalArmor)}</strong></div>
      <div class="gh-sum-kpi"><small>${sum.mainRange ? '主手秒伤' : 'AH 在售估值'}</small><strong>${sum.mainRange ? sum.mainDps.toFixed(1) + ' DPS' : (sum.ahTotal ? exact(sum.ahTotal) : '—')}</strong></div>
    </div>
    ${sum.sortedStats.length ? `<div class="gh-stat-chips">${sum.sortedStats.map(s => `<span class="db-chip ${[1,3,4,5,6,7,51,52,53,54,55,56].includes(s.id) ? 'primary' : 'stat'}">+${count(s.val)} ${esc(s.name)}</span>`).join('')}</div>` : '<p class="muted">装备物品后将自动汇总全套属性</p>'}
    ${sum.sets.map(st => `<div class="gh-set-box">
      <div class="st-title"><button class="plain q4" data-gh-jump="set:${st.id}">${esc(st.name)}</button>（已穿 ${st.count} / ${st.itemIds?.length || '?'} 件）</div>
      ${(st.bonuses || []).map(([n, txt]) => `<div class="st-line ${st.count >= n ? 'on' : ''}">(${n}) 套装：${esc(txt)}</div>`).join('')}
    </div>`).join('')}
    ${sum.ahTotal > 0 ? `<div style="margin-top:10px;font-size:12px" class="muted">当前装备中有 <b>${sum.ahCount}</b> 件拍卖行现货，直购总价约 <b class="up">${exact(sum.ahTotal)}</b></div>` : ''}
  </section>`;

  const enchHtml = enchs.length ? `<div class="gh-ench-bar">
    <div class="gh-ench-head"><span>WCL 60级推荐附魔（点击属性应用）</span>${eqCur.enchantId ? `<button class="plain" data-gh-ench="0" style="font-size:11.5px">清除附魔</button>` : ''}</div>
    <div class="gh-ench-list">${enchs.map(e => `
      <div class="gh-ench-option">
        <button type="button" class="gh-ench-btn ${eqCur.enchantId === e.enchantId ? 'active' : ''}" data-gh-ench="${e.enchantId}" aria-pressed="${eqCur.enchantId === e.enchantId}">
          <b>${esc(e.effect || e.name)}</b> <small>${esc(e.name)} · ${e.pct}%</small>
        </button>
        ${ghEnchantInfo(e)}
      </div>`).join('')}</div>
    ${activeEnch?.guide?.length ? `<details style="margin-top:8px"><summary style="font-size:12px;color:var(--gold);cursor:pointer">查看「${esc(activeEnch.name)}」详细获取攻略（${activeEnch.guide.length} 步）</summary>
      <div style="margin-top:6px;font-size:12px;color:#dfd4c1;line-height:1.6">${activeEnch.guide.map((g, i) => `<div>${i + 1}. ${esc(g)}</div>`).join('')}</div></details>` : ''}
  </div>` : '';

  const customSearchHtml = ghSearchOpen ? `<div class="gh-custom-search">
    <label class="search">${icon('search')}<input id="ghSlotSearch" type="search" value="${esc(ghSearchQ)}" placeholder="在全库搜索 ${esc(slObj.name)} 装备名或 ID，自由替换进自定义配装…"></label>
    <button id="ghSlotSearchGo" class="gold">搜索</button>
    <button data-gh-toggle-search="0">返回 Top 10</button>
  </div>` : '';

  const listItems = ghSearchOpen ? ghSearchResults : rankList;
  const listHtml = listItems.length
    ? `<div class="gh-rank-list">${listItems.map(it => renderRankCard(it, ghSlot, it.id === eqCur.itemId, false)).join('')}</div>`
    : empty(ghSearchOpen ? '请输入装备名或 ID 搜索全库可替换装备' : '当前职业/专精在此阶段该部位暂无推荐装备');

  const top10Pane = `<section class="box gh-pane">
    <div class="gh-pane-head">
      <h2>${esc(slObj.name)} · ${ghSearchOpen ? '全库自由替换' : `推荐前 ${rankList.length} 名 & 获取方式`}</h2>
      <div class="flex" style="gap:8px">
        ${eqCur.itemId ? `<button class="plain" data-gh-unequip="${ghSlot}" style="font-size:12px">卸下该部位</button>` : ''}
        <button class="${ghSearchOpen ? 'gold' : ''}" data-gh-toggle-search="${ghSearchOpen ? '0' : '1'}">${ghSearchOpen ? '返回 Top 10' : '搜全库任意装备替换'}</button>
      </div>
    </div>
    ${enchHtml}
    ${customSearchHtml}
    ${listHtml}
  </section>`;

  $('ghLower').innerHTML = summaryPane + top10Pane;

  if (ghSearchOpen) {
    const inp = $('ghSlotSearch');
    const doSearch = async () => {
      ghSearchQ = inp?.value.trim() || '';
      try {
        const r = await api('gear/search', ghApiArgs({ cls: ghCls, slot: ghSlot, q: ghSearchQ }));
        ghSearchResults = r.items || [];
        for (const it of ghSearchResults) ghItemPool[it.id] = it;
        renderGearBody(false);
        const inp2 = $('ghSlotSearch');
        if (inp2) { inp2.focus(); inp2.setSelectionRange(inp2.value.length, inp2.value.length); }
      } catch (e) { toast('搜索失败：' + e.message); }
    };
    if (inp) inp.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); doSearch(); } };
    if ($('ghSlotSearchGo')) $('ghSlotSearchGo').onclick = doSearch;
  }
}

function ghOpenExportDialog() {
  const defaultNm = ghCustomName || ghDefaultPlanName();
  const gigp = ghEncodeGigp1(ghCls, ghSpec, ghCustom, defaultNm);
  const jsonStr = JSON.stringify(ghExportJsonObj(), null, 2);
  $('popup').innerHTML = `<div class="pophead"><h3>导出自定义配装</h3><button class="iconbutton" data-action="close">${icon('close')}</button></div>
    <div style="display:flex;flex-direction:column;gap:12px">
      <label style="font-size:12.5px;color:var(--muted)">配装方案名称（写入配装码）
        <input id="ghExpName" type="text" value="${esc(defaultNm)}" maxlength="24" style="width:100%;margin-top:4px">
      </label>
      <div>
        <div class="split" style="margin-bottom:5px"><b style="color:var(--gold);font-size:13px">原生游戏配装码（GIGP1 · 可直接导入游戏内 GearInsight 插件）</b>
          <button class="gold" id="ghCopyGigp">${icon('copy')} 复制配装码</button></div>
        <textarea id="ghExpGigp" class="gh-io-area" readonly style="min-height:74px">${esc(gigp)}</textarea>
      </div>
      <div>
        <div class="split" style="margin-bottom:5px"><b style="font-size:13px">完整 JSON 配置（支持存档备份与分享）</b>
          <div class="flex" style="gap:6px"><button id="ghCopyJson">${icon('copy')} 复制 JSON</button><button id="ghDlJson">${icon('download')} 下载 .json</button></div></div>
        <textarea id="ghExpJson" class="gh-io-area" readonly style="min-height:130px">${esc(jsonStr)}</textarea>
      </div>
    </div>`;
  $('modal').showModal();
  const nmInp = $('ghExpName');
  const refreshCodes = () => {
    ghCustomName = ghCleanName(nmInp.value);
    $('ghExpGigp').value = ghEncodeGigp1(ghCls, ghSpec, ghCustom, ghCustomName);
    $('ghExpJson').value = JSON.stringify(ghExportJsonObj(), null, 2);
  };
  nmInp.oninput = refreshCodes;
  $('ghCopyGigp').onclick = () => copyText($('ghExpGigp').value, '已复制 GIGP1 配装码（可直接粘贴进游戏内插件）', 'GIGP1 配装码');
  $('ghCopyJson').onclick = () => copyText($('ghExpJson').value, '已复制 JSON 配装配置', 'JSON 配装');
  $('ghDlJson').onclick = () => {
    const blob = new Blob([$('ghExpJson').value], { type: 'application/json;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${ghCustomName || ghCls + '_' + ghSpec}_gear.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
}

function ghOpenImportDialog() {
  $('popup').innerHTML = `<div class="pophead"><h3>导入自定义配装</h3><button class="iconbutton" data-action="close">${icon('close')}</button></div>
    <div style="display:flex;flex-direction:column;gap:12px">
      <p class="muted" style="font-size:12.5px;line-height:1.6">支持直接粘贴：<b>① 游戏内 GearInsight 配装码（GIGP1. 开头）</b>、<b>② GearInsight 分享链接（?d=...&s=...）</b>、或 <b>③ Goldvein 导出的 JSON 配装文本</b>。</p>
      <textarea id="ghImpText" class="gh-io-area" placeholder="粘贴 GIGP1.WARRIOR.Arms... 或 JSON 文本"></textarea>
      <div class="split">
        <label style="font-size:12px;color:var(--gold);cursor:pointer">或从本地选择 .json 文件：<input id="ghImpFile" type="file" accept=".json,application/json,text/plain" style="margin-left:6px;width:auto"></label>
        <div class="flex" style="gap:8px"><button data-action="close">取消</button><button class="gold" id="ghImpApply">解析并应用配装</button></div>
      </div>
    </div>`;
  $('modal').showModal();
  $('ghImpFile').onchange = async e => {
    const f = e.target.files?.[0];
    if (!f) return;
    $('ghImpText').value = await f.text();
  };
  $('ghImpApply').onclick = async () => {
    const raw = $('ghImpText').value.trim();
    if (!raw) { toast('请先粘贴配装码或 JSON'); return; }
    try {
      await ghApplyImportedText(raw);
      $('modal').close();
    } catch (e) {
      toast('导入失败：' + e.message);
    }
  };
}

async function ghApplyImportedText(raw) {
  let cls = ghCls, spec = ghSpec, stage = ghStage, name = '导入配装', slots = {};
  if (raw.startsWith('{')) {
    const obj = JSON.parse(raw);
    if (obj.gigp1 && !obj.slots) {
      return ghApplyImportedText(obj.gigp1);
    }
    cls = String(obj.cls || ghCls).toUpperCase();
    spec = obj.spec || '';
    stage = obj.stage || ghStage;
    name = ghCleanName(obj.name || '导入配装');
    for (const [sk, v] of Object.entries(obj.slots || {})) {
      const iid = typeof v === 'object' ? Number(v.itemId || v.id || 0) : Number(v || 0);
      const eid = typeof v === 'object' ? Number(v.enchantId || 0) : 0;
      if (iid > 0 && GH_GIGP_SLOTS.includes(sk)) slots[sk] = { itemId: iid, enchantId: eid };
    }
    const iids = Object.values(slots).map(v => v.itemId);
    if (iids.length) {
      const res = await api('gear/resolve', ghApiArgs({ ids: iids.join(',') }));
      Object.assign(ghItemPool, res.items || {});
      Object.assign(ghSetPool, res.sets || {});
    }
  } else {
    const dec = await api('gear/decode', ghApiArgs({ code: raw }));
    cls = dec.cls || ghCls;
    spec = dec.spec || '';
    name = dec.name || '导入配装';
    slots = dec.slots || {};
    Object.assign(ghItemPool, dec.items || {});
    Object.assign(ghSetPool, dec.sets || {});
  }
  const slotCnt = Object.keys(slots).length;
  if (!slotCnt) throw new Error('未解析出任何有效装备部位');
  if (cls !== ghCls) ghRaceManual = false;
  ghCls = cls;
  if (spec) ghSpec = spec;
  ghStage = stage;
  ghCustom = slots;
  ghCustomName = name;
  ghActiveSavedId = '';
  syncHash('replace');
  await renderGearHall(true);
  toast(`已成功导入「${name}」（共 ${slotCnt} 件装备）`);
}

function ghSaveCurrentPlan() {
  const def = ghCustomName || ghDefaultPlanName();
  dialog('保存自定义配装方案', `
    <p>保存到本机 SQLite 偏好设置，跨设备访问自动同步。</p>
    <form id="gh-save-form"><div class="formgrid">
      <label class="wide">方案名称（最多 24 字）<input required maxlength="24" name="name" value="${esc(def)}"></label>
    </div><div class="actions"><button class="gold">保存配装</button></div></form>
  `);
  $('gh-save-form').onsubmit = ev => {
    ev.preventDefault();
    const nm = String(new FormData(ev.target).get('name') || '').trim();
    const clean = ghCleanName(nm) || def;
    const list = ghSavedPlans().filter(x => x.name !== clean);
    const id = 'gp_' + Date.now().toString(36);
    const rec = {
      id,
      name: clean,
      cls: ghCls,
      clsZh: ghData?.className || ghCls,
      spec: ghSpec,
      stage: ghStage,
      gigp1: ghEncodeGigp1(ghCls, ghSpec, ghCustom, clean),
      slots: JSON.parse(JSON.stringify(ghCustom)),
      at: Date.now(),
    };
    list.unshift(rec);
    ghSavePlansList(list);
    ghCustomName = clean;
    ghActiveSavedId = id;
    $('modal').close();
    ghRefreshTop();
    renderGearBody(false);
    toast(`已保存配装「${clean}」`);
  };
}

async function ghLoadSavedPlan(id) {
  const rec = ghSavedPlans().find(p => p.id === id);
  if (!rec) return;
  const iids = Object.values(rec.slots || {}).map(v => v.itemId).filter(Boolean);
  if (iids.length) {
    try {
      const res = await api('gear/resolve', ghApiArgs({ ids: iids.join(',') }));
      Object.assign(ghItemPool, res.items || {});
      Object.assign(ghSetPool, res.sets || {});
    } catch {}
  }
  if (rec.cls && rec.cls !== ghCls) ghRaceManual = false;
  ghCls = rec.cls || ghCls;
  ghSpec = rec.spec || ghSpec;
  ghStage = rec.stage || ghStage;
  ghSavePref();
  ghCustom = JSON.parse(JSON.stringify(rec.slots || {}));
  ghCustomName = rec.name || '';
  ghActiveSavedId = rec.id;
  syncHash('push');
  await renderGearHall(true);
  toast(`已载入已保存配装「${rec.name}」`);
}

// Delegated interactions inside #gear
document.addEventListener('click', async e => {
  const el = e.target.closest('#gear [data-gh-cls], #gear [data-gh-spec], #gear [data-gh-stage], #gear [data-gh-slot], #gear [data-gh-mode], #gear [data-gh-equip], #gear [data-gh-unequip], #gear [data-gh-ench], #gear [data-gh-act], #gear [data-gh-jump], #gear [data-gh-toggle-search], #gear [data-gh-load-saved], #gear [data-gh-del-saved], #gear [data-gh-to-talents], #gear [data-gh-spin], #gear [data-gh-reset3d]');
  if (!el || el.disabled) return;
  const d = el.dataset;
  if (d.ghSpin) {
    if (gh3dViewer) {
      const on = gh3dViewer.toggleSpin();
      el.classList.toggle('on', on);
      el.textContent = on ? '停止旋转 3D 模型' : '旋转 3D 模型';
    }
    return;
  }
  if (d.ghReset3d) {
    if (gh3dViewer) gh3dViewer.resetView();
    return;
  }
  if (d.ghCls) {
    ghCls = d.ghCls;
    ghRaceManual = false;
    const cObj = ghMeta?.classes?.find(c => c.id === ghCls);
    ghSpec = cObj?.specs?.[0]?.id || '';
    ghSearchOpen = false;
    ghSavePref();
    syncHash('push');
    renderGearHall(false);
    return;
  }
  if (d.ghSpec) {
    ghSpec = d.ghSpec;
    ghSearchOpen = false;
    ghSavePref();
    syncHash('push');
    renderGearHall(false);
    return;
  }
  if (d.ghStage) {
    ghStage = d.ghStage;
    ghSearchOpen = false;
    ghSavePref();
    syncHash('push');
    renderGearHall(false);
    return;
  }
  if (d.ghMode) {
    ghViewMode = d.ghMode;
    ghSavePref();
    ghRefreshTop();
    renderGearBody(true);
    syncHash('push');
    return;
  }
  if (d.ghSlot) {
    ghSlot = d.ghSlot;
    ghSearchOpen = false;
    renderGearBody(false);
    return;
  }
  if (d.ghEquip) {
    const [sk, idStr] = d.ghEquip.split(':');
    const iid = Number(idStr);
    const it = ghItemPool[iid];
    ghCustom[sk] = { itemId: iid, enchantId: ghCustom[sk]?.enchantId || 0 };
    if (sk === 'main' && it?.invType === 17) delete ghCustom.off;
    ghActiveSavedId = '';
    renderGearBody(true);
    return;
  }
  if (d.ghUnequip) {
    delete ghCustom[d.ghUnequip];
    ghActiveSavedId = '';
    renderGearBody(true);
    return;
  }
  if (d.ghEnch !== undefined) {
    const eid = Number(d.ghEnch);
    if (!ghCustom[ghSlot]) { toast('请先为该部位穿戴一件装备'); return; }
    ghCustom[ghSlot].enchantId = ghCustom[ghSlot].enchantId === eid ? 0 : eid;
    renderGearBody(false);
    return;
  }
  if (d.ghToggleSearch !== undefined) {
    ghSearchOpen = d.ghToggleSearch === '1';
    if (ghSearchOpen) {
      try {
        const r = await api('gear/search', ghApiArgs({ cls: ghCls, slot: ghSlot, q: ghSearchQ }));
        ghSearchResults = r.items || [];
        for (const it of ghSearchResults) ghItemPool[it.id] = it;
      } catch {}
    }
    renderGearBody(false);
    return;
  }
  if (d.ghJump) {
    const idx = d.ghJump.indexOf(':');
    if (typeof openDbEntity === 'function') openDbEntity(d.ghJump.slice(0, idx), d.ghJump.slice(idx + 1));
    return;
  }
  if (d.ghToTalents) {
    if (typeof openTalentHall === 'function') openTalentHall(ghCls, ghSpec);
    return;
  }
  if (d.ghAct === 'pvpSets') {
    location.hash = 'db?' + new URLSearchParams({tab:'sets', setCat:'pvp', classTag:ghCls});
    return;
  }
  if (d.ghAct === 'supplies') {
    location.hash = 'db?' + new URLSearchParams({tab:'supplies', dclass:ghCls, dspec:ghSpec});
    return;
  }
  if (d.ghAct === 'dungeons') {
    location.hash = 'db?' + new URLSearchParams({tab:'dungeons', dclass:ghCls, dspec:ghSpec, dtop:ghStage});
    return;
  }
  if (d.ghLoadSaved) {
    ghLoadSavedPlan(d.ghLoadSaved);
    return;
  }
  if (d.ghDelSaved) {
    e.stopPropagation();
    const list = ghSavedPlans().filter(p => p.id !== d.ghDelSaved);
    ghSavePlansList(list);
    if (ghActiveSavedId === d.ghDelSaved) ghActiveSavedId = '';
    ghRefreshTop();
    renderGearBody(false);
    toast('已删除该配装方案');
    return;
  }
  if (d.ghAct === 'fillBis') {
    ghCustom = {};
    for (const [sk, v] of Object.entries(ghData?.defaultLoadout || {})) {
      ghCustom[sk] = { itemId: v.itemId, enchantId: v.enchantId || 0 };
    }
    ghCustomName = '';
    ghActiveSavedId = '';
    renderGearBody(true);
    toast(`已填充 ${Object.keys(ghCustom).length} 个部位的推荐装备`);
    return;
  }
  if (d.ghAct === 'clear') {
    ghCustom = {};
    ghCustomName = '';
    ghActiveSavedId = '';
    renderGearBody(true);
    return;
  }
  if (d.ghAct === 'save') {
    ghSaveCurrentPlan();
    return;
  }
  if (d.ghAct === 'export') {
    ghOpenExportDialog();
    return;
  }
  if (d.ghAct === 'import') {
    ghOpenImportDialog();
    return;
  }
});
