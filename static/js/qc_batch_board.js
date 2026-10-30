

//  VIRTUAL BATCH COUNTER (for temp IDs before save) 
let virtualCounter  = 0;
let isDirty         = false;
let draggingId      = null;
let draggingChipId  = null;
let deletedBatchIds = new Set();
const batchInitialStates = new Map();
let sampleSearchTimer = null;
let sampleSearchRequest = 0;
let batchSearchTimer = null;
let searchedAllProjects = false;

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, character => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[character]);
}

function boardUrl(batchIds) {
  const url = new URL(window.location.pathname, window.location.origin);
  PROJECT_IDS.forEach(projectId => url.searchParams.append('project_ids', projectId));
  batchIds.forEach(batchId => url.searchParams.append('batch_ids', batchId));
  return url;
}

function currentBoardBatchIds() {
  return [...document.querySelectorAll('.batch-card[data-virtual="false"]')]
    .map(card => Number(card.dataset.batchId));
}

function makeSampleChip(sample, instanceId = `chip-${sample.id}`) {
  SAMPLES_DATA[String(sample.id)] = sample;
  const chip = document.createElement('div');
  chip.className = 'sample-chip';
  chip.id = instanceId;
  chip.dataset.id = sample.id;
  chip.dataset.type = sample.type;
  chip.dataset.name = sample.name;
  chip.dataset.case = sample.case;
  chip.dataset.projectId = sample.projectId;
  chip.dataset.projectName = sample.projectName;
  chip.draggable = true;
  chip.addEventListener('dragstart', onDragStart);
  chip.addEventListener('dragend', onDragEnd);
  const handle = document.createElement('span');
  handle.className = 'chip-handle';
  handle.innerHTML = '<i class="fas fa-grip-vertical"></i>';
  const type = document.createElement('span');
  type.className = `chip-type chip-type-${String(sample.type).toLowerCase()}`;
  type.textContent = sample.type;
  const info = document.createElement('div');
  info.className = 'chip-info';
  const name = document.createElement('div');
  name.className = 'chip-name';
  name.textContent = sample.name;
  const subtext = document.createElement('div');
  subtext.className = 'chip-sample-subtext';
  subtext.textContent = sample.case;
  info.append(name, subtext);
  chip.append(handle, type, info);
  return chip;
}

function renderPool(samples, updateProjectSamples = true) {
  const pool = document.getElementById('pool');
  const emptyState = document.getElementById('poolEmptyState');
  pool.querySelectorAll('.sample-chip, .project-group-label').forEach(element => element.remove());
  if (updateProjectSamples) POOL_SAMPLES = samples;
  samples.forEach(sample => {
    const alreadyOnBoard = document.querySelector(
      `.batch-drop-zone .sample-chip[data-id="${CSS.escape(String(sample.id))}"]`
    );
    if (!alreadyOnBoard) pool.insertBefore(makeSampleChip(sample), emptyState);
  });
  emptyState.textContent = PROJECT_IDS.length
    ? 'No unassigned samples in the selected projects'
    : 'Select projects to load samples';
  updateProjectGroups();
  updateAllCounters();
}

async function loadProjectPool() {
  PROJECT_IDS = [...document.querySelectorAll('#poolProjectOptions input:checked')]
    .map(input => Number(input.value));
  updateProjectSelectionLabel();
  const url = new URL(SAMPLES_URL, window.location.origin);
  PROJECT_IDS.forEach(projectId => url.searchParams.append('project_ids', projectId));
  const status = document.getElementById('poolSearchStatus');
  status.textContent = 'Loading samples…';
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || 'Could not load samples.');
    renderPool(data.samples);
    applyPoolFilter();
    status.textContent = '';
  } catch (error) {
    status.textContent = error.message || 'Could not load samples.';
  }
}

