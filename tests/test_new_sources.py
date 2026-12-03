"""新增四个源 + 热度权重的回归测试（2026-12-03）。

这几段 HTML 都是从真实页面里抠下来的骨架，只留解析要用的属性——
改站点结构时先看这里，别拿整页 HTML 当 fixture（几百 KB 没法审）。
"""
from __future__ import annotations

from javpipe import catalogs, picks, streams

# ── JavBus ─────────────────────────────────────────────────────────────
JAVBUS_HTML = """
<div class="item">
  <a class="movie-box" href="https://www.javbus.com/DLDSS-571">
    <div class="photo-frame"><img src="/pics/thumb/abc123.jpg" title="テスト タイトル 谷"></div>
    <div class="photo-info"><span>
      <date>DLDSS-571</date>
      <date>2026-12-01</date>
    </span></div>
  </a>
</div>
<div class="item">
  <a class="movie-box" href="https://www.javbus.com/abc">
    <div class="photo-frame"><img src="/pics/thumb/x.jpg" title="不是番号"></div>
  </a>
</div>
"""


def test_parse_javbus_list():
    rows = catalogs.parse_javbus_list(JAVBUS_HTML)
    assert len(rows) == 1                                   # 非番号条目被丢掉
    x = rows[0]
    assert x["key"] == "DLDSS-571" and x["code_only"] is True
    assert x["cover"] == "https://www.javbus.com/pics/thumb/abc123.jpg"
    assert x["date"] == "2026-12-01"
    assert x["cat"] == "日本"


# ── 18jav ──────────────────────────────────────────────────────────────
J18_HTML = """
<div class="video-img-box mb-25">
  <div class="img-box"><a href="https://18jav.tv/videos/FC2PPV4165374">
    <img class="lazyload" data-src="https://cdn.18jav.tv/storage/2026/12/01/abc.jpg"></a></div>
  <div class="detail"><h6><a class="title" href="https://18jav.tv/videos/FC2PPV4165374">FC2PPV4165374 タイトル</a></h6>
    <span class="duration">45:10</span></div>
</div>
"""


def test_parse_18jav_list():
    rows = catalogs.parse_18jav_list(J18_HTML)
    assert len(rows) == 1
    x = rows[0]
    assert x["key"] == "18#FC2PPV4165374"
    assert x["cover"].startswith("https://cdn.18jav.tv/storage/")
    assert x["dur"] == "45:10"


# ── XVideos ────────────────────────────────────────────────────────────
XV_HTML = """
<div class="thumb-block" data-video='{"id":"olhtetvce51"}'>
  <a class="thumb-link" href="/video.olhtetvce51/x"><img data-src="https://cdn77.example/1.jpg"></a>
  <p class="title"><a class="title" title="Cute girl">Cute girl</a></p>
  <span class="duration">12:34</span>
  <span class="views-count">2.1M</span>
</div>
"""

XV_DETAIL = """
<script>html5player.setVideoHLS('https://hls-cdn.xvideos-cdn.com/hls.m3u8');
html5player.setVideoUrlHigh('https://cdn.x/x.mp4');</script>
<meta property="og:image" content="//cdn.x/cover.jpg">
"""

XV_MASTER = """#EXTM3U
#EXT-X-STREAM-INF:PROGRAM-ID=1,BANDWIDTH=815104,RESOLUTION=854x480,NAME="480p"
hls-480p.m3u8
#EXT-X-STREAM-INF:PROGRAM-ID=1,BANDWIDTH=3375104,RESOLUTION=1920x1080,NAME="1080p"
hls-1080p.m3u8
#EXT-X-STREAM-INF:PROGRAM-ID=1,BANDWIDTH=400000,RESOLUTION=640x360,NAME="360p"
hls-360p.m3u8
"""


