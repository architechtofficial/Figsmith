"use strict";

const esc = x => String(x ?? '').replace(/[&<>"]/g,
  c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

const $  = (root, sel) => root.querySelector(sel);
const $$ = (root, sel) => [...root.querySelectorAll(sel)];

const bodies      = document.getElementById('bodies');
const paneTemplate = document.getElementById('paneTemplate');
const tabsEl      = document.getElementById('tabs');
const bar         = document.getElementById('bar');
const projectNameEl = document.getElementById('projectName');
const teamBadge   = document.getElementById('teamBadge');
const aiTag       = document.getElementById('aiTag');
const versionBtn  = document.getElementById('versionBtn');
const versionText = document.getElementById('versionText');
const viewsEl     = document.getElementById('views');
const refreshBtn  = document.getElementById('refreshBtn');
const deviceBtn   = document.getElementById('deviceBtn');
const deviceDivider = document.getElementById('deviceDivider');
const reportBadge = document.getElementById('reportBadge');
const presentBtn  = document.getElementById('presentBtn');
const inspectorBtn = document.getElementById('inspectorBtn');
const newTabBtn   = document.getElementById('newTabBtn');
const moreBtn     = document.getElementById('moreBtn');
const downloadBtn = document.getElementById('downloadBtn');

// ── shared data ───────────────────────────────────────────────
// Example requests and generated screens are things every tab shares; asking
// again on every tab open would make the server give the same answer over and
// over.
// The engine is the server's choice (`FIGSMITH_ENGINE`, or Copilot when no
// model key is configured); the studio does not offer a picker. Filled from
// /engines at start; until then `null` lets the server use its default.
let ENGINE = null;
const SHARED = {skill:null,
                screens:[], models:{},
                folders:[], placements:{}};

const TABS = [];
let active = null, counter = 0;

const STORE_KEY = 'studio.tabs';

// ── tab lifecycle ─────────────────────────────────────────────
function createTab(def = {}){
  const s = {
    id: 's' + (++counter),
    kind: def.kind || 'project',      // 'project' | 'gallery'
    name: def.kind === 'gallery' ? 'Home' : (def.name || 'New tab'),
    slug: def.slug || null,
    present: Boolean(def.present),    // presentation tab, without chat
    // In the gallery: the view being looked at ('recent' | 'drafts' | 'teams' | folder id).
    // In a project: the folder the new screen moves to after the first round —
    // "new screen in this folder".
    folder: def.folder || (def.kind === 'gallery' ? 'teams' : null),
    history: [], forward: [],         // the gallery's back/forward buttons

    run: null, es: null, round: null,
    view: 'preview',
    version: 0, versions: [], openVersion: null,
    hiddenVersions: [], showHidden: false,  // versions hidden from the strip
    report: null, codeSlug: null,
    selection: null,
    attachments: [],                  // reference images attached to the request
    references: def.references || [], // slugs of the screens used as references
    documents: [],                    // PDF, Excel, Word… attached to the request
    inspectorOpen: false, inspectorSelected: null, tree: [],
    device: {mode:'desktop', w:0, h:0},
    engine: ENGINE, model: null,
  };

  const root = paneTemplate.content.firstElementChild.cloneNode(true);
  s.root      = root;
  s.landing   = $(root, '.landing');
  s.work      = $(root, '.work');
  s.gallery   = $(root, '.gallery');
  s.feed      = $(root, '.feed');
  s.veil      = $(root, '.veil');
  s.wrap      = $(root, '.frame-wrap');
  s.frame     = $(root, '.frame iframe');
  s.codeEl    = $(root, '.code');
  s.reportEl  = $(root, '.report');
  s.inspector = $(root, '.inspector');
  s.ibody     = $(root, '.ibody');
  s.treeEl    = $(root, '.tree');
  s.countEl   = $(root, '.inspector .count');
  s.cLarge    = $(root, '.c-large');
  s.cSmall    = $(root, '.c-small');
  s.work.classList.toggle('present', s.present);
  bodies.append(root);

  setupComposer(s, s.cLarge);
  setupComposer(s, s.cSmall);
  setupDrop(s);
  setupLanding(s);
  setupGallery(s);
  setupSurface(s);
  setupInspector(s);

  TABS.push(s);
  // A presentation tab is born with its screen: if the landing screen is
  // visible until `openScreen` fetches the record, the user briefly looks at a
  // "what shall we build" question and a composer they will have to dismiss.
  if (s.present){ s.landing.hidden = true; s.work.hidden = false; }
  // A gallery tab has no landing screen and no chat: that tab is a list.
  if (s.kind === 'gallery'){
    s.landing.hidden = true;
    s.work.hidden = true;
    s.gallery.hidden = false;
    drawGallery(s);
  }
  drawStrip();
  refreshComposers(s);
  loadModels(s);
  saveTabs();
  return s;
}

function switchTab(s){
  if (active === s) return;
  active = s;
  for (const t of TABS) t.root.hidden = (t !== s);
  drawStrip();
  refreshBar();
  if (s.slug) fit(s);
  // The address bar should show the active tab: without this, sharing the link
  // or bookmarking was only possible with the raw `/preview/...` — that is, a
  // page cut off from the report, the versions, and the ability to ask for
  // changes.
  const target = s.slug ? '#screen/' + encodeURIComponent(s.slug) : '#';
  if (location.hash !== target) history.replaceState(null, '', target);
  // The composer is hidden in a presentation tab; focusing a hidden area fails
  // silently, but the intent is wrong too: there is nothing to type in that tab.
  const input = s.present ? null
            : $(s.root, s.work.hidden ? '.c-large textarea' : '.c-small textarea');
  if (input) input.focus();
}

function closeTab(s){
  // Closing a running tab ends the run too: a run that continues in the
  // background where nobody sees it keeps spending money at the gate.
  if (s.run) stop(s);
  if (s.es) s.es.close();
  s.root.remove();
  TABS.splice(TABS.indexOf(s), 1);
  if (!TABS.length) switchTab(createTab());
  else if (active === s) switchTab(TABS[Math.max(0, TABS.indexOf(s) - 1)] || TABS[0]);
  else drawStrip();
  saveTabs();
}

const ICON = {
  project: '<svg class="glyph" viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
           'stroke-width="1.4"><rect x="2.4" y="2.4" width="11.2" height="11.2" rx="2"/>' +
           '<path d="M2.4 6h11.2"/></svg>',
  present: '<svg class="glyph" viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
           'stroke-width="1.5" stroke-linejoin="round"><path d="M5.4 3.4l7 4.6-7 4.6z"/></svg>',
  gallery:'<svg class="glyph" viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
           'stroke-width="1.4"><rect x="2" y="2.6" width="5" height="4.4" rx="1"/>' +
           '<rect x="9" y="2.6" width="5" height="4.4" rx="1"/>' +
           '<rect x="2" y="9" width="5" height="4.4" rx="1"/>' +
           '<rect x="9" y="9" width="5" height="4.4" rx="1"/></svg>',
};

function drawStrip(){
  tabsEl.innerHTML = TABS.map(s => `
    <div class="tab${s === active ? ' selected' : ''}" data-id="${s.id}" title="${esc(s.name)}">
      ${s.present ? ICON.present : (ICON[s.kind] || ICON.project)}
      <span class="name">${esc(s.name)}</span>
      ${s.run ? '<span class="pulse"></span>' : ''}
      <button class="close" data-close="${s.id}" title="Close tab">
        <svg viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor"
             stroke-width="1.7" stroke-linecap="round"><path d="M4.4 4.4l7.2 7.2M11.6 4.4l-7.2 7.2"/></svg>
      </button>
    </div>`).join('');
}

tabsEl.addEventListener('click', e => {
  const closeBtn = e.target.closest('[data-close]');
  if (closeBtn){ closeTab(TABS.find(s => s.id === closeBtn.dataset.close)); return; }
  const tabEl = e.target.closest('.tab');
  if (tabEl) switchTab(TABS.find(s => s.id === tabEl.dataset.id));
});

document.getElementById('tabAdd').addEventListener('click', () => switchTab(createTab()));
document.getElementById('homeBtn').addEventListener('click', () => openHome());

// Open tabs stay in the browser. Reopening five projects should not be the
// price of refreshing the page.
function saveTabs(){
  try{
    localStorage.setItem(STORE_KEY, JSON.stringify(
      TABS.map(s => ({kind:s.kind, slug:s.slug, name:s.name, present:s.present,
                      folder:s.folder}))));
  }catch(e){ /* private tab */ }
}

// ── project bar ───────────────────────────────────────────────
function refreshBar(){
  const s = active;
  const project = s && s.kind === 'project';
  // With no screen the bar consists of the identity only. Showing the
  // preview/code icons disabled would put the switch for something that does
  // not exist yet on the table — the landing screen has nothing to show.
  const hasScreen = Boolean(project && s.slug);
  // The home page has its own top bar (path, search, action); the project bar
  // was sitting there as an empty strip.
  document.getElementById('bar').hidden = Boolean(s && s.kind === 'gallery');
  $(projectNameEl, 'span').textContent = s ? s.name : '—';
  projectNameEl.title = hasScreen ? 'Copy link · ' + s.slug : s ? s.name : '';
  // With no screen, the tab's name was written in two places at once: on the
  // strip and on the bar right below it, letter for letter. With a screen the
  // two say different things — a shortened name on the strip, the request's
  // full sentence on the bar — but "New tab" has no second version to say.
  projectNameEl.hidden = !hasScreen;
  aiTag.hidden = !hasScreen;
  // Which team's screen it is: when a card is opened the chat changes that
  // screen, and the person opening it should see whether it is their own
  // team's screen.
  const record = hasScreen && SHARED.screens.find(x => x.slug === s.slug);
  const team = record && record.folder && folderPath(record.folder)[0];
  teamBadge.hidden = !team;
  if (team){
    teamBadge.innerHTML = avatarHtml(team, 'small');
    teamBadge.title = pathText(record.folder) + ' — go to the team page';
    teamBadge.dataset.folder = record.folder;
  }
  viewsEl.hidden = !hasScreen;
  bar.classList.toggle('split', hasScreen);
  // A presentation tab has neither a play button (we are already presenting)
  // nor an inspector: the inspector's job is to pick the next request's target,
  // and with no requests it has no job.
  presentBtn.hidden = !hasScreen || s.present;
  inspectorBtn.hidden = !hasScreen || s.present;
  newTabBtn.hidden = !hasScreen;
  moreBtn.hidden = !project;
  downloadBtn.hidden = !hasScreen;

  if (!hasScreen){ versionBtn.hidden = true; reportBadge.hidden = true; return; }

  $$(viewsEl, '.icon-btn[data-view]').forEach(b =>
    b.classList.toggle('selected', b.dataset.view === s.view));
  // The device switch only means something while looking at the preview: code
  // and the report have no mobile version.
  const hasDevice = s.view === 'preview';
  $$(viewsEl, '.icon-btn[data-mode]').forEach(b => {
    b.hidden = !hasDevice;
    b.classList.toggle('selected', b.dataset.mode === s.device.mode);
  });
  deviceBtn.hidden = !hasDevice;
  deviceDivider.hidden = !hasDevice;
  inspectorBtn.classList.toggle('selected', s.inspectorOpen);

  versionBtn.hidden = !(s.slug && s.version);
  versionText.textContent = 'Version ' + (s.openVersion || s.version || 1);

  const remaining = s.report && s.report.counts ? s.report.counts.outside : 0;
  reportBadge.hidden = !remaining;
  reportBadge.textContent = remaining || '';
  reportBadge.title = remaining ? remaining + ' components are not in the design contract' : '';
}

viewsEl.addEventListener('click', e => {
  const b = e.target.closest('[data-view]');
  if (b && active){ selectView(active, b.dataset.view); return; }
  // Mode change in one click: between desktop and phone is gone back and forth
  // several times per round, and no layer should open on that path.
  const k = e.target.closest('[data-mode]');
  if (k && active){
    active.device.mode = k.dataset.mode;
    applyDevice(active);
    refreshBar();
  }
});

deviceBtn.addEventListener('click', e => {
  if (active) deviceLayer(active, e.currentTarget);
});

// Refreshing the preview used to be inside the "…" menu: a frequently used
// action two clicks away. It should be a button next to the thing it looks at.
refreshBtn.addEventListener('click', () => {
  if (active && active.slug) showVersion(active, active.openVersion || active.version);
});

teamBadge.addEventListener('click', () => openHome(teamBadge.dataset.folder));

projectNameEl.addEventListener('click', async () => {
  if (!active || !active.slug) return;
  const url = location.origin + location.pathname + '#screen/' + encodeURIComponent(active.slug);
  try{ await navigator.clipboard.writeText(url); }catch(e){ /* no permission */ }
  // The clipboard is silent: without feedback the user clicks a second time.
  const el = $(projectNameEl, 'span'), old = el.textContent;
  el.textContent = 'link copied';
  setTimeout(() => { el.textContent = old; }, 1300);
});

newTabBtn.addEventListener('click', () => {
  if (active && active.slug) window.open('/preview/' + encodeURIComponent(active.slug) + '/index.html', '_blank');
});

downloadBtn.addEventListener('click', () => {
  if (active && active.slug) location.href = '/download?slug=' + encodeURIComponent(active.slug);
});

// The same job as a play button elsewhere: opening the screen apart from the
// chat, at full width. If a presentation tab for the same slug already exists,
// a second one is not opened; we switch to it.
presentBtn.addEventListener('click', () => {
  if (active && active.slug) openPresentation(active.slug, active.name);
});

async function openPresentation(slug, name){
  const existing = TABS.find(t => t.present && t.slug === slug);
  if (existing){ switchTab(existing); return; }
  const fresh = createTab({kind:'project', slug, name: shortName(name || slug), present:true});
  switchTab(fresh);
  saveTabs();
  await openScreen(fresh, slug);
}

inspectorBtn.addEventListener('click', () => {
  if (active) setInspector(active, !active.inspectorOpen);
});

// ── view: preview / code / report ─────────────────────────────
function selectView(s, name){
  s.view = name;
  $(s.root, '.stage').hidden = name !== 'preview';
  s.codeEl.hidden   = name !== 'code';
  s.reportEl.hidden = name !== 'report';
  if (name === 'code')   loadCode(s);
  if (name === 'report') drawReport(s);
  // The stage cannot be measured while hidden, so `fit` returns early there.
  // If the scale is not recomputed on returning to the preview, the frame stays
  // sized to the window height from before the tab was hidden.
  if (name === 'preview') requestAnimationFrame(() => fit(s));
  if (s === active) refreshBar();
}

async function loadCode(s){
  if (!s.slug){ s.codeEl.innerHTML = '<div class="empty-state">No screen yet</div>'; return; }
  if (s.codeSlug === s.slug) return;
  s.codeSlug = s.slug;
  s.codeEl.innerHTML = '<div class="empty-state">Reading source…</div>';
  let text;
  try{
    text = await (await fetch('/preview/' + encodeURIComponent(s.slug) + '/screen.jsx')).text();
  }catch(e){
    s.codeEl.innerHTML = '<div class="empty-state">Could not read the source</div>';
    s.codeSlug = null; return;
  }
  s.codeEl.innerHTML = '<pre>' + text.split('\n').map((line, i) =>
    '<div class="ln"><span class="num">' + (i + 1) + '</span>' +
    '<span class="src">' + highlight(line) + '</span></div>').join('') + '</pre>';
}

// A small highlighter. Not a full parser — enough to make reading easier, and
// a wrongly colored line does not change the code.
function highlight(line){
  let out = esc(line);
  out = out.replace(/(\/\/.*)$/, '<span class="t-comment">$1</span>');
  out = out.replace(/(&quot;[^&]*?&quot;|'[^']*?'|`[^`]*?`)/g, '<span class="t-string">$1</span>');
  out = out.replace(/(&lt;\/?)([A-Za-z][A-Za-z0-9.]*)/g, '$1<span class="t-tag">$2</span>');
  out = out.replace(/\b(const|let|function|return|import|export|if|else|for|of|await|async|new)\b/g,
                    '<span class="t-keyword">$1</span>');
  return out;
}

function drawReport(s){
  const r = s.report;
  if (!r || !r.exists){
    s.reportEl.innerHTML = '<div class="empty-state"><b>No report</b>' +
      'At the end of every run the agent writes what it used and what it could not find.</div>';
    return;
  }
  const counts = r.counts || {};
  const group = state => (r.components || []).filter(b => b.state === state);
  const chips = list => list.map(b =>
    `<b class="${b.state === 'contract' ? 'compliant' : b.state === 'outside' ? 'outside' : b.state}" title="${esc(b.note || '')}">${esc(b.name)}</b>`).join('');
  s.reportEl.innerHTML =
    '<h3>Agent summary</h3><div class="narrative">' + esc(r.narrative || '—') + '</div>' +
    '<h3>Component count</h3><div class="counts">' +
      `<span class="s-compliant"><b>${counts.contract || 0}</b> in the design system</span>` +
      `<span><b>${counts.scaffold || 0}</b> MUI scaffolding</span>` +
      `<span class="s-outside"><b>${counts.outside || 0}</b> off-contract</span>` +
    '</div>' +
    (group('contract').length ? '<h3>From the design system</h3><div class="chips">' +
      chips(group('contract')) + '</div>' : '') +
    (group('scaffold').length ? '<h3>Layout scaffolding (MUI)</h3><div class="chips">' +
      chips(group('scaffold')) + '</div>' : '') +
    (group('outside').length ? '<h3>Not in the contract</h3><div class="chips">' +
      chips(group('outside')) + '</div>' : '') +
    '<h3>Open questions</h3>' +
    ((r.open_questions || []).length
      ? '<ul>' + r.open_questions.map(b => '<li>' + esc(b) + '</li>').join('') + '</ul>'
      : '<div class="empty">The agent reported no uncertain points.</div>');
}

// ── surface: device mode, width, handle ───────────────────────
function setupSurface(s){
  for (const side of ['left', 'right']){
    const h = $(s.root, '.handle.' + side);
    h.addEventListener('pointerdown', ev => {
      ev.preventDefault();
      const startX = ev.clientX, w0 = s.wrap.getBoundingClientRect().width;
      const factor = side === 'right' ? 2 : -2;   // grow from both sides, stay centered
      const drag = e2 => {
        s.device.w = Math.max(320, Math.round(w0 + (e2.clientX - startX) * factor));
        applyDevice(s);
      };
      const release = () => {
        removeEventListener('pointermove', drag);
        removeEventListener('pointerup', release);
      };
      addEventListener('pointermove', drag);
      addEventListener('pointerup', release);
    });
  }
  applyDevice(s);
}

const PHONE = {w:390, h:844};

function applyDevice(s){
  const phone = s.device.mode === 'phone';
  s.wrap.classList.toggle('phone', phone);
  $(s.root, '.notch').hidden = !phone;
  $(s.root, '.handle.left').hidden = phone || !s.slug;
  $(s.root, '.handle.right').hidden = phone || !s.slug;
  if (phone){
    s.wrap.style.width  = PHONE.w + 22 + 'px';
    s.wrap.style.height = PHONE.h + 22 + 'px';
  }else{
    s.wrap.style.width  = s.device.w ? s.device.w + 'px' : '100%';
    s.wrap.style.height = s.device.h ? s.device.h + 'px' : '100%';
  }
  fit(s);
}

// A frame that does not fit the stage is shown scaled down. Leaving it
// unfitted kept the lower half of the phone preview outside the screen — and
// seeing that a breakpoint holds requires seeing the whole screen. The scale
// only shrinks the image: the iframe still renders at 390 pixels wide, so the
// breakpoint rules are really being tested.
function fit(s){
  const area = $(s.root, '.stage').getBoundingClientRect();
  if (area.width < 80) return;              // hidden tab: nothing to measure
  const phone = s.device.mode === 'phone';
  const w = phone ? PHONE.w + 22  : s.device.w;
  const h = phone ? PHONE.h + 22 : s.device.h;
  const k = Math.min(1,
    w ? (area.width  - 44) / w : 1,
    h ? (area.height - 44) / h : 1);
  s.wrap.style.transform = k < 1 ? 'scale(' + k.toFixed(3) + ')' : '';
  s.wrap.style.transformOrigin = 'center center';
}

// When the window narrows the scale has to be recomputed, otherwise the fit is
// only right for the window at the moment it was opened.
addEventListener('resize', () => { if (active) fit(active); });

function deviceLayer(s, button){
  const k = openLayer(button);
  k.innerHTML = `
    <div class="segment">
      <button data-mode="desktop" class="${s.device.mode === 'desktop' ? 'selected' : ''}"
              title="Desktop">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4">
          <rect x="1.6" y="3" width="12.8" height="8.4" rx="1.4"/><path d="M5.6 13.6h4.8"/></svg>
      </button>
      <button data-mode="phone" class="${s.device.mode === 'phone' ? 'selected' : ''}"
              title="Phone">
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4">
          <rect x="4.6" y="1.8" width="6.8" height="12.4" rx="1.6"/><path d="M7.2 12.4h1.6"/></svg>
      </button>
    </div>
    <div class="row"><label>Width</label>
      <input type="number" data-field="w" value="${s.device.w || ''}" placeholder="full width"
             ${s.device.mode === 'phone' ? 'disabled' : ''}></div>
    <div class="row"><label>Height</label>
      <input type="number" data-field="h" value="${s.device.h || ''}" placeholder="full height"
             ${s.device.mode === 'phone' ? 'disabled' : ''}></div>
    <div class="sep"></div>
    <button class="item" data-width="0">Full width <span class="right">XL</span></button>
    <button class="item" data-width="1280">1280 <span class="right">LG</span></button>
    <button class="item" data-width="900">900 <span class="right">MD</span></button>
    <button class="item" data-width="390">390 <span class="right">SM</span></button>`;
  k.addEventListener('click', e => {
    const mode = e.target.closest('[data-mode]');
    if (mode){ s.device.mode = mode.dataset.mode; applyDevice(s); refreshBar(); closeLayer(); deviceLayer(s, button); return; }
    const width = e.target.closest('[data-width]');
    if (width){ s.device.mode = 'desktop'; s.device.w = Number(width.dataset.width); applyDevice(s); refreshBar(); closeLayer(); }
  });
  k.addEventListener('input', e => {
    const field = e.target.dataset.field;
    if (field){ s.device[field] = Number(e.target.value) || 0; applyDevice(s); }
  });
}

// ── popover layer infrastructure ──────────────────────────────
let openLayerEl = null;

function openLayer(anchor, align = 'left'){
  closeLayer();
  const k = document.createElement('div');
  k.className = 'layer';
  document.body.append(k);
  const r = anchor.getBoundingClientRect();
  k.style.top = (r.bottom + 6) + 'px';
  requestAnimationFrame(() => {
    const {width: w, height: h} = k.getBoundingClientRect();
    const x = align === 'right' ? r.right - w : r.left;
    k.style.left = Math.max(8, Math.min(x, innerWidth - w - 8)) + 'px';
    // The composer is at the bottom of the page: a layer opened from there does
    // not fit downward, so it opens upward.
    if (r.bottom + 6 + h > innerHeight - 8)
      k.style.top = Math.max(8, r.top - 6 - h) + 'px';
  });
  k.style.left = r.left + 'px';
  openLayerEl = k;
  return k;
}

function closeLayer(){
  if (openLayerEl){ openLayerEl.remove(); openLayerEl = null; }
}

addEventListener('pointerdown', e => {
  if (openLayerEl && !openLayerEl.contains(e.target) &&
      !e.target.closest('#settingsBtn, #moreBtn, #deviceBtn, .vc-menu, #versionBtn')) closeLayer();
}, true);
addEventListener('keydown', e => { if (e.key === 'Escape') closeLayer(); });

// ── composer ──────────────────────────────────────────────────
// ── reference images ──────────────────────────────────────────
// Screenshots that go to the model with the request: the shortest way of
// saying "a list like this one" is to show that list. The file picker and
// drag-and-drop end up in the same place; both go through the same validation.
const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'];
const IMAGE_MAX_COUNT = 4;
const IMAGE_MAX_BYTES = 6 * 1024 * 1024;
// Long-edge limit: 1600 pixels carries everything worth reading in a
// screenshot, but does not eat as much context as a 4000-pixel retina capture.
// Downscaling happens in the browser — a byte that does not go to the server is
// a second you do not wait.
const IMAGE_MAX_EDGE = 1600;

function sizeText(n){
  if (n > 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  // Rounding showed a small file as "0 KB": something that has a size looking
  // sizeless is more wrong than the number itself.
  return n >= 1024 ? Math.round(n / 1024) + ' KB' : n + ' bytes';
}

async function prepareImage(file){
  // A GIF has motion: redrawing it would reduce it to a single frame, so it is
  // left alone. The others are shrunk along the long edge.
  const shrinkable = file.type !== 'image/gif';
  let type = file.type, blob = file;
  if (shrinkable){
    try{
      const bitmap = await createImageBitmap(file);
      const scale = Math.min(1, IMAGE_MAX_EDGE / Math.max(bitmap.width, bitmap.height));
      if (scale < 1 || file.size > 1.5 * 1024 * 1024){
        const canvas = document.createElement('canvas');
        canvas.width  = Math.round(bitmap.width  * scale);
        canvas.height = Math.round(bitmap.height * scale);
        canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        // A PNG may be transparent; converting it to JPEG would paint that black.
        type = file.type === 'image/png' ? 'image/png' : 'image/jpeg';
        const shrunk = await new Promise(ok => canvas.toBlob(ok, type, 0.9));
        if (shrunk && shrunk.size < file.size) blob = shrunk;
        else type = file.type;
      }
      bitmap.close && bitmap.close();
    }catch(e){ /* could not shrink: send the original */ }
  }
  const data = await new Promise((ok, fail) => {
    const reader = new FileReader();
    reader.onload  = () => ok(String(reader.result).split(',')[1] || '');
    reader.onerror = () => fail(new Error('could not read the file'));
    reader.readAsDataURL(blob);
  });
  return {name: file.name || 'image', type, data, size: blob.size,
          url: 'data:' + type + ';base64,' + data};
}

// There is no chat on the landing screen: nobody sees a system line written
// there. The warning sits where the user is looking — under the composer.
function warn(s, text){
  if (s.work && s.work.hidden === false){ systemLine(s, text); return; }
  const form = s.cLarge;
  let el = $(form, '.warn');
  if (!el){ el = document.createElement('div'); el.className = 'warn'; form.append(el); }
  el.textContent = text;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.remove(), 7000);
}

// ── documents ─────────────────────────────────────────────────
// PDF, Excel, Word… The server converts them to text and the agent reads that
// text: the field list, business rules, table columns. The type comes from the
// extension: for `.md` or `.csv` the browser often gives an empty MIME type.
const DOC_TYPES = {pdf:'PDF', xlsx:'Excel', docx:'Word', pptx:'PowerPoint',
                   csv:'CSV', txt:'Text', md:'Markdown', json:'JSON'};
const LEGACY_FORMAT = {xls:'xlsx', doc:'docx', ppt:'pptx'};
const DOC_MAX_COUNT = 3;
const DOC_MAX_BYTES = 15 * 1024 * 1024;
const extOf = name => ((name || '').match(/\.([a-z0-9]+)$/i) || [])[1]?.toLowerCase() || '';

async function addDocuments(s, files){
  for (const file of files){
    if (s.documents.length >= DOC_MAX_COUNT){
      warn(s, 'A request can have at most ' + DOC_MAX_COUNT + ' documents.');
      break;
    }
    if (file.size > DOC_MAX_BYTES){
      warn(s, file.name + ' is too large (' + sizeText(file.size) + ') — the limit is ' +
        sizeText(DOC_MAX_BYTES) + '.');
      continue;
    }
    let data;
    try{
      data = await new Promise((ok, fail) => {
        const reader = new FileReader();
        reader.onload  = () => ok(String(reader.result).split(',')[1] || '');
        reader.onerror = () => fail(new Error('could not read'));
        reader.readAsDataURL(file);
      });
    }catch(e){ warn(s, 'Could not read ' + file.name + '.'); continue; }
    s.documents.push({name: file.name, ext: extOf(file.name), data, size: file.size});
  }
  drawAttachments(s);
}

// Every file that is picked, pasted or dropped goes through here: an image
// takes the image path, a document the document path, and the rest comes back
// with the reason.
async function addFiles(s, files){
  const all = Array.from(files || []).filter(Boolean);
  if (!all.length) return;
  const docs = all.filter(d => DOC_TYPES[extOf(d.name)]);
  const rest = all.filter(d => !docs.includes(d));
  const legacy = rest.filter(d => LEGACY_FORMAT[extOf(d.name)]);
  if (legacy.length)
    warn(s, legacy[0].name + ' is in an old format — save it as .' + LEGACY_FORMAT[extOf(legacy[0].name)] +
      ' and attach it again.');
  if (docs.length) await addDocuments(s, docs);
  if (!rest.length) return;
  const images = rest.filter(d => IMAGE_TYPES.includes(d.type));
  const foreign = rest.length - images.length - legacy.length;
  if (foreign > 0)
    warn(s, 'You can attach: images (PNG, JPEG, WEBP, GIF), PDF, Excel, Word, ' +
      'PowerPoint, CSV, text — ' + foreign + ' file(s) skipped.');
  if (!images.length) return;
  const room = IMAGE_MAX_COUNT - s.attachments.length;
  if (room <= 0){
    warn(s, 'A request can have at most ' + IMAGE_MAX_COUNT + ' images.');
    return;
  }
  if (images.length > room)
    warn(s, 'A request can have at most ' + IMAGE_MAX_COUNT + ' images — ' +
      'the first ' + room + ' were added.');

  for (const file of images.slice(0, room)){
    let att;
    try{ att = await prepareImage(file); }
    catch(e){ warn(s, 'Could not read ' + file.name + '.'); continue; }
    // The limit is checked after shrinking: a 12 MB capture drops below the
    // limit once shrunk, so let us not say no to the user needlessly.
    if (att.size > IMAGE_MAX_BYTES){
      warn(s, file.name + ' is too large (' + sizeText(att.size) + ') — ' +
        'the limit is ' + sizeText(IMAGE_MAX_BYTES) + '.');
      continue;
    }
    s.attachments.push(att);
  }
  drawAttachments(s);
}

function removeImage(s, index){
  s.attachments.splice(index, 1);
  drawAttachments(s);
}

function drawAttachments(s){
  const refs = s.references.map(slug => SHARED.screens.find(e => e.slug === slug))
                           .filter(Boolean);
  for (const form of [s.cLarge, s.cSmall]){
    const strip = $(form, '.attachments');
    if (!strip) continue;
    strip.hidden = !s.attachments.length && !refs.length && !s.documents.length;
    strip.innerHTML = refs.map(e => {
      const place = e.folder ? pathText(e.folder) : 'Drafts';
      return `<div class="ref-card" title="Reference: ${esc(e.title)} · ${esc(place)}">
         <img src="/preview/${esc(e.slug)}/preview.png" alt="" onerror="this.style.visibility='hidden'">
         <span class="rc-text"><span class="rc-kind">Reference screen</span>
           <span class="rc-name">${esc(e.title)}</span><span class="rc-place">${esc(place)}</span></span>
         <button type="button" class="remove" data-ref="${esc(e.slug)}" title="Remove reference">×</button>
       </div>`;
    }).join('') + s.documents.map((b, i) =>
      `<div class="doc-card" title="${esc(b.name)} · ${sizeText(b.size)}">
         <span class="dc-type ${esc(b.ext)}">${esc(b.ext.toUpperCase())}</span>
         <span class="dc-text"><span class="dc-name">${esc(b.name)}</span>
           <span class="dc-size">${esc(DOC_TYPES[b.ext] || '')} · ${sizeText(b.size)}</span></span>
         <button type="button" class="remove" data-doc="${i}" title="Remove document">×</button>
       </div>`).join('') + s.attachments.map((att, i) =>
      `<div class="att-card" title="${esc(att.name)} · ${sizeText(att.size)}">
         <img src="${att.url}" alt="${esc(att.name)}">
         <button type="button" class="remove" data-index="${i}" title="Remove">×</button>
       </div>`).join('');
  }
}

function clearAttachments(s){
  s.attachments = [];
  s.references = [];
  s.documents = [];
  drawAttachments(s);
}

// ── reference screens ─────────────────────────────────────────
// Teams see each other's screens; one step beyond that is using that screen as
// a reference in your own request: "make it like another team's campaign
// list". The agent reads the reference's source and takes its layout, not its
// content. The reference screen does not change — it is only read.
const REF_MAX_COUNT = 2;

function addReference(s, slug){
  if (!slug || slug === s.slug || s.references.includes(slug)) return;
  if (s.references.length >= REF_MAX_COUNT){
    warn(s, 'A request can reference at most ' + REF_MAX_COUNT + ' screens.');
    return;
  }
  s.references.push(slug);
  drawAttachments(s);
}

function removeReference(s, slug){
  s.references = s.references.filter(x => x !== slug);
  drawAttachments(s);
}

// The picker is team by team: first the teams (alphabetical), the newest
// screen on top inside each; at the end, drafts that were not put in any team.
function referencePicker(s, anchor){
  const k = openLayer(anchor, 'left');
  k.classList.add('ref-picker');
  k.innerHTML = '<input class="rp-search" type="search" placeholder="Search a team, project or screen">' +
    '<div class="rp-list"></div>' +
    '<div class="rp-note">The selected screen does not change; the agent looks at its layout ' +
    'and writes the content according to your request.</div>';
  const list = $(k, '.rp-list'), search = $(k, '.rp-search');
  const teamOf = e => { const path = e.folder ? folderPath(e.folder) : []; return path[0] || null; };

  const draw = () => {
    const q = search.value.trim().toLocaleLowerCase();
    const candidates = SHARED.screens.filter(e => e.slug !== s.slug &&
      !s.references.includes(e.slug) &&
      (!q || (e.title || '').toLocaleLowerCase().includes(q) ||
       (e.folder && pathText(e.folder).toLocaleLowerCase().includes(q))));
    if (!candidates.length){
      list.innerHTML = '<div class="rp-empty">' + (q ? 'No matching screen.'
        : 'There is no other screen to reference.') + '</div>';
      return;
    }
    const groups = new Map();
    for (const e of candidates){
      const team = teamOf(e);
      const key = team ? team.id : '';
      if (!groups.has(key)) groups.set(key, {team, screens: []});
      groups.get(key).screens.push(e);
    }
    const sorted = [...groups.values()].sort((a, b) =>
      !a.team ? 1 : !b.team ? -1 : a.team.name.localeCompare(b.team.name));
    list.innerHTML = sorted.map(({team, screens}) =>
      `<div class="rp-group">${team ? avatarHtml(team, 'small') + esc(team.name)
                                    : ICON_DRAFT.replace('<svg ', '<svg width="14" height="14" ') + 'Drafts'}</div>` +
      screens.sort((a, b) => (b.date || 0) - (a.date || 0)).map(e => {
        // The team's name is in the group heading; only the project path stays on the row.
        const project = e.folder ? folderPath(e.folder).slice(1).map(x => x.name).join(' / ') : '';
        return `<button class="item" data-ref="${esc(e.slug)}">
          <img loading="lazy" alt="" src="/preview/${esc(e.slug)}/preview.png" onerror="this.style.visibility='hidden'">
          <span class="rp-text"><span class="rp-name">${esc(e.title)}</span>
            ${project ? `<span class="rp-place">${esc(project)}</span>` : ''}</span></button>`;
      }).join('')).join('');
  };
  search.addEventListener('input', draw);
  list.addEventListener('click', ev => {
    const b = ev.target.closest('[data-ref]');
    if (!b) return;
    closeLayer();
    addReference(s, b.dataset.ref);
  });
  draw();
  search.focus();
}

// From the gallery or from the screen being viewed: an empty new tab with the
// reference attached. The new screen's folder is unknown — the reference may
// belong to another team — so it falls into Drafts; the person moves it to
// their own team afterwards.
function newScreenWithReference(slug){
  const t = createTab({kind:'project', references:[slug]});
  switchTab(t);
  saveTabs();
  drawAttachments(t);
  $(t.cLarge, 'textarea').focus();
}

// Drag-and-drop over the whole body. `depth` exists because of the dragleave
// events that nested nodes produce: the veil must not close before the mouse
// has really left.
function setupDrop(s){
  let depth = 0;
  const hasFiles = e => Array.from(e.dataTransfer && e.dataTransfer.types || [])
                             .includes('Files');
  const finish = () => { depth = 0; s.root.classList.remove('dropping'); };

  s.root.addEventListener('dragenter', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    if (++depth === 1) s.root.classList.add('dropping');
  });
  s.root.addEventListener('dragover', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
  });
  s.root.addEventListener('dragleave', () => { if (--depth <= 0) finish(); });
  s.root.addEventListener('drop', e => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    finish();
    addFiles(s, e.dataTransfer.files);
  });
}

