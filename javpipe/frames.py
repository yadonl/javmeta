"""原图剧照：从**成片流**里抽帧，而不是拿站点缩略图放大。

理由很实在：各站的「截图」几乎都是 320×180 的缩略图，点开就是糊的，挑片根本看不清。
成片流最低也是 720p，抽出来的帧是原生分辨率（1080p 片源就是 1920×1080），
一部片 1 张高清封面 + N 张剧照，才是能挑片的密度。

需要系统里有 `ffmpeg` / `ffprobe`（不在则跳过抽帧，只留封面，并在结果里标明）。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterable

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")
MIN_KEEP_BYTES = 4000        # 小于这个的图基本是占位图
MIN_KEEP_WIDTH = 600         # 比这窄的当缩略图，重抽


# ── 小工具 ────────────────────────────────────────────────────────────
def jpeg_size(data: bytes) -> tuple[int, int]:
    """不依赖 Pillow：直接读 JPEG 的 SOF 段拿宽高。"""
    i = 2
    n = len(data)
    while i < n - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3):        # SOF0/1/2/3
            h = (data[i + 5] << 8) | data[i + 6]
            w = (data[i + 7] << 8) | data[i + 8]
            return w, h
        i += 2 + ((data[i + 2] << 8) | data[i + 3])
    return 0, 0


def file_width(path: str) -> int:
    try:
        with open(path, "rb") as f:
            return jpeg_size(f.read(200000))[0]
    except OSError:
        return 0


def have_ffmpeg(binary: str = "ffmpeg") -> bool:
    return shutil.which(binary) is not None


def _origin(url: str) -> str:
    m = re.match(r"(https?://[^/]+)", url or "")
    return m.group(1) if m else ""


def _headers(referer: str) -> str:
    ref = referer or ""
    return f"Referer: {ref}\r\nOrigin: {_origin(ref)}\r\n"


def key_dir(key: str) -> str:
    return hashlib.md5(key.encode("utf-8")).hexdigest()[:16]


# ── ffprobe / ffmpeg ──────────────────────────────────────────────────
def probe_duration(url: str, referer: str = "", timeout: int = 120,
                   ffprobe: str = "ffprobe") -> tuple[float, int, int]:
    """返回 (时长秒, 宽, 高)；探不到就是 (0,0,0)。"""
    try:
        p = subprocess.run(
            [ffprobe, "-v", "error", "-user_agent", UA, "-headers", _headers(referer),
             "-show_entries", "format=duration:stream=width,height", "-of", "csv=p=0", url],
            capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return 0.0, 0, 0
    dur, w, h = 0.0, 0, 0
    for line in (p.stdout or "").splitlines():
        parts = [v for v in line.strip().split(",") if v]
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            w, h = int(parts[0]), int(parts[1])
        elif len(parts) == 1:
            try:
                dur = float(parts[0])
            except ValueError:
                pass
    return dur, w, h


def frame_times(duration: float, n: int = 6) -> list[float]:
    """在片长 12%–88% 之间均分取点，避开片头片尾。"""
    if not duration or duration < 4:
        return []
    if n <= 1:
        return [duration * 0.5]
    return [duration * (0.12 + 0.76 * i / (n - 1)) for i in range(n)]


def ffmpeg_cmd(url: str, referer: str, ts: float, out: str,
               ffmpeg: str = "ffmpeg") -> list[str]:
    return [ffmpeg, "-nostdin", "-v", "error", "-user_agent", UA,
            "-headers", _headers(referer),
            "-ss", "%.1f" % ts, "-i", url, "-frames:v", "1", "-q:v", "2", "-y", out]


def extract_frames(url: str, referer: str, out_dir: str, *, n: int = 6,
                   duration: float | None = None, timeout: int = 90) -> list[str]:
    """抽 n 帧到 out_dir，返回文件名列表（已存在且够大的跳过）。"""
    if not url or not have_ffmpeg():
        return []
    if duration is None:
        duration = probe_duration(url, referer)[0]
    names = []
    for idx, ts in enumerate(frame_times(duration, n), start=2):
        dst = os.path.join(out_dir, "%02d.jpg" % idx)
        if os.path.exists(dst) and os.path.getsize(dst) > MIN_KEEP_BYTES \
                and file_width(dst) >= MIN_KEEP_WIDTH:
            names.append(os.path.basename(dst))
            continue
        try:
            subprocess.run(ffmpeg_cmd(url, referer, ts, dst),
                           capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if os.path.exists(dst):
            if os.path.getsize(dst) > MIN_KEEP_BYTES:
                names.append(os.path.basename(dst))
            else:
                os.remove(dst)
    return names


# ── 一部的图 ──────────────────────────────────────────────────────────
def save_cover(data: bytes, out_dir: str) -> str | None:
    if not data or len(data) <= MIN_KEEP_BYTES:
        return None
    dst = os.path.join(out_dir, "01.jpg")
    with open(dst, "wb") as f:
        f.write(data)
    return "01.jpg"


def prepare_one(item: dict, root: str, *, stream: str = "", referer: str = "",
                cover_bytes: bytes | None = None, n: int = 6,
                force: bool = False) -> list[str]:
    """给一条候选准备图：`<root>/<hash>/01.jpg`（高清封面）+ 02..NN（成片抽帧）。

    返回相对 root 的路径列表，直接写回 `item["shots"]`。
    """
    sub = key_dir(item["key"])
    out_dir = os.path.join(root, sub)
    if force and os.path.isdir(out_dir):
        shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)

    shots: list[str] = []
    if cover_bytes:
        nm = save_cover(cover_bytes, out_dir)
        if nm:
            shots.append("%s/%s" % (sub, nm))
    if stream:
        for nm in extract_frames(stream, referer or item.get("url", ""), out_dir, n=n):
            shots.append("%s/%s" % (sub, nm))
    item["shots"] = shots
    return shots


def prepare(items: Iterable[dict], root: str, *, streams: dict[str, tuple[str, str]] | None = None,
            covers: dict[str, bytes] | None = None, n: int = 6, workers: int = 4,
            force: bool = False, log=print) -> dict[str, int]:
    """批量准备（`streams` = {key: (流地址, referer)}，`covers` = {key: 封面字节}）。

    返回 {key: 图数}；没图的条目 `shots` 为空列表，页面那边会显示占位。
    """
    streams = streams or {}
    covers = covers or {}
    os.makedirs(root, exist_ok=True)
    t0 = time.time()
    stat: dict[str, int] = {}

    def run(x: dict) -> None:
        st, ref = streams.get(x["key"], ("", ""))
        try:
            shots = prepare_one(x, root, stream=st, referer=ref,
                                cover_bytes=covers.get(x["key"]), n=n, force=force)
        except Exception as e:                                  # 单条失败不影响整体
            log("  ! %s 取图失败：%s" % (x["key"], str(e)[:60]))
            shots = []
        stat[x["key"]] = len(shots)

    items = list(items)
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(run, items))
    ok = sum(1 for v in stat.values() if v)
    log("剧照：%d/%d 部有图，共 %d 张，%.0fs"
        % (ok, len(items), sum(stat.values()), time.time() - t0))
    return stat


# ── 快照读写（只合并 shots，别把别的步骤的进度覆盖掉）─────────────────
def merge_shots_into(snapshot_path: str, items: Iterable[dict]) -> int:
    """按 key 把 shots 合并回快照文件：并行任务各写各的类目也不会互相覆盖。"""
    mine = {x["key"]: x.get("shots") or [] for x in items if x.get("shots")}
    if not mine or not os.path.exists(snapshot_path):
        return 0
    with open(snapshot_path, encoding="utf-8") as f:
        cur = json.load(f)
    n = 0
    for arr in (cur.get("groups") or {}).values():
        for x in arr:
            if x.get("key") in mine:
                x["shots"] = mine[x["key"]]
                n += 1
    tmp = snapshot_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=1)
    os.replace(tmp, snapshot_path)
    return n
