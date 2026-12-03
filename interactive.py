"""interactive.py - the market report as a web page: hover (or tap) any item name to see its hour-by-hour
price for the last 7 days, with the number of listings; move along the line to read each hour. Click to pin it.
Horde AH 113 (WoW Forever, US, PvP) data only - the same data as the one-page report."""
import json
import os
import re
from collections import defaultdict

import report as R

JS = r"""
// search box inside a section: hide rows/tables that don't match
document.querySelectorAll('.hgf input').forEach(inp=>{
  const sec=inp.closest('section'), rows=[...sec.querySelectorAll('table.g tbody tr')];
  rows.forEach(r=>{r._t=[...r.cells].map(c=>{const k=c.cloneNode(true);k.querySelectorAll('.rct,script,svg').forEach(e=>e.remove());return k.textContent}).join(' ').toLowerCase()});
  inp.addEventListener('input',()=>{
    const q=inp.value.trim().toLowerCase();
    let grp=null, gs=false;
    const hdr=r=>r.classList.contains('grp');
    rows.forEach(r=>{
      if(r._h===undefined){let t=r.closest('table'),e=t.previousElementSibling;while(e&&e.tagName!=='H3'&&e.tagName!=='TABLE')e=e.previousElementSibling;r._h=e&&e.tagName==='H3'?e.textContent.toLowerCase():''}
      if(q&&r._h.includes(q)){r.style.display='';gs=true;if(hdr(r)){if(grp)grp.style.display=gs?'':'none';grp=r;r._gm=true}return;}
      if(hdr(r)){if(grp)grp.style.display=gs?'':'none'; grp=r; gs=!q||r._t.includes(q); r._gm=gs; return;}
      const ok=!q||r._t.includes(q)||(grp&&grp._gm);
      r.style.display=ok?'':'none'; if(ok)gs=true;
    });
    if(grp)grp.style.display=gs?'':'none';
    sec.querySelectorAll('table.g').forEach(t=>{
      const any=[...t.tBodies[0].rows].some(r=>r.style.display!=='none'&&!hdr(r));
      t.style.display=any?'':'none';
      for(let e=t.previousElementSibling;e&&e.tagName!=='TABLE'&&!e.classList.contains('sh')&&!e.classList.contains('hgf');e=e.previousElementSibling)e.style.display=any?'':'none';
    });
  });
});

const D = JSON.parse(document.getElementById('series').textContent);
const RC = JSON.parse((document.getElementById('rcinfo')||{}).textContent||'{}');
function rcBtn(iid){const id=String(iid).replace(/^lk/,''), wh=`<a class="whb" href="https://www.wowhead.com/forever/item=${id}" target="_blank" rel="noopener">Wowhead</a>`;
  return `<div class="hbw">${wh}${rcInner(id)}</div>`}
function rcInner(id){const r=RC[id]; if(!r)return '';
  const row=(k,v)=>v?`<div><span class="mut">${k}</span> ${v}</div>`:'';
  return `<div class="rcw"><button type="button" class="rcb">${r.w}</button><div class="rct"><b>${r.n}</b>`+
    row('Profession',r.prof+(r.sk?' ('+r.sk+')':''))+row('Where',r.src)+row('On AH',r.bop?(r.ah?r.ah+' &middot; ':'')+'<span class="mut">Binds on pickup - you must get it yourself</span>':r.ah)+row('Needs',r.mats)+row('Mats cost now',r.cost)+row('Cooldown',r.cd)+`</div></div>`}
const TT = JSON.parse((document.getElementById('ttinfo')||{}).textContent||'{}');
const QC={POOR:'#9d9d9d',COMMON:'#e6e9ee',UNCOMMON:'#1eff00',RARE:'#0070dd',EPIC:'#a335ee',LEGENDARY:'#ff8000'};
function ttBox(iid){const x=TT[String(iid).replace(/^lk/,'')]; if(!x||!x[1].length)return '';
  return '<div class="ttb">'+x[1].map(([s,c])=>`<div class="${c}">${s.replace(/</g,'&lt;')}</div>`).join('')+'</div>'}
function qName(iid,name){const x=TT[String(iid).replace(/^lk/,'')]; return x?`<b style="color:${QC[x[0]]||'#e6e9ee'}">${name}</b>`:`<b>${name}</b>`}
function rcWire(el){const w=el.querySelector('.rcw'); if(!w)return;
  const fit=()=>{const t=w.querySelector('.rct'); t.style.right=''; t.style.width='';
    let c=w.parentElement; while(c&&c!==document.body&&getComputedStyle(c).overflowX==='visible')c=c.parentElement;
    const b=(c&&c!==document.body?c:document.documentElement).getBoundingClientRect(), L=Math.max(b.left,0)+8, R=Math.min(b.right,innerWidth)-8;
    const k=(t.getBoundingClientRect().width/t.offsetWidth)||1;   // page zoom on phones (.wrap zoom)
    t.style.width=Math.min(290,(R-L)/k)+'px'; const r=t.getBoundingClientRect();
    if(r.left<L)t.style.right=(-(L-r.left)/k)+'px'; else if(r.right>R)t.style.right=((r.right-R)/k)+'px'};
  w.addEventListener('mouseenter',fit);
  w.querySelector('.rcb').addEventListener('click',e=>{e.stopPropagation(); fit(); w.classList.toggle('open')})}
const pop = document.getElementById('pop');
let pinned = null;
function money(c){c=Math.round(c);const g=Math.floor(c/10000),s=Math.floor(c%10000/100),k=c%100;
  return g?`${g}g ${String(s).padStart(2,'0')}s`:s?`${s}s ${String(k).padStart(2,'0')}c`:`${k}c`}
function fmt(t){return new Date(t*1000).toLocaleString('en-US', {timeZone:'America/Phoenix',weekday:'short',hour:'numeric',minute:'2-digit',hour12:true})+' PST'}
let RNG='all';
const RNGS=[['all','All time',0],['1m','1M',30],['10d','10D',10],['1w','1W',7],['1d','1D',1]];
function gsc(c){c=Math.round(c);const g=Math.floor(c/10000),s=Math.floor(c%10000/100),k=c%100;return (g?g+'g ':'')+(g||s?s+'s ':'')+k+'c'}
function ladderHtml(ld){if(!ld||!ld[1]||!ld[1].length)return '';
  let r=''; for(let i=0;i<ld[1].length;i+=2)r+=`<tr data-p="${ld[1][i]}" data-q="${ld[1][i+1]}"${i?'':' class="lo"'}><td>${gsc(ld[1][i])}</td><td class="r">${ld[1][i+1].toLocaleString()}</td></tr>`;
  const w=((document.querySelector('.when b')||{}).textContent||'').split(', ').pop();
  return `<div class="ldo"><div class="ldb"></div><div class="ldw"><div class="ldh"><span>${ld[0].toLocaleString()} available${w?`<br><span class="mut" style="font-weight:400">(as of ${w})</span>`:''}</span></div><table class="ld"><tbody>${r}</tbody></table></div></div>`}
document.addEventListener('click',e=>{if(e.target.closest&&e.target.closest('table.ld'))return;   // tap anywhere else closes the buy total
  document.querySelectorAll('.ldb').forEach(b=>b.innerHTML=''); document.querySelectorAll('table.ld tr.sel').forEach(x=>x.classList.remove('sel','end'))},true);
function draw(iid, name, el=pop){
  const d0 = D[iid]; if(!d0 || !d0.p.length){el.innerHTML=`${rcBtn(iid)}<div class="ph${RC[String(iid).replace(/^lk/,'')]?' hasrc':''}">${qName(iid,name)}</div>${ttBox(iid)}<div class="mut">never listed on the Horde PvP ruleset AH since we started tracking it</div>`;rcWire(el);return}
  const sp=(RNGS.find(r=>r[0]===RNG)||RNGS[0])[2]*86400, cut=d0.t[d0.t.length-1]-sp;
  let ix=d0.t.map((_,i)=>i); if(sp){ix=ix.filter(i=>d0.t[i]>=cut); if(!ix.length)ix=[d0.t.length-1]}
  const d={med:d0.med,now:d0.now,t0:sp?Math.max(d0.t0,cut):d0.t0,t:ix.map(i=>d0.t[i]),p:ix.map(i=>d0.p[i]),q:ix.map(i=>d0.q[i])};
  const big=el!==pop&&el.clientWidth>=760, LDW=d0.ld&&d0.ld[1]&&d0.ld[1].length?(big?130:88):0, avail=(el===pop?innerWidth-44:el.clientWidth)-LDW, narrow=avail<560;   // phones: draw at real size (readable text, taller)
  const W=narrow?Math.max(220,Math.floor(avail)):big?Math.min(900,Math.floor(avail)):560,H=narrow?250:big?300:210,   // PC search chart: real size, not stretched
       L=narrow?44:52,Rt=narrow?8:12,T=12,B=30, t0=d.t0, t1=d.t[d.t.length-1];
  const lo=Math.min(...d.p), hi=Math.max(...d.p), pad=(hi-lo)*.08||hi*.05;
  const y0=Math.max(0,lo-pad), y1=hi+pad, X=t=>L+(t-t0)/(Math.max(1,t1-t0))*(W-L-Rt), Y=p=>T+(1-(p-y0)/(y1-y0))*(H-T-B);
  let grid='', days='';
  for(let k=0;k<=3;k++){const v=y0+(y1-y0)*k/3; grid+=`<line x1="${L}" x2="${W-Rt}" y1="${Y(v)}" y2="${Y(v)}" class="gl"/><text x="${L-5}" y="${Y(v)+3}" class="ax" text-anchor="end">${money(v)}</text>`}
  const dd=new Date(t0*1000); dd.setHours(24,0,0,0);
  const nd=Math.ceil((t1-t0)/86400), st=Math.max(1,Math.ceil(nd/Math.max(2,Math.min(7,Math.floor((W-L)/(nd>10?38:62)))))); let di=0;
  if(t1-t0<=2*86400){const hh=new Date(t0*1000); hh.setMinutes(0,0,0); let h0=hh/1000+3600; const stp=(t1-t0)<=86400?(narrow?8:4)*3600:(narrow?12:6)*3600;
    for(let t=Math.ceil(h0/stp)*stp;t<t1;t+=stp)days+=`<line x1="${X(t)}" x2="${X(t)}" y1="${T}" y2="${H-B}" class="dl"/><text x="${X(t)+3}" y="${H-B+13}" class="ax">${new Date(t*1000).toLocaleString('en-US',{timeZone:'America/Phoenix',weekday:'short',hour:'numeric',hour12:true})}</text>`}
  else for(let t=dd/1000;t<t1;t+=86400,di++){if(di%st)continue; days+=`<line x1="${X(t)}" x2="${X(t)}" y1="${T}" y2="${H-B}" class="dl"/><text x="${X(t)+3}" y="${H-B+13}" class="ax">${new Date(t*1000).toLocaleDateString('en-US', nd>10?{timeZone:'America/Phoenix',month:'numeric',day:'numeric'}:{timeZone:'America/Phoenix',weekday:'short',month:'numeric',day:'numeric'})}</text>`}
  const med=d.med, path=d.t.map((t,i)=>`${i&&d.t[i-1]<t-43200?'M':i?'L':'M'}${X(t).toFixed(1)},${Y(d.p[i]).toFixed(1)}`).join('');
  el.innerHTML=`${rcBtn(iid)}<div class="ph${RC[String(iid).replace(/^lk/,'')]?' hasrc':''}">${qName(iid,name)}<span>now <b>${money(d.now||d.p[d.p.length-1])}</b> &middot; usual ${money(med)} &middot; low <span class="dn">${money(lo)}</span> &middot; high <span class="up">${money(hi)}</span>${d0.l5?` &middot; last 5 sold avg <b>${money(d0.l5)}</b>`:''}</span></div>${ttBox(iid)}
  <div class="gwrap${big?' big':''}"><svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${grid}${days}
   <line x1="${L}" x2="${W-Rt}" y1="${Y(med)}" y2="${Y(med)}" class="md"/><text x="${W-Rt}" y="${Y(med)-3}" class="ax" text-anchor="end">usual</text>
   <path d="${path}" class="ln"/><g id="hv" style="display:none"><line id="hx" y1="${T}" y2="${H-B}" class="hx"/><circle id="hc" r="4" class="hc"/></g>
   <rect x="${L}" y="${T}" width="${W-L-Rt}" height="${H-T-B}" fill="transparent" id="hit"/></svg>${ladderHtml(d0.ld).replace('class="ldw"','class="ldw" style="max-height:'+H+'px"')}</div>
  <div class="tip" id="tip">move along the line to read each hour${el!==pop?'':pinned?' &middot; click the name again or press Esc to close':' &middot; click the name to pin'}</div>
  <div class="rng">${RNGS.map(r=>`<button type="button" data-r="${r[0]}" class="${r[0]===RNG?'on':''}">${r[1]}</button>`).join('')}</div><div class="lkslot">${lkStats(iid)}</div>`;
  if(!LK)loadLK().then(()=>{const sl=el.querySelector('.lkslot'); if(sl&&!sl.innerHTML)sl.innerHTML=lkStats(iid)});
  el.querySelectorAll('.rng button').forEach(b=>b.addEventListener('click',e=>{e.stopPropagation(); RNG=b.dataset.r; draw(iid,name,el)}));
  rcWire(el);
  el.querySelectorAll('table.ld tr').forEach((tr,k,all)=>tr.addEventListener('click',e=>{e.stopPropagation();
    const b=el.querySelector('.ldb'), on=tr.classList.contains('end');
    all.forEach(x=>x.classList.remove('sel','end')); if(on){b.innerHTML='';return}
    let c=0,q=0; for(let j=0;j<=k;j++){const x=all[j]; x.classList.add('sel'); c+=(+x.dataset.p)*(+x.dataset.q); q+=+x.dataset.q}
    tr.classList.add('end'); const g=Math.floor(c/10000);
    b.innerHTML=`<span class="mut" style="font-weight:400">buy ${q.toLocaleString()}</span><br>${g?g.toLocaleString()+'g ':''}${g||c>=100?Math.floor(c%10000/100)+'s ':''}${c%100}c`}));
  const hit=el.querySelector('#hit'), hv=el.querySelector('#hv'), tip=el.querySelector('#tip'), svg=el.querySelector('svg');
  hit.addEventListener('mousemove',e=>{const r=svg.getBoundingClientRect(), x=(e.clientX-r.left)*W/r.width;
    let i=0,b=1e18; d.t.forEach((t,j)=>{const q=Math.abs(X(t)-x); if(q<b){b=q;i=j}});
    hv.style.display=''; el.querySelector('#hx').setAttribute('x1',X(d.t[i])); el.querySelector('#hx').setAttribute('x2',X(d.t[i]));
    const c=el.querySelector('#hc'); c.setAttribute('cx',X(d.t[i])); c.setAttribute('cy',Y(d.p[i]));
    const vs=d.p[i]/med-1;
    tip.innerHTML=`<b>${fmt(d.t[i])}</b> &middot; ${money(d.p[i])} <span class="${vs>=.03?'up':vs<=-.03?'dn':'mut'}">(${vs>=0?'+':''}${Math.round(vs*100)}% vs usual)</span> &middot; ${d.q[i].toLocaleString()} listed`});
  hit.addEventListener('mouseleave',()=>{hv.style.display='none'});
}
function place(td){const r=td.getBoundingClientRect(), w=pop.offsetWidth, h=pop.offsetHeight;
  let x=r.right+10, y=r.top-20; if(x+w>innerWidth-8)x=Math.max(8,r.left-w-10); if(x<8)x=8;
  if(y+h>innerHeight-8)y=innerHeight-h-8; if(y<8)y=8; pop.style.left=x+'px'; pop.style.top=y+'px'}
function show(td){draw(td.dataset.iid, td.childNodes[0].textContent.trim()); pop.style.display='block'; place(td)}
document.querySelectorAll('[data-iid]').forEach(td=>{
  td.addEventListener('mouseenter',()=>{if(!pinned)show(td)});
  td.addEventListener('mouseleave',e=>{if(!pinned&&!pop.contains(e.relatedTarget))pop.style.display='none'});
  td.addEventListener('click',()=>{if(pinned===td){pinned=null;pop.style.display='none'}else{pinned=td;show(td)}});
});
pop.addEventListener('mouseleave',e=>{if(!pinned&&!(e.relatedTarget&&e.relatedTarget.dataset&&e.relatedTarget.dataset.iid))pop.style.display='none'});
document.addEventListener('keydown',e=>{if(e.key==='Escape'){pinned=null;pop.style.display='none'}});
document.addEventListener('click',e=>{if(pinned&&!pop.contains(e.target)&&!e.target.closest('[data-iid]')){pinned=null;pop.style.display='none'}});
// each section becomes a beveled picture tile; tap it to open that section's tables
const ART={'AH Deviation Watchlist':['🔄','#2f81f7','#0b2a5e'],'AH Most Active':['📈','#2ea043','#0b3318'],
  'AH Manipulation':['🕵️','#a371f7','#2a1556'],'Profession Cooldowns':['⏳','#e3b341','#4a3205'],
  'Raid consumables':['🐉','#f85149','#4a0d0c'],'Cooking':['🍖','#f0883e','#4a2208'],'Campfires':['🔥','#ff7b27','#4a1d05'],'Enchant Price Check':['✨','#a371f7','#2a1650'],'Gnomes & Goblins':['⚙️','#3fb950','#0d3318'],'Top crafts':['⚒️','#8b949e','#1c2128'],'1-150, 150-300 Profession Kits':['🧰','#39c5cf','#0b3a3e'],"Likely all you’ll use this for":['🔍','#58a6ff','#102a4c'],'Far Away Recipes & Items':['⚗️','#56d4dd','#0b3a3e'],'Durotar Supply and Logistics':['📦','#e3b341','#4a3205'],'Azeroth Commerce Authority':['📦','#e3b341','#4a3205'],"Hammy's Plays":['🎯','#3fb950','#0d3a1a']};
// button order (search stays first)
const ORDER=['AH Most Active','Raid consumables','Durotar Supply and Logistics','Azeroth Commerce Authority','Top crafts','Enchant Price Check','Profession Cooldowns','1-150, 150-300 Profession Kits','Cooking','Campfires','Gnomes & Goblins',
  'Far Away Recipes & Items','AH Deviation Watchlist','AH Manipulation',"Hammy's Plays"];
(()=>{const secs=[...document.querySelectorAll('.wrap > section')], nm=s=>((s.querySelector(':scope > .sh h2')||{}).textContent||'').trim();
  let at=secs.find(s=>nm(s).startsWith('Likely all')); if(!at)return;
  ORDER.forEach(n=>{const s=secs.find(x=>nm(x)===n); if(s){at.after(s); at=s}})})();
let openSet=[]; try{openSet=JSON.parse(localStorage.getItem('open')||'[]')}catch(e){}
// big sections: a floating Collapse button once the open section's title bar scrolls off screen
function addCollapse(sec,t,c1,c2){const b=document.createElement('button'); b.type='button'; b.className='cfab'; b.textContent='Collapse';
  b.style.setProperty('--c1',c1); b.style.setProperty('--c2',c2); document.body.appendChild(b);
  const upd=()=>{const r=sec.getBoundingClientRect(), h=innerHeight;   // as soon as the section's title bar is off screen
    b.classList.toggle('on', sec.classList.contains('open') && t.getBoundingClientRect().bottom < 0 && r.bottom > h*.6)};
  addEventListener('scroll',upd,{passive:true}); addEventListener('resize',upd);
  b.addEventListener('click',()=>{b.classList.remove('on'); scrollTo({top:scrollY+t.getBoundingClientRect().top-10}); t.click()});
  t.addEventListener('click',()=>setTimeout(upd,450));
  const bb=document.createElement('button'); bb.type='button'; bb.className='cbot'; bb.textContent='Collapse';   // always-there button at the bottom
  bb.style.setProperty('--c1',c1); bb.style.setProperty('--c2',c2);
  bb.addEventListener('click',()=>{scrollTo({top:scrollY+t.getBoundingClientRect().top-10}); t.click()}); sec.querySelector(':scope > .sb').appendChild(bb)}
document.querySelectorAll('.wrap > section').forEach(sec=>{
  const sh=sec.querySelector(':scope > .sh'); if(!sh)return;
  const name=sh.querySelector('h2').textContent.trim(), tag=(sh.querySelector('.tag')||{}).textContent||'';
  const [icon,c1,c2]=ART[name]||['📊','#58a6ff','#0d2d5e'];
  const body=document.createElement('div'); body.className='sb';
  while(sh.nextSibling)body.appendChild(sh.nextSibling);
  const t=document.createElement('button'); t.className='tile'; t.type='button';
  t.style.setProperty('--c1',c1); t.style.setProperty('--c2',c2);
  t.innerHTML=`<span class="bg">${icon}</span><span class="ic">${icon}</span><span class="tt">${name}</span>${name==='Raid consumables'&&tag?`<span class="tg">${tag}</span>`:''}<span class="chev">&#9662;</span>`;
  sh.replaceWith(t); sec.appendChild(body); sec.classList.add('card');
  // group labels (Drops, Quests, a cooldown's name...) stay on screen when the table is swiped sideways
  body.querySelectorAll('tr.grp > td').forEach(td=>{const g=document.createElement('span');g.className='grl';while(td.firstChild)g.appendChild(td.firstChild);td.appendChild(g)});
  if(openSet.includes(name)){sec.classList.add('open');body.style.height='auto'}
  if(['Far Away Recipes & Items','Durotar Supply and Logistics','Azeroth Commerce Authority','1-150, 150-300 Profession Kits','Gnomes & Goblins'].includes(name))addCollapse(sec,t,c1,c2);
  t.addEventListener('click',()=>{
    t.classList.remove('flash'); void t.offsetWidth; t.classList.add('flash');   // quick flash on press
    const opening=!sec.classList.contains('open');
    body.style.height=(opening?0:body.scrollHeight)+'px';
    if(opening)sec.classList.add('open');
    requestAnimationFrame(()=>requestAnimationFrame(()=>{body.style.height=(opening?body.scrollHeight:0)+'px'}));
    body.addEventListener('transitionend',function done(e){if(e.target!==body||e.propertyName!=='height')return;body.removeEventListener('transitionend',done);
      if(opening)body.style.height='auto';else sec.classList.remove('open')});
    setTimeout(()=>{try{const o=[...document.querySelectorAll('section.card.open .tt')].map(x=>x.textContent);localStorage.setItem('open',JSON.stringify(o))}catch(e){}},450)});
});
// Item Lookup: search every named AH 113 item and draw its full price history (data loads on first use)
let LK=null, LKP=null;
function loadLK(){ if(!LKP) LKP=fetch('lookup.json?v='+Date.now()).then(r=>r.json()).then(j=>{LK=j;
    LK.list=Object.entries(j.n).map(([id,n])=>[id,n,n.toLowerCase()]); LK.cxs=new Set(j.cx||[]); const st=document.getElementById('lkst'); if(st)st.textContent=LK.list.length.toLocaleString()+' items ('+Object.keys(j.s).length.toLocaleString()+' seen listed)';});
  return LKP }
function lkSrc(iid){const k=String(iid).replace(/^lk/,''), v=LK&&LK.src&&LK.src[k], c=LK&&LK.bc&&LK.bc[k]; return v||c?`<div class="lksrc">${v?`<span><b>Source:</b> ${v}</span>`:''}${c?`<span><b>Best craft:</b> ${c}</span>`:''}</div>`:''}
function lkStats(iid){const v=LK&&LK.st&&LK.st[String(iid).replace(/^lk/,'')]; if(!v)return lkSrc(iid);
  const h=['Last sold (highest)','Cheapest now','Listed','Listed/day (7d avg)','Sold/day (7d avg)','Listed today','Sold today'];
  return `<div class="lkst"><table class="g"><thead><tr>${h.map(x=>`<th class="r">${x}</th>`).join('')}</tr></thead><tbody><tr>${v.slice(0,7).map(x=>`<td class="r">${x}</td>`).join('')}</tr></tbody></table></div>`+lkSrc(iid)}
function lkShow(id,name){
  if(LK.rc&&LK.rc[id])RC[id]=LK.rc[id]; if(LK.tt&&LK.tt[id])TT[id]=LK.tt[id];
  if(!LK.s[id]){const el=document.getElementById('lkchart'); el.innerHTML=rcBtn(id)+'<div class="sub'+(RC[id]?' hasrc':'')+'">'+qName(id,name)+'</div>'+ttBox(id)+((LK.cx||[]).includes(+id)?'<div class="cxw">&#9888; Not WoW Forever data: this name is from Blizzard&rsquo;s Classic Era item list. It is missing from the WoW Forever item list and has never been seen on the Horde PvP ruleset AH, so it may not exist in WoW Forever.</div>':'<div class="mut">Not listed on the Horde PvP ruleset AH since we started tracking it (gear from Nov 23, 2026). It can be sold on the AH - nobody has posted one yet.</div>'); rcWire(el);
    document.getElementById('lkres').innerHTML=''; document.getElementById('lkq').value=name; return}
  const s=LK.s[id], h0=LK.h0, t=s.h.map(x=>(h0+x)*3600+((LK.mi||{})[x]||0)), last=t[t.length-1];
  const wk=s.p.filter((p,i)=>t[i]>=last-7*86400).sort((a,b)=>a-b);
  D['lk'+id]={t0:t[0],t,p:s.p,q:s.q,med:wk[Math.floor(wk.length/2)]||s.p[0],now:s.p[s.p.length-1],l5:(LK.l5||{})[id],ld:(LK.ld||{})[id]};
  {const c=document.getElementById('lkchart'),w=document.querySelector('.wrap');c.style.zoom=1/((w&&parseFloat(getComputedStyle(w).zoom))||1);}   // same size as the pop-up chart (undo the phone page zoom)
  draw('lk'+id, name+(LK.g.includes(+id)?' <span class="mut">(gear - lowest buyout)</span>':''), document.getElementById('lkchart'));
  document.getElementById('lkres').innerHTML=''; document.getElementById('lkq').value=name;
}
const lkq=document.getElementById('lkq');
if(lkq){
  lkq.addEventListener('focus',loadLK);
  lkq.addEventListener('input',async()=>{await loadLK(); const q=lkq.value.trim().toLowerCase(), box=document.getElementById('lkres');
    if(q.length<2){box.innerHTML='';return}
    const ws=q.replace(/[^a-z0-9' ]/g,' ').split(' ').filter(Boolean), sc=x=>ws.filter(w=>x[2].includes(w)).length;
    let hits=LK.list.filter(x=>sc(x)==ws.length);   // every word, any order, punctuation ignored
    if(!hits.length&&ws.length>1)hits=LK.list.filter(x=>sc(x)>=ws.length-1);   // forgive one extra/misspelled word
    hits=hits.sort((a,b)=>(LK.cxs.has(+a[0])-LK.cxs.has(+b[0]))||(b[2].includes(q)-a[2].includes(q))||(b[2].startsWith(q)-a[2].startsWith(q))||(sc(b)-sc(a))||a[1].length-b[1].length).slice(0,12);
    box.innerHTML=hits.length?hits.map(([id,n])=>`<button type="button" data-lk="${id}"${LK.cxs.has(+id)?' class="cx"':''}>${n}</button>`).join(''):'<span class="mut">no item by that name</span>'});
  document.getElementById('lkres').addEventListener('click',e=>{const b=e.target.closest('[data-lk]'); if(b)lkShow(b.dataset.lk,b.textContent)});
  lkq.addEventListener('keydown',e=>{if(e.key==='Enter'){const b=document.querySelector('#lkres [data-lk]'); if(b)lkShow(b.dataset.lk,b.textContent)}});
}
"""

