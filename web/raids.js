// BGNext prices are in gold. Keep them independent of the selected AH snapshot (copper).
let raidPriceRevision = null;
let raidPriceError = false;
const raidPriceRows = new Map();
const raidPriceTokens = new Map();
let raidSources = {};
let raidSync = null;
let raidPoll;
const raidCacheKey = 'goldvein-public-prices-v1';

// Older services expose only BGNext. Never combine their local sales with an
// imported file's sample counts, or replace the live service's public feed.
function readRaidExport(text) {
  const data = JSON.parse(text);
  const positive = n => Number.isFinite(n) && n > 0;
  const id = n => Number.isSafeInteger(n) && n > 0;
  if (data?.format !== 'goldvein-prices-v1' || !data.sources || !Array.isArray(data.rows)
      || !data.rows.length || data.rows.length > 10000) throw Error();
  const ids = new Set();
  for (const r of data.rows) {
    if (!id(r.id) || ids.has(r.id) || typeof r.name !== 'string' || !Number.isInteger(r.quality)
        || !Number.isInteger(r.icon) || !Array.isArray(r.rewards) || !r.rewards.every(id)
        || r.local !== undefined || !(r.qiandao || r.public)) throw Error();
    ids.add(r.id);
    const q = r.qiandao, g = r.public;
    if (q && (![q.min,q.max,q.median,q.mean].every(positive) || !id(q.runs) || !id(q.count)
        || !Array.isArray(q.weekly) || !q.weekly.every(w => typeof w.start === 'string' && id(w.count) && positive(w.mean)))) throw Error();
    if (g && (!positive(g.mean) || !positive(g.median) || !id(g.days) || !id(g.runs))) throw Error();
  }
  return data;
}

async function importRaidExport(file) {
  if (!file) return;
  try {
    if (file.size > 4 * 1024 * 1024) throw Error();
    const text = await file.text();
    const data = readRaidExport(text);
    localStorage.setItem(raidCacheKey, text);
    raidPriceRevision = null;
    await syncRaidPrices(state.raidRevision, state.raidSync);
    if (raidPriceError) throw Error();
    toast(`已载入 ${data.rows.length} 种装备与信物的公开价格`);
    if (page === 'db' && dbTab === 'raid-prices' && !dbView) loadDbContent();
  } catch {
    toast('无法导入，请选择更新脚本导出的 raid_public.json');
  }
}

async function syncRaidPrices(revision, status) {
  const changed = raidSync?.running !== status?.running || raidSync?.error !== status?.error;
  raidSync = status;
  if (status?.running) {
    clearTimeout(raidPoll);
    raidPoll = setTimeout(async () => {
      try {
        const next = await api('raid-update-status');
        if (await syncRaidPrices(next.revision, next)) {
          if (page === 'db' && (dbTab === 'raid-prices' || ['item', 'dungeon'].includes(dbView))) loadDbContent();
          if (page === 'gear' && ghData) renderGearBody();
        }
      } catch { toast('暂时无法读取更新状态'); }
    }, 1500);
  }
  if (revision === undefined) revision = -1;
  if (revision === raidPriceRevision && !raidPriceError) return changed;
  try {
    const data = revision > 0 ? await api('db/raid-prices') : {revision, rows: []};
    raidSources = data.sources || {};
    raidPriceRows.clear();
    raidPriceTokens.clear();
    if (!status) {
      try {
        const text = localStorage.getItem(raidCacheKey);
        if (text) {
          const cached = readRaidExport(text);
          raidSources = cached.sources;
          for (const row of cached.rows) raidPriceRows.set(row.id, row);
        }
      } catch { toast('浏览器中的金团价格缓存不可用，请重新导入'); }
    }
    for (const row of data.rows) {
      const cached = raidPriceRows.get(row.id);
      raidPriceRows.set(row.id, cached ? {...cached, local: row.local} : row);
    }
    for (const row of raidPriceRows.values()) {
      for (const reward of row.rewards) raidPriceTokens.set(reward, row);
    }
    raidPriceRevision = data.revision;
    raidPriceError = false;
  } catch {
    if (raidPriceError) return false;
    raidPriceError = true;
  }
  return true;
}

function raidQuote(id) {
  return raidPriceRows.get(+id) || raidPriceTokens.get(+id);
}

function raidPriceText(row, id) {
  const label = row.id === +id ? '金团中位' : '信物中位';
  return label + ' · ' + [['qiandao','千岛'], ['local','本机'], ['public','GI']]
    .filter(([key]) => row[key]).map(([key, name]) => {
      const q = row[key];
      const n = q.count ?? q.runs;
      return `${name} ${count(q.median)} 金（${count(n)}${q.count ? '笔' : '团'}${q.lowSample || n < 3 ? '·样本少' : ''}${raidSources[key]?.error ? '·旧缓存' : ''}）`;
    }).join(' · ');
}

function raidPriceHint(id) {
  const row = raidQuote(id);
  return row ? `<small class="rp-hint">${raidPriceText(row, id)}</small>` : '';
}

