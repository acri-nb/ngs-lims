(() => {
  let batchPreviewSamples = [];
  const sheetSelect = document.getElementById('sheetSelect');
  const dateInput = document.getElementById('runDate');
  const batchNameInput = document.getElementById('batchName');
  const batchSearch = document.getElementById('batchSearch');
  const batchChecks = [...document.querySelectorAll('.source-batch-check')];
  const batchOptions = [...document.querySelectorAll('.source-batch-option')];
  const previewBody = document.getElementById('samplePreviewBody');
  const countBadge = document.getElementById('sampleCountBadge');
  const udiConflictWarning = document.getElementById('udiConflictWarning');
  const limitWarning = document.getElementById('sampleLimitWarning');
  const submitButton = document.getElementById('createBatchBtn');
  const noBatchMatches = document.getElementById('noBatchMatches');
  const sampleSortCollator = new Intl.Collator(undefined, {
    numeric: true,
    sensitivity: 'base',
  });
  const wellPositionPattern = /^([A-Za-z]+)(\d+)$/;

  function compareWellPositions(left, right) {
    const leftMatch = (left || '').match(wellPositionPattern);
    const rightMatch = (right || '').match(wellPositionPattern);
    if (!leftMatch || !rightMatch) {
      return sampleSortCollator.compare(left || '', right || '');
    }

    return Number(leftMatch[2]) - Number(rightMatch[2])
      || sampleSortCollator.compare(leftMatch[1], rightMatch[1]);
  }

  function filterBatches() {
    const query = batchSearch.value.trim().toLowerCase();
    let visible = 0;
    batchOptions.forEach(option => {
      const matches = option.dataset.search.includes(query);
      option.hidden = !matches;
      if (!option.hidden) visible++;
    });
    noBatchMatches.classList.toggle('d-none', visible > 0);
    updatePreview();
  }

  async function loadBatchPreviews() {
    console.log('Loading batch previews...');
    batchPreviewSamples = [];
    try {
      let previewURL = new URL(BATCH_PREVIEW_URL, window.location.origin);
      const params = new URLSearchParams();
      batchChecks.filter(input => input.checked).map(input => params.append("batch_ids",input.value));

      const response = await fetch(previewURL + '?' + params.toString(), {
        method: 'GET',
        headers: {
          'Content-Type': 'application/json',
        },
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      Object.assign(batchPreviewSamples, data.previews);
    } catch (error) {
      console.error('Error loading batch previews:', error);
    } finally {
      updatePreview();
    }
  }

  function selectedSamples() {
    return batchPreviewSamples.sort((a, b) =>
      sampleSortCollator.compare(a.plate_set || '', b.plate_set || '')
      || compareWellPositions(a.well, b.well)
    );
  }

  function flagIndexPlateSetConflicts(arr) {
    const counts = new Map();

    // First pass: count occurrences of each index, plateset and well position
    for (const item of arr) {
      const key = item.udi_number;
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    const conflicts = new Set();
    // Second pass: map elements and attach a conflict flag
    arr.map(item => {
      const key = item.udi_number;
      if (counts.get(key) > 1) {
        item.hasConflict = true;
        conflicts.add(item);
      }
    });
    return conflicts;
  }

  function updatePreview() {
    const samples = selectedSamples();
    let udiConflicts = new Set();

    const selectedTypes = new Set(
      batchChecks.filter(input => input.checked).map(input => input.dataset.type)
    );
    const selectedType = selectedTypes.values().next().value;
    const selectedIndexKits = new Set(
      batchChecks.filter(input => input.checked).map(input => input.dataset.indexKitId)
    );
    const selectedIndexKit = selectedIndexKits.values().next().value;
    batchChecks.forEach(input => {
      const incompatible = !input.dataset.indexKitId
        || (selectedType && input.dataset.type !== selectedType)
        || (selectedIndexKit && input.dataset.indexKitId !== selectedIndexKit);
      input.disabled = Boolean(incompatible && !input.checked);
      input.closest('.source-batch-option').classList.toggle(
        'opacity-50',
        Boolean(incompatible)
      );
    });
    previewBody.replaceChildren();
    udiConflictWarning.classList.add('d-none');
    limitWarning.classList.add('d-none');
    countBadge.textContent = `${samples.length} / 96`;
    countBadge.classList.toggle('text-bg-danger', samples.length > 96);
    countBadge.classList.toggle('text-bg-secondary', samples.length <= 96);

    if (!samples.length) {
      const empty = document.createElement('tr');
      const cell = document.createElement('td');
      cell.colSpan = 4;
      cell.className = 'text-muted text-center py-4';
      cell.textContent = 'Select source Library Prep batches.';
      empty.append(cell);
      previewBody.append(empty);
    } else {
      udiConflicts = flagIndexPlateSetConflicts(samples);

      samples.forEach((sample, index) => {
        const tr = document.createElement('tr');
        tr.dataset.sampleIndex = index;
        [sample.name, sample.batch, sample.plate_set || '—', sample.well || '—'].forEach(value => {
          const td = document.createElement('td');
          td.classList.toggle('udi-conflict-highlight', Boolean(sample.hasConflict));
          td.textContent = value;
          tr.append(td);
        });
        previewBody.append(tr);
      });
    }

    if (udiConflicts.size) {
      udiConflictWarning.textContent = `UDI conflicts found in selected batches.`;
      udiConflictWarning.classList.remove('d-none');
      // Focus first conflicting sample with class udi-conflict-highlight in the preview table
      const firstConflictRow = previewBody.querySelector('.udi-conflict-highlight');
      if (firstConflictRow) {
        firstConflictRow.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }

    if (samples.length > 96) {
      limitWarning.textContent = 'A dilution sheet can contain at most 96 samples.';
      limitWarning.classList.remove('d-none');
    }

    validateForm();
  }

  function validateForm() {
    const hasBatchName = Boolean(batchNameInput.value.trim());
    const hasSheetSelected = Boolean(sheetSelect.value);
    const hasDateSelected = Boolean(dateInput.value);
    const hasBatches = batchChecks.some(input => input.checked);
    const samples = selectedSamples();
    const selectedTypes = new Set(
      batchChecks.filter(input => input.checked).map(input => input.dataset.type)
    );

    submitButton.disabled = 
      !hasBatchName || !hasSheetSelected || !hasDateSelected || !hasBatches 
      || selectedTypes.size > 1;
  }

  function handleCreateFormSubmit(event) {
    updatePreview();
    if (submitButton.disabled) {
      event.preventDefault();
    }
    if (!batchNameInput.value.trim()) {
      batchNameInput.classList.add('is-invalid');
      batchNameInput.focus();
      showToast('Batch Name is required', 'error');
      return;
    }
  }

  sheetSelect.addEventListener('change', validateForm);
  dateInput.addEventListener('change', validateForm);
  batchNameInput.addEventListener('input', validateForm);
  batchSearch.addEventListener('input', filterBatches);
  batchChecks.forEach(input => input.addEventListener('change', loadBatchPreviews));

  document.getElementById('dilutionCreateForm').addEventListener('submit', handleCreateFormSubmit);

  filterBatches();
})();
