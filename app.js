"use strict";
const $ = (s, el=document) => el.querySelector(s);
const CATEGORIES = ["財報與資金流", "AI 資料中心建設", "各國金融體系", "重大政治人物與政策", "統計數據", "其他"];
const COLORS = { bull:"#b4552d", bear:"#5f7a52", neutral:"#a98a4b" };
const SHORT_CAT = {"財報與資金流":"財報資金","AI 資料中心建設":"資料中心","各國金融體系":"金融體系",
  "重大政治人物與政策":"政治政策","統計數據":"統計數據","其他":"其他"};
const shortCat = c => SHORT_CAT[c] || c;
const state = { data:null, sentiment:"all", category:"all", query:"", sort:"date-desc", shown:15, open:new Set() };

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt = (n, d=2) => (n>0?"+":"") + Number(n).toFixed(d);
const isPending = e => (e.rationale||"").includes("規則初評");  // 尚未判讀整理的新聞
const judged = events => events.filter(e=>!isPending(e));
const sentimentOf = score => score > 0.3 ? "bull" : score < -0.3 ? "bear" : "neutral";
const sentimentLabel = s => ({bull:"利多", bear:"利空", neutral:"中性"}[s]);
const avg = arr => arr.length ? arr.reduce((a,b)=>a+b,0)/arr.length : 0;
function verdict(score){
  if (score <= -2.5) return "整體明顯偏空";
  if (score <= -1) return "整體中性偏空";
  if (score < -0.3) return "整體略偏空";
  if (score <= 0.3) return "整體中性";
  if (score < 1) return "整體略偏多";
  if (score < 2.5) return "整體中性偏多";
  return "整體明顯偏多";
}

async function load(){
  try{
    const res = await fetch("data.json", {cache:"no-store"});
    if(!res.ok) throw new Error(res.status);
    state.data = await res.json();
    render();
  }catch(e){
    const a = $("#alert");
    a.hidden = false;
    a.textContent = "資料載入失敗，請重新整理頁面；若持續發生，代表 data.json 尚未更新完成。";
    $("#updatedChip").textContent = "資料載入失敗";
  }
}

function render(){
  const d = state.data, events = d.events || [];
  const paintChip = () => {
    const now = new Date(new Date().toLocaleString("en-US", {timeZone:"Asia/Taipei"}));
    const slots = [3,13,23,33,43,53];
    let h = now.getHours(), m = slots.find(x => x > now.getMinutes());
    if (m === undefined) { m = 3; h = (h + 1) % 24; }
    $("#updatedChip").textContent = `10分鐘更新一次・下次更新 ${String(h).padStart(2,"0")}:${String(m).padStart(2,"0")}`;
  };
  paintChip();
  setInterval(paintChip, 30000);
  $("#rangeLine").textContent = `近 5 天 AI 消息分析・${d.range?.start || ""} 至 ${d.range?.end || ""}・更新於 ${d.updated_at || ""}（台北時間）`;
  $("#headline").textContent = d.headline || "";
  renderMorning(d); renderRotation(d);
  renderGauge(events); renderDonut(events); renderCategories(events);
  renderTrend(events); renderTwHot(d); renderStance(d); renderMarkets(d);
  renderCategoryFilters(); renderEvents(); renderSectors(d); renderWatch(d);
}

