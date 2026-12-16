"""Self-contained dark-mode Web Studio SPA for GhostHand Computer Use."""

from __future__ import annotations

STUDIO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>GhostHand Studio — Native Windows Computer Use</title>
<style>
  :root {
    --bg: #070c17; --panel: #0f172a; --panel-2: #162036; --border: #26334d;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8; --green: #10b981;
    --red: #ef4444; --amber: #f59e0b;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: ui-sans-serif, system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
  header { display: flex; align-items: center; justify-content: space-between; padding: 14px 24px; border-bottom: 1px solid var(--border); background: var(--panel); }
  .brand { display: flex; align-items: center; gap: 10px; font-weight: 700; font-size: 16px; color: var(--accent); }
  .pill { font-size: 11px; padding: 3px 9px; border-radius: 999px; font-weight: 600; background: #0c4a6e; color: #bae6fd; }
  .pill.armed { background: #064e3b; color: #6ee7b7; }
  .pill.tripped { background: #7f1d1d; color: #fecaca; }
  nav { display: flex; gap: 6px; padding: 10px 24px; border-bottom: 1px solid var(--border); background: #0b1222; flex-wrap: wrap; }
  .tab { background: transparent; color: var(--muted); border: 1px solid transparent; padding: 7px 14px; border-radius: 7px; cursor: pointer; font-weight: 600; font-size: 13px; }
  .tab.active { background: var(--panel-2); border-color: var(--border); color: var(--text); }
  main { padding: 20px 24px; max-width: 1400px; margin: 0 auto; }
  .view { display: none; }
  .view.active { display: block; }
  .cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 18px; }
  .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
  .card h4 { margin: 0 0 6px; font-size: 11px; text-transform: uppercase; letter-spacing: 0.06em; color: var(--muted); }
  .card .val { font-size: 22px; font-weight: 700; }
  .toolbar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
  button.btn { background: #0284c7; color: #fff; border: 0; border-radius: 7px; padding: 8px 14px; font-weight: 600; cursor: pointer; font-size: 13px; }
  button.btn.sec { background: var(--panel-2); border: 1px solid var(--border); color: var(--text); }
  button.btn.ok { background: #059669; }
  button.btn.danger { background: #dc2626; }
  .split { display: grid; grid-template-columns: 1.2fr 1fr; gap: 16px; }
  @media (max-width: 980px) { .split { grid-template-columns: 1fr; } }
  .box { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }
  .box h3 { margin: 0 0 10px; font-size: 14px; color: var(--accent); }
  pre, textarea { width: 100%; background: #060a14; color: #cbd5e1; border: 1px solid var(--border); border-radius: 8px; padding: 10px; font-family: ui-monospace, Consolas, monospace; font-size: 12px; overflow: auto; }
  input[type="text"] { background: #060a14; color: var(--text); border: 1px solid var(--border); border-radius: 7px; padding: 8px 10px; width: 100%; font-size: 13px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); }
  th { color: var(--muted); text-transform: uppercase; font-size: 11px; }
  img.preview { max-width: 100%; border-radius: 8px; border: 1px solid var(--border); background: #000; }
  .row { display: flex; gap: 10px; align-items: center; margin-bottom: 10px; }
</style>
</head>
<body>
<header>
  <div class="brand">GhostHand Studio <span id="hdrVersion" class="pill">v0.1.0</span></div>
  <div class="row" style="margin:0;">
    <span id="wsBadge" class="pill">WS: connecting</span>
    <span id="ksBadge" class="pill armed">KillSwitch: ARMED</span>
  </div>
</header>
<nav>
  <button class="tab active" onclick="showTab('overview', this)">Live Overview</button>
  <button class="tab" onclick="showTab('uia', this)">UIA Tree Explorer</button>
  <button class="tab" onclick="showTab('policy', this)">Policy &amp; Scope</button>
  <button class="tab" onclick="showTab('replay', this)">Session Replay</button>
  <button class="tab" onclick="showTab('drivers', this)">Drivers &amp; Workflows</button>
</nav>
<main>
  <section id="tab-overview" class="view active">
    <div class="cards" id="statCards"></div>
    <div class="toolbar">
      <button class="btn" onclick="triggerObserve(true)">Observe Desktop + SoM</button>
      <button class="btn sec" onclick="triggerObserve(false)">Observe UIA Only</button>
      <button class="btn sec" onclick="toggleHud(true)">Start Win32 HUD</button>
      <button class="btn sec" onclick="toggleHud(false)">Stop Win32 HUD</button>
      <button class="btn ok" onclick="resetKillSwitch()">Reset Kill-Switch</button>
    </div>
    <div class="split">
      <div class="box">
        <h3>Latest Desktop / SoM Capture</h3>
        <img id="screenPreview" class="preview" alt="Click Observe Desktop + SoM to capture" />
      </div>
      <div class="box">
        <h3>Open Windows (Z-Order)</h3>
        <pre id="winList" style="max-height:420px;">Loading...</pre>
      </div>
    </div>
  </section>

  <section id="tab-uia" class="view">
    <div class="box">
      <div class="row">
        <input id="uiaFilter" type="text" placeholder="Filter UIA elements by name, role, or ID..." oninput="renderUiaTree()" />
        <button class="btn" onclick="triggerObserve(false)">Refresh UIA</button>
      </div>
      <pre id="uiaTreeBox" style="max-height:560px;">No UIA snapshot yet. Click Refresh UIA.</pre>
    </div>
  </section>

  <section id="tab-policy" class="view">
    <div class="box" style="max-width:720px;">
      <h3>Safety &amp; Isolation Scope Editor</h3>
      <div class="row"><label><input id="polDryRun" type="checkbox" /> Dry-Run Mode (log actions without Win32 input)</label></div>
      <div class="row"><label><input id="polBlockShortcuts" type="checkbox" /> Block Destructive Shortcuts (Alt+F4, Win+L, Ctrl+Alt+Del)</label></div>
      <div style="margin-bottom:10px;">
        <label style="font-size:12px;color:var(--muted);">Allowed Processes (comma-separated, blank = unrestricted except blocklist)</label>
        <input id="polAllowedProcs" type="text" placeholder="code.exe, chrome.exe, notepad.exe" />
      </div>
      <button class="btn" onclick="savePolicy()">Apply Policy Scope</button>
      <pre id="policyRaw" style="margin-top:12px;max-height:300px;"></pre>
    </div>
  </section>

  <section id="tab-replay" class="view">
    <div class="split">
      <div class="box">
        <h3>Recorded Sessions (.jsonl)</h3>
        <div id="sessionFiles">Loading...</div>
      </div>
      <div class="box">
        <h3>Event Scrubber</h3>
        <table>
          <thead><tr><th>#</th><th>Status</th><th>Action</th><th>Latency</th><th>Message</th></tr></thead>
          <tbody id="sessionEventsBody"></tbody>
        </table>
      </div>
    </div>
  </section>

  <section id="tab-drivers" class="view">
    <div class="split">
      <div class="box">
        <h3>Native App Drivers</h3>
        <pre id="driversBox" style="max-height:460px;">Loading...</pre>
      </div>
      <div class="box">
        <h3>Run Declarative Workflow Macro</h3>
        <textarea id="wfJson" rows="14">[
  { "action": "observe" },
  { "action": "wait_for_idle", "timeout_ms": 500 }
]</textarea>
        <div class="toolbar" style="margin-top:10px;">
          <button class="btn" onclick="runWorkflow()">Execute Workflow</button>
        </div>
        <pre id="wfOut" style="max-height:200px;"></pre>
      </div>
    </div>
  </section>
</main>
<script>
let cachedElements = [];

function escHtml(v) {
  return String(v == null ? '' : v)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function getStudioToken() {
  return sessionStorage.getItem('ghosthand_token') || '';
}

async function apiFetch(url, opts = {}) {
  const headers = Object.assign({ 'X-GhostHand-Request': '1' }, opts.headers || {});
  const method = (opts.method || 'GET').toUpperCase();
  if (method !== 'GET' && method !== 'HEAD') {
    headers['Content-Type'] = 'application/json';
  }
  const tok = getStudioToken();
  if (tok) {
    headers['Authorization'] = 'Bearer ' + tok;
  }
  let resp = await fetch(url, Object.assign({}, opts, { headers }));
  if (resp.status === 401) {
    const entered = window.prompt('Enter GhostHand Studio Token:') || '';
    if (entered) {
      sessionStorage.setItem('ghosthand_token', entered.trim());
      headers['Authorization'] = 'Bearer ' + entered.trim();
      resp = await fetch(url, Object.assign({}, opts, { headers }));
    }
  }
  return resp.json();
}

function showTab(id, btn) {
  document.querySelectorAll('.view').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + id).classList.add('active');
  if (btn) btn.classList.add('active');
}

function updateHeader(st) {
  document.getElementById('hdrVersion').textContent = 'v' + st.version;
  const ks = document.getElementById('ksBadge');
  ks.textContent = st.killswitch_tripped ? 'KillSwitch: TRIPPED' : 'KillSwitch: ARMED';
  ks.className = 'pill ' + (st.killswitch_tripped ? 'tripped' : 'armed');
  document.getElementById('statCards').innerHTML = `
    <div class="card"><h4>State ID</h4><div class="val">${escHtml(st.latest_state_id || 'none')}</div></div>
    <div class="card"><h4>Profile</h4><div class="val">${escHtml(st.profile)}</div></div>
    <div class="card"><h4>WinEventHook</h4><div class="val">${st.win_event_monitor_running ? 'Active' : 'Stopped'}</div></div>
    <div class="card"><h4>Win32 HUD</h4><div class="val">${st.hud_running ? 'Visible' : 'Off'}</div></div>
  `;
}

async function refreshAll() {
  const [st, wins, pol, sess, drv] = await Promise.all([
    apiFetch('/api/status'),
    apiFetch('/api/windows'),
    apiFetch('/api/policy'),
    apiFetch('/api/sessions'),
    apiFetch('/api/drivers')
  ]);
  updateHeader(st);
  document.getElementById('winList').textContent = JSON.stringify((wins.windows || []).slice(0, 25), null, 2);
  document.getElementById('polDryRun').checked = !!(pol.policy && pol.policy.dry_run);
  document.getElementById('polBlockShortcuts').checked = !!(pol.policy && pol.policy.block_destructive_shortcuts);
  document.getElementById('polAllowedProcs').value = ((pol.policy && pol.policy.allowed_processes) || []).join(', ');
  document.getElementById('policyRaw').textContent = JSON.stringify(pol.policy || {}, null, 2);
  document.getElementById('driversBox').textContent = JSON.stringify(drv.drivers || [], null, 2);

  const listEl = document.getElementById('sessionFiles');
  listEl.innerHTML = '';
  const sessions = sess.sessions || [];
  if (!sessions.length) {
    listEl.textContent = 'No sessions yet.';
  } else {
    sessions.forEach(s => {
      const wrap = document.createElement('div');
      wrap.style.marginBottom = '6px';
      const btn = document.createElement('button');
      btn.className = 'btn sec';
      btn.textContent = `${s.id} (${s.size_bytes} B)`;
      btn.addEventListener('click', () => loadSession(s.id));
      wrap.appendChild(btn);
      listEl.appendChild(wrap);
    });
    loadSession(sessions[0].id);
  }
}

async function loadSession(id) {
  const data = await apiFetch('/api/sessions/' + encodeURIComponent(id));
  const tbody = document.getElementById('sessionEventsBody');
  tbody.innerHTML = (data.events || []).slice(-50).reverse().map(e => `
    <tr>
      <td>#${escHtml(e.seq)}</td>
      <td>${e.ok ? 'OK' : 'ERR'}</td>
      <td><code>${escHtml(e.action)}</code></td>
      <td>${escHtml(e.elapsed_ms)}ms</td>
      <td>${escHtml(e.message || '')}</td>
    </tr>
  `).join('');
}

async function triggerObserve(withShot) {
  const res = await apiFetch('/api/observe', {
    method: 'POST',
    body: JSON.stringify({ include_screenshot: withShot, include_som: withShot })
  });
  if (res.screenshot && res.screenshot.data_base64) {
    document.getElementById('screenPreview').src = 'data:' + res.screenshot.mime_type + ';base64,' + res.screenshot.data_base64;
  }
  cachedElements = res.elements || [];
  renderUiaTree();
  refreshAll();
}

function renderUiaTree() {
  const q = (document.getElementById('uiaFilter').value || '').toLowerCase();
  const lines = cachedElements
    .filter(e => !q || (e.name + ' ' + e.control_type + ' ' + e.element_id).toLowerCase().includes(q))
    .map(e => `${e.element_id} ${e.som_id ? '[#'+e.som_id+'] ' : ''}${e.control_type} "${e.name}" [${(e.patterns||[]).join(',')}]`);
  document.getElementById('uiaTreeBox').textContent = lines.join('\\n') || 'No matching UIA elements.';
}

async function savePolicy() {
  const procs = document.getElementById('polAllowedProcs').value.split(',').map(s => s.trim()).filter(Boolean);
  const res = await apiFetch('/api/policy', {
    method: 'POST',
    body: JSON.stringify({
      dry_run: document.getElementById('polDryRun').checked,
      block_destructive_shortcuts: document.getElementById('polBlockShortcuts').checked,
      allowed_processes: procs
    })
  });
  document.getElementById('policyRaw').textContent = JSON.stringify(res.policy, null, 2);
}

async function toggleHud(enabled) {
  await apiFetch('/api/hud/toggle', {
    method: 'POST',
    body: JSON.stringify({ enabled })
  });
  refreshAll();
}

async function resetKillSwitch() {
  await apiFetch('/api/killswitch/reset', { method: 'POST', body: '{}' });
  refreshAll();
}

async function runWorkflow() {
  const steps = JSON.parse(document.getElementById('wfJson').value);
  const res = await apiFetch('/api/workflow/run', {
    method: 'POST',
    body: JSON.stringify({ steps })
  });
  document.getElementById('wfOut').textContent = JSON.stringify(res, null, 2);
}

function connectWs() {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const tok = getStudioToken();
  const qs = tok ? `?token=${encodeURIComponent(tok)}` : '';
  const ws = new WebSocket(`${proto}//${location.host}/ws/live${qs}`);
  ws.onopen = () => { document.getElementById('wsBadge').textContent = 'WS: live'; };
  ws.onmessage = (ev) => { try { updateHeader(JSON.parse(ev.data)); } catch {} };
  ws.onclose = () => { document.getElementById('wsBadge').textContent = 'WS: reconnecting'; setTimeout(connectWs, 2500); };
}

refreshAll();
connectWs();
</script>
</body>
</html>
"""