// DRAG 
function onDragStart(e) {
  draggingId = e.currentTarget.dataset.id;
  draggingChipId = e.currentTarget.id;
  e.currentTarget.classList.add('dragging');
  e.dataTransfer.effectAllowed = 'move';
}
function onDragEnd(e) {
  e.currentTarget.classList.remove('dragging');
  document.querySelectorAll('.drag-over,.drag-target').forEach(el => el.classList.remove('drag-over','drag-target'));
}
function onDragOver(e) {
  e.preventDefault();
  e.dataTransfer.dropEffect = 'move';
  e.currentTarget.classList.add('drag-target');
  const card = e.currentTarget.closest('.batch-card');
  if (card) card.classList.add('drag-over');
}
function onDragLeave(e) {
  e.currentTarget.classList.remove('drag-target');
  const card = e.currentTarget.closest('.batch-card');
  if (card) card.classList.remove('drag-over');
}
function onDrop(e, target) {
  e.preventDefault();
  onDragLeave(e);
  if (!draggingId) return;
  const chip = document.getElementById(draggingChipId);
  if (!chip) return;
  if (target === 'pool') {
    document.getElementById('pool').appendChild(chip);
  } else {
    const zone = document.getElementById(`zone-${target}`);
    if (zone) zone.appendChild(chip);
  }
  draggingId = null;
  draggingChipId = null;
  updateProjectGroups();
  updateAllCounters();
  markDirty();
}

// COUNTERS 
function updateAllCounters() {
  const poolChips = document.querySelectorAll('#pool .sample-chip');
  document.getElementById('poolCount').textContent = poolChips.length;
  document.getElementById('poolEmptyState').style.display =
    poolChips.length === 0 ? 'block' : 'none';

  document.querySelectorAll('.batch-card').forEach(card => {
    const bid   = card.dataset.batchId;
    const zone  = document.getElementById(`zone-${bid}`);
    if (!zone) return;
    const chips = zone.querySelectorAll('.sample-chip');
    const dna   = [...chips].filter(c => c.dataset.type === 'DNA').length;
    const rna   = [...chips].filter(c => c.dataset.type === 'RNA').length;
    const total = chips.length;
    chips.forEach(chip => {
      const subtext = chip.querySelector('.chip-sample-subtext');
      if (subtext) subtext.textContent = chip.dataset.projectName;
    });

    document.getElementById(`dna-count-${bid}`).textContent   = `${dna} DNA`;
    document.getElementById(`rna-count-${bid}`).textContent   = `${rna} RNA`;
    document.getElementById(`total-count-${bid}`).textContent = `${total} / 60`;

    const hint = document.getElementById(`hint-${bid}`);
    if (hint) hint.style.display = total === 0 ? 'flex' : 'none';

    const meta = card.querySelector('.batch-meta');
    let warnEl = card.querySelector('.batch-pill-warn');
    if (total > 60) {
      if (!warnEl) { warnEl = document.createElement('span'); warnEl.className = 'batch-pill batch-pill-warn'; warnEl.textContent = 'Over 60'; meta.appendChild(warnEl); }
    } else if (warnEl) warnEl.remove();

    updateBatchNameInput(card);
  });
}

function updateProjectGroups() {
  const pool = document.getElementById('pool');
  pool.querySelectorAll('.project-group-label').forEach(label => label.remove());
  const chips = [...pool.querySelectorAll('.sample-chip')];
  const groups = new Map();
  chips.forEach(chip => {
    const projectId = chip.dataset.projectId;
    if (!groups.has(projectId)) {
      groups.set(projectId, {
        name: chip.dataset.projectName,
        chips: [],
      });
    }
    groups.get(projectId).chips.push(chip);
  });

  const emptyState = document.getElementById('poolEmptyState');
  [...groups.values()]
    .sort((a, b) => a.name.localeCompare(b.name))
    .forEach(group => {
      const label = document.createElement('div');
      label.className = 'project-group-label';
      label.textContent = group.name;
      pool.insertBefore(label, emptyState);
      group.chips.forEach(chip => pool.insertBefore(chip, emptyState));
    });

  document.querySelectorAll('.batch-card[data-virtual="true"]').forEach(updateBatchNameInput);
  applyPoolVisibility();
}

function updateBatchNameInput(card) {
  const nameInput = card.querySelector('.batch-name-input');
  if (!nameInput) return;
  const nameLabel = card.querySelector('.batch-card-name');

  const projects = new Map();
  card.querySelectorAll('.sample-chip').forEach(chip => {
    projects.set(chip.dataset.projectId, chip.dataset.projectName);
  });
  if (projects.size > 1) {
    nameInput.disabled = false;
    nameInput.required = true;
    nameInput.placeholder = 'Enter name for multi-project batch';
    nameInput.setAttribute('aria-label', 'Required batch name for multiple projects');
    if (nameLabel) nameLabel.hidden = true;
  } else {
    nameInput.disabled = true;
    nameInput.required = false;
    nameInput.value = '';
    nameInput.removeAttribute('placeholder');
    nameInput.setAttribute('aria-label', 'Batch name generated automatically for one project');
    if (nameLabel) nameLabel.hidden = false;
  }
}

