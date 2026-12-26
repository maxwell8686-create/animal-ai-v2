let animals = [];
let species = [];
let unclassifiedBirds = [];
let selectedAnimalId = null;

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

function animalName(animal) {
	return animal.name || `${animal.species_name || 'Animal'} #${animal.id}`;
}

function ageDisplay(animal) {
	if (animal.age) return escapeHtml(animal.age);
	if (animal.age_hint) return `${escapeHtml(animal.age_hint.label)} <small>${escapeHtml(animal.age_hint.reason)}</small>`;
	return 'unknown';
}

function flagHtml(animal) {
	const flags = Array.isArray(animal.recognition_flags) ? animal.recognition_flags : [];
	if (!flags.length) return '';
	return `<div class="recognition-flags">${flags.map(flag => `<span>${escapeHtml(flag)}</span>`).join('')}</div>`;
}

function filteredAnimals() {
	const query = document.querySelector('#all-animal-search').value.trim().toLowerCase();
	const speciesId = Number(document.querySelector('#all-animal-species').value) || null;
	return animals.filter(animal => {
		if (speciesId && Number(animal.species_id) !== speciesId) return false;
		if (!query) return true;
		const text = `${animalName(animal)} ${animal.species_name || ''} ${animal.id} ${animal.first_seen || ''} ${animal.last_seen || ''} ${animal.age || ''} ${animal.sex || ''}`.toLowerCase();
		return text.includes(query);
	});
}

function sortedAnimals(items) {
	const sort = document.querySelector('#all-animal-sort').value;
	return items.slice().sort((a, b) => {
		if (sort === 'detections') return Number(b.detections || 0) - Number(a.detections || 0);
		if (sort === 'species') return String(a.species_name || '').localeCompare(String(b.species_name || ''), undefined, { sensitivity: 'base' }) || String(animalName(a)).localeCompare(String(animalName(b)), undefined, { numeric: true, sensitivity: 'base' });
		if (sort === 'name') return String(animalName(a)).localeCompare(String(animalName(b)), undefined, { numeric: true, sensitivity: 'base' });
		return new Date(b.last_seen || 0).getTime() - new Date(a.last_seen || 0).getTime();
	});
}

function groupBySpecies(items) {
	const groups = new Map();
	for (const animal of items) {
		const key = animal.species_name || 'Unknown';
		if (!groups.has(key)) groups.set(key, []);
		groups.get(key).push(animal);
	}
	return Array.from(groups.entries()).sort(([left], [right]) => left.localeCompare(right, undefined, { sensitivity: 'base' }));
}

function renderSpeciesFilter() {
	const select = document.querySelector('#all-animal-species');
	const current = select.value;
	const usedSpecies = new Map(animals.map(animal => [Number(animal.species_id), animal.species_name]));
	select.innerHTML = '<option value="">All species</option>' + species
		.filter(item => usedSpecies.has(Number(item.id)))
		.map(item => `<option value="${item.id}">${escapeHtml(item.name)}</option>`)
		.join('');
	select.value = current;
}

function renderBirdTargetSpecies() {
	const select = document.querySelector('#bird-target-species');
	const current = select.value;
	const birdSpecies = species.filter(item => {
		const name = String(item.name || '').toLowerCase();
		return name.includes('owl')
			|| name.includes('frogmouth')
			|| name.includes('bird')
			|| name.includes('magpie')
			|| name.includes('currawong')
			|| name.includes('wattlebird')
			|| name.includes('raven')
			|| name.includes('myna')
			|| name.includes('starling')
			|| name.includes('kookaburra')
			|| name.includes('cockatoo')
			|| name.includes('lorikeet')
			|| name.includes('rosella');
	});
	select.innerHTML = birdSpecies.map(item => `<option value="${item.id}">${escapeHtml(item.name)}</option>`).join('');
	const unknown = birdSpecies.find(item => item.name === 'Unknown Bird');
	select.value = current || (unknown ? unknown.id : birdSpecies[0]?.id || '');
}