CSS = """
.cxw{margin:5px 0;padding:6px 8px;border:2px solid #f0883e;border-radius:6px;background:#3d1d05;color:#ffb877;font-weight:700;font-size:11px;line-height:1.4}
#lkres button.cx::after{content:" \\26A0 Classic list";color:#f0883e;font-size:.85em;font-weight:700}
.ttb{background:#0b0e12;border:1px solid #3a424d;border-radius:6px;padding:5px 8px;margin:5px 0;font-size:11px;line-height:1.4;max-width:540px}
.ttb .g{color:#1eff00}.ttb .m{color:#8b949e}.ttb .y{color:#ffd100}
.lk{padding:4px 2px}
.lk input{width:100%;box-sizing:border-box;padding:7px 9px;border-radius:7px;border:1px solid #3a424d;background:#0b0e12;color:#e6e9ee;font:inherit;font-size:12px}
.lk input:focus{outline:none;border-color:#58a6ff;box-shadow:0 0 0 2px rgba(88,166,255,.25)}
#lkres{display:flex;flex-wrap:wrap;gap:4px;margin:6px 0}
#lkres button{background:#1a1f26;color:#e6e9ee;border:1px solid #2a3038;border-radius:12px;padding:2px 8px;font:inherit;font-size:10px;cursor:pointer}
#lkres button:hover{border-color:#58a6ff;color:#58a6ff}
#lkchart svg{display:block;max-width:100%;height:auto;margin-top:6px}
#lkchart .ph{display:flex;flex-direction:column;gap:2px}

section.card{margin:0 0 8px}
.tile{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;width:100%;min-height:62px;
 padding:6px 34px;border:0;border-radius:10px;cursor:pointer;overflow:hidden;color:#fff;font:inherit;text-align:center;
 background:linear-gradient(150deg,var(--c1),var(--c2) 75%);
 box-shadow:inset 0 1px 0 rgba(255,255,255,.35),inset 0 -2px 0 rgba(0,0,0,.35),inset 1px 0 0 rgba(255,255,255,.12),0 3px 8px rgba(0,0,0,.5);
 transition:transform .08s,box-shadow .08s,filter .15s}
.tile:hover{filter:brightness(1.12)}
.tile:active{transform:translateY(1px);box-shadow:inset 0 2px 5px rgba(0,0,0,.45),0 1px 2px rgba(0,0,0,.4)}
.tile .bg{position:absolute;right:-6px;bottom:-14px;font-size:64px;opacity:.18;transform:rotate(-12deg);pointer-events:none}
.tile .ic{font-size:20px;line-height:1.1}
.tile .tt{font-size:15px;font-weight:800;letter-spacing:.02em;text-shadow:0 1px 2px rgba(0,0,0,.6)}
.tile .tg{font-size:9px;opacity:.85;margin-top:1px}
.tile .chev{position:absolute;right:12px;top:50%;transform:translateY(-50%);font-size:12px;opacity:.8;transition:transform .2s}
section.card.open .tile .chev{transform:translateY(-50%) rotate(180deg)}
section.card .sb{height:0;overflow-x:auto;overflow-y:hidden;-webkit-overflow-scrolling:touch;overscroll-behavior-x:contain;opacity:0;transition:height .35s ease,opacity .3s ease}
section.card.open .sb{opacity:1}
section.card .cols{display:block}
section.card .g.lv{table-layout:auto;width:100%}section.card .g.lv th{width:auto!important}
section.card .g.lv td{white-space:nowrap;vertical-align:top;padding:3px 4px}section.card .g.lv td:nth-child(2){white-space:normal;width:100%}
section.card .g .mats{white-space:nowrap}
section.card .sb .g td.nm{position:sticky;left:0;z-index:1;background:var(--bg);box-shadow:4px 0 6px -4px rgba(0,0,0,.8)}
section.card .sb>*:first-child{margin-top:6px}
section.card .sb section{display:contents}
section.card .sb tr.grp td .grl{position:sticky;left:6px;display:inline-block;max-width:calc(100vw - 48px);white-space:normal}
section.card .sb h3,section.card .sb .cgn,section.card .sb .fn,section.card .sb .sh{position:sticky;left:0;max-width:calc(100vw - 32px);box-sizing:border-box}
.tile::after{content:"";position:absolute;inset:0;background:#fff;opacity:0;pointer-events:none}
.tile.flash::after{animation:flash .45s ease-out}
@keyframes flash{0%{opacity:.55}100%{opacity:0}}

body{padding:18px}
.wrap{max-width:1500px;margin:0 auto}
[data-iid]{cursor:pointer;text-decoration:underline dotted #7d8692;text-underline-offset:2px}
[data-iid]:hover{color:#58a6ff}
#lkchart{position:relative;font:12px/1.4 "Segoe UI",system-ui,sans-serif;-webkit-text-size-adjust:100%;text-size-adjust:100%}#lkchart *{-webkit-text-size-adjust:100%;text-size-adjust:100%}#pop .ph,#lkchart .sub,#lkchart .ph{padding-right:92px}#pop .ph.hasrc,#lkchart .sub.hasrc,#lkchart .ph.hasrc{padding-right:170px}
.lkst{overflow-x:auto;margin-top:10px}.lkst table{width:100%}.lksrc{margin-top:8px;line-height:1.45;white-space:normal;color:var(--mut);display:flex;justify-content:space-between;gap:6px 18px;flex-wrap:wrap}.lksrc>span:last-child:not(:first-child){text-align:right}.lksrc b{color:inherit}
.gwrap{display:flex;gap:8px;align-items:flex-start}.gwrap svg{flex:0 1 auto;min-width:0}.gwrap.big table.ld,.gwrap.big .ldh{font-size:12px}.gwrap.big table.ld td{padding:2px 6px}.gwrap.big .ldb{font-size:12px}
.ldw{flex:0 0 auto;margin-top:6px;max-height:210px;overflow-y:auto;border:1px solid #2e3640;border-radius:4px;background:#0d1117}
.ldh{position:sticky;top:0;background:#1c2128;color:#e3b341;font-weight:700;font-size:9px;padding:2px 4px;text-align:right;white-space:nowrap}
table.ld{border-collapse:collapse;font-size:9px;white-space:nowrap;width:100%}table.ld td{padding:1px 3px;border-top:1px solid #1c2128;color:#e6e9ee}
table.ld td.r{text-align:right;color:#aab2bd}table.ld tr.lo td{background:#5a4a0c;color:#ffd100}table.ld tr{cursor:pointer}table.ld tr.sel td{background:#1f3a5c;color:#e6e9ee}table.ld tr.lo.sel td{background:#2b5486;color:#ffd100}table.ld tr.end td{box-shadow:inset 0 -2px 0 #58a6ff}.ldo{position:relative;flex:0 0 auto}.ldb{position:absolute;right:calc(100% + 4px);top:6px;z-index:2;background:#1c2128;border:1px solid #58a6ff;border-radius:4px;padding:2px 5px;font-size:9px;font-weight:700;color:#58a6ff;white-space:nowrap;text-align:right;pointer-events:none}.ldb:empty{display:none}
.hbw{position:absolute;top:8px;right:10px;z-index:3;display:flex;gap:6px;align-items:flex-start}.rcw{position:relative}
.whb{display:inline-block;font:700 11px/1 "Segoe UI",system-ui,sans-serif;letter-spacing:.03em;color:#ffd100;text-decoration:none;padding:5px 11px;border-radius:5px;
 border:1px solid #8a7414;background:linear-gradient(180deg,#2e2a1a 0%,#1f1c12 55%,#16140d 100%);
 box-shadow:inset 0 1px 0 rgba(255,209,0,.22),inset 0 -2px 0 rgba(0,0,0,.4),0 2px 4px rgba(0,0,0,.45);text-shadow:0 1px 0 rgba(0,0,0,.6)}
.whb:hover{filter:brightness(1.25);border-color:#ffd100}.whb:active{transform:translateY(1px);box-shadow:inset 0 2px 4px rgba(0,0,0,.4)}
.rcb{font:700 11px/1 "Segoe UI",system-ui,sans-serif;letter-spacing:.03em;color:#0b1a2e;cursor:pointer;padding:5px 11px;border-radius:5px;
 border:1px solid #2f81f7;background:linear-gradient(180deg,#8cc4ff 0%,#58a6ff 55%,#3b8ae6 100%);
 box-shadow:inset 0 1px 0 rgba(255,255,255,.55),inset 0 -2px 0 rgba(0,0,0,.25),0 2px 4px rgba(0,0,0,.45);text-shadow:0 1px 0 rgba(255,255,255,.35)}
.rcb:active{transform:translateY(1px);box-shadow:inset 0 2px 4px rgba(0,0,0,.4)}
.rct{position:absolute;right:0;top:calc(100% + 6px);width:290px;max-width:calc(100vw - 40px);background:#0f1d33;border:1px solid #58a6ff;
 border-radius:6px;padding:8px 10px;font:12px/1.45 "Segoe UI",system-ui,sans-serif;color:#e6e9ee;box-shadow:0 8px 24px rgba(0,0,0,.6);
 opacity:0;transform:translateY(-8px);max-height:0;overflow:hidden;pointer-events:none;transition:opacity .2s ease,transform .25s ease,max-height .3s ease}
.rct div{margin-top:3px}.rcw:hover .rct,.rcw.open .rct{opacity:1;transform:translateY(0);max-height:70vh;overflow-y:auto;pointer-events:auto}
#pop{position:fixed;display:none;max-height:calc(100vh - 16px);overflow-y:auto;z-index:9;background:#161b22;border:1px solid #3a424d;color:#e6e9ee;border-radius:8px;
 box-shadow:0 8px 28px rgba(0,0,0,.6);padding:10px 12px;font:12px/1.4 "Segoe UI",system-ui,sans-serif;max-width:calc(100vw - 16px)}
#pop svg,#lkchart svg{display:block;max-width:100%;height:auto;margin-top:6px}.cfab{position:fixed;left:50%;bottom:18px;z-index:8;transform:translate(-50%,20px);opacity:0;pointer-events:none;transition:opacity .2s,transform .2s;font:800 14px/1 'Segoe UI',system-ui,sans-serif;letter-spacing:.04em;color:#fff;cursor:pointer;padding:10px 22px;border-radius:6px;border:1px solid var(--c1);background:linear-gradient(180deg,var(--c1),var(--c2));text-shadow:0 1px 2px rgba(0,0,0,.6);box-shadow:inset 0 1px 0 rgba(255,255,255,.4),inset 0 -2px 0 rgba(0,0,0,.35),0 4px 14px rgba(0,0,0,.6)}.cbot{display:block;margin:14px auto 4px;font:800 13px/1 'Segoe UI',system-ui,sans-serif;letter-spacing:.04em;color:#fff;cursor:pointer;padding:9px 20px;border-radius:6px;border:1px solid var(--c1);background:linear-gradient(180deg,var(--c1),var(--c2));text-shadow:0 1px 2px rgba(0,0,0,.6);box-shadow:inset 0 1px 0 rgba(255,255,255,.4),inset 0 -2px 0 rgba(0,0,0,.35)}.cfab.on{opacity:1;transform:translate(-50%,0);pointer-events:auto}.cfab:active{transform:translate(-50%,1px)}.rng{display:flex;justify-content:center;gap:6px;margin-top:8px}.rng button{font:700 11px/1 'Segoe UI',system-ui,sans-serif;padding:5px 12px;border-radius:3px;cursor:pointer;color:#c9d1d9;background:linear-gradient(#253246,#151d2a);border:1px solid #2d3b52;box-shadow:inset 0 1px 0 rgba(255,255,255,.14),inset 0 -1px 0 rgba(0,0,0,.55),0 1px 2px rgba(0,0,0,.5)}.rng button:hover{border-color:#58a6ff;color:#fff}.rng button.on{color:#fff;background:linear-gradient(#4c9cf0,#1f64c4);border-color:#58a6ff;box-shadow:inset 0 1px 0 rgba(255,255,255,.35),inset 0 -1px 0 rgba(0,0,0,.35),0 1px 2px rgba(0,0,0,.5)}
#pop .ph,#lkchart .ph{display:flex;flex-direction:column;gap:2px}#pop .ph b:first-child,#lkchart .ph b:first-child{font-size:14px}
#pop .ph span,#lkchart .ph span{color:#aab2bd}
#pop .gl,#lkchart .gl{stroke:#232a33}#pop .dl,#lkchart .dl{stroke:#2e3640;stroke-dasharray:2 3}#pop .md,#lkchart .md{stroke:#7d8692;stroke-dasharray:4 3}
#pop .ax,#lkchart .ax{font-size:10px;fill:#7d8692}
#pop .ln,#lkchart .ln{fill:none;stroke:#58a6ff;stroke-width:2;stroke-linejoin:round}
#pop .hx,#lkchart .hx{stroke:#e6e9ee;stroke-width:1}#pop .hc,#lkchart .hc{fill:#58a6ff;stroke:#161b22;stroke-width:2}
#pop .tip,#lkchart .tip{margin-top:4px;color:#aab2bd;min-height:17px}
.hint{color:#aab2bd;margin:0 0 6px;font:12px "Segoe UI",system-ui,sans-serif}
"""


