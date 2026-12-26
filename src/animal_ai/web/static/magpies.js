let allMagpies = [];
let selectedMagpieId = null;
let comparisonRequestId = 0;

const getJson = async (path) => {
	const response = await fetch(path);
	if (!response.ok) throw new Error(`Request failed: ${response.status}`);
	return response.json();
};

function escapeHtml(value) {
	return String(value ?? '').replace(/[&<>"']/g, (char) => ({
		'&': '&amp;',
		'<': '&lt;',
		'>': '&gt;',
		'"': '&quot;',
		"'": '&#39;'
	}[char]));
}

function magpieLabel(animal) {
	return animal.name || `Magpie #${animal.id}`;
}

function ageDisplay(animal) {
	if (animal.age) return escapeHtml(animal.age);
	if (animal.age_hint) {
		return `${escapeHtml(animal.age_hint.label)} <small>${escapeHtml(animal.age_hint.reason)}</small>`;
	}
	return 'unknown';
}

function recognitionFlagHtml(animal) {
	const flags = Array.isArray(animal.recognition_flags) ? animal.recognition_flags : [];
	if (!flags.length) return '';
	return `<div class="recognition-flags">${flags.map(flag => `<span>${escapeHtml(flag)}</span>`).join('')}</div>`;
}

function filteredMagpies() {
	const query = document.querySelector('#magpie-search').value.trim().toLowerCase();
	if (!query) return allMagpies;
	return allMagpies.filter(animal => {
		const text = `${magpieLabel(animal)} ${animal.id} ${animal.first_seen || ''} ${animal.last_seen || ''}`.toLowerCase();
		return text.includes(query);
	});
}

function renderPicker() {
	const magpies = filteredMagpies();
	const select = document.querySelector('#magpie-select');
	select.innerHTML = magpies.map(animal => {
		const sessions = Number(animal.visit_sessions || animal.visits || 0);
		const detections = Number(animal.detections || animal.visits || 0);
		return `<option value="${animal.id}">${escapeHtml(magpieLabel(animal))} (${sessions} visits, ${detections} detections)</option>`;
	}).join('');
	if (selectedMagpieId && magpies.some(animal => animal.id === selectedMagpieId)) {
		select.value = selectedMagpieId;
	} else if (magpies.length) {
		selectedMagpieId = magpies[0].id;
		select.value = selectedMagpieId;
	}
	const list = document.querySelector('#magpie-list');
	if (!magpies.length) {
		list.innerHTML = '<div class="empty-state">No magpie IDs match that search.</div>';
		return;
	}
	list.innerHTML = magpies.map(animal => {
		const active = animal.id === selectedMagpieId ? ' active' : '';
		const sessions = Number(animal.visit_sessions || animal.visits || 0);
		const detections = Number(animal.detections || animal.visits || 0);
		const thumb = animal.thumb_url ? `<img src="${escapeHtml(animal.thumb_url)}" alt="${escapeHtml(magpieLabel(animal))}">` : '<span></span>';
		return `<button class="magpie-list-item${active}" type="button" data-animal-id="${animal.id}">
			${thumb}
			<b>${escapeHtml(magpieLabel(animal))}</b>
			<small>${sessions} visits - ${detections} detections</small>
			${recognitionFlagHtml(animal)}
		</button>`;
	}).join('');
	list.querySelectorAll('.magpie-list-item').forEach(button => button.onclick = () => {
		selectedMagpieId = Number(button.dataset.animalId);
		renderPicker();
		renderSelectedMagpie();
	});
}

function renderComparisonStartOptions() {
	const select = document.querySelector('#comparison-start');
	const currentValue = select.value;
	const options = allMagpies.slice(0, -1);
	select.innerHTML = options.map((animal, index) => `<option value="${index}">${escapeHtml(magpieLabel(animal))}</option>`).join('');
	if (currentValue && Number(currentValue) < options.length) select.value = currentValue;
}

async function photoStrip(animalId) {
	const photos = await getJson(`/api/animals/${animalId}/recent?limit=10`);
	return photos.map(photo => `
		<a class="compare-photo" href="${escapeHtml(photo.crop_url)}" target="_blank" rel="noopener">
			<img src="${escapeHtml(photo.crop_url)}" alt="Comparison crop">
			<span>f${escapeHtml(photo.frame_number)}</span>
		</a>
	`).join('');
}

