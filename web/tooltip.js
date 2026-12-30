'use strict';
(() => {
  // Authentic WoW item quality palette (tuned for dark obsidian tooltip bg).
  const WOW_Q = ['#9d9d9d', '#ffffff', '#1eff00', '#3b9eff', '#c278ff', '#ff8000', '#e6cc80'];
  const cache = new Map();
  let cacheSnap = '';
  let el = null;
  let activeEl = null;
  let reqToken = 0;
  let lastX = 0, lastY = 0;

  function ensureEl() {
    if (!el) {
      el = document.createElement('div');
      el.id = 'wow-tooltip';
      el.setAttribute('role', 'tooltip');
      el.hidden = true;
      document.body.appendChild(el);
    }
    return el;
  }

  function wowCoins(copper) {
    if (copper == null || !Number.isFinite(copper)) return '—';
    const neg = copper < 0 ? '−' : '';
    const a = Math.round(Math.abs(copper));
    const g = Math.floor(a / 10000);
    const s = Math.floor((a % 10000) / 100);
    const c = a % 100;
    const parts = [];
    if (g) parts.push(`<span class="cval">${g.toLocaleString('zh-CN')}<i class="wt-coin g"></i></span>`);
    if (s || g) parts.push(`<span class="cval">${s}<i class="wt-coin s"></i></span>`);
    if (c || !parts.length) parts.push(`<span class="cval">${c}<i class="wt-coin c"></i></span>`);
    return `<span class="wt-coins">${neg}${parts.join('')}</span>`;
  }

  function fmtCd(sec) {
    if (!sec) return '';
    if (sec >= 86400) return count(sec / 86400) + ' 天';
    if (sec >= 3600) return count(sec / 3600) + ' 小时';
    return count(sec / 60) + ' 分钟';
  }

  function findPlanCtx(target) {
    const pk = target.dataset.ttPlan;
    if (pk && typeof data !== 'undefined' && data?.plans) {
      return data.plans.find(p => keyOf(p) === pk) || null;
    }
    const ci = target.dataset.ttCombo;
    if (ci != null && ci !== '') {
      const c = (typeof combo !== 'undefined' && combo) || (typeof data !== 'undefined' && data?.portfolio);
      return c?.actions?.[+ci] || null;
    }
    return null;
  }

  function renderHtml(d, target) {
    const qColor = WOW_Q[d.quality] || '#ffffff';
    const box = ensureEl();
    box.style.setProperty('--tt-q', qColor);

    const lines = [];
    // 1. Header: icon + quality-colored name + item ID
    lines.push(`<div class="wt-head">
      <span class="wt-icon"><img src="/icons/${d.icon || 0}.png" alt=""></span>
      <div class="wt-title-wrap">
        <div class="wt-title">${esc(d.name)}</div>
        <div class="wt-id">#${d.id}${d.craft?.spell > 0 ? ' · 法术 #' + d.craft.spell : ''}</div>
      </div>
    </div>`);

    // 2. Item level (WoW gold)
    if (d.itemLevel > 0) lines.push(`<div class="wt-ilvl">物品等级 ${d.itemLevel}</div>`);
    // Rankings belong to this result, never to the shared item cache.
    if (target.dataset.ttRanks) {
      const [title, ...rows] = target.dataset.ttRanks.split('\n');
      lines.push(`<div class="wt-ranks"><div class="wt-muted">${esc(title)}</div>
        ${rows.map(row => `<div class="wt-amber">${esc(row)}</div>`).join('')}</div>`);
    }

    // 3. Binding (white)
    if (d.bonding) lines.push(`<div class="wt-white">${esc(d.bonding)}</div>`);

    // 4. Slot / Category + Subclass (classic WoW left/right split)
    const leftType = d.slot || d.category || '';
    const rightType = d.subclass && d.subclass !== leftType ? d.subclass : '';
    if (leftType || rightType) {
      lines.push(`<div class="wt-row wt-white"><span>${esc(leftType)}</span><span>${esc(rightType)}</span></div>`);
    }

    // 5. Weapon damage / DPS / speed & Armor (authentic WoW order)
    if (d.dmgMax > 0) {
      lines.push(`<div class="wt-row wt-white"><span>${d.dmgMin} - ${d.dmgMax} 伤害</span>${d.speed > 0 ? `<span>速度 ${d.speed.toFixed(2)}</span>` : ''}</div>`);
      if (d.dps > 0) lines.push(`<div class="wt-white">（每秒伤害 ${Number(d.dps).toFixed(1)}）</div>`);
    } else if (d.dps > 0) {
      lines.push(`<div class="wt-white">每秒增加 ${Number(d.dps).toFixed(1)} 点伤害</div>`);
    } else if (d.speed > 0) {
      lines.push(`<div class="wt-row wt-white"><span>武器</span><span>速度 ${d.speed.toFixed(2)}</span></div>`);
    }
    if (d.armor > 0) {
      lines.push(`<div class="wt-white">${d.armor.toLocaleString('zh-CN')} 点护甲</div>`);
    }

    // 6. Primary & resistance stats (white) vs secondary/rating stats (green)
    const WHITE_STATS = new Set([1, 3, 4, 5, 6, 7, 51, 52, 53, 54, 55, 56, 124]);
    const greenStats = [];
    if (d.stats?.length) {
      for (const s of d.stats) {
        if (typeof s === 'string') {
          greenStats.push(s);
        } else if (s && s.text) {
          if (WHITE_STATS.has(s.id)) {
            lines.push(`<div class="wt-white">${esc(s.text)}</div>`);
          } else {
            greenStats.push(s.text);
          }
        }
      }
    }

    // 7. Secondary numeric stats + green item effects (authentic WoW order: above Req Level)
    for (const st of greenStats) {
      lines.push(`<div class="wt-green">${esc(st)}</div>`);
    }
    if (d.effects?.length) {
      for (const ef of d.effects) {
        const trig = Array.isArray(ef) ? ef[0] : '装备';
        const txt = Array.isArray(ef) ? ef[1] : String(ef);
        if (txt) lines.push(`<div class="wt-green">${esc(trig)}：${esc(txt)}</div>`);
      }
    }

    // 8. Required level / profession skill
    if (d.reqLevel > 0) lines.push(`<div class="wt-white">需要等级 ${d.reqLevel}</div>`);
    if (d.craft?.prof && d.craft.skill > 0) {
      lines.push(`<div class="wt-white">需要 ${esc(d.craft.prof)} (${d.craft.skill})</div>`);
    }
    if (d.craft?.specReq) {
      lines.push(`<div class="wt-amber">需要专精：${esc(d.craft.specReq)}</div>`);
    }

    // 9. Set & Quest & Source
    if (d.setName) {
      lines.push(`<div class="wt-amber" style="margin-top:4px">${esc(d.setName)}</div>`);
      if (d.setBonuses?.length) {
        for (const [n, txt] of d.setBonuses.slice(0, 4)) {
          lines.push(`<div class="wt-muted">(${n}) 套装：${esc(txt)}</div>`);
        }
      }
    }
    if (d.startQuestId > 0) {
      lines.push(`<div class="wt-amber">该物品将触发一个任务 (#${d.startQuestId})</div>`);
    }
    if (d.gearSrc) {
      lines.push(`<div class="wt-cyan">来源：${esc(d.gearSrc.replace(/\|/g, ' · '))}</div>`);
    }
    if (d.exchangeCost) {
      lines.push(`<div class="wt-amber">兑换：<b>${esc(d.exchangeCost)}</b></div>`);
    }

    // 7. Green Use/Effect text + Gold flavor description
    if (d.desc) {
      const isUse = d.isRecipe || /^(使用|装备|击中时可能|教你学会|Teaches|Use:|Equip:)/.test(d.desc);
      if (isUse) {
        const txt = /^(使用|装备|击中时可能|Use:|Equip:)/.test(d.desc) ? d.desc : '使用：' + d.desc;
        lines.push(`<div class="wt-green">${esc(txt)}</div>`);
      } else {
        lines.push(`<div class="wt-flavor">“${esc(d.desc)}”</div>`);
      }
    }
    if (d.spellEffect) {
      lines.push(`<div class="wt-green">效果：${esc(d.spellEffect)}</div>`);
    }

    // 8. Crafting / Recipe section
    if (d.craft) {
      const cr = d.craft;
      const metaBits = [];
      if (craftPerRun(cr)) metaBits.push('制作 ' + craftPerRun(cr));
      if (cr.cd > 0) metaBits.push(`冷却 ${fmtCd(cr.cd)}`);
      if (cr.station) metaBits.push(`地点：${cr.station}`);
      if (cr.tools?.length) metaBits.push(`工具：${cr.tools.join('、')}`);
      if (cr.yieldMin > 1) metaBits.push(`最低产量 ×${cr.yieldMin}`);
      const hasCraftBody = cr.outputName || cr.mats?.length || metaBits.length || cr.learn || cr.cost != null || cr.missingMats?.length;
      if (hasCraftBody) {
        lines.push('<div class="wt-sep"></div>');
        if (cr.outputName) {
          const oq = WOW_Q[cr.outputQuality] || '#ffffff';
          lines.push(`<div class="wt-row"><span>成品：<b style="color:${oq}">${esc(cr.outputName)}</b></span>${cr.outputLow ? wowCoins(cr.outputLow) : ''}</div>`);
        }
        if (metaBits.length) lines.push(`<div class="wt-cyan">${esc(metaBits.join(' · '))}</div>`);
        if (cr.mats?.length) {
          lines.push(`<div class="wt-mats">材料：${cr.mats.map(m => `${esc(m.name)} ×${m.qty}`).join('、')}</div>`);
        }
        if (cr.cost != null) {
          const costLbl = cr.yieldMin > 1 ? `制作成本（×${cr.yieldMin}）` : '制作成本';
          lines.push(`<div class="wt-row wt-cost-row"><span class="wt-amber">${costLbl}</span>${wowCoins(cr.cost)}</div>`);
          if (cr.yieldMin > 1 && cr.unitCost != null) {
            lines.push(`<div class="wt-row"><span class="wt-muted">单件成本</span>${wowCoins(cr.unitCost)}</div>`);
          }
          if (cr.subcraftSave > 0) {
            lines.push(`<div class="wt-row"><span class="wt-muted">含自制中间材料</span><span class="wt-cyan">比直购省 ${exact(cr.subcraftSave)}</span></div>`);
          }
          if (cr.profit != null) {
            const pCls = cr.profit > 0 ? 'wt-up' : cr.profit < 0 ? 'wt-red' : 'wt-muted';
            const roiStr = cr.roi != null ? ` (${cr.roi > 0 ? '+' : ''}${cr.roi}%)` : '';
            lines.push(`<div class="wt-row"><span class="wt-muted">制作净利（${esc(cr.exitLabel || '估算')}）</span><span class="${pCls}">${cr.profit > 0 ? '+' : ''}${wowCoins(cr.profit)}<small>${esc(roiStr)}</small></span></div>`);
          } else if (cr.isBop) {
            lines.push(`<div class="wt-row"><span class="wt-muted">出货说明</span><span class="wt-amber">拾取绑定自用</span></div>`);
          } else if (cr.exit === 'service') {
            lines.push(`<div class="wt-row"><span class="wt-muted">类型</span><span class="wt-cyan">附魔 / 专业服务</span></div>`);
          } else if (cr.hasMarket) {
            lines.push(`<div class="wt-row"><span class="wt-muted">制作净利</span><span class="wt-muted">当前 AH 暂无在售</span></div>`);
          }
        } else if (cr.missingMats?.length) {
          if (!cr.hasMarket) {
            lines.push(`<div class="wt-row wt-cost-row"><span class="wt-amber">制作成本</span><span class="wt-muted">需加载 AH 快照</span></div>`);
          } else {
            const missTxt = cr.missingMats.slice(0, 2).join('、') + (cr.missingMats.length > 2 ? '等' : '');
            lines.push(`<div class="wt-row wt-cost-row"><span class="wt-amber">制作成本</span><span class="wt-muted">缺料：${esc(missTxt)}</span></div>`);
            if (cr.knownCost > 0) {
              lines.push(`<div class="wt-row"><span class="wt-muted">已知材料小计</span>${wowCoins(cr.knownCost)}</div>`);
            }
          }
        }
        if (cr.learn) {
          const l = cr.learn;
          const parts = [l.label, l.ease];
          if (l.vendorPrice != null) parts.push('店 ' + exact(l.vendorPrice) + (l.vendorLimited ? `(限${l.vendorStock})` : ''));
          else if (l.exchange && !(d.exchangeCost && l.itemId === d.id)) parts.push(l.exchange);
          if (l.ahPrice != null) parts.push('AH ' + exact(l.ahPrice) + `(${l.ahUnits}件)`);
          lines.push(`<div class="wt-muted" style="margin-top:3px">配方获取：<span style="color:${easeColor(l.ease)}">${esc(parts.filter(Boolean).join(' · '))}</span></div>`);
        }
      }
    } else if (d.vendorHint) {
      const vh = d.vendorHint;
      lines.push('<div class="wt-sep"></div>');
      const costStr = vh.exchange || (vh.price > 0 ? exact(vh.price) : '—');
      const loc = [vh.zone, vh.coord].filter(Boolean).join(' ');
      lines.push(`<div class="wt-muted">商人出售：${esc(vh.name)}${loc ? '（' + esc(loc) + '）' : ''} · ${esc(costStr)}${vh.limited ? ' · 限量' + vh.maxStock : ' · 不限量'}</div>`);
    }

    // 9. Footer: Sell price, Stack size & Live AH Market quote
    const footer = [];
    const quote = raidQuote(d.id);
    if (quote) {
      footer.push(`<div class="wt-ilvl">${raidPriceText(quote, d.id)}</div>`);
      if (quote.local) {
        const [ts, price] = quote.local.recent[0];
        footer.push(`<div class="wt-muted">本机最近成交 ${count(price)} 金 · ${fmt(ts)}</div>`);
      }
    }
    if (d.noVendorValue) {
      footer.push('<div class="wt-row"><span class="wt-muted">不可卖店</span></div>');
    } else if (d.sell > 0) {
      footer.push(`<div class="wt-row"><span class="wt-muted">卖店价${d.sellSource ? ' · ' + esc(d.sellSource) : ''}</span>${wowCoins(d.sell)}</div>`);
    }
    if (d.maxStack > 1) {
      footer.push(`<div class="wt-row"><span class="wt-muted">最大堆叠</span><span class="wt-muted">${d.maxStack}</span></div>`);
    }
    if (d.market) {
      const m = d.market;
      if (m.low > 0) {
        const srcLabel = typeof snapSourceLabel === 'function' ? snapSourceLabel(snap) : '拍卖行';
        footer.push(`<div class="wt-row"><span class="wt-muted">${esc(srcLabel)} 最低（${count(m.units)}件/${count(m.lots)}单）</span>${wowCoins(m.low)}</div>`);
        if (m.median > 0 && m.median !== m.low) {
          footer.push(`<div class="wt-row"><span class="wt-muted">加权中位价</span>${wowCoins(m.median)}</div>`);
        }
      }
      if (m.grade) {
        footer.push(`<div class="wt-row"><span class="wt-muted">活跃度参考</span><span class="wt-cyan">${esc(m.grade)}级 · 日均 ${count(m.dailySold)} 件</span></div>`);
      }
      if (m.variants > 1) {
        footer.push(`<div class="wt-muted">含 ${m.variants} 种词缀/变体</div>`);
      }
    }
    if (footer.length) {
      lines.push('<div class="wt-sep"></div>', ...footer);
    }

    // 10. Optional trading plan summary when hovering a strategy icon
    const planCtx = findPlanCtx(target);
    if (planCtx && planCtx.cost > 0) {
      const tc = hasTimeCost();
      const pv = tc && planCtx.econProfit != null ? planCtx.econProfit : planCtx.profit;
      const pColor = pv > 0 ? '#52d9af' : pv < 0 ? '#f18c84' : '#c3cdd9';
      const tBit = planCtx.timeSec != null ? ` · 约 ${dur(planCtx.timeSec)}` : '';
      const gBit = planCtx.gph != null ? ` · ${planCtx.cd > 0 ? '冷却 ' : ''}${exact(planCtx.gph)}/时` : '';
      lines.push(`<div class="wt-plan">当前方案：投入 ${exact(planCtx.cost)} · ${tc ? '扣时' : '估算'}净利 <b style="color:${pColor}">${signed(pv)}${exact(Math.abs(pv))}</b>${esc(tBit + gBit)}</div>`);
    }

    return lines.join('');
  }

  function provisionalData(iid, spell) {
    const r = (typeof items !== 'undefined' && items[iid]) || null;
    if (!r) return null;
    return {
      id: r.id, name: r.name, quality: r.quality ?? 1, icon: r.icon || 0,
      itemLevel: 0, reqLevel: 0, bonding: '', slot: '',
      category: r.category || '', subclass: r.sub || '',
      maxStack: r.maxStack || 1, speed: 0, desc: '', isRecipe: false,
      sell: r.sell || 0, sellSource: r.sellSource || '', noVendorValue: r.noVendorValue,
      market: r.low > 0 ? { low: r.low, median: r.median || 0, units: r.units || 0, lots: r.lots || 0, variants: r.variants || 1, grade: r.grade, dailySold: r.dailySold } : null,
      craft: spell != null ? { spell: +spell } : null,
    };
  }

  function position(x, y) {
    if (!el || el.hidden) return;
    const pad = 12, gap = 16;
    const w = el.offsetWidth, h = el.offsetHeight;
    let left = x + gap, top = y + gap;
    if (left + w > window.innerWidth - pad) left = x - w - gap;
    if (left < pad) left = Math.max(pad, window.innerWidth - w - pad);
    if (top + h > window.innerHeight - pad) top = y - h - gap;
    if (top < pad) top = Math.max(pad, window.innerHeight - h - pad);
    el.style.left = Math.round(left) + 'px';
    el.style.top = Math.round(top) + 'px';
  }

  function hide() {
    activeEl = null;
    reqToken++;
    if (el) el.hidden = true;
  }

  async function showFor(target, x, y) {
    const iid = Number(target.dataset.ttItem);
    if (!iid) return;
    activeEl = target;
    lastX = x; lastY = y;
    const hasSnap = typeof snap !== 'undefined' && Boolean(snap);
    const feeCfg = typeof cfg !== 'undefined' && cfg?.fee != null ? cfg.fee : 5;
    const subCfg = typeof cfg !== 'undefined' && cfg?.subcraft ? cfg.subcraft : 'same';
    const snapTag = (hasSnap ? snap.key + ':' + snap.observedAt : 'nosnap') + `:${feeCfg}:${subCfg}`;
    if (cacheSnap !== snapTag) { cache.clear(); cacheSnap = snapTag; }
    const spell = target.dataset.ttSpell ?? '';
    const ck = `${iid}:${spell}`;
    const box = ensureEl();

    if (cache.has(ck)) {
      box.innerHTML = renderHtml(cache.get(ck), target);
      box.hidden = false;
      position(x, y);
      return;
    }

    const prov = provisionalData(iid, spell || null);
    if (prov) {
      box.innerHTML = renderHtml(prov, target);
      box.hidden = false;
      position(x, y);
    }

    const myTok = ++reqToken;
    try {
      const q = hasSnap ? { ...args(), id: iid, fee: feeCfg, subcraft: subCfg } : { id: iid, fee: feeCfg, subcraft: subCfg };
      if (spell !== '') q.spell = spell;
      const full = await api('tooltip', q);
      if (cacheSnap === snapTag) cache.set(ck, full);
      if (myTok !== reqToken || activeEl !== target || !target.isConnected) return;
      box.innerHTML = renderHtml(full, target);
      box.hidden = false;
      position(lastX, lastY);
    } catch {
      if (myTok === reqToken && !prov) hide();
    }
  }

  document.addEventListener('pointerover', e => {
    if (e.pointerType === 'touch') return;
    const t = e.target.closest('[data-tt-ranks]') || e.target.closest('[data-tt-item]');
    if (!t || t === activeEl) return;
    showFor(t, e.clientX, e.clientY);
  });

  document.addEventListener('pointermove', e => {
    if (!activeEl || e.pointerType === 'touch') return;
    lastX = e.clientX; lastY = e.clientY;
    position(lastX, lastY);
  });

  document.addEventListener('pointerout', e => {
    if (!activeEl) return;
    const rel = e.relatedTarget;
    if (rel && activeEl.contains(rel)) return;
    if (!e.target.closest('[data-tt-item]')) return;
    hide();
  });

  document.addEventListener('error', e => {
    const img = e.target;
    if (!(img instanceof HTMLImageElement) || !img.closest('.wt-icon') || img.dataset.fb) return;
    img.dataset.fb = '1';
    img.src = '/logo.svg';
  }, true);
  document.addEventListener('scroll', hide, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hide(); });
  window.addEventListener('blur', hide);
  window.hideWowTooltip = hide;
})();
