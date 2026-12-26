"""集中在浏览器页面内执行的 JS 片段与平台选择器。

适配策略集中在 FIND_PLAYER / STATE / SET_SPEED 相关脚本：
1. 优先标准 HTML5 <video> 与可见倍速控件（不依赖框架私有对象）。
2. el.__vue__ / $children 仅作为 Vue 2 兼容兜底适配器。
后续适配 Vue 3 或其它平台时优先在这里新增/调整适配器与选择器。
"""

FIND_PLAYER = r"""
(function(){
  function alive() {
    try { return !!(window.__player && (typeof window.__player.isAlive !== "function" || window.__player.isAlive())); }
    catch (e) { return false; }
  }
  if (alive()) return "cached";
  window.__player = null;
  function wrapVideo(v) {
    return {
      __kind: "html5", __video: v,
      isAlive: function(){ return !!v && v.isConnected !== false; },
      paused: function(){ return v.paused; },
      getCurrentTime: function(){ return v.currentTime || 0; },
      getDuration: function(){ return isFinite(v.duration) ? v.duration : 0; },
      play: function(){ try { var r = v.play(); if (r && r.catch) r.catch(function(){}); } catch (e) {} },
      mute: function(){ v.muted = true; },
      muted: function(){ return !!v.muted; },
      getRate: function(){ return v.playbackRate || 0; }
    };
  }
  var videos = Array.prototype.slice.call(document.querySelectorAll("video"));
  var v = null;
  for (var i = 0; i < videos.length; i++) {
    if (videos[i].getClientRects().length > 0) { v = videos[i]; break; }
  }
  v = v || videos[0] || null;
  if (v) { window.__player = wrapVideo(v); window.__playerKind = "html5"; return "ok"; }
  var seen = [], target = null;
  function sc(c) {
    if (!c || typeof c !== "object" || target || seen.indexOf(c) >= 0) return;
    seen.push(c);
    try {
      var ps = Object.keys(c);
      for (var i = 0; i < ps.length; i++) {
        try {
          var val = c[ps[i]];
          if (val && typeof val === "object" && typeof val.play === "function" && typeof val.getCurrentTime === "function") { target = val; return; }
        } catch (e) {}
      }
    } catch (e) {}
    var ch = [];
    try { ch = c.$children || []; } catch (e) {}
    for (var j = 0; j < ch.length; j++) { sc(ch[j]); if (target) return; }
  }
  var all = document.querySelectorAll("*");
  for (var i = 0; i < all.length && !target; i++) { var comp = all[i].__vue__; if (comp) sc(comp); }
  if (target) {
    window.__player = {
      __kind: "vue2", __video: null,
      isAlive: function(){ return typeof target.play === "function"; },
      paused: function(){ return typeof target.paused === "function" ? target.paused() : !!target.paused; },
      getCurrentTime: function(){ return typeof target.getCurrentTime === "function" ? target.getCurrentTime() : (target.currentTime || 0); },
      getDuration: function(){ return typeof target.getDuration === "function" ? target.getDuration() : (target.duration || 0); },
      play: function(){ try { target.play(); } catch (e) {} },
      mute: function(){ try { if (typeof target.mute === "function") target.mute(); } catch (e) {} },
      muted: function(){ try { return typeof target.muted === "function" ? target.muted() : !!target.muted; } catch (e) { return true; } },
      getRate: function(){
        try {
          if (typeof target.getPlaybackRate === "function") return target.getPlaybackRate();
          if (typeof target.getRate === "function") return target.getRate();
          if (target.playbackRate !== undefined) return target.playbackRate;
          return typeof target.rate === "function" ? target.rate() : (target.rate || 0);
        } catch (e) { return 0; }
      }
    };
    window.__playerKind = "vue2";
    return "ok";
  }
  return "noplayer";
})()
"""

