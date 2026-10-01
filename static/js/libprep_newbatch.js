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
//   <script>const CHECK_URL = "{% url 'libprep-check-batch' project.pk %}";</script>

// WORKFLOW → show/hide controls box
const workflowSel = document.getElementById('workflowSelect');
const controlsBox = document.getElementById('controlsBox');

workflowSel.addEventListener('change', () => {
  const opt  = workflowSel.options[workflowSel.selectedIndex];
  const type = opt ? opt.dataset.type : '';
  const uses_controls = opt ? opt.dataset.uses_controls.trim().toLowerCase() === 'true' : '';
  console.log('opt:', opt)
  controlsBox.style.display = uses_controls ? '' : 'none';
});

// DRAG SIDEBAR CARD → WELL
function onDragStart(event) {
  const card = event.currentTarget;
  dragMeta = {
    source:     'sidebar',
    sourcePos:  null,
    qcId:       card.dataset.qcId,
    sampleName: card.dataset.sampleName,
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

  if (!workflow.value) {
    showValidationModal('Workflow required', ['Please select a Workflow Type first.']);
    workflow.focus();
    return;
  }

  if (!dt) {
    showValidationModal('Date required', ['Please enter a Date Prepped first.']);
    document.getElementById('datePrepInput').focus();
    return;
  }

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

  if (typeof CHECK_URL === 'undefined') {
    showValidationModal('Configuration error', ['Batch validation could not be started. Please reload the page and try again.']);
    return;
  }

  const params = new URLSearchParams();
  params.append('workflow_type_id', document.getElementById('workflowSelect').value);
  params.append('placements',       JSON.stringify(placements));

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