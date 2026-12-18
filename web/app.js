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
  close:'m6 6 12 12M6 18 18 6', go:'m9 6 6 6-6 6', back:'m15 6-6 6 6 6',
  copy:'M9 8h11v13H9zM5 16H3V3h12v2', plus:'M5 12h14M12 5v14',
  down:'M12 4v16m-6-6 6 6 6-6', up:'M12 20V4m-6 6 6-6 6 6',
  sort:'M8 20V4L4 8m12-4v16l4-4',
  info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6m0-10h.01',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  level:'M12 2 2 7l10 5 10-5-10-5ZM2 17l10 5 10-5M2 12l10 5 10-5'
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
const kinds={craft:'制作出售',vendor:'卖店套利',flip:'低买转卖'};
const accents={craft:'#f3be70',vendor:'#5fdab9',flip:'#8eb5ff'};
const pages={radar:'交易机会',chart:'市场行情',trend:'价格走势',level:'专业冲点',star:'我的关注',review:'快照复盘',book:'交易记录'};
const qColors=['#9198a3','#bec6cf','#53b77c','#579df8','#aa7ae8','#e99e58'];
const pic = r=>`<span class="articon" style="--q:${qColors[r.quality]||'#526079'}"><img loading="lazy" src="/icons/${r.icon}.png" alt=""></span>`;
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
const stored = (key,def)=>{try{return JSON.parse(localStorage.getItem('gv-'+key))??def}catch{return def}};
const save = (key,v)=>localStorage.setItem('gv-'+key,JSON.stringify(v));
let state, snap, data, items={}, cfg=stored('cfg',{}), fav=new Set(stored('stars',[])), trades=stored('trades',[]);
let page='radar',kind='all',prof='',risk='',cat='',sort='',desc=true,pg=1,rows=[],sel,detail,chart='levels',request=0,seq=0;
let combo=null,comboGear=true,comboToken=0;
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
const marketName = m=>[m.ruleset,m.faction==='Horde'?'部落':m.faction==='Alliance'?'联盟':m.faction,m.realm].filter(Boolean).join(' · ');
async function load(force=false){
  $('sync').disabled=true;
  try{
    const prev=snap;
    const pinned=!force&&prev&&state.scans.find(m=>m.key===prev.key)?.observedAt!==prev.observedAt;
    state=await api(force?'sync':'state');
    cfg={...state.defaults,...cfg};
    if(!state.scans.length){
      $('board').hidden=true;$('highlights').hidden=true;$('meta').textContent='等待首次扫描';
      $('notice').hidden=false;$('notice').textContent='打开拍卖行，输入 /fah，完成后 /reload 写盘。也可在「导入管理」中批量导入已有存档。'+state.notes.join(' · ');return;
    }
    const newest=state.scans.find(m=>m.key===prev?.key)||state.scans[0];
    snap=(pinned&&state.scans.find(m=>m.key===prev.key&&m.observedAt===prev.observedAt))||newest;
    $('snapshot').innerHTML=state.scans.map((m,i)=>opt(i,marketName(m)+'   '+fmt(m.observedAt,true),m===snap)).join('');
    await analyze();
    if(force)toast(state.added?'已导入 '+state.added+' 份快照':'已核对磁盘，暂无更新的完整快照');
  }catch(e){$('notice').hidden=false;$('notice').textContent=e.message+'。请确认本地服务正在运行。'}
  finally{$('sync').disabled=false}
}
const args=()=>({key:snap.key,ts:snap.observedAt});
async function analyze(){
  const id=++request;
  const resp=await api('analysis',{...args(),...cfg});
  if(id!==request)return;
  data=resp;items=Object.fromEntries(data.items.map(r=>[r.id,r]));combo=data.portfolio||null;
  $('notice').hidden=!state.notes.length && (!state.origin.version || state.origin.version.endsWith('.'+snap.build));
  $('notice').textContent=state.notes.join(' · ')||'客户端与静态数据库版本不一致，请重新提取 wowdb 后再核对价格。';
  reset(); render();
}
function reset(){
  pg=1;sort='';desc=true;kind='all';prof=risk=cat='';sel=null;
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
  $('nav').innerHTML=Object.entries(pages).map(([k,v])=>`<button data-page="${k}" class="${page===k?'active':''}">${icon(k)}${v}</button>`).join('');
  if(!snap||!data)return;
  $('title').textContent=pages[page];
  updateAge();
  $('highlights').hidden=page!=='radar';$('board').hidden=['book','review','trend','level'].includes(page);$('ledger').hidden=page!=='book';
  $('review').hidden=page!=='review';
  $('trend').hidden=page!=='trend';
  $('leveling').hidden=page!=='level';
  if(page==='trend'){renderTrend();return}
  if(page==='level'){renderLeveling();return}
  if(page==='review'){renderReview();return}
  if(page==='book'){renderTrades();return}
  const profits=data.plans.filter(p=>p.profit>0);
  $('highlights').innerHTML=Object.keys(kinds).map(k=>{
    const ls=profits.filter(p=>p.kind===k),p=ls.find(x=>x.risk!=='核价')||ls[0];
    const unv=ls.filter(x=>x.risk==='核价').length;
    const tag=p?(p.cd?'冷却 '+cdText(p):p.risk==='核价'?'先核价':p.vendor?'已核价卖店':(p.isGear?'装备 · ':'')+p.risk+'风险'):'';
    const extra=k==='vendor'&&p&&p.risk!=='核价'&&unv?' · 另有 '+unv+' 待核价':'';
    return `<button class="pick" style="--accent:${accents[k]}" data-pick="${k}">${art(k)}
    <div class="flex">${icon(k)} ${kinds[k]} <span>${ls.length} 个机会</span></div>
    <strong>${p?cash(p.profit,true):'—'}</strong><div class="sub">${p?esc(items[p.id].name)+'<small>估算净利 · '+tag+extra+'</small>':'暂无正收益方案'}</div></button>`;
  }).join('');
  controls();renderRows();
}
const select=(id,label,choices,value)=>`<select id="${id}" aria-label="${label}">${opt('',label,!value)}${choices.map(k=>opt(k,k,k===value)).join('')}</select>`;
function controls(){
  const radar=page==='radar',isCombo=radar&&kind==='combo';
  const tabs={all:'全部',craft:'制作',vendor:'卖店',flip:'转卖',combo:'推荐组合'};
  $('bar').innerHTML=`<div class="tabrow">${radar?' <div class="pills">'+Object.keys(tabs).map(k=>`<button data-kind="${k}" class="pill ${k===kind?'active':''}">${tabs[k]}</button>`).join('')+'</div>':'<h2>'+(page==='star'?'关注清单':'物品报价')+'</h2>'}
  <button class="plain params" data-action="params">${icon('settings')}<span>${cfg.budget} 金 · 手续费 ${cfg.fee}%</span></button></div>`;
  const profs=[...new Set(data.plans.map(p=>p.prof).filter(Boolean))].sort();
  $('filters').innerHTML=isCombo?select('prof','全部专业',profs,prof)+
    `<select id="comboGear" aria-label="装备包含">${opt('1','含装备制作',comboGear)}${opt('0','不含装备',!comboGear)}</select>`:
    radar?select('prof','全部专业',profs,prof)+
    select('risk','筛选条件',['降价后盈利','高活跃 (S/A)','隐藏待核价','无需专业','无制作冷却','仅看冷却配方','仅看回收','含亏损配方'],risk):
    select('cat','全部类别',[...new Set(data.items.filter(i=>!i.offAh).map(i=>i.category))].sort(),cat);
  const searchBox=$('search').closest('.search');
  if(searchBox)searchBox.hidden=isCombo;
  $('search').placeholder=radar?'搜索物品、ID 或材料':'搜索物品、ID 或子类别';
}
const keyOf=p=>[p.kind,p.id,p.spell].join('/');
function filterRows(){
  const needle=$('search').value.toLowerCase().trim();
  if(page==='radar'){
    rows=data.plans.filter(p=>(kind==='all'||p.kind===kind)&&(!prof||p.prof===prof)&&
      (!needle||[items[p.id].name,p.id,p.prof,p.spell,...(p.mats||[]).map(m=>m.name)].join(' ').toLowerCase().includes(needle))&&
      (risk==='含亏损配方'||p.profit>0)&&
      (risk!=='降价后盈利'||p.stress>0)&&(risk!=='高活跃 (S/A)'||(p.grade==='S'||p.grade==='A'))&&
      (risk!=='隐藏待核价'||p.risk!=='核价')&&(risk!=='无需专业'||!p.prof)&&
      (risk!=='无制作冷却'||(p.prof&&p.cd===0))&&(risk!=='仅看冷却配方'||Boolean(p.prof&&p.cd))&&
      (risk!=='仅看回收'||p.vendor));
  }else{
    rows=data.items.filter(r=>(page==='star'?fav.has(r.id):!r.offAh)&&(!cat||r.category===cat)&&
      (/^\d+$/.test(needle)?String(r.id)===needle:[r.name,r.id,r.sub].join(' ').toLowerCase().includes(needle))).map(r=>({...r,change:r.prior?(r.low/r.prior-1)*100:null}));
  }
  const field=sort||(page!=='radar'?'units':'');
  if(field)rows.sort((a,b)=>a[field]==null?1:b[field]==null?-1:(a[field]-b[field])*(desc?-1:1));
}
async function loadCombo(){
  const token=++comboToken;
  $('rows').innerHTML=empty('正在分配无冲突组合…');
  try{
    const res=await api('portfolio',{...args(),...cfg,prof,includeGear:comboGear?1:0});
    if(token!==comboToken)return;
    combo=res;
    if(page==='radar'&&kind==='combo')renderCombo();
  }catch(e){if(token===comboToken)$('rows').innerHTML=empty(esc(e.message))}
}
function comboShoppingText(){
  const c=combo||data.portfolio;if(!c)return '';
  const lines=[marketName(snap)+' '+fmt(snap.observedAt)+' 推荐组合（预算 '+cfg.budget+' 金）',
    '总投入 '+exact(c.cost)+'，估算净利 '+exact(c.profit)+'，压测净利 '+exact(c.stress)+'（ROI '+c.roi+'%）','','【合并采购清单】'];
  for(const s of c.shopping){
    const parts=[];
    if(s.ah)parts.push('拍卖行 × '+s.ah+'（最高 '+exact(s.maxUnit)+'）');
    if(s.npc)parts.push('商人 × '+s.npc);
    lines.push(s.name+'：'+parts.join(' + ')+'  小计 '+exact(s.total));
  }
  lines.push('','【执行步骤】');
  for(const a of c.actions){
    const act=a.kind==='craft'?`${a.prof} 制作 ${a.runs} 次（产 ${a.qty}）`:a.kind==='vendor'?`买入 ${a.qty} 卖店`:`扫货 ${a.qty} 转卖`;
    lines.push(`${a.name} · ${act} · ${a.vendor?'卖店':'挂价'} ${exact(a.target)} · 净利 ${exact(a.profit)}`);
    for(const sub of a.subcrafts||[])lines.push(`  └ 先自制 ${sub.name} × ${sub.qty}（${sub.prof} ${sub.runs} 次）`);
  }
  lines.push('','已扣除共享材料档位与共享冷却，执行前请复核实时挂单。');
  return lines.join('\n');
}
function renderCombo(){
  const c=combo||data.portfolio;
  if(!c||!c.actions.length){
    $('rows').innerHTML=empty('当前预算与筛选条件下暂无无冲突的降价抗跌组合<br><small>可调高预算、切换全部专业或允许含装备制作</small>');
    $('foot').innerHTML='<span>共 0 项动作</span>';
    $('detail').innerHTML=empty('生成组合后，这里显示去重合并后的采购清单');
    return;
  }
  $('rows').innerHTML=`<div class="combo-head">
    <div class="summary">
      <div><small>组合投入</small><strong>${cash(c.cost)}</strong><small>剩余 ${exact(c.remaining)}</small></div>
      <div><small>估算净利</small><strong class="${color(c.profit)}">${cash(c.profit,true)}</strong><small>ROI ${pc(c.roi)}</small></div>
      <div><small>压测净利</small><strong class="${color(c.stress)}">${cash(c.stress,true)}</strong><small>降价 ${cfg.shock}%</small></div>
    </div>
    ${note(`按综合评分从高到低在同一笔 ${cfg.budget} 金预算内分配，已实时扣减共用拍卖档位、共享冷却组与 NPC 整包余料，并排除待核价（wowdb）及卖半成品更赚方案。已跳过 ${c.skippedConflicts} 项冲突或超预算方案。`)}
  </div>
  <div class="tablewrap"><table><thead><tr><th>物品 / 动作</th><th>数量</th><th>投入</th><th>估算净利</th><th class="optional">压测净利</th><th></th></tr></thead><tbody>
  ${c.actions.map(a=>{
    const r=items[a.id]||{id:a.id,name:a.name,icon:0,quality:1};
    const sub=a.kind==='craft'?a.prof+' ×'+a.runs+(a.vendor?' · 卖店':'')+(a.isGear?' · 装备':'')+(a.subcrafts?.length?' · 含自制材料':'')+(a.cd?' · 冷却':''):kinds[a.kind]+(a.slots?' · '+a.slots+'格':'');
    return `<tr><td>${info(r,sub)}</td><td class="num">${count(a.qty)}</td><td class="num">${cash(a.cost)}</td><td class="num ${color(a.profit)}">${cash(a.profit,true)}</td><td class="num optional ${color(a.stress)}">${cash(a.stress,true)}</td><td><button class="plain" data-item="${a.id}" ${items[a.id]?.offAh?'disabled':''}>行情</button></td></tr>`;
  }).join('')}</tbody></table></div>`;
  $('foot').innerHTML=`<span>共 ${c.actions.length} 项动作 · ${c.shopping.length} 种采购</span><button data-action="copyCombo">${icon('copy')}复制组合清单</button>`;
  $('detail').innerHTML=`<div class="split"><h2>合并采购清单</h2><small>${c.shopping.length} 种物品</small></div>
    <p class="muted" style="margin-top:8px">以下数量已跨动作合并去重，可直接作为一次采购目标。</p>
    <div class="part" style="margin-top:14px">
      ${c.shopping.map(s=>{
        const desc=[s.ah?'拍卖行 × '+count(s.ah)+'（最高 '+exact(s.maxUnit)+'）':'',s.npc?'商人 × '+count(s.npc):''].filter(Boolean).join(' + ');
        return line(`<button class="plain" data-item="${s.id}" ${items[s.id]&&!items[s.id].offAh?'':'disabled'}>${esc(s.name)}</button><br><small>${desc}</small>`,exact(s.total));
      }).join('')}
      <div class="part" style="margin-top:14px">${line('采购合计','<b>'+exact(c.cost)+'</b>')}${line('预计回款（扣费后）',exact(c.cost+c.profit))}</div>
    </div>
    <div class="actions"><button class="gold" data-action="copyCombo">${icon('copy')}复制完整组合清单</button></div>`;
}
function info(r,detail){
  return `<div class="item">${pic(r)}<div><div class="name" title="${esc(r.name)}">${esc(r.name)}</div><small>${esc(detail)}</small></div></div>`;
}
function renderRows(){
  if(page==='radar'&&kind==='combo'){renderCombo();return}
  filterRows();
  const radar=page==='radar',pages=Math.max(1,Math.ceil(rows.length/perPage));
  pg=Math.min(pg,pages);
  const start=(pg-1)*perPage,list=rows.slice(start,start+perPage);
  const old=sel;
  sel=list.find(p=>keyOf(p)===keyOf(old||{}))||list[0];
  const hdr=radar?[['','物品 / 策略'],['cost','投入'],['profit','估算净利'],['roi','收益率'],['stress','压测净利','optional'],['','关注']]:
    [['','物品 / 分类'],['low','最低价'],['median','中位价'],['units','在售量'],['change','较上次','optional'],['','关注']];
  $('rows').innerHTML=!list.length?empty(page==='star'&&!fav.size?'点击物品旁的星标，添加到关注清单':'没有符合条件的结果<br><button data-action="clear">清除筛选</button>'):
    `<div class="tablewrap"><table><thead><tr>${hdr.map(([k,label,c],i)=>{
      const active=k===(sort||(radar?'':'units'));
      return `<th class="${c||''} ${i===3?'compact-hide':''}">${!k?label:`<button class="sort ${active?'active':''}" data-sort="${k}">${label}${icon(active?(desc?'down':'up'):'sort')}</button>`}</th>`
    }).join('')}</tr></thead><tbody>${list.map((p,i)=>{
      const r=items[p.id],tag=radar?[
        p.prof?p.prof+' '+p.skill+(p.vendor?' · 卖店':p.cd?' · 冷却':''):kinds[p.kind],
        p.isGear?'装备':'', p.subcrafts?.length?'自制材料':'', p.sellIntermediate?'卖半成品更赚':'',
        p.cdBest===false?'非最优冷却':'', p.grade?p.grade+'级':'',
        p.vendor&&p.slots>1?p.slots+'格':'', p.risk==='核价'?'待核价':''
      ].filter(Boolean).join(' · '):[r.category,r.sub].filter(Boolean).join(' · ');
      return `<tr tabindex="0" data-row="${start+i}" class="${p===sel?'selected':''}"><td>${info(r,tag)}</td>${radar?
        `<td class="num">${cash(p.cost)}</td><td class="num ${color(p.profit)}">${cash(p.profit,true)}</td><td class="num compact-hide">${pc(p.roi)}</td><td class="num optional ${color(p.stress)}">${cash(p.stress,true)}</td>`:
        `<td class="num">${cash(r.low||null)}</td><td class="num">${cash(r.median||null)}</td><td class="num compact-hide">${count(r.units)}</td><td class="num optional">${p.change==null?'—':pc(p.change)}</td>`}
      <td>${star(p.id)}</td></tr>`;
    }).join('')}</tbody></table></div>`;
  const first=Math.max(1,Math.min(pg-2,pages-4));
  $('foot').innerHTML=`<span>共 ${count(rows.length)} ${radar?'个方案':'种物品'}</span><div class="pages"><button data-pg="${pg-1}" ${pg===1?'disabled':''} aria-label="上一页">${icon('back')}</button>${Array.from({length:Math.min(pages,5)},(_,i)=>first+i).map(n=>`<button data-pg="${n}" class="${pg===n?'active':''}">${n}</button>`).join('')}<button data-pg="${pg+1}" ${pg===pages?'disabled':''} aria-label="下一页">${icon('go')}</button></div>`;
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
  if(depth&&!levels.length){el.innerHTML=empty('没有一口价报价');return;}
  let total=0;
  let data=depth?levels.map(([price,qty])=>[price,total+=qty,qty]):detail.series.map(([ts,price])=>[ts,price]);
  if(depth){
    // Trim only the display of extreme asking prices, never the calculations.
    const cap=Math.max(3,data.findIndex(d=>d[1]>=r.units*.95)+1);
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
  <defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#49d3ac" stop-opacity=".3"/><stop offset="1" stop-color="#49d3ac" stop-opacity=".02"/></linearGradient></defs>
  ${[0,1,2,3].map(i=>`<path d="M${left} ${y(i*maxY/3)}H${right}" stroke="#303b4b" stroke-width="1" stroke-dasharray="3 4"/><text x="${left-7}" y="${y(i*maxY/3)+4}" text-anchor="end">${esc(yLabel(i*maxY/3))}</text>`).join('')}
  <path d="${path} V${base} H${left}Z" stroke="none" fill="url(#shade)"/>
  <path d="${path}" stroke="#54d6af" stroke-width="2.2"/>
  ${ticks.map(([a,b],i)=>`<text x="${x(a)}" y="146" text-anchor="${ticks.length===1?'middle':i===0?'start':i===ticks.length-1?'end':'middle'}">${esc(xLabel(a))}</text>`).join('')}
  <circle id="cursor" r="4" cx="${x(maxX)}" cy="${y(data.at(-1)[1])}" fill="#53deaf" stroke="#163c37" stroke-width="3"/>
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
  return [m.ah?'拍卖行 × '+m.ah:'',m.npc?'商人 × '+m.npc:''].filter(Boolean).join(' + ');
}
function cdText(p){
  return p.cd==null?'未核实':p.cd?(p.cd>=3600?count(p.cd/3600)+' 小时':count(p.cd/60)+' 分钟'):'未标注';
}
function planDetails(p,r){
  const craft=p.kind==='craft';
  let notes=[];
  if(p.vendor)notes.push('回收价来自 '+r.sellSource+'。输入 <b>/fah price '+r.id+'</b> 核价，先用 1 件确认实际回收价。');
  else notes.push('按全部售出估算，挂单量不能代表成交量。'+(p.kind==='flip'?'先确认低价档能全部买完。':''));
  if(p.cd)notes.push('配方冷却 '+cdText(p)+'，收益为单次估算。');
  if(p.cdBest===false)notes.push('与「'+esc(p.cdBestName)+'」共用冷却（'+esc(p.cdGroup)+'），当前非最优选择。');
  if(p.isGear)notes.push('装备周转通常慢于消耗品，'+(p.partialCache?'部分挂单名称未缓存，':'')+'上架前请核对同款词缀与附魔。');
  if(p.subcrafts?.length)notes.push('已展开 '+p.subcrafts.length+' 步中间材料自制'+(p.save>0?'，比直购材料省 '+exact(p.save):'')+'。');
  if(p.sellIntermediate)notes.push('注意：直接出售自制中间材料预计多赚 '+exact(-p.valueAdd)+'，排序已降权。');
  if(p.depositWarn)notes.push('若流拍 1 次，估算保管费 '+exact(p.deposit1)+' 将吞没当前净利。');
  if(!p.vendor&&p.stress<0)notes.push('降价 '+cfg.shock+'% 将亏损 '+exact(-p.stress)+'。');
  if(!p.vendor&&p.target>p.cost*10/p.qty)notes.push('价差异常大，建议先试卖一批。');
  const subBlock=p.subcrafts?.length?`<details><summary>展开自制步骤（${p.subcrafts.length}）与原始采购（${p.rawMats.length}）</summary>
    ${p.subcrafts.map(s=>line('制作 '+esc(s.name)+' × '+count(s.qty),esc(s.prof)+' '+s.runs+' 次 · '+exact(s.cost))).join('')}
    <div style="border-top:1px solid var(--edge);margin-top:8px;padding-top:4px">
    ${p.rawMats.map(m=>line(esc(m.name)+' × '+count(m.need)+'<br><small>'+esc(matText(m))+'</small>',exact(m.cost))).join('')}
    </div></details>`:'';
  const feeLabel=cfg.relists>0?`手续费、损耗及 ${cfg.relists} 次流拍保管费`:'手续费及预留损耗';
  return `<section class="part">
    <div class="sectiontitle"><h3>执行清单</h3><small>${craft?esc(p.prof)+' '+p.skill+' · 制作 '+p.runs+' 次':'买入 '+count(p.qty)+' 件'}</small></div>
    ${craft?p.mats.map(m=>line(`<button class="plain" data-item="${m.id}" ${items[m.id]&&!items[m.id].offAh?'':'disabled'}>${esc(m.name)} × ${m.need}</button><br><small>${esc(matText(m))}</small>`,exact(m.cost))).join(''):line('采购均价',cash(p.cost/p.qty))+'<div id="buyLimit"></div>'}
    ${subBlock}
    ${line('总投入',exact(p.cost))}
    ${line((p.vendor?'卖店':'建议挂价')+' × '+count(p.qty),exact(p.target)+' / 件')}
    ${p.craftCap?line('制作成本上限封顶',exact(p.craftCap)+' / 件'):''}
    ${line('保本单价',exact(p.be))}
    ${p.vendor?line('约占背包 / 每格净利',count(p.slots)+' 格 · '+exact(p.perSlot)):line(feeLabel,exact(p.fees))}
    ${!p.vendor&&p.deposit1>0?line('单次估算保管费（'+cfg.deposit+'%）',exact(p.deposit1)+(p.depositWarn?' · 偏高':'')):''}
    ${!p.vendor&&p.floor!=null?line('卖店兜底盈亏 · '+p.floorSource,`<span class="${color(p.floor)}">${exact(p.floor)}</span>`):''}
    ${!p.vendor&&p.altVendor>0?line('直接卖店备选净利',exact(p.altVendor)):''}
    ${p.cd>0&&p.cdDaily?line('折合每 24 小时净利',exact(p.cdDaily)):''}
    ${p.grade?line('日均销量参考 · '+p.grade+'级',count(p.dailySold)+' 件/日'+(p.days!=null?'（本单占 '+count(p.days*100)+'%）':'')):''}
    ${line('估算净利',`<b class="${color(p.profit)}" style="color:var(--${p.profit>=0?'green':'red'})">${exact(p.profit)}</b>`)}
    ${note(notes.join(' '))}
    <button class="trial" data-action="trial">${icon('settings')}试算实际售价与售出比例</button>
    <div class="actions"><button data-action="copy">${icon('copy')}复制清单</button><button class="gold" data-action="record">${icon('plus')}记一笔</button></div>
  </section>`;
}
async function showDetail(){
  const p=sel,id=++seq;detail=null;
  if(!p){$('detail').innerHTML=empty('选择物品查看价格和挂单深度');return}
  const r=items[p.id],plan=!!p.kind;
  const title=plan?badge(p.prof&&p.vendor?'制作卖店':kinds[p.kind],accents[p.kind])+
    badge(p.risk==='核价'?'需核价':p.risk==='回收'?'缓存价':p.risk+'风险',p.risk==='高'?'#ef9c8e':'#c0cada')+
    (p.isGear?badge('装备','#c9a6ff'):'')+(p.grade?badge(p.grade+' 级','#6ad4e8'):'')+
    (p.subcrafts?.length?badge('自制材料','#f3be70'):''):badge(r.category,'#8eb5ff');
  $('detail').innerHTML=`<div class="split"><div class="item">${pic(r)}<div><h2>${esc(r.name)}</h2><div class="tags">${title}<small>#${r.id}</small></div></div></div>${star(r.id)}</div>
    <div class="summary">
     ${plan?`<div><small>估算净利</small><strong class="${color(p.profit)}">${cash(p.profit,true)}</strong></div><div><small>投入回报率</small><strong>${pc(p.roi)}</strong></div>`:
     `<div><small>最低单价</small><strong>${cash(r.low||null)}</strong></div><div><small>卖店单价 · ${r.sellSource}</small><strong>${cash(r.sell||null)}</strong></div>`}
    </div>
    <div class="metagrid"><div><small>最低价</small><b>${cash(r.low||null)}</b></div><div><small>加权中位价</small><b>${cash(r.median||null)}</b></div><div><small>在售件数</small><b>${count(r.units)}</b></div></div>
    <section class="part"><div class="sectiontitle"><h3>${chart==='levels'?'累计挂单深度':'最低价走势'}</h3><div class="chart-tabs">${['levels','history'].map((k,i)=>`<button data-chart="${k}" class="${chart===k?'active':''}">${i?'历史':'深度'}</button>`).join('')}<button data-trend="${r.id}" class="open-trend">完整走势 ${icon('go')}</button></div></div>
    <div class="plot" id="plot"></div><div id="levels"></div></section>${plan?planDetails(p,r):`<section class="part"><h3>市场数据</h3>${line('一口价挂单数',count(r.lots))}${line('25% / 75% 分位价',cash(r.q1)+' / '+cash(r.q3))}${line('最近一次最低价',cash(r.prior))}${line('有效报价种类',Math.max(1,r.variants))}${r.variants>1?note('此 ID 包含多个名称或词缀，请按下方具体变体核价。'):''}
    <div class="actions"><button data-action="opps">查看相关方案</button><button data-action="record" class="gold">${icon('plus')}记一笔</button></div></section>`}
    <div id="variants"></div>`;
  try{
    const info=await api('item',{...args(),id:r.id});
    if(id!==seq)return;
    detail=info;drawPlot();
    if($('buyLimit'))$('buyLimit').innerHTML=line('最高买入档位',exact(buyLimit(p)))+(p.nextPrice?line('清完低价后的下一档',exact(p.nextPrice)):'');
    $('levels').innerHTML=`<details><summary>全部 ${info.levels.length} 档报价 · ${count(r.lots)} 条挂单</summary>${info.levels.map(([u,n,l])=>line(exact(u),count(n)+' 件 · '+l+' 单')).join('')}</details>`;
    if(info.variants.length>1)$('variants').innerHTML=`<details><summary>按名称查看变体</summary>${info.variants.map(([v,n,u])=>line(esc(v)+' × '+n,cash(u))).join('')}</details>`;
  }catch(e){if(id===seq)$('plot').textContent=e.message}
}
function updateAge(){
  const age=Math.max(0,Math.floor(Date.now()/60000-snap.observedAt/60));
  const freshness=age<1?'刚刚扫描':age<60?age+' 分钟前扫描':age<1440?Math.floor(age/60)+' 小时前扫描':Math.floor(age/1440)+' 天前扫描';
  $('meta').innerHTML=`<span>挂单 <b>${count(+snap.rows)}</b></span><i class="sep"></i><span>物品 <b>${count(+snap.itemCount)}</b> 种</span><i class="sep"></i><span class="${age>=30?'amber':''}">${freshness}${age>=30?' · 需复核':''}</span>`;
}
function shoppingList(){
  const p=sel,r=items[p.id];
  const lines=[marketName(snap)+' '+fmt(snap.observedAt)+' '+r.name+' #'+r.id];
  if(p.vendor)lines.push('游戏内核价 /fah price '+r.id);
  if(p.prof){
    lines.push(p.prof+' '+p.skill+'，制作 '+p.runs+' 次'+(p.cd?'，冷却 '+cdText(p):''));
    if(p.subcrafts?.length){
      lines.push('【中间自制】',...p.subcrafts.map(s=>s.name+' × '+s.qty+'（'+s.prof+' '+s.runs+' 次） '+exact(s.cost)));
      lines.push('【原始采购】',...p.rawMats.map(m=>m.name+' × '+m.need+'（'+matText(m)+'） '+exact(m.cost)));
    }else lines.push(...p.mats.map(m=>m.name+' × '+m.need+'（'+matText(m)+'） '+exact(m.cost)));
  }else lines.push('买入 '+p.qty+' 件，单价上限 '+exact(buyLimit(p)));
  lines.push('总投入 '+exact(p.cost)+'，'+(p.vendor?'NPC 回收':'上架')+' '+p.qty+' 件，单价 '+exact(p.target),
    '保本单价 '+exact(p.be)+'，估算净利 '+exact(p.profit)+'。成交前复核库存和报价。');
  return lines.join('\n');
}
function buyLimit(p){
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
    </div><p>卖店不扣拍卖费与保管费。成交退还保管费，仅流拍/取消时损失（设为 0 时仍会展示单次估算保管费并预警）。转卖自动受无冷却制作成本封顶及下一档挂单量约束。</p>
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
  dialog('数据与计算口径',`<p>金脉使用 zimengle/wowdb 的解析工具，从本机无限服客户端的 CASC 数据中提取物品和法术表。拍卖挂单来自 ForeverAH 扫描。</p>
    ${line('无限服客户端',esc(state.origin.version||'外部数据库'))}
    ${line('wowdb 物品 / 制作记录',count(state.items)+' / '+count(state.spells))}
    ${line('已核对配方',count(state.recipes))}
    ${line('已入库快照',count(state.scans.length))}
    ${state.watchlistMeta?.updatedAt?line('活跃度参考（静态）',esc(state.watchlistMeta.updatedAt)+' · 近 '+state.watchlistMeta.windowDays+' 天'):''}
    ${snap&&data?line('当前快照',esc(marketName(snap))+' · '+fmt(snap.observedAt,true))+line('匹配 wowdb / 仍缺名称',count(data.matched)+' / '+count(data.unknown))+line('服务器返回 / 实际读取',count(+snap.expected)+' / '+count(+snap.rows)):''}
    <section class="part"><h3>本机文件位置</h3>
    ${[['静态库 · 物品与法术','db'],['客户端原始数据 · wowf','game'],['配方及商人交叉核对','prof'],['拍卖快照 · 包含 .bak 备份','wtf'],['历史数据库','history'],['原始快照压缩包','archives']].map(([label,k])=>`<p>${label}<code class="location">${esc(state.paths[k])}</code></p>`).join('')}</section>
    <section class="part"><h3>报价规则</h3>
    <p>制作按最低产量，支持展开更便宜的无冷却中间材料自制（同一批内共享拍卖深度不重复计数，并校验直接卖半成品的机会成本）。共享冷却组会自动标出最优配方。可按需开启单变体装备估值。</p>
    <p>转卖需买完整个低价区且下一档有足够支撑量，目标单价受下一档减 1 铜、加权 25% 分位价、无冷却制作成本上限及近 12 次历史最低价中位数（≥3 份样本）封顶，并过滤低于最低收益率与劣于卖店的方案。</p>
    <p>卖店套利覆盖全部类别（含装备与多变体），优先展示游戏缓存已验证方案并计算每格净利；待核价（wowdb）方案降级排列。「推荐组合」在同一笔预算内扣减共用材料与冷却，生成合并采购清单。</p>
    <p>图表展示至少前 3 档并覆盖约 95% 在售量，展开档位可查看全部报价。风险标签仅反映压测、挂单厚度和历史样本，不能预测成交。</p>
    <p>采集新价格时，在游戏中打开拍卖行，输入 /fah，等完成后 /reload。只要本地服务运行，关闭网页后也能自动导入。</p></section>`);
}

function netProfit(p,unit,sold){
  const dep=p.vendor?0:(p.deposit1||0)*(cfg.relists||0);
  const revenue=p.vendor?unit*sold:Math.floor(unit*sold*(1-cfg.fee/100)+1e-7)-cfg.reserve*p.qty-dep;
  return revenue-p.cost;
}
function trial(){
  const p=sel,r=items[p.id];
  dialog('盈利试算 · '+esc(r.name),`<p>买入或制作 ${p.qty} 件，总投入 ${exact(p.cost)}。未卖出的存货按本轮未回款处理。</p>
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
    const breakCount=u>0?Math.ceil((p.cost+(p.vendor?0:cfg.reserve*p.qty+dep))/(u*rate)-1e-9):Infinity;
    $('trialOut').innerHTML=line('单件售价',exact(u))+line('售出比例',count(n/p.qty*100)+'%')+
      line('回本至少需卖出',breakCount>p.qty?'当前售价无法回本':breakCount+' 件')+
      line('扣费后回款',exact(net+p.cost))+line('本轮净现金流',`<b style="color:${net>0?'var(--green)':'var(--red)'}">${exact(net)}</b>`)+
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
    const byID=Object.fromEntries(start.items.map(r=>[r.id,r]));
    const signals=start.plans.filter(p=>p.profit>0&&!p.vendor);
    const sample=signals.map(p=>{
      const r=items[p.id];
      if(earlier&&(!r||!r.low))return null;
      const unit=earlier?Math.min(p.target,Math.max(0,Math.floor(r.low)-1)):Math.floor(p.target*(100-cfg.shock)/100);
      return {...p,unit,result:netProfit(p,unit,p.qty)};
    }).filter(Boolean);
    const wins=sample.filter(p=>p.result>0).length;
    const sumCost=sample.reduce((s,p)=>s+p.cost,0),sumEst=sample.reduce((s,p)=>s+p.profit,0),sumReal=sample.reduce((s,p)=>s+p.result,0);
    const grpLine=(label,group)=>{
      const win=group.filter(p=>p.result>0).length;
      const gEst=group.reduce((s,p)=>s+p.profit,0),gReal=group.reduce((s,p)=>s+p.result,0);
      return line(label+' · '+group.length+' 项',group.length?`${win} 项正价差（${count(win*100/group.length)}%） · 估 ${exact(gEst)} / 复核 <span class="${color(gReal)}">${exact(gReal)}</span>`:'0 项');
    };
    const groups=Object.keys(kinds).filter(k=>k!=='vendor').map(k=>{
      const group=sample.filter(p=>p.kind===k),st=group.filter(p=>p.stress>0);
      return grpLine(kinds[k],group)+grpLine('　└ 其中压测 > 0',st);
    }).join('');
    div.innerHTML=`<div class="box review">
      <div class="sectiontitle"><h2>${earlier?'跨快照报价复盘':'单快照降价压测'}</h2><button class="plain" data-action="params">${icon('settings')}策略参数</button></div>
      <p class="muted">${esc(marketName(snap))} · ${fmt(base.observedAt,true)}${earlier?' → '+fmt(snap.observedAt,true):' · 同市场共 '+all.length+' 份快照'}</p>
      ${note(earlier?'用上次快照独立选出方案，按本次最低价减 1 铜与原目标价中的较低价重估。只检验挂牌价差，不代表实际成交；且各方案可能共用材料，汇总金额仅作横向对比。':'所选时间之前没有同市场快照。当前仅模拟售价下降 '+cfg.shock+'%，下一次同步新扫描后可比较两次真实报价。')}
      <div class="summary">
      <div><small>正价差占比</small><strong>${sample.length?count(wins*100/sample.length)+'%':'—'}</strong><small>${wins} / ${sample.length}（缺报价 ${signals.length-sample.length}）</small></div>
      <div><small>汇总投入</small><strong>${cash(sumCost)}</strong><small>共 ${signals.length} 项信号</small></div>
      <div><small>原估算净利</small><strong>${cash(sumEst,true)}</strong></div>
      <div><small>复核净利</small><strong class="${color(sumReal)}">${cash(sumReal,true)}</strong></div></div>
      ${groups}
      <p class="muted">仅统计需在拍卖行售出的方案，按原采购成本与数量、当前费率计算。报价缺失的方案单列，未计入占比。下表列出原排名前 30 项可评估方案。</p>
      <div class="tablewrap"><table><thead><tr>${['物品','数量','原目标单价','复核单价','原估算净利','复核净利'].map(v=>'<th>'+v+'</th>').join('')}</tr></thead>
      <tbody>${sample.slice(0,30).map(p=>`<tr><td>${info(byID[p.id],p.prof||kinds[p.kind])}</td><td>${p.qty}</td><td>${cash(p.target)}</td><td>${cash(p.unit)}</td><td>${cash(p.profit)}</td><td class="${color(p.result)}">${cash(p.result,true)}</td></tr>`).join('')}</tbody></table></div>
    </div>`;
  }catch{div.innerHTML=empty('复盘计算失败，请重新同步。')}
}
function tradeForm(p){
  const r=p?items[p.id]:null;
  dialog('记录已完成的交易',`<p>填写实际游戏币金额。到账总额请扣除上架损失和手续费，记录保存在当前浏览器。</p>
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
    save('trades',trades);$('modal').close();toast('交易已记入本地账本');if(page==='book')renderTrades();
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
function navigate(to){page=to;reset();render()}
function pick(k){reset();kind=k;combo=data?.portfolio||null;comboGear=true;controls();renderRows()}
function detailScroll(){if(innerWidth<=990)$('detail').scrollIntoView({behavior:'smooth',block:'start'})}
document.addEventListener('click',async e=>{
  const t=e.target.closest('button,[data-row]');if(!t||t.disabled)return;
  const d=t.dataset;
  if(d.trend){openTrend(+d.trend);return}
  if(d.page){navigate(d.page);return}
  if(d.pick||d.kind){pick(d.pick||d.kind);return}
  if(d.row!=null){
    sel=rows[+d.row];chart='levels';document.querySelectorAll('[data-row]').forEach(el=>el.classList.toggle('selected',el===t));
    showDetail();detailScroll();return;
  }
  if(d.star){
    const i=+d.star;
    if(fav.has(i))fav.delete(i);else fav.add(i);
    save('stars',[...fav]);if(page==='trend')renderTrend();else renderRows();return;
  }
  if(d.chart){chart=d.chart;showDetail();return}
  if(d.pg){pg=+d.pg;renderRows();return}
  if(d.item){navigate('chart');$('search').value=d.item;renderRows();sel=rows.find(p=>p.id===+d.item)||rows[0];renderRows();return}
  if(d.sort){desc=d.sort===sort?!desc:true;sort=d.sort;pg=1;renderRows();return}
  if(d.del&&confirm('确认删除这条记录？')){trades=trades.filter(t=>t.id!==+d.del);save('trades',trades);renderTrades();return}
  switch(d.action){
    case 'trial':trial();break;
    case 'params':params();break;
    case 'defaults':Object.entries(state.defaults).forEach(([k,v])=>$('paramform').elements[k].value=v);break;
    case 'close':$('modal').close();break;
    case 'clear':reset();render();break;
    case 'download':download();break;
    case 'record':tradeForm(page==='book'?null:sel);break;
    case 'opps':{const q=sel.id;navigate('radar');$('search').value=q;risk='含亏损配方';controls();renderRows();break}
    case 'copy':{
      const text=shoppingList();
      try{await navigator.clipboard.writeText(text);toast('已复制采购和出售清单')}
      catch{dialog('执行清单','<pre style="white-space:pre-wrap">'+esc(text)+'</pre>')}
      break;
    }
    case 'copyCombo':{
      const text=comboShoppingText();
      try{await navigator.clipboard.writeText(text);toast('已复制组合采购与执行清单')}
      catch{dialog('组合执行清单','<pre style="white-space:pre-wrap">'+esc(text)+'</pre>')}
      break;
    }
  }
});
document.addEventListener('keydown',e=>{
  if(e.target.matches('tr[data-row]')&&e.key==='Enter')e.target.click();
});
$('source').onclick=sourceInfo;
$('prefs').innerHTML=icon('settings');$('prefs').onclick=params;
$('loupe').innerHTML=icon('search');
$('sync').innerHTML=icon('sync')+' 同步快照';$('sync').onclick=()=>load(true);
$('snapshot').onchange=()=>{snap=state.scans[+$('snapshot').value];analyze().catch(e=>toast(e.message))};
$('search').oninput=()=>{pg=1;renderRows()};
$('filters').onchange=e=>{
  if(e.target.id==='prof'){prof=e.target.value;if(page==='radar'&&kind==='combo'){loadCombo();return}}
  if(e.target.id==='comboGear'){comboGear=e.target.value==='1';loadCombo();return}
  if(e.target.id==='risk')risk=e.target.value;
  if(e.target.id==='cat')cat=e.target.value;
  pg=1;renderRows();
};
render();load();
setInterval(async()=>{
  if(!state||$('modal').open||$('sync').disabled)return;
  if(snap)updateAge();
  try{
    const fresh=await api('state');
    if(fresh.scans.length!==state.scans.length||fresh.notes.join()!==state.notes.join()){
      toast('发现新快照，正在更新');await load();
    }
  }catch{toast('本地服务已断开')}
},15000);
