'use strict';

// Map and model state live only for the duration of the current database detail.
let dbViewer;
function dbDispose3D() {
  dbViewer?.dispose();
  dbViewer = null;
}

const mapRoles = {
  start: ['!', '接取'], end: ['?', '交付'], objective: ['◆', '目标'],
  both: ['!?', '接取与交付'], spawn: ['◆', '刷新点'], entrance: ['↳', '副本入口'],
};
function mapSymbol(role) {
  return `<span class="atlas-symbol ${role}" aria-hidden="true">${mapRoles[role][0]}</span>`;
}

function atlasPanel(label) {
  return `<section class="box atlas" aria-label="${label}">
    <div class="atlas-bar"><strong>${label}</strong><select aria-label="地图区域" hidden></select>
      <div class="atlas-controls">
        <button data-zoom="-1" aria-label="缩小地图" title="缩小">−</button>
        <button data-zoom="1" aria-label="放大地图" title="放大">＋</button>
        <button data-zoom="0" aria-label="重置地图" title="重置地图">复位</button>
      </div>
    </div>
    <div class="atlas-window">
      <div class="atlas-surface"><img draggable="false" alt=""><div class="atlas-pins"></div></div>
      <span class="atlas-status">正在读取游戏地图…</span>
    </div>
    <div class="atlas-readout" aria-live="polite"></div>
    <div class="atlas-key"></div>
    <details class="atlas-points"><summary></summary><div></div></details>
  </section>`;
}

function bindAtlas(data) {
  const panel = document.querySelector('#dbBody .atlas');
  if (!panel) return;
  const find = s => panel.querySelector(s);
  const select = find('select'), frame = find('.atlas-window'), surface = find('.atlas-surface');
  const status = find('.atlas-status'), img = find('img'), pins = find('.atlas-pins');
  const key = find('.atlas-key'), info = find('.atlas-readout'), points = find('details');
  const zones = new Map();
  const order = ['start', 'objective', 'end', 'spawn'];
  const groups = data.locations || (data.spawns || []).map(s => ({
    ...s, role: 'spawn', name: (data.npc || data.object).name,
  }));
  for (const group of [...groups].sort((a, b) => order.indexOf(a.role) - order.indexOf(b.role))) {
    if (!zones.has(group.zoneId)) zones.set(group.zoneId, { name: group.zone, entries: [] });
    zones.get(group.zoneId).entries.push(group);
  }
  if (!zones.size) {
    panel.classList.add('no-zone');
    status.textContent = '暂无可定位的区域或坐标';
    return;
  }
  for (const [id, zone] of zones) {
    const tags = new Set(zone.entries.map(g => g.entrance ? '入口' : g.floor ? '副本内' :
      data.quest ? mapRoles[g.role][1] : ''));
    tags.delete('');
    select.add(new Option(zone.name + (zones.size > 1 && tags.size ? ' · ' + [...tags].join('/') : ''), id));
  }
  select.hidden = zones.size === 1;
  if (select.hidden) find('strong').textContent = select.options[0].text;
  let zoom = 1, px = 0, py = 0, drag, active = null;
  function transform() {
    const limit = (zoom - 1) / 2;
    px = Math.max(-limit, Math.min(limit, px));
    py = Math.max(-limit, Math.min(limit, py));
    surface.style.transform = `translate(${px * 100}%,${py * 100}%) scale(${zoom})`;
    surface.style.setProperty('--pin-size', 1 / zoom);
    frame.classList.toggle('zoomed', zoom > 1);
    find('[data-zoom="-1"]').disabled = zoom <= 1;
    find('[data-zoom="1"]').disabled = zoom >= 5;
  }
  function scale(next, x = 0, y = 0) {
    const z = Math.max(1, Math.min(5, next));
    px = x - (x - px) * z / zoom;
    py = y - (y - py) * z / zoom;
    zoom = z;
    transform();
  }
  panel.querySelectorAll('[data-zoom]').forEach(b => {
    b.onclick = () => {
      const delta = Number(b.dataset.zoom);
      scale(delta ? zoom + delta : 1);
    };
  });
  frame.onwheel = e => {
    if (!e.ctrlKey && zoom === 1) return;
    e.preventDefault();
    const rect = frame.getBoundingClientRect();
    scale(zoom + (e.deltaY > 0 ? -0.5 : 0.5), (e.clientX - rect.left) / rect.width - .5,
      (e.clientY - rect.top) / rect.height - .5);
  };
  frame.onpointerdown = e => {
    if (zoom === 1 || e.target.closest('button')) return;
    drag = [e.clientX, e.clientY, px, py];
    frame.setPointerCapture(e.pointerId);
  };
  frame.onpointermove = e => {
    if (!drag) return;
    px = drag[2] + (e.clientX - drag[0]) / frame.clientWidth;
    py = drag[3] + (e.clientY - drag[1]) / frame.clientHeight;
    transform();
  };
  frame.onlostpointercapture = () => { drag = null; };

  function renderZone() {
    const zone = zones.get(Number(select.value));
    scale(1);
    status.textContent = '正在读取游戏地图…';
    status.hidden = false;
    surface.hidden = true;
    img.onload = () => { status.hidden = true; surface.hidden = false; };
    img.onerror = () => { status.textContent = '本机暂缺这张地图，已保留位置记录'; };
    img.alt = zone.name + '区域地图';
    img.src = `/maps/${select.value}.png`;
    const byXY = new Map();
    zone.entries.forEach((g, index) => {
      g.coords.forEach(([x, y]) => {
        const xy = `${x}, ${y}`;
        if (!byXY.has(xy)) byXY.set(xy, {x, y, xy, indices: []});
        byXY.get(xy).indices.push(index);
      });
    });
    const markers = [...byXY.values()];
    const label = g => g.entrance || g.name;
    const role = g => g.entrance ? 'entrance' : g.role;
    pins.classList.toggle('dense', markers.length > 65);
    function show(i, center = false) {
      const m = markers[i];
      active?.classList.remove('selected');
      if (!m) {
        info.textContent = zone.entries[0].floor ? '副本楼层图，暂无该目标的具体位置' : '仅记录了所在区域，暂无精确点位';
        return;
      }
      active = pins.children[i];
      active.classList.add('selected');
      if (center) {
        zoom = Math.max(zoom, 2);
        px = (.5 - m.x / 100) * zoom;
        py = (.5 - m.y / 100) * zoom;
        transform();
      }
      info.innerHTML = `<b>${m.xy}</b>` + m.indices.map(j => {
        const g = zone.entries[j];
        const name = g.entrance ? g.entrance + '（非刷新点）' : g.name;
        const target = g.kind && data.quest ? `<button class="plain" data-db-open="${g.kind}:${g.id}">${esc(name)} ›</button>` : esc(name);
        return `<span>${g.approx ? '大致位置' : mapRoles[role(g)][1]} · ${target}${g.item ? ' · ' + esc(g.item) : ''}</span>`;
      }).join('');
    }
    pins.innerHTML = markers.map((m, i) => {
      const entries = m.indices.map(j => zone.entries[j]);
      const roles = entries.map(role);
      const type = roles.includes('start') && roles.includes('end') ? 'both' : roles[0];
      const title = esc(entries.map(g => mapRoles[role(g)][1] + ' · ' + label(g)).join(' / ') + '  ' + m.xy);
      return `<button class="atlas-pin ${type}" data-index="${i}" style="left:${m.x}%;top:${m.y}%" title="${title}" aria-label="${title}">${mapSymbol(type)}</button>`;
    }).join('');
    const names = zone.entries.map(g => mapRoles[role(g)][1] + ' · ' + label(g));
    key.innerHTML = data.quest ? zone.entries.map((g, j) => {
      if (!g.coords.length) return '';
      const duplicate = names.indexOf(names[j]) !== names.lastIndexOf(names[j]);
      const suffix = duplicate ? ' #' + g.id : '';
      return `<button data-group="${j}">${mapSymbol(role(g))}${esc(names[j] + suffix)}${g.coords.length > 1 ? ` (${g.coords.length})` : ''}</button>`;
    }).join('') : '';
    key.onclick = e => {
      const btn = e.target.closest('[data-group]');
      if (!btn) return;
      const group = Number(btn.dataset.group);
      const filter = !btn.classList.contains('selected');
      for (const b of key.children) b.classList.toggle('selected', filter && b === btn);
      markers.forEach((m, i) => { pins.children[i].hidden = filter && !m.indices.includes(group); });
      scale(1);
      show(markers.findIndex(m => m.indices.includes(group)));
    };
    points.hidden = !markers.length;
    points.open = false;
    find('summary').textContent = `查看全部 ${markers.length} 个坐标`;
    find('details div').innerHTML = '';
    points.ontoggle = () => {
      if (points.open) find('details div').innerHTML = markers.map((m, i) =>
        `<button data-index="${i}">${m.xy}</button>`).join('');
    };
    panel.onclick = e => {
      const btn = e.target.closest('[data-index]');
      if (!btn) return;
      const i = Number(btn.dataset.index);
      if (pins.children[i].hidden) key.querySelector('.selected')?.click();
      show(i, points.contains(btn));
    };
    show(0);
  }
  select.onchange = renderZone;
  renderZone();
}

