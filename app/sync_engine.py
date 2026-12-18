# -*- coding: utf-8 -*-
"""同步引擎：rclone 进程编排、进度解析、运行记录"""
import datetime
import json
import os
import re
import shutil
import subprocess
import threading
import time as _time

from . import config, notify, recent_mode, timeutil
from .db import cfg_get, get_db

# ── 失控任务保护 ────────────────────────────────────────────────
# 真实事故：源端 403 时 rclone 每个文件都失败但进程不退出，跑了 8 小时、
# 失败 13 万次，一直占着 running 锁，把 05:00 定时任务也拖垮了。
# 这里做两道保险：连续失败过多、或整体超时，就主动终止进程。
FAIL_STREAK_LIMIT = int(os.getenv("FAIL_STREAK_LIMIT", "40"))   # 连续失败多少个就熔断
# 单次最长运行分钟（绝对兜底）。真实数据量：源端递归后 2.54 TB、约 1064+ 个
# 非空文件，按实测 25~80 MB/s 需要 10~29 小时。主判据是下面的「停滞检测」，
# 这里放宽到 48 小时只为兜住极端情况。
RUN_TIMEOUT_MINUTES = int(os.getenv("RUN_TIMEOUT_MINUTES", "2880"))
# 连续多少分钟「已下载字节数」没有增长就判定卡死。这才是真正的假死特征：
# 进程还活着、锁还被占着，但一个字节都不往下走（历史上那个 8 小时 13 万次失败
# 的任务就是这种状态）。正常传输时字节数一直在涨，不会误杀。
STALL_MINUTES = int(os.getenv("STALL_MINUTES", "30"))
PROBE_FILES = 5  # 启动前抽样探测的源文件个数
PROGRESS_POLL_SECONDS = 15  # 独立进度采样间隔（不依赖 rclone 输出）

# ── 传输并发 ────────────────────────────────────────────────────
# 真实实测（2026-11-16，同一账号、同一批 3.7GB .bak 文件）：
#   12 条连接（transfers 3 × streams 4）→ 约 52 MB/s
#    1 条连接（transfers 1 × streams 0）→ 约 0.19 MB/s
# 单条连接只有 4~5 MB/s，说明夸克 CDN 是按「连接」限速的，不是按账号总量限速。
# 所以会员带宽必须靠多连接才跑得出来：总速度 ≈ 单连接速度 × 连接数。
# 这两个值可以在面板「备份设置」里在线调，不用改代码重打包。
TRANSFERS_DEFAULT = os.getenv("TRANSFERS", "4")
STREAMS_DEFAULT = os.getenv("STREAMS", "6")
IO_TIMEOUT_DEFAULT = os.getenv("IO_TIMEOUT", "10m")
CHECKERS = int(os.getenv("CHECKERS", "8"))
# 重试次数压低：坏文件反复重下只会拖慢整批，交给收尾的 repair 单流补更划算
RETRIES = int(os.getenv("RETRIES", "2"))


def _int_cfg(key, fallback):
    """读配置里的整数，非法或越界就回退默认值，绝不让坏配置把备份卡死。"""
    try:
        n = int(str(cfg_get(key, fallback) or fallback))
    except (TypeError, ValueError):
        return int(fallback)
    return n if 1 <= n <= 16 else int(fallback)

# 跳过源端 0 字节的占位/失效文件。夸克网盘里存在大量「文件记录还在、内容已被
# 清理」的 0 字节对象（本例中 OCULAR3DataBackuped_* 有 190 个），rclone 读取时
# 会 403，连续失败触发熔断，导致整批真实备份文件都没被复制。这些 0 字节对象本来
# 就没有内容，跳过不丢数据。--min-size 1 只传输 >=1 字节的文件。
MIN_SIZE_ARGS = ["--min-size", "1"]

_progress = {
    "running": False, "run_id": None, "mode": None, "started_at": None,
    "percent": 0, "bytes": 0, "total_bytes": 0, "speed": 0, "eta": "",
    "current_line": "", "files_new": 0, "files_skipped": 0, "files_failed": 0,
    "aborted": False, "abort_reason": "",
}
_lock = threading.Lock()
_proc = None
_abort_flag = threading.Event()   # 熔断信号：worker 循环据此主动终止 rclone

