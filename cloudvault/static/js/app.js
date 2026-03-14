// CloudVault App JS — v2

// ─── Notification ────────────────────────────────────────────────────────────
const NOTIF_ICONS = {
  success: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><polyline points="20 6 9 17 4 12"/></svg>`,
  error: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
  warn: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`,
  info: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>`,
};

function notify(msg, type = 'info', duration = 3800) {
  const el = document.createElement('div');
  el.className = `notification ${type}`;
  el.innerHTML = `<span class="notif-icon">${NOTIF_ICONS[type] || ''}</span><span>${escHtml(msg)}</span>`;
  document.body.appendChild(el);
  requestAnimationFrame(() => el.classList.add('show'));
  setTimeout(() => {
    el.classList.remove('show');
    setTimeout(() => el.remove(), 350);
  }, duration);
}

// ─── WebSocket ────────────────────────────────────────────────────────────────
let ws = null;
let wsReconnectTimer = null;
let wsPingInterval = null;

function initWS() {
  if (ws && ws.readyState === WebSocket.OPEN) return;
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  ws = new WebSocket(`${proto}//${location.host}/ws`);
  ws.onopen = () => {
    clearTimeout(wsReconnectTimer);
    clearInterval(wsPingInterval);
    wsPingInterval = setInterval(() => {
      if (ws && ws.readyState === WebSocket.OPEN)
        ws.send(JSON.stringify({ type: 'ping' }));
    }, 25000);
  };
  ws.onmessage = (e) => {
    try { handleWSMessage(JSON.parse(e.data)); } catch {}
  };
  ws.onclose = () => {
    clearInterval(wsPingInterval);
    wsReconnectTimer = setTimeout(initWS, 4000);
  };
  ws.onerror = () => ws.close();
}

function handleWSMessage(msg) {
  switch (msg.type) {
    case 'kicked':
      showFullscreenAlert('Admin tomonidan tizimdan chiqarildingiz', 'danger', () => location.href = '/login');
      break;
    case 'session_expired':
      showFullscreenAlert('Seans vaqti tugadi. Qaytadan kiring.', 'warn', () => location.href = '/login');
      break;
    case 'session_timer':
      updateSessionTimer(msg.seconds_left);
      break;
    case 'upload_complete':
      notify(`Yuklandi: ${msg.file.name}`, 'success');
      refreshFileList();
      break;
    case 'upload_error':
      notify(`Xato: ${msg.filename}`, 'error');
      break;
    case 'queue_update':
      renderQueue(msg.queue);
      break;
    case 'file_created':
    case 'file_deleted':
    case 'file_renamed':
    case 'file_updated':
      refreshFileList();
      break;
    case 'session_update':
      if (window.renderSessions) window.renderSessions(msg.sessions);
      break;
    case 'pong': break;
  }
}

// ─── Session Timer ────────────────────────────────────────────────────────────
let _timerEl = null;

function updateSessionTimer(secondsLeft) {
  if (secondsLeft <= 0) {
    location.href = '/login';
    return;
  }
  if (!_timerEl) {
    _timerEl = document.createElement('div');
    _timerEl.id = 'session-timer-bar';
    document.body.appendChild(_timerEl);
  }
  const m = Math.floor(secondsLeft / 60);
  const s = secondsLeft % 60;
  const pad = n => String(n).padStart(2, '0');
  const pct = Math.min(100, (secondsLeft / 3600) * 100);
  _timerEl.innerHTML = `
    <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
    Seans: ${pad(m)}:${pad(s)}
    <span class="timer-track"><span class="timer-fill" style="width:${pct}%"></span></span>
  `;
  _timerEl.className = secondsLeft < 120 ? 'danger' : secondsLeft < 300 ? 'warn' : '';
}

function showFullscreenAlert(msg, type, cb) {
  const el = document.createElement('div');
  el.id = 'fullscreen-alert';
  el.innerHTML = `
    <div class="fsa-box ${type}">
      <div class="fsa-icon">
        <svg viewBox="0 0 24 24" width="36" height="36" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
      </div>
      <h2>${escHtml(msg)}</h2>
      <button onclick="this.closest('#fullscreen-alert').remove();(${cb.toString()})()">OK</button>
    </div>
  `;
  document.body.appendChild(el);
}

// ─── File list refresh ────────────────────────────────────────────────────────
async function refreshFileList() {
  const path = new URLSearchParams(location.search).get('path') || '/';
  try {
    const res = await fetch(`/api/files?path=${encodeURIComponent(path)}`);
    if (!res.ok) return;
    const files = await res.json();
    if (window.renderFiles) window.renderFiles(files);
  } catch {}
}

