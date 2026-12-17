# -*- coding: utf-8 -*-
"""生成可上传到群晖 Container Manager 的项目包（zip）。

用法：python build_nas_package.py
产物：../quark-backup-panel-nas.zip
包内自带 .env（随机密码 + 默认绝对路径）、一页部署速查、预建的挂载目录。
"""
import hashlib
import os
import secrets
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(ROOT)
OUTPUT = os.path.join(PARENT, "quark-backup-panel-nas.zip")
PREFIX = "quark-backup-panel"

# 不进 NAS 项目包的东西：本机预览数据、缓存、本机专用启动器、打包器自身
SKIP_DIRS = {"data", "demo-backup", "__pycache__", ".git", ".workbuddy",
             "openlist-data", "panel-data", "dist", "build"}
SKIP_FILES = {"start_local.bat", "build_nas_package.py", ".env",
              "DEPLOY.txt", "*.pyc", "*.pyo", "*.db", "*.log"}
SKIP_SUFFIX = (".pyc", ".pyo", ".db", ".log")


def wanted(rel):
    parts = rel.replace("\\", "/").split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return False
    name = parts[-1]
    if name in SKIP_FILES or name.endswith(SKIP_SUFFIX):
        return False
    return True


def collect():
    out = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            full = os.path.join(base, f)
            rel = os.path.relpath(full, ROOT).replace("\\", "/")
            if wanted(rel):
                out.append((rel, full))
    return sorted(out)


DEPLOY = """夸克网盘 → NAS 备份面板｜群晖部署速查
========================================

适用：DSM 7.2+，已安装 Container Manager。全程图形界面，不用开 SSH。

【一、上传】
1. File Station 进入 /volume1/docker/
2. 上传本压缩包，右键「解压到此处」
3. 得到 /volume1/docker/quark-backup-panel/，该目录里要能直接看到
   docker-compose.yml（如果多套了一层文件夹，把内容移到上一层）
4. 确认目录里有 openlist-data 和 panel-data 两个文件夹；
   没有就手动新建 —— 群晖不会自动创建挂载目录，缺了会报 Bind mount failed

【二、改配置（一般不用改）】
用 File Station 的文本编辑器打开 .env（点开头是隐藏文件，看不到就在
File Station 设置里开启「显示隐藏文件」）：
  PROJECT_DIR         = /volume1/docker/quark-backup-panel  ← 解压位置不同就改这里
  NAS_ROOT_PATH       = /volume1                           ← 共享文件夹父目录
  OPENLIST_ADMIN_PASS = 打包时随机生成                      ← 想自己指定就改
包内 compose 的兜底密码和 .env 是同一个随机值，所以即使向导没读到 .env
也能正常启动；改密码时请同时改 .env 和 compose 里的默认值（或只改 .env 并重建）。

【三、建项目】
Container Manager → 项目 → 新增
  项目名称 : quark-backup
  路径     : /volume1/docker/quark-backup-panel
  来源     : 使用现有的 docker-compose.yml
  Web Station 入口 : 跳过
  勾选「创建后立即启动」→ 完成
首次会现场构建 panel 镜像并拉 OpenList 镜像，在「日志」页看进度，约几分钟。

【四、打开】
  http://<NAS的IP>:8600
  初始账号 admin / admin123456（首次登录强制改密）

【五、首次配置（全在页面里点）】
1. 备份设置 → 扫码登录夸克（手机夸克 App 扫一次）
2. 浏览网盘目录，选 u8bak
3. 浏览 NAS 目录 → 选共享文件夹（例如 测试）→ 选 夸克网盘备份
   → 使用此目录 → 保存设置
4. 通知设置填飞书机器人 webhook → 发一条测试消息
5. 仪表盘确认「NAS 目标目录」显示的是 /volume1 且可写 → 立即运行

【常见问题】
  Bind mount failed       : openlist-data / panel-data 没建，回第一步
  登录态异常 / 没有返回JSON: OpenList 容器没起，或 .env 密码与首次部署不一致
  看不到 NAS 共享文件夹    : NAS_ROOT_PATH 不对，或改完没在 Container Manager 里重新构建
  端口被占用              : 改 compose 里 8600 / 5244 左边的数字
  面板里别选 docker 共享   : 那是项目自己所在的位置

详细原理、排障与「已验证/待验证」清单见 README.md。
"""


def main():
    files = collect()
    required = ["docker-compose.yml", "Dockerfile", "requirements.txt",
                "app/main.py", "static/index.html", "README.md",
                ".env.example", "install_nas.sh", ".dockerignore"]
    names = {r for r, _ in files}
    missing = [r for r in required if r not in names]
    if missing:
        raise SystemExit("打包失败，缺少文件: %s" % missing)

    password = secrets.token_hex(12)
    env = ("# 本文件由打包脚本生成，Container Manager 建项目时会自动读取\n"
           "# 用 File Station 的文本编辑器修改，改完在项目里点「构建」生效\n"
           "PROJECT_DIR=/volume1/docker/quark-backup-panel\n"
           "NAS_ROOT_PATH=/volume1\n"
           "OPENLIST_ADMIN_PASS=%s\n" % password)

    with zipfile.ZipFile(OUTPUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for rel, full in files:
            if rel == "docker-compose.yml":
                # 兜底密码也换成随机值，避免包里带一个公开的固定密码；
                # .env 与 compose 默认值保持一致，向导读不读 .env 都能起。
                text = open(full, encoding="utf-8").read().replace(
                    "qbp-local-2026", password)
                z.writestr(PREFIX + "/" + rel, text)
            else:
                z.write(full, PREFIX + "/" + rel)
        z.writestr(PREFIX + "/.env", env)
        z.writestr(PREFIX + "/DEPLOY.txt", DEPLOY)
        # 目录条目 + 占位文件，保证解压后两个挂载目录真实存在
        for d in ("openlist-data", "panel-data"):
            z.writestr(PREFIX + "/" + d + "/.gitkeep", "")

    sha = hashlib.sha256(open(OUTPUT, "rb").read()).hexdigest()
    size = os.path.getsize(OUTPUT)
    print("产物: %s" % OUTPUT)
    print("大小: %.1f KB" % (size / 1024.0))
    print("SHA256: %s" % sha)
    print("包内文件数: %d + .env + DEPLOY.txt + 2 个占位目录" % len(files))
    print("OpenList 管理密码: %s （只在 .env 里，建议部署后自行修改）" % password)
    print("\n包内清单:")
    for rel, _ in files:
        print("  " + rel)


if __name__ == "__main__":
    main()
