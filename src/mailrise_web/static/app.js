'use strict';
(function () {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';

  // Ask before destructive form posts.
  document.querySelectorAll('form[data-confirm]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  const rows = document.getElementById('url-rows');
  if (!rows) return;

  // ---- URL rows ----
  async function checkUrl(input) {
    const note = input.parentElement.querySelector('small.check');
    const url = input.value.trim();
    if (!note) return;
    if (!url) { note.textContent = ''; note.className = 'check'; return; }
    try {
      const res = await fetch('/api/check-url', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
        body: JSON.stringify({ url }),
      });
      const data = await res.json();
      note.textContent = data.ok ? `✓ ${data.service}` : `✕ ${data.error || 'Not valid'}`;
      note.className = 'check ' + (data.ok ? 'ok' : 'bad');
    } catch (e) {
      note.textContent = '';
    }
  }

  function wireRow(row) {
    const input = row.querySelector('input[name="url"]');
    let timer;
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => checkUrl(input), 500); });
    row.querySelector('.remove-row').addEventListener('click', () => {
      if (rows.querySelectorAll('.url-row').length > 1) row.remove();
      else { input.value = ''; row.querySelector('input[name="tags"]').value = ''; checkUrl(input); }
    });
    if (input.value) checkUrl(input);
  }

  function addRow(url) {
    const template = rows.querySelector('.url-row:last-child');
    const empty = [...rows.querySelectorAll('input[name="url"]')].find((i) => !i.value.trim());
    if (empty && url !== undefined) { empty.value = url; checkUrl(empty); return; }
    const row = template.cloneNode(true);
    row.querySelectorAll('input').forEach((i) => { i.value = i.name === 'options' ? '{}' : ''; });
    row.querySelectorAll('small').forEach((s) => { if (!s.classList.contains('check')) s.remove(); else s.textContent = ''; });
    rows.appendChild(row);
    wireRow(row);
    const input = row.querySelector('input[name="url"]');
    if (url) { input.value = url; checkUrl(input); } else input.focus();
  }

  rows.querySelectorAll('.url-row').forEach(wireRow);
  document.getElementById('add-row').addEventListener('click', () => addRow());

  // ---- URL builder ----
  const dialog = document.getElementById('builder');
  const search = document.getElementById('service-search');
  const list = document.getElementById('service-list');
  const info = document.getElementById('service-info');
  const templateLabel = document.getElementById('template-label');
  const tokenFields = document.getElementById('token-fields');
  const argBox = document.getElementById('arg-box');
  const argFields = document.getElementById('arg-fields');
  const output = document.getElementById('built-url');
  const useButton = document.getElementById('use-url');
  let services = null;
  let service = null;

  async function loadServices() {
    if (services) return;
    const res = await fetch('/api/services', { credentials: 'same-origin' });
    services = (await res.json()).services;
    list.replaceChildren(...services.map((s) => {
      const opt = document.createElement('option');
      opt.value = `${s.name} (${s.protocols.join(', ')})`;
      return opt;
    }));
  }

  function field(spec, prefix) {
    const label = document.createElement('label');
    label.textContent = spec.name + (spec.required ? ' *' : '');
    let input;
    if (spec.values.length || spec.type.startsWith('bool')) {
      input = document.createElement('select');
      const values = spec.type.startsWith('bool') ? ['', 'yes', 'no'] : (spec.required ? spec.values : ['', ...spec.values]);
      values.forEach((v) => { const o = document.createElement('option'); o.value = v; o.textContent = v || '(default)'; input.appendChild(o); });
      if (spec.default && spec.values.includes(spec.default) && spec.required) input.value = spec.default;
    } else {
      input = document.createElement('input');
      if (spec.private) { input.type = 'password'; input.autocomplete = 'off'; }
      if (spec.type.startsWith('list')) input.placeholder = 'Separate several with commas';
      else if (spec.default) input.placeholder = `default: ${spec.default}`;
    }
    input.dataset.key = spec.key;
    input.dataset.kind = prefix;
    input.dataset.list = spec.type.startsWith('list') ? '1' : '';
    input.dataset.required = spec.required ? '1' : '';
    input.addEventListener('input', build);
    input.addEventListener('change', build);
    label.appendChild(input);
    return label;
  }

  function templateTokens(template) {
    return [...template.matchAll(/\{(\w+)\}/g)].map((m) => m[1]);
  }

  function showService(s) {
    service = s;
    info.replaceChildren();
    if (!s) { tokenFields.replaceChildren(); argBox.hidden = true; build(); return; }
    const parts = [];
    if (s.setup_url) { const a = document.createElement('a'); a.href = s.setup_url; a.target = '_blank'; a.rel = 'noreferrer'; a.textContent = 'Setup guide'; parts.push(a); }
    if (s.attachments) parts.push(document.createTextNode(' · Supports attachments'));
    info.append(...parts);
    // Show every token used by any URL form, in order of first appearance.
    const names = [];
    s.templates.forEach((t) => templateTokens(t).forEach((n) => { if (!names.includes(n)) names.push(n); }));
    tokenFields.replaceChildren(...names.map((n) => {
      let spec = s.tokens.find((t) => t.key === n) || { key: n, name: n, type: 'string', required: false, private: false, values: [], default: null };
      if (n === 'schema') spec = { ...spec, values: s.protocols, required: true, default: s.protocols[0] };
      return field(spec, 'token');
    }));
    argFields.replaceChildren(...s.args.map((a) => field(a, 'arg')));
    argBox.hidden = !s.args.length;
    build();
  }

  function build() {
    output.value = '';
    useButton.disabled = true;
    templateLabel.textContent = '';
    if (!service) return;
    const values = {};
    let missing = false;
    tokenFields.querySelectorAll('[data-key]').forEach((input) => {
      const raw = input.value.trim();
      if (!raw) { if (input.dataset.required) missing = true; return; }
      const key = input.dataset.key;
      values[key] = key === 'schema' ? raw
        : input.dataset.list ? raw.split(/[\s,]+/).filter(Boolean).map(encodeURIComponent).join('/')
        : encodeURIComponent(raw);
    });
    // Use the URL form that includes the most of the filled-in fields.
    let best = null;
    service.templates.forEach((t) => {
      const names = templateTokens(t);
      if (names.every((n) => n in values) && (!best || names.length > templateTokens(best).length)) best = t;
    });
    if (!best) { templateLabel.textContent = 'Fill in the required fields (*).'; return; }
    const unused = Object.keys(values).filter((k) => !templateTokens(best).includes(k));
    let url = best.replace(/\{(\w+)\}/g, (_, k) => values[k]);
    const query = [];
    argFields.querySelectorAll('[data-key]').forEach((input) => {
      if (input.value.trim()) query.push(`${encodeURIComponent(input.dataset.key)}=${encodeURIComponent(input.value.trim())}`);
    });
    if (query.length) url += (url.includes('?') ? '&' : '?') + query.join('&');
    output.value = url;
    if (unused.length) templateLabel.textContent = `Not used with these fields: ${unused.join(', ')}.`;
    useButton.disabled = missing;
  }

  search.addEventListener('input', () => {
    if (!services) return;
    const s = services.find((x) => `${x.name} (${x.protocols.join(', ')})` === search.value);
    if (s && s !== service) showService(s);
  });
  document.getElementById('open-builder').addEventListener('click', async () => {
    await loadServices();
    dialog.showModal();
    search.focus();
  });
  dialog.addEventListener('close', () => {
    if (dialog.returnValue === 'ok' && output.value) addRow(output.value);
  });
})();