_TRANS_RE = re.compile(r"Transferred:\s*([\d.,]+)\s*(\w+)?\s*/\s*([\d.,]+)\s*(\w+)?.*?(\d+)%.*?ETA\s*(\S+)?")


def get_progress():
    with _lock:
        return dict(_progress)


def _set_progress(**kw):
    with _lock:
        _progress.update(kw)


def _obscured(password):
    out = subprocess.run([config.RCLONE_BIN, "obscure", password],
                         capture_output=True, text=True)
    return out.stdout.strip()


def _write_config(run_dir):
    """每次运行生成一份临时 rclone 配置（标准 conf 格式，最稳的后端定义方式）。
    运行结束后删除，避免混淆密码长期留在磁盘上。"""
    path = os.path.join(run_dir, "rclone.conf")
    content = ("[qdav]\n"
               "type = webdav\n"
               "url = %s/dav\n"
               "vendor = other\n"
               "user = %s\n"
               "pass = %s\n") % (
                   config.OPENLIST_URL.rstrip("/"),
                   config.OPENLIST_ADMIN_USER,
                   _obscured(config.OPENLIST_ADMIN_PASS))
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def _paths():
    """根据配置拼 rclone 源/目标"""
    src = cfg_get("source_path", config.QUARK_MOUNT_PATH + "/u8bak")
    target_rel = cfg_get("target_rel", "")
    dst = os.path.join(config.BACKUP_ROOT, target_rel) if target_rel else config.BACKUP_ROOT
    return "qdav:" + src, dst


_fail_streak = 0


