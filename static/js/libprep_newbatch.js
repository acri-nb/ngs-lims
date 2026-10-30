// STATE
const placements = {};
let dragMeta = null;

// Rack/slot selection, single consistent set of variables
// (window.selectedRackId / window.selectedRackSlot caused mismatch before)
let _rackId   = null;
let _rackName = null;
let _rackSlot = null;
const validationModalElement = document.getElementById('batchValidationModal');
function getValidationModal() {
  return bootstrap.Modal.getOrCreateInstance(validationModalElement, {
    backdrop: 'static',
    keyboard: false,
  });
}
let afterValidationModalHidden = null;

validationModalElement.addEventListener('hidden.bs.modal', () => {
  const callback = afterValidationModalHidden;
  afterValidationModalHidden = null;
  if (callback) callback();
});

document.getElementById('acknowledgeWarningsBtn').addEventListener('click', () => {
  document.getElementById('fWarningsAcknowledged').value = 'true';
  afterValidationModalHidden = showBatchConfirmation;
  getValidationModal().hide();
});

// CHECK_URL is injected by the template in a <script> block
// just before this file is loaded:
//   <script>const CHECK_URL = "{% url 'libprep-check-batch' %}";</script>

// WORKFLOW → show/hide controls box
const workflowSel = document.getElementById('workflowSelect');
const controlsBox = document.getElementById('controlsBox');

workflowSel.addEventListener('change', () => {
  const opt  = workflowSel.options[workflowSel.selectedIndex];
  const type = opt ? opt.dataset.type : '';
  const uses_controls = opt ? opt.dataset.uses_controls.trim().toLowerCase() === 'true' : '';
  console.log('opt:', opt)
  controlsBox.style.display = uses_controls ? '' : 'none';
  workflowSel.classList.remove('is-invalid');
});
document.getElementById('datePrepInput').addEventListener('change', event => {
  event.currentTarget.classList.remove('is-invalid');
});

const projectDropdown = document.getElementById('projectDropdown');
const projectPickerToggle = document.getElementById('projectPickerToggle');
const projectPickerMenu = document.getElementById('projectPickerMenu');
const projectSearch = document.getElementById('projectSearch');
const projectOptions = document.getElementById('projectOptions');
let projectSamplesRequest = 0;
let loadedProjectIds = [...PROJECT_IDS];
let customBatchName = '';

projectPickerToggle.addEventListener('click', () => {
  const isExpanded = projectPickerToggle.getAttribute('aria-expanded') === 'true';
  projectPickerToggle.setAttribute('aria-expanded', String(!isExpanded));
  projectPickerMenu.hidden = isExpanded;
  if (!isExpanded) projectSearch.focus();
});

projectOptions.addEventListener('change', loadSelectedProjectSamples);
projectSearch.addEventListener('input', filterProjectOptions);
document.addEventListener('click', event => {
  if (!projectDropdown.contains(event.target)) {
    projectPickerMenu.hidden = true;
    projectPickerToggle.setAttribute('aria-expanded', 'false');
  }
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !projectPickerMenu.hidden) {
    projectPickerMenu.hidden = true;
    projectPickerToggle.setAttribute('aria-expanded', 'false');
    projectPickerToggle.focus();
  }
});
document.getElementById('batchNameInput').addEventListener('input', event => {
  customBatchName = event.currentTarget.value;
  event.currentTarget.classList.remove('is-invalid');
});

function selectedProjectOptions() {
  return [...projectOptions.querySelectorAll('input:checked')];
}

function updateProjectSelection() {
  const selected = selectedProjectOptions();
  PROJECT_IDS = selected.map(input => Number(input.value));
  projectPickerToggle.classList.remove('is-invalid');
  document.getElementById('projectSelectionLabel').textContent = selected.length
    ? `${selected.length} project${selected.length === 1 ? '' : 's'} selected`
    : 'Choose projects';
  document.getElementById('selectedProjectNames').textContent = selected.length
    ? selected.map(input => input.dataset.projectName).sort((a, b) => a.localeCompare(b)).join(', ')
    : 'Select projects';
  document.getElementById('selectedProjectSummary').textContent =
    `${selected.length} selected project${selected.length === 1 ? '' : 's'}`;

  const nameInput = document.getElementById('batchNameInput');
  const requiredMarker = document.getElementById('batchNameRequired');
  nameInput.placeholder = selected.length === 0
    ? '—'
    : selected.length > 1
      ? 'Enter batch name'
      : '';
  if (selected.length === 1) {
    nameInput.disabled = true;
    nameInput.required = false;
    nameInput.value = `${selected[0].dataset.projectName}-Library-XXXX`;
    requiredMarker.hidden = true;
  } else if (selected.length > 1) {
    nameInput.disabled = false;
    nameInput.required = true;
    nameInput.value = customBatchName;
    requiredMarker.hidden = false;
  } else {
    nameInput.disabled = true;
    nameInput.required = false;
    nameInput.value = '';
    requiredMarker.hidden = true;
  }

  const fields = document.getElementById('selectedProjectFields');
  fields.replaceChildren(...selected.map(input => {
    const hidden = document.createElement('input');
    hidden.type = 'hidden';
    hidden.name = 'project_ids';
    hidden.value = input.value;
    return hidden;
  }));
}