function renderUnclassifiedBirds() {
	document.querySelector('#unclassified-count').textContent = `${unclassifiedBirds.length} shown`;
	const container = document.querySelector('#unclassified-birds');
	if (!unclassifiedBirds.length) {
		container.innerHTML = '<div class="empty-state">No unclassified bird crops right now.</div>';
		return;
	}
	container.innerHTML = unclassifiedBirds.map(item => `
		<div class="unclassified-bird-card">
			<a href="${escapeHtml(item.crop_url)}" target="_blank" rel="noopener">
				<img src="${escapeHtml(item.crop_url)}" alt="Unclassified bird crop">
			</a>
			<span>${Math.round(Number(item.confidence || 0) * 100)}% - frame ${escapeHtml(item.frame_number)}</span>
			<button class="label-bird" type="button" data-detection-id="${item.id}">Label selected species</button>
		</div>
	`).join('');
	container.querySelectorAll('.label-bird').forEach(button => {
		button.onclick = async () => {
			const speciesId = Number(document.querySelector('#bird-target-species').value);
			if (!speciesId) return;
			const selectedSpecies = species.find(item => Number(item.id) === speciesId);
			const response = await fetch(`/api/detections/${button.dataset.detectionId}/review`, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({
					accepted: true,
					species_id: speciesId,
					save_reference: true,
					note: `Labelled from All Animals as ${selectedSpecies?.name || speciesId}`
				})
			});
			const body = await response.json().catch(() => ({}));
			if (!response.ok) {
				alert(body.error || 'Unable to label this bird.');
				return;
			}
			button.textContent = 'Labelled';
			button.disabled = true;
			await init();
		};
	});
}

function renderAnimalGroups() {
	const items = sortedAnimals(filteredAnimals());
	document.querySelector('#animal-page-count').textContent = `${items.length} of ${animals.length}`;
	const container = document.querySelector('#all-animal-groups');
	if (!items.length) {
		container.innerHTML = '<div class="empty-state">No tracked animals match this view.</div>';
		return;
	}
	container.innerHTML = groupBySpecies(items).map(([speciesName, group]) => `
		<section class="species-group">
			<div class="panel-subhead">
				<h3>${escapeHtml(speciesName)}</h3>
				<span>${group.length} animal${group.length === 1 ? '' : 's'}</span>
			</div>
			<div class="all-animal-list">
				${group.map(animal => {
		const active = animal.id === selectedAnimalId ? ' active' : '';
		const visits = Number(animal.visit_sessions || animal.visits || 0);
		const detections = Number(animal.detections || animal.visits || 0);
		const thumb = animal.thumb_url ? `<img class="animal-thumb" src="${escapeHtml(animal.thumb_url)}" alt="${escapeHtml(animalName(animal))}">` : '<div class="animal-thumb animal-thumb-empty"></div>';
		return `<button class="animal-list-row${active}" type="button" data-animal-id="${animal.id}">
			${thumb}
			<span>
				<b>${escapeHtml(animalName(animal))}</b>
				<small>${visits} visits - ${detections} detections - age ${ageDisplay(animal)}</small>
				${flagHtml(animal)}
			</span>
		</button>`;
	}).join('')}
			</div>
		</section>
	`).join('');
	container.querySelectorAll('.animal-list-row').forEach(button => {
		button.onclick = () => {
			selectedAnimalId = Number(button.dataset.animalId);
			renderAnimalGroups();
			renderAnimalDetail();
		};
	});
}

