# javmeta

> 一条命令把**番号**变成**媒体库里能播的成品**：探源 → 下载 → 刮削 → 入库。
> 中文 | [English](#english)
>
> 仓库叫 `javmeta`，**包名和命令仍是 `javpipe`**（`pip install -e .` 之后跑
> `javpipe run SSIS-885`）。改的只是仓库名，代码和用法一行没变。

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20NAS-lightgrey)]()

为 **NAS 无人值守**场景写的媒体流水线。你在手机或网页上挑好片，丢一个番号（或一个链接）进来，
剩下的交给 cron：能找到 4K 磁力就用磁力，磁力不动就自动切流媒体；JavBus 没收录就换
MissAV / Jable 补元数据；最后按 `无码 / 有码-有字幕 / 有码-4K / 有码-无字幕` 归档成
Jellyfin 直接认得的结构。

```
番号/链接 ──▶ 探源 ────────▶ 下载 ────────────▶ 刮削 ──────────▶ 入库
             ├ bitmagnet     ├ qBittorrent       ├ JavBus          ├ 分类规则
             ├ MissAV        └ HLS 分片并发      ├ MissAV 兜底      ├ 命名规范
             └ Jable                              └ Jable 兜底      └ NFO+封面
                                                 (失败→隔离区→自动救援)
```

## 为什么会有这个项目

现成的工具大多只解决其中一段：下载器不管刮削，刮削器不管下载，刮削失败的片子直接躺在
硬盘里没人管。真正跑起来最难的是**边界情况**：

- 磁力 tracker 报 5 个种，实际只连上 1 个，8GB 下到 14 小时（需要自动判定停滞并换源）
- JavBus 对一部分番号返回「您進入的網址有誤」，而 MissAV 上有完整数据
- 刮削失败的片子会被下一次任务当成"没下过"，**白下 10GB**
- 种子里的 2MB 广告 mp4 会让脚本把整包当成品处理
- 多段种子（A/B/C/D 四个文件）被"只留最大文件"的逻辑删掉 3 段，**丢 27GB**

这些坑这个项目全部踩过，也全部写进了代码。

## 特性

| 能力 | 说明 |
|:--|:--|
| **双下载通道** | qBittorrent 磁力（含停滞自动放弃、过半残片留种续传）+ HLS 分片并发下载（分片原子落盘、可续传、ffmpeg 合成） |
| **多源兜底** | 磁力 → MissAV → Jable，逐级降级，不会因为一个站点挂了就断链 |
| **刮削兜底** | JavBus 优先；缺页时用 MissAV/Jable 的 `og:title`、发行日期、女优、分类生成 NFO |
| **四级去重** | 台账 → 媒体库 → 失败区 → 下载区，任何一处有完整片子就不重下 |
| **失败救援** | 刮削不过的片子进隔离区（不删！），`javpipe rescue` 补元数据，3 次不过自动闭嘴（`--force` 再试） |
| **分段种子保护** | 多个 >1GB 视频视为同一部片的分段，全保留并命名 `-partN` |
| **广告清理** | <50MB 的"视频"自动删；其它多余视频**一个都不删**，挪进 `.extras/` 等人看 |
| **Jellyfin 原生** | 目录名 = 番号，`<CODE>.nfo` + `poster` + 剧照 `fanart`（剧照取不到才复用封面） |
| **网页自助下单** | 一个端口起个网页：候选池铺成封面墙，勾想要的、点提交，后台自动开下——像自助购物，不用记番号 | 
| **五类周更榜单** | 日本 / 欧美 / 国产 / 动漫 / 短剧 五个类目，各挑 N 部凑成一页周榜：跨周不重复、库里已有的不推、动漫按剧集合并成合集 |
| **原图剧照** | 不从站点抓 320×180 缩略图，而是从成片流里 ffmpeg 抽帧（1080p 片源就是原生 1920×1080），一部 1 张封面 + 6 张剧照，挑片看得清 |
| **零机器绑定** | 路径、代理、密码全走配置/环境变量，代码里没有任何写死的本机路径 |

## 安装

```bash
git clone https://github.com/yadonl/javmeta.git
cd javmeta
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
```

外部依赖只有三个，都是现成的：

