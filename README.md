# 夸克网盘 → NAS 备份管理面板

带 Web 管理页，做一件事：把夸克网盘 `u8bak` 目录里的用友数据库备份（14 个 .bak，约 16.5GB），按设定时间增量同步到 NAS 共享文件夹，结果推送到飞书 / 钉钉群机器人。

**交付形态**：
- `quark-backup-panel.spk`（**主交付，2.0 原生版，不用容器**）—— 套件中心手动安装即可。套件自带 OpenList、rclone 的 Linux x86_64 二进制和纯 Python 依赖，由 `start-stop-status` 直接拉起两个原生进程，**不需要 Docker / Container Manager / SSH / root**。适用 DSM 7.0+ 的 Intel/AMD 64 位机型（已按 Intel Xeon D-1521 确认）。步骤见 `spk/package/DEPLOY.txt`。
- `quark-backup-panel-nas.zip`（**备选**）—— Container Manager 项目包，给能用容器、或 ARM 机型的环境使用。

> 1.0 的 `.spk` 只是入口（服务跑在容器里，需要 Container Manager）；2.0 已整体换成原生套件，装过 1.0 可直接覆盖安装。ARM 机型需要另打对应架构的二进制。

**为什么不用 AI 的下载接口**：实测 AI 助手专用通道单文件上限 50MB，报错 `download file size limit[52428800]`，1~2GB 的 .bak 全部被拒，SVIP+ 会员也绕不过。本方案让 NAS 走「模拟官方客户端 → WebDAV → rclone」通道，没有这个限制。

---

## 一、部署：上传项目包到群晖（全图形界面，不用 SSH）

交付物是 **`quark-backup-panel-nas.zip`**：上传到 NAS、File Station 解压、Container Manager 里建项目，全程点鼠标，不用敲命令、不用开 SSH。

前置：**DSM 7.2+ 已装 Container Manager**（7.0/7.1 是旧 Docker 套件，没有「项目」功能，走文末 SSH 备选）；端口 8600 / 5244 内网可用；能访问互联网拉镜像，面板容器还要能访问 `open-api-drive.quark.cn`、`api.extscreen.com`（扫码登录走夸克 TV 官方接口，不需要浏览器）。NAS 若必须走代理出网，在 compose 的 panel 环境里加 `QUARK_LOGIN_PROXY=http://代理地址:端口`。

### 照着点（5 步）

1. **上传解压**：File Station 进 `/volume1/docker/`，上传 `quark-backup-panel-nas.zip` → 右键「解压到此处」→ 得到 `/volume1/docker/quark-backup-panel/`。该目录里要能**直接看到** `docker-compose.yml`，不能多套一层文件夹。
2. **确认两个空目录在**：包里已带 `openlist-data/` 和 `panel-data/`。群晖 Container Manager **不会自动创建 volumes 目录**，缺了会报 `Bind mount failed`；解压后若没有，在 File Station 里手动建这两个文件夹。
3. **改 `.env`（通常不用改）**：包内 `.env` 已填好随机密码和默认路径。只有下表三种情况要用 File Station 的文本编辑器改：

   | 变量 | 包内默认值 | 什么时候必须改 |
   |---|---|---|
   | `PROJECT_DIR` | `/volume1/docker/quark-backup-panel` | 解压到别处时，**改成实际绝对路径** |
   | `NAS_ROOT_PATH` | `/volume1` | 共享文件夹不在 `/volume1`，或只想开放某一个共享 |
   | `OPENLIST_ADMIN_PASS` | 打包时随机生成 | 想自己指定；首次部署后不要随便改 |

4. **建项目**：Container Manager → **项目 → 新增** → 项目名称 `quark-backup` → 路径选 `/volume1/docker/quark-backup-panel` → 来源选「**使用现有的 docker-compose.yml**」（会自动读取同目录 `.env`）→ Web Station 入口跳过 → 勾选「创建后立即启动」→ 完成。
5. 首次会**现场构建 panel 镜像**并拉 OpenList 镜像，在项目的「日志」页看进度，几分钟。两个容器都 Running 后打开 `http://<NAS的IP>:8600`，初始账号 `admin` / `admin123456`，首次登录强制改密。

