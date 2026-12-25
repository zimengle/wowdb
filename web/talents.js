'use strict';

let thMeta = null;
let thCls = 'WARRIOR';
let thSpec = '';            // '' = all specs of class, or specific spec id
let thCat = 'all';          // 'all' | 'pve' | 'wcl' | 'leveling' | 'pvp' | 'boss'
let thRaidId = '';          // active raid id when thCat === 'boss'
let thData = null;          // current /api/talents/class response
let thAlloc = [[], [], []]; // 3 arrays of integer ranks aligned with thData.trees
let thActivePlanId = '';
let thActiveBossKey = '';
let thActiveSavedId = '';
let thCustomName = '';
let thPendingCode = '';     // optional ?code=GIF2... from hash
let thTok = 0;

const TH_MAX_PTS = 51;
const TH_ROLE_ZH = { dps: '输出', tank: '坦克', heal: '治疗' };
const TH_CATS = [
  ['all', '全部推荐'],
  ['pve', 'PvE 团本'],
  ['wcl', 'WCL 实战热门'],
  ['leveling', '升级路线'],
  ['pvp', 'PvP'],
  ['boss', '团本 Boss 特化'],
];

function thSavedPlans() {
  const arr = stored('talentPlans', []);
  return Array.isArray(arr) ? arr : [];
}

function thSavePlansList(list) {
  save('talentPlans', list.slice(0, 200));
}

function thBlankAlloc(trees) {
  return (trees || []).map(tr => new Array((tr.nodes || []).length).fill(0));
}

function thTreeSpent(ti) {
  return (thAlloc[ti] || []).reduce((s, v) => s + (v || 0), 0);
}

function thTotalSpent() {
  return thTreeSpent(0) + thTreeSpent(1) + thTreeSpent(2);
}

function thEncodeGif2(clsGi, alloc) {
  const segs = [0, 1, 2].map(ti => (alloc[ti] || []).map(v => String(Math.max(0, Math.min(9, v || 0)))).join(''));
  return `GIF2.${clsGi || thData?.gi || 'Warrior'}.${segs.join('-')}`;
}

function thDecodeGif2Client(raw) {
  const s = String(raw || '').trim();
  if (!s) throw Error('请输入 GIF2 天赋码或 JSON');
  // Bare shorthand: 303032...-0505...-1000...
  if (/^[0-9]+-[0-9]+-[0-9]+$/.test(s)) {
    const segs = s.split('-');
    return { cls: thCls, ranks: segs.map(seg => [...seg].map(ch => Number(ch))) };
  }
  const m = s.match(/^GIF2\.([A-Za-z]+)\.([0-9]+-[0-9]+-[0-9]+)$/);
  if (m) {
    const gi = m[1].toLowerCase();
    const clsDef = (thMeta?.classes || []).find(c => c.gi.toLowerCase() === gi || c.id.toLowerCase() === gi);
    if (!clsDef) throw Error(`未知职业标识：${m[1]}`);
    const segs = m[2].split('-');
    return { cls: clsDef.id, ranks: segs.map(seg => [...seg].map(ch => Number(ch))) };
  }
  throw Error('无法识别的天赋代码（支持 GIF2.<职业>.<三系数字>、纯数字三段码或 JSON）');
}

function thApplyRanks(ranks3) {
  const trees = thData?.trees || [];
  thAlloc = [0, 1, 2].map(ti => {
    const nodes = trees[ti]?.nodes || [];
    const src = ranks3?.[ti] || [];
    return nodes.map((nd, ni) => Math.max(0, Math.min(nd.max || 1, Number(src[ni] || 0))));
  });
}

function thCanAdd(ti, ni) {
  if (!thData?.trees?.[ti]) return { ok: false, reason: '' };
  const nodes = thData.trees[ti].nodes;
  const nd = nodes[ni];
  if (!nd) return { ok: false, reason: '' };
  const cur = thAlloc[ti][ni] || 0;
  if (cur >= nd.max) return { ok: false, reason: '' };
  if (thTotalSpent() >= TH_MAX_PTS) return { ok: false, reason: `已达到 60 级上限（${TH_MAX_PTS} 点）` };
  const needTier = (nd.row - 1) * 5;
  if (thTreeSpent(ti) < needTier) return { ok: false, reason: `需要在【${thData.trees[ti].name}】系投入至少 ${needTier} 点` };
  if (nd.req >= 0) {
    const pnd = nodes[nd.req];
    if (pnd && (thAlloc[ti][nd.req] || 0) < pnd.max) {
      return { ok: false, reason: `需要先点满前置天赋【${pnd.name}】(${pnd.max}/${pnd.max})` };
    }
  }
  return { ok: true, reason: '' };
}

