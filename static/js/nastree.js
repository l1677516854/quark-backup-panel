/* NAS 目标目录选择器：浏览挂载进容器的 NAS 目录树、选中、新建子文件夹 */
window.Panel = window.Panel || {};
(function (P) {
  var T = P.nasTree = {};
  var selected = '';
  var current = '';

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function label(rel) { return rel ? rel : 'NAS 挂载根（留空，不建议）'; }

  function setSelected(rel) {
    selected = rel;
    var box = P.$('#nas-selected');
    if (box) box.textContent = label(rel);
  }

  function clearSel(tree) {
    P.$$('.tree-node', tree).forEach(function (n) { n.classList.remove('selected'); });
  }

  function note(data) {
    var box = P.$('#nas-note');
    if (!box) return;
    var parts = [];
    if (data.is_root) parts.push('建议往下选一个共享文件夹，不要直接把备份散在 NAS 根');
    if (data.hidden_count) parts.push('已隐藏 ' + data.hidden_count + ' 个系统目录');
    if (data.denied_count) parts.push('有 ' + data.denied_count +
      ' 个文件夹当前账号无权限，需先在 DSM 给 ' + (data.process_user || '套件用户') + ' 授权');
    if (!parts.length) {
      parts.push('共 ' + data.dirs.length + ' 个文件夹' +
        (data.file_count ? '、' + data.file_count + ' 个文件（不显示）' : ''));
    }
    box.textContent = parts.join(' · ');
  }

  async function render(rel) {
    current = rel;
    var tree = P.$('#nas-tree');
    var cur = P.$('#nas-current');
    if (!tree) return;
    tree.innerHTML = '<div class="tree-empty">加载中…</div>';
    var data;
    try { data = await P.get('/nas/dirs?path=' + encodeURIComponent(rel)); }
    catch (e) {
      var denied = /权限|Permission denied|Errno 13|403/.test(e.message);
      // 不再自动跳回挂载根：把原因和 DSM 授权步骤留在当前位置，方便照着改。
      tree.innerHTML = '';
      var err = document.createElement('div');
      err.className = 'tree-empty';
      err.style.textAlign = 'left';
      err.style.lineHeight = '1.8';
      // 后端返回里已含完整的最小授权步骤，这里别再写一套冲突的简版提示。
      err.innerHTML = '<b style="color:#c0392b">' +
        (denied ? '此目录没有读取权限' : '读取目录失败') + '</b><br>' +
        esc(e.message) +
        (denied ? '<br><br>改完 DSM 权限后点「↻ 刷新」。按最小授权只给目标目录读写时，' +
          '上级目录列不出来是正常的，用「直接输入路径」或下面「直达备份目标」即可，' +
          '不要为了能列目录就给整个共享开读写。' : '');
      tree.appendChild(err);
      var targetRel = (P.$('#cfg-target_rel') && P.$('#cfg-target_rel').value.trim()) || '';
      [
        { text: '直达备份目标' + (targetRel ? '：' + targetRel : ''), path: targetRel },
        { text: '↑ 返回上一级', path: current.split('/').slice(0, -1).join('/') },
        { text: '回到 NAS 挂载根', path: '' }
      ].forEach(function (item) {
        var b = document.createElement('div');
        b.className = 'tree-node';
        b.innerHTML = '<span class="tree-caret">↗</span><span class="tree-name">' +
          esc(item.text) + '</span>';
        b.onclick = function () { render(item.path); };
        tree.appendChild(b);
      });
      return;
    }
    if (cur) {
      cur.textContent = data.display + (data.writable ? '' : '  [只读]');
      cur.style.color = data.writable ? '' : '#c0392b';
    }
    note(data);
    tree.innerHTML = '';

    var here = document.createElement('div');
    here.className = 'tree-node' + (rel === selected ? ' selected' : '');
    here.innerHTML = '<span class="tree-caret">·</span><span class="tree-name">就用当前目录：' +
      esc(label(rel)) + '</span>';
    here.onclick = function () { clearSel(tree); here.classList.add('selected'); setSelected(rel); };
    tree.appendChild(here);

    if (!data.dirs.length) {
      var empty = document.createElement('div');
      empty.className = 'tree-empty';
      empty.textContent = '此目录下还没有子文件夹（文件 ' + data.file_count +
        ' 个）。可点上方「新建子文件夹」，或直接用当前目录。';
      tree.appendChild(empty);
      return;
    }
    data.dirs.forEach(function (d) {
      var childRel = rel ? rel + '/' + d.name : d.name;
      var locked = d.readable === false;
      var node = document.createElement('div');
      node.className = 'tree-node' + (childRel === selected ? ' selected' : '');
      node.innerHTML = '<span class="tree-caret">' + (locked ? '🔒' : '▶') + '</span>' +
        '<span class="tree-name">' + esc(d.name) +
        (locked ? ' <small style="color:#c0392b">无权限，需授权</small>'
                : (d.writable === false ? ' <small style="color:#c0392b">只读</small>' : '')) + '</span>';
      node.onclick = function () {
        if (locked) {
          P.toast('「' + d.name + '」当前无读取权限：控制面板 → 共享文件夹 → 权限 → ' +
            '系统内部用户 → 给 ' + (data.process_user || 'QuarkBackup') +
            ' 只勾「遍历 / 列出」（不要给写入）；目标子目录的读写在 File Station 里单独给。' +
            '授权后点「↻ 刷新」', 'error', 9000);
          return;
        }
        clearSel(tree);
        node.classList.add('selected');
        setSelected(childRel);
        render(childRel);
      };
      tree.appendChild(node);
    });
  }

  // 本部署按最小授权，只给这一层读写；上级和挂载根可能根本列不出来，
  // 所以打开选择器直接进目标目录，不再从没权限的挂载根开始逐级点。
  var DEFAULT_TARGET = 'backup/数据库备份';

  T.open = function () {
    var input = P.$('#cfg-target_rel');
    if (!input) return;
    selected = (input.value || '').trim().replace(/^\/+|\/+$/g, '');
    current = selected || DEFAULT_TARGET;
    P.showModal({
      title: '选择 NAS 目标目录',
      bodyHtml: '<p class="card-desc">这里列的是 <b>NAS 上的真实目录</b>：容器里的 <code id="nas-root-label"></code> 已挂载 NAS 共享文件夹的父目录。点文件夹进入下一级，「上一级」返回，选好后点「使用此目录」。' +
        '<b>只给目标目录授权时，上级目录可能列不出来</b>，直接用下面的「直接输入路径」进目标目录即可。</p>' +
        '<div class="inline-row" style="margin-bottom:8px">' +
          '<input class="input" id="nas-goto" value="' + esc(DEFAULT_TARGET) +
            '" placeholder="直接输入路径，如 backup/数据库备份">' +
          '<button class="btn btn-outline" id="nas-goto-ok">进入</button>' +
          '<button class="btn btn-link" id="nas-goto-pick">用当前备份目标</button>' +
        '</div>' +
        '<div class="inline-row" style="margin-bottom:8px">' +
          '<button class="btn btn-outline" id="nas-up">↑ 上一级</button>' +
          '<button class="btn btn-outline" id="nas-refresh">↻ 刷新</button>' +
          '<code id="nas-current" style="flex:1;font-size:12px;overflow:hidden;text-overflow:ellipsis"></code>' +
          '<button class="btn btn-outline" id="nas-new">＋ 新建子文件夹</button>' +
          '<button class="btn btn-outline" id="nas-access">权限自检</button>' +
        '</div>' +
        '<div class="inline-row" id="nas-new-row" hidden style="margin-bottom:8px">' +
          '<input class="input" id="nas-new-name" placeholder="新文件夹名称，如 U8每日备份">' +
          '<button class="btn btn-primary" id="nas-new-ok">创建</button>' +
        '</div>' +
        '<div class="tree-root" id="nas-tree"><div class="tree-empty">加载中…</div></div>' +
        '<p class="card-desc" id="nas-note"></p>' +
        '<p class="card-desc" id="nas-perm" hidden></p>' +
        '<p class="card-desc">当前选中：<code id="nas-selected"></code>（回填到设置里，记得点「保存设置」）</p>',
      buttons: [
        { label: '取消', cls: 'btn-ghost', onClick: P.closeModal },
        { label: '使用此目录', cls: 'btn-primary', onClick: function () {
            if (!selected && !window.confirm(
                '留空会把 14 个 .bak 直接散落在 NAS 共享文件夹父目录里，确定吗？')) return;
            input.value = selected;
            P.closeModal();
            P.toast('已填入 NAS 目标目录，记得点「保存设置」', 'success');
          } }
      ],
      onOpen: function () {
        var lbl = P.$('#nas-root-label');
        if (lbl) lbl.textContent = P.$('#desc-backup-root')
          ? P.$('#desc-backup-root').textContent : '/nas';
        setSelected(selected);
        P.$('#nas-up').onclick = function () {
          if (!current) { P.toast('已经在 NAS 挂载根', 'info'); return; }
          render(current.split('/').slice(0, -1).join('/'));
        };
        P.$('#nas-refresh').onclick = function () { render(current); };
        P.$('#nas-goto-ok').onclick = function () {
          var v = (P.$('#nas-goto').value || '').trim().replace(/^\/+|\/+$/g, '');
          if (!v) { P.toast('请填目标路径', 'error'); return; }
          render(v);
        };
        P.$('#nas-goto-pick').onclick = function () {
          var v = (P.$('#cfg-target_rel') && P.$('#cfg-target_rel').value.trim()) ||
                  DEFAULT_TARGET;
          P.$('#nas-goto').value = v;
          render(v);
        };
        P.$('#nas-access').onclick = async function () {
          var box = P.$('#nas-perm');
          box.hidden = false;
          box.textContent = '检查中…';
          try {
            var a = await P.get('/nas/access');
            var ok = [], bad = [];
            (a.shares || []).forEach(function (s) {
              (s.readable ? ok : bad).push(s.name + (s.writable ? '' : '（只读）'));
            });
            box.innerHTML = '<b>当前套件运行账号：<code>' + esc(a.process_user) +
              '</code>（uid ' + esc(a.uid) + '），挂载根 <code>' + esc(a.root) + '</code></b><br>' +
              '<b>备份目标：<code>' + esc(a.target_rel || '未设置') + '</code> → ' +
              esc(a.target_dir || '—') + '</b> ' +
              (a.target_writable ? '<span style="color:#1a6fee">可写，权限已够</span>'
                                 : '<span style="color:#c0392b">不可写，按下步授权</span>') + '<br>' +
              '可读共享：' + (ok.length ? esc(ok.join('、')) : '无') + '<br>' +
              '<span style="color:#c0392b">无权限共享：' + (bad.length ? esc(bad.join('、')) : '无') +
              '</span>（按最小授权，其他共享本来就不用给）<br>' +
              esc(a.hint || '') + (a.error ? '<br>' + esc(a.error) : '');
          } catch (e) { box.textContent = '权限自检失败：' + e.message; }
        };
        P.$('#nas-new').onclick = function () {
          var row = P.$('#nas-new-row');
          row.hidden = !row.hidden;
          if (!row.hidden) P.$('#nas-new-name').focus();
        };
        P.$('#nas-new-ok').onclick = async function () {
          var name = P.$('#nas-new-name').value.trim();
          if (!name) { P.toast('请填文件夹名称', 'error'); return; }
          try {
            var res = await P.post('/nas/mkdir', { path: current, name: name });
            P.toast('已创建：' + res.display, 'success');
            setSelected(res.path);
            await render(res.path);
          } catch (e) { P.toast(e.message, 'error', 7000); }
        };
        render(current);
      }
    });
  };

  document.addEventListener('DOMContentLoaded', function () {
    var btn = P.$('#btn-browse-nas');
    if (btn) btn.onclick = T.open;
  });
})(window.Panel);
