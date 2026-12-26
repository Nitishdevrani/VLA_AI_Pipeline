#!/usr/bin/env python3
"""Build the Task 2 map view: one self-contained HTML page with the mapped grapes, their IDs and photos.

Top-down map of the vineyard (map frame, metres): every mapping entry is a dot at its grape_pose,
labelled with its ID; the base pose it is monitored / sprayed from is drawn as a small tick. Click a grape
(or type its ID) to see its latest photo, poses and monitoring time. Photos are embedded as JPEG thumbnails
(so the page is one file and fits in the home quota); the full-size photos stay on the work disk.
A later monitoring run is applied by re-running this with --photos pointing at the new photo folder(s):
later folders override earlier ones, per ID, so only the monitored IDs change.

    python3 src/eval/map_view.py --map mapping.json --photos <monitoring_dir> [<newer_dir> ...] --out map_view.html
Needs Pillow for thumbnails (any Python 3.8+ with PIL; without --photos it needs only the standard library).
"""
import argparse
import base64
import io
import json
import math
import os
import datetime

HTML = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>__TITLE__</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#f7f7f5;--fg:#1d1d1b;--mut:#6b6b66;--line:#d9d9d4;--grape:#5b3a8c;--grape2:#b08ad9;--sel:#d1495b;--pose:#2a7f62;--card:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#181817;--fg:#ececea;--mut:#9a9a94;--line:#3a3a37;--grape:#c7a6f0;--grape2:#7d5cab;--sel:#ff7a8a;--pose:#5cc29b;--card:#222220}}
*{box-sizing:border-box}body{margin:0;font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}
header{padding:14px 20px 6px}h1{font-size:18px;margin:0 0 2px}header p{margin:0;color:var(--mut)}
main{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:16px;padding:8px 20px 20px}
@media (max-width:900px){main{grid-template-columns:1fr}}
#mapbox{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px;overflow:hidden}
svg{width:100%;height:auto;display:block;cursor:grab}
.row{stroke:var(--line);stroke-width:6;stroke-linecap:round}.rowlab{fill:var(--mut);font-size:11px}
.g{fill:var(--grape);stroke:var(--card);stroke-width:1.2;cursor:pointer}.g.nophoto{fill:var(--grape2)}.g.sel{fill:var(--sel);r:7}
.gl{font-size:8.5px;fill:var(--fg);pointer-events:none}.pose{stroke:var(--pose);stroke-width:1.4}
aside{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px}
aside img{width:100%;border-radius:6px;display:block;background:var(--line);min-height:120px}
.kv{display:grid;grid-template-columns:auto 1fr;gap:2px 10px;margin-top:8px;font-variant-numeric:tabular-nums}.kv b{color:var(--mut);font-weight:500}
.find{display:flex;gap:6px;margin-bottom:10px}.find input{flex:1;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg)}
.find button{padding:6px 10px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);cursor:pointer}
.stats{display:flex;gap:18px;flex-wrap:wrap;margin:6px 0 0;color:var(--mut)}.stats span b{color:var(--fg);font-size:15px}
.legend{display:flex;gap:14px;color:var(--mut);font-size:12px;margin:6px 4px 0}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:4px;vertical-align:-1px}
.empty{color:var(--mut);padding:30px 0;text-align:center}
</style></head><body>
<header><h1>__TITLE__</h1><p>__SUB__</p>
<div class="stats"><span><b id="s_n"></b> grapes mapped</span><span><b id="s_p"></b> with a photo</span><span><b id="s_f"></b> poses filled in</span></div></header>
<main><div id="mapbox"><svg id="svg"></svg>
<div class="legend"><span><span class="dot" style="background:var(--grape)"></span>grape with photo</span><span><span class="dot" style="background:var(--grape2)"></span>no photo yet</span><span><span class="dot" style="background:var(--pose)"></span>where the base stops for it</span><span>scroll to zoom, drag to pan</span></div></div>
<aside><div class="find"><input id="q" placeholder="Grape ID, e.g. 15" inputmode="numeric"><button id="go">Show</button></div><div id="card"><div class="empty">Click a grape on the map.</div></div></aside></main>
<script>
const D=__DATA__;
const svg=document.getElementById('svg'),NS='http://www.w3.org/2000/svg';
const xs=D.g.map(g=>g.x),ys=D.g.map(g=>g.y).concat(D.g.filter(g=>g.ry!=null).map(g=>g.ry));
const pad=0.6,minx=Math.min(...xs)-pad,maxx=Math.max(...xs)+pad,miny=Math.min(...ys)-pad,maxy=Math.max(...ys)+pad;
const S=70; // px per metre; map +x to the right, +y up
const W=(maxx-minx)*S,H=(maxy-miny)*S;let vb=[0,0,W,H];
const X=x=>(x-minx)*S,Y=y=>(maxy-y)*S;
function el(n,a,p){const e=document.createElementNS(NS,n);for(const k in a)e.setAttribute(k,a[k]);(p||svg).appendChild(e);return e}
function setvb(){svg.setAttribute('viewBox',vb.join(' '))}setvb();
D.rows.forEach(r=>{el('line',{class:'row',x1:X(r.x0),x2:X(r.x1),y1:Y(r.y),y2:Y(r.y)});const t=el('text',{class:'rowlab',x:X(r.x1)+8,y:Y(r.y)+4});t.textContent=r.label});
const byId={};let sel=null;
D.g.forEach(g=>{if(g.rx!=null)el('line',{class:'pose',x1:X(g.rx),y1:Y(g.ry),x2:X(g.rx+0.12*Math.cos(g.ryaw)),y2:Y(g.ry+0.12*Math.sin(g.ryaw))});
 const c=el('circle',{class:'g'+(g.photo?'':' nophoto'),cx:X(g.x),cy:Y(g.y),r:5});c.addEventListener('click',()=>show(g.id));
 const t=el('text',{class:'gl',x:X(g.x)-6,y:Y(g.y)+(g.side%2?-8:15)});t.textContent=g.id;byId[g.id]={g,c}});
