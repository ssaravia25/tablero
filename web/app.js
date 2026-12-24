'use strict';

/* Configuración ------------------------------------------------------ */
const COLS = [
  { key: 'backlog', label: 'Backlog', empty: 'Ideas para más adelante.' },
  { key: 'todo', label: 'Por hacer', empty: 'Nada pendiente.' },
  { key: 'doing', label: 'En curso', empty: 'Nada en curso.' },
  { key: 'waiting', label: 'En espera', empty: 'Nada esperando a terceros.' },
  { key: 'done', label: 'Hecho', empty: 'Aún no se cierra nada.' },
];
const LABEL = Object.fromEntries(COLS.map(c => [c.key, c.label]));
const PRIO = { 1: 'Alta', 2: 'Media', 3: 'Baja' };
const DONE_DAYS = 14;
const POLL_MS = 2500;
const DAY = 864e5;

const S = {
  tasks: [], areas: [], rev: null, view: 'board',
  q: '', area: '', special: null, showAllDone: false,
  openId: null, drawerDirty: false, drawerRefs: null,
  dragId: null, pendingRender: false,
  composer: null, drafts: {},
  stats: null, feedActor: '', online: true,
};

/* Utilidades --------------------------------------------------------- */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else if (k === 'value') el.value = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const SVGNS = 'http://www.w3.org/2000/svg';
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
}
function icon(name) {
  const paths = {
    alert: 'M8 1.5 15 14H1L8 1.5Zm0 4.2v4.1m0 1.9v.1',
    wing: 'M1 11.5C3 6 7.5 3.2 15 3c-1.6 1.3-2.4 2.2-2.6 3 1.2-.4 2.4-.6 3.6-.6-1.4 1.4-3 2.3-4.8 2.8 1.1.1 2 .3 3 .7-2.4 1.8-5.7 2.9-9 2.9-1.8 0-3.2-.1-4.2-.3Z',
  };
  if (name === 'alert') {
    return s('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' },
      s('path', { d: paths.alert, fill: 'none', stroke: 'currentColor', 'stroke-width': '1.6', 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }));
  }
  return s('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, s('path', { d: paths[name] }));
}

const norm = str => String(str || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
const pad = n => String(n).padStart(2, '0');
const isoDate = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const todayISO = () => isoDate(new Date());
const parseTs = ts => new Date(ts).getTime();
function fmtDate(iso) { if (!iso) return ''; const [y, m, d] = iso.slice(0, 10).split('-'); return `${d}-${m}-${y}`; }
function fmtShort(iso) { const [, m, d] = iso.slice(0, 10).split('-'); return `${d}-${m}`; }
function fmtDateTime(ts) { return `${fmtDate(ts)} ${ts.slice(11, 16)}`; }
function daysBetween(a, b) {
  return Math.round((new Date(b.slice(0, 10) + 'T12:00:00') - new Date(a.slice(0, 10) + 'T12:00:00')) / DAY);
}
function duePhrase(due) {
  const n = daysBetween(todayISO(), due);
  if (n < -1) return { cls: 'over', text: `Vencida hace ${-n} d` };
  if (n === -1) return { cls: 'over', text: 'Venció ayer' };
  if (n === 0) return { cls: 'today', text: 'Vence hoy' };
  if (n === 1) return { cls: 'soon', text: 'Vence mañana' };
  if (n <= 7) return { cls: 'soon', text: `Vence en ${n} d` };
  return { cls: '', text: `Vence ${fmtDate(due)}` };
}
function ago(ts) {
  const sec = (Date.now() - parseTs(ts)) / 1000;
  if (sec < 60) return 'recién';
  if (sec < 3600) return `hace ${Math.floor(sec / 60)} min`;
  if (sec < 86400) return `hace ${Math.floor(sec / 3600)} h`;
  const d = Math.floor(sec / 86400);
  return d === 1 ? 'ayer' : `hace ${d} d`;
}
const fmtNum = (x, dec = 1) => x.toFixed(dec).replace('.', ',');
const MD_LINK = /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g;
const plainTitle = text => String(text || '').replace(MD_LINK, '$1');
function richTitle(text) {
  const out = [];
  let last = 0;
  for (const m of String(text || '').matchAll(MD_LINK)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(h('a', {
      href: m[2], target: '_blank', rel: 'noopener noreferrer', draggable: 'false', text: m[1],
      onclick: e => e.stopPropagation(),
    }));
    last = m.index + m[0].length;
  }
  if (last < String(text || '').length) out.push(text.slice(last));
  return out;
}
const actorName = a => (a === 'hermes' ? 'Hermes' : a === 'sergio' ? 'Sergio' : (a || '?').replace(/^./, c => c.toUpperCase()));
const plural = (n, one, many) => (n === 1 ? one : many);
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* sin almacenamiento */ } },
};

async function api(method, path, body) {
  const opt = { method, cache: 'no-store', headers: {} };
  if (body !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch { /* respuesta vacía */ }
  if (!r.ok) throw new Error((data && data.error) || `Error ${r.status}`);
  return data;
}

let toastTimer;
function toast(msg, action) {
  const el = $('#toast');
  el.replaceChildren(h('span', { text: msg }));
  if (action) el.append(h('button', { type: 'button', text: action.label, onclick: () => { el.hidden = true; action.run(); } }));
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, action ? 7000 : 3200);
}