```bash
# Debian/Ubuntu
sudo apt install ffmpeg
# 群晖/威联通/飞牛/NAS：装好容器或套件里的 ffmpeg 即可，只要在 PATH 里
# qBittorrent：随便一个能开 WebUI 的实例（NoX 版就够）
```

`javpipe doctor` 会把依赖、路径、qB 连接、站点可达性一次检查完：

```
== 依赖 ==
  ✓ curl_cffi
  ✓ bs4
  ✓ ffmpeg
  ✓ ffprobe
== 路径 ==
  ✓ download_root = /volume1/downloads/jav
  ✓ library_root = /volume1/media/jav
== qBittorrent ==
  ✓ qBittorrent 4.6.2  save_path=/volume1/downloads/jav
== 站点 ==
  ✓ 搜索可达（命中 2 条）
```

## 配置

```bash
cp config.example.yaml config.yaml
```

最少要改三个路径和一个 qB 密码：

```yaml
download_root: /volume1/downloads/jav
failed_root:   /volume1/downloads/jav-failed
library_root:  /volume1/media/jav
proxy: "http://127.0.0.1:7890"     # 境外站点基本都需要
qbittorrent:
  url: http://127.0.0.1:8080
  password: ""                      # 别写进 git，用下面这个环境变量
```

密码走环境变量更安全：

```bash
export JAVPIPE_QB_PASSWORD='...'
```

## 用法

```bash
# 1. 只看探源结果，什么都不下
javpipe fetch SSIS-885 --dry-run

# 2. 下载（磁力优先，停滞自动切流媒体）
javpipe fetch SSIS-885

# 3. 一次搞定：下载 + 刮削 + 入库
javpipe run SSIS-885 MIRD-277

# 4. 直接丢网页链接，自动抠番号
javpipe add https://jable.tv/videos/ssis-885/

# 5. 扫下载目录（适合手动丢进去的片子）
javpipe scrape

# 6. 救失败区
javpipe rescue

# 7. 看库存
javpipe status
```

跑起来长这样：

```
=== EBWH-367 ===
  磁力命中 5 种子 / 8.00GB
  磁力 stalled（162KB/s），转流媒体
  站点命中 1 条（jable）
    分片 2594 个，并发 8
    分片 400/2594
    ...
  完成 8.01GB，耗时 143s

===== 汇总 1/1 成功 =====
```

## 网页自助下单（推荐 → 勾选 → 提交 → 自动下载）

命令行适合"我知道我要哪部"，但大多数时候人是想**翻一翻、挑一挑**。
这一套就三步，起一个端口，剩下的交给后台：

```bash
# 1) 建候选池：抓几个榜单/列表页（抓不到就手填清单，一行一个番号）
javpipe rank --from https://your-site.example/new-release/ --limit 60
javpipe rank --from-file my_codes.txt          # 不联网，纯手填

# 2) 起网页（默认只监听 127.0.0.1:8892；要给局域网用先设 web.token，见下）
javpipe serve --port 8892

# 3) 起消费者：勾完提交，worker 自动下载 + 刮削 + 入库
javpipe worker                                   # 常驻
# 或者交给 crontab，队列空了自己退出、不占资源：
# */5 * * * * cd /path/to/javmeta && .venv/bin/javpipe worker --once
```

打开 `http://<NAS_IP>:8892` 就是一堵封面墙：每张卡片带番号、标题、以及
**已入库 / 排队中 / 下载中 / 失败** 的角标，已入库的点了会提示"已经在库里了"、不会重复下单。
勾几部 → 底部「提交 N 部」→ 队列收单 → worker 依次下载。

体感是"量贩"：**看得到、点得到、不用记番号、不用等一个命令跑完**。

页面只做三件事——**看、勾、提交**，和下载彻底解耦：

```
浏览器 ──POST /api/queue──▶  queue.jsonl  ◀──取活──  worker ──▶  下载/刮削/入库
   ▲                                                              │
   └────────── GET /api/list · /api/state ◀── 状态回写 ────────────┘
```

- 网页挂了不影响下载；worker 停了网页照样能收单。
- 队列就是一行一条 JSON 的文本文件（`~/.javpipe/queue.jsonl`），`flock` 加锁，多进程安全；
  想看、想手改、想塞自定义脚本都行。
- 接口就三个，自己写页面也行：