document.getElementById('s_n').textContent=D.g.length;document.getElementById('s_p').textContent=D.g.filter(g=>g.photo).length;document.getElementById('s_f').textContent=D.g.filter(g=>g.filled).length;
function f(v,n=3){return v==null?'–':v.toFixed(n)}
function show(id){const o=byId[id];const card=document.getElementById('card');if(!o){card.innerHTML='<div class="empty">No grape with ID '+id+' in this map.</div>';return}
 if(sel)sel.classList.remove('sel');sel=o.c;sel.classList.add('sel');const g=o.g;
 card.innerHTML=(g.photo?'<img src="'+g.photo+'" alt="photo of grape '+g.id+'">':'<div class="empty">No photo yet: not monitored.</div>')+
 '<div class="kv"><b>Grape ID</b><span>'+g.id+'</span><b>Row side</b><span>'+g.sidelab+'</span><b>Grape (x, y, z)</b><span>'+f(g.x)+', '+f(g.y)+', '+f(g.z)+' m</span>'+
 '<b>Base pose</b><span>'+(g.rx==null?'–':f(g.rx)+', '+f(g.ry)+' m, '+(g.ryaw*180/Math.PI).toFixed(0)+'°')+(g.filled?' (filled in)':'')+'</span>'+
 '<b>Confidence</b><span>'+f(g.conf,2)+'</span><b>Photo</b><span>'+(g.photo_src||'–')+'</span></div>'}
