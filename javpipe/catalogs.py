"""分类榜单源：五类（日本 / 欧美 / 国产 / 动漫 / 短剧）的列表页解析。

为什么单独一层：`rank.py` 是「按番号搜一部」，这里是「按类逛一片」——输入是一个
列表页 URL，输出是一批可直接勾选的条目（带封面、时长、原始链接）。

三条硬规矩，都是踩过坑写进来的：

1. **页面里混着别人的片子**。Jable / PornTrex 的详情页底部全是推荐位，抓「页面里第一个
   m3u8 / 第一张截图」会抓到别的片，结果封面是本片、剧照是隔壁的。所以每个详情解析器都
   先抠出**本片自己的编号**，再按编号挑流和截图（见 `jable_own_streams`）。
2. **剧集不能一集一张卡**。动漫站点大多是「第 1 集 / 第 2 集」独立页面，直接铺开看起来
   很碎；`group_series()` 把它们并成一部合集，各集留在 `eps` 里给页面做选集。
3. **解析都是纯函数**。输入 HTML，输出 dict/list，不联网 —— 这样才测得动；抓网页的
   `fetch_*` 只负责取 HTML，逻辑全在 `parse_*` 里。
"""
from __future__ import annotations

import html as _html
import re
from typing import Any

CATS = ("日本", "欧美", "国产", "动漫", "短剧")

# 站点默认地址（都写在这里，方便哪天换镜像只改一处）
JABLE = "https://jable.tv"
JABLE_LISTS = (f"{JABLE}/hot/", f"{JABLE}/hot/?t=today",
               f"{JABLE}/latest-updates/", f"{JABLE}/categories/chinese-subtitle/")
PORNTREX = "https://www.porntrex.com"
PORNTREX_LISTS = tuple(f"{PORNTREX}/latest-updates/" if p == 1
                       else f"{PORNTREX}/latest-updates/{p}/" for p in range(1, 5))
HENTAICITY = "https://hentaicity.com"
HENTAICITY_LISTS = (f"{HENTAICITY}/videos/straight/all-recent.html",
                    f"{HENTAICITY}/videos/straight/all-popular.html")
TANGXIN = "https://tangxinvlog.app"     # 官方域名全挂，只能用镜像
TANGXIN_LISTS = (f"{TANGXIN}/", f"{TANGXIN}/zh-tw/")


def hi_cover(url: str) -> str:
    """把列表页的缩略封面换成同站的 1280×720 版本（路径只差一个目录名）。

    Jable / PornTrex 的列表封面都是 320x180 / 300x168，详情页同目录下有 1280x720；
    换掉就不必为了「封面清楚」去抽帧，抽帧只补剧照。
    """
    u = url or ""
    for small in ("/320x180/", "/300x168/", "/320x169/", "/160x120/"):
        if small in u:
            return u.replace(small, "/1280x720/")
    return u


def _txt(s: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(s or "")).strip()


# ── Jable（日本）───────────────────────────────────────────────────────
def jable_video_id(url: str) -> str:
    """`https://jable.tv/videos/mngs-080/` → `mngs-080`"""
    m = re.search(r"/videos/([^/?#]+)", url or "")
    return m.group(1) if m else ""


def parse_jable_list(html: str) -> list[dict]:
    """列表页 → 卡片。Jable 的列表卡片带 `video-img-box` 容器。"""
    out: list[dict] = []
    for box in re.split(r'class="[^"]*video-img-box', html)[1:]:
        m = re.search(r'href="(https?://[^"]+/videos/[^"/]+/?)"', box)
        if not m:
            continue
        url = m.group(1)
        vid = jable_video_id(url)
        if not vid:
            continue
        title = re.search(r'alt="([^"]{3,200})"', box) or re.search(r"title=\"([^\"]{3,200})\"", box)
        # 列表图是懒加载：真实地址在 data-src，src 先放占位图 —— 只取第一个匹配会拿到 placeholder
        imgs = [u for u in re.findall(
            r'(?:data-src|data-original|src)="(https?://[^"]+\.(?:jpg|jpeg|webp))"', box)
            if "placeholder" not in u]
        img = imgs[0] if imgs else None
        dur = re.search(r">\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*<", box)
        out.append({"cat": "日本", "src": "jable", "key": vid.upper(),
                    "code": vid.upper(), "title": _txt(title.group(1)) if title else vid,
                    "url": url, "cover": hi_cover(img) if img else "",
                    "dur": dur.group(1) if dur else "", "size": ""})
    return out


