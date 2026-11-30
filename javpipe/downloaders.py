"""下载器：qBittorrent（磁力）+ HLS 分片（流媒体站点）。

两条路都返回「本地视频文件路径」，上层不用关心来源。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urljoin

VIDEO_EXT = (".mp4", ".mkv", ".avi", ".wmv", ".ts", ".m4v", ".mov")

# qBittorrent 的「下完了」状态名。5.0 起把 pausedUP/pausedDL 改名成 stoppedUP/stoppedDL，
# 5.x 还多了 moving（完成瞬间在搬文件）。这张表少一个，下完的种子就会被判成「停滞」，
# 随后 delete_files=True 把片子连种一起删 —— 实测踩过，白丢 GB 级文件。
DONE_STATES = ("pausedUP", "stoppedUP", "queuedUP", "uploading", "stalledUP",
               "forcedUP", "moving")
ERR_STATES = ("error", "missingFiles")
# 还在动的状态：progress 显示 1 也不能当完成（校验/搬运完才算）
ACTIVE_STATES = ("downloading", "metaDL", "forcedMetaDL", "allocating", "queuedDL",
                 "stalledDL", "checkingDL", "checkingUP", "checkingResumeData")

# HLS：一个合法 TS 分片至少 188 字节（一个 TS 包）；小于这个就是坏响应
MIN_SEGMENT_BYTES = 188
# 已有分片大于这个才认作「下好了」，重跑时跳过
REUSE_SEGMENT_BYTES = 1024


# ── qBittorrent Web API ───────────────────────────────────────────────
class QBittorrent:
    def __init__(self, cfg: dict):
        q = cfg["qbittorrent"]
        self.base = q["url"].rstrip("/")
        self.user = q.get("username", "admin")
        self.password = q.get("password", "")
        self.category = q.get("category", "")
        self._cookie = ""
        self._login()

    # -- 基础 ---------------------------------------------------------
    def _login(self):
        try:
            r = self._post("/api/v2/auth/login",
                           data={"username": self.user, "password": self.password},
                           headers={"Referer": self.base, "Origin": self.base})
        except Exception as e:
            raise RuntimeError(f"qBittorrent 连不上（{self.base}）: {e}") from e
        body = (r.text or "").strip()
        # 老版本返回 "Ok."，4.5+ 返回 204 空体；失败一律带 "Fails."
        if "Fails" in body or (not body and getattr(r, "status", 0) not in (200, 204)):
            raise RuntimeError("qBittorrent 登录失败：账号或密码不对（或 IP 被 ban）")
        self._cookie = "; ".join(f"{k}={v}" for k, v in r.cookies.items())
        if not self._cookie:
            raise RuntimeError("qBittorrent 登录成功但没拿到 cookie（WebUI 的 CSRF 保护？）")

    def _post(self, path, **kw):
        return _req(self.base + path, method="POST", cookie=self._cookie, **kw)

    def _get(self, path, **kw):
        return _req(self.base + path, method="GET", cookie=self._cookie, **kw)

    def version(self) -> str:
        r = self._get("/api/v2/app/version")
        return r.text.strip()

    def backend(self) -> str:
        try:
            r = self._get("/api/v2/app/buildInfo")
            return f"qBittorrent {self.version()}"
        except Exception:
            return "qBittorrent (unknown)"

    def save_path(self) -> str:
        r = self._get("/api/v2/app/preferences")
        return (r.json() or {}).get("save_path", "")

    def set_save_path(self, path: str):
        import json as _json
        self._post("/api/v2/app/setPreferences",
                   data={"json": _json.dumps({"save_path": path})},
                   headers={"Content-Type": "application/x-www-form-urlencoded"})

    # -- 任务 ---------------------------------------------------------
    def add_magnet(self, magnet: str, save_path: str, tag: str = "") -> bool:
        data = {"urls": magnet, "savepath": save_path}
        if self.category:
            data["category"] = self.category
        if tag:
            data["tags"] = tag
        r = self._post("/api/v2/torrents/add", data=data)
        return "Ok" in (r.text or "")

    def info(self, infohash: str) -> dict | None:
        r = self._get(f"/api/v2/torrents/info?hashes={infohash}")
        arr = r.json() or []
        return arr[0] if arr else None

    def files(self, infohash: str) -> list[dict]:
        r = self._get(f"/api/v2/torrents/files?hashes={infohash}")
        return r.json() or []

    def delete(self, infohash: str, delete_files: bool = True):
        self._post("/api/v2/torrents/delete",
                   data={"hashes": infohash, "deleteFiles": "true" if delete_files else "false"})

    def wait(self, infohash: str, *, timeout: int = 1800, stall_window: int = 180,
             min_bps: int = 200 * 1024, poll: int = 20) -> tuple[str, dict | None]:
        """等到下完；连续 stall_window 秒低于 min_bps 就放弃。
        返回 (state, info) —— state: done | stalled | timeout | error
        """
        t0 = time.time()
        slow_since = None
        last = None
        while time.time() - t0 < timeout:
            try:
                info = self.info(infohash)
            except Exception as e:
                return "error", {"error": str(e)}
            if not info:
                return "error", {"error": "任务不在 qB 里（可能被删）"}
            last = info
            st = info.get("state", "")
            try:
                progress = float(info.get("progress") or 0)
            except (TypeError, ValueError):
                progress = 0.0
            if st in ERR_STATES:
                return "error", info
            # 完成判定：状态名命中，或者字节已经齐了（progress≈1 且不在动的状态）
            if st in DONE_STATES or (progress >= 0.999 and st not in ACTIVE_STATES):
                return "done", info
            speed = float(info.get("dlspeed") or 0)
            if speed < min_bps:
                slow_since = slow_since or time.time()
                if time.time() - slow_since >= stall_window:
                    return "stalled", info
            else:
                slow_since = None
            time.sleep(poll)
        return "timeout", last


def _req(url: str, *, method: str = "GET", cookie: str = "", timeout: int = 30, **kw):
    import urllib.parse
    import urllib.request
    data = kw.pop("data", None)
    headers = kw.pop("headers", {}) or {}
    if cookie:
        headers["Cookie"] = cookie
    if data is not None and isinstance(data, dict):
        data = urllib.parse.urlencode(data).encode()
        headers.setdefault("Content-Type", "application/x-www-form-urlencoded")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read().decode("utf-8", "replace")

        class _R:
            def __init__(self, text, hdrs, status):
                self.text = text
                self.headers = hdrs
                self.status = status

            def json(self):
                import json as _j
                return _j.loads(self.text)

            @property
            def cookies(self):
                out = {}
                for k, v in self.headers.items():
                    if k.lower() == "set-cookie":
                        for part in v.split(";"):
                            if "=" in part:
                                kk, vv = part.split("=", 1)
                                out[kk.strip()] = vv.strip()
                return out

        return _R(body, r.headers, r.status)


# ── HLS（m3u8 → ts 分片 → mp4）────────────────────────────────────────
def _http_get(scraper, url, *, referer: str = "", binary: bool = False, retries: int = 4):
    headers = {"Referer": referer} if referer else {}
    last = None
    for i in range(retries):
        try:
            r = scraper.get(url, headers=headers, retries=1)
            if r.status_code == 200:
                return r.content if binary else r.text
            last = f"HTTP {r.status_code}"
        except Exception as e:
            last = str(e)
        time.sleep(1.2 * (i + 1))
    raise RuntimeError(f"拉取失败 {url}: {last}")


def pick_variant(scraper, m3u8_url: str, referer: str = "") -> str:
    """master playlist 里挑码率最高的一路；media playlist 原样返回。"""
    text = _http_get(scraper, m3u8_url, referer=referer)
    if "#EXT-X-STREAM-INF" not in text:
        return m3u8_url
    best_bw, best_url = -1, None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for i, ln in enumerate(lines):
        if ln.startswith("#EXT-X-STREAM-INF"):
            m = re.search(r"BANDWIDTH=(\d+)", ln)
            bw = int(m.group(1)) if m else 0
            nxt = next((x for x in lines[i + 1:] if not x.startswith("#")), None)
            if nxt and bw > best_bw:
                best_bw, best_url = bw, urljoin(m3u8_url, nxt)
    return best_url or m3u8_url


def hls_download(scraper, m3u8_url: str, out_path: str, *, referer: str = "",
                 workers: int = 8, retries: int = 5, log=print,
                 max_segments: int | None = None) -> str:
    """下 HLS：分片并发 + 断点续传 + ffmpeg 合成。返回最终 mp4 路径。

    max_segments 只给自检用（下一小段验证通路），正常调用留 None 全下。
    """
    media = pick_variant(scraper, m3u8_url, referer)
    playlist = _http_get(scraper, media, referer=referer)
    base = media.rsplit("/", 1)[0] + "/"

    # AES-128 加密的站（如糖心）分片是密文：先取 16 字节 key，逐片 AES-CBC 解
    aes_key, aes_iv = None, None
    if "#EXT-X-KEY" in playlist and "METHOD=NONE" not in playlist:
        km = re.search(r'#EXT-X-KEY:METHOD=AES-128[^\n]*URI="([^"]+)"', playlist)
        if not km:
            raise RuntimeError("HLS 用的是非 AES-128 加密，暂不支持")
        kurl = urljoin(media, km.group(1))
        key_bytes = _http_get(scraper, kurl, referer=referer, binary=True)
        if not key_bytes or len(key_bytes) != 16:
            raise RuntimeError(f"AES key 长度异常：{len(key_bytes or b'')} 字节")
        aes_key = key_bytes
        ivm = re.search(r"IV=0x([0-9a-fA-F]{32})", playlist)
        aes_iv = bytes.fromhex(ivm.group(1)) if ivm else None
        log("    AES-128 分片，key 已取到")
    segs = [urljoin(base, ln.strip()) for ln in playlist.splitlines()
            if ln.strip() and not ln.startswith("#")]
    if max_segments:
        segs = segs[:max_segments]
    if not segs:
        raise RuntimeError("playlist 里没有分片")
    log(f"    分片 {len(segs)} 个，并发 {workers}")

    out_path = str(out_path)
    cache = Path(out_path + ".segments")
    cache.mkdir(parents=True, exist_ok=True)

    def fetch(idx_seg):
        idx, url = idx_seg
        fp = cache / f"{idx:06d}.ts"
        tmp = cache / f"{idx:06d}.ts.tmp"
        if not tmp.exists() and fp.exists() and fp.stat().st_size > REUSE_SEGMENT_BYTES:
            return fp
        data = _http_get(scraper, url, referer=referer, binary=True, retries=retries)
        if not data or len(data) < MIN_SEGMENT_BYTES:
            # 空体/错误页当分片写进去就是静默坏片，宁可重试
            raise RuntimeError(f"分片 {idx} 只有 {len(data or b'')} 字节，当坏响应重下")
        # 先写 .tmp 再原子改名：进程被 kill 只会留下 .tmp，不会留下「截断但看着像完成」的分片
        if aes_key is not None:
            data = _aes128_cbc_decrypt(data, aes_key, aes_iv, idx)
            if data is None:
                raise RuntimeError("AES 解密不可用：pip install 'javpipe[aes]'")
        tmp.write_bytes(data)
        os.replace(tmp, fp)
        return fp

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch, (i, u)): i for i, u in enumerate(segs)}
        for fu in as_completed(futs):
            fu.result()
            done += 1
            if done % 200 == 0 or done == len(segs):
                log(f"    分片 {done}/{len(segs)}")

    list_file = cache / "concat.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for i in range(len(segs)):
            f.write(f"file '{(cache / f'{i:06d}.ts').resolve()}'\n")

    tmp_out = out_path + ".part.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
           "-i", str(list_file), "-c", "copy", "-bsf:a", "aac_adtstoasc",
           "-movflags", "+faststart", tmp_out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        # 有站点的音轨不是 AAC，去掉 filter 再试一次
        cmd2 = [c for c in cmd if c not in ("-bsf:a", "aac_adtstoasc")]
        r = subprocess.run(cmd2, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"ffmpeg 合成失败: {r.stderr[:300]}")
    shutil.move(tmp_out, out_path)
    shutil.rmtree(cache, ignore_errors=True)
    return out_path


# ── AES-128 解密（HLS 分片）────────────────────────────────────────────
def _aes128_cbc_decrypt(data: bytes, key: bytes, iv: bytes | None, seq: int) -> bytes | None:
    """HLS AES-128-CBC 解密；没装 cryptography 就返回 None（上层报可读错误）。"""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        return None
    if len(data) % 16:
        return None
    real_iv = iv if iv else seq.to_bytes(16, "big")
    dec = Cipher(algorithms.AES(key), modes.CBC(real_iv)).decryptor()
    out = dec.update(data) + dec.finalize()
    pad = out[-1] if out else 0
    if 0 < pad <= 16 and out.endswith(bytes([pad]) * pad):
        out = out[:-pad]
    return out


# ── mp4 直链下载（Range 续传）──────────────────────────────────────────
def mp4_download(scraper, url: str, out_path: str, *, referer: str = "",
                 chunk: int = 1 << 20, log=print, timeout: int = 3600) -> str:
    """直链 mp4 断点续传下载：先写 `.part`，完成后原子改名。"""
    import time as _t
    out_path = str(out_path)
    part = out_path + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    headers = {"Referer": referer or url}
    if have:
        headers["Range"] = f"bytes={have}-"
    r = scraper.get(url, retries=2, headers=headers, stream=True)
    code = getattr(r, "status_code", 0)
    if code == 416:                      # 已经下完了
        shutil.move(part, out_path)
        return out_path
    if code not in (200, 206):
        raise RuntimeError(f"直链返回 {code}")
    if code == 200:
        have = 0                         # 服务端不支持续传，从头写
    total = have + int(getattr(r, "headers", {}).get("Content-Length") or 0)
    t0 = _t.time()
    with open(part, "ab" if have else "wb") as f:
        for buf in r.iter_content(chunk):
            if buf:
                f.write(buf)
                have += len(buf)
                if total and have % (50 << 20) < chunk:
                    speed = have / max(1, _t.time() - t0) / 1024 / 1024
                    log(f"    {have/1024/1024:.0f}/{total/1024/1024:.0f} MB  {speed:.1f} MB/s")
    shutil.move(part, out_path)
    return out_path


def find_videos(folder: str) -> list[tuple[str, int]]:
    """目录里的视频文件，返回 [(路径, 字节数)]。

    跳过：隐藏目录/文件、HLS 分片缓存 `*.segments/`（那是下载中间态，不是正片）、
    qB 的 `.!qB` 未完成件、ffmpeg 正在合成的 `*.part.mp4`。
    """
    out = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.endswith(".segments")]
        for f in files:
            lf = f.lower()
            if not lf.endswith(VIDEO_EXT) or lf.startswith("."):
                continue
            if lf.endswith(".!qb") or ".part" in lf:
                continue
            fp = os.path.join(root, f)
            try:
                out.append((fp, os.path.getsize(fp)))
            except OSError:
                pass
    return out


def ffprobe_info(path: str) -> dict:
    """读时长/分辨率，用于验收和命名。"""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
           "-show_entries", "stream=width,height,codec_name",
           "-show_entries", "format=duration", "-of", "json", path]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        d = __import__("json").loads(r.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        return {"width": st.get("width"), "height": st.get("height"),
                "codec": st.get("codec_name"),
                "duration": float((d.get("format") or {}).get("duration") or 0)}
    except Exception as e:
        return {"error": str(e)}