def archived_rows(iids, before):
    """Hourly rows from the permanent monthly archive files in archive/ (if downloaded), older than the working file."""
    import glob
    import sqlite3
    out = {}
    if not iids:
        return out
    q = ",".join("?" * len(iids))
    for db in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "archive", f"ah{R.AH}-*.sqlite"))):
        try:
            con = sqlite3.connect(db)
            seen = {}
            for t in ("snap", "allsnap"):
                for ts, iid, fl, qty, sold in con.execute(
                        f"SELECT ts, item_id, CASE WHEN qty < 20 AND min_unit > 0 THEN min_unit ELSE floor END, qty, sold_est "
                        f"FROM {t} WHERE ts < ? AND item_id IN ({q})", (before, *iids)):
                    seen[(iid, ts)] = (ts, fl, qty, sold)
            con.close()
            for (iid, _), r in seen.items():
                out.setdefault(iid, []).append(r)
        except sqlite3.Error:
            pass
    for v in out.values():
        v.sort()
    return out


def _noname(m, i):
    n = m.name(i)
    return n.isdigit() or n.startswith("item ")


LADDER_ROWS = 25


def ladders():
    """{item id: [units listed in total, [price, units, price, units, ...]]} - every price on the AH right now,
    cheapest first (like the in-game list), from the latest scan's auctions (prev_all / prev_gear files)."""
    here = os.path.dirname(os.path.abspath(__file__))
    by = {}
    for f, per_unit in ((f"prev_all_{R.AH}.json", True), (f"prev_gear_{R.AH}.json", False)):
        try:
            for v in json.load(open(os.path.join(here, f), encoding="utf-8")).values():
                iid, q, _, price = v[0], v[1] or 1, v[2], v[3]
                if not price:
                    continue
                unit = price if per_unit else round(price / q)
                d = by.setdefault(iid, {})
                d[unit] = d.get(unit, 0) + q
        except (OSError, ValueError, IndexError, TypeError) as e:
            print("price ladder skipped:", f, e)
    out = {}
    for iid, d in by.items():
        flat = []
        for unit in sorted(d)[:LADDER_ROWS]:
            flat += [int(unit), int(d[unit])]
        out[iid] = [int(sum(d.values())), flat]
    return out


