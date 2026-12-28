'use strict';

const TYPE_LABELS = {
  bank_fee: 'Bank fee deducted',
  rounding: 'Rounding difference',
  overpayment: 'Overpayment',
  underpayment: 'Underpayment',
  duplicate_payment: 'Duplicate payment',
  duplicate_bank_entry: 'Duplicate bank line',
  timing_difference: 'Timing difference',
  payment_not_on_statement: 'Payment not on statement',
  invoice_not_found: 'Invoice not in ledger',
  unidentified_receipt: 'Unidentified receipt',
  unrecorded_bank_charge: 'Unrecorded bank charge',
  unidentified_debit: 'Unidentified debit',
  batched_deposit: 'Batched deposit',
  multi_invoice_receipt: 'Multi-invoice receipt',
  reference_missing: 'Reference missing',
  missing_payment: 'Missing payment',
  orphan_payment: 'Orphan payment',
};

const state = {
  runId: null,
  run: null,
  tab: 'discrepancies',
  filters: { q: '', severity: '', status: '', type: '' },
  sourceKind: 'bank',
  drawerId: null,
};

const $ = (sel) => document.querySelector(sel);

function money(cents, withCurrency = false) {
  const negative = cents < 0;
  const value = Math.abs(cents) / 100;
  const text = value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${negative ? '-' : ''}${text}${withCurrency ? ' EGP' : ''}`;
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  const isJson = (response.headers.get('content-type') || '').includes('application/json');
  const body = isJson ? await response.json() : await response.text();
  if (!response.ok) {
    const message = body && body.error ? body.error.message : `Request failed (${response.status})`;
    const error = new Error(message);
    error.detail = body && body.error ? body.error : body;
    throw error;
  }
  return body;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') node.className = value;
    else if (key === 'html') node.innerHTML = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value !== null && value !== undefined) node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

/* ---------------------------------------------------------------- badges */
async function loadCiBadge() {
  const badge = $('#ci-badge');
  try {
    const metrics = await api('/api/metrics');
    if (!metrics.available) {
      badge.textContent = 'CI: no metrics yet';
      return;
    }
    badge.textContent = `CI ✓ ${metrics.tests.total} tests · ${metrics.coverage.percent}% cov`;
    badge.title = `From CI run ${metrics.ci.run_id} on ${metrics.ci.commit.slice(0, 7)} · `
      + `${metrics.reconciliation.discrepancies} discrepancies found in the sample · `
      + `${metrics.performance.rows_processed.toLocaleString()} rows reconciled in ${metrics.performance.seconds}s`;
  } catch (error) {
    badge.textContent = 'CI: unavailable';
  }
}

/* ------------------------------------------------------------------ runs */
async function loadRuns(preferredId) {
  const data = await api('/api/runs');
  const select = $('#run-select');
  select.innerHTML = '';
  for (const run of data.runs) {
    const option = el('option', { value: run.id }, `${run.label} · ${run.statement_end || ''}`);
    select.append(option);
  }
  if (preferredId && !data.runs.some((run) => run.id === preferredId)) {
    select.append(el('option', { value: preferredId }, 'Preview of the seeded sample - nothing written'));
  }
  const target = preferredId || (data.runs[0] && data.runs[0].id);
  if (target) {
    select.value = target;
    await loadRun(target);
  }
}

async function loadRun(runId) {
  state.runId = runId;
  state.run = await api(`/api/runs/${runId}`);
  renderSummary();
  renderTypes();
  buildTypeFilter();
  await Promise.all([loadDiscrepancies(), loadTabContent()]);
  $('#export').href = `/api/runs/${runId}/export.csv`;
}

/* --------------------------------------------------------------- summary */
function renderSummary() {
  const run = state.run;
  if (!run) return;
  const counts = run.counts;
  const amounts = run.amounts_cents;
  const kpis = $('#kpis');
  kpis.innerHTML = '';

  const card = (label, value, sub, tone = '') => el('div', { class: `kpi ${tone}` },
    el('div', { class: 'label' }, label),
    el('div', { class: 'value' }, value),
    el('div', { class: 'sub' }, sub));

  kpis.append(
    card('Bank lines', counts.bank_lines.toLocaleString(), `${run.statement_start} → ${run.statement_end}`),
    card('Matched', `${run.match_rate_pct}%`, `${counts.matched_bank_lines} of ${counts.bank_lines} lines, ${counts.three_way_matches} three-way`),
    card('Discrepancies', counts.discrepancies.toLocaleString(), `${run.status_counts.open || 0} open · ${run.status_counts.resolved || 0} resolved`),
    card('Open value', money(amounts.open_discrepancy), 'high + medium severity', 'warn'),
    card('Unaccounted', money(amounts.unaccounted_bank), counts.unmatched_bank_lines === 0 ? 'every bank line explained' : 'needs review', counts.unmatched_bank_lines === 0 ? 'good' : 'warn'),
  );

  $('#sample-note').textContent = run.source === 'sample'
    ? `Showing “${run.label}”: 119 invented invoices, 111 collections and 113 bank lines with 14 planted problems. Nothing here is client data.`
    : `Showing “${run.label}”, uploaded ${run.created_at.slice(0, 10)}: ${counts.invoices} invoices, ${counts.payments} payments, ${counts.bank_lines} bank lines.`;

  const table = $('#recon-table');
  table.innerHTML = '';
  const row = (label, value, cls = '') => el('tr', { class: cls },
    el('td', {}, label), el('td', { class: `num ${cls === 'total' ? '' : ''}` }, value));
  const rows = [
    ['Bank statement, net movement', money(amounts.bank_total, true)],
    ['Collections recorded', money(amounts.collected, true)],
    ['Provider fees recorded', money(-amounts.provider_fees, true)],
    ['Cash difference (bank − collections + fees)', money(amounts.cash_difference, true)],
    ['Invoiced in the period', money(amounts.invoiced, true)],
    ['Open discrepancy value', money(amounts.open_discrepancy, true)],
  ];
  for (const [label, value] of rows) table.append(row(label, value));
}

function renderTypes() {
  const run = state.run;
  const list = $('#type-list');
  list.innerHTML = '';
  const byType = (run.by_type || []).filter((row) => row.severity !== 'info');
  const max = Math.max(1, ...byType.map((row) => row.count));
  if (!byType.length) {
    list.append(el('p', { class: 'hint' }, 'Nothing to explain in this run.'));
    return;
  }
  for (const row of byType) {
    list.append(el('div', { class: 'type-row' },
      el('span', { class: 'name' }, TYPE_LABELS[row.type] || row.type),
      el('span', { class: 'bar', style: `width:${Math.max(8, (row.count / max) * 90)}px` }),
      el('span', { class: 'n' }, String(row.count))));
  }
}

function buildTypeFilter() {
  const select = $('#filter-type');
  const current = select.value;
  select.innerHTML = '<option value="">All types</option>';
  for (const row of state.run.by_type || []) {
    select.append(el('option', { value: row.type }, `${TYPE_LABELS[row.type] || row.type} (${row.count})`));
  }
  select.value = current;
}

/* --------------------------------------------------------- discrepancies */
async function loadDiscrepancies() {
  if (!state.runId) return;
  const params = new URLSearchParams({ limit: '200' });
  if (state.filters.q) params.set('q', state.filters.q);
  if (state.filters.severity) params.set('severity', state.filters.severity);
  if (state.filters.status) params.set('status', state.filters.status);
  if (state.filters.type) params.set('type', state.filters.type);
  const data = await api(`/api/runs/${state.runId}/discrepancies?${params}`);
  const body = $('#disc-body');
  body.innerHTML = '';
  $('#disc-count').textContent = data.total;
  $('#disc-empty').hidden = data.items.length > 0;
  for (const item of data.items) {
    const ref = item.invoice_no || item.payment_ref || item.bank_description || '—';
    const tr = el('tr', { onclick: () => openDrawer(item.id) },
      el('td', {}, el('span', { class: `dot sev-${item.severity}` }, item.severity)),
      el('td', {}, el('span', { class: `badge ${item.severity}` }, TYPE_LABELS[item.type] || item.type)),
      el('td', { class: 'ref' }, ref),
      el('td', { class: 'reason' }, item.reason),
      el('td', { class: 'right amount' }, money(item.amount_cents)),
      el('td', {}, el('span', { class: `status ${item.status}` }, item.status)));
    body.append(tr);
  }
}

/* ---------------------------------------------------------------- drawer */
function sourceCard(title, rows) {
  if (!rows) return el('div', { class: 'source-card absent' }, el('h4', {}, title), el('p', {}, 'No matching record'));
  const dl = el('dl');
  for (const [key, value] of rows) {
    if (value === null || value === undefined || value === '') continue;
    dl.append(el('dt', {}, key), el('dd', {}, value));
  }
  return el('div', { class: 'source-card' }, el('h4', {}, title), dl);
}

async function openDrawer(id) {
  const detail = await api(`/api/runs/${state.runId}/discrepancies/${encodeURIComponent(id)}`);
  state.drawerId = id;
  const inner = $('#drawer-inner');
  inner.innerHTML = '';

  const bank = detail.bank_txn_id ? [
    ['date', detail.bank_date],
    ['description', detail.bank_description],
    ['reference', detail.bank_reference],
    ['amount', money(detail.bank_amount, true)],
  ] : null;
  const invoice = detail.invoice_id ? [
    ['invoice', detail.invoice_no],
    ['customer', detail.customer],
    ['issued', detail.issue_date],
    ['due', detail.due_date],
    ['amount', money(detail.invoice_amount, true)],
  ] : null;
  const payment = detail.payment_id ? [
    ['reference', detail.payment_ref],
    ['payer', detail.payer],
    ['paid', detail.paid_date],
    ['amount', money(detail.payment_amount, true)],
    ['fee', money(detail.fee_cents, true)],
  ] : null;

  const nodes = [
    el('div', { class: 'drawer-head' },
      el('div', {},
        el('h2', { id: 'drawer-title' }, detail.title),
        el('div', { class: 'drawer-meta' },
          el('span', { class: `badge ${detail.severity}` }, detail.severity),
          el('span', { class: 'badge' }, TYPE_LABELS[detail.type] || detail.type),
          el('span', { class: 'ref' }, detail.invoice_no || detail.payment_ref || ''),
          el('span', { class: `status ${detail.status}` }, detail.status))),
      el('button', { class: 'btn small ghost drawer-close', onclick: closeDrawer }, 'Close')),

    el('div', { class: 'kpi', style: 'box-shadow:none;margin-top:4px' },
      el('div', { class: 'label' }, 'Amount to explain'),
      el('div', { class: 'value' }, money(detail.amount_cents, true))),

    el('div', { class: 'drawer-section' },
      el('h3', {}, 'Why this happened'),
      el('div', { class: 'why' }, el('p', {}, detail.reason))),

    el('div', { class: 'drawer-section' },
      el('h3', {}, 'What to do'),
      el('div', { class: 'action' }, detail.action)),

    el('div', { class: 'drawer-section' },
      el('h3', {}, 'The three records'),
      el('div', { class: 'sources' },
        sourceCard('Bank statement', bank),
        sourceCard('Sales ledger', invoice),
        sourceCard('Collections', payment))),

    (detail.related && detail.related.length) ? el('div', { class: 'drawer-section' },
      el('h3', {}, 'Other records involved'),
      el('div', { class: 'related-list' }, ...detail.related.map((row) => el('div', {},
        el('span', { class: 'k' }, row.kind),
        el('span', { class: 'v' }, row.kind === 'payment'
          ? `${row.payment_ref} · ${row.payer} · ${row.paid_date} · ${money(row.amount_cents, true)}`
          : `${row.invoice_no} · ${row.customer} · ${money(row.amount_cents, true)}`))))) : null,

    (detail.matches && detail.matches.length) ? el('div', { class: 'drawer-section' },
      el('h3', {}, 'Match evidence'),
      el('div', { class: 'match-evidence' }, ...detail.matches.map((match) => el('div', {},
        `${match.match_type} · confidence ${match.confidence} · `,
        el('code', {}, [match.bank_description, match.payment_ref, match.invoice_no].filter(Boolean).join(' ↔ ')),
        match.note ? ` — ${match.note}` : '')))) : null,

    el('div', { class: 'drawer-section' },
      el('h3', {}, 'Record a decision'),
      el('div', { class: 'resolve-form' },
        el('select', { id: 'resolve-status' },
          ...[['open', 'Open'], ['resolved', 'Resolved'], ['accepted', 'Accepted as known']]
            .map(([value, label]) => {
              const option = el('option', { value }, label);
              if (value === detail.status) option.selected = true;
              return option;
            })),
        el('input', { type: 'text', id: 'resolve-note', placeholder: 'What did you do? (optional)', maxlength: '500', value: detail.resolution_note || '' }),
        el('button', { class: 'btn primary small', onclick: () => resolve(detail.id) }, 'Save'))),
    detail.resolved_at ? el('p', { class: 'hint' }, `Last updated ${detail.resolved_at}`) : null,
  ];
  inner.append(...nodes.filter(Boolean));

  $('#drawer').hidden = false;
  $('#scrim').hidden = false;
}

function closeDrawer() {
  $('#drawer').hidden = true;
  $('#scrim').hidden = true;
  state.drawerId = null;
}

async function resolve(id) {
  const status = $('#resolve-status').value;
  const note = $('#resolve-note').value;
  await api(`/api/runs/${state.runId}/discrepancies/${encodeURIComponent(id)}/resolve`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ status, note }),
  });
  await openDrawer(id);
  await loadRun(state.runId);
}

/* ------------------------------------------------------------------ tabs */
async function loadTabContent() {
  if (state.tab === 'matches') await loadMatches();
  if (state.tab === 'sources') await loadSources();
}

async function loadMatches() {
  const data = await api(`/api/runs/${state.runId}/matches?limit=300`);
  const body = $('#match-body');
  body.innerHTML = '';
  for (const match of data.matches) {
    body.append(el('tr', {},
      el('td', {}, el('span', { class: 'badge' }, match.match_type)),
      el('td', {}, String(match.confidence)),
      el('td', { class: 'ref' }, match.bank_description || '—'),
      el('td', { class: 'ref' }, match.payment_ref || '—'),
      el('td', { class: 'ref' }, match.invoice_no || '—'),
      el('td', { class: 'right amount' }, money(match.amount_cents))));
  }
}

async function loadSources() {
  const data = await api(`/api/runs/${state.runId}/sources/${state.sourceKind}?limit=200`);
  const head = $('#source-head');
  const body = $('#source-body');
  head.innerHTML = '';
  body.innerHTML = '';
  const rows = data.rows;
  if (!rows.length) {
    $('#source-hint').textContent = 'No rows.';
    return;
  }
  const columns = Object.keys(rows[0]).filter((key) => key !== 'run_id');
  head.append(el('tr', {}, ...columns.map((key) => el('th', {}, key.replace(/_/g, ' ')))));
  for (const row of rows) {
    body.append(el('tr', {}, ...columns.map((key) => {
      const value = row[key];
      const isAmount = key.endsWith('_cents');
      return el('td', { class: isAmount ? 'right amount' : '' }, isAmount ? money(value) : String(value ?? ''));
    })));
  }
  $('#source-hint').textContent = `Showing ${rows.length} of the rows loaded for this run (capped at 200).`;
}

/* ---------------------------------------------------------------- upload */
function openUpload() { $('#upload-modal').hidden = false; }
function closeUpload() { $('#upload-modal').hidden = true; $('#upload-errors').hidden = true; }

async function submitUpload(event) {
  event.preventDefault();
  const form = event.target;
  const button = $('#upload-submit');
  const errors = $('#upload-errors');
  button.disabled = true;
  button.textContent = 'Reconciling…';
  errors.hidden = true;
  try {
    const response = await fetch('/api/runs/upload', { method: 'POST', body: new FormData(form) });
    const body = await response.json();
    if (!response.ok) {
      const detail = body.error || {};
      errors.innerHTML = '';
      errors.append(el('strong', {}, detail.message || 'Upload failed'));
      if (detail.details && detail.details.length) {
        errors.append(el('ul', {}, ...detail.details.map((row) =>
          el('li', {}, `row ${row.row} · ${row.field}: ${row.message}`))));
      }
      errors.hidden = false;
      return;
    }
    closeUpload();
    form.reset();
    await loadRuns(body.run_id);
  } catch (error) {
    errors.textContent = error.message;
    errors.hidden = false;
  } finally {
    button.disabled = false;
    button.textContent = 'Reconcile';
  }
}

/* A public copy runs with a write key configured, so the API refuses anonymous
   writes. Say so plainly and turn the write controls off instead of letting a
   visitor press a button that can only fail. */
async function applyWriteLock() {
  let health;
  try { health = await api('/api/health'); } catch (error) { return; }
  if (!health || !health.writes_locked) return;
  const upload = $('#open-upload');
  if (upload) {
    upload.disabled = true;
    upload.title = 'Uploads need an API key, so this public copy does not accept them.';
  }
  const host = upload && upload.parentElement;
  if (host) {
    const note = el('p', { class: 'read-only-note' },
      'Run reconciliation works here: it reconciles the seeded sample in a preview and writes nothing to the shared database. Uploading your own files needs an API key, which is what keeps the write endpoints from being filled by bots.');
    host.insertBefore(note, upload.nextSibling);
  }
}

/* ------------------------------------------------------------------- init */
function wire() {
  $('#run-select').addEventListener('change', (event) => loadRun(event.target.value));
  $('#new-run').addEventListener('click', async (event) => {
    event.target.disabled = true;
    try {
      const run = await api('/api/runs/preview', { method: 'POST' });
      await loadRuns(run.run_id);
    } finally {
      event.target.disabled = false;
    }
  });
  for (const button of document.querySelectorAll('.tab')) {
    button.addEventListener('click', async () => {
      state.tab = button.dataset.tab;
      for (const other of document.querySelectorAll('.tab')) other.classList.toggle('active', other === button);
      $('#panel-discrepancies').hidden = state.tab !== 'discrepancies';
      $('#panel-matches').hidden = state.tab !== 'matches';
      $('#panel-sources').hidden = state.tab !== 'sources';
      $('#filters').hidden = state.tab !== 'discrepancies';
      await loadTabContent();
    });
  }
  let searchTimer;
  $('#search').addEventListener('input', (event) => {
    clearTimeout(searchTimer);
    const value = event.target.value;
    searchTimer = setTimeout(() => { state.filters.q = value; loadDiscrepancies(); }, 220);
  });
  $('#filter-severity').addEventListener('change', (event) => { state.filters.severity = event.target.value; loadDiscrepancies(); });
  $('#filter-status').addEventListener('change', (event) => { state.filters.status = event.target.value; loadDiscrepancies(); });
  $('#filter-type').addEventListener('change', (event) => { state.filters.type = event.target.value; loadDiscrepancies(); });
  for (const chip of document.querySelectorAll('#source-switch .chip')) {
    chip.addEventListener('click', async () => {
      state.sourceKind = chip.dataset.kind;
      for (const other of document.querySelectorAll('#source-switch .chip')) other.classList.toggle('active', other === chip);
      await loadSources();
    });
  }
  $('#scrim').addEventListener('click', closeDrawer);
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') { closeDrawer(); closeUpload(); } });
  $('#open-upload').addEventListener('click', openUpload);
  applyWriteLock();
  $('#close-upload').addEventListener('click', closeUpload);
  $('#upload-form').addEventListener('submit', submitUpload);
}

(async function start() {
  wire();
  await loadCiBadge();
  try {
    await loadRuns();
  } catch (error) {
    $('#sample-note').textContent = `Could not load the workspace: ${error.message}`;
  }
})();