async function loadSelectedProjectSamples() {
  const selectedIds = selectedProjectOptions().map(input => Number(input.value));
  const placedProjectIds = new Set(
    Object.values(placements)
      .filter(info => !info.isControl)
      .map(info => Number(info.projectId))
  );
  const removedPlacedProject = [...placedProjectIds].find(id => !selectedIds.includes(id));
  if (removedPlacedProject !== undefined) {
    const removedOption = projectOptions.querySelector(`input[value="${removedPlacedProject}"]`);
    if (removedOption) removedOption.checked = true;
    return;
  }

  updateProjectSelection();
  const requestId = ++projectSamplesRequest;
  const url = new URL(PROJECT_SAMPLES_URL, window.location.origin);
  PROJECT_IDS.forEach(projectId => url.searchParams.append('project_ids', projectId));
  try {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (!data.ok) throw new Error(data.error || 'Could not load project samples.');
    if (requestId !== projectSamplesRequest) return;
    document.getElementById('projectSampleGroups').innerHTML = data.html;
    loadedProjectIds = [...PROJECT_IDS];
  } catch (error) {
    if (requestId === projectSamplesRequest) {
      projectOptions.querySelectorAll('input[type="checkbox"]').forEach(input => {
        input.checked = loadedProjectIds.includes(Number(input.value));
      });
      updateProjectSelection();
      console.error('Could not load project samples.', error);
    }
  }
}

function filterProjectOptions() {
  const query = projectSearch.value.trim().toLowerCase();
  let visibleCount = 0;
  projectOptions.querySelectorAll('.nb-project-option').forEach(option => {
    const matches = option.textContent.toLowerCase().includes(query);
    option.hidden = !matches;
    if (matches) visibleCount++;
  });
  document.getElementById('projectNoResults').hidden = visibleCount > 0;
}

updateProjectSelection();

// DRAG SIDEBAR CARD → WELL
function onDragStart(event) {
  const card = event.currentTarget;
  dragMeta = {
    source:     'sidebar',
    sourcePos:  null,
    qcId:       card.dataset.qcId,
    sampleName: card.dataset.sampleName,
    projectId:  card.dataset.projectId,
    projectName:card.dataset.projectName,
    status:     card.dataset.status,
    isControl:  card.dataset.isControl === 'true',
    cardEl:     card,
  };
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', card.dataset.qcId);
  card.classList.add('nb-card-dragging');
}

document.addEventListener('dragend', () => {
  if (dragMeta?.cardEl) dragMeta.cardEl.classList.remove('nb-card-dragging');
});

// DRAG WELL → WELL or WELL → SIDEBAR
function onWellDragStart(event) {
  const well = event.currentTarget;
  if (!well.classList.contains('nb-well-occupied')) { event.preventDefault(); return; }
  const pos  = well.dataset.pos;
  const info = placements[pos];
  if (!info) { event.preventDefault(); return; }
  dragMeta = {
    source:    'well',
    sourcePos: pos,
    qcId:      info.qcId,
    sampleName:info.sampleName,
    projectId: info.projectId,
    projectName: info.projectName,
    status:    info.status,
    isControl: info.isControl,
    cardEl:    null,
  };
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', info.qcId);
  well.classList.add('nb-card-dragging');
}

// WELL DROP
function onDragOver(e)  { e.preventDefault(); e.currentTarget.classList.add('nb-well-dragover'); }
function onDragLeave(e) { e.currentTarget.classList.remove('nb-well-dragover'); }

