// التنقل وإدخال البيانات: زر الرجوع، تذكر الفلاتر، التحذير من ترك بيانات غير محفوظة،
// حفظ المسودات على الجهاز، الطلب على خطوات، والتاريخ الهجري بجانب الميلادي.
(function () {
  "use strict";
  var store = {
    get: function (s, k) { try { return window[s].getItem(k); } catch (e) { return null; } },
    set: function (s, k, v) { try { window[s].setItem(k, v); } catch (e) {} },
    del: function (s, k) { try { window[s].removeItem(k); } catch (e) {} }
  };

  // 0) الصفحة المسترجعة من ذاكرة المتصفح عند الرجوع تُعاد من الخادم حتى تظهر الحالة الحالية.
  window.addEventListener("pageshow", function (e) { if (e.persisted) location.reload(); });

  // 1) تذكر الفلاتر: القائمة التي فيها بحث أو تصفية تعود كما تركها المستخدم.
  if (location.search && document.querySelector("form[method=get],form:not([method])")) {
    var q = location.search.replace(/([?&])page=\d+&?/, "$1").replace(/[?&]$/, "");
    if (q && q !== "?") store.set("sessionStorage", "filters:" + location.pathname, q);
  }
  function withFilters(a) {
    if (!a || a.origin !== location.origin || a.search || a.hash) return;
    if (a.closest("form")) { store.del("sessionStorage", "filters:" + a.pathname); return; }  // رابط «مسح» داخل نموذج التصفية
    var q = store.get("sessionStorage", "filters:" + a.pathname);
    if (q) a.search = q;
  }
  document.addEventListener("click", function (e) {
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target || e.ctrlKey || e.metaKey) return;
    if (a.hasAttribute("data-back")) {
      // الرجوع للصفحة السابقة نفسها (بفلاترها وموضعها) إن كانت من النظام، وإلا للشاشة الأم.
      var ref = document.referrer;
      if (ref && ref.indexOf(location.origin + "/") === 0 && ref !== location.href && history.length > 1) {
        e.preventDefault();
        history.back();
        return;
      }
    }
    withFilters(a);
  }, true);

  // 2) التحذير من ترك نموذج فيه تعديلات غير محفوظة.
  var dirty = null;
  document.querySelectorAll("form[method=post]").forEach(function (f) {
    if (f.matches(".sync,.pull,.out,.inline") || !f.querySelector("input:not([type=hidden]),textarea,select")) return;
    f.addEventListener("input", function () { dirty = f; });
    f.addEventListener("change", function () { dirty = f; });
    f.addEventListener("submit", function () { dirty = null; });
  });
  window.addEventListener("beforeunload", function (e) {
    if (dirty && document.body.contains(dirty)) { e.preventDefault(); e.returnValue = ""; }
  });

  // 3) حفظ المسودة على الجهاز تلقائيًا (للنماذج التي تحمل data-draft) واسترجاعها عند العودة.
  document.querySelectorAll("form[data-draft]").forEach(function (f) {
    var key = "draft:" + location.pathname + ":" + f.getAttribute("data-draft");
    var fields = function () {
      return Array.prototype.filter.call(f.elements, function (el) {
        return el.name && el.name !== "csrfmiddlewaretoken" && !/^(file|password|hidden|submit|button)$/.test(el.type);
      });
    };
    var saved = store.get("localStorage", key);
    if (saved && !f.querySelector(".errorlist")) {
      try {
        var data = JSON.parse(saved), restored = 0;
        fields().forEach(function (el) {
          if (!(el.name in data)) return;
          if (el.type === "checkbox" || el.type === "radio") { el.checked = data[el.name] === (el.value || "on"); }
          else if (el.multiple) { Array.prototype.forEach.call(el.options, function (o) { o.selected = (data[el.name] || []).indexOf(o.value) >= 0; }); }
          else if (!el.value || el.tagName === "SELECT") { el.value = data[el.name]; }
          restored++;
        });
        if (restored) {
          var note = document.createElement("p");
          note.className = "msg draft-note";
          note.innerHTML = "استُرجعت مسودة محفوظة على هذا الجهاز. <button type=button class=o>مسح المسودة</button>";
          note.querySelector("button").onclick = function () { store.del("localStorage", key); f.reset(); note.remove(); };
          f.insertBefore(note, f.firstChild.nextSibling);
          var box = f.closest("details"); if (box) box.open = true;
        }
      } catch (e) { store.del("localStorage", key); }
    }
    var timer;
    f.addEventListener("input", function () {
      clearTimeout(timer);
      timer = setTimeout(function () {
        var data = {};
        fields().forEach(function (el) {
          if (el.type === "checkbox" || el.type === "radio") { if (el.checked) data[el.name] = el.value || "on"; }
          else if (el.multiple) { data[el.name] = Array.prototype.filter.call(el.options, function (o) { return o.selected; }).map(function (o) { return o.value; }); }
          else data[el.name] = el.value;
        });
        store.set("localStorage", key, JSON.stringify(data));
      }, 400);
    });
    f.addEventListener("submit", function () { store.del("localStorage", key); });
  });

  // 4) الطلب على خطوات: كل fieldset[data-step] خطوة، والخطوة الأخيرة مراجعة لما أُدخل.
  document.querySelectorAll("form.wizard").forEach(function (f) {
    var steps = Array.prototype.slice.call(f.querySelectorAll("fieldset[data-step]"));
    if (steps.length < 2) return;
    var bar = document.createElement("div");
    bar.className = "steps wizard-steps";
    steps.forEach(function (s, i) {
      var b = document.createElement("span");
      b.textContent = (i + 1) + ". " + s.getAttribute("data-step");
      bar.appendChild(b);
    });
    f.insertBefore(bar, steps[0]);
    var nav = document.createElement("p");
    nav.className = "row wizard-nav";
    nav.innerHTML = '<button type="button" class="o" data-prev>السابق</button><button type="button" data-next>التالي</button>';
    f.insertBefore(nav, steps[steps.length - 1].nextSibling);
    var finish = f.querySelector("[data-finish]");
    var current = 0;
    function review() {
      var box = f.querySelector("[data-review]");
      if (!box) return;
      box.innerHTML = "";
      steps.slice(0, -1).forEach(function (s) {
        s.querySelectorAll("input,select,textarea").forEach(function (el) {
          if (!el.name || el.type === "hidden") return;
          var prev = el.previousElementSibling;
          var lbl = (el.id && f.querySelector('label[for="' + el.id + '"]')) || (prev && prev.tagName === "LABEL" ? prev : null) ||
                    (el.closest("div") && el.closest("div").querySelector("label"));
          var val = el.tagName === "SELECT" ? (el.selectedOptions[0] ? el.selectedOptions[0].textContent : "") : el.value;
          var row = document.createElement("tr");
          var th = document.createElement("th"), td = document.createElement("td");
          th.textContent = lbl ? lbl.textContent : el.name;
          td.textContent = val || "—";
          row.appendChild(th); row.appendChild(td); box.appendChild(row);
        });
      });
    }
    function show(i) {
      current = i;
      steps.forEach(function (s, k) { s.hidden = k !== i; });
      Array.prototype.forEach.call(bar.children, function (b, k) { b.className = k < i ? "done" : k === i ? "on" : ""; });
      nav.querySelector("[data-prev]").hidden = i === 0;
      nav.querySelector("[data-next]").hidden = i === steps.length - 1;
      if (finish) finish.hidden = i !== steps.length - 1;
      if (i === steps.length - 1) review();
      bar.scrollIntoView({block: "nearest"});
    }
    nav.querySelector("[data-prev]").onclick = function () { show(Math.max(0, current - 1)); };
    nav.querySelector("[data-next]").onclick = function () {
      var bad = Array.prototype.filter.call(steps[current].querySelectorAll("input,select,textarea"), function (el) { return !el.checkValidity(); });
      if (bad.length) { bad[0].reportValidity(); return; }
      show(Math.min(steps.length - 1, current + 1));
    };
    show(0);
  });

  // 5) التاريخ الهجري بجانب الميلادي لكل وسم <time datetime="YYYY-MM-DD">.
  var hijri;
  try { hijri = new Intl.DateTimeFormat("ar-YE-u-ca-islamic-umalqura-nu-arab", {day: "numeric", month: "long", year: "numeric"}); }
  catch (e) { hijri = null; }
  if (hijri) document.querySelectorAll("time[datetime]").forEach(function (t) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(t.getAttribute("datetime"));
    if (!m || t.querySelector(".hj")) return;
    var d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], 12));
    var s = document.createElement("small");
    s.className = "hj";
    s.textContent = " · " + hijri.format(d);
    t.appendChild(s);
    t.title = hijri.format(d);
  });
})();
