'use strict';
const $ = id => document.getElementById(id);
const paths = {
  trend:'M4 4v11m-2-8h4v5H2zM12 9v12m-2-9h4v6h-4zM20 2v14m-2-9h4v5h-4z',
  review:'M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l4 2',
  radar:'M21 12a9 9 0 1 1-9-9m5 9a5 5 0 1 1-5-5m0 5 9-9m-9 9h.01',
  chart:'M3 3v17h18M6 14l5-6 4 4 6-8m-6 0h6v6',
  star:'M12 2.6l3 6.1 6.8 1-4.9 4.8 1.15 6.7L12 18l-6.05 3.2 1.15-6.7-4.9-4.8 6.8-1z',
  book:'M6 3h13v18H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm-2 16a2 2 0 0 1 2-2h13M9 7h6M9 11h4',
  settings:'M4 6h8m4 0h4M4 12h2m4 0h10M4 18h10m4 0h2M12 4v4h4V4zm-6 6v4h4v-4zm8 6v4h4v-4z',
  sync:'M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5m-4 5a8 8 0 0 0 14 4l3-3m0 5v-5h-5',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0m-2 5 6 6',
  craft:'m10 6 4-4 7 7-4 4-2-2L5 21l-3-3L12 8zM7 6l3-3 2 1',
  vendor:'M20 6c0 4-16 4-16 0s16-4 16 0zm0 0v12c0 4-16 4-16 0V6m0 6c0 4 16 4 16 0',
  flip:'M4 7h16l-4-4m4 14H4l4 4',
  close:'m6 6 12 12M6 18 18 6', go:'m9 6 6 6-6 6', back:'m15 6-6 6 6 6', chev:'m6 9 6 6 6-6',
  copy:'M9 8h11v13H9zM5 16H3V3h12v2', plus:'M5 12h14M12 5v14',
  down:'M12 4v16m-6-6 6 6 6-6', up:'M12 20V4m-6 6 6-6 6 6',
  sort:'M8 20V4L4 8m12-4v16l4-4',
  info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6m0-10h.01',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  level:'M12 2 2 7l10 5 10-5-10-5ZM2 17l10 5 10-5M2 12l10 5 10-5',
  db:'M12 3c4.97 0 9 1.34 9 3s-4.03 3-9 3-9-1.34-9-3 4.03-3 9-3Zm-9 3v6c0 1.66 4.03 3 9 3s9-1.34 9-3V6M3 12v6c0 1.66 4.03 3 9 3s9-1.34 9-3v-6',
  gear:'M12 3l7 3v5c0 4.9-3 8.9-7 10-4-1.1-7-5.1-7-10V6l7-3Z',
  talents:'M12 3v5m0 0-5 4m5-4 5 4M7 12v7m10-7v7M12 14v7M5 19h4m6 0h4',
  keybinds:'M3 6h18a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Zm3 4h2m3 0h2m3 0h2M6 14h2m3 0h7',
  char:'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8a7 7 0 0 1 14 0'
};
const icon = k=>`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[k]}"/></svg>`;
const esc = v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const count = n=>Number(n).toLocaleString('zh-CN',{maximumFractionDigits:2});
const fmt = (t,seconds=false)=>new Date(t*1000).toLocaleString('sv-SE',{hour12:false}).slice(5,seconds?19:16);
const signed = n=>n>0?'+':n<0?'−':'';
const color = n=>n>0?'up':n<0?'down':'muted';
const pc = n=>`<span class="${color(n)}">${signed(n)}${count(Math.abs(n))}%</span>`;
const gold = n=>(n/10000).toFixed(4).replace(/\.?0+$/,'')||'0';
function cash(n,sign=false){
  if(n==null)return '—';
  const a=Math.abs(n),u=a>=10000?10000:a>=100?100:1;
  const v=(a/u).toLocaleString('zh-CN',{minimumFractionDigits:u===1?0:2,maximumFractionDigits:2});
  return `<span class="money" title="${count(n)} 铜">${sign?signed(n):n<0?'−':''}${v}<em>${u===1?'铜':u===100?'银':'金'}</em></span>`;
}
function exact(n){
  const a=Math.abs(n);
  return (n<0?'−':'')+(a>=10000?Math.floor(a/10000)+'金':'')+(a%10000>=100?Math.floor(a%10000/100)+'银':'')+(a%100||a===0?count(a%100)+'铜':'');
}
const hasTimeCost=()=>Number(cfg?.hourlyGold||0)>0;
function dur(sec){
  if(sec==null||!Number.isFinite(sec))return '—';
  const s=Math.round(sec);
  if(s<60)return (sec>0&&sec<10?count(sec):s)+' 秒';
  const h=Math.floor(s/3600),m=Math.floor(s%3600/60),r=s%60;
  if(h)return h+' 小时'+(m?' '+m+' 分':'');
  return m+' 分'+(r?' '+r+' 秒':'');
}
function craftDuration(sec){
  if(!Number.isFinite(sec))return '—';
  const ms=Math.round(sec*1000);
  const h=Math.floor(ms/3600000),m=Math.floor(ms%3600000/60000),s=ms%60000/1000;
  return [h&&h+' 小时',m&&m+' 分',s&&s+' 秒'].filter(Boolean).join(' ')||'0 秒';
}
function craftPerRun(r){
  return Number.isFinite(r?.castSec)?(r.castEstimated?'约 ':'')+r.castSec+' 秒/次':'';
}
const gphCash=(gph,sign=false)=>gph==null?'—':cash(gph,sign)+'<em class="rate">/时</em>';
function timeParts(d,vendor=false){
  if(!d)return '';
  const out=[];
  if(d.base>0)out.push('基础 '+dur(d.base));
  if(d.buy>0)out.push('买料 '+dur(d.buy));
  if(d.craft>0)out.push('制作 '+dur(d.craft));
  if(d.sell>0)out.push((vendor?'卖店 ':'上架 ')+dur(d.sell));
  return out.join(' · ');
}
function learnShort(l){
  if(!l)return '';
  if(l.kind==='free')return l.label==='专业自带'?'':l.label;
  if(l.kind==='trainer')return '训练师';
  if(l.kind==='vendor')return '店 '+exact(l.vendorPrice);
  if(l.kind==='limited')return '限量店'+(l.ahPrice!=null?'/AH '+exact(l.ahPrice):' '+exact(l.vendorPrice));
  if(l.kind==='ah')return 'AH图 '+exact(l.ahPrice);
  if(l.kind==='rep')return l.vendorPrice!=null?'声望店 '+exact(l.vendorPrice):'声望图';
  if(l.kind==='exchange')return l.label;
  if(l.kind==='quest')return '任务'+(l.ahPrice!=null?'/AH '+exact(l.ahPrice):'');
  return l.label||'';
}
function easeColor(ease){
  if(!ease)return '#c0cada';
  if(ease==='很好买'||ease==='很好学'||ease==='直接可用'||ease==='很好买(AH现货足)')return '#52d9af';
  if(ease==='较易买(AH有货)'||ease==='任务获取')return '#6ad4e8';
  if(ease.includes('限量')||ease.includes('声望')||ease.includes('兑换')||ease.includes('现货少')||ease.includes('跨专业'))return '#edbb70';
  return '#ef9c8e';
}
function learningLink(type,id,name,db){
  return db&&id?`<button class="plain" data-db-open="${type}:${id}">${esc(name)}</button>`:esc(name);
}
function npcPlace(n,db=false){
  const loc=[n.zone,n.coord].filter(Boolean).join(' ');
  return learningLink('npc',n.id,n.name,db)+(n.tag?'<small>（'+esc(n.tag)+'）</small>':'')+'<br><small>'+esc(loc||'地点未收录')+'</small>';
}
function learningQuest(q,db){
  const title=learningLink('quest',q.id,q.name,db&&!q.missing);
  const npc=q.npc?learningLink('npc',q.npcId,q.npc,db):'';
  const loc=[npc,esc(q.zone),esc(q.coord)].filter(Boolean).join(' · ');
  return line(`<b>${title}</b><br><small>${loc||'接取地点未收录'}</small>`,q.minLevel?'≥'+q.minLevel+' 级':'任务');
}
function trainingPrice(src){
  if(src.trainingCost!=null)return src.trainingCost===0?'免费':exact(src.trainingCost);
  const prices=src.trainingPrices||[];
  if(prices.length)return (src.referenceOnly?'参考 ':'')+(prices.length===1?exact(prices[0]):exact(prices[0])+' – '+exact(prices[prices.length-1]));
  return '学费未收录';
}
function trainerQuote(n){
  const names={4:'中立',5:'友善',6:'尊敬',7:'崇敬',8:'崇拜'};
  const groups=new Map();
  for(const [standing,cost] of Object.entries(n.prices||{})){
    if(!groups.has(cost))groups.set(cost,[]);
    groups.get(cost).push(names[standing]||'其他');
  }
  return Array.from(groups,([cost,labels])=>`<small>${labels.join('/')} ${exact(cost)}</small>`).join('<br>');
}
function renderRecipeSource(src,p){
  if(!src)return '';
  const tc=hasTimeCost();
  const perRun=tc?p.econProfit:p.profit;
  const rows=[];
  if(src.kind==='trainer'){
    const hint=src.referenceOnly?'本阵营暂无报价，参考其他阵营记录':'无限服实录，费用随声望等条件变化';
    rows.push(line('训练费',`<b>${trainingPrice(src)}</b>`+(src.trainingPrices?.length?`<br><small>${hint}</small>`:'')));
  }else if(src.kind==='free'){
    rows.push(line('学习费用','免费'));
  }else if(src.kind==='unknown'&&!src.ahPrice){
    rows.push(line('获取费用','价格未收录'));
  }else if(!src.vendorPrice&&!src.exchange&&!src.ahPrice&&src.kind!=='other'){
    rows.push(line('获取费用',src.kind==='quest'?'任务获取，无固定售价':'无固定售价'));
  }
  if(src.itemId){
    const canJump=Boolean(items[src.itemId]&&!items[src.itemId].offAh);
    const nm=src.itemName||('配方 #'+src.itemId);
    const bindTag=src.nonAuctionable||src.bind?'拾取绑定':'可交易';
    rows.push(line('配方图纸',
      `<span class="inline-item">${miniPic(src.itemId,{icon:src.itemIcon,quality:src.itemQuality})}<span>`+
      (p.db?learningLink('item',src.itemId,nm,true):canJump?`<button class="plain" data-item="${src.itemId}">${esc(nm)}</button>`:`<b>${esc(nm)}</b>`)+
      `<small> · ${bindTag} · #${src.itemId}</small></span></span>`));
  }
  if(src.vendorPrice!=null){
    const rng=src.vendorPriceMax&&src.vendorPriceMax!==src.vendorPrice?`${exact(src.vendorPrice)} ~ ${exact(src.vendorPriceMax)}`:exact(src.vendorPrice);
    const baseNote=src.baseBuyPrice&&src.baseBuyPrice!==src.vendorPrice?`（原价 ${exact(src.baseBuyPrice)}）`:'';
    const stockTag=src.vendorLimited?`<span class="down">限量 ${src.vendorStock} 本 · 需蹲点</span>`:'<span class="up">不限量 · 随时可买</span>';
    rows.push(line('商店价格 / 供货',`<b>${rng}</b>${esc(baseNote)}<br><small>${stockTag}</small>`));
  }else if(src.exchange){
    rows.push(line('商店兑换条件',`<b>${esc(src.exchange)}</b>`));
  }
  if(src.itemId){
    if(src.ahPrice!=null){
      const med=src.ahMedian?` · 中位 ${exact(src.ahMedian)}`:'';
      rows.push(line('拍卖行（AH）价格',`${cash(src.ahPrice)}<br><small>在售 ${count(src.ahUnits)} 件 · ${count(src.ahLots||0)} 单${med}</small>`));
      if(src.vendorPrice!=null){
        const diff=src.ahPrice-src.vendorPrice;
        rows.push(line('店价 vs AH 对比',diff>0?`<span class="up">商店便宜 ${exact(diff)}</span>${src.vendorLimited?'<small>（店限量）</small>':''}`:
          diff<0?`<span class="up">AH 比商店便宜 ${exact(-diff)}</span>`:'价格持平'));
      }
    }else{
      rows.push(line('拍卖行（AH）价格',`<span class="muted">${src.nonAuctionable||src.bind?'拾取绑定，不可拍卖行购买':'当前快照拍卖行暂无在售'}</span>`));
    }
  }
  if(src.buyCost>0){
    const runs=perRun>0?Math.ceil(src.buyCost/perRun):null;
    rows.push(line('买配方回本参考',runs!=null?`约 <b>${count(runs)}</b> 轮回本<br><small>按最优购价 ${exact(src.buyCost)} / 每轮${tc?'扣时':''}净利 ${exact(perRun)}</small>`:
      `最优购价 ${exact(src.buyCost)}<br><small>当前口径未盈利</small>`));
  }
  if(src.repReq)rows.push(line('声望要求',esc(src.repReq)));
  if(src.specReq)rows.push(line('专业专精要求',`<span class="amber">${esc(src.specReq)}</span>`));
  if(src.station)rows.push(line('制作地点',esc(src.station)));
  if(src.tools?.length)rows.push(line('必备工具',esc(src.tools.join('、'))));
  const vList=src.vendors||[];
  if(vList.length){
    const fmtV=v=>{
      const costParts=[];
      if(v.price>0)costParts.push(exact(v.price));
      for(const c of v.currencies||[])costParts.push(c.amount+' × '+c.name);
      for(const c of v.costItems||[])costParts.push(c.count+' × '+c.name);
      const tags=[v.limited?`限量 ${v.maxStock} 本`:'不限量',v.rep||''].filter(Boolean).join(' · ');
      return line(npcPlace(v,p.db),`<b>${esc(costParts.join(' + ')||'价格未收录')}</b><br><small class="${v.limited?'down':'up'}">${esc(tags)}</small>`);
    };
    rows.push(`<div class="subhead">出售商人（${vList.length}${src.oppVendors?' · 另 '+src.oppVendors+' 对立阵营':''}）</div>`);
    rows.push(vList.slice(0,3).map(fmtV).join(''));
    if(vList.length>3)rows.push(`<details><summary>展开其余 ${vList.length-3} 位商人</summary>${vList.slice(3).map(fmtV).join('')}</details>`);
  }
  const tList=src.trainers||[];
  if(tList.length){
    rows.push(`<div class="subhead">专业训练师${src.totalTrainers>tList.length?'（精选 '+tList.length+' / 共 '+src.totalTrainers+' 位）':''}</div>`);
    const teacher=t=>line(npcPlace(t,p.db),trainerQuote(t)||(t.capital?'<small class="up">主城</small>':'<small>训练师</small>'));
    rows.push(tList.slice(0,3).map(teacher).join(''));
    if(tList.length>3)rows.push(`<details><summary>展开其余 ${tList.length-3} 位训练师</summary>${tList.slice(3).map(teacher).join('')}</details>`);
  }
  const qList=src.quests||[];
  if(qList.length){
    rows.push(`<div class="subhead">相关任务</div>`);
    rows.push(qList.map(q=>learningQuest(q,p.db)).join(''));
  }
  const dList=src.drops||[];
  if(dList.length){
    rows.push(`<div class="subhead">怪物掉落（前 ${dList.length} 高掉率）</div>`);
    rows.push(dList.map(d=>{
      const lvl=d.minLevel?(d.maxLevel&&d.maxLevel!==d.minLevel?`${d.minLevel}-${d.maxLevel}级`:`${d.minLevel}级`):'';
      const sub=[d.zone,lvl].filter(Boolean).join(' · ');
      return line(learningLink('npc',d.npcId,d.npc,p.db)+(sub?'<br><small>'+esc(sub)+'</small>':''),d.rate>0?count(d.rate)+'%':'掉落');
    }).join(''));
  }
  const eList=src.extras||[];
  if(eList.length){
    rows.push(`<div class="subhead">宝箱 / 活动 / 其他途径</div>`);
    rows.push(eList.map(e=>line(esc(e.kind)+(e.name?' · '+esc(e.name):''),e.rate>0?count(e.rate)+'%':'—')).join(''));
  }
  const cList=src.craftedBy||[];
  if(cList.length){
    rows.push(`<div class="subhead">由其他专业制作图纸</div>`);
    rows.push(cList.map(c=>line(esc(c.prof)+' · '+esc(c.name),'技能 '+c.skill)).join(''));
  }
  if(src.subSources?.length&&p.subcrafts?.length){
    const byS=Object.fromEntries(src.subSources.map(s=>[s.spell,s]));
    rows.push(`<details><summary>中间材料配方来源（${src.subSources.length}）</summary>${p.subcrafts.map(s=>{
      const ss=byS[s.spell];
      return ss?line(esc(s.name)+'（'+esc(s.prof)+'）',esc(learnShort(ss)||ss.label)+' · '+esc(ss.ease)):''
    }).join('')}</details>`);
  }
  return `<section class="part">
    <div class="sectiontitle"><h3>配方获取与学习</h3>${badge(src.ease||src.label,easeColor(src.ease))}</div>
    ${src.easeNote?note(esc(src.easeNote)):''}
    ${rows.join('')}
  </section>`;
}
const kinds={craft:'制作出售',vendor:'卖店套利',flip:'低买转卖'};
const accents={craft:'#f3be70',vendor:'#5fdab9',flip:'#8eb5ff'};
const pages={db:'数据库',gear:'配装大厅',char:'我的角色',radar:'交易机会',chart:'市场行情',trend:'价格走势',star:'我的关注',review:'快照复盘',book:'交易记录',talents:'天赋大厅',keybinds:'动作条与键位',level:'专业冲点'};
const NAV_TREE=[
  {page:'db',label:'数据库',icon:'db'},
  {page:'gear',label:'配装大厅',icon:'gear'},
  {page:'char',label:'我的角色',icon:'char'},
  {
    id:'ah',label:'拍卖交易',icon:'radar',
    items:[
      {page:'radar',label:'交易机会',desc:'制作、卖店与翻卖套利'},
      {page:'chart',label:'市场行情',desc:'全物品报价与挂单深度'},
      {page:'trend',label:'价格走势',desc:'历史曲线与低价筛查'},
      {sep:true},
      {page:'star',label:'我的关注',desc:'常看物品与快捷采购'},
      {page:'review',label:'快照复盘',desc:'跨快照信号回测验证'},
      {page:'book',label:'交易记录',desc:'已完成成交与盈亏账本'},
    ]
  },
  {
    id:'build',label:'天赋与专业',icon:'talents',
    items:[
      {page:'talents',label:'天赋大厅',desc:'全职业模拟器与推荐配点'},
      {page:'keybinds',label:'动作条与键位',desc:'28 天赋推荐键位与一键导入游戏'},
      {page:'level',label:'专业冲点',desc:'13 专业低成本冲级路线'},
    ]
  },
];
function closeNavMenus(){
  document.querySelectorAll('#nav .nav-group.open').forEach(g=>{
    g.classList.remove('open');
    g.querySelector('.nav-trigger')?.setAttribute('aria-expanded','false');
  });
}
function renderNav(){
  const host=$('nav');
  if(!host)return;
  host.innerHTML=NAV_TREE.map(entry=>{
    if(entry.page){
      return `<button data-page="${entry.page}" class="nav-top ${page===entry.page?'active':''}">${icon(entry.icon)}<span>${entry.label}</span></button>`;
    }
    const activeChild=entry.items.find(it=>it.page===page);
    return `<div class="nav-group" data-nav-group="${entry.id}">
      <button type="button" class="nav-top nav-trigger ${activeChild?'active':''}" data-nav-toggle="${entry.id}" aria-haspopup="menu" aria-expanded="false">${icon(entry.icon)}<span>${entry.label}</span><span class="nav-chev">${icon('chev')}</span></button>
      <div class="nav-menu" role="menu">${entry.items.map(it=>it.sep?'<div class="nav-sep" role="separator"></div>':
        `<button type="button" role="menuitem" class="nav-item ${page===it.page?'active':''}" data-page="${it.page}">${icon(it.page)}<span><b>${it.label}</b><small>${it.desc}</small></span></button>`
      ).join('')}</div>
    </div>`;
  }).join('');
}
function syncNavActive(target=page){
  const host=$('nav');
  if(!host)return;
  if(!host.children.length){renderNav();return;}
  closeNavMenus();
  host.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===target));
  host.querySelectorAll('.nav-group').forEach(g=>{
    const hit=Boolean(g.querySelector(`.nav-item[data-page="${target}"]`));
    g.querySelector('.nav-trigger')?.classList.toggle('active',hit);
  });
}
const qColors=['#9198a3','#bec6cf','#53b77c','#579df8','#aa7ae8','#e99e58'];
const pic = (r,opts={})=>`<span class="articon${opts.mini?' mini':''}" data-tt-item="${r.id}"${opts.spell!=null?` data-tt-spell="${opts.spell}"`:''}${opts.plan?` data-tt-plan="${esc(opts.plan)}"`:''}${opts.combo!=null?` data-tt-combo="${opts.combo}"`:''} style="--q:${qColors[r.quality]||'#526079'}"><img loading="lazy" src="/icons/${r.icon||0}.png" alt=""></span>`;
const miniPic = (id,opts={})=>pic(items[id]||{id,icon:opts.icon||0,quality:opts.quality??1},{...opts,mini:true});
document.addEventListener('error',event=>{
  const img=event.target;
  if(!(img instanceof HTMLImageElement)||!img.closest('.articon')||!img.isConnected)return;
  const tries=Number(img.dataset.tries||0);
  if(tries>2)return;
  img.dataset.tries=String(tries+1);
  setTimeout(()=>{if(img.isConnected)img.src=tries<2?img.src:'/logo.svg'},200*(tries+1));
},true);
const line = (k,v)=>`<div class="line"><span>${k}</span><span>${v}</span></div>`;
const badge = (text,c)=>`<span class="badge" style="--accent:${c}">${esc(text)}</span>`;
const note = text=>`<div class="note">${icon('info')}<span>${text}</span></div>`;
const empty = text=>`<div class="empty">${text}</div>`;
const opt = (value,text,selected)=>`<option value="${esc(value)}" ${selected?'selected':''}>${esc(text)}</option>`;
const SYNC_KEYS=new Set(['cfg','stars','trades','lvlOpt','gearPlans','talentPlans','charProfiles']);
const isSyncKey=k=>SYNC_KEYS.has(k)||k.startsWith('lvlProg:');
const stored = (key,def)=>{try{return JSON.parse(localStorage.getItem('gv-'+key))??def}catch{return def}};
const writeLocal = (key,v)=>{try{localStorage.setItem('gv-'+key,JSON.stringify(v))}catch{}};
const readRawLocal = key=>{try{return localStorage.getItem('gv-'+key)}catch{return null}};
const pendingPrefs=new Map();
let inflightPrefs=new Set(), prefsFlushing=false, prefsBooted=false, prefsSynced=false;
const save = (key,v)=>{writeLocal(key,v);if(isSyncKey(key)){pendingPrefs.set(key,v);flushPrefs();}};
async function postPrefs(items,mode='set'){
  const resp=await fetch('/api/prefs',{method:'POST',headers:{'Content-Type':'application/json','X-Goldvein-Prefs':'1'},body:JSON.stringify({items,mode})});
  if(!resp.ok)throw Error('同步设置失败');
  return resp.json();
}
async function flushPrefs(){
  if(prefsFlushing||!pendingPrefs.size)return;
  prefsFlushing=true;
  try{
    while(pendingPrefs.size){
      const batch=Object.fromEntries(pendingPrefs);
      pendingPrefs.clear();
      inflightPrefs=new Set(Object.keys(batch));
      try{
        const res=await postPrefs(batch,'set');
        if(state&&typeof res.rev==='number')state.prefsRev=res.rev;
        prefsSynced=true;
      }catch{
        for(const [k,v] of Object.entries(batch))if(!pendingPrefs.has(k))pendingPrefs.set(k,v);
        prefsSynced=false;
        break;
      }finally{inflightPrefs.clear()}
    }
  }finally{prefsFlushing=false}
}
function sanitizePref(k,v){
  if(k==='stars')return Array.isArray(v)?v.filter(x=>Number.isInteger(x)&&x>0&&x<2**32):null;
  if(k==='trades'||k==='gearPlans'||k==='talentPlans'||k==='charProfiles')return Array.isArray(v)?v.filter(x=>x&&typeof x==='object'&&!Array.isArray(x)):null;
  return v&&typeof v==='object'&&!Array.isArray(v)?v:null;
}
function localSyncItems(){
  const out={};
  try{
    for(let i=0;i<localStorage.length;i++){
      const raw=localStorage.key(i);
      if(!raw||!raw.startsWith('gv-'))continue;
      const k=raw.slice(3);
      if(!isSyncKey(k))continue;
      const v=sanitizePref(k,stored(k,null));
      if(v!==null)out[k]=v;
    }
  }catch{}
  return out;
}
function clearLocalSyncKeys(keep){
  try{
    for(let i=localStorage.length-1;i>=0;i--){
      const raw=localStorage.key(i);
      if(raw&&raw.startsWith('gv-')&&isSyncKey(raw.slice(3))&&!keep.has(raw.slice(3)))localStorage.removeItem(raw);
    }
  }catch{}
}
async function pullPrefs(seed=false,replace=false,rerender=!seed){
  try{
    const res=await api('prefs');
    const srv=res.items||{};
    if(state&&typeof res.rev==='number')state.prefsRev=res.rev;
    const changed=new Set();
    let cfgChanged=false;
    if(replace){
      clearLocalSyncKeys(new Set(Object.keys(srv)));
      if(!('cfg' in srv)){cfg=state?{...state.defaults}:{};cfgChanged=true;changed.add('cfg')}
      if(!('stars' in srv)){fav=new Set();changed.add('stars')}
      if(!('trades' in srv)){trades=[];changed.add('trades')}
    }
    for(const [k,v] of Object.entries(srv)){
      if(!replace&&(pendingPrefs.has(k)||inflightPrefs.has(k)))continue;
      const next=JSON.stringify(v);
      if(readRawLocal(k)!==next||replace){writeLocal(k,v);changed.add(k)}
      if(k==='cfg'&&v&&typeof v==='object'){
        const merged=state?{...state.defaults,...v}:{...v};
        if(JSON.stringify(merged)!==JSON.stringify(cfg))cfgChanged=true;
        cfg=merged;
      }else if(k==='stars'&&Array.isArray(v))fav=new Set(v);
      else if(k==='trades'&&Array.isArray(v))trades=v;
    }
    if(seed){
      const toSeed={};
      for(const [k,v] of Object.entries(localSyncItems()))if(!(k in srv))toSeed[k]=v;
      if(Object.keys(toSeed).length){
        try{
          const r=await postPrefs(toSeed,'seed');
          if(state&&typeof r.rev==='number')state.prefsRev=r.rev;
        }catch{}
      }
    }
    prefsSynced=true;
    if(typeof syncLevelingPrefs==='function'&&(replace||[...changed].some(k=>k==='lvlOpt'||k.startsWith('lvlProg:')))){
      syncLevelingPrefs(srv,changed,replace,rerender);
    }
    if(rerender&&snap){
      if(cfgChanged)await analyze();
      else if(changed.size&&page!=='level')render();
    }
  }catch{prefsSynced=false}
}
function aucMaxGold(copper){
  if(!(copper>0))return '';
  const c=Math.ceil(copper);
  let s=(c/10000).toFixed(4).replace(/\.?0+$/,'');
  if(Number(s)*10000<c)s=((c+0.01)/10000).toFixed(6).replace(/\.?0+$/,'');
  return s;
}
function auctionatorString(title,entries){
  // Matches Auctionator.Search.SplitAdvancedSearch (14 ';'-separated fields; 10th is maxPrice in gold, 14th is quantity).
  const clean=s=>String(s||'').replace(/[\^;"\r\n]/g,' ').trim();
  const map=new Map();
  for(const e of entries||[]){
    const nm=clean(e.name);
    if(!nm)continue;
    const cur=map.get(nm)||{qty:0,maxUnit:0};
    if(e.qty>0)cur.qty+=Math.round(e.qty);
    if(e.maxUnit>cur.maxUnit)cur.maxUnit=e.maxUnit;
    map.set(nm,cur);
  }
  const terms=[...map.entries()].map(([nm,{qty,maxUnit}])=>
    [`"${nm}"`,'','','','','','','','',aucMaxGold(maxUnit),'','#','',qty>0?String(qty):''].join(';')
  );
  return {text:`${clean(title)||'金脉'}^${terms.join('^')}`,count:terms.length};
}
async function copyText(text,msg,title='复制内容'){
  try{await navigator.clipboard.writeText(text);toast(msg)}
  catch{dialog(title,'<pre style="white-space:pre-wrap">'+esc(text)+'</pre>')}
}
let state, snap, data, items={}, cfg=stored('cfg',{}), fav=new Set(stored('stars',[])), trades=stored('trades',[]);
let page='db',kind='all',prof='',risk='',cat='',sort='',desc=true,pg=1,rows=[],sel,detail,chart='levels',request=0,seq=0;
let combo=null,comboGear=true,comboToken=0,comboKey='';
let pendingSelKey='',applyingHash=false,lastAppliedHash=null;
let timer;
const perPage=10;
function toast(text){
  clearTimeout(timer);$('toast').textContent=text;$('toast').hidden=false;
  timer=setTimeout(()=>$('toast').hidden=true,3200);
}
async function api(route,params={}){
  const resp=await fetch('/api/'+route+'?'+new URLSearchParams(params));
  if(!resp.ok)throw Error('请求失败，请检查参数和快照');
  return resp.json();
}
const isWebScan = m=>!!(m&&(m.ahMarket||(m.key&&m.key.startsWith('qd/'))));
const snapSourceLabel = m=>!m?'拍卖行':(isWebScan(m)?(m.source||'网络行情'):'本机扫描');
const marketName = m=>{
  const fac=m.faction==='Horde'?'部落':m.faction==='Alliance'?'联盟':m.faction;
  const tag=isWebScan(m)?(m.source||'网络行情'):(m.realm?m.realm+' · 本机完整':'本机完整');
  return [m.ruleset,fac,tag].filter(Boolean).join(' · ');
};
function snapshotOptions(scans,current){
  const local=[],remote=[];
  scans.forEach((m,i)=>(isWebScan(m)?remote:local).push({m,i}));
  const group=(label,list)=>list.length
    ?`<optgroup label="${esc(label+'（'+list.length+'）')}">${list.map(({m,i})=>opt(i,marketName(m)+'   '+fmt(m.observedAt,true),m===current)).join('')}</optgroup>`
    :'';
  return group('本地完整扫描',local)+group('远程网络行情',remote);
}
let ahPoll;
function showAhStatus(status){
  clearTimeout(ahPoll);
  const el=$('ahProgress');
  el.textContent=status?.error||(status?.running?status.message:'');
  el.hidden=!el.textContent;
  $('sync').disabled=!!status?.running;
  if($('syncWeb'))$('syncWeb').disabled=!!status?.running;
  if(status?.running)ahPoll=setTimeout(async()=>{
    try{
      const current=await api('ah-update-status');
      if(current.running)return showAhStatus(current);
      await load();
      toast(current.error||current.message);
    }catch{showAhStatus({error:'AH 更新状态读取失败，请重试。'})}
  },2000);
}
async function updateAH(silentOld=false){
  if(!state?.ahSync){
    if(!silentOld){
      await load();
      toast('当前服务版本较旧。双击 Start 可更新网络行情和插件。');
    }
    return;
  }
  $('sync').disabled=true;
  if($('syncWeb'))$('syncWeb').disabled=true;
  try{
    const res=await fetch('/api/update-ah-prices',{method:'POST',headers:{'X-Goldvein-Sync':'1'},body:''});
    if(!res.ok)throw Error();
    const status=await res.json();
    showAhStatus(status);
    if(!status.running){await load();toast(status.error||status.message)}
  }catch{showAhStatus({error:'未能启动网络 AH 更新，请检查本机服务。'})}
}
async function syncAll(){
  await load(true);
  if(state?.ahSync&&!state.ahSync.running)await updateAH(true);
}
let dbBusy=false, dbError='', dbChanged=false;
function showDbStatus(){
  if(!state)return;
  const client=state.clientVersion, version=state.origin.version;
  const mismatch=client&&client!==version;
  const oldScan=snap?.build&&version&&!version.endsWith('.'+snap.build);
  let message='',action='';
  if(dbBusy){
    message='正在从本机客户端提取物品和法术，校验完成后将自动刷新页面。';
    action='同步中…';
  }else if(dbChanged){
    message='静态库已在其他页面更新，请刷新后查看最新计算结果。';
    action='刷新页面';
  }else if(dbError){
    message=dbError;action='重试同步';
  }else if(mismatch){
    message=`客户端 ${client} 与静态库 ${version||'未知版本'} 不一致。同步后将重新核对价格，保留所有拍卖快照。`;
    action='同步静态库';
  }else if(oldScan){
    message=`所选快照来自构建 ${snap.build}，静态库版本为 ${version}。请切换到对应版本的快照，或在游戏中重新扫描拍卖行。`;
  }
  $('dbNotice').hidden=!message;
  $('dbNotice').classList.toggle('busy',dbBusy);
  $('dbMessage').textContent=message;
  $('syncDb').hidden=!action;
  $('syncDb').disabled=dbBusy;
  $('syncDb').innerHTML=icon('sync')+action;
  const manual=$('manualSyncDb');
  if(manual)manual.disabled=dbBusy;
}
function reloadCatalog(version){
  try{
    sessionStorage.setItem('gv-db-reload',JSON.stringify({version,key:snap?.key,ts:snap?.observedAt}));
  }catch{}
  location.reload();
}
async function syncDatabase(){
  if(dbBusy)return;
  if($('modal').open)$('modal').close();
  if(dbChanged){reloadCatalog();return}
  dbBusy=true;dbError='';showDbStatus();
  try{
    const resp=await fetch('/api/sync-db',{method:'POST',headers:{'X-Goldvein-Sync':'1'}});
    const result=await resp.json();
    if(!resp.ok||!result.version)throw Error(result.error||'同步失败，请检查本机客户端。');
    reloadCatalog(result.version);
  }catch(e){
    dbError=e instanceof TypeError||e instanceof SyntaxError?'未收到同步结果，请检查本地服务并刷新页面。':e.message;
    dbBusy=false;showDbStatus();
  }
}
$('syncDb').onclick=syncDatabase;
async function load(force=false){
  $('sync').disabled=true;
  try{
    const prev=snap;
    const pinned=!force&&prev&&state.scans.find(m=>m.key===prev.key)?.observedAt!==prev.observedAt;
    const next=await api(force?'sync':'state');
    if(state&&state.dbRevision!==next.dbRevision){dbChanged=true;showDbStatus();return}
    state=next;
    showAhStatus(next.ahSync);
    const pricesChanged=await syncRaidPrices(next.raidRevision,next.raidSync);
    let restored;
    try{
      restored=JSON.parse(sessionStorage.getItem('gv-db-reload'));
      sessionStorage.removeItem('gv-db-reload');
    }catch{}
    if(restored?.version&&restored.version===state.origin.version)toast('静态库已同步至 '+restored.version);
    showDbStatus();
    if(pendingPrefs.size)await flushPrefs();
    await pullPrefs(!prefsBooted,false,false);
    prefsBooted=true;
    cfg={...state.defaults,...cfg};
    $('snapshot').hidden=!state.scans.length;
    if(!state.scans.length){
      $('board').hidden=true;$('highlights').hidden=true;$('meta').textContent='等待拍卖行快照';
      $('notice').hidden=false;$('notice').textContent=next.ahSync?.running?'正在获取千岛拍卖行报价，也可在游戏中打开拍卖行输入 /fah 并 /reload 导入完整本机快照。':'打开拍卖行输入 /fah 并 /reload 导入完整本机快照，或点击「同步行情」获取千岛网络报价。'+state.notes.join(' · ');
      if(!location.hash){navigate('db',{push:false});syncHash('replace')}
      else if(pricesChanged&&page==='db')renderDb();
      return;
    }
    const preferredKey=(force&&state.added)?(state.scans.find(m=>!isWebScan(m))?.key||prev?.key):(prev?.key||stored('ahMarket',''));
    const newest=(preferredKey&&state.scans.find(m=>m.key===preferredKey))||state.scans.find(m=>!isWebScan(m))||state.scans[0];
    snap=(restored&&state.scans.find(m=>m.key===restored.key&&m.observedAt===restored.ts))||
         (pinned&&state.scans.find(m=>m.key===prev.key&&m.observedAt===prev.observedAt))||newest;
    $('snapshot').innerHTML=snapshotOptions(state.scans,snap);
    await analyze();
    if(force&&state.added)toast('已导入 '+state.added+' 份本机快照');
  }catch(e){$('notice').hidden=false;$('notice').textContent=e.message+'。请确认本地服务正在运行。'}
  finally{$('sync').disabled=!!state?.ahSync?.running}
}
const args=()=>({key:snap.key,ts:snap.observedAt});
async function analyze(preserve=true){
  showDbStatus();
  const id=++request;
  const q={...args(),...cfg};
  const isComboReq=page==='radar'&&kind==='combo';
  if(isComboReq){q.comboProf=prof;q.comboGear=comboGear?1:0}
  const resp=await api('analysis',q);
  if(id!==request)return;
  data=resp;items=Object.fromEntries(data.items.map(r=>[r.id,r]));
  combo=data.portfolio||null;
  comboKey=snap?`${snap.key}:${snap.observedAt}:${isComboReq?prof:''}:${isComboReq?(comboGear?1:0):1}:${JSON.stringify(cfg)}`:'';
  $('notice').hidden=!state.notes.length;
  $('notice').textContent=state.notes.join(' · ');
  if(!preserve){pg=1;sel=null;chart='levels';pendingSelKey=''}
  else if(!pendingSelKey&&sel){pendingSelKey=selKeyOf(sel)}
  render();
  syncHash('replace');
}
function reset(){
  pg=1;sort='';desc=true;kind='all';prof=risk=cat='';sel=null;pendingSelKey='';
  comboGear=true;
  $('search').value='';chart='levels';
}
function star(i){
  return `<button class="star ${fav.has(i)?'saved':''}" data-star="${i}" aria-label="${fav.has(i)?'取消关注':'关注'} ${esc(items[i]?.name)}">${icon('star')}</button>`;
}
function art(kind){
  const motifs={
    craft:'M28 64h31V48h73v20l-16 10H74L50 76zM59 52h73m-73 6v13l15 7m-3 0c15 8 7 23-9 24v6h66v-6c-19-3-24-18-12-24m-49 22h56m-41-8h24m-9-36-8 7 8 7 8-7zM67 35l-6-13 6-3 6 14zm16-5 3-15 5 1-4 15zm-32 13-10-8 3-4 12 9',
    vendor:'M70 44a31 10 0 1 0 62 0 31 10 0 1 0-62 0m0 0v16c0 13 62 13 62 0V44m-62 9c0 13 62 13 62 0m0 7v27c0 9-28 12-37 10m37-28c0 11-30 11-37 10m37-1c0 10-28 11-36 10M35 75a30 10 0 1 0 60 0 30 10 0 1 0-60 0m0 0v19c0 14 60 14 60 0V75M35 85c0 13 60 13 60 0M88 44l13-5 14 5-14 5zm-34 31 11-5 12 5-12 5z',
    flip:'M39 79h14v24H39zM65 68h14v35H65zM91 57h14v46H91zM117 43h14v60h-14zM32 68l36-25 17 4 41-28m-21 0h21v18M31 110h108m-94-19v7m26-19v19m26-24v24m26-40v40'
  };
  return `<svg class="art" viewBox="0 0 160 136" aria-hidden="true"><g opacity=".24">${[40,46,52,58,64,70,76].map(r=>`<circle cx="91" cy="69" r="${r}" stroke-dasharray="2 3"/>`).join('')}<path d="M0 120 156 12M16 132 160 32M4 95 140 0"/></g><path fill="currentColor" fill-opacity=".08" stroke-width="1.65" d="${motifs[kind]}"/></svg>`;
}
function render(){
  if(!$('nav').children.length)renderNav();
  else syncNavActive(page);
  if(page!=='db'&&typeof dbDispose3D==='function')dbDispose3D();
  if(page!=='gear'&&typeof ghDispose3D==='function')ghDispose3D();
  if(page!=='char'&&typeof chDispose3D==='function')chDispose3D();
  if(page==='db'||page==='gear'||page==='talents'||page==='keybinds'||page==='char'){
    $('title').textContent=pages[page];
    if(snap)updateAge();
    $('highlights').hidden=true;$('board').hidden=true;$('ledger').hidden=true;
    $('review').hidden=true;$('trend').hidden=true;$('leveling').hidden=true;
    $('db').hidden=page!=='db';
    if($('gear'))$('gear').hidden=page!=='gear';
    if($('talents'))$('talents').hidden=page!=='talents';
    if($('keybinds'))$('keybinds').hidden=page!=='keybinds';
    if($('char'))$('char').hidden=page!=='char';
    if(page==='db'&&typeof renderDb==='function')renderDb();
    else if(page==='gear'&&typeof renderGearHall==='function'){
      const same=typeof ghData!=='undefined'&&ghData&&ghData.cls===ghCls&&ghData.spec===ghSpec&&ghData.stage===ghStage;
      renderGearHall(same);
    }
    else if(page==='talents'&&typeof renderTalentHall==='function')renderTalentHall();
    else if(page==='keybinds'&&typeof renderKeybindsHall==='function')renderKeybindsHall();
    else if(page==='char'&&typeof renderCharPage==='function')renderCharPage();
    return;
  }
  $('title').textContent=pages[page];
  for(const id of ['db','gear','talents','keybinds','char'])if($(id))$(id).hidden=true;
  if(!snap||!data)return;
  updateAge();
  $('highlights').hidden=page!=='radar';$('board').hidden=['book','review','trend','level','db','gear','talents','keybinds','char'].includes(page);$('ledger').hidden=page!=='book';
  $('review').hidden=page!=='review';
  $('trend').hidden=page!=='trend';
  $('leveling').hidden=page!=='level';
  if(page==='trend'){renderTrend();return}
  if(page==='level'){renderLeveling();return}
  if(page==='review'){renderReview();return}
  if(page==='book'){renderTrades();return}
  const tc=hasTimeCost();
  const profits=data.plans.filter(p=>(tc?p.econProfit:p.profit)>0);
  $('highlights').innerHTML=Object.keys(kinds).map(k=>{
    const ls=profits.filter(p=>p.kind===k),p=ls.find(x=>x.risk!=='核价')||ls[0];
    const unv=ls.filter(x=>x.risk==='核价').length;
    const tag=p?(p.cd?'冷却 '+cdText(p):p.risk==='核价'?'先核价':p.vendor?'卖店 · 缓存价':(p.isGear?'装备 · ':'')+p.risk+'风险'):'';
    const extra=k==='vendor'&&p&&p.risk!=='核价'&&unv?' · 另有 '+unv+' 待核价':'';
    const val=p?(tc?p.econProfit:p.profit):null;
    const tNote=p&&p.timeSec!=null?' · '+dur(p.timeSec):'';
    return `<button class="pick" style="--accent:${accents[k]}" data-pick="${k}">${art(k)}
    <div class="flex">${icon(k)} ${kinds[k]} <span>${ls.length} 个机会</span></div>
    <strong>${p?cash(val,true):'—'}</strong><div class="sub">${p?esc(items[p.id].name)+'<small>'+(tc?'扣时净利':'估算净利')+tNote+' · '+tag+extra+'</small>':(tc?'暂无高于时薪的方案':'暂无正收益方案')}</div></button>`;
  }).join('');
  controls();renderRows();
}
const select=(id,label,choices,value)=>`<select id="${id}" aria-label="${label}">${opt('',label,!value)}${choices.map(k=>opt(k,k,k===value)).join('')}</select>`;
function controls(){
  const radar=page==='radar',isCombo=radar&&kind==='combo';
  const tabs={all:'全部',craft:'制作',vendor:'卖店',flip:'转卖',combo:'推荐组合'};
  const tcText=hasTimeCost()?` · 时薪 ${cfg.hourlyGold} 金`:'';
  $('bar').innerHTML=`<div class="tabrow">${radar?' <div class="pills">'+Object.keys(tabs).map(k=>`<button data-kind="${k}" class="pill ${k===kind?'active':''}">${tabs[k]}</button>`).join('')+'</div>':'<h2>'+(page==='star'?'关注清单':'物品报价')+'</h2>'}
  <button class="plain params" data-action="params">${icon('settings')}<span>${cfg.budget} 金 · 手续费 ${cfg.fee}%${tcText}</span></button></div>`;
  const profs=[...new Set(data.plans.map(p=>p.prof).filter(Boolean))].sort();
  $('filters').innerHTML=isCombo?select('prof','全部专业',profs,prof)+
    `<select id="comboGear" aria-label="装备包含">${opt('1','含装备制作',comboGear)}${opt('0','不含装备',!comboGear)}</select>`:
    radar?select('prof','全部专业',profs,prof)+
    select('risk','筛选条件',['降价后盈利','易学配方(训练师/不限量店)','AH有图纸在售','高活跃 (S/A)','隐藏待核价','无需专业','无制作冷却','仅看冷却配方','仅看回收','仅看精华拆合','含扣时亏损','含亏损配方'],risk):
    select('cat','全部类别',[...new Set(data.items.filter(i=>!i.offAh).map(i=>i.category))].sort(),cat);
  const searchBox=$('search').closest('.search');
  if(searchBox)searchBox.hidden=isCombo;
  $('search').placeholder=radar?'搜索物品、ID 或材料':'搜索物品、ID 或子类别';
}
const keyOf=p=>[p.kind,p.id,p.spell].join('/');
const selKeyOf=p=>!p?'':(p.kind?keyOf(p):String(p.id));
const comboCacheKey=()=>snap?`${snap.key}:${snap.observedAt}:${prof}:${comboGear?1:0}:${JSON.stringify(cfg)}`:'';
function buildHash(){
  const p=new URLSearchParams();
  if(page==='radar'){
    if(kind&&kind!=='all')p.set('kind',kind);
    if(prof)p.set('prof',prof);
    if(kind==='combo'){
      if(!comboGear)p.set('cg','0');
    }else{
      if(risk)p.set('risk',risk);
      const q=$('search')?.value.trim()||'';
      if(q)p.set('q',q);
      if(sort){p.set('sort',sort);if(!desc)p.set('asc','1')}
      if(pg>1)p.set('pg',String(pg));
      const sk=selKeyOf(sel);
      if(sk)p.set('sel',sk);
      if(chart==='history')p.set('chart','history');
    }
  }else if(page==='chart'||page==='star'){
    if(cat)p.set('cat',cat);
    const q=$('search')?.value.trim()||'';
    if(q)p.set('q',q);
    if(sort&&!(sort==='units'&&desc)){p.set('sort',sort);if(!desc)p.set('asc','1')}
    if(pg>1)p.set('pg',String(pg));
    const sk=selKeyOf(sel);
    if(sk)p.set('sel',sk);
    if(chart==='history')p.set('chart','history');
  }else if(page==='trend'){
    if(typeof trendId!=='undefined'&&trendId>0)p.set('id',String(trendId));
    if(typeof trendWindow!=='undefined'&&trendWindow>0)p.set('w',String(trendWindow));
    if(typeof trendSearch!=='undefined'&&trendSearch.trim())p.set('q',trendSearch.trim());
    if(typeof trendOnlyFav!=='undefined'&&trendOnlyFav)p.set('fav','1');
    if(typeof trendDiscount!=='undefined'&&trendDiscount)p.set('disc','1');
  }else if(page==='level'){
    if(typeof lvlSlug!=='undefined'&&lvlSlug){
      p.set('slug',lvlSlug);
      if(typeof lvlTab!=='undefined'&&lvlTab&&lvlTab!=='guide')p.set('tab',lvlTab);
    }else if(typeof lvlSort!=='undefined'&&lvlSort==='cheap'){
      p.set('sort','cheap');
    }
  }else if(page==='db'){
    if(typeof dbView!=='undefined'&&dbView&&dbId){
      p.set('view',dbView);p.set('id',String(dbId));
      if(dbView==='spell'&&dbFilters.fac)p.set('fac',dbFilters.fac);
      if(dbView==='dungeon'){
        for(const k of DB_DUNGEON_KEYS)if(dbFilters[k])p.set(k,dbFilters[k]);
        if(dbDngSub==='quests')p.set('dtab','quests');
        if(dbQuery)p.set('q',dbQuery);
      }
    }else if(typeof dbTab!=='undefined'){
      if(dbTab&&dbTab!=='overview')p.set('tab',dbTab);
      if(dbQuery)p.set('q',dbQuery);
      if(dbSort){p.set('sort',dbSort);if(!dbDesc)p.set('asc','1')}
      if(dbPg>1)p.set('pg',String(dbPg));
      for(const [k,v] of Object.entries(dbFilters||{}))if(v)p.set(k,String(v));
    }
  }else if(page==='gear'){
    if(typeof ghCls!=='undefined'&&ghCls)p.set('cls',ghCls);
    if(typeof ghSpec!=='undefined'&&ghSpec)p.set('spec',ghSpec);
    if(typeof ghStage!=='undefined'&&ghStage&&ghStage!=='p1')p.set('stage',ghStage);
    if(typeof ghViewMode!=='undefined'&&ghViewMode==='matrix')p.set('mode','matrix');
  }else if(page==='talents'){
    if(typeof thCls!=='undefined'&&thCls)p.set('cls',thCls);
    if(typeof thSpec!=='undefined'&&thSpec)p.set('spec',thSpec);
    if(typeof thCat!=='undefined'&&thCat&&thCat!=='all')p.set('cat',thCat);
    if(typeof thTotalSpent==='function'&&thTotalSpent()>0&&typeof thEncodeGif2==='function'&&typeof thData!=='undefined'&&thData){
      p.set('code',thEncodeGif2(thData.gi,thAlloc));
    }
  }else if(page==='keybinds'){
    if(typeof kbCls!=='undefined'&&kbCls)p.set('cls',kbCls);
    if(typeof kbSpec!=='undefined'&&kbSpec)p.set('spec',kbSpec);
    if(typeof kbPreset!=='undefined'&&kbPreset&&kbPreset!=='ergo')p.set('preset',kbPreset);
  }else if(page==='char'){
    if(typeof chTab!=='undefined'&&chTab&&chTab!=='overview')p.set('tab',chTab);
    if(typeof chActiveId!=='undefined'&&chActiveId)p.set('id',chActiveId);
    if(typeof chTab!=='undefined'&&chTab==='assistant'){
      if(typeof chAstHours!=='undefined'&&chAstHours!==2)p.set('hrs',String(chAstHours));
      if(typeof chAstGoal!=='undefined'&&chAstGoal&&chAstGoal!=='balanced')p.set('goal',chAstGoal);
    }
  }
  const qs=p.toString();
  return '#'+page+(qs?'?'+qs:'');
}
function syncHash(mode='push'){
  if(applyingHash)return;
  const next=buildHash();
  lastAppliedHash=next;
  if(location.hash===next)return;
  try{
    if(mode==='replace')history.replaceState(null,'',next);
    else history.pushState(null,'',next);
  }catch{location.hash=next}
}
function parseHash(raw=location.hash){
  const s=String(raw||'').replace(/^#/,'');
  const qi=s.indexOf('?');
  const rawPage=(qi===-1?s:s.slice(0,qi)).trim();
  const params=new URLSearchParams(qi===-1?'':s.slice(qi+1));
  return {page:rawPage in pages?rawPage:'db',params};
}
function applyHash(initial=false){
  const cur=location.hash||'';
  const {page:nextPage,params:p}=parseHash(cur);
  applyingHash=true;
  try{
    if(!initial){
      if($('modal')?.open)$('modal').close();
      if(window.hideWowTooltip)hideWowTooltip();
    }
    page=nextPage;
    reset();
    if(page==='radar'){
      const k=p.get('kind')||'all';
      kind=['all','craft','vendor','flip','combo'].includes(k)?k:'all';
      prof=p.get('prof')||'';
      if(kind==='combo'){
        comboGear=p.get('cg')!=='0';
      }else{
        risk=p.get('risk')||'';
        $('search').value=p.get('q')||'';
        sort=p.get('sort')||'';
        desc=p.get('asc')!=='1';
        pg=Math.max(1,parseInt(p.get('pg')||'1',10)||1);
        pendingSelKey=p.get('sel')||'';
        chart=p.get('chart')==='history'?'history':'levels';
      }
    }else if(page==='chart'||page==='star'){
      cat=p.get('cat')||'';
      $('search').value=p.get('q')||'';
      sort=p.get('sort')||'';
      desc=p.get('asc')!=='1';
      pg=Math.max(1,parseInt(p.get('pg')||'1',10)||1);
      pendingSelKey=p.get('sel')||'';
      chart=p.get('chart')==='history'?'history':'levels';
    }else if(page==='trend'){
      if(typeof trendId!=='undefined'){
        const idParam=parseInt(p.get('id')||'0',10)||0;
        if(idParam>0){trendId=idParam;save('trendId',idParam)}
        const w=parseInt(p.get('w')||'0',10)||0;
        trendWindow=[0,1,7,30].includes(w)?w:0;
        trendSearch=p.get('q')||'';
        trendOnlyFav=p.get('fav')==='1';
        trendDiscount=p.get('disc')==='1';
      }
    }else if(page==='level'){
      if(typeof lvlSlug!=='undefined'){
        const rawSlug=p.get('slug')||'';
        const nextSlug=/^[a-z0-9_-]+$/i.test(rawSlug)?rawSlug:'';
        if(nextSlug&&lvlSlug&&nextSlug!==lvlSlug&&typeof lvlOpt!=='undefined')lvlOpt.spec=0;
        lvlSlug=nextSlug;
        const t=p.get('tab')||'guide';
        lvlTab=['guide','recipes','outputs','gather','fish'].includes(t)?t:'guide';
        lvlSort=p.get('sort')==='cheap'?'cheap':'group';
      }
    }else if(page==='db'){
      if(typeof dbTab!=='undefined'){
        const v=p.get('view')||'';
        const vid=p.get('id')||'';
        if(['item','quest','npc','object','spell','set','dungeon','faction'].includes(v)&&vid){
          dbView=v;dbId=vid;dbQuery=p.get('q')||'';
          if(v==='spell'){
            dbTab='spells';
            dbFilters=['H','A'].includes(p.get('fac'))?{fac:p.get('fac')}:{};
          }
          if(v==='dungeon'){
            dbTab='dungeons';
            dbFilters=Object.fromEntries(DB_DUNGEON_KEYS.filter(k=>p.get(k)).map(k=>[k,p.get(k)]));
            dbDngSub=p.get('dtab')==='quests'?'quests':'loot';
          }
        }else{
          dbView='';dbId='';
          const tb=p.get('tab')||'overview';
          dbTab=['overview','gear','items','quests','npcs','objects','spells','sets','t05','dungeons','raids','raid-prices','supplies','factions'].includes(tb)?tb:'overview';
          dbQuery=p.get('q')||'';
          dbSort=p.get('sort')||'';
          dbDesc=p.get('asc')!=='1';
          dbPg=Math.max(1,parseInt(p.get('pg')||'1',10)||1);
          dbFilters={};
          if(typeof DB_FILTER_KEYS!=='undefined'){
            for(const fk of DB_FILTER_KEYS){
              const fv=p.get(fk);
              if(fv)dbFilters[fk]=fv;
            }
          }
        }
      }
    }else if(page==='gear'){
      if(typeof ghCls!=='undefined'){
        const hasUrlSel=p.has('cls')||p.has('spec')||p.has('stage')||p.has('mode');
        if(hasUrlSel){
          const c=p.get('cls');if(c){const nc=c.toUpperCase();if(nc!==ghCls)ghRaceManual=false;ghCls=nc;}
          const sp=p.get('spec');if(sp)ghSpec=sp;
          const st=p.get('stage');ghStage=GH_STAGES.includes(st)?st:(p.has('cls')?'p1':ghStage);
          ghViewMode=p.get('mode')==='matrix'?'matrix':(p.has('cls')?'builder':ghViewMode);
          if(typeof ghSavePref==='function')ghSavePref();
        }
      }
    }else if(page==='talents'){
      if(typeof thCls!=='undefined'){
        const c=p.get('cls');if(c){const nc=c.toUpperCase();if(nc!==thCls){thCls=nc;thData=null}}
        thSpec=p.get('spec')||'';
        const ct=p.get('cat')||'all';
        thCat=['all','pve','wcl','leveling','pvp','boss'].includes(ct)?ct:'all';
        thPendingCode=p.get('code')||'';
      }
    }else if(page==='keybinds'){
      if(typeof kbCls!=='undefined'){
        const c=p.get('cls');if(c)kbCls=c.toUpperCase();
        const sp=p.get('spec');if(sp)kbSpec=sp;
        const pr=p.get('preset');if(pr)kbPreset=pr;
      }
    }else if(page==='char'){
      if(typeof chTab!=='undefined'){
        const tb=p.get('tab')||'overview';
        chTab=['overview','assistant','gold','upgrades','inventory','details','addon'].includes(tb)?tb:'overview';
        const cid=p.get('id')||'';
        if(cid&&cid!==chActiveId){chActiveId=cid;chData=null;chAstData=null;chSpecOverride='';chStageOverride='';}
        const h=parseFloat(p.get('hrs')||'');
        if(Number.isFinite(h)&&h>=0.25&&h<=12&&typeof chAstHours!=='undefined')chAstHours=h;
        const g=p.get('goal')||'';
        if(['gold','gear','balanced'].includes(g)&&typeof chAstGoal!=='undefined')chAstGoal=g;
      }
    }
    lastAppliedHash=cur;
    if(!initial)render();
  }finally{applyingHash=false}
}
function onHashNav(){
  const cur=location.hash||'';
  if(applyingHash||cur===lastAppliedHash)return;
  applyHash(false);
}
window.addEventListener('popstate',onHashNav);
window.addEventListener('hashchange',onHashNav);
function filterRows(){
  const rawNeedle=$('search').value.trim();
  const needle=rawNeedle.toLowerCase();
  const numId=/^#?\d+$/.test(rawNeedle)?rawNeedle.replace(/^#/,''):'';
  const tc=hasTimeCost();
  if(page==='radar'){
    rows=data.plans.filter(p=>(kind==='all'||p.kind===kind)&&(!prof||p.prof===prof)&&
      (!needle||(numId?[p.id,p.spell,p.learn?.itemId,...(p.mats||[]).map(m=>m.id),...(p.rawMats||[]).map(m=>m.id),...(p.subcrafts||[]).flatMap(s=>[s.id,s.spell])].some(x=>x!=null&&String(x)===numId):
        [items[p.id].name,p.id,p.prof,p.convert?'精华拆合 '+p.convert:'',p.spell,p.learn?.label,p.learn?.ease,p.learn?.specReq,...(p.mats||[]).flatMap(m=>[m.name,m.id]),...(p.rawMats||[]).flatMap(m=>[m.name,m.id])].join(' ').toLowerCase().includes(needle)))&&
      (risk==='含亏损配方'||(risk==='含扣时亏损'?p.profit>0:(tc?p.econProfit>0:p.profit>0)))&&
      (risk!=='降价后盈利'||(tc?p.econStress>0:p.stress>0))&&
      (risk!=='易学配方(训练师/不限量店)'||(p.kind==='craft'&&Boolean(p.learn?.easy)))&&
      (risk!=='AH有图纸在售'||(p.kind==='craft'&&p.learn?.ahPrice!=null))&&
      (risk!=='高活跃 (S/A)'||(p.grade==='S'||p.grade==='A'))&&
      (risk!=='隐藏待核价'||p.risk!=='核价')&&(risk!=='无需专业'||!p.prof)&&
      (risk!=='无制作冷却'||(p.prof&&p.cd===0))&&(risk!=='仅看冷却配方'||Boolean(p.prof&&p.cd))&&
      (risk!=='仅看回收'||p.vendor)&&(risk!=='仅看精华拆合'||Boolean(p.convert)));
  }else{
    rows=data.items.filter(r=>(page==='star'?fav.has(r.id):!r.offAh)&&(!cat||r.category===cat)&&
      (numId?String(r.id)===numId:[r.name,r.id,r.sub].join(' ').toLowerCase().includes(needle))).map(r=>({...r,change:r.prior?(r.low/r.prior-1)*100:null}));
  }
  const field=sort||(page!=='radar'?'units':'');
  if(field)rows.sort((a,b)=>a[field]==null?1:b[field]==null?-1:(a[field]-b[field])*(desc?-1:1));
}
async function loadCombo(){
  const token=++comboToken;
  const reqKey=comboCacheKey();
  $('rows').innerHTML=empty('正在分配无冲突组合…');
  try{
    const res=await api('portfolio',{...args(),...cfg,prof,includeGear:comboGear?1:0});
    if(token!==comboToken)return;
    combo=res;
    comboKey=reqKey;
    if(page==='radar'&&kind==='combo')renderCombo();
  }catch(e){if(token===comboToken)$('rows').innerHTML=empty(esc(e.message))}
}
function comboShoppingText(){
  const c=combo||data.portfolio;if(!c)return '';
  const tc=hasTimeCost();
  const timeInfo=`预计总耗时 ${dur(c.timeSec)}`+(c.gph!=null?`（折合 ${exact(c.gph)}/时）`:'')+(tc?`，时间成本 ${exact(c.timeCost)}，扣时净利 ${exact(c.econProfit)}`:'');
  const lines=[marketName(snap)+' '+fmt(snap.observedAt)+' 推荐组合（预算 '+cfg.budget+' 金'+(tc?' · 时薪 '+cfg.hourlyGold+' 金/时':'')+'）',
    '总投入 '+exact(c.cost)+'，账面净利 '+exact(c.profit)+'，压测净利 '+exact(c.stress)+'（ROI '+c.roi+'%）',
    timeInfo,'','【合并采购清单】'];
  for(const s of c.shopping){
    const parts=[];
    if(s.ah)parts.push('拍卖行 × '+s.ah+'（最高 '+exact(s.maxUnit)+'）');
    if(s.npc)parts.push('商人 × '+s.npc);
    lines.push(s.name+'：'+parts.join(' + ')+'  小计 '+exact(s.total));
  }
  lines.push('','【执行步骤】');
  for(const a of c.actions){
    const act=a.kind==='craft'?(a.convert?`精华${a.convert} ${a.runs} 次（产 ${a.qty}）`:`${a.prof} 制作 ${a.runs} 次（产 ${a.qty}）`):a.kind==='vendor'?`买入 ${a.qty} 卖店`:`扫货 ${a.qty} 转卖`;
    const profText=tc?`扣时净利 ${exact(a.econProfit)}（账面 ${exact(a.profit)}）`:`净利 ${exact(a.profit)}`;
    lines.push(`${a.name} · ${act}${craftPerRun(a)?' · '+craftPerRun(a):''} · ${a.vendor?'卖店':'挂价'} ${exact(a.target)} · 约 ${dur(a.timeSec)} · ${profText}`);
    for(const sub of a.subcrafts||[])lines.push(`  └ 先自制 ${sub.name} × ${sub.qty}（${sub.prof} ${sub.runs} 次 ${craftPerRun(sub)}）`);
  }
  lines.push('','已扣除共享材料档位、共享冷却与合并采购耗时，执行前请复核实时挂单。');
  return lines.join('\n');
}
function renderCombo(){
  const c=combo||data.portfolio;
  const tc=hasTimeCost();
  if(!c||!c.actions.length){
    $('rows').innerHTML=empty('当前预算与筛选条件下暂无无冲突的降价抗跌组合<br><small>可调高预算、调低时间成本、切换全部专业或允许含装备制作</small>');
    $('foot').innerHTML='<span>共 0 项动作</span>';
    $('detail').innerHTML=empty('生成组合后，这里显示去重合并后的采购清单');
    return;
  }
  const cProf=tc?c.econProfit:c.profit,cStr=tc?c.econStress:c.stress;
  const hasCd=c.actions.some(a=>a.cd>0);
  $('rows').innerHTML=`<div class="combo-head">
    <div class="summary">
      <div><small>组合投入</small><strong>${cash(c.cost)}</strong><small>剩余 ${exact(c.remaining)}</small></div>
      <div><small>${tc?'扣时净利':'估算净利'}</small><strong class="${color(cProf)}">${cash(cProf,true)}</strong><small>${tc?'账面 '+exact(c.profit)+' · 扣时 '+exact(c.timeCost):'ROI '+pc(c.roi)}</small></div>
      <div><small>${tc?'扣时压测':'压测净利'}</small><strong class="${color(cStr)}">${cash(cStr,true)}</strong><small>降价 ${cfg.shock}%</small></div>
      <div><small>预计耗时</small><strong>${dur(c.timeSec)}</strong><small>${c.gph!=null?(hasCd?'本轮 ':'')+exact(c.gph)+'/时':'—'}</small></div>
    </div>
    ${note(`按边际风险调整收益率（扣除单笔建仓摩擦与最低净利门槛${tc?'，并按 '+cfg.hourlyGold+' 金/小时计入全流程时间成本':''}）在同一笔 ${cfg.budget} 金预算内逐批分配，实时扣减共用拍卖档位、共享冷却组、合并采购搜货耗时与 NPC 整包余料，并排除待核价（wowdb）、历史暴涨/价差异常及卖半成品更赚方案。已跳过 ${c.skippedConflicts} 项冲突、低于时薪、过小或超预算方案。`)}
  </div>
  <div class="tablewrap"><table><thead><tr><th>物品 / 动作</th><th>数量</th><th>投入</th><th>耗时</th><th>${tc?'扣时净利':'估算净利'}</th><th class="optional">${tc?'扣时压测':'压测净利'}</th><th></th></tr></thead><tbody>
  ${c.actions.map((a,idx)=>{
    const r=items[a.id]||{id:a.id,name:a.name,icon:0,quality:1};
    const sub=a.kind==='craft'?(a.convert?'精华拆合 · '+a.convert+' ×'+a.runs:a.prof+' ×'+a.runs)+(a.learn&&learnShort(a.learn)?' · '+learnShort(a.learn):'')+(a.vendor?' · 卖店':'')+(a.isGear?' · 装备':'')+(a.subcrafts?.length?' · 含自制材料':'')+(a.cd?' · 冷却':''):kinds[a.kind]+(a.slots?' · '+a.slots+'格':'');
    const ap=tc?a.econProfit:a.profit,as=tc?a.econStress:a.stress;
    const rateSub=(craftPerRun(a)?`<small class="subnum">${craftPerRun(a)}</small>`:'')+
      (a.gph!=null?`<small class="subnum">${a.cd>0?'冷却 ':''}${exact(a.gph)}/时</small>`:'');
    return `<tr><td>${info(r,sub,{spell:a.spell,combo:idx})}</td><td class="num">${count(a.qty)}</td><td class="num">${cash(a.cost)}</td><td class="num" title="${esc(timeParts(a.timeDetail,a.vendor))}">${dur(a.timeSec)}${rateSub}</td><td class="num ${color(ap)}">${cash(ap,true)}${tc?`<small class="subnum">账面 ${exact(a.profit)}</small>`:''}</td><td class="num optional ${color(as)}">${cash(as,true)}</td><td><button class="plain" data-item="${a.id}" ${items[a.id]?.offAh?'disabled':''}>行情</button></td></tr>`;
  }).join('')}</tbody></table></div>`;
  $('foot').innerHTML=`<span>共 ${c.actions.length} 项动作 · ${c.shopping.length} 种采购 · 约 ${dur(c.timeSec)}</span><button data-action="copyCombo">${icon('copy')}复制组合清单</button>`;
  $('detail').innerHTML=`<div class="split"><h2>合并采购清单</h2><small>${c.shopping.length} 种物品</small></div>
    <p class="muted" style="margin-top:8px">以下数量已跨动作合并去重，重复材料的搜货耗时仅计一次。</p>
    <div class="part" style="margin-top:14px">
      ${c.shopping.map(s=>{
        const desc=[s.ah?'拍卖行 × '+count(s.ah)+'（最高 '+exact(s.maxUnit)+'）':'',s.npc?'商人 × '+count(s.npc):''].filter(Boolean).join(' + ');
        return line(`<span class="inline-item">${miniPic(s.id)}<div><button class="plain" data-item="${s.id}" ${items[s.id]&&!items[s.id].offAh?'':'disabled'}>${esc(s.name)}</button><br><small>${desc}</small></div></span>`,exact(s.total));
      }).join('')}
      <div class="part" style="margin-top:14px">
        ${line('采购合计','<b>'+exact(c.cost)+'</b>')}
        ${line('预计回款（扣费后）',exact(c.cost+c.profit))}
        ${line('预计总耗时<br><small>'+esc(timeParts(c.timeDetail))+'</small>',dur(c.timeSec))}
        ${tc?line('时间成本（'+cfg.hourlyGold+' 金/时）','−'+exact(c.timeCost))+line('组合扣时净利',`<b class="${color(c.econProfit)}" style="color:var(--${c.econProfit>=0?'green':'red'})">${exact(c.econProfit)}</b>`):''}
        ${line(hasCd?'本轮实操效率（含一次性冷却）':'组合折合时薪',gphCash(c.gph))}
      </div>
    </div>
    <div class="actions" style="flex-direction:column"><button class="gold" data-action="copyCombo">${icon('copy')}复制完整组合清单</button><button data-action="copyComboAuc">${icon('copy')}复制 Auctionator 导入清单</button></div>`;
}
function info(r,detail,opts){
  return `<div class="item">${pic(r,opts)}<div><div class="name" title="${esc(r.name)}">${esc(r.name)}</div><small>${esc(detail)}</small></div></div>`;
}
function renderRows(){
  if(page==='radar'&&kind==='combo'){
    if(combo&&comboKey===comboCacheKey()){++comboToken;renderCombo()}
    else loadCombo();
    return;
  }
  filterRows();
  const radar=page==='radar',tc=hasTimeCost(),totalPages=Math.max(1,Math.ceil(rows.length/perPage));
  if(pendingSelKey){
    const idx=rows.findIndex(p=>selKeyOf(p)===pendingSelKey);
    if(idx!==-1){
      pg=Math.floor(idx/perPage)+1;
      sel=rows[idx];
    }
    pendingSelKey='';
  }
  pg=Math.max(1,Math.min(pg,totalPages));
  const start=(pg-1)*perPage,list=rows.slice(start,start+perPage);
  const oldKey=selKeyOf(sel);
  sel=list.find(p=>selKeyOf(p)===oldKey)||list[0];
  const web=isWebScan(snap);
  const hdr=radar?[
      ['','物品 / 策略'],
      ['cost','投入'],
      [tc?'econProfit':'profit',tc?'扣时净利':'估算净利'],
      ['gph','折合时薪'],
      ['roi','收益率','compact-hide'],
      [tc?'econStress':'stress',tc?'扣时压测':'压测净利','optional'],
      ['','关注']
    ]:[
      ['','物品 / 分类'],['low','最低价'],web?['lots','挂单数']:['median','中位价'],['units','在售量','compact-hide'],['change','较上次','optional'],['','关注']
    ];
  $('rows').innerHTML=!list.length?empty(page==='star'&&!fav.size?'点击物品旁的星标，添加到关注清单':'没有符合条件的结果<br><button data-action="clear">清除筛选</button>'):
    `<div class="tablewrap"><table><thead><tr>${hdr.map(([k,label,c])=>{
      const active=k===(sort||(radar?'':'units'));
      return `<th class="${c||''}">${!k?label:`<button class="sort ${active?'active':''}" data-sort="${k}">${label}${icon(active?(desc?'down':'up'):'sort')}</button>`}</th>`
    }).join('')}</tr></thead><tbody>${list.map((p,i)=>{
      const r=items[p.id],tag=radar?[
        p.convert?'精华拆合 · '+p.convert:p.prof?p.prof+' '+p.skill+(p.vendor?' · 卖店':p.cd?' · 冷却':''):kinds[p.kind],
        learnShort(p.learn),
        p.isGear?'装备':'', p.subcrafts?.length?'自制材料':'', p.sellIntermediate?'卖半成品更赚':'',
        p.cdBest===false?'非最优冷却':'', p.spike?'暴涨 ×'+count(p.spike):'', p.extremeSpread?'价差异常':'',
        p.lowLots?'挂单偏少':'', p.thinBook?'单档':'', p.grade?p.grade+'级':'',
        tc&&p.profit>0&&p.econProfit<=0?'低于时薪':'',
        p.vendor&&p.slots>1?p.slots+'格':'', p.risk==='核价'?'待核价':''
      ].filter(Boolean).join(' · '):[r.category,r.sub].filter(Boolean).join(' · ');
      const showP=tc?p.econProfit:p.profit,showS=tc?p.econStress:p.stress;
      const effWage=p.cd>0&&p.activeGph!=null?p.activeGph:p.gph;
      const gphCls=p.gph==null?'muted':(tc&&effWage!=null&&effWage<cfg.hourlyGold*10000?'down':color(p.gph));
      const gphSub=[craftPerRun(p),p.cd>0?'冷却 '+cdText(p):'',dur(p.timeSec)].filter(Boolean).join(' · ');
      return `<tr tabindex="0" data-row="${start+i}" class="${p===sel?'selected':''}"><td>${info(r,tag,radar?{spell:p.spell,plan:keyOf(p)}:{})}</td>${radar?
        `<td class="num">${cash(p.cost)}</td><td class="num ${color(showP)}">${cash(showP,true)}${tc?`<small class="subnum">账面 ${exact(p.profit)}</small>`:''}</td><td class="num ${gphCls}">${gphCash(p.gph)}<small class="subnum">${esc(gphSub)}</small></td><td class="num compact-hide">${pc(p.roi)}</td><td class="num optional ${color(showS)}">${cash(showS,true)}</td>`:
        `<td class="num">${cash(r.low||null)}</td><td class="num">${web?count(r.lots):cash(r.median||null)}</td><td class="num compact-hide">${count(r.units)}</td><td class="num optional">${p.change==null?'—':pc(p.change)}</td>`}
      <td>${star(p.id)}</td></tr>`;
    }).join('')}</tbody></table></div>`;
  const first=Math.max(1,Math.min(pg-2,totalPages-4));
  const starBtn=page==='star'&&rows.length?`<button data-action="copyStarAuc">${icon('copy')}复制 Auctionator 清单</button>`:'';
  $('foot').innerHTML=`<span>共 ${count(rows.length)} ${radar?'个方案':'种物品'}</span><div class="flex" style="gap:8px;flex-wrap:wrap;justify-content:flex-end">${starBtn}<div class="pages"><button data-pg="${pg-1}" ${pg===1?'disabled':''} aria-label="上一页">${icon('back')}</button>${Array.from({length:Math.min(totalPages,5)},(_,i)=>first+i).map(n=>`<button data-pg="${n}" class="${pg===n?'active':''}">${n}</button>`).join('')}<button data-pg="${pg+1}" ${pg===totalPages?'disabled':''} aria-label="下一页">${icon('go')}</button></div></div>`;
  showDetail();
}

function drawPlot(){
  const el=$('plot');if(!el||!detail)return;
  const depth=chart==='levels';
  const levels=detail.levels;
  const r=items[sel.id];
  if(!depth&&(detail.series.length<2||detail.series.some(s=>s[1]==null))){
    el.innerHTML=empty(detail.series.length<2?'目前只有一份快照<br>下次同步后显示最低价走势':'部分时点没有报价，打开完整走势查看断点');return;
  }
  if(depth&&!levels.length){el.innerHTML=empty(isWebScan(snap)?'网络总览仅提供最低价和在售总量<br>暂无该时点的完整挂单深度':'没有一口价报价');return;}
  let total=0;
  let data=depth?levels.map(([price,qty])=>[price,total+=qty,qty]):detail.series.map(([ts,price])=>[ts,price]);
  if(depth){
    // Trim only the display of extreme asking prices, never the calculations.
    const idx=data.findIndex(d=>d[1]>=r.units*.95);
    const cap=idx===-1?data.length:Math.max(3,idx+1);
    data=data.slice(0,cap);
  }
  const W=365,H=154,left=44,right=350,top=15,base=126;
  const minX=data[0][0],maxX=data.at(-1)[0],maxY=Math.max(1,...data.map(d=>d[1]));
  const x=a=>minX===maxX?(left+right)/2:left+(a-minX)/(maxX-minX)*(right-left);
  const y=a=>base-a/maxY*(base-top);
  const xLabel=v=>depth?exact(Math.round(v)):fmt(v).slice(6);
  const yLabel=v=>!depth?gold(Math.round(v))+'金':v>=10000?count(v/10000)+'万':count(Math.round(v));
  let path='M'+left+' '+(depth?base:y(data[0][1]));
  data.forEach(([a,b])=>path+=depth?' H'+x(a)+' V'+y(b):' L'+x(a)+' '+y(b));
  path+=' H'+right;
  let ticks=data.length>2?[data[0],data[Math.floor(data.length/2)],data.at(-1)]:data;
  if(ticks.length===3&&(x(ticks[1][0])<left+85||x(ticks[1][0])>right-85))ticks.splice(1,1);
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${depth?'按单价累计的在售数量':'历次快照最低单价'}">
  <defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#3ee07b" stop-opacity=".28"/><stop offset="1" stop-color="#3ee07b" stop-opacity=".02"/></linearGradient></defs>
  ${[0,1,2,3].map(i=>`<path d="M${left} ${y(i*maxY/3)}H${right}" stroke="#44331d" stroke-width="1" stroke-dasharray="3 4"/><text x="${left-7}" y="${y(i*maxY/3)+4}" text-anchor="end">${esc(yLabel(i*maxY/3))}</text>`).join('')}
  <path d="${path} V${base} H${left}Z" stroke="none" fill="url(#shade)"/>
  <path d="${path}" stroke="#3ee07b" stroke-width="2.2"/>
  ${ticks.map(([a,b],i)=>`<text x="${x(a)}" y="146" text-anchor="${ticks.length===1?'middle':i===0?'start':i===ticks.length-1?'end':'middle'}">${esc(xLabel(a))}</text>`).join('')}
  <circle id="cursor" r="4" cx="${x(maxX)}" cy="${y(data.at(-1)[1])}" fill="#3ee07b" stroke="#142b1c" stroke-width="3"/>
  </svg><div class="tip" hidden></div>`;
  const tip=el.querySelector('.tip');
  el.onpointermove=ev=>{
    const box=el.getBoundingClientRect(),px=ev.clientX-box.left;
    const [a,b,c]=data.reduce((u,v)=>Math.abs(x(u[0])-W*px/box.width)<Math.abs(x(v[0])-W*px/box.width)?u:v);
    $('cursor').setAttribute('cx',x(a));$('cursor').setAttribute('cy',y(b));
    tip.hidden=false;
    tip.innerHTML=depth?cash(a)+' · 本档 '+count(c)+' 件<br>累计 '+count(b)+' 件':fmt(a)+'<br>最低 '+cash(b);
    tip.style.left=Math.max(0,Math.min(px+6,box.width-tip.offsetWidth))+'px';
  };
  el.onpointerleave=()=>tip.hidden=true;
}
function matText(m){
  if(m.crafted)return '自制（'+m.via+'）';
  return [m.ah?'拍卖行 × '+m.ah+(m.maxUnit>0?'（≤ '+exact(m.maxUnit)+'）':''):'',m.npc?'商人 × '+m.npc:''].filter(Boolean).join(' + ');
}
function cdText(p){
  return p.cd==null?'未核实':p.cd?(p.cd>=3600?count(p.cd/3600)+' 小时':count(p.cd/60)+' 分钟'):'未标注';
}
function planDetails(p,r){
  const craft=p.kind==='craft',tc=hasTimeCost();
  let notes=[];
  if(p.vendor)notes.push('回收价来自 '+r.sellSource+'。<b>/fah price '+r.id+'</b> 只能查询缓存价，请在商人窗口确认实际回收价。');
  else notes.push('按全部售出估算，挂单量不能代表成交量。'+(p.kind==='flip'?'先确认低价档能全部买完。':''));
  if(p.convert)notes.push('精华 '+esc(p.convert)+' 转换（无冷却，不涨技能点）。');
  if(p.cd)notes.push('配方冷却 '+cdText(p)+'，收益为单次估算。');
  if(p.cdBest===false)notes.push('与「'+esc(p.cdBestName)+'」共用冷却（'+esc(p.cdGroup)+'），当前非最优选择。');
  if(p.isGear)notes.push('装备周转通常慢于消耗品，'+(p.partialCache?'部分挂单名称未缓存，':'')+'上架前请核对同款词缀与附魔。');
  if(p.subcrafts?.length)notes.push('已展开 '+p.subcrafts.length+' 步中间材料自制'+(p.save>0?'，比直购材料省 '+exact(p.save):'')+'。');
  if(p.sellIntermediate)notes.push('注意：直接出售自制中间材料预计多赚 '+exact(-p.valueAdd)+'，排序已降权。');
  if(p.depositWarn)notes.push('若流拍 1 次，估算保管费 '+exact(p.deposit1)+' 将吞没当前净利。');
  if(p.spike)notes.push('目标价较近期历史加权中位价锚点暴涨约 '+count(p.spike)+' 倍，疑似扫货拉盘，已降权并移出推荐组合。');
  if(p.extremeSpread)notes.push('无冷却配方目标价超过单位成本 10 倍，价差异常大，已降权并移出推荐组合，建议先试卖少量。');
  if(p.lowLots)notes.push('当前拍卖行挂单不足 8 单，装备流动性偏低，已降权并移出推荐组合。');
  if(p.thinBook)notes.push(isWebScan(snap)?'当前仅掌握最低挂单价，批量购买前请核对后续档位。':'当前拍卖行仅有 1 个价位档，易受单人改价或砸盘影响。');
  if(tc&&p.profit>0&&p.econProfit<=0)notes.push('按 '+cfg.hourlyGold+' 金/小时计，预计耗时 '+dur(p.timeSec)+' 折合时间成本 '+exact(p.timeCost)+'，已高于账面净利。');
  if(!p.vendor&&(tc?p.econStress<0:p.stress<0))notes.push('降价 '+cfg.shock+'% '+(tc?'扣时后':'')+'将亏损 '+exact(-(tc?p.econStress:p.stress))+'。');
  const subBlock=p.subcrafts?.length?`<details><summary>展开自制步骤（${p.subcrafts.length}）与原始采购（${p.rawMats.length}）</summary>
    ${p.subcrafts.map(s=>line(`<span class="inline-item">${miniPic(s.id,{spell:s.spell})}<span>制作 ${esc(s.name)} × ${count(s.qty)}</span></span>`,esc(s.prof)+' '+s.runs+' 次 '+craftPerRun(s)+' · '+exact(s.cost))).join('')}
    <div style="border-top:1px solid var(--edge);margin-top:8px;padding-top:4px">
    ${p.rawMats.map(m=>line(`<span class="inline-item">${miniPic(m.id)}<div>${esc(m.name)} × ${count(m.need)}<br><small>${esc(matText(m))}</small></div></span>`,exact(m.cost))).join('')}
    </div></details>`:'';
  const feeLabel=cfg.relists>0?`手续费、损耗及 ${cfg.relists} 次流拍保管费`:'手续费及预留损耗';
  const hasAh=!craft||(p.rawMats?.length?p.rawMats:p.mats||[]).some(m=>m.ah>0);
  const tBreak=timeParts(p.timeDetail,p.vendor);
  return `<section class="part">
    <div class="sectiontitle"><h3>执行清单</h3><small>${craft?(p.convert?'精华拆合 · '+esc(p.convert)+' · '+p.runs+' 次':esc(p.prof)+' '+p.skill+' · 制作 '+p.runs+' 次'):'买入 '+count(p.qty)+' 件'}</small></div>
    ${craft?p.mats.map(m=>line(`<span class="inline-item">${miniPic(m.id,m.spell!=null?{spell:m.spell}:{})}<div><button class="plain" data-item="${m.id}" ${items[m.id]&&!items[m.id].offAh?'':'disabled'}>${esc(m.name)} × ${m.need}</button><br><small>${esc(matText(m))}</small></div></span>`,exact(m.cost))).join(''):line('采购均价',cash(p.cost/p.qty))+'<div id="buyLimit"></div>'}
    ${subBlock}
    ${line('总投入',exact(p.cost))}
    ${line((p.vendor?'卖店':'建议挂价')+' × '+count(p.qty),exact(p.target)+' / 件')}
    ${p.craftCap?line('制作成本上限封顶',exact(p.craftCap)+' / 件'):''}
    ${line('保本单价',exact(p.be))}
    ${tc&&p.econBe!=null?line('扣时保本单价',exact(p.econBe)):''}
    ${p.vendor?line('约占背包 / 每格净利',count(p.slots)+' 格 · '+exact(p.perSlot)):line(feeLabel,exact(p.fees))}
    ${!p.vendor&&p.deposit1>0?line('单次估算保管费（'+cfg.deposit+'%）',exact(p.deposit1)+(p.depositWarn?' · 偏高':'')):''}
    ${!p.vendor&&p.floor!=null?line('卖店兜底盈亏 · '+p.floorSource,`<span class="${color(p.floor)}">${exact(p.floor)}</span>`):''}
    ${!p.vendor&&p.altVendor>0?line('直接卖店备选净利',exact(p.altVendor)):''}
    ${p.cd>0&&p.cdDaily?line('折合每 24 小时净利',exact(p.cdDaily)):''}
    ${p.grade?line('日均销量参考 · '+p.grade+'级',count(p.dailySold)+' 件/日'+(p.days!=null?'（本单占 '+count(p.days*100)+'%）':'')):''}
    ${craftPerRun(p)?line('单次制作耗时',craftPerRun(p)+' × '+p.runs+' 次 = '+craftDuration(p.castSec*p.runs)):''}
    ${line('预计实操耗时'+(tBreak?'<br><small>'+esc(tBreak)+'</small>':''),dur(p.timeSec))}
    ${line(p.cd>0?'冷却折合时薪（按 '+cdText(p)+' 周期）':'折合时薪',gphCash(p.gph))}
    ${p.cd>0&&p.activeGph!=null?line('单次实操效率<br><small>仅按操作耗时折算，受冷却限制不可连做</small>',gphCash(p.activeGph)):''}
    ${tc?line('账面净利',`<span class="${color(p.profit)}">${exact(p.profit)}</span>`)+
      line('时间成本（'+cfg.hourlyGold+' 金/时）','−'+exact(p.timeCost))+
      line('扣时净利',`<b class="${color(p.econProfit)}" style="color:var(--${p.econProfit>=0?'green':'red'})">${exact(p.econProfit)}</b>`):
      line('估算净利',`<b class="${color(p.profit)}" style="color:var(--${p.profit>=0?'green':'red'})">${exact(p.profit)}</b>`)}
    ${note(notes.join(' '))}
    <button class="trial" data-action="trial">${icon('settings')}试算实际售价与售出比例</button>
    ${hasAh?`<button class="trial" data-action="copyAuc">${icon('copy')}复制 Auctionator 导入清单</button>`:''}
    <div class="actions"><button data-action="copy">${icon('copy')}复制清单</button><button class="gold" data-action="record">${icon('plus')}记一笔</button></div>
  </section>`;
}
async function showDetail(){
  const p=sel,id=++seq;detail=null;
  if(!p){$('detail').innerHTML=empty('选择物品查看价格和挂单深度');return}
  const r=items[p.id],plan=!!p.kind,tc=hasTimeCost();
  const title=plan?badge(p.convert?'精华拆合':p.prof&&p.vendor?'制作卖店':kinds[p.kind],p.convert?'#9ee493':accents[p.kind])+
    badge(p.risk==='核价'?'需核价':p.risk==='回收'?'缓存价':p.risk+'风险',p.risk==='高'?'#ef9c8e':'#c0cada')+
    (p.learn?badge(p.learn.ease||p.learn.label,easeColor(p.learn.ease)):'')+
    (p.learn?.specReq?badge('专精:'+p.learn.specReq,'#c9a6ff'):'')+
    (tc&&p.profit>0&&p.econProfit<=0?badge('低于时薪','#ef9c8e'):'')+
    (p.isGear?badge('装备','#c9a6ff'):'')+(p.grade?badge(p.grade+' 级','#6ad4e8'):'')+
    (p.spike?badge('暴涨 ×'+count(p.spike),'#ef9c8e'):'')+(p.extremeSpread?badge('价差异常','#ef9c8e'):'')+
    (p.lowLots?badge('挂单偏少','#edbb70'):'')+(p.thinBook?badge('单档','#edbb70'):'')+
    (p.subcrafts?.length?badge('自制材料','#f3be70'):''):badge(r.category,'#8eb5ff');
  const mainP=plan?(tc?p.econProfit:p.profit):0;
  const effWage=plan?(p.cd>0&&p.activeGph!=null?p.activeGph:p.gph):null;
  const gphCls=plan?(p.gph==null?'muted':(tc&&effWage!=null&&effWage<cfg.hourlyGold*10000?'down':color(p.gph))):'';
  const web=isWebScan(snap);
  $('detail').innerHTML=`<div class="split"><div class="item">${pic(r,plan?{spell:p.spell,plan:keyOf(p)}:{})}<div><h2>${esc(r.name)}</h2><div class="tags">${title}<small>#${r.id}</small></div></div></div>${star(r.id)}</div>
    <div class="summary">
     ${plan?`<div><small>${tc?'扣时净利':'估算净利'}</small><strong class="${color(mainP)}">${cash(mainP,true)}</strong>${tc?`<small>账面 ${exact(p.profit)}</small>`:''}</div><div><small>${p.cd>0?'冷却折合时薪':'折合时薪'}</small><strong class="${gphCls}">${gphCash(p.gph)}</strong><small>${p.cd>0?'冷却 '+cdText(p)+' · 实操 '+dur(p.timeSec):'约 '+dur(p.timeSec)}</small></div><div><small>投入回报率</small><strong>${pc(p.roi)}</strong></div>`:
     `<div><small>最低单价</small><strong>${cash(r.low||null)}</strong></div><div><small>卖店单价 · ${r.sellSource}</small><strong>${r.noVendorValue?'不可卖店':cash(r.sell||null)}</strong></div>`}
    </div>
    <div class="metagrid"><div><small>最低价</small><b>${cash(r.low||null)}</b></div>${web?`<div><small>挂单数</small><b>${count(r.lots)}</b></div>`:`<div><small>加权中位价</small><b>${cash(r.median||null)}</b></div>`}<div><small>在售件数</small><b>${count(r.units)}</b></div></div>
    <section class="part"><div class="sectiontitle"><h3>${chart==='levels'?'累计挂单深度':'最低价走势'}</h3><div class="chart-tabs">${['levels','history'].map((k,i)=>`<button data-chart="${k}" class="${chart===k?'active':''}">${i?'历史':'深度'}</button>`).join('')}<button data-trend="${r.id}" class="open-trend">走势 ${icon('go')}</button><button data-db-jump="${r.id}" class="open-trend">数据库 ${icon('go')}</button></div></div>
    <div class="plot" id="plot"></div><div id="levels"></div></section>${plan?`<div id="recipeSource">${p.kind==='craft'&&p.learn?renderRecipeSource(p.learn,p):''}</div>`+planDetails(p,r):`<section class="part"><h3>市场数据</h3>${line('一口价挂单数',count(r.lots))}${web?line('网络来源',esc(snap.source)):line('25% / 75% 分位价',cash(r.q1)+' / '+cash(r.q3))}${line('最近一次最低价',cash(r.prior))}${web?(r.randomSuffix?note('此 ID 包含多个名称或词缀，网络总览未区分具体变体。'):''):(line('有效报价种类',Math.max(1,r.variants))+(r.variants>1?note('此 ID 包含多个名称或词缀，请按下方具体变体核价。'):''))}
    <div class="actions"><button data-action="opps">查看相关方案</button><button data-action="record" class="gold">${icon('plus')}记一笔</button></div></section>`}
    <div id="variants"></div>`;
  try{
    const iq={...args(),id:r.id};
    if(plan&&p.kind==='craft'&&p.spell!=null){
      iq.spell=p.spell;
      if(p.subcrafts?.length)iq.subSpells=p.subcrafts.map(s=>s.spell).join(',');
    }
    const info=await api('item',iq);
    if(id!==seq||sel!==p)return;
    if(web&&r.lots!==1)info.levels=[];
    detail=info;drawPlot();
    if($('recipeSource')&&info.recipeSource)$('recipeSource').innerHTML=renderRecipeSource(info.recipeSource,p);
    if($('buyLimit'))$('buyLimit').innerHTML=line('最高买入档位',exact(buyLimit(p)))+(p.nextPrice?line('清完低价后的下一档',exact(p.nextPrice)):'');
    const showLevels=()=>`<details><summary>${web?'公开':'全部'} ${info.levels.length} 档报价 · ${web?'总计 ':''}${count(r.lots)} 条挂单</summary>${info.levels.map(([u,n,l])=>line(exact(u),count(n)+' 件 · '+l+' 单')).join('')}</details>`;
    $('levels').innerHTML=info.levels.length?showLevels():'<small>多笔挂单按最低价一件估算可购量，批量购买请核价。</small>';
    if(!info.levels.length&&snap.source==='千岛'&&state.ahSync&&!r.offAh){
      const btn=document.createElement('button');
      btn.textContent='查看千岛低价档位';
      $('levels').append(btn);
      btn.onclick=async()=>{
        btn.disabled=true;
        try{
          const resp=await api('item',{...args(),id:r.id,depth:1});
          if(sel!==p||id!==seq)return;
          if(!resp.levels.length){btn.textContent=resp.message;return}
          info.levels=resp.levels;
          $('levels').innerHTML=showLevels();
          drawPlot();
        }catch{btn.disabled=false;toast('暂时无法读取档位')}
      };
    }
    if(info.variants.length>1)$('variants').innerHTML=`<details><summary>按名称查看变体</summary>${info.variants.map(([v,n,u])=>line(esc(v)+' × '+n,cash(u))).join('')}</details>`;
  }catch(e){if(id===seq)$('plot').textContent=e.message}
}
function updateAge(){
  const age=Math.max(0,Math.floor(Date.now()/60000-snap.observedAt/60));
  const freshness=age<1?'刚刚扫描':age<60?age+' 分钟前扫描':age<1440?Math.floor(age/60)+' 小时前扫描':Math.floor(age/1440)+' 天前扫描';
  $('meta').innerHTML=`<span>挂单 <b>${count(+snap.rows)}</b></span><i class="sep"></i><span>物品 <b>${count(+snap.itemCount)}</b> 种</span><i class="sep"></i><span class="${age>=30?'amber':''}">${freshness}${age>=30?' · 需复核':''}</span>`;
}
function shoppingList(){
  const p=sel,r=items[p.id],tc=hasTimeCost();
  const lines=[marketName(snap)+' '+fmt(snap.observedAt)+' '+r.name+' #'+r.id];
  if(p.vendor)lines.push('游戏内核价 /fah price '+r.id);
  if(p.prof){
    if(craftPerRun(p))lines.push('制作读条 '+craftPerRun(p)+' × '+p.runs+' 次 = '+craftDuration(p.castSec*p.runs));
    lines.push(p.convert?'精华拆合 · '+p.convert+'，'+p.runs+' 次':p.prof+' '+p.skill+'，制作 '+p.runs+' 次'+(p.cd?'，冷却 '+cdText(p):''));
    const rs=detail?.recipeSource||p.learn;
    if(rs){
      const sp=[rs.itemName||'',rs.label,rs.ease];
      if(rs.vendorPrice!=null)sp.push('店价 '+exact(rs.vendorPrice)+(rs.vendorLimited?'(限量'+rs.vendorStock+'本)':'(不限量)'));
      else if(rs.exchange)sp.push('兑换 '+rs.exchange);
      if(rs.ahPrice!=null)sp.push('AH最低 '+exact(rs.ahPrice)+'('+rs.ahUnits+'件)');
      lines.push('【配方获取】'+sp.filter(Boolean).join(' · '));
      if(rs.vendors?.length){
        const v=rs.vendors[0];
        lines.push('  └ 商人：'+v.name+([v.zone,v.coord].filter(Boolean).length?'（'+[v.zone,v.coord].filter(Boolean).join(' ')+'）':''));
      }else if(rs.trainers?.length){
        const t=rs.trainers[0];
        lines.push('  └ 训练师：'+t.name+([t.zone,t.coord].filter(Boolean).length?'（'+[t.zone,t.coord].filter(Boolean).join(' ')+'）':''));
      }
    }
    if(p.subcrafts?.length){
      lines.push('【中间自制】',...p.subcrafts.map(s=>s.name+' × '+s.qty+'（'+s.prof+' '+s.runs+' 次 '+craftPerRun(s)+'） '+exact(s.cost)));
      lines.push('【原始采购】',...p.rawMats.map(m=>m.name+' × '+m.need+'（'+matText(m)+'） '+exact(m.cost)));
    }else lines.push(...p.mats.map(m=>m.name+' × '+m.need+'（'+matText(m)+'） '+exact(m.cost)));
  }else lines.push('买入 '+p.qty+' 件，单价上限 '+exact(buyLimit(p)));
  lines.push('总投入 '+exact(p.cost)+'，'+(p.vendor?'NPC 回收':'上架')+' '+p.qty+' 件，单价 '+exact(p.target),
    '保本单价 '+exact(p.be)+'，账面净利 '+exact(p.profit)+'，预计耗时 '+dur(p.timeSec)+(p.gph!=null?'（'+(p.cd>0?'冷却折合 ':'折合 ')+exact(p.gph)+'/时）':''));
  if(tc)lines.push('时间成本（'+cfg.hourlyGold+' 金/时）'+exact(p.timeCost)+'，扣时净利 '+exact(p.econProfit)+'，扣时保本 '+exact(p.econBe));
  lines.push('成交前复核库存和报价。');
  return lines.join('\n');
}
function buyLimit(p){
  if(p.maxUnit>0)return p.maxUnit;
  let n=0;
  for(const [u,q] of detail?.levels||[]){if((n+=q)>=p.qty)return u}
  return p.cost/p.qty;
}
function dialog(title,content){
  $('popup').innerHTML=`<div class="split"><h2>${title}</h2><button class="iconbutton" data-action="close" aria-label="关闭">${icon('close')}</button></div>${content}`;
  if(!$('modal').open)$('modal').showModal();
}
const field=(k,label,v,min,max,step=1)=>`<label>${label}<input type="number" required name="${k}" value="${esc(v)}" min="${min}" max="${max}" step="${step}"></label>`;
function params(){
  if(!state)return;
  dialog('策略参数',`<p>默认按综合评分排序：已验证且降价抗跌优先，兼顾资金效率与活跃度。调整后对当前快照重新计算。</p>
    <form id="paramform"><div class="formgrid">
    ${field('budget','单笔/组合预算（金）',cfg.budget,.01,1000000,.01)}
    ${field('fee','拍卖手续费（%）',cfg.fee,0,30,.1)}
    ${field('shock','压测降价（%）',cfg.shock,0,90,.1)}
    ${field('reserve','每件预留损耗（铜）',cfg.reserve,0,100000)}
    ${field('batches','最多制作次数',cfg.batches,1,500)}
    ${field('share','制作占在售上限（%）',cfg.share,1,25,.1)}
    <div class="formsec">转卖风控、保管费与制作展开</div>
    ${field('flipShare','转卖占在售上限（%）',cfg.flipShare,.2,25,.1)}
    ${field('minFlipRoi','转卖最低收益率（%）',cfg.minFlipRoi,0,500,.5)}
    ${field('deposit','单次保管费率（%）',cfg.deposit,0,100,1)}
    ${field('relists','预计流拍次数',cfg.relists,0,10,1)}
    <label>中间材料自制<select name="subcraft">${opt('same','仅同专业自制',cfg.subcraft==='same')}${opt('any','允许跨专业自制',cfg.subcraft==='any')}${opt('none','关闭（只买成品）',cfg.subcraft==='none')}</select></label>
    <label>单变体装备制作<select name="craftGear">${opt('1','开启（单变体装备）',Number(cfg.craftGear)===1)}${opt('0','关闭（仅消耗品/商品）',Number(cfg.craftGear)===0)}</select></label>
    <div class="formsec">时间成本与实操耗时</div>
    ${field('hourlyGold','时间成本（金/小时）',cfg.hourlyGold,0,10000,1)}
    ${field('opBaseSec','单笔基础耗时（秒）',cfg.opBaseSec,0,600,1)}
    ${field('buySec','买料/收信（秒/种）',cfg.buySec,0,120,.5)}
    ${field('postSec','上架/卖店（秒/格）',cfg.postSec,0,120,.5)}
    </div><p>时间成本设为 0 金/小时时仅展示耗时与折合时薪，不从净利扣减；大于 0 时，按全流程（基础开销 + 买料收信 + 制作/子制作读条 + 上架/卖店）折算时间成本扣减进经济净利，并直接参与批次截断、自制决策、排序与推荐组合。卖店不扣拍卖费与保管费，转卖受无冷却制作成本封顶及下一档挂单量约束。</p>
    <div class="actions"><button type="button" data-action="defaults">恢复默认</button><button class="gold">重新计算</button></div></form>`);
  $('paramform').onsubmit=async ev=>{
    ev.preventDefault();
    const values=Object.fromEntries(new FormData(ev.target));
    cfg=Object.fromEntries(Object.entries(values).map(([k,v])=>[k,k==='subcraft'?v:+v]));
    save('cfg',cfg);$('modal').close();
    if(snap){await analyze();toast('已按新参数计算')}
  };
}
function sourceInfo(){
  if(!state)return;
  dialog('数据与计算口径',`<p>金脉使用 zimengle/wowdb 的解析工具，从本机无限服客户端的 CASC 数据中提取物品和法术表。拍卖行支持双轨数据：游戏内 ForeverAH 完整扫描（含全部挂单档位、分位价和随机词缀）与千岛/无限图鉴网络行情（免扫码参考，独立保存）。</p>
    ${line('无限服客户端',esc(state.clientVersion||'未检测到'))}
    ${line('静态库版本',esc(state.origin.version||'外部数据库'))}
    <div class="actions"><button id="manualSyncDb" ${dbBusy?'disabled':''}>${icon('sync')} ${dbChanged?'刷新页面':'同步静态库'}</button><small>从本机客户端重新提取，保留行情和设置。</small></div>
    ${line('wowdb 物品 / 制作记录',count(state.items)+' / '+count(state.spells))}
    ${line('已核对配方',count(state.recipes))}
    ${line('已入库快照',count(state.scans.length))}
    ${state.watchlistMeta?.updatedAt?line('活跃度参考（静态）',esc(state.watchlistMeta.updatedAt)+' · 近 '+state.watchlistMeta.windowDays+' 天'):''}
    ${snap&&data?line('当前快照',esc(marketName(snap))+' · '+fmt(snap.observedAt,true))+line('匹配 wowdb / 仍缺名称',count(data.matched)+' / '+count(data.unknown))+line(isWebScan(snap)?'网络挂单 / 已读取':'服务器返回 / 实际读取',count(+snap.expected)+' / '+count(+snap.rows)):''}
    <section class="part"><h3>跨设备同步与备份</h3>
    ${line('同步状态',prefsSynced?`已连本机 SQLite（版本 r${count(state.prefsRev||0)}）`:'暂未同步（仅浏览器缓存）')}
    <p>策略参数、关注清单、交易记录与冲点进度自动保存在本机 SQLite，通过 Tailscale 换设备访问时会自动同步。</p>
    <input hidden id="pickPrefs" type="file" accept=".json">
    <div class="actions"><button id="exportPrefs">${icon('download')}导出设置备份</button><button id="importPrefs">${icon('plus')}导入设置备份</button></div></section>
    <section class="part"><h3>本机文件位置</h3>
    ${[['静态库 · 物品与法术','db'],['客户端原始数据 · wowf','game'],['配方及商人交叉核对','prof'],['拍卖快照 · 包含 .bak 备份','wtf'],['历史数据库','history'],['原始快照压缩包','archives']].map(([label,k])=>`<p>${label}<code class="location">${esc(state.paths[k])}</code></p>`).join('')}</section>
    <section class="part"><h3>报价规则</h3>
    <p>制作按最低产量，支持展开更便宜的无冷却中间材料自制（同一批内共享拍卖深度不重复计数，并校验直接卖半成品的机会成本）。共享冷却组会自动标出最优配方。可按需开启单变体装备估值。</p>
    <p>转卖需买完整个低价区且下一档有足够支撑量，目标单价受下一档减 1 铜、加权 25% 分位价、无冷却制作成本上限及近 12 次历史最低价中位数（≥3 份样本）封顶，并过滤低于最低收益率与劣于卖店的方案。</p>
    <p>卖店套利会排除游戏标记为不可卖店的物品。其余物品优先使用游戏缓存价，只有数据库报价的方案标为待核价。实际回收价以商人窗口为准。「推荐组合」在同一笔预算内扣减共用材料、冷却与重复搜货耗时，生成合并采购清单。</p>
    <p>时间成本按实操全流程估算（单笔基础耗时 + 按采购种类与估测挂单数买料/收信 + 按专业与品类的制作/子制作读条 + 按背包格数上架/流拍重挂或卖店及超格往返）。带冷却时间的配方按 max(实操耗时, 冷却周期) 计算折合时薪，时间成本仍按单次实操耗时扣减。设为 0 金/小时时仅展示耗时与折合时薪；大于 0 时直接扣减为扣时净利并参与批次截断、自制取舍、排序与组合分配。</p>
    <p>本机 ForeverAH 快照包含完整挂单阶梯与分位价，适合完整制作、冲点与清档转卖分析；在游戏内打开拍卖行输入 /fah 并 /reload 即可自动入库。网络总览仅提供最低价和总量，多笔挂单按最低价一件估算可购量，缺少完整档位时不生成清档转卖方案。</p>
    <p>本机与网络快照分市场独立保存，可在顶部下拉框自由切换；游戏内 GoldveinTips 提示会自动选用同区服较新的一份。</p></section>`);
  $('manualSyncDb').onclick=syncDatabase;
  $('exportPrefs').onclick=async()=>{
    try{
      const res=await api('prefs');
      const blob=new Blob([JSON.stringify({version:1,exportedAt:new Date().toISOString(),items:res.items||{}},null,2)],{type:'application/json'});
      const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='goldvein-prefs.json';a.click();
      setTimeout(()=>URL.revokeObjectURL(a.href),5000);
      toast('已导出设置备份');
    }catch{toast('导出设置备份失败')}
  };
  $('importPrefs').onclick=()=>$('pickPrefs').click();
  $('pickPrefs').onchange=async e=>{
    const file=e.target.files?.[0];e.target.value='';
    if(!file)return;
    try{
      const parsed=JSON.parse(await file.text());
      const src=parsed&&typeof parsed==='object'&&!Array.isArray(parsed)?(parsed.items&&typeof parsed.items==='object'&&!Array.isArray(parsed.items)&&'version' in parsed?parsed.items:parsed):null;
      if(!src)throw Error();
      if(!confirm('确认用该备份覆盖当前所有策略参数、关注清单、交易记录与冲点进度？'))return;
      pendingPrefs.clear();
      await postPrefs(src,'replace');
      await pullPrefs(false,true);
      $('modal').close();
      toast('已恢复设置备份');
    }catch{toast('备份文件格式无效或导入失败')}
  };
}

function netProfit(p,unit,sold){
  const dep=p.vendor?0:(p.deposit1||0)*(cfg.relists||0);
  const revenue=p.vendor?unit*sold:Math.floor(unit*sold*(1-cfg.fee/100)+1e-7)-cfg.reserve*p.qty-dep;
  return revenue-p.cost;
}
function trial(){
  const p=sel,r=items[p.id],tc=hasTimeCost();
  dialog('盈利试算 · '+esc(r.name),`<p>买入或制作 ${p.qty} 件，总投入 ${exact(p.cost)}，预计耗时 ${dur(p.timeSec)}${tc?'（时间成本 '+exact(p.timeCost)+'）':''}。未卖出的存货按本轮未回款处理。</p>
  <div class="formgrid">
    ${field('target','每件售价（铜）',p.target,0,1e12)}
    ${field('sold','实际售出件数',p.qty,0,p.qty)}
  </div><div id="trialOut"></div>
  <div class="actions"><button data-action="close">关闭</button></div>`);
  const unit=$('popup').querySelector('[name=target]'),sold=$('popup').querySelector('[name=sold]');
  function calc(){
    if(!unit.checkValidity()||!sold.checkValidity()){$('trialOut').textContent='请在数量和价格范围内输入整数。';return}
    const u=+unit.value,n=+sold.value,net=netProfit(p,u,n);
    const rate=p.vendor?1:(1-cfg.fee/100);
    const dep=p.vendor?0:(p.deposit1||0)*(cfg.relists||0);
    const fixedCost=p.cost+(p.vendor?0:cfg.reserve*p.qty+dep);
    const breakCount=u>0?Math.ceil(fixedCost/(u*rate)-1e-9):Infinity;
    const tCost=p.timeCost||0,econ=net-tCost;
    const econBreak=u>0?Math.ceil((fixedCost+tCost)/(u*rate)-1e-9):Infinity;
    const gphSec=p.cd>0?Math.max(p.timeSec||0,p.cd):(p.timeSec||0);
    const gph=gphSec>0?Math.round(net*3600/gphSec):null;
    $('trialOut').innerHTML=line('单件售价',exact(u))+line('售出比例',count(n/p.qty*100)+'%')+
      line('回本至少需卖出',breakCount>p.qty?'当前售价无法回本':breakCount+' 件')+
      (tc?line('扣时回本至少需卖出',econBreak>p.qty?'当前售价无法覆盖时间成本':econBreak+' 件'):'')+
      line('扣费后回款',exact(net+p.cost))+line('本轮净现金流',`<b style="color:${net>0?'var(--green)':'var(--red)'}">${exact(net)}</b>`)+
      (tc?line('时间成本（'+cfg.hourlyGold+' 金/时）','−'+exact(tCost))+
        line('扣时经济净利',`<b style="color:${econ>0?'var(--green)':'var(--red)'}">${exact(econ)}</b>`):'')+
      line(p.cd>0?'冷却折合时薪':'折合时薪',gphCash(gph,true))+
      line('相对投入',pc(net*100/p.cost));
  }
  unit.oninput=sold.oninput=calc;calc();
}
let reviewToken=0;
async function renderReview(){
  const token=++reviewToken;
  const all=state.scans.filter(m=>m.key===snap.key);
  const earlier=all.find(m=>+m.observedAt<+snap.observedAt);
  const current=snap;
  const base=earlier||snap;
  const div=$('review');
  div.innerHTML=empty('正在计算历史快照…');
  try{
    const start=earlier?await api('analysis',{...cfg,key:snap.key,ts:base.observedAt}):data;
    if(token!==reviewToken||page!=='review'||current!==snap)return;
    const tc=hasTimeCost();
    const byID=Object.fromEntries(start.items.map(r=>[r.id,r]));
    const signals=start.plans.filter(p=>(tc?p.econProfit:p.profit)>0&&!p.vendor);
    const sample=signals.map(p=>{
      const r=items[p.id];
      if(earlier&&(!r||!r.low))return null;
      const unit=earlier?Math.min(p.target,Math.max(0,Math.ceil(r.low-1e-9)-1)):Math.floor(p.target*(100-cfg.shock)/100);
      const res=netProfit(p,unit,p.qty);
      return {...p,unit,result:res,econResult:res-(p.timeCost||0)};
    }).filter(Boolean);
    const estOf=x=>tc?(x.econProfit??x.profit):x.profit;
    const realOf=x=>tc?(x.econResult??x.result):x.result;
    const stressOf=x=>tc?(x.econStress??x.stress):x.stress;
    const wins=sample.filter(p=>realOf(p)>0).length;
    const sumCost=sample.reduce((s,p)=>s+p.cost,0),sumEst=sample.reduce((s,p)=>s+estOf(p),0),sumReal=sample.reduce((s,p)=>s+realOf(p),0);
    const sumCashReal=sample.reduce((s,p)=>s+p.result,0),sumTime=sample.reduce((s,p)=>s+(p.timeSec||0),0);
    const grpLine=(label,group)=>{
      const win=group.filter(p=>realOf(p)>0).length;
      const gEst=group.reduce((s,p)=>s+estOf(p),0),gReal=group.reduce((s,p)=>s+realOf(p),0);
      return line(label+' · '+group.length+' 项',group.length?`${win} 项${tc?'扣时盈利':'正价差'}（${count(win*100/group.length)}%） · 估 ${exact(gEst)} / 复核 <span class="${color(gReal)}">${exact(gReal)}</span>`:'0 项');
    };
    const healthy=sample.filter(p=>stressOf(p)>0&&!p.spike&&!p.extremeSpread&&!p.sellIntermediate&&p.cdBest!==false);
    const portActs=(start.portfolio?.actions||[]).map(a=>{
      const tCost=a.timeCost||0;
      if(a.vendor)return {profit:a.profit,econProfit:a.econProfit??a.profit,result:a.profit,econResult:a.profit-tCost};
      const r=items[a.id];
      if(earlier&&(!r||!r.low))return null;
      const unit=earlier?Math.min(a.target,Math.max(0,Math.ceil(r.low-1e-9)-1)):Math.floor(a.target*(100-cfg.shock)/100);
      const rawDep=(r?.sell||0)*a.qty*(cfg.deposit||0)/100;
      const dep=rawDep>0?Math.ceil(rawDep-1e-9)*(cfg.relists||0):0;
      const rev=Math.floor(unit*a.qty*(1-cfg.fee/100)+1e-7)-cfg.reserve*a.qty-dep;
      const res=rev-a.cost;
      return {profit:a.profit,econProfit:a.econProfit??a.profit,result:res,econResult:res-tCost};
    }).filter(Boolean);
    const portLine=portActs.length?grpLine(`推荐组合（无冲突 · ${cfg.budget} 金预算）`,portActs):'';
    const groups=portLine+grpLine('健康信号（压测 > 0 且无异常）',healthy)+Object.keys(kinds).filter(k=>k!=='vendor').map(k=>{
      const group=sample.filter(p=>p.kind===k),st=group.filter(p=>stressOf(p)>0);
      return grpLine(kinds[k],group)+grpLine('　└ 其中压测 > 0',st);
    }).join('');
    const revGph=sumTime>0?Math.round(sumCashReal*3600/sumTime):null;
    div.innerHTML=`<div class="box review">
      <div class="sectiontitle"><h2>${earlier?'跨快照报价复盘':'单快照降价压测'}</h2><button class="plain" data-action="params">${icon('settings')}策略参数</button></div>
      <p class="muted">${esc(marketName(snap))} · ${fmt(base.observedAt,true)}${earlier?' → '+fmt(snap.observedAt,true):' · 同市场共 '+all.length+' 份快照'}${tc?' · 时间成本 '+cfg.hourlyGold+' 金/时':''}</p>
      ${note(earlier?'用上次快照独立选出方案，按本次最低价减 1 铜与原目标价中的较低价重估。只检验挂牌价差，不代表实际成交；且各方案可能共用材料，汇总金额仅作横向对比。':'所选时间之前没有同市场快照。当前仅模拟售价下降 '+cfg.shock+'%，下一次同步新扫描后可比较两次真实报价。')}
      <div class="summary">
      <div><small>${tc?'扣时胜率':'正价差占比'}</small><strong>${sample.length?count(wins*100/sample.length)+'%':'—'}</strong><small>${wins} / ${sample.length}（缺报价 ${signals.length-sample.length}）</small></div>
      <div><small>汇总投入</small><strong>${cash(sumCost)}</strong><small>共 ${signals.length} 项信号 · 约 ${dur(sumTime)}</small></div>
      <div><small>${tc?'原扣时净利':'原估算净利'}</small><strong>${cash(sumEst,true)}</strong></div>
      <div><small>${tc?'复核扣时净利':'复核净利'}</small><strong class="${color(sumReal)}">${cash(sumReal,true)}</strong><small>${revGph!=null?'复核折合 '+exact(revGph)+'/时':''}</small></div></div>
      ${groups}
      <p class="muted">仅统计需在拍卖行售出的方案，按原采购成本与数量、当前费率${tc?'与时间成本':''}计算。报价缺失的方案单列，未计入占比。下表列出原排名前 30 项可评估方案。</p>
      <div class="tablewrap"><table><thead><tr>${['物品','数量','耗时','原目标单价','复核单价',tc?'原扣时净利':'原估算净利',tc?'复核扣时净利':'复核净利'].map(v=>'<th>'+v+'</th>').join('')}</tr></thead>
      <tbody>${sample.slice(0,30).map(p=>`<tr><td>${info(byID[p.id],p.prof||kinds[p.kind],{spell:p.spell})}</td><td>${p.qty}</td><td>${dur(p.timeSec)}</td><td>${cash(p.target)}</td><td>${cash(p.unit)}</td><td>${cash(estOf(p))}</td><td class="${color(realOf(p))}">${cash(realOf(p),true)}</td></tr>`).join('')}</tbody></table></div>
    </div>`;
  }catch{div.innerHTML=empty('复盘计算失败，请重新同步。')}
}
function tradeForm(p){
  const r=p?items[p.id]:null;
  dialog('记录已完成的交易',`<p>填写实际游戏币金额。到账总额请扣除上架损失和手续费，记录保存在本机 SQLite，跨设备访问自动同步。</p>
    <form id="tradeform"><div class="formgrid">
    <label class="wide">物品名称<input required maxlength="70" name="name" value="${esc(r?.name||'')}"></label>
    <label>方式<select name="kind">${Object.keys(kinds).map(k=>opt(k,kinds[k],p?.kind===k)).join('')}</select></label>
    ${field('qty','件数',p?.qty||1,1,10000000)}
    ${field('cost','实际总成本（金）',p?.cost?gold(p.cost):'',0,10000000,.0001)}
    ${field('income','实际到账（金）','',0,10000000,.0001)}
    </div><div class="actions"><button class="gold">保存记录</button></div></form>`);
  $('tradeform').onsubmit=ev=>{
    ev.preventDefault();
    const f=Object.fromEntries(new FormData(ev.target));
    if(!f.name.trim())return;
    trades.unshift({...f,market:snap.key,id:Date.now(),qty:+f.qty,cost:Math.round(+f.cost*10000),income:Math.round(+f.income*10000)});
    save('trades',trades);$('modal').close();toast('交易已记入账本');if(page==='book')renderTrades();
  };
}
function renderTrades(){
  const list=trades.filter(t=>t.market===snap.key);
  const cost=list.reduce((s,t)=>s+t.cost,0),income=list.reduce((s,t)=>s+t.income,0);
  $('ledger').innerHTML=`<div class="box"><div class="sectiontitle"><h2>${esc(marketName(snap))} · 实际收支</h2><div>
   <button data-action="download" ${list.length?'':'disabled'}>${icon('download')}导出 CSV</button>
   <button class="gold" data-action="record">${icon('plus')}记一笔</button></div></div>
   <div class="summary"><div><small>已完成交易</small><strong>${list.length} 笔</strong></div><div><small>累计投入</small><strong>${cash(cost)}</strong></div>
   <div><small>实际到账</small><strong>${cash(income)}</strong></div><div><small>实际净利</small><strong class="${color(income-cost)}">${cash(income-cost,true)}</strong></div></div>
   ${list.length?`<div class="tablewrap"><table><thead><tr>${['物品','时间','方式','件数','成本','到账','净利',''].map(k=>'<th>'+k+'</th>').join('')}</tr></thead>
   <tbody>${list.map(t=>`<tr><td>${esc(t.name)}</td><td>${fmt(t.id/1000)}</td><td>${esc(kinds[t.kind])}</td><td>${t.qty}</td><td>${cash(t.cost)}</td><td>${cash(t.income)}</td><td class="${color(t.income-t.cost)}">${cash(t.income-t.cost,true)}</td><td><button class="plain" data-del="${t.id}">删除</button></td></tr>`).join('')}</tbody></table></div>`:
    empty('还没有已完成的交易<br>在方案详情中点击「记一笔」，记录实际成交后的净利。')}
   </div>`;
}
function download(){
  const records=trades.filter(t=>t.market===snap.key).map(t=>[new Date(t.id).toLocaleString(),t.name,kinds[t.kind],t.qty,t.cost,t.income,t.income-t.cost]);
  const csv=[['时间','物品','策略','数量','成本(铜)','到账(铜)','净利(铜)'],...records].map(row=>
    row.map(x=>'"'+(typeof x==='string'&&/^\s*[+=@-]/.test(x)?"'":'')+String(x).replaceAll('"','""')+'"').join(',')).join('\r\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv'}));a.download='金脉交易记录.csv';a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),5000);
}
function navigate(to,{push=true}={}){
  if(window.hideWowTooltip)hideWowTooltip();
  if(typeof thHideTip==='function')thHideTip();
  page=to;reset();
  if(to==='level'&&typeof lvlSlug!=='undefined'){lvlSlug='';lvlTab='guide'}
  if(to==='db'&&typeof dbTab!=='undefined'){dbTab='overview';dbView='';dbId='';dbQuery='';dbPg=1;dbSort='';dbDesc=true;dbFilters={}}
  render();
  if(push)syncHash('push');
}
function pick(k){
  if(window.hideWowTooltip)hideWowTooltip();
  reset();kind=k;comboGear=true;controls();
  if(k==='combo'){
    syncHash('push');
    if(combo&&comboKey===comboCacheKey()){++comboToken;renderCombo()}
    else loadCombo();
    return;
  }
  renderRows();
  syncHash('push');
}
function detailScroll(){if(innerWidth<=990)$('detail').scrollIntoView({behavior:'smooth',block:'start'})}
document.addEventListener('click',async e=>{
  if(!e.target.closest('#nav .nav-group'))closeNavMenus();
  const t=e.target.closest('button,[data-row]');if(!t||t.disabled)return;
  const d=t.dataset;
  if(d.navToggle){
    const group=t.closest('.nav-group');
    const wasOpen=group?.classList.contains('open');
    closeNavMenus();
    if(group&&!wasOpen){
      group.classList.remove('just-picked');
      group.classList.add('open');
      t.setAttribute('aria-expanded','true');
    }
    return;
  }
  if(d.trend){openTrend(+d.trend);return}
  if(d.dbJump){if(typeof openDbEntity==='function')openDbEntity('item',d.dbJump);return}
  if(d.page){
    const grp=t.closest('.nav-group');
    if(grp){
      grp.classList.remove('open');
      grp.classList.add('just-picked');
      grp.addEventListener('pointerleave',()=>grp.classList.remove('just-picked'),{once:true});
    }
    closeNavMenus();
    t.blur?.();
    navigate(d.page);
    return;
  }
  if(d.pick||d.kind){pick(d.pick||d.kind);return}
  if(d.row!=null){
    sel=rows[+d.row];chart='levels';document.querySelectorAll('[data-row]').forEach(el=>el.classList.toggle('selected',el===t));
    syncHash('push');
    showDetail();detailScroll();return;
  }
  if(d.star){
    const i=+d.star;
    if(fav.has(i))fav.delete(i);else fav.add(i);
    save('stars',[...fav]);
    if(page==='trend')renderTrend();
    else if(page==='db')t.classList.toggle('saved',fav.has(i));
    else{renderRows();syncHash('replace')}
    return;
  }
  if(d.chart){chart=d.chart;syncHash('replace');showDetail();return}
  if(d.pg){pg=+d.pg;renderRows();syncHash('push');return}
  if(d.item){
    if(window.hideWowTooltip)hideWowTooltip();
    page='chart';reset();$('search').value=d.item;pendingSelKey=String(+d.item);
    render();syncHash('push');window.scrollTo({top:0,behavior:'smooth'});return;
  }
  if(d.sort){desc=d.sort===sort?!desc:true;sort=d.sort;pg=1;renderRows();syncHash('replace');return}
  if(d.del&&confirm('确认删除这条记录？')){trades=trades.filter(t=>t.id!==+d.del);save('trades',trades);renderTrades();return}
  switch(d.action){
    case 'trial':trial();break;
    case 'params':params();break;
    case 'defaults':Object.entries(state.defaults).forEach(([k,v])=>$('paramform').elements[k].value=v);break;
    case 'close':$('modal').close();break;
    case 'clear':reset();render();syncHash('push');break;
    case 'download':download();break;
    case 'record':tradeForm(page==='book'?null:sel);break;
    case 'opps':{
      if(!sel)break;
      const q=String(sel.id);
      if(window.hideWowTooltip)hideWowTooltip();
      page='radar';reset();$('search').value=q;risk='含亏损配方';
      render();syncHash('push');window.scrollTo({top:0,behavior:'smooth'});break;
    }
    case 'copy':await copyText(shoppingList(),'已复制采购和出售清单','执行清单');break;
    case 'copyCombo':await copyText(comboShoppingText(),'已复制组合采购与执行清单','组合执行清单');break;
    case 'copyAuc':{
      const p=sel,r=items[p.id];
      const list=p.kind==='craft'?(p.rawMats?.length?p.rawMats:p.mats||[]).filter(m=>m.ah>0).map(m=>({name:m.name,qty:m.ah,maxUnit:m.maxUnit||(m.paid/m.ah)})):[{name:r.name,qty:p.qty,maxUnit:buyLimit(p)}];
      const out=auctionatorString('金脉-'+r.name,list);
      if(!out.count){toast('当前没有需要在拍卖行采购的物品');break}
      await copyText(out.text,`已复制 ${out.count} 项 Auctionator 导入清单（含数量与最高单价）`,'Auctionator 导入清单');
      break;
    }
    case 'copyComboAuc':{
      const c=combo||data.portfolio;
      const list=(c?.shopping||[]).filter(s=>s.ah>0).map(s=>({name:s.name,qty:s.ah,maxUnit:s.maxUnit}));
      const out=auctionatorString('金脉-推荐组合',list);
      if(!out.count){toast('当前组合没有需要在拍卖行采购的物品');break}
      await copyText(out.text,`已复制 ${out.count} 项 Auctionator 导入清单（含数量与最高单价）`,'Auctionator 导入清单');
      break;
    }
    case 'copyStarAuc':{
      const out=auctionatorString('金脉-我的关注',rows.map(r=>({name:r.name})));
      if(!out.count){toast('关注清单为空');break}
      await copyText(out.text,`已复制 ${out.count} 项 Auctionator 关注清单`,'Auctionator 导入清单');
      break;
    }
  }
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')closeNavMenus();
  if(e.target.matches('tr[data-row]')&&e.key==='Enter')e.target.click();
});
$('source').onclick=sourceInfo;
$('prefs').innerHTML=icon('settings');$('prefs').onclick=params;
$('loupe').innerHTML=icon('search');
$('sync').innerHTML=icon('sync')+' 同步行情';$('sync').onclick=syncAll;
$('snapshot').onchange=()=>{snap=state.scans[+$('snapshot').value];writeLocal('ahMarket',snap.key);analyze(true).catch(e=>toast(e.message))};
$('search').oninput=()=>{pg=1;renderRows();syncHash('replace')};
$('filters').onchange=e=>{
  if(e.target.id==='prof'){prof=e.target.value;if(page==='radar'&&kind==='combo'){syncHash('push');loadCombo();return}}
  if(e.target.id==='comboGear'){comboGear=e.target.value==='1';syncHash('push');loadCombo();return}
  if(e.target.id==='risk')risk=e.target.value;
  if(e.target.id==='cat')cat=e.target.value;
  pg=1;renderRows();syncHash('push');
};
async function boot(){
  applyHash(true);
  render();await load();
  if(!location.hash)syncHash('replace');
}
if(document.readyState==='complete')boot();
else document.addEventListener('DOMContentLoaded',boot,{once:true});
setInterval(async()=>{
  if(!state||$('modal').open||$('sync').disabled||dbBusy)return;
  if(snap)updateAge();
  try{
    const fresh=await api('state');
    if(fresh.ahSync?.running)showAhStatus(fresh.ahSync);
    if(fresh.dbRevision!==state.dbRevision){dbChanged=true;showDbStatus();return}
    if(fresh.clientVersion!==state.clientVersion){state.clientVersion=fresh.clientVersion;showDbStatus()}
    if(await syncRaidPrices(fresh.raidRevision,fresh.raidSync)){
      if(page==='db'&&(dbTab==='raid-prices'||dbView==='item'||dbView==='dungeon'))loadDbContent();
      if(page==='gear'&&ghData)renderGearBody();
    }
    if(pendingPrefs.size)await flushPrefs();
    const head=s=>s?.[0]?s[0].key+':'+s[0].observedAt:'';
    if(fresh.scans.length!==state.scans.length||head(fresh.scans)!==head(state.scans)||fresh.notes.join()!==state.notes.join()){
      toast('发现新快照，正在更新');await load();
    }else if(fresh.prefsRev!==state.prefsRev&&!pendingPrefs.size&&!prefsFlushing){
      state.prefsRev=fresh.prefsRev;await pullPrefs(false);
    }
  }catch{toast('本地服务已断开')}
},15000);
