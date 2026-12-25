'use strict';

let chTab = 'overview';       // 'overview' | 'assistant' | 'gold' | 'upgrades' | 'inventory' | 'details' | 'addon'
let chActiveId = '';          // saved profile id
let chData = null;            // latest /api/char/analyze response
let chAstData = null;         // latest /api/char/assistant response
let chAstHours = 2;           // planned online hours
let chAstGoal = 'balanced';   // 'gold' | 'gear' | 'balanced'
let chAstStyle = 'any';       // 'any' | 'solo' | 'group'
let chAstUseCash = true;      // allow spending cash on enchants/AH gear
let chAstDaysWk = 5;          // active days/week for roadmap forecast
let chAstBusy = false;
let chAstErr = '';
let chAstTok = 0;
let chAstDone = new Set();    // checked-off timeline blocks for this session
let chSpecOverride = '';
let chStageOverride = '';
let chInvFilter = 'all';      // 'all' | 'bag' | 'bank' | 'mail' | 'ah' | 'sellAh' | 'vendor' | 'junk'
let chInvQuery = '';
let chAddonInfo = null;
let chLoading = false;
let chError = '';
let chTok = 0;
let ch3dViewer = null;
let chLastMarketKey = '';

const CH_TABS = [
  ['overview', '综合总览 & 冷却'],
  ['assistant', '个人助手规划'],
  ['gold', '赚金推荐'],
  ['upgrades', '装备提升推荐'],
  ['inventory', '背包 / 仓库 / 拍卖'],
  ['details', '属性 · 专业 · 声望'],
  ['addon', '插件下载与导入'],
];

const CH_STAGE_LABELS = {
  p1: 'P1 团本毕业', pre: '60级 团本前', lv50: '50级', lv40: '40级', lv30: '30级', lv20: '20级',
};

function chProfiles() {
  const arr = stored('charProfiles', []);
  return Array.isArray(arr) ? arr : [];
}

function chSaveProfiles(list) {
  save('charProfiles', list.slice(0, 40));
}

function chDispose3D() {
  if (ch3dViewer) {
    try { ch3dViewer.dispose(); } catch {}
    ch3dViewer = null;
  }
}

function chFmtRem(sec) {
  const s = Math.max(0, Math.round(sec || 0));
  if (s <= 0) return '已就绪';
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d > 0) return `${d}天 ${h}小时`;
  if (h > 0) return `${h}小时 ${m}分`;
  return `${Math.max(1, m)}分钟`;
}

function chFmtPlayed(sec) {
  if (!sec || sec <= 0) return '未记录（游戏内输入 /played 可缓存）';
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  return d > 0 ? `${d} 天 ${h} 小时` : `${h} 小时`;
}

function chMarketSig() {
  return snap ? `${snap.key}:${snap.observedAt}` : '';
}

async function chFetchAddonInfo() {
  if (chAddonInfo) return chAddonInfo;
  try {
    chAddonInfo = await api('char/addon-info');
  } catch {
    chAddonInfo = {
      targetDir: '_forever_/Interface/AddOns/GoldveinSync',
      downloadUrl: '/api/char/download-addon',
    };
  }
  return chAddonInfo;
}

async function chAnalyzeRaw(raw, opts = {}) {
  const tok = ++chTok;
  chLoading = true;
  chError = '';
  const payload = {
    raw,
    spec: opts.spec ?? chSpecOverride,
    stage: opts.stage ?? chStageOverride,
    cfg: typeof cfg === 'object' ? cfg : {},
  };
  if (typeof snap !== 'undefined' && snap) {
    payload.key = snap.key;
    payload.ts = snap.observedAt;
  }
  try {
    const resp = await fetch('/api/char/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Goldvein-Prefs': '1' },
      body: JSON.stringify(payload),
    });
    const res = await resp.json().catch(() => ({}));
    if (!resp.ok) throw Error(res.error || '角色数据解析失败');
    if (tok !== chTok) return null;
    chData = res;
    chAstData = null;
    chAstDone.clear();
    chLastMarketKey = chMarketSig();
    chSpecOverride = res.profile.activeSpec;
    chStageOverride = res.profile.activeStage;
    chLoading = false;

    // Persist or update saved character profile
    const p = res.profile;
    const cid = `${p.realm}-${p.name}`;
    if (opts.persist !== false && typeof raw === 'string') {
      const list = chProfiles().filter(x => x.id !== cid);
      list.unshift({
        id: cid,
        name: p.name,
        realm: p.realm,
        cls: p.cls,
        classColor: p.classColor,
        lvl: p.lvl,
        spec: p.activeSpec,
        specName: p.activeSpecName,
        gold: p.gold,
        readyCds: res.cooldowns.readyCount,
        importedAt: Math.floor(Date.now() / 1000),
        raw: raw.trim(),
      });
      chSaveProfiles(list);
      chActiveId = cid;
    } else {
      // Keep roster badge (readyCds) fresh when re-analyzing an already saved profile
      const list = chProfiles();
      const idx = list.findIndex(x => x.id === cid);
      if (idx >= 0 && list[idx].readyCds !== res.cooldowns.readyCount) {
        list[idx] = { ...list[idx], readyCds: res.cooldowns.readyCount };
        chSaveProfiles(list);
      }
    }
    return res;
  } catch (e) {
    if (tok === chTok) {
      chLoading = false;
      chError = e.message || '解析失败';
    }
    throw e;
  }
}

async function chFetchAssistant(force = false) {
  const activeProf = chProfiles().find(x => x.id === chActiveId);
  if (!activeProf) return null;
  if (!force && chAstData && chAstData._sig === `${chActiveId}:${chMarketSig()}:${chSpecOverride}:${chStageOverride}:${chAstHours}:${chAstGoal}:${chAstStyle}:${chAstUseCash}:${chAstDaysWk}`) {
    return chAstData;
  }
  const tok = ++chAstTok;
  chAstBusy = true;
  chAstErr = '';
  if (page === 'char' && chTab === 'assistant') chRenderNow(false);
  const payload = {
    raw: activeProf.raw,
    spec: chSpecOverride,
    stage: chStageOverride,
    hours: chAstHours,
    goal: chAstGoal,
    playstyle: chAstStyle,
    useCash: chAstUseCash,
    daysPerWeek: chAstDaysWk,
    cfg: typeof cfg === 'object' ? cfg : {},
  };
  if (typeof snap !== 'undefined' && snap) {
    payload.key = snap.key;
    payload.ts = snap.observedAt;
  }
  try {
    const resp = await fetch('/api/char/assistant', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Goldvein-Prefs': '1' },
      body: JSON.stringify(payload),
    });
    const res = await resp.json().catch(() => ({}));
    if (!resp.ok) throw Error(res.error || '个人助手规划生成失败');
    if (tok !== chAstTok) return null;
    res._sig = `${chActiveId}:${chMarketSig()}:${chSpecOverride}:${chStageOverride}:${chAstHours}:${chAstGoal}:${chAstStyle}:${chAstUseCash}:${chAstDaysWk}`;
    chAstData = res;
    chAstDone.clear();
    chAstBusy = false;
    if (page === 'char' && chTab === 'assistant') chRenderNow(false);
    return res;
  } catch (e) {
    if (tok === chAstTok) {
      chAstBusy = false;
      chAstErr = e.message || '规划失败';
      if (page === 'char' && chTab === 'assistant') chRenderNow(false);
    }
    return null;
  }
}

async function chLoadSample() {
  try {
    toast('正在载入 60 级示例角色…');
    const r = await api('char/sample');
    chSpecOverride = '';
    chStageOverride = '';
    await chAnalyzeRaw(r.code, { persist: true });
    chTab = 'overview';
    renderCharPage();
    syncHash('push');
    toast('已载入示例角色「铁血战魂」，可体验完整赚金与配装分析');
  } catch (e) {
    toast('示例角色载入失败：' + e.message);
  }
}

function chSync3DScene() {
  const canvas = $('ch3dCanvas');
  if (!canvas || !window.Wow3DViewer || !chData) return;
  if (!ch3dViewer || ch3dViewer.canvas !== canvas) {
    chDispose3D();
    ch3dViewer = new window.Wow3DViewer(canvas);
  }
  const ld = $('ch3dLoading');
  if (ld && !ch3dViewer.charData) ld.hidden = false;
  ch3dViewer.setScene(chData.profile.race3d || 'human_m', chData.gear.loadout3d || {}).then(() => {
    if ($('ch3dLoading')) $('ch3dLoading').hidden = true;
  });
}