/* Datos -------------------------------------------------------------- */
async function load() {
  const d = await api('GET', '/api/tasks');
  S.tasks = d.tasks;
  S.areas = d.areas;
  S.rev = d.rev;
  S.done7 = d.done_7d;
  fillAreas();
  render();
}
async function loadStats() {
  S.stats = await api('GET', '/api/stats');
}
function fillAreas() {
  const sel = $('#areaFilter');
  const current = S.area;
  const all = [...new Set([...S.areas, ...(current ? [current] : [])])];
  sel.replaceChildren(h('option', { value: '', text: 'Todas las áreas' }), ...all.map(a => h('option', { value: a, text: a })));
  sel.value = current;
  let dl = $('#areaList');
  if (!dl) { dl = h('datalist', { id: 'areaList' }); document.body.append(dl); }
  dl.replaceChildren(...S.areas.map(a => h('option', { value: a })));
}

function hermesRecent(t) {
  return t.last_actor === 'hermes' && t.last_event_at && Date.now() - parseTs(t.last_event_at) < DAY;
}
function matches(t) {
  if (S.area && t.area !== S.area) return false;
  if (S.q) {
    const hay = norm(`${t.title} ${t.notes} ${t.area} #${t.id}`);
    if (!norm(S.q).split(/\s+/).every(w => hay.includes(w))) return false;
  }
  const t0 = todayISO();
  if (S.special === 'overdue') return t.status !== 'done' && t.due && t.due < t0;
  if (S.special === 'soon') return t.status !== 'done' && t.due && t.due >= t0 && daysBetween(t0, t.due) <= 7;
  if (S.special === 'hermes') return hermesRecent(t);
  return true;
}

/* Render general ----------------------------------------------------- */
function render() {
  if (S.dragId) { S.pendingRender = true; return; }
  renderPulse();
  if (S.view === 'board') renderBoard(); else renderDash();
}