function thCanRemove(ti, ni) {
  if (!thData?.trees?.[ti]) return false;
  const nodes = thData.trees[ti].nodes;
  const nd = nodes[ni];
  if (!nd || (thAlloc[ti][ni] || 0) <= 0) return false;
  // Dependent child node check
  for (const ch of nodes) {
    if (ch.req === ni && (thAlloc[ti][ch.idx] || 0) > 0) return false;
  }
  // Simulate decrement and verify every higher-row invested node still meets its (row-1)*5 requirement
  const sim = thAlloc[ti].slice();
  sim[ni] -= 1;
  const rowSums = [0, 0, 0, 0, 0, 0, 0, 0];
  let maxActiveRow = 0;
  for (let i = 0; i < nodes.length; i++) {
    const r = nodes[i].row;
    rowSums[r] += sim[i];
    if (sim[i] > 0 && r > maxActiveRow) maxActiveRow = r;
  }
  let pref = 0;
  for (let r = 1; r <= maxActiveRow; r++) {
    if (rowSums[r] > 0 && pref < (r - 1) * 5) return false;
    pref += rowSums[r];
  }
  return true;
}

function thModifyNode(ti, ni, delta, shift = false) {
  let changed = false;
  if (delta > 0) {
    const limit = shift ? (thData.trees[ti].nodes[ni]?.max || 5) : 1;
    for (let k = 0; k < limit; k++) {
      if (!thCanAdd(ti, ni).ok) break;
      thAlloc[ti][ni] += 1;
      changed = true;
    }
  } else if (delta < 0) {
    const limit = shift ? (thAlloc[ti][ni] || 1) : 1;
    for (let k = 0; k < limit; k++) {
      if (!thCanRemove(ti, ni)) break;
      thAlloc[ti][ni] -= 1;
      changed = true;
    }
  }
  if (changed) {
    thActivePlanId = '';
    thActiveBossKey = '';
    thActiveSavedId = '';
    renderTalentBody();
    syncHash('replace');
  }
}