function openCharPage(tab = '', push = true) {
  if (window.hideWowTooltip) hideWowTooltip();
  if (typeof thHideTip === 'function') thHideTip();
  if (tab && CH_TABS.some(t => t[0] === tab)) chTab = tab;
  if (page !== 'char') {
    if (typeof ghDispose3D === 'function') ghDispose3D();
    page = 'char';
    if (typeof syncNavActive === 'function') syncNavActive('char');
    $('title').textContent = pages.char;
    ['highlights', 'board', 'ledger', 'review', 'trend', 'leveling', 'db', 'gear', 'talents', 'keybinds'].forEach(id => {
      if ($(id)) $(id).hidden = true;
    });
    if ($('char')) $('char').hidden = false;
  }
  if (push) syncHash('push');
  renderCharPage();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function renderCharPage() {
  const host = $('char');
  if (!host) return;
  const profiles = chProfiles();

  // Pick saved profile if none active yet
  if (!chActiveId && profiles.length) chActiveId = profiles[0].id;
  if (chActiveId && !profiles.some(x => x.id === chActiveId)) {
    chActiveId = profiles[0]?.id || '';
  }

  // Trigger initial/refresh analysis when we have an active profile and no data or snapshot changed
  const activeProf = profiles.find(x => x.id === chActiveId);
  const needFetch = activeProf && (!chData || `${chData.profile.realm}-${chData.profile.name}` !== activeProf.id || (chMarketSig() && chLastMarketKey !== chMarketSig()));

  if (chTab === 'addon' && !chAddonInfo) {
    chFetchAddonInfo().then(() => { if (page === 'char' && chTab === 'addon') chRenderNow(); });
  }

  if (needFetch && !chLoading) {
    chRenderNow(true);
    try {
      await chAnalyzeRaw(activeProf.raw, { persist: false });
    } catch {}
    if (page === 'char') {
      if (chTab === 'assistant') await chFetchAssistant(true);
      else chRenderNow(false);
    }
    return;
  }

  if (chTab === 'assistant' && activeProf && chData && !chAstBusy) {
    const wantSig = `${chActiveId}:${chMarketSig()}:${chSpecOverride}:${chStageOverride}:${chAstHours}:${chAstGoal}:${chAstStyle}:${chAstUseCash}:${chAstDaysWk}`;
    if (!chAstData || chAstData._sig !== wantSig) {
      chFetchAssistant(false);
    }
  }

  chRenderNow(false);
}

function chRenderNow(showBusy = false) {
  const host = $('char');
  if (!host) return;
  const profiles = chProfiles();

  // Top Roster Strip
  const rosterHtml = `<div class="box ch-roster">
    <div class="ch-alts">
      ${profiles.length
        ? profiles.map(p => `<button type="button" class="ch-alt-pill ${p.id === chActiveId ? 'active' : ''}" data-ch-select="${esc(p.id)}" style="--cc:${esc(p.classColor || '#edbb70')}">
            <span class="ch-alt-dot"></span>
            <b>${esc(p.name)}</b>
            <span class="ch-alt-lv">Lv.${p.lvl}</span>
            ${p.readyCds > 0 ? `<span class="ch-alt-cd">${p.readyCds} CD就绪</span>` : ''}
            <span class="ch-alt-del" data-ch-del="${esc(p.id)}" title="移除该角色档案" role="button" aria-label="删除">×</span>
          </button>`).join('')
        : '<span class="muted" style="font-size:13px">尚未导入角色 · 使用游戏内 <b>/gv</b> 导出字符串或载入示例角色体验</span>'}
    </div>
    <div class="ch-roster-acts">
      <button type="button" class="gold" data-ch-act="import">${icon('plus')}导入角色字符串</button>
      <button type="button" data-ch-act="sample">载入示例角色</button>
      <a class="ch-link-btn" href="/api/char/download-addon" download="GoldveinSync.zip">${icon('download')}下载插件 (.zip)</a>
    </div>
  </div>`;

  // If no profiles and no data -> Onboarding view
  if (!profiles.length && !chData && chTab !== 'addon') {
    chDispose3D();
    host.innerHTML = rosterHtml + chRenderOnboarding();
    return;
  }

  // Sub-tabs bar
  const readyCdCnt = chData?.cooldowns?.readyCount || 0;
  const upgCnt = chData?.gearRecs?.upgradeCount || 0;
  const tabsHtml = `<div class="ch-tabs">
    ${CH_TABS.map(([id, label]) => {
      let badgeHtml = '';
      if (id === 'overview' && readyCdCnt > 0) badgeHtml = `<span class="ch-cnt">${readyCdCnt}</span>`;
      else if (id === 'assistant') badgeHtml = `<span class="ch-cnt">规划</span>`;
      else if (id === 'gold' && readyCdCnt > 0) badgeHtml = `<span class="ch-cnt">${readyCdCnt} CD</span>`;
      else if (id === 'upgrades' && upgCnt > 0) badgeHtml = `<span class="ch-cnt warn">${upgCnt}</span>`;
      return `<button type="button" class="ch-tab ${chTab === id ? 'active' : ''}" data-ch-tab="${id}">${esc(label)}${badgeHtml}</button>`;
    }).join('')}
  </div>`;

  let bodyHtml = '';
  if (chTab === 'addon') {
    chDispose3D();
    bodyHtml = chRenderAddonGuide();
  } else if (showBusy || chLoading) {
    chDispose3D();
    bodyHtml = `<div class="box">${empty('正在结合当前拍卖行快照与配装库分析角色资产、冷却利润与装备提升…')}</div>`;
  } else if (!chData) {
    chDispose3D();
    bodyHtml = `<div class="box">${empty(chError ? esc(chError) : '请选择或导入角色')}</div>`;
  } else if (chTab === 'overview') {
    bodyHtml = chRenderOverview(chData);
  } else if (chTab === 'assistant') {
    chDispose3D();
    bodyHtml = chRenderAssistant(chData);
  } else if (chTab === 'gold') {
    chDispose3D();
    bodyHtml = chRenderGoldRecs(chData);
  } else if (chTab === 'upgrades') {
    chDispose3D();
    bodyHtml = chRenderGearUpgrades(chData);
  } else if (chTab === 'inventory') {
    chDispose3D();
    bodyHtml = chRenderInventory(chData);
  } else if (chTab === 'details') {
    chDispose3D();
    bodyHtml = chRenderDetails(chData);
  }

  host.innerHTML = rosterHtml + tabsHtml + bodyHtml;

  if (chTab === 'overview' && chData && !showBusy && !chLoading) {
    requestAnimationFrame(() => chSync3DScene());
  }
}

// ---------- Onboarding View ----------
function chRenderOnboarding() {
  return `<div class="box ch-onboard">
    <div>
      <h2>导出你的无限服角色，开启全维度赚金 & 提升诊断</h2>
      <p>配套的 <b>GoldveinSync</b> 插件专为魔兽无限服 (1.60.1) 编写，纯原生 API 零依赖。一键把角色身上、背包、银行、邮箱、拍卖行、冷却 CD 与天赋打包为校验字符串导入金脉，系统即刻结合当前实时行情给出精准赚钱与配装建议。</p>
      <div class="ch-steps">
        <div class="ch-step"><span class="ch-step-n">1</span><div><b>安装 GoldveinSync 插件</b><small>点击右上角「下载插件 (.zip)」解压到 <code>_forever_/Interface/AddOns/</code>，已安装可跳过。</small></div></div>
        <div class="ch-step"><span class="ch-step-n">2</span><div><b>游戏内输入 <code>/gv</code> 复制字符串</b><small>建议先打开一次银行、邮箱、拍卖行及各专业窗口（插件自动缓存全部数据），随后输入 <code>/gv</code> 复制 <code>GVCHAR1...</code> 字符串。</small></div></div>
        <div class="ch-step"><span class="ch-step-n">3</span><div><b>粘贴导入，查看赚金与装备提升方案</b><small>支持多小号切换管理，自动监控月布/奥金/军团石/筛盐器冷却、现有材料直接加工、未学高回报图纸与全部位升级路线。</small></div></div>
      </div>
      <div class="ch-cap-chips">
        ${['19 槽装备 + 附魔 + 耐久', '现金 + 邮箱金币 + AH 挂单', '随身背包 + 银行仓库 + 邮箱附件', '月布 / 奥金 / 军团石 / 筛盐器冷却', '实时 C_Traits 天赋 + 专精识别', '主副专业 + 已学配方清单', '战斗属性 + 五抗', '阵营声望 + 团本进度'].map(t => `<span class="ch-cap-chip">✓ ${t}</span>`).join('')}
      </div>
    </div>
    <div class="ch-paste-box">
      <div class="sectiontitle"><h3>粘贴 GVCHAR1 角色导出串</h3><button type="button" class="plain" data-ch-tab="addon">安装教程 ${icon('go')}</button></div>
      <textarea id="chInlineInput" class="ch-textarea" placeholder="粘贴游戏内 /gv 生成的 GVCHAR1.xxxxx.xxxxxx 字符串…"></textarea>
      ${chError ? `<div class="ch-err">${esc(chError)}</div>` : ''}
      <div class="actions" style="margin-top:4px">
        <button type="button" class="gold" data-ch-act="parseInline">立即导入并分析</button>
        <button type="button" data-ch-act="sample">载入 60 级示例角色体验</button>
      </div>
    </div>
  </div>`;
}

// ---------- Tab 1: Overview & Cooldowns ----------
function chEnchantCost(x) {
  if (!x) return '暂无可比较的价格';
  if (x.questId) return x.questCash ? `任务 ${exact(x.questCash)} + 自采` : `任务 · ${esc(x.questName)}`;
  if (!x.cost) return x.materials?.length ? '材料缺价或数量不足' : '暂无报价';
  const source = {ah: '拍卖行', vendor: '商店参考', materials: '材料'}[x.costSource];
  return `${source} ${exact(x.cost)}`;
}

function chEnchantPair(row) {
  const best = row.recEnchant, value = row.valueEnchant;
  const same = value && best.spellId === value.spellId;
  const valueTitle = !value ? '暂无法估价' : same && row.pricedCount > 1 ? '与最佳相同' : value.effect || value.name;
  const label = row.pricedCount < 2 ? '性价比' : row.valueMetric === 'price' ? '低价参考' : '性价比最高';
  return `<button type="button" class="ch-ench-pair" data-ch-enchant="${esc(row.slot)}" aria-label="${esc(row.slotLabel)}附魔方案与材料对比">
    <span class="ch-ench-choice"><small>最佳附魔</small><b>${esc(best.effect || best.name)}</b><span>${chEnchantCost(best)}</span></span>
    <span class="ch-ench-choice value"><small>${label}</small><b>${esc(valueTitle)}</b><span>${!value ? '查看获取途径' : row.pricedCount === 1 ? '仅此款有价 · ' + chEnchantCost(value) : chEnchantCost(value)}</span></span>
  </button>`;
}

function chOpenEnchant(slot) {
  const row = chData?.gearRecs.enchants.items.find(x => x.slot === slot);
  if (!row) return;
  const best = row.recEnchant, value = row.valueEnchant;
  const choices = [best, ...row.altEnchants];
  const link = (type, id, text) => id
    ? `<button type="button" class="plain" data-ench-open="${type}:${id}">${esc(text)}</button>` : esc(text);
  const why = row.pricedCount < 2 ? (value ? '只有一个方案有完整报价，无法比较性价比。' : '没有完整报价，暂不评选性价比。')
    : row.valueMetric === 'points' ? '性价比按每金带来的专精属性分比较。'
    : row.valueMetric === 'pct' ? '特殊效果无法统一折算属性分，性价比参考本专精的选用率与价格之比。'
    : '缺少可比的专精数据，仅展示低价参考。';
  const cards = choices.map(x => {
    const tags = [x === best ? badge('最佳', '#edbb70') : '',
      value?.spellId === x.spellId && row.pricedCount > 1 ? badge(row.valueMetric === 'price' ? '低价参考' : '性价比最高', '#52d9af') : ''].join('');
    const info = [
      x.classPick ? '职业指南推荐' : '',
      x.points ? `属性分 ${count(x.points)}` : '',
      x.pct ? `WCL 选用率 ${x.pct}%` : x.fallback && !x.classPick ? '同职业参考' : '',
      x.cost && x.points && row.valueMetric === 'points' ? `每金 ${count(x.points * 10000 / x.cost)} 分` : ''
    ].filter(Boolean).join(' · ');
    return `<section class="ch-ench-option">
      <div><b>${esc(x.effect || x.name)}</b> ${tags}</div>
      <div class="ch-ench-how">${link('item', x.itemId, x.itemName || x.name)}<strong>${chEnchantCost(x)}</strong></div>
      ${info ? `<small>${esc(info)}</small>` : ''}
      ${x.questId ? `<div>${link('quest', x.questId, '查看任务「' + x.questName + '」')}${x.questFee ? ` · 手续费 ${exact(x.questFee)}` : ''}</div>` : ''}
      ${x.costSource === 'vendor' ? '<small>购买前请确认声望及解锁条件。</small>' : ''}
      ${x.materials?.length ? `<div class="ch-ench-mats">${x.materials.map(m => `<div>${link('item', m.id, m.name)}<span>× ${m.qty}</span><span>${m.bound ? '拾取绑定' : m.cost ? exact(m.cost) : '缺价或缺货'}</span></div>${m.bound && m.source ? `<small>${esc(m.source)}</small>` : ''}`).join('')}</div>` : ''}
    </section>`;
  }).join('');
  dialog(esc(row.slotLabel + '附魔对比'), `<p>${esc(row.itemName)} · ${esc(chData.profile.className)} / ${esc(chData.profile.activeSpecName)}</p>
    ${cards}<p>${why} 候选来自无限服 60 级 WCL 和职业指南。最佳附魔按专精属性权重选出，触发和移动等效果参考实战推荐顺序。材料按当前快照足量计价，不含代工费。${choices.some(x => x.questId) ? '任务费用包含可购买材料和手续费，绑定材料需自行获取。' : ''}</p>`);
  $('popup').querySelectorAll('[data-ench-open]').forEach(btn => {
    btn.onclick = () => {
      $('modal').close();
      const [kind, id] = btn.dataset.enchOpen.split(':');
      openDbEntity(kind, id);
    };
  });
}

function chSpecOptions(p) {
  return p.specs.map(s => opt(s.id, s.name + (s.id === p.detectedSpec ? '（自动识别）' : ''), s.id === p.activeSpec)).join('');
}

function chFmtStatVal(v, isPct) {
  const n = Number(v || 0);
  return isPct ? `${n.toFixed(1)}%` : count(Math.round(n));
}

function chRenderStatAudit(d) {
  const sa = d.statAudit;
  const p = d.profile;
  if (!sa || !sa.available || !(sa.items || []).length) return '';

  const stColor = st => ({ met: '#52d9af', close: '#edbb70', short: '#f18c84', info: '#88b5ff' }[st] || '#88b5ff');
  const stMark = st => ({ met: '✓', close: '◐', short: '✕', info: '·' }[st] || '·');
  const summaryBadge = sa.totalCount > 0
    ? badge(`已达标 ${sa.metCount}/${sa.totalCount}`, stColor(sa.overallStatus))
    : badge('属性优先级', '#edbb70');
  const shortBadge = sa.shortCount > 0 ? badge(`${sa.shortCount} 项未达标`, '#f18c84') : '';
  const metaParts = [];
  if (sa.sampleCount > 0) metaParts.push(`对标 WCL 团本前 ${sa.topN} 均值（${count(sa.sampleCount)} 样本）`);
  if (sa.sourceMeta?.from && sa.sourceMeta?.to) metaParts.push(`${sa.sourceMeta.from} ~ ${sa.sourceMeta.to}`);

  const prioStrip = `<div class="ch-sa-prio">
    <span class="ch-sa-prio-lbl">属性优先级</span>
    <div class="ch-sa-chain">
      ${sa.items.map((it, idx) => {
        const curTxt = chFmtStatVal(it.cur, it.isPct);
        const tgtTxt = it.hasTarget ? chFmtStatVal(it.target, it.isPct) : '—';
        const tip = `${it.name}（优先级 #${it.priority}）：当前 ${curTxt}${it.hasTarget ? ' / 基准 ' + tgtTxt + ' · ' + it.statusLabel : ''}`;
        return `${idx > 0 ? '<span class="ch-sa-arrow" aria-hidden="true">&gt;</span>' : ''}
          <span class="ch-sa-chip st-${esc(it.status)}${it.isCore ? ' is-core' : ''}" title="${esc(tip)}">
            <span class="ch-sa-rank">${it.priority}</span>
            <b>${esc(it.name)}</b>
            <span class="ch-sa-mark">${stMark(it.status)}</span>
          </span>`;
      }).join('')}
    </div>
  </div>`;

  const rowsHtml = sa.items.map(it => {
    const curTxt = chFmtStatVal(it.cur, it.isPct);
    const tgtTxt = it.hasTarget ? chFmtStatVal(it.target, it.isPct) : '';
    const loTxt = it.hasTarget ? chFmtStatVal(it.lo, it.isPct) : '';
    const hiTxt = it.hasTarget ? chFmtStatVal(it.hi, it.isPct) : '';
    const barPct = it.hasTarget ? Math.max(2, Math.min(100, (Math.max(0, it.ratio) / 1.25) * 100)) : 0;
    let deltaHtml = '';
    if (it.hasTarget) {
      const tol = it.isPct ? 0.05 : 0.5;
      if (it.diff > tol) deltaHtml = `<span class="up">超 +${chFmtStatVal(it.diff, it.isPct)}</span>`;
      else if (it.diff < -tol) deltaHtml = `<span class="${it.status === 'short' ? 'down' : 'amber'}">差 ${chFmtStatVal(-it.diff, it.isPct)}</span>`;
      else deltaHtml = `<span class="up">刚好达标</span>`;
    }
    return `<div class="ch-sa-row st-${esc(it.status)}${it.isCore ? ' is-core' : ''}">
      <div class="ch-sa-top">
        <div class="ch-sa-name">
          <span class="ch-sa-idx">P${it.priority}</span>
          <b>${esc(it.name)}</b>
          ${it.isCore ? '<span class="ch-sa-core">核心</span>' : ''}
        </div>
        <span class="ch-sa-pill st-${esc(it.status)}">${stMark(it.status)} ${esc(it.statusLabel)}</span>
      </div>
      ${it.hasTarget ? `<div class="ch-sa-bar" title="蓝线为 WCL 前 ${sa.topN} 名平均值（100% 基准线）">
        <div class="ch-sa-fill st-${esc(it.status)}" style="width:${barPct.toFixed(1)}%"></div>
        <span class="ch-sa-goal"></span>
      </div>
      <div class="ch-sa-nums">
        <span>当前 <b>${curTxt}</b> / 基准 <b class="ch-sa-tgt">${tgtTxt}</b> · ${deltaHtml}</span>
        <span class="muted">前${sa.topN}区间 ${loTxt} ~ ${hiTxt}</span>
      </div>` : `<div class="ch-sa-nums"><span>当前装备合计 <b>${curTxt}</b></span><span class="muted">暂无 60 级团本阈值</span></div>`}
      <div class="ch-sa-desc">${esc(it.desc)}</div>
    </div>`;
  }).join('');

  const conv = sa.conversions;
  const convHtml = conv && (conv.primary || []).length ? `<div class="ch-sa-conv">
    <div class="ch-sa-conv-head">
      <h3>✦ ${esc(conv.title || (p.className + ' · ' + p.activeSpecName + '（60级属性换算）'))}</h3>
      <small>随专精切换实时更新 · 含无限服专属天赋转化</small>
    </div>
    <div class="ch-sa-conv-grid">
      ${conv.primary.map(c => `<div class="ch-sa-ctile${c.isPrimary ? ' is-primary' : ''}${!c.useful ? ' is-muted' : ''}">
        <div class="ch-sa-ctile-head">
          <b>${esc(c.label)}</b>
          ${c.isPrimary ? '<span class="ch-sa-core">核心</span>' : (!c.useful ? '<span class="ch-sa-dim">非主力</span>' : '')}
        </div>
        <ul class="ch-sa-ceff">
          ${(c.effects || []).map(ef => `<li>${esc(ef)}</li>`).join('')}
        </ul>
        ${(c.talents || []).length ? `<div class="ch-sa-tals">${c.talents.map(t => `<div class="ch-sa-tal${t.active ? ' active' : ''}">${t.active ? '✓ ' : '✦ '}${esc(t.text)}</div>`).join('')}</div>` : ''}
      </div>`).join('')}
    </div>
    ${(conv.ratings || []).length ? `<div class="ch-sa-ratings"><span class="ch-sa-rt-lbl">60 级副属性等级换算：</span>${conv.ratings.map(r => `<span class="ch-sa-rt-pill">${esc(r)}</span>`).join('')}</div>` : ''}
  </div>` : '';

  return `<div class="box ch-card ch-sa-card">
    <div class="ch-card-head">
      <h2>属性优先级 &amp; 达标体检 ${summaryBadge}${shortBadge}</h2>
      <div class="ch-sa-head-r">
        <label class="ch-sa-spec">${esc(p.className)} <select data-ch-spec-sel aria-label="属性达标检查专精">${chSpecOptions(p)}</select></label>
        ${metaParts.length ? `<small>${esc(metaParts.join(' · '))}</small>` : ''}
      </div>
    </div>
    ${!sa.isMaxLevel ? `<div class="ch-sa-lvnote">${icon('info')}<span>当前角色 <b>Lv.${p.lvl}</b>，下方达标线按 60 级团本前 ${sa.topN} 均值统计；升级期间可先按属性优先级顺序挑选装备。</span></div>` : ''}
    ${prioStrip}
    <div class="ch-sa-grid">${rowsHtml}</div>
    ${convHtml}
    <div class="ch-sa-foot">${esc(sa.note)}</div>
  </div>`;
}

function chRenderOverview(d) {
  const p = d.profile;
  const st = d.stats;
  const a = d.assets;
  const cds = d.cooldowns;
  const gr = d.gearRecs;
  const hl = d.goldRecs.summary.headlines || [];

  // Hero Card
  const heroHtml = `<div class="box ch-hero">
    <div class="ch-stage3d">
      <canvas id="ch3dCanvas" width="320" height="360"></canvas>
      <div id="ch3dLoading" class="ch-3d-load">正在渲染角色 3D 模型…</div>
      <div class="ch-3d-bar">
        <button type="button" data-ch-spin="1">旋转 3D</button>
        <span class="muted" style="font-size:11px">拖拽可 360° 观察</span>
        <button type="button" data-ch-reset3d="1">重置</button>
      </div>
    </div>
    <div class="ch-hero-main">
      <div class="ch-id-row">
        <div>
          <div><span class="ch-char-name" style="color:${esc(p.classColor)}">${esc(p.name)}</span>${p.guild ? `<span class="ch-guild">&lt;${esc(p.guild)}&gt;</span>` : ''}</div>
          <div class="ch-char-sub">
            ${badge(p.facZh, p.fac === 'Alliance' ? '#58a6ff' : '#f18c84')}
            <span>${esc(p.realm)}</span><span>·</span>
            <span>${esc(p.raceZh)} ${esc(p.className)}</span><span>·</span>
            <b>Lv.${p.lvl}</b><span>·</span>
            <span class="amber">${esc(p.activeSpecName)} (${esc(d.talents.summary)})</span>
            ${p.zone ? `<span>·</span><span>${esc(p.zone)}</span>` : ''}
            ${p.exportedAt ? `<span>·</span><span>快照 ${fmt(p.exportedAt)}</span>` : ''}
          </div>
        </div>
        <div class="ch-jump-row">
          <button type="button" data-ch-to-gear="1">${icon('gear')}同步到 3D 配装大厅</button>
          ${d.talents.gif2 ? `<button type="button" data-ch-to-talents="1">${icon('talents')}同步到天赋大厅</button>` : ''}
          <button type="button" class="gold" data-ch-tab="assistant">✦ 生成本次上线计划 ${icon('go')}</button>
        </div>
      </div>

      <div class="ch-kpis">
        <div class="ch-kpi accent-gold">
          <small>角色总资产估值</small>
          <strong>${cash(a.totalNetWorth)}</strong>
          <div class="sub">现金 ${exact(a.cashGold)}${a.mailGold ? ` · 邮箱 ${exact(a.mailGold)}` : ''}${a.ahActiveTotal ? ` · AH ${exact(a.ahActiveTotal)}` : ''}</div>
        </div>
        <div class="ch-kpi accent-green">
          <small>专业冷却红利</small>
          <strong class="${cds.readyCount > 0 ? 'up' : ''}">${cds.readyCount} 项已就绪</strong>
          <div class="sub">${cds.readyProfitTotal > 0 ? `立即可赚约 <b class="up">${exact(cds.readyProfitTotal)}</b>` : (cds.totalCount ? `共追踪 ${cds.totalCount} 项冷却` : '暂无追踪冷却')}</div>
        </div>
        <div class="ch-kpi">
          <small>装备进度（${esc(gr.stageName)}）</small>
          <strong>平均装等 ${st.avgIlvl || '—'}</strong>
          <div class="sub">紫 ${st.epicCount} / 蓝 ${st.rareCount} · 待提升 <b class="amber">${gr.upgradeCount}</b> 部位${gr.enchants.missingCount ? ` · <span class="down">缺 ${gr.enchants.missingCount} 附魔</span>` : ''}</div>
        </div>
        <div class="ch-kpi">
          <small>主副专业</small>
          <strong style="font-size:15px">${d.details.profs.filter(x => x.isPrimary).map(x => `${esc(x.name)} ${x.rank}`).join(' / ') || '未学习主专业'}</strong>
          <div class="sub">${d.details.profs.filter(x => !x.isPrimary).map(x => `${esc(x.name)} ${x.rank}`).join(' · ') || '背包剩余 ' + a.bagFree + '/' + a.bagSlots + ' 格'}</div>
        </div>
      </div>

      ${hl.length ? `<div class="ch-headlines">
        <div class="ch-hl-title">✦ 本角色当前最优先行动</div>
        <div class="ch-hl-list">${hl.map(t => `<span class="ch-hl-item"><i></i>${esc(t)}</span>`).join('')}</div>
      </div>` : ''}
    </div>
  </div>`;

  // Cooldown Tracker Card
  const cdItems = cds.items || [];
  const cdCard = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>专业冷却实时追踪 ${cds.readyCount > 0 ? badge(cds.readyCount + ' 项立即可做', '#52d9af') : ''}</h2>
      <small>自动按共享 CD 分组并标出最高利润配方</small>
    </div>
    ${cdItems.length ? `<div class="ch-cd-list">${cdItems.map(c => chRenderCdRow(c)).join('')}</div>`
      : `<div class="muted" style="padding:18px 0;text-align:center">当前角色专业未命中已知长冷却技能（支持月布、奥金/军团石/元素转化、筛盐器、雪王9000型）</div>`}
  </div>`;

  // Right Column: Compact Equipped Gear + Raid Lockouts + Cache Hints
  const eqOrder = ['head', 'neck', 'shoulder', 'back', 'chest', 'wrist', 'hands', 'waist', 'legs', 'feet', 'finger1', 'finger2', 'trinket1', 'trinket2', 'main', 'off', 'ranged'];
  const missing = new Map(gr.enchants.items.filter(e => e.status === 'missing').map(e => [e.slot, e]));
  const eqHtml = `<div class="ch-eq-grid">${eqOrder.map(sk => {
    const sl = d.gear.slots[sk];
    const it = sl?.item;
    const missEnch = it && missing.get(sk);
    return `<div class="ch-eq-slot${missEnch ? ' unenchanted' : ''}">
      ${it ? pic({ id: it.id, icon: it.icon || 0, quality: it.quality ?? 1 }, { mini: true }) : `<span class="articon mini" style="--q:#2a3342"></span>`}
      <div class="txt">
        <div class="sl">${esc(sl?.slotLabel || sk)}${it?.ilvl ? ` · ${it.ilvl}` : ''}</div>
        ${it ? `<button type="button" class="nm ch-q${it.quality}" data-ch-db="item:${it.id}">${esc(it.name)}</button>` : '<span class="muted" style="font-size:12px">空槽</span>'}
        ${sl?.enchantId ? `<div class="en">${esc(sl.enchantEffect || sl.enchantName)}</div>` : ''}
      </div>
      ${missEnch ? `<span class="ch-ench-missing">缺少附魔</span>${chEnchantPair(missEnch)}` : ''}
    </div>`;
  }).join('')}</div>`;

  const locks = d.details.lockouts || [];
  const cs = p.cacheStatus || {};
  const cacheMiss = [];
  if (!cs.bankAt) cacheMiss.push('银行');
  if (!cs.mailAt) cacheMiss.push('邮箱');
  if (!cs.ahAt) cacheMiss.push('拍卖行');
  if (!(cs.recipeProfs || []).length) cacheMiss.push('专业制作窗口');

  const rightCol = `<div style="display:flex;flex-direction:column;gap:16px">
    <div class="box ch-card">
      <div class="ch-card-head">
        <h2>当前穿戴装备</h2>
        <button type="button" class="plain" data-ch-tab="upgrades">去查看升级推荐 ${icon('go')}</button>
      </div>
      ${missing.size ? `<div class="ch-ench-toolbar">
        <label>${esc(p.className)} <select data-ch-spec-sel aria-label="附魔推荐专精">${chSpecOptions(p)}</select></label>
        <span>${missing.size} 处缺失 · 点击方案查看材料</span>
      </div>` : ''}
      ${eqHtml}
    </div>
    <div class="box ch-card">
      <div class="ch-card-head"><h2>团本进度与数据缓存状态</h2><small>${locks.length ? locks.length + ' 个已锁定副本' : '本周暂无团本锁定'}</small></div>
      ${locks.length ? locks.map(lk => `<div class="ch-op-row">
        <div><b>${esc(lk.n)}</b> <small class="muted">${esc(lk.diff || '')}</small><div class="ch-op-sub">重置倒计时：${chFmtRem(lk.remSec)}</div></div>
        <div class="ch-op-right"><strong class="${lk.killed >= lk.total ? 'up' : 'amber'}">${lk.killed} / ${lk.total}</strong><small>Boss 进度</small></div>
      </div>`).join('') : '<div class="muted" style="font-size:12.5px;margin-bottom:10px">当前无激活的团队副本进度锁定。</div>'}
      ${cacheMiss.length ? `<div class="note" style="margin-top:10px">${icon('info')}<span>以下模块尚未在游戏内打开缓存：<b>${esc(cacheMiss.join('、'))}</b>。在游戏里各打开一次对应窗口后再 <code>/gv</code> 导出即可补全。</span></div>` : ''}
    </div>
  </div>`;

  return heroHtml + chRenderStatAudit(d) + `<div class="ch-grid2">${cdCard}${rightCol}</div>`;
}