function setView(v) {
  S.view = v;
  store.set('tablero.view', v);
  $$('.tabs button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.view === v)));
  $('#board').hidden = v !== 'board';
  $('#dash').hidden = v !== 'dash';
  if (v === 'dash') { loadStats().then(render).catch(e => toast(e.message)); }
  render();
}

function renderPulse() {
  const p = $('#pulse');
  p.replaceChildren();
  if (S.rev === null) return;
  if (!S.tasks.length) {
    p.append('Tablero vacío. Escribe la primera tarjeta en Por hacer, o pídesela a Hermes.');
    return;
  }
  const t0 = todayISO();
  const open = S.tasks.filter(t => t.status !== 'done');
  const doing = open.filter(t => t.status === 'doing').length;
  const waiting = open.filter(t => t.status === 'waiting').length;
  const over = open.filter(t => t.due && t.due < t0).length;
  const soon = open.filter(t => t.due && t.due >= t0 && daysBetween(t0, t.due) <= 7).length;
  const done7 = S.done7 || 0;
  const hermes = S.tasks.filter(hermesRecent).length;
  const strong = n => h('strong', { class: 'num', text: n });
  const hit = (key, text, cls) => h('button', {
    type: 'button', class: `hit ${cls || ''}`, text, 'aria-pressed': String(S.special === key),
    onclick: () => { S.special = S.special === key ? null : key; if (S.view !== 'board') setView('board'); else render(); },
  });

  p.append(strong(open.length), plural(open.length, ' abierta', ' abiertas'));
  const states = [];
  if (doing) states.push([strong(doing), ' en curso']);
  if (waiting) states.push([strong(waiting), ' en espera']);
  states.forEach((st, i) => p.append(i === 0 ? ', ' : ' y ', ...st));
  p.append('. ');
  const alerts = [];
  if (over) alerts.push(hit('overdue', `${over} ${plural(over, 'vencida', 'vencidas')}`, 'is-over'));
  if (soon) alerts.push(hit('soon', `${soon} ${plural(soon, 'vence', 'vencen')} en los próximos 7 días`));
  if (alerts.length) { alerts.forEach((a, i) => p.append(i ? ' y ' : '', a)); p.append('. '); }
  else p.append('Nada vencido. ');
  p.append(strong(done7), `${plural(done7, ' cerrada', ' cerradas')} en los últimos 7 días.`);
  if (hermes) p.append(' ', hit('hermes', `Hermes tocó ${hermes} ${plural(hermes, 'tarjeta', 'tarjetas')} en las últimas 24 h`), '.');
  if (S.special) p.append(h('button', { type: 'button', class: 'link clear', text: 'Quitar filtro', onclick: () => { S.special = null; render(); } }));
}

/* Tablero ------------------------------------------------------------ */
function renderBoard() {
  const board = $('#board');
  const active = document.activeElement;
  const composerFocused = active && active.closest && active.closest('.composer') ? S.composer : null;
  const scrolls = Object.fromEntries($$('.list', board).map(l => [l.dataset.status, l.scrollTop]));
  const boardScroll = board.scrollLeft;
  const visible = S.tasks.filter(matches);
  board.replaceChildren();

  for (const c of COLS) {
    let items = visible.filter(t => t.status === c.key);
    const total = items.length;
    let hiddenOld = 0;
    if (c.key === 'done') {
      items.sort((a, b) => (b.completed_at || '').localeCompare(a.completed_at || ''));
      if (!S.showAllDone) {
        const limit = Date.now() - DONE_DAYS * DAY;
        const recent = items.filter(t => t.completed_at && parseTs(t.completed_at) >= limit);
        hiddenOld = items.length - recent.length;
        items = recent;
      }
    } else {
      items.sort((a, b) => a.position - b.position || a.id - b.id);
    }

    const list = h('div', { class: 'list', 'data-status': c.key }, items.map(cardEl));
    if (!items.length) list.append(h('p', { class: 'empty', text: S.q || S.area || S.special ? 'Sin coincidencias.' : c.empty }));
    wireDrop(list);

    const head = h('header', { class: 'col-head' },
      h('h2', { text: c.label }),
      h('span', { class: 'count', text: total }),
      c.key === 'done' && total ? h('button', { type: 'button', class: 'link small', text: 'Archivar todas', onclick: archiveDone }) : null);

    let foot;
    if (c.key === 'done') {
      foot = h('div', { class: 'col-foot' },
        hiddenOld ? h('button', { type: 'button', class: 'link small', text: `Mostrar ${hiddenOld} ${plural(hiddenOld, 'anterior', 'anteriores')} a ${DONE_DAYS} días`, onclick: () => { S.showAllDone = true; render(); } })
          : S.showAllDone ? h('button', { type: 'button', class: 'link small', text: `Mostrar solo los últimos ${DONE_DAYS} días`, onclick: () => { S.showAllDone = false; render(); } }) : null);
    } else {
      foot = composer(c.key, composerFocused === c.key);
    }
    board.append(h('section', { class: 'col', 'data-status': c.key, 'aria-label': c.label }, head, list, foot));
  }
  $$('.list', board).forEach(l => { if (scrolls[l.dataset.status]) l.scrollTop = scrolls[l.dataset.status]; });
  board.scrollLeft = boardScroll;
}

function cardEl(t) {
  const meta = [h('span', { class: 'id', text: `#${t.id}` })];
  if (t.area) meta.push(h('span', { class: 'chip', text: t.area }));
  if (t.priority === 1) meta.push(h('span', { class: 'prio-high', text: 'Alta' }));
  if (t.priority === 3) meta.push(h('span', { class: 'prio-low', text: 'Baja' }));
  if (t.due && t.status !== 'done') {
    const d = duePhrase(t.due);
    meta.push(h('span', { class: `due ${d.cls}`, title: `Vence el ${fmtDate(t.due)}` }, d.cls === 'over' ? icon('alert') : null, d.text));
  }
  if (t.status === 'done' && t.completed_at) meta.push(h('span', { text: `Cerrada ${ago(t.completed_at)}` }));
  if (t.n_comments) meta.push(h('span', { text: `${t.n_comments} ${plural(t.n_comments, 'nota', 'notas')}` }));
  if (t.created_by === 'hermes' || hermesRecent(t)) {
    const why = t.created_by === 'hermes' ? 'Creada por Hermes' : `Hermes la modificó ${ago(t.last_event_at)}`;
    meta.push(h('span', { class: 'hermes-tag', title: why }, icon('wing'), 'Hermes'));
  }
  const el = h('article', {
    class: `card${t.status === 'done' ? ' is-done' : ''}`, draggable: 'true', tabindex: '0', 'data-id': t.id,
    'aria-label': `${plainTitle(t.title)}, ${LABEL[t.status]}. Enter abre el detalle; teclas 1 a 5 cambian de columna.`,
  }, h('p', { class: 'title' }, richTitle(t.title)), h('div', { class: 'meta' }, meta));
  el.addEventListener('click', () => openDrawer(t.id));
  el.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); openDrawer(t.id); }
    const n = Number(e.key);
    if (n >= 1 && n <= 5 && COLS[n - 1].key !== t.status) { e.preventDefault(); moveTask(t.id, { status: COLS[n - 1].key }); }
  });
  el.addEventListener('dragstart', e => {
    S.dragId = t.id;
    el.classList.add('dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', String(t.id));
  });
  el.addEventListener('dragend', () => {
    el.classList.remove('dragging');
    endDrag();
  });
  return el;
}

function endDrag() {
  S.dragId = null;
  $$('.ph').forEach(p => p.remove());
  $$('.list.over').forEach(l => l.classList.remove('over'));
  if (S.pendingRender) { S.pendingRender = false; render(); }
}

function neighbour(ph, dir) {
  let el = dir < 0 ? ph.previousElementSibling : ph.nextElementSibling;
  while (el && !(el.classList.contains('card') && !el.classList.contains('dragging'))) {
    el = dir < 0 ? el.previousElementSibling : el.nextElementSibling;
  }
  return el;
}
const posOf = el => { const t = S.tasks.find(x => x.id === Number(el.dataset.id)); return t ? t.position : null; };

function wireDrop(list) {
  list.addEventListener('dragover', e => {
    if (!S.dragId) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    $$('.list.over').forEach(l => l !== list && l.classList.remove('over'));
    list.classList.add('over');
    const ph = $('.ph') || h('div', { class: 'ph' });
    if (list.dataset.status === 'done') {
      if (list.firstElementChild !== ph) list.prepend(ph);
      return;
    }
    const after = $$('.card:not(.dragging)', list).find(c => {
      const r = c.getBoundingClientRect();
      return e.clientY < r.top + r.height / 2;
    });
    if (after) { if (after.previousElementSibling !== ph) list.insertBefore(ph, after); }
    else if (list.lastElementChild !== ph) list.append(ph);
  });
  list.addEventListener('dragleave', e => {
    if (!list.contains(e.relatedTarget)) list.classList.remove('over');
  });
  list.addEventListener('drop', e => {
    e.preventDefault();
    const id = S.dragId;
    if (!id) return;
    const status = list.dataset.status;
    const body = { status };
    const ph = $('.ph', list);
    if (status !== 'done' && ph) {
      const prev = neighbour(ph, -1);
      const next = neighbour(ph, 1);
      const pp = prev ? posOf(prev) : null;
      const np = next ? posOf(next) : null;
      body.position = pp != null && np != null ? (pp + np) / 2 : pp != null ? pp + 1 : np != null ? np - 1 : 1;
    }
    endDrag();
    moveTask(id, body);
  });
}