//  DIRTY 
function markDirty() {
  isDirty = true;
  document.getElementById('saveBar').classList.add('visible');
  document.getElementById('saveMsg').textContent = 'Unsaved changes';
  document.getElementById('saveMsg').className   = 'save-bar-msg dirty';
  document.getElementById('btnSave').disabled    = false;
}

//  ADD VIRTUAL BATCH 
// No API call, creates a card with a temporary negative ID.
// The real DB record is only created when the user saves.
document.getElementById('btnAddBatch').addEventListener('click', () => {
  virtualCounter++;
  const vid  = `v${virtualCounter}`;  // e.g. "v1", "v2" never a real PK
  const today = new Date().toISOString().slice(0,10);
  appendBatchCard(vid, '', today, true);
  markDirty();
});

function appendBatchCard(id, name, dateVal, isVirtual = false) {
  const grid = document.getElementById('batchesGrid');
  const card = document.createElement('div');
  card.className        = 'batch-card';
  card.id               = `batch-card-${id}`;
  card.dataset.batchId  = id;
  card.dataset.virtual  = isVirtual ? 'true' : 'false';
  card.dataset.hasQc = 'false';
  card.innerHTML = `
    <div class="batch-card-header">
      ${isVirtual
        ? `<span class="batch-card-name virtual">New batch</span>
           <input type="text" class="batch-name-input" maxlength="241"
                  aria-label="Batch name"
                  value="${name}" oninput="markDirty()">`
        : `<span class="batch-card-name">${escapeHtml(name)}</span>`}
      <input type="date" class="batch-date-input" value="${dateVal}" onchange="markDirty()">
      ${isVirtual
        ? `<button class="batch-delete-btn" onclick="removeCard('${id}')" title="Remove new batch">
             <i class="fas fa-trash-alt"></i>
           </button>`
        : `<button class="batch-delete-btn" onclick="removeBatchFromBoard(${id})" title="Remove from board">
             <i class="fas fa-times"></i>
           </button>
           <button class="batch-delete-btn" onclick="deleteBatch(${id})" title="Delete batch">
             <i class="fas fa-trash-alt"></i>
           </button>`}
    </div>
    <div class="batch-meta">
      <span class="batch-pill batch-pill-dna"   id="dna-count-${id}">0 DNA</span>
      <span class="batch-pill batch-pill-rna"   id="rna-count-${id}">0 RNA</span>
      <span class="batch-pill batch-pill-total" id="total-count-${id}">0 / 60</span>
      ${isVirtual ? '<span class="batch-pill batch-pill-new">Unsaved</span>' : ''}
    </div>
    <div class="batch-drop-zone" id="zone-${id}" data-batch-id="${id}"
         ondragover="onDragOver(event)"
         ondrop="onDrop(event,'${id}')"
         ondragleave="onDragLeave(event)">
      <div class="drop-hint" id="hint-${id}">Drop samples here</div>
    </div>`;
  grid.appendChild(card);
  updateBatchNameInput(card);
  return card;
}

//  REMOVE CARD (local only, no API) 
function removeCard(id) {
  const zone  = document.getElementById(`zone-${id}`);
  const chips = zone ? [...zone.querySelectorAll('.sample-chip')] : [];
  chips.forEach(chip => document.getElementById('pool').appendChild(chip));
  document.getElementById(`batch-card-${id}`)?.remove();
  updateProjectGroups();
  updateAllCounters();
  markDirty();
}

function removeBatchFromBoard(id) {
  const batchIsDirty = isBatchDirty(id);
  if (batchIsDirty) {
    if (!window.confirm(
      'Removing this batch requires reloading the board, which will discard all unsaved changes. Continue?'
    )) return;
    const ids = currentBoardBatchIds().filter(batchId => batchId !== Number(id));
    window.location.href = boardUrl(ids);
    return;
  }

  document.getElementById(`batch-card-${id}`)?.remove();
  BATCH_IDS.delete(Number(id));
  batchInitialStates.delete(String(id));
  updateAllCounters();
}