| 接口 | 作用 |
|:--|:--|
| `GET /api/list` | 候选池 + 每部是否已入库/在队列里 |
| `GET /api/state` | 队列计数 + 每部状态 |
| `POST /api/queue` | `{"items":[{"code":"SONE-682"}]}` → `{"accepted":1}` |

**关于榜单源**：MissAV / Jable 这类站点大多套着 Cloudflare，服务器直连会被 403。
这不是本项目的 bug，抓不到就用两条退路：`--cookie "cf_clearance=..."` 带上浏览器里的 Cookie，
或者干脆 `--from-file` 手填（配合任何你喜欢的工具导出清单）。**抓不到就报错退出，绝不编数据。**

要让局域网里的手机也能下单，就把监听地址打开并**一定配个 token**——
`web.host` 不是本机地址又没设 `web.token` 时，`javpipe serve` 会直接拒绝启动（谁能扫到这个
端口谁就能往你 NAS 下单）：

```yaml
web:
  host: 0.0.0.0        # 只给自己机器用就别改，默认 127.0.0.1
  port: 8892
  token: "换成你自己的随机串"
```

设了 token 之后打开 `http://<NAS_IP>:8892/?token=你的token` —— 页面会把 token 自动带在提交请求里。

## 周更榜单：五类一页（挑片 → 勾选 → 入队）

跟「网页自助下单」是两条路：那条要你手上有番号，这条是**逛**——五个类目各 50 部，
每周换一批，不用记番号，看着封面和剧照点。

```bash
# 1) 抓五类榜单 → 每类选 50 部 → 抽原图剧照 → 出单页（慢，抽帧要几分钟）
javpipe picks --per-cat 50 --shots

# 只重建页面 / 只补剧照
javpipe page
javpipe shots --cats 动漫 --frames 6

# 2) 起服务（页面 + 队列接口共用这个端口）
javpipe serve --site ~/state/javpipe/site

# 3) 消费队列（勾选的东西带链接进来，走链接下载，不走番号搜索）
javpipe worker --once
```

页面上只有**一个页面**：顶部分类 chip 切，点卡片出详情弹层，顺序是
**封面 → 标题和内容 → 选集（剧集才有）→ 剧照（整幅往下排，点开原图）→ 选上 / 返回**。
勾完点「入队下载」，`POST /api/queue` 收到的是带 `url` 的条目，worker 直接定位流下载。

去重三把锁：历史已推（`state/seen.json`）、库里已有（扫库目录名）、本周快照
（`--force` 重选时忽略本周记录，不然会自己挡自己）。

### 五类的片源（2026-12 实测）

| 类别 | 片源 | 备注 |
|---|---|---|
| 日本 | Jable（热门/今日热门/最新/中文字幕 4 个列表）、**JavBus** `/page/N`、**18jav** 最新 | JavBus 卡片自带番号，下载走「按番号搜」，不用本站链接；封面 `/pics/thumb/` 不带 `Referer: https://www.javbus.com/` 会 403 |
| 欧美 | PornTrex 最新、**XVideos `/best`（月最佳）**、**HQPorner `/top`（历史最高）** | 见下面两个坑 |
| 国产 | 糖心、91porna | |
| 动漫 | Sukebei / Hentaicity / HentaiHaven | 按剧集合并成合集 |
| 短剧 | 本地短剧库 + 皇上国采集 | |

**热门优先，但不是「谁的位次高谁全占」**：每个源内部按榜单位次归一成 0–100 的 `heat`，
再加**每源保底 3 部**，其余按热度降序补满。`latest-updates` 这种时间序列表要压权重
（`picks.SRC_WEIGHT`，目前 porntrex 0.6、javbus 0.8）——它候选几百条，不压权重时
位次归一后的热度铺满整个区间，会把真正的榜单源整个挤掉（实测 40 / 6 / 4 部）。

**两个真实踩到的坑**：

- XVideos 的 master playlist 档位顺序是 `480p → 1080p → 360p`，取「最后一条」会拿到 360p；
  必须按 `RESOLUTION` 挑最高档（`pick_hls_variant`）。
- HQPorner 详情页**不带 `Referer: https://hqporner.com/top` 直接 404**；正片在
  `mydaddy.cc` 的 iframe 里，`/pubs/<hash>/<360|720|1080>.mp4` 取最高档。剧照不用抓，
  封面 `<hash>_main.jpg` 旁边就是 `<hash>_1..8.jpg`。

## 它是怎么工作的

