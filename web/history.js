'use strict';

const fullTime=t=>new Date(t*1000).toLocaleString('sv-SE',{hour12:false});
const statusLabels={added:'已新增',archived:'已补存',duplicate:'重复',failed:'失败',incomplete:'不完整'};
let importBusy=false, importRefresh;

async function importRecords(){
  const box=$('importLog');
  if(!box)return;
  try{
    const result=await api('imports');
    if(!box.isConnected)return;
    $('monitor').innerHTML=`<div class="split">${badge(result.running?'自动导入中':'监控未启动',result.running?'var(--green)':'var(--red)')}<span>每 ${result.interval} 秒检查 · ${result.checked?fmt(result.checked,true):'等待首次检查'}</span></div>
      <div class="line"><span>已归档本机快照</span><b>${count(result.archived)} 份</b></div>`;
    box.innerHTML=result.logs.map(e=>`<div class="logentry"><div class="split"><b>${esc(e.source)} · ${esc(e.filename)}</b>
      ${badge(statusLabels[e.status],['added','archived'].includes(e.status)?'var(--green)':e.status==='duplicate'?'var(--muted)':'var(--red)')}</div>
      <small>导入于 ${fmt(e.at,true)}${e.ts?'　扫描于 '+fmt(e.ts,true):''}</small>
      <small>${esc(e.message)}${e.market?' · '+esc(e.market)+' · '+count(e.rows)+' 条':''}</small></div>`).join('')||empty('还没有导入记录');
  }catch{if(box.isConnected)$('monitor').textContent='无法连接本地服务'}
}

async function uploadBatch(files){
  if(!files.length||importBusy)return;
  importBusy=true;
  const progress=$('importProgress'),button=$('upload');
  button.disabled=true;
  let added=0,duplicates=0,errors=0,archived=0;
  try{
    for(const [i,file] of files.entries()){
      progress.textContent=`正在校验 ${i+1} / ${files.length}　${file.name}`;
      try{
        if(file.size>256*1024**2||!file.size||!/\.(lua|bak)$/i.test(file.name))throw Error();
        const response=await fetch('/api/import',{method:'POST',headers:{'X-Goldvein-Import':'1','X-Filename':encodeURIComponent(file.name)},body:file});
        if(!response.ok)throw Error();
        const result=await response.json();
        added+=result.added;
        for(const e of result.logs){
          if(e.status==='duplicate')duplicates++;
          else if(e.status==='archived')archived++;
          else if(e.status!=='added')errors++;
        }
      }catch{errors++}
    }
    const message=`新增 ${added} 份 · 重复 ${duplicates} 份 · 补存 ${archived} 份 · 未导入 ${errors} 份`;
    if(progress.isConnected&&$('modal').open)progress.textContent=message;
    else toast(message);
    await load();
    await importRecords();
  } finally {
    importBusy=false;
    button.disabled=false;
    if($('upload'))$('upload').disabled=false;
  }
}