function setupComposer(s, form){
  const input = $(form, 'textarea');
  const send  = $(form, '.send');
  const stopBtn = $(form, '.stop');
  const model = $(form, '.s-model');

  const resize = () => {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 180) + 'px';
    send.classList.toggle('ready', Boolean(input.value.trim()));
  };
  input.addEventListener('input', resize);
  // Enter sends, Shift+Enter goes to the next line: real requests are not one
  // line, a screen description easily runs five.
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing){
      e.preventDefault(); form.requestSubmit();
    }
  });
  form.addEventListener('submit', e => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || s.run) return;
    input.value = ''; resize();
    startRound(s, text);
  });
  if (stopBtn) stopBtn.addEventListener('click', () => stop(s));

  model.addEventListener('change', () => { s.model = model.value || null; refreshComposers(s); });

  $(form, '.chip button').addEventListener('click', () => clearSelection(s));

  // Image: pick from a folder, paste, or drag-and-drop (see setupDrop).
  const attInput = $(form, '.att-input');
  $(form, '.att').addEventListener('click', () => attInput.click());
  attInput.addEventListener('change', () => {
    addFiles(s, attInput.files);
    // Picking the same file a second time is a request too: if the value is not
    // reset, `change` does not fire and the selection silently does nothing.
    attInput.value = '';
  });
  input.addEventListener('paste', e => {
    const files = Array.from(e.clipboardData && e.clipboardData.files || []);
    if (!files.length) return;
    e.preventDefault();
    addFiles(s, files);
  });
  $(form, '.ref').addEventListener('click', e => referencePicker(s, e.currentTarget));
  $(form, '.attachments').addEventListener('click', e => {
    const rm = e.target.closest('.remove');
    if (!rm) return;
    if (rm.dataset.ref) removeReference(s, rm.dataset.ref);
    else if (rm.dataset.doc){ s.documents.splice(Number(rm.dataset.doc), 1); drawAttachments(s); }
    else removeImage(s, Number(rm.dataset.index));
  });
}

