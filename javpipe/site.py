"""周更榜单页：五类一页，点开看大图和剧照，勾完入队。

和她最初的要求对齐（改过四版才定下来）：

- **只要一个页面**。分类用顶部 chip 切，不另开二级页面。
- **详情顺序固定**：封面 → 标题和内容 → 选集 → 剧照（整幅往下排）→ 选上 / 返回。
- **不要缩略图**。剧照是 `frames.py` 从成片流抽的原生分辨率帧，点一下开原图。
- **剧集放合集**。动漫一部剧只占一张卡，卡片写「共 N 集」，详情里点第 N 集选。

产物：`<site>/index.html`（+ `rank.html` 同名副本），图片走 `<site>/shots/<hash>/NN.jpg`。
接口：`POST /api/queue`，body `{"items":[{"code","url","title","site"}]}`（见 serve.py）。
"""
from __future__ import annotations

import html
import json
import os
import shutil
from pathlib import Path

CATS = ("日本", "欧美", "国产", "动漫", "短剧")

CSS = """*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;background:#f4f5f7;color:#14161a;font:15px/1.45 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;padding-bottom:88px}
header{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.96);backdrop-filter:saturate(180%) blur(12px);border-bottom:1px solid #e5e7eb;padding:10px 12px}
h1{margin:0 0 8px;font-size:17px;font-weight:700;display:flex;align-items:baseline;gap:8px}
h1 small{font-weight:400;color:#6b7280;font-size:11px}
.tabs{display:flex;gap:6px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none}
.tabs::-webkit-scrollbar{display:none}
.chip{flex:0 0 auto;border:1px solid #e5e7eb;background:#fff;border-radius:999px;padding:7px 14px;font-size:14px;cursor:pointer;color:#14161a}
.chip b{font-weight:600;color:#e0334c;margin-left:4px;font-size:12px}
.chip.on{background:#e0334c;color:#fff;border-color:#e0334c}.chip.on b{color:#fff}
.search{display:flex;gap:8px;margin-top:8px}
.search input{flex:1;min-width:0;height:38px;border:1px solid #e5e7eb;border-radius:10px;padding:0 12px;font-size:15px;outline:none;background:#fff}
.search input:focus{border-color:#e0334c}
.sec{padding:12px}.sec[hidden]{display:none}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px}
@media(max-width:520px){.grid{grid-template-columns:repeat(2,1fr);gap:8px}}
.card{position:relative;display:flex;flex-direction:column;border:1px solid #e5e7eb;border-radius:11px;background:#fff;text-align:left;padding:0 0 7px;cursor:pointer;overflow:hidden}
.card img{width:100%;aspect-ratio:16/9;object-fit:cover;background:#e9eaee;display:block}
.card .ph{width:100%;aspect-ratio:16/9;display:flex;align-items:center;justify-content:center;font-size:12px;color:#8b909a;background:#eceef2}
.card .k{font-size:11px;color:#e0334c;font-weight:700;padding:4px 8px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.card .t{font-size:12.5px;line-height:1.32;padding:0 8px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:33px}
.card .m{font-size:11px;color:#6b7280;padding:2px 8px 0}
.card.on{outline:2px solid #e0334c;outline-offset:-2px}
.card.on::after{content:"✓";position:absolute;top:6px;left:6px;width:20px;height:20px;border-radius:50%;background:#e0334c;color:#fff;font-size:12px;line-height:20px;text-align:center}
.foot{position:fixed;left:0;right:0;bottom:0;z-index:30;display:flex;gap:10px;align-items:center;padding:10px 14px calc(10px + env(safe-area-inset-bottom));background:rgba(255,255,255,.97);border-top:1px solid #e5e7eb}
.send{background:#e0334c;color:#fff;border:0;border-radius:9px;padding:11px 18px;font-size:14px;font-weight:600}
.send:disabled{opacity:.45}
.clr{background:transparent;color:#6b7280;border:1px solid #e5e7eb;border-radius:9px;padding:11px 13px;font-size:14px}
.cnt{font-size:13px;color:#6b7280}
#sheet{position:fixed;inset:0;z-index:60;display:none;background:rgba(12,14,18,.82);overflow-y:auto;-webkit-overflow-scrolling:touch}
#sheet.on{display:block}
.panel{max-width:720px;margin:0 auto;background:#fff;min-height:100%;padding:0 0 100px}
.sheet-top{position:sticky;top:0;display:flex;justify-content:flex-end;padding:8px 10px;background:linear-gradient(#fff,rgba(255,255,255,.72) 70%,rgba(255,255,255,0));z-index:2}
.x{border:0;background:rgba(0,0,0,.07);width:34px;height:34px;border-radius:50%;font-size:17px;line-height:1;color:#374151}
.big{width:100%;display:block;background:#eceef2;object-fit:contain;max-height:62vh}
.big.ph{display:flex;align-items:center;justify-content:center;height:200px;color:#8b909a;font-size:13px}
.sheet-body{padding:12px 14px}
.sheet-body h2{margin:0 0 6px;font-size:17px;line-height:1.35;font-weight:700}
.orig{font-size:12.5px;color:#6b7280;margin:0 0 10px;word-break:break-word}
.meta{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 6px}
.meta span{background:#f2f3f5;border-radius:7px;padding:4px 9px;font-size:12px;color:#374151}
#eps{padding:0 14px 10px;display:flex;flex-wrap:wrap;gap:8px}
#eps:empty{display:none}
.eplab{flex:0 0 100%;font-size:12px;color:#6b7280;margin-bottom:2px}
.ep{border:1px solid #e5e7eb;background:#fff;color:#374151;border-radius:8px;padding:7px 11px;font-size:13px}
.ep.on{background:#e0334c;border-color:#e0334c;color:#fff}
#shots{padding:0 0 10px}
#shots img{display:block;width:100%;height:auto;background:#eceef2;margin:0 0 8px}
#shots img:last-child{margin-bottom:0}
.acts{display:flex;gap:10px;flex-wrap:wrap;padding:0 14px}
.b1{flex:1;min-width:130px;border:0;border-radius:10px;padding:12px;font-size:15px;font-weight:600;background:#e0334c;color:#fff}
.b1.off{background:#fff;color:#e0334c;border:1px solid #e0334c}
.b2{flex:1;min-width:110px;border:1px solid #e5e7eb;border-radius:10px;padding:12px;font-size:15px;background:#fff;color:#374151}"""