// ─── File render ──────────────────────────────────────────────────────────────
const ICON_MAP_MIME = {
  'folder': 'icon-folder',
  'image/': 'icon-image',
  'video/': 'icon-video',
  'audio/': 'icon-audio',
  'application/pdf': 'icon-pdf',
  'text/': 'icon-text',
  'application/javascript': 'icon-code',
  'application/json': 'icon-code',
};

function getMimeIconClass(mime, isFolder) {
  if (isFolder) return 'icon-folder';
  for (const [k, v] of Object.entries(ICON_MAP_MIME)) {
    if (mime.startsWith(k) || mime === k) return v;
  }
  if (mime.includes('zip') || mime.includes('tar')) return 'icon-archive';
  return 'icon-default';
}

window.renderFiles = function(files) {
  const grid = document.getElementById('files-grid');
  const list = document.getElementById('files-list');
  if (!files || !files.length) {
    const empty = `<div class="empty-state"><div class="empty-icon"><svg viewBox="0 0 24 24" width="32" height="32" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg></div><h3>Bu papka bo'sh</h3><p>Fayl yuklang yoki yangi papka yarating</p></div>`;
    if (grid) grid.innerHTML = empty;
    if (list) list.innerHTML = empty;
    return;
  }
  if (grid) {
    grid.innerHTML = files.map(f => {
      const ic = getMimeIconClass(f.mime_type, f.is_folder);
      return `<div class="file-card" data-file-name="${escHtml(f.name)}"
        onclick="handleFileClick(${f.id}, ${f.is_folder}, '${f.path.replace(/'/g,"\\'")}', '${f.mime_type.replace(/'/g,"\\'")}', '${f.name.replace(/'/g,"\\'")}')"
        oncontextmenu="showContextMenu(event, ${f.id}, '${f.name.replace(/'/g,"\\'")}', ${f.is_folder}, ${f.can_preview}, ${f.is_private})">
        <div class="file-badges">
          ${f.is_private ? '<span class="file-badge file-badge-private">Yopiq</span>' : ''}
          ${f.share_token && !f.is_private ? '<span class="file-badge file-badge-shared">Havola</span>' : ''}
        </div>
        <div class="file-icon-wrap ${ic}">
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8">${f.is_folder ? '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>' : '<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/>'}</svg>
        </div>
        <div class="file-name" title="${escHtml(f.name)}">${escHtml(f.name)}</div>
        <div class="file-meta">${f.is_folder ? 'Papka' : (f.human_size || '')}${window._isAdmin && f.owner_name ? ' · ' + escHtml(f.owner_name) : ''}</div>
      </div>`;
    }).join('');
  }
  if (list) {
    list.innerHTML = files.map(f => {
      const ic = getMimeIconClass(f.mime_type, f.is_folder);
      return `<div class="file-row" data-file-name="${escHtml(f.name)}"
        onclick="handleFileClick(${f.id}, ${f.is_folder}, '${f.path.replace(/'/g,"\\'")}', '${f.mime_type.replace(/'/g,"\\'")}', '${f.name.replace(/'/g,"\\'")}')"
        oncontextmenu="showContextMenu(event, ${f.id}, '${f.name.replace(/'/g,"\\'")}', ${f.is_folder}, ${f.can_preview}, ${f.is_private})">
        <div class="file-row-icon ${ic}">
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8">${f.is_folder ? '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>' : '<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/>'}</svg>
        </div>
        <span class="file-row-name" title="${escHtml(f.name)}">${escHtml(f.name)}</span>
        ${f.is_private ? '<span class="badge badge-inactive" style="font-size:.65rem">Yopiq</span>' : ''}
        <span class="file-row-meta">${f.is_folder ? '' : (f.human_size || '')}</span>
        <div class="file-row-actions" onclick="event.stopPropagation()">
          ${!f.is_folder ? `<a href="/api/file/${f.id}/download" class="btn btn-ghost btn-icon sm" onclick="event.stopPropagation()" title="Yuklab olish"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="8 17 12 21 16 17"/><line x1="12" y1="12" x2="12" y2="21"/></svg></a>` : ''}
          <button class="btn btn-ghost btn-icon sm" onclick="event.stopPropagation();shareFile(${f.id})" title="Havola"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg></button>
          <button class="btn btn-danger btn-icon sm" onclick="event.stopPropagation();deleteFile(${f.id}, '${f.name.replace(/'/g,"\\'")}')"><svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg></button>
        </div>
      </div>`;
    }).join('');
  }
};

