/* 登录 / 改密 / 退出 */
window.Panel = window.Panel || {};
(function (P) {
  var L = P.login = {};

  L.showLogin = function () {
    P.$('#login-view').hidden = false;
    P.$('#app-view').hidden = true;
  };

  L.showApp = function () {
    P.$('#login-view').hidden = true;
    P.$('#app-view').hidden = false;
  };

  L.openChangePassword = function (force) {
    var body = '<label class="field-label">原密码</label><input class="input" id="cp-old" type="password">' +
               '<label class="field-label">新密码（至少 8 位）</label><input class="input" id="cp-new" type="password">' +
               '<div id="cp-error" class="form-error" hidden></div>' +
               (force ? '<p class="card-desc">首次登录必须修改默认密码后才能使用面板。</p>' : '');
    var buttons = [];
    if (!force) buttons.push({ label: '取消', cls: 'btn-ghost', onClick: P.closeModal });
    buttons.push({
      label: '保存', cls: 'btn-primary', onClick: async function () {
        var err = P.$('#cp-error');
        try {
          await P.post('/auth/change-password', {
            old_password: P.$('#cp-old').value,
            new_password: P.$('#cp-new').value
          });
          P.closeModal();
          P.toast('密码已修改', 'success');
        } catch (e) {
          err.textContent = e.message; err.hidden = false;
        }
      }
    });
    P.showModal({ title: '修改管理员密码', bodyHtml: body, buttons: buttons });
  };

  document.addEventListener('DOMContentLoaded', function () {
    P.$('#form-login').addEventListener('submit', async function (e) {
      e.preventDefault();
      var err = P.$('#login-error');
      err.hidden = true;
      try {
        var data = await P.api('/auth/login', {
          method: 'POST',
          body: { username: P.$('#login-user').value, password: P.$('#login-pass').value },
          skipAuth: true
        });
        P.setToken(data.token);
        P.$('#current-user').textContent = data.username;
        L.showApp();
        if (P.app && P.app.init) await P.app.init();
        if (data.must_change) L.openChangePassword(true);
      } catch (ex) {
        err.textContent = ex.message; err.hidden = false;
      }
    });

    P.$('#btn-change-pwd').onclick = function () { L.openChangePassword(false); };
    P.$('#btn-logout').onclick = async function () {
      try { await P.post('/auth/logout', {}); } catch (e) { /* 忽略 */ }
      P.clearToken();
      L.showLogin();
    };
  });
})(window.Panel);