function chRenderCdRow(c) {
  const matsHtml = (c.matsDetail || []).map(m => {
    const ok = m.missing === 0;
    return `<span class="${ok ? 'up' : 'muted'}">${esc(m.name)} ${m.owned}/${m.need}</span>`;
  }).join(' · ');
  return `<div class="ch-cd-item ${c.ready ? 'is-ready' : ''} ${c.isBestInGroup && c.profit > 0 ? 'is-best' : ''}">
    <div>${c.outputId ? pic({ id: c.outputId, icon: c.outputIcon || 0, quality: c.outputQuality ?? 1 }, { spell: c.kind === 's' ? c.id : undefined }) : ''}</div>
    <div style="min-width:0">
      <div class="ch-cd-name">
        <span>${esc(c.name)}</span>
        ${badge(c.profZh, '#88b5ff')}
        ${c.isBestInGroup && c.profit > 0 ? badge('同CD最高利', '#edbb70') : ''}
        ${c.matsOwned ? badge('材料已齐', '#52d9af') : ''}
        ${!c.known ? badge('待学习/购入', '#f18c84') : ''}
      </div>
      <div class="ch-cd-meta">
        ${matsHtml ? `材料：${matsHtml}` : '无需额外材料'}
        ${c.altHint ? `<div class="amber">💡 ${esc(c.altHint)}</div>` : ''}
        ${c.extraNote ? `<div class="up">✦ ${esc(c.extraNote)}</div>` : ''}
      </div>
    </div>
    <div class="ch-cd-right">
      ${c.needsLearn ? '<span class="ch-cd-state wait">未学习图纸</span>'
        : `<span class="ch-cd-state ${c.ready ? 'ready' : 'wait'}">${c.ready ? '● 已就绪' : '◷ ' + chFmtRem(c.remSec)}</span>`}
      <span class="ch-cd-prof ${color(c.profit)}">${c.profit ? cash(c.profit, true) : '<span class="muted">暂无AH报价</span>'}</span>
      ${c.cost > 0 ? `<small class="muted">成本 ${exact(c.cost)}</small>` : ''}
    </div>
  </div>`;
}

