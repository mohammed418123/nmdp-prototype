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
  const url=document.body.dataset.app, panel=document.getElementById("update-panel");
  if(!panel||!url)return;
  let timer, last=panel.innerHTML;
  async function poll(){
    clearTimeout(timer);
    try{
      const res=await fetch(url,{cache:"no-store"});
      if(!res.ok)throw Error();
      const html=await res.text();
      if(html!==last||panel.textContent.includes("لحظة")){panel.innerHTML=html;last=html}
    }catch(e){panel.textContent="تعذر الاتصال بخدمة التحديث المحلية."}
    timer=setTimeout(poll,panel.querySelector("[data-busy]")?200:30000);
  }
  document.addEventListener("submit",async e=>{
    const f=e.target;
    if(!f.matches("form.sync,form.pull"))return;
    e.preventDefault();
    const body=new FormData(f);
    panel.textContent="لحظة، جارٍ التحقق…";
    panel.scrollIntoView({block:"center"});
    try{
      const res=await fetch(f.action,{method:"POST",body,headers:{"X-Requested-With":"XMLHttpRequest"}});
      if(res.status!==202)throw Error();
      clearTimeout(timer);last="";timer=setTimeout(poll,80);
    }catch(e){panel.textContent="تعذر بدء التحديث. أعد المحاولة."}
  });
  timer=setTimeout(poll,1000);
})();
