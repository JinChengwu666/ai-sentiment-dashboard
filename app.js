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


// ===== ECharts（CDN 免費開源）共用設定；CDN 載入失敗時各圖表自動降級回手刻 SVG =====
const INK="#2b2723", MUTED="#7a7264", GRID="#e7dcc6";
const ecTip={backgroundColor:"rgba(43,39,35,.92)",borderColor:"rgba(247,242,233,.22)",borderWidth:1,
  padding:[9,16],textStyle:{color:"#f7f2e9",fontSize:13,fontWeight:700},
  axisPointer:{lineStyle:{color:"rgba(169,138,75,.55)",type:"dashed",width:1.5},
    crossStyle:{color:"rgba(169,138,75,.35)"}},
  extraCssText:"border-radius:999px;box-shadow:0 16px 38px rgba(43,39,35,.35);backdrop-filter:blur(8px)"};
const ecAnim=()=> (typeof REDUCED!=="undefined"&&REDUCED)?{animation:false}
  :{animation:true,animationDuration:1150,animationEasing:"cubicOut",
    animationDelay:i=>i*75,animationDurationUpdate:650,animationEasingUpdate:"cubicOut"};
// 雙色調漸層（不用平塗純色）：陶土紅/苔蘚綠/沙金各有深淺兩端
const GRAD={bull:["#d97b4a","#9c3f1e","#f2b183"],bear:["#8aa874","#47603c","#bcd2a4"],neutral:["#cdb06a","#8f7034","#ecd9a3"]};
const gradOf=c=>c===COLORS.bull?GRAD.bull:c===COLORS.bear?GRAD.bear:GRAD.neutral;
const ecGrad=(c,dir="v")=>{const [a,b,hi]=gradOf(c);return {type:"linear",
  x:0,y:dir==="vr"?1:0,x2:dir==="h"?1:dir==="hr"?0:0,y2:dir==="v"?1:dir==="vr"?0:0,
  colorStops:[{offset:0,color:hi},{offset:.38,color:a},{offset:1,color:b}]};};
const ecArea=c=>{const [a]=gradOf(c);return {type:"linear",x:0,y:0,x2:0,y2:1,
  colorStops:[{offset:0,color:a+"7a"},{offset:.45,color:a+"38"},{offset:1,color:a+"05"}]};};
const ecGlow=c=>({shadowBlur:24,shadowColor:c+"80",shadowOffsetY:9,shadowOffsetX:2,
  borderColor:"rgba(255,253,248,.55)",borderWidth:1});
// 柱體立體面：斜向細紋 decal 模擬受光側面，避免平塗
const ecBarFace={decal:{symbol:"rect",symbolSize:1,dashArrayX:[1,0],dashArrayY:[2,6],
  rotation:-0.62,color:"rgba(255,255,255,.16)"}};
const ecBarEmph={focus:"self",itemStyle:{shadowBlur:34,shadowColor:"rgba(43,39,35,.5)",
  shadowOffsetY:12,shadowOffsetX:3,borderColor:"rgba(255,253,248,.85)",borderWidth:1.5}};
const ecTrack={showBackground:true,backgroundStyle:{borderRadius:9,
  color:{type:"linear",x:0,y:0,x2:0,y2:1,colorStops:[
    {offset:0,color:"rgba(190,170,130,.34)"},{offset:.5,color:"rgba(226,213,184,.22)"},
    {offset:1,color:"rgba(255,253,248,.35)"}]},
  shadowBlur:6,shadowColor:"rgba(120,98,60,.25)",shadowOffsetY:2}};
const ecLabelPill={backgroundColor:"rgba(255,253,248,.88)",borderRadius:999,padding:[3,8]};
let ecCharts=[];
function ecMount(el,height){
  // 在 el 內建圖表容器並初始化；同容器舊實例先銷毀（分類重繪等情境）
  el.querySelectorAll(".ec-chart").forEach(dom=>{
    const old=echarts.getInstanceByDom(dom); if(old) old.dispose();
  });
  ecCharts=ecCharts.filter(c=>{ if(c.isDisposed()) return false;
    if(!c.getDom().isConnected){ c.dispose(); return false; } return true; });
  const dom=document.createElement("div");
  dom.className="ec-chart"; dom.style.height=height+"px";
  el.appendChild(dom);
  const chart=echarts.init(dom,null,{renderer:"canvas"});
  const origSet=chart.setOption.bind(chart);
  chart.setOption=opt=>origSet({textStyle:{fontFamily:'"Noto Sans TC","PingFang TC","Microsoft JhengHei",system-ui,sans-serif'},...opt});
  ecCharts.push(chart);
  return chart;
}
let ecResizeBound=false;
function ecBindResize(){
  if(ecResizeBound) return; ecResizeBound=true;
  let t; addEventListener("resize",()=>{ clearTimeout(t);
    t=setTimeout(()=>{ ecCharts=ecCharts.filter(c=>!c.isDisposed());
      ecCharts.forEach(c=>c.resize()); },120); });
}
const ecAxisLabel={color:MUTED,fontSize:12,fontWeight:700};

async function load(){
  ["#gauge","#donut","#trendChart","#eventList"].forEach(sel=>{
    const el=$(sel); if(el && !el.innerHTML) el.innerHTML=`<div class="skl" style="height:${sel==="#eventList"?220:180}px"></div>`;
  });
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
  renderTrend(events); renderStance(d); renderMarkets(d);
  renderCategoryFilters(); renderEvents(); renderSectors(d); renderWatch(d); initMotion();
}