// ─── Queue rendering ──────────────────────────────────────────────────────────
function renderQueue(queue) {
  const panel = document.getElementById('upload-queue');
  if (!panel) return;
  if (!queue?.length) { panel.innerHTML = ''; return; }
  panel.innerHTML = `<div class="queue-panel"><div class="queue-header">Yuklash navbati</div>${queue.map(item => `
    <div class="queue-item">
      <span class="queue-item-name">${escHtml(item.filename)}</span>
      <span class="queue-status ${item.status}">${item.status === 'pending' ? 'Kutish' : item.status === 'uploading' ? 'Yuklanmoqda...' : 'Tayyor'}</span>
    </div>`).join('')}</div>`;
}

// ─── Upload ───────────────────────────────────────────────────────────────────
async function uploadFiles(files, path) {
  if (!files?.length) return;
  const sorted = Array.from(files).sort((a, b) => a.size - b.size);
  notify(`${sorted.length} ta fayl navbatga qo'shildi`, 'info');
  for (const f of sorted) {
    const form = new FormData();
    form.append('path', path || '/');
    form.append('files', f);
    try {
      await fetch('/api/upload', { method: 'POST', body: form });
    } catch (e) {
      notify(`Xato: ${f.name}`, 'error');
    }
  }
}

// ─── File actions ─────────────────────────────────────────────────────────────
async function deleteFile(fileId, fileName) {
  if (!confirm(`"${fileName || 'bu fayl'}"ni o'chirishni tasdiqlaysizmi?`)) return;
  const res = await fetch(`/api/file/${fileId}`, { method: 'DELETE' });
  if (res.ok) { notify("O'chirildi", 'success'); refreshFileList(); }
  else notify("O'chirishda xato", 'error');
}

async function renameFile(fileId, oldName) {
  const newName = prompt("Yangi nom:", oldName);
  if (!newName || newName === oldName) return;
  const form = new FormData();
  form.append('new_name', newName);
  const res = await fetch(`/api/file/${fileId}/rename`, { method: 'POST', body: form });
  if (res.ok) { notify('Nomlanishi o\'zgartirildi', 'success'); refreshFileList(); }
  else notify('Nomini o\'zgartirishda xato', 'error');
}

async function togglePrivate(fileId) {
  const res = await fetch(`/api/file/${fileId}/toggle-private`, { method: 'POST' });
  if (res.ok) {
    const d = await res.json();
    notify(d.is_private ? 'Yopiq qilindi' : 'Ochiq qilindi', 'success');
    refreshFileList();
  }
}

async function shareFile(fileId) {
  const res = await fetch(`/api/file/${fileId}/share`, { method: 'POST' });
  if (res.ok) {
    const d = await res.json();
    const url = `${location.origin}/share/${d.token}`;
    showShareModal(url);
  } else {
    notify('Havola yaratishda xato', 'error');
  }
}

function showShareModal(url) {
  const inp = document.getElementById('share-url');
  if (inp) inp.value = url;
  openModal('share-modal');
}

function copyShareUrl() {
  const inp = document.getElementById('share-url');
  if (!inp) return;
  inp.select();
  navigator.clipboard.writeText(inp.value)
    .then(() => notify('Nusxalandi!', 'success'))
    .catch(() => { document.execCommand('copy'); notify('Nusxalandi!', 'success'); });
}

// ─── Editor ───────────────────────────────────────────────────────────────────
async function openEditor(fileId, fileName) {
  const res = await fetch(`/api/file/${fileId}/content`);
  if (!res.ok) { notify('Fayl ochishda xato', 'error'); return; }
  const data = await res.json();
  document.getElementById('editor-title').textContent = fileName;
  document.getElementById('editor').value = data.content;
  document.getElementById('editor-file-id').value = fileId;
  openModal('editor-modal');
}

async function saveEditor() {
  const fileId = document.getElementById('editor-file-id').value;
  const content = document.getElementById('editor').value;
  const res = await fetch(`/api/file/${fileId}/content`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ content })
  });
  if (res.ok) notify('Saqlandi!', 'success');
  else notify('Saqlashda xato', 'error');
}