### 1. 探源（`sources.py`）

三种来源并行地问，问到了按优先级用：

- **bitmagnet**（可选）：公开磁力索引的 GraphQL 网关，按 2160p → 1080p → 任意 的顺序查，
  取 `seeders ≥ 2` 里体积最大的一条（体积≈画质）
- **MissAV**：搜索页 → 番号精确命中的卡片 → 详情页。m3u8 藏在 Dean Edwards JS packer 里，
  项目自带解包器；镜像 `missav.ai / .ws / .live` 自动试
- **Jable**：搜索页 → 详情页 → 页面里第一个 m3u8

### 2. 下载（`downloaders.py`）

- **磁力**：投种 → 轮询 → 连续 `stall_window` 秒低于 `min_kbps` 就判定停滞。
  停滞时下了一半以上的残片**留着**（重新投同一种能从断点续），没起步的才清掉，然后转流媒体。
  完成判定按 qB 的状态名 + 实际 progress 双重核对（qB 5.x 把 `pausedUP` 改名叫 `stoppedUP`，
  只认老名字会把下完的种子当停滞删掉）
- **流媒体**：master playlist 里挑码率最高的一路 → 分片并发下载（默认 8 并发）
  → 每个分片先写 `.tmp` 再原子改名（被 kill 只会留下 `.tmp`，不会留下"看着完成其实截断"的坏片；
  重跑跳过已完成分片）→ `ffmpeg -f concat -c copy` 合成 mp4 → `+faststart` 让 Jellyfin 能秒开拖动

### 3. 刮削（`scrapers.py`）

- **JavBus** 优先：标题、发行日期、时长、片商、女优、分类、封面、剧照
- **MissAV / Jable 兜底**：JavBus 报「您進入的網址有誤」或 404 时，从 `og:title`、
  `release_date`、`/actresses/`、`/genres/` 拼出等价元数据
- 输出标准 `<CODE>.nfo` + `poster` + `fanart`；fanart 用 JavBus 的剧照（真截图），
  剧照拿不到才复用封面，Jellyfin / Emby / Kodi 都能读

### 4. 榜单与剧照（`catalogs.py` / `streams.py` / `frames.py` / `picks.py`）

| 模块 | 干什么 |
|---|---|
| `catalogs.py` | 五类列表页 → 候选条目（纯解析函数，输入 HTML 输出 dict，离线可测） |
| `streams.py` | 条目 → 流：mp4 直链还是 m3u8、用哪个 Referer、AES key 怎么解析 |
| `frames.py` | 从成片流抽原生分辨率帧（ffprobe 探时长 → ffmpeg 逐点抽帧），高清封面 + N 张剧照 |
| `picks.py` | 选题：去重、每类取 N、写快照、备剧照 |
| `site.py` | 快照 → 单页 HTML（分类 chip / 详情弹层 / 剧照纵排 / 入队） |

**xvideos / hqporner 两个新源的解析器和坑**都写在上面「五类的片源」一节里；
`streams.plan()` 认 `src`，网页回传的字段叫 `site`，两者都吃。

**每个详情解析器都按「本片编号」锁流**，不取页面里第一个 m3u8 / 第一张截图：
Jable 和 PornTrex 的详情页底部全是推荐位，取第一个就会「封面是本片、剧照是隔壁的」。
`jable_own_streams()` 先抠 `og:image` 里的编号，再只认路径里带那个编号的流，找不到就报错。

**动漫按剧集合并**：站点是「第 1 集 / 第 2 集」独立页面，`group_series()` 按标题切出
系列名 + 集号，并成一部合集（卡片写「共 N 集」），详情里点集数选。

### 5. 入库（`library.py`）

分类按配置里的规则自上而下匹配（番号、文件名、标题、分类词），命中即停：

```
library_root/
├── 无码/            ← -U / UNCENSORED / 无码
├── 有码/
│   ├── 有字幕/      ← -C / CHINESE-SUBTITLE / 中文字幕
│   ├── 4K/          ← ffprobe 实测高度 ≥2160（不看标题里的 "4K" 字样）
│   └── 无字幕/      ← 兜底
```

入库时做四件事：清广告 → 视频统一命名 → 写 NFO + 封面 → 移动目录（同一磁盘是原子 rename）。

