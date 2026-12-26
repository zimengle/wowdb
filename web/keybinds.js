'use strict';

let kbMeta = null;
let kbCls = 'WARRIOR';
let kbSpec = 'Arms';
let kbPreset = 'ergo';
let kbData = null;          // current spec layout response
let kbSelected = { bar: 1, slot: 1 };
let kbCapturing = null;     // { bar, slot } when listening for a new keybind
let kbImpTab = 'addon';     // 'addon' | 'run' | 'wtf'
let kbKbdMod = '';          // '' | 'SHIFT-' | 'ALT-' | 'CTRL-'
let kbDragSrc = null;       // { bar, slot }
let kbTok = 0;

const KB_ROLE_ZH = { dps: '输出', tank: '坦克', heal: '治疗' };

function kbCustomKey(cls = kbCls, spec = kbSpec, preset = kbPreset) {
  return `kbCustom:${cls}:${spec}:${preset}`;
}

function kbLoadCustom(cls = kbCls, spec = kbSpec, preset = kbPreset) {
  const arr = stored(kbCustomKey(cls, spec, preset), null);
  return Array.isArray(arr) && arr.length ? arr : null;
}

function kbSaveCustom(slots) {
  writeLocal(kbCustomKey(), slots);
}

function kbClearCustom() {
  try { localStorage.removeItem('gv-' + kbCustomKey()); } catch {}
}

function kbFlattenSlots(data = kbData) {
  const out = [];
  for (const b of (data?.bars || [])) {
    for (const s of (b.slots || [])) out.push(s);
  }
  return out;
}

function kbFindSlot(bar, slot, data = kbData) {
  const b = (data?.bars || []).find(x => x.id === bar);
  return b ? (b.slots || []).find(s => s.slot === slot) : null;
}

function kbShortKey(k) {
  if (!k) return '';
  return String(k)
    .replace('SHIFT-', 'S-').replace('CTRL-', 'C-').replace('ALT-', 'A-')
    .replace('BUTTON4', 'M4').replace('BUTTON5', 'M5').replace('BUTTON3', 'M3')
    .replace('MOUSEWHEELUP', '滚↑').replace('MOUSEWHEELDOWN', '滚↓')
    .replace('SPACE', '空格');
}

function kbEventToWowKey(ev) {
  if (ev.type === 'mousedown') {
    let btn = '';
    if (ev.button === 1) btn = 'BUTTON3';
    else if (ev.button === 3) btn = 'BUTTON4';
    else if (ev.button === 4) btn = 'BUTTON5';
    else return null;
    const mods = [];
    if (ev.altKey) mods.push('ALT');
    if (ev.ctrlKey) mods.push('CTRL');
    if (ev.shiftKey) mods.push('SHIFT');
    return [...mods, btn].join('-');
  }
  const code = ev.code || '';
  const key = ev.key || '';
  if (['ShiftLeft', 'ShiftRight', 'ControlLeft', 'ControlRight', 'AltLeft', 'AltRight', 'MetaLeft', 'MetaRight'].includes(code)) {
    return null;
  }
  let main = '';
  if (code === 'Backquote') main = '`';
  else if (code === 'Space') main = 'SPACE';
  else if (code === 'Minus') main = '-';
  else if (code === 'Equal') main = '=';
  else if (code === 'Tab') main = 'TAB';
  else if (/^Digit([0-9])$/.test(code)) main = code.slice(5);
  else if (/^Key([A-Z])$/.test(code)) main = code.slice(3);
  else if (/^F([1-9]|1[0-2])$/.test(code)) main = code;
  else if (key && key.length === 1 && !/\s/.test(key)) main = key.toUpperCase();
  if (!main) return null;
  const mods = [];
  if (ev.altKey) mods.push('ALT');
  if (ev.ctrlKey) mods.push('CTRL');
  if (ev.shiftKey) mods.push('SHIFT');
  return [...mods, main].join('-');
}

async function kbReexportCustom(slots) {
  const resp = await fetch('/api/keybinds/export', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Goldvein-Prefs': '1' },
    body: JSON.stringify({ cls: kbCls, spec: kbSpec, preset: kbPreset, slots }),
  });
  if (!resp.ok) throw Error('重新生成导入串失败');
  return resp.json();
}

