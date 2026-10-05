document.querySelectorAll('[data-notes-toggle]').forEach((toggle) => {
	toggle.addEventListener('click', () => {
		const panel = document.getElementById(toggle.getAttribute('aria-controls'));
		if (!panel) return;

		const expanded = toggle.getAttribute('aria-expanded') === 'true';
		toggle.setAttribute('aria-expanded', String(!expanded));
		panel.hidden = expanded;
		toggle.textContent = expanded ? '+ Add Notes' : '− Hide Notes';

		if (!expanded) panel.querySelector('textarea').focus();
	});
});

document.querySelectorAll('[data-temp-log-form]').forEach((form) => {
	const currentInput = form.elements.namedItem('current_temp_c');
	const minInput = form.elements.namedItem('min_temp_c');
	const maxInput = form.elements.namedItem('max_temp_c');
	const temperatureInputs = [currentInput, minInput, maxInput];

	temperatureInputs.forEach((input) => {
		input.addEventListener('input', () => {
			temperatureInputs.forEach((field) => field.setCustomValidity(''));
		});
	});

	form.addEventListener('submit', (event) => {
		temperatureInputs.forEach((input) => input.setCustomValidity(''));

		const current = currentInput.valueAsNumber;
		const minimum = minInput.valueAsNumber;
		const maximum = maxInput.valueAsNumber;

		if (minimum > current) {
			minInput.setCustomValidity('Minimum temperature cannot exceed current temperature.');
		} else if (current > maximum) {
			currentInput.setCustomValidity('Current temperature cannot exceed maximum temperature.');
		} else if (minimum > maximum) {
			minInput.setCustomValidity('Minimum temperature cannot exceed maximum temperature.');
		}

		if (!form.checkValidity()) {
			event.preventDefault();
			form.reportValidity();
		}
	});
});