#!/bin/sh
# QuarkBackup 原生运行时：不依赖 Docker，直接拉起 OpenList + 面板两个进程。
# 由 scripts/start-stop-status 调用；也可手工执行 runtime.sh start|stop|status|log 排查。
# 身份：DSM 7 第三方套件以 package 用户运行，无需 root、不碰 docker.sock。
set -u

# 脚本位于 <套件根>/bin/runtime.sh。升级接口用 /bin/sh 直接调用时 DSM 不会
# 注入 SYNOPKG_PKGDEST，只靠旧默认值会指到不存在的路径，读不到 PID 文件，
# 重启就变成「检测旧进程还活着 → 跳过启动」，新代码始终不生效。
SELF_DIR="$(cd "$(dirname "$0")" 2>/dev/null && pwd)"
DEST="${SYNOPKG_PKGDEST:-$(dirname "$SELF_DIR")}"
[ -n "$DEST" ] || DEST="/var/packages/QuarkBackup/target"
VAR="$DEST/var"
LOG="$VAR/logs"
PROJ="$DEST/project"
ENV_FILE="$PROJ/.env"
PANEL_PORT=8600
OL_PORT=5244

mkdir -p "$VAR" "$LOG" "$VAR/openlist-data" "$VAR/panel-data" 2>/dev/null

# .env 由打包脚本生成，内容只有 KEY=VALUE 与注释，可安全 source
NAS_ROOT=/volume1
PASS=""
if [ -f "$ENV_FILE" ]; then
    . "$ENV_FILE"
    NAS_ROOT="${NAS_ROOT_PATH:-/volume1}"
    PASS="${OPENLIST_ADMIN_PASS:-}"
fi

case "$(uname -m)" in
    x86_64|amd64)            ARCH_DIR=amd64 ;;
    aarch64|arm64|armv8*)    ARCH_DIR=arm64 ;;
    armv7*|armv6*|arm)       ARCH_DIR=armv7 ;;
    *)                       ARCH_DIR="" ;;
esac

if [ -z "$ARCH_DIR" ] || [ ! -x "$DEST/bin/$ARCH_DIR/openlist" ]; then
    echo "不支持的 CPU 架构：$(uname -m)；本包未提供对应二进制" >&2
    exit 1
fi

BIN="$DEST/bin/$ARCH_DIR"
OL="$BIN/openlist"
RCLONE="$BIN/rclone"

# 优先用 DSM 自带 python3（3.8 / 3.10 均可，vendor 是纯 Python 包）；
# 若套件里附带了独立运行时则作为兜底。
if [ -x /usr/bin/python3 ]; then
    PY=/usr/bin/python3
elif command -v python3 >/dev/null 2>&1; then
    PY="$(command -v python3)"
elif [ -x "$DEST/python/$ARCH_DIR/bin/python3" ]; then
    PY="$DEST/python/$ARCH_DIR/bin/python3"
else
    PY=""
fi

http_ok() {
    if command -v wget >/dev/null 2>&1; then
        wget -q -T 2 -O /dev/null "$1" >/dev/null 2>&1 && return 0
    fi
    if command -v curl >/dev/null 2>&1; then
        curl -s --noproxy '*' -m 2 -o /dev/null "$1" >/dev/null 2>&1 && return 0
    fi
    # 有些 DSM 版本两者都没有，用 Python 标准库兜底
    if [ -n "$PY" ]; then
        "$PY" -c "import sys,urllib.request; urllib.request.urlopen(sys.argv[1],timeout=2)" \
            "$1" >/dev/null 2>&1 && return 0
    fi
    return 1
}

pid_alive() {
    [ -f "$1" ] && kill -0 "$(cat "$1" 2>/dev/null)" 2>/dev/null
}

stop_pid() {
    if pid_alive "$1"; then
        P="$(cat "$1" 2>/dev/null)"
        kill "$P" 2>/dev/null || true
        sleep 1
        kill -9 "$P" 2>/dev/null || true
    fi
    rm -f "$1"
}