async function renderAnimalDetail() {
	const animal = animals.find(item => item.id === selectedAnimalId);
	const detail = document.querySelector('#all-animal-detail');
	const gallery = document.querySelector('#all-animal-gallery');
	if (!animal) {
		detail.innerHTML = '<div class="empty-state">Select an animal to inspect its visits and learning examples.</div>';
		gallery.innerHTML = '';
		return;
	}
	const visits = Number(animal.visit_sessions || animal.visits || 0);
	const detections = Number(animal.detections || animal.visits || 0);
	detail.innerHTML = `
		<div class="magpie-summary-card">
			<h2>${escapeHtml(animalName(animal))}</h2>
			<div class="summary-grid">
				<span>Species <b>${escapeHtml(animal.species_name)}</b></span>
				<span>ID <b>${animal.id}</b></span>
				<span>Visits <b>${visits}</b></span>
				<span>Detections <b>${detections}</b></span>
				<span>Age <b>${ageDisplay(animal)}</b></span>
				<span>Sex <b>${escapeHtml(animal.sex || 'unknown')}</b></span>
				<span>First seen <b>${escapeHtml(animal.first_seen || 'unknown')}</b></span>
				<span>Last seen <b>${escapeHtml(animal.last_seen || 'never')}</b></span>
			</div>
			${flagHtml(animal)}
		</div>
	`;
	gallery.innerHTML = '<div class="empty-state">Loading photos...</div>';
	try {
		const photos = await getJson(`/api/animals/${animal.id}/recent?limit=24`);
		if (!photos.length) {
			gallery.innerHTML = '<div class="empty-state">No photos for this animal yet.</div>';
			return;
		}
		gallery.innerHTML = photos.map(photo => `
			<div class="learning-photo">
				<a class="magpie-photo" href="${escapeHtml(photo.crop_url)}" target="_blank" rel="noopener">
					<img src="${escapeHtml(photo.crop_url)}" alt="Animal crop">
					<span>frame ${escapeHtml(photo.frame_number)}<br>${escapeHtml(photo.created_at || '')}</span>
				</a>
				<button class="learn-photo" type="button" data-detection-id="${photo.id}">Learn species</button>
			</div>
		`).join('');
		gallery.querySelectorAll('.learn-photo').forEach(button => {
			button.onclick = async () => {
				const response = await fetch(`/api/detections/${button.dataset.detectionId}/reference`, {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ species_id: animal.species_id })
				});
				const body = await response.json().catch(() => ({}));
				if (!response.ok) {
					alert(body.error || 'Unable to add this learning example.');
					return;
				}
				button.textContent = 'Learned';
				button.disabled = true;
			};
		});
	} catch (error) {
		gallery.innerHTML = `<div class="empty-state">Unable to load photos: ${escapeHtml(error.message)}</div>`;
	}
}

async function init() {
	[animals, species, unclassifiedBirds] = await Promise.all([
		getJson('/api/animals'),
		getJson('/api/species'),
		getJson('/api/unclassified-birds?limit=80')
	]);
	renderSpeciesFilter();
	renderBirdTargetSpecies();
	renderUnclassifiedBirds();
	renderAnimalGroups();
	await renderAnimalDetail();
}

document.querySelector('#all-animal-search').oninput = renderAnimalGroups;
document.querySelector('#all-animal-species').onchange = renderAnimalGroups;
document.querySelector('#all-animal-sort').onchange = renderAnimalGroups;
document.querySelector('#reset-selected-species').onclick = async () => {
	const speciesId = Number(document.querySelector('#bird-target-species').value);
	const selectedSpecies = species.find(item => Number(item.id) === speciesId);
	if (!speciesId || !selectedSpecies) return;
	if (selectedSpecies.name === 'Unknown Bird') {
		alert('Unknown Bird is already the reset bucket.');
		return;
	}
	if (!confirm(`Move every ${selectedSpecies.name} detection and tracked animal back to Unknown Bird for relabelling?`)) return;
	const response = await fetch(`/api/species/${speciesId}/reset-to-unknown`, {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ target_species: 'Unknown Bird' })
	});
	const body = await response.json().catch(() => ({}));
	if (!response.ok) {
		alert(body.error || 'Unable to reset this species.');
		return;
	}
	alert(`Reset ${body.source_species}: ${body.detections} detection(s), ${body.animals} animal(s).`);
	await init();
};

init().catch(error => {
	document.querySelector('#all-animal-groups').innerHTML = `<div class="empty-state">Unable to load animals: ${escapeHtml(error.message)}</div>`;
});