JS = r"""const sel=new Map(),btn=document.getElementById('send'),sheet=document.getElementById('sheet');
const upd=()=>{document.getElementById('sel').textContent='已选 '+sel.size+' 部';btn.disabled=!sel.size};
document.body.addEventListener('click',e=>{const c=e.target.closest('.card');if(!c)return;openSheet(c)});
function itemOf(d,key,url,title){return {code:key,url:url||'',title:title||'',site:d.src||''}}
function openSheet(c){
 const d=c.dataset;
 const shots=(d.shots||'').split(',').map(x=>x.trim()).filter(Boolean);
 const hi=shots[0]||'';
 let big=document.getElementById('big');
 if(hi){if(big.tagName!=='IMG'){const i=document.createElement('img');i.id='big';big.replaceWith(i);big=i}
  big.className='big';big.src=hi;big.onclick=()=>window.open(hi,'_blank')}
 else{if(big.tagName!=='DIV'){const dd=document.createElement('div');dd.id='big';big.replaceWith(dd);big=dd}
  big.className='big ph';big.removeAttribute('src');big.textContent='这一部没有图'}
 document.getElementById('cn').textContent=d.cn||d.t;
 document.getElementById('orig').textContent=(d.cn&&d.cn!==d.t)?d.t:'';
 const bits=[['编号',d.k],['分类',d.cat],['来源',d.src],['体积',d.z||'—'],['时长',d.dur||'—']];
 document.getElementById('meta').innerHTML=bits.filter(b=>b[1]).map(b=>'<span>'+b[0]+' '+b[1]+'</span>').join('');
 const box=document.getElementById('shots');
 const paintShots=list=>{box.innerHTML=list.slice(1).map(s=>'<img src="'+s+'" loading="lazy">').join('')};
 paintShots(shots);
 box.onclick=e=>{const im=e.target.closest('img');if(im)window.open(im.src,'_blank')};
 const eps=(d.eps?JSON.parse(d.eps):[]);
 const epbox=document.getElementById('eps');
 if(eps.length>1){epbox.innerHTML='<div class="eplab">共 '+eps.length+' 集 · 点集数选上</div>'+eps.map(e=>'<button class="ep'+(sel.has(e.k)?' on':'')+'" data-k="'+e.k+'" data-u="'+e.u+'" data-t="'+(e.t||'').replace(/"/g,'')+'">第'+(e.no||'?')+'集</button>').join('')}
 else{epbox.innerHTML=''}
 epbox.onclick=ev=>{const b=ev.target.closest('.ep');if(!b)return;
  const pe=eps.find(x=>x.k===b.dataset.k);if(pe&&pe.s&&pe.s.length)paintShots(pe.s);
  if(sel.has(b.dataset.k)){sel.delete(b.dataset.k);b.classList.remove('on')}
  else{sel.set(b.dataset.k,itemOf(d,b.dataset.k,b.dataset.u,b.dataset.t));b.classList.add('on')}
  paint();upd()};
 const cur=eps.length?eps[0]:null;
 const curKey=cur?cur.k:d.k;
 const pick=document.getElementById('pick');
 const paint=()=>{const on=sel.has(curKey);pick.textContent=on?'✓ 已选，点此取消':(cur?'选上最新一集（第'+(cur.no||'?')+'集）':'选上这部');pick.className='b1'+(on?' off':'')};
 paint();
 pick.onclick=()=>{const it=cur?itemOf(d,cur.k,cur.u,cur.t):itemOf(d,d.k,d.u,d.cn||d.t);
  const b=epbox.querySelector('.ep[data-k="'+it.code+'"]');
  if(sel.has(it.code)){sel.delete(it.code);if(b)b.classList.remove('on');if(!cur)c.classList.remove('on')}
  else{sel.set(it.code,it);if(b)b.classList.add('on');if(!cur)c.classList.add('on')}
  paint();upd()};
 sheet.classList.add('on');sheet.scrollTop=0;document.body.style.overflow='hidden';
}
const close=()=>{sheet.classList.remove('on');document.body.style.overflow=''};
document.getElementById('closeX').onclick=close;
document.getElementById('back').onclick=close;
sheet.addEventListener('click',e=>{if(e.target===sheet)close()});
document.querySelectorAll('.chip').forEach(ch=>ch.onclick=()=>{
 document.querySelectorAll('.chip').forEach(x=>x.classList.remove('on'));ch.classList.add('on');
 const f=ch.dataset.f;document.querySelectorAll('.sec').forEach(s=>s.hidden=(f!=='all'&&s.dataset.c!==f));
 document.getElementById('q').value='';filter('')});
const q=document.getElementById('q');
function filter(v){v=(v||'').trim().toLowerCase();
 document.querySelectorAll('.card').forEach(c=>{const t=(c.dataset.k+' '+c.dataset.t+' '+(c.dataset.cn||'')).toLowerCase();
  c.style.display=(!v||t.indexOf(v)>=0)?'':'none'})}
q.oninput=()=>filter(q.value);
document.getElementById('clr').onclick=()=>{sel.clear();document.querySelectorAll('.card.on,.ep.on').forEach(c=>c.classList.remove('on'));upd()};
btn.onclick=async()=>{const items=[...sel.values()];
 btn.disabled=true;const tip=document.getElementById('tip');tip.textContent='提交中…';
 try{const r=await fetch('/api/queue',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({items})});
  const j=await r.json();
  if(r.ok){tip.textContent='已入队 '+(j.accepted||0)+' 部'+((j.skipped)?'（跳过 '+j.skipped+'）':'');
   sel.clear();document.querySelectorAll('.card.on,.ep.on').forEach(c=>c.classList.remove('on'));upd()}
  else{tip.textContent=j.error||'失败';btn.disabled=false}}
 catch(e){tip.textContent='网络错误';btn.disabled=false}};"""