def jable_own_streams(html: str) -> dict[str, str]:
    """从详情页里挑出**本片**的流与截图目录。

    本片编号来自 og:image（`.../videos_screenshots/63000/63611/320x180/1.jpg` →
    `63611`），随后只认路径里带 `63000/63611/63611` 的那条 m3u8 与 `63611_preview.mp4`。
    找不到编号时返回空 dict，让上层报错，而不是退化成「页面第一个」。
    """
    vid = ""
    m = re.search(r"videos_screenshots/\d+/(\d+)/", html or "")
    if m:
        vid = m.group(1)
    if not vid:
        return {}
    m3u8s = list(dict.fromkeys(re.findall(r"(https?://[^\"'\s]+?\.m3u8[^\"'\s]*)", html)))
    own = [u for u in m3u8s if f"/{vid}/{vid}." in u]
    previews = list(dict.fromkeys(re.findall(r"(https?://[^\"'\s]+?_preview\.mp4)", html)))
    own_pv = [u for u in previews if f"/{vid}_preview.mp4" in u]
    shots = (f"https://assets-cdn.jable.tv/contents/videos_screenshots/"
             f"{vid[:-5] if len(vid) > 5 else ''}000/{vid}/320x180/1.jpg")
    # 截图目录以页面里出现的真实前缀为准（不同站点分片规则不一样）
    sm = re.search(r"(https?://[^\"'\s]*videos_screenshots/\d+/\d+/)(?:320x180|preview\.jpg)", html)
    return {"id": vid, "m3u8": own[0] if own else "",
            "preview": own_pv[0] if own_pv else "",
            "shot_dir": sm.group(1) if sm else "",
            "shot_probe": shots}


# ── PornTrex（欧美）───────────────────────────────────────────────────
def parse_porntrex_list(html: str) -> list[dict]:
    out: list[dict] = []
    for b in re.split(r'class="[^"]*video-item', html)[1:]:
        m = re.search(r'href="(https?://www\.porntrex\.com/video/(\d+)/[^"]+)"', b)
        if not m:
            continue
        t = re.search(r'alt="([^"]{3,200})"', b)
        c = re.search(r'data-src="(//[^"]+?\.jpg[^"]*)"', b)
        dur = re.search(r'class="duration"[^>]*>\s*([\d:]{3,8})', b)
        out.append({"cat": "欧美", "src": "porntrex", "key": "ptx#" + m.group(2),
                    "title": _txt(t.group(1)) if t else m.group(2),
                    "url": m.group(1),
                    "cover": hi_cover(("https:" + c.group(1)) if c else ""),
                    "dur": dur.group(1) if dur else "", "size": ""})
    return out


def porntrex_own_streams(html: str, url: str) -> dict[str, str]:
    """只认带本片 id 的 get_file 直链（页面里也有推荐位的 mp4）。"""
    vid = ""
    m = re.search(r"/video/(\d+)/", url or "")
    if m:
        vid = m.group(1)
    mp4s = list(dict.fromkeys(re.findall(r"(https?://[^\"'\s]+?\.mp4[^\"'\s]*)", html)))
    own = [u for u in mp4s if vid and (f"/{vid}/" in u or f"_{vid}.mp4" in u)]
    poster = re.search(r'og:image"\s+content="([^"]+)"', html or "")
    return {"id": vid, "mp4": (own or mp4s or [""])[0],
            "poster": poster.group(1) if poster else ""}


# ── Hentaicity（动漫）─────────────────────────────────────────────────
def parse_hentaicity_list(html: str) -> list[dict]:
    """卡片：`/click/<n>-<n>/video/<slug>.html` + `.../videos/<a>/<id>/main.jpg`。"""
    pat = re.compile(r'href="(?:https://www\.hentaicity\.com)?/click/\d+-\d+/video/'
                     r'([A-Za-z0-9\-]+\.html)"')
    out: list[dict] = []
    for chunk in re.split(r'<div class="item"', html or "")[1:]:
        m = pat.search(chunk)
        cov = re.search(r"(https://cdn1\.images\.hentaicity\.com/videos/\d+/\d+/main\.jpg)", chunk)
        if not m or not cov:
            continue
        slug = m.group(1)
        alt = re.search(r'alt="([^"]{3,200})"', chunk)
        base = cov.group(1).rsplit("/", 1)[0]
        out.append({"cat": "动漫", "src": "hentaicity",
                    "key": "hc#" + slug.rsplit("-", 1)[-1].replace(".html", ""),
                    "title": _txt(alt.group(1)) if alt else slug.replace("-", " ")[:-5],
                    "url": f"{HENTAICITY}/video/{slug}",
                    "cover": base + "/1080p.jpg", "gbase": base,
                    "dur": "", "size": ""})
    return out