// ---------- Tab 2 (Assistant): Personal Session Planner & Growth Roadmap ----------
function chFmtClock(min) {
  const m = Math.max(0, Math.round(min || 0));
  const h = Math.floor(m / 60);
  const r = m % 60;
  return `${String(h).padStart(2, '0')}:${String(r).padStart(2, '0')}`;
}

function chAstActionBtn(act) {
  if (!act || !act.label) return '';
  if (act.type === 'db') return `<button type="button" data-ch-db="${esc(act.target)}">${esc(act.label)} ${icon('go')}</button>`;
  if (act.type === 'level') return `<button type="button" data-ch-level="${esc(act.target)}">${esc(act.label)} ${icon('go')}</button>`;
  if (act.type === 'gear') return `<button type="button" data-ch-to-gear="1">${esc(act.label)} ${icon('go')}</button>`;
  if (act.type === 'charTab') return `<button type="button" data-ch-tab="${esc(act.target)}">${esc(act.label)} ${icon('go')}</button>`;
  return '';
}

function chRenderGrowthSvg(horizons) {
  if (!horizons || horizons.length < 2) return '';
  const W = 720, H = 185, padL = 62, padR = 56, padT = 32, padB = 30;
  const vals = horizons.map(h => h.estNetWorth / 10000);
  const minV = Math.min(...vals) * 0.92;
  const maxV = Math.max(minV + 10, Math.max(...vals) * 1.06);
  const xAt = i => padL + (i / (horizons.length - 1)) * (W - padL - padR);
  const yAt = v => (H - padB) - ((v - minV) / (maxV - minV)) * (H - padT - padB);

  const pts = horizons.map((h, i) => [xAt(i), yAt(vals[i])]);
  const lineD = pts.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(' ');
  const areaD = `${lineD} L${pts[pts.length - 1][0].toFixed(1)} ${H - padB} L${pts[0][0].toFixed(1)} ${H - padB} Z`;

  const yTicks = [0, 0.5, 1].map(t => {
    const v = minV + t * (maxV - minV);
    const y = yAt(v);
    return `<line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="#44331d" stroke-dasharray="3 4"/>
      <text x="${padL - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" fill="#a8987e" font-size="11">${Math.round(v)}金</text>`;
  }).join('');

  const dots = horizons.map((h, i) => {
    const [x, y] = pts[i];
    return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="4.5" fill="#f5c84c" stroke="#140f0b" stroke-width="2"/>
      <text x="${x.toFixed(1)}" y="${(y - 9).toFixed(1)}" text-anchor="middle" fill="#ffe07d" font-size="11" font-weight="600">${Math.round(vals[i])}金</text>
      <text x="${x.toFixed(1)}" y="${H - 9}" text-anchor="middle" fill="#bfb096" font-size="11.5">${esc(h.label)}</text>`;
  }).join('');

  return `<svg class="ch-chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="未来 30 天资产成长预估曲线">
    <defs><linearGradient id="chAstGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#f5c84c" stop-opacity="0.32"/><stop offset="100%" stop-color="#f5c84c" stop-opacity="0.02"/></linearGradient></defs>
    ${yTicks}
    <path d="${areaD}" fill="url(#chAstGrad)" stroke="none"/>
    <path d="${lineD}" fill="none" stroke="#f5c84c" stroke-width="2.4"/>
    ${dots}
  </svg>`;
}

function chRenderAssistant(d) {
  const p = d.profile;
  const goals = [
    ['gold', '💰 专注赚金', '优先清冷却、现成材料加工、本专业批量制造、扫货套利与高价材料刷金'],
    ['gear', '🛡️ 专注提升装备', '先补齐缺失附魔与现货升级，再集中刷取高命中率副本/团本与必拿任务链'],
    ['balanced', '⚖️ 均衡推进（推荐）', '开局 15 分钟收菜+补短板，中段打核心副本/任务，收尾制造或刷金攒大件'],
  ];
  const hrPresets = [[0.5, '30 分钟'], [1, '1 小时'], [2, '2 小时'], [3, '3 小时'], [4, '4 小时'], [6, '6 小时']];

  const ctrlHtml = `<div class="box ch-ast-ctrl">
    <div class="ch-ast-goals">
      ${goals.map(([id, title, desc]) => `<button type="button" class="ch-goal-btn ${chAstGoal === id ? 'active' : ''}" data-ch-ast-goal="${id}">
        <b>${title}</b><small>${desc}</small>
      </button>`).join('')}
    </div>
    <div class="ch-ast-row">
      <div class="ch-ast-group">
        <span class="ch-ast-lbl">预计本次在线时长：</span>
        ${hrPresets.map(([v, lbl]) => `<button type="button" class="ch-hr-pill ${Math.abs(chAstHours - v) < 0.01 ? 'active' : ''}" data-ch-ast-hr="${v}">${lbl}</button>`).join('')}
        <label class="ch-ast-group" style="gap:4px"><input id="chAstHrCustom" class="ch-hr-input" type="number" min="0.25" max="12" step="0.25" value="${chAstHours}"><span class="ch-ast-lbl">小时</span></label>
      </div>
      <div class="ch-ast-group">
        <select id="chAstStyleSel" aria-label="组队偏好" style="height:31px;font-size:12.5px">
          ${opt('any', '玩法：单人 / 组队均可', chAstStyle === 'any')}
          ${opt('solo', '玩法：仅单人玩法', chAstStyle === 'solo')}
          ${opt('group', '玩法：优先组队副本 / 团本', chAstStyle === 'group')}
        </select>
        <select id="chAstDaysSel" aria-label="每周在线天数" style="height:31px;font-size:12.5px">
          ${opt('3', '预估频率：每周 3 天', chAstDaysWk === 3)}
          ${opt('5', '预估频率：每周 5 天', chAstDaysWk === 5)}
          ${opt('7', '预估频率：每天在线', chAstDaysWk === 7)}
        </select>
        <label class="ch-ast-check"><input id="chAstCashChk" type="checkbox" ${chAstUseCash ? 'checked' : ''}>允许花现金买附魔 / AH提升</label>
      </div>
    </div>
  </div>`;

  if (chAstBusy && !chAstData) {
    return ctrlHtml + `<div class="box">${empty('正在为你推演本次上线分时计划与未来 30 天成长路线…')}</div>`;
  }
  if (chAstErr && !chAstData) {
    return ctrlHtml + `<div class="box">${empty('生成失败：' + esc(chAstErr))}</div>`;
  }
  if (!chAstData) {
    return ctrlHtml + `<div class="box">${empty('请选择时长与目标以生成计划')}</div>`;
  }

  const ss = chAstData.session;
  const rm = chAstData.roadmap;
  const pr = chAstData.params;
  const blocks = ss.blocks || [];

  // Verdict Banner
  const verdictHtml = `<div class="ch-verdict">
    <div>
      <div class="ch-verdict-txt">✦ ${esc(ss.verdict)}</div>
      <div class="ch-verdict-sub">适用角色：${esc(p.name)}（Lv.${p.lvl} ${esc(p.className)} · ${esc(pr.specName)} · 目标 ${esc(pr.stageName)}） · ${esc(pr.playstyleLabel)}${chAstBusy ? ' · 正在刷新排程…' : ''}</div>
      ${ss.cdNotice ? `<div class="ch-verdict-sub" style="color:#edbb70;margin-top:4px">◷ ${esc(ss.cdNotice)}</div>` : ''}
    </div>
    <button type="button" data-ch-ast-copy="1">${icon('copy')}复制本次行动清单</button>
  </div>`;

  // Session KPI Strip
  const kpisHtml = `<div class="ch-kpis" style="margin-bottom:14px">
    <div class="ch-kpi accent-green">
      <small>本次预计进账 / 净变动</small>
      <strong class="${color(ss.estGoldEarned)}">${cash(ss.estGoldEarned, true)}</strong>
      <div class="sub">${ss.estGoldSpent > 0 ? `投入提升 −${exact(ss.estGoldSpent)} · ` : ''}结束后现金约 <b>${exact(ss.cashAfter)}</b></div>
    </div>
    <div class="ch-kpi accent-gold">
      <small>时间排程利用率</small>
      <strong>${ss.plannedMin} / ${ss.totalMin} 分钟</strong>
      <div class="sub">共 ${blocks.length} 个可执行阶段${ss.estSessionGph > 0 ? ` · 赚金段约 ${exact(ss.estSessionGph)}/时` : ''}</div>
    </div>
    <div class="ch-kpi">
      <small>本次预计战力推进</small>
      <strong>${ss.upgradesPlanned || ss.enchantsPlanned ? `${ss.upgradesPlanned} 部位 / ${ss.enchantsPlanned} 附魔` : '纯资产积累'}</strong>
      <div class="sub">${ss.scoreGainPlanned > 0 ? `预计评分提升 <b class="up">+${count(ss.scoreGainPlanned)}</b>` : '全部时间用于扩大现金储备'}</div>
    </div>
    <div class="ch-kpi">
      <small>周均成长速度（按 ${pr.daysPerWeek}天/周）</small>
      <strong class="up">${cash(rm.weeklyTotalGold, true)} / 周</strong>
      <div class="sub">被动 CD ${exact(rm.weeklyCdGold)} + 主动 ${exact(rm.weeklyActiveGold)}</div>
    </div>
  </div>`;

  // Proportional Time Allocation Bar
  const kindLabels = {
    cd: '专业CD', bag: '仓库变现', enchant: '补齐附魔', buy_gear: 'AH直购装备',
    craft: '专业制造', flip: '扫货套利', learn_recipe: '补学图纸',
    raid: '团本推进', dungeon: '5人本刷装', quest: '任务链必拿',
    prof_level: '专业冲点', farm: '高价材料刷金', leveling: '升级冲刺',
  };
  const timebarHtml = blocks.length ? `<div class="box ch-timebar-wrap">
    <div class="ch-card-head" style="margin-bottom:9px"><h2>本次 ${pr.hours} 小时时间分配一览</h2><small>点击下方步骤左侧可勾选完成进度</small></div>
    <div class="ch-timebar">
      ${blocks.map(b => {
        const gTxt = b.goldDelta ? (b.goldDelta > 0 ? `+${exact(b.goldDelta)}` : `−${exact(-b.goldDelta)}`) : '';
        const tipTxt = `${chFmtClock(b.startMin)}–${chFmtClock(b.endMin)}（${b.durationMin}分钟）|${b.title}|${[gTxt, b.powerNote, b.summary].filter(Boolean).join(' · ')}`;
        return `<div class="ch-tseg ch-tseg-${esc(b.kind)}" style="flex:${Math.max(4, b.durationMin)}" data-ch-segtip="${esc(tipTxt)}"></div>`;
      }).join('')}
    </div>
    <div class="ch-tlegend">
      ${blocks.map(b => `<span><i class="ch-tseg-${esc(b.kind)}"></i>${esc(kindLabels[b.kind] || b.phase)} ${b.durationMin}分</span>`).join('')}
    </div>
  </div>` : '';

  // Step-by-Step Timeline
  const timelineHtml = `<div class="ch-timeline">
    ${blocks.map(b => {
      const isDone = chAstDone.has(b.index);
      const phaseCol = b.phase === '开局收菜' ? '#52d9af' : b.phase === '战力整备' ? '#c084fc' : b.phase === '核心推进' ? '#edbb70' : '#58a6ff';
      return `<div class="ch-tblock ${isDone ? 'done' : ''}">
        <div class="ch-tblock-time">
          <div class="ch-tclock">${chFmtClock(b.startMin)} – ${chFmtClock(b.endMin)}</div>
          <div class="ch-tdur">预计 ${b.durationMin} 分钟 · 第 ${b.index} 步</div>
          <button type="button" class="ch-tdone-btn ${isDone ? 'on' : ''}" data-ch-ast-done="${b.index}">${isDone ? '✓ 已完成' : '○ 标记完成'}</button>
        </div>
        <div class="ch-tblock-mid">
          <div class="ch-tblock-head">
            ${badge(b.phase, phaseCol)}
            <h3>${esc(b.title)}</h3>
          </div>
          <div class="ch-tblock-why">${esc(b.summary)} · <span class="muted">理由：${esc(b.why)}</span></div>
          ${b.steps?.length ? `<div class="ch-tsteps">${b.steps.map(st => `<div class="ch-tstep${st.itemId ? ' has-tt' : ''}" ${st.itemId ? `data-tt-item="${st.itemId}"` : ''}>
            ${st.itemId ? `<span class="articon xs" data-tt-item="${st.itemId}" style="--q:${qColors[st.quality ?? 1] || '#526079'}"><img loading="lazy" src="/icons/${st.icon || 0}.png" alt=""></span>` : ''}
            <span>${esc(st.text)}</span>
          </div>`).join('')}</div>` : ''}
        </div>
        <div class="ch-tblock-right">
          <div>
            ${b.goldDelta !== 0 ? `<strong class="${color(b.goldDelta)}">${cash(b.goldDelta, true)}</strong>` : '<strong class="muted">战力推进</strong>'}
            ${b.powerNote ? `<div class="up" style="font-size:11.5px;margin-top:4px">${esc(b.powerNote)}</div>` : ''}
          </div>
          ${chAstActionBtn(b.action)}
        </div>
      </div>`;
    }).join('')}
  </div>`;

  // Growth Forecast Horizons + SVG Curve
  const horizons = rm.horizons || [];
  const forecastCard = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>未来 30 天成长路线预估（按每次 ${pr.hours} 小时 · 每周 ${pr.daysPerWeek} 天 · ${esc(pr.goalLabel)}）</h2>
      <small>综合专业冷却被动收益 + 主动时薪（约 ${exact(rm.estActiveGph)}/时）与装备替换节奏</small>
    </div>
    <div class="ch-horizons">
      ${horizons.map((h, i) => `<div class="ch-hcard ${i === horizons.length - 1 ? 'final' : ''}">
        <small>${esc(h.label)}</small>
        <strong>${cash(h.estNetWorth)}</strong>
        <div class="sub">预计现金 ${exact(h.estCash)}<br>均装等 <b>${h.estIlvl}</b> · 毕业 <b class="up">${h.estBisSlots}/${d.gearRecs.totalSlots}</b></div>
      </div>`).join('')}
    </div>
    ${chRenderGrowthSvg(horizons)}
  </div>`;

  // 3-Stage Milestone Cards
  const stagesHtml = `<div class="ch-stages3">
    ${(rm.stages || []).map((st, idx) => `<div class="ch-stage-card">
      <div class="sectiontitle"><h3>${esc(st.horizon)}</h3>${badge(st.tag, idx === 0 ? '#52d9af' : idx === 1 ? '#edbb70' : '#c084fc')}</div>
      <div class="ch-stage-kpi">${esc(st.kpi)}</div>
      <ul>${(st.tasks || []).map(t => `<li>${esc(t)}</li>`).join('')}</ul>
    </div>`).join('')}
  </div>`;

  // Bottom 2-Column: High-Yield Dungeon Ranking & AH Upgrade ETA + Bottlenecks
  const dngCard = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>🎯 最高性价比刷本 / 团本排行榜</h2>
      <small>按本角色未毕业槽位的掉落命中密度排序</small>
    </div>
    ${(rm.dungeonTargets || []).length ? rm.dungeonTargets.map(dg => `<div class="ch-dng-card ${dg.lockStatus === 'cleared' ? 'cleared' : ''}">
      <div class="split" style="gap:8px;flex-wrap:wrap">
        <div>
          <button type="button" class="plain" data-ch-db="dungeon:${esc(dg.id)}" style="font-size:14px;font-weight:650;color:var(--fg)">${esc(dg.name)}</button>
          ${badge(dg.isRaid ? '团队副本' : '5人地下城', dg.isRaid ? '#f18c84' : '#58a6ff')}
          ${badge(`覆盖 ${dg.slotCount} 个提升位`, '#52d9af')}
          ${badge(dg.lockLabel, dg.lockStatus === 'cleared' ? '#8c99ad' : dg.lockStatus === 'partial' ? '#edbb70' : '#6ad4e8')}
        </div>
        <small class="muted">单趟约 ${dg.runMin} 分 · 总提升 +${count(dg.sumDeltaScore)}分</small>
      </div>
      <div class="ch-dng-drops">${(dg.drops || []).map(dr => `<button type="button" class="ch-drop-pill" data-tt-item="${dr.itemId}" data-ch-db="item:${dr.itemId}">
        <span class="articon xs" data-tt-item="${dr.itemId}" style="--q:${qColors[dr.quality ?? 3] || '#526079'}"><img loading="lazy" src="/icons/${dr.icon || 0}.png" alt=""></span>
        <span class="muted">[${esc(dr.slotLabel)}]</span>
        <span class="ch-q${dr.quality}">${esc(dr.name)}</span>
      </button>`).join('')}</div>
    </div>`).join('') : '<div class="muted" style="padding:12px 0">当前目标阶段装备接近毕业，暂无高密度待刷副本。</div>'}
  </div>`;

  const rightStack = `<div style="display:flex;flex-direction:column;gap:16px">
    <div class="box ch-card">
      <div class="ch-card-head"><h2>⏱️ AH 毕业大件攒金倒计时</h2><small>按当前周均攒金节奏测算</small></div>
      ${(rm.affordabilityEta || []).length ? rm.affordabilityEta.map(e => `<div class="ch-op-row">
        <div class="ch-op-left">
          ${pic({ id: e.itemId, icon: e.icon || 0, quality: e.quality ?? 3 }, { mini: true })}
          <div class="ch-op-info">
            <div class="ch-op-title">
              <span class="muted" style="font-size:11.5px">[${esc(e.slotLabel)}]</span>
              <button type="button" class="nm ch-q${e.quality}" data-ch-db="item:${e.itemId}">${esc(e.name)}</button>
            </div>
            <div class="ch-op-sub">AH ${exact(e.ahPrice)} · 评分 +${count(e.deltaScore)}</div>
          </div>
        </div>
        <div class="ch-op-right">
          ${e.plannedToday ? badge('今日计划已购', '#52d9af')
            : (e.daysNeeded === 0 ? badge('现金足够立买', '#52d9af')
              : `<strong class="amber">约 ${e.daysNeeded} 天攒够</strong><small>还差 ${exact(e.gapCopper)}</small>`)}
        </div>
      </div>`).join('') : '<div class="muted" style="font-size:12.5px">当前目标阶段暂无亟需 AH 购入的大件。</div>'}
    </div>
    <div class="box ch-card">
      <div class="ch-card-head"><h2>⚠️ 当前核心瓶颈诊断</h2><small>优先消除这些短板成长最快</small></div>
      ${(rm.bottlenecks || []).length ? rm.bottlenecks.map(bn => `<div class="ch-bneck sev-${esc(bn.severity)}">
        <div style="min-width:0">
          <div style="font-size:13px;font-weight:650">${esc(bn.title)}</div>
          <div class="muted" style="font-size:12px;margin-top:2px;line-height:1.5">${esc(bn.detail)}</div>
        </div>
        ${chAstActionBtn(bn.action)}
      </div>`).join('') : '<div class="up" style="font-size:13px">✓ 当前角色基础配置健康，无明显短板瓶颈！</div>'}
    </div>
  </div>`;

  return ctrlHtml + verdictHtml + kpisHtml + timebarHtml + timelineHtml + forecastCard + stagesHtml + `<div class="ch-grid2">${dngCard}${rightStack}</div>`;
}

// ---------- Tab 2: Personalized Gold-Making Recommendations ----------
function chRenderGoldRecs(d) {
  const g = d.goldRecs;
  const sm = g.summary;

  const topKpis = `<div class="ch-kpis" style="margin-bottom:14px">
    <div class="ch-kpi accent-green"><small>就绪 CD 立即利润</small><strong class="up">${cash(sm.readyCdProfit, true)}</strong><div class="sub">${sm.readyCdCount} 组冷却已就绪（按同CD最优计）</div></div>
    <div class="ch-kpi accent-gold"><small>现成材料加工增利</small><strong class="up">${cash(sm.bagCraftProfit, true)}</strong><div class="sub">背包/银行材料已齐 ${sm.bagCraftCount} 种配方</div></div>
    <div class="ch-kpi"><small>高价库存可挂 AH 变现</small><strong>${cash(sm.liquidateTotal)}</strong><div class="sub">共 ${sm.liquidateCount} 项未绑定高值物品${sm.junkTotal > 0 ? ` · 灰装 ${exact(sm.junkTotal)}` : ''}</div></div>
    <div class="ch-kpi"><small>当前可用启动现金</small><strong>${cash(sm.cashGold)}</strong><div class="sub">下列制作/扫货方案均已按现金核对可买性</div></div>
  </div>`;

  // Leveling hints for <300 primary professions
  const lvlBanners = (g.profLevelHints || []).map(h => `<div class="ch-hint-banner">
    <span>📈 你的 <b>${esc(h.name)}</b> 当前为 <b>${h.rank} / ${h.max}</b>（距满级 300 还差 ${h.gap} 点），冲满后可解锁更多高利润 CD 与团本消耗品配方。</span>
    <button type="button" class="gold" data-ch-level="${esc(h.slug)}">查看 ${esc(h.name)} 最低成本冲点路线 ${icon('go')}</button>
  </div>`).join('');

  const scanHint = (sm.unscannedProfs || []).length
    ? `<div class="ch-hint-banner"><span>💡 <b>${esc(sm.unscannedProfs.join('、'))}</b> 尚未扫描已学配方列表，以下暂按技能等级筛选。在游戏内打开对应专业窗口后再 <code>/gv</code> 导出，即可精确区分「已学会」与「未学高利图纸」。</span></div>`
    : '';

  // Pillar 1: Cooldown Ops
  const p1 = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>① 专业冷却必赚红利</h2>
      <small>零风险时间红利，到点即赚</small>
    </div>
    ${g.cdOps.length ? `<div class="ch-cd-list">${g.cdOps.map(c => chRenderCdRow(c)).join('')}</div>`
      : '<div class="muted" style="padding:14px 0">当前专业暂无正收益冷却项目（如裁缝月布、炼金转化、制皮筛盐器）。</div>'}
  </div>`;

  // Pillar 2A: Ready-to-Craft from Owned Bag/Bank Materials
  const p2a = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>② 背包 / 银行现成材料 · 直接加工增利</h2>
      <small>已扣除直接卖原料的机会成本</small>
    </div>
    ${g.bagCraftOps.length ? g.bagCraftOps.map(op => `<div class="ch-op-row">
      <div class="ch-op-left">
        ${pic({ id: op.id, icon: op.icon || 0, quality: op.quality ?? 1 }, { spell: op.spell })}
        <div class="ch-op-info">
          <div class="ch-op-title">
            <button type="button" class="nm ch-q${op.quality}" data-ch-db="item:${op.id}">${esc(op.name)}</button>
            ${badge(op.prof, '#88b5ff')}
            ${badge(`可做 ${op.craftableRuns} 次`, '#52d9af')}
            ${op.learned === true ? badge('已学会', '#52d9af') : (op.learned === false ? badge('待学图纸', '#edbb70') : '')}
          </div>
          <div class="ch-op-sub">现有材料：${esc(op.matsText)} · 成品${esc(op.exitLabel)}</div>
        </div>
      </div>
      <div class="ch-op-right">
        <strong class="up">${cash(op.totalProfit, true)}</strong>
        <small>单次增利 ${exact(op.unitProfit)}</small>
      </div>
    </div>`).join('')
      : '<div class="muted" style="padding:14px 0">当前背包/银行中暂无凑齐完整材料且加工比直接卖原料更赚的配方。</div>'}
  </div>`;

  // Pillar 2B: Liquidate Unbound Inventory
  const liq = g.bagLiquidateOps;
  const p2b = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>③ 未绑定高价值库存变现 & 清包回血</h2>
      <button type="button" class="plain" data-ch-tab="inventory">查看完整背包仓库 ${icon('go')}</button>
    </div>
    ${liq.junk.count > 0 ? `<div class="ch-op-row" style="border-color:#443927;background:#1e1a13">
      <div><b>🗑️ 清理灰色垃圾（${liq.junk.count} 种）</b><div class="ch-op-sub">${esc(liq.junk.items.slice(0, 4).map(x => `${x.name}×${x.qty}`).join('、'))}${liq.junk.count > 4 ? ' 等' : ''}</div></div>
      <div class="ch-op-right"><strong class="amber">${cash(liq.junk.totalVal)}</strong><small>直接卖店回血</small></div>
    </div>` : ''}
    ${liq.vendorBetter.slice(0, 3).map(v => `<div class="ch-op-row">
      <div class="ch-op-left">${pic({ id: v.id, icon: v.icon || 0, quality: v.quality }, { mini: true })}<div class="ch-op-info"><div class="ch-op-title"><button type="button" class="nm ch-q${v.quality}" data-ch-db="item:${v.id}">${esc(v.name)}</button> × ${v.qty} ${badge('卖店更赚', '#5fdab9')}</div><div class="ch-op-sub">${esc(v.locLabel)} · AH ${exact(v.ahUnit)} 低于卖店 ${exact(v.sellUnit)}</div></div></div>
      <div class="ch-op-right"><strong class="up">${cash(v.totalVal)}</strong><small>别挂AH亏保管费</small></div>
    </div>`).join('')}
    ${liq.sellAh.length ? liq.sellAh.slice(0, 8).map(it => `<div class="ch-op-row">
      <div class="ch-op-left">
        ${pic({ id: it.id, icon: it.icon || 0, quality: it.quality }, { mini: true })}
        <div class="ch-op-info">
          <div class="ch-op-title"><button type="button" class="nm ch-q${it.quality}" data-ch-db="item:${it.id}">${esc(it.name)}</button> × ${it.qty} ${badge(it.locLabel, '#88b5ff')}</div>
          <div class="ch-op-sub">AH 最低 ${exact(it.ahUnit)} / 件 · 在售 ${count(it.ahUnits)} 件</div>
        </div>
      </div>
      <div class="ch-op-right"><strong>${cash(it.totalVal)}</strong><small>扣税净值</small></div>
    </div>`).join('') : '<div class="muted" style="padding:10px 0">当前无明显高价未绑定库存。</div>'}
  </div>`;

  // Pillar 3: Profession-Specific Known vs Learn Crafts
  const renderCraftRow = (r, isLearn) => `<div class="ch-op-row">
    <div class="ch-op-left">
      ${pic({ id: r.id, icon: r.icon || 0, quality: r.quality ?? 1 }, { spell: r.spell })}
      <div class="ch-op-info">
        <div class="ch-op-title">
          <button type="button" class="nm ch-q${r.quality}" data-ch-db="item:${r.id}">${esc(r.name)}</button>
          ${badge(r.prof, '#edbb70')}
          ${r.grade ? badge(r.grade + '级销量', '#6ad4e8') : ''}
          ${r.affordable ? badge('现金足够', '#52d9af') : badge('资金不足全批', '#f18c84')}
          ${isLearn && r.paybackRuns > 0 ? badge(`约 ${r.paybackRuns} 次回本`, '#c084fc') : ''}
        </div>
        <div class="ch-op-sub">
          建议做 ${r.runs} 轮（产 ${r.qty} 件）· 投入 ${exact(r.cost)} · 折合时薪 ${r.gph ? exact(r.gph) + '/时' : '—'}
          ${isLearn && r.learn ? ` · 来源：<b>${esc(r.learn.label || r.learn.ease || '配方图纸')}</b>${r.recipePrice ? `（约 ${exact(r.recipePrice)}）` : ''}` : ''}
        </div>
      </div>
    </div>
    <div class="ch-op-right">
      <strong class="up">${cash(r.econProfit, true)}</strong>
      <small>单轮 ${exact(r.unitProfit)} · ROI ${count(r.roi)}%</small>
    </div>
  </div>`;

  const p3a = `<div class="box ch-card">
    <div class="ch-card-head"><h2>④ 本专业专属高利制造（已学会 / 可直接做）</h2><small>严格匹配角色专业与技能点</small></div>
    ${g.profCraftKnown.length ? g.profCraftKnown.map(r => renderCraftRow(r, false)).join('')
      : '<div class="muted" style="padding:14px 0">当前快照中该角色已学专业暂无扣时正收益配方，可查看右侧「推荐补学图纸」或下方预算扫货。</div>'}
  </div>`;

  const p3b = `<div class="box ch-card">
    <div class="ch-card-head"><h2>⑤ 高回报未学图纸推荐（值得去买/刷）</h2><small>按扣时净利与回本轮数排序</small></div>
    ${g.profCraftLearn.length ? g.profCraftLearn.map(r => renderCraftRow(r, true)).join('')
      : '<div class="muted" style="padding:14px 0">暂无未学高回报图纸推荐（若尚未扫描配方，请游戏内打开专业窗口后重新 /gv 导出）。</div>'}
  </div>`;

  // Pillar 4: Budget-Matched Flips / Vendor
  const p4 = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>⑥ 按现有现金预算（${exact(sm.cashGold)}）推荐的扫货 / 卖店套利</h2>
      <small>无需专业技能，直接用现有金币滚雪球</small>
    </div>
    ${g.budgetFlips.length ? `<div class="ch-grid2-eq" style="margin-bottom:0">${g.budgetFlips.map(f => `<div class="ch-op-row" style="margin-bottom:0">
      <div class="ch-op-left">
        ${pic({ id: f.id, icon: f.icon || 0, quality: f.quality ?? 1 }, { mini: true })}
        <div class="ch-op-info">
          <div class="ch-op-title">
            <button type="button" class="nm ch-q${f.quality}" data-ch-db="item:${f.id}">${esc(f.name)}</button>
            ${badge(f.kind === 'vendor' ? '卖店套利' : '低买转卖', f.kind === 'vendor' ? '#5fdab9' : '#88b5ff')}
            ${f.affordable ? badge('买得起', '#52d9af') : ''}
          </div>
          <div class="ch-op-sub">买 ${f.qty} 件 · 投入 ${exact(f.cost)} · 折合 ${f.gph ? exact(f.gph) + '/时' : '—'}</div>
        </div>
      </div>
      <div class="ch-op-right"><strong class="up">${cash(f.econProfit, true)}</strong><small>ROI ${count(f.roi)}%</small></div>
    </div>`).join('')}</div>`
      : '<div class="muted" style="padding:10px 0">当前行情中在预算内暂无健康的低买转卖或卖店套利单。</div>'}
  </div>`;

  return topKpis + lvlBanners + scanHint + `<div class="ch-gold-grid">${p1}${p2a}</div>` + p2b + `<div class="ch-gold-grid">${p3a}${p3b}</div>` + p4;
}

// ---------- Tab 3: Personalized Gear Upgrades & Enchant Audit ----------
function chRenderGearUpgrades(d) {
  const p = d.profile;
  const gr = d.gearRecs;
  const ea = gr.enchants;

  const ctrlBar = `<div class="box ch-upg-bar">
    <div class="ch-upg-ctrl">
      <label>目标专精
        <select id="chSpecSel">
          ${chSpecOptions(p)}
        </select>
      </label>
      <label>目标阶段
        <select id="chStageSel">
          ${(p.stages || []).map(st => opt(st.id, st.name, st.id === gr.stage)).join('')}
        </select>
      </label>
    </div>
    <div class="ch-upg-stats">
      <span>已毕业 <b class="up">${gr.bisMatched}</b>/${gr.totalSlots}</span>
      <span>待提升 <b class="amber">${gr.upgradeCount}</b> 部位</span>
      <span>AH 可直购 <b class="up">${gr.buyableNow.length}</b> 件</span>
      <span>缺失附魔 <b class="${ea.missingCount ? 'down' : 'up'}">${ea.missingCount}</b> 处</span>
    </div>
  </div>`;

  // Enchant Audit Section
  const enchBad = (ea.items || []).filter(x => x.status !== 'ok');
  const enchCard = `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>附魔体检 · ${esc(p.activeSpecName)}${esc(p.className)}</h2>
      <small>${ea.missingCount} 处缺失 · ${ea.suboptimalCount} 处可升级 · ${ea.okCount} 处已达标</small>
    </div>
    ${enchBad.length ? `<div class="ch-ench-grid">${enchBad.map(e => `<div class="ch-ench-item ${e.status === 'missing' ? 'miss' : 'subopt'}">
      <div style="display:flex;align-items:center;gap:8px;min-width:0">
        ${pic({ id: e.itemId, icon: e.itemIcon || 0, quality: e.itemQuality ?? 1 }, { mini: true })}
        <div style="min-width:0">
          <div style="font-size:12.5px;font-weight:600">${esc(e.slotLabel)} · <span class="ch-q${e.itemQuality}">${esc(e.itemName)}</span></div>
          <div style="font-size:11.5px;color:${e.status === 'missing' ? '#f18c84' : '#edbb70'}">${e.status === 'missing' ? '当前无附魔' : '当前：' + esc(e.curEnchantEffect || e.curEnchantName)}</div>
        </div>
      </div>
      ${chEnchantPair(e)}
    </div>`).join('')}</div>`
      : `<div class="muted">${ea.okCount ? '已检查的部位均有适用附魔。' : '当前装备暂无适用的附魔推荐。'}</div>`}
  </div>`;

  // Buyable Immediate Upgrades Banner
  const buyStrip = gr.buyableNow.length ? `<div class="box ch-card">
    <div class="ch-card-head">
      <h2>💎 拍卖行 / 专业制造立即可买提升（手头现金 ${exact(p.gold)}）</h2>
      <small>优先标出当前现金买得起的部位提升</small>
    </div>
    <div class="ch-grid2-eq" style="margin-bottom:0">${gr.buyableNow.slice(0, 6).map(b => `<div class="ch-op-row" style="margin-bottom:0">
      <div class="ch-op-left">
        ${pic({ id: b.id, icon: b.icon || 0, quality: b.quality ?? 1 }, { mini: true })}
        <div class="ch-op-info">
          <div class="ch-op-title">
            <span class="muted" style="font-size:12px">[${esc(b.slotLabel)}]</span>
            <button type="button" class="nm ch-q${b.quality}" data-ch-db="item:${b.id}">${esc(b.name)}</button>
            ${b.affordable ? badge('现金足够', '#52d9af') : badge('还差 ' + exact(b.ahPrice - p.gold), '#edbb70')}
          </div>
          <div class="ch-op-sub">装等 ${b.ilvl} · 评分 +${count(b.deltaScore)} · ${(b.sources?.[0]?.text ? esc(b.sources[0].text) : '拍卖行直购')}</div>
        </div>
      </div>
      <div class="ch-op-right">
        <strong class="${b.affordable ? 'up' : 'amber'}">${cash(b.ahPrice)}</strong>
        <button type="button" class="plain" data-ch-try3d="${esc(b.slotKey)}:${b.id}" style="font-size:11.5px;margin-top:2px">3D试穿</button>
      </div>
    </div>`).join('')}</div>
  </div>` : '';

  // Per-Slot Upgrade Roadmap
  const slotCards = (gr.slots || []).map(sl => {
    const cur = sl.curItem;
    const stTag = sl.status === 'bis' ? badge('当前阶段 #1 毕业', '#52d9af')
      : sl.status === 'strong' ? badge(`阶段前 ${sl.curRank}`, '#58a6ff')
      : sl.status === 'empty' ? badge('空槽 · 急需补齐', '#f18c84')
      : badge(sl.curRank ? `阶段 #${sl.curRank}` : '可大幅提升', '#edbb70');
    const candsHtml = sl.status === 'bis'
      ? `<div style="display:flex;align-items:center;color:#52d9af;font-size:13px;padding:8px">✓ 该部位已穿戴【${esc(gr.stageName)}】推荐第一毕业装备，无需更换。</div>`
      : (sl.candidates || []).map(c => {
        const src0 = c.sources?.[0];
        return `<div class="ch-cand-box ${c.recType === 'buy' ? 'buy' : ''}">
          <div>
            <div class="ch-cand-top">
              ${pic({ id: c.id, icon: c.icon || 0, quality: c.quality ?? 1 }, { mini: true })}
              <div style="min-width:0;flex:1">
                <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap">
                  ${badge(c.recLabel, c.recType === 'buy' ? '#edbb70' : c.recType === 'pre' ? '#58a6ff' : '#c084fc')}
                  ${c.deltaScore > 0 ? `<small class="up">+${count(c.deltaScore)}分</small>` : ''}
                </div>
                <button type="button" class="plain ch-q${c.quality}" data-ch-db="item:${c.id}" style="font-weight:600;margin-top:3px;text-align:left;display:block">${esc(c.name)}</button>
                <div class="muted" style="font-size:11.5px;margin-top:2px">装等 ${c.ilvl}${c.stats?.length ? ' · ' + esc(c.stats.slice(0, 2).map(s => s.text).join(' ')) : ''}</div>
              </div>
            </div>
            ${src0 ? `<div style="margin-top:7px"><button type="button" class="gh-src-pill ${esc(src0.kind)}" data-ch-db="${esc(src0.linkType || 'item')}:${esc(src0.linkId || c.id)}">${gearSourceLabel(src0)}</button></div>` : ''}
          </div>
          <div class="ch-cand-foot">
            ${c.ahPrice > 0 ? `<span class="${c.affordable ? 'up' : 'amber'}" style="font-size:12px">AH ${exact(c.ahPrice)}${c.affordable ? ' ✓可买' : ''}</span>` : `<span class="muted" style="font-size:11.5px">${esc(c.bonding || '副本/任务获取')}</span>`}
            <button type="button" data-ch-try3d="${esc(sl.slot)}:${c.id}">3D 试穿</button>
          </div>
        </div>`;
      }).join('');

    return `<div class="ch-upg-slot-card st-${sl.status}">
      <div class="ch-upg-cur">
        <div class="ch-upg-cur-head"><b>${esc(sl.slotLabel)}</b>${stTag}</div>
        <div class="ch-upg-cur-item">
          ${cur ? pic({ id: cur.id, icon: cur.icon || 0, quality: cur.quality ?? 1 }) : `<span class="articon" style="--q:#3c342b"></span>`}
          <div style="min-width:0;flex:1">
            ${cur ? `<button type="button" class="plain ch-q${cur.quality}" data-ch-db="item:${cur.id}" style="font-weight:600;text-align:left">${esc(cur.name)}</button>
              <div class="muted" style="font-size:11.5px;margin-top:2px">装等 ${cur.ilvl || '—'} · 评分 ${count(sl.curScore)}</div>`
              : '<span class="down" style="font-size:13px">当前未装备物品</span>'}
          </div>
        </div>
        ${sl.scoreGap > 0 ? `<div class="muted" style="font-size:11.5px">距阶段毕业差距：<b class="amber">+${count(sl.scoreGap)} 分</b>${sl.ilvlGap > 0 ? ` / +${sl.ilvlGap} 装等` : ''}</div>` : ''}
      </div>
      <div class="ch-upg-cands">${candsHtml}</div>
    </div>`;
  }).join('');

  return ctrlBar + enchCard + buyStrip + `<div class="box ch-card"><div class="ch-card-head"><h2>全部位装备升级优先级清单</h2><small>按与目标阶段 BiS 的差距从大到小排序，点「3D 试穿」可在试衣间预览</small></div>${slotCards}</div>`;
}