> 我没有 DSM/SSH 授权，全程没有连过你的 NAS、也没有往 NAS 写过文件。部署动作都在你那边完成。

### 群晖特有的三个坑（compose 已按这些约束改好）

| 坑 | 不做会怎样 | 本项目处理 |
|---|---|---|
| volumes 写相对路径会静默失败 | 项目起不来 / 挂载不到 | 全部写成 `${PROJECT_DIR}/...` **绝对路径** |
| 不会自动创建挂载目录 | `Bind mount failed: ...` | 包内预建 `openlist-data/`、`panel-data/` |
| `.env` 必须和 compose 同目录 | 变量取默认值，密码不一致 | 包内同目录带 `.env`；compose 也给同值默认兜底 |

Container Manager 的项目功能支持 `build: .`（会按 Dockerfile 现场构建镜像，日志页可见），所以**不用预先导入任何镜像**。

> 当前 `openlistteam/openlist:latest` 实测为 v4.1.0 之后版本：数据目录 `/opt/openlist/data`（旧 `/opt/alist/data` 失效）、必须 `user: "0:0"` 否则不可写、`PUID/PGID` 已废弃、用 `OPENLIST_ADMIN_PASSWORD` 在**首次创建数据目录时**生成 admin。若 `openlist-data` 已存在，改 `.env` 里的密码不会自动生效，需保持与首次一致，或清空该目录重新构建（会丢挂载，需重新扫码）。

### 「能选 NAS 上哪些目录」由挂载范围决定（重要）

compose 把 `.env` 里的 `NAS_ROOT_PATH` **整体**挂载成容器内的 `/nas`：

```yaml
- ${NAS_ROOT_PATH:-/volume1}:/nas
```

| NAS_ROOT_PATH | 面板「浏览 NAS 目录」里能看到 |
|---|---|
| `/volume1`（默认，推荐） | NAS 上**所有共享文件夹**（`测试`、`homes`、`docker`…）及其子目录 |
| `/volume1/测试` | 只有「测试」这个共享里的目录 |
| `/volume1/测试/夸克网盘备份` | 只有这个文件夹内部 |

所以默认配置下，想备份到 `\\192.168.1.100\测试\夸克网盘备份`，就在面板里点「浏览 NAS 目录」→ 选 `测试` → 选 `夸克网盘备份`，回填 `测试/夸克网盘备份`。别选 `docker` 共享（那是项目自己所在的位置）。**改挂载范围必须改 `.env` 后在 Container Manager 里重新构建项目**，bind mount 是容器启动时定的。

界面会自动隐藏 `@docker`、`#recycle` 这类 DSM 系统目录，并标注只读目录。若 NAS 目录没挂进来，仪表盘「系统自检」会明确报「NAS 目录没挂进容器」，面板**不会**偷偷在容器内部建目录把备份写错地方。

### SSH 备选（DSM 6.x / 7.1，或想用命令行）

把整个目录拷到 NAS 后执行 `sh install_nas.sh`，脚本会自动生成 `.env`（含当前绝对路径的 `PROJECT_DIR`）、预建挂载目录、`docker compose up -d --build`。图形界面方式不需要跑这个脚本。

### 本机 Windows 预览（暂不部署到 NAS）

面板可以只在本机跑，但**扫码后的登录态校验依赖 OpenList**，所以要先起这一个容器：

```sh
docker run -d --name quark-openlist --restart unless-stopped --user 0:0 \
  -p 127.0.0.1:5244:5244 \
  -v quark-openlist-data:/opt/openlist/data \
  -e TZ=Asia/Shanghai -e UMASK=022 \
  -e OPENLIST_ADMIN_PASSWORD=quark-panel-local \
  openlistteam/openlist:latest
```

再双击 `start_local.bat`（里面已设好 `OPENLIST_URL=http://127.0.0.1:5244` 和同一个密码），访问 `http://127.0.0.1:8600`。