def hentaicity_own_streams(html: str) -> dict[str, str]:
    """动漫站点：封面 1920×1080、成片 720p.mp4（m3u8 分片有防盗链，只作兜底）。"""
    poster = re.search(r'og:image"\s+content="([^"]+)"', html or "")
    mp4 = re.search(r'(https?://[^"\'\s]+?/flv/\d+/\d+/)mobile\.mp4', html or "")
    master = re.search(r"(https?://[^\"'\s]+?master\.m3u8)", html or "")
    return {"poster": poster.group(1) if poster else "",
            "mp4_base": mp4.group(1) if mp4 else "",
            "m3u8": master.group(1) if master else ""}


def pick_hls_variant(master_text: str, base_url: str) -> str:
    """master m3u8 → 分辨率最高的那档（`RESOLUTION=1280x720`）。"""
    lines = (master_text or "").splitlines()
    best: tuple[int, str] = (0, "")
    for i, line in enumerate(lines):
        m = re.search(r"RESOLUTION=(\d+)x(\d+)", line)
        if not m:
            continue
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if not nxt or nxt.startswith("#"):
            continue
        url = nxt if nxt.startswith("http") else base_url.rsplit("/", 1)[0] + "/" + nxt
        area = int(m.group(1)) * int(m.group(2))
        if area > best[0]:
            best = (area, url)
    return best[1] or base_url


# ── JavBus（日本，番号型来源）────────────────────────────────────────
# 它和 jable 不一样：卡片自带番号，下载不走本站，而是拿番号去 MissAV/Jable 搜（`code_only`）。
# 封面 /pics/thumb/*.jpg 必须带 Referer: https://www.javbus.com/，否则 403（实测）。
JAVBUS = "https://www.javbus.com"
JAVBUS_LISTS = tuple(f"{JAVBUS}/page/{p}" for p in range(1, 4))

_JAVBUS_CARD = re.compile(
    r'<a class="movie-box" href="https://www\.javbus\.com/([A-Z0-9\-]{4,20})">(.*?)</a>', re.S)
_JAVBUS_CODE = re.compile(r"^[A-Z0-9]{2,6}-\d{2,5}$")


def parse_javbus_list(html: str) -> list[dict]:
    out: list[dict] = []
    for m in _JAVBUS_CARD.finditer(html or ""):
        code, body = m.group(1), m.group(2)
        if not _JAVBUS_CODE.match(code):
            continue
        t = re.search(r'<img src="(/pics/thumb/[^"]+)"\s+title="([^"]*)"', body)
        d2 = re.findall(r"<date>([^<]+)</date>", body)
        out.append({"cat": "日本", "src": "javbus", "key": code, "code": code,
                    "code_only": True,          # 下载靠番号去搜，不用本站链接
                    "title": _txt(t.group(2)) if t else code,
                    "url": f"{JAVBUS}/{code}",
                    "cover": (JAVBUS + t.group(1)) if t else "",
                    "date": d2[1] if len(d2) > 1 else "",
                    "dur": "", "size": ""})
    return out


# ── 18jav（日本，无码/流出）──────────────────────────────────────────
J18 = "https://18jav.tv"
J18_LISTS = (f"{J18}/latest-updates",)


def parse_18jav_list(html: str) -> list[dict]:
    out: list[dict] = []
    for b in (html or "").split('class="video-img-box')[1:]:
        u = re.search(r'<a href="(https://18jav\.tv/videos/[A-Za-z0-9\-]+)"', b)
        if not u:
            continue
        slug = u.group(1).rstrip("/").rsplit("/", 1)[-1]
        cov = re.search(r'data-src="(https://cdn\.18jav\.tv/storage/[^"]+)"', b)
        t = (re.search(r'<a[^>]+class="[^"]*title[^"]*"[^>]*>([^<]{3,200})</a>', b)
             or re.search(r"<h6[^>]*>\s*<a[^>]*>([^<]{3,200})</a>", b))
        dur = re.search(r'class="[^"]*duration[^"]*"[^>]*>\s*([\d:]{3,8})', b)
        out.append({"cat": "日本", "src": "18jav", "key": "18#" + slug, "code": slug,
                    "title": _txt(t.group(1)) if t else slug,
                    "url": u.group(1), "cover": cov.group(1) if cov else "",
                    "dur": dur.group(1) if dur else "", "size": ""})
    return out