function getBatchState(card) {
  return {
    sampleIds: [...card.querySelectorAll('.batch-drop-zone .sample-chip')]
      .map(chip => Number(chip.dataset.id))
      .sort((a, b) => a - b),
    date: card.querySelector('.batch-date-input')?.value || '',
  };
}

function rememberBatchState(card) {
  batchInitialStates.set(String(card.dataset.batchId), getBatchState(card));
}

function isBatchDirty(id) {
  const card = document.getElementById(`batch-card-${id}`);
  if (!card) return false;
  const initialState = batchInitialStates.get(String(id));
  if (!initialState) return true;
  const currentState = getBatchState(card);
  return currentState.date !== initialState.date
    || currentState.sampleIds.length !== initialState.sampleIds.length
    || currentState.sampleIds.some((sampleId, index) => sampleId !== initialState.sampleIds[index]);
}

function deleteBatch(id) {
  if (!window.confirm('Delete this batch and its sample assignments? This cannot be undone.')) return;
  deletedBatchIds.add(Number(id));
  BATCH_IDS.add(Number(id));
  document.getElementById(`batch-card-${id}`)?.remove();
  markDirty();
}

async function addExistingBatch(id) {
  if (BATCH_IDS.has(Number(id))) return;
  const url = BATCH_DATA_URL_TEMPLATE.replace('/0/', `/${id}/`);
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const data = await response.json();
  if (!data.ok) throw new Error(data.error || 'Could not load batch.');

  const batch = data.batch;
  const card = appendBatchCard(batch.id, batch.name, batch.date, false);
  card.dataset.hasQc = batch.hasQC ? 'true' : 'false';
  card.classList.toggle('has-qc', batch.hasQC);
  if (batch.hasQC) {
    const badge = document.createElement('span');
    badge.className = 'batch-pill batch-pill-qc';
    badge.innerHTML = '<i class="fas fa-check"></i> Has QC';
    card.querySelector('.batch-meta').appendChild(badge);
  }
  batch.samples.forEach(sample => {
    const chip = makeSampleChip(sample, `chip-${sample.id}-batch-${batch.id}`);
    document.getElementById(`zone-${batch.id}`).appendChild(chip);
  });
  rememberBatchState(card);
  BATCH_IDS.add(Number(batch.id));
  updateProjectGroups();
  updateAllCounters();
}

// COLLECT STATE 
function collectBoardState() {
  const batches = [];
  document.querySelectorAll('.batch-card').forEach(card => {
    const bid     = card.dataset.batchId;
    const isVirt  = card.dataset.virtual === 'true';
    const dateInp = card.querySelector('.batch-date-input');
    const zone    = document.getElementById(`zone-${bid}`);
    const chips   = zone ? zone.querySelectorAll('.sample-chip') : [];
    batches.push({
      id:        isVirt ? null : parseInt(bid),
      date:      dateInp ? dateInp.value : new Date().toISOString().slice(0,10),
      name:      card.querySelector('.batch-name-input')?.value.trim() || '',
      sampleIds: [...chips].map(c => parseInt(c.dataset.id)),
    });
  });
  return batches;
}

function collectBoardPayload(notes = '') {
  return {
    projectIds: PROJECT_IDS,
    selectedBatchIds: [...BATCH_IDS],
    deleteBatchIds: [...deletedBatchIds],
    searchAll: document.getElementById('searchAllProjects').checked || searchedAllProjects,
    batches: collectBoardState(),
    notes,
  };
}

//  DIFF MODAL 
async function openDiffModal() {
  document.getElementById('diffModal').classList.add('open');
  document.getElementById('diffContent').innerHTML =
    '<div style="text-align:center;padding:1.5rem;color:var(--text-muted);"><i class="fas fa-spinner fa-spin"></i> Calculating diff…</div>';
  document.getElementById('diffNotes').value = '';

  let data;
  try {
    const res = await fetch(DIFF_URL, {
      method: 'POST',
      headers: { 'Content-Type':'application/json', 'X-CSRFToken': CSRF_TOKEN },
      body: JSON.stringify(collectBoardPayload()),
    });
    data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  } catch (error) {
    document.getElementById('diffContent').innerHTML =
      `<div class="diff-empty">Could not calculate diff: ${escapeHtml(error.message)}</div>`;
    document.getElementById('btnConfirmSave').disabled = true;
    return;
  }

  if (!data.ok) {
    document.getElementById('diffContent').innerHTML =
      `<div class="diff-empty">Could not calculate diff: ${data.error}</div>`;
    return;
  }

  renderDiff(data.changes);
}