function onDrop(event) {
  event.preventDefault();
  const targetWell = event.currentTarget;
  targetWell.classList.remove('nb-well-dragover');
  if (!dragMeta) return;

  const targetPos  = targetWell.dataset.pos;
  const isOccupied = targetWell.classList.contains('nb-well-occupied');

  // Well-to-well swap
  if (isOccupied && dragMeta.source === 'well' && dragMeta.sourcePos !== targetPos) {
    const displaced = { ...placements[targetPos] };
    _placeInWell(dragMeta.sourcePos, displaced);
    _placeInWell(targetPos, {
      qcId: dragMeta.qcId, sampleName: dragMeta.sampleName,
      projectId: dragMeta.projectId, projectName: dragMeta.projectName,
      status: dragMeta.status, isControl: dragMeta.isControl,
    });
    document.querySelector(`.nb-well[data-pos="${dragMeta.sourcePos}"]`)
      ?.classList.remove('nb-card-dragging');
    dragMeta = null;
    updateStats();
    return;
  }

  // Vacate source well if dragging from another well
  if (dragMeta.source === 'well' && dragMeta.sourcePos) {
    const src = document.querySelector(`.nb-well[data-pos="${dragMeta.sourcePos}"]`);
    if (src) { src.classList.remove('nb-card-dragging'); _clearWellVisuals(src, true); }
    delete placements[dragMeta.sourcePos];
  } else if (dragMeta.source === 'sidebar' && !dragMeta.isControl) {
    const existing = Object.entries(placements).find(([, v]) => v.qcId === dragMeta.qcId);
    if (existing) {
      const old = document.querySelector(`.nb-well[data-pos="${existing[0]}"]`);
      if (old) _clearWellVisuals(old, true);
      delete placements[existing[0]];
    }
    if (dragMeta.cardEl) {
      dragMeta.cardEl.classList.add('nb-card-placed');
      dragMeta.cardEl.setAttribute('draggable', 'false');
    }
  }

  _placeInWell(targetPos, {
    qcId: dragMeta.qcId, sampleName: dragMeta.sampleName,
    projectId: dragMeta.projectId, projectName: dragMeta.projectName,
    status: dragMeta.status, isControl: dragMeta.isControl,
  });
  dragMeta = null;
  updateStats();
}

// SIDEBAR DROP (drag back from well)
function onListDragOver(e)  { e.preventDefault(); e.currentTarget.classList.add('nb-list-dragover'); }
function onListDragLeave(e) { e.currentTarget.classList.remove('nb-list-dragover'); }
function onListDrop(event) {
  event.preventDefault();
  event.currentTarget.classList.remove('nb-list-dragover');
  if (!dragMeta || dragMeta.source !== 'well' || dragMeta.isControl) return;
  const src = document.querySelector(`.nb-well[data-pos="${dragMeta.sourcePos}"]`);
  if (src) _clearWellVisuals(src, true);
  delete placements[dragMeta.sourcePos];
  const card = document.getElementById('card-' + dragMeta.qcId);
  if (card) {
    card.classList.remove('nb-card-placed', 'nb-card-dragging');
    card.setAttribute('draggable', 'true');
  }
  dragMeta = null;
  updateStats();
}

// HELPERS
function _placeInWell(pos, info) {
  placements[pos] = info;
  const well = document.querySelector(`.nb-well[data-pos="${pos}"]`);
  if (!well) return;
  well.className = `nb-well nb-well-occupied nb-well-${info.status}`;
  well.setAttribute('draggable', 'true');
  well.querySelector('.nb-well-name').textContent = info.sampleName;
  well.dataset.qcId = info.qcId;
}

function _clearWellVisuals(well, removePlacement) {
  const pos  = well.dataset.pos;
  const info = placements[pos];
  if (info && !info.isControl) {
    const card = document.getElementById('card-' + info.qcId);
    if (card) { card.classList.remove('nb-card-placed'); card.setAttribute('draggable', 'true'); }
  }
  if (removePlacement) delete placements[pos];
  well.className = 'nb-well nb-well-empty';
  well.setAttribute('draggable', 'false');
  well.querySelector('.nb-well-name').textContent = '';
  delete well.dataset.qcId;
}

function clearPlate() {
  document.querySelectorAll('.nb-well-occupied').forEach(w => _clearWellVisuals(w, true));
  document.querySelectorAll('.nb-card-placed').forEach(c => {
    c.classList.remove('nb-card-placed');
    c.setAttribute('draggable', 'true');
  });
  updateStats();
}

function updateStats() {
  const count = Object.keys(placements).length;
  document.getElementById('statCount').textContent = count;
  document.getElementById('saveBtn').disabled      = count === 0;
}