async function moveTask(id, body) {
  const t = S.tasks.find(x => x.id === id);
  if (t) {
    if (body.status === 'done' && t.status !== 'done') t.completed_at = new Date().toISOString().slice(0, 19);
    if (body.status && body.status !== 'done') t.completed_at = null;
    Object.assign(t, body);
    render();
  }
  try {
    await api('PATCH', `/api/tasks/${id}`, body);
  } catch (e) {
    toast(e.message);
  }
  await refresh(true);
}

function composer(status, focusNow) {
  const wrap = h('div', { class: 'composer' });
  const ta = h('textarea', {
    rows: 2, placeholder: 'Título  #área  !alta  @viernes',
    'aria-label': `Nueva tarjeta en ${LABEL[status]}. Puedes escribir #área, !alta y @fecha.`,
  });
  const openBtn = h('button', { type: 'button', class: 'add', text: '+ Agregar tarjeta', onclick: () => open(true) });
  const form = h('form', { class: 'composer-form' }, ta,
    h('div', { class: 'composer-row' },
      h('button', { type: 'submit', class: 'primary small', text: 'Agregar' }),
      h('button', { type: 'button', class: 'link small', text: 'Cancelar', onclick: close }),
      h('span', { class: 'hint', text: 'Enter agrega' })));
  form.addEventListener('submit', e => { e.preventDefault(); submit(); });
  ta.addEventListener('input', () => { S.drafts[status] = ta.value; });
  ta.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
    if (e.key === 'Escape') { e.stopPropagation(); close(); }
  });
  function open(focus) {
    if (S.composer && S.composer !== status) S.drafts[S.composer] = S.drafts[S.composer] || '';
    S.composer = status;
    ta.value = S.drafts[status] || '';
    wrap.replaceChildren(form);
    if (focus) { ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length); }
  }
  function close() {
    S.composer = null;
    S.drafts[status] = '';
    wrap.replaceChildren(openBtn);
  }
  async function submit() {
    const text = ta.value.trim();
    if (!text) return;
    ta.disabled = true;
    try {
      const t = await api('POST', '/api/tasks', { text, status });
      S.drafts[status] = '';
      ta.value = '';
      S.tasks.push(t);
      render();
      refresh(true);
    } catch (e) {
      toast(e.message);
    } finally {
      ta.disabled = false;
    }
  }
  wrap.open = open;
  if (S.composer === status) open(focusNow); else wrap.append(openBtn);
  return wrap;
}

async function archiveDone() {
  const n = S.tasks.filter(t => t.status === 'done').length;
  if (!confirm(`¿Archivar las ${n} tarjetas de Hecho? Salen del tablero pero siguen contando en el seguimiento.`)) return;
  try {
    const r = await api('POST', '/api/archive-done', {});
    toast(`${r.archived} ${plural(r.archived, 'tarjeta archivada', 'tarjetas archivadas')}`);
  } catch (e) { toast(e.message); }
  refresh(true);
}

/* Detalle ------------------------------------------------------------ */
async function openDrawer(id) {
  if (S.openId && S.openId !== id && S.drawerDirty && !confirm('Hay cambios sin guardar. ¿Descartarlos?')) return;
  S.openId = id;
  S.drawerDirty = false;
  try {
    drawTask(await api('GET', `/api/tasks/${id}`));
  } catch (e) {
    toast(e.message);
    closeDrawer(true);
  }
}

function closeDrawer(force) {
  if (!force && S.drawerDirty && !confirm('Hay cambios sin guardar. ¿Descartarlos?')) return;
  const id = S.openId;
  S.openId = null;
  S.drawerDirty = false;
  S.drawerRefs = null;
  $('#drawer').hidden = true;
  $('#scrim').hidden = true;
  const card = id && $(`.card[data-id="${id}"]`);
  if (card) card.focus();
}

function autosize(ta) { ta.style.height = 'auto'; ta.style.height = `${ta.scrollHeight}px`; }