function renderRotation(d){
  const sr=d.sector_rotation, sec=$("#rotation");
  if(!sr?.items?.length){ sec.hidden=true; return; }
  sec.hidden=false;
  $("#rotationDate").textContent=sr.date?`・${sr.date} 盤後`:"";
  $("#rotationNote").textContent=sr.source_label||"";
  $("#rotationVerdict").textContent=sr.verdict||"";
  const items=[...sr.items].sort((a,b)=>b.delta_pp-a.delta_pp);
  const shown=[...items.slice(0,10),...items.slice(-10).filter(x=>!items.slice(0,10).includes(x))];
  const max=Math.max(0.3,...shown.map(x=>Math.abs(x.delta_pp)));
  const row=x=>{
    const pos=x.delta_pp>0.02, neg=x.delta_pp<-0.02;
    const col=pos?COLORS.bull:neg?COLORS.bear:COLORS.neutral;
    const w=Math.max(1.5,Math.abs(x.delta_pp)/max*50);
    const bar=pos?`left:50%;width:${w}%`:`right:50%;width:${w}%`;
    const chg=x.chg_pct!=null?`指數 ${fmt(x.chg_pct)}%`:"";
    const val=x.value_yi!=null?`成交 ${x.value_yi}億`:"";
    return `<div class="rot-row" title="${esc(x.name)}：成交占比 ${x.share}%（前${sr.prev_days||5}日平均 ${x.avg_share}%）${val?"・"+val:""}">
      <span class="rot-name">${esc(x.name)}</span>
      <span class="rot-track"><i style="${bar};background:${col}"></i></span>
      <span class="rot-val" style="color:${col}">${fmt(x.delta_pp)}pp</span>
      <span class="rot-meta">${esc([chg,val].filter(Boolean).join("・"))}</span></div>`;
  };
  const inflow=shown.filter(x=>x.delta_pp>0.02), outflow=shown.filter(x=>x.delta_pp<-0.02);
  const mid=shown.filter(x=>Math.abs(x.delta_pp)<=0.02);
  $("#rotationChart").innerHTML=
    `<p class="rot-head bull-t">資金流入（占比上升）</p>`+inflow.map(row).join("")+
    (mid.length?`<p class="rot-head">變化不大</p>`+mid.map(row).join(""):"")+
    `<p class="rot-head bear-t">資金流出（占比下降）</p>`+outflow.map(row).join("");
}
function renderGauge(events){
  const score = avg(judged(events).map(e=>e.score));
  const pct = Math.max(0, Math.min(1, (score + 5) / 10));
  const angle = Math.PI * (1 - pct);
  const cx=170, cy=170, r=128;
  const x = cx + r*Math.cos(angle), y = cy - r*Math.sin(angle);
  const large = pct > .5 ? 1 : 0;
  const color = COLORS[sentimentOf(score)];
  $("#gauge").innerHTML = `
    <svg viewBox="0 0 340 198" width="340" aria-hidden="true">
      <path d="M ${cx-r} ${cy} A ${r} ${r} 0 0 1 ${cx+r} ${cy}" fill="none" stroke="#e9e0cd" stroke-width="26" stroke-linecap="round"/>
      <path d="M ${cx} ${cy-r} A ${r} ${r} 0 0 ${score<0?0:1} ${x.toFixed(1)} ${y.toFixed(1)}" fill="none" stroke="${color}" stroke-width="26" stroke-linecap="round"/>
      <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="13" fill="#fffdf8" stroke="${color}" stroke-width="6"/>
      <text x="${cx}" y="20" text-anchor="middle" fill="#7a7264" font-weight="700">0</text>
    </svg>
    <div class="scale"><span>−5 利空</span><span>+5 利多</span></div>
    <div class="score" style="color:${color}">${fmt(score)}</div>
    <div class="verdict">${verdict(score)}</div>`;
  const counts = countSentiments(events);
  $("#countChips").innerHTML =
    `<span class="all">共 ${events.length} 件事件</span><span class="bull">利多 ${counts.bull} 件</span>` +
    `<span class="bear">利空 ${counts.bear} 件</span><span class="neutral">中性 ${counts.neutral} 件</span>`;
}
function countSentiments(events){
  const c = {bull:0,bear:0,neutral:0};
  judged(events).forEach(e=>c[sentimentOf(e.score)]++);
  return c;
}
function renderDonut(events){
  const c = countSentiments(events), total = Math.max(1, events.length);
  const parts = [["bear",c.bear],["bull",c.bull],["neutral",c.neutral]];
  let acc = 0; const R=78, CIRC=2*Math.PI*R;
  const segs = parts.map(([k,v])=>{
    const frac=v/total, dash=frac*CIRC, off=-acc*CIRC; acc+=frac;
    return `<circle cx="100" cy="100" r="${R}" fill="none" stroke="${COLORS[k]}" stroke-width="30"
      stroke-dasharray="${dash.toFixed(1)} ${CIRC.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 100 100)"/>`;
  }).join("");
  $("#donut").innerHTML = `<svg viewBox="0 0 200 200" width="210" aria-hidden="true">${segs}
    <text x="100" y="100" text-anchor="middle" font-size="42" font-weight="900" fill="#2f2a24">${events.length}</text>
    <text x="100" y="128" text-anchor="middle" font-size="15" fill="#7a7264">事件總數</text></svg>`;
  $("#ratioRows").innerHTML = parts.map(([k,v]) =>
    `<div><span class="sq" style="background:${COLORS[k]}"></span>${sentimentLabel(k)}<b>${v} 件・${(v/total*100).toFixed(1)}%</b></div>`).join("");
}
function renderCategories(events){
  $("#categories").innerHTML = CATEGORIES.map(cat=>{
    const list = events.filter(e=>e.category===cat);
    const score = avg(judged(list).map(e=>e.score));
    const s = sentimentOf(score), pct = Math.abs(score)/5*50;
    const left = score < 0 ? 50-pct : 50;
    const note = state.data.category_notes?.[cat] || "";
    return `<button type="button" class="cat ${state.category===cat?"active":""}" data-category="${esc(cat)}" aria-pressed="${state.category===cat}">
      <span class="cat-top"><span class="sq" style="background:${COLORS[s]}"></span>
      <span class="cat-name">${esc(shortCat(cat))}</span><span class="cat-count">（${list.length} 件）</span>
      <span class="cat-score" style="color:${COLORS[s]}">${fmt(score)}</span></span>
      <span class="bar"><i style="left:${left}%;width:${pct}%;background:${COLORS[s]}"></i></span>
      ${note?`<p>${esc(note)}</p>`:""}</button>`;
  }).join("");
  document.querySelectorAll(".cat").forEach(btn=>btn.addEventListener("click",()=>{
    state.category = state.category===btn.dataset.category ? "all" : btn.dataset.category;
    state.shown = 15; renderCategories(state.data.events); renderCategoryFilters(); renderEvents();
    document.querySelector("#events").scrollIntoView({behavior:"smooth"});
  }));
}
function renderTrend(events){
  const byDay = {};
  judged(events).forEach(e=>{ (byDay[e.date] ||= []).push(e.score); });
  const [ey,em,ed] = (state.data.range?.end||"").split("/").map(Number);
  const days = [...Array(5)].map((_,i)=>{
    const d = new Date(Date.UTC(ey, em-1, ed-(4-i)));
    return d.toISOString().slice(0,10);
  });
  const all = days.map(day=>({day, n:(byDay[day]||[]).length, score:byDay[day]?avg(byDay[day]):null}));
  const pts = all.filter(p=>p.score!==null);
  const worst = pts.reduce((a,b)=>b.score<a.score?b:a, pts[0]||{});
  const best = pts.reduce((a,b)=>b.score>a.score?b:a, pts[0]||{});
  $("#trendNote").textContent = pts.length
    ? `每日事件的平均影響分。最弱在 ${worst.day.slice(5).replace("-","/")}（${fmt(worst.score)}），相對最強在 ${best.day.slice(5).replace("-","/")}（${fmt(best.score)}）。`
    : "";
  const W=620,H=300,P={l:44,r:42,t:34,b:52};
  const min=-4.5,max=1.5;
  const X=i=>P.l+(W-P.l-P.r)*(i/(all.length-1));
  const xi = p=>all.indexOf(p);
  const Y=v=>P.t+(H-P.t-P.b)*(max-v)/(max-min);
  const grid=[0,-1,-2,-3,-4].map(v=>`<line x1="${P.l}" x2="${W-P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="${v===0?"#b9ac8f":"#eee3cd"}"/>
    <text x="${P.l-8}" y="${Y(v)+5}" text-anchor="end" fill="#7a7264" font-size="14">${v}</text>`).join("");
  const line=all.map((p,i)=>`${i?"L":"M"}${X(i).toFixed(1)},${Y(p.score??0).toFixed(1)}`).join(" ");
  const area=`${line} L${X(all.length-1).toFixed(1)},${Y(0)} L${X(0).toFixed(1)},${Y(0)} Z`;
  const dots=all.map((p,i)=>`<circle cx="${X(i)}" cy="${Y(p.score??0)}" r="6" fill="#a98a4b" stroke="#fffdf8" stroke-width="2"/>
    <text x="${X(i)}" y="${Y(p.score??0)-14}" text-anchor="middle" font-weight="800" fill="#4c463c">${fmt(p.score??0)}</text>
    <text x="${X(i)}" y="${H-24}" text-anchor="middle" fill="#5c5546" font-weight="700">${p.day.slice(5).replace("-","/")}</text>
    <text x="${X(i)}" y="${H-5}" text-anchor="middle" fill="#7a7264" font-size="13">${p.n} 件</text>`).join("");
  $("#trendChart").innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="每日平均影響分折線圖">${grid}
    <path d="${area}" fill="#5f7a52" opacity=".12"/><path d="${line}" fill="none" stroke="#5f7a52" stroke-width="3.5" stroke-linejoin="round"/>${dots}</svg>`;
}
// 台股熱門榜：只列台灣上市/上櫃公司（與 update_data.py TW_STOCKS 同步維護）
const TW_NAMES = new Set([
  "台積電","鴻海","聯發科","廣達","緯創","台達電","日月光","聯電","華碩","宏碁",
  "技嘉","微星","研華","智邦","奇鋐","雙鴻","健策","世芯","創意","力積電",
  "南亞科","華邦電","群聯","威剛","光寶科","仁寶","英業達","緯穎","和碩","台光電",
  "欣興","南電","景碩","聯詠","瑞昱","矽力","祥碩","信驊","譜瑞","愛普",
  "力旺","M31","晶心科","長榮","陽明","萬海","台塑","南亞","台化","中鋼",
  "富邦金","國泰金","中信金","玉山金","兆豐金","第一金","合庫金","華南金","元大金","凱基金",
  "台新新光金","永豐金","統一","統一超","中華電","台灣大","遠傳","台泥","亞泥","國巨",
  "華新科","信昌電","臻鼎","台郡","嘉聯益","由田","漢唐","帆宣","家登","弘塑",
  "辛耘","均華","萬潤","鈦昇","雷虎","漢翔","中光電","群創","友達","彩晶",
  "元太","TPK","GIS","玉晶光","大立光","亞光","今國光","聯亞","光環","華星光",
  "波若威","眾達","啟碁","中磊","智易","明泰","正文","合勤控","神準","訊舟",
  "元大台灣50","元大高股息","國泰永續高股息","群益台灣精選高息","復華台灣科技優息",
  "元大台灣價值高息","富邦台50","元大台灣高息低波","凱基優選高股息30","大華優利高填息30",
  "國泰台灣5G+","野村臺灣新科技50","中信上游半導體","台新臺灣IC設計","凱基台灣AI50","主動野村臺灣優選"
]);
const TW_ALIASES = {"日月光投控":"日月光","世芯-KY":"世芯","矽力*-KY":"矽力","矽力-KY":"矽力",
  "譜瑞-KY":"譜瑞","臻鼎-KY":"臻鼎","眾達-KY":"眾達","眾達-ky":"眾達","愛普*":"愛普","國巨*":"國巨",
  "中光電投控":"中光電","TPK-KY":"TPK","宸鴻":"TPK","GIS-KY":"GIS","業成":"GIS",
  "台新金":"台新新光金","新光金":"台新新光金",
  "0050":"元大台灣50","0056":"元大高股息","00878":"國泰永續高股息","00919":"群益台灣精選高息",
  "00929":"復華台灣科技優息","00940":"元大台灣價值高息","006208":"富邦台50","00713":"元大台灣高息低波",
  "00915":"凱基優選高股息30","00918":"大華優利高填息30","00881":"國泰台灣5G+","00935":"野村臺灣新科技50",
  "00941":"中信上游半導體","00947":"台新臺灣IC設計","00952":"凱基台灣AI50","00980A":"主動野村臺灣優選"};
const canonicalTw = n => TW_NAMES.has(n) ? n : (TW_ALIASES[n] || null);
function twHotFallback(d){
  // data.json 尚無 tw_hot 時，先以近3天提及熱度與利多強度排名（只列利多，不足補中性）
  const end=(d.range?.end||"").replaceAll("/","-");
  const startDate=new Date(end+"T00:00:00Z"); startDate.setUTCDate(startDate.getUTCDate()-2);
  const start=startDate.toISOString().slice(0,10);
  const map=new Map();
  (d.events||[]).filter(e=>e.date>=start).forEach(e=>{
    const pending=isPending(e);
    const text=`${e.title||""} ${e.summary||""}`;
    const found=new Set((e.companies||[]).map(canonicalTw).filter(Boolean));
    TW_NAMES.forEach(n=>{ if(text.includes(n)) found.add(n); });
    Object.keys(TW_ALIASES).forEach(a=>{ if(text.includes(a)) found.add(TW_ALIASES[a]); });
    found.forEach(name=>{
      const cur=map.get(name)||{name,n:0,judged:0,sum:0,bull:0,bear:0,bullN:0,bearN:0};
      cur.n++; if(!pending){cur.judged++;cur.sum+=e.score;
        if(e.score>0.3){cur.bull+=e.score;cur.bullN++;}
        else if(e.score<-0.3){cur.bear+=e.score;cur.bearN++;}}
      map.set(name,cur);
    });
  });
  const rows=[...map.values()].map(r=>{
    const avg=r.judged?r.sum/r.judged:null;
    return {...r,avg,bullRaw:Math.max(0,r.bull+0.5*r.bear),
      bullish:avg!==null&&(avg>0.3||(r.bullN>r.bearN&&avg>0)),
      bearish:avg!==null&&avg<-0.3&&r.bearN>=r.bullN};
  }).filter(r=>!r.bearish);
  const maxN=Math.max(1,...rows.map(r=>r.n)), maxBull=Math.max(0.01,...rows.map(r=>r.bullRaw));
  const scored=rows.map(r=>({name:r.name,code:"",n:r.n,
      avg_score:r.avg===null?null:Math.round(r.avg*100)/100,
      label:r.bullish?"利多":"中性",value_yi:null,
      hot:100*(0.6*r.n/maxN+0.4*r.bullRaw/maxBull)}));
  const byHot=(a,b)=>b.hot-a.hot||b.n-a.n;
  return [...scored.filter(r=>r.label==="利多").sort(byHot),
          ...scored.filter(r=>r.label!=="利多").sort(byHot)].slice(0,10);
}
function renderTwHot(d){
  const items=(d.tw_hot?.items?.length?d.tw_hot.items:twHotFallback(d));
  $("#twHotNote").textContent=d.tw_hot?.source_label
    || "近3天熱議利多個股與ETF：提及熱度與利多強度排名；成交量更新後自動納入。";
  const box=$("#companies");
  if(!items.length){ box.innerHTML=`<p class="hint">近3天尚無熱議利多個股或ETF。</p>`; return; }
  const max=Math.max(1,...items.map(x=>x.hot||0));
  const palette=["#5f7a52","#b5563c","#a98a4b","#7d6a4f","#8a9a5b","#4f766e","#c07a4a","#6b7f59","#96613f","#7a5c58"];
  box.innerHTML=items.map((c,i)=>{
    const col=palette[i%palette.length];
    const label=c.label||"中性";
    const meta=c.value_yi!=null?`${c.n} 件・成交 ${c.value_yi}億`:`${c.n} 件`;
    return `<div class="company"
        title="熱門分 ${(c.hot||0).toFixed(1)}${c.avg_score!=null?`・近3天平均分 ${fmt(c.avg_score)}`:""}">
      <span class="rank" style="background:${col}">${i+1}</span>
      <strong>${esc(c.name)}${c.code?`<small class="co-code">${esc(c.code)}</small>`:""}</strong>
      <span class="track"><i style="width:${(c.hot||0)/max*100}%;background:${col};opacity:.8"></i></span>
      <span class="n"><span class="hot-label ${stanceClass(label)}">${esc(label)}</span>${meta}</span></div>`;
  }).join("");
}
function stanceClass(label){ return /(偏多|利多)/.test(label)&&!/偏空|利空/.test(label)?"bull":/(偏空|利空)/.test(label)?"bear":"neutral"; }
function morningBars(rows, unit){
  // rows: [{label, value, text}]，以 0 為中心畫水平長條（陶土紅正、苔蘚綠負）
  if(!rows.length) return `<p class="hint">資料暫缺。</p>`;
  const max=Math.max(0.5,...rows.map(r=>Math.abs(r.value)));
  // 三欄固定分區：標籤欄 | 長條區（0 為中心）| 數值欄，互不重疊不裁切
  const W=340,H=rows.length*34+8,labelW=94,valueW=56;
  const barX0=labelW+4, barX1=W-valueW-4, cx=(barX0+barX1)/2, half=(barX1-barX0)/2-2;
  const bars=rows.map((r,i)=>{
    const y=8+i*34, w=Math.max(2,Math.abs(r.value)/max*half);
    const x=r.value>=0?cx:cx-w, color=r.value>0.05?COLORS.bull:r.value<-0.05?COLORS.bear:COLORS.neutral;
    return `<text x="0" y="${y+16}" text-anchor="start" font-size="13" font-weight="800" fill="#4c463c">${esc(r.label)}</text>
      <rect x="${x.toFixed(1)}" y="${y+3}" width="${w.toFixed(1)}" height="15" rx="4" fill="${color}"/>
      <text x="${W}" y="${y+16}" text-anchor="end" font-size="13" font-weight="800" fill="${color}">${esc(r.text)}</text>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="早報圖表">
    <line x1="${cx}" y1="2" x2="${cx}" y2="${H-2}" stroke="#d8cbb2" stroke-width="1.5"/>${bars}</svg>`;
}
const MKT_KEYS={美股:"us",日股:"jp",韓股:"kr",台股:"tw"};
function splitMorningMarkets(body){
  // 把【四大市場】整串文字依市場拆開：市場名須出現在句首或 ；。換行 之後，
  // 避免句中提及他國市場（如「台股受美股拖累」）被誤拆。拆不出 3 個以上就回 null 退回原段落。
  const re=/(^|[；;。\n])\s*(美股|日股|韓股|台股)/g;
  const hits=[]; let m;
  while((m=re.exec(body))!==null){
    hits.push({name:m[2], start:m.index+m[1].length, nameEnd:m.index+m[0].length});
  }
  const names=hits.map(h=>h.name);
  if(hits.length<3 || new Set(names).size!==names.length) return null;
  const intro=body.slice(0,hits[0].start).replace(/[；;。\s]+$/,"").trim();
  if(intro.length>60) return null; // 開頭不是市場敘述，寫法異常，退回原段落
  const parts=hits.map((h,i)=>{
    let text=body.slice(h.nameEnd, i+1<hits.length?hits[i+1].start:body.length).trim();
    text=text.replace(/^[，、：:]\s*/,"").replace(/[；;]\s*$/,"").trim();
    if(!text) text=body.slice(h.start, i+1<hits.length?hits[i+1].start:body.length).trim();
    else if(!/^[，、：:]/.test(body.slice(h.nameEnd,h.nameEnd+1))) text=h.name+text;
    return {name:h.name, key:MKT_KEYS[h.name], text};
  });
  if(parts.some(p=>!p.text)) return null;
  return {intro, parts};
}
function renderMorningArticle(article, markets){
  // 依【節標題】切段（不依賴換行）；舊晨報【四大市場】拆條列且只留美股/台股，
  // 新晨報【台股分析】段落小標（走勢面：等）加粗呈現
  const sections=[]; const re=/【(.+?)】/g; let m, last=0, title=null;
  while((m=re.exec(article))!==null){
    if(title!==null || m.index>0) sections.push({title, body:article.slice(last,m.index).trim()});
    title=m[1].trim(); last=m.index+m[0].length;
  }
  sections.push({title, body:article.slice(last).trim()});
  return sections.filter(s=>s.body||s.title).map(s=>{
    const head=s.title?`<h3>${esc(s.title)}</h3>`:"";
    if(s.title && /四大市場/.test(s.title)){
      const split=splitMorningMarkets(s.body);
      if(split){
        const items=split.parts.filter(p=>p.key==="us"||p.key==="tw").map(p=>{
          const label=markets?.[p.key]?.label||"中性";
          const text=p.text.startsWith(p.name)?p.text.slice(p.name.length).replace(/^[，、：:]\s*/,""):p.text;
          return `<li class="${stanceClass(label)}"><strong>${esc(p.name)}</strong><span class="morning-mkt-label">（${esc(label)}）</span>：${esc(text)}</li>`;
        }).join("");
        return head+(split.intro?`<p>${esc(split.intro)}</p>`:"")
          +`<ul class="morning-mkt-list">${items}</ul>`;
      }
    }
    return head+s.body.split(/\n+/).filter(t=>t.trim()).map(t=>{
      const txt=t.trim();
      const m=/^(走勢面|個股與供應鏈|籌碼面|判斷)：/.exec(txt);
      return m?`<p><strong>${esc(m[1])}：</strong>${esc(txt.slice(m[0].length))}</p>`
              :`<p>${esc(txt)}</p>`;
    }).join("");
  }).join("");
}
function renderMorningChips(chips){
  // 台股籌碼卡：外資5日買賣超直條（陶土紅買超/苔蘚綠賣超）＋融資餘額大數字與5日折線。
  // 舊資料無 chips 時整卡隱藏。
  const box=$("#morningChipsBox"), el=$("#morningChips");
  const f5=(chips?.foreign_5d||[]).filter(i=>i && i.net_yi!=null);
  const margin=chips?.margin;
  if(!f5.length && !margin){ box.hidden=true; el.innerHTML=""; return; }
  box.hidden=false;
  const fmtDate=d=>{ const m=/^\d{4}-(\d{2})-(\d{2})$/.exec(d||""); return m?`${+m[1]}/${+m[2]}`:""; };
  const fmtYi=v=>`${v>0?"+":v<0?"−":""}${Math.abs(v).toFixed(0)}`;
  let html="";
  if(f5.length){
    const W=340,H=172,top=24,bottom=32,zeroY=top+(H-top-bottom)/2,half=(H-top-bottom)/2-4;
    const max=Math.max(10,...f5.map(i=>Math.abs(i.net_yi)));
    const slot=W/f5.length, bw=Math.min(38,slot-22);
    const bars=f5.map((item,i)=>{
      const cx=slot*i+slot/2, v=item.net_yi;
      const bh=Math.max(2,Math.abs(v)/max*half);
      const y=v>=0?zeroY-bh:zeroY;
      const color=v>0.05?COLORS.bull:v<-0.05?COLORS.bear:COLORS.neutral;
      const labelY=v>=0?y-6:y+bh+15;
      return `<rect x="${(cx-bw/2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw}" height="${bh.toFixed(1)}" rx="4" fill="${color}"/>
        <text x="${cx}" y="${labelY.toFixed(1)}" text-anchor="middle" font-size="12" font-weight="800" fill="${color}">${fmtYi(v)}</text>
        <text x="${cx}" y="${H-6}" text-anchor="middle" font-size="12" font-weight="700" fill="#7a7263">${fmtDate(item.date)}</text>`;
    }).join("");
    const total=chips.foreign_total_yi!=null?chips.foreign_total_yi
      :f5.reduce((sum,i)=>sum+i.net_yi,0);
    const totalColor=total>0.05?COLORS.bull:total<-0.05?COLORS.bear:COLORS.neutral;
    html+=`<p class="chips-sub">外資買賣超（億元）</p>
      <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="外資五日買賣超">
        <line x1="4" y1="${zeroY}" x2="${W-4}" y2="${zeroY}" stroke="#d8cbb2" stroke-width="1.5"/>${bars}</svg>
      <p class="chips-total">5日合計<strong style="color:${totalColor}">${total>=0?"買超":"賣超"} ${Math.abs(total).toFixed(0)}億</strong></p>`;
  }
  if(margin && margin.balance_yi!=null){
    const chg=margin.change_yi;
    const chgHtml=chg==null?"":`<span class="chips-chg" style="color:${chg>0.05?COLORS.bull:chg<-0.05?COLORS.bear:COLORS.neutral}">單日 ${chg>=0?"▲":"▼"} ${Math.abs(chg).toFixed(1)}億</span>`;
    let spark="";
    const series=(margin.series||[]).filter(i=>i && i.balance_yi!=null);
    if(series.length>=2){
      const W=340,H=64,padX=8,top=10,bottom=18;
      const vals=series.map(i=>i.balance_yi);
      const min=Math.min(...vals),max=Math.max(...vals),span=(max-min)||1;
      const X=i=>padX+(W-2*padX)*i/(series.length-1);
      const Y=v=>top+(H-top-bottom)*(max-v)/span;
      const line=series.map((item,i)=>`${i?"L":"M"}${X(i).toFixed(1)},${Y(item.balance_yi).toFixed(1)}`).join(" ");
      spark=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="融資餘額五日走勢">
        <path d="${line}" fill="none" stroke="#a98a4b" stroke-width="2.5" stroke-linejoin="round"/>
        ${series.map((item,i)=>`<circle cx="${X(i).toFixed(1)}" cy="${Y(item.balance_yi).toFixed(1)}" r="3.5" fill="#a98a4b"/>`).join("")}
        <text x="${X(0)}" y="${H-4}" font-size="11" font-weight="700" fill="#7a7263">${fmtDate(series[0].date)}</text>
        <text x="${X(series.length-1)}" y="${H-4}" text-anchor="end" font-size="11" font-weight="700" fill="#7a7263">${fmtDate(series.at(-1).date)}</text></svg>`;
    }
    html+=`<div class="chips-margin">
      <p class="chips-sub">融資餘額</p>
      <p class="chips-balance">${margin.balance_yi.toLocaleString(undefined,{maximumFractionDigits:1})}<small>億</small> ${chgHtml}</p>
      ${spark}</div>`;
  }
  const asOf=fmtDate(margin?.date||f5.at(-1)?.date);
  html+=`<p class="hint">證交所盤後${asOf?`・截至 ${asOf}`:""}</p>`;
  el.innerHTML=html;
}

