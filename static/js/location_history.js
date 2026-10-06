document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((trigger) => {
    new bootstrap.Tooltip(trigger);
});

document.querySelectorAll('[data-date-picker-trigger]').forEach((button) => {
    // Open the hidden native date picker from the calendar button.
    button.addEventListener('click', () => {
        const dateInput = button.closest('[data-history-log-card]')
            .querySelector('[data-date-picker-input]');
        if (typeof dateInput.showPicker === 'function') {
            dateInput.showPicker();
        } else {
            dateInput.focus();
            dateInput.click();
        }
    });
});

document.querySelectorAll('[data-date-picker-input]').forEach((dateInput) => {
    // Keep the form date and card content in sync with the selected date.
    // (i.e. showing the form, or showing today's record values)
    const card = dateInput.closest('[data-history-log-card]');
    const dateValue = card.querySelector('[data-log-date-value]');
    const dateLabel = card.querySelector('[data-log-date-label]');
    const dateIcon = card.querySelector('[data-log-date-icon]');
    const entryPanel = card.querySelector('[data-log-entry-panel]');
    const todayPanel = card.querySelector('[data-today-log-panel]');
    const today = card.dataset.today;
    const hasTodayLog = card.dataset.hasTodayLog === 'true';

    dateInput.dataset.lastValidDate = dateInput.value;
    dateInput.addEventListener('change', () => {
        if (!dateInput.value) {
            // Clearing the picker should leave its last valid date selected.
            dateInput.value = dateInput.dataset.lastValidDate;
            return;
        }

        dateInput.dataset.lastValidDate = dateInput.value;
        dateValue.value = dateInput.value;
        const selectedDate = new Date(`${dateInput.value}T00:00:00`);
        const formattedDate = new Intl.DateTimeFormat('en-US', {
            month: 'short',
            day: 'numeric',
            year: 'numeric'
        }).format(selectedDate);
        const isToday = dateInput.value === today;

        dateLabel.textContent = isToday
            ? `${hasTodayLog ? 'Today' : 'Log Today'} — ${formattedDate}`
            : `Log for — ${formattedDate}`;
        dateIcon.classList.toggle('fa-check-circle', isToday && hasTodayLog);
        dateIcon.classList.toggle('fa-plus-circle', !isToday || !hasTodayLog);
        dateIcon.style.color = isToday && hasTodayLog ? 'var(--success)' : '';

        if (hasTodayLog) {
            entryPanel.hidden = isToday;
            todayPanel.hidden = !isToday;
        }
    });
});