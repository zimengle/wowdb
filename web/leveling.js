'use strict';

let lvlSlug = '', lvlTab = 'guide', lvlSort = 'group', lvlTok = 0;
let lvlOv = null, lvlData = null, lvlLastKey = '', lvlOvKey = '', lvlDataKey = '';
const LVL_DEFAULTS = {
  start: 1, target: 300, mode: 'net_vendor', sources: 'ah',
  reserve: 'safe', maxColor: 'green', overtime: 0, spec: 0,
  allowExotic: 0, routeMode: 'optimal', faction: '', maxGross: 0,
};
let lvlOpt = { ...LVL_DEFAULTS, ...stored('lvlOpt', {}) };
function syncLevelingPrefs(srv, changed, replace, rerender = true) {
  let optChanged = false;
  if (replace && !('lvlOpt' in srv)) {
    lvlOpt = { ...LVL_DEFAULTS };
    optChanged = true;
  } else if (changed.has('lvlOpt') && srv.lvlOpt && typeof srv.lvlOpt === 'object') {
    const next = { ...LVL_DEFAULTS, ...srv.lvlOpt };
    if (JSON.stringify(next) !== JSON.stringify(lvlOpt)) optChanged = true;
    lvlOpt = next;
  }
  if (optChanged) {
    lvlOv = null; lvlOvKey = '';
    lvlData = null; lvlDataKey = '';
    if (rerender && page === 'level') renderLeveling();
  } else if (rerender && page === 'level' && lvlSlug && lvlData) {
    drawLvlDetail();
  }
}

const lvlFaction = () => lvlOpt.faction || (snap?.faction === 'Horde' ? 'H' : 'A');
const lvlProgKey = slug => `lvlProg:${snap?.key || ''}:${slug}`;
const getLvlProg = slug => stored(lvlProgKey(slug), { steps: {}, items: {} });
const saveLvlProg = (slug, obj) => save(lvlProgKey(slug), obj);
const saveLvlOpt = () => save('lvlOpt', lvlOpt);

const npcText = n => esc(n.name) + (n.zone ? `（${esc(n.zone)}${n.coord ? ' ' + esc(n.coord) : ''}）` : '');
const npcPlain = n => n.name + (n.zone ? `(${n.zone}${n.coord ? ' ' + n.coord : ''})` : '');
const netCash = n => n < 0 ? `<span class="up">倒赚 ${cash(-n)}</span>` : cash(n);
const netPlain = n => n < 0 ? `倒赚 ${exact(-n)}` : exact(n);

function lvlBudgetField() {
  return `<label title="材料、图纸、工具和进阶书合计，不抵扣产出回款。留空或填 0 不限。">投入上限（金）
    <input id="lvlBudget" type="number" min="0" step="0.0001" max="1000000" placeholder="不限" value="${lvlOpt.maxGross ? gold(lvlOpt.maxGross) : ''}"></label>`;
}

const lvlUpgradeNote = () => note('当前服务尚未支持投入上限。请重启金脉服务并刷新页面，或清空上限后重算。');

function lvlItemLink(it, label, cls = '') {
  const id = it.outputId ?? it.id;
  if (!id) {
    const hint = [it.name, it.learn?.label, ...it.mats.map(m => `${m.name} × ${m.perCraft}`)].join('\n');
    return `<button class="plain lvl-link" data-lspell="${it.spell}" title="${esc(hint)}">${icon('craft')}${esc(label)}</button>`;
  }
  const spell = it.spell ? ` data-tt-spell="${it.spell}"` : '';
  return `<button class="lvl-link ${cls || 'plain'}" data-db-jump="${id}" data-tt-item="${id}"${spell}>
    ${pic({ id, icon: it.icon || items[id]?.icon, quality: it.quality }, { mini: true, spell: it.spell })}<span>${esc(label)}</span></button>`;
}

function lvlParams(extra = {}) {
  return {
    ...args(),
    faction: lvlFaction(),
    start: lvlOpt.start, target: lvlOpt.target, maxGross: lvlOpt.maxGross,
    mode: lvlOpt.mode, sources: lvlOpt.sources,
    reserve: lvlOpt.reserve, maxColor: lvlOpt.maxColor,
    overtime: lvlOpt.overtime, spec: lvlOpt.spec,
    allowExotic: lvlOpt.allowExotic, routeMode: lvlOpt.routeMode,
    fee: cfg.fee ?? 5, ...extra,
  };
}

const lvlOvCacheKey = () => snap ? `${snap.key}:${snap.observedAt}:${lvlFaction()}:${lvlOpt.start}:${lvlOpt.target}:${lvlOpt.maxGross}:${lvlOpt.mode}:${lvlOpt.sources}:${lvlOpt.reserve}:${lvlOpt.maxColor}:${lvlOpt.overtime}:${lvlOpt.allowExotic}:${cfg.fee ?? 5}` : '';
const lvlDetailCacheKey = () => snap ? `${lvlOvCacheKey()}:${lvlSlug}:${lvlOpt.spec}:${lvlOpt.routeMode}` : '';

function openLvlDetail(slug) {
  if (window.hideWowTooltip) hideWowTooltip();
  lvlSlug = slug;
  lvlOpt.spec = 0;
  lvlTab = 'guide';
  syncHash('push');
  if (lvlData && lvlData.slug === lvlSlug && lvlDataKey === lvlDetailCacheKey()) { ++lvlTok; drawLvlDetail(); }
  else loadLvlDetail();
}

function exitLvlDetail() {
  if (window.hideWowTooltip) hideWowTooltip();
  lvlSlug = '';
  lvlTab = 'guide';
  syncHash('push');
  if (lvlOv && lvlOvKey === lvlOvCacheKey()) { ++lvlTok; drawLvlOverview(); }
  else loadLvlOverview();
}

function renderLeveling() {
  if (!snap) { $('leveling').innerHTML = empty('等待快照加载…'); return; }
  const curKey = snap.key + ':' + snap.observedAt;
  if (lvlLastKey !== curKey) {
    lvlLastKey = curKey;
    lvlOv = null; lvlOvKey = '';
    lvlData = null; lvlDataKey = '';
  }
  if (lvlSlug) {
    if (lvlData && lvlData.slug === lvlSlug && lvlDataKey === lvlDetailCacheKey()) { ++lvlTok; drawLvlDetail(); }
    else loadLvlDetail();
  } else {
    if (lvlOv && lvlOvKey === lvlOvCacheKey()) { ++lvlTok; drawLvlOverview(); }
    else loadLvlOverview();
  }
}