// ---------- Tab 4: Inventory / Bank / Mail / AH ----------
function chRenderInventory(d) {
  const a = d.assets;
  const kpis = `<div class="ch-kpis" style="margin-bottom:14px">
    <div class="ch-kpi"><small>随身背包</small><strong>${a.bagSlots - a.bagFree} / ${a.bagSlots} 格</strong><div class="sub">未绑定估值 ${exact(a.bagUnboundVal)}</div></div>
    <div class="ch-kpi"><small>银行仓库</small><strong>${a.bankSlots ? `${a.bankSlots - a.bankFree} / ${a.bankSlots} 格` : '未打开缓存'}</strong><div class="sub">未绑定估值 ${exact(a.bankUnboundVal)}</div></div>
    <div class="ch-kpi"><small>邮箱附件与金币</small><strong>${cash(a.mailGold + a.mailUnboundVal)}</strong><div class="sub">${a.mailCount} 封邮件（含金币 ${exact(a.mailGold)}）</div></div>
    <div class="ch-kpi accent-gold"><small>拍卖行在售挂单</small><strong>${cash(a.ahActiveTotal)}</strong><div class="sub">${a.ahCount} 笔挂单 · 灰色垃圾 ${exact(a.junkVendorVal)}</div></div>
  </div>`;

  const filters = [
    ['all', '全部'], ['bag', '随身背包'], ['bank', '银行仓库'], ['mail', '邮箱'], ['ah', '拍卖行在售'],
    ['sellAh', '高价挂AH'], ['vendor', '卖店更赚'], ['junk', '灰色垃圾'],
  ];
  const q = chInvQuery.trim().toLowerCase();
  const rows = (a.items || []).filter(r => {
    if (chInvFilter === 'bag' && r.loc !== 'bag') return false;
    if (chInvFilter === 'bank' && r.loc !== 'bank') return false;
    if (chInvFilter === 'mail' && r.loc !== 'mail') return false;
    if (chInvFilter === 'ah' && r.loc !== 'ah') return false;
    if (chInvFilter === 'sellAh' && r.suggestTag !== 'ah') return false;
    if (chInvFilter === 'vendor' && r.suggestTag !== 'vendor') return false;
    if (chInvFilter === 'junk' && r.suggestTag !== 'junk') return false;
    if (q && !(r.name.toLowerCase().includes(q) || String(r.id) === q || (r.category || '').toLowerCase().includes(q))) return false;
    return true;
  });

  const tagColor = t => ({ ah: '#edbb70', vendor: '#5fdab9', junk: '#9d9d9d', active: '#88b5ff', bound: '#7c8ba1', hold: '#7c8ba1' }[t] || '#8896ab');

  return kpis + `<div class="box ch-card">
    <div class="ch-inv-bar">
      <div class="ch-inv-filters">
        ${filters.map(([k, l]) => `<button type="button" class="${chInvFilter === k ? 'active' : ''}" data-ch-invf="${k}">${l}</button>`).join('')}
      </div>
      <label class="search" style="max-width:260px"><span>${icon('search')}</span><input id="chInvSearch" type="search" placeholder="搜索物品名 / ID" value="${esc(chInvQuery)}"></label>
    </div>
    ${rows.length ? `<div class="tablewrap"><table>
      <thead><tr><th>物品</th><th>位置</th><th>数量</th><th>AH 单价</th><th>卖店单价</th><th>总估值</th><th>处置建议</th></tr></thead>
      <tbody>${rows.slice(0, 200).map(r => `<tr>
        <td><div class="item">${pic({ id: r.id, icon: r.icon || 0, quality: r.quality ?? 1 }, { mini: true })}<div><button type="button" class="plain ch-q${r.quality}" data-ch-db="item:${r.id}" style="font-weight:550">${esc(r.name)}</button><small>${esc(r.category)}${r.bound ? ' · 已绑定' : ''}</small></div></div></td>
        <td>${badge(r.locLabel, r.loc === 'bag' ? '#52d9af' : r.loc === 'bank' ? '#88b5ff' : r.loc === 'ah' ? '#edbb70' : '#c084fc')}</td>
        <td class="num">${count(r.qty)}</td>
        <td class="num">${r.loc === 'ah' && r.buyoutUnit ? cash(r.buyoutUnit) : (r.ahUnit > 0 ? cash(r.ahUnit) : '<span class="muted">—</span>')}</td>
        <td class="num">${r.noVendorValue ? '<span class="muted">不可卖店</span>' : r.sellUnit > 0 ? cash(r.sellUnit) : '<span class="muted">—</span>'}</td>
        <td class="num"><b>${r.totalVal > 0 ? cash(r.totalVal) : '<span class="muted">—</span>'}</b></td>
        <td>${badge(r.suggest, tagColor(r.suggestTag))}</td>
      </tr>`).join('')}</tbody>
    </table></div>` : empty('当前筛选条件下没有物品')}
  </div>`;
}