function renderRotation(d){
  const sr=d.sector_rotation, sec=$("#rotation");
  if(!sr?.items?.length){ sec.hidden=true; return; }
  sec.hidden=false;
  $("#rotationDate").textContent=sr.date?`・${sr.date} 盤後`:"";
  $("#rotationNote").textContent=sr.source_label||"";
  $("#rotationVerdict").textContent=sr.verdict||"";
  const top=[...sr.items].sort((a,b)=>Math.abs(b.delta_pp)-Math.abs(a.delta_pp)).slice(0,10);
  if(window.echarts){
    const el=$("#rotationChart");
    el.innerHTML=`<p class="rot-head">資金輪動前10名（占比變化百分點，紅流入／綠流出）</p>`;
    ecBindResize();
    ecMount(el,230).setOption({...ecAnim(),
      tooltip:{...ecTip,formatter:p=>`${p.name} 占比變化 ${fmt(p.value)}pp・占比 ${top[p.dataIndex].share}%`},
      grid:{left:26,right:26,top:32,bottom:4,containLabel:true},
      xAxis:{type:"category",data:top.map(x=>x.name),
        axisLine:{lineStyle:{color:"rgba(203,189,157,.55)"}},axisTick:{show:false},
        axisLabel:{...ecAxisLabel,interval:0,rotate:innerWidth<640?32:0}},
      yAxis:{type:"value",axisLabel:{show:false},
        splitLine:{lineStyle:{color:GRID,type:"dashed",opacity:.55}}},
      series:[{type:"bar",barWidth:"54%",...ecTrack,emphasis:ecBarEmph,
        data:top.map(x=>{const c=x.delta_pp>=0?COLORS.bull:COLORS.bear;return {value:x.delta_pp,
          itemStyle:{color:ecGrad(c,x.delta_pp>=0?"vr":"v"),...ecGlow(c),...ecBarFace,
            borderRadius:x.delta_pp>=0?[9,9,3,3]:[3,3,9,9]}};}),
        label:{show:true,position:"outside",formatter:p=>fmt(p.value),
          fontWeight:800,fontSize:12,color:INK,...ecLabelPill},
        markLine:{silent:true,symbol:"none",label:{show:false},
          lineStyle:{color:"#cbbd9d",width:1.5},data:[{yAxis:0}]}}]});
    return;
  }
  const max=Math.max(0.3,...top.map(x=>Math.abs(x.delta_pp)));
  const W=680,H=190,base=H/2,slot=W/top.length,bw=Math.min(44,slot*0.55);
  const bars=top.map((x,i)=>{
    const pos=x.delta_pp>=0, col=pos?COLORS.bull:COLORS.bear;
    const h=Math.max(3,Math.abs(x.delta_pp)/max*(base-34));
    const cx=slot*i+slot/2, y=pos?base-h:base;
    const ly=pos?y-6:y+h+16;
    return `<rect class="grow-bar" data-tip="${esc(x.name)} 占比變化 ${fmt(x.delta_pp)}pp・占比 ${x.share}%" style="transform-origin:50% ${pos?100:0}%;animation-delay:${i*60}ms" x="${cx-bw/2}" y="${y}" width="${bw}" height="${h}" rx="7" fill="${col}" opacity=".9"><title>${esc(x.name)} 占比變化 ${fmt(x.delta_pp)}pp</title></rect>`
      +`<text x="${cx}" y="${ly}" text-anchor="middle" font-size="13" font-weight="800" fill="${col}">${fmt(x.delta_pp)}</text>`
      +`<text x="${cx}" y="${H-6}" text-anchor="middle" font-size="13" font-weight="700" fill="#5b4a38">${esc(x.name)}</text>`;
  }).join("");
  $("#rotationChart").innerHTML=
    `<p class="rot-head">資金輪動前10名（占比變化百分點，紅流入／綠流出）</p>`
    +`<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="台股資金輪動直條圖">`
    +`<line x1="0" y1="${base}" x2="${W}" y2="${base}" stroke="#cbbd9d" stroke-width="1.5"/>${bars}</svg>`;
}
function renderGauge(events){
  const score = avg(judged(events).map(e=>e.score));
  const pct = Math.max(0, Math.min(1, (score + 5) / 10));
  const angle = Math.PI * (1 - pct);
  const cx=170, cy=170, r=128;
  const x = cx + r*Math.cos(angle), y = cy - r*Math.sin(angle);
  const large = pct > .5 ? 1 : 0;
  const color = COLORS[sentimentOf(score)];
  if(window.echarts){
    const el=$("#gauge"); el.innerHTML=""; ecBindResize();
    // 分歧式儀表：ECharts gauge 的 progress 固定由 min(-5) 起畫，改 custom series
    // 自繪弧線，由中間 0 向左（負）或向右（正）延伸，弧長依分數
    ecMount(el,200).setOption({...ecAnim(),
      tooltip:{...ecTip,formatter:()=>`整體分數 ${fmt(score)}・${verdict(score)}`},
      xAxis:{show:false},yAxis:{show:false},
      series:[{type:"custom",coordinateSystem:"none",data:[score],
        renderItem:(params,api)=>{
          const w=api.getWidth(),h=api.getHeight();
          const ccx=w/2,ccy=h*0.74,rr=Math.max(50,Math.min(w/2-52,ccy-40));
          const top=-Math.PI/2, end=top+(score/5)*(Math.PI/2);
          const arc=(a,b,clockwise,stroke,glow)=>({type:"arc",
            shape:{cx:ccx,cy:ccy,r:rr,startAngle:a,endAngle:b,clockwise},
            style:{stroke,fill:"none",lineWidth:28,lineCap:"round",
              ...(glow?{shadowBlur:28,shadowColor:color+"99",shadowOffsetY:9,shadowOffsetX:2}:{})}});
          const label=(text,x,y)=>({type:"text",x,y,
            style:{text,fill:MUTED,fontWeight:700,fontSize:13,
              textAlign:"center",textVerticalAlign:"middle"}});
          const track=arc(Math.PI,0,true,"#e2d4b8");
          track.style.shadowBlur=10; track.style.shadowColor="rgba(120,98,60,.35)";
          track.style.shadowOffsetY=4;
          const kids=[track];
          if(Math.abs(score)>0.02){
            const prog=arc(top,end,score>0,gradOf(color)[0],true);
            prog.enterFrom={shape:{endAngle:top}};
            const gloss={type:"arc",shape:{cx:ccx,cy:ccy,r:rr-8,startAngle:top,endAngle:end,clockwise:score>0},
              style:{stroke:"rgba(255,255,255,.5)",fill:"none",lineWidth:7,lineCap:"round"},
              enterFrom:{shape:{endAngle:top}}};
            kids.push(prog,gloss,{type:"circle",
              shape:{cx:ccx+rr*Math.cos(end),cy:ccy+rr*Math.sin(end),r:9},
              style:{fill:"#fffdf8",stroke:gradOf(color)[1],lineWidth:4,
                shadowBlur:20,shadowColor:color+"aa",shadowOffsetY:4}});
          }
          kids.push(label("0",ccx,ccy-rr-26),
            label("−5 利空",ccx-rr,ccy+28),
            label("+5 利多",ccx+rr,ccy+28));
          return {type:"group",children:kids};
        }}]});
    el.insertAdjacentHTML("beforeend",
      `<div class="score" data-count="${score}" data-dec="2" data-sign="1" style="color:${color}">${fmt(score)}</div>
       <div class="verdict">${verdict(score)}</div>`);
  } else $("#gauge").innerHTML = `
    <svg viewBox="0 0 340 214" width="340" aria-hidden="true">
      <path d="M ${cx-r} ${cy} A ${r} ${r} 0 0 1 ${cx+r} ${cy}" fill="none" stroke="#e9e0cd" stroke-width="26" stroke-linecap="round"/>
      ${Math.abs(score)>0.02?`<path class="draw-arc" pathLength="100" d="M ${cx} ${cy-r} A ${r} ${r} 0 0 ${score<0?0:1} ${x.toFixed(1)} ${y.toFixed(1)}" fill="none" stroke="${color}" stroke-width="26" stroke-linecap="round"/>`:""}
      <text x="${cx}" y="20" text-anchor="middle" fill="#7a7264" font-weight="700">0</text>
      <text x="${cx-r}" y="${cy+26}" text-anchor="middle" fill="#7a7264" font-weight="700">−5 利空</text>
      <text x="${cx+r}" y="${cy+26}" text-anchor="middle" fill="#7a7264" font-weight="700">+5 利多</text>
    </svg>
    <div class="score" data-count="${score}" data-dec="2" data-sign="1" style="color:${color}">${fmt(score)}</div>
    <div class="verdict">${verdict(score)}</div>`;
  const counts = countSentiments(events);
  const setStat=(sel,v)=>{ const el=$(sel); if(el) el.dataset.count=v; };
  setStat("#statScore",score); setStat("#statTotal",events.length);
  setStat("#statBull",counts.bull); setStat("#statBear",counts.bear);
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
  if(window.echarts){
    const el=$("#donut"); el.innerHTML=""; ecBindResize();
    const parts=[["bear",c.bear],["bull",c.bull],["neutral",c.neutral]];
    ecMount(el,262).setOption({...ecAnim(),
      title:{text:String(events.length),subtext:"事件總數",left:"center",top:"40%",
        textStyle:{color:INK,fontSize:42,fontWeight:900},
        subtextStyle:{color:MUTED,fontSize:15,fontWeight:700},itemGap:2},
      tooltip:{...ecTip,formatter:p=>`${p.name} ${p.value} 件・${p.percent}%`},
      series:[{type:"pie",radius:["58%","85%"],center:["50%","52%"],
        animationType:"scale",animationEasing:"elasticOut",
        itemStyle:{borderColor:"#fdf9f0",borderWidth:4,borderRadius:10,
          shadowBlur:30,shadowColor:"rgba(74,60,40,.4)",shadowOffsetY:12,shadowOffsetX:3,
          decal:{symbol:"rect",symbolSize:1,dashArrayX:[1,0],dashArrayY:[2,7],
            rotation:-0.62,color:"rgba(255,255,255,.14)"}},
        label:{show:false},
        emphasis:{scaleSize:13,itemStyle:{shadowBlur:40,shadowColor:"rgba(74,60,40,.5)",shadowOffsetY:16},label:{show:true,formatter:"{d}%",
          fontWeight:900,fontSize:15,color:INK,...ecLabelPill}},
        data:parts.map(([k,v])=>({name:sentimentLabel(k),value:v,
          itemStyle:{color:ecGrad(COLORS[k])}}))}]});
    $("#ratioRows").innerHTML = parts.map(([k,v]) =>
      `<div><span class="sq" style="background:${COLORS[k]}"></span>${sentimentLabel(k)}<b>${v} 件・${(v/total*100).toFixed(1)}%</b></div>`).join("");
    return;
  }
  const parts = [["bear",c.bear],["bull",c.bull],["neutral",c.neutral]];
  let acc = 0; const R=78, CIRC=2*Math.PI*R;
  const segs = parts.map(([k,v])=>{
    const frac=v/total, dash=frac*CIRC, off=-acc*CIRC; acc+=frac;
    return `<circle data-tip="${sentimentLabel(k)} ${v} 件・${(v/total*100).toFixed(1)}%" cx="100" cy="100" r="${R}" fill="none" stroke="${COLORS[k]}" stroke-width="30"
      stroke-dasharray="${dash.toFixed(1)} ${CIRC.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 100 100)"/>`;
  }).join("");
  $("#donut").innerHTML = `<svg viewBox="0 0 200 200" width="210" aria-hidden="true">${segs}
    <text class="count-num" data-count="${events.length}" data-dec="0" x="100" y="100" text-anchor="middle" font-size="42" font-weight="900" fill="#2b2723">${events.length}</text>
    <text x="100" y="128" text-anchor="middle" font-size="15" fill="#7a7264">事件總數</text></svg>`;
  $("#ratioRows").innerHTML = parts.map(([k,v]) =>
    `<div><span class="sq" style="background:${COLORS[k]}"></span>${sentimentLabel(k)}<b>${v} 件・${(v/total*100).toFixed(1)}%</b></div>`).join("");
}
function renderCategories(events){
  const catData=CATEGORIES.map(cat=>{
    const list=events.filter(e=>e.category===cat);
    return {cat,n:list.length,score:avg(judged(list).map(e=>e.score))};
  });
  const toggleCat=cat=>{
    state.category = state.category===cat ? "all" : cat;
    state.shown = 15; renderCategories(state.data.events); renderCategoryFilters(); renderEvents();
    const evSec=document.querySelector("#events");
    evSec.scrollIntoView({behavior:REDUCED?"auto":"smooth"});
    evSec.classList.remove("flash"); void evSec.offsetWidth; evSec.classList.add("flash");
  };
  if(window.echarts){
    const el=$("#categories"); el.innerHTML=""; ecBindResize();
    const bound=Math.max(1,Math.ceil(Math.max(...catData.map(d=>Math.abs(d.score)))*2)/2);
    const chart=ecMount(el,236);
    chart.setOption({...ecAnim(),
      tooltip:{...ecTip,formatter:p=>`${shortCat(catData[p.dataIndex].cat)} 平均 ${fmt(p.value)}・${catData[p.dataIndex].n} 件（點選篩選）`},
      grid:{left:4,right:52,top:6,bottom:2,containLabel:true},
      xAxis:{type:"value",min:-bound,max:bound,axisLabel:{show:false},
        splitLine:{lineStyle:{color:GRID,type:"dashed",opacity:.55}}},
      yAxis:{type:"category",inverse:true,
        data:catData.map(d=>`${shortCat(d.cat)}（${d.n}）`),
        axisLine:{show:false},axisTick:{show:false},
        axisLabel:{...ecAxisLabel,fontSize:13,color:"#4c463c"}},
      series:[{type:"bar",barWidth:16,...ecTrack,emphasis:ecBarEmph,cursor:"pointer",
        data:catData.map(d=>{const c=COLORS[sentimentOf(d.score)];return {value:+d.score.toFixed(2),
          itemStyle:{color:ecGrad(c,d.score>=0?"h":"hr"),...ecGlow(c),...ecBarFace,
            borderRadius:d.score>=0?[3,9,9,3]:[9,3,3,9],
            opacity:state.category==="all"||state.category===d.cat?1:.32}};}),
        label:{show:true,position:"right",formatter:p=>fmt(p.value),
          fontWeight:900,fontSize:13,color:INK,...ecLabelPill},
        markLine:{silent:true,symbol:"none",label:{show:false},
          lineStyle:{color:"#cbbd9d",width:1.5},data:[{xAxis:0}]}}]});
    chart.on("click",p=>toggleCat(catData[p.dataIndex].cat));
    el.insertAdjacentHTML("beforeend", catData.map(({cat,n,score})=>{
      const note=state.data.category_notes?.[cat]||"";
      return `<button type="button" class="cat ${state.category===cat?"active":""}" data-category="${esc(cat)}" aria-pressed="${state.category===cat}">
        <span class="cat-top"><span class="sq" style="background:${COLORS[sentimentOf(score)]}"></span>
        <span class="cat-name">${esc(shortCat(cat))}</span><span class="cat-count">（${n} 件）</span>
        <span class="cat-score" style="color:${COLORS[sentimentOf(score)]}">${fmt(score)}</span></span>
        ${note?`<p>${esc(note)}</p>`:""}</button>`;
    }).join(""));
    document.querySelectorAll(".cat").forEach(btn=>
      btn.addEventListener("click",()=>toggleCat(btn.dataset.category)));
    return;
  }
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
      <span class="bar"><i class="grow-x" style="left:${left}%;width:${pct}%;background:${COLORS[s]};transform-origin:${score<0?"100%":"0%"} 50%"></i></span>
      ${note?`<p>${esc(note)}</p>`:""}</button>`;
  }).join("");
  document.querySelectorAll(".cat").forEach(btn=>
    btn.addEventListener("click",()=>toggleCat(btn.dataset.category)));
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
  if(window.echarts){
    const el=$("#trendChart"); el.innerHTML=""; ecBindResize();
    const vals=all.map(p=>p.score??0);
    let lo=Math.min(0,...vals), hi=Math.max(0,...vals);
    const pad=Math.max(0.35,(hi-lo)*0.28); lo-=pad; hi+=pad;
    if(hi-lo<1.4){ const c=(hi+lo)/2; lo=c-0.7; hi=c+0.7; }
    ecMount(el,300).setOption({...ecAnim(),
      visualMap:{show:false,pieces:[{lt:0,color:GRAD.bear[1]},{gte:0,color:GRAD.bull[0]}]},
      tooltip:{...ecTip,trigger:"axis",
        formatter:ps=>{const p=all[ps[0].dataIndex];
          return `${p.day.slice(5).replace("-","/")} 平均 ${fmt(p.score??0)}・${p.n} 件`;}},
      grid:{left:8,right:36,top:36,bottom:4,containLabel:true},
      xAxis:{type:"category",boundaryGap:true,
        data:all.map(p=>p.day.slice(5).replace("-","/")),
        axisLine:{lineStyle:{color:"rgba(203,189,157,.55)"}},axisTick:{show:false},
        axisLabel:{...ecAxisLabel,fontSize:13,
          formatter:(v,i)=>`${v}\n${all[i].n} 件`}},
      yAxis:{type:"value",min:+lo.toFixed(2),max:+hi.toFixed(2),
        axisLabel:{...ecAxisLabel,formatter:v=>(v>0?"+":"")+v},
        splitLine:{lineStyle:{color:GRID,type:"dashed",opacity:.55}}},
      series:[{type:"line",smooth:.45,symbol:"circle",symbolSize:11,
        data:vals.map(v=>+v.toFixed(2)),
        lineStyle:{width:4.5,shadowBlur:22,shadowColor:"rgba(95,122,82,.55)",shadowOffsetY:8,shadowOffsetX:2},
        itemStyle:{color:GRAD.neutral[0],borderColor:"#fffdf8",borderWidth:2.5,
          shadowBlur:10,shadowColor:"rgba(169,138,75,.55)"},
        emphasis:{scale:1.7,itemStyle:{shadowBlur:18,shadowColor:"rgba(43,39,35,.45)"}},
        areaStyle:{color:ecArea(COLORS.bear)},
        markPoint:{symbol:"pin",symbolSize:42,silent:true,
          label:{color:"#fffdf8",fontWeight:900,fontSize:11,formatter:p=>fmt(p.value)},
          data:[{type:"max",itemStyle:{color:ecGrad(COLORS.bull)}},
                {type:"min",itemStyle:{color:ecGrad(COLORS.bear)}}]},
        label:{show:true,position:"top",distance:10,formatter:p=>fmt(p.value),
          fontWeight:800,fontSize:13,color:"#4c463c",...ecLabelPill},
        markLine:{silent:true,symbol:"none",label:{show:false},
          lineStyle:{color:"#b9ac8f"},data:[{yAxis:0}]}}]});
    return;
  }
  const W=620,H=300,P={l:44,r:42,t:34,b:52};
  const vals=all.map(p=>p.score??0);
  let lo=Math.min(0,...vals), hi=Math.max(0,...vals);
  const pad=Math.max(0.35,(hi-lo)*0.28); lo-=pad; hi+=pad;
  if(hi-lo<1.4){ const c=(hi+lo)/2; lo=c-0.7; hi=c+0.7; }
  const min=lo,max=hi;
  const step=(max-min)>4?2:(max-min)>2?1:0.5;
  const ticks=[]; for(let v=Math.ceil(min/step)*step; v<=max+1e-9; v+=step) ticks.push(+v.toFixed(2));
  if(!ticks.includes(0)) ticks.push(0);
  const X=i=>P.l+(W-P.l-P.r)*(i/(all.length-1));
  const xi = p=>all.indexOf(p);
  const Y=v=>P.t+(H-P.t-P.b)*(max-v)/(max-min);
  const grid=ticks.map(v=>`<line x1="${P.l}" x2="${W-P.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="${v===0?"#b9ac8f":"#eee3cd"}"/>
    <text x="${P.l-8}" y="${Y(v)+5}" text-anchor="end" fill="#7a7264" font-size="14">${v>0?"+":""}${v}</text>`).join("");
  const line=all.map((p,i)=>`${i?"L":"M"}${X(i).toFixed(1)},${Y(p.score??0).toFixed(1)}`).join(" ");
  const area=`${line} L${X(all.length-1).toFixed(1)},${Y(0)} L${X(0).toFixed(1)},${Y(0)} Z`;
  const dots=all.map((p,i)=>`<circle class="pop-dot" data-tip="${p.day.slice(5).replace("-","/")} 平均 ${fmt(p.score??0)}・${p.n} 件" style="animation-delay:${350+i*140}ms" cx="${X(i)}" cy="${Y(p.score??0)}" r="6" fill="#a98a4b" stroke="#fffdf8" stroke-width="2"/>
    <text x="${X(i)}" y="${Y(p.score??0)-14}" text-anchor="middle" font-weight="800" fill="#4c463c">${fmt(p.score??0)}</text>
    <text x="${X(i)}" y="${H-24}" text-anchor="middle" fill="#5c5546" font-weight="700">${p.day.slice(5).replace("-","/")}</text>
    <text x="${X(i)}" y="${H-5}" text-anchor="middle" fill="#7a7264" font-size="13">${p.n} 件</text>`).join("");
  $("#trendChart").innerHTML=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="每日平均影響分折線圖">${grid}
    <path class="fade-area" d="${area}" fill="#5f7a52" opacity=".12"/><path class="draw-line" pathLength="100" d="${line}" fill="none" stroke="#5f7a52" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>${dots}</svg>`;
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
      <rect class="grow-x-svg" data-tip="${esc(r.label)} ${esc(r.text)}" style="transform-origin:${r.value>=0?0:100}% 50%;animation-delay:${i*70}ms" x="${x.toFixed(1)}" y="${y+3}" width="${w.toFixed(1)}" height="15" rx="7" fill="${color}"/>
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
      return `<rect class="grow-bar" data-tip="${fmtDate(item.date)} 外資 ${v>=0?"買超":"賣超"} ${Math.abs(v).toFixed(1)}億" style="transform-origin:50% ${v>=0?100:0}%;animation-delay:${i*70}ms" x="${(cx-bw/2).toFixed(1)}" y="${y.toFixed(1)}" width="${bw}" height="${bh.toFixed(1)}" rx="6" fill="${color}"/>
        <text x="${cx}" y="${labelY.toFixed(1)}" text-anchor="middle" font-size="12" font-weight="800" fill="${color}">${fmtYi(v)}</text>
        <text x="${cx}" y="${H-6}" text-anchor="middle" font-size="12" font-weight="700" fill="#7a7263">${fmtDate(item.date)}</text>`;
    }).join("");
    const total=chips.foreign_total_yi!=null?chips.foreign_total_yi
      :f5.reduce((sum,i)=>sum+i.net_yi,0);
    const totalColor=total>0.05?COLORS.bull:total<-0.05?COLORS.bear:COLORS.neutral;
    html+=`<p class="chips-sub">外資買賣超（億元）</p>`
      +(window.echarts?`<div class="ec-foreign"></div>`
        :`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="外資五日買賣超">
        <line x1="4" y1="${zeroY}" x2="${W-4}" y2="${zeroY}" stroke="#d8cbb2" stroke-width="1.5"/>${bars}</svg>`)
      +`<p class="chips-total">5日合計<strong style="color:${totalColor}">${total>=0?"買超":"賣超"} ${Math.abs(total).toFixed(0)}億</strong></p>`;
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
      spark=window.echarts?`<div class="ec-margin"></div>`
        :`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="融資餘額五日走勢">
        <path class="draw-line" pathLength="100" d="${line}" fill="none" stroke="#a98a4b" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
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
  if(window.echarts){
    ecBindResize();
    const fEl=el.querySelector(".ec-foreign");
    if(fEl && f5.length) ecMount(fEl,178).setOption({...ecAnim(),
      tooltip:{...ecTip,formatter:p=>{const i=f5[p.dataIndex];
        return `${fmtDate(i.date)} 外資 ${i.net_yi>=0?"買超":"賣超"} ${Math.abs(i.net_yi).toFixed(1)}億`;}},
      grid:{left:24,right:24,top:30,bottom:2,containLabel:true},
      xAxis:{type:"category",data:f5.map(i=>fmtDate(i.date)),
        axisLine:{lineStyle:{color:"rgba(203,189,157,.55)"}},axisTick:{show:false},
        axisLabel:{...ecAxisLabel}},
      yAxis:{type:"value",axisLabel:{show:false},
        splitLine:{lineStyle:{color:GRID,type:"dashed",opacity:.55}}},
      series:[{type:"bar",barWidth:"48%",...ecTrack,emphasis:ecBarEmph,
        data:f5.map(i=>{const c=i.net_yi>0.05?COLORS.bull:i.net_yi<-0.05?COLORS.bear:COLORS.neutral;
          return {value:+i.net_yi.toFixed(1),
          itemStyle:{color:ecGrad(c,i.net_yi>=0?"vr":"v"),...ecGlow(c),...ecBarFace,
            borderRadius:i.net_yi>=0?[8,8,3,3]:[3,3,8,8]}};}),
        label:{show:true,position:"outside",formatter:p=>fmtYi(p.value),
          fontWeight:800,fontSize:12,color:INK,...ecLabelPill},
        markLine:{silent:true,symbol:"none",label:{show:false},
          lineStyle:{color:"#cbbd9d",width:1.5},data:[{yAxis:0}]}}]});
    const mEl=el.querySelector(".ec-margin");
    const series=(margin?.series||[]).filter(i=>i && i.balance_yi!=null);
    if(mEl && series.length>=2) ecMount(mEl,84).setOption({...ecAnim(),
      tooltip:{...ecTip,trigger:"axis",formatter:ps=>{const i=series[ps[0].dataIndex];
        return `${fmtDate(i.date)} 融資餘額 ${i.balance_yi.toLocaleString()}億`;}},
      grid:{left:14,right:14,top:14,bottom:2,containLabel:true},
      xAxis:{type:"category",boundaryGap:false,data:series.map(i=>fmtDate(i.date)),
        axisLine:{show:false},axisTick:{show:false},axisLabel:{...ecAxisLabel,fontSize:11}},
      yAxis:{type:"value",scale:true,axisLabel:{show:false},splitLine:{show:false}},
      series:[{type:"line",smooth:.45,symbol:"circle",symbolSize:8,
        data:series.map(i=>i.balance_yi),
        lineStyle:{width:3,color:{type:"linear",x:0,y:0,x2:1,y2:0,colorStops:[
          {offset:0,color:GRAD.neutral[0]},{offset:1,color:GRAD.neutral[1]}]},
          shadowBlur:20,shadowColor:"rgba(169,138,75,.6)",shadowOffsetY:7,shadowOffsetX:2},
        itemStyle:{color:GRAD.neutral[0],borderColor:"#fffdf8",borderWidth:2,
          shadowBlur:8,shadowColor:"rgba(169,138,75,.55)"},
        emphasis:{scale:1.7},
        areaStyle:{color:ecArea(COLORS.neutral)}}]});
  }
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
  const idxEl=$("#morningIndices");
  if(window.echarts && idxRows.length){
    idxEl.innerHTML=""; ecBindResize();
    ecMount(idxEl,idxRows.length*40+16).setOption({...ecAnim(),
      tooltip:{...ecTip,formatter:p=>`${p.name} ${idxRows[p.dataIndex].text}`},
      grid:{left:4,right:58,top:4,bottom:2,containLabel:true},
      xAxis:{type:"value",axisLabel:{show:false},
        splitLine:{lineStyle:{color:GRID,type:"dashed",opacity:.55}}},
      yAxis:{type:"category",inverse:true,data:idxRows.map(r=>r.label),
        axisLine:{show:false},axisTick:{show:false},
        axisLabel:{...ecAxisLabel,fontSize:13,color:"#4c463c"}},
      series:[{type:"bar",barWidth:17,...ecTrack,emphasis:ecBarEmph,
        data:idxRows.map(r=>{const c=r.value>0.05?COLORS.bull:r.value<-0.05?COLORS.bear:COLORS.neutral;
          return {value:r.value,
          itemStyle:{color:ecGrad(c,r.value>=0?"h":"hr"),...ecGlow(c),...ecBarFace,
            borderRadius:r.value>=0?[3,9,9,3]:[9,3,3,9]}};}),
        label:{show:true,position:"right",
          formatter:p=>idxRows[p.dataIndex].text,
          fontWeight:800,fontSize:13,color:INK,...ecLabelPill},
        markLine:{silent:true,symbol:"none",label:{show:false},
          lineStyle:{color:"#cbbd9d",width:1.5},data:[{xAxis:0}]}}]});
    idxEl.insertAdjacentHTML("beforeend",`<p class="hint">最新交易日收盤漲跌（%）</p>`);
  } else {
    idxEl.innerHTML = morningBars(idxRows)
      + `<p class="hint">最新交易日收盤漲跌（%）</p>`;
  }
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
    <path class="draw-line" pathLength="100" d="${line}" fill="none" stroke="${color}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
    ${series.map((v,i)=>`<circle class="pop-dot" data-tip="${Number(v).toLocaleString()}" style="animation-delay:${300+i*150}ms" cx="${X(i)}" cy="${Y(v)}" r="${i===series.length-1?8:6}" fill="${color}"/>`).join("")}
    <text x="${X(0)-12}" y="${Y(series[0])+6}" text-anchor="end" font-size="20" font-weight="800" fill="#4c463c">${Number(series[0]).toLocaleString()}</text>
    <text x="${X(series.length-1)+14}" y="${Y(series.at(-1))+6}" font-size="20" font-weight="800" fill="#4c463c">${Number(series.at(-1)).toLocaleString()}</text></svg>`;
}
function marketBox(el,m){
  if(!m||m.value==null){ el.innerHTML=`<p class="hint">資料更新中。</p>`; return; }
  const ch=m.change7d;
  const useEc=window.echarts && m.series && m.series.length>=2;
  el.innerHTML=`<div><span class="market-value" data-count="${Number(m.value)||0}" data-dec="${String(m.value).includes(".")?String(m.value).split(".")[1].length:0}">${esc(m.value)}</span>
    ${ch==null?"":`<span class="market-change ${ch>=0?"up":"down"}">五日 ${ch>=0?"+":""}${ch}%</span>`}
    <span class="muted">${esc(m.unit||"")}</span></div>
    ${useEc?`<div class="ec-market"></div>`:sparkline(m.series,"#a98a4b")}
    <p>${esc(m.note||"")}</p><p class="hint">${esc(m.source_label||"")}</p>`;
  if(useEc){
    ecBindResize();
    const series=m.series;
    ecMount(el.querySelector(".ec-market"),215).setOption({...ecAnim(),
      tooltip:{...ecTip,trigger:"axis",
        formatter:ps=>`${Number(series[ps[0].dataIndex]).toLocaleString()} ${esc(m.unit||"")}`},
      grid:{left:46,right:46,top:32,bottom:8,containLabel:false},
      xAxis:{type:"category",boundaryGap:false,data:series.map((_,i)=>i+1),
        axisLine:{show:false},axisTick:{show:false},axisLabel:{show:false}},
      yAxis:{type:"value",scale:true,axisLabel:{show:false},
        splitLine:{lineStyle:{color:GRID,type:"dashed",opacity:.55}}},
      series:[{type:"line",smooth:.45,symbol:"circle",symbolSize:10,
        data:series,
        lineStyle:{width:4,color:{type:"linear",x:0,y:0,x2:1,y2:0,colorStops:[
          {offset:0,color:GRAD.neutral[0]},{offset:.55,color:"#b4552d"},{offset:1,color:GRAD.neutral[1]}]},
          shadowBlur:24,shadowColor:"rgba(169,138,75,.6)",shadowOffsetY:8,shadowOffsetX:2},
        itemStyle:{color:GRAD.neutral[0],borderColor:"#fffdf8",borderWidth:2.5,
          shadowBlur:10,shadowColor:"rgba(169,138,75,.55)"},
        emphasis:{scale:1.7,itemStyle:{shadowBlur:18,shadowColor:"rgba(43,39,35,.45)"}},
        areaStyle:{color:ecArea(COLORS.neutral)},
        label:{show:true,fontWeight:800,fontSize:14,color:"#4c463c",...ecLabelPill,
          formatter:p=>(p.dataIndex===0||p.dataIndex===series.length-1)
            ?Number(p.value).toLocaleString():""}}]});
  }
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
  $("#eventList").innerHTML=list.slice(0,state.shown).map((e,idx)=>{
    const pending=isPending(e), s=pending?"neutral":sentimentOf(e.score), open=state.open.has(e.id);
    const tags=(e.companies||[]).map(c=>`<button type="button" class="${s}" data-tag="${esc(c)}">${esc(c)}</button>`).join("");
    return `<article class="event" style="animation-delay:${Math.min(idx,10)*35}ms">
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
    // 只開合這一列的判讀，不重建整個清單（重建會讓每列進場動畫重播、畫面閃一下）
    const id=b.dataset.open;
    const ev=(state.data.events||[]).find(e=>e.id===id);
    if(!ev || isPending(ev)) return;
    const detail=b.parentElement.querySelector(".event-detail");
    const setArrow=open=>{ b.setAttribute("aria-expanded",open);
      b.textContent=`${ev.title} ${open?"▴":"▾"}`; };
    if(detail){
      state.open.delete(id); setArrow(false);
      if(REDUCED){ detail.remove(); return; }
      detail.style.height=detail.scrollHeight+"px";
      requestAnimationFrame(()=>{ detail.style.height="0px"; detail.style.opacity="0";
        detail.style.paddingTop="0"; detail.style.paddingBottom="0"; detail.style.margin="0"; });
      setTimeout(()=>detail.remove(),320);
    }else{
      state.open.add(id); setArrow(true);
      const s=sentimentOf(ev.score);
      const div=document.createElement("div");
      div.className="event-detail";
      div.innerHTML=`<strong>判讀：</strong>${esc(ev.rationale||"")}
          <br><strong>傾向：</strong>${sentimentLabel(s)}（影響分 ${fmt(ev.score,1)}）`;
      b.parentElement.querySelector(".event-summary").after(div);
      if(REDUCED) return;
      const h=div.scrollHeight;
      div.style.height="0px"; div.style.opacity="0";
      div.style.paddingTop="0"; div.style.paddingBottom="0"; div.style.margin="0";
      requestAnimationFrame(()=>{ div.style.height=h+"px"; div.style.opacity="1";
        div.style.paddingTop=""; div.style.paddingBottom=""; div.style.margin=""; });
      setTimeout(()=>{ div.style.height=""; },340);
    }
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
// ===== 動態呈現：進場淡入上浮、數字跳動、導覽 scrollspy（尊重 prefers-reduced-motion） =====
const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
if(!REDUCED) document.documentElement.classList.add("js-anim");
setTimeout(()=>document.querySelectorAll(".hero,.card,.stat-strip,.photo-banner").forEach(el=>el.classList.add("in")),2500);
if(window.gsap && !REDUCED) document.documentElement.classList.add("gsap-on");
function countUp(el){
  const target=parseFloat(el.dataset.count), dec=+el.dataset.dec||0, sign=el.dataset.sign;
  if(!isFinite(target)) return;
  if(REDUCED){ el.textContent=(sign&&target>0?"+":"")+target.toLocaleString(undefined,{minimumFractionDigits:dec,maximumFractionDigits:dec}); return; }
  if(window.gsap){
    const obj={v:0};
    gsap.to(obj,{v:target,duration:1.15,ease:"power3.out",onUpdate:()=>{
      el.textContent=(sign&&obj.v>0?"+":"")+obj.v.toLocaleString(undefined,{minimumFractionDigits:dec,maximumFractionDigits:dec});
    }});
    return;
  }
  const t0=performance.now(), dur=1100;
  const tick=t=>{
    const k=Math.min(1,(t-t0)/dur), e=1-Math.pow(1-k,3), v=target*e;
    el.textContent=(sign&&v>0?"+":"")+v.toLocaleString(undefined,{minimumFractionDigits:dec,maximumFractionDigits:dec});
    if(k<1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

// ===== 互動 UI：tooltip、篩選滑動膠囊、回到頂部 =====
function paintThumb(c){
  if(!c) return;
  let thumb=c.querySelector(".seg-thumb");
  if(!thumb){ thumb=document.createElement("span"); thumb.className="seg-thumb"; c.prepend(thumb); c.classList.add("has-thumb"); }
  const active=c.querySelector("button.active");
  if(!active){ thumb.style.opacity="0"; return; }
  thumb.style.opacity="1";
  thumb.style.left=active.offsetLeft+"px"; thumb.style.top=active.offsetTop+"px";
  thumb.style.width=active.offsetWidth+"px"; thumb.style.height=active.offsetHeight+"px";
  const s=active.dataset.sentiment;
  thumb.style.background=s==="bull"?"#b5563c":s==="bear"?"#5f7a52":s==="neutral"?"#c9a45c":"#2b2723";
}
function initInteractions(){
  // tooltip（滑鼠跟隨＋觸控點按）
  const tip=document.createElement("div"); tip.id="tooltip"; document.body.appendChild(tip);
  const show=(el,x,y)=>{ tip.textContent=el.dataset.tip;
    tip.style.left=Math.max(70,Math.min(innerWidth-70,x))+"px"; tip.style.top=y+"px"; tip.classList.add("show"); };
  document.addEventListener("mouseover",e=>{ const el=e.target.closest("[data-tip]"); if(el) show(el,e.clientX,e.clientY); });
  document.addEventListener("mousemove",e=>{ if(tip.classList.contains("show")){
    tip.style.left=Math.max(70,Math.min(innerWidth-70,e.clientX))+"px"; tip.style.top=e.clientY+"px"; } });
  document.addEventListener("mouseout",e=>{ if(e.target.closest("[data-tip]")) tip.classList.remove("show"); });
  document.addEventListener("touchstart",e=>{ const el=e.target.closest("[data-tip]");
    if(el){ const r=el.getBoundingClientRect(); show(el,r.left+r.width/2,r.top); setTimeout(()=>tip.classList.remove("show"),1800); } },{passive:true});
  // 篩選滑動指示（分類篩選會重繪，用 MutationObserver 跟上）
  const segs=["#sentimentFilters","#categoryFilters"].map(sel=>$(sel)).filter(Boolean);
  const paintAll=()=>requestAnimationFrame(()=>segs.forEach(paintThumb));
  paintAll(); addEventListener("resize",paintAll);
  segs.forEach(c=>new MutationObserver(muts=>{
    if(muts.every(m=>m.target.classList?.contains("seg-thumb"))) return;
    paintAll();
  }).observe(c,{childList:true,subtree:true,attributes:true,attributeFilter:["class"]}));
  // 回到頂部
  const toTop=document.createElement("button"); toTop.id="toTop"; toTop.type="button";
  toTop.textContent="↑"; toTop.setAttribute("aria-label","回到頂部"); document.body.appendChild(toTop);
  addEventListener("scroll",()=>toTop.classList.toggle("show",scrollY>600),{passive:true});
  toTop.addEventListener("click",()=>scrollTo({top:0,behavior:REDUCED?"auto":"smooth"}));
}

let motionInit=false;
function initMotion(){
  document.querySelectorAll("[data-count]").forEach(countUp);
  if(motionInit) return; motionInit=true;
  initInteractions();
  if(REDUCED || !("IntersectionObserver" in window)){
    document.querySelectorAll(".card,.hero,.stat-strip,.photo-banner").forEach(el=>el.classList.add("in")); return;
  }
  const io=new IntersectionObserver(es=>es.forEach(en=>{
    if(!en.isIntersecting) return;
    const el=en.target; io.unobserve(el);
    if(window.gsap){
      // GSAP 接管進場（.gsap-on 已停用 CSS transition，避免雙重動畫）
      el.classList.add("in");
      gsap.fromTo(el,{y:26,autoAlpha:0},
        {y:0,autoAlpha:1,duration:.75,ease:"power3.out",
         delay:(+el.dataset.stagger||0)*.07,clearProps:"transform,opacity,visibility"});
    } else el.classList.add("in");
  }),{threshold:.08,rootMargin:"0px 0px -40px 0px"});
  document.querySelectorAll(".hero,.stat-strip,.photo-banner,.card").forEach((el,i)=>{
    el.dataset.stagger=Math.min(i,3);
    if(!window.gsap) el.style.transitionDelay=(Math.min(i,3)*70)+"ms";
    io.observe(el);
  });
  if(window.gsap){
    // hover 微動（GSAP，取代 CSS hover 位移避免衝突）
    document.querySelectorAll(".card").forEach(el=>{
      el.addEventListener("mouseenter",()=>gsap.to(el,{y:-3,duration:.35,ease:"power2.out",overwrite:"auto"}));
      el.addEventListener("mouseleave",()=>gsap.to(el,{y:0,duration:.35,ease:"power2.out",overwrite:"auto",clearProps:"transform"}));
    });
  }
  // ScrollTrigger 捲動視差：Hero 與圖片橫幅背景緩移（CDN 缺席自動略過）
  if(window.gsap && window.ScrollTrigger){
    gsap.registerPlugin(ScrollTrigger);
    gsap.to(".hero",{backgroundPositionY:"62%",ease:"none",
      scrollTrigger:{trigger:".hero",start:"top top",end:"bottom top",scrub:true}});
    document.querySelectorAll("[data-parallax]").forEach(el=>{
      gsap.fromTo(el,{backgroundPositionY:"32%"},{backgroundPositionY:"68%",ease:"none",
        scrollTrigger:{trigger:el,start:"top bottom",end:"bottom top",scrub:true}});
    });
    gsap.utils.toArray(".stat").forEach((el,i)=>{
      gsap.from(el,{y:22,autoAlpha:0,duration:.7,delay:i*.09,ease:"power3.out",
        scrollTrigger:{trigger:".stat-strip",start:"top 88%",once:true}});
    });
  }
  // 導覽膠囊 scrollspy：目前區塊對應連結變深色膠囊
  const links=[...document.querySelectorAll(".topnav a")];
  const spy=new IntersectionObserver(es=>es.forEach(en=>{
    if(en.isIntersecting) links.forEach(a=>a.classList.toggle("active",a.getAttribute("href")==="#"+en.target.id));
  }),{rootMargin:"-35% 0px -55% 0px"});
  ["overview","trend","markets","events"].forEach(id=>{ const el=document.getElementById(id); if(el) spy.observe(el); });
}

load();