function raidPriceDetail(id, isRaid) {
  const row = raidQuote(id);
  if (!row && (!isRaid || raidPriceRevision === -1)) return '';
  const q = row?.local, pub = row?.public, online = row?.qiandao;
  return `<div class="db-section rp-detail">
    <h3>金团成交参考<button class="plain" data-db-tab="raid-prices">金团价格表 ${icon('go')}</button></h3>
    ${!row ? '<p class="muted">暂无成交样本</p>' : ''}
    ${row && row.id !== +id ? `<p>兑换信物 <button class="plain q${row.quality}" data-db-open="item:${row.id}">${esc(row.name)}</button> 的拍卖价</p>` : ''}
    ${online ? `<div class="rp-main"><strong>${count(online.median)} 金</strong>中位价
      <small>千岛 · 近 4 周 ${online.count} 笔 / ${online.runs} 团${online.count < 3 ? ' · 样本少' : ''}${raidSources.qiandao?.error ? ' · 旧缓存' : ''}</small></div>
      ${line('最低至最高', `${count(online.min)} – ${count(online.max)} 金`)}
      ${line('成交均价', `${count(online.mean)} 金`)}
      ${online.weekly.map(w => line(`${esc(w.start.slice(5))} 起 · ${w.count} 笔`, `周均 ${count(w.mean)} 金`)).join('')}` : ''}
    ${q ? `<div class="rp-main"><strong>${count(q.median)} 金</strong>${q.count === 1 ? '成交价' : '中位价'}
      <small>本机 BGNext · 近 30 天 ${q.count} 笔${q.count < 3 ? ' · 样本少' : ''}</small></div>
      ${q.count > 1 ? line('最低至最高', `${count(q.min)} – ${count(q.max)} 金`) + line('成交均价', `${count(q.mean)} 金`) : ''}
      ${q.recent.map(([ts, gold], i) => line(`${i ? '' : '最近成交 · '}${fmt(ts, true)}`, `${count(gold)} 金`)).join('')}` : ''}
    ${pub ? line(`GI 公开 · 近 ${pub.days} 天 ${pub.runs} 团${pub.lowSample ? ' · 样本少' : ''}${raidSources.public?.error ? ' · 旧缓存' : ''}`,
      `中位 ${count(pub.median)} 金 · 均价 ${count(pub.mean)} 金`) : ''}
  </div>`;
}

async function updateRaidPrices() {
  if (raidSync?.running) return;
  const button = $('rpUpdate');
  if (button) button.disabled = true;
  try {
    const res = await fetch('/api/update-raid-prices', {method:'POST', headers:{'X-Goldvein-Sync':'1'}});
    if (!res.ok) throw Error();
    const status = await res.json();
    await syncRaidPrices(status.revision, status);
    if (page === 'db' && dbTab === 'raid-prices' && !dbView) loadDbContent();
  } catch {
    toast('更新请求失败，请检查本地服务');
    if (button) button.disabled = false;
  }
}

function raidSourceInfo(key, label, url) {
  const s = raidSources[key] || {};
  const status = s.error ? `${esc(s.error)} · ${s.updated ? '使用缓存' : '暂无缓存'}` :
    s.pack ? '插件数据包' : s.ready === false ? `${count(s.runs)} 团 · 样本不足` :
    s.runs ? `${count(s.runs)} 团` : '未同步';
  return `<span><a href="${url}" target="_blank" rel="noopener noreferrer">${label} ↗</a> ${status}${s.updated ? ' · ' + fmt(s.updated, true) : ''}</span>`;
}

function raidMedianCell(q) {
  if (!q) return '<td class="muted">—</td>';
  const n = q.count ?? q.runs;
  return `<td class="num amber">${count(q.median)} 金<small class="subnum">${count(n)}${q.count ? ' 笔' : ' 团'}${n < 3 || q.lowSample ? ' · 样本少' : ''}</small></td>`;
}