三个本机专属注意点：
- 系统若设了 `HTTP_PROXY`，`127.0.0.1:5244` 会被代理转发成 502 纯文本，面板会报「没有返回 JSON」。`openlist_client.py` 已用 `trust_env=False` 强制本地请求绕过代理。
- 本机没有 `rclone`（它装在 panel 容器里），所以本机预览能扫码、能浏览网盘目录、能改配置和看状态，但点「立即运行」会报 rclone 缺失；真正下载要在 NAS 容器里跑。
- 本机预览的 `BACKUP_ROOT` 是 `demo-backup`，**「浏览 NAS 目录」在这里列出的只是本机这个空目录，不是真实 NAS**。NAS 上的真实目录树只在部署到 NAS、由 compose 挂好 `/nas` 之后才会出现。别拿本机预览判断这个功能。

---

## 二、首次配置（全部在网页上点）

| 顺序 | 页面 | 操作 |
|---|---|---|
| 1 | 备份设置 → 1. 夸克账号 | 点「扫码登录夸克」→ 用**手机夸克 App** 扫弹出的二维码并确认 → 系统自己获取 refresh_token、写入挂载、校验。**不用开浏览器开发者工具，不用复制任何东西** |
| 2 | 备份设置 → 2. 备份源目录与目标 | 点「浏览网盘目录」选 `u8bak`；点「浏览 NAS 目录」会列出 NAS 上所有共享文件夹，逐级进入选中目标（例如 `测试` → `夸克网盘备份`，回填 `测试/夸克网盘备份`），也能在里面新建子文件夹。**不要留空落挂载根**；输入框前面的 `/nas/` 就是 NAS 共享父目录 |
| 3 | 备份设置 → 3. 同步模式 | 选「增量备份」，保持「运行后做完整性校验」勾选 |
| 4 | 备份设置 → 4. 执行时间 | 每天 05:00，保存后调度立即生效 |
| 5 | 通知设置 | 填飞书机器人 webhook（现在用这个）；钉钉也可以同时填；点「发一条测试消息」验证 |
| 6 | 仪表盘 | 看「系统自检」四项是否全绿 → 点「立即运行」 |

**扫码登录是怎么自动拿凭证的**（OpenList 官方 `QuarkTV` 驱动同款流程，二维码由夸克服务端直接下发）：

1. `GET https://open-api-drive.quark.cn/oauth/authorize?auth_type=code&client_id=...&scope=netdisk&qrcode=1` → 夸克返回 `qr_data`（**二维码 PNG 图片的 base64**）和 `query_token`；请求带 `x-pan-tm` / `x-pan-token` 签名（签名算法与常量取自 OpenList 源码 `drivers/quark_uc_tv/{meta,util}.go`）
2. 前端每 2 秒调 `/oauth/code?query_token=...` 轮询；`errno 11003 用户未确认授权` = 等待，`status=0` 且返回 `code` = 手机已确认
3. `POST https://api.extscreen.com/quarkdrive/token` 用 `code` 换 `refresh_token`；这个凭证由 OpenList 自动续期，**不用周期性重扫**
4. 自动把 `refresh_token` + 扫码时的 `device_id` 写入 OpenList 的 `QuarkTV` 存储、落库、校验，并记下「来源：扫码登录（QuarkTV）」

**为什么换掉原来的网页版扫码**：旧版把短链 `https://su.quark.cn/4_eMHBJ?token=...` 自己编码成二维码，实测该短链 302 后的落地页里既没有 token 字面量、也没有 client_id，手机扫到的是与登录会话无关的通用页，于是反复提示「登录请求过期，请重新扫描登录」。新版二维码由夸克生成，不存在参数拼错的问题。

面板按 300 秒做本地兜底换码，状态行显示剩余秒数；收到「过期 / 授权码无效」类返回立即自动换一张，连续自动换 8 次后停下，需要时手动点「换一张二维码」。页面「高级」里保留手动粘贴网页 Cookie 作为兜底（会自动切回 `Quark` 驱动）。

