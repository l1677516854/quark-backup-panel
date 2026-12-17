/* 发布程序前端请求封装 */
window.Pub = window.Pub || {};
(function (P) {
  // 常见坑：直接双击 index.html 打开时页面是 file:// 协议，
  // fetch('/api/...') 会解析成 file:///api/... 并抛 TypeError: Failed to fetch，
  // 用户只看到一句英文，不知道是「服务没启动」还是「打开方式不对」。
  // 这里统一换成能照着做的中文提示。
  function friendlyError(err) {
    if (location.protocol === 'file:') {
      return new Error(
        '打开方式不对：当前是双击文件打开（file://）。\n' +
        '请双击 start_publisher.bat 启动发布程序，然后在浏览器访问 http://127.0.0.1:8610');
    }
    var msg = (err && err.message) || String(err);
    if (/Failed to fetch|NetworkError|Load failed/i.test(msg)) {
      return new Error(
        '连不上本机发布程序（http://127.0.0.1:8610）。\n' +
        '可能原因：① 发布程序没在运行 —— 双击 start_publisher.bat；' +
        '② 上次的窗口已关闭，服务随之退出 —— 重新启动后再访问；' +
        '③ 端口被占用 —— 关掉旧的 python 进程再启动。');
    }
    return err;
  }

  P.api = async function (path, body) {
    var opt = { method: 'GET', headers: {} };
    if (body !== undefined) {
      opt.method = 'POST';
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body);
    }
    var resp;
    try {
      resp = await fetch(path, opt);
    } catch (e) {
      throw friendlyError(e);
    }
    var data;
    try { data = await resp.json(); } catch (e) { data = {}; }
    if (!resp.ok || data.error) {
      throw new Error(data.error || ('请求失败 HTTP ' + resp.status));
    }
    return data;
  };
  P.get = function (path) { return P.api(path); };
  P.post = function (path, body) { return P.api(path, body || {}); };
})(window.Pub);