function renderRaidPrices(body) {
  const legacy = !raidSync && raidPriceRevision !== null;
  const all = [...raidPriceRows.values()];
  const sources = ['qiandao', 'local', 'public'];
  const groups = [['', '合并对照'], ['shared', '多来源'], ['qiandao', '千岛'], ['local', '本机 BGNext'], ['public', 'GearInsight']];
  const group = groups.find(([key]) => key === dbFilters.rp)?.[0] || '';
  const matches = (r, key) => !key || (key === 'shared' ? sources.filter(k => r[k]).length > 1 : !!r[key]);
  const terms = dbQuery.toLowerCase().split(/\s+/);
  const rows = all.filter(r => {
    const text = `${r.name} ${r.id} ${r.slot} ${r.source}`.toLowerCase();
    return matches(r, group) && terms.every(t => text.includes(t));
  });
  const single = sources.includes(group);
  const showGI = all.some(r => r.public);
  const value = r => {
    if (sources.includes(dbSort)) return r[dbSort]?.median;
    const q = single ? r[group] : r.qiandao || r.local || r.public;
    if (dbSort === 'sales') return q.count ?? q.runs;
    if (dbSort === 'mean') return q.mean;
    if (dbSort === 'recent') return r.local?.recent[0][0];
    return q.median;
  };
  rows.sort((a, b) => {
    const x = value(a), y = value(b);
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    return (x - y) * (dbDesc ? -1 : 1) || a.id - b.id;
  });
  const per = 25;
  dbPg = Math.min(dbPg, Math.max(1, Math.ceil(rows.length / per)));
  const header = single
    ? dbSortTh('median', '中位价') + dbSortTh('mean', '均价') + dbSortTh('sales', group === 'public' ? '团数' : '成交笔数')
      + (group !== 'public' ? '<th>最低 – 最高</th>' : '') + (group === 'local' ? dbSortTh('recent', '最近成交') : '')
    : dbSortTh('qiandao','千岛中位') + dbSortTh('local','本机中位') + (showGI ? dbSortTh('public', 'GI 中位') : '');
  const cells = r => {
    if (!single) return raidMedianCell(r.qiandao) + raidMedianCell(r.local) + (showGI ? raidMedianCell(r.public) : '');
    const q = r[group];
    return raidMedianCell(q) + `<td>${count(q.mean)} 金</td><td>${count(q.count ?? q.runs)}</td>`
      + (group !== 'public' ? `<td>${count(q.min)} – ${count(q.max)} 金</td>` : '')
      + (group === 'local' ? `<td>${count(q.recent[0][1])} 金<small class="subnum">${fmt(q.recent[0][0])}</small></td>` : '');
  };
  const message = raidPriceError ? '读取金团记录失败，正在重试。' : raidSync?.error;
  const unavailable = group === 'public' && !showGI && raidSources.public?.ready === false;
  body.innerHTML = `<section class="box rp-list">
    <div class="rp-head">
      <div><h2>金团成交价</h2><span>${count(all.length)} 种装备与信物</span></div>
      ${raidSync ? `<button id="rpUpdate" ${raidSync.running ? 'disabled' : ''}>${icon('sync')}${raidSync.running ? '正在更新…' : '更新网络价格'}</button>` :
        legacy ? '<button id="rpImport">导入公开价格</button><input hidden type="file" id="rpFile" accept=".json">' : ''}
      ${legacy ? `<div class="rp-legacy">${raidSources.qiandao ? '正在使用浏览器保存的公开价格。' : '当前服务不支持网络更新，请导入 data/raid_public.json。'}关闭旧服务并重新运行 ${esc(state.launcher)} 可启用自动更新。</div>` : ''}
      <div class="rp-status">
        ${raidSourceInfo('qiandao','千岛 · 近 4 周','https://qiandao.com/wow-market/raid-prices')}
        <span>本机 BGNext · 近 30 天 · ${count(all.reduce((n,r) => n + (r.local?.count || 0), 0))} 笔</span>
        ${raidSourceInfo('public','GearInsight','https://gearinsight.cn/wow/forever/gprice')}
      </div>
      <div class="pills">${groups.map(([k, label]) => `<button class="pill ${group === k ? 'active' : ''}" data-rp="${k}">${label} ${count(all.filter(r => matches(r, k)).length)}</button>`).join('')}</div>
      <span>按物品 ID 对照，各来源独立统计。点击装备查看明细。${raidSync?.tips ? '更新时同步金脉装备插件，完成后在游戏内输入 /reload。' : ''}</span>
    </div>
    ${message ? `<p class="note">${esc(message)}</p>` : ''}
    ${rows.length ? `<div class="tablewrap"><table class="db-table"><thead><tr>
      <th>装备 / 信物</th>${header}<th>掉落来源</th>
      </tr></thead><tbody>${rows.slice((dbPg - 1) * per, dbPg * per).map(r => `<tr tabindex="0" data-db-open="item:${r.id}" data-tt-item="${r.id}">
          <td><div class="item">${dbIcon(r)}<div><div class="name q${r.quality}">${esc(r.name)}</div><small>${esc(r.slot)} · #${r.id}</small></div></div></td>
          ${cells(r)}
          <td class="rp-source">${esc(r.source || '—')}</td>
        </tr>`).join('')}</tbody></table></div>${dbPagination(rows.length, dbPg, per)}` :
      empty(unavailable ? 'GearInsight 公开场次不足，暂未发布单件价格' : raidPriceRevision === null || raidSync?.running ? '正在读取金团记录…' :
        dbQuery ? '没有匹配的装备，试试物品 ID 或首领名' : group === 'local' ? '暂无本机成交。使用 BGNext 自动拍卖后，输入 /reload 写入存档。' : '当前分组暂无可用成交价')}
  </section>`;
  body.querySelectorAll('[data-rp]').forEach(b => b.onclick = () => {
    dbFilters.rp = b.dataset.rp;
    if (!dbFilters.rp) delete dbFilters.rp;
    dbPg = 1;
    dbSort = '';
    dbDesc = true;
    syncHash('push');
    loadDbContent();
  });
  if ($('rpUpdate')) $('rpUpdate').onclick = updateRaidPrices;
  if ($('rpImport')) {
    $('rpImport').onclick = () => $('rpFile').click();
    $('rpFile').onchange = e => importRaidExport(e.target.files[0]);
  }
}

// Raid guides are independent of loot filters. A build is optional for every assignment.
let raidCatalog;
const RAID_ROLES = {tank: '坦克', heal: '治疗', melee: '近战', ranged: '远程'};

function openRaidGuide(raid, boss) {
  const current = typeof chData !== 'undefined' && chData?.profile;
  const filters = {raid, boss};
  if (dbFilters.dclass) {
    Object.assign(filters, {dclass: dbFilters.dclass, dspec: dbFilters.dspec});
  } else if (current && dbTab !== 'raids') {
    Object.assign(filters, {dclass: current.cls, dspec: current.activeSpec});
  }
  switchDbTab('raids', {filters, q: ''});
}

async function loadRaidGuide(tok, body) {
  if (!raidCatalog) body.innerHTML = `<div class="box">${empty('正在读取团本攻略…')}</div>`;
  try {
    if (!raidCatalog) raidCatalog = (await api('db/raids', {})).raids;
    if (tok === dbTok && page === 'db') renderRaidGuide(body);
  } catch (err) {
    if (tok === dbTok) body.innerHTML = `<div class="box">${empty('团本攻略加载失败 · ' + esc(err.message))}</div>`;
  }
}