def _parse_line(line):
    """解析 rclone JSON 日志行，更新进度；返回 (is_new_file, is_error)"""
    global _fail_streak
    try:
        d = json.loads(line)
    except json.JSONDecodeError:
        return False, False
    msg = d.get("msg", "")
    level = d.get("level", "")
    m = _TRANS_RE.search(msg)
    if m:
        percent = int(m.group(5))
        total_val, total_unit = float(m.group(3).replace(",", "")), (m.group(4) or "MiB")
        unit_map = {"KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "B": 1}
        total = int(total_val * unit_map.get(total_unit, 1024**2))
        _set_progress(percent=percent, total_bytes=total, eta=m.group(6) or "",
                      current_line=msg[:300])
        return False, False
    if level == "error" and "Failed to copy" in msg:
        _fail_streak += 1
        _set_progress(files_failed=get_progress()["files_failed"] + 1,
                      current_line=msg[:300])
        # 连续失败到阈值说明是系统性故障（限流/权限/源失效），继续跑只会刷屏。
        # 注意：计数由 _dir_sampler 在「字节数有增长」时清零，所以能攒到阈值，
        # 说明这段时间传输确实一字节未进，属于真卡死。
        if _fail_streak >= FAIL_STREAK_LIMIT:
            _set_progress(aborted=True,
                          abort_reason="连续 %d 个文件失败且期间没有任何数据增长（%s）。"
                                       "多为源端限流或目标无写权限，已自动停止。"
                                       % (_fail_streak, msg[:100]),
                          current_line="连续失败且无进展，自动停止")
            _abort_flag.set()
        return False, True
    # 成功信息也把连续失败清零。注意：rclone 默认只输出 error 级别日志，
    # 正常传输的 "Copied"/"checked" 行根本不会出现在日志里，所以这个分支在
    # 实际运行中几乎不触发。真正可靠的清零信号是「已下载字节数在增长」，
    # 由 _dir_sampler 调用 reset_fail_streak() 完成（见下方）。
    if level in ("info", "") and ("Copied" in msg or "checked" in msg or "Unchanged" in msg):
        _fail_streak = 0
    return False, False


def reset_fail_streak():
    """把连续失败计数清零。

    真实事故：rclone 只写 error 日志，成功的 Copied 行不出现，导致
    「失败即 +1、成功即清零」里的清零永远不执行。40 次零星失败在 1.5 小时里
    累积到阈值，把正在正常下载的任务误杀（库里显示「连续 40 个文件失败」，
    实际已下 234 GB、286 个文件落盘）。改由进度采样线程按「字节数有没有增长」
    来清零，只有真正卡住不动时计数才会累加。
    """
    global _fail_streak
    _fail_streak = 0


def _count_copied(log_text):
    return len(re.findall(r"Copied \(new\)", log_text)) + len(re.findall(r"Copied \(replaced", log_text))


def validate_target():
    """启动前校验备份目标。返回 (ok, 错误说明)。

    必须显式选择一个 NAS 子目录：target_rel 为空时 rclone 会写到 /
    volume1 根，再按源结构建 database_bak 子目录，触发 permission denied。
    """
    target_rel = (cfg_get("target_rel", "") or "").strip().strip("/\\")
    if not target_rel:
        return False, ("还没有设置 NAS 备份目标目录。请到「备份设置 → 目标目录」"
                       "点「浏览 NAS 目录」，选中已授权的「backup/数据库备份」并保存，"
                       "再启动备份。（不能留空，否则会写到 NAS 根导致无权限）")
    dst = os.path.join(config.BACKUP_ROOT, target_rel)
    if not os.path.isdir(dst):
        return False, ("NAS 目标目录 %s 不存在或不可读。请确认该目录已在 NAS 上建好、"
                       "并且已给系统内部用户 QuarkBackup 授权读写。" % dst)
    if not os.access(dst, os.W_OK):
        return False, ("NAS 目标目录 %s 不可写。请到 控制面板 → 共享文件夹 → 权限 → "
                       "系统内部用户，给 QuarkBackup 勾「读取/写入」，再重试。" % dst)
    return True, ""


def probe_source(src, cfg_path, items=None):
    """启动前抽样探测源文件是否可读，提前拦截 403/限流，避免刷十几万条错误。

    返回 (ok, 说明)。源目录为空或无法列举时给出明确提示。
    items：调用方已经枚举过的源端清单，传进来就不重复列一遍（枚举一次要几分钟）。
    """
    if items is None:
        items = _list_remote(src, cfg_path)
    if not items:
        return False, ("源目录 %s 一个文件都列不出来。可能夸克登录态失效或 OpenList "
                       "挂载异常，请到「备份设置」重新扫码登录。" % src)
    sample = list(items.items())[:PROBE_FILES]
    bad = []
    for rel, _size in sample:
        out = subprocess.run(
            [config.RCLONE_BIN, "--config", cfg_path, "cat", src + "/" + rel,
             "--offset", "0", "--count", "1"],
            capture_output=True, text=True, timeout=30)
        if out.returncode != 0:
            bad.append((rel, (out.stderr or "").strip()[-120:]))
    if bad and len(bad) == len(sample):
        return False, ("源端抽样 %d 个文件全部读取失败（首个错误：%s）。"
                       "多为夸克侧限流或登录态失效，请稍后重试或重新扫码。"
                       % (len(sample), bad[0][1]))
    return True, ""


def _dir_bytes(root):
    """累计目录下所有文件字节数，用于进度采样。"""
    total = 0
    try:
        for base, _dirs, files in os.walk(root):
            for name in files:
                try:
                    total += os.path.getsize(os.path.join(base, name))
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _dir_sampler(dst, expected_bytes, started_ts, base_bytes=0):
    """独立进度采样线程。

    真实问题：rclone 的 stdout 经管道时输出会被攒在缓冲区，面板解析不到
    Transferred 行，进度条长期 0%、日志空白，让人以为任务卡住（实际在正常下载）。
    这里不依赖 rclone 输出，直接统计目标目录已落盘字节数，按源端总大小算百分比。

    base_bytes：本次传输开始前目标目录里已有的字节数。只有「最新日期」模式会传：
    该模式只补几个新文件，目录里原有的十几 TB 不能算进本次进度——否则进度条
    一上来就是 99%。默认 0，其它模式的行为与原来完全一致。
    """
    _set_progress(total_bytes=expected_bytes)
    last_bytes, last_ts = _dir_bytes(dst), _time.time()
    while get_progress()["running"]:
        if _abort_flag.wait(PROGRESS_POLL_SECONDS):
            return
        cur = _dir_bytes(dst)
        now = _time.time()
        span = now - last_ts
        speed = int((cur - last_bytes) / span) if span > 0 and cur >= last_bytes else 0
        # 字节数在涨 = 传输在正常推进，把「连续失败」计数清零。
        # 这是唯一可靠的清零信号（rclone 不打印成功日志），否则零星失败会
        # 累积到阈值把正常任务误杀。
        if cur > last_bytes:
            reset_fail_streak()
        done = cur - base_bytes
        if done < 0:
            done = 0
        if expected_bytes > 0:
            percent = min(99, int(done * 100 / expected_bytes))
            remain = max(0, expected_bytes - done)
            eta = _human_time(remain / speed) if speed > 0 else ""
        else:
            percent, eta = 0, ""
        _set_progress(bytes=done, percent=percent, speed=speed, eta=eta)
        last_bytes, last_ts = cur, now


def _human_time(seconds):
    seconds = int(seconds)
    if seconds >= 3600:
        return "%dh%02dm" % (seconds // 3600, seconds % 3600 // 60)
    if seconds >= 60:
        return "%dm%02ds" % (seconds // 60, seconds % 60)
    return "%ds" % seconds


def _watchdog(proc_holder, started_ts):
    """看门狗：以「有没有进展」判断任务是否卡死，而不是死盯总时长。

    真实数据量 2.54 TB、按实测速率需约 29 小时，任何固定的短超时都会中途杀掉
    正常任务。所以主判据改成「连续 STALL_MINUTES 分钟已下载字节数没有增长」，
    这才是真正的假死特征；绝对时长 48 小时只作最后兜底。
    """
    last_bytes = -1
    last_change = _time.time()
    while not _abort_flag.wait(20):
        if not get_progress()["running"]:
            return
        cur = get_progress()["bytes"]
        if cur != last_bytes:
            last_bytes, last_change = cur, _time.time()
        now = _time.time()
        reason = ""
        if now - last_change > STALL_MINUTES * 60:
            reason = ("连续 %d 分钟没有任何数据增长，判定为卡死已停止"
                      "（已传 %.1f GB）。" % (STALL_MINUTES, cur / 1024 ** 3))
        elif now - started_ts > RUN_TIMEOUT_MINUTES * 60:
            reason = ("运行超过 %d 小时已自动停止，避免长期占用任务锁"
                      % (RUN_TIMEOUT_MINUTES // 60))
        if reason:
            _set_progress(aborted=True, abort_reason=reason, current_line="自动停止")
            p = proc_holder.get("proc")
            if p is not None:
                try:
                    p.terminate()
                except Exception:
                    pass
            return


def _list_remote(src, cfg_path):
    """列出源端全部文件及大小，用于运行前比对和运行后完整性校验"""
    out = subprocess.run([config.RCLONE_BIN, "--config", cfg_path, "lsjson", src,
                          "--files-only", "-R"] + MIN_SIZE_ARGS,
                         capture_output=True, text=True)
    try:
        items = json.loads(out.stdout or "[]")
    except json.JSONDecodeError:
        return {}
    # 双保险：即使后端未正确执行 min-size，这里也过滤掉 0 字节占位/失效文件，
    # 避免完整性校验把它们当成「应下载却缺失」而误判失败。
    return {i["Path"]: i.get("Size", -1) for i in items
            if i.get("Path") and i.get("Size", -1) != 0}


def _compare_local(remote, dst):
    """返回 (已存在且大小一致数, 缺失列表, 大小不符列表)"""
    skipped, missing, mismatch = 0, [], []
    for rel, size in remote.items():
        path = os.path.join(dst, rel)
        if not os.path.exists(path):
            missing.append(rel)
        elif size >= 0 and os.path.getsize(path) != size:
            mismatch.append(rel)
        else:
            skipped += 1
    return skipped, missing, mismatch


def _build_cmd(mode, run_dir, files_from=None):
    """构造 rclone 命令。

    files_from：只传清单里的文件（--files-from-raw），「最新日期」模式用；
    清单路径是相对源端根目录的路径，每行一个。
    """
    src, dst = _paths()
    cfg_path = _write_config(run_dir)
    base = [config.RCLONE_BIN, "--config", cfg_path]
    if mode == "compare":
        return base + ["check", src, dst, "--one-way", "--size-only"] + MIN_SIZE_ARGS + [
                       "--missing-on-dst", os.path.join(run_dir, "missing.txt"),
                       "--use-json-log"], src, dst, cfg_path
    if mode == "mirror":
        cmd = base + ["sync", src, dst, "--size-only"] + MIN_SIZE_ARGS
    elif mode == "recent":
        cmd = base + ["copy", src, dst, "--size-only"] + MIN_SIZE_ARGS
        if files_from:
            cmd += ["--files-from-raw", files_from]
    else:
        cmd = base + ["copy", src, dst, "--size-only"] + MIN_SIZE_ARGS
    if mode == "full":
        cmd.append("--ignore-times")
    # --multi-thread-streams / --transfers：并发连接数就是速度本身。
    #   实测单条连接被 CDN 锁在 4~5 MB/s，12 条连接才 52 MB/s，
    #   所以这两个值从配置读、可在线调（面板「备份设置 → 并发」），不用重打包。
    #   它们带来的「收尾复查失败」由下方 repair 单流补下兜住。
    # --timeout / --contimeout：单文件读超时。以前没设，一个连接卡住就靠
    #   30 分钟停滞检测兜底，粒度太粗；现在 10 分钟没数据就重连这个文件。
    # --log-level INFO：默认只写 error，导致「成功」完全不留痕——既算不出
    #   已下载文件数（files_new 恒为 0），也让熔断计数失去清零依据。
    #   每个文件一行，全量 1400 多个文件也就约 300 KB，代价可接受。
    # --stats 0：关掉 rclone 自带的 5 秒统计行。进度统一由 _dir_sampler
    #   采样目标目录得出，两个来源同时写 percent 会互相覆盖。
    cmd += ["--transfers", str(_int_cfg("transfers", TRANSFERS_DEFAULT)),
            "--checkers", str(CHECKERS),
            "--retries", str(RETRIES), "--low-level-retries", "5",
            "--multi-thread-streams", str(_int_cfg("streams", STREAMS_DEFAULT)),
            "--timeout", str(cfg_get("io_timeout", IO_TIMEOUT_DEFAULT) or IO_TIMEOUT_DEFAULT),
            "--contimeout", "60s",
            "--log-level", "INFO", "--stats", "0", "--use-json-log"]
    return cmd, src, dst, cfg_path


def _repair(src, dst, cfg_path, run_dir, names, log_file):
    """把校验查出的缺失/大小不符文件，用单流重下一遍。

    为什么要单独补一遍：多线程分段下载在这套「OpenList → 夸克 CDN」链路上，
    有少数大文件会在下载完成后收尾复查目标对象时报
    `multi-thread copy: failed to find object after copy`，文件其实是完整的，
    但 rclone 认为失败，任务不留记录。与其为了躲它牺牲 226 倍速度，
    不如主通道照用多线程，最后按真实磁盘校验结果把这几个文件重下一遍。
    走 --files-from-raw + --multi-thread-streams 0：慢，但路径最简单、最不容易出错。
    """
    listfile = os.path.join(run_dir, "repair.txt")
    with open(listfile, "w", encoding="utf-8") as f:
        for n in names:
            f.write(n + "\n")
    cmd = [config.RCLONE_BIN, "--config", cfg_path, "copy", src, dst,
           "--files-from-raw", listfile, "--size-only"] + MIN_SIZE_ARGS + [
           "--transfers", "1", "--retries", "1", "--low-level-retries", "3",
           "--multi-thread-streams", "0",
           "--log-level", "INFO", "--stats", "0", "--use-json-log"]
    with open(log_file, "a", encoding="utf-8") as lf:
        lf.write("# repair 开始：%d 个文件走单流重下\n" % len(names))
        lf.flush()
        try:
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 text=True, encoding="utf-8", errors="replace")
            out, _ = p.communicate(timeout=7200)
            for line in (out or "").splitlines():
                if line.strip():
                    lf.write("# repair| " + line.strip() + "\n")
            lf.write("# repair 结束：退出码 %d\n" % p.returncode)
        except subprocess.TimeoutExpired:
            try:
                p.kill()
            except Exception:
                pass
            lf.write("# repair 超时 2 小时已终止\n")
        except Exception as e:
            lf.write("# repair 异常：%s\n" % e)
        lf.flush()


def _wrap_linebuf(cmd):
    """尽量把 rclone 输出改成行缓冲，让日志实时可读。

    rclone 写管道时输出会被攒在缓冲区，日志长时间空白。若系统有 stdbuf
    （coreutils）就用它强制行缓冲；没有就原样返回，不影响功能——
    进度显示已由 _dir_sampler 独立保证。
    """
    exe = shutil.which("stdbuf")
    if exe:
        return [exe, "-oL", "-eL"] + cmd
    return cmd


def start_run(mode="incremental", trigger_type="manual"):
    """启动一次同步。已有任务运行时返回 False；启动前校验失败抛 ValueError。"""
    global _proc
    if get_progress()["running"]:
        return False

    # 启动前硬校验：目标目录必须显式选好且可写，否则写到 NAS 根必然权限错误。
    ok, why = validate_target()
    if not ok:
        raise ValueError(why)

    started = timeutil.now_text()
    log_file = os.path.join(config.LOG_DIR,
                            "run-%s.log" % timeutil.now().strftime("%Y%m%d-%H%M%S"))
    with get_db() as conn:
        cur = conn.execute(
            "INSERT INTO runs(started_at, mode, trigger_type, status, log_file) "
            "VALUES(?, ?, ?, 'running', ?)", (started, mode, trigger_type, log_file))
        run_id = cur.lastrowid

    run_dir = os.path.join(config.LOG_DIR, "run-%d" % run_id)
    os.makedirs(run_dir, exist_ok=True)
    _set_progress(running=True, run_id=run_id, mode=mode, started_at=started,
                  percent=0, bytes=0, total_bytes=0, speed=0, eta="",
                  current_line="启动中…", files_new=0, files_skipped=0, files_failed=0)

    def worker():
        global _proc, _fail_streak
        status, error = "success", ""
        bytes_total = 0
        verify_detail = ""
        remote_files = {}
        files_skipped = 0
        precheck_error = ""
        cfg_path = ""
        rc = 0
        _fail_streak = 0
        _abort_flag.clear()
        _set_progress(aborted=False, abort_reason="")
        proc_holder = {}
        try:
            # 先落一行启动信息，保证任何早期失败（例如 rclone 缺失）都有日志可查
            with open(log_file, "w", encoding="utf-8") as sf:
                sf.write("# 任务 #%d 启动 %s mode=%s\n" % (run_id, started, mode))
            cmd = None
            recent_plan = None
            recent_plan_file = os.path.join(run_dir, "recent-plan.txt")
            if mode == "recent":
                # 「最新日期」模式：先枚举源端 → 按日期算出只传哪几个文件 →
                # 再用 --files-from-raw 让 rclone 只碰这份清单，清单外的文件一概不动。
                src, dst = _paths()
                cfg_path = _write_config(run_dir)
                remote_files = _list_remote(src, cfg_path)
                if not remote_files:
                    raise RuntimeError("源端一个文件都列不出来（夸克登录态可能失效，请重新扫码）")
                recent_plan = recent_mode.build_plan(remote_files, dst)
                if recent_plan["to_fetch"]:
                    with open(recent_plan_file, "w", encoding="utf-8") as pf:
                        for rel in recent_plan["to_fetch"]:
                            pf.write(rel + "\n")
                    cmd, src, dst, cfg_path = _build_cmd(
                        "recent", run_dir, files_from=recent_plan_file)
                files_skipped = len(remote_files) - len(recent_plan["to_fetch"])
                _set_progress(files_skipped=files_skipped)
            else:
                cmd, src, dst, cfg_path = _build_cmd(mode, run_dir)
                # 运行前先枚举源端文件，用于统计「跳过」数和运行后完整性校验
                try:
                    remote_files = _list_remote(src, cfg_path)
                    files_skipped, _, _ = _compare_local(remote_files, dst)
                    _set_progress(files_skipped=files_skipped)
                except Exception as e:
                    precheck_error = str(e)
            with open(log_file, "a", encoding="utf-8") as lf:
                lf.write("# mode=%s src=%s dst=%s\n" % (mode, src, dst))
                # 把实际生效的参数写进日志：调并发时最怕「以为改了其实没生效」，
                # 有这行可以直接对照。命令里不含明文密码（密码在单独的配置文件里）。
                if cmd is not None:
                    lf.write("# cmd=%s\n" % " ".join(cmd))
                if precheck_error:
                    lf.write("# 源端枚举失败（不影响传输）：%s\n" % precheck_error)
                if recent_plan is not None:
                    for ln in recent_mode.summarize(recent_plan):
                        lf.write("# recent: %s\n" % ln)
                lf.flush()

                # 抽样探测源文件可读性，提前拦截 403/限流，避免刷十几万条错误。
                if cmd is not None and mode != "compare":
                    try:
                        sok, swhy = probe_source(
                            src, cfg_path,
                            items=remote_files if mode == "recent" else None)
                        if not sok:
                            lf.write("# 源端预检失败：%s\n" % swhy)
                            lf.flush()
                            status, error = "failed", swhy
                            raise RuntimeError(swhy)
                    except RuntimeError:
                        raise
                    except Exception as e:
                        lf.write("# 源端预检异常（继续尝试）：%s\n" % e)
                        lf.flush()

                # recent 模式没有要传的文件时 cmd 为 None：不启动 rclone，直接进校验
                if cmd is not None:
                    _proc = subprocess.Popen(_wrap_linebuf(cmd), stdout=subprocess.PIPE,
                                             stderr=subprocess.STDOUT,
                                             text=True, encoding="utf-8",
                                             errors="replace", bufsize=1)
                    proc_holder["proc"] = _proc
                    _set_progress(current_line="传输中…")
                    # 超时看门狗：单次运行超过上限就终止，释放任务锁
                    wd = threading.Thread(target=_watchdog, args=(proc_holder, _time.time()),
                                          daemon=True)
                    wd.start()
                    # 独立进度采样：直接数目标目录已落盘字节，不依赖 rclone 输出。
                    # 只对 copy/sync 生效；compare 模式不落盘，采样无意义。
                    if mode == "recent":
                        # 只补几个新文件：以「开始前目录已有字节」为基线，
                        # 否则目标目录里原有的十几 TB 会让进度一上来就是 99%。
                        base_bytes = _dir_bytes(dst)
                        expected = recent_plan["fetch_bytes"]
                    else:
                        base_bytes = 0
                        expected = sum(s for s in remote_files.values() if s > 0)
                    # 采样线程必须无条件启动（expected 为 0 时只统计字节和速度，
                    # 不显示百分比）。它还负责在「字节数有增长」时清零连续失败计数，
                    # 若因源端清单为空而跳过启动，熔断计数又会只增不减。
                    if mode != "compare":
                        threading.Thread(target=_dir_sampler,
                                         args=(dst, expected, _time.time(), base_bytes),
                                         daemon=True).start()
                    for line in _proc.stdout:
                        line = line.rstrip()
                        if not line:
                            continue
                        lf.write(line + "\n")
                        lf.flush()
                        _parse_line(line)
                        if _abort_flag.is_set():
                            # 熔断触发：终止 rclone 子进程，跳出读取循环
                            try:
                                _proc.terminate()
                            except Exception:
                                pass
                            break
                    try:
                        rc = _proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        _proc.kill()
                        rc = _proc.wait()
                    _abort_flag.set()  # 通知看门狗退出
                    lf.write("# rclone 退出码 %d%s\n" %
                             (rc, "（被熔断/超时主动终止）" if get_progress()["aborted"] else ""))
                    lf.flush()
                elif mode == "recent":
                    _set_progress(current_line="边界日及以后均已齐全，无需下载")
            if mode == "compare":
                missing_file = os.path.join(run_dir, "missing.txt")
                missing = []
                if os.path.exists(missing_file):
                    with open(missing_file, encoding="utf-8") as mf:
                        missing = [l.strip() for l in mf if l.strip()]
                _set_progress(files_new=len(missing), current_line="比对完成：%d 个文件待下载" % len(missing))
                # rclone check 发现差异时退出码为 1，属于正常结果而非执行失败
                if rc not in (0, 1):
                    status, error = "failed", "比对执行失败（退出码 %d），详见日志" % rc
            else:
                with open(log_file, encoding="utf-8") as lf:
                    log_text = lf.read()
                files_new = _count_copied(log_text)
                files_failed = get_progress()["files_failed"]
                _set_progress(files_new=files_new)
                aborted = get_progress()["aborted"]
                if aborted:
                    # 熔断/超时：用明确原因代替裸退出码，跳过无意义的完整性校验
                    status = "failed"
                    error = get_progress()["abort_reason"] or "任务被自动停止"
                elif rc != 0:
                    status = "failed"
                    error = "rclone 退出码 %d，失败 %d 个文件，详见日志" % (rc, files_failed)
                # 运行后完整性校验：逐个比对源端文件是否在目标端存在且大小一致。
                # 「最新日期」模式只校验边界日及之后（+无日期文件）——边界日是否
                # 齐全正是这个模式要保证的事，所以不受 verify_after_run 开关影响；
                # 更早的日期本模式不负责，拿全量清单去比会把「故意没传的老文件」
                # 误判成校验失败。
                if mode == "recent":
                    verify_scope = (recent_plan or {}).get("scope") or {}
                    do_verify = bool(verify_scope) and not aborted
                else:
                    verify_scope = remote_files
                    do_verify = (not aborted and cfg_get("verify_after_run", "1") == "1"
                                 and bool(remote_files))
                if do_verify:
                    _, missing, mismatch = _compare_local(verify_scope, dst)
                    # 第一轮校验有异常 → 单流补下一遍再复查，最多一轮。
                    # 只补异常文件，不动已经校验通过的（避免重复下载几 TB）。
                    if (missing or mismatch) and not get_progress()["aborted"]:
                        targets = missing + mismatch
                        _set_progress(current_line="补齐 %d 个异常文件…" % len(targets))
                        _repair(src, dst, cfg_path, run_dir, targets, log_file)
                        _, missing, mismatch = _compare_local(verify_scope, dst)
                    bad = len(missing) + len(mismatch)
                    if bad:
                        verify_detail = "%d 个文件异常（缺失 %d / 大小不符 %d）" % (
                            bad, len(missing), len(mismatch))
                        if status == "success":
                            status = "failed"
                            error = "完整性校验未通过：" + verify_detail
                    else:
                        verify_detail = "%d 个文件全部存在且大小一致" % len(verify_scope)
                    with open(log_file, "a", encoding="utf-8") as vf:
                        vf.write("# verify: %s\n" % verify_detail)
                        for name in (missing + mismatch)[:50]:
                            vf.write("# verify-bad: %s\n" % name)
            bytes_total = get_progress()["total_bytes"]
        except Exception as e:
            status, error = "failed", str(e)
            try:
                with open(log_file, "a", encoding="utf-8") as ef:
                    ef.write("# ERROR: %s\n" % error)
            except OSError:
                pass
        finally:
            if cfg_path and os.path.exists(cfg_path):
                try:
                    os.remove(cfg_path)   # 清掉含混淆密码的临时 rclone 配置
                except OSError:
                    pass
            finished = timeutil.now_text()
            with get_db() as conn:
                conn.execute(
                    "UPDATE runs SET finished_at=?, status=?, files_new=?, files_skipped=?, "
                    "files_failed=?, bytes_transferred=?, error=? WHERE id=?",
                    (finished, status, get_progress()["files_new"], files_skipped,
                     get_progress()["files_failed"], bytes_total, error, run_id))
            # 成功时把进度补到 100%（采样线程为防误报停在 99）
            _set_progress(running=False, current_line="", eta="",
                          percent=100 if status == "success" else get_progress()["percent"],
                          speed=0)
            _proc = None
            notify.notify_run_finished(run_id=run_id, mode=mode, status=status, error=error,
                                       started=started, finished=finished,
                                       files_new=get_progress()["files_new"],
                                       files_failed=get_progress()["files_failed"],
                                       bytes_transferred=bytes_total,
                                       files_skipped=files_skipped,
                                       verify_detail=verify_detail)

    threading.Thread(target=worker, daemon=True).start()
    return True


def stop_run():
    global _proc
    if _proc and get_progress()["running"]:
        try:
            _proc.terminate()
        except Exception:
            pass
        return True
    return False