async function renderComparisonCards(container, comparisons, requestId, emptyMessage, sourceLabel) {
	if (!comparisons.length) {
		container.innerHTML = `<div class="empty-state">${escapeHtml(emptyMessage)}</div>`;
		return;
	}
	container.innerHTML = comparisons.map((comparison, index) => {
		const score = comparison.score === null || comparison.score === undefined ? '' : `<strong>${Math.round(Number(comparison.score) * 1000) / 10}% match</strong>`;
		return `
			<div class="compare-pair" data-index="${index}">
				<div class="compare-head">
					<h3>${escapeHtml(comparison.left.name)} vs ${escapeHtml(comparison.right.name)}</h3>
					<span>${score || escapeHtml(sourceLabel)}</span>
				</div>
				<div class="compare-columns">
					<div>
						<div class="compare-id-head">
							<b>${escapeHtml(comparison.left.name)}</b>
							<small>${comparison.left.visits} detections</small>
						</div>
						<div class="compare-photos" id="${container.id}-left-${index}">Loading...</div>
					</div>
					<div>
						<div class="compare-id-head">
							<b>${escapeHtml(comparison.right.name)}</b>
							<small>${comparison.right.visits} detections</small>
						</div>
						<div class="compare-photos" id="${container.id}-right-${index}">Loading...</div>
					</div>
				</div>
				<div class="compare-actions">
					<button class="compare-merge-btn" type="button" data-keep-id="${comparison.left.id}" data-merge-id="${comparison.right.id}" data-score="${comparison.score ?? ''}">Merge into ${escapeHtml(comparison.left.name)}</button>
					<button class="compare-merge-btn" type="button" data-keep-id="${comparison.right.id}" data-merge-id="${comparison.left.id}" data-score="${comparison.score ?? ''}">Merge into ${escapeHtml(comparison.right.name)}</button>
					<button class="compare-different-btn" type="button" data-left-id="${comparison.left.id}" data-right-id="${comparison.right.id}">Different birds</button>
				</div>
			</div>
		`;
	}).join('');
	await Promise.all(comparisons.map(async (comparison, index) => {
		const [leftHtml, rightHtml] = await Promise.all([
			photoStrip(comparison.left.id),
			photoStrip(comparison.right.id)
		]);
		if (requestId !== comparisonRequestId) return;
		document.querySelector(`#${container.id}-left-${index}`).innerHTML = leftHtml || '<div class="empty-state">No photos</div>';
		document.querySelector(`#${container.id}-right-${index}`).innerHTML = rightHtml || '<div class="empty-state">No photos</div>';
	}));
	container.querySelectorAll('.compare-merge-btn').forEach(button => button.onclick = async (event) => {
		const keepId = Number(event.currentTarget.dataset.keepId);
		const mergeId = Number(event.currentTarget.dataset.mergeId);
		const score = event.currentTarget.dataset.score;
		if (!confirm(`Merge animal ${mergeId} into ${keepId}?`)) return;
		const response = await fetch('/api/animals/merge', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				keep_animal_id: keepId,
				merge_animal_id: mergeId,
				match_score: score ? Number(score) : null
			})
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to merge these IDs.');
			return;
		}
		alert(`Merged ${body.moved_detections || 0} detection(s).`);
		await init();
	});
	container.querySelectorAll('.compare-different-btn').forEach(button => button.onclick = async (event) => {
		const leftId = Number(event.currentTarget.dataset.leftId);
		const rightId = Number(event.currentTarget.dataset.rightId);
		const response = await fetch('/api/animals/mark-different', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ left_animal_id: leftId, right_animal_id: rightId })
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to save this comparison.');
			return;
		}
		await renderAiMergePredictions();
		await renderComparisons();
	});
}

async function renderAiMergePredictions() {
	const requestId = ++comparisonRequestId;
	const container = document.querySelector('#ai-merge-comparisons');
	container.innerHTML = '<div class="empty-state">Loading predictions...</div>';
	try {
		const comparisons = await getJson('/api/magpies/compare?threshold=0.82&limit=10');
		if (requestId !== comparisonRequestId) return;
		await renderComparisonCards(container, comparisons, requestId, 'No likely AI merge predictions right now.', 'AI predicted merge');
	} catch (error) {
		if (requestId !== comparisonRequestId) return;
		container.innerHTML = `<div class="empty-state">Unable to load AI predictions: ${escapeHtml(error.message)}</div>`;
	}
}