function renderDiff(changes) {
  const el = document.getElementById('diffContent');
  if (!changes || changes.length === 0) {
    el.innerHTML = '<div class="diff-empty">No changes detected the board matches what\'s in the database.</div>';
    document.getElementById('btnConfirmSave').disabled = true;
    return;
  }
  document.getElementById('btnConfirmSave').disabled = changes.some(change => change.error);

  const typeIcon = { create: '✦', modify: '✎', delete: '✕' };
  const typeColor = { create: 'var(--success)', modify: 'var(--accent)', delete: 'var(--danger)' };

  let html = '';
  changes.forEach(ch => {
    const icon  = typeIcon[ch.type]  || '·';
    const color = typeColor[ch.type] || 'var(--text-muted)';
    html += `<div class="diff-batch-block">
      <div class="diff-batch-name">
        <span style="color:${color};font-size:.9rem;">${icon}</span>
        ${escapeHtml(ch.batch)}
        ${ch.has_qc ? '<span class="batch-pill batch-pill-qc" style="font-size:.68rem;">Has QC</span>' : ''}
        ${ch.type === 'create' ? '<span class="batch-pill batch-pill-new" style="font-size:.68rem;">New</span>' : ''}
        ${ch.type === 'delete' ? '<span class="batch-pill" style="background:rgba(220,53,69,.1);color:var(--danger);font-size:.68rem;">Deleted</span>' : ''}
      </div>
      <div class="diff-rows">`;

    if (ch.error) {
      html += `<div class="diff-row text-danger">${escapeHtml(ch.error)}</div>`;
    }
    ch.added.forEach(name => {
      html += `<div class="diff-row diff-add"><i class="fas fa-plus" style="font-size:.68rem;width:10px;"></i> ${escapeHtml(name)}</div>`;
    });
    ch.removed.forEach(name => {
      html += `<div class="diff-row diff-rem"><i class="fas fa-minus" style="font-size:.68rem;width:10px;"></i> ${escapeHtml(name)}</div>`;
    });

    html += `</div></div>`;
  });

  el.innerHTML = html;
}

function closeDiffModal() {
  document.getElementById('diffModal').classList.remove('open');
}

async function confirmSave() {
  const btn = document.getElementById('btnConfirmSave');
  btn.disabled = true;
  btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Saving…';

  const notes = document.getElementById('diffNotes').value.trim();

  try {
    const res  = await fetch(SAVE_URL, {
      method: 'POST',
      headers: { 'Content-Type':'application/json', 'X-CSRFToken': CSRF_TOKEN },
      body: JSON.stringify(collectBoardPayload(notes)),
    });
    const data = await res.json();

    if (data.ok) {
      isDirty = false;
      closeDiffModal();
      document.getElementById('saveMsg').textContent = 'All changes saved';
      document.getElementById('saveMsg').className   = 'save-bar-msg saved';
      showToast('Board saved successfully', 'success');
      setTimeout(() => {
        const ids = data.batchIds || currentBoardBatchIds();
        window.location.href = boardUrl(ids);
      }, 1200);
    } else {
      showToast(data.error || 'Save failed', 'error');
      btn.disabled = false;
      btn.innerHTML = '<i class="fas fa-check"></i> Confirm & Save';
    }
  } catch (err) {
    showToast('Network error, please try again', 'error');
    btn.disabled = false;
    btn.innerHTML = '<i class="fas fa-check"></i> Confirm & Save';
  }
}

document.getElementById('diffModal').addEventListener('click', e => {
  if (e.target === e.currentTarget) closeDiffModal();
});