STATE = r"""
(function(){
  var href=location.href;
  var cid=(href.match(/\/play\/([a-f0-9-]+)/)||[])[1]||"";
  var wid=(href.match(/workshopId=([a-f0-9-]+)/)||[])[1]||"";
  var out={play:href.indexOf("/play/")>=0, cid:cid, wid:wid, ct:-1,dur:-1,rs:-1,paused:"?",rate:0,playerKind:window.__playerKind||""};
  var p=window.__player;
  if(p){
    try{ out.paused=p.paused(); }catch(e){}
    try{ out.ct=Math.round(p.getCurrentTime()*10)/10; }catch(e){}
    try{ out.dur=Math.round(p.getDuration()); }catch(e){}
  }
  var v=(p && p.__video) || document.querySelector("video");
  if(v){
    out.rs=v.readyState; out.rate=v.playbackRate;
    if(out.ct < 0 && typeof v.currentTime === "number") out.ct=Math.round(v.currentTime*10)/10;
    if(out.dur < 0 && isFinite(v.duration)) out.dur=Math.round(v.duration);
    if(out.paused === "?" && typeof v.paused === "boolean") out.paused=v.paused;
  }
  if(p && !out.rate){ try{ out.rate=p.getRate() || 0; }catch(e){} }
  var lab=document.querySelector(".current-rate");
  out.hasRateLabel=!!lab;
  out.label=(lab?lab.textContent.trim():"");
  var pe=document.querySelector(".el-progress__text");
  if(pe){ out.prog=pe.textContent.trim(); }
  else {
    var prog=[...document.querySelectorAll("*")].filter(e=>e.children.length===0 && /%$/.test(e.textContent.trim()) && e.getBoundingClientRect().width>0).map(e=>e.textContent.trim());
    out.prog=(prog[0]||"");
  }
  return JSON.stringify(out);
})()
"""

SETUP = r"""
(function(){
  var p=window.__player; if(!p) return "noplayer";
  try{ if(!p.muted()) p.mute(); }catch(e){}
  try{ if(p.paused()) p.play(); }catch(e){}
  var v=(p && p.__video) || document.querySelector("video");
  var lab=document.querySelector(".current-rate");
  return JSON.stringify({paused:p.paused(),ct:Math.round(p.getCurrentTime()*10)/10,dur:Math.round(p.getDuration()),rate:(v?v.playbackRate:(p.getRate ? p.getRate() : 0)),label:(lab?lab.textContent.trim():"")});
})()
"""

# 用播放器自己的倍速菜单（可见控件）设置 2x，保证界面显示与内部状态同步
OPEN_RATE_MENU = r"""
(function(){ var cur=document.querySelector(".current-rate"); if(!cur) return "nocur"; cur.click(); return "ok"; })()
"""
PICK_2X = r"""
(function(){
  var lis=[...document.querySelectorAll("li,[role=menuitem],.el-dropdown-menu__item")];
  var li=lis.find(function(x){return x.textContent.trim()==="2.0x";}) || lis.find(function(x){return x.textContent.trim()==="2x";});
  if(!li) return "no2x";
  li.click(); return "ok";
})()
"""
# 无自定义倍速控件时的标准 HTML5 <video> 倍速设置（平台 UI 标签存在时仍要求界面同步回读）
SET_HTML5_RATE = r"""
(function(){
  var v=(window.__player && window.__player.__video) || document.querySelector("video");
  if(!v) return 0;
  try{ v.playbackRate = 2; }catch(e){ return 0; }
  return v.playbackRate || 0;
})()
"""
VIDEO_CENTER_JS = r"""
(function(){var v=document.querySelector("video");if(!v)return null;var r=v.getBoundingClientRect();return JSON.stringify({x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)});})()
"""
REPLAY_BUTTON_JS = r"""
(function(){var b=document.querySelector(".prism-big-play-btn,.vjs-big-play-button");if(!b)return null;var x=b.getBoundingClientRect();return JSON.stringify({x:Math.round(x.x+x.width/2),y:Math.round(x.y+x.height/2)});})()
"""

ENTER_JS = r"""
(function(){
  var all=[...document.querySelectorAll("button,.edit-block")];
  var els=all.filter(function(e){
    return /(我要学习|继续学习|立即学习|立即报名|解锁并立即学习)/.test(e.textContent.trim())
      && e.getBoundingClientRect().width>0;
  });
  if(!els.length){
    els=[...document.querySelectorAll("*")].filter(function(e){
      return e.children.length===0 && /^(我要学习|继续学习|立即学习|立即报名)$/.test(e.textContent.trim())
        && e.getBoundingClientRect().width>0;
    });
  }
  if(!els.length) return "nobtn";
  var el=els[0];
  el.scrollIntoView({block:"center"});
  var b=el.getBoundingClientRect();
  return JSON.stringify({x:Math.round(b.x+b.width/2),y:Math.round(b.y+b.height/2)});
})()
"""