async function loadLvlOverview() {
  const tok = ++lvlTok;
  const reqKey = lvlOvCacheKey();
  $('leveling').innerHTML = empty('正在结合当前拍卖行行情计算全专业 13 项冲点方案…');
  try {
    const res = await api('leveling-overview', lvlParams());
    if (tok !== lvlTok || page !== 'level' || lvlSlug) return;
    lvlOv = res;
    lvlOvKey = reqKey;
    drawLvlOverview();
  } catch (e) {
    if (tok === lvlTok) $('leveling').innerHTML = empty('加载失败：' + esc(e.message));
  }
}

function drawLvlOverview() {
  const ov = lvlOv;
  if (!ov?.available) {
    $('leveling').innerHTML = `<div class="box">${empty(esc(ov?.error || '缺少本地专业数据'))}</div>`;
    return;
  }
  const fac = lvlFaction();
  const bar = `<div class="box lvl-bar">
    <label>起始<input id="loStart" type="number" min="1" max="299" value="${lvlOpt.start}"></label>
    <label>目标<input id="loTarget" type="number" min="2" max="300" value="${lvlOpt.target}"></label>
    ${lvlBudgetField()}
    <label>计价模式<select id="loMode">
      ${opt('net_vendor', '净花费（含卖店回血）', lvlOpt.mode === 'net_vendor')}
      ${opt('net_ah', '净花费（含拍卖回血）', lvlOpt.mode === 'net_ah')}
      ${opt('gross', '毛花费（最低启动金）', lvlOpt.mode === 'gross')}
    </select></label>
    <label>配方来源<select id="loSources">
      ${opt('ah', '训练师 + NPC + AH图纸', lvlOpt.sources === 'ah')}
      ${opt('easy', '仅训练师 + 常见NPC', lvlOpt.sources === 'easy')}
      ${opt('all', '全部（含掉落/声望/任务）', lvlOpt.sources === 'all')}
    </select></label>
    <label>备料方式<select id="loReserve">
      ${opt('safe', '一次备足 (90%)', lvlOpt.reserve === 'safe')}
      ${opt('expected', '按期望次数', lvlOpt.reserve === 'expected')}
    </select></label>
    <label>阵营<select id="loFac">
      ${opt('', `随快照 (${snap.faction === 'Horde' ? '部落' : '联盟'})`, !lvlOpt.faction)}
      ${opt('A', '联盟', lvlOpt.faction === 'A')}
      ${opt('H', '部落', lvlOpt.faction === 'H')}
    </select></label>
    <div class="lvl-end">
      <button id="loSort" class="plain">${icon('sort')}${lvlSort === 'group' ? '按最省钱排序' : '按分类分组'}</button>
      <button id="loGo" class="gold">重算总览</button>
    </div>
  </div>`;

  const cardHtml = c => {
    if (c.category === 'gather') {
      return `<button class="lvl-card" data-lvl="${c.slug}">
        <div class="lvl-top"><b>${esc(c.name)}</b>${badge('采集攻略', '#5fdab9')}</div>
        <strong>${c.topPrice ? cash(c.topPrice) : '—'}</strong>
        <div class="lvl-meta"><span>${c.bands} 个技能分段</span>${c.topItem ? `<span>最高 ${esc(c.topItem)}</span>` : ''}</div>
      </button>`;
    }
    const catTag = c.category === 'both' ? badge('熔炼+挖矿', '#8eb5ff') :
      c.category === 'aux' ? badge('辅助/专属', '#c0cada') : badge('主制造', '#f3be70');
    const saveTag = c.save > 0 ? `<span class="up">比攻略省 ${count(c.savePct)}%</span>` :
      c.save < 0 ? `<span class="amber">含高价回退</span>` : '';
    const warn = (c.shortages ? `<span class="down">缺货 ${c.shortages}</span>` : '') +
      (c.gapPoints ? `<span class="amber">缺口 ${c.gapPoints} 点</span>` : '');
    const partial = c.target < ov.target;
    return `<button class="lvl-card" data-lvl="${c.slug}">
      <div class="lvl-top"><b>${esc(c.name)}</b>${catTag}</div>
      <strong>${partial ? (c.target > ov.start ? `本次 ${ov.start} → ${c.target}` : '暂无法起步') : netCash(c.net)}</strong>
      ${c.crafts && c.craftSec != null ? `<div class="lvl-time">${c.gapPoints ? '已规划制作' : '预计制作'} ${craftDuration(c.craftSec)}</div>` : ''}
      <div class="lvl-meta"><span>启动 ${cash(c.gross)}</span>${partial ? `<span>净 ${netCash(c.net)}</span>` : ''}<span>${c.steps} 步 · ${c.crafts} 次</span>${saveTag}${warn}</div>
    </button>`;
  };

  let body = '';
  const partial = ov.items.filter(x => x.target < ov.target);
  const visible = ov.items.filter(x => x.target == null || x.target === ov.target);
  if (lvlSort === 'cheap') {
    const craft = visible.filter(x => x.category !== 'gather').sort((a, b) => a.net - b.net);
    const gather = visible.filter(x => x.category === 'gather');
    if (craft.length) body = `<div class="lvl-grp">按净花费从低到高（${ov.start} → ${ov.target} · ${fac === 'H' ? '部落' : '联盟'}）</div>
      <div class="lvl-grid">${craft.map(cardHtml).join('')}</div>`;
    body += `<div class="lvl-grp">采集与钓鱼分段</div>
      <div class="lvl-grid">${gather.map(cardHtml).join('')}</div>`;
  } else {
    const groups = [
      ['主制造专业', x => x.category === 'craft'],
      ['采集与双修专业', x => x.category === 'both' || x.category === 'gather'],
      ['辅助与职业专属', x => x.category === 'aux'],
    ];
    body = groups.filter(([, fn]) => visible.some(fn)).map(([title, fn]) =>
      `<div class="lvl-grp">${title}</div><div class="lvl-grid">${visible.filter(fn).map(cardHtml).join('')}</div>`
    ).join('');
  }
  const tip = lvlOpt.maxGross
    ? note(`每个制造专业的启动资金上限为 ${exact(lvlOpt.maxGross)}，含材料、图纸、工具和进阶书，不抵扣产出回款。纯采集专业不受限制。`)
    : note('路线由动态规划结合当前快照的真实拍卖行深度实时求解，自动扣减前期自制半成品复用并对比静态参考攻略。点击任意专业查看详细攻略、进阶训练师/图纸、备选方案与可勾选采购清单。');
  if (partial.length) body += `<details class="lvl-partial"><summary>预算或库存不足以冲到 ${ov.target} 点，查看分段方案（${partial.length}）</summary>
    <div class="lvl-grid">${partial.map(cardHtml).join('')}</div></details>`;
  const oldServer = lvlOpt.maxGross && ov.items.some(x => x.category !== 'gather' && x.target == null);
  $('leveling').innerHTML = bar + (oldServer ? lvlUpgradeNote() : tip + body);

  const readBar = () => {
    if (!$('lvlBudget').reportValidity()) return false;
    const s = Math.max(1, Math.min(299, +$('loStart').value || 1));
    const t = Math.max(s + 1, Math.min(300, +$('loTarget').value || 300));
    Object.assign(lvlOpt, {
      start: s, target: t, mode: $('loMode').value, sources: $('loSources').value,
      reserve: $('loReserve').value, faction: $('loFac').value, maxGross: Math.round(+$('lvlBudget').value * 10000),
    });
    saveLvlOpt();
    return true;
  };
  $('loGo').onclick = () => { if (readBar()) loadLvlOverview(); };
  $('lvlBudget').onkeydown = e => { if (e.key === 'Enter') $('loGo').click(); };
  $('loSort').onclick = () => { lvlSort = lvlSort === 'group' ? 'cheap' : 'group'; syncHash('replace'); drawLvlOverview(); };
  $('leveling').querySelectorAll('[data-lvl]').forEach(btn => {
    btn.onclick = () => { if (readBar()) openLvlDetail(btn.dataset.lvl); };
  });
}