// RECOMMEND MODAL 
document.getElementById('btnRecommend').addEventListener('click', () => {
  const list = document.getElementById('recList');
  list.innerHTML = '';
  const samples = [...document.querySelectorAll(
    '#pool .sample-chip:not(.hidden), .batch-card[data-virtual="true"] .sample-chip'
  )]
    .map(chip => SAMPLES_DATA[String(chip.dataset.id)]);
  RECOMMENDED = _recommendSamples(samples);
  if (RECOMMENDED.length === 0) {
    list.innerHTML = '<li style="color:var(--text-muted);font-size:.83rem;">No samples to split.</li>';
  } else {
    RECOMMENDED.forEach(rec => {
      const li = document.createElement('li');
      li.className = 'rec-item';
      li.innerHTML = `
        <span class="chip-type chip-type-${rec.type.toLowerCase()}">${rec.type}</span>
        <span class="rec-item-label">${rec.label}</span>
        <span class="rec-item-count">${rec.count} sample${rec.count!==1?'s':''}</span>`;
      list.appendChild(li);
    });
  }
  document.getElementById('recModal').classList.add('open');
});

function closeRecModal() { document.getElementById('recModal').classList.remove('open'); }

function applyRecommendation() {
  closeRecModal();
  document.querySelectorAll('.batch-card[data-virtual="true"]').forEach(card => {
    const zone  = document.getElementById(`zone-${card.dataset.batchId}`);
    const chips = zone ? [...zone.querySelectorAll('.sample-chip')] : [];
    chips.forEach(chip => {
      const sample = SAMPLES_DATA[String(chip.dataset.id)];
      const existing = document.getElementById(`chip-${chip.dataset.id}`);
      if (!existing) document.getElementById('pool').appendChild(makeSampleChip(sample));
    });
    card.remove();
  });
  virtualCounter = 0;

  // Create virtual batches per recommendation
  RECOMMENDED.forEach((rec, idx) => {
    virtualCounter++;
    const vid   = `v${virtualCounter}`;
    const today = new Date().toISOString().slice(0,10);
    appendBatchCard(vid, '', today, true);
    const zone  = document.getElementById(`zone-${vid}`);
    rec.sample_ids.forEach(sid => {
      const chip = document.getElementById(`chip-${sid}`);
      if (chip && zone) zone.appendChild(chip);
    });
  });

  updateProjectGroups();
  updateAllCounters();
  markDirty();
  showToast('Recommendation applied, remember to Save', 'success');
}

document.getElementById('recModal').addEventListener('click', e => {
  if (e.target === e.currentTarget) closeRecModal();
});

// AUDIT LOG 
document.getElementById('btnAudit').addEventListener('click', async () => {
  const panel = document.getElementById('auditPanel');
  if (panel.style.display !== 'none') { panel.style.display = 'none'; return; }
  panel.style.display = 'block';
  panel.scrollIntoView({ behavior: 'smooth', block: 'start' });

  const auditUrl = new URL(AUDIT_URL, window.location.origin);
  PROJECT_IDS.forEach(projectId => auditUrl.searchParams.append('project_ids', projectId));
  [...BATCH_IDS].forEach(batchId => auditUrl.searchParams.append('batch_ids', batchId));
  const res  = await fetch(auditUrl);
  const data = await res.json();
  const cont = document.getElementById('auditEntries');

  if (!data.ok || data.log.length === 0) {
    cont.innerHTML = '<div style="padding:1.25rem;text-align:center;color:var(--text-muted);font-size:.83rem;">No audit entries yet.</div>';
    return;
  }

  cont.innerHTML = data.log.map((entry, i) => {
    const changes = entry.diff?.changes || [];
    const hasDetail = changes.length > 0;
    return `<div class="audit-entry">
      <div class="audit-meta">
        <span class="audit-action">${escapeHtml(entry.action)}</span>
        <span class="audit-user">${escapeHtml(entry.performed_by)}</span>
        <span class="audit-time">${escapeHtml(entry.timestamp)}</span>
        ${entry.notes ? `<span style="color:var(--text-muted);font-size:.75rem;font-style:italic;">"${escapeHtml(entry.notes)}"</span>` : ''}
        ${hasDetail ? `<span class="audit-diff-toggle" onclick="toggleDiff(${i})"><i class="fas fa-chevron-down"></i> Details</span>` : ''}
      </div>
      ${hasDetail ? `<div class="audit-diff-body" id="audit-diff-${i}">
        ${changes.map(ch => `
          <div style="margin-bottom:.5rem;">
            <strong>${escapeHtml(ch.batch)}</strong>
            ${ch.added?.map(n=>`<div style="color:var(--success);font-size:.76rem;">+ ${escapeHtml(n)}</div>`).join('')||''}
            ${ch.removed?.map(n=>`<div style="color:var(--danger);font-size:.76rem;">− ${escapeHtml(n)}</div>`).join('')||''}
          </div>`).join('')}
      </div>` : ''}
    </div>`;
  }).join('');
});

