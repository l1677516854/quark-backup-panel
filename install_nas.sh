#!/bin/sh
# 在 NAS（群晖 DSM）上执行：把整个目录拷过去后运行本脚本。
# 用法：sh install_nas.sh
set -eu

cd "$(dirname "$0")"
echo "=== 网盘备份面板 部署脚本 ==="

# 1. 检查容器运行时
if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: 找不到 docker，请先在 DSM 套件中心安装 Container Manager" >&2
  exit 1
fi
if docker compose version >/dev/null 2>&1; then
  COMPOSE="docker compose"
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE="docker-compose"
else
  echo "ERROR: 找不到 docker compose / docker-compose" >&2
  exit 1
fi

# 2. 生成 .env
if [ ! -f .env ]; then
  if command -v openssl >/dev/null 2>&1; then
    PASS="$(openssl rand -hex 12)"
  else
    PASS="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n' | cut -c1-24)"
  fi
  NAS_ROOT="${NAS_ROOT_PATH:-/volume1}"
  PROJ_DIR="$(pwd)"
  printf 'PROJECT_DIR=%s\nNAS_ROOT_PATH=%s\nOPENLIST_ADMIN_PASS=%s\n' \
    "$PROJ_DIR" "$NAS_ROOT" "$PASS" > .env
  echo "已生成 .env（OpenList 密码为随机值，请保管 .env）"
  echo "  PROJECT_DIR=$PROJ_DIR"
  echo "  NAS_ROOT_PATH=$NAS_ROOT"
fi
. ./.env

# 兼容早期只写 NAS_BACKUP_PATH 的 .env：不猜路径，明确要求改
if [ -z "${NAS_ROOT_PATH:-}" ]; then
  echo "ERROR: .env 里没有 NAS_ROOT_PATH（旧变量 NAS_BACKUP_PATH 已废弃）。" >&2
  echo "       请加一行，例如 NAS_ROOT_PATH=/volume1 ，再重新运行本脚本。" >&2
  exit 1
fi
if [ ! -d "$NAS_ROOT_PATH" ]; then
  echo "ERROR: NAS_ROOT_PATH=$NAS_ROOT_PATH 在 NAS 上不存在。" >&2
  echo "       请在 DSM「共享文件夹」里核对真实路径（一般为 /volume1）。" >&2
  exit 1
fi
# Container Manager 不自动创建 volumes 目录，这里先建好
PROJECT_DIR="${PROJECT_DIR:-$(pwd)}"
mkdir -p "$PROJECT_DIR/openlist-data" "$PROJECT_DIR/panel-data"
# 显式导出，避免个别 compose/Container Manager 版本不自动读取 .env
export PROJECT_DIR NAS_ROOT_PATH OPENLIST_ADMIN_PASS
echo "项目目录:   $PROJECT_DIR"
echo "NAS 目录根: $NAS_ROOT_PATH  ->  容器内 /nas"

# 3. 启动
echo "构建并启动容器…"
$COMPOSE up -d --build

# 4. 等 OpenList 就绪
echo "等待 OpenList 就绪…"
i=0
while [ "$i" -lt 60 ]; do
  if docker exec quark-openlist wget -q --spider http://127.0.0.1:5244/ping >/dev/null 2>&1; then
    echo "OpenList 已就绪"; break
  fi
  i=$((i + 1)); sleep 2
done

# 5. 校验管理密码
# 新版镜像由 compose 的 OPENLIST_ADMIN_PASSWORD 在「首次创建数据目录」时生成 admin，
# 不再用 ./openlist admin set（数据目录已存在时该命令不会生效，旧路径 /opt/alist 也已废弃）。
echo "校验 OpenList 管理密码…"
if command -v curl >/dev/null 2>&1 && \
   curl -s --noproxy '*' -m 5 -X POST http://127.0.0.1:5244/api/auth/login \
     -H "Content-Type: application/json" \
     -d "{\"username\":\"admin\",\"password\":\"$OPENLIST_ADMIN_PASS\"}" 2>/dev/null \
     | grep -q '"code":200'; then
  echo "管理密码校验通过"
else
  echo "WARN: 管理密码校验失败。若 openlist-data 不是首次创建，密码不会随 .env 变更自动更新。" >&2
  echo "      请确认 .env 的 OPENLIST_ADMIN_PASS 与首次部署时一致，或清空 openlist-data 后重新部署（会丢挂载）。" >&2
fi

# 6. 重启面板，确保它用新密码连 WebDAV
$COMPOSE restart panel >/dev/null 2>&1 || true
sleep 3

echo ""
echo "=== 部署完成 ==="
echo "管理面板:  http://<NAS的IP>:8600"
echo "初始账号:  admin / admin123456 （首次登录会强制改密）"
echo "挂载底座:  http://<NAS的IP>:5244 （admin / .env 里的 OPENLIST_ADMIN_PASS）"
echo ""
echo "下一步（在面板里做，不用敲命令）："
echo "  1. 备份设置 → 扫码登录夸克（手机夸克 App 扫一次，凭证自动获取并写入挂载）"
echo "  2. 备份设置 → 浏览网盘目录选 u8bak；点「浏览 NAS 目录」选备份目标"
echo "     （能看到 NAS 上所有共享文件夹，例如 测试/夸克网盘备份）"
echo "  3. 通知设置 → 填飞书/钉钉机器人 webhook → 发一条测试消息"
echo "  4. 仪表盘 → 确认「NAS 目标目录」显示的是 $NAS_ROOT_PATH 且可写 → 立即运行"
echo ""
echo "查看日志: $COMPOSE logs -f panel"