// ─── Preview ──────────────────────────────────────────────────────────────────
async function openPreview(fileId, mime, name) {
  const modal = document.getElementById('preview-modal');
  const container = document.getElementById('preview-container');
  const title = document.getElementById('preview-title');
  if (!modal || !container) return;
  title.textContent = name;
  container.innerHTML = `<div class="preview-loading"><span class="spinner"></span></div>`;
  modal.classList.add('open');

  const url = `/api/file/${fileId}/preview`;

  if (mime.startsWith('image/')) {
    container.innerHTML = `<img src="${url}" alt="${escHtml(name)}" style="max-width:100%;max-height:75vh;object-fit:contain;border-radius:4px">`;
  } else if (mime.startsWith('video/')) {
    container.innerHTML = `<video controls autoplay style="max-width:100%;max-height:72vh;border-radius:4px"><source src="${url}" type="${mime}"></video>`;
  } else if (mime.startsWith('audio/')) {
    container.innerHTML = `<div style="padding:1.5rem;width:100%"><audio controls autoplay style="width:100%"><source src="${url}" type="${mime}"></audio></div>`;
  } else if (mime === 'application/pdf') {
    container.innerHTML = `<iframe src="${url}" style="width:100%;height:72vh;border:none;border-radius:4px"></iframe>`;
  } else if (mime.startsWith('text/') || mime.includes('json') || mime.includes('javascript')) {
    try {
      const r = await fetch(`/api/file/${fileId}/content`);
      const d = await r.json();
      container.innerHTML = `<pre class="preview-text">${escHtml(d.content)}</pre>`;
    } catch { container.innerHTML = `<p style="padding:1rem;color:var(--text3)">Ko'rib bo'lmadi</p>`; }
  } else {
    container.innerHTML = `<div class="preview-placeholder"><svg viewBox="0 0 24 24" width="40" height="40" fill="none" stroke="currentColor" stroke-width="1.3"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/></svg><p>Bu turdagi fayl uchun ko'rinish mavjud emas</p><a href="/api/file/${fileId}/download" class="btn btn-primary" style="margin-top:1rem">Yuklab olish</a></div>`;
  }
}

// ─── Clipboard paste ──────────────────────────────────────────────────────────
document.addEventListener('paste', async (e) => {
  const items = e.clipboardData?.items;
  if (!items) return;
  const files = [];
  for (const item of items) {
    if (item.kind === 'file') files.push(item.getAsFile());
  }
  if (!files.length) return;
  const path = new URLSearchParams(location.search).get('path') || '/';
  await uploadFiles(files, path);
});

// ─── Context menu ─────────────────────────────────────────────────────────────
let ctxTarget = null;

function showContextMenu(e, fileId, fileName, isFolder, canPreview, isPrivate) {
  e.preventDefault();
  ctxTarget = { fileId, fileName, isFolder, canPreview, canEdit: !isFolder, isPrivate };
  const menu = document.getElementById('ctx-menu');
  if (!menu) return;

  // Position
  const x = Math.min(e.clientX, window.innerWidth - 200);
  const y = Math.min(e.clientY, window.innerHeight - 300);
  menu.style.left = x + 'px';
  menu.style.top = y + 'px';
  menu.classList.add('visible');

  // Show/hide items
  const preview = document.getElementById('ctx-preview');
  const edit = document.getElementById('ctx-edit');
  const download = document.getElementById('ctx-download');
  if (preview) preview.style.display = (!isFolder && canPreview) ? '' : 'none';
  if (edit) edit.style.display = !isFolder ? '' : 'none';
  if (download) download.style.display = !isFolder ? '' : 'none';
}

function hideCtx() {
  document.getElementById('ctx-menu')?.classList.remove('visible');
}

document.addEventListener('click', hideCtx);
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') { hideCtx(); closeAllModals(); }
  if (e.ctrlKey && e.key === 's') {
    e.preventDefault();
    if (document.getElementById('editor-modal')?.classList.contains('open')) saveEditor();
  }
});

// ─── Modal helpers ────────────────────────────────────────────────────────────
function closeModal(id) {
  document.getElementById(id)?.classList.remove('open');
}
function openModal(id) {
  document.getElementById(id)?.classList.add('open');
}
function closeAllModals() {
  document.querySelectorAll('.modal-overlay.open').forEach(m => m.classList.remove('open'));
}
// Close on backdrop click
document.addEventListener('click', (e) => {
  if (e.target.classList.contains('modal-overlay')) {
    e.target.classList.remove('open');
  }
});