首次全量约 16.5GB，进度条会显示当前传输百分比和预计剩余时间。跑完在「运行历史」里能看新增/跳过/失败数，点「查看日志」看 rclone 原始输出和完整性校验结果。

---

## 三、日常操作

| 事情 | 怎么做 |
|---|---|
| 扫码时提示「登录请求过期，请重新扫描登录」 | 面板会自动换一张新码，看到「正在自动换一张」后重新扫即可；也可直接点「换一张二维码」。若反复出现，检查手机夸克 App 是否在前台、手机时间是否为自动同步（时间偏差会让夸克直接丢弃票据），以及手机是否登录了**同一个夸克账号** |
| 页面报「登录态异常 / OpenList 没有返回 JSON」 | 通常是 **OpenList 服务没起或管理密码不一致，不是扫码失败**。先 `docker ps` 看 `quark-openlist` 是否在跑、`curl -s --noproxy '*' http://127.0.0.1:5244/ping` 是否通；密码必须与 `.env`（NAS）/ `start_local.bat`（本机）里的 `OPENLIST_ADMIN_PASS` 一致。凭证已落库，服务起来后每天 04:45 自检或重新扫码都会自动重写挂载，状态恢复绿色 |
| 登录态过期 | 主通道用 refresh_token 自动续期，正常不用重扫。每天 04:45 仍会自检：失效时先用已保存凭证自动重写挂载，仍失败才推群消息；真需要重扫时在备份设置页再点一次「扫码登录夸克」，不用重启容器 |
| 改备份时间 / 改同步模式 | 备份设置页改完点「保存设置」，下次运行时间立刻更新到仪表盘 |
| 只看看缺哪些文件、不下载 | 仪表盘模式选「仅比对」→ 立即运行，日志里列出目标端缺失文件 |
| 补跑一次 | 仪表盘 →「立即运行」 |
| 查某次失败原因 | 运行历史 →「查看日志」 |
| 停掉正在跑的任务 | 仪表盘 →「停止任务」，已下载完的文件保留 |
| 暂停定时任务 | 备份设置 → 取消勾选「启用定时备份」→ 保存 |
| 看容器日志 | Container Manager → 项目 → `quark-backup` → 日志页（或 SSH 里 `docker compose logs -f panel`） |
| 重启 | Container Manager → 项目 → 停止 / 启动（或 `docker compose restart`） |
| 卸载（不删备份文件） | Container Manager → 项目 → 删除（不要勾选删除数据）；`panel-data`、`openlist-data` 和 NAS 共享里的文件都保留 |

**一次扫码，长期不用重扫**：面板内扫码走的就是 OpenList 的 `QuarkTV` 驱动，`refresh_token` 过期由驱动自动刷新。该驱动只支持「列目录」和「下载」，本方案正好只需要这两个。首次授权全部在面板里完成，不用去 OpenList 管理页（`5244`）操作。

---

## 四、功能清单

**你提的**：夸克账号登录（面板内扫码，refresh_token 由系统自动获取并写入挂载；手动粘贴 Cookie 只作兜底）、备份目录点选、下载目标路径、执行时间、增量/全量/比对/镜像四种模式、飞书+钉钉机器人通知。

**NAS 目标目录也能点选**：compose 把 NAS 共享文件夹父目录整体挂到 `/nas`，`GET /api/nas/dirs` 从这里列出真实目录树（拦截 `..` / 绝对路径 / 盘符 / 软链逃逸，自动隐藏 DSM 系统目录，标注只读目录），`POST /api/nas/mkdir` 可新建子文件夹；弹窗支持逐级进入、上一级、刷新、选中当前目录、新建后自动定位，选挂载根会二次确认。`/system/status` 会报告挂载是否成功、是否可写，挂载失败时**不会**自动创建目录掩盖问题。接口同样要求面板登录态。

**对标群晖套件补的**：面板自身登录+首次强制改密、登录态健康检测与提前告警（失效自动重挂）、运行历史与统计、手动立即运行、实时进度、运行后完整性校验（逐个比对存在性与大小）、镜像模式二次确认（默认只增不删）、rclone 重试（3 次）与跳过统计、成功/失败通知分开关、目录写入权限与依赖自检。