function raidAssignments(boss, classes, cls, spec) {
  const bar = `<div class="gh-cls-bar">
    <button class="gh-cls-btn ${cls ? '' : 'active'}" data-rg-class="" aria-pressed="${!cls}">全团</button>
    ${classes.map(c => `<button class="gh-cls-btn ${c === cls ? 'active' : ''}" style="--cc:${esc(c.color)}"
      data-rg-class="${esc(c.id)}" aria-pressed="${c === cls}"><i></i>${esc(c.name)}</button>`).join('')}
    </div>`;
  if (!cls) return bar + `<div class="rg-grid">${Object.entries(RAID_ROLES).map(([role, label]) =>
    `<div class="rg-duty rg-${role}"><strong>${label}</strong><p>${esc(boss.roles[role])}</p></div>`).join('')}</div>`;

  const jobs = boss.jobs[cls.id];
  const utility = boss.utility[cls.id];
  const choices = spec ? [spec] : cls.specs;
  return bar + `<div class="gh-specs">
    <button class="gh-spec-btn ${spec ? '' : 'active'}" data-rg-spec="" aria-pressed="${!spec}">全部天赋</button>
    ${cls.specs.map(s => `<button class="gh-spec-btn ${s === spec ? 'active' : ''}" data-rg-spec="${esc(s.id)}"
      aria-pressed="${s === spec}">${esc(s.name)} · ${RAID_ROLES[jobs[s.id].role]}</button>`).join('')}
    </div>
    ${utility ? `<p class="rg-utility"><b style="color:${esc(cls.color)}">${esc(cls.name)}优先处理</b>${esc(utility)}</p>` : ''}
    <div class="rg-grid">${choices.map(s => {
      const {role, task, build} = jobs[s.id];
      return `<div class="rg-duty rg-${role}">
        <strong>${esc(s.name)}${esc(cls.name)} · ${RAID_ROLES[role]}</strong>
        <p>${esc(boss.roles[role])}</p><p class="rg-task">${esc(task)}</p>
        ${build?.gif2 ? `<button class="rg-build" data-rg-build="${esc(s.id)}" title="在天赋大厅查看此配点">
          WCL 配点 ${esc(build.pts.join('/'))} <small>${esc(build.count)}/${esc(build.total)} 份样本</small> ↗</button>` : ''}
      </div>`;
    }).join('')}</div>`;
}

function raidDetails(raid, boss) {
  const list = (title, rows) => rows.length ? `<div><h3>${title}</h3><ul>${rows.map(s => `<li>${esc(s)}</li>`).join('')}</ul></div>` : '';
  const link = boss.reference || raid.reference;
  return `<section class="box rg-details" id="rgDetails">
    <h2>详细攻略</h2>
    ${boss.overview ? `<p>${esc(boss.overview)}</p>` : ''}
    ${boss.phases.map(([title, hp, text]) => `<div class="rg-phase"><b>${esc(title)}</b> <small>${esc(hp)}</small><p>${esc(text)}</p></div>`).join('')}
    ${boss.prep.length || boss.wipe.length ? `<div class="rg-grid rg-notes">${list('开怪准备', boss.prep)}${list('常见灭团原因', boss.wipe)}</div>` : ''}
    <h3>技能与应对</h3>
    ${boss.skills.length ? boss.skills.map(([name, desc, response]) => `<div class="rg-skill">
      <b>${esc(name)}</b><div>${esc(desc)}${response ? `<p>${esc(response)}</p>` : ''}</div></div>`).join('') :
      '<p class="muted">本地 DungeonsForever 暂无这场战斗的技能记录，请参考上方重点和分工。</p>'}
    <div class="rg-source">无限服 · 本地 DungeonsForever 机制资料 · 分工为建议，请按团队安排调整。WCL 仅提供配点样本。
      <a href="${esc(link)}" target="_blank" rel="noopener noreferrer">${boss.reference ? 'ForG 首领实战参考' : '查看团本参考'} ↗</a></div>
  </section>`;
}