function lvlStageTime(s) {
  const time = s.crafts ? craftDuration(s.craftSec) : '无制作';
  return s.gapPoints ? time + ' · 缺 ' + s.gapPoints + ' 点' : time;
}

function lvlTimingNote(d) {
  const basis = d.reserve === 'safe' ? '按各步 90% 备足次数' : '按各步期望次数取整';
  return basis + '计算，仅含制作读条，不含采购、跑图、训练、采集和冷却等待。'
    + (d.totals.castEstimated ? '标有“约”的配方使用估算时间。' : '');
}

function lvlGuideMarkdown(d) {
  const fac = d.faction === 'H' ? '部落' : '联盟';
  const lines = [
    `# ${d.name} 冲点攻略（${d.start} → ${d.target} · ${fac} · ${marketName(snap)} ${fmt(snap.observedAt)}）`,
    `预计净花费：${netPlain(d.totals.net)}（启动 ${exact(d.totals.gross)} = 材料 ${exact(d.totals.materials)} + 图纸 ${exact(d.totals.learn)} + 工具 ${exact(d.totals.tools)} + 进阶书 ${exact(d.totals.books)}，回血 ${exact(d.totals.recovery)}）`,
  ];
  if (d.totals.craftSec != null) {
    lines.push(`${d.totals.gapPoints ? '已规划部分' : '全程'}制作耗时 ${craftDuration(d.totals.craftSec)}（${d.totals.crafts} 次）`, lvlTimingNote(d));
    for (const s of d.stageTimes) lines.push(`- ${s.name} ${s.start} → ${s.end} · ${s.crafts} 次 · ${lvlStageTime(s)}`);
  }
  if (d.compare) lines.push(`对比常规参考攻略（${netPlain(d.compare.guideNet)}）：${d.compare.save >= 0 ? '省' : '贵'} ${exact(Math.abs(d.compare.save))}（${d.compare.savePct}%）`);
  if (d.stations?.length) lines.push(`需要工作台：${d.stations.join('、')}`);
  if (d.tools?.length) lines.push(`前置工具：${d.tools.map(t => `${t.name}（${exact(t.cost)}）`).join('、')}`);
  lines.push('', '## 一、分步冲点路线');
  for (const r of d.ranks || []) {
    const who = r.npcs?.length ? r.npcs.slice(0, 2).map(npcPlain).join(' / ') : '';
    const extra = r.book ? `购买《${r.book.name}》(${exact(r.book.cost)})` : r.quest ? `任务：${r.quest}` : '训练师进阶';
    lines.push(`- [进阶] ${r.name}（上限 ${r.cap}，${r.reqSkill ? r.reqSkill + '点/' : ''}${r.reqLevel ? r.reqLevel + '级可学，' : ''}${r.prevCap}前必学）：${extra} ${who}`);
  }
  for (const st of d.steps || []) {
    if (st.kind === 'gap') { lines.push(`- ${st.start} → ${st.end}：[断档] 当前条件无可冲点配方，需切野外采集或放宽来源/难度`); continue; }
    const tag = st.kind === 'rod' ? '[工具升级]' : `${st.start} → ${st.end}`;
    const timing = craftPerRun(st) ? ` · ${craftPerRun(st)} · 本步 ${craftDuration(st.craftSec)}` : '';
    lines.push(`- ${tag} ${st.name} × ${st.crafts}（期望 ${st.expCrafts} / 90% ${st.safeCrafts}）${timing} · ${st.learn.label} · 净 ${netPlain(st.net)}`);
  }
  lines.push('', '## 二、总采购清单');
  for (const s of d.shopping || []) {
    if (!s.buy) continue;
    const src = [s.ah ? `AH×${s.ah}(≤${exact(s.maxUnit)})` : '', s.npc ? `NPC×${s.npc}` : ''].filter(Boolean).join('+');
    lines.push(`- ${s.name} × ${s.buy}（${src}${s.reuse ? `，另有 ${s.reuse} 前期产出复用` : ''}${s.short ? `，缺货 ${s.short}` : ''}） ${exact(s.cost)}`);
  }
  if (d.recipesToLearn?.length) {
    lines.push('', '## 三、需学习配方/图纸');
    for (const r of d.recipesToLearn) {
      lines.push(`- [${r.at}点] ${r.itemName || r.name}（${r.label}${r.cost ? ' · ' + exact(r.cost) : ''}）${r.npcs?.length ? ' ' + npcPlain(r.npcs[0]) : ''}`);
    }
  }
  return lines.join('\n');
}

