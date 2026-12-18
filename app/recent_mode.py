# -*- coding: utf-8 -*-
"""「最新日期」同步模式的规划逻辑（纯函数，不碰网络、不碰进程）

需求（2026-12-18 林工）：
  按备份日期比对：取本地库里已存在文件的最新日期作为基准日，
  只补基准日当天及其后缺失的文件（基准日缺/大小不符的一并补齐），
  早于基准日的日期本模式不处理（那是增量/全量的职责）。

备份日期怎么定：
  1. 先看文件所在**目录名**，取最深一层带日期的目录：
     database_bak/ipguard/BAK_20261216081600/... → 2026-12-16
     （该目录里 OCULAR3_DATA.20260801.MDF 这类文件名日期是数据日期，
       不是备份批次日期，不能当备份日期用）
  2. 目录名里没有日期，再看**文件名**：
     database_bak/UFDATA_002_2021_20261216.bak → 2026-12-16
     database_bak/U9CTEST2_DOCUMENT20261216.bak → 2026-12-16
  3. 两者都没有（如 cleanup_backup.log）→ 无日期，每次都比对（缺就补）

日期识别支持：
  - 连续 8 位 YYYYMMDD，或 14 位 YYYYMMDDHHMMSS（如 BAK_20261216081600）
  - 带分隔符的 2026-12-16 / 2026_12_16 / 2026.12.16
  - 前后不能紧挨其它数字（避免把 202410 这种年月、长数字串误判成日期）
  - 必须是真实存在的日期（20261340 这类非法日期不算）
"""
import datetime
import os
import re

# 8 位（或后面紧跟 6 位时分秒的 14 位）连续数字日期
_DATE_BASIC = re.compile(
    r"(?<!\d)(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?:\d{6})?(?!\d)")
# 带分隔符：2026-12-16、2026_12_16、2026.12.16（避免吃掉版本号，只认 20xx 年）
_DATE_SEP = re.compile(
    r"(?<!\d)(20\d{2})[-_.](0[1-9]|1[0-2])[-_.](0[1-9]|[12]\d|3[01])(?!\d)")


def _mk_date(y, m, d):
    try:
        return datetime.date(int(y), int(m), int(d))
    except ValueError:
        return None


def date_from_component(name):
    """从单个目录名/文件名里提取日期，取不到返回 None"""
    for rx in (_DATE_SEP, _DATE_BASIC):
        for m in rx.finditer(name or ""):
            d = _mk_date(m.group(1), m.group(2), m.group(3))
            if d:
                return d
    return None


def extract_date(rel_path):
    """提取一个文件的备份日期（datetime.date 或 None）

    目录优先（从最深一层往上找），目录都没有日期时才看文件名。
    """
    parts = [p for p in (rel_path or "").replace("\\", "/").split("/") if p]
    if not parts:
        return None
    dirs, fname = parts[:-1], parts[-1]
    for comp in reversed(dirs):
        d = date_from_component(comp)
        if d:
            return d
    return date_from_component(fname)


def _local_state(dst, rel, size):
    """本地目标端文件状态：'ok' / 'missing' / 'mismatch'"""
    path = os.path.join(dst, rel)
    if not os.path.exists(path):
        return "missing"
    try:
        if size >= 0 and os.path.getsize(path) != size:
            return "mismatch"
    except OSError:
        return "missing"
    return "ok"


