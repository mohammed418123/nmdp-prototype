// تكييف الشاشات مع الهاتف. يعمل بعد تحميل الصفحة ولا يغيّر شيئًا في الكمبيوتر.
(function () {
  // 1) كل جدول له ثلاثة أعمدة فأكثر يتحول في الهاتف إلى بطاقات، وكل خانة تحمل اسم عمودها.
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
    t.classList.add("rt");
    rows.forEach(function (r) {
      if (r === head) return;
      var i = 0;
      r.querySelectorAll("th,td").forEach(function (c) {
        if (!c.hasAttribute("data-label")) c.setAttribute("data-label", c.colSpan > 1 ? "" : (labels[i] || ""));
        i += c.colSpan || 1;
      });
    });
  });
  // 2) القائمة المنزلقة تُغلق عند اختيار شاشة أو عند الضغط على زر الرجوع في لوحة المفاتيح.
  var t = document.getElementById("navt");
  if (t) {
    document.querySelectorAll(".side a").forEach(function (a) { a.addEventListener("click", function () { t.checked = false; }); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape") t.checked = false; });
  }
})();