# Element UI keeps hidden tab panels and fixed-column copies in the DOM.
_PAGE_JS = r"""
const visible = e => !!e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== "hidden";
const text = e => e ? e.textContent.trim() : "";
function pager(root) {
  const p = [...root.querySelectorAll(".el-pagination")].filter(visible);
  if (p.length > 1) return {error:"页面含多个分页栏"};
  if (!p.length) return {page:null,next:false,total:null};
  const next = p[0].querySelector(".btn-next");
  const active = p[0].querySelector(".el-pager .active,.el-pager .is-active,[aria-current=page]");
  const total = text(p[0].querySelector(".el-pagination__total")).replaceAll(",","").match(/\d+/);
  if (!next) return {error:"分页栏缺少下一页控件"};
  return {page:active ? Number(text(active)) : null, next:!(next.disabled ||
    next.getAttribute("aria-disabled")==="true" || next.classList.contains("disabled")),
    total:total ? Number(total[0]) : null};
}
"""
_TABLE_JS = _PAGE_JS + r"""
const tables = [...document.querySelectorAll("table")].filter(t =>
  visible(t) && t.tBodies.length && !t.closest(".el-table__fixed,.el-table__fixed-right"));
if (tables.length !== 1) return {waiting:true};
const table = tables[0];
const rows = [...table.tBodies].flatMap(b => [...b.rows]).filter(visible);
const items = rows.map(row => {
  const c = row.cells;
  return {type:text(c[0]), title:text(c[1]), prog:text(c[4]), act:text(c[5])};
});
const controls = pager(document);
const busy = [...document.querySelectorAll(".el-loading-mask,[aria-busy=true]")].some(visible);
const empty = [...document.querySelectorAll(".el-table__empty-text,[data-empty]")]
  .some(e=>visible(e) && /暂无数据|暂无课程|没有课程/.test(text(e)));
"""
READ_TABLE = "(() => {" + _TABLE_JS + """
return JSON.stringify({...controls, rows:items, waiting:busy || (!items.length && !empty)
  || items.some(r=>!r.type || !r.title || !(r.prog || r.act))});
})()
"""
NEXT_PAGE = r"""(() => {
const bs=[...document.querySelectorAll(".el-pagination .btn-next")].filter(b=>b.getClientRects().length);
if(bs.length!==1 || bs[0].disabled || bs[0].getAttribute("aria-disabled")==="true") return false;
bs[0].click(); return true;
})()"""

DETECT_BLOCK = r"""
(function(){
  const visible=e=>!!e && e.getClientRects().length>0 && getComputedStyle(e).visibility!=="hidden";
  const text=document.body ? document.body.innerText : "";
  const panels=[...document.querySelectorAll('[role=dialog],.el-dialog,form,.login-panel,.captcha')]
    .filter(visible).map(e=>e.innerText).join("\n");
  if (/验证码|安全验证|滑动.*验证/.test(panels) ||
      [...document.querySelectorAll('input[placeholder*=验证码],iframe[src*=captcha]')].some(visible)) return "captcha";
  if (/密码登录|短信登录|统一手机号登录|请先登录|请重新登录|登录已失效|登录已过期/.test(text) ||
      [...document.querySelectorAll('input[type=password]')].some(visible) ||
      /\/(?:login|signin)(?:[/?#]|$)/i.test(location.href)) return "login";
  if (/^(?:请输入)?验证码$|请完成.{0,5}验证|请.{0,3}输入验证码/m.test(text)) return "captcha";
  if (/操作过于频繁|访问过于频繁|同时学习.{0,12}限制|学习并发.{0,12}限制|已达.{0,10}并发上限|访问受限|禁止多开|不能同时学习/.test(text)) return "restriction";
  if (/4008|缓冲数据超时/.test(text)) return "4008";
  if (/已下架/.test(text)) return "removed";
  if (/需要访问互联网/.test(text)) return "network";
  return "";
})()
"""