// ---------- Tab 5: Combat Stats, Professions, Reputations, Lockouts ----------
function chRenderDetails(d) {
  const st = d.stats;
  const p = d.profile;
  const resNames = [['火抗', '#f18c84'], ['自然抗', '#52d9af'], ['冰抗', '#58a6ff'], ['暗抗', '#c084fc'], ['奥抗', '#edbb70']];

  const statsCard = `<div class="box ch-card">
    <div class="ch-card-head"><h2>人物战斗属性面板</h2><small>累计在线：${chFmtPlayed(p.played)}</small></div>
    <div class="ch-stat-grid">
      <div class="ch-stat-tile"><small>生命值</small><strong class="up">${count(st.hp)}</strong></div>
      <div class="ch-stat-tile"><small>${esc(st.powerTypeZh)}</small><strong style="color:#58a6ff">${count(st.mp)}</strong></div>
      <div class="ch-stat-tile"><small>护甲</small><strong>${count(st.armor)}</strong></div>
      <div class="ch-stat-tile"><small>力量 / 敏捷</small><strong>${count(st.str)} / ${count(st.agi)}</strong></div>
      <div class="ch-stat-tile"><small>耐力 / 智力 / 精神</small><strong>${count(st.sta)} / ${count(st.int)} / ${count(st.spi)}</strong></div>
      <div class="ch-stat-tile"><small>近战攻强 / 暴击</small><strong>${count(st.ap)} · ${st.crit}%</strong></div>
      <div class="ch-stat-tile"><small>远程攻强 / 暴击</small><strong>${count(st.rap)} · ${st.rcrit}%</strong></div>
      <div class="ch-stat-tile"><small>法伤 / 治疗 / 法暴</small><strong>${count(st.sp)} / ${count(st.heal)} · ${st.scrit}%</strong></div>
      <div class="ch-stat-tile"><small>躲闪 / 招架 / 格挡</small><strong>${st.dodge}% / ${st.parry}% / ${st.block}%</strong></div>
    </div>
    <div class="ch-res-row">${(st.res || [0, 0, 0, 0, 0]).map((v, i) => `<span class="ch-res-pill" style="color:${resNames[i][1]}">${resNames[i][0]}：<b>${v}</b></span>`).join('')}</div>
  </div>`;

  const profsCard = `<div class="box ch-card">
    <div class="ch-card-head"><h2>专业技能与已学配方</h2><small>打开游戏内专业窗口后自动缓存全部已学图纸</small></div>
    ${(d.details.profs || []).length ? d.details.profs.map(pr => `<div class="ch-prof-block">
      <div class="sectiontitle">
        <div><b>${esc(pr.name)}</b> ${badge(pr.isPrimary ? '主专业' : '辅助专业', pr.isPrimary ? '#edbb70' : '#88b5ff')} <span class="muted" style="margin-left:6px">${pr.rank} / ${pr.max}</span></div>
        <div style="display:flex;gap:8px;align-items:center">
          <small class="muted">${pr.scanned ? `已缓存 ${pr.learnedCount} 个配方` : '未扫描配方列表'}</small>
          ${pr.rank < 300 ? `<button type="button" class="plain" data-ch-level="${esc(pr.slug)}">冲点路线 ${icon('go')}</button>` : ''}
        </div>
      </div>
      <div class="ch-bar-track"><div class="ch-bar-fill" style="width:${Math.min(100, Math.round(pr.rank * 100 / Math.max(1, pr.max)))}%"></div></div>
      ${pr.learnedRecipes.length ? `<details style="margin-top:8px"><summary style="cursor:pointer;font-size:12px;color:#93a3ba">展开已学会的 ${pr.learnedRecipes.length} 个配方</summary>
        <div class="ch-rec-chips">${pr.learnedRecipes.map(r => `<span class="ch-rec-chip" ${r.outputId ? `data-tt-item="${r.outputId}" data-tt-spell="${r.spell}"` : ''}>${r.outputId ? `<span class="articon xs" data-tt-item="${r.outputId}" data-tt-spell="${r.spell}" style="--q:${qColors[r.quality ?? 1] || '#526079'}"><img loading="lazy" src="/icons/${r.icon || 0}.png" alt=""></span>` : ''}<span>${esc(r.name)}</span></span>`).join('')}</div>
      </details>` : ''}
    </div>`).join('') : '<div class="muted">暂无专业信息</div>'}
  </div>`;

  const reps = d.details.reps || [];
  const repCard = `<div class="box ch-card">
    <div class="ch-card-head"><h2>阵营声望</h2><small>共 ${reps.length} 个阵营</small></div>
    ${reps.length ? reps.map(r => `<div style="margin-bottom:10px">
      <div class="split" style="font-size:12.5px"><b>${esc(r.name)}</b><span>${badge(r.reactionZh, r.reaction >= 8 ? '#52d9af' : r.reaction >= 7 ? '#66d68c' : r.reaction >= 6 ? '#58a6ff' : '#9aa8be')} <small class="muted">${count(r.cur)} / ${count(r.max)}</small></span></div>
      <div class="ch-bar-track"><div class="ch-bar-fill rep${r.reaction}" style="width:${r.pct}%"></div></div>
    </div>`).join('') : '<div class="muted">暂无声望记录</div>'}
  </div>`;

  return statsCard + `<div class="ch-grid2">${profsCard}${repCard}</div>`;
}