// There are two composers (landing and chat) and both write to the same tab;
// the model choice is a property of the tab, not of the box.
function refreshComposers(s){
  for (const form of [s.cLarge, s.cSmall]){
    const model = $(form, '.s-model');
    const cache = SHARED.models[s.engine];
    // A dropdown with a single option is decoration, not choice: if the engine
    // has only one model, the selector should not show at all.
    if (cache && cache.list.length > 1){
      model.innerHTML = cache.list.map(m =>
        `<option value="${esc(m.id)}" ${m.id === (s.model || cache.default) ? 'selected' : ''}
          >${esc(m.label)}</option>`).join('');
      model.hidden = false;
    }else{
      model.innerHTML = ''; model.hidden = true;
    }
    const stopBtn = $(form, '.stop');
    if (stopBtn) stopBtn.hidden = !s.run;
    $(form, '.send').hidden = Boolean(s.run);
    const chip = $(form, '.chip');
    if (s.selection){
      $(chip, 'b').textContent = '<' + s.selection.name + '>';
      $(chip, 'i').textContent = s.selection.shell
        ? '· ' + s.selection.shell.name + ' — not part of the screen'
        : (s.selection.text || '');
      chip.classList.toggle('shell', Boolean(s.selection.shell));
      chip.hidden = false;
    }else chip.hidden = true;
  }
}

async function loadModels(s){
  const engine = s.engine;
  if (!engine || SHARED.models[engine]) { refreshComposers(s); return; }
  try{
    const d = await (await fetch('/models?engine=' + encodeURIComponent(engine))).json();
    SHARED.models[engine] = {list: d.models || [], default: d.default};
  }catch(e){
    SHARED.models[engine] = {list: [], default: null};
  }
  refreshComposers(s);
}

function setSelection(s, selection){ s.selection = selection; refreshComposers(s); }
function clearSelection(s){
  s.selection = null;
  refreshComposers(s);
  sendToPreview(s, 'clearSelection');
  s.inspectorSelected = null;
}

// ── landing screen ────────────────────────────────────────────
function setupLanding(s){
  $(s.landing, '.b-screens .cards').addEventListener('click', e => {
    const k = e.target.closest('.card');
    if (k) openScreen(s, k.dataset.slug);
  });
  $(s.landing, '.all').addEventListener('click', () => openHome('recent'));
  drawLanding(s);
}

function drawLanding(s){
  const target = $(s.landing, '.target-folder');
  const k = s.folder && findFolder(s.folder);
  target.hidden = !k;
  if (k) target.innerHTML = (k.parent ? ICON_FOLDER : avatarHtml(k, 'small')) +
    'The new screen will be saved to the ' + (k.parent ? 'project ' : 'team ') +
    '<b>' + esc(pathText(k.id)) + '</b>';

  const section = $(s.landing, '.b-screens');
  section.hidden = !SHARED.screens.length;
  $(section, '.cards').innerHTML = SHARED.screens.slice(0, 8).map(cardHtml).join('');
}

function cardHtml(k, {menu = false, showFolder = false} = {}){
  const o = k.summary || {};
  const clean = o.passed && !(o.findings_by_round || []).slice(-1)[0];
  const kl = showFolder && k.folder && findFolder(k.folder);
  const card = `<button type="button" class="card" data-slug="${esc(k.slug)}">
    <span class="cover"><img loading="lazy" alt=""
      src="/preview/${esc(k.slug)}/preview.png"
      onerror="this.style.display='none'"></span>
    <span class="name">${esc(k.title)}</span>
    <span class="sub">
      ${dayText(k.date) ? `<span>${esc(dayText(k.date))}</span>` : ''}
      ${(k.version || 1) > 1 ? `<span>${k.version} rounds</span>` : ''}
      ${clean ? '<span class="clean">clean</span>' : ''}
      ${k.engine ? `<span>${esc(k.engine)}</span>` : ''}
      ${kl ? `<span class="folder-label">${esc(pathText(kl.id))}</span>` : ''}
    </span></button>`;
  if (!menu) return card;
  // In the gallery a card can be moved: by dragging it onto a folder or by
  // choosing from the menu. The menu is not a second way, it is the accessible
  // way — drag-and-drop cannot be done with a keyboard.
  return `<div class="card-wrap" draggable="true" data-slug="${esc(k.slug)}">${card}
    <button type="button" class="card-menu" data-menu="${esc(k.slug)}"
      aria-label="Screen options — view, reference, move">${ICON_DOTS}</button></div>`;
}

function dayText(ts){
  if (!ts) return '';
  const d = new Date(ts * 1000), today = new Date();
  const same = d.toDateString() === today.toDateString();
  return same ? d.toTimeString().slice(0, 5)
              : d.toLocaleDateString(undefined, {day:'2-digit', month:'short'});
}

// ── gallery tab: home page ────────────────────────────────────
// Like a file browser. A top-level folder is a team, the ones under a team are
// projects; screens not put in any team are in "Drafts". A folder is only a
// record: the screen's address (slug) does not change when it is moved, and
// the preview, versions and follow-up rounds stay where they are.
const ICON_FOLDER = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
  'stroke-width="1.4" stroke-linejoin="round"><path d="M1.75 4.25c0-.55.45-1 1-1h3.4' +
  'l1.5 1.5h5.6c.55 0 1 .45 1 1v6.5c0 .55-.45 1-1 1H2.75c-.55 0-1-.45-1-1z"/></svg>';
const ICON_CLOCK = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
  'stroke-width="1.4" stroke-linecap="round"><circle cx="8" cy="8" r="5.8"/>' +
  '<path d="M8 4.8V8l2.2 1.4"/></svg>';
const ICON_DRAFT = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
  'stroke-width="1.4" stroke-linejoin="round"><path d="M3.5 1.75h6l3 3v9.5h-9z"/>' +
  '<path d="M9.5 1.75v3h3"/></svg>';
const ICON_TEAMS = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" ' +
  'stroke-width="1.4"><rect x="2" y="2" width="5" height="5" rx="1"/><rect x="9" y="2" ' +
  'width="5" height="5" rx="1"/><rect x="2" y="9" width="5" height="5" rx="1"/>' +
  '<rect x="9" y="9" width="5" height="5" rx="1"/></svg>';
const ICON_DOTS = '<svg viewBox="0 0 16 16" width="14" height="14" fill="currentColor">' +
  '<circle cx="3.5" cy="8" r="1.3"/><circle cx="8" cy="8" r="1.3"/>' +
  '<circle cx="12.5" cy="8" r="1.3"/></svg>';