def _card_html(x: dict, cat: str, shots: list[str]) -> str:
    cover = ("<img loading=\"lazy\" src=\"%s\" alt=\"\">" % html.escape(shots[0])) if shots else \
            "<div class=\"ph\">无图</div>"
    eps = x.get("eps") or []
    meta = " · ".join([v for v in [x.get("size", ""), x.get("dur", ""), x.get("src", "")] if v])
    if eps:
        meta = "共 %d 集 · %s" % (len(eps), meta)
    eps_json = json.dumps([{"k": e["key"], "u": e.get("url", ""), "t": e.get("title", ""),
                            "no": e.get("no", 0), "s": e.get("shots") or []}
                           for e in eps], ensure_ascii=False) if eps else ""
    return ('<button class="card" data-k="%s" data-cat="%s" data-src="%s" data-u="%s" '
            'data-t="%s" data-cn="%s" data-z="%s" data-dur="%s" data-shots="%s" data-eps="%s">%s'
            '<span class="k">%s</span><span class="t">%s</span><span class="m">%s</span></button>' % (
                html.escape(x["key"]), html.escape(cat), html.escape(x.get("src", "")),
                html.escape(x.get("url", "") or ""), html.escape(x.get("title", "")),
                html.escape(x.get("title_cn") or x.get("title", "")),
                html.escape(x.get("size", "") or ""), html.escape(x.get("dur", "") or ""),
                html.escape(",".join(shots)), html.escape(eps_json), cover,
                html.escape(x["key"]), html.escape(x.get("title_cn") or x.get("title", "")),
                html.escape(meta)))


