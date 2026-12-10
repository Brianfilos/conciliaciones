// Auto-submit per_page select (already inline, but keep as fallback)
document.addEventListener("DOMContentLoaded", function () {
  // Highlight active tab button based on URL param
  var params = new URLSearchParams(window.location.search);
  var currentTab = params.get("tab") || "encabezado";
  document.querySelectorAll(".tab-btn").forEach(function (btn) {
    if (btn.dataset.tab === currentTab) {
      btn.classList.add("active");
    } else {
      btn.classList.remove("active");
    }
  });

  // Submit filter form on Enter in text/date inputs
  var form = document.getElementById("filter-form");
  if (form) {
    form.querySelectorAll("input[type=text], input[type=date]").forEach(function (inp) {
      inp.addEventListener("keydown", function (e) {
        if (e.key === "Enter") { e.preventDefault(); form.submit(); }
      });
    });
  }
});

// Montos en pesos para páginas fuera del explorador (control de cuadre, auditoría).
// Si la celda ya trae formato (el explorador la formatea en línea), parseFloat da NaN y se deja.
document.addEventListener("DOMContentLoaded", function () {
  var fmt = new Intl.NumberFormat("es-CO", { style: "currency", currency: "COP",
                                             minimumFractionDigits: 0, maximumFractionDigits: 0 });
  document.querySelectorAll(".cop-money").forEach(function (td) {
    var raw = td.textContent.trim();
    if (!raw) { td.textContent = "—"; return; }
    if (!/^-?\d+(\.\d+)?$/.test(raw)) return;
    td.textContent = fmt.format(parseFloat(raw));
  });
});

// Confirmación accesible (<dialog>) en lugar de confirm(): formularios o botones con
// data-confirmar="mensaje" [data-confirmar-boton] [data-confirmar-tono="primario"]
// [data-confirmar-escribir="PALABRA"] (exige escribirla para habilitar el botón).
(function () {
  var dlg = document.getElementById("dlg-confirmar");
  if (!dlg || typeof dlg.showModal !== "function") return;  // navegador viejo: envía sin preguntar
  var txt = dlg.querySelector("#dlg-confirmar-txt"), si = dlg.querySelector(".dlg-si");
  var caja = dlg.querySelector(".dlg-escribir"), inp = dlg.querySelector("#dlg-confirmar-in");
  var pendiente = null;

  function preguntar(el, alConfirmar) {
    txt.textContent = el.dataset.confirmar;
    si.textContent = el.dataset.confirmarBoton || "Confirmar";
    si.className = "btn btn-sm dlg-si " + (el.dataset.confirmarTono === "primario" ? "btn-primary" : "btn-danger");
    var palabra = el.dataset.confirmarEscribir || "";
    caja.hidden = !palabra;
    inp.value = "";
    dlg.querySelector(".dlg-palabra").textContent = palabra;
    si.disabled = !!palabra;
    inp.oninput = function () { si.disabled = inp.value.trim().toUpperCase() !== palabra.toUpperCase(); };
    pendiente = alConfirmar;
    dlg.returnValue = "";
    dlg.showModal();
    (palabra ? inp : si).focus();
  }
  dlg.addEventListener("close", function () {
    if (dlg.returnValue === "si" && pendiente) pendiente();
    pendiente = null;
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    var btn = e.submitter && e.submitter.dataset.confirmar ? e.submitter : null;
    var el = btn || (f.dataset.confirmar ? f : null);
    if (!el || f.dataset.confirmado) return;
    e.preventDefault();
    preguntar(el, function () {
      f.dataset.confirmado = "1";
      if (btn && btn.name) {  // conservar el name/value del botón que envió
        var h = document.createElement("input");
        h.type = "hidden"; h.name = btn.name; h.value = btn.value; f.appendChild(h);
      }
      f.submit();
    });
  }, true);
})();

/* Enlaces que tardan (simulación, Excel grandes): indicador discreto mientras responde el servidor. */
document.addEventListener("click", function (e) {
  var a = e.target.closest && e.target.closest("a[data-cargando]");
  if (!a || a.classList.contains("is-cargando")) return;
  a.classList.add("is-cargando");
  a.setAttribute("aria-busy", "true");
  a.dataset.textoOriginal = a.innerHTML;
  a.innerHTML = '<span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>' + a.dataset.cargando;
  if (a.href.indexOf("format=excel") !== -1) {
    setTimeout(function () { a.innerHTML = a.dataset.textoOriginal; a.classList.remove("is-cargando"); a.removeAttribute("aria-busy"); }, 8000);
  }
});