const ICON_STAR = on => `<svg viewBox="0 0 16 16" width="14" height="14" ` +
  `fill="${on ? 'currentColor' : 'none'}" stroke="currentColor" stroke-width="1.3" ` +
  'stroke-linejoin="round"><path d="M8 1.9l1.85 3.9 4.2.5-3.1 2.9.8 4.2L8 11.3l-3.75 2.1.8-4.2' +
  '-3.1-2.9 4.2-.5z"/></svg>';

// Fixed views; every other value is a folder id.
const VIEWS = {
  recent: {name:'Recent screens', icon: ICON_CLOCK},
  drafts: {name:'Drafts',         icon: ICON_DRAFT},
  teams:  {name:'All teams',      icon: ICON_TEAMS},
};
// The previous version's view names: tabs saved in the browser carry these.
const LEGACY_VIEWS = {all:'recent', unfiled:'drafts'};

// A team avatar is a letter + a color. The color derives from the id: the
// avatar should not change when the name changes, and two teams starting with
// the same letter should still be told apart.
const AVATAR_COLORS = ['#34a853', '#f4c430', '#7b61ff', '#2f6fe4', '#e4572e',
                       '#0098d8', '#00a6aa', '#c2378b', '#8a6d3b', '#4a5568'];
function avatarHtml(k, size = ''){
  let h = 0;
  for (const c of k.id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  const color = AVATAR_COLORS[h % AVATAR_COLORS.length];
  const letter = (k.name.trim()[0] || '?').toLocaleUpperCase();
  const dark = color === '#f4c430';
  return `<span class="avatar ${size}" style="background:${color}${dark ? ';color:#1e1e1e' : ''}"
    aria-hidden="true">${esc(letter)}</span>`;
}

const findFolder = id => SHARED.folders.find(k => k.id === id) || null;
const subFolders = parent => SHARED.folders
  .filter(k => (k.parent || null) === (parent || null))
  .sort((a, b) => a.name.localeCompare(b.name));
const teams = () => subFolders(null);

function folderPath(id){
  const path = [];
  for (let k = findFolder(id); k && path.length < 40; k = findFolder(k.parent)) path.unshift(k);
  return path;
}
const pathText = id => folderPath(id).map(x => x.name).join(' / ');

// A folder itself and everything under it: one whole when counting and searching.
function subtree(id){
  const all = new Set([id]);
  for (let changed = true; changed;){
    changed = false;
    for (const k of SHARED.folders)
      if (k.parent && all.has(k.parent) && !all.has(k.id)){ all.add(k.id); changed = true; }
  }
  return all;
}
const screensIn = id => {
  const tree = subtree(id);
  return SHARED.screens.filter(e => e.folder && tree.has(e.folder));
};
const screenCount = id => screensIn(id).length;

// Stars belong to the person, and so that they do not pollute the shared
// layout they are written to the browser, not the server.
const STAR_KEY = 'studio.stars';
let STARS = [];
try{ STARS = JSON.parse(localStorage.getItem(STAR_KEY) || '[]'); }catch(e){ STARS = []; }
function toggleStar(id){
  STARS = STARS.includes(id) ? STARS.filter(x => x !== id) : STARS.concat(id);
  try{ localStorage.setItem(STAR_KEY, JSON.stringify(STARS)); }catch(e){ /* private window */ }
  for (const t of TABS) if (t.kind === 'gallery') drawGallery(t);
}

// The server's answer is always the whole layout: the client does not patch
// its own copy, it replaces it.
function applyLayout(d){
  SHARED.folders = d.folders || [];
  SHARED.placements = d.placements || {};
  for (const e of SHARED.screens) e.folder = SHARED.placements[e.slug] || null;
  for (const t of TABS){
    if (t.kind === 'gallery'){
      if (!VIEWS[t.folder] && !findFolder(t.folder)) t.folder = 'teams';
      drawGallery(t);
    }else if (!t.slug) drawLanding(t);
  }
  refreshBar();
}

async function folderRequest(s, request){
  try{
    const r = await fetch('/folder', {method:'POST', headers:{'content-type':'application/json'},
                                      body: JSON.stringify(request)});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || 'the action could not be done');
    applyLayout(d);
    return d;
  }catch(e){
    if (s && s.kind === 'gallery') galleryWarn(s, e.message);
    else if (s) warn(s, e.message);
    return null;
  }
}

async function loadFolders(){
  try{ applyLayout(await (await fetch('/folders')).json()); }
  catch(e){ /* without a layout every screen shows as a draft */ }
}

function galleryWarn(s, text){
  const main = $(s.gallery, '.gallery-main');
  let el = $(main, '.ga-warn');
  if (!el){ el = document.createElement('div'); el.className = 'ga-warn'; main.append(el); }
  el.textContent = text;
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.remove(), 5000);
}

function openHome(view){
  let g = TABS.find(x => x.kind === 'gallery');
  if (!g) g = createTab({kind:'gallery', folder: view});
  else if (view && g.folder !== view) selectFolder(g, view);
  switchTab(g);
  saveTabs();
}

function selectFolder(s, id, {pushHistory = true} = {}){
  if (id === s.folder) return;
  if (pushHistory){ s.history.push(s.folder); s.forward = []; }
  s.folder = id;
  $(s.gallery, '.search').value = '';
  drawGallery(s);
  $(s.gallery, '.gallery-main').scrollTop = 0;
  saveTabs();
}

// To type a name, an input is put in the place; Enter or losing focus saves,
// Esc cancels. Not prompt(): it locks the page and does not show where what
// was typed will land.
function nameInput(s, slot, {initial = '', hint = 'Name', save}){
  const g = document.createElement('input');
  g.className = 'fn-input';
  g.value = initial;
  g.maxLength = 60;
  g.placeholder = hint;
  slot.replaceWith(g);
  g.focus(); g.select();
  let done = false;
  const finish = async ok => {
    if (done) return;
    done = true;
    const name = g.value.trim();
    if (ok && name && name !== initial) await save(name);
    drawGallery(s);
  };
  g.addEventListener('click', e => e.stopPropagation());
  g.addEventListener('keydown', e => {
    if (e.key === 'Enter'){ e.preventDefault(); finish(true); }
    if (e.key === 'Escape'){ e.preventDefault(); finish(false); }
  });
  g.addEventListener('blur', () => finish(true));
}

// New team or project: a dashed card at the head of the grid, with the name inside.
function newFolder(s, parent){
  const isTeam = !parent;
  if (isTeam && s.folder !== 'teams') selectFolder(s, 'teams');
  const grid = $(s.gallery, isTeam ? '.team-cards' : '.project-cards');
  if (!grid) return;
  const card = document.createElement('div');
  card.className = isTeam ? 'team-card new' : 'project-card new';
  card.innerHTML = isTeam ? '<span class="avatar" style="background:var(--text-3)">+</span><span class="slot"></span>'
                          : '<span class="cover">' + ICON_FOLDER + '</span><span class="slot"></span>';
  grid.prepend(card);
  grid.closest('.ga-section') && (grid.closest('.ga-section').hidden = false);
  nameInput(s, $(card, '.slot'), {hint: isTeam ? 'Team name — e.g. Payments' : 'Project name',
    save: async name => {
      const d = await folderRequest(s, {action:'create', name, parent: parent || null});
      if (d && d.folder && !isTeam) return;       // project: stay on the team page
      if (d && d.folder) selectFolder(s, d.folder.id);
    }});
}

function renameFolder(s, id){
  const k = findFolder(id);
  const slot = k && $(s.gallery, `[data-name-for="${CSS.escape(id)}"]`);
  if (slot) nameInput(s, slot, {initial: k.name,
    save: name => folderRequest(s, {action:'rename', id, name})});
}

function folderMenu(s, id, anchor){
  const k = findFolder(id);
  if (!k) return;
  const isTeam = !k.parent;
  const m = openLayer(anchor, 'right');
  // A project can be moved to another team or become a team of its own.
  const targets = isTeam ? [] : teams().filter(x => x.id !== k.parent && !subtree(id).has(x.id));
  m.innerHTML =
    `<div class="title">${esc(k.name)}</div>` +
    `<button class="item" data-act="star">${STARS.includes(id) ? 'Remove star' : 'Star'}</button>` +
    '<button class="item" data-act="rename">Rename</button>' +
    `<button class="item" data-act="new">New screen in this ${isTeam ? 'team' : 'project'}</button>` +
    (isTeam ? '<button class="item" data-act="project">New project</button>' : '') +
    (!isTeam ? '<div class="sep"></div><div class="title">Move to another team</div>' +
      '<div style="max-height:220px;overflow:auto">' + targets.map(x =>
        `<button class="item" data-act="move" data-parent="${esc(x.id)}">${avatarHtml(x, 'small')}${esc(x.name)}</button>`
      ).join('') + '<button class="item" data-act="move" data-parent="">Make it a team of its own</button></div>' : '') +
    '<div class="sep"></div>' +
    `<button class="item" data-act="delete">Remove ${isTeam ? 'team' : 'project'}` +
    '<span class="right">screens are not deleted</span></button>';
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    closeLayer();
    const act = b.dataset.act;
    if (act === 'star') toggleStar(id);
    if (act === 'rename') renameFolder(s, id);
    if (act === 'new') newScreen(id);
    if (act === 'project'){ if (s.folder !== id) selectFolder(s, id); newFolder(s, id); }
    if (act === 'move') await folderRequest(s, {action:'move-folder', id, parent: b.dataset.parent || null});
    if (act === 'delete'){
      // The server lifts the contents one level up. A team's projects would
      // silently become teams that way. It is not removed until it is empty.
      if (subFolders(id).length){
        galleryWarn(s, `First move or remove the projects inside “${k.name}”.`);
        return;
      }
      if (s.folder === id) s.folder = k.parent || 'teams';
      await folderRequest(s, {action:'delete', id});
      galleryWarn(s, `“${k.name}” was removed. The screens inside ` +
                    (k.parent ? 'were moved to the team.' : 'were moved to Drafts.'));
    }
  });
}

function screenMenu(s, slug, anchor){
  const e = SHARED.screens.find(x => x.slug === slug);
  if (!e) return;
  const m = openLayer(anchor, 'right');
  // Targets team by team: first the team itself, its projects below.
  const rows = [];
  const walk = (parent, depth) => subFolders(parent).forEach(k => {
    rows.push({k, depth}); walk(k.id, depth + 1);
  });
  walk(null, 0);
  // Two ways of looking at another team's screen: looking without touching
  // (presentation, no chat) and using it as a reference for your own new
  // screen. Opening the card opens the screen with its chat, and a request
  // typed there changes that screen.
  m.innerHTML =
    '<button class="item" data-act="view">Just look<span class="right">no chat</span></button>' +
    '<button class="item" data-act="reference">New screen using it as a reference</button>' +
    '<div class="sep"></div><div class="title">Move</div>' +
    (rows.length ? '<div style="max-height:300px;overflow:auto">' + rows.map(({k, depth}) =>
      `<button class="item${k.id === e.folder ? ' selected' : ''}" data-folder="${esc(k.id)}"
         style="padding-left:${9 + depth * 16}px">` +
      (depth ? ICON_FOLDER.replace('<svg ', '<svg width="14" height="14" ') : avatarHtml(k, 'small')) +
      esc(k.name) + (k.id === e.folder ? '<span class="right">here</span>' : '') + '</button>').join('') + '</div>'
      : '<div class="row" style="color:var(--text-2)">No teams yet</div>') +
    '<div class="sep"></div>' +
    (e.folder ? '<button class="item" data-folder="">Move out to Drafts</button>' : '') +
    '<button class="item" data-new="1">+ Create a team and move it there</button>';
  m.addEventListener('click', async ev => {
    const b = ev.target.closest('button');
    if (!b) return;
    closeLayer();
    if (b.dataset.act === 'view'){ openPresentation(slug, e.title); return; }
    if (b.dataset.act === 'reference'){ newScreenWithReference(slug); return; }
    if (b.dataset.new){
      selectFolder(s, 'teams');
      const grid = $(s.gallery, '.team-cards');
      const card = document.createElement('div');
      card.className = 'team-card new';
      card.innerHTML = '<span class="avatar" style="background:var(--text-3)">+</span><span class="slot"></span>';
      grid.prepend(card);
      nameInput(s, $(card, '.slot'), {hint:'Team name', save: async name => {
        const d = await folderRequest(s, {action:'create', name, parent: null});
        if (d && d.folder) await folderRequest(s, {action:'move', slug, folder: d.folder.id});
      }});
      return;
    }
    const target = b.dataset.folder || null;
    if (target === (e.folder || null)) return;
    await folderRequest(s, {action:'move', slug, folder: target});
  });
}

function newScreen(folder){
  const t = createTab({kind:'project', folder: folder || null});
  switchTab(t);
  saveTabs();
}

// Drag-and-drop: a screen card onto a team, a project, a starred row or
// "Drafts"; a project card onto another team.
const DRAG_SCREEN = 'application/x-figsmith-screen';
const DRAG_FOLDER = 'application/x-figsmith-folder';
const dropTarget = el => el.closest('[data-drop]');

function setupGallery(s){
  const g = s.gallery;
  $(g, '.search').addEventListener('input', () => drawGallery(s));
  $(g, '.ga-new').addEventListener('click', () => {
    if (s.folder === 'teams') newFolder(s, null);
    else newScreen(findFolder(s.folder) ? s.folder : null);
  });
  $(g, '.ga-secondary').addEventListener('click', () => {
    if (findFolder(s.folder)) newFolder(s, s.folder);
  });
  $(g, '.ga-back').addEventListener('click', () => {
    if (!s.history.length) return;
    s.forward.push(s.folder);
    selectFolder(s, s.history.pop(), {pushHistory:false});
  });
  $(g, '.ga-fwd').addEventListener('click', () => {
    if (!s.forward.length) return;
    s.history.push(s.folder);
    selectFolder(s, s.forward.pop(), {pushHistory:false});
  });

  g.addEventListener('click', e => {
    if (e.target.closest('.fn-input')) return;
    const star = e.target.closest('[data-star]');
    if (star){ e.stopPropagation(); toggleStar(star.dataset.star); return; }
    const fm = e.target.closest('[data-fmenu]');
    if (fm){ e.stopPropagation(); folderMenu(s, fm.dataset.fmenu, fm); return; }
    const em = e.target.closest('.card-menu');
    if (em){ e.stopPropagation(); screenMenu(s, em.dataset.menu, em); return; }
    const card = e.target.closest('.card');
    if (card){
      // Moving to a screen opens a new project tab: the home page is a list,
      // not a place where work is done.
      const p = TABS.find(x => x.kind === 'project' && x.slug === card.dataset.slug);
      if (p){ switchTab(p); return; }
      const fresh = createTab({kind:'project'});
      switchTab(fresh);
      openScreen(fresh, card.dataset.slug);
      return;
    }
    const go = e.target.closest('[data-go]');
    if (go) selectFolder(s, go.dataset.go);
  });
  g.addEventListener('keydown', e => {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[data-go][role=button]')){
      e.preventDefault(); e.target.click();
    }
  });
  g.addEventListener('dblclick', e => {
    const nameEl = e.target.closest('[data-name-for]');
    if (nameEl) renameFolder(s, nameEl.dataset.nameFor);
  });

  g.addEventListener('dragstart', e => {
    const card = e.target.closest('.card-wrap');
    const project = e.target.closest('.project-card[data-go]');
    if (card){
      e.dataTransfer.setData(DRAG_SCREEN, card.dataset.slug);
      card.classList.add('dragging');
    }else if (project){
      e.dataTransfer.setData(DRAG_FOLDER, project.dataset.go);
      project.classList.add('dragging');
    }else return;
    e.dataTransfer.effectAllowed = 'move';
  });
  g.addEventListener('dragend', () =>
    $$(g, '.dragging, .target').forEach(x => x.classList.remove('dragging', 'target')));
  g.addEventListener('dragover', e => {
    const h = dropTarget(e.target);
    const kinds = [...e.dataTransfer.types];
    const screen = kinds.includes(DRAG_SCREEN), folder = kinds.includes(DRAG_FOLDER);
    if (!h || !(screen || folder)) return;
    // Projects can only be dropped on a team; drafts are not a place.
    if (folder && (h.dataset.drop === 'drafts' || findFolder(h.dataset.drop)?.parent)) return;
    e.preventDefault();
    $$(g, '.target').forEach(x => x !== h && x.classList.remove('target'));
    h.classList.add('target');
  });
  g.addEventListener('dragleave', e => {
    const h = dropTarget(e.target);
    if (h && !h.contains(e.relatedTarget)) h.classList.remove('target');
  });
  g.addEventListener('drop', async e => {
    const h = dropTarget(e.target);
    if (!h) return;
    e.preventDefault();
    h.classList.remove('target');
    const target = h.dataset.drop === 'drafts' ? null : h.dataset.drop;
    const slug = e.dataTransfer.getData(DRAG_SCREEN);
    const fid = e.dataTransfer.getData(DRAG_FOLDER);
    if (slug) await folderRequest(s, {action:'move', slug, folder: target});
    else if (fid && fid !== target) await folderRequest(s, {action:'move-folder', id: fid, parent: target});
  });
}

