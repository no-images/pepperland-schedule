// PEPPERLAND LIVE SCHEDULE - client behaviour
(function () {
  var root = window.SITE_ROOT || "";

  // Lightbox for flyers
  var lb = document.getElementById("lightbox");
  if (lb) {
    var lbImg = lb.querySelector("img");
    document.querySelectorAll("[data-lightbox]").forEach(function (el) {
      el.addEventListener("click", function (ev) {
        // detail links keep their navigation when the flyer image failed;
        // otherwise open the lightbox instead of following the link.
        if (el.classList.contains("noimg")) return;
        ev.preventDefault();
        lbImg.src = el.getAttribute("data-lightbox");
        lb.hidden = false;
      });
    });
    lb.addEventListener("click", function () { lb.hidden = true; lbImg.src = ""; });
  }

  // Copy share text
  var toast = document.getElementById("toast");
  document.querySelectorAll(".copy-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var text = btn.getAttribute("data-copy") || "";
      function done() {
        if (toast) { toast.hidden = false; setTimeout(function () { toast.hidden = true; }, 1600); }
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(done, done);
      } else {
        var ta = document.createElement("textarea");
        ta.value = text; document.body.appendChild(ta); ta.select();
        try { document.execCommand("copy"); } catch (e) {}
        ta.remove(); done();
      }
    });
  });

  // Artist / event search against the generated index (all months)
  var q = document.getElementById("q");
  var qcount = document.getElementById("qcount");
  var qresults = document.getElementById("qresults");
  if (q && qresults) {
    var index = null;
    q.addEventListener("input", function () {
      var word = q.value.trim().toLowerCase();
      if (!word) { qresults.innerHTML = ""; if (qcount) qcount.textContent = ""; return; }
      function render() {
        var hits = index.filter(function (e) {
          return e.text.toLowerCase().indexOf(word) >= 0;
        });
        if (qcount) qcount.textContent = hits.length + " 件";
        qresults.innerHTML = hits.slice(0, 50).map(function (e) {
          return '<a href="' + root + e.url + '">' + e.label.replace(/</g, "&lt;") + "</a>";
        }).join("");
      }
      if (index) { render(); return; }
      fetch(root + "search.json").then(function (r) { return r.json(); }).then(function (data) {
        index = data; render();
      }).catch(function () {});
    });
  }
})();