function renderRaidGuide(body, mode = 'replace') {
  const raid = raidCatalog.find(r => r.id === dbFilters.raid) || raidCatalog[0];
  const bosses = raid.bosses;
  const idx = Math.max(0, bosses.findIndex(b => String(b.id) === dbFilters.boss || b.name === dbFilters.boss));
  const boss = bosses[idx];
  const classes = dbOverview.dungeonClasses;
  const cls = classes.find(c => c.id === dbFilters.dclass);
  const spec = cls?.specs.find(s => s.id === dbFilters.dspec);
  dbFilters = {raid: raid.id, boss: String(boss.id), dclass: cls?.id, dspec: spec?.id};
  syncHash(mode);
  if ($('dbOmniReset')) $('dbOmniReset').hidden = false;
  const num = i => String(i + 1).padStart(2, '0');
  const picker = `<select id="rgPicker" aria-label="选择首领">${bosses.map((b,i) =>
    `<option value="${b.id}" ${i === idx ? 'selected' : ''}>${num(i)} · ${esc(b.name)}${b.optional ? '（隐藏）' : ''}</option>`).join('')}</select>`;
  body.innerHTML = `<div class="rg">
    <div class="rg-raids">${raidCatalog.map(r => `<button data-rg-raid="${esc(r.id)}" aria-pressed="${r === raid}">
      <b>${esc(r.name)}</b><small>${r.size} 人 · ${r.bosses.length} 首领</small></button>`).join('')}
    </div>
    <div class="rg-intro"><span>${esc(raid.intro)}</span><button class="plain" data-rg-loot>查看团本掉落 →</button></div>
    <div class="rg-layout">
      <div class="box rg-directory" aria-label="首领目录">
        ${bosses.map((b,i) => `<button data-rg-boss="${b.id}" aria-pressed="${i === idx}">
          <span>${num(i)}</span><div>${esc(b.name)}<small>${esc(b.theme)}</small></div></button>`).join('')}
      </div>
      <div class="rg-main">
        ${picker}
        <section class="box rg-quick">
          <div class="rg-row">
            <div class="rg-heading"><h2>${esc(boss.name)}</h2><span>${esc(boss.theme)}</span></div>
            <div class="rg-links"><button data-rg-copy>复制重点</button><button data-rg-more>详细攻略 ↓</button></div>
          </div>
          ${boss.provisional ? `<p class="rg-warning">${boss.optional ? '可选隐藏首领 · ' : ''}资料尚不完整，下方打法为预案，请以实战为准。</p>` : ''}
          <ol>${boss.calls.map((s,i) => `<li><b>${i+1}</b>${esc(s)}</li>`).join('')}</ol>
        </section>
        <section class="box rg-jobs">
          <div class="rg-row"><h2>职业与天赋分工</h2><div class="rg-links"><button class="rg-open" data-db-tab="supplies">团本物资 ${icon('go')}</button><button data-rg-duty>复制分工</button></div></div>
          ${raidAssignments(boss, classes, cls, spec)}
        </section>
        ${raidDetails(raid, boss)}
        <div class="rg-row rg-next">
          ${idx ? `<button data-rg-boss="${bosses[idx-1].id}">← ${esc(bosses[idx-1].name)}</button>` : ''}
          <button class="plain" data-rg-top>返回重点 ↑</button>
          ${idx+1 < bosses.length ? `<button data-rg-boss="${bosses[idx+1].id}">${esc(bosses[idx+1].name)} →</button>` : ''}
        </div>
      </div>
    </div>
  </div>`;

  const root = body.querySelector('.rg');
  function change(update, top = false) {
    Object.assign(dbFilters, update);
    renderRaidGuide(body, 'push');
    if (top && body.getBoundingClientRect().top < 0) body.scrollIntoView({block:'start'});
  }
  root.querySelector('#rgPicker').onchange = e => change({boss: e.target.value});
  root.onclick = e => {
    const btn = e.target.closest('button');
    if (!btn || btn.getAttribute('aria-pressed') === 'true') return;
    const data = btn.dataset;
    if (data.rgRaid) change({raid:data.rgRaid, boss:''}, true);
    else if (data.rgBoss) change({boss:data.rgBoss}, true);
    else if ('rgClass' in data) change({dclass:data.rgClass, dspec:''});
    else if ('rgSpec' in data) change({dspec:data.rgSpec});
    else if ('rgMore' in data) $('rgDetails').scrollIntoView();
    else if ('rgTop' in data) body.scrollIntoView();
    else if ('rgLoot' in data) {
      dbTab = 'dungeons';
      dbFilters = {dclass:cls?.id, dspec:spec?.id};
      openDbEntity('dungeon', raid.id);
    } else if (data.rgBuild) {
      openTalentHall(cls.id, data.rgBuild, boss.jobs[cls.id][data.rgBuild].build.gif2);
    } else if ('rgCopy' in data || 'rgDuty' in data) {
      const lines = [`【${raid.name} · ${boss.name}】${boss.provisional ? '预案，请以实战为准' : ''}`];
      if ('rgCopy' in data) lines.push(...boss.calls.map((s,i) => `${i+1}. ${s}`));
      else {
        const utility = root.querySelector('.rg-utility');
        if (utility) lines.push(utility.innerText.replace('优先处理', '优先处理 · '));
        for (const card of root.querySelectorAll('.rg-duty')) {
          lines.push([...card.querySelectorAll('strong,p')].map(x => x.textContent).join(' · '));
        }
      }
      copyText(lines.join('\n'), '已复制首领' + ('rgCopy' in data ? '重点' : '分工'), boss.name);
    }
  };
}

document.addEventListener('click', e => {
  const btn = e.target.closest('#db [data-raid-open]');
  if (!btn) return;
  openRaidGuide(btn.dataset.raidOpen, btn.dataset.raidBoss);
  window.scrollTo({top:0});
});

// Infinite level 60. Categories follow DungeonsForeverClass RaidConsumablesUI;
// item IDs, effects and reagents were checked against the local game catalog.
// Within a core row the first entry is suggested, the rest are alternatives.
const RAID_SUPPLY_COLS = ['合剂', '食物', '常驻药剂', '武器处理', '战斗药水'];
const RAID_SUPPLY_KITS = {
  strength: [[274274,274273,13510], [20452,13934], [250351,13452], [12404,12643,18262], [250943]],
  agility: [[274274,274273,13510], [250072,250069,13934], [13452,250328], [18262,12404,12643], [250943]],
  tank: [[13510,13513], [21023,250081,20452], [250329,13445,250335], [12404,12643,18262], [13455,13446]],
  caster: [[13512,274273,13511], [13935,13933], [13454,250337], [20749,20750], [250937,13444]],
  healer: [[13511,13510], [249870], [250333,250338,250337], [20748,20749], [13444,250949]],
};

