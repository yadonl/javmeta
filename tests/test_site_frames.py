"""剧照 / 单页 / 队列：不联网、不需要 ffmpeg 也能跑。"""
import io
import json
import struct
from pathlib import Path

from javpipe import frames, site


def _fake_jpeg(w: int, h: int, pad: int = 8000) -> bytes:
    """拼一个只有 SOF0 头的假 JPEG，够 jpeg_size 读宽高。"""
    sof = b"\xff\xc0" + struct.pack(">H", 17) + b"\x08" + struct.pack(">HH", h, w) + b"\x03" + b"\x00" * 9
    return b"\xff\xd8" + sof + b"\x00" * pad + b"\xff\xd9"


def test_jpeg_size():
    assert frames.jpeg_size(_fake_jpeg(1280, 720)) == (1280, 720)
    assert frames.jpeg_size(b"not a jpeg") == (0, 0)


def test_frame_times_skip_head_tail():
    ts = frames.frame_times(1000, 6)
    assert len(ts) == 6
    assert ts[0] == 120 and ts[-1] == 880
    assert frames.frame_times(0, 6) == []


def test_ffmpeg_cmd_carries_headers():
    cmd = frames.ffmpeg_cmd("https://h/x/index.m3u8", "https://site/v/1", 12.5, "/tmp/a.jpg")
    joined = " ".join(cmd)
    assert "Referer: https://site/v/1" in joined
    assert "Origin: https://site" in joined
    assert "-ss 12.5" in joined


def test_prepare_one_cover_only(tmp_path):
    item = {"key": "MNGS-080", "url": "https://x"}
    shots = frames.prepare_one(item, str(tmp_path), cover_bytes=_fake_jpeg(1920, 1080))
    assert shots and shots[0].endswith("/01.jpg")
    assert (tmp_path / shots[0]).exists()


def test_merge_shots_keeps_other_categories(tmp_path):
    snap = tmp_path / "w.json"
    snap.write_text(json.dumps({"groups": {
        "日本": [{"key": "A", "shots": []}],
        "动漫": [{"key": "B", "shots": ["x/01.jpg"]}]}}, ensure_ascii=False), encoding="utf-8")
    frames.merge_shots_into(str(snap), [{"key": "A", "shots": ["a/01.jpg"]}])
    cur = json.loads(snap.read_text(encoding="utf-8"))
    assert cur["groups"]["日本"][0]["shots"] == ["a/01.jpg"]
    assert cur["groups"]["动漫"][0]["shots"] == ["x/01.jpg"]      # 别类没被覆盖


SNAPSHOT = {"week": "2026-W49", "groups": {
    "日本": [{"key": "MNGS-080", "title": "原题", "title_cn": "中文题", "src": "jable",
              "url": "https://jable.tv/videos/mngs-080/", "dur": "01:58:23",
              "shots": ["aaaa/01.jpg", "aaaa/02.jpg", "aaaa/03.jpg"]}],
    "动漫": [{"key": "hcs#my-girlfriend", "title": "My Girlfriend", "src": "hentaicity",
              "url": "https://hentaicity.com/video/my-girlfriend-4.html",
              "shots": ["bbbb/01.jpg", "bbbb/02.jpg"],
              "eps": [{"key": "hc#3", "url": "u3", "title": "My Girlfriend 3", "no": 3},
                      {"key": "hc#4", "url": "u4", "title": "My Girlfriend 4", "no": 4}]}],
    "欧美": [], "国产": [], "短剧": []}}


def test_render_page(tmp_path):
    p = site.render(tmp_path, SNAPSHOT, title="榜单", subtitle="2026-W49")
    html = p.read_text(encoding="utf-8")
    # 详情顺序：封面 → 文字 → 选集 → 剧照 → 选上/返回
    order = [html.index('id="big"'), html.index('class="sheet-body"'),
             html.index('id="eps"'), html.index('id="shots"'), html.index('class="acts"')]
    assert order == sorted(order)
    assert 'id="link"' not in html                    # 不放「打开原站」
    assert 'id="strip"' not in html                   # 不做缩略图条
    assert "shots/aaaa/02.jpg" in html                # 剧照整幅排
    assert "共 2 集" in html
    assert (tmp_path / "rank.html").exists()
    # 卡片带够渲染详情的数据
    assert 'data-eps="' in html and "hc#3" in html


def test_render_copies_images(tmp_path):
    src = tmp_path / "imgs" / "aaaa"
    src.mkdir(parents=True)
    (src / "01.jpg").write_bytes(_fake_jpeg(1920, 1080))
    out = tmp_path / "site"
    site.render(out, SNAPSHOT, copy_images=str(tmp_path / "imgs"))
    assert (out / "shots" / "aaaa" / "01.jpg").exists()
