// الخريطة التفاعلية: تكبير وتصغير، وبطاقة الفرع عند الضغط على الدبوس.
(function () {
  document.querySelectorAll(".pinmap-box").forEach(function (box) {
    var scroll = box.querySelector(".pinmap-scroll"), pop = box.querySelector(".pinpop");
    var levels = [1, 1.6, 2.4, 3.4];
    function setZoom(i) {
      i = Math.max(0, Math.min(levels.length - 1, i));
      var cx = (scroll.scrollLeft + scroll.clientWidth / 2) / scroll.scrollWidth;
      var cy = (scroll.scrollTop + scroll.clientHeight / 2) / scroll.scrollHeight;
      box.dataset.z = String(i + 1);
      box.style.setProperty("--z", levels[i]);
      scroll.scrollLeft = cx * scroll.scrollWidth - scroll.clientWidth / 2;
      scroll.scrollTop = cy * scroll.scrollHeight - scroll.clientHeight / 2;
    }
    var start = window.matchMedia("(max-width:700px)").matches ? 1 : 0;
    setZoom(start);
    if (start) {  // في الهاتف: ابدأ عند وسط اليمن الغربي حيث تتقارب الفروع
      scroll.scrollLeft = scroll.scrollWidth * 0.08;
      scroll.scrollTop = scroll.scrollHeight * 0.25;
    }
    box.querySelectorAll("[data-zoom]").forEach(function (b) {
      b.addEventListener("click", function () { setZoom(Number(box.dataset.z) - 1 + Number(b.dataset.zoom)); });
    });
    box.querySelectorAll(".pin").forEach(function (pin) {
      pin.addEventListener("click", function (e) {
        var t = document.getElementById(pin.dataset.pop);
        if (!t || !pop) return;
        e.preventDefault();
        box.querySelectorAll(".pin.on").forEach(function (p) { p.classList.remove("on"); });
        pin.classList.add("on");
        pop.innerHTML = "";
        pop.appendChild(t.content.cloneNode(true));
        pop.hidden = false;
        pop.querySelector(".pinclose").onclick = function () { pop.hidden = true; pin.classList.remove("on"); };
        pop.scrollIntoView({block: "nearest", behavior: "smooth"});
      });
    });
  });
})();