// LOCATION MODAL
function openLocationModal() {
  const workflow = document.getElementById('workflowSelect');
  const dt = document.getElementById('datePrepInput').value;

  if (PROJECT_IDS.length > 1 && !document.getElementById('batchNameInput').value.trim()) {
    const batchNameInput = document.getElementById('batchNameInput');
    batchNameInput.classList.add('is-invalid');
    batchNameInput.focus();
    showToast('Batch Name is required', 'error');
    return;
  }
  document.getElementById('batchNameInput').classList.remove('is-invalid');

  if (!PROJECT_IDS.length) {
    projectPickerToggle.classList.add('is-invalid');
    showToast('Select at least one source project', 'error');
    projectPickerToggle.focus();
    return;
  }

  if (!workflow.value) {
    workflow.classList.add('is-invalid');
    showToast('Workflow Type is required', 'error');
    workflow.focus();
    return;
  }
  workflow.classList.remove('is-invalid');

  if (!dt) {
    const dateInput = document.getElementById('datePrepInput');
    dateInput.classList.add('is-invalid');
    showToast('Date Prepped is required', 'error');
    dateInput.focus();
    return;
  }
  document.getElementById('datePrepInput').classList.remove('is-invalid');

  document.getElementById('locationModal').style.display = 'flex';
}

function closeLocationModal() {
  document.getElementById('locationModal').style.display = 'none';
}

// RACK PICKER
function selectRack(btnEl) {
  if (btnEl.disabled) return;
  document.querySelectorAll('.nb-rack-card.nb-rack-selected')
    .forEach(b => b.classList.remove('nb-rack-selected'));
  btnEl.classList.add('nb-rack-selected');

  _rackId   = null;
  _rackSlot = null;
  _rackName = btnEl.dataset.rackName;
  document.getElementById('selectedSlotDisplay').style.display = 'none';
  document.getElementById('locationNextBtn').disabled = true;

  updateSlotGrid(btnEl.dataset.rackId, btnEl.dataset.rackName);
}

// SLOT GRID AJAX
async function updateSlotGrid(rackPk, rackName) {
  const slotGrid = document.getElementById('slotGrid');
  slotGrid.innerHTML = '<span style="font-size:.78rem;color:var(--text-muted);">Loading…</span>';

  let data;
  try {
    const resp = await fetch(`/locations/rack/${rackPk}/slots/`);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    data = await resp.json();
  } catch (err) {
    slotGrid.innerHTML =
      '<span style="font-size:.78rem;color:var(--danger);">Could not load rack occupancy.</span>';
    return;
  }

  const occBySlot = {};
  (data.slots || []).forEach(s => { occBySlot[s.slot] = s; });

  const grid = document.createElement('div');
  grid.className = 'nb-slot-inner-grid';
  // Lock the grid to exactly (columns × T/B) so each rack row wraps at the
  // right point instead of the browser guessing a column count from
  // container width (which is what was collapsing this to a single column).
  const numCols = (data.cols || []).length || 1;
  grid.style.gridTemplateColumns = `repeat(${numCols * 2}, minmax(34px, 1fr))`;

  (data.rows || []).forEach(row => {
    (data.cols || []).forEach((col, colIdx) => {
      ['T', 'B'].forEach(side => {
        const slot = `${row}${col}${side}`;
        const info = occBySlot[slot] || {};
        const btn  = document.createElement('button');
        btn.type        = 'button';
        btn.textContent = slot;

        if (info.occupied) {
          btn.className = 'nb-slot-btn nb-slot-taken';
          btn.disabled  = true;
          btn.title     = `Occupied: ${info.plate_name || '—'}`;
        } else {
          btn.className = 'nb-slot-btn nb-slot-free';
          btn.title     = 'Available';
          btn.addEventListener('click', () => selectSlot(rackPk, rackName, slot, btn));
        }
        
        if (side === 'B' && colIdx < (data.cols || []).length - 1) {
          btn.classList.add('nb-slot-pair-end');
        }
        grid.appendChild(btn);
      });
    });
  });

  slotGrid.innerHTML = '';
  slotGrid.appendChild(grid);
}

function selectSlot(rackPk, rackName, slot, btnEl) {
  document.querySelectorAll('.nb-slot-btn.nb-slot-selected')
    .forEach(b => b.classList.remove('nb-slot-selected'));
  btnEl.classList.add('nb-slot-selected');

  _rackId   = rackPk;
  _rackName = rackName;
  _rackSlot = slot;

  document.getElementById('selectedSlotLabel').textContent     = `${rackName} — ${slot}`;
  document.getElementById('selectedSlotDisplay').style.display = '';
  document.getElementById('locationNextBtn').disabled          = false;
}