def test_parse_xvideos_list():
    rows = catalogs.parse_xvideos_list(XV_HTML)
    assert len(rows) == 1
    x = rows[0]
    assert x["key"] == "xv#olhtetvce51"
    assert x["url"] == "https://www.xvideos.com/video.olhtetvce51/x"
    assert x["views"] == "2.1M"


def test_xvideos_stream_and_variant():
    st = catalogs.xvideos_stream(XV_DETAIL)
    assert st["m3u8"].endswith("hls.m3u8")
    assert st["poster"] == "https://cdn.x/cover.jpg"          # 协议相对 URL 要补齐
    # master 的档位顺序是 480p→1080p→360p，取最后一条 = 360p（老 bug），必须挑最高档
    best = streams.master_variant(XV_MASTER, "https://hls/xvids/hls.m3u8")
    assert best.endswith("hls-1080p.m3u8")


# ── HQPorner ───────────────────────────────────────────────────────────
HQ_HTML = """
<section class="box feature">
  <a href="/hdporn/82041-seduced_by_my_stepmom.html" class="image">
    <img src="//cdn.example/def456_main.jpg"></a>
  <h5><a href="/hdporn/82041-seduced_by_my_stepmom.html" class="click-trigger">Seduced by my stepmom</a></h5>
  <div class="meta-data">34m 25s</div>
</section>
"""

HQ_DETAIL = """
<iframe src="//mydaddy.cc/video/6b113d7d573e73.88111222/"></iframe>
<meta property="og:image" content="https://cdn.example/poster.jpg">
"""

HQ_PUB = """
<source src="https://s5.bigcdn.cc/pubs/6b113d7d573e73.88111222/720.mp4">
<source src="https://s5.bigcdn.cc/pubs/6b113d7d573e73.88111222/1080.mp4">
"""


def test_parse_hqporner_list():
    rows = catalogs.parse_hqporner_list(HQ_HTML)
    assert len(rows) == 1
    x = rows[0]
    assert x["key"] == "hq#82041"
    assert x["cover"] == "https://cdn.example/def456_main.jpg"
    assert x["dur"] == "34m25s"


def test_hqporner_stream():
    st = catalogs.hqporner_stream(HQ_DETAIL)
    assert st["pub"] == "https://mydaddy.cc/video/6b113d7d573e73.88111222/"


# ── 热度挑选 ───────────────────────────────────────────────────────────
def _row(src, i, n):
    return {"src": src, "key": "%s#%d" % (src, i), "title": "t%d" % i,
            "cover": "c.jpg", "url": "u"}


def test_heat_prefers_ranking_sources_over_latest():
    """porntrex(最新) 候选特别多也不能把榜单源挤死。"""
    rows = [_row("porntrex", i, 300) for i in range(300)]
    rows += [_row("hqporner", i, 50) for i in range(50)]
    rows += [_row("xvideos", i, 27) for i in range(27)]
    out = picks.pick(rows, 50, seen={}, lib={"codes": set(), "titles": set()}, week="2026-W49")
    srcs = [x["src"] for x in out]
    assert len(out) == 50
    assert srcs.count("hqporner") >= 10
    assert srcs.count("xvideos") >= 10
    assert srcs.count("porntrex") >= picks.FLOOR_PER_SRC


def test_floor_keeps_small_sources_alive():
    rows = [_row("hqporner", i, 100) for i in range(100)]
    rows += [_row("18jav", i, 2) for i in range(2)]
    out = picks.pick(rows, 10, seen={}, lib={"codes": set(), "titles": set()}, week="2026-W49")
    assert [x["src"] for x in out].count("18jav") == 2


def test_pick_skips_library_and_seen():
    rows = [_row("xvideos", 0, 1), _row("xvideos", 1, 1)]
    seen = {"xvideos#0": {"week": "2026-W48"}}
    out = picks.pick(rows, 5, seen=seen, lib={"codes": {"XVIDEOS#1"}, "titles": set()}, week="2026-W49")
    assert [x["key"] for x in out] == []