def last5(m, ids):
    """{item id: average price of the last 5 units sold} from hourly sales (units sold, lowest and highest price paid
    that hour), newest first, last 14 days. Each unit is priced at the middle of its hour's range."""
    out = {}
    try:
        import sqlite3
        con = sqlite3.connect(os.path.join(os.path.dirname(os.path.abspath(__file__)), f"ah_{R.AH}.sqlite"))
        sold = {}
        for ts, i, hi, lo, q in con.execute("SELECT ts, item_id, hi, lo, qty FROM sales WHERE ts >= ? ORDER BY ts DESC", (m.last - 14 * 86400,)):
            if i in ids and q and hi:
                sold.setdefault(i, []).append(((hi + (lo or hi)) / 2, q))
        con.close()
        for i, v in sold.items():
            left, tot = 5, 0
            for p_, q in v:
                k = min(left, q)
                tot += p_ * k
                left -= k
                if not left:
                    break
            if left < 5:
                out[i] = tot / (5 - left)
    except Exception as e:
        print("last-5 average skipped:", e)
    return out



def item_sources(m, O, ids, rinfo=None):
    """{item id: 'where it comes from'} for the chart pop-ups - WoW Forever data only: Wowhead Forever recipe sources,
    New in Forever sources, vendors, crafts, and the mob drops read for Farm Spots."""
    import wowhead_src
    wh = wowhead_src.load()
    try:
        util = {u["id"]: u["src"] for u in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "utility_items.json"), encoding="utf-8")) if u.get("src")}
    except (OSError, ValueError):
        util = {}
    crafted = defaultdict(set)
    for r in m.recipes:
        if r.get("item_id"):
            crafted[r["item_id"]].add(r["prof"])
    drops = defaultdict(list)
    try:
        fd = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "farm_drops.json"), encoding="utf-8"))
        for name, cls, boss, loc, lo, hi, kills, dl in fd["npcs"].values():
            for i, c, st in dl:
                drops[i].append((c / kills, name, fd["zones"].get(str(loc), "")))
    except (OSError, ValueError, KeyError):
        pass
    out = {}
    for i in ids:
        parts = []
        if i in wh:
            parts.append(R.esc(wh[i][1]))
        if i in util:
            parts.append(R.esc(util[i]))
        if crafted.get(i):
            parts.append("Crafted: " + R.esc(", ".join(sorted(crafted[i]))))
            ri = (rinfo or {}).get(i)
            if ri and ri.get("src") and "database yet" not in ri["src"]:   # how you learn it (already HTML-escaped)
                parts.append(f"{ri['w']}: {ri['src']}")
        vp = O.vendor_price(i)
        if vp:
            parts.append(R.esc(f"Sold by vendors for {O.sm(max(1, round(vp)))}"))
        if drops.get(i):
            best = sorted(drops[i], reverse=True)[:3]
            parts.append(R.esc("Drops from: " + ", ".join(f"{n} ({z}) {pc * 100:.2g}%" if z else f"{n} {pc * 100:.2g}%" for pc, n, z in best)))
        if parts:
            out[i] = " &middot; ".join(parts)
    return out


