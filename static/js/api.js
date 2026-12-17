/* 请求封装与令牌管理 */
window.Panel = window.Panel || {};
(function (P) {
  var TOKEN_KEY = 'qbp_token';

  P.getToken = function () { return localStorage.getItem(TOKEN_KEY) || ''; };
  P.setToken = function (t) { localStorage.setItem(TOKEN_KEY, t); };
  P.clearToken = function () { localStorage.removeItem(TOKEN_KEY); };

  P.onUnauthorized = function () { location.reload(); };

  P.api = async function (path, options) {
    options = options || {};
    var headers = Object.assign({}, options.headers || {});
    var token = P.getToken();
    if (token) headers['Authorization'] = 'Bearer ' + token;
    if (options.body && typeof options.body !== 'string') {
      headers['Content-Type'] = 'application/json';
      options.body = JSON.stringify(options.body);
    }
    var resp;
    try {
      resp = await fetch('/api' + path, {
        method: options.method || 'GET',
        headers: headers,
        body: options.body
      });
    } catch (e) {
      throw new Error('无法连接面板服务：' + e.message);
    }
    var data = null;
    try { data = await resp.json(); } catch (e) { data = {}; }
    if (resp.status === 401) {
      P.clearToken();
      P.onUnauthorized();
      throw new Error('登录已过期，请重新登录');
    }
    if (!resp.ok) {
      var msg = (data && (data.detail || data.message)) || ('请求失败 HTTP ' + resp.status);
      throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
    }
    return data;
  };

  P.get = function (path) { return P.api(path); };
  P.post = function (path, body) { return P.api(path, { method: 'POST', body: body || {} }); };
})(window.Panel);