// ─── Drag & drop ──────────────────────────────────────────────────────────────
function initDragDrop(zone, path) {
  if (!zone) return;
  const input = zone.querySelector('input[type=file]');
  zone.addEventListener('click', () => input?.click());
  zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('drag-over'); });
  zone.addEventListener('dragleave', e => { if (!zone.contains(e.relatedTarget)) zone.classList.remove('drag-over'); });
  zone.addEventListener('drop', async (e) => {
    e.preventDefault();
    zone.classList.remove('drag-over');
    if (e.dataTransfer.files.length) {
      if (typeof selectedFiles !== 'undefined') {
        selectedFiles = Array.from(e.dataTransfer.files);
        if (typeof showSelectedFiles === 'function') showSelectedFiles();
      } else {
        await uploadFiles(e.dataTransfer.files, path);
      }
    }
  });
}

// ─── Sidebar ──────────────────────────────────────────────────────────────────
function initSidebar() {
  const toggle = document.getElementById('sidebar-toggle');
  const sidebar = document.getElementById('sidebar');
  const main = document.getElementById('main-content');
  if (!toggle || !sidebar) return;

  const COLLAPSED = 'sidebar-collapsed';
  const saved = localStorage.getItem('cv_sidebar');
  if (saved === 'collapsed') {
    sidebar.classList.add(COLLAPSED);
    document.body.classList.add('sidebar-collapsed');
  }

  toggle.addEventListener('click', () => {
    const isNowCollapsed = sidebar.classList.toggle(COLLAPSED);
    document.body.classList.toggle('sidebar-collapsed', isNowCollapsed);
    localStorage.setItem('cv_sidebar', isNowCollapsed ? 'collapsed' : 'open');
  });
}

// ─── View toggle ──────────────────────────────────────────────────────────────
function setView(view) {
  localStorage.setItem('cv_view', view);
  document.querySelectorAll('.view-toggle button').forEach(b => b.classList.toggle('active', b.dataset.view === view));
  const grid = document.getElementById('files-grid');
  const list = document.getElementById('files-list');
  if (view === 'grid') {
    grid?.style.setProperty('display', 'grid');
    list?.style.setProperty('display', 'none');
  } else {
    grid?.style.setProperty('display', 'none');
    list?.style.setProperty('display', 'flex');
  }
}

function initView() {
  setView(localStorage.getItem('cv_view') || 'grid');
}

// ─── Search ───────────────────────────────────────────────────────────────────
function initSearch() {
  const input = document.getElementById('search-input');
  if (!input) return;
  input.addEventListener('input', () => {
    const q = input.value.toLowerCase().trim();
    document.querySelectorAll('[data-file-name]').forEach(el => {
      el.style.display = !q || el.dataset.fileName.toLowerCase().includes(q) ? '' : 'none';
    });
  });
}

// ─── Session management ───────────────────────────────────────────────────────
async function kickSession(sessionId) {
  if (!confirm('Bu seansni tugatmoqchimisiz?')) return;
  const res = await fetch(`/api/sessions/${sessionId}`, { method: 'DELETE' });
  if (res.ok) { notify('Seans tugatildi', 'success'); refreshSessions(); }
  else notify('Xato yuz berdi', 'error');
}

async function refreshSessions() {
  try {
    const res = await fetch('/api/sessions');
    if (!res.ok) return;
    const sessions = await res.json();
    if (window.renderSessions) window.renderSessions(sessions);
  } catch {}
}

function startSessionRefresh() {
  if (!document.getElementById('sessions-container')) return;
  refreshSessions();
  setInterval(refreshSessions, 12000);
}

// ─── Disk info ────────────────────────────────────────────────────────────────
async function refreshDisk() {
  try {
    const res = await fetch('/api/disk');
    if (!res.ok) return;
    const d = await res.json();
    const info = document.getElementById('disk-info');
    const pct = document.getElementById('disk-percent');
    const bar = document.getElementById('disk-bar');
    if (info) info.textContent = `${d.used_human} / ${d.total_human}`;
    if (pct) pct.textContent = `${d.percent}%`;
    if (bar) bar.style.width = d.percent + '%';
  } catch {}
}

// ─── Utilities ────────────────────────────────────────────────────────────────
function escHtml(str) {
  return String(str ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function formatSize(bytes) {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (bytes >= 1024 && i < 4) { bytes /= 1024; i++; }
  return `${bytes.toFixed(1)} ${units[i]}`;
}

// ─── PWA ──────────────────────────────────────────────────────────────────────
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