// Explicit spec choices keep weapon types and class resources out of unrelated kits.
const RAID_SUPPLY_SPECS = {
  WARRIOR: {
    Arms: ['strength','双手剑、斧用磨刀石，锤用平衡石。开爆发前确认怒气余量。',{4:[13442,250943]}],
    Fury: ['strength','双持按两把武器分别备石头。主手需要风怒时先留出临时附魔位。',{3:[18262,12404,12643],4:[13442,250943]}],
    Protection: ['tank','物理尖刺前用石盾，魔法伤害改带对应防护药水。需要仇恨时再考虑输出向食物。'],
  },
  PALADIN: {
    Holy: ['healer','长战优先回蓝，短时间集中治疗可换巫师油和修补药水。'],
    Protection: ['tank','群拉优先保证生存。仇恨吃紧可选巫师油，长战留法力药水。',{3:[20749,20748],4:[13455,13444]}],
    Retribution: ['strength','按双手武器类型选磨刀石或平衡石。需要频繁补祝福时留意法力。',{4:[250943,13444]}],
  },
  HUNTER: {
    BeastMastery: ['agility','检查宠物快乐度，带宠物能吃的口粮。按远程武器选箭或子弹。',{3:[],4:[250943,13444]}],
    Marksmanship: ['agility','长战备足弹药和回蓝，近战武器磨刀石不作为远程射击必需品。',{3:[],4:[250943,13444]}],
    Survival: ['agility','需要持续放陷阱时预留法力。只有采用近战打法时才考虑磨刀石。',{3:[],4:[250943,13444]}],
  },
  ROGUE: {
    Assassination: ['agility','按毒药天赋和首领免疫情况涂毒，每只手单独决定。留蓟叶茶补能量。',{3:[20844,8928,12404]}],
    Combat: ['agility','主副手分别选择毒药或磨刀石。主手吃风怒时别覆盖临时附魔。',{3:[8928,20844,18262]}],
    Subtlety: ['agility','补足消失用的闪光粉。对免疫毒药的目标可换磨刀石。',{3:[8928,20844,12404]}],
  },
  PRIEST: {
    Discipline: ['healer','负责持续护盾和驱散时优先保证法力续航，按分工准备祷言材料。'],
    Holy: ['healer','集中团疗阶段可用修补药水。长战改选法力药水。',{4:[250949,13444]}],
    Shadow: ['caster','暗影法术占比高时可选暗影之力。需要转治疗时保留法力药水。',{2:[9264,13454,250337]}],
  },
  SHAMAN: {
    Elemental: ['caster','闪电系为主可选自然能量药剂。多系输出可换通用法伤。',{2:[250343,13454,250337]}],
    Enhancement: ['strength','优先使用自身武器强化，避免被武器油或磨刀石覆盖。',{3:[],4:[250943,13444]}],
    Restoration: ['healer','图腾、净化和治疗都需要法力。持续团疗优先准备回蓝。'],
  },
  MAGE: {
    Arcane: ['caster','持续施法优先法力药水，准备法力红宝石。法杖注入卷轴与油按武器选择。',{3:[20749,277502],4:[13444,250937]}],
    Fire: ['caster','火焰爆发时用法伤药水。奥妮克希亚本体免疫火焰，改用通用法伤并切换输出法术。',{2:[13454,250337,6373],3:[20749,277500]}],
    Frost: ['caster','优先通用法伤，冰霜之力可作低成本替代。使用法杖时也可考虑冰霜注入。',{2:[13454,250337,17708],3:[20749,277501]}],
  },
  WARLOCK: {
    Affliction: ['caster','主要依靠暗影持续伤害时选暗影之力。血量危险时避免用符文换蓝。',{2:[9264,13454,250337]}],
    Demonology: ['caster','进本前准备灵魂碎片，给召唤恶魔、拉人和发治疗石留余量。',{2:[13454,9264,250337]}],
    Destruction: ['caster','火焰和暗影混合输出优先通用法伤。火焰免疫战斗改用暗影方案。',{2:[13454,9264,6373]}],
  },
  DRUID: {
    Balance: ['caster','愤怒为主可换自然能量药剂。星火术为主优先通用法伤。',{2:[13454,250343,250337]}],
    Feral: ['agility','猫形态优先敏捷和攻强。武器临时强化按实际形态收益选用，给战复预留法力。',{3:[]}],
    Guardian: ['tank','熊形态先堆生命和护甲。主要承受魔法伤害时把石盾换成对应防护药水。',{3:[]}],
    Restoration: ['healer','持续治疗重视回蓝，保留复生材料和足够的战复法力。'],
  },
};

const RAID_SUPPLY_REAGENTS = {
  WARRIOR: [12451,12460],
  PALADIN: [21177,17033],
  HUNTER: [18042,15997],
  ROGUE: [7676,5140,5530],
  PRIEST: [17029],
  SHAMAN: [17030],
  MAGE: [8008,17020,17032],
  WARLOCK: [6265,5565],
  DRUID: [17026,17038],
};
const RAID_SUPPLY_USE = {
  5140:'消失', 5530:'致盲', 5565:'需要召唤地狱火时', 6265:'拉人、治疗石与灵魂石',
  8008:'法师自制，战斗中回蓝', 9421:'开打前向术士领取', 17020:'奥术光辉',
  17026:'高级野性赐福', 17029:'高级祷言', 17030:'萨满复生', 17032:'开启传送门',
  17033:'神圣干涉', 17038:'高级战复', 21177:'强效祝福', 18042:'弓或弩', 15997:'枪械',
  10646:'工程学，范围伤害且会自伤', 13442:'战士补怒，力量提高 60 点，持续 20 秒',
  277502:'仅法杖，爆击提高 1%，持续 1 小时', 14530:'急救，安全空档使用',
  274274:'耐力 +30，限定区域额外爆击 +2%，持续 2 小时',
  274273:'耐力 +30，限定区域额外命中 +2%，持续 2 小时',
};
const RAID_PROTECTION = [13457,13458,13456,13459,13461,13460,5634,9030,3387,10646];