function cornerHtml(k){
  const on = STARS.includes(k.id);
  return `<span class="corner">
    <button type="button" class="star${on ? ' on' : ''}" data-star="${esc(k.id)}"
      aria-label="${on ? 'Remove star' : 'Star'}" aria-pressed="${on}">${ICON_STAR(on)}</button>
    <button type="button" data-fmenu="${esc(k.id)}" aria-label="${esc(k.name)} options">${ICON_DOTS}</button>
  </span>`;
}

function teamCardHtml(k){
  const projects = subFolders(k.id).length, screens = screenCount(k.id);
  const sub = [projects ? projects + ' project' + (projects === 1 ? '' : 's') : '',
               screens + ' screen' + (screens === 1 ? '' : 's')].filter(Boolean).join(' · ');
  return `<div class="team-card" role="button" tabindex="0" data-go="${esc(k.id)}" data-drop="${esc(k.id)}">
    ${avatarHtml(k)}
    <span class="name" data-name-for="${esc(k.id)}">${esc(k.name)}</span>
    <span class="sub">${esc(sub)}</span>
    ${cornerHtml(k)}</div>`;
}

function projectCardHtml(k){
  const inside = screensIn(k.id).sort((a, b) => (b.date || 0) - (a.date || 0));
  const cover = inside[0]
    ? `<img loading="lazy" alt="" src="/preview/${esc(inside[0].slug)}/preview.png" onerror="this.remove()">`
    : ICON_FOLDER;
  return `<div class="project-card" role="button" tabindex="0" draggable="true"
      data-go="${esc(k.id)}" data-drop="${esc(k.id)}">
    <span class="cover">${cover}</span>
    <span class="name">${ICON_FOLDER}<span data-name-for="${esc(k.id)}">${esc(k.name)}</span></span>
    <span class="sub">${inside.length} screen${inside.length === 1 ? '' : 's'}</span>
    ${cornerHtml(k)}</div>`;
}

function drawSidebar(s){
  const current = s.folder;
  const row = (id, icon, name, {count = '', drop = '', selected = current === id} = {}) =>
    `<div class="fn-row${selected ? ' selected' : ''}" role="button" tabindex="0" data-go="${esc(id)}"
       ${drop ? `data-drop="${esc(drop)}"` : ''} title="${esc(name)}">
       ${icon}<span class="name">${esc(name)}</span>${count !== '' ? `<span class="count">${count}</span>` : ''}</div>`;
  const draftCount = SHARED.screens.filter(e => !e.folder).length;
  // While looking inside a team's folder, "All teams" should show as selected.
  const insideTeam = Boolean(findFolder(current));
  const starred = STARS.map(findFolder).filter(Boolean);
  $(s.gallery, '.folder-nav').innerHTML =
    row('recent', ICON_CLOCK, 'Recent screens', {count: SHARED.screens.length}) +
    '<div style="height:1px;background:var(--line);margin:10px 4px"></div>' +
    row('drafts', ICON_DRAFT, 'Drafts', {count: draftCount || '', drop:'drafts'}) +
    row('teams', ICON_TEAMS, 'All teams', {count: teams().length || '',
                                           selected: current === 'teams' || insideTeam}) +
    '<div class="fn-group">Starred</div>' +
    (starred.length ? starred.map(k => row(k.id,
        k.parent ? ICON_FOLDER : avatarHtml(k, 'small'),
        k.parent ? pathText(k.id) : k.name, {drop: k.id})).join('')
      : '<div style="padding:2px 8px;font-size:12px;color:var(--text-3);line-height:1.5">' +
        'Star the teams and projects you open often, and they stay here.</div>');
}

function screenGrid(s, list, {empty, showFolder = false}){
  if (!list.length) return `<div class="empty-state">${empty}</div>`;
  return '<div class="cards screen-cards">' +
    list.map(e => cardHtml(e, {menu:true, showFolder})).join('') + '</div>';
}

function filterBySearch(s, list){
  const q = ($(s.gallery, '.search').value || '').trim().toLocaleLowerCase();
  if (!q) return list;
  return list.filter(e =>
    (e.title || '').toLocaleLowerCase().includes(q) ||
    (e.engine || '').includes(q) ||
    (e.model || '').toLocaleLowerCase().includes(q) ||
    (e.folder && pathText(e.folder).toLocaleLowerCase().includes(q)));
}

function drawGallery(s){
  const g = s.gallery;
  if (LEGACY_VIEWS[s.folder]) s.folder = LEGACY_VIEWS[s.folder];
  if (!VIEWS[s.folder] && !findFolder(s.folder)) s.folder = 'teams';
  const current = s.folder;
  const k = findFolder(current);
  const query = ($(g, '.search').value || '').trim();
  drawSidebar(s);

  $(g, '.ga-back').disabled = !s.history.length;
  $(g, '.ga-fwd').disabled = !s.forward.length;

  // Top bar: where you are and the primary job here.
  const path = $(g, '.ga-path');
  if (k){
    const chain = [{id:'teams', name:'All teams'}].concat(folderPath(k.id));
    path.innerHTML = chain.map((x, i) => i === chain.length - 1
      ? `<span class="last">${esc(x.name)}</span>`
      : `<button type="button" data-go="${esc(x.id)}">${esc(x.name)}</button><span class="sep">/</span>`
    ).join('');
  }else path.innerHTML = `<span class="last">${esc(VIEWS[current].name)}</span>`;
  const secondary = $(g, '.ga-secondary');
  secondary.hidden = !k;
  secondary.textContent = k && !k.parent ? '+ Project' : '+ Subfolder';
  $(g, '.ga-new').textContent = current === 'teams' ? '+ Team'
    : k ? (k.parent ? 'New screen in this project' : 'New screen in this team') : 'New screen';
  $(g, '.search').placeholder = current === 'teams' ? 'Search teams and screens'
    : k ? `Search in “${k.name}”` : 'Search screens';

  const content = $(g, '.ga-content');
  const allScreens = SHARED.screens;

  if (current === 'teams' && !query){
    const list = teams();
    const drafts = allScreens.filter(e => !e.folder).length;
    content.innerHTML = `<div class="teams-layout">
      <div><div class="team-cards">${list.map(teamCardHtml).join('')}</div>
        ${list.length ? '' : '<div class="empty-state"><b>No teams yet</b>' +
          'Open the first team with “+ Team” at the top right — for example Payments, ' +
          'Onboarding. You can drag screens from Drafts into a team later.</div>'}</div>
      <aside class="org-panel">
        <span class="avatar large">P</span>
        <h3>Figsmith</h3>
        <div class="identity">Screen studio</div>
        <div class="summary">${list.length} team${list.length === 1 ? '' : 's'} · ${allScreens.length} screen${allScreens.length === 1 ? '' : 's'}</div>
        <hr>
        <div class="row">${ICON_TEAMS.replace('<svg ', '<svg width="15" height="15" ')}Teams<b>${list.length}</b></div>
        <div class="row">${ICON_FOLDER.replace('<svg ', '<svg width="15" height="15" ')}Projects<b>${SHARED.folders.length - list.length}</b></div>
        <div class="row" role="button" tabindex="0" data-go="drafts" style="cursor:pointer">
          ${ICON_DRAFT.replace('<svg ', '<svg width="15" height="15" ')}Drafts<b>${drafts}</b></div>
        <hr>
        <div class="note">Teams and projects are only layout: there is no
          "who sees what, who edits" yet — the studio has no identity, everyone sees everything.</div>
      </aside></div>`;
    return;
  }

  if (k){
    const subs = subFolders(k.id);
    const here = filterBySearch(s, query ? screensIn(k.id)
                                         : allScreens.filter(e => e.folder === k.id));
    const isTeam = !k.parent;
    content.innerHTML =
      `<div class="team-head">${isTeam ? avatarHtml(k, 'large') : ''}
        <div><h2 data-name-for="${esc(k.id)}">${esc(k.name)}</h2>
          <div class="sub">${subs.length ? subs.length + (isTeam ? ' project' + (subs.length === 1 ? '' : 's') + ' · ' : ' folder' + (subs.length === 1 ? '' : 's') + ' · ') : ''}${screenCount(k.id)} screen${screenCount(k.id) === 1 ? '' : 's'}</div></div>
        ${cornerHtml(k)}</div>` +
      (!query ? `<div class="ga-section" ${subs.length ? '' : 'hidden'}>
        <div class="ga-sub-title">${isTeam ? 'Projects' : 'Folders'}</div>
        <div class="project-cards">${subs.map(projectCardHtml).join('')}</div></div>` : '') +
      '<div class="ga-section"><div class="ga-sub-title">' +
        (query ? 'Search results' : isTeam && subs.length ? 'The team’s own screens' : 'Screens') + '</div>' +
      screenGrid(s, here, {showFolder: Boolean(query), empty: query
        ? '<b>No matching screen</b>Try changing the search.'
        : `<b>No screens in this ${isTeam ? 'team' : 'project'} yet</b>` +
          'Start here with “New screen”, or move a screen from Drafts using the ' +
          'card’s menu.'}) + '</div>';
    return;
  }

  // Search on Recent screens, Drafts and the teams page: a flat list of screens.
  let list = current === 'drafts' ? allScreens.filter(e => !e.folder) : allScreens.slice();
  list.sort((a, b) => (b.date || 0) - (a.date || 0));
  list = filterBySearch(s, list);
  content.innerHTML = screenGrid(s, list, {showFolder: current !== 'drafts', empty:
    !allScreens.length ? '<b>No screens yet</b>Write a need in a new tab, and your first screen will gather here.'
    : query ? '<b>No matching screen</b>Try changing the search.'
    : '<b>No drafts</b>All screens are in a team.'});
}

async function loadScreens(){
  try{
    const {screens} = await (await fetch('/screens')).json();
    SHARED.screens = screens || [];
  }catch(e){ SHARED.screens = []; }
  for (const e of SHARED.screens)
    if (e.folder === undefined) e.folder = SHARED.placements[e.slug] || null;
  for (const s of TABS){
    if (s.kind === 'gallery') drawGallery(s);
    else if (!s.slug) drawLanding(s);
  }
  refreshBar();
}

// ── chat: one round ───────────────────────────────────────────
// A round = the user's sentence + the work the agent did in response + the
// resulting version. The three sit together, because the first question of
// someone who wants to go back to a version is "what had I asked for in that
// version".
// The event kinds the server emits. The list exists for subscription:
// `listen` subscribes to all of them, and `GROUP_OF` says which group each
// one is written to.
const PHASE = {
  'run.start':'request', 'skill.source':'source', 'skill.loaded':'info',
  'think':'build', 'delta':'build', 'tool.call':'build', 'usage':'build',
  'file.write':'write', 'gate.start':'check', 'gate.pass':'check',
  'judge.start':'check', 'judge.done':'check',
  'repair.round':'repair', 'run.error':'error', 'run.done':'result',
};
// The log is read in groups: each phase carries its own heading, and the steps
// sit under that heading. The heading is written in two states — present tense
// while the work is going, past tense once it is done; the difference between
// "reads" and "read" says in a single word whether the log is live or a
// finished job.
const GROUP = {
  queue:  {mark:'…', running:'Waiting in the queue',        done:'Waited in the queue'},
  source: {mark:'⌄', running:'Reading the design system',   done:'Read the design system'},
  build:  {mark:'✎', running:'Building the screen',         done:'Built the screen'},
  write:  {mark:'✓', running:'Writing the screen to file',  done:'Wrote the screen to file'},
  check:  {mark:'◇', running:'Checking its own output',     done:'Checked its own output'},
  repair: {mark:'↺', running:'Fixing the findings',         done:'Fixed the findings'},
  error:  {mark:'✕', running:'Hit an error',                done:'Error'},
};
// Which event is written to which group.
const GROUP_OF = {
  'run.start':'source', 'skill.source':'source', 'skill.loaded':'source',
  'think':'build', 'delta':'build', 'tool.call':'build', 'usage':'build',
  'file.write':'write', 'gate.start':'check', 'gate.pass':'check',
  'judge.start':'check', 'judge.done':'check',
  'gate.finding':'check', 'repair.round':'repair', 'run.error':'error',
};
// The user is not a developer: `bash`, `apply_patch` tell them nothing.
const TOOLS = {
  skill:'reading the design system', view:'reading a file', bash:'writing a file',
  apply_patch:'editing the file', write:'writing a file',
  str_replace:'editing the file',
};

function myBubble(s, text, selection = null, attachments = [], references = [], documents = []){
  const el = document.createElement('div');
  el.className = 'me';
  if (documents.length){
    const b = document.createElement('div');
    b.className = 'documents';
    b.innerHTML = documents.map(x => '<span><b>' + esc(x.ext.toUpperCase()) + '</b>' +
      esc(x.name) + '</span>').join('');
    el.append(b);
  }
  // Reference screens are above the sentence too, together with whose screen
  // they are: when someone says "like that one", the answer to "like which"
  // should stay in the chat.
  const refs = references.map(slug => SHARED.screens.find(e => e.slug === slug))
                         .filter(Boolean);
  if (refs.length){
    const r = document.createElement('div');
    r.className = 'references';
    r.innerHTML = refs.map(e => '<span>Reference: <b>' + esc(e.title) + '</b>' +
      (e.folder ? ' · ' + esc(pathText(e.folder)) : '') + '</span>').join('');
    el.append(r);
  }
  // Images are above the sentence: a round later, the answer to "what did I
  // send" should stay in the chat, not in the user's file history.
  if (attachments.length){
    const g = document.createElement('div');
    g.className = 'images';
    g.innerHTML = attachments.map(att =>
      `<img src="${att.url}" alt="${esc(att.name)}" title="${esc(att.name)}">`).join('');
    el.append(g);
  }
  // The target stays above the sentence. The selection chip vanished once the
  // request was sent, and in the chat a sentence like "write 'Search' instead"
  // sat as text with no sign of which component it was said for — but the
  // round's meaning comes with that component.
  if (selection){
    const h = document.createElement('div');
    h.className = 'target';
    h.innerHTML = '<b>&lt;' + esc(selection.name) + '&gt;</b>' +
      (selection.text ? '<i>' + esc(selection.text) + '</i>' : '');
    el.append(h);
  }
  const g = document.createElement('div');
  g.textContent = text;
  el.append(g);
  s.feed.append(el);
  return el;
}