**默认红线（代码里写死）**：
- 默认 `rclone copy` 只增不删；只有显式选「镜像同步」并二次确认才会用 `rclone sync` 删除目标端多余文件
- 通知只向你自己配置的群机器人 webhook 单向推送文本消息，不调用任何业务接口读写数据
- refresh_token / Cookie / webhook / 加签密钥保存在容器内的 SQLite（`./panel-data`），页面回显只显示后 4 位；内部凭证不允许通过配置接口提交覆盖

---

## 五、目录结构

**源项目（开发用）**

```
quark-backup-panel/
├── docker-compose.yml          # Container Manager 项目用；volumes 全部绝对路径
├── Dockerfile                  # python:3.11-alpine + rclone(apk)
├── requirements.txt
├── .env.example                # 三个变量说明：PROJECT_DIR / NAS_ROOT_PATH / OPENLIST_ADMIN_PASS
├── install_nas.sh              # SSH 备选部署（图形界面方式不用跑）
├── build_nas_package.py        # 生成 ../quark-backup-panel-nas.zip
├── start_local.bat             # 本机 Windows 预览（不进 NAS 包）
├── app/
│   ├── main.py                 # FastAPI 入口
│   ├── config.py / defaults.py # 路径、配置项定义与校验
│   ├── db.py / auth.py         # SQLite、登录令牌、改密
│   ├── openlist_client.py      # OpenList API：QuarkTV/Quark 双通道挂载、目录树、健康检测
│   ├── quark_login.py         # 夸克 QuarkTV 扫码登录、自动获取 refresh_token
│   ├── sync_engine.py          # rclone 编排、进度、完整性校验
│   ├── notify.py               # 飞书/钉钉加签与推送
│   ├── scheduler.py            # 定时备份 + 每日登录态检查/自动重挂
│   └── routes/                 # auth / login / settings / nas / backup / notify / history / system
└── static/
    ├── index.html
    ├── css/  base.css  layout.css  pages.css
    └── js/   api.js  ui.js  login.js  dashboard.js  settings.js  nastree.js  qrlogin.js  notify.js  history.js  app.js
```

**上传到 NAS 的 `quark-backup-panel-nas.zip` 解压后**（`build_nas_package.py` 生成，已排除本机数据库、日志、预览脚本和缓存）

```
quark-backup-panel/
├── docker-compose.yml          # 兜底密码已换成打包时生成的随机值
├── .env                        # 打包时生成：随机密码 + 默认绝对路径（隐藏文件）
├── DEPLOY.txt                  # 一页部署速查
├── openlist-data/  panel-data/ # 预建挂载目录（含 .gitkeep，群晖不会自动建）
├── Dockerfile / requirements.txt / .dockerignore / .env.example
├── app/  static/  README.md  install_nas.sh
```

数据落盘：`${PROJECT_DIR}/panel-data/panel.db`（配置与运行历史）、`${PROJECT_DIR}/panel-data/logs/`（每次运行日志）、`${PROJECT_DIR}/openlist-data/`（挂载配置）、NAS 共享文件夹（备份文件本体）。

---

## 六、已验证 / 待验证（不要当成全部实测）