function drawTask(t) {
  const dr = $('#drawer');
  const title = h('textarea', { class: 'title-input', rows: 1, 'aria-label': 'Título', maxlength: 300 });
  title.value = t.title;
  const status = h('select', { 'aria-label': 'Estado' }, COLS.map(c => h('option', { value: c.key, text: c.label })));
  status.value = t.status;
  const prio = h('select', { 'aria-label': 'Prioridad' }, [1, 2, 3].map(p => h('option', { value: p, text: PRIO[p] })));
  prio.value = String(t.priority);
  const area = h('input', { type: 'text', list: 'areaList', placeholder: 'Sin área', value: t.area, maxlength: 40 });
  const due = h('input', { type: 'date', value: t.due || '' });
  const notes = h('textarea', { placeholder: 'Contexto, enlaces, próximos pasos', rows: 4 });
  notes.value = t.notes;
  const save = h('button', { type: 'button', class: 'primary', text: 'Guardar cambios', disabled: true });

  const fields = { title, status, prio, area, due, notes };
  const original = { title: t.title, status: t.status, prio: String(t.priority), area: t.area, due: t.due || '', notes: t.notes };
  const changed = () => Object.entries(fields).filter(([k, el]) => el.value.trim() !== String(original[k]).trim());
  const onEdit = () => { S.drawerDirty = changed().length > 0; save.disabled = !S.drawerDirty; };
  Object.values(fields).forEach(el => { el.addEventListener('input', onEdit); el.addEventListener('change', onEdit); });
  title.addEventListener('input', () => autosize(title));
  title.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); save.click(); } });

  save.addEventListener('click', async () => {
    const diff = changed();
    if (!diff.length) return;
    const map = { title: 'title', status: 'status', prio: 'priority', area: 'area', due: 'due', notes: 'notes' };
    const body = Object.fromEntries(diff.map(([k, el]) => [map[k], k === 'prio' ? Number(el.value) : el.value.trim()]));
    save.disabled = true;
    try {
      const updated = await api('PATCH', `/api/tasks/${t.id}`, body);
      S.drawerDirty = false;
      toast('Cambios guardados');
      await refresh(true);
      drawTask(await api('GET', `/api/tasks/${updated.id}`));
    } catch (e) {
      toast(e.message);
      save.disabled = false;
    }
  });

  const isDone = t.status === 'done';
  const quick = h('button', {
    type: 'button', class: 'secondary', text: isDone ? 'Reabrir' : 'Marcar como hecha',
    onclick: async () => {
      if (S.drawerDirty && !confirm('Hay cambios sin guardar que se perderán. ¿Continuar?')) return;
      S.drawerDirty = false;
      await moveTask(t.id, { status: isDone ? 'todo' : 'done' });
      toast(isDone ? 'Tarjeta reabierta en Por hacer' : 'Tarjeta marcada como hecha');
      openDrawer(t.id);
    },
  });
  const archive = h('button', {
    type: 'button', class: 'link', text: 'Archivar',
    onclick: async () => {
      try {
        await api('POST', `/api/tasks/${t.id}/archive`, { archived: true });
        closeDrawer(true);
        await refresh(true);
        toast(`Archivada «${t.title}»`, { label: 'Deshacer', run: async () => { await api('POST', `/api/tasks/${t.id}/archive`, { archived: false }); refresh(true); } });
      } catch (e) { toast(e.message); }
    },
  });
  const del = h('button', {
    type: 'button', class: 'link danger', text: 'Eliminar',
    onclick: async () => {
      if (!confirm(`¿Eliminar «${t.title}» definitivamente? No se puede deshacer. Si solo quieres sacarla de la vista, usa Archivar.`)) return;
      try {
        await api('DELETE', `/api/tasks/${t.id}`);
        closeDrawer(true);
        toast('Tarjeta eliminada');
        refresh(true);
      } catch (e) { toast(e.message); }
    },
  });

  const commentTa = h('textarea', { placeholder: 'Escribe una nota para el historial', rows: 2, 'aria-label': 'Nueva nota' });
  const commentBtn = h('button', {
    type: 'button', class: 'secondary small', text: 'Agregar nota',
    onclick: async () => {
      const text = commentTa.value.trim();
      if (!text) return;
      commentBtn.disabled = true;
      try {
        await api('POST', `/api/tasks/${t.id}/comments`, { text });
        commentTa.value = '';
        const fresh = await api('GET', `/api/tasks/${t.id}`);
        S.drawerRefs.history.replaceWith(historyEl(fresh.events));
        refresh(true);
      } catch (e) { toast(e.message); }
      commentBtn.disabled = false;
    },
  });
  commentTa.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commentBtn.click(); });

  const since = t.status === 'doing' || t.status === 'waiting' ? ` ${LABEL[t.status]} desde ${ago(t.status_changed_at)}.` : '';
  const byline = h('p', { class: 'byline' },
    `Creada por ${actorName(t.created_by)} el ${fmtDateTime(t.created_at)}.`,
    t.completed_at ? ` Cerrada el ${fmtDateTime(t.completed_at)}.` : since,
    t.archived ? ' Archivada.' : '');
  const history = historyEl(t.events);

  dr.replaceChildren(
    h('div', { class: 'drawer-head' },
      h('span', { class: 'num', text: `Tarjeta #${t.id}` }),
      h('button', { type: 'button', class: 'link', text: 'Cerrar', onclick: () => closeDrawer() })),
    h('div', { class: 'drawer-body' },
      title, byline,
      h('div', { class: 'fields' },
        h('label', { class: 'field' }, h('span', { text: 'Estado' }), status),
        h('label', { class: 'field' }, h('span', { text: 'Prioridad' }), prio),
        h('label', { class: 'field' }, h('span', { text: 'Área' }), area),
        h('div', { class: 'field' }, h('span', { text: 'Vence' }),
          h('div', { class: 'due-row' }, due, h('button', { type: 'button', class: 'link small', text: 'Quitar', onclick: () => { due.value = ''; onEdit(); } }))),
        h('label', { class: 'field wide' }, h('span', { text: 'Notas' }), notes)),
      h('div', { class: 'actions' }, save, quick, h('span', { class: 'spacer' }), archive, del),
      h('h3', { text: 'Historial' }),
      h('div', { class: 'comment-box' }, commentTa, h('div', { class: 'row' }, commentBtn)),
      history));
  S.drawerRefs = { history };
  dr.hidden = false;
  $('#scrim').hidden = false;
  autosize(title);
}

