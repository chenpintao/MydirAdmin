/* MydirAdmin 管理端脚本（ES5，兼容 Chrome 99 / 华为平板 WebView） */
(function () {
  "use strict";

  function $(id) { return document.getElementById(id); }

  // 管理页既可直接访问 :8050，也挂在平台域名的 /mydir/ 下（同源才允许 WebView 跳转），
  // 因此所有接口地址都要带上这个前缀，否则会打到平台代理导致“离线”。
  var BASE = (window.location.pathname || "").indexOf("/mydir") === 0 ? "/mydir" : "";

  function api(url, body) {
    return fetch(BASE + url, {
      method: body ? "POST" : "GET",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      body: body ? JSON.stringify(body) : null
    }).then(function (res) {
      if (res.status === 401) {
        window.location.href = BASE + "/login";
        throw new Error("未登录");
      }
      return res.json();
    });
  }

  var toastTimer = null;
  function toast(message) {
    var box = $("toast");
    if (!box) return;
    box.textContent = message;
    box.className = "toast show";
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { box.className = "toast"; }, 2200);
  }

  function renderAddresses(info) {
    var box = $("addresses");
    box.innerHTML = "";
    var list = info.urls || [];
    for (var i = 0; i < list.length; i++) {
      var row = document.createElement("div");
      row.className = "addr-item";
      var mode = document.createElement("span");
      mode.className = "addr-mode";
      mode.textContent = list[i].mode;
      var url = document.createElement("a");
      url.className = "addr-url addr-link";
      url.href = list[i].url;
      url.target = "_blank";
      url.rel = "noopener noreferrer";
      url.textContent = list[i].url;
      row.appendChild(mode);
      row.appendChild(url);
      box.appendChild(row);
    }
    $("config-path").textContent = info.config_path || "—";
    $("config-mtime").textContent = info.config_mtime || "—";
  }

  function renderStatus(info) {
    renderAddresses(info);
    var link = $("inject-url");
    if (link) {
      var target = info.inject_url || "#";
      link.href = target;
      link.textContent = target;
    }
  }

  function refreshStatus() {
    return api("/api/status").then(renderStatus);
  }

  function fillForm(data) {
    $("enable").checked = !!data.enable;
    $("topic_name").value = data.topic_name || "";
    $("col_name").value = data.col_name || "";
    $("page_title").value = data.page_title || "";
    $("link_url").value = data.link_url || "";
    $("content_text").value = data.content_text || "";
    updatePreview();
  }

  function updatePreview() {
    var topic = ($("topic_name").value || "我的").trim();
    var col = ($("col_name").value || "管理").trim();
    var title = ($("page_title").value || "管理页面").trim();
    $("preview-text").textContent = topic + " › " + col + " › " + title;
  }

  function collectForm() {
    return {
      enable: $("enable").checked,
      topic_name: $("topic_name").value,
      col_name: $("col_name").value,
      page_title: $("page_title").value,
      link_url: $("link_url").value,
      content_text: $("content_text").value
    };
  }

  function loadConfig() {
    api("/api/inject").then(function (res) {
      if (res.ok) fillForm(res.data);
      else toast(res.error || "读取配置失败");
    });
  }

  function loadNetwork() {
    api("/api/network").then(function (res) {
      if (!res.ok) {
        toast(res.error || "读取白名单失败");
        return;
      }
      var hosts = res.ip_hosts || [];
      $("ip_hosts").value = hosts.join("\n");
      var targets = res.ip_host_targets || {};
      var lines = [];
      for (var ip in targets) {
        if (Object.prototype.hasOwnProperty.call(targets, ip)) {
          lines.push(ip + "=" + targets[ip]);
        }
      }
      $("ip_host_targets").value = lines.join("\n");
    }, function (err) {
      toast("读取白名单失败：" + (err && err.message ? err.message : "网络错误"));
    });
  }

  function saveNetwork() {
    var hosts = ($("ip_hosts").value || "").split(/[\s,;]+/);
    var cleaned = [];
    for (var i = 0; i < hosts.length; i++) {
      var ip = hosts[i].trim();
      if (ip && cleaned.indexOf(ip) < 0) cleaned.push(ip);
    }
    var targets = {};
    var raw = ($("ip_host_targets").value || "").split(/\n/);
    for (var j = 0; j < raw.length; j++) {
      var line = raw[j].trim();
      if (!line) continue;
      var at = line.indexOf("=");
      if (at < 0) { toast("转发目标格式错误：" + line); return; }
      var key = line.slice(0, at).trim();
      var value = line.slice(at + 1).trim();
      if (key && value) targets[key] = value;
    }
    var btn = $("btn-network-save");
    btn.disabled = true;
    $("network-state").textContent = "保存中…";
    api("/api/network", { ip_hosts: cleaned, ip_host_targets: targets }).then(function (res) {
      btn.disabled = false;
      $("network-state").textContent = "";
      if (res.ok) {
        toast("IP 白名单已保存");
        loadNetwork();
      } else {
        toast(res.error || "保存失败");
      }
    }, function (err) {
      btn.disabled = false;
      $("network-state").textContent = "";
      toast("保存失败：" + (err && err.message ? err.message : "网络错误"));
    });
  }

  function save() {
    var btn = $("btn-save");
    btn.disabled = true;
    $("save-state").textContent = "保存中…";
    api("/api/inject", collectForm()).then(function (res) {
      btn.disabled = false;
      if (res.ok) {
        $("save-state").textContent = "";
        toast("已保存，平板刷新页面后生效");
        fillForm(res.data);
        refreshStatus();
      } else {
        $("save-state").textContent = "";
        toast(res.error || "保存失败");
      }
    }, function (err) {
      btn.disabled = false;
      $("save-state").textContent = "";
      toast("保存失败：" + (err && err.message ? err.message : "网络错误"));
    });
  }

  function reset() {
    if (!window.confirm("恢复默认注入内容？已保存的栏目名、标题、链接会被覆盖。")) return;
    api("/api/reset", {}).then(function (res) {
      if (res.ok) {
        fillForm(res.data);
        refreshStatus();
        toast("已恢复默认");
      } else {
        toast(res.error || "恢复失败");
      }
    });
  }

  function changePassword() {
    var old = $("pwd_old").value;
    var next = $("pwd_new").value;
    var confirmPwd = $("pwd_confirm").value;
    if (!next || next.length < 2) { toast("新密码需为 2-32 位"); return; }
    if (next !== confirmPwd) { toast("两次输入的新密码不一致"); return; }
    var btn = $("btn-pwd");
    btn.disabled = true;
    api("/api/password", { old: old, new: next }).then(function (res) {
      btn.disabled = false;
      if (res.ok) {
        $("pwd_old").value = "";
        $("pwd_new").value = "";
        $("pwd_confirm").value = "";
        toast("密码已更新");
      } else {
        toast(res.error || "修改失败");
      }
    }, function (err) {
      btn.disabled = false;
      toast("修改失败：" + (err && err.message ? err.message : "网络错误"));
    });
  }

  var showFullToken = false;

  function maskToken(token) {
    if (!token) return "";
    if (token.length <= 24) {
      return token.slice(0, 6) + "..." + token.slice(-4);
    }
    return token.slice(0, 12) + "..." + token.slice(-10);
  }

  function selectText(el) {
    if (!window.getSelection || !document.createRange) return;
    var range = document.createRange();
    range.selectNodeContents(el);
    var sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }

  function renderTokens(items) {
    var box = $("token-list");
    box.innerHTML = "";
    $("token-count").textContent = String(items.length);
    if (!items.length) {
      var empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "暂无记录";
      box.appendChild(empty);
      return;
    }
    for (var i = 0; i < items.length; i++) {
      var item = items[i];
      var row = document.createElement("div");
      row.className = "token-row";

      var head = document.createElement("div");
      head.className = "token-head";
      var ip = document.createElement("span");
      ip.className = "token-ip";
      ip.textContent = item.ip || "未知 IP";
      var meta = document.createElement("span");
      meta.className = "token-meta";
      meta.textContent = (item.last || "") + " · " + (item.count || 1) + " 次";
      head.appendChild(ip);
      head.appendChild(meta);

      var token = document.createElement("div");
      token.className = "token-value";
      token.textContent = showFullToken ? (item.token || "") : maskToken(item.token);
      token.title = "点击选中，可复制";
      token.addEventListener("click", function () { selectText(this); });

      var info = document.createElement("div");
      info.className = "token-info";
      info.textContent = (item.path || "") + (item.ua ? "  |  " + item.ua : "");

      row.appendChild(head);
      row.appendChild(token);
      row.appendChild(info);
      box.appendChild(row);
    }
  }

  function loadTokens() {
    api("/api/tokens").then(function (res) {
      if (res.ok) renderTokens(res.items || []);
      else toast(res.error || "读取凭据失败");
    });
  }

  function clearTokens() {
    if (!window.confirm("清空所有凭据记录？")) return;
    api("/api/tokens/clear", {}).then(function (res) {
      if (res.ok) {
        renderTokens([]);
        toast("已清空");
      } else {
        toast(res.error || "清空失败");
      }
    });
  }

  function toggleFullTokens() {
    showFullToken = !showFullToken;
    $("btn-token-toggle").textContent = showFullToken ? "隐藏完整" : "显示完整";
    loadTokens();
  }

  var logTimer = null;

  function renderLogs(items) {
    var box = $("log-list");
    box.innerHTML = "";
    $("log-count").textContent = String(items.length);
    if (!items.length) {
      var empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "暂无日志";
      box.appendChild(empty);
      return;
    }
    for (var i = 0; i < items.length; i++) {
      var line = document.createElement("div");
      line.className = "log-line";
      if (items[i].indexOf(" ERROR ") >= 0) line.className += " log-error";
      else if (items[i].indexOf(" WARN ") >= 0) line.className += " log-warn";
      line.textContent = items[i];
      box.appendChild(line);
    }
    box.scrollTop = box.scrollHeight;
  }

  function loadLogs() {
    api("/api/logs?limit=200").then(function (res) {
      if (res.ok) {
        renderLogs(res.items || []);
        $("log-path").textContent = res.path || "—";
      }
    });
  }

  function clearLogs() {
    api("/api/logs/clear", {}).then(function (res) {
      if (res.ok) loadLogs();
    });
  }

  function startLogAuto() {
    if (logTimer) { clearInterval(logTimer); logTimer = null; }
    if (!$("log-auto").checked) return;
    logTimer = setInterval(loadLogs, 3000);
  }

  var extraCols = [];

  function loadExtras() {
    api("/api/extras").then(function (res) {
      if (res.ok) {
        extraCols = res.cols || [];
        renderExtras();
      } else {
        toast(res.error || "读取栏目失败");
      }
    });
  }

  function makeInput(value, placeholder, maxLength, onInput, cls) {
    var input = document.createElement("input");
    input.className = "input" + (cls ? " " + cls : "");
    input.type = "text";
    input.value = value || "";
    input.placeholder = placeholder || "";
    input.maxLength = maxLength;
    input.addEventListener("input", function () { onInput(input.value); });
    return input;
  }

  function makeButton(text, cls, onClick) {
    var btn = document.createElement("button");
    btn.className = "btn small" + (cls ? " " + cls : "");
    btn.type = "button";
    btn.textContent = text;
    btn.addEventListener("click", onClick);
    return btn;
  }

  function renderExtras() {
    var box = $("extra-list");
    box.innerHTML = "";
    $("extra-count").textContent = String(extraCols.length);
    if (!extraCols.length) {
      var empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "暂无新增内容";
      box.appendChild(empty);
      return;
    }
    for (var i = 0; i < extraCols.length; i++) {
      box.appendChild(buildExtraCol(i));
    }
  }

  function buildExtraCol(index) {
    var col = extraCols[index];
    var wrap = document.createElement("div");
    wrap.className = "extra-col";

    var head = document.createElement("div");
    head.className = "extra-head";
    head.appendChild(makeInput(col.name, "栏目名称", 10, function (v) {
      col.name = v;
    }, "extra-name"));
    head.appendChild(makeButton("删除栏目", "danger", function () {
      if (!window.confirm("删除栏目「" + (col.name || "") + "」？")) return;
      extraCols.splice(index, 1);
      renderExtras();
    }));
    wrap.appendChild(head);

    var pagesBox = document.createElement("div");
    pagesBox.className = "extra-pages";
    for (var j = 0; j < col.pages.length; j++) {
      pagesBox.appendChild(buildExtraPage(col, j));
    }
    pagesBox.appendChild(makeButton("+ 新建文章", "", function () {
      col.pages.push({ title: "新文章", content: "" });
      renderExtras();
    }));
    wrap.appendChild(pagesBox);
    return wrap;
  }

  function buildExtraPage(col, index) {
    var pg = col.pages[index];
    var item = document.createElement("div");
    item.className = "extra-page";

    var titleRow = document.createElement("div");
    titleRow.className = "extra-head";
    titleRow.appendChild(makeInput(pg.title, "文章标题", 20, function (v) {
      pg.title = v;
    }, "extra-title"));
    titleRow.appendChild(makeButton("删除文章", "danger", function () {
      col.pages.splice(index, 1);
      renderExtras();
    }));
    item.appendChild(titleRow);

    var content = document.createElement("textarea");
    content.className = "input";
    content.rows = 3;
    content.maxLength = 3000;
    content.placeholder = "支持 Markdown：# 标题、**加粗**、- 列表、[链接](地址)、![](图片)；{{ip}} 自动替换为本机地址";
    content.value = pg.content || "";
    content.addEventListener("input", function () {
      pg.content = content.value;
    });
    item.appendChild(content);

    var fileRow = document.createElement("div");
    fileRow.className = "extra-head extra-file";
    var fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.className = "hidden-file";
    var state = document.createElement("span");
    state.className = "save-state";
    var upBtn = makeButton("上传文件", "", function () { fileInput.click(); });
    var fsBtn = makeButton("从电脑选择", "", function () {
      openFs(function (res) { insertAttachment(pg, content, res); });
    });
    fileInput.addEventListener("change", function () {
      if (!fileInput.files || !fileInput.files.length) return;
      var picked = fileInput.files[0];
      fileInput.value = "";
      var fd = new FormData();
      fd.append("file", picked);
      state.textContent = "上传中…";
      fetch(BASE + "/api/upload", { method: "POST", body: fd, credentials: "same-origin" })
        .then(function (res) { return res.json(); })
        .then(function (res) {
          state.textContent = "";
          if (!res.ok) { toast(res.error || "上传失败"); return; }
          insertAttachment(pg, content, res);
          toast("已插入附件：" + res.name + "（记得保存）");
        }, function () {
          state.textContent = "";
          toast("上传失败：网络错误");
        });
    });
    fileRow.appendChild(fsBtn);
    fileRow.appendChild(upBtn);
    fileRow.appendChild(fileInput);
    fileRow.appendChild(state);
    item.appendChild(fileRow);
    return item;
  }

  function attachSnippet(res) {
    var isImage = /\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(res.name);
    var token = "{{file:" + res.stored + "}}";
    return (isImage ? "![" : "[") + res.name + "](" + token + ")";
  }

  function insertAttachment(pg, textarea, res) {
    pg.content = (pg.content ? pg.content + "\n\n" : "") + attachSnippet(res);
    textarea.value = pg.content;
  }

  // ---------------- 远程选择电脑上的文件 ----------------
  var fsPick = null;

  function openFs(pick) {
    fsPick = pick;
    $("fs-modal").className = "modal-mask";
    browseFs("");
  }

  function closeFs() {
    $("fs-modal").className = "modal-mask hidden";
    fsPick = null;
  }

  function joinPath(base, name) {
    return String(base || "").replace(/[\\/]+$/, "") + "\\" + name;
  }

  function fmtSize(bytes) {
    if (!bytes) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1048576) return Math.round(bytes / 1024) + " KB";
    return (bytes / 1048576).toFixed(1) + " MB";
  }

  function browseFs(path) {
    $("fs-list").innerHTML = "<p class=\"empty\">加载中…</p>";
    var url = "/api/fs" + (path ? "?path=" + encodeURIComponent(path) : "");
    api(url).then(function (res) {
      if (!res.ok) {
        $("fs-list").innerHTML = "";
        var err = document.createElement("p");
        err.className = "empty";
        err.textContent = res.error || "读取失败";
        $("fs-list").appendChild(err);
        return;
      }
      renderFs(res);
    }, function () {
      $("fs-list").innerHTML = "<p class=\"empty\">读取失败：网络错误</p>";
    });
  }

  function renderFs(res) {
    $("fs-path").textContent = res.path || "";
    var roots = $("fs-roots");
    roots.innerHTML = "";
    for (var i = 0; i < (res.roots || []).length; i++) {
      (function (root) {
        roots.appendChild(makeButton(root, "", function () { browseFs(root); }));
      })(res.roots[i]);
    }

    var list = $("fs-list");
    list.innerHTML = "";
    if (res.parent) {
      list.appendChild(makeButton(".. 上一级", "", function () { browseFs(res.parent); }));
    }
    var itemsBox = document.createElement("div");
    itemsBox.className = "fs-items";
    for (var j = 0; j < (res.items || []).length; j++) {
      itemsBox.appendChild(buildFsItem(res.path, res.items[j]));
    }
    if (!res.items || !res.items.length) {
      var empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "空目录";
      itemsBox.appendChild(empty);
    }
    list.appendChild(itemsBox);
  }

  function buildFsItem(basePath, entry) {
    var row = document.createElement("div");
    row.className = "fs-item" + (entry.dir ? " fs-dir" : "");
    var name = document.createElement("span");
    name.className = "fs-name";
    name.textContent = entry.dir ? entry.name + "\\" : entry.name;
    var meta = document.createElement("span");
    meta.className = "fs-size";
    meta.textContent = entry.dir ? "" : fmtSize(entry.size);
    row.appendChild(name);
    row.appendChild(meta);
    row.addEventListener("click", function () {
      if (entry.dir) {
        browseFs(joinPath(basePath, entry.name));
        return;
      }
      if (entry.size > 48 * 1024 * 1024) {
        toast("文件超过 48MB");
        return;
      }
      toast("正在复制 " + entry.name + " …");
      api("/api/attach", { path: joinPath(basePath, entry.name) }).then(function (out) {
        if (!out.ok) {
          toast(out.error || "复制失败");
          return;
        }
        if (fsPick) fsPick(out);
        toast("已插入附件：" + out.name + "（记得保存）");
        closeFs();
      }, function () {
        toast("复制失败：网络错误");
      });
    });
    return row;
  }

  function addExtraCol() {
    extraCols.push({ name: "新栏目", pages: [] });
    renderExtras();
  }

  function saveExtras() {
    var btn = $("btn-extra-save");
    btn.disabled = true;
    $("extra-state").textContent = "保存中…";
    api("/api/extras", { cols: extraCols }).then(function (res) {
      btn.disabled = false;
      $("extra-state").textContent = "";
      if (res.ok) {
        extraCols = res.cols || [];
        renderExtras();
        toast("栏目与文章已保存，平板刷新后生效");
      } else {
        toast(res.error || "保存失败");
      }
    }, function (err) {
      btn.disabled = false;
      $("extra-state").textContent = "";
      toast("保存失败：" + (err && err.message ? err.message : "网络错误"));
    });
  }

  // 元素可能因页面缓存而缺失，绑定失败不能让整个初始化中断
  function on(id, evt, fn) {
    var el = $(id);
    if (el) el.addEventListener(evt, fn);
  }

  function bind() {
    on("btn-save", "click", save);
    on("btn-network-save", "click", saveNetwork);
    on("btn-reset", "click", reset);
    on("btn-pwd", "click", changePassword);
    on("btn-token-refresh", "click", loadTokens);
    on("btn-token-toggle", "click", toggleFullTokens);
    on("btn-token-clear", "click", clearTokens);
    on("btn-log-refresh", "click", loadLogs);
    on("btn-log-clear", "click", clearLogs);
    on("log-auto", "change", startLogAuto);
    on("btn-extra-add-col", "click", addExtraCol);
    on("btn-extra-save", "click", saveExtras);
    on("btn-fs-close", "click", closeFs);
    on("fs-modal", "click", function (event) {
      if (event.target === $("fs-modal")) closeFs();
    });
    var fields = ["topic_name", "col_name", "page_title"];
    for (var i = 0; i < fields.length; i++) {
      on(fields[i], "input", updatePreview);
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    bind();
    refreshStatus();
    loadConfig();
    loadNetwork();
    loadTokens();
    loadLogs();
    startLogAuto();
    loadExtras();
  });
})();