**已验证（本次会话实测）**
- AI 下载通道单文件 50MB 限制，14 个 .bak 全部报 `download file size limit[52428800]`
- 夸克账号「沉稳的苹果」会员正常（SVIP+）
- 网盘 `u8bak` 里是 14 个用友 U8 备份文件，单个 1~2GB，合计约 16.5GB
- NAS `\\192.168.1.100\测试` 共享可读写，从夸克直接下载小文件到该 UNC 路径成功
- `openlistteam/openlist` 官方镜像存在且近期有更新（Docker Hub tags 页）
- **旧网页版 CAS 扫码被判定不可用**：`getTokenForQrcodeLogin` 返回 `2000000` + token，未扫码 `50004001`，第 181 秒变 `50004002 Token Not Found`；但短链 `su.quark.cn/4_eMHBJ?token=...` 302 后的落地页 HTML 里**不含 token 字面量、不含 client_id**，手机扫到的是与登录会话无关的通用页 —— 这是「登录请求过期」反复出现的真因
- **新 QuarkTV 通道本机实测全通**：`/oauth/authorize` 返回合法 PNG 二维码（3609 字节，`iVBORw0KGgo` 魔数）+ `query_token`；`/oauth/code` 未扫码返回 `errno 11003 用户未确认授权`；`/token` 用假 code 返回 `errno 11004 授权码Code无效`（接口活着、参数格式对）
- 面板 `start` 返回 `data:image/png;base64,...`，`poll` 返回 waiting + 剩余秒数；用模拟响应覆盖 waiting / 11004 过期 / 中文「登录请求已过期，请重新扫描登录」/ 扫码确认四种分支，成功分支验证 refresh_token 落库 + 自动写入挂载 + 记录来源
- 凭证双通道路由实测：优先 `QuarkTV`（refresh_token + device_id），手动粘贴 Cookie 会清空 refresh_token 并切回 `Quark` 驱动；定时任务自愈按当前凭证类型重建挂载
- 飞书/钉钉机器人加签与成功/失败码判定（本地模拟机器人实测）、失败路径日志落盘
- **真实手机扫码全链路通过**：扫码拿到 239 字符 `refresh_token` + `device_id` 并落库；写入 OpenList `QuarkTV` 存储后 `/quark` 列出 6 个目录（含 `u8bak`），`/quark/u8bak` 列出 14 个 .bak、合计 16.65GB；面板 `/api/quark/status` 返回 `health: ok`、`cookie_status: ok`
- **OpenList 驱动字段实测一致**：当前镜像共 93 个驱动，`QuarkTV` 存在且 addition 字段为 `root_folder_id / order_by / order_direction / refresh_token / device_id / query_token / link_method`，与代码写入完全一致
- **大文件直链可用**：`/api/fs/get` 对 0.95GB 的 `UFDATA_001_2022_20260602.bak` 返回夸克 `dl-c-zb.pds.quark.cn` 直链，`GET Range: bytes=0-15` 返回 `206` + `content-range: bytes 0-15/1020361216`，证明不受 AI 通道 50MB 限制（HEAD 该直链会 403，是 OSS 签名按 GET 计算，属正常）
- **OpenList 新版镜像适配**：`/opt/openlist/data` + `user: "0:0"` + `OPENLIST_ADMIN_PASSWORD` 首次启动创建 admin，`/api/auth/login` 返回 200 + token；旧的 `admin set` 与 `/opt/alist/data` 均已失效
- **本机代理坑已修**：系统 `HTTP_PROXY` 会把 `127.0.0.1:5244` 转发成 502 纯文本，导致误报「没有返回 JSON」；改为 `trust_env=False` 后本地请求直连正常

**待部署后验证（推测项，以实际为准）**
- **群晖 Container Manager 图形界面建项目**（含 `build: .` 现场构建 panel 镜像）在真实 NAS 上的表现 —— 本机只验证了包结构、`docker compose config` 解析出正确的绝对路径与密码、以及包内代码语法，没有 DSM 可以真跑
- 你的 DSM 版本是否 ≥7.2（「项目」功能需要 7.2+ 的 Container Manager）、CPU 架构是否支持这些镜像 —— 以 DSM「信息中心」为准；若不是 7.2+ 走 SSH 备选的 `install_nas.sh`
- NAS 容器里 `rclone` 经 WebDAV 实际拉取完整 16.5GB 的过程（本机预览没装 rclone，只验证到直链 206 与目录/大小）
- 群晖共享文件夹父目录在 DSM 里的真实路径（通常 `/volume1`，若建在其他存储空间可能是 `/volume2`）—— 以你在 DSM 里看到的为准；`install_nas.sh` 会在部署前检查该目录是否存在，不存在直接报错
- 面板目录树在真实 NAS 上列出的共享文件夹清单（本机预览只能列 `demo-backup`，不代表 NAS 实际内容）
- Alpine 软件源里 `rclone` 包可用 —— 若 `docker compose build` 在这一步失败，把 Dockerfile 换成多阶段从 `rclone/rclone` 官方镜像拷贝静态二进制
- refresh_token 自动续期在部署后的实际表现（主通道不再依赖 Cookie 有效期）—— 靠每天 04:45 的自动检测和群里告警兜底
- 首次全量 16.5GB 的实际耗时 —— 取决于当时网速和 NAS 写入速度