def build_plan(remote, dst):
    """根据源端文件清单与本地目标目录，算出本次「最新日期」模式要做什么

    参数:
      remote: {相对路径: 字节数}（_list_remote 的结果，已过滤 0 字节）
      dst:    本地目标目录（NAS 备份根的绝对路径）

    返回 dict:
      max_date          云盘里最新的备份日期 date（可能为 None）
      local_date        本地已有的最新备份日期 date（可能为 None，表示库里为空）
      boundary_complete 边界日（local_date 当天）传输前是否已齐全（None=库里为空）
      to_fetch          本次需要下载的相对路径列表
      fetch_bytes       本次需要下载的字节数合计
      scope             校验范围 {相对路径: 字节数}（边界日及之后 + 无日期文件）
      scope_ok          校验范围内本地已一致的文件数
      boundary_total    边界日文件总数
      boundary_missing  边界日缺失/不符的文件数（传输前）
      older_missing     早于边界日、本地缺失/不符的文件数（本模式不处理，只报告）
    """
    remote = remote or {}
    dated = {}
    for rel in remote:
        dated[rel] = extract_date(rel)

    all_dates = [d for d in dated.values() if d]
    max_date = max(all_dates) if all_dates else None

    local_dates = [d for rel, d in dated.items()
                   if d and os.path.exists(os.path.join(dst, rel))]
    local_date = max(local_dates) if local_dates else None

    scope = {}
    to_fetch = []
    scope_ok = 0
    older_missing = 0
    boundary_total = 0
    boundary_missing = 0

    for rel, size in remote.items():
        d = dated[rel]
        state = _local_state(dst, rel, size)
        if local_date is not None and d is not None and d < local_date:
            if state != "ok":
                older_missing += 1
            continue
        scope[rel] = size
        if d is not None and local_date is not None and d == local_date:
            boundary_total += 1
            if state != "ok":
                boundary_missing += 1
        if state == "ok":
            scope_ok += 1
        else:
            to_fetch.append(rel)

    # 边界日「传输前」是否齐全：本地有这一天、且这一天所有文件都 ok
    boundary_complete = None
    if local_date is not None:
        boundary_complete = (boundary_total > 0 and boundary_missing == 0)

    # 排序只为让日志好读：按 (日期, 路径) 排，无日期的排最前
    to_fetch.sort(key=lambda r: (dated.get(r) or datetime.date.min, r))

    fetch_bytes = sum(max(0, remote[r]) for r in to_fetch)
    return {
        "max_date": max_date,
        "local_date": local_date,
        "boundary_complete": boundary_complete,
        "to_fetch": to_fetch,
        "fetch_bytes": fetch_bytes,
        "scope": scope,
        "scope_ok": scope_ok,
        "boundary_total": boundary_total,
        "boundary_missing": boundary_missing,
        "older_missing": older_missing,
    }


def dates_in(rel_paths):
    """给一组路径，返回按日期分组的统计 {date|None: 个数}（写日志用）"""
    out = {}
    for rel in rel_paths:
        d = extract_date(rel)
        out[d] = out.get(d, 0) + 1
    return out


def summarize(plan):
    """把规划结果整理成几行中文说明，直接写进运行日志"""
    fmt = lambda d: d.strftime("%Y-%m-%d") if d else "无"
    lines = []
    lines.append("云盘最新日期 %s / 本地最新日期 %s"
                 % (fmt(plan.get("max_date")), fmt(plan.get("local_date"))))
    to_fetch = plan.get("to_fetch") or []
    by_date = dates_in(to_fetch)
    day_text = "、".join(
        "%s(%d)" % (fmt(d), n) for d, n in
        sorted(by_date.items(), key=lambda kv: (kv[0] or datetime.date.min)))
    if plan.get("local_date") is None:
        lines.append("本地库里还没有任何带日期的文件，本次按缺失全量补传")
    elif plan.get("boundary_complete"):
        lines.append("边界日 %s 传输前已齐全（%d 个文件）"
                     % (fmt(plan["local_date"]), plan.get("boundary_total", 0)))
    else:
        lines.append("边界日 %s 不完整（缺/大小不符 %d 个，共 %d 个），本次一并补齐"
                     % (fmt(plan["local_date"]), plan.get("boundary_missing", 0),
                        plan.get("boundary_total", 0)))
    if to_fetch:
        lines.append("需下载 %d 个文件，共 %.2f GB；按日期：%s"
                     % (len(to_fetch), plan.get("fetch_bytes", 0) / 1024 ** 3, day_text))
    else:
        lines.append("没有需要下载的文件（边界日及以后都已齐全）")
    if plan.get("older_missing"):
        lines.append("另有 %d 个早于 %s 的文件本地缺失/不符，本模式不处理（需要时用增量或全量）"
                     % (plan["older_missing"], fmt(plan.get("local_date"))))
    return lines