function lvlAuctionatorString(d) {
  const prog = getLvlProg(d.slug);
  const all = [], rem = [];
  const add = (done, name, qty) => {
    if (!name || !(qty > 0)) return;
    all.push({ name, qty });
    if (!done) rem.push({ name, qty });
  };
  for (const s of d.shopping || []) if (s.ah > 0) add(prog.items['m:' + s.id], s.name, s.ah);
  for (const t of d.tools || []) if (t.ah > 0) add(prog.items['t:' + t.id], t.name, 1);
  for (const r of d.recipesToLearn || []) if (r.tier === 'ah' && r.itemName) add(prog.items['r:' + r.spell], r.itemName, 1);
  for (const r of d.ranks || []) if (r.book && r.book.source === '拍卖行' && r.book.name) add(prog.items['b:' + r.book.id], r.book.name, 1);
  const title = `金脉-${d.name}${d.start}-${d.target}`;
  const outAll = auctionatorString(title, all);
  const outRem = auctionatorString(title, rem);
  const chosen = outRem.count ? outRem : outAll;
  return { ...chosen, partial: outRem.count > 0 && outRem.count < outAll.count };
}


async function loadLvlDetail() {
  const tok = ++lvlTok;
  const reqSlug = lvlSlug;
  const reqKey = lvlDetailCacheKey();
  $('leveling').innerHTML = empty('正在求解最优冲点路线…');
  try {
    const res = await api('leveling', lvlParams({ slug: reqSlug }));
    if (tok !== lvlTok || page !== 'level' || lvlSlug !== reqSlug) return;
    lvlData = res;
    lvlDataKey = reqKey;
    drawLvlDetail();
  } catch (e) {
    if (tok === lvlTok && page === 'level' && lvlSlug === reqSlug) $('leveling').innerHTML = empty('加载失败：' + esc(e.message) + '<br><button id="lvlBack">返回总览</button>');
    if ($('lvlBack')) $('lvlBack').onclick = exitLvlDetail;
  }
}

function rankBanner(r) {
  const who = r.npcs?.length ? ' · ' + r.npcs.map(npcText).join(' / ') : '';
  const how = r.book
    ? `购买《${esc(r.book.name)}》（${esc(r.book.source)} ${exact(r.book.cost)}）` + (r.book.npcs?.length ? ' · ' + r.book.npcs.map(npcText).join(' / ') : who)
    : r.quest ? `完成任务「${esc(r.quest)}」${who}` : `找训练师进阶${who}`;
  const req = [r.reqSkill ? `满 ${r.reqSkill} 点` : '', r.reqLevel ? `需 ${r.reqLevel} 级` : ''].filter(Boolean).join('、');
  return `<div class="lvl-rank">
    <div class="r-title">${badge('进阶节点', '#edbb70')} ${esc(r.name)}（上限 ${r.cap}）${r.prevCap > 0 ? `<small>${r.prevCap} 点前务必学习</small>` : ''}${req ? `<small>${req}</small>` : ''}</div>
    <small>${how}</small>
  </div>`;
}

function renderGatherBands(g) {
  if (!g?.bands?.length) return empty('当前技能区间暂无采集分段数据');
  if (g.slug === 'fishing') {
    const bands = g.bands.map(b => `<div class="lvl-band">
      <div class="lvl-sname"><span class="lvl-range">${b.minSkill} → ${b.maxSkill}</span> 推荐鱼类与钓点（按 AH 最低价）</div>
      <div class="tablewrap" style="margin-top:8px"><table><thead><tr><th>鱼类</th><th>最低/不脱钩</th><th>AH 最低价</th><th>在售</th><th>推荐水域（上钩率）</th></tr></thead><tbody>
      ${b.items.map(it => `<tr>
        <td><button class="plain" data-item="${it.id}">${esc(it.name)}</button>${it.grade ? ' ' + badge(it.grade, '#6ad4e8') : ''}</td>
        <td class="num">${it.minSkill} / ${it.noGetaway}</td>
        <td class="num">${cash(it.low || null)}</td>
        <td class="num">${count(it.units)}</td>
        <td style="text-align:left;white-space:normal">${it.zones.map(z => `${esc(z.name)} ${z.dropPct}%`).join(' · ')}</td>
      </tr>`).join('')}</tbody></table></div>
    </div>`).join('');
    return bands;
  }
  return g.bands.map(b => `<div class="lvl-band">
    <div class="lvl-sh">
      <div class="lvl-sname"><span class="lvl-range">${b.minSkill} → ${b.maxSkill}</span>
        ${b.mobLevelMin ? `<small>怪物 ${b.mobLevelMin}–${b.mobLevelMax} 级</small>` : ''}
        ${b.items.map(it => `<span class="lvl-chip">${esc(it.name)} ${it.low ? exact(it.low) : '无价'}${it.grade ? ' · ' + it.grade : ''}</span>`).join('')}
      </div>
      ${b.maxPrice ? `<div class="lvl-scost"><small>最高单价</small><b>${cash(b.maxPrice)}</b></div>` : ''}
    </div>
    <div class="lvl-zones">${b.zones.map(z => `<span class="lvl-zone ${z.faction === 'A' ? 'ally' : z.faction === 'H' ? 'horde' : ''}">${esc(z.name)} · ${z.count} 点</span>`).join('')}</div>
  </div>`).join('');
}

function renderCookingSynergy(steps) {
  if (!steps?.length) return empty('暂无钓鱼联动数据');
  return `<div class="tablewrap"><table><thead><tr><th>配方</th><th>学习/黄/灰</th><th>所需鱼类</th><th>成品 AH 最低价</th></tr></thead><tbody>
    ${steps.map(s => `<tr>
      <td>${esc(s.name)}</td>
      <td class="num">${s.learnedAt} / ${s.yellow} / ${s.grey}</td>
      <td style="text-align:left">${s.fish.map(esc).join('、')}</td>
      <td class="num">${cash(s.outputLow || null)}</td>
    </tr>`).join('')}</tbody></table></div>`;
}

