"""榜单源解析：只测纯函数（HTML 进、结构出），不联网。"""
from javpipe import catalogs


JABLE_LIST = """
<div class="video-img-box mb-e-20">
  <a href="https://jable.tv/videos/mngs-080/" title="明明是被操的年上女">
    <img data-src="https://assets-cdn.jable.tv/contents/videos_screenshots/63000/63611/320x180/1.jpg" alt="明明是被操的年上女">
  </a><span class="label">01:58:23</span>
</div>
<div class="video-img-box mb-e-20">
  <a href="https://jable.tv/videos/abp-123/" title="第二部">
    <img data-src="https://assets-cdn.jable.tv/contents/videos_screenshots/1/1234/320x180/1.jpg" alt="第二部">
  </a>
</div>
"""

JABLE_DETAIL = """
<meta property="og:image" content="https://assets-cdn.jable.tv/contents/videos_screenshots/63000/63611/320x180/1.jpg">
<script>var hls='https://akuma-trstin.mushroomtrack.com/hls/tok/ts/63000/63611/63611.m3u8';</script>
<video data-preview="https://assets-cdn.jable.tv/contents/videos_screenshots/63000/63611/63611_preview.mp4"></video>
<!-- 推荐位：别人的片 -->
<script>var other='https://akuma-trstin.mushroomtrack.com/hls/tok2/ts2/63000/63999/63999.m3u8';</script>
<video data-preview="https://assets-cdn.jable.tv/contents/videos_screenshots/63000/63999/63999_preview.mp4"></video>
"""

HENTAI_LIST = """
<div class="item">
  <a href="/click/17-216/video/my-girlfriend-3.html"><img alt="My Girlfriend 3 - Beach" src="https://cdn1.images.hentaicity.com/videos/12/345/main.jpg"></a>
</div>
<div class="item">
  <a href="/click/17-217/video/my-girlfriend-4.html"><img alt="My Girlfriend 4 - Night" src="https://cdn1.images.hentaicity.com/videos/12/346/main.jpg"></a>
</div>
"""

MASTER = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360
360/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720
720/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1920x1080
1080/index.m3u8
"""


def test_jable_list():
    rows = catalogs.parse_jable_list(JABLE_LIST)
    assert len(rows) == 2
    assert rows[0]["key"] == "MNGS-080"
    assert rows[0]["url"].endswith("/videos/mngs-080/")
    assert rows[0]["cover"].endswith(".jpg")


def test_jable_own_streams_skips_recommended():
    """详情页里混着推荐位：只认本片 id 的 m3u8 / preview（封面和剧照串片就是这里出的错）。"""
    st = catalogs.jable_own_streams(JABLE_DETAIL)
    assert st["id"] == "63611"
    assert st["m3u8"].endswith("/63611/63611.m3u8")
    assert "63999" not in st["m3u8"]
    assert st["preview"].endswith("63611_preview.mp4")


def test_jable_own_streams_without_id_is_empty():
    assert catalogs.jable_own_streams("<html>nothing</html>") == {}


def test_hentaicity_list_and_grouping():
    rows = catalogs.parse_hentaicity_list(HENTAI_LIST)
    assert len(rows) == 2
    assert rows[0]["cover"].endswith("/1080p.jpg")
    grouped = catalogs.group_series(rows)
    assert len(grouped) == 1                      # 两集并成一部
    assert len(grouped[0]["eps"]) == 2
    assert grouped[0]["eps"][0]["no"] == 3
    assert grouped[0]["title"].startswith("My Girlfriend")


def test_series_base():
    assert catalogs.series_base("My Girlfriend 3 - Beach") == ("My Girlfriend", 3)
    assert catalogs.series_base("素敵な人妻の昼下がり") == ("素敵な人妻の昼下がり", 0)
    # 尾部括号 / ep 尾巴不能挡住集号（不然整部剧会被拆成散卡）
    assert catalogs.series_base("Weak Teacher 12 (ecchi anime)") == ("Weak Teacher", 12)
    assert catalogs.series_base("Busty Cheating Wives 2 ep") == ("Busty Cheating Wives", 2)


def test_group_series_merges_parenthesised_episodes():
    rows = [{"cat": "动漫", "src": "hentaicity", "key": "hc#%d" % i, "title": "Weak Teacher %d (ecchi anime)" % i,
             "url": "u%d" % i, "cover": "c", "shots": ["s%d/01.jpg" % i]} for i in range(6, 13)]
    merged = catalogs.group_series(rows)
    assert len(merged) == 1
    assert merged[0]["title"] == "Weak Teacher"
    assert [e["no"] for e in merged[0]["eps"]] == list(range(6, 13))
    assert merged[0]["eps"][0]["shots"] == ["s6/01.jpg"]


def test_pick_hls_variant_highest():
    url = catalogs.pick_hls_variant(MASTER, "https://h/x/master.m3u8")
    assert url.endswith("1080/index.m3u8")


def test_tangxin_list():
    html = ('<a href="/v/6b0a544b43b219eee901b072" title="x">'
            '<img alt="寂寞的嫂子" src="https://x/videos/6b0a/cover.jpg"></a>')
    rows = catalogs.parse_tangxin_list(html)
    assert rows[0]["key"].startswith("tx#")
    assert rows[0]["title"] == "寂寞的嫂子"


def test_parse_drama_json():
    rows = catalogs.parse_drama_json('{"items":[{"id":"abc","title":"某短剧","cover":"c.jpg"},{"noid":1}]}')
    assert len(rows) == 1
    assert rows[0]["key"] == "drama#abc" and rows[0]["cat"] == "短剧"


def test_hi_cover():
    assert catalogs.hi_cover("https://a/videos_screenshots/1/2/320x180/1.jpg").endswith("/1280x720/1.jpg")
    assert catalogs.hi_cover("https://a/300x168/1.jpg").endswith("/1280x720/1.jpg")
    assert catalogs.hi_cover("https://a/1080p.jpg") == "https://a/1080p.jpg"


def test_jable_list_skips_placeholder():
    html = ('<div class="video-img-box"><a href="https://jable.tv/videos/x-1/" title="t">'
            '<img src="https://assets-cdn.jable.tv/assets/images/placeholder-md.jpg" '
            'data-src="https://assets-cdn.jable.tv/contents/videos_screenshots/1/2/320x180/1.jpg" alt="t">'
            '</a></div>')
    rows = catalogs.parse_jable_list(html)
    assert rows[0]["cover"].endswith("/1280x720/1.jpg")