**已知限制**
- rclone 单次传输失败会重试，但单个 1~2GB 文件重试是整文件重传，不是字节级断点续传；网络很不稳定时耗时可能明显变长
- 完整性校验按「存在性 + 大小」比对，不做逐字节哈希（WebDAV 源端不一定提供哈希值）；数据库备份如需更强校验，后续可加源端哈希清单
- 面板是单管理员账号，没有多用户权限；只放内网，不要映射到公网

---

## 补充：`.spk` 原生套件（2.0）

`quark-backup-panel.spk` 由 `python spk/build_spk.py` 生成，模板在 `spk/` 目录。它仍是 DSM 7 的标准 tar 格式套件（`INFO` / `package.tgz` / `scripts/` / `conf/privilege` / 64×64 与 256×256 图标），`conf/privilege` 用 `run-as: package`，不含任何 root 提权声明。

**与 1.0 的区别**：1.0 只是入口，服务在 Docker 容器里，需要 Container Manager。2.0 把服务改成套件自己的原生进程——包内带 `bin/amd64/openlist`、`bin/amd64/rclone` 两个静态 Go 二进制、`vendor/` 纯 Python 依赖和 `bin/runtime.sh`；`start-stop-status` 负责 start / stop / status / log。全程不碰 `docker.sock`，因此不受 DSM 7 未签名套件禁 root 的限制。

**依赖来源**：`spk/fetch_bins.py` 从 GitHub release API 取二进制；本机代理掐断 GitHub release 时，改用 Docker Hub 官方镜像提取（`openlistteam/openlist` 与 `rclone/rclone`，实测均为静态链接）。`vendor/` 在 Linux 容器里用 `requirements-native.txt` 生成，全为 `py3-none-any` 纯 Python 包，`pydantic` 固定 v1（v2 的 `pydantic_core` 是 Rust 编译扩展，跨不了架构）。`backports.zoneinfo` 的可选 C 加速已剔除，其 `__init__.py` 有纯 Python 回退。

**安装后必做一次（最小授权）**：DSM 7 套件用户属于「系统内部用户」，默认看不到共享文件夹。只给备份目标目录 `/volume1/backup/数据库备份` 勾「读取/写入」；它的上级共享「backup」只给 `QuarkBackup`「遍历文件夹 / 列出文件夹」；其他共享一律不授权。上级列不出来时，用「浏览 NAS 目录」里的「直接输入路径」直接进目标目录，「权限自检」能看到当前套件账号与各共享权限。详见 `spk/LICENSE` 与 `spk/package/DEPLOY.txt`。DSM 7 已取消「信任层级 / 任何发布者」设置，找不到是正常的。

**已验证**：标准 ustar tar、`INFO.checksum` 与 `package.tgz` MD5 一致、图标尺寸、7 个生命周期脚本 0755 且 `sh -n` 通过、纯 Python 依赖在 Python 3.8 与 3.11 上均可 `import app.main`、包内无编译扩展与本机数据残留；**在 Linux 容器里完整跑通**：OpenList v4.2.9 与 rclone v1.76.0 从包内二进制启动、面板 `/api/health` 200、`/ping` pong、登录返回强制改密、`/api/system/status` 报 `openlist_reachable=true / rclone_available=true / backup_root_writable=true`、`/api/nas/dirs` 能列出共享目录、start→status(0)→stop→status(3) 循环正确、6 个生命周期脚本 exit 0。