start_openlist() {
    if http_ok "http://127.0.0.1:$OL_PORT/ping"; then
        echo "OpenList 已在运行" >> "$LOG/runtime.log"
        return 0
    fi
    if [ ! -x "$OL" ]; then
        echo "缺少 OpenList 二进制：$OL" >> "$LOG/runtime.log"
        return 1
    fi
    ( cd "$VAR/openlist-data" && \
      OPENLIST_ADMIN_PASSWORD="$PASS" nohup "$OL" server --data "$VAR/openlist-data" \
      >> "$LOG/openlist.log" 2>&1 & echo $! > "$VAR/openlist.pid" )
    echo "OpenList 启动中 (pid $(cat "$VAR/openlist.pid" 2>/dev/null))" >> "$LOG/runtime.log"
}

start_panel() {
    if http_ok "http://127.0.0.1:$PANEL_PORT/api/health"; then
        echo "面板已在运行" >> "$LOG/runtime.log"
        return 0
    fi
    if [ ! -x "$PY" ]; then
        echo "缺少 Python 运行时：$PY" >> "$LOG/runtime.log"
        return 1
    fi
    # 远程升级覆盖层：升级后的代码在可写的数据目录里，优先加载；
    # 没有升级包就用安装目录里的原版。两者都通过 --app-dir 明确指定。
    CODE="$VAR/panel-data/code"
    if [ -f "$CODE/app/main.py" ]; then
        USE_CODE="$CODE"
    else
        USE_CODE="$PROJ"
    fi
    echo "面板代码目录：$USE_CODE" >> "$LOG/runtime.log"
    ( cd "$VAR/panel-data" && \
      PYTHONPATH="$USE_CODE:$DEST/vendor" \
      CODE_DIR="$USE_CODE" \
      DATA_DIR="$VAR/panel-data" \
      UPGRADE_RUNTIME="$DEST/bin/runtime.sh" \
      BACKUP_ROOT="$NAS_ROOT" \
      OPENLIST_URL="http://127.0.0.1:$OL_PORT" \
      OPENLIST_ADMIN_PASS="$PASS" \
      RCLONE_BIN="$RCLONE" \
      PANEL_PORT="$PANEL_PORT" \
      nohup "$PY" -m uvicorn --app-dir "$USE_CODE" app.main:app \
        --host 0.0.0.0 --port "$PANEL_PORT" \
      >> "$LOG/panel.log" 2>&1 & echo $! > "$VAR/panel.pid" )
    echo "面板启动中 (pid $(cat "$VAR/panel.pid" 2>/dev/null))" >> "$LOG/runtime.log"
}

case "${1:-}" in
    start)
        echo "=== start $(date) arch=$ARCH_DIR ===" >> "$LOG/runtime.log"
        start_openlist
        # 等 OpenList 起来再起面板，避免面板首次自检误判
        i=0
        while [ "$i" -lt 15 ]; do
            http_ok "http://127.0.0.1:$OL_PORT/ping" && break
            sleep 1
            i=$((i + 1))
        done
        start_panel
        exit 0
        ;;
    restart-panel)
        # 远程升级接口异步调用：等 HTTP 响应发完再只重启面板，OpenList 不动。
        sleep 2
        echo "=== restart-panel $(date) ===" >> "$LOG/runtime.log"
        stop_pid "$VAR/panel.pid"
        # 兜底：PID 文件丢失或指向已退出的进程时，start_panel 会因为
        # /api/health 仍返回 200 而以为「面板已在运行」，新代码加载不上。
        # 按命令行特征清掉残留 uvicorn，最多再等 10 秒。
        i=0
        while http_ok "http://127.0.0.1:$PANEL_PORT/api/health" && [ "$i" -lt 10 ]; do
            pkill -f "app.main:app" 2>/dev/null || true
            sleep 1
            i=$((i + 1))
        done
        sleep 1
        start_panel
        exit 0
        ;;
    stop)
        echo "=== stop $(date) ===" >> "$LOG/runtime.log"
        stop_pid "$VAR/panel.pid"
        stop_pid "$VAR/openlist.pid"
        exit 0
        ;;
    status)
        if http_ok "http://127.0.0.1:$PANEL_PORT/api/health"; then
            exit 0
        fi
        exit 3
        ;;
    log)
        [ -f "$LOG/panel.log" ] && tail -60 "$LOG/panel.log"
        [ -f "$LOG/openlist.log" ] && tail -20 "$LOG/openlist.log"
        exit 0
        ;;
    *)
        echo "usage: $0 start|stop|status|log|restart-panel" >&2
        exit 1
        ;;
esac