_LIBRARY_PATH = "/portal/#/centralizedResource"
_LIBRARY_TABS = _PAGE_JS + r"""
const visibleTab = e => visible(e) && !!text(e);
const standard = [...document.querySelectorAll('[role=tab],.el-tabs__item')].filter(visibleTab);
let tabs = standard;
if (!tabs.length) {
  const roots = [...document.querySelectorAll('.centralizedr-inner')].filter(visibleTab);
  tabs = roots.flatMap(root => {
    const items = [...root.querySelectorAll('[role=tab],.tab-item,.tabs-item,.tab,li,button,a,span')]
      .filter(e => visibleTab(e) && text(e) !== "换一换");
    if (!items.length) return [root];
    return items.filter(e => !items.some(other => other !== e && other.contains(e)));
  });
}
const selected = t => [t,t.parentElement,...t.querySelectorAll("span")].some(e =>
  e && (e===t || e.contains(t) && tabs.filter(other=>e.contains(other)).length === 1 || t.contains(e)) &&
  (e.getAttribute('aria-selected')==="true" || e.matches(".active,.is-active,.selected,.on,.current,[data-active=true]")));
"""
_LIBRARY_JS = _LIBRARY_TABS + r"""
const names = tabs.map(text);
const active = tabs.filter(selected);
const activeName = active.length === 1 ? text(active[0]) : "";
const panelId = active.length === 1 ? active[0].getAttribute('aria-controls') : "";
const panel = panelId ? document.getElementById(panelId) : null;
const scope = panel || document;
const base = {names, active:activeName, panel:panel ? panel.id : ""};
if (!activeName || (panelId && (!panel || !visible(panel))) ||
    [...scope.querySelectorAll(".el-loading-mask,[aria-busy=true]")].some(visible))
  return {...base, waiting:true};
const lists = new Set();
for (const el of [scope,...scope.querySelectorAll("*")]) {
  if (el !== document && !visible(el)) continue;
  let c = el.__vue__;
  while(c) {
    if (Array.isArray(c.$data?.tableList) && visible(c.$el) &&
        (scope === document || scope.contains(c.$el))) lists.add(c.$data.tableList);
    c = c.$parent;
  }
}
if (lists.size > 1) return {...base,waiting:true};
let rows = [];
if (lists.size) rows = [...lists][0].map(x=>({wid:x.knowledgeId,title:x.title}));
else {
  for (const link of [...scope.querySelectorAll("a[href]")].filter(visible)) {
    const u = new URL(link.href), [path, q] = u.hash.slice(1).split("?");
    if (u.origin !== location.origin || !/^\/workshop\/?$/.test(u.pathname)
        || !["/detail","/myworkshop/detail"].includes(path)) continue;
    const ids = new URLSearchParams(q).getAll("id");
    if (ids.length === 1) rows.push({wid:ids[0], title:link.title || text(link)});
  }
}
const empty = [...scope.querySelectorAll(".el-table__empty-text,[data-empty]")].some(
  e=>visible(e) && /暂无数据|暂无班级/.test(text(e)));
const rotate = [...scope.querySelectorAll("button,a,span,div")].filter(e =>
  visible(e) && text(e)==="换一换" && ![...e.children].some(c=>text(c)==="换一换"));
const controls = pager(scope);
if (rotate.length > 1 || (rotate.length && controls.page !== null))
  return {error:"无法唯一确定资源列表翻页方式"};
if (rotate.length) {
  const button = rotate[0].closest("button,a,[role=button]") || rotate[0];
  controls.rotate = true;
  controls.next = !(button.disabled || button.getAttribute("aria-disabled")==="true" ||
                    button.matches(".disabled,.is-disabled"));
  const total = [...scope.querySelectorAll(".el-pagination__total,[data-total],.total")]
    .filter(visible).find(e=>/共\s*[\d,]+\s*(条|个|项)/.test(text(e)));
  if (total) controls.total = Number(text(total).replaceAll(",","").match(/\d+/)[0]);
}
return {...base,...controls,rows,waiting:rows.some(r=>!r.wid || !r.title) || (!rows.length && !empty)};
"""

_LIBRARY_NEXT = _LIBRARY_TABS + r"""
const active = tabs.filter(selected);
if (active.length !== 1 || text(active[0]) !== chosen) return false;
const id = active[0].getAttribute("aria-controls");
const scope = id ? document.getElementById(id) : document;
if (!scope || (id && !visible(scope))) return false;
const matches = rotating ? [...scope.querySelectorAll("button,a,span,div")].filter(
  e=>visible(e) && text(e)==="换一换" && ![...e.children].some(c=>text(c)==="换一换")) :
  [...scope.querySelectorAll(".el-pagination .btn-next")].filter(visible);
if (matches.length !== 1) return false;
matches[0].click(); return true;
"""

PACKAGE_LESSONS_JS = r"""
(function(){
  var out=[];
  [...document.querySelectorAll('.lesson-index')].forEach(function(e,i){
    var b=e.getBoundingClientRect();
    if(b.width>0&&b.height>0&&b.top>=0&&b.bottom<=window.innerHeight)
      out.push({i:i,x:Math.round(b.x+b.width/2),y:Math.round(b.y+b.height/2)});
  });
  return JSON.stringify(out);
})()
"""
