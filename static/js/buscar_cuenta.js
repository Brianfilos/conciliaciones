/* Barra de "Buscar cuenta" en Inicio: un consecutivo (cualquier proceso del municipio),
   selección múltiple + descarga, o carga de una lista en .txt. */
(function () {
  'use strict';
  const root = document.getElementById('busqueda-cuenta');
  if (!root) return;

  const urlBuscar = root.dataset.urlBuscar;
  const urlExport = root.dataset.urlExport;
  const inp = document.getElementById('bc-q');
  const panel = document.getElementById('bc-resultados');
  const lista = document.getElementById('bc-lista');
  const checkAll = document.getElementById('bc-check-all');
  const contador = document.getElementById('bc-contador');
  const btnDescargar = document.getElementById('bc-descargar');
  const btnAbrirTxt = document.getElementById('bc-abrir-txt');
  const inputArchivo = document.getElementById('bc-archivo');

  const nf = new Intl.NumberFormat('es-CO');
  const money = v => '$ ' + nf.format(Math.round(v || 0));
  const seleccionados = new Map(); // id -> etiqueta (para el contador)
  let ultimaLista = [];
  let tBusqueda = null, ctlBusqueda = null;

  function csrftoken() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }

  function actualizarContador() {
    const n = seleccionados.size;
    contador.textContent = n ? `${n} seleccionada${n === 1 ? '' : 's'}` : '';
    btnDescargar.disabled = n === 0;
  }

  function pintarVacio(msg) {
    clear(lista).appendChild(Object.assign(document.createElement('div'), { className: 'bc-vacio', textContent: msg }));
  }

  function pintarResultados(resultados) {
    ultimaLista = resultados;
    clear(lista);
    if (!resultados.length) { pintarVacio('No se encontró ninguna cuenta con ese consecutivo.'); return; }
    resultados.forEach(r => {
      const fila = document.createElement('div');
      fila.className = 'bc-fila';
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.checked = seleccionados.has(r.id);
      check.addEventListener('change', () => {
        if (check.checked) seleccionados.set(r.id, r.consecutivo);
        else seleccionados.delete(r.id);
        actualizarContador();
        checkAll.checked = resultados.every(x => seleccionados.has(x.id));
      });
      const nombre = document.createElement('div');
      nombre.className = 'bc-nombre';
      nombre.textContent = `${r.consecutivo} · ${r.nombre || 'Sin nombre'}`;
      const small = document.createElement('small');
      small.textContent = r.documento || '';
      nombre.appendChild(small);
      const proc = document.createElement('span');
      proc.className = 'bc-proceso';
      proc.textContent = r.proceso;
      const estado = document.createElement('span');
      estado.className = 'bc-valor';
      estado.textContent = r.estado_pago || '';
      if (r.enviado !== null && r.enviado !== undefined) {
        const env = document.createElement('small');
        env.className = 'bc-enviado d-block';
        env.textContent = r.enviado ? 'Enviado al municipio' : 'Sin enviar al municipio';
        env.style.color = r.enviado ? '#198754' : '#6c757d';
        estado.appendChild(env);
      }
      const valor = document.createElement('span');
      valor.className = 'bc-valor';
      valor.textContent = money(r.total);
      fila.append(check, nombre, proc, estado, valor);
      lista.appendChild(fila);
    });
    checkAll.checked = resultados.every(x => seleccionados.has(x.id));
  }

  inp.addEventListener('input', () => {
    const q = inp.value.trim();
    clearTimeout(tBusqueda);
    if (q.length < 2) { panel.hidden = true; return; }
    panel.hidden = false;
    pintarVacio('Buscando…');
    tBusqueda = setTimeout(async () => {
      if (ctlBusqueda) ctlBusqueda.abort();
      ctlBusqueda = new AbortController();
      try {
        const r = await fetch(urlBuscar + '?' + new URLSearchParams({ q }), {
          signal: ctlBusqueda.signal, credentials: 'same-origin',
        });
        const datos = await r.json();
        pintarResultados(datos.resultados || []);
      } catch (e) { /* búsqueda cancelada por una más reciente */ }
    }, 250);
  });

  checkAll.addEventListener('change', () => {
    ultimaLista.forEach(r => {
      if (checkAll.checked) seleccionados.set(r.id, r.consecutivo);
      else seleccionados.delete(r.id);
    });
    pintarResultados(ultimaLista);
    actualizarContador();
  });

  function mostrarError(msg) {
    const aviso = document.createElement('div');
    aviso.className = 'bc-error';
    aviso.textContent = msg;
    panel.hidden = false;
    lista.before(aviso);
    setTimeout(() => aviso.remove(), 6000);
  }

  async function descargar(formData, btn) {
    const textoOriginal = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = '<i class="bi bi-hourglass-split" style="font-size:.75rem;"></i> Generando…';
    try {
      const r = await fetch(urlExport, {
        method: 'POST', body: formData, credentials: 'same-origin',
        headers: { 'X-CSRFToken': csrftoken() },
      });
      if (!r.ok) {
        let msg = 'No se pudo generar la descarga.';
        try { msg = (await r.json()).error || msg; } catch (e) { /* respuesta no-JSON */ }
        mostrarError(msg);
        return;
      }
      const blob = await r.blob();
      const cd = r.headers.get('Content-Disposition') || '';
      const m = /filename="?([^"]+)"?/.exec(cd);
      const nombre = m ? m[1] : 'export.xlsx';
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = nombre;
      document.body.appendChild(a); a.click(); a.remove();
      URL.revokeObjectURL(url);
    } catch (e) {
      mostrarError('No se pudo conectar con el servidor.');
    } finally {
      btn.disabled = seleccionados.size === 0 && btn === btnDescargar;
      btn.innerHTML = textoOriginal;
    }
  }

  btnDescargar.addEventListener('click', () => {
    if (!seleccionados.size) return;
    const fd = new FormData();
    seleccionados.forEach((_, id) => fd.append('ids', id));
    descargar(fd, btnDescargar);
  });

  btnAbrirTxt.addEventListener('click', () => inputArchivo.click());
  inputArchivo.addEventListener('change', () => {
    const archivo = inputArchivo.files[0];
    inputArchivo.value = '';
    if (!archivo) return;
    const fd = new FormData();
    fd.append('archivo', archivo);
    descargar(fd, btnAbrirTxt);
  });

  document.addEventListener('click', e => {
    if (!e.target.closest('#busqueda-cuenta')) panel.hidden = true;
    else if (inp.value.trim().length >= 2) panel.hidden = false;
  });
})();