function toggleDiff(i) {
  const el = document.getElementById(`audit-diff-${i}`);
  el.classList.toggle('open');
}

//  POOL SEARCH & FILTER
const poolSearch = document.getElementById('poolSearch');
const searchAllProjects = document.getElementById('searchAllProjects');
const poolSearchStatus = document.getElementById('poolSearchStatus');
const filterBtns = document.querySelectorAll('.filter-btn');
let activeFilter = 'all';

poolSearch.addEventListener('input', applyPoolFilter);
searchAllProjects.addEventListener('change', applyPoolFilter);
const poolProjectDropdown = document.getElementById('poolProjectDropdown');
const poolProjectToggle = document.getElementById('poolProjectToggle');
const poolProjectMenu = document.getElementById('poolProjectMenu');
const poolProjectSearch = document.getElementById('poolProjectSearch');
const poolProjectOptions = document.getElementById('poolProjectOptions');

poolProjectToggle.addEventListener('click', () => {
  const isExpanded = poolProjectToggle.getAttribute('aria-expanded') === 'true';
  poolProjectToggle.setAttribute('aria-expanded', String(!isExpanded));
  poolProjectMenu.hidden = isExpanded;
  if (!isExpanded) poolProjectSearch.focus();
});

poolProjectOptions.addEventListener('change', loadProjectPool);
poolProjectSearch.addEventListener('input', filterProjectOptions);
document.addEventListener('click', event => {
  if (!poolProjectDropdown.contains(event.target)) {
    poolProjectMenu.hidden = true;
    poolProjectToggle.setAttribute('aria-expanded', 'false');
  }
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !poolProjectMenu.hidden) {
    poolProjectMenu.hidden = true;
    poolProjectToggle.setAttribute('aria-expanded', 'false');
    poolProjectToggle.focus();
  }
});

function updateProjectSelectionLabel() {
  const count = document.querySelectorAll('#poolProjectOptions input:checked').length;
  document.getElementById('poolProjectSelection').textContent = count
    ? `${count} project${count === 1 ? '' : 's'} selected`
    : 'Choose projects';
}

function filterProjectOptions() {
  const query = poolProjectSearch.value.trim().toLowerCase();
  let visibleCount = 0;
  poolProjectOptions.querySelectorAll('.pool-project-option').forEach(option => {
    const matches = option.textContent.toLowerCase().includes(query);
    option.hidden = !matches;
    if (matches) visibleCount++;
  });
  document.getElementById('poolProjectNoResults').hidden = visibleCount > 0;
}

updateProjectSelectionLabel();
filterBtns.forEach(btn => {
  btn.addEventListener('click', () => {
    filterBtns.forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    activeFilter = btn.dataset.filter;
    applyPoolFilter();
  });
});

function applyPoolFilter() {
  const query = poolSearch.value.trim();
  if (searchAllProjects.checked && query) {
    clearTimeout(sampleSearchTimer);
    sampleSearchTimer = setTimeout(searchAllProjectSamples, 250);
    return;
  }
  if (searchAllProjects.checked && !query) {
    poolSearchStatus.textContent = '';
    renderPool(POOL_SAMPLES, false);
    return;
  }
  poolSearchStatus.textContent = '';
  applyPoolVisibility();
}

function applyPoolVisibility() {
  const q = poolSearch.value.toLowerCase();
  document.querySelectorAll('#pool .sample-chip').forEach(chip => {
    const matchType = activeFilter === 'all' || chip.dataset.type === activeFilter;
    const matchText = chip.dataset.name.toLowerCase().includes(q)
      || chip.dataset.case.toLowerCase().includes(q)
      || chip.dataset.projectName.toLowerCase().includes(q);
    chip.classList.toggle('hidden', !(matchType && matchText));
  });

  // Only show project group labels if they have visible chips
  document.querySelectorAll('#pool .project-group-label').forEach(label => {
    let sibling = label.nextElementSibling;
    let hasVisibleChip = false;
    while (sibling && !sibling.classList.contains('project-group-label') && sibling.id !== 'poolEmptyState') {
      if (sibling.classList.contains('sample-chip') && !sibling.classList.contains('hidden')) {
        hasVisibleChip = true;
        break;
      }
      sibling = sibling.nextElementSibling;
    }
    label.hidden = !hasVisibleChip;
  });
}