async function openConfirmModal() {
  document.getElementById('fWarningsAcknowledged').value = 'false';
  if (!_rackId || !_rackSlot) {
    showValidationModal('Cannot continue', ['Please select a rack slot first.']);
    return;
  }

  if (PROJECT_IDS.length > 1 && !document.getElementById('batchNameInput').value.trim()) {
    showValidationModal('Batch name required', ['Enter a batch name when multiple projects are selected.']);
    document.getElementById('batchNameInput').focus();
    return;
  }

  if (typeof CHECK_URL === 'undefined') {
    showValidationModal('Configuration error', ['Batch validation could not be started. Please reload the page and try again.']);
    return;
  }

  const params = new URLSearchParams();
  params.append('workflow_type_id', document.getElementById('workflowSelect').value);
  params.append('placements',       JSON.stringify(placements));
  PROJECT_IDS.forEach(projectId => params.append('project_ids', projectId));

  let data;
  try {
    const resp = await fetch(CHECK_URL, {
      method:  'POST',
      headers: {
        'X-CSRFToken':  _getCookie('csrftoken'),
        'Content-Type': 'application/x-www-form-urlencoded',
      },
      body: params,
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    data = await resp.json();
  } catch (err) {
    showValidationModal('Error', [`Could not validate the batch (${err.message}). Please try again.`]);
    return;
  }

  const errors = Array.isArray(data.errors) ? data.errors : [];
  const warnings = Array.isArray(data.warnings) ? data.warnings : [];
  if (!data.ok && !errors.length) {
    showValidationModal('Batch cannot proceed', ['Batch validation failed. Please review the plate and try again.']);
    return;
  }
  if (errors.length) {
    showValidationModal('Batch cannot proceed', errors);
    return;
  }

  if (warnings.length) {
    showValidationModal('Warnings', warnings, true);
    return;
  }

  showBatchConfirmation();
}

function showValidationModal(title, messages, isWarning = false) {
  document.getElementById('batchValidationTitle').textContent = title;
  const messageList = document.getElementById('batchValidationMessages');
  messageList.replaceChildren(...messages.map(message => {
    const item = document.createElement('li');
    item.textContent = message;
    return item;
  }));
  document.getElementById('validationErrorActions').classList.toggle('d-none', isWarning);
  document.getElementById('validationWarningActions').classList.toggle('d-none', !isWarning);
  getValidationModal().show();
}

function showBatchConfirmation() {
  // Populate summary
  const workflow = document.getElementById('workflowSelect');
  const dt       = document.getElementById('datePrepInput').value;
  const count    = Object.keys(placements).length;

  document.getElementById('cWorkflow').textContent = workflow.options[workflow.selectedIndex].text;
  const projectNames = selectedProjectOptions()
    .map(input => input.dataset.projectName)
    .sort((a, b) => a.localeCompare(b));
  const prefix = projectNames.length > 1
    ? document.getElementById('batchNameInput').value.trim()
    : projectNames[0];
  document.getElementById('cBatchName').textContent = `${prefix}-Library-(assigned on save)`;
  document.getElementById('cDate').textContent     = dt;
  document.getElementById('cCount').textContent    = `${count} well${count !== 1 ? 's' : ''}`;
  document.getElementById('cLocation').textContent = `${_rackName} · ${_rackSlot}`;

  document.getElementById('locationModal').style.display = 'none';
  document.getElementById('confirmModal').style.display  = 'flex';
}

function backToLocation() {
  document.getElementById('confirmModal').style.display  = 'none';
  document.getElementById('locationModal').style.display = 'flex';
}

// FINAL SUBMIT
function confirmSave() {
  document.getElementById('fWorkflow').value   = document.getElementById('workflowSelect').value;
  document.getElementById('fDate').value       = document.getElementById('datePrepInput').value;
  document.getElementById('fNotes').value      = document.getElementById('notesInput').value;
  document.getElementById('fPlacements').value = JSON.stringify(placements);
  document.getElementById('fBatchNamePrefix').value = document.getElementById('batchNameInput').value.trim();
  document.getElementById('fRackId').value     = _rackId;
  document.getElementById('fRackSlot').value   = _rackSlot;
  document.getElementById('batchForm').submit();
}

// UTILITIES
function _getCookie(name) {
  const val   = `; ${document.cookie}`;
  const parts = val.split(`; ${name}=`);
  if (parts.length === 2) return parts.pop().split(';').shift();
  return '';
}

['locationModal', 'confirmModal'].forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener('click', function(e) {
    if (e.target === this) this.style.display = 'none';
  });
});