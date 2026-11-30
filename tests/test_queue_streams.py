"""队列带链接收单 + 挑选去重规则。"""
import json

from javpipe import queue, streams


def _cfg(tmp_path):
    return {"state_dir": str(tmp_path / "state"), "library_root": str(tmp_path / "lib"),
            "web": {"queue_file": str(tmp_path / "state" / "q.jsonl")}}


def test_enqueue_keeps_url(tmp_path):
    cfg = _cfg(tmp_path)
    added = queue.enqueue(cfg, [{"code": "hc#123", "url": "https://x/v/1", "title": "某片", "cat": "动漫"}])
    assert added == ["HC#123"]
    row = queue.row_of(cfg, "hc#123")
    assert row["url"] == "https://x/v/1" and row["cat"] == "动漫"


def test_enqueue_dedupes_and_upper(tmp_path):
    cfg = _cfg(tmp_path)
    queue.enqueue(cfg, [{"code": "mngs-080", "url": "u"}])
    assert queue.enqueue(cfg, [{"code": "MNGS-080", "url": "u"}]) == []


def test_parse_key_aes():
    pl = ('#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI="k.ts",IV=0x'
          '0000000000000000000000000000002A\n#EXTINF:4,\nseg1.ts\n')
    k = streams.parse_key(pl, "https://cdn/x/index.m3u8")
    assert k
    assert k["key_url"] == "https://cdn/x/k.ts"
    assert k["iv"][-1] == 0x2A


def test_parse_key_plain():
    assert streams.parse_key("#EXTM3U\n#EXTINF:4,\na.ts", "https://c/x.m3u8") is None
