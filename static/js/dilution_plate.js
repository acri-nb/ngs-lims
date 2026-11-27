(() => {
  const card = document.getElementById('dilutionPlateCard');
  if (!card) return;

  const sourceWells = [...card.querySelectorAll('.source-plate-well')];
  const dilutionPlateWells = [...card.querySelectorAll('.dilution-plate-well')];
  const feedback = document.getElementById('dilutionPlateFeedback');
  const selectionCount = document.getElementById('dilutionPlateSelectionCount');
  const csrfToken = document.querySelector('#dilutionSheetForm [name=csrfmiddlewaretoken]')?.value;
  let selectedBatch = null;
  let lastSelected = null;
  let lastSelectedDilutionPlateWell = null;
  let suppressClickUntil = 0;
  let dragPayload = null;

  function selectedWells() {
    return sourceWells.filter(well => well.classList.contains('well-selected'));
  }

  function selectedDilutionPlateWells() {
    return dilutionPlateWells.filter(well =>
      well.classList.contains('well-selected') && well.dataset.rowId,
    );
  }

  function updateSelectionCount() {
    const count = selectedWells().length || selectedDilutionPlateWells().length;
    selectionCount.textContent = `${count} selected`;
  }

  function clearSourceSelection() {
    sourceWells.forEach(well => well.classList.remove('well-selected'));
    selectedBatch = null;
    lastSelected = null;
  }

  function clearDilutionPlateSelection() {
    dilutionPlateWells.forEach(well => well.classList.remove('well-selected'));
    lastSelectedDilutionPlateWell = null;
  }

  function clearSelection() {
    clearSourceSelection();
    clearDilutionPlateSelection();
    updateSelectionCount();
  }

  function coordinates(position) {
    return {
      row: position.charCodeAt(0) - 65,
      column: Number(position.slice(1)) - 1,
    };
  }

  function selectRectangle(start, end, selected) {
    const first = coordinates(start.dataset.position);
    const last = coordinates(end.dataset.position);
    sourceWells.forEach(well => {
      if (well.dataset.sourceBatch !== end.dataset.sourceBatch) return;
      const position = coordinates(well.dataset.position);
      if (
        position.row >= Math.min(first.row, last.row)
        && position.row <= Math.max(first.row, last.row)
        && position.column >= Math.min(first.column, last.column)
        && position.column <= Math.max(first.column, last.column)
      ) {
        well.classList.toggle('well-selected', selected);
      }
    });
  }

  function handleSourceWellClick(event) {
    const well = event.currentTarget;
    const batchId = well.dataset.sourceBatch;
    if (Date.now() < suppressClickUntil) {
      suppressClickUntil = 0;
      return;
    }

    const desired = !well.classList.contains('well-selected');
    if (selectedBatch !== batchId) {
      clearDilutionPlateSelection();
      sourceWells.forEach(sourceWell => sourceWell.classList.remove('well-selected'));
      selectedBatch = batchId;
    }
    if (event.shiftKey && lastSelected?.dataset.sourceBatch === batchId) {
      selectRectangle(lastSelected, well, desired);
    } else {
      well.classList.toggle('well-selected', desired);
    }
    if (selectedWells().length === 0) selectedBatch = null;
    lastSelected = well;
    updateSelectionCount();
  }

  function handleSourceDragStart(event) {
    const well = event.currentTarget;
    if (!well.classList.contains('well-selected')) {
      clearDilutionPlateSelection();
      sourceWells.forEach(sourceWell => sourceWell.classList.remove('well-selected'));
      selectedBatch = well.dataset.sourceBatch;
      well.classList.add('well-selected');
      updateSelectionCount();
    }
    document.body.classList.add('dilution-dragging');
    dragPayload = {
      action: 'assign',
      sourceBatchId: selectedBatch,
      sampleIds: selectedWells().map(selectedWell => selectedWell.dataset.sampleId),
    };
    event.dataTransfer.effectAllowed = 'copy';
    event.dataTransfer.setData('text/plain', well.dataset.sampleId);
  }

  function handleDragEnd() {
    suppressClickUntil = Date.now() + 100;
    document.body.classList.remove('dilution-dragging');
    dragPayload = null;
  }

  function registerSourceWellHandlers(well) {
    well.draggable = true;
    well.addEventListener('click', handleSourceWellClick);
    well.addEventListener('dragstart', handleSourceDragStart);
    well.addEventListener('dragend', handleDragEnd);
  }

  function showFeedback(message, success) {
    feedback.textContent = message;
    feedback.classList.toggle('alert-success', success);
    feedback.classList.toggle('alert-danger', !success);
    feedback.classList.remove('d-none');
  }

  function ensureRemoveButton(well) {
    let removeButton = well.parentElement.querySelector('.dilution-plate-well-remove');
    if (!removeButton) {
      removeButton = document.createElement('button');
      removeButton.type = 'button';
      removeButton.className = 'dilution-plate-well-remove';
      removeButton.setAttribute('aria-label', `Remove sample from ${well.dataset.position}`);
      removeButton.title = `Remove sample from ${well.dataset.position}`;
      removeButton.innerHTML = '<i class="fas fa-times"></i>';
      well.parentElement.append(removeButton);
    }
    return removeButton;
  }

  function setDilutionPlateWellOccupied(well, rowId, sampleName) {
    well.classList.add('well-occupied');
    well.classList.remove('well-empty');
    well.dataset.rowId = rowId;
    well.dataset.sampleName = sampleName;
    well.draggable = true;
    well.querySelector('.dilution-plate-well-label').textContent = sampleName;
    well.title = `${well.dataset.position}: ${sampleName}`;
    ensureRemoveButton(well);
  }

  function setDilutionPlateWellEmpty(well) {
    well.classList.remove('well-occupied', 'well-selected');
    well.classList.add('well-empty');
    delete well.dataset.rowId;
    delete well.dataset.sampleName;
    well.draggable = false;
    well.querySelector('.dilution-plate-well-label').textContent = well.dataset.position;
    well.title = well.dataset.position;
    well.parentElement.querySelector('.dilution-plate-well-remove')?.remove();
  }

  async function updatePlateSample(action, rowIds, dilutionPlateWell = null) {
    const response = await fetch(card.dataset.updateUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify({
        action,
        row_ids: Array.isArray(rowIds) ? rowIds : [rowIds],
        dilution_plate_well: dilutionPlateWell?.dataset.position,
      }),
    });
    const data = await response.json();
    if (!response.ok || !data.ok) {
      throw new Error(data.error || `Could not update plate (HTTP ${response.status}).`);
    }
    dilutionPlateUpdated();
    return data;
  }

  function dilutionPlateUpdated() {
    const event = new CustomEvent("dilution-plate-updated", {});
    document.dispatchEvent(event);
}

  async function assignSelection(dilutionPlateWell) {
    const selected = selectedWells();
    if (selected.length === 0 || !selectedBatch) return;
    const response = await fetch(card.dataset.assignUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrfToken,
      },
      body: JSON.stringify({
        source_batch_id: selectedBatch,
        sample_ids: selected.map(well => well.dataset.sampleId),
        dilution_plate_well: dilutionPlateWell.dataset.position,
      }),
    });
    const data = await response.json();
    if (!response.ok || !data.ok) {
      showFeedback(data.error || `Could not assign samples (HTTP ${response.status}).`, false);
      return;
    }

    selected.forEach(sourceWell => {
      const position = data.assignments[sourceWell.dataset.sampleId];
      const target = dilutionPlateWells.find(well => well.dataset.position === position);
      if (!target) return;
      setDilutionPlateWellOccupied(
        target,
        data.row_ids[sourceWell.dataset.sampleId],
        sourceWell.dataset.sampleName,
      );
    });
    data.cleared_positions.forEach(position => {
      const target = dilutionPlateWells.find(well => well.dataset.position === position);
      if (!target) return;
      if (!data.assignments || !Object.values(data.assignments).includes(position)) {
        setDilutionPlateWellEmpty(target);
      }
    });
    clearSelection();
    showFeedback('Samples assigned to the dilution plate.', true);
    validateDilutionPlate();
    dilutionPlateUpdated();
  }

  function handleDilutionPlatenWellClick(event) {
    const well = event.currentTarget;
    if (Date.now() < suppressClickUntil) {
      suppressClickUntil = 0;
      return;
    }
    if (!well.classList.contains('well-occupied')) return;

    const desired = !well.classList.contains('well-selected');
    if (desired) clearSourceSelection();
    if (event.shiftKey && lastSelectedDilutionPlateWell) {
      const first = coordinates(lastSelectedDilutionPlateWell.dataset.position);
      const last = coordinates(well.dataset.position);
      dilutionPlateWells.forEach(other => {
        if (!other.classList.contains('well-occupied')) return;
        const position = coordinates(other.dataset.position);
        if (
          position.row >= Math.min(first.row, last.row)
          && position.row <= Math.max(first.row, last.row)
          && position.column >= Math.min(first.column, last.column)
          && position.column <= Math.max(first.column, last.column)
        ) {
          other.classList.toggle('well-selected', desired);
        }
      });
    } else {
      well.classList.toggle('well-selected', desired);
    }
    lastSelectedDilutionPlateWell = well;
    updateSelectionCount();
  }

  function handleDilutionPlateWellDragStart(event) {
    const well = event.currentTarget;
    if (!well.dataset.rowId) return;
    if (!well.classList.contains('well-selected')) {
      clearSelection();
      well.classList.add('well-selected');
      lastSelectedDilutionPlateWell = well;
    }
    const selectedRows = selectedDilutionPlateWells();
    document.body.classList.add('dilution-dragging');
    dragPayload = {
      action: 'move',
      rowIds: selectedRows.map(selectedWell => selectedWell.dataset.rowId),
    };
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', well.dataset.rowId);
    updateSelectionCount();
  }

  function registerDilutionPlatenWellHandlers(well) {
    well.addEventListener('click', handleDilutionPlatenWellClick);
    well.addEventListener('dragstart', handleDilutionPlateWellDragStart);
    well.addEventListener('dragend', handleDragEnd);
  }

  function handleCardClick(event) {
    const removeButton = event.target.closest('.dilution-plate-well-remove');
    if (removeButton) removeDilutionPlateWellSample(event, removeButton);
  }

  function flagIndexPlateSetConflicts(arr) {
    const counts = new Map();

    // First pass: count occurrences of each index, plateset and well position
    arr.filter(item => item.udi_number).forEach(item => {
      const key = item.udi_number;
      counts.set(key, (counts.get(key) || 0) + 1);
    });

    const conflicts = [];
    // Second pass: map elements and attach a conflict flag
    arr.map(item => {
      const key = item.udi_number;
      if (counts.get(key) > 1) {
        item.hasConflict = true;
        conflicts.push(item);
      }
    });
    return conflicts;
  }

  function validateDilutionPlate() {
    // Check the sample currently in the plate to see if there are any UDI conflicts (same way as the dilution_sheet_create.js function does), and show warning to the user if so.
    const items = dilutionPlateWells.map(well => {
      return {
        udi_number: well.dataset.udiNumber,
        plate_set: well.dataset.plateSet,
        well: well.dataset.position,
        sample_name: well.dataset.sampleName,
      };
    });
    const conflicts = flagIndexPlateSetConflicts(items);
    console.log('UDI conflicts in dilution plate:', conflicts);
    if (conflicts.length > 0) {
      // Highlight the dilution plate wells that have conflicts, and show the udi conflict warning message.
      dilutionPlateWells.forEach(well => {
        well.classList.toggle('udi-conflict-highlight', conflicts.some(conflict => conflict.well === well.dataset.position));
      });
      const udiConflictWarning = document.getElementById('dilutionPlateUdiConflictWarning');
      if (udiConflictWarning) udiConflictWarning.classList.remove('d-none');
    } else {
      // Remove any existing conflict highlights and hide the warning message.
      dilutionPlateWells.forEach(well => {
        well.classList.remove('udi-conflict-highlight');
      });
      const udiConflictWarning = document.getElementById('dilutionPlateUdiConflictWarning');
      if (udiConflictWarning) udiConflictWarning.classList.add('d-none');
    }
  }

  async function removeDilutionPlateWellSample(event, removeButton) {
    event.preventDefault();
    event.stopPropagation();
    const well = removeButton.parentElement.querySelector('.dilution-plate-well');
    if (!well?.dataset.rowId) return;
    try {
      const data = await updatePlateSample('remove', [well.dataset.rowId]);
      setDilutionPlateWellEmpty(well);
      validateDilutionPlate();
      updateSelectionCount();
      showFeedback(`Sample removed from ${data.cleared_position}.`, true);
    } catch (error) {
      showFeedback(error.message || 'Could not remove sample from the dilution plate.', false);
    }
  }

  function handleCardDragOver(event) {
    if (!event.target.closest('.dilution-plate-well-cell') || !dragPayload) return;
    event.preventDefault();
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = dragPayload.action === 'move' ? 'move' : 'copy';
    }
  }

  function getDropWell(target) {
    const well = target.closest('.dilution-plate-well-cell');
    return well?.querySelector('.dilution-plate-well')
      || target.closest('.dilution-plate-well');
  }

  function clearDragState() {
    dragPayload = null;
    document.body.classList.remove('dilution-dragging');
  }

  async function handleCardDrop(event) {
    const droppedPayload = dragPayload;
    const well = getDropWell(event.target);
    event.preventDefault();
    if (!well || !event.target.closest('.dilution-plate-panel')) {
      clearDragState();
      return;
    }
    if (!droppedPayload) return;

    try {
      if (droppedPayload.action === 'move') {
        await moveDilutionPlateWellSamples(droppedPayload, well);
      } else if (droppedPayload.action === 'assign') {
        await assignSelection(well);
      }
    } catch (error) {
      showFeedback(error.message || 'Could not assign samples to the dilution plate.', false);
    } finally {
      if (dragPayload === droppedPayload) clearDragState();
    }
  }

  async function moveDilutionPlateWellSamples(payload, well) {
    const data = await updatePlateSample('move', payload.rowIds, well);
    const movedIds = new Set(payload.rowIds);
    dilutionPlateWells.forEach(sourceWell => {
      if (movedIds.has(sourceWell.dataset.rowId)) setDilutionPlateWellEmpty(sourceWell);
    });
    Object.entries(data.assignments).forEach(([rowId, position]) => {
      const targetWell = dilutionPlateWells.find(item => item.dataset.position === position);
      if (targetWell) setDilutionPlateWellOccupied(targetWell, rowId, data.samples[rowId]);
    });
    clearSelection();
    validateDilutionPlate();
    showFeedback('Selected samples moved to the dilution plate.', true);
  }

  function setupLocationPicker(locationLink, locationModal) {
    const racksContainer = document.getElementById('dilutionLocationRacks');
    const locationStatus = document.getElementById('dilutionLocationStatus');
    const saveLocationButton = document.getElementById('dilutionLocationSave');
    const cancelButton = document.getElementById('dilutionLocationCancel');
    const racksById = new Map();
    let selectedRack = null;
    let selectedSlot = null;

    function setLocationStatus(message, isError = false) {
      locationStatus.textContent = message;
      locationStatus.classList.toggle('text-danger', isError);
      locationStatus.classList.toggle('text-muted', !isError);
    }

    function selectRackSlot(button) {
      racksContainer.querySelectorAll('.dilution-location-slot').forEach(slotButton => {
        slotButton.classList.remove('well-selected');
      });
      button.classList.add('well-selected');
      selectedRack = racksById.get(button.dataset.rackId);
      selectedSlot = button.dataset.slot;
      saveLocationButton.disabled = false;
      setLocationStatus(`${selectedRack.rack_name} · ${selectedSlot} selected.`);
    }

    function createRackCard(rack, slots) {
      const rackCard = document.createElement('section');
      rackCard.className = 'dilution-location-rack';
      const heading = document.createElement('div');
      heading.className = 'fw-semibold';
      heading.textContent = `${rack.location_name} · ${rack.rack_name}`;
      rackCard.append(heading);

      const slotsContainer = document.createElement('div');
      slotsContainer.className = 'dilution-location-slots';
      slots.forEach(slotInfo => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'dilution-location-slot';
        button.textContent = slotInfo.slot;
        button.dataset.rackId = rack.pk;
        button.dataset.slot = slotInfo.slot;
        button.disabled = slotInfo.occupied
          && String(slotInfo.plate_pk) !== locationLink.dataset.plateId;
        button.title = button.disabled
          ? `Occupied by ${slotInfo.plate_name}`
          : `${rack.rack_name} · ${slotInfo.slot}`;
        slotsContainer.append(button);

        if (
          String(rack.pk) === locationLink.dataset.currentRack
          && slotInfo.slot === locationLink.dataset.currentSlot
        ) {
          selectRackSlot(button);
        }
      });
      rackCard.append(slotsContainer);
      return rackCard;
    }

    async function renderRacks() {
      racksContainer.replaceChildren();
      const response = await fetch(locationLink.dataset.racksUrl);
      const rackData = await response.json();
      if (!response.ok) throw new Error(rackData.error || 'Could not load racks.');
      if (rackData.racks.length === 0) {
        racksContainer.textContent = 'No racks are available.';
        return;
      }

      for (const rack of rackData.racks) {
        racksById.set(String(rack.pk), rack);
        const slotsUrl = locationLink.dataset.slotsUrlTemplate.replace('/0/', `/${rack.pk}/`);
        const slotsResponse = await fetch(slotsUrl);
        const slotsData = await slotsResponse.json();
        if (!slotsResponse.ok) {
          throw new Error(slotsData.error || `Could not load slots for ${rack.rack_name}.`);
        }
        racksContainer.append(createRackCard(rack, slotsData.slots));
      }
    }

    async function handleLocationLinkClick(event) {
      event.preventDefault();
      locationModal.hidden = false;
      saveLocationButton.disabled = true;
      selectedRack = null;
      selectedSlot = null;
      racksById.clear();
      setLocationStatus('');
      racksContainer.textContent = 'Loading racks…';
      try {
        await renderRacks();
      } catch (error) {
        racksContainer.replaceChildren();
        setLocationStatus(error.message, true);
      }
    }

    function handleLocationCancelClick() {
      locationModal.hidden = true;
    }

    function handleLocationModalClick(event) {
      if (event.target === locationModal) locationModal.hidden = true;
    }

    function handleRackSlotClick(event) {
      const button = event.target.closest('.dilution-location-slot');
      if (button && !button.disabled) selectRackSlot(button);
    }

    async function handleSaveLocationClick() {
      if (!selectedRack || !selectedSlot) return;
      saveLocationButton.disabled = true;
      try {
        const response = await fetch(locationLink.dataset.moveUrl, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfToken,
          },
          body: JSON.stringify({ rack_pk: selectedRack.pk, slot: selectedSlot }),
        });
        const data = await response.json();
        if (!response.ok || !data.ok) {
          throw new Error(data.error || `Could not assign location (HTTP ${response.status}).`);
        }
        locationLink.querySelector('.dilution-location-name').textContent = data.location_name;
        let rackLabel = locationLink.parentElement.querySelector('.dilution-rack-location');
        if (!rackLabel) {
          rackLabel = document.createElement('span');
          rackLabel.className = 'dilution-rack-location';
          locationLink.after(rackLabel);
        }
        rackLabel.textContent = ` · ${data.rack_name} [${data.slot}]`;
        locationLink.dataset.currentRack = data.rack_pk;
        locationLink.dataset.currentSlot = data.slot;
        locationModal.hidden = true;
        showFeedback('Dilution plate location assigned.', true);
      } catch (error) {
        setLocationStatus(error.message, true);
        saveLocationButton.disabled = false;
      }
    }

    locationLink.addEventListener('click', handleLocationLinkClick);
    cancelButton.addEventListener('click', handleLocationCancelClick);
    locationModal.addEventListener('click', handleLocationModalClick);
    racksContainer.addEventListener('click', handleRackSlotClick);
    saveLocationButton.addEventListener('click', handleSaveLocationClick);
  }

  sourceWells.forEach(registerSourceWellHandlers);

  dilutionPlateWells.forEach(registerDilutionPlatenWellHandlers);
  card.addEventListener('click', handleCardClick);
  card.addEventListener('dragover', handleCardDragOver);
  card.addEventListener('drop', handleCardDrop);

  const locationLink = document.querySelector('.dilution-location-link');
  const locationModal = document.getElementById('dilutionLocationModal');
  if (locationLink && locationModal) setupLocationPicker(locationLink, locationModal);

  updateSelectionCount();
  validateDilutionPlate();
})();
