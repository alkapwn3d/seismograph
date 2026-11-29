"""Largest-quakes controls: how many, sort by, a map that follows the list, zoom, hover popup.

One embedded JSON block (every stored quake, in a <template> so the page keeps its one script) feeds the list,
the map dots and the popups; the script picks
the list from it, so the list and the map's highlighted dots come from one function (pick, mirrored here by
order for the page's no-script list and for tests). Country and world area come from geo.locate, once per quake.
Without script the page keeps its static map and the top-5 list; the controls stay hidden.
"""
import html
import json
from datetime import datetime, timezone

from . import charts, geo

COUNTS = (5, 10, 25, 50)  # the owner's choice of counts
DEFAULT_N = COUNTS[0]  # today's list
SORTS = (("mag", "Magnitude"), ("country", "Country"), ("day", "Day"), ("area", "World area"))
USGS_EVENT = "https://earthquake.usgs.gov/earthquakes/eventpage/"
DAY = 86400


def prepare(rows):
    """Event rows (id, lon, lat, mag, place, time, depth_km, url) -> dicts with t (UTC epoch seconds), country, area."""
    out = []
    for r in rows:
        d = dict(r)
        d["t"] = int(datetime.fromisoformat(d["time"]).timestamp())
        d["country"], d["area"] = geo.locate(d["place"], d["lon"])
        out.append(d)
    return out


def where(country, area):
    """'Chile, South America'; the name once when country and area are the same ('Antarctica')."""
    return country if country == area else f"{country}, {area}"


def _by_mag(r):
    return (-r["mag"], -r["t"], r["id"])


def day_label(t):
    d = datetime.fromtimestamp(t, timezone.utc)
    return f"{d:%a} {d.day} {d:%b}"


