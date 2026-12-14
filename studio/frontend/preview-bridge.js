// Preview bridge: the only way the studio talks to the generated screen.
//
// The screen opens in an isolated iframe (sandbox, opaque origin): the studio
// cannot reach its document, and the screen's code cannot reach the studio's
// API. Everything the inspector used to do through `contentDocument` runs in
// this script, inside the screen, and talks to the studio only through
// `postMessage`.
//
// The server embeds this script into the HTML response at serve time; the
// screen on disk stays bridge-free. That way old screens get the bridge
// without being regenerated, and the render gate sees the screen as it is.
//
// Every message is `{channel: 'figsmith', type: '<type>', ...}`. The bridge
// only listens to messages from `window.parent`; but the screen's own code
// runs in the same window, so it can fake what the bridge sends to the studio.
// That is why nothing sent here is secret, and the studio trims and escapes
// every field before rendering it.
(function () {
  'use strict';

  // In an opaque origin, touching `localStorage`/`sessionStorage` throws
  // `SecurityError`, and a screen using them crashed on its first line. An
  // in-memory fallback: forgotten on reload, but the screen works. A screen
  // opened in a new tab is isolated too (the title comes from there as well),
  // so this part is needed outside the frame as well.
  function memoryStore() {
    const m = new Map();
    return {
      getItem: k => (m.has(String(k)) ? m.get(String(k)) : null),
      setItem: (k, v) => { m.set(String(k), String(v)); },
      removeItem: k => { m.delete(String(k)); },
      clear: () => { m.clear(); },
      key: i => [...m.keys()][i] ?? null,
      get length() { return m.size; },
    };
  }
  for (const name of ['localStorage', 'sessionStorage']) {
    try {
      void window[name];
    } catch (e) {
      try {
        Object.defineProperty(window, name, {value: memoryStore(), configurable: true});
      } catch (_) { /* could not be defined: the screen behaves as before */ }
    }
  }

  // A screen opened in a new tab has no inspector: there is no studio to talk to.
  if (window.parent === window) return;

  const CHANNEL = 'figsmith';
  function send(type, data) {
    try { window.parent.postMessage(Object.assign({channel: CHANNEL, type}, data || {}), '*'); }
    catch (e) { /* the frame may have been removed */ }
  }

  // ── component names ─────────────────────────────────────────────
  // The name comes from the render, not from generation: `<Card>` in the
  // screen's source is not enough; if nothing in the DOM matches it, there is
  // no component.
  const MUI_CLASS = /Mui([A-Za-z0-9]+)-root(?=\s|$)/g;
  // MUI base classes sit next to the derived component's class: TextField
  // comes out as `MuiFormControl-root MuiTextField-root`, and a selection that
  // looks from the start calls it "FormControl", which is not the design
  // system's name for it.
  const MUI_BASE = new Set(['Paper', 'ButtonBase', 'InputBase', 'TouchRipple', 'SvgIcon',
    // Input bodies are bases too: someone clicking a text field wants to pick
    // "TextField", not "OutlinedInput".
    'OutlinedInput', 'FilledInput', 'Input']);

  function classText(n) {
    const c = n.className;
    return typeof c === 'string' ? c : (c && c.baseVal) || '';
  }

  function componentName(n) {
    // An icon is not a MUI component but a `<span>` drawn with the Material
    // Symbols font; it is a component in the design system (`icons.md`), and
    // here too.
    if (n.classList && n.classList.contains('material-symbols-rounded')) return 'Icon';
    const names = [...classText(n).matchAll(MUI_CLASS)].map(m => m[1]);
    if (!names.length) return null;
    for (let i = names.length - 1; i >= 0; i--)
      if (!MUI_BASE.has(names[i])) return names[i];
    return names[names.length - 1];
  }

  // Shell areas are marked with `data-shell` in the template. Name and
  // location are kept separate so the studio can build its own sentences.
  const SHELL_NAMES = {
    'top-bar':     {name: 'top bar',           where: 'in the top bar'},
    'menu':        {name: 'side menu',         where: 'in the side menu'},
    'bottom-nav':  {name: 'bottom navigation', where: 'in the bottom navigation'},
    'menu-screen': {name: 'menu screen',       where: 'in the menu screen'},
  };

  function shellArea(el) {
    const k = el.closest && el.closest('[data-shell]');
    if (!k) return null;
    return SHELL_NAMES[k.dataset.shell] || {name: 'shell', where: 'in the shell'};
  }

  function findComponent(el) {
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const name = componentName(n);
      if (name) return {name, el: n};
    }
    return null;
  }

  // ── markers ─────────────────────────────────────────────────────
  // The boxes are placed *inside* the screen: a box drawn from outside slid
  // when the page scrolled. Created on first need; while the script runs in
  // `<head>`, `body` does not exist yet.
  function marker(id) {
    let n = document.getElementById(id);
    if (n) return n;
    if (!document.getElementById('__pistyle')) {
      const style = document.createElement('style');
      style.id = '__pistyle';
      style.textContent =
        '#__pihk,#__pisk{position:fixed;pointer-events:none;z-index:2147483646;' +
        'border:1.5px solid #0098d8;background:#0098d812;border-radius:3px;display:none}' +
        '#__pihe,#__pise{position:fixed;pointer-events:none;z-index:2147483647;' +
        'background:#0098d8;color:#fff;border-radius:3px;padding:1px 6px;display:none;' +
        'font:500 11px/1.55 ui-sans-serif,system-ui,sans-serif;white-space:nowrap}' +
        '#__pisk{border-color:#00a6aa;background:#00a6aa12}' +
        '#__pise{background:#00a6aa}';
      (document.head || document.documentElement).appendChild(style);
    }
    n = document.createElement('div');
    n.id = id;
    (document.body || document.documentElement).appendChild(n);
    return n;
  }

  function placeBox(prefix, el, name) {
    const box = marker(prefix + 'k'), label = marker(prefix + 'e');
    const r = el.getBoundingClientRect();
    box.style.display = 'block';
    box.style.left = r.left + 'px'; box.style.top = r.top + 'px';
    box.style.width = r.width + 'px'; box.style.height = r.height + 'px';
    label.textContent = name;
    label.style.display = 'block';
    label.style.left = r.left + 'px';
    label.style.top = (r.top > 20 ? r.top - 19 : r.bottom + 3) + 'px';
  }

  function hideMarker(prefix) {
    for (const id of [prefix + 'k', prefix + 'e']) {
      const n = document.getElementById(id);
      if (n) n.style.display = 'none';
    }
  }

  // ── state ───────────────────────────────────────────────────────
  // `connected`: whether the studio has talked to this frame. The live
  // artboard on the canvas carries the bridge too but the studio does not talk
  // to it; there, a double-click must not make text editable and then never
  // revert it.
  let connected = false, open = false, selected = null, nodes = [], pending = null;

  function select(b) {
    selected = b;
    placeBox('__pis', b.el, b.name);
    const st = getComputedStyle(b.el);
    const r = b.el.getBoundingClientRect();
    // Components inside it: seeing what a card is built from is faster than
    // clicking them one by one.
    const children = new Set();
    b.el.querySelectorAll('[class*="Mui"],.material-symbols-rounded').forEach(n => {
      const name = componentName(n);
      if (name && name !== b.name) children.add(name);
    });
    const text = (b.el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 120);
    const isIcon = b.name === 'Icon';
    send('selection', {
      name: b.name,
      text,
      inside: (findComponent(b.el.parentElement) || {}).name || null,
      // A node that belongs to the shell: the top bar, menu and bottom
      // navigation are not in `screen.jsx`, they live in the shell, and the
      // agent never sees them.
      shell: shellArea(b.el),
      icon: isIcon ? text.trim() : null,
      label: isIcon ? (b.el.dataset.label || '') : '',
      children: [...children].sort(),
      measures: [
        ['size', Math.round(r.width) + ' × ' + Math.round(r.height)],
        ['font', st.fontSize + ' / ' + st.fontWeight],
        ['color', st.color],
        ['background', st.backgroundColor === 'rgba(0, 0, 0, 0)' ? '—' : st.backgroundColor],
        ['padding', st.padding],
        ['radius', st.borderRadius],
      ],
    });
  }

  // The component tree on screen. From the DOM, not the source: what the
  // source says and what is on screen are not the same thing, and the
  // inspector's job is to show what is on screen.
  function buildTree() {
    nodes = [];
    if (!document.body) return [];
    const depths = new Map();
    for (const el of document.body.querySelectorAll('[class*="Mui"],.material-symbols-rounded')) {
      const name = componentName(el);
      // TouchRipple is MUI's click ripple; it has no counterpart in the design system.
      if (!name || name === 'TouchRipple') continue;
      let parent = el.parentElement, depth = 0;
      while (parent) {
        if (depths.has(parent)) { depth = depths.get(parent) + 1; break; }
        parent = parent.parentElement;
      }
      depths.set(el, depth);
      nodes.push({name, el, depth,
        text: (el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 40)});
    }
    return nodes.map((n, i) => ({i, name: n.name, depth: n.depth, text: n.text}));
  }

  // ── double-click text editing ───────────────────────────────────
  // Editable leaf: a node with no child elements that carries a single piece
  // of text. Making a box that contains components editable would let the user
  // delete a whole subtree.
  function textLeaf(target) {
    for (let n = target; n && n.nodeType === 1; n = n.parentElement) {
      if (n.children.length === 0 && (n.textContent || '').trim()) return n;
      if (n.tagName === 'BODY') break;
    }
    return null;
  }

  function editText(el) {
    const old = el.textContent || '';
    el.contentEditable = 'true';
    el.style.outline = '2px solid #0098d8';
    el.style.borderRadius = '3px';
    el.focus();
    document.getSelection().selectAllChildren(el);

    const finish = save => {
      el.removeEventListener('blur', onBlur);
      el.removeEventListener('keydown', onKey);
      el.contentEditable = 'false';
      el.style.outline = ''; el.style.borderRadius = '';
      const next = el.textContent || '';
      if (!save || next === old) { el.textContent = old; return; }
      // Writing to disk is the studio's job; the result comes back as
      // `textResult`. On success the studio reloads the screen from the
      // server, on failure the old text returns.
      pending = {el, old};
      send('text', {old: old.trim(), new: next.trim(),
                    label: (findComponent(el) || {}).name || ''});
    };
    const onBlur = () => finish(true);
    const onKey = ev => {
      if (ev.key === 'Enter' && !ev.shiftKey) { ev.preventDefault(); finish(true); }
      if (ev.key === 'Escape') { ev.preventDefault(); finish(false); }
    };
    el.addEventListener('blur', onBlur);
    el.addEventListener('keydown', onKey);
  }

  // ── events ──────────────────────────────────────────────────────
  document.addEventListener('mousemove', e => {
    if (!open) return;
    const b = findComponent(e.target);
    if (!b) { hideMarker('__pih'); return; }
    placeBox('__pih', b.el, b.name);
  }, true);
  document.addEventListener('mouseleave', () => hideMarker('__pih'), true);

  // A selection click must not run the screen's own behaviour: while the
  // inspector is open, the preview is an object under inspection, not an app
  // being clicked. The block is on `mousedown` too, because MUI's dropdown
  // components open the menu on `onMouseDown`; and on `pointerdown`, because
  // touch and pen events never fire `mousedown`.
  const swallow = e => {
    if (!open) return;
    const b = findComponent(e.target);
    if (!b) return;
    e.preventDefault(); e.stopPropagation();
    if (e.type !== 'click') select(b);
  };
  document.addEventListener('pointerdown', swallow, true);
  document.addEventListener('mousedown', swallow, true);
  document.addEventListener('click', swallow, true);

  document.addEventListener('scroll', () => {
    if (selected && selected.el.isConnected) placeBox('__pis', selected.el, selected.name);
  }, true);

  // Double-click to fix: changing "Filter" to "Search" by starting a run would
  // burn tokens and put the rest of the screen at risk. Works while the
  // inspector is closed too; only if the studio has talked to this frame.
  document.addEventListener('dblclick', e => {
    if (!connected) return;
    const el = textLeaf(e.target);
    if (!el) return;
    e.preventDefault(); e.stopPropagation();
    editText(el);
  }, true);

  window.addEventListener('message', e => {
    if (e.source !== window.parent) return;
    const m = e.data;
    if (!m || typeof m !== 'object' || m.channel !== CHANNEL) return;
    connected = true;
    switch (m.type) {
      case 'inspector':
        open = Boolean(m.open);
        if (!open) { hideMarker('__pih'); hideMarker('__pis'); selected = null; }
        break;
      case 'hideMarkers':
        hideMarker('__pih'); hideMarker('__pis');
        break;
      case 'clearSelection':
        hideMarker('__pis'); selected = null;
        break;
      case 'tree':
        send('tree', {nodes: buildTree()});
        break;
      case 'treeSelect': {
        const n = nodes[Number(m.i)];
        if (!n || !n.el.isConnected) break;
        n.el.scrollIntoView({block: 'center', behavior: 'smooth'});
        select({name: n.name, el: n.el});
        break;
      }
      case 'suggest': {
        const has = s => { try { return document.querySelector(s) !== null; } catch (_) { return false; } };
        send('suggest', {table: has('.MuiTable-root,.MuiDataGrid-root'),
                         input: has('.MuiTextField-root,.MuiSelect-root'),
                         chip: has('.MuiChip-root')});
        break;
      }
      case 'textResult':
        if (pending && !m.ok) pending.el.textContent = pending.old;
        pending = null;
        break;
    }
  });
})();