def write_lookup(m, path):
    """lookup.json for the search tile: every named item's hourly price (archive + working file).
    {"h0": first hour, "n": {id: name}, "g": [gear ids], "s": {id: {"h": hour offsets, "p": prices, "q": listed}}}"""
    named = {i for i in set(m.rows_long) if not _noname(m, i)}
    old = archived_rows(sorted(named), min((v[0][0] for v in m.rows_long.values() if v), default=m.last))
    series, real = {}, {}   # real: hour -> seconds past the hour of that hour's snapshot (shared by every item)
    for i in named:
        hrs = {}
        for ts, p, q, *_ in old.get(i, []) + m.rows_long.get(i, []):
            if p:
                b = bz(ts)   # Blizzard's snapshot time
                hrs[b // 3600] = (p, q)
                real[b // 3600] = max(real.get(b // 3600, 0), b % 3600)
        if hrs:
            series[i] = hrs
    gear = {}
    try:   # gear / one-off items: lowest buyout each hour
        for ts, i, mn, n in m.con.execute("SELECT ts, item_id, min_buyout, auctions FROM gearsnap WHERE ts >= ?", (m.t0_long,)):
            if i in series or not mn or _noname(m, i):
                continue
            b = bz(ts)
            gear.setdefault(i, {})[b // 3600] = (mn, n)
            real.setdefault(b // 3600, b % 3600)
    except Exception:
        pass
    series.update(gear)
    h0 = min(min(v) for v in series.values())
    out = {"h0": h0, "n": {i: m.name(i) for i in series}, "g": sorted(gear), "s": {},
           "mi": {h - h0: sec for h, sec in real.items() if h >= h0}}
    try:   # every tradeable weapon / armor / recipe in the game, so items nobody has listed yet still turn up
        for k, n in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog.json"), encoding="utf-8")).items():
            if int(k) not in series:
                out["n"][int(k)] = n
    except (OSError, ValueError):
        pass
    try:   # BoE weapons / armor only in Blizzard's Classic Era item list (missing from the Forever list) - flagged in search
        cx = []
        for k, n in json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog_classic.json"), encoding="utf-8")).items():
            if int(k) not in series and int(k) not in out["n"]:
                out["n"][int(k)] = n
                cx.append(int(k))
        out["cx"] = cx
    except (OSError, ValueError):
        pass
    try:
        import tooltips
        cxs = set(out.get("cx", []))
        gearish = [i for i in out["n"] if i not in cxs and ((m.items.get(int(i)) or {}).get("cls") in ("Armor", "Weapon") or int(i) in gear or i not in series)]
        c = tooltips.fetch(gearish, 400)   # fills in ~400 more each run until every item is cached
        out["tt"] = {i: c[str(i)] for i in out["n"] if c.get(str(i)) and c[str(i)][1]}
    except Exception as e:
        print("lookup tooltips skipped:", e)
    try:
        info = recipe_info(m)
        out["rc"] = {i: info[i] for i in out["n"] if i in info}
    except Exception as e:
        print("lookup recipe buttons skipped:", e)
    try:   # [last sold (highest), cheapest now, listed, listed/day, sold/day, listed today, sold today, vendor] - preformatted
        import onepage as O
        l5 = last5(m, set(series))
        out["l5"] = {i: round(v) for i, v in l5.items()}
        st = {}
        for i in series:
            ls = O.last_sold(m, i)
            now, q = m.ah(i)
            if not now:
                now, q = m.gear_now(i)
            ld, sd, lt, td, vp = O.listed_day(m, i), O.sold_day(m, i), O.listed_today(m, i), O.sold_today(m, i), O.vendor_price(i)
            st[i] = [f"{O.sm(ls[1])} <span class=mut>{O.ago(ls[0], m.last)}</span>" if ls else "-",
                     O.sm(now) if now else "-", f"{q:,}" if q else "-",
                     f"{ld:,.0f}" if ld is not None else "-", f"{sd:,.0f}" if sd is not None else "-",
                     f"{lt:,.0f}" if lt is not None else "-", f"{td:,.0f}" if td is not None else "-", O.sm(max(1, round(vp))) if vp else "-"]
        out["st"] = st
        out["src"] = item_sources(m, O, series, locals().get("info"))
        bc = {}   # most profitable craft each item goes into (Top crafts rules)
        for c in O.craft_candidates(m):
            for rid, _, q in c["reagents"]:
                if rid in series and (rid not in bc or bc[rid][0] < c["profit"]):
                    bc[rid] = (c["profit"], c["oid"], c["prof"])
        out["bc"] = {i: f'{R.esc(m.name(o))} <span class=mut>({R.esc(pr)})</span> <b class=up>+{O.sm(p)}</b> <span class=mut>per craft</span>'
                     for i, (p, o, pr) in bc.items()}
        lad = ladders()
        out["ld"] = {i: lad[i] for i in series if i in lad}
    except Exception as e:
        print("lookup stats skipped:", e)
    for i, hrs in series.items():
        hs = sorted(hrs)
        out["s"][i] = {"h": [h - h0 for h in hs], "p": [int(hrs[h][0]) for h in hs], "q": [int(hrs[h][1] or 0) for h in hs]}
    json.dump(out, open(path, "w", encoding="utf-8"), separators=(",", ":"))
    return path


RECIPE_WORDS = ("Recipe", "Formula", "Pattern", "Plans", "Schematic", "Manual", "Blueprint")


def recipe_info(m):
    """{crafted item id: recipe button data} - which recipe/formula teaches it, where to get it, its AH price.
    Classic recipes: recipe_sources.json; Forever recipes: forever_recipes.json (+ DSL camp vendor list)."""
    import csv
    here = os.path.dirname(os.path.abspath(__file__))
    ld = lambda n: json.load(open(os.path.join(here, n), encoding="utf-8"))
    out = {}

    def split(name):
        for w in RECIPE_WORDS:
            if name.startswith(w + ": "):
                return w, name[len(w) + 2:]
        return "Recipe", name

    def ah(rid):
        now = m.ah(rid)[0] or m.gear_now(rid)[0]
        if now:
            return f"{R.money(now) if hasattr(R, 'money') else now} listed now"
        hist = m.series(rid) or m.series(rid, gear=True)
        if hist:
            h = max(0, round((m.last - hist[-1][0]) / 3600))
            return f"last seen {h // 24}d ago" if h >= 48 else f"last seen {h}h ago"
        return f"not seen on the {R.FACTION} PvP ruleset AH yet"

    try:
        dslv = {r["recipe"].lower(): r for r in csv.DictReader(open(os.path.join(here, "dsl_vendor.csv"), encoding="utf-8"), delimiter="|")}
    except OSError:
        dslv = {}
    KIND = {"drop": "Drops from: ", "quest": "Quest reward: ", "far": "Vendor: ", "city": "Vendor: ", "rep": "Reputation vendor: ",
            "alliance": "Alliance only - buy it on the AH. "}
    for rid, r in ld(R.fdata("recipe_sources.json")).items():
        w, nm = split(r["name"])
        oid = m.name_id.get(nm.lower())
        if oid and oid not in out:
            out[oid] = dict(w=w, n=R.esc(r["name"]), prof=r["prof"], sk=r.get("skill"),
                            src=R.esc(KIND.get(r["kind"], "") + r["where"]), ah=ah(int(rid)), bop=False)
    try:
        import wowhead_src
        wh = wowhead_src.load()
    except Exception:
        wh = {}
    for rid, r in ld("forever_recipes.json").items():
        w, nm = split(r["name"])
        oid = r.get("out") or m.name_id.get(nm.lower())
        if not oid or oid in out:
            continue
        v = dslv.get(nm.lower())
        whs = wh.get(int(rid))
        camp = ("Azeroth Commerce Authority camp (the Alliance version of Durotar Supply and Logistics)" if R.FACTION == "Alliance"
                else "Durotar Supply and Logistics camp (The Barrens, outside the Crossroads west gate)")
        src = (f"{camp}: {v['standing']}, "
               f"{v['favor']} Merchant&rsquo;s Favor") if v else (R.esc(whs[1]) if whs else "New in Forever - source not documented yet")
        out[oid] = dict(w=w, n=R.esc(r["name"]), prof=r["prof"], sk=r.get("skill"), src=src, ah=ah(int(rid)), bop=bool(r.get("bop")))
    try:   # Forever camping recipes (blueprints), checked by hand on Wowhead Forever
        for k, v in ld("camp_recipes.json").items():
            if k.isdigit() and int(k) not in out:
                rs = m.by_out.get(int(k)) or [{}]
                out[int(k)] = dict(w=v["w"], n=R.esc(v["n"]), prof=v.get("prof") or rs[0].get("prof", "Cooking"), sk=v.get("sk"), src=R.esc(v["src"]),
                                   ah=ah(v["rid"]) if v.get("rid") else "", bop=False)
    except (OSError, ValueError):
        pass
    for oid, rs in m.by_out.items():   # any other craft taught by a recipe item we know by name
        if oid in out:
            continue
        nm = m.name(oid)
        for w in RECIPE_WORDS:
            rid = m.name_id.get(f"{w.lower()}: {nm.lower()}")
            if rid:
                out[oid] = dict(w=w, n=R.esc(f"{w}: {nm}"), prof=rs[0]["prof"], sk=None,
                                src="Where it comes from isn&rsquo;t in our database yet", ah=ah(rid), bop=False)
                break
    try:
        trainer = {int(k): v for k, v in ld("trainer_crafts.json").items()}   # crafted item id -> trainer skill
    except (OSError, ValueError):
        trainer = {}
    for oid, rs in m.by_out.items():   # no recipe item: trainer-taught, or a Forever recipe we can't place yet
        r = rs[0]
        if oid in out or str(r.get("category") or "").upper() == "SEASON OF DISCOVERY" or oid >= 190000:
            continue
        if oid in trainer:
            out[oid] = dict(w="Recipe", n=R.esc(r["name"]), prof=r["prof"], sk=trainer[oid] or None,
                            src=f"Taught by any {R.esc(r['prof'])} trainer - no recipe to buy", ah="", bop=False)
        else:
            out[oid] = dict(w="Recipe", n=R.esc(r["name"]), prof=r["prof"], sk=None,
                            src="Where to learn it isn&rsquo;t in our database yet", ah="", bop=False)
    cds = {}
    try:
        for r in csv.DictReader(open(os.path.join(here, "recipes.csv"), encoding="utf-8")):
            h = float(r.get("cooldown_hours") or 0)
            if h > 0:
                cds[r["output"].strip().lower()] = h
    except (OSError, KeyError, ValueError):
        pass
    for oid, x in out.items():   # what one craft needs, priced now
        rs = m.by_out.get(oid)
        if not rs:
            continue
        r = rs[0]
        parts = []
        for iid, n, q in r["reagents"]:
            c, _ = m.cost(iid, r["prof"])
            parts.append(f"{q:g} {R.esc(n)}" + (f" <span class=mut>({R.money(c * q)})</span>" if c else ""))
        x["mats"] = ", ".join(parts) + (f" &rarr; makes {r['qty']:g}" if (r.get("qty") or 1) > 1 else "")
        tot = m.recipe_cost(r)
        x["cost"] = R.money(tot) if tot else None
        h = cds.get(m.name(oid).lower())
        if h:
            x["cd"] = f"{h:g} hours (about {round(h / 24, 1):g} days)" if h >= 24 else f"{h:g} hours"
    return out


# faction tabs (top right): each auction house on the US PvP ruleset is its own page
PAGES = {"113": "index.html", "116": "blackwater.html", "110": "alliance.html"}
LOOKUP = {"113": "lookup.json", "116": "lookup_blackwater.json", "110": "lookup_alliance.json"}
TAB_STYLE = {"113": ("Horde", "#da3633", "#4a0d0c"), "116": ("Blackwater", "#2ea043", "#0d3a1a"),
             "110": ("Alliance", "#1f6feb", "#102a4c")}
TREASURE_CSS = (".tt-wrap{position:relative;overflow:hidden;text-align:center;padding:8px 0 0;margin:2px 0 6px}"
                ".ttext{position:relative;z-index:1;display:block;width:100%;max-width:640px;height:auto;margin:0 auto -29px}"
                ".tpile{position:relative;z-index:2;height:52px;pointer-events:none}"
                ".tpile svg{position:absolute;bottom:0;filter:drop-shadow(0 2px 1px rgba(0,0,0,.6))}.tpile svg.bk{bottom:14px}.tpile svg.sd{bottom:var(--b)}.tpile svg.bk2{bottom:26px}.tpile svg.mo{display:none}"
                ".tcoin{position:absolute;z-index:3;shape-rendering:crispEdges;filter:drop-shadow(0 1px 1px rgba(0,0,0,.6))}"
                "@media(max-width:600px){.ttext{margin-bottom:2px}.tpile{height:26px}.tpile svg{transform:scale(.5);transform-origin:bottom center}"
                ".tpile svg.bk{bottom:7px}.tpile svg.sd{bottom:calc(var(--b) * .3)}.tpile svg.bk2{bottom:13px}.tcoin{transform:scale(.6)}.tpile svg.mo{display:block;bottom:var(--b)}.tpile svg.sd,.tpile svg.mo{z-index:1}.tpile svg.fr{z-index:2}}")

PX = {"o": "#3b2306", "s": "#d99a00", "d": "#a86b00", "t": "#ffd21f", "h": "#fff6a0", "r": "#e8a800"}


def _px_coin(cv, cx, ty, rx, ry, t):
    """paint one thick pixel-art coin (top face at ty) onto canvas dict {(x, y): colour key}"""
    inside = lambda x, y, cy, ax, ay: ((x - cx) / ax) ** 2 + ((y - cy) / ay) ** 2 <= 1.0
    xs, ys = range(int(cx - rx - 2), int(cx + rx + 3)), range(int(ty - ry - 2), int(ty + ry + t + 3))
    for x in xs:
        for y in ys:
            if any(inside(x, y, ty + k, rx + 1, ry + 1) for k in range(t + 1)):
                cv[(x, y)] = "o"
    for x in xs:
        for y in ys:
            if any(inside(x, y, ty + k, rx, ry) for k in range(1, t + 1)) and not inside(x, y, ty, rx + .3, ry + .3):
                cv[(x, y)] = "d" if y >= ty + t else "s"
    for x in xs:
        for y in ys:
            if inside(x, y, ty, rx, ry):
                cv[(x, y)] = "o" if not inside(x, y, ty, rx - 1, ry - .9) else (
                    "r" if not inside(x, y, ty, rx - 2.4, ry - 1.4) or inside(x, y, ty, rx - 3.6, ry - 2) is False and False else "t")
    for x in xs:   # inner ring + highlight
        for y in ys:
            if inside(x, y, ty, rx - 2.4, ry - 1.4) and not inside(x, y, ty, rx - 3.5, ry - 2.1):
                cv[(x, y)] = "r"
            if inside(x, y, ty - ry * .35, rx * .45, ry * .3) and x < cx:
                cv[(x, y)] = "h"


def _px_svg(cv, sym_id):
    xs = [x for x, _ in cv]; ys = [y for _, y in cv]
    x0, y0 = min(xs), min(ys)
    w, h = max(xs) - x0 + 1, max(ys) - y0 + 1
    rects = []
    for y in range(y0, y0 + h):   # run-length per row
        x = x0
        while x < x0 + w:
            c = cv.get((x, y))
            if not c:
                x += 1
                continue
            e = x
            while cv.get((e + 1, y)) == c:
                e += 1
            rects.append(f'<rect x="{x - x0}" y="{y - y0}" width="{e - x + 1}" height="1" fill="{PX[c]}"/>')
            x = e + 1
    return f'<symbol id="{sym_id}" viewBox="0 0 {w} {h}" shape-rendering="crispEdges">{"".join(rects)}</symbol>', w, h


def _px_cluster(stacks):
    """stacks: [(cx, base_y, n_coins)] back to front; a tilted coin can sit on top of the tallest"""
    cv = {}
    for cx, by, n in stacks:
        for i in range(n):
            _px_coin(cv, cx, by - i * 4, 7, 3, 3)
    return cv


def _px_face():
    cv = {}
    inside = lambda x, y, r: (x - 7) ** 2 + (y - 7) ** 2 <= r * r
    for x in range(15):
        for y in range(15):
            if inside(x, y, 7.4):
                cv[(x, y)] = "o"
            if inside(x, y, 6.3):
                cv[(x, y)] = "t"
            if inside(x, y, 4.6) and not inside(x, y, 3.5):
                cv[(x, y)] = "r"
            if inside(x, y, 6.3) and not inside(x, y, 5.4) and x + y > 15:
                cv[(x, y)] = "s"
            if (x - 4.5) ** 2 + (y - 4) ** 2 <= 2.2:
                cv[(x, y)] = "h"
    return cv


PX_CLUSTERS = (
    [(10, 22, 3), (22, 18, 4), (16, 26, 2), (28, 26, 3)],
    [(9, 20, 4), (20, 24, 3)],
    [(12, 24, 5), (24, 24, 2)],
    [(9, 24, 2), (19, 20, 5), (30, 24, 3), (20, 28, 1)],
    [(12, 22, 3)],
)
_SYMS, PX_SIZE = [], {}
for _i, _st in enumerate(PX_CLUSTERS):
    _sym, _w, _h = _px_svg(_px_cluster(_st), f"tpc{_i}")
    _SYMS.append(_sym); PX_SIZE[f"tpc{_i}"] = (_w, _h)
_sym, _w, _h = _px_svg(_px_face(), "tcoin")
_SYMS.append(_sym)
PX_DEFS = "".join(_SYMS)


TREASURE_SVG = ('<svg style="position:absolute;width:0;height:0" aria-hidden="true"><defs>'
    '<radialGradient id="tgc" cx="40%" cy="35%" r="70%"><stop offset="0" stop-color="#fff9c4"/><stop offset=".35" stop-color="#ffe14d"/>'
    '<stop offset=".8" stop-color="#f2b409"/><stop offset="1" stop-color="#b57d06"/></radialGradient>'
    '<linearGradient id="tgs" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#9c6a05"/><stop offset=".3" stop-color="#ffd84a"/>'
    '<stop offset=".55" stop-color="#f0b00c"/><stop offset="1" stop-color="#8a5c04"/></linearGradient>'
    '<radialGradient id="tgl" cx="50%" cy="50%" r="50%"><stop offset="0" stop-color="#fff2a0" stop-opacity=".95"/>'
    '<stop offset=".5" stop-color="#ffd24a" stop-opacity=".45"/><stop offset="1" stop-color="#ffb800" stop-opacity="0"/></radialGradient>'
    '<linearGradient id="tred" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#a33a2a"/><stop offset="1" stop-color="#5e1a12"/></linearGradient>'
    '<linearGradient id="tredin" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5a1810"/><stop offset="1" stop-color="#8e2f22"/></linearGradient>'
    '<linearGradient id="tgm" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe08a"/><stop offset=".45" stop-color="#d99a2b"/>'
    '<stop offset="1" stop-color="#8a5a12"/></linearGradient>'
    '<linearGradient id="tir" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b9c0c8"/><stop offset="1" stop-color="#5d646c"/></linearGradient>'
    '<symbol id="tchest" viewBox="0 0 100 92">'
    '<ellipse cx="50" cy="38" rx="48" ry="26" fill="url(#tgl)"/>'
    '<path d="M16 40 L23 9 Q50 -3 77 9 L84 40 Z" fill="url(#tredin)" stroke="#5a3508" stroke-width="1.5"/>'
    '<path d="M26 12 L21 38 M38 7 L35 38 M50 5.5 V38 M62 7 L65 38 M74 12 L79 38" stroke="#3d0f0a" stroke-width="1" opacity=".55"/>'
    '<path d="M16 40 L23 9 Q50 -3 77 9 L84 40" fill="none" stroke="url(#tgm)" stroke-width="4.5" stroke-linejoin="round"/>'
    '<path d="M33 7.5 L30 40 M67 7.5 L70 40" stroke="url(#tgm)" stroke-width="4"/>'
    '<g fill="#5a3508"><circle cx="20.5" cy="22" r="1"/><circle cx="18.5" cy="33" r="1"/><circle cx="79.5" cy="22" r="1"/><circle cx="81.5" cy="33" r="1"/>'
    '<circle cx="50" cy="3.6" r="1"/><circle cx="36" cy="5.3" r="1"/><circle cx="64" cy="5.3" r="1"/></g>'
    '<g stroke="#a87405" stroke-width=".6">'
    + "".join(f'<ellipse cx="{x}" cy="{y}" rx="6.2" ry="2.6" fill="url(#tgc)" transform="rotate({r} {x} {y})"/>'
              f'<ellipse cx="{x}" cy="{y}" rx="3.8" ry="1.5" fill="none" stroke="#fff3a6" stroke-width=".5" transform="rotate({r} {x} {y})"/>'
              for x, y, r in (
        (38, 22, 8), (47, 20, 2), (57, 21, -9), (32, 28, 4), (42, 26, -7), (52, 25, 10), (62, 27, -3), (68, 30, 7),
        (25, 37, 12), (35, 34, -10), (45, 32, 6), (55, 32, -5), (65, 34, 9), (75, 37, -12),
        (20, 44, -8), (30, 41, 6), (40, 39, -4), (50, 38, 3), (60, 39, -6), (70, 41, 5), (80, 44, -3)))
    + '</g>'
    '<rect x="9" y="45" width="82" height="40" rx="2" fill="url(#tred)" stroke="#3b0e08" stroke-width="1.5"/>'
    '<path d="M10 55 H90 M10 65 H90 M10 75 H90" stroke="#3d0f0a" stroke-width="1" opacity=".6"/>'
    '<rect x="9" y="45" width="82" height="40" rx="2" fill="none" stroke="url(#tgm)" stroke-width="4.5"/>'
    '<rect x="6" y="41.5" width="88" height="7" rx="1.5" fill="url(#tgm)" stroke="#6b4208" stroke-width="1"/>'
    '<rect x="27" y="47" width="6" height="37" fill="url(#tgm)" stroke="#6b4208" stroke-width=".6"/>'
    '<rect x="67" y="47" width="6" height="37" fill="url(#tgm)" stroke="#6b4208" stroke-width=".6"/>'
    '<g fill="#5a3508">' + "".join(f'<circle cx="{x}" cy="{y}" r="1.1"/>' for x in (12, 30, 70, 88) for y in (52, 66, 80))
    + "".join(f'<circle cx="{x}" cy="45" r="1"/>' for x in (18, 42, 58, 82)) + '</g>'
    '<path d="M44.5 58 V53 Q50 46 55.5 53 V58" fill="none" stroke="url(#tir)" stroke-width="2.4"/>'
    '<rect x="42" y="57" width="16" height="15" rx="2.5" fill="url(#tir)" stroke="#2c3036" stroke-width="1"/>'
    '<circle cx="50" cy="63" r="1.8" fill="#1d2024"/><path d="M50 64 V68" stroke="#1d2024" stroke-width="1.6"/>'
    '</symbol>' + PX_DEFS + '</defs></svg>')


def coin_stack(n, seed, cls=""):
    """inline svg: a stack of n gold coins (slightly uneven, like a real pile)"""
    h = 6 + 4 * n
    parts = []
    for i in range(n):
        y = h - 6 - 4 * i
        dx = ((seed * 7 + i * 5) % 5 - 2) * .6
        parts.append(f'<rect x="{3 + dx:.1f}" y="{y:.1f}" width="20" height="4" fill="url(#tgs)" stroke="#5a3508" stroke-width=".6"/>'
                     f'<ellipse cx="{13 + dx:.1f}" cy="{y:.1f}" rx="10" ry="2.6" fill="url(#tgc)" stroke="#a87405" stroke-width=".6"/>'
                     f'<ellipse cx="{13 + dx:.1f}" cy="{y:.1f}" rx="6.4" ry="1.6" fill="none" stroke="#fff3a6" stroke-width=".5" opacity=".8"/>')
    c = f' class="{cls}"' if cls else ""
    return f'<svg{c} width="26" height="{h}" viewBox="0 0 26 {h}">{"".join(parts)}</svg>'


def coin_heap(seed, w=120, h=44, rows=6):
    """inline svg: a mound of loose gold coins, lying at angles"""
    import random
    rnd = random.Random(seed)
    parts = []
    for r in range(rows):
        n = max(2, int((rows - r) * 3.2))
        span = w * (1 - r / (rows + .5))
        y = h - 4 - r * (h - 10) / rows
        for k in range(n):
            x = (w - span) / 2 + span * (k + rnd.random() * .6) / n
            rx, ry, rot = 5.5 + rnd.random() * 1.5, 2 + rnd.random() * 1.6, rnd.uniform(-35, 35)
            parts.append(f'<g transform="rotate({rot:.0f} {x:.1f} {y:.1f})"><ellipse cx="{x:.1f}" cy="{y + 1.2:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="#8a5a12"/>'
                         f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="url(#tgc)" stroke="#a87405" stroke-width=".5"/>'
                         f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{rx * .62:.1f}" ry="{ry * .62:.1f}" fill="none" stroke="#fff3a6" stroke-width=".5" opacity=".85"/></g>')
    return f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMax meet">{"".join(parts)}</svg>'


def _loose():
    import random
    rnd = random.Random(7)
    out, spots = [], []
    while len(spots) < 22:
        x, y = rnd.uniform(0, 98), rnd.uniform(0, 7)
        if y > 7:   # loose coins stay in the band above the words
            continue
        spots.append((x, y, rnd.choice((8, 10, 11, 12, 13, 14)), rnd.randint(-40, 40)))
    return tuple(spots)


TITLE_SVG_COIN = ('<svg class="ttext" viewBox="0 0 1000 190" role="img" aria-label="Hammy\'s Toolchest">'
    '<defs><linearGradient id="ttg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe680"/><stop offset=".3" stop-color="#f2b409"/>'
    '<stop offset=".65" stop-color="#c98a06"/><stop offset="1" stop-color="#8a5c04"/></linearGradient>'
    '<pattern id="tts" width="8" height="7" patternUnits="userSpaceOnUse"><rect y="4" width="8" height="2" fill="#7a4f00" opacity=".45"/></pattern>'
    '<linearGradient id="ttsh" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".35"/><stop offset=".4" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>'
    '<g font-family="Ultra,Georgia,serif" font-size="168" text-anchor="middle" textLength="820" lengthAdjust="spacingAndGlyphs">'
    + "".join(f'<text x="500" y="{y}" textLength="820" lengthAdjust="spacingAndGlyphs" {a}>HAMMYS TOOLCHEST</text>' for y, a in (
        (160, 'fill="#3b2306" stroke="#3b2306" stroke-width="30" stroke-linejoin="round"'),      # 3D drop
        (154, 'fill="#3b2306" stroke="#3b2306" stroke-width="30" stroke-linejoin="round"'),
        (148, 'fill="#5a3508" stroke="#5a3508" stroke-width="30" stroke-linejoin="round"'),      # thick brown outline
        (148, 'fill="#f3dfae" stroke="#f3dfae" stroke-width="15" stroke-linejoin="round"'),      # cream ring
        (148, 'fill="url(#ttg)" stroke="#a86b00" stroke-width="3" stroke-linejoin="round"'),     # coin-gold face
        (148, 'fill="url(#tts)"'),                                                                # stripes
        (148, 'fill="url(#ttsh)"')))                                                              # top shine
    + '</g></svg>')



TITLE_SVG_TREASURE = ('<svg class="ttext" viewBox="0 0 1000 190" role="img" aria-label="Hammy\'s Toolchest">'
    '<defs><linearGradient id="tqg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff59a"/><stop offset=".35" stop-color="#ffd21a"/>'
    '<stop offset=".7" stop-color="#ffa600"/><stop offset="1" stop-color="#e86f00"/></linearGradient>'
    '<linearGradient id="tqr" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#a3201a"/><stop offset="1" stop-color="#5e0b0b"/></linearGradient>'
    '<linearGradient id="tqsh" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".5"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/></linearGradient></defs>'
    '<g font-family="Rakkas,Georgia,serif" font-size="168" text-anchor="middle">'
    + "".join(f'<text x="500" y="{y}" textLength="820" lengthAdjust="spacingAndGlyphs" {a}>HAMMYS TOOLCHEST</text>' for y, a in (
        [(166, 'fill="#2a0505" stroke="#2a0505" stroke-width="14" stroke-linejoin="round" opacity=".55"')]                    # soft shadow
        + [(148 + k, 'fill="url(#tqr)" stroke="#4a0808" stroke-width="10" stroke-linejoin="round"') for k in range(14, 0, -2)]  # deep red 3D block
        + [(148, 'fill="#7a1010" stroke="#4a0808" stroke-width="10" stroke-linejoin="round"'),                                 # dark red edge
           (148, 'fill="url(#tqg)" stroke="#ffe066" stroke-width="2" stroke-linejoin="round"'),                                # gold face, light rim
           (148, 'fill="url(#tqsh)"')]))                                                                                       # top shine
    + '</g></svg>')
TITLE_SVG = TITLE_SVG_TREASURE   # switch back to TITLE_SVG_COIN for the old logo


def treasure_html(title):
    """'HAMMY'S TOOLCHEST' in striped coin gold, sitting behind a pile of pixel-art coins (bottom of the words hidden)"""
    def use(sym, cls, style, scale=1.0):
        w, h = PX_SIZE.get(sym, (15, 15))
        return (f'<svg class="{cls}" style="{style}" width="{w * scale:.0f}" height="{h * scale:.0f}" viewBox="0 0 {w} {h}" aria-hidden="true">'
                f'<use href="#{sym}"/></svg>')
    coins = "".join(f'<svg class="tcoin" style="left:{x:.1f}%;top:{y:.1f}%;width:{z}px;height:{z}px" aria-hidden="true"><use href="#tcoin"/></svg>'
                    for x, y, z, t in COINS)
    pile = "".join(use(f"tpc{(i * 3 + 1) % 4}", "bk", f"left:{x}%", 1.35) for i, x in enumerate(PILE_BACK))
    pile += "".join(use(f"tpc{i % 4}", "fr", f"left:{x}%", 1.5) for i, x in enumerate(PILE_FRONT))
    for side in ("left", "right"):   # mounds rising up both ends so the words sit in the pile
        pile += "".join(use(sym, "sd", f"{side}:{x}%;--b:{b}px", sc) for x, b, sym, sc in SIDE_MOUND)
    # phone only: a higher middle row, and the side gaps filled solid
    pile = "".join(use(f"tpc{(i * 2) % 4}", "mo", f"left:{x + 3.2:.1f}%;--b:{b}px", 1.4) for b in (14, 22) for i, x in enumerate(PILE_BACK)) + pile
    import random
    rnd = random.Random(11)
    for side in ("left", "right"):   # scattered, not a grid: random spot, size and cluster, lower toward the middle
        spots = []
        while len(spots) < 16:
            x = rnd.uniform(-5, 15)
            b = rnd.uniform(3, max(4, 24 - x * 1.6))
            spots.append((b, x))
        pile += "".join(use(rnd.choice(("tpc0", "tpc1", "tpc2", "tpc3", "tpc4")), "mo", f"{side}:{x:.1f}%;--b:{b:.0f}px", rnd.uniform(1.25, 1.7))
                        for b, x in sorted(spots, reverse=True))
    return (f'<div class="tt-wrap"><h1 style="position:absolute;left:-9999px">{title}</h1>{TREASURE_SVG}{TITLE_SVG}'
            f'<div class="tpile" aria-hidden="true">{pile}</div></div>')


SIDE_MOUND = ((-3, 62, "tpc4", 1.3), (1, 52, "tpc1", 1.4), (-1, 40, "tpc0", 1.6), (4, 34, "tpc2", 1.5), (8, 24, "tpc3", 1.5),
              (0, 22, "tpc2", 1.7), (12, 14, "tpc1", 1.4), (5, 10, "tpc0", 1.6))
PILE_FRONT = tuple(round(i * 6.4 - 1, 1) for i in range(16))
PILE_BACK = tuple(round(2.2 + i * 6.4, 1) for i in range(15))
COINS = _loose()                                                                        # loose coins (left %, top %, px, tilt)
TABS_CSS = (".ftabs{display:flex;justify-content:flex-end;gap:6px;margin:0 0 6px}"
            ".ftabs a{font:700 12px/1 'Segoe UI',system-ui,sans-serif;padding:7px 14px;border-radius:7px;text-decoration:none;"
            "color:#e6e9ee;border:2px solid var(--c);background:var(--d);opacity:.55}"
            ".ftabs a.on{background:var(--c);opacity:1;box-shadow:0 0 0 2px rgba(255,255,255,.15)}.ftabs a:hover{opacity:1}"
            "@media(min-width:601px){.ftabs{justify-content:center}}")


def tabs():
    return ('<nav class="ftabs">' + "".join(
        f'<a href="{PAGES[ah]}" class="{"on" if ah == R.AH else ""}" style="--c:{c};--d:{d}">{n}</a>'
        for ah, (n, c, d) in TAB_STYLE.items()) + '</nav>')


BZ_SHIFT, BZ_FROM = 1796135400, 1796176541   # Dec 1 2026 7:30 AM PST: Blizzard moved from :26 to :04 posts; scans from BZ_FROM on carry Blizzard's time


def bz(ts):
    """Blizzard's snapshot time for a scan. Older scans were stamped when we fetched them: move them back to the
    Blizzard post they came from (:26 past before Dec 1 7:30 AM PST, :04 past after)."""
    if ts >= BZ_FROM:
        return ts
    m = 26 * 60 if ts < BZ_SHIFT else 4 * 60
    return ts - ((ts % 3600) - m) % 3600


def make(m, title, body, path):
    """Write the interactive web page for this report body next to the PDF."""
    data = {}
    iids = sorted({int(x) for x in re.findall(r'data-iid="(\d+)"', body)})
    old = archived_rows(iids, min((v[0][0] for v in m.rows_long.values() if v), default=m.last))
    for iid in iids:   # charts show the full history: archive + working file
        rows = old.get(iid, []) + m.rows_long.get(iid, [])
        if not rows:   # gear / one-off items live in the gear table: lowest buyout each hour
            rows = [(ts, p, q) for ts, p, q, *_ in m.gear.get(iid, []) if p]
        hours = {}
        for ts, p, q, *_ in rows:
            hours.setdefault(bz(ts) // 3600, []).append((p, q, bz(ts)))
        if not hours:
            continue
        t = sorted(hours)
        ps = [sorted(v[0] for v in hours[h])[len(hours[h]) // 2] for h in t]
        wk = [p for h, p in zip(t, ps) if h * 3600 >= m.last - 7 * 86400] or ps
        med = sorted(wk)[len(wk) // 2]   # the 'usual' line = the 7-day median, same as the report
        # drop one-hour listing gaps, but always keep the latest scan so "now" matches the report (a fresh spike is real)
        # only a lone one-hour blip is dropped; a move that lasts 2+ hours (a real rise or fall) stays on the chart
        ok = [0.4 * med <= p <= 2.5 * med for p in ps]
        keep = [i for i in range(len(ps) - 1)
                if ok[i] or (i and not ok[i - 1]) or (i + 1 < len(ps) and not ok[i + 1])] + [len(ps) - 1]
        now = m.ah(iid)[0] or m.gear_now(iid)[0] or ps[-1]    # same price the report shows (a lone silly ask is replaced by the usual price)
        data[iid] = {"t0": t[0] * 3600, "t": [hours[t[i]][-1][2] for i in keep],
                     "p": [ps[i] for i in keep[:-1]] + [now],
                     "q": [hours[t[i]][-1][1] for i in keep], "med": med, "now": now}
    for i, v in last5(m, set(data)).items():   # average of the last 5 units sold
        data[i]["l5"] = v
    for i, v in ladders().items():   # every price listed right now, cheapest first
        if i in data:
            data[i]["ld"] = v
    rc = {}
    try:
        info = recipe_info(m)
        rc = {i: info[i] for i in iids if i in info}
    except Exception as e:   # never break the page over the recipe button
        print("recipe button data skipped:", e)
    tt = {}
    try:   # weapon / armor tooltips (stats, abilities) for the items on the page
        import tooltips
        gear_ids = [i for i in iids if (m.items.get(i) or {}).get("cls") in ("Armor", "Weapon")]
        c = tooltips.fetch(gear_ids, 600)
        tt = {i: c[str(i)] for i in gear_ids if c.get(str(i)) and c[str(i)][1]}
    except Exception as e:
        print("tooltips skipped:", e)
    lookup = ('<section><div class="sh"><h2>Likely all you&rsquo;ll use this for</h2><span class="tag">search any item on the Horde PvP ruleset AH for its full price history</span></div>'
              '<div class="lk"><input id="lkq" type="search" placeholder="Type an item name, e.g. Black Lotus" autocomplete="off">'
              '<div class="mut" style="font-size:9px;margin-top:2px">every item ever listed on the Horde PvP ruleset AH, plus every tradeable weapon, armor piece and recipe (even ones that have never been listed) &middot; <span id="lkst">loads when you tap the box</span></div>'
              '<div id="lkres"></div><div id="lkchart"></div></div></section>')
    write_lookup(m, os.path.join(os.path.dirname(path), LOOKUP[R.AH]))
    if R.AH != "113":   # Alliance / Blackwater page: same text, that faction's AH
        lookup = lookup.replace("Horde PvP ruleset AH", f"{R.FACTION} PvP ruleset AH")
        body = body.replace("search any item on the Horde PvP ruleset AH", f"search any item on the {R.FACTION} PvP ruleset AH")
    body = body.replace("</header>", "</header>" + lookup, 1)   # search tile at the top
    h1 = re.search(r"<h1>(.*?)</h1>", body)   # title moves out of the header onto its own centered line
    if h1:
        body = body.replace(h1.group(0), "", 1)
    treasure = treasure_html(h1.group(1)) if h1 else ""
    import onepage
    page = (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
            '<link href="https://fonts.googleapis.com/css2?family=Ultra&family=Rakkas&display=swap" rel="stylesheet">'
            f'<title>{title}</title><style>{TREASURE_CSS}{onepage.CSS.replace("__ZOOM__", "1.55")}{CSS}{TABS_CSS}</style></head><body><div class="wrap">'
            f'{tabs()}{treasure}'
            f'<p class="hint" style="text-align:center">In development</p>'
            f'{body}</div><div id="pop"></div>'
            f'<script type="application/json" id="series">{json.dumps(data, separators=(",", ":"))}</script>'
            f'<script type="application/json" id="rcinfo">{json.dumps(rc, separators=(",", ":")).replace("</", "<"+chr(92)+"/")}</script>'
            f'<script type="application/json" id="ttinfo">{json.dumps(tt, separators=(",", ":")).replace("</", "<"+chr(92)+"/")}</script>'
            f'<script>{JS.replace("lookup.json?v=", LOOKUP[R.AH] + "?v=").replace("Horde PvP ruleset", R.FACTION + " PvP ruleset")}</script></body></html>')
    open(path, "w", encoding="utf-8").write(page)
    return path