> 4K 判定走 `ffprobe` 实测分辨率，不是文本匹配。站点标题经常写 "4K" 而实际只有 720p，
> 按文字分类会把一堆低码率片塞进 4K 目录。

## 去重：为什么它不会白下

`already_have()` 按顺序查四处，任何一处命中就跳过：

| 顺序 | 查什么 | 为什么 |
|:--|:--|:--|
| 1 | `.javpipe-processed.json` 台账 | 已经入库过的直接跳过 |
| 2 | 媒体库目录名 | 库里已经有这个番号 |
| 3 | **失败区**的完整片子 | 刮削没过 ≠ 没下过（**这条最容易被漏掉，漏了就是白下 10GB**） |
| 4 | 下载区的完整片子 | 下好了还没刮 |

## 定时跑

```bash
# crontab -e
# 每 15 分钟扫一次下载目录（刮削 + 入库）
*/15 * * * * cd /path/to/javpipe && .venv/bin/javpipe scrape >> /var/log/javpipe.log 2>&1
# 每小时救一次失败区，错开 5 分钟
5 * * * *      cd /path/to/javpipe && .venv/bin/javpipe rescue >> /var/log/javpipe.log 2>&1
```

`examples/cron.txt` 里是可直接复制的版本。

## 接 Jellyfin / Emby

把 `library_root` 加成一个媒体库，类型选**电影（Movies）**，勾上：

- ✅ 优先使用内嵌信息 / 本地 NFO
- ✅ 实时监控（新入库的片子会自动刷出来）

NFO 里的 `<set>` 按番号分组，同一番号的多段片会聚成一部。

## 常见问题

**Q：报 Cloudflare 403 / 页面解析失败？**
A：`curl_cffi` 必须装（它才有浏览器指纹）。装完还是 403 就是 IP 信誉问题，加代理：
`proxy: "http://127.0.0.1:7890"`。

**Q：磁力一直不开始下载？**
A：看 `min_kbps`。tracker 报的 seeders 和真实连得上的 peer 是两回事，`180s / 200KB/s`
是实测比较稳的判定线。想更激进就调小 `stall_window`。

**Q：为什么我下的 4K 变成 1080p？**
A：不走磁力、只走流媒体时，MissAV 多数只提供 720p/1080p。要 4K 就得配 bitmagnet
（或者手动把磁力丢进 qB，`javpipe scrape` 会接手）。

**Q：入库后 Jellyfin 里没有封面？**
A：封面下载失败（图床抽风）不影响入库。跑 `javpipe rescue` 重试，或手动放一张
`<CODE>-poster.jpg` 进去。

**Q：刮削失败的片子会丢吗？**
A：不会。进 `<failed_root>/<番号>/`，片子完整，只是元数据没拿到；失败区里已有同名目录时，
旧的那份挪进 `<failed_root>/.archive/`，**不覆盖也不删**。`javpipe rescue` 每轮重试，
同一部试满 3 次（`scraper.rescue_max_tries`）还没元数据就跳过，不再骚扰站点；
想再试一轮跑 `javpipe rescue --force`（清计数）。

**Q：明明入库了，为什么磁盘上还多留一份、库里甚至出现 `CODE_1.mp4`？**
A：两个都要防的坑，根源都是「凭返回值下结论」：

1. **拷贝返回非 0 ≠ 没拷贝成功。** 走网络/中转的搬运常常是「字节全写完了，收尾那步才报错」，
   于是脚本记成失败、源文件不敢删，而库里其实已经有一份完整的 —— 一份片占两份空间。
   正确做法：**搬完按字节核对目标文件**，大小一致就按成功处理，同时把暂存件清掉。
2. **很多文件工具不覆盖同名文件，而是悄悄改名成 `CODE_1.mp4`。** 重跑同一个番号时，
   库里就会出现两份，刮削后一起进媒体库。搬之前先删旧件，或搬完按「同番号 + 同字节」
   收敛成一份。

**Q：网速明明够，搬运却随机失败，日志里是 `failed to call HTTP proxy` / 本机地址超时？**
A：下载代理（`http_proxy`）是**全进程环境变量**，你调用的本机 CLI（挂载工具、NAS 管理接口、
容器内的 qB API）都会继承它。让 NAS/本机流量绕一圈代理，大文件传输就会在尾部被切断。
两个动作：给局域网点直连 —— `no_proxy=127.0.0.1,localhost,<NAS_IP>,192.168.0.0/16`；
以及**调本机 CLI 前把代理变量整个剥掉**，只在真正出网的请求上带代理。