def jav18_stream(html: str) -> dict[str, str]:
    m = re.search(r"(https?://[^\"'\s]+\.m3u8[^\"'\s]*)", html or "")
    poster = re.search(r'og:image"\s+content="([^"]+)"', html or "")
    return {"m3u8": m.group(1) if m else "",
            "poster": poster.group(1) if poster else ""}


# ── XVideos（欧美，月最佳榜）────────────────────────────────────────
# 一页 27 张卡；/best 会自动 302 到当月榜单。master m3u8 的档位顺序是
# 480p→1080p→360p，不能取「最后一条」，必须按 RESOLUTION 挑（见 pick_hls_variant）。
XVIDEOS = "https://www.xvideos.com"
XVIDEOS_LISTS = (f"{XVIDEOS}/best", f"{XVIDEOS}/best/2")


def parse_xvideos_list(html: str) -> list[dict]:
    out: list[dict] = []
    for b in (html or "").split('class="thumb-block')[1:]:
        vid = re.search(r'"id":"([a-z0-9]+)"', b)
        href = re.search(r'class="thumb-link" href="(/video\.[^"]+)"', b)
        if not vid or not href:
            continue
        t = re.search(r'class="title" title="([^"]+)"', b)
        c = re.search(r'data-src="(https?://[^"]+?\.jpg[^"]*)"', b)
        dur = re.search(r'class="duration">\s*([\d:]+)\s*<', b)
        views = re.search(r'class="views-count"[^>]*>([^<]+)<', b)
        out.append({"cat": "欧美", "src": "xvideos", "key": "xv#" + vid.group(1),
                    "title": _txt(t.group(1)) if t else vid.group(1),
                    "url": XVIDEOS + href.group(1),
                    "cover": c.group(1) if c else "",
                    "dur": dur.group(1) if dur else "",
                    "views": _txt(views.group(1)) if views else "", "size": ""})
    return out


def xvideos_stream(html: str) -> dict[str, str]:
    """详情页 → HLS master；兜底 setVideoUrlHigh 的直链。"""
    m = re.search(r"setVideoHLS\('([^']+)'\)", html or "")
    poster = re.search(r'og:image"\s+content="([^"]+)"', html or "")
    high = re.search(r"setVideoUrlHigh\('([^']+)'\)", html or "")
    cov = poster.group(1) if poster else ""
    if cov.startswith("//"):
        cov = "https:" + cov
    return {"m3u8": m.group(1) if m else "", "mp4": high.group(1) if high else "",
            "poster": cov}


# ── HQPorner（欧美，历史最高榜）──────────────────────────────────────
# 剧照不用抓：封面 `<hash>_main.jpg` 旁边就是 `<hash>_1..8.jpg`（都 206 可取）。
# 详情页不带 Referer: https://hqporner.com/top 会直接 404（实测）。
HQPORNER = "https://hqporner.com"
HQPORNER_LISTS = (f"{HQPORNER}/top",)


def parse_hqporner_list(html: str) -> list[dict]:
    """按 `<section class="box feature">` 切卡：按 href 切会把封面和标题切到两张卡里。"""
    out: list[dict] = []
    for b in (html or "").split('<section class="box feature">')[1:]:
        m = re.search(r'href="/hdporn/(\d+)-([^"]+?)\.html"', b)
        if not m:
            continue
        hid = m.group(1)
        t = re.search(r'click-trigger">\s*([^<]+?)\s*</a>', b)
        c = (re.search(r'defaultImage\("(//[^"]+?_main\.jpg)"', b)
             or re.search(r'<img[^>]+src="(//[^"]+?\.jpg)"', b))
        dur = re.search(r'(\d{1,3})m\s*(\d{0,2})s', b)
        out.append({"cat": "欧美", "src": "hqporner", "key": "hq#" + hid,
                    "title": _txt(t.group(1)) if t else hid,
                    "url": f"{HQPORNER}/hdporn/{hid}-{m.group(2)}.html",
                    "cover": ("https:" + c.group(1)) if c else "",
                    "dur": ("%sm%ss" % (dur.group(1), dur.group(2))) if dur else "",
                    "size": ""})
    return out


