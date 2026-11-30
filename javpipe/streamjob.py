"""榜单勾选 → 真下载：一条链接进来，一个 mp4 出去。

跟 `pipeline.fetch_one` 的区别：那条是「番号优先」（磁力 → 站点搜 → 刮削 → 入库），
这条是「链接优先」（榜单直接给了详情页 → 定位流 → 下 → 落库）。两条共用库目录和
命名规则，互不影响。

落盘规则：
- 目录 `<library_root>/<分类>/<标题>`，文件名 `<标题>.mp4`；
- 先写 `.part`，下完原子改名 —— 半截文件不能被当成「已入库」；
- 失败不删已有文件，报错交给队列标记 failed。
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

from . import downloaders, streams

_BAD = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def safe_name(s: str, limit: int = 110) -> str:
    s = _BAD.sub(" ", (s or "").strip()).strip(" .")
    s = re.sub(r"\s+", " ", s)
    return s[:limit] or "untitled"


def target_path(cfg: dict, item: dict, ext: str = "mp4") -> Path:
    root = Path((cfg.get("library_root") or "~/media/jav")).expanduser()
    cat = safe_name(item.get("cat") or "未分类", 20)
    title = safe_name(item.get("title") or item.get("code") or item.get("key") or "untitled")
    return root / cat / title / (title + "." + ext)


def download(cfg: dict, scraper, item: dict, *, log=print, dry_run: bool = False) -> dict:
    """下载一条榜单条目。返回 {status, path, size, kind}。"""
    code = item.get("code") or item.get("key") or ""
    info = streams.plan(scraper, item)
    kind = info["kind"]
    dst = target_path(cfg, item, "mp4" if kind in ("mp4", "hls") else "mp4")
    log(f"  → {code} | {kind} | {info['url'][:90]}")
    if dry_run:
        return {"status": "dry-" + kind, "path": str(dst), "code": code}

    dst.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    if kind == "mp4":
        downloaders.mp4_download(scraper, info["url"], str(dst),
                                 referer=info.get("referer", ""), log=log)
    else:
        workers = int((cfg.get("download") or {}).get("segment_workers", 8))
        retries = int((cfg.get("download") or {}).get("segment_retries", 5))
        downloaders.hls_download(scraper, info["url"], str(dst),
                                 referer=info.get("referer", ""),
                                 workers=workers, retries=retries, log=log)
    size = os.path.getsize(dst) if os.path.exists(dst) else 0
    log(f"  ✓ {size/1024/1024:.0f}MB / {time.time()-t0:.0f}s -> {dst}")
    return {"status": "downloaded", "path": str(dst), "size": size,
            "kind": kind, "code": code, "title": item.get("title", "")}