$('imports').onclick=()=>{
  if(!state)return;
  const latestWeb=new Map();
  for(const m of state.scans)if(isWebScan(m)&&!latestWeb.has(m.key))latestWeb.set(m.key,m);
  dialog('导入管理与行情来源',`<section class="part"><h3>本机完整扫描（ForeverAH · 推荐）</h3>
    <div id="monitor">正在检查服务…</div>
    <p>游戏内打开拍卖行输入 <b>/fah</b>，扫描结束后输入 <b>/reload</b> 写盘。服务每 5 秒自动读取各账号的 ForeverAH.lua 和备份，含完整挂单档位、分位价与随机词缀。</p>
    <input hidden id="pickFiles" type="file" accept=".lua,.bak" multiple>
    <div class="actions"><button id="syncLocal" class="gold">${icon('sync')}同步本机存档</button><button id="upload" ${importBusy?'disabled':''}>${icon('plus')}批量选择存档</button></div>
    <p id="importProgress" role="status">${importBusy?'正在导入…':'支持 .lua 和 .bak，单个文件上限 256 MB。只发送到本机服务。'}</p>
    <details><summary>如何自动导入文件夹及 CSV</summary><p>把多份存档或完整的导出目录放进下方文件夹。每套 CSV 需保留同目录下的 meta.json、prices.csv 和 auctions.csv。</p>
      <code class="location">${esc(state.paths.inbox)}</code><p>服务也会检查 ${esc(state.paths.exports)}。重启电脑后双击 ${esc(state.launcher)} 启动服务，保持终端窗口打开即可自动导入。</p>
      <p>通过校验的原始文件以 ZIP 格式保存。文件可能含卖家或角色信息，请妥善保管。</p><code class="location">${esc(state.paths.archives)}</code></details>
    <div class="part"><div class="split"><h3>最近导入记录</h3><small>最近 40 条</small></div><div id="importLog"></div></div></section>
    <section class="part"><h3>网络拍卖行行情（补充 / 免扫码）</h3>
    <p>优先读取千岛，不可用时回退无限图鉴。适合未扫描的区服参考；网络总览仅含最低价与在售总量，完整深度建议用本机 /fah。</p>
    <div class="actions"><button id="syncWeb" ${state.ahSync?.running?'disabled':''}>${icon('sync')}检查网络更新</button></div>
    ${[...latestWeb.values()].map(m=>`<div class="part">
      <div class="split"><b>${esc(marketName(m))}</b><small>${fmt(m.observedAt,true)}</small></div>
      ${line('在售物品',count(m.itemCount)+' 种 · '+count(m.rows)+' 单')}
      ${line('本次新增或价格、库存变化',count(m.changed)+' 种')}
      ${line('已下架',count(m.removed)+' 种')}</div>`).join('')||empty('暂无完整网络快照')}</section>`);
  $('syncLocal').onclick=async()=>{
    $('syncLocal').disabled=true;
    try{
      await load(true);
      await importRecords();
      if(!state.added)toast('已核对磁盘，暂无更新的完整本机快照');
    }finally{if($('syncLocal'))$('syncLocal').disabled=false}
  };
  $('syncWeb').onclick=()=>updateAH();
  $('upload').onclick=()=>$('pickFiles').click();
  $('pickFiles').onchange=e=>{const files=Array.from(e.target.files);e.target.value='';uploadBatch(files)};
  importRecords();
  clearInterval(importRefresh);
  importRefresh=setInterval(importRecords,5000);
};
$('modal').addEventListener('close',()=>clearInterval(importRefresh));

let trendId=Number(stored('trendId',0)), trendWindow=0, trendSearch='',trendOnlyFav=false,trendDiscount=false;
let historyToken=0, listToken=0, trendItems=[], trendSeries=[], trendObserver, trendItemsKey='', trendSeriesKey='';
const periods=[[1,'24 小时'],[7,'7 天'],[30,'30 天'],[0,'全部']];
function openTrend(id){
  trendId=id;trendSearch='';trendOnlyFav=false;trendDiscount=false;
  save('trendId',id);
  navigate('trend',{push:false});
  syncHash('push');
  window.scrollTo({top:0,behavior:'smooth'});
}

async function renderTrend(){
  const curKey=snap?snap.key+':'+snap.observedAt:'';
  if($('trendList')&&trendItemsKey===curKey&&trendItems.length){
    ++listToken;
    trendItems.sort((a,b)=>(fav.has(b.id)-fav.has(a.id))||(b.units-a.units)||a.id-b.id);
    if(!trendItems.some(r=>r.id===trendId))trendId=trendItems.find(r=>fav.has(r.id))?.id||data.plans[0]?.id||trendItems[0]?.id||0;
    if($('findTrend'))$('findTrend').value=trendSearch;
    filterTrend();
    selectTrend(trendId,false);
    return;
  }
  const token=++listToken;
  ++historyToken;
  trendObserver?.disconnect();
  $('trend').innerHTML=`<div class="box picker"><div class="split"><h3>选择物品</h3><button class="bare" id="onlyFav">${icon('star')}我的关注</button></div>
      <label class="search">${icon('search')}<input type="search" id="findTrend" aria-label="搜索历史物品" placeholder="搜索物品名或 ID" value="${esc(trendSearch)}"></label>
      <div class="chart-tabs" id="trendMode"><button id="allQuotes">全部物品</button><button id="discountQuotes">低于近期价</button></div>
      <div id="trendList"></div><small id="listSize"></small></div>
    <div class="trend-main"><div id="trendBody" class="box">${empty('正在读取历史行情…')}</div><div id="historyTable" class="box"></div></div>`;
  try{
    const ids=await api('history-items',args());
    if(token!==listToken||page!=='trend')return;
    trendItemsKey=curKey;
    trendItems=ids.map(([id,name])=>items[id]||{id,name:name||'物品 #'+id,icon:0,quality:1,units:0})
      .sort((a,b)=>(fav.has(b.id)-fav.has(a.id))||(b.units-a.units)||a.id-b.id);
    const prevId=trendId;
    if(!trendItems.some(r=>r.id===trendId))trendId=trendItems.find(r=>fav.has(r.id))?.id||data.plans[0]?.id||trendItems[0]?.id||0;
    $('findTrend').oninput=e=>{trendSearch=e.target.value;filterTrend();syncHash('replace')};
    $('findTrend').onkeydown=e=>{if(e.key==='Enter')$('trendList').querySelector('button')?.click()};
    $('onlyFav').onclick=()=>{trendOnlyFav=!trendOnlyFav;filterTrend();syncHash('replace')};
    $('allQuotes').onclick=()=>{trendDiscount=false;filterTrend();syncHash('replace')};
    $('discountQuotes').onclick=()=>{trendDiscount=true;filterTrend();syncHash('replace')};
    filterTrend();
    selectTrend(trendId,false);
    if(trendId!==prevId)syncHash('replace');
  }catch(e){if(token===listToken)$('trendBody').innerHTML=empty(esc(e.message))}
}