function raidSupplyPlan(c, s) {
  const [kit, note, replace = {}] = RAID_SUPPLY_SPECS[c.id][s.id];
  const rows = RAID_SUPPLY_KITS[kit].map((ids,i) => [RAID_SUPPLY_COLS[i], replace[i] ?? ids]);
  const mana = !['WARRIOR','ROGUE'].includes(c.id);
  const physical = kit === 'strength' || kit === 'agility';
  const extra = kit === 'tank' ? [21151,9088,20079] : physical
    ? (c.id === 'HUNTER' ? [12460,8412] : [12451,12460,12217,12820])
    : [20520,12662,20079];
  const groups = rows.filter(([,ids]) => ids.length);
  if (mana && !['Feral','Guardian'].includes(s.id)) groups.push(['回蓝药剂',[250341,20007]]);
  const included = new Set(groups.flatMap(([,ids]) => ids));
  const support = [
    [c.id === 'HUNTER' ? '弹药按武器二选一' : '职业准备', RAID_SUPPLY_REAGENTS[c.id]],
    ['恢复与急救', [9421,13446,14530,...(mana ? [13444,8079] : [])]],
    ['按需强化',extra],
    ['首领机制与工程',RAID_PROTECTION],
  ].map(([title,ids]) => [title, ids.filter(id => {
    if (included.has(id)) return false;
    included.add(id);
    return true;
  })]).filter(([,ids]) => ids.length);
  const weaponNote = {HUNTER:'弓弩用箭，枪用弹',SHAMAN:'自身武器强化',DRUID:'按形态选用'}[c.id];
  return {c,s,note,rows,groups,support,weaponNote};
}

async function loadRaidSupplies(tok, body) {
  const classes = dbOverview.dungeonClasses;
  const plans = classes.flatMap(c => c.specs.map(s => raidSupplyPlan(c,s)));
  const ids = [...new Set(plans.flatMap(p => [...p.groups,...p.support].flatMap(([,ids]) => ids)))];
  body.innerHTML = `<div class="box">${empty('正在核对物资和当前快照价格…')}</div>`;
  try {
    // gear/resolve also returns consumable effects and quotes, up to 60 items per call.
    const requests = [];
    for (let i = 0; i < ids.length; i += 60) {
      requests.push(api('gear/resolve', dbApiArgs({ids: ids.slice(i,i+60).join(',')})));
    }
    const data = await Promise.all(requests);
    if (tok !== dbTok || page !== 'db') return;
    renderRaidSupplies(body, classes, plans, Object.assign({}, ...data.map(r => r.items)));
  } catch (err) {
    if (tok === dbTok) body.innerHTML = `<div class="box">${empty('物资加载失败 · ' + esc(err.message))}</div>`;
  }
}

function raidSupplyEffect(it) {
  if (RAID_SUPPLY_USE[it.id]) return RAID_SUPPLY_USE[it.id];
  const effect = it.effects?.find(([when]) => when === '使用')?.[1] || '';
  return effect.replace(/\$@spelldesc\d+/g,'').split('进食充分的效果，').pop()
    .split('你在同一时间')[0].replace(/。$/,'');
}

