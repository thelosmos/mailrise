'use strict';
(function () {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';

  // Ask before destructive form posts.
  document.querySelectorAll('form[data-confirm]').forEach((form) => {
    form.addEventListener('submit', (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  // Color theme: switch at once, remembered in a cookie the server reads, so
  // the next page is drawn in the right colors from the start.
  document.querySelectorAll('form.theme button[name="theme"]').forEach((button) => {
    button.addEventListener('click', (event) => {
      event.preventDefault();
      const theme = button.value;
      const secure = window.location.protocol === 'https:' ? '; Secure' : '';
      document.cookie = `msgflock_theme=${theme}; Path=/; Max-Age=34560000; SameSite=Lax${secure}`;
      const root = document.documentElement;
      if (theme === 'auto') root.removeAttribute('data-theme');
      else root.setAttribute('data-theme', theme);
      const meta = document.querySelector('meta[name="color-scheme"]');
      if (meta) meta.content = theme === 'auto' ? 'light dark' : theme;
      button.form.querySelectorAll('button').forEach((b) => {
        b.setAttribute('aria-pressed', String(b === button));
      });
    });
  });

  // Show logged times in the browser's time zone.
  function localTimes(root) {
    root.querySelectorAll('time[datetime]').forEach((el) => {
      const date = new Date(el.getAttribute('datetime'));
      if (Number.isNaN(date.getTime())) return;
      el.title = el.textContent;
      el.textContent = date.toLocaleString(undefined, {
        year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit',
      });
    });
  }
  localTimes(document);

  // Message log: refresh the list every 5 seconds while the switch is on,
  // keeping open entries open. The choice is remembered in this browser.
  const logList = document.getElementById('message-list');
  const auto = document.getElementById('auto-refresh');
  if (logList && auto) {
    let timer = null;
    const refresh = async () => {
      if (document.hidden) return;
      try {
        const res = await fetch(logList.dataset.src, { credentials: 'same-origin' });
        if (!res.ok) return;
        const open = new Set([...logList.querySelectorAll('details[open]')].map((d) => d.id));
        const holder = document.createElement('div');
        holder.innerHTML = await res.text();
        holder.querySelectorAll('details').forEach((d) => { if (open.has(d.id)) d.open = true; });
        localTimes(holder);
        logList.replaceChildren(...holder.childNodes);
      } catch (e) { /* try again next time */ }
    };
    const apply = () => {
      clearInterval(timer);
      timer = auto.checked ? setInterval(refresh, 5000) : null;
      try { localStorage.setItem('msgflock-auto-refresh', auto.checked ? '1' : '0'); } catch (e) { /* ignore */ }
    };
    if (logList.dataset.paged) {
      auto.disabled = true;
      auto.parentElement.title = 'Auto refresh only works on the newest messages';
    } else {
      try { auto.checked = localStorage.getItem('msgflock-auto-refresh') === '1'; } catch (e) { /* ignore */ }
      auto.addEventListener('change', () => { apply(); if (auto.checked) refresh(); });
      apply();
    }
  }

  const rows = document.getElementById('url-rows');
  // Viewers get a disabled form: no URL checks or builder for them.
  if (!rows || rows.closest('fieldset[disabled]')) return;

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

  // ---- Guided service form ----
  const dialog = document.getElementById('builder');
  const picker = document.getElementById('picker');
  const search = document.getElementById('service-search');
  const list = document.getElementById('service-list');
  const count = document.getElementById('service-count');
  const formBox = document.getElementById('service-form');
  const nameEl = document.getElementById('service-name');
  const info = document.getElementById('service-info');
  const tokenFields = document.getElementById('token-fields');
  const argBox = document.getElementById('arg-box');
  const argFields = document.getElementById('arg-fields');
  const kwargBox = document.getElementById('kwarg-box');
  const kwargFields = document.getElementById('kwarg-fields');
  const commonBox = document.getElementById('common-box');
  const commonFields = document.getElementById('common-fields');
  const output = document.getElementById('built-url');
  const status = document.getElementById('build-status');
  const useButton = document.getElementById('use-url');
  let services = null;
  let service = null;
  let targetInput = null; // the URL field being edited, or null to add a new one
  let buildTimer = null;
  let buildSeq = 0;

  async function api(path, payload) {
    const res = await fetch(path, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify(payload),
    });
    return res.json();
  }

  async function loadServices() {
    if (services) return;
    const res = await fetch('/api/services', { credentials: 'same-origin' });
    services = (await res.json()).services;
  }

  function showPicker() {
    service = null;
    picker.hidden = false;
    formBox.hidden = true;
    useButton.disabled = true;
    renderList();
    search.focus();
  }

  function renderList() {
    const q = search.value.trim().toLowerCase();
    const matches = services.filter((s) => !q || s.name.toLowerCase().includes(q) || s.protocols.some((p) => p.includes(q)));
    count.textContent = `${matches.length} of ${services.length} services`;
    list.replaceChildren(...matches.map((s) => {
      const li = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'service';
      const strong = document.createElement('strong');
      strong.textContent = s.name;
      const small = document.createElement('small');
      small.className = 'muted';
      small.textContent = s.protocols.join(', ') + (s.attachments ? ' · attachments' : '');
      button.append(strong, small);
      button.addEventListener('click', () => showForm(s, null));
      li.appendChild(button);
      return li;
    }));
  }

  function typeOf(spec) { return spec.type.split(':')[0]; }

  function makeField(spec, group, value) {
    const wrap = document.createElement('label');
    wrap.textContent = spec.name + (spec.required ? ' *' : '');
    const kind = typeOf(spec);
    let input;
    if (kind === 'bool') {
      input = document.createElement('select');
      const def = spec.default == null ? '' : (['true', 'yes', '1'].includes(String(spec.default).toLowerCase()) ? 'yes' : 'no');
      [['', `Default${def ? ' (' + def + ')' : ''}`], ['yes', 'Yes'], ['no', 'No']].forEach(([v, t]) => {
        const o = document.createElement('option'); o.value = v; o.textContent = t; input.appendChild(o);
      });
    } else if (kind === 'choice' || spec.values.length) {
      input = document.createElement('select');
      const opts = spec.key === 'schema' ? [] : [['', `Default${spec.default ? ' (' + spec.default + ')' : ''}`]];
      spec.values.forEach((v) => opts.push([v, v]));
      opts.forEach(([v, t]) => { const o = document.createElement('option'); o.value = v; o.textContent = t; input.appendChild(o); });
    } else if (kind === 'list') {
      input = document.createElement('textarea');
      input.rows = 3;
      input.placeholder = 'One per line';
    } else {
      input = document.createElement('input');
      if (kind === 'int' || kind === 'float') {
        input.type = 'number';
        if (kind === 'float') input.step = 'any';
        if (spec.min != null) input.min = spec.min;
        if (spec.max != null) input.max = spec.max;
      } else if (spec.private) {
        input.type = 'password';
        input.autocomplete = 'off';
      }
      if (spec.default != null && spec.default !== '') input.placeholder = `Default: ${spec.default}`;
    }
    input.dataset.key = spec.key;
    input.dataset.group = group;
    if (value != null) {
      const text = Array.isArray(value) ? value.join('\n') : String(value);
      if (input.tagName === 'SELECT' && ![...input.options].some((o) => o.value === text)) {
        // Keep values Apprise accepts that aren't in its list (e.g. "high").
        const o = document.createElement('option'); o.value = text; o.textContent = text; input.appendChild(o);
      }
      input.value = text;
    }
    input.addEventListener('input', scheduleBuild);
    input.addEventListener('change', scheduleBuild);
    wrap.appendChild(input);
    if (spec.private && input.tagName === 'INPUT') {
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'small link';
      toggle.textContent = 'Show';
      toggle.addEventListener('click', () => {
        input.type = input.type === 'password' ? 'text' : 'password';
        toggle.textContent = input.type === 'password' ? 'Show' : 'Hide';
      });
      wrap.appendChild(toggle);
    }
    return wrap;
  }

  function makeKwarg(spec, values) {
    const wrap = document.createElement('label');
    wrap.textContent = `${spec.name} (one "name=value" per line)`;
    const input = document.createElement('textarea');
    input.rows = 2;
    input.className = 'mono';
    input.dataset.key = spec.key;
    input.dataset.group = 'kwargs';
    input.value = Object.entries(values || {}).map(([k, v]) => `${k}=${v}`).join('\n');
    input.addEventListener('input', scheduleBuild);
    wrap.appendChild(input);
    return wrap;
  }

  function showForm(s, parsed) {
    service = s;
    picker.hidden = true;
    formBox.hidden = false;
    nameEl.textContent = s.name;
    info.replaceChildren();
    if (s.setup_url) {
      const a = document.createElement('a');
      a.href = s.setup_url; a.target = '_blank'; a.rel = 'noreferrer'; a.textContent = 'Setup guide';
      info.append('· ', a);
    }
    if (s.attachments) info.append(' · supports attachments');
    const tokens = (parsed && parsed.tokens) || {};
    const args = (parsed && parsed.args) || {};
    tokenFields.replaceChildren(...s.tokens.map((t) => {
      if (t.key === 'schema') {
        if (s.protocols.length < 2) return document.createComment('schema');
        const spec = { ...t, name: s.secure_protocols.length ? 'Protocol (the "s" versions use TLS)' : 'Protocol', values: s.protocols, required: true };
        return makeField(spec, 'tokens', (parsed && parsed.schema) || s.protocols[0]);
      }
      return makeField(t, 'tokens', tokens[t.key]);
    }));
    argFields.replaceChildren(...s.args.map((a) => makeField(a, 'args', args[a.key])));
    argBox.hidden = !s.args.length;
    argBox.open = s.args.some((a) => args[a.key]);
    kwargFields.replaceChildren(...s.kwargs.map((k) => makeKwarg(k, parsed && parsed.kwargs && parsed.kwargs[k.key])));
    kwargBox.hidden = !s.kwargs.length;
    kwargBox.open = !!(parsed && parsed.kwargs && Object.keys(parsed.kwargs).length);
    commonFields.replaceChildren(...s.common_args.map((a) => makeField(a, 'args', args[a.key])));
    commonBox.hidden = !s.common_args.length;
    commonBox.open = s.common_args.some((a) => args[a.key]);
    build();
    const first = tokenFields.querySelector('input, select, textarea');
    if (first) first.focus();
  }

  function collect() {
    const payload = { schema: service.protocols[0], tokens: {}, args: {}, kwargs: {} };
    formBox.querySelectorAll('[data-group]').forEach((input) => {
      const v = input.value;
      if (input.dataset.group === 'kwargs') {
        const pairs = {};
        v.split('\n').forEach((line) => {
          const i = line.indexOf('=');
          if (i > 0) pairs[line.slice(0, i).trim()] = line.slice(i + 1).trim();
        });
        if (Object.keys(pairs).length) payload.kwargs[input.dataset.key] = pairs;
      } else if (input.dataset.key === 'schema') {
        payload.schema = v;
      } else if (v.trim() !== '') {
        payload[input.dataset.group][input.dataset.key] = v;
      }
    });
    return payload;
  }

  function scheduleBuild() { clearTimeout(buildTimer); buildTimer = setTimeout(build, 300); }

  async function build() {
    if (!service) return;
    const seq = ++buildSeq;
    const data = await api('/api/build-url', collect());
    if (seq !== buildSeq) return;
    output.value = data.ok ? data.url : '';
    status.textContent = data.ok ? '✓ Apprise accepts these settings.' : data.error;
    status.className = 'check ' + (data.ok ? 'ok' : 'bad');
    useButton.disabled = !data.ok;
  }

  async function openFor(input) {
    targetInput = input;
    await loadServices();
    search.value = '';
    status.textContent = '';
    output.value = '';
    const url = input ? input.value.trim() : '';
    document.getElementById('builder-title').textContent = url ? 'Edit notification service' : 'Add a notification service';
    dialog.showModal();
    if (url) {
      const parsed = await api('/api/parse-url', { url });
      const s = parsed.ok && services.find((x) => x.protocols.includes(parsed.schema));
      if (s) { showForm(s, parsed); return; }
      showPicker();
      count.textContent = `${parsed.error || 'This URL could not be opened in a form.'} Pick a service to replace it, or cancel to keep it as typed.`;
      return;
    }
    showPicker();
  }

  search.addEventListener('input', renderList);
  search.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); list.querySelector('button')?.click(); }
  });
  document.getElementById('change-service').addEventListener('click', showPicker);
  document.getElementById('open-builder').addEventListener('click', () => openFor(null));
  rows.addEventListener('click', (e) => {
    const button = e.target.closest('.edit-row');
    if (button) openFor(button.closest('.url-row').querySelector('input[name="url"]'));
  });
  dialog.addEventListener('close', () => {
    if (dialog.returnValue !== 'ok' || !output.value) return;
    if (targetInput) { targetInput.value = output.value; checkUrl(targetInput); }
    else addRow(output.value);
  });
})();
