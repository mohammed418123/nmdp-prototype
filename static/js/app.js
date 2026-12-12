// تكييف الشاشات مع الهاتف. يعمل بعد تحميل الصفحة ولا يغيّر شيئًا في الكمبيوتر.
(function () {
  // 1) في الهاتف: الجدول الذي لا يتسع للشاشة (أو له خمسة أعمدة فأكثر) يتحول إلى بطاقات،
  //    وكل خانة تحمل اسم عمودها. الجداول الصغيرة التي تتسع تبقى جداول لأنها أسهل للمقارنة.
  var phone = window.matchMedia("(max-width:700px)");
  var tables = [];
  document.querySelectorAll("table").forEach(function (t) {
    if (t.classList.contains("keep")) return;
    var head = t.querySelector("thead tr");
    var rows = Array.prototype.slice.call(t.querySelectorAll("tr"));
    if (!head && rows.length && rows[0].querySelectorAll("td").length === 0) { head = rows[0]; head.classList.add("hd"); }
    if (!head) return;
    var labels = [];
    head.querySelectorAll("th,td").forEach(function (c) {
      for (var i = 0; i < (c.colSpan || 1); i++) labels.push(c.textContent.trim());
    });
    if (labels.length < 3) return;
    rows.forEach(function (r) {
      if (r === head) return;
      var i = 0;
      r.querySelectorAll("th,td").forEach(function (c) {
        if (!c.hasAttribute("data-label")) c.setAttribute("data-label", c.colSpan > 1 ? "" : (labels[i] || ""));
        i += c.colSpan || 1;
      });
    });
    tables.push({t: t, many: labels.length >= 5});
  });
  function fit() {
    tables.forEach(function (x) {
      x.t.classList.remove("rt");
      if (phone.matches && (x.many || x.t.scrollWidth > x.t.clientWidth + 2)) x.t.classList.add("rt");
    });
  }
  fit();
  window.addEventListener("resize", fit);
  // 2) القائمة المنزلقة تُغلق عند اختيار شاشة أو عند الضغط على زر الرجوع في لوحة المفاتيح.
  var t = document.getElementById("navt");
  if (t) {
    document.querySelectorAll(".side a").forEach(function (a) { a.addEventListener("click", function () { t.checked = false; }); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") t.checked = false; });
  }
  // 3) داخل تطبيق الهاتف: إذا نزل تحديث والصفحة مفتوحة، يظهر تنبيهه أعلاها دون إعادة تحميلها.
  var statusUrl = document.body.getAttribute("data-app");
  var wrap = document.querySelector("main .wrap");
  if (statusUrl && wrap) {
    var tries = 0;
    var poll = function () {
      if (document.querySelector(".upd")) return;
      fetch(statusUrl, { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (html) {
        if (html.trim() && !document.querySelector(".upd")) {
          var box = document.createElement("div");
          box.innerHTML = html;
          var crumb = wrap.querySelector(".crumb");
          while (box.firstChild) wrap.insertBefore(box.firstChild, crumb ? crumb.nextSibling : wrap.firstChild);
        }
      }).catch(function () {});
      tries += 1;
      setTimeout(poll, tries < 4 ? 10000 : 120000);
    };
    setTimeout(poll, 6000);
  }
})();