def _group(r, sort):
    return {"country": r["country"], "area": r["area"], "day": r["t"] // DAY}.get(sort, "")


def order(rows, n, sort):
    """The n largest by magnitude, ordered by sort, as (group heading, row) pairs: a pure function of the rows."""
    top = sorted(rows, key=_by_mag)[:n]
    if sort in ("country", "area"):
        top.sort(key=lambda r: (_group(r, sort) == geo.UNKNOWN, _group(r, sort)) + _by_mag(r))
        return [(_group(r, sort), r) for r in top]
    if sort == "day":
        top.sort(key=lambda r: (-_group(r, sort),) + _by_mag(r))
        return [(day_label(r["t"]), r) for r in top]
    return [("", r) for r in top]


def item_html(i, r, tm, link):
    """One list row. tm(datetime, form) renders a <time>, link(text, url) a link; the script builds the same row from the data block."""
    when = datetime.fromisoformat(r["time"])
    return (f'<li data-id="{html.escape(r["id"], quote=True)}"><div class="pl"><span class="no">{i}</span>'
            f'{link(r["place"], r["url"])}</div><div class="meta">'
            f'<span><b>M&nbsp;{r["mag"]:g}</b></span><span>{tm(when, "dt")}</span><span>{tm(when, "rel")}</span>'
            f'<span>{html.escape(where(r["country"], r["area"]))}</span></div></li>')


def list_html(top, tm, link):
    return ('<ul class="quakes" id="qlist">' + "".join(item_html(i, r, tm, link) for i, (_, r) in enumerate(top, 1))
            + "</ul>")


def controls_html():
    return ('<div class="ctl" id="ctl" hidden><label>How many <select id="sel-n">'
            + "".join(f'<option value="{n}"{" selected" if n == DEFAULT_N else ""}>{n}</option>' for n in COUNTS)
            + '</select></label><label>Sort by <select id="sel-sort">'
            + "".join(f'<option value="{k}">{v}</option>' for k, v in SORTS) + "</select></label></div>")


def data_block(rows):
    """Every stored quake, compact: [id, lon, lat, mag, UTC seconds, depth km, place, country index(, url)]."""
    ctry, idx, q = [], {}, []
    for r in sorted(rows, key=_by_mag):
        key = (r["country"], r["area"])
        if key not in idx:
            idx[key] = len(ctry)
            ctry.append(list(key))
        row = [r["id"], None if r["lon"] is None else round(r["lon"], 2),
               None if r["lat"] is None else round(r["lat"], 2), r["mag"], r["t"],
               None if r["depth_km"] is None else round(r["depth_km"], 1), r["place"] or "", idx[key]]
        q.append(row)
    data = {"u": USGS_EVENT, "map": [charts.MAP_W, charts.MAP_H, charts.DOT_D0], "c": ctry, "q": q}
    text = html.escape(json.dumps(data, separators=(",", ":"), ensure_ascii=False), quote=False)
    return f'<template id="qdata">{text}</template>'


def map_box(svg):
    return ('<div class="mapbox" id="mapbox">' + svg + '<div class="mapbtns" id="mapbtns" hidden>'
            '<button type="button" id="zin" aria-label="Zoom in">+</button>'
            '<button type="button" id="zout" aria-label="Zoom out">&minus;</button>'
            '<button type="button" id="zreset">Reset view</button></div>'
            '<div class="tip" id="tip" role="status" hidden></div></div>'
            '<p class="key" id="mapnote" hidden></p>')


CSS = """
@media (max-width:500px){.mapbtns{top:.4rem;right:.3rem;gap:.15rem}.mapbtns button{font-size:.7rem;min-height:1.5rem;min-width:1.5rem;padding:0 .3rem}}
.map.js .dots,.map.js .dot,.map.js .mlabel{display:none}
.map.js{touch-action:pan-y;cursor:grab}
.mapbox{position:relative}
.faint{fill:none;stroke:var(--text-secondary);stroke-opacity:.35;stroke-linecap:round}
.hot{fill:var(--series-1);fill-opacity:.85;stroke:var(--surface-1);stroke-width:1;vector-effect:non-scaling-stroke}
.map text.hnum{fill:var(--text-primary);paint-order:stroke;stroke:var(--surface-1);stroke-width:3px;stroke-linejoin:round;font-weight:600;pointer-events:none}
.ring{fill:none;stroke:var(--text-primary);stroke-width:1.5;vector-effect:non-scaling-stroke;pointer-events:none}
.mapbtns{position:absolute;top:1rem;right:.5rem;display:flex;gap:.25rem}
.mapbtns button,.ctl select{font:inherit;font-size:.85rem;color:var(--text-primary);background:var(--surface-1);border:1px solid var(--axis);border-radius:.25rem;min-height:2rem;min-width:2rem;padding:0 .5rem;cursor:pointer}
.ctl{display:flex;flex-wrap:wrap;gap:.5rem 1.25rem;margin:.5rem 0}.ctl label{font-size:.85rem;color:var(--text-secondary)}.ctl select{margin-left:.35rem}
.tip{position:absolute;z-index:2;max-width:17rem;background:var(--surface-1);border:1px solid var(--axis);border-radius:.25rem;padding:.45rem .65rem;font-size:.8rem;line-height:1.35;box-shadow:0 2px 10px rgba(0,0,0,.3)}
.tip b{display:block;font-size:.9rem}.tip div{color:var(--text-secondary)}
.quakes .grp{padding:.9rem 0 .25rem;font-size:.8rem;font-weight:600;color:var(--text-secondary);border-bottom-color:var(--axis)}
.quakes .no{display:inline-block;min-width:1.6rem;font-weight:400;color:var(--text-secondary)}
"""

JS = r"""/* largest-quakes controls */
(function(){
var DAY=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'],MON=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function cmp(a,b){return a<b?-1:a>b?1:0}
function two(n){return(n<10?'0':'')+n}
function dayLabel(t){var d=new Date(t*1000);return DAY[d.getUTCDay()]+' '+d.getUTCDate()+' '+MON[d.getUTCMonth()]}
function clock(t){var d=new Date(t*1000);return dayLabel(t)+', '+two(d.getUTCHours())+':'+two(d.getUTCMinutes())}
function stamp(t){var d=new Date(t*1000);return d.getUTCFullYear()+'-'+two(d.getUTCMonth()+1)+'-'+two(d.getUTCDate())+' '+two(d.getUTCHours())+':'+two(d.getUTCMinutes())+' UTC'}
function byMag(a,b){return b[3]-a[3]||b[4]-a[4]||cmp(a[0],b[0])}
/* The n largest by magnitude, ordered by sort, as {row, group} pairs; mirrors explore.order in Python. */
function pick(q,c,n,sort){
var top=q.slice().sort(byMag).slice(0,n),text=sort==='country'||sort==='area';
function g(r){return sort==='country'?c[r[7]][0]:sort==='area'?c[r[7]][1]:sort==='day'?Math.floor(r[4]/86400):''}
top.sort(function(a,b){var x=g(a),y=g(b);
if(sort==='day'&&x!==y)return y-x;
if(text&&x!==y){var ux=x==='Unknown',uy=y==='Unknown';if(ux!==uy)return ux?1:-1;return cmp(x,y)}
return byMag(a,b)});
return top.map(function(r){return{row:r,group:sort==='day'?dayLabel(r[4]):text?g(r):''}})}
if(typeof document==='undefined'){globalThis.SEISMO={pick:pick};return}
var $=function(i){return document.getElementById(i)},node=$('qdata'),svg=$('map');
if(!node||!svg||!svg.setPointerCapture)return;
var D=JSON.parse(node.content.textContent),Q=D.q,C=D.c,MW=D.map[0],MH=D.map[1],D0=D.map[2],NS='http://www.w3.org/2000/svg';
/* Basis: 24 CSS px is the WCAG 2.2 minimum target size, so a dot is hit within half of it (12 px) of its centre. */
var HIT=12;
/* taste: deepest zoom, 32 x shows about 11 degrees across, a region the size of Japan. */
var MAXZ=32;
var selN=$('sel-n'),selS=$('sel-sort'),ul=$('qlist'),tip=$('tip'),box=$('mapbox'),note=$('mapnote');
var COUNTS=[].map.call(selN.options,function(o){return+o.value}),SORTS=[].map.call(selS.options,function(o){return o.value});
var PX=[],PY=[],i;
for(i=0;i<Q.length;i++){var r=Q[i];PX.push(r[1]===null||r[2]===null?NaN:(r[1]+180)/360*MW);PY.push(r[2]===null?NaN:(90-r[2])/180*MH)}
var idx={};for(i=0;i<Q.length;i++)idx[Q[i][0]]=i;
var vb={x:0,y:0,w:MW,h:MH},items=[],listed={},pinned=-1;
svg.setAttribute('class',svg.getAttribute('class')+' js');
function mk(tag,attrs){var e=document.createElementNS(NS,tag);for(var k in attrs)e.setAttribute(k,attrs[k]);return e}
var layer=$('layer'),gF=mk('g',{}),gH=mk('g',{}),ring=mk('circle',{'class':'ring',r:0});
layer.appendChild(gF);layer.appendChild(gH);layer.appendChild(ring);
/* Map units per screen pixel: dots and labels keep one size on screen at any zoom and any rendered width. */
function unit(){return vb.w/(svg.getBoundingClientRect().width||MW)}
function dotD(m){return D0*Math.sqrt(1+Math.max(0,Math.min(Math.floor(m),8)))}
function drawFaint(){
var bins=[],b;for(b=0;b<9;b++)bins.push('');
for(var j=0;j<Q.length;j++){if(listed[j]||isNaN(PX[j]))continue;
bins[Math.max(0,Math.min(Math.floor(Q[j][3]),8))]+='M'+PX[j].toFixed(1)+' '+PY[j].toFixed(1)+'h.1'}
gF.textContent='';
for(b=8;b>=0;b--)if(bins[b]){var p=mk('path',{'class':'faint',d:bins[b]});p.dataset.b=b;gF.appendChild(p)}
styleFaint()}
function styleFaint(){var u=unit(),ps=gF.childNodes;for(var j=0;j<ps.length;j++)ps[j].setAttribute('stroke-width',(dotD(+ps[j].dataset.b)*u).toFixed(2))}
function drawHot(){
var u=unit(),spots={},order=[];gH.textContent='';
items.forEach(function(it,k){var j=idx[it.row[0]];if(isNaN(PX[j]))return;var rr=dotD(it.row[3])/2*u+u;
var c=mk('circle',{'class':'hot',cx:PX[j].toFixed(1),cy:PY[j].toFixed(1),r:rr.toFixed(2)});c.dataset.id=it.row[0];gH.appendChild(c);
var key=PX[j].toFixed(1)+' '+PY[j].toFixed(1);if(!spots[key]){spots[key]={j:j,rr:rr,n:[]};order.push(key)}
spots[key].n.push(k+1);if(rr>spots[key].rr)spots[key].rr=rr});
/* One label per spot: the numbers of every listed quake there, on the left of the dot in the right 5% of the view. */
order.forEach(function(key){var s=spots[key],j=s.j,left=(PX[j]-vb.x)>vb.w*.95;
var t=mk('text',{'class':'hnum',x:(PX[j]+(left?-1:1)*(s.rr+u)).toFixed(1),y:(PY[j]-s.rr).toFixed(1)});
if(left)t.setAttribute('text-anchor','end');t.style.fontSize=(12*u)+'px';t.textContent=s.n.join(',');gH.appendChild(t)})}
function setVB(){svg.style.touchAction=vb.w<MW?'none':'pan-y';svg.setAttribute('viewBox',vb.x.toFixed(2)+' '+vb.y.toFixed(2)+' '+vb.w.toFixed(2)+' '+vb.h.toFixed(2));styleFaint();drawHot();
if(pinned>=0)show(pinned,true);else hideTip()}
function clampVB(){vb.x=Math.max(0,Math.min(MW-vb.w,vb.x));vb.y=Math.max(0,Math.min(MH-vb.h,vb.y))}
function zoomAt(f,cx,cy){var r=svg.getBoundingClientRect(),fx=(cx-r.left)/r.width,fy=(cy-r.top)/r.height;
var w=Math.max(MW/MAXZ,Math.min(MW,vb.w/f)),h=w*MH/MW;
vb.x+=(vb.w-w)*fx;vb.y+=(vb.h-h)*fy;vb.w=w;vb.h=h;clampVB();setVB()}
function screenOf(j){var r=svg.getBoundingClientRect(),k=r.width/vb.w;return{x:r.left+(PX[j]-vb.x)*k,y:r.top+(PY[j]-vb.y)*k}}
function nearest(cx,cy){var r=svg.getBoundingClientRect(),k=r.width/vb.w,best=-1,bd=1e9,bl=-1,bld=1e9;
for(var j=0;j<Q.length;j++){if(isNaN(PX[j]))continue;var x=r.left+(PX[j]-vb.x)*k-cx,y=r.top+(PY[j]-vb.y)*k-cy,d=Math.sqrt(x*x+y*y);
if(d>HIT)continue;if(listed[j]){if(d<bld){bld=d;bl=j}}else if(d<bd){bd=d;best=j}}
return bl>=0?bl:best}
function hideTip(){tip.hidden=true;ring.setAttribute('r',0)}
function add(parent,tag,text){var e=document.createElement(tag);e.textContent=text;parent.appendChild(e);return e}
function show(j,keep){var q=Q[j],c=C[q[7]];tip.textContent='';
add(tip,'b','M '+q[3]+', '+(q[6]||'unknown place'));
add(tip,'div','Country: '+c[0]);if(c[1]!==c[0])add(tip,'div','World area: '+c[1]);add(tip,'div','Time: '+stamp(q[4]));
add(tip,'div','Depth: '+(q[5]===null?'not recorded':q[5]+' km'));
var a=document.createElement('a');a.href=D.u+encodeURIComponent(q[0]);a.textContent='USGS event page';tip.appendChild(a);
tip.hidden=false;var s=screenOf(j),br=box.getBoundingClientRect(),x=s.x-br.left+HIT,y=s.y-br.top+HIT;
if(x+tip.offsetWidth>br.width)x=s.x-br.left-HIT-tip.offsetWidth;if(y+tip.offsetHeight>br.height)y=s.y-br.top-HIT-tip.offsetHeight;
tip.style.left=Math.max(0,x)+'px';tip.style.top=Math.max(0,y)+'px';
ring.setAttribute('cx',PX[j].toFixed(1));ring.setAttribute('cy',PY[j].toFixed(1));ring.setAttribute('r',((dotD(q[3])/2+HIT/2)*unit()).toFixed(2))}
var ptrs={},pinch=0;
svg.addEventListener('pointerdown',function(e){svg.setPointerCapture(e.pointerId);ptrs[e.pointerId]={x:e.clientX,y:e.clientY,sx:e.clientX,sy:e.clientY,moved:false};pinch=0});
svg.addEventListener('pointermove',function(e){var p=ptrs[e.pointerId];
if(!p){if(e.pointerType==='mouse'&&pinned<0){var j=nearest(e.clientX,e.clientY);if(j<0)hideTip();else show(j)}return}
var ids=Object.keys(ptrs);
if(ids.length===2){var a=ptrs[ids[0]],b=ptrs[ids[1]];p.x=e.clientX;p.y=e.clientY;p.moved=true;
var d=Math.hypot(a.x-b.x,a.y-b.y);if(pinch>0&&d>0)zoomAt(d/pinch,(a.x+b.x)/2,(a.y+b.y)/2);pinch=d;return}
if(!p.moved&&Math.hypot(e.clientX-p.sx,e.clientY-p.sy)<=HIT)return;
p.moved=true;var r=svg.getBoundingClientRect();vb.x-=(e.clientX-p.x)*vb.w/r.width;vb.y-=(e.clientY-p.y)*vb.h/r.height;p.x=e.clientX;p.y=e.clientY;clampVB();setVB()});
function up(e){var p=ptrs[e.pointerId];delete ptrs[e.pointerId];pinch=0;
if(p&&!p.moved&&e.type==='pointerup'){var j=nearest(e.clientX,e.clientY);pinned=j;if(j<0)hideTip();else show(j,true)}}
svg.addEventListener('pointerup',up);svg.addEventListener('pointercancel',up);
box.addEventListener('pointerleave',function(){if(pinned<0)hideTip()});
document.addEventListener('keydown',function(e){if(e.key==='Escape'){pinned=-1;hideTip()}});
svg.addEventListener('wheel',function(e){e.preventDefault();zoomAt(Math.exp(-e.deltaY*(e.deltaMode===1?.05:.002)),e.clientX,e.clientY)},{passive:false});
function zoomBtn(f){var r=svg.getBoundingClientRect();zoomAt(f,r.left+r.width/2,r.top+r.height/2)}
$('zin').addEventListener('click',function(){zoomBtn(2)});$('zout').addEventListener('click',function(){zoomBtn(.5)});
$('zreset').addEventListener('click',function(){vb={x:0,y:0,w:MW,h:MH};setVB()});
function itemEl(it,k){var r=it.row,li=document.createElement('li');li.dataset.id=r[0];
var pl=add(li,'div','');pl.className='pl';add(pl,'span',k+1).className='no';
var a=document.createElement('a');a.href=D.u+encodeURIComponent(r[0]);a.textContent=r[6]||'unknown place';pl.appendChild(a);
var m=add(li,'div','');m.className='meta';add(add(m,'span',''),'b','M\u00a0'+r[3]);
var t=add(m,'span','');var tm=add(t,'time',clock(r[4]));tm.setAttribute('datetime',new Date(r[4]*1000).toISOString());tm.title=stamp(r[4]);
var mins=Math.max(0,Math.floor((Date.now()-r[4]*1000)/6e4)),h=Math.floor(mins/60);
add(m,'span',mins<1?'just now':mins<60?mins+' min ago':h<48?h+' h ago':Math.floor(h/24)+' d ago');
add(m,'span',C[r[7]][0]===C[r[7]][1]?C[r[7]][0]:C[r[7]][0]+', '+C[r[7]][1]);return li}
function render(){var n=+selN.value,sort=selS.value;items=pick(Q,C,n,sort);listed={};
items.forEach(function(it){listed[idx[it.row[0]]]=true});
var frag=document.createDocumentFragment(),last=null;
items.forEach(function(it,k){if(it.group!==''&&it.group!==last){var g=add(frag,'li',it.group);g.className='grp';last=it.group}frag.appendChild(itemEl(it,k))});
ul.textContent='';ul.appendChild(frag);
drawFaint();drawHot();pinned=-1;hideTip();
note.hidden=false;note.textContent='';
note.appendChild(document.createTextNode('In colour and numbered: the '+items.length+' largest quakes of the week, as in the list below. Grey: the other '+(Q.length-items.length).toLocaleString()+'. '));
var a=document.createElement('a');a.href='#top5';a.textContent='Change the list';note.appendChild(a)}
function readHash(){var o={};location.hash.slice(1).split('&').forEach(function(p){var kv=p.split('=');o[kv[0]]=kv[1]});return o}
function fromHash(){var o=readHash(),n=parseInt(o.n,10);if(COUNTS.indexOf(n)>=0)selN.value=n;if(SORTS.indexOf(o.sort)>=0)selS.value=o.sort}
function changed(){history.replaceState(null,'','#n='+selN.value+'&sort='+selS.value);render()}
selN.addEventListener('change',changed);selS.addEventListener('change',changed);
window.addEventListener('resize',function(){styleFaint();drawHot()});
window.addEventListener('hashchange',function(){fromHash();render()});
$('ctl').hidden=false;$('mapbtns').hidden=false;fromHash();render();setVB();
})();"""