function openKeybindsHall(cls, spec, preset, push = true) {
  if (window.hideWowTooltip) hideWowTooltip();
  if (cls) kbCls = cls.toUpperCase();
  if (spec) kbSpec = spec;
  if (preset) kbPreset = preset;
  kbCapturing = null;
  if (page !== 'keybinds') {
    page = 'keybinds';
    if (typeof syncNavActive === 'function') syncNavActive('keybinds');
    $('title').textContent = pages.keybinds;
    ['highlights', 'board', 'ledger', 'review', 'trend', 'leveling', 'db', 'gear', 'talents', 'char'].forEach(id => {
      if ($(id)) $(id).hidden = true;
    });
    if (typeof ghDispose3D === 'function') ghDispose3D();
    if (typeof chDispose3D === 'function') chDispose3D();
    if ($('keybinds')) $('keybinds').hidden = false;
  }
  if (push) syncHash('push');
  renderKeybindsHall();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function renderKeybindsHall() {
  const host = $('keybinds');
  if (!host) return;
  const tok = ++kbTok;
  if (!kbMeta) {
    host.innerHTML = `<div class="box">${empty('正在加载全职业动作条与推荐键位方案…')}</div>`;
    try {
      kbMeta = await api('keybinds/meta');
    } catch (e) {
      if (tok === kbTok) host.innerHTML = `<div class="box">${empty(esc(e.message))}</div>`;
      return;
    }
    if (tok !== kbTok) return;
  }
  if (!kbMeta.classes.some(c => c.id === kbCls)) kbCls = 'WARRIOR';
  const cdef = kbMeta.classes.find(c => c.id === kbCls);
  if (!cdef.specs.some(s => s.id === kbSpec)) kbSpec = cdef.specs[0].id;
  if (!kbMeta.presets.some(p => p.id === kbPreset)) kbPreset = 'ergo';

  host.innerHTML = `<div class="box">${empty(`正在加载 ${esc(cdef.name)} 推荐动作条与键位…`)}</div>`;
  try {
    const saved = kbLoadCustom();
    if (saved) {
      kbData = await kbReexportCustom(saved);
    } else {
      kbData = await api('keybinds/spec', { cls: kbCls, spec: kbSpec, preset: kbPreset });
    }
  } catch (e) {
    if (tok === kbTok) host.innerHTML = `<div class="box">${empty(esc(e.message))}</div>`;
    return;
  }
  if (tok !== kbTok) return;
  if (kbCls === 'WARRIOR' && kbSpec === 'Fury') {
    const primary = kbFlattenSlots().find(s => s.name === '嗜血');
    if (primary) kbSelected = { bar: primary.bar, slot: primary.slot };
  }
  if (!kbFindSlot(kbSelected.bar, kbSelected.slot)) kbSelected = { bar: 1, slot: 1 };
  renderKeybindsBody();
}

function kbRenderKeyboard() {
  const all = kbFlattenSlots();
  const byKey = new Map();
  for (const s of all) {
    if (s.key) byKey.set(s.key, s);
  }
  const mkKey = (token, label, opts = {}) => {
    const full = kbKbdMod + token;
    const hit = byKey.get(full);
    const isMove = !kbKbdMod && (['W', 'A', 'S', 'D'].includes(token) ||
      (kbPreset === 'classic' && ['Q', 'E'].includes(token)));
    if (hit) {
      const sel = kbSelected.bar === hit.bar && kbSelected.slot === hit.slot;
      return `<div class="kb-key bound${opts.wide ? ' wide' : ''}${sel ? ' hi' : ''}" style="--rc:${hit.roleColor}" data-kb-kbar="${hit.bar}" data-kb-kslot="${hit.slot}" title="${esc(hit.key)} → ${esc(hit.name)}（${esc(hit.roleLabel)}）">
        <span class="kb-key-top">${esc(kbShortKey(full))}</span>
        <span class="kb-key-sub">${esc(hit.name)}</span>
      </div>`;
    }
    return `<div class="kb-key${opts.wide ? ' wide' : ''}${isMove ? ' move' : ''}">
      <span class="kb-key-top">${esc(kbShortKey(kbKbdMod ? full : label))}</span>
      <span class="kb-key-sub">${isMove ? '移动' : ''}</span>
    </div>`;
  };
  const mKeys = ['BUTTON4', 'BUTTON5', 'BUTTON3'].map(tk => mkKey(tk, tk));
  return `<div class="box kb-kbd-card">
    <div class="kb-kbd-head">
      <h3>左手键位热区图（悬停联动动作条 · 切换修饰键预览）</h3>
      <div class="kb-mod-tabs">
        ${[['', '单键（默认）'], ['SHIFT-', 'Shift +'], ['ALT-', 'Alt +'], ['CTRL-', 'Ctrl +']].map(([m, lb]) =>
          `<button type="button" class="kb-mod-btn${kbKbdMod === m ? ' active' : ''}" data-kb-mod="${m}">${lb}</button>`
        ).join('')}
      </div>
    </div>
    <div class="kb-kbd-wrap">
      <div class="kb-kbd-rows">
        <div class="kb-kbd-row r-fn">${['F1', 'F2', 'F3', 'F4'].map(k => mkKey(k, k)).join('')}</div>
        <div class="kb-kbd-row">${['`', '1', '2', '3', '4', '5', '6'].map(k => mkKey(k, k)).join('')}</div>
        <div class="kb-kbd-row r-q">${['Q', 'W', 'E', 'R', 'T'].map(k => mkKey(k, k)).join('')}</div>
        <div class="kb-kbd-row r-a">${['A', 'S', 'D', 'F', 'G'].map(k => mkKey(k, k)).join('')}</div>
        <div class="kb-kbd-row r-z">${['Z', 'X', 'C', 'V'].map(k => mkKey(k, k)).join('')}</div>
        <div class="kb-kbd-row r-sp">${mkKey('SPACE', 'Space', { wide: true })}</div>
      </div>
      <div class="kb-mouse-box">
        <small>鼠标按键区</small>
        ${mKeys.join('')}
      </div>
    </div>
  </div>`;
}

function kbRenderInspector() {
  const sl = kbFindSlot(kbSelected.bar, kbSelected.slot) || kbFlattenSlots()[0];
  if (!sl) return '';
  const isCap = kbCapturing && kbCapturing.bar === sl.bar && kbCapturing.slot === sl.slot;
  return `<div class="box kb-inspector">
    <h3><span>槽位详情与改键</span><span class="kb-role-tag" style="color:${sl.roleColor};border-color:${sl.roleColor}66">${esc(sl.roleLabel)}</span></h3>
    <div class="kb-ins-head">
      <div class="kb-ins-ico"><img src="/icons/${sl.icon || 0}.png" alt=""></div>
      <div class="kb-ins-title">
        <b>${esc(sl.name)}</b>
        <small>动作条 ${sl.bar} · 第 ${sl.slot} 格${sl.spellId ? ` · Spell #${sl.spellId}` : ''}</small>
      </div>
    </div>
    <div class="kb-ins-tip">${esc(sl.tip)}</div>
    ${sl.desc ? `<div class="kb-ins-desc">${esc(sl.desc)}</div>` : ''}
    <div class="kb-ins-meta">
      <div><span>当前快捷键</span><code>${esc(sl.key || '未绑定')}</code></div>
      <div><span>游戏绑定指令</span><code>${esc(sl.cmd)}</code></div>
      <div><span>动作条真实槽位</span><code>Slot ${sl.actionSlot}</code></div>
      ${sl.macroName ? `<div><span>配套实用宏</span><code>${esc(sl.macroName)}</code></div>` : ''}
    </div>
    ${sl.macroBody ? `<pre class="kb-macro-code" style="margin-bottom:10px">${esc(sl.macroBody)}</pre>` : ''}
    <div class="kb-ins-btns">
      <button type="button" class="gold" id="kbBindBtn">${isCap ? '请按下新按键（Esc 取消）…' : '修改此格按键'}</button>
      ${sl.key ? `<button type="button" id="kbUnbindBtn">清除按键</button>` : ''}
      ${sl.macroBody ? `<button type="button" data-kb-copy-macro="${esc(sl.macroBody)}">复制此宏</button>` : ''}
    </div>
  </div>`;
}

function kbRenderImportPanel() {
  const d = kbData;
  const addonDone = Boolean(kbMeta?.addonInstalled);
  let body = '';
  if (kbImpTab === 'addon') {
    body = `
      <textarea class="kb-code-box" id="kbGvKeyOut" readonly>${esc(d.gvkey1)}</textarea>
      <div class="kb-imp-actions">
        <button type="button" class="gold" id="kbCopyGvKey">${icon('copy')} 复制导入串 (GVKEY1)</button>
        <button type="button" id="kbInstallAddon">${icon('download')} ${addonDone ? '更新本地插件' : '一键安装插件'}</button>
        <a class="btn-link" href="/api/char/download-addon" download="GoldveinSync.zip">下载 ZIP</a>
      </div>
      <ol class="kb-steps">
        <li>确保游戏内已启用 <code>GoldveinSync</code> 插件（点上方按钮一键安装/更新后在游戏内输入 <code>/reload</code>）。</li>
        <li>脱战状态下输入 <code>/gvk</code>（或 <code>/gv key</code>）打开导入窗口。</li>
        <li>按 <code>Ctrl+V</code> 粘贴导入串，可自由勾选「导入快捷按键」「自动摆放技能」「创建配套宏」，点击导入即生效。</li>
        <li><code>/gvk undo</code> 只还原上一次导入前的按键绑定，已摆放的技能和宏不会回退。</li>
      </ol>`;
  } else if (kbImpTab === 'run') {
    body = `
      <div class="kb-strafe-tip" style="margin-bottom:8px">逐条粘贴到魔兽聊天框回车，只保存当前角色的按键绑定。技能和宏需按上图手动摆放。</div>
      <div class="kb-run-list">
        ${(d.runScripts || []).map((sc, i) => `
          <div class="kb-run-item">
            <div class="kb-run-item-head">
              <b>命令 ${i + 1} / ${d.runScripts.length}（${sc.length} 字符）</b>
              <button type="button" data-kb-copy-text="${esc(sc)}" style="height:24px;padding:0 9px;font-size:11.5px">复制</button>
            </div>
            <code>${esc(sc)}</code>
          </div>`).join('')}
      </div>`;
  } else {
    body = `
      <textarea class="kb-code-box" readonly>${esc(d.wtfText)}</textarea>
      <div class="kb-imp-actions">
        <button type="button" class="gold" id="kbDownloadWtf">${icon('download')} 下载 bindings-cache.wtf</button>
        <button type="button" data-kb-copy-text="${esc(d.wtfText)}">${icon('copy')} 复制内容</button>
      </div>
      <ol class="kb-steps">
        <li>完全退出游戏客户端。</li>
        <li>将下载的 <code>bindings-cache.wtf</code> 放入 <code>_forever_/WTF/Account/账号/服务器/角色名/</code>（请先备份原文件）。</li>
        <li>重新登录游戏即可生效（仅含快捷按键绑定；如需同时自动摆放动作条技能请使用「插件一键导入」）。</li>
      </ol>`;
  }
  return `<div class="box kb-import">
    <h3><span>导入键位与动作条到游戏</span><small style="font-size:11.5px;color:var(--muted)">${esc(d.clsName)} · ${esc(d.specName)}</small></h3>
    <div class="kb-imp-tabs">
      <button type="button" class="kb-imp-tab${kbImpTab === 'addon' ? ' active' : ''}" data-kb-imptab="addon">插件一键导入</button>
      <button type="button" class="kb-imp-tab${kbImpTab === 'run' ? ' active' : ''}" data-kb-imptab="run">免插件 /run</button>
      <button type="button" class="kb-imp-tab${kbImpTab === 'wtf' ? ' active' : ''}" data-kb-imptab="wtf">WTF 键位文件</button>
    </div>
    ${body}
  </div>`;
}

function kbFuryGuide(slots) {
  const byName = new Map(slots.map(s => [s.name, s]));
  const key = name => byName.get(name)?.keyShort || '未绑定';
  const pair = (a, b, role, desc) => ({
    keys: [key(a), key(b)].join(' · '), title: [a, b].join(' / '), role, desc,
  });
  const paged = ['嗜血', '旋风斩', '英勇打击', '顺劈斩', '斩杀', '拳击', '拦截', '压制', '狂暴姿态']
    .filter(name => byName.get(name)?.bar === 1);
  return {
    summary: `嗜血 ${key('嗜血')}、旋风斩 ${key('旋风斩')}。怒气有余时，单体按 ${key('英勇打击')} 排英勇，多目标按 ${key('顺劈斩')} 排顺劈。低于 20% 血量用 ${key('斩杀')} 斩杀。`,
    warning: paged.length ? `当前自定义方案的${paged.join('、')}会随姿态翻页。可拖到动作条 2 或 3，或点「重置为推荐」采用新布局。` : '',
    rules: [
      pair('嗜血', '旋风斩', 'core', '起手先打嗜血，旋风斩兼顾单体和群体。'),
      pair('英勇打击', '顺劈斩', 'aoe', '两者都占下一次普攻，按目标数量二选一。'),
      pair('斩杀', '断筋', 'core', '低血量时留怒斩杀，追击时用断筋减速。'),
      pair('拳击', '拦截', 'interrupt', '打断读条或快速贴身。装好突进宏后，脱战时同键冲锋。'),
      pair('压制', '狂暴姿态', 'mobility', '敌人躲闪后可切战斗姿态打压制，打完切回狂暴。'),
      pair('血性狂暴', '鲁莽挥击', 'buff', '前者用生命换怒气，后者让接下来的近战攻击额外回怒。'),
      pair('死亡之愿', '鲁莽', 'burst', '两招分开按，开之前留意额外承伤。'),
      pair('狂暴之怒', '盾墙', 'def', '狂暴之怒应对恐惧。盾墙需要防御姿态和盾牌。'),
    ],
  };
}

function renderKeybindsBody() {
  const host = $('keybinds');
  if (!host || !kbMeta || !kbData) return;
  const cdef = kbMeta.classes.find(c => c.id === kbCls);
  const d = kbData;
  const hasCustom = Boolean(kbLoadCustom());
  const fury = d.cls === 'WARRIOR' && d.spec === 'Fury' ? kbFuryGuide(kbFlattenSlots(d)) : null;

  const clsRow = kbMeta.classes.map(c =>
    `<button type="button" class="kb-cls-btn${c.id === kbCls ? ' active' : ''}" style="--cls-c:${c.color}" data-kb-cls="${c.id}"><i></i>${esc(c.name)}</button>`
  ).join('');

  const specRow = cdef.specs.map(s =>
    `<button type="button" class="kb-spec-btn${s.id === kbSpec ? ' active' : ''}" data-kb-spec="${s.id}">
      <span>${esc(s.name)}</span><span class="kb-role-tag ${s.role}">${KB_ROLE_ZH[s.role] || s.role}</span>
    </button>`
  ).join('');

  const presetRow = kbMeta.presets.map(p =>
    `<button type="button" class="kb-preset-btn${p.id === kbPreset ? ' active' : ''}" data-kb-preset="${p.id}" title="${esc(p.desc)}">${esc(p.name)}</button>`
  ).join('');

  // Lead with the rotation while keeping game bar IDs and export order intact.
  const displayBars = fury ? [d.bars[1], d.bars[0], d.bars[2]] : d.bars;
  const barsHtml = displayBars.map(b => `
    <div class="kb-bar-block">
      <div class="kb-bar-title">
        <b>${esc(b.name)}</b>
        <small>${esc(b.desc)}</small>
      </div>
      <div class="kb-slot-grid">
        ${b.slots.map(s => {
          const sel = kbSelected.bar === s.bar && kbSelected.slot === s.slot;
          const cap = kbCapturing && kbCapturing.bar === s.bar && kbCapturing.slot === s.slot;
          return `<div class="kb-slot${sel ? ' selected' : ''}${cap ? ' capturing' : ''}" style="--rc:${s.roleColor}"
            draggable="true" data-kb-bar="${s.bar}" data-kb-slot="${s.slot}"
            title="${esc(s.name)} [${esc(s.key || '未绑定')}] — ${esc(s.tip)}">
            <div class="kb-ico-wrap">
              <img loading="lazy" src="/icons/${s.icon || 0}.png" alt="">
              <span class="kb-key-cap${s.key ? '' : ' empty'}">${esc(cap ? '按键…' : (s.keyShort || '—'))}</span>
              ${s.macroName ? `<span class="kb-m-tag" title="含实用宏：${esc(s.macroName)}">宏</span>` : ''}
            </div>
            <span class="kb-slot-nm">${esc(s.name)}</span>
          </div>`;
        }).join('')}
      </div>
    </div>`).join('');

  const legendHtml = Object.entries(kbMeta.roles || {}).map(([rk, rv]) =>
    `<span class="kb-legend-item" style="--rc:${rv.color}"><i></i>${esc(rv.label)}</span>`
  ).join('');

  const macrosHtml = (d.macros || []).length
    ? `<div class="kb-macro-grid">${d.macros.map(m => `
        <div class="kb-macro-item">
          <div class="kb-macro-head">
            <div class="kb-macro-left">
              <img loading="lazy" src="/icons/${m.icon || 0}.png" alt="">
              <div><b>${esc(m.name)}</b><small>动作条 ${m.bar} · 键位 ${esc(m.keyShort || '未绑定')}</small></div>
            </div>
            <button type="button" data-kb-copy-macro="${esc(m.body)}" style="height:26px;padding:0 9px;font-size:11.5px">复制宏</button>
          </div>
          <pre class="kb-macro-code">${esc(m.body)}</pre>
        </div>`).join('')}</div>`
    : `<div class="kb-strafe-tip">当前专精以原生技能为主，点击任意动作条格可查看使用建议。</div>`;

  const rulesHtml = (fury?.rules || kbMeta.rules || []).map(r => {
    const rc = kbMeta.roles?.[r.role]?.color || '#f0b95b';
    return `<div class="kb-rule-row" style="--rc:${rc}">
      <span class="kb-rule-k">${esc(r.keys)}</span>
      <div class="kb-rule-b"><b>${esc(r.title)}</b><small>${esc(r.desc)}</small></div>
    </div>`;
  }).join('');

  host.innerHTML = `
    <div class="box kb-top">
      <div class="kb-row">
        <div class="kb-cls-row">${clsRow}</div>
        <button type="button" id="kbGoTalents" style="height:32px;padding:0 12px;font-size:12.5px">查看 ${esc(d.clsName)} 天赋大厅 →</button>
      </div>
      <div class="kb-row">
        <div class="kb-spec-row">${specRow}</div>
      </div>
      <div class="kb-preset-bar">
        <div class="kb-preset-row"><span style="font-size:12.5px;color:var(--muted);margin-right:4px">按键手型：</span>${presetRow}</div>
        <div style="display:flex;gap:8px;align-items:center">
          ${hasCustom ? `<span class="kb-role-tag dps">已自定义</span><button type="button" id="kbResetBtn" style="height:30px;padding:0 11px;font-size:12px">重置为推荐</button>` : ''}
        </div>
      </div>
      <div class="kb-summary">
        <div class="kb-summary-head">
          <b>${esc(d.clsName)} · ${esc(d.specName)} 推荐手感说明</b>
          <span class="kb-role-tag ${d.specRole}">${KB_ROLE_ZH[d.specRole] || d.specRole} · 3 动作条 36 键</span>
        </div>
        <div>${esc(fury?.summary || d.summary)}</div>
        ${d.stanceNote ? `<div class="kb-stance-tip">${esc(fury?.warning || d.stanceNote)}</div>` : ''}
        <div class="kb-strafe-tip">${esc(d.strafeTip)}</div>
      </div>
    </div>

    <div class="kb-main">
      <div>
        <div class="box kb-bars-card">
          <div class="kb-bars-head">
            <h2>推荐动作条排列（点击选中/改键 · 拖拽可任意互换技能）</h2>
            <span class="kb-bars-hint">共 36 格 · 支持一键导入游戏</span>
          </div>
          ${barsHtml}
          <div class="kb-legend">${legendHtml}</div>
        </div>
        ${kbRenderKeyboard()}
      </div>
      <div class="kb-side">
        ${kbRenderInspector()}
        ${kbRenderImportPanel()}
      </div>
    </div>

    <div class="kb-bottom">
      <div class="box kb-macros-card">
        <h3>本专精配套实用宏（导入 GVKEY1 时可勾选自动创建）</h3>
        ${macrosHtml}
      </div>
      <div class="box kb-rules-card">
        <h3>${fury ? '狂暴战实战键位速查' : '跨全职业统一肌肉记忆法则'}</h3>
        <div class="kb-rules-list">${rulesHtml}</div>
      </div>
    </div>`;

  kbBindEvents(host);
}

async function kbApplySlotChange(mutator, toastMsg) {
  const slots = kbFlattenSlots().map(s => ({ ...s }));
  mutator(slots);
  kbSaveCustom(slots);
  try {
    kbData = await kbReexportCustom(slots);
    renderKeybindsBody();
    if (toastMsg) toast(toastMsg);
  } catch (e) {
    toast(e.message || '更新失败');
  }
}

function kbHandleCapture(ev) {
  if (!kbCapturing || page !== 'keybinds') return;
  if (ev.type === 'keydown' && ev.key === 'Escape') {
    ev.preventDefault();
    kbCapturing = null;
    renderKeybindsBody();
    return;
  }
  if (ev.type === 'keydown' && (ev.key === 'Backspace' || ev.key === 'Delete')) {
    ev.preventDefault();
    const target = kbCapturing;
    kbCapturing = null;
    kbApplySlotChange(slots => {
      const s = slots.find(x => x.bar === target.bar && x.slot === target.slot);
      if (s) s.key = '';
    }, '已清除该槽位按键');
    return;
  }
  const token = kbEventToWowKey(ev);
  if (!token) return;
  ev.preventDefault();
  ev.stopPropagation();
  const target = kbCapturing;
  kbCapturing = null;
  kbApplySlotChange(slots => {
    for (const s of slots) {
      if (s.key === token && !(s.bar === target.bar && s.slot === target.slot)) s.key = '';
    }
    const me = slots.find(x => x.bar === target.bar && x.slot === target.slot);
    if (me) me.key = token;
  }, `已将按键设为 ${token}`);
}

window.addEventListener('keydown', kbHandleCapture, true);
window.addEventListener('mousedown', ev => {
  if (kbCapturing && ev.button >= 1) kbHandleCapture(ev);
}, true);

function kbBindEvents(host) {
  host.querySelectorAll('[data-kb-cls]').forEach(btn => {
    btn.onclick = () => {
      const nc = btn.dataset.kbCls;
      if (nc === kbCls) return;
      kbCls = nc;
      const cdef = kbMeta.classes.find(c => c.id === kbCls);
      kbSpec = cdef?.specs?.[0]?.id || '';
      kbCapturing = null;
      kbSelected = { bar: 1, slot: 1 };
      syncHash('push');
      renderKeybindsHall();
    };
  });

  host.querySelectorAll('[data-kb-spec]').forEach(btn => {
    btn.onclick = () => {
      const ns = btn.dataset.kbSpec;
      if (ns === kbSpec) return;
      kbSpec = ns;
      kbCapturing = null;
      kbSelected = { bar: 1, slot: 1 };
      syncHash('push');
      renderKeybindsHall();
    };
  });

  host.querySelectorAll('[data-kb-preset]').forEach(btn => {
    btn.onclick = () => {
      const np = btn.dataset.kbPreset;
      if (np === kbPreset) return;
      kbPreset = np;
      kbCapturing = null;
      syncHash('replace');
      renderKeybindsHall();
    };
  });

  host.querySelectorAll('[data-kb-mod]').forEach(btn => {
    btn.onclick = () => {
      kbKbdMod = btn.dataset.kbMod;
      renderKeybindsBody();
    };
  });

  host.querySelectorAll('[data-kb-imptab]').forEach(btn => {
    btn.onclick = () => {
      kbImpTab = btn.dataset.kbImptab;
      renderKeybindsBody();
    };
  });

  const goTal = $('kbGoTalents');
  if (goTal) {
    goTal.onclick = () => {
      if (typeof openTalentHall === 'function') openTalentHall(kbCls, kbSpec, '', true);
    };
  }

  const resetBtn = $('kbResetBtn');
  if (resetBtn) {
    resetBtn.onclick = () => {
      kbClearCustom();
      kbCapturing = null;
      renderKeybindsHall();
      toast('已恢复该专精默认推荐排列与键位');
    };
  }

  // Action bar slot click, double-click to bind, hover highlight, drag-and-drop swap
  host.querySelectorAll('.kb-slot').forEach(el => {
    const bar = Number(el.dataset.kbBar);
    const slot = Number(el.dataset.kbSlot);
    el.onclick = () => {
      if (kbSelected.bar === bar && kbSelected.slot === slot) {
        kbCapturing = (kbCapturing && kbCapturing.bar === bar && kbCapturing.slot === slot) ? null : { bar, slot };
      } else {
        kbSelected = { bar, slot };
        kbCapturing = null;
      }
      renderKeybindsBody();
    };
    el.ondragstart = e => {
      kbDragSrc = { bar, slot };
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', `${bar}:${slot}`); } catch {}
    };
    el.ondragover = e => {
      e.preventDefault();
      el.classList.add('drag-over');
    };
    el.ondragleave = () => el.classList.remove('drag-over');
    el.ondrop = e => {
      e.preventDefault();
      el.classList.remove('drag-over');
      if (!kbDragSrc || (kbDragSrc.bar === bar && kbDragSrc.slot === slot)) return;
      const src = kbDragSrc;
      kbDragSrc = null;
      kbApplySlotChange(slots => {
        const a = slots.find(x => x.bar === src.bar && x.slot === src.slot);
        const b = slots.find(x => x.bar === bar && x.slot === slot);
        if (!a || !b) return;
        const fields = ['name', 'role', 'tip', 'kind', 'spellId', 'macroName', 'macroBody', 'icon', 'desc'];
        for (const f of fields) {
          const tmp = a[f]; a[f] = b[f]; b[f] = tmp;
        }
      }, '已互换两个技能槽位（按键位置保持不变）');
    };
  });

  // Keyboard heatmap click -> select corresponding action slot
  host.querySelectorAll('[data-kb-kbar]').forEach(el => {
    el.onclick = () => {
      kbSelected = { bar: Number(el.dataset.kbKbar), slot: Number(el.dataset.kbKslot) };
      kbCapturing = null;
      renderKeybindsBody();
    };
  });

  const bindBtn = $('kbBindBtn');
  if (bindBtn) {
    bindBtn.onclick = () => {
      const isCap = kbCapturing && kbCapturing.bar === kbSelected.bar && kbCapturing.slot === kbSelected.slot;
      kbCapturing = isCap ? null : { ...kbSelected };
      renderKeybindsBody();
    };
  }

  const unbindBtn = $('kbUnbindBtn');
  if (unbindBtn) {
    unbindBtn.onclick = () => {
      const target = { ...kbSelected };
      kbCapturing = null;
      kbApplySlotChange(slots => {
        const me = slots.find(x => x.bar === target.bar && x.slot === target.slot);
        if (me) me.key = '';
      }, '已清除该槽位按键');
    };
  }

  const copyGv = $('kbCopyGvKey');
  if (copyGv) {
    copyGv.onclick = () => {
      copyText(kbData.gvkey1, '已复制 GVKEY1 导入串！进游戏输入 /gvk 粘贴即可一键导入');
    };
  }

  const instBtn = $('kbInstallAddon');
  if (instBtn) {
    instBtn.onclick = async () => {
      instBtn.disabled = true;
      try {
        const resp = await fetch('/api/keybinds/install-addon', {
          method: 'POST',
          headers: { 'X-Goldvein-Sync': '1' },
        });
        const j = await resp.json();
        if (!resp.ok) throw Error(j.error || '安装失败');
        if (kbMeta) kbMeta.addonInstalled = true;
        toast(`GoldveinSync v${j.version} 已同步至游戏插件目录！进游戏 /reload 后输入 /gvk 即可导入`);
        renderKeybindsBody();
      } catch (e) {
        toast(e.message || '安装插件失败');
      } finally {
        instBtn.disabled = false;
      }
    };
  }

  const dlWtf = $('kbDownloadWtf');
  if (dlWtf) {
    dlWtf.onclick = () => {
      const blob = new Blob([kbData.wtfText], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `bindings-cache-${kbCls.toLowerCase()}-${kbSpec.toLowerCase()}.wtf`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast('已下载 bindings-cache.wtf（放入角色 WTF 目录后重命名覆盖）');
    };
  }

  host.querySelectorAll('[data-kb-copy-macro]').forEach(btn => {
    btn.onclick = () => copyText(btn.dataset.kbCopyMacro, '已复制宏内容到剪贴板');
  });

  host.querySelectorAll('[data-kb-copy-text]').forEach(btn => {
    btn.onclick = () => copyText(btn.dataset.kbCopyText, '已复制到剪贴板');
  });
}