// ---------- Tab 6: Addon Download, Install & Export Spec ----------
function chRenderAddonGuide() {
  const ai = chAddonInfo;
  if (!ai) return '<div class="box ch-card">正在读取插件路径…</div>';
  const psCmd = `powershell -ExecutionPolicy Bypass -File "${ai.installScript}"`;
  return `<div class="ch-grid2">
    <div class="box ch-card">
      <div class="ch-card-head"><h2>安装 GoldveinSync 角色导出插件</h2>${badge('适配无限服 1.60.1', '#52d9af')}</div>
      <p class="muted" style="font-size:13px;line-height:1.7;margin:0 0 14px">插件完全开源、只读本地游戏接口、无任何后台联网或自动动作，仅在你输入 <code>/gv</code> 时将角色数据打包为本地字符串供复制。</p>
      <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:16px">
        <a class="ch-link-btn gold" href="${esc(ai.downloadUrl)}" download="GoldveinSync.zip">${icon('download')}下载 GoldveinSync.zip（直接解压到 AddOns）</a>
      </div>
      ${ai.installScript ? `<div class="subhead" style="margin-top:0;border-top:0;padding-top:0">方式二：本机 PowerShell 一键安装</div>
      <div class="ch-code-cmd" style="margin:8px 0 14px"><span>${esc(psCmd)}</span><button type="button" data-ch-copy="${esc(psCmd)}">${icon('copy')}复制命令</button></div>` : ''}
      <div class="muted" style="font-size:12px;line-height:1.7">
        ${ai.sourceDir ? `<div>插件源码目录：<code>${esc(ai.sourceDir)}</code></div>` : ''}
        <div>目标安装路径：<code>${esc(ai.targetDir)}</code></div>
        <div>游戏内命令：<code>/gv</code>（打开导出窗并自动全选） · <code>/gv reset</code>（清空当前角色缓存） · 也支持小地图插件抽屉直接点击打开。</div>
      </div>
      <div class="subhead">快速更新 / 导入字符串</div>
      <textarea id="chInlineInput" class="ch-textarea" style="min-height:110px;margin-top:8px" placeholder="粘贴新的 GVCHAR1... 字符串即可覆盖更新当前角色档案…"></textarea>
      ${chError ? `<div class="ch-err" style="margin-top:8px">${esc(chError)}</div>` : ''}
      <div class="actions" style="margin-top:10px"><button type="button" class="gold" data-ch-act="parseInline">导入 / 更新角色</button><button type="button" data-ch-act="sample">载入示例角色</button></div>
    </div>
    <div class="box ch-card">
      <div class="ch-card-head"><h2>完整导出数据清单</h2><small>实时采集 + 打开窗口自动缓存</small></div>
      <table class="ch-export-tbl">
        <thead><tr><th>数据维度</th><th>包含内容</th><th>采集时机</th></tr></thead>
        <tbody>
          <tr><td><b>基础档案</b></td><td>角色名、服务器、阵营、职业、种族性别、等级、经验/双倍、所在区域、公会、累计在线</td><td><code>/gv</code> 实时（在线时间需输一次 <code>/played</code>）</td></tr>
          <tr><td><b>金币与货币</b></td><td>身上现金、邮箱待收金币、AH 在售一口价总额、游戏内特殊货币</td><td>现金实时；邮箱/AH 打开过一次即缓存</td></tr>
          <tr><td><b>全身装备</b></td><td>19 个部位物品 ID、附魔 ID、耐久度（直接支持 3D 试衣间还原与附魔体检）</td><td><code>/gv</code> 实时</td></tr>
          <tr><td><b>背包与仓库</b></td><td>随身背包 (0–5)、银行及银行袋物品 ID、堆叠数量、绑定状态、剩余格数</td><td>背包实时；打开过银行即自动缓存</td></tr>
          <tr><td><b>邮箱与拍卖行</b></td><td>邮箱内全部物品附件、自己挂在 AH 的在售挂单及一口价/剩余时间</td><td>打开邮箱 / 拍卖行时自动缓存</td></tr>
          <tr><td><b>专业冷却 CD</b></td><td>月布、转化奥金/军团石/8系元素/点铁/秘银/元素火、筛盐器、雪王9000型及无限服自定义冷却</td><td><code>/gv</code> 实时 + 打开专业窗补全</td></tr>
          <tr><td><b>专业与已学配方</b></td><td>所有主副专业技能点、以及各专业已学会的全部配方 SpellID（区分已学 vs 未学图纸）</td><td>技能点实时；打开各专业窗口自动缓存配方</td></tr>
          <tr><td><b>实时天赋与属性</b></td><td>1.60.1 <code>C_Traits</code> 实时天赋坐标与点数、血蓝、五维、护甲、攻强、暴击、法伤、治疗、三围、五抗</td><td><code>/gv</code> 实时</td></tr>
          <tr><td><b>声望与团本进度</b></td><td>全部阵营声望等级与进度条、当前锁定的团本 Boss 击杀进度与重置倒计时</td><td><code>/gv</code> 实时</td></tr>
        </tbody>
      </table>
    </div>
  </div>`;
}