function eventSentence(e) {
  switch (e.kind) {
    case 'created': return `creó la tarjeta en ${LABEL[e.to_status] || e.to_status}`;
    case 'moved': return `la movió de ${LABEL[e.from_status]} a ${LABEL[e.to_status]}`;
    case 'edited': return `cambió ${e.detail}`;
    case 'comment': return 'anotó';
    case 'archived': return 'la archivó';
    case 'restored': return 'la restauró';
    case 'deleted': return 'la eliminó';
    default: return e.kind;
  }
}
function feedParts(e) {
  switch (e.kind) {
    case 'created': return ['creó', ` en ${LABEL[e.to_status] || e.to_status}`];
    case 'moved': return ['movió', ` a ${LABEL[e.to_status]}`];
    case 'edited': return ['editó', ` (${e.detail})`];
    case 'comment': return ['anotó en', ''];
    case 'archived': return ['archivó', ''];
    case 'restored': return ['restauró', ''];
    case 'deleted': return ['eliminó', ''];
    default: return [e.kind, ''];
  }
}
function avatar(actor) {
  return h('span', { class: `avatar${actor === 'hermes' ? ' is-hermes' : ''}`, 'aria-hidden': 'true', text: actorName(actor)[0] });
}
function historyEl(events) {
  const ul = h('ul', { class: 'history' });
  for (const e of events || []) {
    ul.append(h('li', {}, avatar(e.actor), h('div', {},
      h('div', {}, h('strong', { text: actorName(e.actor) }), ' ', eventSentence(e)),
      h('div', { class: 'when', title: fmtDateTime(e.at), text: `${fmtDateTime(e.at)}, ${ago(e.at)}` }),
      e.kind === 'comment' ? h('p', { class: 'said', text: e.detail }) : null)));
  }
  return ul;
}

async function refreshDrawer() {
  if (!S.openId) return;
  try {
    const t = await api('GET', `/api/tasks/${S.openId}`);
    if (S.drawerDirty) {
      if (S.drawerRefs) { const fresh = historyEl(t.events); S.drawerRefs.history.replaceWith(fresh); S.drawerRefs.history = fresh; }
    } else {
      const active = document.activeElement;
      const inDrawer = active && $('#drawer').contains(active) && active.tagName === 'TEXTAREA' && active.value.trim();
      if (!inDrawer) drawTask(t);
    }
  } catch {
    toast('La tarjeta abierta ya no existe.');
    closeDrawer(true);
  }
}

