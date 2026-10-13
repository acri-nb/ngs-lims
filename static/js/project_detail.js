(() => {
  // Handling inline project name editting
  const editor = document.getElementById('projectNameEditor');
  if (!editor) return;

  const display = document.getElementById('projectNameDisplay');
  const nameText = document.getElementById('projectNameText');
  const controls = document.getElementById('projectNameControls');
  const input = document.getElementById('projectNameInput');
  const saveButton = document.getElementById('saveProjectName');
  const cancelButton = document.getElementById('cancelProjectName');
  const breadcrumb = document.getElementById('projectNameBreadcrumb');
  const csrfInput = editor.querySelector('[name="csrfmiddlewaretoken"]');
  function closeEditor() {
    controls.classList.add('d-none');
    controls.classList.remove('d-inline-flex');
    display.classList.remove('d-none');
    display.classList.add('d-inline-flex');
    input.value = nameText.textContent;
  }

  function openEditor() {
    input.value = nameText.textContent;
    input.disabled = false;
    display.classList.add('d-none');
    display.classList.remove('d-inline-flex');
    controls.classList.remove('d-none');
    controls.classList.add('d-inline-flex');
    input.focus();
    input.select();
  }

  async function saveName() {
    const projectName = input.value.trim();
    if (!projectName) {
      showToast('Project name cannot be empty.', 'error');
      input.focus();
      return;
    }

    saveButton.disabled = true;
    cancelButton.disabled = true;
    input.disabled = true;
    try {
      const response = await fetch(editor.dataset.url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8',
          'X-CSRFToken': csrfInput.value,
        },
        body: new URLSearchParams({ project_name: projectName }),
      });
      let data;
      try {
        data = await response.json();
      } catch {
        showToast(`Could not save project name (HTTP ${response.status}).`, 'error');
        return;
      }
      if (!response.ok || !data.ok) {
        showToast(data.error || `Could not save project name (HTTP ${response.status}).`, 'error');
        return;
      }

      nameText.textContent = data.project_name;
      breadcrumb.textContent = data.project_name;
      document.title = `${data.project_name} | NGS-LIMS`;
      closeEditor();
    } catch (error) {
      showToast(error.message || 'Unable to save project name. Please try again.', 'error');
    } finally {
      saveButton.disabled = false;
      cancelButton.disabled = false;
      input.disabled = false;
    }
  }

  display.addEventListener('click', openEditor);
  cancelButton.addEventListener('click', closeEditor);
  saveButton.addEventListener('click', saveName);
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      saveName();
    } else if (event.key === 'Escape') {
      closeEditor();
    }
  });
})();