function systemLine(s, text){
  const el = document.createElement('div');
  el.className = 'system';
  el.textContent = text;
  s.feed.append(el);
  scrollToEnd(s);
}

function scrollToEnd(s){ s.feed.scrollTop = s.feed.scrollHeight; }

function workLog(s){
  const root = document.createElement('div');
  root.className = 'work-log running';
  root.innerHTML = `
    <div class="wl-head"><span class="dot"></span>
      <span class="secs">0.0 s</span><span class="what">starting…</span></div>
    <div class="groups"></div>`;
  s.feed.append(root);
  return {root, groups: $(root, '.groups'), secs: $(root, '.secs'), what: $(root, '.what'),
          map: new Map(), current: null};
}

// A group: the phase's heading and the steps under it. If the same phase comes
// a second time (a repair round makes the screen be written again), a new
// group is not opened, the existing group becomes active again — otherwise a
// long run repeated the same three headings five times.
function getGroup(log, key){
  let group = log.map.get(key);
  if (!group){
    const def = GROUP[key] || {mark:'·', running: key, done: key};
    const root = document.createElement('div');
    root.className = 'group';
    root.innerHTML = `
      <button type="button" class="group-head" aria-expanded="false">
        <span class="mark">${esc(def.mark)}</span>
        <span class="title">${esc(def.running)}</span>
        <span class="count"></span>
        <span class="arrow"><svg viewBox="0 0 16 16" width="12" height="12" fill="none"
          stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M6 4l4 4-4 4"/></svg></span>
      </button>
      <div class="steps" hidden></div>`;
    const head = $(root, '.group-head'), body = $(root, '.steps');
    head.addEventListener('click', () => {
      const open = body.hidden;
      body.hidden = !open;
      head.setAttribute('aria-expanded', String(open));
    });
    log.groups.append(root);
    group = {root, head, body, key, n: 0,
             title: $(root, '.title'), count: $(root, '.count')};
    log.map.set(key, group);
  }
  if (log.current !== group){
    if (log.current) finishGroup(log.current);
    group.root.classList.add('running');
    group.title.textContent = (GROUP[key] || {}).running || key;
    log.current = group;
    log.what.textContent = group.title.textContent.toLowerCase();
  }
  return group;
}

function finishGroup(group){
  if (!group) return;
  group.root.classList.remove('running');
  group.title.textContent = (GROUP[group.key] || {}).done || group.key;
}

function writeStep(log, {mark = '·', text, path = '', cls = '', group = null}){
  const target = group ? getGroup(log, group) : (log.current || getGroup(log, 'build'));
  const el = document.createElement('div');
  el.className = 'step' + (cls ? ' ' + cls : '');
  el.innerHTML = '<span class="mark">' + esc(mark) + '</span><span>' + text +
    (path ? '<br><span class="path">' + esc(path) + '</span>' : '') + '</span>';
  target.body.append(el);
  target.n++;
  target.count.textContent = target.n > 1 ? target.n : '';
  // A finding or an error is not hidden inside a closed group: this is the one
  // type of step the user needs to see.
  if (cls === 'error' || cls === 'finding'){
    target.root.classList.add(cls === 'error' ? 'dirty' : 'flagged');
    target.body.hidden = false;
    target.head.setAttribute('aria-expanded', 'true');
  }
  return el;
}

async function startRound(s, prompt){
  if (s.run) return;
  // Sending a request with a selection that belongs to the shell means asking
  // the agent to change a file it cannot see: the top bar, menu and bottom
  // navigation live in `core/template/`, not in `screen.jsx`. That run used to
  // start, take minutes, and end with nothing changed.
  if (s.selection && s.selection.shell){
    systemLine(s, 'The component you selected is ' + s.selection.shell.where + ' — part of the shell, ' +
      'not of this screen. The top bar, menu and bottom navigation are shared by every screen and ' +
      'live in the template; the agent cannot see them, so this request was not run. ' +
      'If it needs to change, that has to be discussed in the design system.');
    clearSelection(s);
    return;
  }
  // First request from the landing screen: the tab is now a project.
  if (s.landing.hidden === false){
    s.landing.hidden = true;
    s.work.hidden = false;
  }
  if (!s.slug){ s.name = shortName(prompt); drawStrip(); refreshBar(); }

  // With a selection the request applies only to that component: changing a
  // single node is both faster and less disruptive than regenerating the whole
  // screen.
  const displayPrompt = prompt;
  const full = s.selection ? selectionBrief(s.selection) + prompt : prompt;

  // Images and reference screens go with the round and leave the composer —
  // like the text.
  const attachments = s.attachments, references = s.references, documents = s.documents;
  clearAttachments(s);

  myBubble(s, prompt, s.selection, attachments, references, documents);
  const log = workLog(s);
  const round = s.round = {log, prompt, t0: Date.now(), findings: [], lines: 0,
                           tools: [], skills: [], repeats: 0, repairs: 0,
                           duration: 0, timer: null};
  round.timer = setInterval(() => {
    log.secs.textContent = ((Date.now() - round.t0) / 1000).toFixed(1) + ' s';
  }, 100);
  scrollToEnd(s);

  // A skeleton on the surface while there is no screen: an empty gray area does
  // not say "something is happening".
  if (!s.slug) showSkeleton(s);
  clearSelection(s);

  let answer;
  try{
    const r = await fetch('/generate', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({prompt: full, display_prompt: displayPrompt, engine: s.engine,
                            parent: s.slug || null, model: s.model || null,
                            images: attachments.map(att => ({type: att.type, data: att.data})),
                            references,
                            documents: documents.map(b => ({name: b.name, data: b.data}))})});
    answer = await r.json();
    if (!r.ok) throw new Error(answer.error || 'the run could not be started');
  }catch(err){
    // If the run did not start, the images and references go back to the user:
    // they should not have to pick them again.
    s.attachments = attachments; s.references = references; s.documents = documents; drawAttachments(s);
    clearInterval(round.timer);
    log.root.classList.remove('running');
    writeStep(log, {mark:'✕', text: esc(String(err.message || err)),
                    cls:'error', group:'error'});
    finishGroup(log.current);
    log.what.textContent = 'could not start';
    s.round = null;
    return;
  }

  s.run = answer.id;
  drawStrip();
  refreshComposers(s);
  listen(s, answer.id);
}

// A tab title from a long request. The full sentence does not fit on the tab,
// and the first three words are enough to say which screen it is.
function shortName(text){
  const t = text.replace(/\s+/g, ' ').trim();
  return t.length > 34 ? t.slice(0, 33).replace(/[\s,.:;]+\S*$/, '') + '…' : t;
}

function selectionBrief(selection){
  return `Component selected on the screen: <${selection.name}>` +
    (selection.text ? ` (its text: "${selection.text}")` : '') +
    (selection.inside ? `, inside ${selection.inside}` : '') +
    '. Change only this component, do not touch the rest of the screen. Request: ';
}

function showSkeleton(s){
  s.veil.hidden = false;
  s.wrap.hidden = true;
  s.veil.innerHTML = `<div class="skeleton">
    <i style="width:38%;height:20px"></i>
    <div class="row">
      <div class="box"><i style="width:45%"></i><i></i><i style="width:70%"></i></div>
      <div class="box"><i style="width:55%"></i><i style="height:24px"></i><i style="width:40%"></i></div>
    </div>
    <i style="height:12px"></i><i style="height:12px"></i><i style="width:60%;height:12px"></i>
    <div class="label">The agent is reading the design system</div></div>`;
}

function listen(s, runId){
  if (s.es) s.es.close();
  const es = s.es = new EventSource('/events?id=' + encodeURIComponent(runId));
  for (const kind of [...Object.keys(PHASE), 'gate.finding'])
    es.addEventListener(kind, ev => {
      if (s.round && s.round.queued) leftQueue(s, kind);
      handleEvent(s, kind, JSON.parse(ev.data));
    });
  es.addEventListener('run.queued', ev => writeQueue(s, JSON.parse(ev.data)));
  es.addEventListener('error', () => {
    // When the line drops, the browser reconnects by itself (CONNECTING) and
    // the server continues from `Last-Event-ID`, with the remaining events:
    // there is nothing to do here. CLOSED is permanent: the server restarted
    // and the run is not in memory, or a finished run's `run.done` never came.
    if (es !== s.es || es.readyState !== EventSource.CLOSED) return;
    streamLost(s);
  });
}

// While the limit on simultaneous runs is full, the run waits in the queue. As
// its position changes the same step is updated; the log should not grow into
// "3rd in line, 2nd in line…".
function writeQueue(s, event){
  const round = s.round;
  if (!round) return;
  const position = (event.data && event.data.position) || '?';
  const text = 'The limit on simultaneous runs is full — your position: <b>' +
    esc(String(position)) + '.</b>';
  if (round.queueStep) round.queueStep.lastElementChild.innerHTML = text;
  else round.queueStep = writeStep(round.log, {mark:'…', text, group:'queue'});
  round.log.what.textContent = 'queued · position ' + position;
  round.queued = true;
  if (s === active) scrollToEnd(s);
}

// Leaving the queue: either a slot opened and the run starts, or it was
// stopped while queued. The clock restarts for a run that starts, because the
// summary card measures the run, not the wait.
function leftQueue(s, kind){
  const round = s.round;
  round.queued = false;
  const waited = ((Date.now() - round.t0) / 1000).toFixed(1);
  const stopped = kind === 'run.error' || kind === 'run.done';
  if (round.queueStep) round.queueStep.lastElementChild.innerHTML = stopped
    ? 'Stopped while queued; the agent never started.'
    : 'Its turn came · waited <b>' + waited + ' s</b>.';
  if (!stopped) round.t0 = Date.now();
}

// On a permanent drop the round closes and the input opens. If `s.run` stayed
// set, the tab stayed locked: the send button is hidden until the run ends,
// and the line that would announce the run's end no longer exists.
function streamLost(s){
  const round = s.round;
  if (s.es){ s.es.close(); s.es = null; }
  s.run = null;
  s.round = null;
  if (round){
    clearInterval(round.timer);
    finishGroup(round.log.current);
    round.log.current = null;
    round.log.root.classList.remove('running');
    round.log.what.textContent = 'connection lost';
  }
  if (!s.slug) s.veil.innerHTML = '<div><b>The stream was lost</b>' +
    'The run may have finished on the server — check Home</div>';
  systemLine(s, 'The stream was lost, I can no longer follow this round. The run may ' +
    'have finished on the server; if it shows up on Home you can open it from there. ' +
    'You can write a new request.');
  drawStrip();
  refreshComposers(s);
}

function handleEvent(s, kind, event){
  const round = s.round;
  if (!round) return;
  const log = round.log;
  const {text, data} = event;

  // The group opens before the event itself: a step cannot be written without
  // knowing which heading it will fall under.
  if (GROUP_OF[kind]) getGroup(log, GROUP_OF[kind]);

  if (kind === 'gate.finding'){
    // A finding carried over from the previous version is not this round's
    // work: it is shown but does not count toward the repair count, and gets
    // its own row on the summary card.
    if (data && data.rule === 'inherited'){
      (round.inherited = round.inherited || []).push(text);
      writeStep(log, {mark:'·', text: esc(text), cls:'finding'});
      if (s === active) scrollToEnd(s);
      return;
    }
    round.findings.push(text);
    writeStep(log, {mark:'!', text: esc(text), cls:'finding'});
    return;
  }

  if (kind === 'skill.loaded'){
    // The agent runtime's own built-in skills are of no interest to the user.
    if ((text || '').includes('cloud-agent')) return;
    round.skills.push(text);
    writeStep(log, {mark:'⌄', text:'Loaded the design system: <b>' + esc(text) + '</b>',
                    path: (data && data.path) || ''});
  }
  else if (kind === 'skill.source'){
    writeStep(log, {mark:'⌄', text: esc(text),
                    cls: (data && (data.status || '').startsWith('could not')) ? 'error' : ''});
  }
  else if (kind === 'tool.call'){
    const raw = (data && data.tool) || text;
    const sentence = (data && data.narrative) || TOOLS[raw] || raw;
    if (!round.tools.includes(sentence)) round.tools.push(sentence);
    writeStep(log, {mark:'·', text: esc(sentence), path: (data && data.target) || '',
                    cls: (data && data.ok === false) ? 'error' : ''});
  }
  else if (kind === 'usage' && text === 'content_filter'){
    round.repeats++;
    writeStep(log, {mark:'·', text:'The provider filtered the response, trying for the ' +
                    ordinal(round.repeats + 1) + ' time.', cls:'error'});
  }
  else if (kind === 'file.write' && data && (data.images || data.references || data.documents)){
    // The round's inputs were put in the folder; the screen has not been
    // written yet. This line used to show up as "Wrote the screen to file".
    writeStep(log, {mark:'⌄', text: esc(text)});
  }
  else if (kind === 'file.write'){
    if (data && data.lines) round.lines = data.lines;
    writeStep(log, {mark:'✓', text:'Wrote the screen to file' +
                    (data && data.lines ? ' · <b>' + data.lines + '</b> lines' : ''),
                    path: (data && data.path) || ''});
  }
  else if (kind === 'gate.start'){
    writeStep(log, {mark:'◇', text:'Checking its own output: whether every component it used ' +
                    'exists in the design system, whether the rules hold.'});
  }
  else if (kind === 'gate.pass'){
    writeStep(log, {mark:'✓', text:'<b>Passed the check</b> — the screen conforms to the design system.',
                    cls:'passed'});
    log.current.root.classList.remove('dirty', 'flagged');
    log.current.root.classList.add('passed');
  }
  // The third gate. It comes after the static gate says clean; if it finds
  // something, the "passed" mark is taken back — the screen has not passed yet.
  else if (kind === 'judge.start'){
    const n = data ? (data.blocking || 0) + (data.report || 0) : 0;
    writeStep(log, {mark:'◇', text:'Asking a reviewer that did not write the screen about the design rules' +
                    (n ? ': <b>' + n + '</b> rules.' : '.')});
  }
  else if (kind === 'judge.done'){
    const found = Boolean(data && (data.findings || []).length);
    writeStep(log, {mark: found ? '◇' : '✓', text:'Rule check · ' + esc(text),
                    cls: found ? '' : 'passed'});
    if (found) log.current.root.classList.remove('passed');
  }
  else if (kind === 'repair.round'){
    round.repairs++;
    const n = (data && data.findings) || 0;
    writeStep(log, {mark:'↺', text:'Repair round ' + round.repairs + ': <b>' + n +
                    '</b> findings were given back to the agent.'});
  }
  else if (kind === 'run.error'){
    writeStep(log, {mark:'✕', text: esc(text), cls:'error', group:'error'});
  }
  else if (kind === 'run.done'){
    finishRound(s, event);
  }
  if (s === active) scrollToEnd(s);
}

