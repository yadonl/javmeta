"""把「榜单里的一条」翻译成「能下的流」：mp4 直链还是 m3u8，用哪个 Referer。

为什么不在 `downloaders.py` 里一把梭：那层是**番号**驱动的（MissAV/Jable 搜索），
这层是**链接**驱动的（榜单直接给了详情页 URL）。两件事分开，出问题好定位。

每个站点都按「本片编号」锁流，不看页面里第一个——Jable / PornTrex 的详情页底部
全是推荐位，取第一个就会下到别人的片（封面是本片、剧照是隔壁的，踩过）。
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from . import catalogs


def abs_url(u: str) -> str:
    """补协议：PornTrex / Hentaicity 的 poster 常写成 `//host/x.jpg`，直接丢给请求会失败。"""
    u = (u or "").strip()
    if u.startswith("//"):
        return "https:" + u
    return u


def _page(scraper, url: str, referer: str = "", lang: str = "en-US,en;q=0.9") -> str:
    r = scraper.get(url, retries=2, headers={"Referer": referer or url, "Accept-Language": lang})
    if getattr(r, "status_code", 0) != 200:
        raise RuntimeError("详情页 %s 返回 %s" % (url, getattr(r, "status_code", "?")))
    return r.text


def _probe_mp4(scraper, url: str, referer: str = "") -> bool:
    """Range 探一小段，确认直链可用（有的站点 401/404 只对完整请求报错）。"""
    try:
        r = scraper.get(url, retries=1, headers={"Referer": referer or url, "Range": "bytes=0-2047"})
        return getattr(r, "status_code", 0) in (200, 206) and len(getattr(r, "content", b"") or b"") > 500
    except Exception:
        return False


def plan(scraper, item: dict) -> dict:
    """→ {"kind": "mp4"|"hls", "url", "referer", "title", "poster"}（不下载，只定位）"""
    src = (item.get("src") or item.get("site") or "").lower()   # 网页回传的字段叫 site
    url = item.get("url") or ""
    title = item.get("title") or item.get("key") or ""

    if src == "hentaicity":
        h = _page(scraper, url, catalogs.HENTAICITY + "/")
        st = catalogs.hentaicity_own_streams(h)
        if st.get("mp4_base"):
            for q in ("1080p", "720p", "mobile"):
                cand = st["mp4_base"] + q + ".mp4"
                if _probe_mp4(scraper, cand, url):
                    return {"kind": "mp4", "url": cand, "referer": url,
                            "title": title, "poster": abs_url(st.get("poster", ""))}
        if st.get("m3u8"):
            return {"kind": "hls", "url": st["m3u8"], "referer": url,
                    "title": title, "poster": abs_url(st.get("poster", ""))}
        raise RuntimeError("hentaicity 没找到可用流：%s" % url)

    if src == "porntrex":
        h = _page(scraper, url)
        st = catalogs.porntrex_own_streams(h, url)
        if st.get("mp4") and _probe_mp4(scraper, st["mp4"], url):
            return {"kind": "mp4", "url": st["mp4"], "referer": url,
                    "title": title, "poster": abs_url(st.get("poster", ""))}
        raise RuntimeError("porntrex 没找到本片直链：%s" % url)

    if src == "jable":
        h = _page(scraper, url, catalogs.JABLE + "/")
        st = catalogs.jable_own_streams(h)
        if st.get("m3u8"):
            return {"kind": "hls", "url": st["m3u8"], "referer": url,
                    "title": title, "poster": ""}
        if st.get("preview"):
            return {"kind": "mp4", "url": st["preview"], "referer": url,
                    "title": title, "poster": ""}
        raise RuntimeError("jable 没找到本片 m3u8（页面可能被拦）：%s" % url)

    if src == "tangxin":
        vid = (item.get("key") or "").split("#", 1)[-1]
        h = _page(scraper, url, catalogs.TANGXIN + "/", lang="zh-CN,zh;q=0.9")
        st = catalogs.tangxin_stream(h, vid)
        stream = st.get("m3u8") or st.get("fallback")
        if not stream:
            raise RuntimeError("糖心没找到 m3u8：%s" % url)
        return {"kind": "hls", "url": stream, "referer": url,
                "title": title, "poster": abs_url(st.get("poster", ""))}

    if src == "xvideos":
        h = _page(scraper, url)
        st = catalogs.xvideos_stream(h)
        if st.get("m3u8"):
            master = st["m3u8"]
            try:
                best = master_variant(_page(scraper, master, url), master)
            except Exception:
                best = ""
            # master 档位顺序是 480p→1080p→360p，取「最后一条」会拿到 360p；
            # 必须按 RESOLUTION 挑最高档（2026-12-03 实测：1080p 首片 3.4MB）
            return {"kind": "hls", "url": best or master, "referer": url,
                    "title": title, "poster": st.get("poster", "")}
        if st.get("mp4") and _probe_mp4(scraper, st["mp4"], url):
            return {"kind": "mp4", "url": st["mp4"], "referer": url,
                    "title": title, "poster": st.get("poster", "")}
        raise RuntimeError("xvideos 没找到可用流：%s" % url)

    if src == "hqporner":
        h = _page(scraper, url, catalogs.HQPORNER + "/top")   # 不带 Referer 直接 404
        st = catalogs.hqporner_stream(h)
        if not st.get("pub"):
            raise RuntimeError("hqporner 没找到 mydaddy iframe：%s" % url)
        page2 = _page(scraper, st["pub"], st["pub"])
        cand = re.findall(r'(https?://[^"\'\s]+/pubs/[^"\'\s]+?/(\d+)\.mp4)', page2)
        if not cand:
            cand = [("https:" + u, q) for u, q in
                    re.findall(r'(//[^"\'\s]+/pubs/[^"\'\s]+?/(\d+)\.mp4)', page2)]
        if not cand:
            raise RuntimeError("hqporner 没找到 /pubs mp4：%s" % st["pub"])
        u, _q = max(cand, key=lambda t: int(t[1]))        # 360/720/1080 取最高档
        return {"kind": "mp4", "url": u, "referer": st["pub"],
                "title": title, "poster": st.get("poster", "")}

    if src.startswith("18jav"):
        h = _page(scraper, url, catalogs.J18 + "/", lang="zh-CN,zh;q=0.9")
        st = catalogs.jav18_stream(h)
        if st.get("m3u8"):
            return {"kind": "hls", "url": st["m3u8"], "referer": "https://18jav.tv/",
                    "title": title, "poster": st.get("poster", "")}
        raise RuntimeError("18jav 没找到 m3u8：%s" % url)

    if src == "javbus":
        raise RuntimeError("javbus 是番号型来源，请按番号下载（worker 会走 fetch_one）")

    raise RuntimeError("这类来源还不支持下载：%s" % (src or "?"))


def master_variant(master_text: str, base_url: str) -> str:
    """master playlist → 最高分辨率那一路（纯函数，测试用）。"""
    return catalogs.pick_hls_variant(master_text, base_url)


def key_is_encrypted(playlist_text: str) -> bool:
    return "#EXT-X-KEY" in (playlist_text or "") and "METHOD=NONE" not in (playlist_text or "")


def parse_key(playlist_text: str, media_url: str) -> dict | None:
    """解析 `#EXT-X-KEY:METHOD=AES-128,URI="k.ts",IV=0x...`；无加密返回 None。"""
    if not key_is_encrypted(playlist_text):
        return None
    m = re.search(r'#EXT-X-KEY:METHOD=AES-128[^\n]*URI="([^"]+)"', playlist_text)
    if not m:
        raise RuntimeError("HLS 用的是非 AES-128 加密，暂不支持")
    iv = re.search(r"IV=0x([0-9a-fA-F]{32})", playlist_text)
    return {"key_url": urljoin(media_url, m.group(1)),
            "iv": bytes.fromhex(iv.group(1)) if iv else None}
