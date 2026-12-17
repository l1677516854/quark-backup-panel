#!/bin/sh
# 可选诊断工具（SSH 里执行）：
#   sh /var/packages/QuarkBackup/target/bin/quarkbackup-ctl.sh
# 只做只读检查，不启动/停止/修改任何东西。
DEST="${SYNOPKG_PKGDEST:-/var/packages/QuarkBackup/target}"
echo "=== 夸克网盘备份 · 状态检查 ==="
echo "套件目录   : $DEST"
echo "项目目录   : $DEST/project"
if [ -f "$DEST/project/docker-compose.yml" ]; then
    echo "项目文件   : 已安装"
else
    echo "项目文件   : 缺失（套件可能未正确安装）"
fi
if [ -f "$DEST/project/.env" ]; then
    echo ".env       : 已生成"
else
    echo ".env       : 缺失"
fi
if wget -q -T 2 -O /dev/null http://127.0.0.1:8600/api/health >/dev/null 2>&1; then
    echo "管理面板   : 已就绪 (http://127.0.0.1:8600)"
else
    echo "管理面板   : 未就绪 —— 容器尚未启动"
    echo "             请用 Container Manager「项目」导入 $DEST/project，"
    echo "             或在 SSH 里执行: cd $DEST/project && sh install_nas.sh"
fi
if command -v docker >/dev/null 2>&1; then
    echo "Docker     : 已安装"
    docker ps --format '  {{.Names}}\t{{.Status}}' 2>/dev/null | grep -i quark || echo "  未发现 quark 相关容器"
else
    echo "Docker     : 未安装（请先在套件中心装 Container Manager）"
fi
echo "状态文件   : $DEST/var/panel-status.txt"