def hqporner_stream(html: str) -> dict[str, str]:
    """详情页 → mydaddy iframe 的 /pubs/<hash>/<q>.mp4，取最大档。"""
    iframe = re.search(r'<iframe[^>]+src="(//mydaddy\.cc/video/[^"]+)"', html or "")
    poster = re.search(r'og:image"\s+content="([^"]+)"', html or "")
    return {"pub": ("https:" + iframe.group(1)) if iframe else "",
            "poster": poster.group(1) if poster else ""}


# ── 糖心（国产）───────────────────────────────────────────────────────
def parse_tangxin_list(html: str) -> list[dict]:
    out: list[dict] = []
    for chunk in (html or "").split('href="/v/')[1:]:
        m = re.match(r"([0-9a-f]{4,32})", chunk)
        if not m:
            continue
        vid = m.group(1)
        alt = re.search(r'alt="([^"]{4,200})"', chunk)
        cov = re.search(r"(https://[a-z0-9.\-]+/videos/[0-9a-f]+/cover\.jpg)", chunk)
        out.append({"cat": "国产", "src": "tangxin", "key": "tx#" + vid,
                    "title": _txt(alt.group(1)) if alt else "tx#" + vid,
                    "url": f"{TANGXIN}/v/{vid}", "cover": cov.group(1) if cov else "",
                    "dur": "", "size": ""})
    return out


def tangxin_stream(html: str, vid: str) -> dict[str, str]:
    """详情页里的 m3u8（AES-128 加密，播放器用标准 #EXT-X-KEY）。"""
    m = re.search(r"(https?://[^\"'\s]+\.m3u8[^\"'\s]*)", html or "")
    poster = re.search(r'og:image"\s+content="([^"]+)"', html or "")
    return {"m3u8": m.group(1) if m else "",
            "poster": poster.group(1) if poster else "",
            "fallback": f"https://t.5gcdn.xyz/videos/{vid}/index.m3u8" if vid else ""}


# ── 短剧（外部 JSON 清单）─────────────────────────────────────────────
def parse_drama_json(data: str | bytes) -> list[dict]:
    """短剧站没有可直取的列表 API（页面里连 m3u8 都不给），所以这一类只认外部清单：

        [{"id": "abc123", "title": "标题", "cover": "https://.../c.jpg"}, ...]

    清单从哪来随你（手工整理 / 别的脚本抓），这里只负责变成候选条目。
    没有可播流 → 这一类只有封面，不会有抽帧剧照。
    """
    import json as _json
    try:
        rows = _json.loads(data)
    except (ValueError, TypeError):
        return []
    if isinstance(rows, dict):
        rows = rows.get("items") or rows.get("list") or []
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        vid = str(r.get("id") or r.get("vid") or "").strip()
        if not vid:
            continue
        out.append({"cat": "短剧", "src": "drama", "key": "drama#" + vid,
                    "title": _txt(r.get("title") or vid),
                    "url": r.get("url") or "", "cover": r.get("cover") or "",
                    "dur": r.get("dur") or "", "size": r.get("size") or ""})
    return out


def load_drama_list(path: str) -> list[dict]:
    import os
    if not path or not os.path.exists(path):
        return []
    with open(path, "rb") as f:
        return parse_drama_json(f.read())


# ── 剧集合并 ──────────────────────────────────────────────────────────
_EP_TAIL = re.compile(r"^(.*?)\s*(\d{1,3})$")
_TRAIL_PAREN = re.compile(r"\s*[（(\[][^）)\]]{0,60}[）)\]]\s*$")
_TRAIL_WORD = re.compile(r"\s*\b(?:ep|eps|episode|part|vol)\.?\s*\d{0,3}\s*$", re.I)


def series_base(title: str) -> tuple[str, int]:
    """`Weak Teacher 12 (ecchi anime)` → (`Weak Teacher`, 12)

    尾部括号注释和 `ep`/`part` 尾巴必须先剥：`12 (ecchi anime)` 匹配不上「结尾是数字」，
    整部剧就会被拆成 7 张散卡（真踩过）。
    """
    t = (title or "").strip()
    for _ in range(3):
        t2 = _TRAIL_WORD.sub("", _TRAIL_PAREN.sub("", t).strip()).strip()
        if t2 == t:
            break
        t = t2
    head = re.split(r"\s*[-–—]\s*", t, maxsplit=1)[0] if t else ""
    m = _EP_TAIL.match((head or t).strip())
    if m:
        return m.group(1).strip(" -–—") or t, int(m.group(2))
    return (head or t).strip(" -–—") or t, 0


