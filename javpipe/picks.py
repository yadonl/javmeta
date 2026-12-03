"""周更选题：五类各挑 N 部，跨周不重复，库里已有不推。

一条链：`catalogs.collect()` 抓列表 → 去重（历史已推 / 库内已有）→ 每类取 N 条
→ 写当周快照 `state/weekly_<ISO周>.json` → （可选）抽剧照 → 渲染单页。

为什么单独一层而不用 cron 里写一堆 python：选题规则会变（每类几部、排除什么），
规则放这里、调度放系统定时器，改规则不用碰 crontab。

去重三把锁（少一把就会把老片再推一遍）：
1. `seen`：历史推过的 key；
2. 库内索引：按番号 / 标题归一化后比对；
3. 本周快照：`--force` 重选时忽略本周记录，避免「自己挡自己」。
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path

from . import catalogs, frames


# ── 路径 ──────────────────────────────────────────────────────────────
def state_dir(cfg: dict) -> Path:
    p = Path((cfg.get("state_dir") or "state")).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def seen_path(cfg: dict) -> Path:
    return state_dir(cfg) / "seen.json"


def iso_week(d: _dt.date | None = None) -> str:
    y, w, _ = (d or _dt.date.today()).isocalendar()
    return "%d-W%02d" % (y, w)


def snapshot_path(cfg: dict, week: str | None = None) -> Path:
    return state_dir(cfg) / ("weekly_%s.json" % (week or iso_week()))


# ── 去重 ──────────────────────────────────────────────────────────────
def norm_title(s: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (s or "").lower())


def library_index(cfg: dict) -> dict[str, set[str]]:
    """库里的番号 / 标题（扫目录名，不读文件内容）。"""
    root = Path((cfg.get("library_root") or "~/media/jav")).expanduser()
    codes, titles = set(), set()
    if not root.is_dir():
        return {"codes": codes, "titles": titles}
    for p in root.rglob("*"):
        if not p.is_dir():
            continue
        name = p.name
        titles.add(norm_title(name))
        m = re.match(r"([A-Za-z]{2,10}[-_]?\d{2,6})", name)
        if m:
            codes.add(m.group(1).upper().replace("_", "-"))
    return {"codes": codes, "titles": titles}


def load_seen(cfg: dict) -> dict:
    p = seen_path(cfg)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            pass
    return {}


def save_seen(cfg: dict, seen: dict) -> None:
    p = seen_path(cfg)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(seen, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _is_lib(x: dict, lib: dict[str, set[str]]) -> bool:
    if (x.get("code") or x.get("key") or "").upper() in lib["codes"]:
        return True
    for t in (x.get("title"), x.get("title_cn"), x.get("code")):
        n = norm_title(t)
        if n and n in lib["titles"]:
            return True
    return False


# 热度权重：只有「榜单源」的位次才等于热度。
# porntrex 是 latest-updates（时间序、候选几百条），不压权重时位次归一后的热度会铺满
# 整个区间，把真正的榜单源整个挤掉（2026-12-03 实测：40 / 6 / 4 部）。
SRC_WEIGHT = {"porntrex": 0.6, "javbus": 0.8}
# 每个源保底进几部：热门优先也不能让某一家被饿死。
FLOOR_PER_SRC = 3


def _heat(rows: list[dict]) -> None:
    """源内位次 → 0-100 热度（× 源权重），就地写入 x["heat"]。"""
    cnt: dict[str, int] = {}
    for x in rows:
        cnt[x["src"]] = cnt.get(x["src"], 0) + 1
    idx: dict[str, int] = {}
    for x in rows:
        s = x["src"]
        i = idx.get(s, 0)
        idx[s] = i + 1
        n = cnt[s]
        x["heat"] = round(100.0 * SRC_WEIGHT.get(s, 1.0) * (1.0 - i / max(n - 1, 1)), 1)


def pick(rows: list[dict], n: int, *, seen: dict, lib: dict, week: str,
         force: bool = False) -> list[dict]:
    """挑 n 条：先过滤（空封面 / 库内已有 / 历史已推），再按热度挑，每源保底 FLOOR_PER_SRC。"""
    ok = []
    for x in rows:
        if not x.get("cover") and not x.get("shots"):
            continue
        if _is_lib(x, lib):
            continue
        rec = seen.get(x["key"]) or {}
        if rec and (not force or rec.get("week") != week):
            continue
        ok.append(x)
    _heat(ok)

    chosen: list[dict] = []
    taken: dict[str, int] = {}
    for x in ok:                                   # 1) 每源保底
        if len(chosen) >= n:
            break
        s = x["src"]
        if taken.get(s, 0) < FLOOR_PER_SRC:
            taken[s] = taken.get(s, 0) + 1
            chosen.append(x)
    picked = {id(x) for x in chosen}
    for x in sorted((r for r in ok if id(r) not in picked),
                    key=lambda r: (-r.get("heat", 0), r["key"])):   # 2) 按热度补满
        if len(chosen) >= n:
            break
        chosen.append(x)

    out = []
    for x in chosen:
        y = dict(x)
        y["week"] = week
        out.append(y)
    return out


# ── 主流程 ────────────────────────────────────────────────────────────
def build(cfg: dict, scraper, *, per_cat: int = 50, out: str | Path | None = None,
          force: bool = False, log=print, dry_run: bool = False) -> dict:
    week = iso_week()
    pools = catalogs.collect(scraper, cfg)
    seen = load_seen(cfg)
    if force:                                        # 重选：本周的旧记录不算「已推」
        seen = {k: v for k, v in seen.items() if (v or {}).get("week") != week}
    lib = library_index(cfg)

    groups: dict[str, list[dict]] = {}
    for cat, rows in pools.items():
        groups[cat] = pick(rows, per_cat, seen=seen, lib=lib, week=week, force=force)
        log("%s 候选 %d → 选 %d" % (cat, len(rows), len(groups[cat])))

    snap = {"week": week, "generated": _dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
            "groups": groups}
    if dry_run:
        return snap

    sp = Path(out) if out else snapshot_path(cfg, week)
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    log("快照 → %s" % sp)

    now = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    for rows in groups.values():
        for x in rows:
            seen[x["key"]] = {"week": week, "ts": now, "title": x.get("title", "")}
    save_seen(cfg, seen)
    return snap


def load_snapshot(cfg: dict, path: str | Path | None = None) -> dict:
    p = Path(path) if path else snapshot_path(cfg)
    return json.loads(p.read_text(encoding="utf-8"))


# ── 剧照 ──────────────────────────────────────────────────────────────
def prepare_shots(cfg: dict, scraper, snapshot: dict, shots_dir: str | Path, *,
                  cats: tuple[str, ...] | None = None, n: int = 6, workers: int = 4,
                  force: bool = False, log=print) -> dict[str, int]:
    """给快照里的条目备原图剧照：高清封面 + 成片抽帧（走 `streams.plan` 定位流）。"""
    from . import streams            # 延迟导入：只用选片时才需要

    root = Path(shots_dir)
    root.mkdir(parents=True, exist_ok=True)
    items: list[dict] = []
    streams_map: dict[str, tuple[str, str]] = {}
    covers: dict[str, bytes] = {}

    for cat, rows in (snapshot.get("groups") or {}).items():
        if cats and cat not in cats:
            continue
        for x in rows:
            try:
                info = streams.plan(scraper, x)
            except Exception as e:
                log("  ! %s 定位流失败：%s" % (x["key"], str(e)[:60]))
                info = {}
            if info.get("url"):
                streams_map[x["key"]] = (info["url"], info.get("referer") or x.get("url", ""))
            cov = streams.abs_url(info.get("poster") or x.get("cover") or "")
            if cov:
                try:
                    r = scraper.get(cov, retries=2, headers={"Referer": x.get("url", "")})
                    if getattr(r, "status_code", 0) == 200:
                        covers[x["key"]] = r.content
                except Exception:
                    pass
            items.append(x)

    frames.prepare(items, str(root), streams=streams_map, covers=covers, n=n,
                   workers=workers, force=force, log=log)
    # 已备好的图写回快照（页面渲染读这里）
    if streams_map or covers:
        frames.merge_shots_into(str(snapshot_path(cfg, snapshot.get("week") or None)), items)
    return {x["key"]: len(x.get("shots") or []) for x in items}
