# -*- coding: utf-8 -*-
"""发布程序入口：双击 start_publisher.bat 后自动打开本机管理页面。"""
import os
import sys
import threading
import webbrowser
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import config_store
from handlers import Handler

PORT = int(os.getenv("PUBLISHER_PORT", "8610"))


def main():
    config_store.ensure_dist()
    url = "http://127.0.0.1:%d" % PORT
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print("=" * 60)
    print("  Quark Backup Panel - Publisher")
    print("  Open in browser: %s" % url)
    print("  Local project  : %s" % config_store.PROJECT_ROOT)
    print("  Press Ctrl+C to stop.")
    print("=" * 60)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Publisher stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