def group_series(items: list[dict]) -> list[dict]:
    """把同一部剧集的各集并成一张卡；单个的保持原样（只是多了 `eps`）。"""
    groups: dict[str, dict] = {}
    singles: list[dict] = []
    for x in items:
        base, no = series_base(x.get("title") or "")
        slug = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-") or x["key"]
        if not no:
            singles.append(x)
            continue
        g = groups.setdefault(slug, {"base": base, "eps": []})
        g["eps"].append((no, x))
    out = []
    for slug, g in groups.items():
        eps = sorted(g["eps"], key=lambda p: p[0])
        last = eps[-1][1]
        item = {k: v for k, v in last.items() if k != "eps"}
        item.update({"key": "hcs#" + slug[:40], "title": g["base"],
                     "eps": [{"key": e[1]["key"], "title": e[1].get("title", ""),
                              "url": e[1].get("url", ""), "no": e[0],
                              "shots": e[1].get("shots") or []} for e in eps]})
        out.append(item)
    out += singles
    return out


# ── 抓取（只负责取 HTML）──────────────────────────────────────────────
def fetch_lists(scraper, urls, *, referer: str = "", lang: str = "en-US,en;q=0.9") -> list[str]:
    """按 URL 列表取页面；个别站点失败不整体失败（返回已拿到的）。"""
    pages = []
    for u in urls:
        try:
            r = scraper.get(u, retries=2, headers={"Referer": referer or u,
                                                   "Accept-Language": lang})
            if getattr(r, "status_code", 0) == 200:
                pages.append(r.text)
        except Exception:
            continue
    return pages


def collect(scraper, cfg: dict | None = None) -> dict[str, list[dict]]:
    """抓五类榜单，返回 {类别: [条目]}；动漫已按剧集合并。"""
    cfg = cfg or {}
    live = (cfg.get("catalogs") or {})
    out: dict[str, list[dict]] = {c: [] for c in CATS}

    if live.get("jable", True):
        seen, rows = set(), []
        for h in fetch_lists(scraper, JABLE_LISTS, referer=JABLE + "/"):
            for x in parse_jable_list(h):
                if x["key"] in seen:
                    continue
                seen.add(x["key"])
                rows.append(x)
        for h in fetch_lists(scraper, JAVBUS_LISTS, referer=JAVBUS + "/",
                             lang="zh-CN,zh;q=0.9"):
            for x in parse_javbus_list(h):
                if x["key"] in seen:            # javbus 的 key 就是番号，会撞 jable
                    continue
                seen.add(x["key"])
                rows.append(x)
        for h in fetch_lists(scraper, J18_LISTS, referer=J18 + "/",
                             lang="zh-CN,zh;q=0.9"):
            for x in parse_18jav_list(h):
                if x["key"] in seen:
                    continue
                seen.add(x["key"])
                rows.append(x)
        out["日本"] = rows

    if live.get("porntrex", True):
        seen, rows = set(), []
        for h in fetch_lists(scraper, PORNTREX_LISTS, referer=PORNTREX + "/"):
            for x in parse_porntrex_list(h):
                if x["key"] in seen:
                    continue
                seen.add(x["key"])
                rows.append(x)
        for h in fetch_lists(scraper, XVIDEOS_LISTS, referer=XVIDEOS + "/"):
            for x in parse_xvideos_list(h):
                if x["key"] in seen:
                    continue
                seen.add(x["key"])
                rows.append(x)
        for h in fetch_lists(scraper, HQPORNER_LISTS, referer=HQPORNER + "/top"):
            for x in parse_hqporner_list(h):
                if x["key"] in seen:
                    continue
                seen.add(x["key"])
                rows.append(x)
        out["欧美"] = rows

    if live.get("hentaicity", True):
        seen, rows = set(), []
        for h in fetch_lists(scraper, HENTAICITY_LISTS, referer=HENTAICITY + "/"):
            for x in parse_hentaicity_list(h):
                if x["key"] in seen:
                    continue
                seen.add(x["key"])
                rows.append(x)
        out["动漫"] = group_series(rows)

    if cfg.get("drama_list"):
        out["短剧"] = load_drama_list(cfg["drama_list"])

    if live.get("tangxin", True):
        seen, rows = set(), []
        for h in fetch_lists(scraper, TANGXIN_LISTS, referer=TANGXIN + "/",
                             lang="zh-CN,zh;q=0.9"):
            for x in parse_tangxin_list(h):
                if x["key"] in seen:
                    continue
                seen.add(x["key"])
                rows.append(x)
        out["国产"] = rows

    return out