function openTalentHall(cls, spec, code = '', push = true) {
  if (window.hideWowTooltip) hideWowTooltip();
  thHideTip();
  if (cls) thCls = cls.toUpperCase();
  if (spec !== undefined) thSpec = spec;
  if (code) thPendingCode = code;
  if (page !== 'talents') {
    page = 'talents';
    if (typeof syncNavActive === 'function') syncNavActive('talents');
    $('title').textContent = pages.talents;
    ['highlights', 'board', 'ledger', 'review', 'trend', 'leveling', 'db', 'gear', 'keybinds', 'char'].forEach(id => {
      if ($(id)) $(id).hidden = true;
    });
    if (typeof ghDispose3D === 'function') ghDispose3D();
    if (typeof chDispose3D === 'function') chDispose3D();
    if ($('talents')) $('talents').hidden = false;
  }
  if (push) syncHash('push');
  renderTalentHall();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function renderTalentHall() {
  const host = $('talents');
  if (!host) return;
  const tok = ++thTok;
  if (!thMeta) {
    host.innerHTML = `<div class="box">${empty('正在加载全职业天赋树与推荐配点…')}</div>`;
    try {
      thMeta = await api('talents/meta');
    } catch (e) {
      if (tok === thTok) host.innerHTML = `<div class="box">${empty(esc(e.message))}</div>`;
      return;
    }
    if (tok !== thTok) return;
  }
  if (!thMeta.classes.some(c => c.id === thCls)) thCls = 'WARRIOR';
  const cdef = thMeta.classes.find(c => c.id === thCls);
  if (thSpec && !cdef.specs.some(s => s.id === thSpec)) thSpec = '';
  if (!thRaidId && thMeta.raids?.length) thRaidId = thMeta.raids[0].id;

  if (!thData || thData.cls !== thCls) {
    host.innerHTML = `<div class="box">${empty(`正在加载 ${esc(cdef.name)} 天赋树与 WCL 配点…`)}</div>`;
    try {
      thData = await api('talents/class', { cls: thCls });
    } catch (e) {
      if (tok === thTok) host.innerHTML = `<div class="box">${empty(esc(e.message))}</div>`;
      return;
    }
    if (tok !== thTok) return;
    thAlloc = thBlankAlloc(thData.trees);
    thActivePlanId = '';
    thActiveBossKey = '';
    thActiveSavedId = '';
    thCustomName = '';
  }

  // Apply pending GIF2 code from URL or import
  if (thPendingCode) {
    const raw = thPendingCode;
    thPendingCode = '';
    try {
      const dec = thDecodeGif2Client(raw);
      if (dec.cls === thCls) {
        thApplyRanks(dec.ranks);
        thActivePlanId = '';
        thActiveBossKey = '';
      }
    } catch {}
  } else if (thTotalSpent() === 0 && thData.plans?.length) {
    // Auto-select the first recommended build for current spec/class so users immediately see a rich build
    const match = (thSpec ? thData.plans.find(p => p.spec === thSpec && (p.category === 'pve' || p.category === 'wcl')) : null)
      || (thSpec ? thData.plans.find(p => p.spec === thSpec) : null)
      || thData.plans.find(p => p.category === 'pve')
      || thData.plans[0];
    if (match) {
      try {
        thApplyRanks(thDecodeGif2Client(match.gif2).ranks);
        thActivePlanId = match.id;
      } catch {}
    }
  }
  renderTalentBody();
}

function thVisiblePlans() {
  const all = thData?.plans || [];
  return all.filter(p => {
    if (thSpec && p.spec !== thSpec) return false;
    if (thCat !== 'all' && thCat !== 'boss' && p.category !== thCat) return false;
    return true;
  });
}

function thCatBadge(p) {
  if (p.category === 'wcl') return badge(`WCL 实战 ${p.pct}%`, '#52d9af');
  if (p.category === 'leveling') return badge('升级路线', '#6ad4e8');
  if (p.category === 'pvp') return badge('PvP', '#f18c84');
  return badge(p.source || 'PvE 攻略', '#edbb70');
}

function thRenderLevelingSeq(plan) {
  if (!plan?.seq?.length || !thData?.trees) return '';
  // Track cumulative rank of each node along the leveling sequence
  const seen = {};
  const steps = plan.seq.map(([ti, ni], idx) => {
    const tr = thData.trees[ti];
    const nd = tr?.nodes?.[ni];
    if (!nd) return '';
    const key = `${ti}:${ni}`;
    seen[key] = (seen[key] || 0) + 1;
    const lv = 10 + idx;
    return `<div class="th-seq-step" title="Lv ${lv}：${esc(tr.name)} · ${esc(nd.name)} (${seen[key]}/${nd.max})">
      <span class="th-seq-lv">Lv${lv}</span>
      <span class="th-seq-ico"><img loading="lazy" src="/icons/${nd.icon || 0}.png" alt=""></span>
      <span class="th-seq-nm">${esc(nd.name)} <small>(${seen[key]}/${nd.max})</small></span>
    </div>`;
  }).filter(Boolean).join('');
  return `<details class="th-seq-details"><summary>展开 10→${9 + plan.seq.length} 级逐级加点路线（共 ${plan.seq.length} 步）</summary>
    <div class="th-seq-grid">${steps}</div></details>`;
}

function thRenderRecsPanel() {
  if (thCat === 'boss') {
    const raids = thData.raids || thMeta?.raids || [];
    const activeRaid = raids.find(r => r.id === thRaidId) || raids[0];
    if (activeRaid) thRaidId = activeRaid.id;
    const bossSpec = thSpec || thData.specs[0]?.id || '';
    const specObj = thData.specs.find(s => s.id === bossSpec);
    const byBoss = (thData.bossBuilds || {})[bossSpec] || {};
    const raidTabs = raids.map(r => `<button class="th-cat-btn ${r.id === thRaidId ? 'active' : ''}" data-th-raid="${esc(r.id)}">${esc(r.name)} (${r.bosses.length})</button>`).join('');

    const cards = (activeRaid?.bosses || []).map(b => {
      const entries = byBoss[String(b.id)] || [];
      if (!entries.length) {
        return `<div class="th-boss-card"><div class="th-boss-head"><b>${esc(b.name)}</b><small>暂无记录</small></div><div class="muted" style="font-size:12px">该专精在此首领暂无 WCL 统计</div></div>`;
      }
      const tot = entries[0].total || 0;
      const opts = entries.map((ent, idx) => {
        const bkey = `${bossSpec}:${b.id}:${idx}`;
        const split = (ent.pts || [0, 0, 0]).join(' / ');
        return `<button class="th-boss-opt ${thActiveBossKey === bkey ? 'active' : ''}" data-th-boss-load="${esc(bkey)}" data-th-gif2="${esc(ent.gif2)}">
          <span style="display:flex;align-items:center;gap:6px"><span class="th-split">${split}</span><span>占比 <b>${ent.pct}%</b>（${ent.count}人）</span></span>
          <small class="amber">最高 ${esc(ent.bestRank || '—')}</small>
        </button>`;
      }).join('');
      return `<div class="th-boss-card">
        <div class="th-boss-head"><b>${esc(b.name)}</b><small>${tot} 份 WCL 样本</small></div>
        ${opts}
      </div>`;
    }).join('');

    return `<div class="box th-recs">
      <div class="th-recs-head">
        <h2>团本首领 WCL 特化加点 · ${esc(thData.name)}（${esc(specObj?.name || '')}）</h2>
        <span class="muted" style="font-size:12px">点击任一首领方案一键载入下方天赋树</span>
      </div>
      <div class="th-raid-tabs">${raidTabs}</div>
      <div class="th-boss-grid">${cards || empty('暂无团本首领数据')}</div>
    </div>`;
  }

  const plans = thVisiblePlans();
  const activePlan = (thData.plans || []).find(p => p.id === thActivePlanId);
  const specMap = Object.fromEntries((thData.specs || []).map(s => [s.id, s.name]));
  const cards = plans.map(p => {
    const split = (p.pts || [0, 0, 0]).join(' / ');
    return `<button class="th-plan-card ${p.id === thActivePlanId ? 'active' : ''}" data-th-plan="${esc(p.id)}">
      <div class="th-plan-top">
        ${thCatBadge(p)}
        <span class="th-split">${split}</span>
      </div>
      <div class="th-plan-name">${esc(p.name)}</div>
      <div class="th-plan-meta">
        <span>${esc(specMap[p.spec] || p.spec)}</span>
        ${p.seq?.length ? '<span>· 含 10→60 升级顺序</span>' : ''}
        ${p.sampleCount > 0 ? `<span>· ${p.sampleCount} 人实测</span>` : ''}
      </div>
    </button>`;
  }).join('');

  const noteHtml = activePlan ? `<div class="th-note-box">
    <div class="th-note-title">
      <span>当前方案：${esc(activePlan.name)}</span>
      <span class="th-split">${(activePlan.pts || [0, 0, 0]).join(' / ')}</span>
      ${thCatBadge(activePlan)}
    </div>
    ${activePlan.note ? `<div>${esc(activePlan.note)}</div>` : ''}
    ${thRenderLevelingSeq(activePlan)}
  </div>` : '';

  return `<div class="box th-recs">
    <div class="th-recs-head">
      <h2>推荐加点方案（${plans.length} 套）</h2>
      <span class="muted" style="font-size:12px">融合无限服 1.60.1 职业攻略与 WCL 实战热门加点 · 点击卡片立即套用</span>
    </div>
    ${plans.length ? `<div class="th-plan-grid">${cards}</div>` : empty('当前筛选条件下暂无推荐方案，可切换分类或查看全部专精')}
    ${noteHtml}
  </div>`;
}

function thRenderArrowsSvg(ti, nodes) {
  const lines = [];
  for (const nd of nodes) {
    if (!(nd.req >= 0 && nd.req < nodes.length)) continue;
    const p = nodes[nd.req];
    const x1 = (p.col - 0.5) * 70;
    const y1 = (p.row - 0.5) * 62;
    const x2 = (nd.col - 0.5) * 70;
    const y2 = (nd.row - 0.5) * 62;
    const lit = (thAlloc[ti][p.idx] || 0) >= p.max;
    const stroke = lit ? '#ffd100' : '#5e4729';
    const fill = lit ? '#ffd100' : '#5e4729';

    if (p.col === nd.col) {
      // Straight vertical arrow downward
      const sy = y1 + 22;
      const ey = y2 - 24;
      lines.push(`<line x1="${x1}" y1="${sy}" x2="${x2}" y2="${ey - 5}" stroke="${stroke}" stroke-width="3" stroke-linecap="round"/>`);
      lines.push(`<polygon points="${x2},${ey + 2} ${x2 - 5},${ey - 6} ${x2 + 5},${ey - 6}" fill="${fill}"/>`);
    } else if (p.row === nd.row) {
      // Straight horizontal arrow (left -> right or right -> left)
      const dir = x2 > x1 ? 1 : -1;
      const sx = x1 + dir * 22;
      const ex = x2 - dir * 24;
      lines.push(`<line x1="${sx}" y1="${y1}" x2="${ex - dir * 5}" y2="${y2}" stroke="${stroke}" stroke-width="3" stroke-linecap="round"/>`);
      lines.push(`<polygon points="${ex + dir * 2},${y2} ${ex - dir * 6},${y2 - 5} ${ex - dir * 6},${y2 + 5}" fill="${fill}"/>`);
    } else {
      // L-shaped connector: horizontal out from prereq, then vertical down into child
      const dir = x2 > x1 ? 1 : -1;
      const sx = x1 + dir * 22;
      const ey = y2 - 24;
      lines.push(`<polyline points="${sx},${y1} ${x2},${y1} ${x2},${ey - 5}" fill="none" stroke="${stroke}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>`);
      lines.push(`<polygon points="${x2},${ey + 2} ${x2 - 5},${ey - 6} ${x2 + 5},${ey - 6}" fill="${fill}"/>`);
    }
  }
  return `<svg class="th-arrows" viewBox="0 0 280 434" aria-hidden="true">${lines.join('')}</svg>`;
}

function thRenderTreePanel(ti) {
  const tr = thData.trees[ti];
  if (!tr) return '';
  const spent = thTreeSpent(ti);
  const nodes = tr.nodes || [];
  const nodeBtns = nodes.map((nd, ni) => {
    const cur = thAlloc[ti][ni] || 0;
    const can = thCanAdd(ti, ni).ok;
    const cls = cur >= nd.max ? 'full' : cur > 0 ? 'part' : can ? 'avail' : 'locked';
    const tagDot = nd.status === 'new' ? '<span class="th-tag-dot new">新</span>'
      : nd.status === 'changed' ? '<span class="th-tag-dot changed">改</span>' : '';
    return `<button type="button" class="th-node ${cls}" style="grid-column:${nd.col};grid-row:${nd.row}"
      data-th-node="${ti}:${ni}" aria-label="${esc(nd.name)} ${cur}/${nd.max}">
      <span class="th-node-ico"><img src="/icons/${nd.icon || 0}.png" alt=""></span>
      ${tagDot}
      <span class="th-rk">${cur}/${nd.max}</span>
    </button>`;
  }).join('');

  return `<section class="box th-tree">
    <div class="th-tree-head">
      <div class="th-tree-title">
        <span class="th-tree-ico"><img src="/icons/${tr.icon || 0}.png" alt=""></span>
        <div><h3>${esc(tr.name)}</h3><small>${esc(tr.nameEn || '')}</small></div>
      </div>
      <div class="th-tree-right">
        <span class="th-tree-pts">${spent}</span>
        <button class="th-tree-clear" data-th-clear-tree="${ti}" ${spent ? '' : 'disabled'}>清空</button>
      </div>
    </div>
    <div class="th-canvas-wrap">
      <div class="th-canvas">
        ${thRenderArrowsSvg(ti, nodes)}
        <div class="th-grid">${nodeBtns}</div>
      </div>
    </div>
  </section>`;
}

function renderTalentBody() {
  const host = $('talents');
  if (!host || !thMeta || !thData) return;

  const total = thTotalSpent();
  const pts = [thTreeSpent(0), thTreeSpent(1), thTreeSpent(2)];
  const reqLv = total > 0 ? total + 9 : 10;
  const saved = thSavedPlans();
  const cMap = Object.fromEntries(thMeta.classes.map(c => [c.id, c]));

  const clsBtns = thMeta.classes.map(c =>
    `<button class="gh-cls-btn ${c.id === thCls ? 'active' : ''}" style="--cc:${c.color}" data-th-cls="${c.id}"><i></i>${esc(c.name)}</button>`
  ).join('');

  const specBtns = `<button class="gh-spec-btn ${!thSpec ? 'active' : ''}" data-th-spec="">全部专精</button>` +
    thData.specs.map(s =>
      `<button class="gh-spec-btn ${s.id === thSpec ? 'active' : ''}" data-th-spec="${esc(s.id)}">${esc(s.name)}<span class="gh-role-tag">${TH_ROLE_ZH[s.role] || s.role}</span></button>`
    ).join('');

  const catBtns = TH_CATS.map(([id, lbl]) =>
    `<button class="th-cat-btn ${id === thCat ? 'active' : ''}" data-th-cat="${id}">${lbl}</button>`
  ).join('');

  const savedHtml = saved.length ? `<div class="gh-saved-bar">
    <span class="muted" style="font-size:12px">已保存方案 (${saved.length})：</span>
    ${saved.map(p => {
      const cc = cMap[p.cls]?.color || '#edbb70';
      return `<span class="gh-saved-pill ${p.id === thActiveSavedId ? 'active' : ''}">
        <button class="plain" style="color:${p.id === thActiveSavedId ? 'var(--gold)' : cc}" data-th-load-saved="${esc(p.id)}">${esc(p.name)} <small>(${esc((p.pts || [0, 0, 0]).join('/'))})</small></button>
        <button class="x" data-th-del-saved="${esc(p.id)}" title="删除方案" aria-label="删除方案">×</button>
      </span>`;
    }).join('')}
  </div>` : '';

  host.innerHTML = `
    <div class="box th-top">
      <div class="gh-cls-bar">${clsBtns}</div>
      <div class="th-row">
        <div class="th-specs">${specBtns}</div>
        <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap">
          <button class="plain" data-th-to-keybinds="1" style="color:var(--gold)">推荐动作条与键位 →</button>
          <button class="plain" data-th-to-gear="1" style="color:var(--gold)">查看该专精配装 Top 10 →</button>
        </div>
      </div>
      <div class="th-row">
        <div class="th-cats">${catBtns}</div>
        <span class="muted" style="font-size:12px">左键 +1 · 右键 −1 · Shift+点击快速满级 / 清零</span>
      </div>
      <div class="th-status-bar">
        <div class="th-stats-inline">
          <span class="th-pts-pill ${total === TH_MAX_PTS ? 'full' : ''}">已用点数 <b>${total} / ${TH_MAX_PTS}</b></span>
          <span class="th-pts-pill">三系分配 <b>${pts.join(' / ')}</b></span>
          <span class="th-pts-pill">需求等级 <b>${reqLv} 级</b></span>
        </div>
        <div class="th-actions">
          <button data-th-act="reset" ${total ? '' : 'disabled'}>重置全部</button>
          <button data-th-act="save">保存自定义方案</button>
          <button class="gold" data-th-act="export">导出配点 (GIF2 / JSON)</button>
          <button data-th-act="import">导入配点</button>
        </div>
      </div>
      ${savedHtml}
    </div>
    ${thRenderRecsPanel()}
    <div class="th-trees">
      ${[0, 1, 2].map(ti => thRenderTreePanel(ti)).join('')}
    </div>
  `;
}

// ---------- Floating WoW Talent Tooltip ----------
function thEnsureTipEl() {
  let el = $('th-tooltip');
  if (!el) {
    el = document.createElement('div');
    el.id = 'th-tooltip';
    el.hidden = true;
    document.body.appendChild(el);
  }
  return el;
}

function thHideTip() {
  const el = $('th-tooltip');
  if (el) el.hidden = true;
}

function thPositionTip(ev) {
  const el = $('th-tooltip');
  if (!el || el.hidden) return;
  const pad = 14;
  const rect = el.getBoundingClientRect();
  let x = ev.clientX + 18;
  let y = ev.clientY + 14;
  if (x + rect.width + pad > window.innerWidth) x = ev.clientX - rect.width - 16;
  if (y + rect.height + pad > window.innerHeight) y = window.innerHeight - rect.height - pad;
  if (x < pad) x = pad;
  if (y < pad) y = pad;
  el.style.left = x + 'px';
  el.style.top = y + 'px';
}

function thShowTip(ti, ni, ev) {
  if (!thData?.trees?.[ti]) return;
  const nd = thData.trees[ti].nodes[ni];
  if (!nd) return;
  const cur = thAlloc[ti][ni] || 0;
  const can = thCanAdd(ti, ni);
  const descs = nd.desc || [];
  const curDesc = cur > 0 ? (descs[cur - 1] || descs[0] || '') : (descs[0] || '');
  const nextDesc = (cur > 0 && cur < nd.max) ? (descs[cur] || '') : '';
  const statusTag = nd.status === 'new' ? badge('无限服新天赋', '#52d9af')
    : nd.status === 'changed' ? badge('无限服调整', '#6ad4e8') : '';

  const el = thEnsureTipEl();
  el.innerHTML = `
    <div class="tt-hd"><span class="tt-nm">${esc(nd.name)}</span>${statusTag}</div>
    <div class="tt-sub"><span>等级 ${cur} / ${nd.max}</span><span>${nd.passive ? '被动' : '主动技能'}</span></div>
    ${!can.ok && cur < nd.max && can.reason ? `<div class="tt-req">${esc(can.reason)}</div>` : ''}
    ${curDesc ? `<div class="tt-desc">${esc(curDesc)}</div>` : ''}
    ${nextDesc ? `<div class="tt-next-lbl">下一级（${cur + 1}/${nd.max}）：</div><div class="tt-next">${esc(nextDesc)}</div>` : ''}
    <div class="tt-foot"><span>左键 +1 · 右键 −1 · Shift 批量</span><span>#${nd.spid || 0}</span></div>
  `;
  el.hidden = false;
  thPositionTip(ev);
}

// ---------- Save / Export / Import ----------
function thSaveCurrentPlan() {
  const pts = [thTreeSpent(0), thTreeSpent(1), thTreeSpent(2)];
  const defName = thCustomName || `${thData?.name || thCls} (${pts.join('/')})`;
  dialog('保存自定义天赋方案', `
    <p>保存到本机 SQLite 偏好设置，跨设备访问自动同步。</p>
    <form id="th-save-form"><div class="formgrid">
      <label class="wide">方案名称<input required maxlength="32" name="name" value="${esc(defName)}"></label>
    </div><div class="actions"><button class="gold">保存方案</button></div></form>
  `);
  $('th-save-form').onsubmit = ev => {
    ev.preventDefault();
    const nm = String(new FormData(ev.target).get('name') || '').trim().slice(0, 32);
    if (!nm) return;
    const gif2 = thEncodeGif2(thData.gi, thAlloc);
    const id = 'tp_' + Date.now();
    const entry = { id, name: nm, cls: thCls, spec: thSpec, pts, gif2, updatedAt: Date.now() };
    const list = [entry, ...thSavedPlans().filter(x => x.name !== nm)];
    thSavePlansList(list);
    thCustomName = nm;
    thActiveSavedId = id;
    $('modal').close();
    renderTalentBody();
    toast(`已保存天赋方案：${nm}`);
  };
}

function thExportJsonObj() {
  const pts = [thTreeSpent(0), thTreeSpent(1), thTreeSpent(2)];
  const gif2 = thEncodeGif2(thData?.gi, thAlloc);
  return {
    type: 'goldvein-talent-plan',
    version: 1,
    cls: thCls,
    className: thData?.name || thCls,
    spec: thSpec,
    name: thCustomName || `${thData?.name || thCls} (${pts.join('/')})`,
    pts,
    gif2,
    trees: (thData?.trees || []).map((tr, ti) => ({
      name: tr.name,
      points: pts[ti],
      talents: tr.nodes
        .map((nd, ni) => ({ idx: ni, name: nd.name, rank: thAlloc[ti][ni] || 0, max: nd.max, spid: nd.spid }))
        .filter(x => x.rank > 0),
    })),
  };
}

function thOpenExportDialog() {
  const gif2 = thEncodeGif2(thData?.gi, thAlloc);
  const jsonStr = JSON.stringify(thExportJsonObj(), null, 2);
  dialog('导出天赋配点（GIF2 / JSON）', `
    <p><b>GIF2 原生配点码</b>与无限服 <code>GearInsight_Forever</code> 游戏内天赋面板 100% 兼容，可直接粘贴进游戏导入；也可导出 JSON 备份。</p>
    <div style="margin:10px 0 4px;font-size:12px;color:var(--gold);font-weight:600">游戏内原生 GIF2 天赋码</div>
    <textarea id="th-exp-gif2" class="gh-io-area" style="min-height:64px" readonly>${esc(gif2)}</textarea>
    <div class="actions" style="margin-top:8px">
      <button class="gold" id="th-copy-gif2">复制 GIF2 天赋码</button>
    </div>
    <div style="margin:14px 0 4px;font-size:12px;color:var(--gold);font-weight:600">JSON 详细数据（含各天赋中文名与点数）</div>
    <textarea id="th-exp-json" class="gh-io-area" style="min-height:150px" readonly>${esc(jsonStr)}</textarea>
    <div class="actions" style="margin-top:8px">
      <button id="th-copy-json">复制 JSON</button>
      <button id="th-dl-json">下载 .json 文件</button>
    </div>
  `);
  $('th-copy-gif2').onclick = () => copyText(gif2, '已复制 GIF2 天赋码，可直接导入游戏内插件');
  $('th-copy-json').onclick = () => copyText(jsonStr, '已复制天赋 JSON');
  $('th-dl-json').onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([jsonStr], { type: 'application/json' }));
    a.download = `金脉天赋_${thData?.name || thCls}_${thTreeSpent(0)}-${thTreeSpent(1)}-${thTreeSpent(2)}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
}

function thOpenImportDialog() {
  dialog('导入自定义天赋配点', `
    <p>支持粘贴以下任一格式，自动识别职业并加载至三系天赋树：</p>
    <ul style="margin:6px 0 10px 18px;font-size:12.5px;color:var(--muted)">
      <li>无限服原生 <code>GIF2.&lt;职业&gt;.&lt;三系数字&gt;</code>（如 <code>GIF2.Warrior.30303213132215201-050500050120000000-100000000000000000</code>）</li>
      <li>简写三段数字码（如 <code>30303213132215201-050500050120000000-100000000000000000</code>，导入到当前职业）</li>
      <li>金脉导出的 JSON 文本或 <code>.json</code> 文件</li>
    </ul>
    <textarea id="th-imp-text" class="gh-io-area" placeholder="粘贴 GIF2 天赋码、三段数字码或 JSON…"></textarea>
    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:10px;flex-wrap:wrap">
      <label class="plain" style="cursor:pointer;font-size:12.5px;color:var(--gold)">
        从 .json 文件载入 <input id="th-imp-file" type="file" accept=".json,application/json,text/plain" hidden>
      </label>
      <div class="actions" style="margin:0"><button class="gold" id="th-imp-go">解析并导入</button></div>
    </div>
  `);
  $('th-imp-file').onchange = async ev => {
    const f = ev.target.files?.[0];
    if (!f) return;
    $('th-imp-text').value = await f.text();
  };
  $('th-imp-go').onclick = async () => {
    const raw = $('th-imp-text').value.trim();
    if (!raw) { toast('请先粘贴天赋代码或 JSON'); return; }
    try {
      let targetCls = thCls;
      let ranks = null;
      let impName = '';
      if (raw.startsWith('{')) {
        const obj = JSON.parse(raw);
        if (obj.gif2) {
          const dec = thDecodeGif2Client(obj.gif2);
          targetCls = dec.cls;
          ranks = dec.ranks;
          impName = obj.name || '';
        } else if (Array.isArray(obj.trees) && obj.cls) {
          targetCls = String(obj.cls).toUpperCase();
          impName = obj.name || '';
          if (targetCls !== thCls || !thData) {
            thCls = targetCls;
            thSpec = '';
            thData = await api('talents/class', { cls: thCls });
          }
          ranks = thBlankAlloc(thData.trees);
          obj.trees.forEach((tr, ti) => {
            if (ti < 3 && Array.isArray(tr.talents)) {
              for (const t of tr.talents) {
                if (Number.isInteger(t.idx) && t.idx >= 0 && t.idx < ranks[ti].length) {
                  ranks[ti][t.idx] = Number(t.rank || 0);
                }
              }
            }
          });
        } else {
          throw Error('JSON 中缺少 gif2 或 trees 字段');
        }
      } else {
        const dec = thDecodeGif2Client(raw);
        targetCls = dec.cls;
        ranks = dec.ranks;
      }

      if (targetCls !== thCls || !thData) {
        thCls = targetCls;
        thSpec = '';
        thData = await api('talents/class', { cls: thCls });
      }
      thApplyRanks(ranks);
      thCustomName = impName;
      thActivePlanId = '';
      thActiveBossKey = '';
      thActiveSavedId = '';
      $('modal').close();
      renderTalentBody();
      syncHash('push');
      toast(`已导入 ${thData.name} 天赋（${thTreeSpent(0)}/${thTreeSpent(1)}/${thTreeSpent(2)}）`);
    } catch (e) {
      toast(e.message || '导入失败，请检查代码格式');
    }
  };
}

// ---------- Event Delegation (Strict CSP, zero inline handlers) ----------
document.addEventListener('click', async e => {
  if (page !== 'talents') return;
  const nodeBtn = e.target.closest('[data-th-node]');
  if (nodeBtn) {
    const [ti, ni] = nodeBtn.dataset.thNode.split(':').map(Number);
    thModifyNode(ti, ni, +1, e.shiftKey);
    thShowTip(ti, ni, e);
    return;
  }
  const t = e.target.closest('button,[data-th-plan],[data-th-boss-load]');
  if (!t || t.disabled) return;
  const d = t.dataset;

  if (d.thCls) {
    thCls = d.thCls;
    thSpec = '';
    thData = null;
    thActivePlanId = '';
    thActiveBossKey = '';
    thActiveSavedId = '';
    thCustomName = '';
    syncHash('push');
    await renderTalentHall();
    return;
  }
  if (d.thSpec !== undefined) {
    thSpec = d.thSpec;
    // If current plan doesn't belong to newly chosen spec, auto-apply first matching spec plan
    if (thSpec && thData?.plans?.length) {
      const m = thData.plans.find(p => p.spec === thSpec && (thCat === 'all' || thCat === 'boss' || p.category === thCat))
        || thData.plans.find(p => p.spec === thSpec);
      if (m) {
        try {
          thApplyRanks(thDecodeGif2Client(m.gif2).ranks);
          thActivePlanId = m.id;
          thActiveBossKey = '';
          thActiveSavedId = '';
        } catch {}
      }
    }
    syncHash('push');
    renderTalentBody();
    return;
  }
  if (d.thCat) {
    thCat = d.thCat;
    syncHash('push');
    renderTalentBody();
    return;
  }
  if (d.thRaid) {
    thRaidId = d.thRaid;
    renderTalentBody();
    return;
  }
  if (d.thPlan) {
    const pl = (thData?.plans || []).find(p => p.id === d.thPlan);
    if (pl) {
      try {
        thApplyRanks(thDecodeGif2Client(pl.gif2).ranks);
        thActivePlanId = pl.id;
        thActiveBossKey = '';
        thActiveSavedId = '';
        thCustomName = pl.name;
        renderTalentBody();
        syncHash('push');
        toast(`已载入：${pl.name}`);
      } catch (err) { toast(err.message); }
    }
    return;
  }
  if (d.thBossLoad) {
    try {
      thApplyRanks(thDecodeGif2Client(d.thGif2).ranks);
      thActiveBossKey = d.thBossLoad;
      thActivePlanId = '';
      thActiveSavedId = '';
      renderTalentBody();
      syncHash('push');
      toast(`已载入团本 Boss WCL 天赋（${thTreeSpent(0)}/${thTreeSpent(1)}/${thTreeSpent(2)}）`);
    } catch (err) { toast(err.message); }
    return;
  }
  if (d.thClearTree !== undefined) {
    const ti = Number(d.thClearTree);
    if (thAlloc[ti]) {
      thAlloc[ti] = thAlloc[ti].map(() => 0);
      thActivePlanId = '';
      thActiveBossKey = '';
      thActiveSavedId = '';
      renderTalentBody();
      syncHash('replace');
    }
    return;
  }
  if (d.thToKeybinds) {
    const targetSpec = thSpec || thData?.specs?.[0]?.id || '';
    if (typeof openKeybindsHall === 'function') openKeybindsHall(thCls, targetSpec);
    return;
  }
  if (d.thToGear) {
    const targetSpec = thSpec || thData?.specs?.[0]?.id || '';
    if (typeof openGearHall === 'function') openGearHall(thCls, targetSpec);
    return;
  }
  if (d.thLoadSaved) {
    const pl = thSavedPlans().find(x => x.id === d.thLoadSaved);
    if (pl) {
      try {
        const dec = thDecodeGif2Client(pl.gif2);
        if (dec.cls !== thCls || !thData) {
          thCls = dec.cls;
          thSpec = pl.spec || '';
          thData = await api('talents/class', { cls: thCls });
        }
        thApplyRanks(dec.ranks);
        thActiveSavedId = pl.id;
        thActivePlanId = '';
        thActiveBossKey = '';
        thCustomName = pl.name;
        renderTalentBody();
        syncHash('push');
        toast(`已载入已保存方案：${pl.name}`);
      } catch (err) { toast(err.message); }
    }
    return;
  }
  if (d.thDelSaved) {
    e.stopPropagation();
    const list = thSavedPlans().filter(x => x.id !== d.thDelSaved);
    thSavePlansList(list);
    if (thActiveSavedId === d.thDelSaved) thActiveSavedId = '';
    renderTalentBody();
    toast('已删除该天赋方案');
    return;
  }
  if (d.thAct === 'reset') {
    thAlloc = thBlankAlloc(thData?.trees);
    thActivePlanId = '';
    thActiveBossKey = '';
    thActiveSavedId = '';
    thCustomName = '';
    renderTalentBody();
    syncHash('replace');
    return;
  }
  if (d.thAct === 'save') {
    thSaveCurrentPlan();
    return;
  }
  if (d.thAct === 'export') {
    thOpenExportDialog();
    return;
  }
  if (d.thAct === 'import') {
    thOpenImportDialog();
    return;
  }
});

// Right-click on talent node: decrement point cleanly
document.addEventListener('contextmenu', e => {
  if (page !== 'talents') return;
  const nodeBtn = e.target.closest('[data-th-node]');
  if (!nodeBtn) return;
  e.preventDefault();
  const [ti, ni] = nodeBtn.dataset.thNode.split(':').map(Number);
  thModifyNode(ti, ni, -1, e.shiftKey);
  thShowTip(ti, ni, e);
});

// Hover tooltip on talent nodes
document.addEventListener('mouseover', e => {
  if (page !== 'talents') return;
  const nodeBtn = e.target.closest('[data-th-node]');
  if (!nodeBtn) return;
  const [ti, ni] = nodeBtn.dataset.thNode.split(':').map(Number);
  thShowTip(ti, ni, e);
});
document.addEventListener('mousemove', e => {
  if (page !== 'talents') return;
  const el = $('th-tooltip');
  if (el && !el.hidden) thPositionTip(e);
});
document.addEventListener('mouseout', e => {
  const nodeBtn = e.target.closest('[data-th-node]');
  if (!nodeBtn) return;
  if (!nodeBtn.contains(e.relatedTarget)) thHideTip();
});
document.addEventListener('scroll', () => thHideTip(), true);

// Retry fallback for talent icons (matching app.js .articon retry behavior)
document.addEventListener('error', ev => {
  const img = ev.target;
  if (!(img instanceof HTMLImageElement) || !img.closest('.th-node-ico,.th-tree-ico,.th-seq-ico') || !img.isConnected) return;
  const tries = Number(img.dataset.tries || 0);
  if (tries > 2) return;
  img.dataset.tries = String(tries + 1);
  setTimeout(() => { if (img.isConnected) img.src = tries < 2 ? img.src : '/logo.svg'; }, 220 * (tries + 1));
}, true);