/* Seguimiento -------------------------------------------------------- */
function renderDash() {
  const root = $('#dash');
  const st = S.stats;
  if (!st) { root.replaceChildren(h('p', { class: 'none', text: 'Cargando…' })); return; }
  const c = st.counts;
  const hermes7 = st.actors_7d.hermes || 0;
  const sergio7 = st.actors_7d.sergio || 0;

  const tile = (v, k, n, cls) => h('div', { class: `tile ${cls || ''}` }, h('div', { class: 'v' }, v), h('div', { class: 'k', text: k }), n ? h('div', { class: 'n', text: n }) : null);
  const tiles = h('div', { class: 'tiles' },
    tile(st.open, plural(st.open, 'Abierta', 'Abiertas'), `${c.todo} por hacer, ${c.backlog} en backlog`),
    tile(c.doing, 'En curso', `${c.waiting} en espera`),
    tile([st.overdue.length ? icon('alert') : null, st.overdue.length], plural(st.overdue.length, 'Vencida', 'Vencidas'),
      `${st.due_soon.length} ${plural(st.due_soon.length, 'vence', 'vencen')} en 7 días`, st.overdue.length ? 'is-critical' : ''),
    tile(st.done_7d, 'Cerradas en 7 días', `${st.created_7d} ${plural(st.created_7d, 'creada', 'creadas')} en el mismo periodo`),
    tile(st.cycle_median_days == null ? 'Sin datos' : `${fmtNum(st.cycle_median_days)} d`, 'Ciclo mediano',
      st.cycle_sample ? `Desde que empieza hasta que se cierra; ${st.cycle_sample} ${plural(st.cycle_sample, 'tarjeta', 'tarjetas')} en 30 días` : 'Se calcula con lo cerrado en 30 días'),
    tile(hermes7, 'Cambios de Hermes en 7 días', `Sergio: ${sergio7}`, 'is-hermes'));

  const weekly = h('section', { class: 'panel span-7' },
    h('h2', { text: 'Creadas y cerradas por semana' }),
    h('p', { class: 'sub', text: 'Últimas 8 semanas, de lunes a domingo. Si lo creado supera a lo cerrado, la pila crece.' }),
    h('div', { class: 'legend' },
      h('span', {}, h('i', { style: 'background: var(--series-1)' }), 'Creadas'),
      h('span', {}, h('i', { style: 'background: var(--series-2)' }), 'Cerradas')),
    weeklyChart(st.weeks),
    h('details', { class: 'data' }, h('summary', { text: 'Ver datos' }),
      h('table', { class: 'list-table' },
        h('thead', {}, h('tr', {}, h('th', { text: 'Semana' }), h('th', { class: 'r', text: 'Creadas' }), h('th', { class: 'r', text: 'Cerradas' }))),
        h('tbody', {}, st.weeks.map(w => h('tr', {}, h('td', { text: `${fmtDate(w.start)} al ${fmtDate(w.end)}` }), h('td', { class: 'r', text: w.created }), h('td', { class: 'r', text: w.done })))))));

  const maxArea = Math.max(1, ...st.areas.map(a => a.open));
  const areas = h('section', { class: 'panel span-5' },
    h('h2', { text: 'Abiertas por área' }),
    h('p', { class: 'sub', text: 'Haz clic en un área para verla en el tablero.' }),
    st.areas.length ? h('div', { class: 'hbars' }, st.areas.slice(0, 10).map(a => h('div', {
      class: 'hbar', role: 'button', tabindex: '0', style: 'cursor:pointer', title: `${a.area}: ${a.open} abiertas`,
      onclick: () => goArea(a.area), onkeydown: e => { if (e.key === 'Enter') goArea(a.area); },
    }, h('span', { class: 'name', text: a.area }),
      h('span', { class: 'track' }, h('span', { class: 'bar', style: `width:${Math.max(2, (a.open / maxArea) * 82)}%` }), h('span', { class: 'count', text: a.open }))))) : h('p', { class: 'none', text: 'No hay tarjetas abiertas.' }));

  const row = (t, cells) => h('tr', { tabindex: '0', onclick: () => openDrawer(t.id), onkeydown: e => { if (e.key === 'Enter') openDrawer(t.id); } }, cells);
  const taskCell = t => h('td', {}, h('span', { class: 'muted num', text: `#${t.id} ` }), plainTitle(t.title), t.area ? h('span', { class: 'muted', text: `  ${t.area}` }) : null);

  const aging = h('section', { class: 'panel span-6' },
    h('h2', { text: 'Más tiempo en curso o en espera' }),
    h('p', { class: 'sub', text: 'Días desde que la tarjeta entró a su columna actual.' }),
    st.aging.length ? h('table', { class: 'list-table' },
      h('thead', {}, h('tr', {}, h('th', { text: 'Tarjeta' }), h('th', { text: 'Estado' }), h('th', { class: 'r', text: 'Días' }))),
      h('tbody', {}, st.aging.slice(0, 8).map(t => row(t, [taskCell(t), h('td', { text: LABEL[t.status] }), h('td', { class: 'r', text: fmtNum(t.days_in_status) })]))))
      : h('p', { class: 'none', text: 'Nada en curso ni en espera.' }));

  const upcoming = h('section', { class: 'panel span-6' },
    h('h2', { text: 'Vencimientos' }),
    h('p', { class: 'sub', text: 'Vencidas y lo que vence en las próximas 2 semanas.' }),
    st.upcoming.length ? h('table', { class: 'list-table' },
      h('thead', {}, h('tr', {}, h('th', { text: 'Tarjeta' }), h('th', { text: 'Estado' }), h('th', { text: 'Vence' }))),
      h('tbody', {}, st.upcoming.slice(0, 10).map(t => {
        const d = duePhrase(t.due);
        return row(t, [taskCell(t), h('td', { text: LABEL[t.status] }),
          h('td', {}, h('span', { class: `due ${d.cls}` }, d.cls === 'over' ? icon('alert') : null, d.text))]);
      })))
      : h('p', { class: 'none', text: 'Sin vencimientos en las próximas 2 semanas.' }));

  const events = st.activity.filter(e => !S.feedActor || e.actor === S.feedActor).slice(0, 25);
  const filt = (val, text) => h('button', { type: 'button', text, 'aria-pressed': String(S.feedActor === val), onclick: () => { S.feedActor = val; renderDash(); } });
  const feed = h('section', { class: 'panel span-12' },
    h('h2', { text: 'Actividad reciente' }),
    h('p', { class: 'sub', text: 'Quién movió qué, desde la ventana o desde la línea de comandos.' }),
    h('div', { class: 'filters' }, filt('', 'Todos'), filt('sergio', 'Sergio'), filt('hermes', 'Hermes')),
    events.length ? h('ul', { class: 'feed' }, events.map(e => h('li', {},
      avatar(e.actor),
      h('div', {},
        h('strong', { text: actorName(e.actor) }), ` ${feedParts(e)[0]} `,
        e.kind === 'deleted' ? h('span', { text: `#${e.task_id} ${plainTitle(e.title)}` })
          : h('button', { type: 'button', class: 'ref', text: `#${e.task_id} ${plainTitle(e.title)}`, onclick: () => openDrawer(e.task_id) }),
        feedParts(e)[1],
        e.kind === 'comment' ? h('span', { class: 'said', text: e.detail }) : null),
      h('span', { class: 'when', title: fmtDateTime(e.at), text: ago(e.at) }))))
      : h('p', { class: 'none', text: 'Sin actividad todavía.' }));

  root.replaceChildren(h('div', { class: 'dash-inner' }, tiles, weekly, areas, aging, upcoming, feed));
}

function goArea(a) {
  S.area = a;
  $('#areaFilter').value = a;
  setView('board');
}

function barPath(x, y, w, hgt, r) {
  if (hgt <= 0) return '';
  r = Math.min(r, w / 2, hgt);
  return `M${x},${y + hgt}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + hgt}Z`;
}