function creaturePanel(n) {
  return `<div class="creature-view">
    <canvas aria-label="${esc(n.name)}的三维模型，可拖动旋转和滚轮缩放"></canvas>
    <div class="creature-status">正在读取游戏模型…</div>
    <div class="creature-tools" hidden>
      <button data-model="spin" aria-pressed="false">旋转</button>
      <button data-model="in" aria-label="放大模型">＋</button>
      <button data-model="out" aria-label="缩小模型">−</button>
      <button data-model="reset">复位</button>
    </div>
  </div><div class="creature-source"></div>`;
}

async function bindCreature(n) {
  const root = document.querySelector('#dbBody .creature-view');
  const status = root.querySelector('.creature-status');
  try {
    const model = await api('db/model', { id: n.id });
    if (!root.isConnected || page !== 'db') return;
    if (!model.available) {
      status.textContent = model.reason + (model.missingDisplay ? '。在游戏中遇到该角色并退出游戏后可重新查看。' : '');
      return;
    }
    const viewer = dbViewer = new Wow3DViewer(root.querySelector('canvas'));
    if (!viewer.ok) {
      status.textContent = '浏览器未启用 WebGL，无法展示模型';
      return;
    }
    if (!await viewer.setCreature(model)) throw Error();
    status.hidden = true;
    const tools = root.querySelector('.creature-tools');
    tools.hidden = false;
    root.nextElementSibling.textContent = `拖动旋转 · 滚轮缩放　${model.source} #${model.displayId}`;
    tools.onclick = e => {
      switch (e.target.dataset.model) {
        case 'spin': e.target.setAttribute('aria-pressed', String(viewer.toggleSpin())); break;
        case 'in': viewer.zoom(-.35); break;
        case 'out': viewer.zoom(.35); break;
        case 'reset':
          viewer.autoSpin = false;
          tools.firstElementChild.setAttribute('aria-pressed', 'false');
          viewer.resetView();
      }
    };
  } catch {
    status.textContent = '无法读取本机模型或贴图';
  }
}