**未验证**：真实 DSM 上安装（本机没有 DSM）、套件用户对共享文件夹授权后的实际写入、真机扫码后夸克凭证全链路、16.5GB 全量 rclone 传输。ARM 机型需另打对应架构二进制。

---

## 补充：远程升级（2.1 新增，不用再重装 .spk）

**两端分工**
- 服务端（NAS 套件）：`app/routes/upgrade_api.py` + `app/services/upgrade_service.py` / `upgrade_package.py`，入口是面板左侧「远程升级」页。
- 本机（Windows）：`publisher/`，双击 `start_publisher.bat` 打开 `http://127.0.0.1:8610`，纯 Python 标准库，不用 `pip install`。

**一次配置**
1. NAS 面板 → 远程升级 → 复制「服务器端程序地址」和「升级令牌」（也可以改用 admin 账号密码）。
2. 本机发布程序填这两项 + 本地代码目录（默认就是项目根）→「测试连接」→「打包并发布到服务器」。

**服务端做了什么**
- 只认发布程序生成的 tar.gz：`manifest.json` 的 kind 校验、白名单（仅 `app/`、`static/`、`requirements-native.txt`）、拒绝 `..` / 绝对路径 / 软链接 / 设备文件、解压上限 128MB、替换前先编译一遍 `.py`。
- 上传带 SHA256 校验；先备份现有代码到 `var/panel-data/upgrade-backups/`（保留 5 份），替换失败自动回滚。
- 只替换 `var/panel-data/code/` 下的代码，**不碰 root 所有的安装目录**，也不动配置、数据库、运行历史和 NAS 上的备份文件；`runtime.sh restart-panel` 只重启面板进程，OpenList 不动。
- 凭据二选一：升级令牌（`X-Upgrade-Token`）或面板登录会话；令牌可在页面重置，重置后旧值立即失效。

**本机验证过的链路**（全程 127.0.0.1，未连接任何 NAS）
配置保存 → 测试连接（session / token 两种凭据都通过）→ 打包 41 个文件 → 上传 → 备份 + 替换 42 个文件 → 升级记录 / 日志 → 回滚 → 恶意包 `../../evil.txt` 被拒（HTTP 400）。Windows 上目录 rename 不可用时会自动退化成逐文件覆盖；找不到套件启停脚本时会明确提示需要手工重启。

**注意**：发布程序的 `publisher/config.json` 存的是本机明文凭据，不要提交到仓库或转给别人；交付压缩包里已移除该文件。

---

## 2.1.1 修复记录（2026-11-15）

- **飞书 19024 Key Words Not Found**：自定义机器人开了「自定义关键词」时，消息正文必须包含那个词。新增 `notify_keyword`（本部署默认 `backup`），测试消息和所有告警都自动前置；19024 / 19021 / 钉钉 310000 翻译成可照做的步骤，不再只回一句 `HTTP 200 {...}`。
- **定时任务看起来没执行**：时间统一按北京时间（tzdata 缺失时回退固定 UTC+8），不再受 DSM 系统时区影响；每次触发与跳过都写入 `schedule_events` 表；「备份设置 → 4. 执行时间」新增调度自检（下次运行时间、北京时间、今日已跑次数、最近跳过原因）；新增「进程重启后补跑当天错过的任务」（默认开启，同一天只补一次）。
- **NAS 权限提示对不上**：修正最小授权文案，明确「共享层只给遍历/列出，只有 `backup/数据库备份` 给读写」；目录选择器打开时直接进目标目录，不再从没权限的挂载根开始；静态资源统一 `?v=5` 且响应头为 `no-cache`，修掉浏览器缓存旧 JS 导致「后端改了、页面还是旧提示」。
- **覆盖安装不再换 OpenList 密码**：重新打包时可用 `OPENLIST_PASS=<旧密码>` 固定，避免 OpenList 数据目录里的 admin 密码与新 `.env` 不一致导致面板连不上。

远程升级包只包含 `app/`、`static/`、`requirements-native.txt`；推送只替换代码目录，不会改 NAS 上的配置、数据库和备份文件。