function filterTrend(){
  const q=trendSearch.trim().toLowerCase().replace(/^#/,'');
  const matches=trendItems.filter(r=>(!trendOnlyFav||fav.has(r.id))&&(!q||String(r.id).includes(q)||r.name.toLowerCase().includes(q)));
  let shown=matches;
  if(trendDiscount){
    shown=matches.filter(r=>r.low>0&&r.low<r.reference).sort((a,b)=>a.low/a.reference-b.low/b.reference);
  }
  if(q)shown.sort((a,b)=>(String(b.id)===q)-(String(a.id)===q)||(b.name===q)-(a.name===q));
  $('allQuotes').classList.toggle('active',!trendDiscount);
  $('discountQuotes').classList.toggle('active',trendDiscount);
  $('onlyFav').classList.toggle('chosen',trendOnlyFav);
  $('listSize').textContent=`共 ${count(shown.length)} 种${shown.length>80?' · 显示前 80 种，可按名称搜索':''}`;
  const none=trendDiscount?'暂无匹配低价<br>需在前 12 份快照中有至少 3 次报价':'没有匹配物品';
  $('trendList').innerHTML=shown.slice(0,80).map(r=>`<button data-quote="${r.id}" class="${r.id===trendId?'chosen':''}">${pic(r)}<span>${esc(r.name)}<small>#${r.id}${fav.has(r.id)?'　★':''}</small></span>${trendDiscount?changeRate(r.low,r.reference):cash(r.low||null)}</button>`).join('')||empty(none);
  $('trendList').scrollTop=0;
  $('trendList').onclick=e=>{const btn=e.target.closest('[data-quote]');if(btn)selectTrend(+btn.dataset.quote,true)};
}

async function selectTrend(id,push=false){
  const token=++historyToken;
  const curKey=snap?`${snap.key}:${snap.observedAt}:${id}`:'';
  trendId=id;save('trendId',id);
  if(push)syncHash('push');
  document.querySelectorAll('[data-quote]').forEach(b=>b.classList.toggle('chosen',+b.dataset.quote===id));
  if(curKey&&trendSeriesKey===curKey&&trendSeries.length){
    showSeries();
    return;
  }
  try{
    const result=await api('history',{...args(),id});
    if(token!==historyToken||page!=='trend')return;
    trendSeries=result.series;
    trendSeriesKey=curKey;
    showSeries();
  }catch(e){if(token===historyToken)$('trendBody').innerHTML=empty(esc(e.message))}
}
function changeRate(now,prev){return prev>0&&now>0?pc(100*(now-prev)/prev):'—'}
function showSeries(){
  const item=trendItems.find(r=>r.id===trendId);
  const points=trendSeries.filter(r=>!trendWindow||r[0]>=+snap.observedAt-trendWindow*86400);
  if(!item||!points.length){$('trendBody').innerHTML=empty('暂无快照');$('historyTable').innerHTML='';return}
  const valid=points.filter(r=>r[1]!=null), lows=valid.map(r=>r[1]);
  const last=points.at(-1),prev=points.at(-2);
  const web=isWebScan(snap), hasMedian=!web&&points.some(r=>r[2]!=null);
  const sources=new Map(state.scans.filter(m=>m.key===snap.key).map(m=>[+m.observedAt,snapSourceLabel(m)]));
  const metric=(title,amount,info)=>`<div><small>${title}</small><strong>${amount}</strong><small>${info}</small></div>`;
  const message=valid.length===0?'所选区间没有一口价报价。可切换至更早的快照或扩大时间范围。':
    valid.length===1?(web?'目前只有 1 次有效报价。下次同步新行情后，图中会显示价格变化。':'目前只有 1 次有效报价。下次扫描写盘后，图中会显示价格变化。'):
    `${valid.length} 次有效报价，${points.length-valid.length} 次没有一口价。缺少报价的位置留空。`;
  $('trendBody').innerHTML=`<div class="split trend-heading"><div class="flex">${pic(item)}<div><h2>${esc(item.name)}</h2><small>#${item.id} · ${esc(marketName(snap))}</small></div>${star(item.id)}</div>
    <div class="chart-tabs">${periods.map(([days,label])=>`<button class="${trendWindow===days?'active':''}" data-window="${days}">${label}</button>`).join('')}</div></div>
    <div class="metrics">${metric('最低一口价',cash(last[1]),'较上次 '+changeRate(last[1],prev?.[1]))}
      ${hasMedian?metric('加权中位价',cash(last[2]),'较上次 '+changeRate(last[2],prev?.[2])):metric('前次最低价',cash(prev?.[1]??null),prev?fmt(prev[0],true):'尚无前次记录')}
      ${metric('区间最低 / 最高',lows.length?cash(Math.min(...lows))+' / '+cash(Math.max(...lows)):'—','按每次最低价计算')}
      ${metric('在售件数',count(last[3]||0),'快照 '+points.length+' 份')}</div>
    ${item.reference?`<div class="reference">近期参考价 ${cash(item.reference)}　当前偏离 ${changeRate(last[1],item.reference)}<small>前 12 份快照中 ${item.samples} 次有效最低价的中位数</small></div>`:''}
    <div class="legend"><span>最低价</span>${hasMedian?'<span>加权中位价</span>':'<span hidden></span>'}<span>在售件数</span><small>截至 ${fmt(last[0],true)}</small></div>
    <div id="timePlot" tabindex="0" aria-label="价格和在售数量，用左右方向键查看各次快照"></div>
    <div class="trend-hint">${icon('info')}<span>${message} 价格按单件计算，在售量不代表成交量。${item.variants>1?' 该物品包含多个变体。':''}</span></div>`;
  document.querySelectorAll('[data-window]').forEach(btn=>btn.onclick=()=>{trendWindow=+btn.dataset.window;syncHash('replace');showSeries()});
  trendObserver?.disconnect();
  trendObserver=new ResizeObserver(()=>{if(page==='trend'&&$('timePlot'))drawHistory(points,hasMedian)});
  trendObserver.observe($('timePlot'));
  $('historyTable').innerHTML=`<div class="split"><h3>快照明细</h3><button class="bare" id="saveHistory">${icon('download')}导出 CSV</button></div>
    <div class="scroll-table"><table><thead><tr><th>${web?'报价时间':'扫描时间'}</th><th>最低单价</th><th>较上次</th><th>${hasMedian?'加权中位价':'来源'}</th><th>在售件数</th></tr></thead><tbody>${points.map(([t,low,median,units],i)=>`<tr><td>${fullTime(t)}</td><td>${cash(low)}</td><td>${changeRate(low,points[i-1]?.[1])}</td><td>${hasMedian?cash(median):esc(sources.get(t)||'—')}</td><td>${count(units||0)}</td></tr>`).reverse().join('')}</tbody></table></div>`;
  $('saveHistory').onclick=()=>{
    const csv=hasMedian
      ?['扫描时间,物品ID,最低单价(铜),加权中位价(铜),一口价在售件数',...points.map(([t,low,median,qty])=>[fullTime(t),trendId,low,median,qty??0].join(','))].join('\r\n')
      :['报价时间,物品ID,最低单价(铜),来源,一口价在售件数',...points.map(([t,low,median,qty])=>[fullTime(t),trendId,low,sources.get(t),qty??0].join(','))].join('\r\n');
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob(['\ufeff',csv],{type:'text/csv;charset=utf-8'}));
    a.download=`goldvein-${trendId}-${last[0]}.csv`;a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  };
}