const q=document.getElementById('q');document.getElementById('go').onclick=()=>show(parseInt(q.value));q.addEventListener('keydown',e=>{if(e.key==='Enter')show(parseInt(q.value))});
svg.addEventListener('wheel',e=>{e.preventDefault();const r=svg.getBoundingClientRect(),k=e.deltaY>0?1.15:1/1.15;const mx=vb[0]+(e.clientX-r.left)/r.width*vb[2],my=vb[1]+(e.clientY-r.top)/r.height*vb[3];vb=[mx-(mx-vb[0])*k,my-(my-vb[1])*k,vb[2]*k,vb[3]*k];setvb()},{passive:false});
let drag=null;svg.addEventListener('mousedown',e=>{drag=[e.clientX,e.clientY,vb[0],vb[1]];svg.style.cursor='grabbing'});
addEventListener('mouseup',()=>{drag=null;svg.style.cursor='grab'});addEventListener('mousemove',e=>{if(!drag)return;const r=svg.getBoundingClientRect();vb[0]=drag[2]-(e.clientX-drag[0])/r.width*vb[2];vb[1]=drag[3]-(e.clientY-drag[1])/r.height*vb[3];setvb()});
</script></body></html>"""


def zero(d):
    return all(abs(v) < 1e-9 for v in d.values())


def thumb(path, width):
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if im.width > width:
        im = im.resize((width, round(im.height * width / im.width)))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--photos", nargs="*", default=[], help="folders with <id>.png; later folders win per ID")
    ap.add_argument("--filled-log", help="<mapping>.fill_log.json from finalize_map.py, to mark filled poses")
    ap.add_argument("--title", default="Vineyard grape map")
    ap.add_argument("--thumb", type=int, default=640, help="thumbnail width (px)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    m = json.load(open(a.map))
    filled = set()
    log = a.filled_log or (a.map + ".fill_log.json")
    if os.path.isfile(log):
        filled = {f["id"] for f in json.load(open(log))["filled"]}
    photos = {}
    for d in a.photos:
        for fn in os.listdir(d):
            stem, ext = os.path.splitext(fn)
            if ext.lower() in (".png", ".jpg", ".jpeg") and stem.isdigit():
                photos[int(stem)] = os.path.join(d, fn)

    # row sides: cluster grape y at 0.3 m
    ys = sorted(e["grape_pose"]["position"]["y"] for e in m if not zero(e["grape_pose"]["position"]))
    sides, cur = [], [ys[0]]
    for y in ys[1:]:
        if y - cur[-1] < 0.3:
            cur.append(y)
        else:
            sides.append(sum(cur) / len(cur)); cur = [y]
    sides.append(sum(cur) / len(cur))
    sides.sort(reverse=True)
    xs = [e["grape_pose"]["position"]["x"] for e in m if not zero(e["grape_pose"]["position"])]
    rows = [{"y": s, "x0": min(xs), "x1": max(xs), "label": "side %d" % (i + 1)} for i, s in enumerate(sides)]

    out = []
    for e in sorted(m, key=lambda e: e["id"]):
        g = e["grape_pose"]["position"]
        if zero(g):
            continue
        side = min(range(len(sides)), key=lambda i: abs(sides[i] - g["y"]))
        r = e.get("robot_pose", {})
        rx = ry = ryaw = None
        if r and not zero(r["position"]):
            q = r["orientation"]
            rx, ry, ryaw = r["position"]["x"], r["position"]["y"], 2 * math.atan2(q["z"], q["w"])
        rec = {"id": e["id"], "x": g["x"], "y": g["y"], "z": g["z"], "conf": e.get("confidence"),
               "side": side, "sidelab": "side %d (y %.2f m)" % (side + 1, sides[side]),
               "rx": rx, "ry": ry, "ryaw": ryaw, "filled": e["id"] in filled, "photo": None, "photo_src": None}
        if e["id"] in photos:
            p = photos[e["id"]]
            rec["photo"] = thumb(p, a.thumb)
            rec["photo_src"] = "%s (%s)" % (os.path.basename(os.path.dirname(p)),
                                            datetime.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%d %b %H:%M"))
        out.append(rec)
    sub = "%s · %d grapes · built %s" % (os.path.basename(a.map), len(out), datetime.datetime.now().strftime("%d %b %Y %H:%M"))
    html = HTML.replace("__TITLE__", a.title).replace("__SUB__", sub).replace("__DATA__", json.dumps({"g": out, "rows": rows}))
    with open(a.out, "w") as f:
        f.write(html)
    print("%s: %d grapes, %d with photos, %.1f MB" % (a.out, len(out), sum(1 for o in out if o["photo"]), os.path.getsize(a.out) / 1e6))


if __name__ == "__main__":
    main()
