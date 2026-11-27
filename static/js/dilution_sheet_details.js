(() => {
  const form = document.getElementById('dilutionSheetForm');
  if (!form) return;

  const table = document.getElementById('dilutionTable');
  const header = document.getElementById('dilutionHeaders');
  const rowCheckboxes = [...document.querySelectorAll('.dilution-row-select')];
  const selectedCount = document.getElementById('selectedRowCount');
  let lastSelectedIndex = null;
  let debounceTimer = null;
  let latestRequest = 0;

  function selectedCheckboxes() {
    return rowCheckboxes.filter(checkbox => checkbox.checked);
  }

  function updateSelection() {
    const selected = selectedCheckboxes();
    selectedCount.textContent = selected.length;
    const hasSelection = selected.length > 0;
    const selectAll = header.querySelector('.dilution-select-all');
    if (selectAll) {
      selectAll.checked = rowCheckboxes.length > 0 && selected.length === rowCheckboxes.length;
      selectAll.indeterminate = selected.length > 0 && selected.length < rowCheckboxes.length;
      selectAll.disabled = rowCheckboxes.length === 0;
    }
    rowCheckboxes.forEach(checkbox => {
      const row = checkbox.closest('tr');
      row.classList.toggle('dilution-row-selected', checkbox.checked);
      row.querySelectorAll('.dilution-input').forEach(input => {
        input.disabled = hasSelection && !checkbox.checked;
      });
    });
  }

  rowCheckboxes.forEach((checkbox, index) => {
    checkbox.addEventListener('click', event => {
      const desired = checkbox.checked;
      if (event.shiftKey && lastSelectedIndex !== null) {
        const start = Math.min(index, lastSelectedIndex);
        const end = Math.max(index, lastSelectedIndex);
        rowCheckboxes.forEach((input, rowIndex) => {
          if (rowIndex >= start && rowIndex <= end) input.checked = desired;
        });
      } else {
        lastSelectedIndex = index;
      }
      updateSelection();
    });
  });

  header.addEventListener('change', event => {
    if (!event.target.matches('.dilution-select-all')) return;
    rowCheckboxes.forEach(checkbox => {
      checkbox.checked = event.target.checked;
    });
    lastSelectedIndex = null;
    updateSelection();
  });
  updateSelection();

  function applyValueToSelectedRows(input) {
    const sourceRow = input.closest('tr');
    if (!sourceRow.querySelector('.dilution-row-select')?.checked) return;
    const field = input.dataset.field;
    selectedCheckboxes().forEach(checkbox => {
      const row = checkbox.closest('tr');
      if (row === sourceRow) return;
      const target = row.querySelector(`.dilution-input[data-field="${CSS.escape(field)}"]`);
      if (target) target.value = input.value;
    });
  }

  function currentPayload() {
    const settings = {};
    document.querySelectorAll('.dilution-setting').forEach(input => {
      settings[input.dataset.setting] = input.value;
    });
    const rows = {};
    table.querySelectorAll('tbody tr[data-row-id]').forEach(row => {
      const values = {};
      row.querySelectorAll('.dilution-input').forEach(input => {
        values[input.dataset.field] = input.value;
      });
      rows[row.dataset.rowId] = values;
    });
    return { settings, rows };
  }

  function renderHeaderRows(headerRows) {
    header.replaceChildren();
    headerRows.forEach((row, rowIndex) => {
      const tr = document.createElement('tr');
      if (rowIndex === 0) {
        const select = document.createElement('th');
        select.rowSpan = headerRows.length;
        select.className = 'selection-header text-center';
        const checkbox = document.createElement('input');
        checkbox.type = 'checkbox';
        checkbox.className = 'form-check-input dilution-select-all';
        checkbox.setAttribute('aria-label', 'Select all rows');
        select.append(checkbox);
        tr.append(select);
      }
      row.forEach(item => {
        const th = document.createElement('th');
        th.textContent = item.label;
        th.colSpan = item.colspan;
        th.rowSpan = item.rowspan;
        tr.append(th);
      });
      header.append(tr);
    });
  }

  async function recalculate() {
    console.log('Recalculating dilution sheet...');
    const requestId = ++latestRequest;
    const token = form.querySelector('[name=csrfmiddlewaretoken]').value;
    try {
      const response = await fetch(form.dataset.recalculateUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': token,
        },
        body: JSON.stringify(currentPayload()),
      });
      const data = await response.json();
      if (requestId !== latestRequest) return;
      if (!response.ok || !data.ok) throw new Error(data.error || `HTTP ${response.status}`);
      renderHeaderRows(data.header_rows);
      Object.entries(data.rows).forEach(([id, result]) => {
        const row = table.querySelector(`tbody tr[data-row-id="${CSS.escape(id)}"]`);
        if (!row) return;
        Object.entries(result.values).forEach(([key, value]) => {
          const cell = row.querySelector(`td[data-field="${CSS.escape(key)}"]`);
          if (!cell || cell.querySelector('input,select')) return;
          const output = cell.querySelector('.dilution-value');
          if (output) output.textContent = value === null || value === '' ? '—' : value;
        });
        const missing = row.querySelector('.index-missing');
        if (missing) missing.classList.toggle('d-none', Boolean(result.index));
      });
    } catch (error) {
      if (requestId !== latestRequest) return;
    }
  }

  function scheduleRecalculation() {
    window.clearTimeout(debounceTimer);
    debounceTimer = window.setTimeout(recalculate, 250);
  }

  async function refreshSheetSamples() {
    // Reload page until we have more graceful reloading of spreadsheet rows
    window.location.reload();
  }

  function autoCollapsedBatchCards() {
    // If more than 1 source batch, collapse all the batch cards by default
    const batchCards = document.querySelectorAll('.source-batch-card');
    if (batchCards.length > 1) {
      batchCards.forEach(card => {
        const header = card.querySelector('.card-header');
        const body = card.querySelector('.card-body');
        if (header) {
          header.classList.add('collapsed');
          body.classList.remove('show');
        }
      });
    }
  }

  form.addEventListener('input', event => {
    if (event.target.matches('.dilution-input')) applyValueToSelectedRows(event.target);
    if (event.target.matches('.dilution-setting,.dilution-input')) scheduleRecalculation();
  });
  form.addEventListener('change', event => {
    if (event.target.matches('.dilution-input')) applyValueToSelectedRows(event.target);
    if (event.target.matches('.dilution-setting,.dilution-input')) scheduleRecalculation();
  });
  form.addEventListener('keydown', event => {
    if (event.key === 'Enter' && event.target.matches('input:not([type="checkbox"])')) {
      event.preventDefault();
    }
  });
  form.addEventListener('submit', () => {
    table.querySelectorAll('.dilution-input').forEach(input => {
      input.disabled = false;
    });
  });

  document.addEventListener("dilution-plate-updated", (event) => {
    refreshSheetSamples();
  });
  autoCollapsedBatchCards();
})();