## 已知边界（别指望它万无一失）

- **qBittorrent**：4.x / 5.x 都认（5.x 改了状态名）。只在本机 qB 5.3 上实测过，别的版本请先 `javpipe doctor`。
- **HLS 只做分片级校验**：分片原子落盘 + 空响应拒绝 + 大小阈值，但**不校验整片时长**
  （ffmpeg 合成成功即算完成）。服务端返回"看似正常其实缺内容"的分片，本项目查不出来。
- **下载器本身没测**（`downloaders.py` / `scrapers.py` 靠真站点跑）。测试是零外网纯函数 +
  本地 HTTP server，覆盖的是解析、归档、去重、队列、落库对账这些逻辑。
- **一个 worker 顺序下**，为的是不抢带宽。多个 worker 同时起也会互斥取活（`flock`），
  但会同时下载多部。
- **站点都是外部依赖**：Cloudflare 403、图床抽风、镜像换域名，这些项目兜不住，只能降级或跳过。
- **Windows 未测**（`flock` 是 POSIX 的）。

### 榜单这一层

| 现象 | 原因 / 现在的做法 |
|---|---|
| 短剧这类要自己给清单 | 短剧站列表要登录、播放地址还是 JS 接口给的，公开代码里不硬逆它：`config.yaml` 写 `drama_list: /path/list.json`（`[{"id","title","cover"}]`），这类只有封面、没有抽帧 |
| 动漫剧集只有 720p 抽帧 | 该站 m3u8 分片带防盗链（470），只能走 `720p.mp4` 直链抽帧；封面仍是 1920×1080 |
| 欧美一部只有 1 张图 | 站点画廊要登录，`videos_screenshots` 直拼也 403；只有 `og:image` |
| 糖心下不了 | HLS 是 AES-128 加密：`pip install 'javpipe[aes]'`（装 `cryptography`）才能解 |
| 国产站官方域名常挂 | 只能用镜像域名，写死在 `catalogs.TANGXIN`，换镜像改一行 |
| 列表页改版就抓不到 | 解析是正则/切片，站点改 DOM 要跟着改 `parse_*`；单测里有 fixture，改了先跑测试 |

## 免责声明

本项目只提供**技术实现**，不含任何内容、索引或资源。使用者需自行确保其行为符合所在地
法律法规，并仅将本工具用于有合法访问权限的私有内容整理。作者不对使用者的行为承担任何责任。

## English

**javpipe** is a self-hosted media pipeline for NAS: give it a code (or a page URL) and it
finds a source, downloads it, scrapes metadata, and files it into a Jellyfin-ready library.

- Two download paths: qBittorrent magnets (with stall detection and automatic fallback) and
  concurrent HLS segment downloads.
- Multi-source fallback: magnets → MissAV → Jable; JavBus first for metadata, MissAV/Jable
  as fallback so missing pages never break the chain.
- Four-level dedup (ledger → library → failed area → download area) so nothing is ever
  downloaded twice.
- Failure rescue: un-scrapable items go to an isolated `failed/` dir (never deleted) and are
  retried by `javpipe rescue`.
- Multipart-torrent protection: several >1GB files are treated as parts of one title, not as
  junk to delete.
- Copy verification: every move/copy is confirmed by **byte size at the destination** — a
  non-zero exit code does not mean the file failed to land, and many tools rename on collision
  (`CODE_1.mp4`) instead of overwriting, which silently doubles your storage.
- Proxy hygiene: the download proxy is stripped from every local/NAS CLI call
  (`no_proxy=…,<NAS_IP>,192.168.0.0/16`); routing local traffic through the proxy cuts large
  transfers off at the tail.
- **Self-service web shelf**: `javpipe rank` builds a candidate wall, `javpipe serve` puts it on a
  port, you tick what you want and hit submit, `javpipe worker` downloads it in the background.
  The page only reads/lists/submits; the queue is a plain JSONL file, so the UI and the downloader
  can fail independently.
- Everything machine-specific (paths, proxy, passwords) lives in `config.yaml` / env vars.

```bash
pip install -e . && javpipe doctor
javpipe run SSIS-885
```

MIT License.

## License

MIT © yadonl