function renderMorning(d){
  const sec=$("#morning"), r=d.morning_report;
  if(!r || !(r.article||r.events_text)){ sec.hidden=true; return; }
  sec.hidden=false;
  $("#morningDate").textContent = r.date ? `・${r.date}${r.updated_at?` 更新 ${r.updated_at.slice(11,16)}`:""}` : "";
  $("#morningWindow").textContent = r.window ? `涵蓋 ${r.window}` : "每日約 08:00 更新";
  $("#morningHeadline").textContent = r.headline || "";
  const article = r.article || [r.events_text,
    ...["us","tw"].map(k=>r.markets?.[k]?.text).filter(Boolean),
    r.outlook].filter(Boolean).join("\n\n");
  $("#morningArticle").innerHTML = renderMorningArticle(article, r.markets);
  const idx=r.indices||{};
  const idxRows=[["費半",idx.us_sox],["標普500",idx.us_spx],["那斯達克",idx.us_ixic],
                 ["台灣加權",idx.tw]]
    .filter(([,v])=>v && v.chg1!=null)
    .map(([label,v])=>({label, value:v.chg1, text:`${v.chg1>=0?"+":""}${v.chg1}%`}));
  renderMorningChips(r.chips);
  $("#morningIndices").innerHTML = morningBars(idxRows)
    + `<p class="hint">最新交易日收盤漲跌（%）</p>`;
}
function renderStance(d){
  const tw=d.stance?.tw||{}, us=d.stance?.us||{};
  const su=$("#stanceUpdated"); if(su) su.textContent=d.overview_updated_at?`更新時間：${d.overview_updated_at.slice(5,7)}/${d.overview_updated_at.slice(8,10)} ${d.overview_updated_at.slice(11,16)}`:"";
  $("#twStance").textContent=tw.label||""; $("#twStance").className="stance "+stanceClass(tw.label||"");
  $("#usStance").textContent=us.label||""; $("#usStance").className="stance "+stanceClass(us.label||"");
  $("#twText").textContent=tw.text||""; $("#usText").textContent=us.text||"";
}
function sparkline(series,color){
  if(!series||series.length<2) return "";
  const W=560,H=230,P=88, min=Math.min(...series), max=Math.max(...series), span=(max-min)||1;
  const X=i=>P+(W-2*P)*i/(series.length-1), Y=v=>P+(H-2*P)*(max-v)/span;
  const line=series.map((v,i)=>`${i?"L":"M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(" ");
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="五日走勢圖">
    <path d="${line}" fill="none" stroke="${color}" stroke-width="3.5" stroke-linejoin="round"/>
    ${series.map((v,i)=>`<circle cx="${X(i)}" cy="${Y(v)}" r="${i===series.length-1?8:6}" fill="${color}"/>`).join("")}
    <text x="${X(0)-12}" y="${Y(series[0])+6}" text-anchor="end" font-size="20" font-weight="800" fill="#4c463c">${Number(series[0]).toLocaleString()}</text>
    <text x="${X(series.length-1)+14}" y="${Y(series.at(-1))+6}" font-size="20" font-weight="800" fill="#4c463c">${Number(series.at(-1)).toLocaleString()}</text></svg>`;
}
function marketBox(el,m){
  if(!m||m.value==null){ el.innerHTML=`<p class="hint">資料更新中。</p>`; return; }
  const ch=m.change7d;
  el.innerHTML=`<div><span class="market-value">${esc(m.value)}</span>
    ${ch==null?"":`<span class="market-change ${ch>=0?"up":"down"}">五日 ${ch>=0?"+":""}${ch}%</span>`}
    <span class="muted">${esc(m.unit||"")}</span></div>
    ${sparkline(m.series,"#a98a4b")}
    <p>${esc(m.note||"")}</p><p class="hint">${esc(m.source_label||"")}</p>`;
}
function renderMarkets(d){
  marketBox($("#goldBox"), d.market?.gold);
  marketBox($("#fxBox"), d.market?.fx);
}
function renderCategoryFilters(){
  const cats=["all",...CATEGORIES];
  $("#categoryFilters").innerHTML=cats.map(c=>
    `<button type="button" data-cat="${esc(c)}" class="${state.category===c?"active":""}">${c==="all"?"全部":esc(shortCat(c))}</button>`).join("");
  document.querySelectorAll("#categoryFilters button").forEach(b=>b.addEventListener("click",()=>{
    state.category=b.dataset.cat; state.shown=15;
    renderCategories(state.data.events); renderCategoryFilters(); renderEvents();
  }));
}
function filteredEvents(){
  let list=[...(state.data.events||[])];
  if(state.sentiment!=="all") list=list.filter(e=>!isPending(e)&&sentimentOf(e.score)===state.sentiment);
  if(state.category!=="all") list=list.filter(e=>e.category===state.category);
  if(state.query){
    const q=state.query.toLowerCase();
    list=list.filter(e=>[e.title,e.summary,e.category,e.source,...(e.companies||[])].join(" ").toLowerCase().includes(q));
  }
  const by={
    "date-desc":(a,b)=>`${b.date}T${b.time||"00:00"}`.localeCompare(`${a.date}T${a.time||"00:00"}`)||(b.added_at||"").localeCompare(a.added_at||""),
    "score-asc":(a,b)=>a.score-b.score,
    "score-desc":(a,b)=>b.score-a.score,
    "abs-desc":(a,b)=>Math.abs(b.score)-Math.abs(a.score)
  };
  return list.sort(by[state.sort]);
}
function renderEvents(){
  const list=filteredEvents();
  $("#eventCount").textContent=`（顯示 ${Math.min(state.shown,list.length)} / ${list.length} 件）`;
  const within3h = e => {
    const t = e.time ? new Date(`${e.date}T${e.time}:00+08:00`) : null;  // 只看新聞稿發布時間，不看收錄時間
    return t && (Date.now()-t.getTime()) <= 8*3600*1000 && (Date.now()-t.getTime()) >= -3600*1000;
  };
  const recentCount = (state.data.events||[]).filter(within3h).length;
  $("#eventsUpdated").textContent = `資料更新 ${state.data.updated_at||"—"}（台北）・8 小時內新聞 ${recentCount} 件`;
  $("#emptyState").hidden=list.length>0;
  $("#moreBtn").hidden=state.shown>=list.length;
  $("#moreBtn").textContent=`顯示更多事件（還有 ${list.length-state.shown} 件）`;
  $("#eventList").innerHTML=list.slice(0,state.shown).map(e=>{
    const pending=isPending(e), s=pending?"neutral":sentimentOf(e.score), open=state.open.has(e.id);
    const tags=(e.companies||[]).map(c=>`<button type="button" class="${s}" data-tag="${esc(c)}">${esc(c)}</button>`).join("");
    return `<article class="event">
      <div class="event-date">${esc(e.date.slice(5).replace("-","/"))}${within3h(e)?`<span class="new-badge">8小時內</span>`:""}</div>
      <div class="score-badge ${s}">${pending?"未判讀":fmt(e.score,1)}</div>
      <div>
        <button type="button" class="event-title" data-open="${esc(e.id)}" aria-expanded="${open}">${esc(e.title)} ${open?"▴":"▾"}</button>
        <p class="event-summary">${esc(e.summary)}</p>
        ${open&&!pending?`<div class="event-detail"><strong>判讀：</strong>${esc(e.rationale||"")}
          <br><strong>傾向：</strong>${sentimentLabel(s)}（影響分 ${fmt(e.score,1)}）</div>`:""}
        <div class="tags">${tags}</div>
      </div>
      <div class="event-cat" style="color:${COLORS[s]}">${esc(shortCat(e.category))}</div>
      <div class="event-src">${e.url?`<a href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">${esc(e.source)} ↗</a>`:esc(e.source)}</div>
    </article>`;
  }).join("");
  document.querySelectorAll("[data-open]").forEach(b=>b.addEventListener("click",()=>{
    const id=b.dataset.open; state.open.has(id)?state.open.delete(id):state.open.add(id); renderEvents();
  }));
  document.querySelectorAll("[data-tag]").forEach(b=>b.addEventListener("click",()=>{
    state.query=b.dataset.tag; $("#searchInput").value=state.query; state.shown=15; renderEvents();
  }));
}
function renderSectors(d){
  // removed section
  // removed section
  // removed section
}
function renderWatch(d){
  // removed section
  const events=d.events||[];
  // removed section
  // removed section
  // removed section
  // removed section
  // removed section
  // removed section
  // removed section
  // removed section
}

document.querySelectorAll("#sentimentFilters button").forEach(b=>b.addEventListener("click",()=>{
  state.sentiment=b.dataset.sentiment; state.shown=15;
  document.querySelectorAll("#sentimentFilters button").forEach(x=>x.classList.toggle("active",x===b));
  renderEvents();
}));
$("#searchInput").addEventListener("input",e=>{state.query=e.target.value.trim();state.shown=15;renderEvents();});
$("#sortSelect").addEventListener("change",e=>{state.sort=e.target.value;renderEvents();});
$("#moreBtn").addEventListener("click",()=>{state.shown+=15;renderEvents();});
$("#resetBtn").addEventListener("click",()=>{
  Object.assign(state,{sentiment:"all",category:"all",query:"",sort:"date-desc",shown:15});
  $("#searchInput").value=""; $("#sortSelect").value="date-desc";
  document.querySelectorAll("#sentimentFilters button").forEach(x=>x.classList.toggle("active",x.dataset.sentiment==="all"));
  renderCategories(state.data.events); renderCategoryFilters(); renderEvents();
});
$("#copyBtn").addEventListener("click",async()=>{
  if(!state.data) return;
  const events=state.data.events, score=avg(judged(events).map(e=>e.score)), c=countSentiments(events);
  const text=`五日行情分析（${state.data.updated_at}）\n整體 ${fmt(score)}，${verdict(score)}；共 ${events.length} 件，利多 ${c.bull}、利空 ${c.bear}、中性 ${c.neutral}。\n${state.data.headline||""}`;
  try{ await navigator.clipboard.writeText(text); $("#copyBtn").textContent="已複製"; }
  catch{ $("#copyBtn").textContent="複製失敗"; }
  setTimeout(()=>$("#copyBtn").textContent="複製摘要",1800);
});
load();