function drawHistory(points,hasMedian=false){
  const el=$('timePlot'), width=el.clientWidth;
  if(width<100)return;
  const left=72,right=width-16,top=17,bottom=194,base=268;
  const start=points[0][0],end=points.at(-1)[0];
  const values=(hasMedian?points.flatMap(r=>r.slice(1,3)):points.map(r=>r[1])).filter(v=>v!=null);
  const hi=values.length?Math.max(...values):1,lo=values.length?Math.min(...values):0;
  const padding=(hi-lo)*.12||hi*.05;
  const ceiling=hi+padding,floor=Math.max(0,lo-padding);
  const maxUnits=Math.max(1,...points.map(r=>r[3]||0));
  const x=t=>start===end?(left+right)/2:left+11+(t-start)/(end-start)*(right-left-22);
  const y=p=>bottom-(p-floor)/(ceiling-floor)*(bottom-top);
  const barWidth=Math.max(1,Math.min(22,(right-left)/points.length*.55));
  const priceLabel=p=>p>=1e7?count(p/10000)+'金':p>=10000?gold(Math.round(p))+'金':count(p)+'铜';
  const ticks=start===end?[start]:Array.from({length:width>=740?5:width>=460?3:2},(_,i)=>i);
  const labels=ticks.map((_,i)=>{
    const t=ticks.length===1?start:start+i*(end-start)/(ticks.length-1);
    const time=fmt(t,end-start<3600);
    return `<text y="291" x="${x(t)}" text-anchor="${ticks.length===1?'middle':i===0?'start':i===ticks.length-1?'end':'middle'}">${width<350&&ticks.length>1&&end-start<3600?time.slice(6):time}</text>`;
  }).join('');
  const drawLine=(col,c)=>{
    let path='',dots='';
    points.forEach((r,i)=>{
      if(r[col]==null)return;
      const cx=x(r[0]),cy=y(r[col]);
      path+=(points[i-1]?.[col]!=null?'L':'M')+cx+' '+cy;
      if(points.length<70||points[i-1]?.[col]==null||points[i+1]?.[col]==null)
        dots+=`<circle cx="${cx}" cy="${cy}" r="${points.length===1?5:3}" fill="${c}" stroke="#140f0b" stroke-width="1.5"/>`;
    });
    return `<path d="${path}" stroke="${c}" stroke-width="2" fill="none"/>${dots}`;
  };
  el.innerHTML=`<svg viewBox="0 0 ${width} 300" role="img" aria-label="${hasMedian?'最低价、按件数加权的中位价和在售件数':'最低价和在售件数'}">
    ${Array.from({length:5},(_,i)=>{
      const p=floor+(ceiling-floor)*i/4;
      return `<path stroke="#40301c" stroke-dasharray="3 5" d="M${left} ${y(p)}H${right}"/><text x="${left-9}" y="${y(p)+4}" text-anchor="end">${values.length?priceLabel(p):''}</text>`;
    }).join('')}
    <path stroke="#543f24" d="M${left} ${base}H${right}M${left} 216H${right}"/>
    <text x="${left-9}" y="231" text-anchor="end">${count(maxUnits)}</text><text x="${left-9}" y="267" text-anchor="end">0 件</text>
    ${points.map(([t,,,n])=>{const h=n?Math.max(1,n/maxUnits*42):0;return `<rect fill="#b87838" opacity=".8" x="${x(t)-barWidth/2}" y="${base-h}" width="${barWidth}" height="${h}" rx="2"/>`}).join('')}
    ${hasMedian?drawLine(2,'#3ee07b'):''}${drawLine(1,'#f5c84c')}${labels}
    <path id="cross" stroke="#d4b375" stroke-dasharray="3 4" opacity=".65"/></svg><div id="hoverQuote" hidden></div>`;
  const tip=$('hoverQuote'),cross=$('cross');
  let index=points.length-1;
  function inspect(i){
    index=Math.max(0,Math.min(i,points.length-1));
    const [t,l,m,n]=points[index],px=x(t);
    cross.setAttribute('d',`M${px} 2V${base}`);
    tip.innerHTML=`<b>${fullTime(t)}</b>${line('最低价',l==null?'—':exact(l))}${hasMedian?line('中位价',m==null?'—':exact(m)):''}${line('在售',count(n||0)+' 件')}`;
    tip.hidden=false;
    tip.style.left=Math.max(0,Math.min(width-tip.offsetWidth,px>width/2?px-tip.offsetWidth-12:px+12))+'px';
  }
  el.onpointermove=ev=>{
    const px=ev.clientX-el.getBoundingClientRect().left;
    inspect(points.reduce((best,r,i)=>Math.abs(x(r[0])-px)<Math.abs(x(points[best][0])-px)?i:best,0));
  };
  el.onfocus=()=>inspect(index);
  el.onpointerleave=el.onblur=()=>{tip.hidden=true;cross.removeAttribute('d')};
  el.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();inspect(index+(e.key==='ArrowLeft'?-1:1))}};
}