async function searchAllProjectSamples() {
  const query = poolSearch.value.trim();
  if (!query || !searchAllProjects.checked) return;
  const requestId = ++sampleSearchRequest;
  const url = new URL(SAMPLES_URL, window.location.origin);
  url.searchParams.set('search_all', 'true');
  url.searchParams.set('q', query);
  poolSearchStatus.textContent = 'Searching all projects…';
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || 'Search failed.');
    if (requestId !== sampleSearchRequest) return;
    searchedAllProjects = true;
    renderPool(data.samples, false);
    poolSearchStatus.textContent = `${data.samples.length} result${data.samples.length === 1 ? '' : 's'} (maximum 100)`;
  } catch (error) {
    if (requestId === sampleSearchRequest) {
      poolSearchStatus.textContent = error.message || 'Search failed.';
    }
  }
}

const batchSearch = document.getElementById('batchSearch');
const batchSearchResults = document.getElementById('batchSearchResults');
batchSearch.addEventListener('input', () => {
  clearTimeout(batchSearchTimer);
  if (!batchSearch.value.trim()) {
    searchBatches();
  } else {
    batchSearchTimer = setTimeout(searchBatches, 250);
  }
});
batchSearch.addEventListener('focus', () => {
  if (!batchSearch.value.trim()) searchBatches();
});
document.addEventListener('click', event => {
  if (!event.target.closest('.batch-search-wrap')) {
    batchSearchResults.classList.remove('show');
  }
});

async function searchBatches() {
  const query = batchSearch.value.trim();
  if (query && query.length < 2) {
    batchSearchResults.replaceChildren();
    batchSearchResults.classList.remove('show');
    return;
  }
  const url = new URL(BATCH_SEARCH_URL, window.location.origin);
  if (query) url.searchParams.set('q', query);
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    batchSearchResults.replaceChildren();
    data.batches.forEach(batch => {
      if (BATCH_IDS.has(Number(batch.id))) return;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'list-group-item list-group-item-action';
      const projectNames = batch.projects.join(', ') || 'No project association';
      button.innerHTML = `${escapeHtml(batch.name)}
        <span class="batch-search-projects">${escapeHtml(projectNames)} · ${escapeHtml(batch.date)}</span>`;
      button.addEventListener('click', async () => {
        try {
          await addExistingBatch(batch.id);
          batchSearch.value = '';
          batchSearchResults.classList.remove('show');
          batchSearchResults.replaceChildren();
        } catch (error) {
          poolSearchStatus.textContent = error.message || 'Could not add batch.';
        }
      });
      batchSearchResults.appendChild(button);
    });
    if (!batchSearchResults.childElementCount) {
      const empty = document.createElement('div');
      empty.className = 'list-group-item small text-muted';
      empty.textContent = query ? 'No matching batches' : 'No more batches to add';
      batchSearchResults.appendChild(empty);
    }
    batchSearchResults.classList.add('show');
  } catch (error) {
    batchSearchResults.replaceChildren();
    const item = document.createElement('div');
    item.className = 'list-group-item small text-danger';
    item.textContent = error.message || 'Could not search batches.';
    batchSearchResults.appendChild(item);
    batchSearchResults.classList.add('show');
  }
}

function reloadPage() { location.reload(); }

// Init
document.querySelectorAll('.batch-card[data-virtual="false"]').forEach(rememberBatchState);
updateProjectGroups();
updateAllCounters();

function _recommendSamples(samples) {
  const plateMax = 60;
  const groups = [
    ['DNA', samples.filter(sample => sample && sample.type === 'DNA')],
    ['RNA', samples.filter(sample => sample && sample.type === 'RNA')],
  ];
  return groups.flatMap(([type, group]) => {
    const recommendations = [];
    for (let start = 0; start < group.length; start += plateMax) {
      const chunk = group.slice(start, start + plateMax);
      recommendations.push({
        label: `${type} Batch ${recommendations.length + 1}`,
        type,
        sample_ids: chunk.map(sample => sample.id),
        count: chunk.length,
      });
    }
    return recommendations;
  });
}