// "2nd", "3rd", "4th"…
function ordinal(n){
  const v = n % 100;
  const suffix = (v >= 11 && v <= 13) ? 'th' : ({1:'st', 2:'nd', 3:'rd'}[n % 10] || 'th');
  return n + suffix;
}

async function finishRound(s, event){
  const round = s.round;
  if (!round) return;
  clearInterval(round.timer);
  if (s.es){ s.es.close(); s.es = null; }
  s.run = null;
  s.round = null;

  const o = (event.data && event.data.summary) || {};
  const duration = (o.duration_s != null ? o.duration_s : (Date.now() - round.t0) / 1000);
  finishGroup(round.log.current);
  round.log.current = null;
  round.log.secs.textContent = Number(duration).toFixed(1) + ' s';
  round.log.what.textContent = 'worked';
  round.log.root.classList.remove('running');
  round.duration = duration;

  // There is a single report file: every round overwrites it. To be able to
  // show the round's own sentence, we keep the previous one before this round
  // is opened.
  const previousNarrative = ((s.report && s.report.narrative) || '').trim();
  const produced = Boolean(event.data && event.data.screen);
  const slug = produced && event.data.screen
    ? String(event.data.screen).split(/[\\/]/).slice(-2, -1)[0] : s.slug;

  if (!produced){
    // A round that could not produce puts the screen back (the server
    // `restore`s it); the user should not look like they lost the screen they
    // were viewing just because they asked for a change. The agent's own
    // sentence is shown if there is one: "the screen could not be produced" is
    // a result, not a reason — and only the agent knows the reason ("what was
    // asked was already done", "that component is not in the contract").
    const reason = (event.data && event.data.agent_note || '').trim();
    const note = document.createElement('div');
    note.className = 'note dirty';
    note.textContent = (reason || 'The screen did not change in this round.') +
      (s.slug ? ' The previous version is still in place.' : ' ' + (event.text || ''));
    s.feed.append(note);
    drawStrip(); refreshComposers(s);
    if (!s.slug){ s.veil.innerHTML = '<div><b>The screen could not be produced</b>' +
      'Open the step log to see what stopped</div>'; }
    scrollToEnd(s);
    return;
  }

  // The first screen of a tab opened with "new screen in this folder" goes to
  // its folder. The screen's slug is not known until the first round ends,
  // which is why the move is here.
  if (!s.slug && s.folder && findFolder(s.folder)){
    const target = s.folder;
    s.folder = null;
    folderRequest(s, {action:'move', slug, folder: target});
  }

  await openScreen(s, slug, {keepChat:true});

  summaryCard(s, round, event, o, previousNarrative);

  addVersionCard(s, {version: s.version, title: shortName(round.prompt)});
  drawStrip();
  refreshComposers(s);
  scrollToEnd(s);
  loadScreens();
}

// ── the round's closing summary ───────────────────────────────
// The agent's own sentence comes from the report: the report is the summary
// the person who produced the screen wrote for someone who does not read code.
// Under it sit countable work items — "how many lines were written, what did
// the check say, how many components are off-contract" are answered on the
// card itself, without going to the Report tab.
function summaryCard(s, round, event, o, previousNarrative = ''){
  const r = (s.report && s.report.exists) ? s.report : null;
  const remaining = round.findings.length && !o.passed;
  // The same text a second time: the agent did not write what it changed in
  // this round, and the report is left over from the previous round. Showing
  // it as this round's sentence would make the product say the same thing every
  // round — which is what the user was seeing.
  const raw = ((r && r.narrative) || '').trim();
  const repeated = Boolean(raw) && raw === previousNarrative;
  const narrative = repeated ? '' : (raw || event.text || 'The screen was updated.');
  const counts = (r && r.counts) || {};
  const uncertain = (r && r.open_questions) || [];

  const rows = [];
  if (round.skills.length)
    rows.push({mark:'⌄', text:'Read <b>' + round.skills.length +
      '</b> sections of the design system · ' + esc(round.skills.join(', '))});
  if (round.lines)
    rows.push({mark:'✎', text:'Wrote the screen · <b>' + round.lines + '</b> lines'});
  if (o.passed)
    rows.push({mark:'✓', cls:'passed',
      text:'<b>Passed the check</b> — every component it used is in the design system.'});
  if (round.repairs)
    rows.push({mark:'↺', text:'The check found <b>' + round.findings.length +
      '</b> findings, fixed them in <b>' + round.repairs + '</b> rounds.'});
  if ((round.inherited || []).length)
    rows.push({mark:'·', cls:'finding', text:'<b>' +
      round.inherited.length + '</b> findings carried over from the previous version did not stop this round — ' +
      'ask for them to be fixed separately if you want.'});
  if (counts.total)
    rows.push({mark:'◇', cls: counts.outside ? 'finding' : '',
      text:'<b>' + (counts.contract || 0) + '</b> from the design system · <b>' +
        (counts.scaffold || 0) + '</b> MUI scaffolding' +
        (counts.outside ? ' · <span class="dirty"><b>' + counts.outside +
          '</b> off-contract</span>' : '')});
  if (uncertain.length)
    rows.push({mark:'!', cls:'finding', text:'The agent reported <b>' + uncertain.length +
      '</b> uncertainties — <span class="dirty">they are in the ' +
      'Report tab.</span>'});
  if (remaining)
    rows.push({mark:'!', cls:'finding',
      text:'<span class="dirty">Findings that could not be fixed remain</span> — ' +
        'they are in the Report tab.'});
  rows.push({mark:'·', text:'Took <b>' + Number(round.duration || 0).toFixed(1) +
    ' s</b>' + (o.tool_calls ? ' · ' + o.tool_calls + ' tool calls' : '')});

  const el = document.createElement('div');
  el.className = 'summary-card' + (remaining ? ' dirty' : '');
  el.innerHTML =
    '<div class="ok-head"><span class="mark">' + (remaining ? '!' : '✓') + '</span>' +
      (remaining ? 'Done — there are findings to look at' : 'Ready') + '</div>' +
    (narrative ? '<div class="narrative">' + esc(narrative) + '</div>'
               : '<div class="narrative muted">The agent did not write what it changed in this round; ' +
                 'the items below are the round\'s own log.</div>') +
    '<h4>What was done</h4><ul>' + rows.map(x =>
      '<li' + (x.cls ? ' class="' + x.cls + '"' : '') + '>' +
      '<span class="mark">' + esc(x.mark) + '</span><span>' + x.text + '</span></li>')
      .join('') + '</ul>';
  s.feed.append(el);
  return el;
}

function stop(s){
  if (!s.run) return;
  fetch('/cancel?id=' + encodeURIComponent(s.run), {method:'POST',
    headers:{'Content-Type':'application/json'}}).catch(() => {});
}

// ── version cards ─────────────────────────────────────────────
// Going back to a version is not done by deleting the old version but by
// bringing a copy of it to the front — so undoing is itself undoable. The
// strip keeps growing.
function addVersionCard(s, {version, title}){
  const el = document.createElement('div');
  el.className = 'version-card';
  el.dataset.version = version;
  el.innerHTML = `
    <div class="vc-body">
      <div class="vc-name">${esc(title || 'Screen updated')}</div>
      <div class="vc-sub">Version ${version}</div>
    </div>
    <button type="button" class="vc-menu" title="Actions for this version">
      <svg viewBox="0 0 16 16" width="14" height="14" fill="currentColor">
        <circle cx="3.6" cy="8" r="1.1"/><circle cx="8" cy="8" r="1.1"/>
        <circle cx="12.4" cy="8" r="1.1"/></svg>
    </button>`;
  el.addEventListener('click', e => {
    if (e.target.closest('.vc-menu')){
      versionMenu(s, version, $(el, '.vc-menu'));
      return;
    }
    showVersion(s, version);
  });
  s.feed.append(el);
  markVersionCards(s);
  return el;
}

function markVersionCards(s){
  const open = s.openVersion || s.version;
  const hidden = s.hiddenVersions || [];
  s.feed.classList.toggle('show-hidden', Boolean(s.showHidden));
  $$(s.feed, '.version-card').forEach(k => {
    const n = Number(k.dataset.version);
    k.classList.toggle('open', n === open);
    k.classList.toggle('hidden', hidden.includes(n));
    $(k, '.vc-sub').textContent = 'Version ' + n + (hidden.includes(n) ? ' · hidden' : '');
  });
}

function versionMenu(s, version, anchor){
  const k = openLayer(anchor, 'right');
  const isLatest = version === s.version;
  const isHidden = (s.hiddenVersions || []).includes(version);
  k.innerHTML =
    `<div class="title">Version ${version}${isLatest ? ' · latest' : ''}</div>` +
    '<button class="item" data-act="show">Preview this version</button>' +
    (isLatest ? '' : '<button class="item" data-act="revert">Go back to this version</button>') +
    // The current version cannot be hidden: asking for a change overwrites it.
    (isLatest ? '' : isHidden
      ? '<button class="item" data-act="restore">Bring it back</button>'
      : '<button class="item" data-act="hide">Hide this version</button>') +
    '<div class="sep"></div>' +
    '<button class="item" data-act="download">Download code</button>';
  k.addEventListener('click', async e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    closeLayer();
    if (b.dataset.act === 'show') showVersion(s, version);
    if (b.dataset.act === 'download')  location.href = '/download?slug=' + encodeURIComponent(s.slug);
    if (b.dataset.act === 'revert')    await revertTo(s, version);
    if (b.dataset.act === 'hide')      await hideVersion(s, version, true);
    if (b.dataset.act === 'restore')   await hideVersion(s, version, false);
  });
}

// Hiding is not deleting: the folder stays on disk, the numbers do not shift,
// and it can be brought back from the "Versions" list. The request bubble in
// the chat stays in place — what was asked in that version is part of history.
async function hideVersion(s, n, hidden){
  try{
    const r = await fetch('/hide', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({slug: s.slug, version: n, hidden})});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || 'could not be done');
    s.hiddenVersions = d.hidden || [];
    // If the version being previewed was hidden, the preview goes back to the
    // latest; looking at a hidden version without knowing where you are was
    // confusing.
    if (hidden && s.openVersion === n) showVersion(s, s.version);
    markVersionCards(s);
    systemLine(s, hidden
      ? 'Version ' + n + ' was hidden. You can bring it back from the Versions list at the top right.'
      : 'Version ' + n + ' was brought back.');
  }catch(err){
    systemLine(s, (hidden ? 'Could not hide: ' : 'Could not bring it back: ') + (err.message || err));
  }
}

// An old version is view-only: the report and the download always look at the
// latest, because asking for a change overwrites the latest too. If they were
// mixed up, the user looking at v1 would not notice they are editing v3 —
// that is why the card warns by saying "old version".
function showVersion(s, n){
  if (!s.slug) return;
  const path = n === s.version ? '' : 'v' + n + '/';
  s.openVersion = n;
  s.veil.hidden = true;
  s.wrap.hidden = false;
  s.frame.src = '/preview/' + encodeURIComponent(s.slug) + '/' + path + 'index.html?t=' + Date.now();
  applyDevice(s);
  markVersionCards(s);
  if (s === active) refreshBar();
  selectView(s, 'preview');
}

async function revertTo(s, n){
  systemLine(s, 'Going back to version v' + n + '…');
  try{
    const r = await fetch('/revert', {method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({slug: s.slug, version: n})});
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || 'could not go back');
    await openScreen(s, s.slug, {keepChat:true});
    systemLine(s, 'v' + n + ' was brought back — the new version is v' + d.version + '. ' +
                    'This revert can be undone too.');
    addVersionCard(s, {version: d.version, title: 'Went back to version v' + n});
    scrollToEnd(s);
  }catch(err){
    systemLine(s, 'Could not go back: ' + (err.message || err));
  }
}

function versionList(anchor){
  const s = active;
  if (!s || !s.slug) return;
  const k = openLayer(anchor);
  const hidden = s.hiddenVersions || [];
  const all = [...(s.versions || []), s.version].filter((v, i, a) => v && a.indexOf(v) === i)
    .filter(n => s.showHidden || !hidden.includes(n));
  k.innerHTML = '<div class="title">Versions</div>' + all.slice().reverse().map(n =>
    `<button class="item ${n === (s.openVersion || s.version) ? 'selected' : ''}" data-n="${n}">
      Version ${n}<span class="right">${n === s.version ? 'latest' : hidden.includes(n) ? 'hidden' : ''}</span></button>`).join('') +
    (hidden.length
      ? '<div class="sep"></div><button class="item" data-act="hidden">' +
        (s.showHidden ? 'Hide the hidden ones' : 'Show hidden (' + hidden.length + ')') +
        '</button>'
      : '');
  k.addEventListener('click', e => {
    if (e.target.closest('[data-act="hidden"]')){
      closeLayer();
      s.showHidden = !s.showHidden;
      markVersionCards(s);
      return;
    }
    const b = e.target.closest('[data-n]');
    if (!b) return;
    closeLayer();
    showVersion(s, Number(b.dataset.n));
  });
}
versionBtn.addEventListener('click', e => versionList(e.currentTarget));

// ── opening a screen ──────────────────────────────────────────
// Opening from the gallery and the end of a live run use the same path: in
// both, the job is "bring the screen on disk, its versions, its report and its
// conversation".
async function openScreen(s, slug, {keepChat = false} = {}){
  s.slug = slug;
  s.codeSlug = null;
  s.landing.hidden = true;
  s.work.hidden = false;

  let d = {};
  try{
    d = await (await fetch('/screen?slug=' + encodeURIComponent(slug))).json();
  }catch(e){ /* the screen is there, its record could not be read */ }

  s.version        = d.version || 1;
  s.versions       = d.versions || [];
  s.hiddenVersions = d.hidden || [];
  s.openVersion    = s.version;
  s.report         = d.report || null;
  s.name           = d.title ? shortName(d.title) : slug;

  if (!keepChat){
    s.feed.innerHTML = '';
    // Opening a screen also means opening what was asked of it: the answer to
    // "what was this screen told" lives nowhere else, and it is the first thing
    // the person about to ask for a change needs.
    (d.turns || []).forEach((t, i) => {
      myBubble(s, t);
      addVersionCard(s, {version: i + 1, title: shortName(t)});
    });
    if (!(d.turns || []).length && d.title) myBubble(s, d.title);
  }

  showVersion(s, s.version);
  drawReport(s);
  if (s.inspectorOpen) setInspector(s, true);
  drawStrip();
  if (s === active){
    refreshBar();
    history.replaceState(null, '', '#screen/' + encodeURIComponent(slug));
    scrollToEnd(s);
  }
  saveTabs();
  return d;
}

// ── inspector: selecting components in the preview ────────────
// The preview is in an isolated frame (sandbox, opaque origin): the studio
// cannot reach its document. Component names, markers, selection, tree and
// measures are in the bridge that runs inside the screen (`preview-bridge.js`,
// which the server embeds into every screen); here there are only messages.
// The bridge's messages can be faked by the screen's own code too: every field
// is trimmed by type and length, written only through `esc()`, and a message's
// only side effect is a `/text` request.
function sendToPreview(s, type, data){
  // Target '*': the frame's origin is "null". Nothing sent is secret.
  try{ s.frame.contentWindow.postMessage({channel:'figsmith', type, ...(data || {})}, '*'); }
  catch(e){ /* the frame is not there yet */ }
}