async function renderComparisons() {
	const requestId = ++comparisonRequestId;
	const container = document.querySelector('#magpie-comparisons');
	container.innerHTML = '<div class="empty-state">Loading comparisons...</div>';
	try {
		const start = Number(document.querySelector('#comparison-start').value || 0);
		const comparisons = await getJson(`/api/magpies/sequential-comparisons?start=${start}&limit=10`);
		if (requestId !== comparisonRequestId) return;
		await renderComparisonCards(container, comparisons, requestId, 'No unreviewed sequential magpie pairs from this starting point.', 'Sequential ID review');
	} catch (error) {
		if (requestId !== comparisonRequestId) return;
		container.innerHTML = `<div class="empty-state">Unable to load comparisons: ${escapeHtml(error.message)}</div>`;
	}
}

async function renderSelectedMagpie() {
	const animal = allMagpies.find(item => item.id === selectedMagpieId);
	if (!animal) return;
	const sessions = Number(animal.visit_sessions || animal.visits || 0);
	const detections = Number(animal.detections || animal.visits || 0);
	document.querySelector('#magpie-summary').innerHTML = `
		<div class="magpie-summary-card">
			<div class="compare-head">
				<h2>${escapeHtml(magpieLabel(animal))}</h2>
				<button id="not-magpie" class="compare-different-btn" type="button">Not a magpie</button>
			</div>
			<div class="summary-grid">
				<span>ID <b>${animal.id}</b></span>
		<span>Visits <b>${sessions}</b></span>
		<span>Detections <b>${detections}</b></span>
		<span>Age <b>${ageDisplay(animal)}</b></span>
		<span>Sex <b>${escapeHtml(animal.sex || 'unknown')}</b></span>
				<span>First seen <b>${escapeHtml(animal.first_seen || 'unknown')}</b></span>
				<span>Last seen <b>${escapeHtml(animal.last_seen || 'never')}</b></span>
			</div>
			${recognitionFlagHtml(animal)}
		</div>
	`;
	document.querySelector('#not-magpie').onclick = async () => {
		const speciesName = prompt(`Move ${magpieLabel(animal)} out of Magpie IDs as which species?`, 'Pied Currawong');
		if (!speciesName) return;
		const response = await fetch(`/api/animals/${animal.id}/not-magpie`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ species_name: speciesName })
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to move this bird out of Magpie IDs.');
			return;
		}
		selectedMagpieId = null;
		await init();
	};
	const gallery = document.querySelector('#magpie-gallery');
	gallery.innerHTML = '<div class="empty-state">Loading photos...</div>';
	try {
		const items = await getJson(`/api/animals/${animal.id}/recent?limit=20`);
		if (!items.length) {
			gallery.innerHTML = '<div class="empty-state">No photos for this magpie yet.</div>';
			return;
		}
		gallery.innerHTML = items.map(item => `
			<a class="magpie-photo" href="${escapeHtml(item.crop_url)}" target="_blank" rel="noopener">
				<img src="${escapeHtml(item.crop_url)}" alt="Magpie crop">
				<span>frame ${escapeHtml(item.frame_number)}<br>${escapeHtml(item.created_at || '')}</span>
			</a>
		`).join('');
	} catch (error) {
		gallery.innerHTML = `<div class="empty-state">Unable to load photos: ${escapeHtml(error.message)}</div>`;
	}
}

async function init() {
	const animals = await getJson('/api/animals');
	allMagpies = animals
		.filter(animal => String(animal.species_name || '').toLowerCase() === 'australian magpie')
		.sort((a, b) => String(magpieLabel(a)).localeCompare(String(magpieLabel(b)), undefined, { numeric: true, sensitivity: 'base' }));
	renderComparisonStartOptions();
	renderPicker();
	await renderSelectedMagpie();
	await renderAiMergePredictions();
	await renderComparisons();
}

document.querySelector('#magpie-search').oninput = () => {
	renderPicker();
	renderSelectedMagpie();
};
document.querySelector('#magpie-select').onchange = (event) => {
	selectedMagpieId = Number(event.target.value);
	renderPicker();
	renderSelectedMagpie();
};
document.querySelector('#refresh-ai-merges').onclick = renderAiMergePredictions;
document.querySelector('#refresh-comparisons').onclick = renderComparisons;
document.querySelector('#comparison-start').onchange = renderComparisons;

init().catch(error => {
	document.querySelector('#magpie-summary').innerHTML = `<div class="empty-state">Unable to load magpies: ${escapeHtml(error.message)}</div>`;
});

