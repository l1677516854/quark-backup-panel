/* 页面切换与初始化 */
window.Panel = window.Panel || {};
(function (P) {
  var A = P.app = {};
  var initialized = false;
  var current = 'dashboard';

  A.switchPage = function (name) {
    current = name;
    P.$$('.nav-item').forEach(function (b) { b.classList.toggle('active', b.dataset.page === name); });
    P.$$('.page').forEach(function (s) { s.hidden = s.id !== 'page-' + name; });
    if (name === 'dashboard') P.dashboard.load();
    if (name === 'settings') P.settings.load();
    if (name === 'history') P.history.load();
    if (name === 'upgrade') P.upgrade.load();
  };

  A.init = async function () {
    if (initialized) return;
    initialized = true;
    P.onUnauthorized = function () { P.login.showLogin(); };
    try {
      var me = await P.get('/auth/me');
      P.$('#current-user').textContent = me.username;
      if (me.must_change) P.login.openChangePassword(true);
    } catch (e) { P.clearToken(); P.login.showLogin(); return; }
    await P.settings.load();
    await P.dashboard.load();
    A.switchPage('dashboard');
    setInterval(function () {
      if (current === 'dashboard') P.dashboard.tick();
    }, 3000);
    setInterval(function () {
      if (current === 'dashboard') P.dashboard.load();
      if (current === 'history') P.history.load();
    }, 60000);
  };

  document.addEventListener('DOMContentLoaded', function () {
    P.$$('.nav-item').forEach(function (btn) {
      btn.onclick = function () { A.switchPage(btn.dataset.page); };
    });
    if (P.getToken()) {
      P.login.showApp();
      A.init();
    } else {
      P.login.showLogin();
    }
  });
})(window.Panel);