def render(site_dir: str | Path, snapshot: dict, *, title: str = "片库榜单",
           subtitle: str = "", copy_images: str | None = None) -> Path:
    """把当周快照渲染成单页。`copy_images` 指向成片图目录（p5_g 之类），会复制到 `<site>/shots`。"""
    site = Path(site_dir)
    (site / "shots").mkdir(parents=True, exist_ok=True)
    groups = snapshot.get("groups") or {}

    if copy_images and os.path.isdir(copy_images):
        for arr in groups.values():
            for x in arr:
                for rel in (x.get("shots") or []):
                    src = os.path.join(copy_images, rel)
                    dst = site / "shots" / rel
                    if os.path.exists(src) and not dst.exists():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)

    chips, secs = ['<button class="chip on" data-f="all">全部</button>'], []
    for cat in CATS:
        arr = groups.get(cat) or []
        chips.append('<button class="chip" data-f="%s">%s<b>%d</b></button>' % (cat, cat, len(arr)))
        cards = "".join(_card_html(x, cat, [("shots/" + s) for s in (x.get("shots") or [])])
                        for x in arr)
        secs.append('<section class="sec" data-c="%s"%s><div class="grid">%s</div></section>'
                    % (cat, "" if cat == CATS[0] else " hidden",
                       cards or '<p class="cnt">这一类这周没有新片</p>'))

    page = ("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1,viewport-fit=cover\">"
            "<meta name=\"theme-color\" content=\"#ffffff\">"
            "<title>%s · 日本/欧美/国产/动漫/短剧</title><style>%s</style></head><body>"
            "<header><h1>%s<small>%s</small></h1><div class=\"tabs\">%s</div>"
            "<div class=\"search\"><input id=\"q\" placeholder=\"搜编号 / 中文名 / 原名…\" autocomplete=\"off\"></div></header>"
            "%s"
            "<div id=\"sheet\"><div class=\"panel\">"
            "<div class=\"sheet-top\"><button class=\"x\" id=\"closeX\">✕</button></div>"
            "<div id=\"big\" class=\"big ph\">这一部没有图</div>"
            "<div class=\"sheet-body\"><h2 id=\"cn\"></h2><p class=\"orig\" id=\"orig\"></p>"
            "<div class=\"meta\" id=\"meta\"></div></div>"
            "<div id=\"eps\"></div>"
            "<div id=\"shots\"></div>"
            "<div class=\"acts\"><button class=\"b1\" id=\"pick\">选上这部</button>"
            "<button class=\"b2\" id=\"back\">返回</button></div>"
            "</div></div>"
            "<div class=\"foot\"><button class=\"send\" id=\"send\" disabled>入队下载</button>"
            "<button class=\"clr\" id=\"clr\">清空</button><span class=\"cnt\" id=\"sel\">已选 0 部</span>"
            "<span class=\"cnt\" id=\"tip\" style=\"margin-left:auto\"></span></div>"
            "<script>%s</script></body></html>") % (
        html.escape(title), CSS, html.escape(title), html.escape(subtitle or ""),
        "".join(chips), "".join(secs), JS)

    out = site / "index.html"
    out.write_text(page, encoding="utf-8")
    shutil.copy2(out, site / "rank.html")
    return out
