/* Tablero de Caracterización empresarial — SVG a mano, sin librerías (mismo enfoque que reporteria.js).
   Todo texto que viene de los datos entra por textContent (nunca innerHTML).
   Un indicador sin datos se muestra como «Información no disponible», nunca como 0. */
(function () {
  'use strict';
  const root = document.getElementById('car');
  const fuente = document.getElementById('car-datos');
  if (!root || !fuente) return;

  let datos = JSON.parse(fuente.textContent);
  const FILTROS = ['estado', 'ciiu', 'seccion', 'naturaleza', 'establecimiento', 'tamano', 'sector', 'gastro',
                   'comercial', 'alcance', 'notifica', 'ano_inicio', 'q'];
  const st = { unidad: datos.unidad, f: {}, pagina: 1, orden: 'nombre', tablaActividad: false };
  FILTROS.forEach(k => { st.f[k] = datos.filtros[k] || null; });
  const NS = 'http://www.w3.org/2000/svg';
  const nf = new Intl.NumberFormat('es-CO');
  const pf = v => (v || 0).toLocaleString('es-CO', { maximumFractionDigits: 1 }) + ' %';
  const $ = id => document.getElementById(id);
  const NO_DISP = 'Información no disponible';
  const COLOR = '#2a78d6', COLOR_SEL = '#1B3A6B', COLOR_SUAVE = '#9ec5f4';
  // Paleta categórica validada con el validador de la skill dataviz (luminosidad, croma, daltonismo ΔE ≥ 8,
  // visión normal ΔE ≥ 15). Orden fijo, nunca cíclico: más de 6 categorías se muestran como barras.
  const PALETA = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17'];

  // Región aria-live: anuncia a lectores de pantalla el inicio y el fin de cada actualización
  function anunciar(texto) {
    let r = document.getElementById('car-anuncio');
    if (!r) { r = document.createElement('div'); r.id = 'car-anuncio'; r.className = 'car-anuncio'; r.setAttribute('aria-live', 'polite'); document.body.appendChild(r); }
    r.textContent = texto;
  }

  function h(tag, attrs, ...hijos) {
    const e = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') e.className = v;
      else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, v === true ? '' : v);
    });
    hijos.flat().forEach(c => { if (c !== null && c !== undefined) e.append(c instanceof Node ? c : document.createTextNode(String(c))); });
    return e;
  }
  function s(tag, attrs, texto) {
    const e = document.createElementNS(NS, tag);
    Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
    if (texto !== undefined) e.textContent = texto;
    return e;
  }
  const vaciar = el => { while (el.firstChild) el.removeChild(el.firstChild); return el; };
  const nOrNa = v => (v === null || v === undefined) ? NO_DISP : nf.format(v);

  // ── consultas ────────────────────────────────────────────────────────────
  function params(extra) {
    const p = new URLSearchParams();
    if (root.dataset.municipio) p.set('municipio', root.dataset.municipio);
    p.set('unidad', st.unidad);
    FILTROS.forEach(k => { if (st.f[k]) p.set(k, st.f[k]); });
    Object.entries(extra || {}).forEach(([k, v]) => p.set(k, v));
    return p;
  }
  let pedido = 0;
  async function recargar() {
    const n = ++pedido;
    root.classList.add('car-cargando');
    anunciar('Actualizando indicadores…');
    root.setAttribute('aria-busy', 'true');
    try {
      const r = await fetch(root.dataset.url + '?' + params().toString(), { headers: { Accept: 'application/json' }, credentials: 'same-origin' });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const d = await r.json();
      if (n !== pedido) return;
      datos = d;
      const url = params(); url.delete('q');   // la búsqueda (nombres) no queda en el historial del navegador
      history.replaceState(null, '', '?' + url.toString());
      st.pagina = 1;
      pintar();
    } catch (e) {
      avisar('No se pudieron actualizar los indicadores. Intente de nuevo.');
    } finally {
      if (n === pedido) { root.classList.remove('car-cargando'); root.removeAttribute('aria-busy'); anunciar('Indicadores actualizados'); }
    }
  }
  function avisar(t) {
    let a = $('car-aviso');
    if (!a) { a = h('div', { id: 'car-aviso', class: 'alert alert-danger py-2 small', role: 'alert' }); root.prepend(a); }
    a.textContent = t;
  }
  function filtrar(cambios) {
    Object.assign(st.f, cambios);
    recargar();
  }

  // ── controles ────────────────────────────────────────────────────────────
  function segmentos(cont, opciones, actual, alElegir) {
    vaciar(cont);
    opciones.forEach(([v, t]) => cont.append(h('button', { type: 'button', 'aria-pressed': String(v === actual), onclick: () => alElegir(v) }, t)));
  }
  const ETQ = {
    estado: 'Estado', seccion: 'Sector', naturaleza: 'Naturaleza', establecimiento: 'Establecimiento',
    tamano: 'Tamaño', sector: 'Sector Dec. 957', gastro: 'Gastronomía', comercial: 'Comercial', notifica: 'Notificación',
  };
  function pintarFiltros() {
    segmentos($('car-unidad'), Object.entries(datos.unidades), st.unidad, v => { st.unidad = v; recargar(); });
    segmentos($('car-alcance'), [['principal', 'Principal'], ['cualquiera', 'Cualquier actividad']], st.f.alcance || 'principal',
      v => filtrar({ alcance: v === 'principal' ? null : v }));
    const cont = vaciar($('car-filtros'));
    const op = datos.opciones;
    const comercial = (op.comercial || []).concat([['*', 'Cualquier clasificación confirmada'], ['CANDIDATO', 'Candidatas (sugeridas por el sistema)'],
      ['PENDIENTE', 'Propuestas pendientes de validación'], ['RECHAZADA', 'Rechazadas']]);
    const listas = {
      estado: op.estado, seccion: op.seccion, naturaleza: (op.naturaleza || []).map(x => [x, x]),
      establecimiento: op.establecimiento, tamano: op.tamano, sector: op.sector,
      gastro: [['*', 'Cualquier categoría']].concat((op.gastro || []).map(x => [x, x])), comercial: comercial, notifica: op.notifica,
    };
    Object.entries(listas).forEach(([k, lista]) => {
      if (!lista || !lista.length || (k === 'gastro' && lista.length < 2)) return;   // sin datos detrás: no se muestra
      const id = 'f-' + k;
      const sel = h('select', { id: id, class: 'rp-select car-select', onchange: e => filtrar({ [k]: e.target.value || null }) },
        h('option', { value: '' }, 'Todos'),
        lista.map(([v, t]) => h('option', { value: v, selected: st.f[k] === v }, t)));
      cont.append(h('div', { class: 'rp-fgroup' }, h('label', { class: 'rp-flabel', for: id }, ETQ[k]), sel));
    });
    ['ciiu', 'ano_inicio', 'q'].forEach(k => {
      if (!st.f[k]) return;
      const nombre = { ciiu: 'CIIU', ano_inicio: 'Inicio', q: 'Búsqueda' }[k];
      cont.append(h('button', { type: 'button', class: 'rp-chip', onclick: () => filtrar({ [k]: null }), 'aria-label': 'Quitar filtro ' + nombre },
        h('b', null, nombre + ':'), ' ' + st.f[k] + ' ✕'));
    });
    if (FILTROS.some(k => k !== 'alcance' && st.f[k])) {
      cont.append(h('button', { type: 'button', class: 'rp-clear', onclick: () => { FILTROS.forEach(k => { if (k !== 'alcance') st.f[k] = null; }); const q = $('car-q'); if (q) q.value = ''; recargar(); } }, 'Limpiar filtros'));
    }
    const exp = $('car-exportar');
    if (exp) exp.href = root.dataset.exportar + '?' + params().toString();
  }

  // ── indicadores ─────────────────────────────────────────────────────────
  const GRUPOS = [
    ['Registro tributario', [
      ['contribuyentes_registrados', 'Contribuyentes registrados', 'Documento único, sin anulados', null],
      ['contribuyentes_activos', 'Contribuyentes activos', 'Estimado: sin cancelación en el RIT', { estado: 'ACTIVO' }],
      ['establecimientos', 'Establecimientos identificados', 'Registros con establecimiento de comercio', { establecimiento: 'SI' }],
      ['establecimientos_activos', 'Establecimientos activos', 'Estimado', { establecimiento: 'SI', estado: 'ACTIVO' }],
      ['activos_confirmados', 'Activos confirmados', 'GOBS no verifica funcionamiento', null]]],
    ['Gastronomía', [
      ['gastro_establecimientos', 'Establecimientos gastronómicos', 'Activos', { gastro: '*', estado: 'ACTIVO', establecimiento: 'SI' }],
      ['gastro_contribuyentes', 'Contribuyentes gastronómicos', 'Activos', { gastro: '*', estado: 'ACTIVO' }]]],
    ['Comercio de gran escala', [
      ['comercial_gran_superficie', 'Grandes superficies', 'Confirmadas', { comercial: 'GRAN_SUPERFICIE' }],
      ['comercial_cadena', 'Cadenas comerciales', 'Confirmadas', { comercial: 'CADENA' }],
      ['comercial_gran_formato', 'Comercio de gran formato', 'Confirmados', { comercial: 'GRAN_FORMATO' }],
      ['comercial_candidatos', 'Candidatas', 'Sugeridas por el sistema, sin validar', { comercial: 'CANDIDATO' }],
      ['comercial_pendientes', 'Pendientes de validación', 'Propuestas por un usuario', { comercial: 'PENDIENTE' }],
      ['comercial_rechazadas', 'Rechazadas', 'Con decisión registrada', { comercial: 'RECHAZADA' }],
      ['comercial_sin_info', 'Sin información suficiente', 'Comercio activo sin ingresos o actividad', null]]],
    ['Segmentación estimada según ingresos ICA (no oficial)', [
      ['tamano_micro', 'Microempresas', 'Contribuyentes activos', { tamano: 'MICRO', estado: 'ACTIVO' }],
      ['tamano_pequena', 'Pequeñas', 'Contribuyentes activos', { tamano: 'PEQUENA', estado: 'ACTIVO' }],
      ['tamano_mediana', 'Medianas', 'Contribuyentes activos', { tamano: 'MEDIANA', estado: 'ACTIVO' }],
      ['tamano_grande', 'Grandes', 'Contribuyentes activos', { tamano: 'GRANDE', estado: 'ACTIVO' }],
      ['tamano_sin_info', 'Sin información suficiente', 'Sin ingresos o actividad', { tamano: 'SIN_INFO', estado: 'ACTIVO' }]]],
    ['Registros sin clasificar', [
      ['sin_actividad', 'Sin actividad económica', 'Registros', null],
      ['sin_estado', 'Sin estado informado', 'Registros sin trámite en el RIT', { estado: 'SIN_ESTADO' }]]],
  ];
  function pintarKpis() {
    const cont = vaciar($('car-kpis'));
    GRUPOS.forEach(([titulo, items]) => {
      const prelim = titulo === 'Gastronomía' && datos.gastro_preliminar;
      const grupo = h('div', { class: 'car-kpi-grupo', role: 'group', 'aria-label': titulo },
        h('h3', { class: 'car-kpi-grupo-t' }, titulo, prelim ? h('span', { class: 'car-badge', title: 'El catálogo CIIU gastronómico está propuesto y pendiente de validación institucional' }, 'Preliminar') : null));
      const fila = h('div', { class: 'car-kpi-fila' });
      items.forEach(([k, t, sub, flt]) => {
        const v = datos.kpi[k];
        const na = v === null || v === undefined;
        const attrs = { class: 'rp-kpi car-kpi' + (na ? ' car-na' : '') };
        let el;
        if (flt && !na) {
          el = h('button', Object.assign(attrs, { type: 'button', title: 'Filtrar y ver los registros', onclick: () => { filtrar(flt); const ex = $('card-explorador'); if (ex) ex.scrollIntoView({ behavior: 'smooth', block: 'start' }); } }));
        } else {
          el = h('div', attrs);
        }
        el.append(h('div', { class: 'rp-kpi-l' }, t), h('div', { class: 'rp-kpi-v' }, nOrNa(v)), h('div', { class: 'rp-kpi-s' }, sub));
        fila.append(el);
      });
      grupo.append(fila);
      cont.append(grupo);
    });
  }

  // ── gráficos ────────────────────────────────────────────────────────────
  // Los gráficos se dibujan al ancho de su contenedor; al cambiar el ancho de la ventana se redibujan.
  const dibujados = new Map();
  function recordar(fn, id, items, opts) { dibujados.set(id, () => fn(id, items, opts)); }
  let anchoPrevio = window.innerWidth, esperaResize = null;
  window.addEventListener('resize', () => {
    clearTimeout(esperaResize);
    esperaResize = setTimeout(() => {
      if (window.innerWidth === anchoPrevio) return;
      anchoPrevio = window.innerWidth;
      dibujados.forEach(redibujar => redibujar());
    }, 150);
  });
  function sinDatos(cont, variable) {
    const disponible = !variable || (datos.disponibilidad[variable] || 0) >= 1;
    cont.append(h('p', { class: 'rp-empty' }, disponible ? 'Sin registros con estos filtros.' : NO_DISP + ' en la fuente de este municipio.'));
  }
  // Barras horizontales: etiqueta | barra | valor (participación)
  function barrasH(id, items, opts) {
    const cont = vaciar($(id));
    if (!items || !items.length) { sinDatos(cont, opts.variable); return; }
    recordar(barrasH, id, items, opts);
    // Ancho real del contenedor: el texto queda a su tamaño en pantalla (no se agranda en 1920 px
    // ni se vuelve ilegible en 320 px, como pasaba al escalar un viewBox fijo).
    const W = Math.max(280, cont.clientWidth || 760), R = W < 480 ? 92 : 120, fila = 28;
    const L = Math.min(opts.etiqueta || 300, Math.round(W * 0.42));
    const maxCar = Math.max(12, Math.floor(L / 6.6));
    const H = items.length * fila + 6;
    const max = Math.max(...items.map(i => i.n)) || 1;
    const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img', 'aria-label': opts.titulo });
    items.forEach((it, i) => {
      const y = i * fila + 4, w = Math.max(2, (W - L - R) * it.n / max);
      const sel = opts.seleccionado && opts.seleccionado === it.clave;
      const g = s('g', { class: 'band' });
      const txt = it.etiqueta.length > maxCar ? it.etiqueta.slice(0, maxCar - 1) + '…' : it.etiqueta;
      g.append(s('text', { x: L - 8, y: y + 15, 'text-anchor': 'end', class: 't-ink' }, txt));
      g.append(s('rect', { x: L, y: y + 3, width: w, height: fila - 10, rx: 3, fill: sel ? COLOR_SEL : (it.clave === '_OTRAS' || it.clave === 'SIN' ? COLOR_SUAVE : COLOR), class: 'mark mark-h' }));
      g.append(s('text', { x: L + w + 6, y: y + 15, class: 't-2' }, `${nf.format(it.n)} (${pf(it.pct)})`));
      const clicable = opts.alClic && it.clave !== '_OTRAS';
      const hit = s('rect', { x: 0, y: y, width: W, height: fila, class: 'hit', tabindex: clicable ? '0' : '-1', role: clicable ? 'button' : 'presentation' });
      hit.append(s('title', {}, `${it.etiqueta}: ${nf.format(it.n)} (${pf(it.pct)})`));
      if (clicable) {
        const ir = () => opts.alClic(sel ? null : it.clave);
        hit.addEventListener('click', ir);
        hit.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ir(); } });
      }
      g.append(hit);
      svg.append(g);
    });
    cont.append(svg);
  }
  // Columnas verticales (series por año o tamaño)
  function columnas(id, items, opts) {
    const cont = vaciar($(id));
    if (!items || !items.length || !items.some(i => i.n)) { sinDatos(cont, opts.variable); return; }
    recordar(columnas, id, items, opts);
    const W = Math.max(280, cont.clientWidth || 640), H = 220, B = 34, T = 18, n = items.length, paso = (W - 20) / n;
    const max = Math.max(...items.map(i => i.n)) || 1;
    const svg = s('svg', { viewBox: `0 0 ${W} ${H + B}`, width: W, height: H + B, role: 'img', 'aria-label': opts.titulo });
    svg.append(s('line', { x1: 10, x2: W - 10, y1: H, y2: H, class: 'axis' }));
    items.forEach((it, i) => {
      const x = 10 + i * paso + paso * 0.15, w = paso * 0.7, alto = (H - T) * it.n / max;
      const sel = opts.seleccionado && opts.seleccionado === it.clave;
      svg.append(s('rect', { x, y: H - alto, width: w, height: Math.max(alto, it.n ? 2 : 0), rx: 3, fill: sel ? COLOR_SEL : (it.clave === 'SIN_INFO' || it.clave === 'SIN' ? COLOR_SUAVE : COLOR), class: 'mark mark-v' }));
      if (it.n) svg.append(s('text', { x: x + w / 2, y: H - alto - 4, 'text-anchor': 'middle', class: 't-total' }, nf.format(it.n)));
      svg.append(s('text', { x: x + w / 2, y: H + 16, 'text-anchor': 'middle', class: 't-2' }, it.etiqueta.length > Math.max(4, Math.floor(paso / 7)) ? it.etiqueta.slice(0, Math.max(3, Math.floor(paso / 7) - 1)) + '…' : it.etiqueta));
      if (opts.alClic && it.n) {
        const hit = s('rect', { x: x - 2, y: T - 4, width: w + 4, height: H - T + 24, class: 'hit', tabindex: '0', role: 'button' });
        hit.append(s('title', {}, `${it.etiqueta}: ${nf.format(it.n)}`));
        const ir = () => opts.alClic(sel ? null : it.clave);
        hit.addEventListener('click', ir);
        hit.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); ir(); } });
        svg.append(hit);
      }
    });
    cont.append(svg);
  }
  // Anillo para pocas categorías (≤ 6); si hay más se usan barras
  function anillo(id, items, opts) {
    if (!items || items.length > 6) { barrasH(id, items, opts); return; }
    const cont = vaciar($(id));
    if (!items.length) { sinDatos(cont, opts.variable); return; }
    const total = items.reduce((a, i) => a + i.n, 0) || 1;
    const R = 80, r = 50, C = 100;
    const svg = s('svg', { viewBox: '0 0 200 200', role: 'img', 'aria-label': opts.titulo, class: 'car-anillo' });
    let a0 = -Math.PI / 2;
    items.forEach((it, i) => {
      const a1 = a0 + 2 * Math.PI * it.n / total;
      const large = (a1 - a0) > Math.PI ? 1 : 0;
      const p = (rad, ang) => `${C + rad * Math.cos(ang)} ${C + rad * Math.sin(ang)}`;
      const d = items.length === 1
        ? `M ${C} ${C - R} A ${R} ${R} 0 1 1 ${C - 0.01} ${C - R} L ${C - 0.01} ${C - r} A ${r} ${r} 0 1 0 ${C} ${C - r} Z`
        : `M ${p(R, a0)} A ${R} ${R} 0 ${large} 1 ${p(R, a1)} L ${p(r, a1)} A ${r} ${r} 0 ${large} 0 ${p(r, a0)} Z`;
      const path = s('path', { d, fill: PALETA[i], stroke: '#fff', 'stroke-width': 2, class: 'mark' });
      path.append(s('title', {}, `${it.etiqueta}: ${nf.format(it.n)} (${pf(it.pct)})`));
      svg.append(path);
      a0 = a1;
    });
    svg.append(s('text', { x: C, y: C + 2, 'text-anchor': 'middle', class: 't-total' }, nf.format(total)));
    const ley = h('ul', { class: 'car-leyenda' }, items.map((it, i) =>
      h('li', null, h('span', { class: 'rp-dot', style: 'background:' + PALETA[i] }),
        h('button', { type: 'button', class: 'car-ley-btn', onclick: () => opts.alClic && opts.alClic(it.clave) }, it.etiqueta), ' ',
        h('b', null, nf.format(it.n)), h('span', { class: 'car-pct' }, ' ' + pf(100 * it.n / total)))));
    cont.append(h('div', { class: 'car-anillo-wrap' }, svg, ley));
  }
  function tabla(id, encabezados, filas, numericas) {
    const cont = vaciar($(id));
    if (!filas.length) { sinDatos(cont); return; }
    const t = h('table', { class: 'rp-table' },
      h('thead', null, h('tr', null, encabezados.map((e, i) => h('th', { class: numericas.includes(i) ? 'num' : null, scope: 'col' }, e)))),
      h('tbody', null, filas.map(f => h('tr', null, f.map((v, i) => h('td', { class: numericas.includes(i) ? 'num' : null }, v))))));
    cont.append(h('div', { class: 'rp-table-scroll' }, t));
  }

  function pintarGraficos() {
    const d = datos.dist;
    const u = datos.unidades[datos.unidad].toLowerCase();
    $('t-actividad').textContent = `${datos.unidades[datos.unidad]} por actividad económica`;
    if (st.tablaActividad) {
      tabla('g-actividad', ['Código y actividad', 'Cantidad', 'Participación'],
        d.actividad_completa.map(x => [x.etiqueta, nf.format(x.n), pf(x.pct)]), [1, 2]);
    } else {
      barrasH('g-actividad', d.actividad, { titulo: `${u} por actividad`, variable: 'ciiu', etiqueta: 340, seleccionado: st.f.ciiu, alClic: c => filtrar({ ciiu: c }) });
    }
    const b = $('b-actividad-tabla');
    b.setAttribute('aria-pressed', String(st.tablaActividad));
    b.textContent = st.tablaActividad ? 'Ver gráfico' : 'Ver todas en tabla';
    $('h-actividad').textContent = (st.f.alcance === 'cualquiera'
      ? 'Cada unidad aparece en todas sus actividades: las participaciones no suman 100 %. '
      : 'Según la actividad principal. ') + 'Haga clic en una barra para filtrar.';
    barrasH('g-seccion', d.seccion, { titulo: 'Por sector', variable: 'ciiu', etiqueta: 300, seleccionado: st.f.seccion, alClic: c => filtrar({ seccion: c }) });
    barrasH('g-estado', d.estado, { titulo: 'Por estado', etiqueta: 300, seleccionado: st.f.estado, alClic: c => filtrar({ estado: c }) });
    anillo('g-gastro', d.gastro, { titulo: 'Gastronomía por categoría', variable: 'ciiu', etiqueta: 300, alClic: c => filtrar({ gastro: c }) });
    columnas('g-tamano', d.tamano, { titulo: 'Contribuyentes por segmento estimado según ICA', variable: 'ingresos', seleccionado: st.f.tamano, alClic: c => filtrar({ tamano: c, estado: 'ACTIVO' }) });
    const ts = vaciar($('g-tamano-sector'));
    if (d.tamano_sector && d.tamano_sector.cols.length) {
      const c = d.tamano_sector;
      const t = h('table', { class: 'rp-table car-cruce', 'aria-label': 'Tamaño por sector' },
        h('caption', null, 'Tamaño por sector del Decreto 957 (contribuyentes activos)'),
        h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'Tamaño'), c.etiquetas_cols.map(x => h('th', { class: 'num', scope: 'col' }, x)))),
        h('tbody', null, c.filas.map((f, i) => h('tr', null, h('th', { scope: 'row' }, c.etiquetas_filas[i]), c.celdas[i].map(v => h('td', { class: 'num' }, nf.format(v)))))));
      ts.append(h('div', { class: 'rp-table-scroll' }, t));
    }
    tabla('g-comercial', ['Categoría', 'Empresas confirmadas', 'Establecimientos confirmados', 'Candidatas', 'Pendientes de validación', 'Rechazadas'],
      d.comercial.map(x => [x.etiqueta, nf.format(x.confirmadas_empresas), nf.format(x.confirmados_establecimientos), nf.format(x.candidatos_empresas),
        nf.format(x.pendientes_empresas), nf.format(x.rechazadas_empresas)]), [1, 2, 3, 4, 5]);
    columnas('g-inicio', d.inicio, { titulo: 'Registros por año de inicio', variable: 'fecha_inicio', seleccionado: st.f.ano_inicio, alClic: c => filtrar({ ano_inicio: c }) });
  }

  function pintarCalidad() {
    const cont = vaciar($('g-calidad'));
    const t = h('table', { class: 'rp-table' }, h('tbody', null, datos.calidad.items.map(x =>
      h('tr', null, h('td', null, x.nombre), h('td', { class: 'num' }, nOrNa(x.valor))))));
    const nombres = { documento: 'Documento', estado: 'Estado (RIT)', posee_establecimiento: 'Establecimiento de comercio', ciiu: 'Actividad económica', ingresos: 'Ingresos (ICA anual)', fecha_inicio: 'Fecha de inicio', naturaleza: 'Naturaleza jurídica', barrio: 'Barrio', sedes: 'Sedes' };
    const cob = h('div', { class: 'car-cobertura' }, h('h3', { class: 'car-kpi-grupo-t' }, 'Cobertura de cada variable'),
      Object.entries(datos.calidad.cobertura).filter(([k]) => k !== 'registros').map(([k, v]) =>
        h('div', { class: 'car-cob' }, h('span', null, nombres[k] || k), h('div', { class: 'rp-meter', role: 'meter', 'aria-valuenow': v, 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-label': nombres[k] || k },
          h('i', { style: `width:${Math.min(100, v)}%;background:${v >= 60 ? COLOR : '#eb6834'}` })), h('b', null, pf(v)))));
    cont.append(h('div', { class: 'car-calidad-grid' }, h('div', { class: 'rp-table-scroll' }, t), cob));
  }

  // ── explorador ──────────────────────────────────────────────────────────
  const COLS_KEY = 'car-columnas-v1';
  const COLS_DEF = ['documento', 'nombre', 'nombre_comercial', 'estado', 'ciiu_principal', 'ciiu_principal_desc', 'gastro', 'tamano_txt', 'candidato_txt'];
  let visibles = null;
  try { visibles = JSON.parse(localStorage.getItem(COLS_KEY) || 'null'); } catch (e) { visibles = null; }
  async function explorar() {
    const url = root.dataset.detalle;
    if (!url || !$('exp-cuerpo')) return;
    const cont = $('exp-cuerpo');
    cont.setAttribute('aria-busy', 'true');
    try {
      const r = await fetch(url + '?' + params({ pagina: st.pagina, orden: st.orden }).toString(), { credentials: 'same-origin' });
      if (!r.ok) throw new Error();
      const d = await r.json();
      pintarExplorador(d);
    } catch (e) {
      vaciar(cont).append(h('p', { class: 'rp-empty' }, 'No se pudo cargar el detalle.'));
    } finally { cont.removeAttribute('aria-busy'); }
  }
  function pintarExplorador(d) {
    const cols = d.columnas;
    if (!visibles) visibles = COLS_DEF.filter(c => cols.some(([k]) => k === c));
    const menu = vaciar($('exp-columnas'));
    cols.forEach(([k, n]) => {
      const id = 'col-' + k;
      menu.append(h('label', { class: 'car-col-op', for: id }, h('input', { type: 'checkbox', id, checked: visibles.includes(k), onchange: e => {
        visibles = e.target.checked ? visibles.concat([k]) : visibles.filter(x => x !== k);
        try { localStorage.setItem(COLS_KEY, JSON.stringify(visibles)); } catch (err) { /* sin almacenamiento */ }
        pintarExplorador(d);
      } }), ' ', n));
    });
    const usar = cols.filter(([k]) => visibles.includes(k));
    const cont = vaciar($('exp-cuerpo'));
    if (!d.filas.length) { cont.append(h('p', { class: 'rp-empty' }, 'Ningún registro cumple los filtros.')); }
    else {
      const campo = st.orden.replace('-', ''), desc = st.orden.startsWith('-');
      const thead = h('tr', null, usar.map(([k, n]) => h('th', { scope: 'col', 'aria-sort': campo === k ? (desc ? 'descending' : 'ascending') : 'none' },
        h('button', { type: 'button', class: 'car-sort', onclick: () => { st.orden = (campo === k && !desc) ? '-' + k : k; explorar(); } }, n, campo === k ? (desc ? ' ▼' : ' ▲') : ''))));
      const num = new Set(['ingresos_totales', 'ingresos_municipio', 'sedes', 'ano_ingresos']);
      const cuerpo = d.filas.map(f => h('tr', null, usar.map(([k]) => {
        let v = f[k];
        if ((k === 'ingresos_totales' || k === 'ingresos_municipio') && v !== null && v !== undefined) v = '$ ' + nf.format(Math.round(v));
        return h('td', { class: num.has(k) ? 'num' : null }, v === null || v === undefined ? '' : v);
      })));
      cont.append(h('table', { class: 'rp-table car-exp' }, h('thead', null, thead), h('tbody', null, cuerpo)));
    }
    const pag = vaciar($('exp-paginas'));
    pag.append(h('span', { class: 'car-total' }, `${nf.format(d.total)} registros · página ${d.pagina} de ${d.paginas}`));
    const ir = p => { st.pagina = p; explorar(); };
    pag.append(h('button', { type: 'button', class: 'rp-btn', disabled: d.pagina <= 1, onclick: () => ir(d.pagina - 1) }, '‹ Anterior'));
    pag.append(h('button', { type: 'button', class: 'rp-btn', disabled: d.pagina >= d.paginas, onclick: () => ir(d.pagina + 1) }, 'Siguiente ›'));
  }

  function pintar() {
    pintarFiltros();
    pintarKpis();
    pintarGraficos();
    pintarCalidad();
    explorar();
  }

  $('b-actividad-tabla').addEventListener('click', () => { st.tablaActividad = !st.tablaActividad; pintarGraficos(); });
  const sel = $('car-municipio');
  if (sel) sel.addEventListener('change', () => { window.location.search = '?municipio=' + encodeURIComponent(sel.value); });
  const q = $('car-q');
  if (q) {
    q.value = st.f.q || '';
    let t = null;
    q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => filtrar({ q: q.value.trim() || null }), 350); });
  }
  pintar();
})();