const raidSupplyChoices = new Map();
function renderRaidSupplies(body, classes, plans, catalog) {
  const c = classes.find(x => x.id === dbFilters.dclass);
  const p = c && (plans.find(x => x.c === c && x.s.id === dbFilters.dspec) || plans.find(x => x.c === c));
  const title = p ? c.name + ' · ' + p.s.name : '全职业速查';
  const key = p && c.id + '/' + p.s.id;
  const saved = raidSupplyChoices.get(key);
  const item = id => catalog[id] || {id, name: '物品 #' + id};
  const name = id => item(id).name;
  const link = (id, detail = false) => {
    const it = item(id);
    return `<button class="rs-item" data-db-open="item:${id}" data-tt-item="${id}">
      ${dbIcon(it,true)}<span>${esc(it.name)}${detail ? `<small>${esc(raidSupplyEffect(it))}</small>` : ''}</span></button>`;
  };
  const classBar = [null,...classes].map(x => `<button class="gh-cls-btn ${(c || null) === x ? 'active' : ''}"
    style="--cc:${esc(x?.color || '#edbb70')}" data-rs-class="${x?.id || ''}" aria-pressed="${(c || null) === x}">
      ${x ? '<i></i>' : ''}${esc(x?.name || '全职业')}</button>`).join('');
  const specs = p ? `<div class="gh-specs">${c.specs.map(s => `<button data-rs-spec="${s.id}"
    aria-pressed="${s === p.s}" class="gh-spec-btn ${s === p.s ? 'active' : ''}">${esc(s.name)}
    <span class="gh-role-tag">${GH_ROLE_ZH[s.role]}</span></button>`).join('')}</div>` : '';
  const head = `<section class="box rs-head">
    <div class="rg-row"><h2>团本物资 <small>无限服 · 60 级 · ${classes.length} 职业 / ${plans.length} 天赋</small></h2>
      <button data-rs-copy>${icon('copy')}${p ? '复制本天赋清单' : '复制全职业速查'}</button></div>
    <div class="gh-cls-bar">${classBar}</div>${specs}
    <p>${p ? '主清单每类推荐一种，随身物资按需勾选。食物至少吃满 10 秒，合剂死亡后保留。' :
      '下表列出每个天赋的常用选择。点击天赋查看替代品、职业材料和防护药水，点击物品查看详情。'}
    自然侵攻和自然精准合剂的额外爆击或命中只在海加尔山、海加尔峰和深穴生效。</p>
  </section>`;
  const summary = () => `<section class="box rs-summary">
    <div class="rs-grid rs-columns"><span>职业 / 天赋</span>${RAID_SUPPLY_COLS.map(k => `<span>${k}</span>`).join('')}</div>
    ${plans.map(plan => `<div class="rs-grid rs-line" style="--cc:${esc(plan.c.color)}">
      <button data-rs-class="${plan.c.id}" data-rs-spec="${plan.s.id}" class="rs-open">
        <b>${esc(plan.c.name)}</b> ${esc(plan.s.name)}${icon('go')}</button>
      ${plan.rows.map(([k,ids]) => `<div data-label="${k}">${ids.length ? link(ids[0]) : '<small>' + esc(plan.weaponNote) + '</small>'}</div>`).join('')}
    </div>`).join('')}</section>`;
  const choice = (id, idx, primary) => {
    const it = item(id);
    return `<div class="rs-choice">
      <input type="${idx == null ? 'checkbox' : 'radio'}" name="rs-${idx}" value="${id}" ${(saved?.has(id) ?? primary) ? 'checked' : ''} aria-label="选用${esc(it.name)}">
      ${link(id,true)}<span class="rs-price">${it.ahLow ? cash(it.ahLow) : '无报价'}</span></div>`;
  };
  const detail = () => `<div class="rs-layout">
    <section class="box rs-kit"><div class="rg-row"><h2 style="color:${esc(c.color)}">${esc(title)}</h2>
      <span class="muted">拍卖行最低单价</span></div>
      <p class="rg-utility">${esc(p.note)}</p>
      ${p.groups.map(([k,ids],idx) => `<div class="rs-group"><h3>${k}</h3>
        ${ids.map((id,i) => choice(id,idx,i === 0)).join('')}</div>`).join('')}
    </section>
    <aside class="box rs-kit">
      <div class="rg-row"><h2>随身物资</h2><small class="muted">按需勾选</small></div>
      <p class="rs-tip">用药前确认共享冷却。防护药水按首领伤害类型选带，同属性增益避免重复购买。武器油、毒药、磨刀石和武器强化按每只手分别取舍。</p>
      ${p.support.map(([k,ids]) => `<div class="rs-group"><h3>${k}</h3>${ids.map(id => choice(id,null,false)).join('')}</div>`).join('')}
    </aside>
  </div>
  <section class="box rs-footer"><div><b id="rsTotal"></b><small>按每种 1 件的快照最低价估算。导入串仅含有报价的已选物品，不预填采购数量。</small></div>
    <div class="rg-links"><button data-rs-selected>${icon('copy')}复制已选</button><button class="gold" id="rsAuction">复制 Auctionator 清单</button></div>
  </section>`;
  body.innerHTML = `<div class="rg rs">${head}${p ? detail() : summary()}
    <p class="rs-source">参考本地 DungeonsForeverClass 团本预设和无限服物品、法术数据。清单为备战建议，按团队要求和实际打法调整。</p></div>`;
  const root = body.querySelector('.rs');
  const selected = () => [...root.querySelectorAll('input:checked')].map(el => item(+el.value));
  const quoted = chosen => chosen.filter(it => it.ahLow > 0);
  function update() {
    const chosen = selected(), priced = quoted(chosen);
    $('rsTotal').textContent = `已选 ${chosen.length} 种 · ${priced.length} 种有报价 · 合计 ${exact(priced.reduce((sum,it) => sum + it.ahLow,0))}`;
    $('rsAuction').disabled = !priced.length;
  }
  if (p) {
    update();
    root.onchange = event => {
      if (c.id === 'HUNTER' && event.target.checked && ['18042','15997'].includes(event.target.value)) {
        root.querySelector(`input[value="${event.target.value === '18042' ? '15997' : '18042'}"]`).checked = false;
      }
      raidSupplyChoices.set(key, new Set(selected().map(it => it.id)));
      update();
    };
  }
  root.onclick = event => {
    const b = event.target.closest('button');
    if (!b || b.getAttribute('aria-pressed') === 'true') return;
    const d = b.dataset;
    if (d.rsClass != null || d.rsSpec) {
      const cls = classes.find(x => x.id === (d.rsClass ?? c?.id));
      dbFilters = cls ? {dclass:cls.id, dspec:d.rsSpec || cls.specs[0].id} : {};
      syncHash('push');
      $('dbOmniReset').hidden = !cls;
      renderRaidSupplies(body, classes, plans, catalog);
      if (body.getBoundingClientRect().top < 0) body.scrollIntoView({block:'start'});
    } else if ('rsCopy' in d) {
      const lines = p ? [p.note,...p.groups.map(([k,ids]) => k + '：' + ids.map(name).join(' 或 ')),
        ...p.support.map(([k,ids]) => k + '（按需）：' + ids.map(name).join('、'))]
        : plans.map(plan => `${plan.c.name} · ${plan.s.name}｜${plan.rows.map(([k,ids]) => k + ' ' + (ids.length ? name(ids[0]) : plan.weaponNote)).join('｜')}`);
      copyText(['团本物资 · ' + title, ...lines].join('\n'), '已复制团本物资', title);
    } else if ('rsSelected' in d) {
      copyText([title,...selected().map(it => it.name)].join('\n'), '已复制已选物资', title);
    } else if (b.id === 'rsAuction') {
      const out = auctionatorString('金脉-团本-' + c.name + p.s.name, quoted(selected()));
      copyText(out.text, `已复制 ${out.count} 种物资的搜索清单`, 'Auctionator 团本物资');
    }
  };
}