function weeklyChart(weeks) {
  const W = 620, H = 214, m = { t: 20, r: 6, b: 26, l: 28 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const maxV = Math.max(0, ...weeks.flatMap(w => [w.created, w.done]));
  const step = Math.max(1, Math.ceil(maxV / 4));
  const top = step * 4;
  const y = v => m.t + ih - (v / top) * ih;
  const gw = iw / weeks.length;
  const bw = Math.max(6, Math.min(22, (gw - 18) / 2));
  const wrap = h('div', { class: 'chart' });
  const tip = h('div', { class: 'tip', hidden: true });
  const svg = s('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Tarjetas creadas y cerradas por semana, últimas 8 semanas' });

  const axis = s('g', { class: 'axis' });
  for (let v = 0; v <= top; v += step) {
    if (v > 0) axis.append(s('line', { class: 'gridline', x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }));
    axis.append(s('text', { x: m.l - 8, y: y(v) + 4, 'text-anchor': 'end' }, String(v)));
  }
  svg.append(axis);

  const marks = s('g');
  const hits = s('g');
  weeks.forEach((w, i) => {
    const cx = m.l + gw * i + gw / 2;
    const last = i === weeks.length - 1;
    const pc = barPath(cx - bw - 1, y(w.created), bw, y(0) - y(w.created), 4);
    const pd = barPath(cx + 1, y(w.done), bw, y(0) - y(w.done), 4);
    if (pc) marks.append(s('path', { d: pc, style: 'fill: var(--series-1)' }));
    if (pd) marks.append(s('path', { d: pd, style: 'fill: var(--series-2)' }));
    if (last) {
      marks.append(s('text', { class: 'val', x: cx - bw / 2 - 1, y: y(w.created) - 5, 'text-anchor': 'middle' }, String(w.created)));
      marks.append(s('text', { class: 'val', x: cx + bw / 2 + 1, y: y(w.done) - 5, 'text-anchor': 'middle' }, String(w.done)));
    }
    marks.append(s('text', { class: 'lbl', x: cx, y: H - 8, 'text-anchor': 'middle' }, last ? 'Esta semana' : fmtShort(w.start)));
    const label = `Semana del ${fmtDate(w.start)} al ${fmtDate(w.end)}: ${w.created} creadas, ${w.done} cerradas`;
    const show = () => {
      tip.replaceChildren(
        h('b', { text: last ? 'Esta semana' : `Semana del ${fmtShort(w.start)} al ${fmtShort(w.end)}` }),
        h('div', { class: 'r' }, h('span', {}, h('i', { style: 'background: var(--series-1)' }), 'Creadas'), h('strong', { class: 'num', text: w.created })),
        h('div', { class: 'r' }, h('span', {}, h('i', { style: 'background: var(--series-2)' }), 'Cerradas'), h('strong', { class: 'num', text: w.done })));
      tip.hidden = false;
      const scale = wrap.clientWidth / W;
      const left = Math.min(Math.max(cx * scale, 70), wrap.clientWidth - 70);
      tip.style.left = `${left}px`;
      tip.style.top = `${Math.max(0, y(Math.max(w.created, w.done)) * scale - 74)}px`;
      tip.style.transform = 'translateX(-50%)';
    };
    hits.append(s('rect', {
      class: 'hit', x: m.l + gw * i, y: m.t, width: gw, height: ih, tabindex: '0', 'aria-label': label,
      onmouseenter: show, onfocus: show, onmouseleave: () => { tip.hidden = true; }, onblur: () => { tip.hidden = true; },
    }));
  });
  svg.append(s('line', { class: 'baseline', x1: m.l, x2: W - m.r, y1: y(0), y2: y(0) }), hits, marks);
  marks.style.pointerEvents = 'none';
  wrap.append(svg, tip);
  return wrap;
}

/* Sincronización ----------------------------------------------------- */
let polling = false;
async function refresh(force) {
  try {
    if (!force) {
      const { rev } = await api('GET', '/api/rev');
      if (rev === S.rev) { setOnline(true); return; }
    }
    await load();
    if (S.view === 'dash') { await loadStats(); render(); }
    await refreshDrawer();
    setOnline(true);
  } catch (e) {
    setOnline(false);
  }
}
function setOnline(ok) {
  if (S.online === ok) return;
  S.online = ok;
  $('#conn').hidden = ok;
}
async function poll() {
  if (polling) return;
  polling = true;
  try { await refresh(false); } finally { polling = false; }
}

/* Arranque ----------------------------------------------------------- */
function init() {
  $$('.tabs button').forEach(b => b.addEventListener('click', () => setView(b.dataset.view)));
  $('#search').addEventListener('input', e => { S.q = e.target.value.trim(); render(); });
  $('#areaFilter').addEventListener('change', e => { S.area = e.target.value; render(); });
  $('#newBtn').addEventListener('click', openComposer);
  $('#scrim').addEventListener('click', () => closeDrawer());
  document.addEventListener('keydown', e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
    if (e.key === 'Escape') {
      if (!$('#drawer').hidden) closeDrawer();
      else if (typing) document.activeElement.blur();
      return;
    }
    if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === '/') { e.preventDefault(); $('#search').focus(); }
    if (e.key === 'n') { e.preventDefault(); openComposer(); }
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });
  const v = store.get('tablero.view');
  setView(v === 'dash' ? 'dash' : 'board');
  load().then(() => setOnline(true)).catch(() => setOnline(false));
  setInterval(poll, POLL_MS);
}

function openComposer() {
  if (S.view !== 'board') setView('board');
  S.composer = 'todo';
  const wrap = $('.col[data-status="todo"] .composer');
  if (wrap && wrap.open) wrap.open(true);
}

init();