function drawLvlDetail() {
  const d = lvlData;
  if (!d?.available) {
    $('leveling').innerHTML = `<div class="box">${empty(esc(d?.error || '数据不可用'))}</div>`;
    return;
  }
  const fac = d.faction === 'H' ? '部落' : '联盟';
  if (d.category === 'gather') {
    const bar = `<div class="box lvl-bar">
      <button id="lvlBack">${icon('back')}全专业总览</button>
      <div style="margin-right:auto"><h2 style="font-size:18px">${esc(d.name)} · 野外冲点与收益</h2><small class="muted">${d.start} → ${d.target} · ${fac} · 结合当前 AH 报价</small></div>
      <label>起始<input id="ldStart" type="number" min="1" max="299" value="${d.start}"></label>
      <label>目标<input id="ldTarget" type="number" min="2" max="300" value="${d.target}"></label>
      <button id="ldGo" class="gold">更新</button>
    </div>`;
    const main = `<div class="box"><div class="lvl-body">
      ${(d.tools || []).length ? note('所需工具：' + d.tools.map(t => esc(t.name)).join('、')) : ''}
      <div class="lvl-grp">进阶训练师 / 指南书</div>${(d.ranks || []).map(rankBanner).join('') || empty('无需额外进阶')}
      <div class="lvl-grp">分段地图与实时行情（优先同阵营与中立图）</div>${renderGatherBands(d)}
      ${d.cookingSteps?.length ? `<div class="lvl-grp">钓鱼 + 烹饪联动配方</div>${renderCookingSynergy(d.cookingSteps)}` : ''}
    </div></div>`;
    $('leveling').innerHTML = bar + main;
    $('lvlBack').onclick = exitLvlDetail;
    $('ldGo').onclick = () => {
      lvlOpt.start = Math.max(1, Math.min(299, +$('ldStart').value || 1));
      lvlOpt.target = Math.max(lvlOpt.start + 1, Math.min(300, +$('ldTarget').value || 300));
      saveLvlOpt(); loadLvlDetail();
    };
    return;
  }

  const prog = getLvlProg(d.slug);
  const t = d.totals;
  const stepKey = st => `${st.kind}:${st.start}-${st.end}:${st.spell}`;
  const actionSteps = d.steps.filter(s => s.kind !== 'gap');
  const doneSteps = actionSteps.filter(s => prog.steps[stepKey(s)]).length;
  const remainingSec = actionSteps.reduce((sum, s) => sum + (prog.steps[stepKey(s)] ? 0 : s.craftSec || 0), 0);
  const buyItems = d.shopping.filter(s => s.buy > 0);
  const doneBuyCost = buyItems.filter(s => prog.items['m:' + s.id]).reduce((a, s) => a + s.cost, 0) +
    d.tools.filter(x => prog.items['t:' + x.id]).reduce((a, x) => a + x.cost, 0) +
    d.recipesToLearn.filter(x => x.cost > 0 && prog.items['r:' + x.spell]).reduce((a, x) => a + x.cost, 0) +
    d.ranks.filter(x => x.book && prog.items['b:' + x.book.id]).reduce((a, x) => a + x.book.cost, 0);
  const remGross = Math.max(0, t.gross - doneBuyCost);
  const pct = actionSteps.length ? Math.round(doneSteps * 100 / actionSteps.length) : 0;

  const bar = `<div class="box lvl-bar">
    <button id="lvlBack">${icon('back')}总览</button>
    <label>起始<input id="ldStart" type="number" min="1" max="299" value="${d.start}"></label>
    <label>目标<input id="ldTarget" type="number" min="2" max="300" value="${d.requestedTarget ?? d.target}"></label>
    ${lvlBudgetField()}
    <label>计价<select id="ldMode">
      ${opt('net_vendor', '净花费(卖店)', d.mode === 'net_vendor')}
      ${opt('net_ah', '净花费(拍卖)', d.mode === 'net_ah')}
      ${opt('gross', '毛花费', d.mode === 'gross')}
    </select></label>
    <label>来源<select id="ldSrc">
      ${opt('ah', '训练师+NPC+AH', d.sources === 'ah')}
      ${opt('easy', '仅训练师+NPC', d.sources === 'easy')}
      ${opt('all', '全部(含掉落/声望)', d.sources === 'all')}
    </select></label>
    <label>备料<select id="ldRes">
      ${opt('safe', '90%备足', d.reserve === 'safe')}
      ${opt('expected', '按期望', d.reserve === 'expected')}
    </select></label>
    <label>难度<select id="ldCol">
      ${opt('green', '橙/黄/绿', d.maxColor === 'green')}
      ${opt('yellow', '仅橙/黄', d.maxColor === 'yellow')}
      ${opt('orange', '优先橙色', d.maxColor === 'orange')}
    </select></label>
    <label>加班<select id="ldOt">${[0, 1, 2, 3, 4, 5].map(n => opt(n, n ? `+${n * 4}%` : '0 级', d.overtime === n)).join('')}</select></label>
    ${d.specializations?.length ? `<label>专精<select id="ldSpec">${opt(0, '无专精', !d.spec)}${d.specializations.map(sp => opt(sp.id, sp.name, d.spec === sp.id)).join('')}</select></label>` : ''}
    ${d.hasGuide ? `<label>路线<select id="ldRm">${opt('optimal', '动态最优', d.routeMode === 'optimal')}${opt('guide', '常规参考攻略', d.routeMode === 'guide')}</select></label>` : ''}
    <div class="lvl-end"><button id="ldGo" class="gold">重算</button></div>
  </div>`;

  const oldServer = lvlOpt.maxGross && d.maxGross == null;
  const noPlan = oldServer || d.target === d.start;
  let budgetNote = oldServer ? lvlUpgradeNote() : '';
  if (d.maxGross) {
    const status = d.target === d.start ? '当前预算或库存不足以提升 1 点，请提高上限或调整配方来源。'
      : d.target < d.requestedTarget ? `受预算或库存限制，本次先冲到 ${d.target} 点，采购清单仅覆盖本段。原目标仍为 ${d.requestedTarget} 点。`
      : d.budgetAdjusted ? '已调整配方以降低启动资金。' : '';
    budgetNote = `<div class="lvl-budget-note">${note(`投入上限 ${exact(d.maxGross)}，预计剩余 ${exact(d.maxGross - t.gross)}（不计回款）。${status}`)}</div>`;
  }
  const cmpSub = d.compare
    ? (d.routeMode === 'optimal'
      ? (d.compare.save >= 0 ? `<small class="up">比常规攻略省 ${exact(d.compare.save)}（${count(d.compare.savePct)}%）</small>` : `<small>参考攻略 ${netPlain(d.compare.guideNet)}</small>`)
      : `<small>动态最优为参考，可切回对比</small>`)
    : d.target < d.requestedTarget ? '<small>仅计算本次冲点区间</small>' : '<small>无静态对照攻略</small>';
  const kpis = `<div class="lvl-kpis">
    <div class="lvl-kpi"><small>${esc(d.name)} · 预计净花费（${fac}）</small><strong>${netCash(t.net)}</strong>${cmpSub}</div>
    <div class="lvl-kpi"><small>总启动资金（含图纸/工具/书）</small><strong>${cash(t.gross)}</strong><small>材料 ${exact(t.materials)}${t.learn ? ' · 图纸 ' + exact(t.learn) : ''}${t.tools ? ' · 工具 ' + exact(t.tools) : ''}${t.books ? ' · 书 ' + exact(t.books) : ''}</small></div>
    <div class="lvl-kpi"><small>预计产出回血</small><strong class="up">${cash(t.recovery)}</strong><small>共制作 ${count(t.crafts)} 次${t.shortages ? ` · <span class="down">缺货 ${t.shortages}</span>` : ''}${t.gapPoints ? ` · <span class="amber">断档 ${t.gapPoints} 点</span>` : ''}</small></div>
    <div class="lvl-kpi"><small>本地执行进度（待购 ${exact(remGross)}）</small><strong>${doneSteps} / ${actionSteps.length} 步</strong><div class="lvl-prog"><i style="width:${pct}%"></i></div></div>
  </div>`;

  const timing = t.craftSec == null ? note('当前服务尚未加载制作耗时，请重启金脉服务并刷新页面。') : `
    <section class="box lvl-timing">
      <div class="lvl-time-grid">
        <div class="lvl-time-total">
          <small>${t.gapPoints ? '已规划部分制作耗时' : '预计制作总耗时'}</small>
          <b>${t.crafts ? craftDuration(t.craftSec) : '无制作'}</b>
          <small>剩余 ${craftDuration(remainingSec)} · 共 ${count(t.crafts)} 次</small>
        </div>
        ${d.stageTimes.map(s => `<div>
          <small>${esc(s.name)} ${s.start} → ${s.end}</small>
          <b>${s.crafts ? craftDuration(s.craftSec) : '无制作'}</b>
          <small>${count(s.crafts)} 次${s.gapPoints ? ` · <span class="amber">缺 ${s.gapPoints} 点</span>` : ''}</small>
        </div>`).join('')}
      </div>
      <small class="muted">${lvlTimingNote(d)}</small>
    </section>`;

  const subTabs = [
    ['guide', `冲点攻略 (${actionSteps.length})`],
    ['recipes', `配方与训练师 (${d.recipesToLearn.length})`],
    ['outputs', `产出回血 (${d.outputs.length})`],
    ...(d.gathering ? [['gather', '野外挖矿路线']] : []),
    ...(d.cookingSteps?.length ? [['fish', '钓鱼联动']] : []),
  ];
  if (!subTabs.some(x => x[0] === lvlTab)) lvlTab = 'guide';

  let leftHtml = '';
  if (lvlTab === 'guide') {
    const shownRanks = new Set();
    const notes = [];
    if (d.stations.length) notes.push('所需工作台：' + d.stations.map(esc).join('、'));
    if (d.initRod > 0) notes.push(`因起始技能 ≥ ${d.start}，默认已持有【${esc(d.initRodName)}】`);
    if (d.slug === 'enchanting') notes.push('附魔成品可直接重复附在同一件白/绿装上（如护腕），无需准备多件胚子；符文棒升阶按顺序消耗上一阶符文棒。');
    if (t.gapPoints > 0) notes.push(d.slug === 'mining' ? '熔炼存在断档区间，请切换到「野外挖矿路线」补足对应点数。' : '存在断档区间，可尝试将配方来源放宽为「训练师+NPC+AH」或「全部」。');
    if (notes.length) leftHtml += note(notes.join('；')) + '<div style="height:8px"></div>';
    for (const st of d.steps) {
      for (const r of d.ranks) {
        if (!shownRanks.has(r.key) && (r.prevCap === 0 ? st.start === d.start : st.end > r.prevCap || st.start >= r.remindAt)) {
          shownRanks.add(r.key);
          leftHtml += rankBanner(r);
        }
      }
      if (st.kind === 'gap') {
        leftHtml += `<div class="lvl-step gap"><b>${st.start} → ${st.end}</b>　断档（缺 ${st.points} 点）：当前条件下没有可涨点配方。${d.slug === 'mining' ? '请前往「野外挖矿路线」挖矿渡过此区间。' : '可放宽配方来源或难度上限。'}</div>`;
        continue;
      }
      const k = stepKey(st), isDone = !!prog.steps[k];
      const dots = st.colors?.length ? `<span class="dc ${st.colors[0]}"></span>${st.colors[1] !== st.colors[0] ? '→<span class="dc ' + st.colors[1] + '"></span>' : ''}` : '';
      const rangeLbl = st.kind === 'rod' ? `工具升级` : `${st.start} → ${st.end} ${dots}`;
      const badges = [
        st.net < 0 ? badge('倒赚 ' + exact(-st.net), '#52d9af') : '',
        st.learn.tier === 'ah' ? badge('AH 图纸 ' + exact(st.learn.cost), '#8eb5ff') :
          st.learn.tier === 'vendor' ? badge('NPC 图纸 ' + exact(st.learn.cost), '#f3be70') :
          ['drop', 'rep', 'quest', 'limited'].includes(st.learn.tier) ? badge(st.learn.label, '#ef9c8e') : '',
        st.station ? badge(st.station, st.stationExotic ? '#ef9c8e' : '#95a1b4') : '',
        st.isNew ? badge('无限服新增', '#c9a6ff') : '',
      ].join('');
      const meta = [
        st.kind === 'rod' ? '制作 1 次' : `建议做 <b>${st.crafts}</b> 次（期望 ${st.expFloat} / 90% ${st.safeCrafts}）`,
        craftPerRun(st) ? `<b class="lvl-time">${craftPerRun(st)} · 本步 ${craftDuration(st.craftSec)}</b>` : '',
        `${esc(st.learn.label)}${st.learn.detail ? ' · ' + esc(st.learn.detail) : ''}`,
        st.learn.npcs?.length ? npcText(st.learn.npcs[0]) : '',
        st.tools?.length ? '工具：' + st.tools.map(esc).join('、') : '',
        st.kind === 'craft' ? `黄 ${st.yellow} / 绿 ${st.green} / 灰 ${st.grey}` : '',
      ].filter(Boolean).map(x => `<span>${x}</span>`).join('');
      const mats = st.mats.map(m => lvlItemLink(m, `${m.name} × ${m.need}${m.reuse ? `（复用 ${m.reuse}）` : ''}`, m.reuse ? 'lvl-chip reuse' : 'lvl-chip')).join('');
      const alts = st.alts?.length ? `<details><summary>备选配方（Plan B · ${st.alts.length}）</summary>${st.alts.map(a =>
        line(`<span class="dc ${a.colorStart}"></span> ${esc(a.name)} × ${a.crafts} · ${esc(a.learnLabel)}${craftPerRun(a) ? `<br><small class="lvl-time">${craftPerRun(a)} · 本步 ${craftDuration(a.craftSec)}</small>` : ''}`, `估净 ${netPlain(a.estNet)}`)
      ).join('')}</details>` : '';
      leftHtml += `<div class="lvl-step ${st.kind === 'rod' ? 'rod' : ''} ${isDone ? 'done' : ''}">
        <div class="lvl-sh">
          <div class="lvl-sh-l">
            <input type="checkbox" class="lvl-chk" data-lstep="${esc(k)}" ${isDone ? 'checked' : ''} aria-label="标记步骤完成">
            <div>
              <div class="lvl-sname"><span class="lvl-range">${rangeLbl}</span>${lvlItemLink(st, st.name)}${badges}</div>
              <div class="lvl-smeta">${meta}</div>
            </div>
          </div>
          <div class="lvl-scost"><small>毛 ${exact(st.gross)}${st.recovery ? ' · 回 ' + exact(st.recovery) : ''}</small><b>${netCash(st.net)}</b></div>
        </div>
        <div class="lvl-mats">${mats}</div>
        ${alts}
      </div>`;
    }
    for (const r of d.ranks) if (!shownRanks.has(r.key)) leftHtml += rankBanner(r);
  } else if (lvlTab === 'recipes') {
    leftHtml = (d.ranks.length ? `<div class="lvl-grp" style="margin-top:4px">进阶训练师 / 指南书 / 任务</div>${d.ranks.map(rankBanner).join('')}` : '') +
      `<div class="lvl-grp">路线涉及的配方（共 ${d.recipesToLearn.length} 个，已去重）</div>` +
      (d.recipesToLearn.length ? `<div class="tablewrap"><table><thead><tr><th>节点</th><th>配方 / 图纸</th><th>获取方式</th><th>费用</th><th>NPC / 备注</th></tr></thead><tbody>
        ${d.recipesToLearn.map(r => `<tr>
          <td class="num">${r.at}${craftPerRun(r) ? `<br><small class="lvl-time">${craftPerRun(r)}</small>` : ''}</td>
          <td><span class="inline-item">${r.itemId ? miniPic(r.itemId, { spell: r.spell }) : ''}<span>${esc(r.itemName || r.name)}${r.itemName && r.itemName !== r.name ? '<br><small class="muted">' + esc(r.name) + '</small>' : ''}</span></span></td>
          <td>${esc(r.label)}</td>
          <td class="num">${r.cost ? cash(r.cost) : '—'}</td>
          <td style="text-align:left;white-space:normal">${[...r.npcs.slice(0, 2).map(npcText), r.detail ? esc(r.detail) : ''].filter(Boolean).join(' · ') || '—'}</td>
        </tr>`).join('')}</tbody></table></div>` : empty('全部为自动学会配方')) +
      (d.specializations?.length ? `<div class="lvl-grp">可选专精分支</div><div class="lvl-mats">${d.specializations.map(sp => `<span class="lvl-chip">${esc(sp.name)}（${sp.minSkill} 点 / ${sp.minLevel} 级）</span>`).join('')}</div>` : '');
  } else if (lvlTab === 'outputs') {
    const howLbl = { vendor: '卖店', ah: '拍卖行', mix: '拍卖+卖店', none: '无回收' };
    leftHtml = d.outputs.length ? `<div class="tablewrap"><table><thead><tr><th>成品</th><th>总产出</th><th>复用</th><th>剩余</th><th>处置</th><th>预计回血</th></tr></thead><tbody>
      ${d.outputs.map(o => `<tr>
        <td><span class="inline-item">${miniPic(o.id)}<button class="plain" data-item="${o.id}">${esc(o.name)}</button></span></td>
        <td class="num">${count(o.produced)}</td>
        <td class="num">${o.reused ? count(o.reused) : '—'}</td>
        <td class="num">${count(o.leftover)}</td>
        <td>${howLbl[o.method] || '—'}</td>
        <td class="num up">${o.recovery ? cash(o.recovery) : '—'}</td>
      </tr>`).join('')}</tbody></table></div>` : empty('本路线无实体可回收产出（例如纯附魔）');
  } else if (lvlTab === 'gather') {
    leftHtml = renderGatherBands(d.gathering);
  } else if (lvlTab === 'fish') {
    leftHtml = renderCookingSynergy(d.cookingSteps);
  }

  const srow = (key, name, iid, offAh, desc, cost, warn = '') => {
    const done = !!prog.items[key];
    return `<div class="lvl-srow ${done ? 'done' : ''}">
      <input type="checkbox" class="lvl-chk" data-litem="${esc(key)}" ${done ? 'checked' : ''} aria-label="标记已采购">
      ${iid ? miniPic(iid) : ''}
      <div class="sr-mid">${iid && !offAh ? `<button class="plain" data-item="${iid}">${esc(name)}</button>` : `<b>${esc(name)}</b>`}${warn ? ' ' + badge(warn, '#ef9c8e') : ''}<small>${desc}</small></div>
      <div class="sr-r">${cost ? exact(cost) : '—'}</div>
    </div>`;
  };
  let side = `<div class="split"><h2>准备与采购清单</h2><button id="lvlReset" class="plain">重置勾选</button></div>
    <p class="muted" style="margin-top:6px">已按真实拍卖深度合并去重，前期自制半成品已自动扣减。勾选状态自动保存在本机 SQLite，跨设备自动同步。</p>`;
  if (d.tools.length) {
    side += `<div class="lvl-sec"><span>前置工具</span><span>${exact(t.tools)}</span></div>` +
      d.tools.map(x => srow('t:' + x.id, x.name, x.id, !x.ah, x.npc ? 'NPC 购买' + (x.npcs[0] ? ' · ' + npcText(x.npcs[0]) : '') : (x.ah ? '拍卖行 × 1' : '缺货'), x.cost, x.short ? '缺货' : '')).join('');
  }
  const paidRecs = d.recipesToLearn.filter(r => r.cost > 0);
  const books = d.ranks.filter(r => r.book);
  if (paidRecs.length || books.length) {
    side += `<div class="lvl-sec"><span>图纸与进阶书</span><span>${exact(t.learn + t.books)}</span></div>` +
      books.map(r => srow('b:' + r.book.id, r.book.name, r.book.id, r.book.source !== '拍卖行', `${r.name}进阶书 · ${r.book.source}` + (r.book.npcs?.[0] ? ' · ' + npcText(r.book.npcs[0]) : ''), r.book.cost)).join('') +
      paidRecs.map(r => srow('r:' + r.spell, r.itemName || r.name, r.itemId, r.tier !== 'ah', `${r.at} 点用 · ${r.label}` + (r.npcs?.[0] ? ' · ' + npcText(r.npcs[0]) : ''), r.cost)).join('');
  }
  side += `<div class="lvl-sec"><span>原材料（${buyItems.length} 种）</span><span>${exact(t.materials)}</span></div>` +
    (buyItems.map(s => {
      const desc = [
        s.ah ? `AH × ${count(s.ah)}（≤${exact(s.maxUnit)}）` : '',
        s.npc ? `NPC × ${count(s.npc)}${s.npcs[0] ? ' · ' + npcText(s.npcs[0]) : ''}` : '',
        s.reuse ? `另有 ${count(s.reuse)} 复用` : '',
        s.short ? `<span class="down">缺口 ${count(s.short)}</span>` : '',
      ].filter(Boolean).join(' · ');
      return srow('m:' + s.id, `${s.name} × ${count(s.buy)}`, s.id, s.offAh, desc, s.cost, s.short ? '缺货' : '');
    }).join('') || empty('无需额外购买材料'));
  side += `<div class="part" style="margin-top:14px">${line('总计待购 / 合计', `<b>${exact(remGross)}</b> / ${exact(t.gross)}`)}</div>
    <div class="actions" style="flex-direction:column">
      <button id="lvlCopyGuide" class="gold">${icon('copy')}复制完整攻略与清单</button>
      <button id="lvlCopyAuc">${icon('copy')}复制 Auctionator 导入清单</button>
    </div>`;

  $('leveling').innerHTML = bar + budgetNote + (noPlan ? '' : kpis + timing + `<div class="board">
    <section class="box left">
      <div class="lvl-head"><h2 style="font-size:17px">${esc(d.name)}（${d.start} → ${d.target}）</h2>
        <div class="pills">${subTabs.map(([k, lbl]) => `<button class="pill ${lvlTab === k ? 'active' : ''}" data-ltab="${k}">${lbl}</button>`).join('')}</div>
      </div>
      <div class="lvl-body">${leftHtml}</div>
    </section>
    <aside class="box lvl-side">${side}</aside>
  </div>`);

  $('lvlBack').onclick = exitLvlDetail;
  $('lvlBudget').onkeydown = e => { if (e.key === 'Enter') $('ldGo').click(); };
  $('ldGo').onclick = () => {
    if (!$('lvlBudget').reportValidity()) return;
    const s = Math.max(1, Math.min(299, +$('ldStart').value || 1));
    const tg = Math.max(s + 1, Math.min(300, +$('ldTarget').value || 300));
    Object.assign(lvlOpt, {
      start: s, target: tg, mode: $('ldMode').value, sources: $('ldSrc').value,
      maxGross: Math.round(+$('lvlBudget').value * 10000),
      reserve: $('ldRes').value, maxColor: $('ldCol').value, overtime: +$('ldOt').value || 0,
      spec: $('ldSpec') ? +$('ldSpec').value : 0,
      routeMode: $('ldRm') ? $('ldRm').value : 'optimal',
    });
    saveLvlOpt(); loadLvlDetail();
  };
  if (noPlan) return;
  $('leveling').querySelectorAll('[data-lspell]').forEach(b => b.onclick = () => openDbEntity('spell', b.dataset.lspell));
  $('leveling').querySelectorAll('[data-ltab]').forEach(b => b.onclick = () => {
    if (lvlTab === b.dataset.ltab) return;
    lvlTab = b.dataset.ltab;
    syncHash('push');
    drawLvlDetail();
  });
  $('leveling').querySelectorAll('[data-lstep]').forEach(el => el.onchange = () => {
    const p = getLvlProg(d.slug);
    if (el.checked) p.steps[el.dataset.lstep] = 1; else delete p.steps[el.dataset.lstep];
    saveLvlProg(d.slug, p); drawLvlDetail();
  });
  $('leveling').querySelectorAll('[data-litem]').forEach(el => el.onchange = () => {
    const p = getLvlProg(d.slug);
    if (el.checked) p.items[el.dataset.litem] = 1; else delete p.items[el.dataset.litem];
    saveLvlProg(d.slug, p); drawLvlDetail();
  });
  $('lvlReset').onclick = () => { if (confirm('清除本专业的勾选进度？')) { saveLvlProg(d.slug, { steps: {}, items: {} }); drawLvlDetail(); } };
  $('lvlCopyGuide').onclick = () => copyText(lvlGuideMarkdown(d), '已复制完整冲点攻略与清单', '冲点攻略');
  $('lvlCopyAuc').onclick = () => {
    const out = lvlAuctionatorString(d);
    if (!out.count) { toast('当前没有需要在拍卖行采购的物品'); return; }
    copyText(out.text, `已复制 ${out.count} 项${out.partial ? '未勾选的 ' : ''}Auctionator 导入清单（含数量）`, 'Auctionator 导入清单');
  };
}