const clip = (x, n) => typeof x === 'string' ? x.slice(0, n) : '';

function sanitizeSelection(m){
  const name = clip(m.name, 60);
  if (!name) return null;
  const k = m.shell && typeof m.shell === 'object' ? m.shell : null;
  return {
    name, text: clip(m.text, 120), inside: clip(m.inside, 60) || undefined,
    shell: k ? {name: clip(k.name, 40) || 'shell', where: clip(k.where, 40) || 'in the shell'} : null,
    icon: clip(m.icon, 60) || null,
    label: clip(m.label, 120),
    children: Array.isArray(m.children) ? m.children.slice(0, 80).map(x => clip(x, 60)).filter(Boolean) : [],
    measures: Array.isArray(m.measures)
      ? m.measures.slice(0, 12).filter(Array.isArray).map(([k, v]) => [clip(k, 20), clip(v, 80)])
      : [],
  };
}

function setupInspector(s){
  $(s.root, '.inspector .search').addEventListener('input', e => drawTree(s, e.target.value));
  s.treeEl.addEventListener('click', e => {
    const branch = e.target.closest('.branch');
    if (!branch) return;
    const n = (s.treeEl._list || [])[Number(branch.dataset.i)];
    if (!n) return;
    sendToPreview(s, 'treeSelect', {i: n.i});
    $$(s.treeEl, '.branch').forEach(x => x.classList.toggle('selected', x === branch));
  });
  s.frame.addEventListener('load', () => {
    s.inspectorSelected = null;
    // On every load, the state goes to the bridge: fixing text by double-click
    // does not depend on the panel being open, but the bridge stays silent
    // until the studio talks to it.
    sendToPreview(s, 'inspector', {open: s.inspectorOpen});
    if (s.inspectorOpen) sendToPreview(s, 'tree');
  });
}

window.addEventListener('message', e => {
  // A message belongs to a tab only if it comes from that tab's own preview.
  const s = TABS.find(t => t.frame && t.frame.contentWindow === e.source);
  if (!s) return;
  const m = e.data;
  if (!m || typeof m !== 'object' || m.channel !== 'figsmith') return;
  if (m.type === 'selection'){
    const b = sanitizeSelection(m);
    if (b) selectInInspector(s, b);
  } else if (m.type === 'tree'){
    s.tree = (Array.isArray(m.nodes) ? m.nodes.slice(0, 3000) : [])
      .filter(n => n && typeof n === 'object' && clip(n.name, 60))
      .map(n => ({i: Number.isInteger(n.i) ? n.i : -1, name: clip(n.name, 60),
                  depth: Math.max(0, Math.min(40, Number.isInteger(n.depth) ? n.depth : 0)),
                  text: clip(n.text, 40)}));
    drawTree(s, $(s.root, '.inspector .search').value || '');
  } else if (m.type === 'text'){
    const old = clip(m.old, 2000), next = clip(m.new, 2000);
    if (old && old !== next) saveText(s, old, next, clip(m.label, 60));
    else sendToPreview(s, 'textResult', {ok: false});
  }
});

// Fix by double-click: the bridge makes the text editable inside the frame,
// writing to disk is here. Starting a thirty-second run to turn "Filter" into
// "Search" would burn a lot of tokens and put the rest of the screen at risk;
// the text sits as-is in `screen.jsx`, and the server changes it without
// calling the model.
async function saveText(s, old, next, label){
  if (!s.slug){ sendToPreview(s, 'textResult', {ok: false}); return; }
  const change = '“' + old + '” → “' + next + '”';
  try{
    const r = await fetch('/text', {method:'POST',
      headers:{'Content-Type':'application/json'},
      // The component name goes too: when the same word appears both in a table
      // header and in a label, it is the server's only way to tell which is which.
      body: JSON.stringify({slug:s.slug, old, new: next, label})});
    const answer = await r.json();
    if (!r.ok) throw new Error(answer.error || 'could not be changed');
    sendToPreview(s, 'textResult', {ok: true});
    myBubble(s, change);
    systemLine(s, 'The text was fixed in place — the model was not called. ' +
                    'It is a new version; you can go back to the previous one.');
    // Take the page again from the server: what we see on screen should be the
    // file on disk, not a copy we edited by hand in the browser. Since the fix
    // opens a version, a card is added to the strip too.
    openScreen(s, s.slug, {keepChat:true})
      .then(() => addVersionCard(s, {version: s.version, title: change}));
  }catch(err){
    sendToPreview(s, 'textResult', {ok: false});
    // Reverting silently would make the user lose the change without telling
    // them it was lost.
    myBubble(s, change);
    systemLine(s, 'The text could not be fixed in place: ' + (err.message || err));
  }
}

function selectInInspector(s, b){
  s.inspectorSelected = {name: b.name};

  // A selection does not only fill the right panel; it becomes the next
  // request's target. When a node that belongs to the shell is selected, that
  // information travels with the selection: the top bar, menu and bottom
  // navigation are not in `screen.jsx`, they live in the shell, and the agent
  // never sees them.
  const isIcon = b.name === 'Icon';
  setSelection(s, {name:b.name, text:b.text.slice(0, 60),
                   inside:b.inside,
                   shell: b.shell,
                   icon: isIcon ? (b.icon || '').trim() : null,
                   label: isIcon ? b.label : ''});

  // Components inside it: seeing what a card is built from is faster than
  // clicking them one by one.
  const children = [...new Set(b.children)].sort();
  s.countEl.textContent = children.length ? children.length + ' inner components' : '';
  s.ibody.innerHTML =
    '<div class="name">&lt;' + esc(b.name) + '&gt;</div>' +
    '<div class="role">Measured</div>' +
    b.measures.map(([k, v]) =>
      '<div class="row"><span>' + esc(k) + '</span><span>' + esc(v) + '</span></div>').join('') +
    (b.text ? '<div class="role">Text</div><div class="row"><span></span><span>' +
      esc(b.text) + '</span></div>' : '') +
    (children.length ? '<div class="role">Used inside</div><div class="chips">' +
      children.map(x => '<b>' + esc(x) + '</b>').join('') + '</div>' : '') +
    (isIcon ? '<div class="role">Change the icon</div>' +
      '<div class="icon-picker"></div>' : '');

  if (isIcon) drawIconPicker(s, $(s.ibody, '.icon-picker'), b);
}

// Changing an icon is not a run job: the name is a plain string both in the
// screen's source and in the shell data. The name clicked in the picker goes to
// the server, the server swaps the string and rebuilds the page — the model
// does not run, it takes seconds. `b` is the bridge's selection message: the
// current name, the shell area and the row label are in it.
async function drawIconPicker(s, holder, b){
  if (!holder) return;
  if (!SHARED.icons){
    try{
      SHARED.icons = (await (await fetch('/icons')).json()).icons || [];
    }catch(e){ SHARED.icons = []; }
  }
  const current = (b.icon || '').trim();
  const shell = b.shell;
  const label = b.label || '';
  holder.innerHTML =
    (shell && !label
      ? '<div class="warn">This icon is in the shell but which row it belongs to ' +
        'could not be read — you may need to refresh the page.</div>'
      : shell
        ? '<div class="warn">Shell icon: the change applies to <b>every screen</b>.</div>'
        : '') +
    SHARED.icons.map(g =>
      '<div class="group">' + esc(g.group) + '</div><div class="grid">' +
      g.names.map(name =>
        '<button type="button" class="icon-tile' + (name === current ? ' selected' : '') +
        '" data-name="' + esc(name) + '" title="' + esc(name) + '">' +
        '<span class="material-symbols-rounded">' + esc(name) + '</span></button>').join('') +
      '</div>').join('');

  holder.onclick = async e => {
    const d = e.target.closest('[data-name]');
    if (!d || (shell && !label)) return;
    const next = d.dataset.name;
    if (next === current) return;
    d.classList.add('pending');
    const body = {new: next, old: current, slug: s.slug, label};
    let c = {};
    try{
      const r = await fetch('/icon', {method:'POST',
        headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
      c = await r.json();
    }catch(err){ c = {error: String(err)}; }
    d.classList.remove('pending');
    if (c.error){ systemLine(s, 'The icon did not change: ' + c.error); return; }
    systemLine(s, c.shell
      ? 'Shell icon changed: ' + current + ' → ' + next +
        ' · ' + c.screens_rebuilt + ' screens were rebuilt.'
      : 'Icon changed: ' + current + ' → ' + next + '.');
    clearSelection(s);
    // The screen's own icon is a new version: the current number changed, add a card to the strip.
    if (!c.shell && c.version){
      await openScreen(s, s.slug, {keepChat:true});
      addVersionCard(s, {version: s.version, title: 'Icon: ' + current + ' → ' + next});
      return;
    }
    showVersion(s, s.openVersion || s.version);
  };
}

// The component tree on screen comes from the bridge (the `tree` message). A
// node's `i` is its order in the bridge; selection from the tree is asked with it.
function drawTree(s, filter){
  const f = (filter || '').trim().toLowerCase();
  const list = s.tree.filter(n =>
    !f || n.name.toLowerCase().includes(f) || n.text.toLowerCase().includes(f));
  s.treeEl.innerHTML = list.length
    ? list.map((n, i) =>
        '<button type="button" class="branch" data-i="' + i + '" ' +
        'style="padding-left:' + (6 + (f ? 0 : n.depth * 11)) + 'px">' +
        '<span>' + esc(n.name) + '</span>' +
        (n.text ? '<span class="mt">' + esc(n.text) + '</span>' : '') + '</button>').join('')
    : '<div class="empty-state">No matching component</div>';
  s.treeEl._list = list;
}

function setInspector(s, open){
  s.inspectorOpen = open;
  s.inspector.hidden = !open;
  sendToPreview(s, 'inspector', {open});
  if (open) sendToPreview(s, 'tree');
  else s.inspectorSelected = null;
  if (s === active) refreshBar();
}

// ── settings and "more" menus ─────────────────────────────────
document.getElementById('settingsBtn').addEventListener('click', e => {
  const k = openLayer(e.currentTarget, 'right');
  const sk = SHARED.skill;
  k.innerHTML =
    '<div class="title">Design system</div>' +
    `<div class="skill-note ${sk && (sk.status || '').startsWith('could not') ? 'stale' : ''}">` +
      (sk ? esc((sk.version ? sk.version + ' · ' + (sk.date || '') : 'local') +
                (sk.status ? '\n' + sk.status : '')) : 'could not be read') + '</div>' +
    '';
});

moreBtn.addEventListener('click', e => {
  const s = active;
  const k = openLayer(e.currentTarget, 'right');
  k.innerHTML =
    '<button class="item" data-act="copy">New tab with the same request</button>' +
    (s && s.slug ? '<button class="item" data-act="reference">New screen using this screen as a reference</button>' : '');
  k.addEventListener('click', ev => {
    const b = ev.target.closest('[data-act]');
    if (!b || !s) return;
    closeLayer();
    if (b.dataset.act === 'copy'){
      const fresh = createTab({kind:'project'});
      switchTab(fresh);
      const input = $(fresh.cLarge, 'textarea');
      input.value = s.name || '';
      input.dispatchEvent(new Event('input'));
      input.focus();
    }
    if (b.dataset.act === 'reference') newScreenWithReference(s.slug);
  });
});

// ── keyboard ──────────────────────────────────────────────────
addEventListener('keydown', e => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target.tagName || ''));
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 't'){
    e.preventDefault(); switchTab(createTab()); saveTabs(); return;
  }
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'w' && active){
    e.preventDefault(); closeTab(active); return;
  }
  if (!typing && active && active.kind === 'project' && active.slug){
    if (e.key === '1') selectView(active, 'preview');
    if (e.key === '2') selectView(active, 'code');
    if (e.key === '3') selectView(active, 'report');
  }
});

// ── startup ───────────────────────────────────────────────────
(async function boot(){
  // The skill version comes from the same endpoint as the engine list; the
  // settings menu shows it.
  try{
    const d = await (await fetch('/engines')).json();
    SHARED.skill = d.skill || null;
    ENGINE = d.default || null;
  }catch(e){ /* no server: the settings menu says "could not be read" */ }

  await loadFolders();
  await loadScreens();

  // If the address points to a screen, open it: a shared link should not be cut
  // off from the report, the versions, and the ability to ask for changes.
  const hash = decodeURIComponent((location.hash || '').slice(1));
  let saved = [];
  try{ saved = JSON.parse(localStorage.getItem(STORE_KEY) || '[]'); }catch(e){ /* none */ }

  if (hash.startsWith('screen/')){
    const slug = hash.slice(7);
    const s = createTab({kind:'project'});
    switchTab(s);
    await openScreen(s, slug);
  }else if (saved.length){
    for (const t of saved){
      const s = createTab(t);
      if (t.kind === 'project' && t.slug) openScreen(s, t.slug);
    }
    switchTab(TABS[0]);
  }else{
    switchTab(createTab());
  }

  for (const s of TABS) loadModels(s);
  refreshBar();
})();
// ── tooltip: our own bubble instead of title ──────────────────
// A single node, hung on the body. We strip the title from the element so the
// browser's bubble does not appear too; we leave aria-label for accessibility.
const TIP_DELAY = 260;   // ms — so that the bubble does not open on accidental passes
const tipEl = document.createElement('div');
tipEl.className = 'tip';
document.body.append(tipEl);
let tipTimer = 0, tipTarget = null;

function closeTip(){
  clearTimeout(tipTimer);
  tipTarget = null;
  tipEl.classList.remove('show');
}

function openTip(item, text){
  tipEl.textContent = text;
  tipEl.classList.add('show');
  const k = item.getBoundingClientRect();
  const b = tipEl.getBoundingClientRect();
  let top = k.bottom + 6;
  if (top + b.height > innerHeight - 6) top = k.top - b.height - 6;
  let left = k.left + k.width / 2 - b.width / 2;
  left = Math.max(6, Math.min(left, innerWidth - b.width - 6));
  tipEl.style.top  = Math.max(6, top) + 'px';
  tipEl.style.left = left + 'px';
}

document.addEventListener('mouseover', e => {
  const item = e.target.closest && e.target.closest('[title], [data-tip]');
  if (item === tipTarget) return;
  closeTip();
  if (!item) return;
  // We take over the title once; if JS assigns it again later (as happens when
  // the bar is refreshed), it is taken over again here.
  if (item.title){
    item.dataset.tip = item.title;
    if (!item.getAttribute('aria-label')) item.setAttribute('aria-label', item.title);
    item.removeAttribute('title');
  }
  const text = item.dataset.tip;
  if (!text) return;
  tipTarget = item;
  tipTimer = setTimeout(() => { if (tipTarget === item) openTip(item, text); }, TIP_DELAY);
});

document.addEventListener('mouseout', e => {
  if (tipTarget && !tipTarget.contains(e.relatedTarget)) closeTip();
});
document.addEventListener('mousedown', closeTip);
document.addEventListener('keydown', closeTip);
addEventListener('scroll', closeTip, true);
addEventListener('blur', closeTip);