// ---------- Import Modal ----------
function chOpenImportModal() {
  dialog('导入角色全量数据（GVCHAR1）', `<p>在游戏内输入 <code>/gv</code> 并复制完整字符串，粘贴到下方即可解析全量资产、冷却利润与装备提升方案。</p>
    <textarea id="chModalInput" class="ch-textarea" placeholder="GVCHAR1.eyJ2Ijox..."></textarea>
    <div id="chModalErr" class="ch-err" hidden style="margin-top:10px"></div>
    <div class="actions" style="margin-top:14px">
      <button type="button" id="chModalSample">载入示例角色</button>
      <button type="button" class="gold" id="chModalSubmit">解析并保存角色</button>
    </div>`);
  const inp = $('chModalInput');
  const err = $('chModalErr');
  setTimeout(() => inp?.focus(), 40);
  $('chModalSample').onclick = async () => {
    $('modal').close();
    await chLoadSample();
  };
  $('chModalSubmit').onclick = async () => {
    const raw = (inp.value || '').trim();
    if (!raw) {
      err.textContent = '请先粘贴 GVCHAR1 导出字符串';
      err.hidden = false;
      return;
    }
    err.hidden = true;
    $('chModalSubmit').disabled = true;
    try {
      chSpecOverride = '';
      chStageOverride = '';
      await chAnalyzeRaw(raw, { persist: true });
      $('modal').close();
      chTab = 'overview';
      renderCharPage();
      syncHash('push');
      toast(`已导入角色「${chData.profile.name}」`);
    } catch (e) {
      err.textContent = e.message || '解析失败';
      err.hidden = false;
    } finally {
      if ($('chModalSubmit')) $('chModalSubmit').disabled = false;
    }
  };
}

// ---------- Delegated Event Listeners ----------
document.addEventListener('click', async e => {
  const enchant = e.target.closest('#char [data-ch-enchant]');
  if (enchant) {
    chOpenEnchant(enchant.dataset.chEnchant);
    return;
  }
  const delEl = e.target.closest('#char [data-ch-del]');
  if (delEl) {
    e.stopPropagation();
    const id = delEl.dataset.chDel;
    const list = chProfiles().filter(x => x.id !== id);
    chSaveProfiles(list);
    if (chActiveId === id) {
      chActiveId = list[0]?.id || '';
      chData = null;
      chSpecOverride = '';
      chStageOverride = '';
    }
    renderCharPage();
    toast('已移除角色档案');
    return;
  }

  const el = e.target.closest('#char [data-ch-select], #char [data-ch-tab], #char [data-ch-act], #char [data-ch-spin], #char [data-ch-reset3d], #char [data-ch-db], #char [data-ch-level], #char [data-ch-to-gear], #char [data-ch-to-talents], #char [data-ch-try3d], #char [data-ch-invf], #char [data-ch-copy], #char [data-ch-ast-goal], #char [data-ch-ast-hr], #char [data-ch-ast-done], #char [data-ch-ast-copy]');
  if (!el || el.disabled) return;
  const d = el.dataset;

  if (d.chAstGoal) {
    if (chAstGoal !== d.chAstGoal) {
      chAstGoal = d.chAstGoal;
      syncHash('replace');
      chFetchAssistant(true);
    }
    return;
  }
  if (d.chAstHr) {
    const hv = parseFloat(d.chAstHr);
    if (Number.isFinite(hv) && hv >= 0.25 && hv <= 12) {
      chAstHours = hv;
      syncHash('replace');
      chFetchAssistant(true);
    }
    return;
  }
  if (d.chAstDone) {
    const idx = Number(d.chAstDone);
    if (chAstDone.has(idx)) chAstDone.delete(idx);
    else chAstDone.add(idx);
    chRenderNow(false);
    return;
  }
  if (d.chAstCopy && chAstData) {
    const ss = chAstData.session;
    const pr = chAstData.params;
    const lines = [
      `【金脉个人助手】${chData?.profile?.name || ''} · ${pr.hours}小时 · ${pr.goalLabel}`,
      ss.verdict,
      '',
      ...ss.blocks.map(b => `[${chFmtClock(b.startMin)}-${chFmtClock(b.endMin)}] ${b.title}（${b.durationMin}分）${b.goldDelta ? ' ' + (b.goldDelta > 0 ? '+' : '-') + exact(Math.abs(b.goldDelta)) : ''}`),
    ];
    await copyText(lines.join('\n'), '已复制本次上线行动清单', '行动清单');
    return;
  }

  if (d.chSelect) {
    if (chActiveId !== d.chSelect) {
      chActiveId = d.chSelect;
      chData = null;
      chAstData = null;
      chSpecOverride = '';
      chStageOverride = '';
      renderCharPage();
      syncHash('replace');
    }
    return;
  }
  if (d.chTab) {
    chTab = d.chTab;
    renderCharPage();
    syncHash('push');
    return;
  }
  if (d.chSpin) {
    if (ch3dViewer) {
      const on = ch3dViewer.toggleSpin();
      el.classList.toggle('on', on);
      el.textContent = on ? '停止旋转' : '旋转 3D';
    }
    return;
  }
  if (d.chReset3d) {
    if (ch3dViewer) ch3dViewer.resetView();
    return;
  }
  if (d.chDb) {
    const idx = d.chDb.indexOf(':');
    if (typeof openDbEntity === 'function') openDbEntity(d.chDb.slice(0, idx), d.chDb.slice(idx + 1));
    return;
  }
  if (d.chLevel) {
    if (typeof lvlSlug !== 'undefined') {
      lvlSlug = d.chLevel;
      lvlTab = 'guide';
    }
    page = 'level';
    render();
    syncHash('push');
    window.scrollTo({ top: 0, behavior: 'smooth' });
    return;
  }
  if (d.chToGear && chData) {
    const slots = {};
    for (const [sk, v] of Object.entries(chData.gear.slots || {})) {
      if (v?.item?.id) slots[sk] = { itemId: v.item.id, enchantId: v.enchantId || 0 };
    }
    if (typeof openGearHallWithCustom === 'function') {
      openGearHallWithCustom(chData.profile.cls, chData.profile.activeSpec, chData.profile.activeStage, slots, chData.profile.race3d, `${chData.profile.name}·当前装备`);
    } else if (typeof openGearHall === 'function') {
      openGearHall(chData.profile.cls, chData.profile.activeSpec, chData.profile.activeStage);
    }
    return;
  }
  if (d.chTry3d && chData) {
    const [slotK, iidStr] = d.chTry3d.split(':');
    const slots = {};
    for (const [sk, v] of Object.entries(chData.gear.slots || {})) {
      if (v?.item?.id) slots[sk] = { itemId: v.item.id, enchantId: v.enchantId || 0 };
    }
    slots[slotK] = { itemId: Number(iidStr), enchantId: slots[slotK]?.enchantId || 0 };
    if (typeof openGearHallWithCustom === 'function') {
      openGearHallWithCustom(chData.profile.cls, chData.profile.activeSpec, chData.profile.activeStage, slots, chData.profile.race3d, `${chData.profile.name}·试穿升级`);
    }
    return;
  }
  if (d.chToTalents && chData) {
    if (typeof openTalentHall === 'function') {
      if (chData.talents.gif2 && typeof thPendingCode !== 'undefined') thPendingCode = chData.talents.gif2;
      openTalentHall(chData.profile.cls, chData.profile.activeSpec);
    }
    return;
  }
  if (d.chInvf) {
    chInvFilter = d.chInvf;
    chRenderNow(false);
    return;
  }
  if (d.chCopy) {
    await copyText(d.chCopy, '已复制安装命令到剪贴板', '安装命令');
    return;
  }
  if (d.chAct === 'import') {
    chOpenImportModal();
    return;
  }
  if (d.chAct === 'sample') {
    await chLoadSample();
    return;
  }
  if (d.chAct === 'parseInline') {
    const raw = ($('chInlineInput')?.value || '').trim();
    if (!raw) {
      chError = '请先粘贴 GVCHAR1 导出字符串';
      chRenderNow(false);
      return;
    }
    try {
      chSpecOverride = '';
      chStageOverride = '';
      await chAnalyzeRaw(raw, { persist: true });
      chTab = 'overview';
      renderCharPage();
      syncHash('push');
      toast(`已导入角色「${chData.profile.name}」`);
    } catch {
      chRenderNow(false);
    }
  }
});

document.addEventListener('change', async e => {
  if (page !== 'char') return;
  if (e.target.id === 'chAstHrCustom') {
    const hv = Math.max(0.25, Math.min(12, parseFloat(e.target.value) || 2));
    chAstHours = hv;
    syncHash('replace');
    chFetchAssistant(true);
    return;
  }
  if (e.target.id === 'chAstStyleSel') {
    chAstStyle = e.target.value || 'any';
    chFetchAssistant(true);
    return;
  }
  if (e.target.id === 'chAstDaysSel') {
    chAstDaysWk = Number(e.target.value) || 5;
    chFetchAssistant(true);
    return;
  }
  if (e.target.id === 'chAstCashChk') {
    chAstUseCash = Boolean(e.target.checked);
    chFetchAssistant(true);
    return;
  }
  if (e.target.id === 'chSpecSel' || e.target.id === 'chStageSel' || e.target.matches('[data-ch-spec-sel]')) {
    const activeProf = chProfiles().find(x => x.id === chActiveId);
    if (!activeProf) return;
    if (e.target.id === 'chSpecSel' || e.target.matches('[data-ch-spec-sel]')) {
      chSpecOverride = e.target.value || chSpecOverride;
    }
    if (e.target.id === 'chStageSel') {
      chStageOverride = e.target.value || chStageOverride;
    }
    chRenderNow(true);
    try {
      await chAnalyzeRaw(activeProf.raw, { persist: false, spec: chSpecOverride, stage: chStageOverride });
    } catch (err) {
      toast('重新计算失败：' + err.message);
    }
    if (page === 'char') chRenderNow(false);
  }
});

document.addEventListener('input', e => {
  if (page !== 'char') return;
  if (e.target.id === 'chInvSearch') {
    chInvQuery = e.target.value;
    chRenderNow(false);
    const inp = $('chInvSearch');
    if (inp) {
      inp.focus();
      inp.setSelectionRange(inp.value.length, inp.value.length);
    }
  }
});

// Instant dark-gold tooltip for proportional timebar segments
let chSegTipEl = null;
function chHideSegTip() { if (chSegTipEl) chSegTipEl.hidden = true; }
function chPosSegTip(e) {
  if (!chSegTipEl || chSegTipEl.hidden) return;
  const w = chSegTipEl.offsetWidth || 240, h = chSegTipEl.offsetHeight || 64;
  let x = e.clientX + 14, y = e.clientY + 14;
  if (x + w > innerWidth - 10) x = e.clientX - w - 14;
  if (y + h > innerHeight - 10) y = e.clientY - h - 14;
  chSegTipEl.style.left = Math.max(8, x) + 'px';
  chSegTipEl.style.top = Math.max(8, y) + 'px';
}
document.addEventListener('pointerover', e => {
  const seg = e.target.closest?.('#char [data-ch-segtip]');
  if (!seg) return;
  if (!chSegTipEl) {
    chSegTipEl = document.createElement('div');
    chSegTipEl.className = 'ch-segtip';
    chSegTipEl.hidden = true;
    document.body.appendChild(chSegTipEl);
  }
  const [tm, ttl, sub] = (seg.dataset.chSegtip || '').split('|');
  chSegTipEl.innerHTML = `<div class="ch-segtip-tm">${esc(tm || '')}</div><div class="ch-segtip-ttl">${esc(ttl || '')}</div>${sub ? `<div class="ch-segtip-sub">${esc(sub)}</div>` : ''}`;
  chSegTipEl.hidden = false;
  chPosSegTip(e);
});
document.addEventListener('pointermove', e => { if (chSegTipEl && !chSegTipEl.hidden) chPosSegTip(e); });
document.addEventListener('pointerout', e => { if (e.target.closest?.('#char [data-ch-segtip]')) chHideSegTip(); });
document.addEventListener('scroll', chHideSegTip, true);
