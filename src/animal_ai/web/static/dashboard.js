
let __refreshRunning=false;
async function __safeRefresh(){
 if(__refreshRunning) return;
 const reviewDialog = document.querySelector('#review');
 if (reviewDialog?.open) return;
 __refreshRunning=true;
 try{ await refresh(); }
 catch(e){ console.error(e); }
 finally{ __refreshRunning=false; }
}

// Helper to format seconds to H:MM:SS
function formatDurationSeconds(totalSeconds) {
  if (!totalSeconds && totalSeconds !== 0) return '-';
  const s = Math.max(0, Math.floor(totalSeconds));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  if (hrs) return `${hrs}:${String(mins).padStart(2,'0')}:${String(secs).padStart(2,'0')}`;
  return `${String(mins).padStart(2,'0')}:${String(secs).padStart(2,'0')}`;
}

// Update the structured scan UI from a progress-like payload
function updateStructuredProgress(payload) {
  try {
	// Header/meta
	if (payload.type === 'scan_started' || payload.type === 'scan_progress') {
	  if (payload.started) document.querySelector('#scan-started').textContent = payload.started;
	  if (payload.source) document.querySelector('#scan-source').textContent = payload.source;
	  if (payload.mode) document.querySelector('#scan-mode').textContent = payload.mode;
	}
	// Connection state -> status text
	const statusTextEl = document.querySelector('#scan-status-text');
	if (payload.scan_state) statusTextEl.textContent = payload.scan_state;

	// Overall
	const total = Number(payload.videos_total || payload.total || 0);
	const processed = Number(payload.videos_processed || payload.complete || 0);
	const percent = Number(payload.percent_complete || Math.round((processed / Math.max(total,1)) * 100 * 10)/10 || 0);
	const fill = document.querySelector('#scan-progress-fill');
	if (fill) fill.style.width = `${percent}%`;
	const overallCount = document.querySelector('#overall-count');
	if (overallCount) overallCount.textContent = `${processed} / ${total} videos`;
	const overallPercent = document.querySelector('#overall-percent');
	if (overallPercent) overallPercent.textContent = `${percent}%`;
	const currentVideoEl = document.querySelector('#overall-current-video');
	if (currentVideoEl && payload.current_video_name) currentVideoEl.textContent = `Current: ${payload.current_video_name}`;

	// Current video
	if (payload.current_video_name) document.querySelector('#current-video-name').textContent = payload.current_video_name;
	if (payload.frames_total || payload.frames_processed) document.querySelector('#current-video-frames').textContent = `Frames: ${payload.frames_processed || 0} / ${payload.frames_total || 0}`;
	if (payload.fps != null) document.querySelector('#current-video-fps').textContent = `FPS: ${payload.fps}`;
	if (payload.duration_seconds != null) document.querySelector('#current-video-duration').textContent = `Duration: ${formatDurationSeconds(payload.duration_seconds)}`;
	if (payload.current_percent != null) document.querySelector('#current-video-percent').textContent = `Processing: ${payload.current_percent}%`;

	// Results counters - only show keys that exist
	const results = document.querySelector('#results-list');
	if (results) {
	  results.innerHTML = '';
	  const keys = ['videos_scanned','motion','images','birds','cats','dogs','other','errors'];
	  keys.forEach(k => {
		if (payload[k] != null) {
		  const sp = document.createElement('span');
		  sp.textContent = `${k.replace(/_/g,' ')}: ${payload[k]}`;
		  results.appendChild(sp);
		}
	  });
	}

	// Performance
	if (payload.fps != null) document.querySelector('#perf-fps').textContent = `Current FPS: ${payload.fps}`;
	if (payload.avg_fps != null) document.querySelector('#perf-avg-fps').textContent = `Average FPS: ${payload.avg_fps}`;
	if (payload.videos_per_minute != null) document.querySelector('#perf-vpm').textContent = `Videos/min: ${payload.videos_per_minute}`;
	if (payload.elapsed_seconds != null) document.querySelector('#perf-elapsed').textContent = `Elapsed: ${formatDurationSeconds(payload.elapsed_seconds)}`;
	// ETA: calculate if we have enough info
	const etaEl = document.querySelector('#perf-eta');
	if (payload.eta_seconds != null) {
	  etaEl.textContent = `ETA: ${formatDurationSeconds(payload.eta_seconds)}`;
	} else if (payload.videos_total && payload.videos_processed && payload.elapsed_seconds && payload.videos_processed > 0) {
	  const rate = payload.videos_processed / Math.max(payload.elapsed_seconds,1);
	  const remaining = Math.max(0, (payload.videos_total - payload.videos_processed));
	  const eta = rate ? Math.round(remaining / rate) : null;
	  etaEl.textContent = eta != null ? `ETA: ${formatDurationSeconds(eta)}` : 'ETA: Calculating...';
	} else {
	  etaEl.textContent = 'ETA: Calculating...';
	}

	// Chart update
	try { updateScanChart(Number(payload.complete||payload.videos_processed||0), Number(payload.processing||0), Number(payload.failed||0), Number(payload.total||payload.videos_total||0)); } catch(e){}
  } catch (e) {
	console.debug('updateStructuredProgress failed', e);
  }
}

// Helper to format seconds to H:MM:SS
function formatDurationSeconds(totalSeconds) {
  if (!totalSeconds && totalSeconds !== 0) return '-';
  const s = Math.max(0, Math.floor(totalSeconds));
  const hrs = Math.floor(s / 3600);
  const mins = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  if (hrs) return `${hrs}:${String(mins).padStart(2,'0')}:${String(secs).padStart(2,'0')}`;
  return `${String(mins).padStart(2,'0')}:${String(secs).padStart(2,'0')}`;
}

// Update the structured scan UI from a progress-like payload
function updateStructuredProgress(payload) {
  try {
	// Header/meta
	if (payload.type === 'scan_started' || payload.type === 'scan_progress') {
	  if (payload.started) document.querySelector('#scan-started').textContent = payload.started;
	  if (payload.source) document.querySelector('#scan-source').textContent = payload.source;
	  if (payload.mode) document.querySelector('#scan-mode').textContent = payload.mode;
	}
	// Connection state -> status text
	const statusTextEl = document.querySelector('#scan-status-text');
	if (payload.scan_state) statusTextEl.textContent = payload.scan_state;

	// Overall
	const total = Number(payload.videos_total || payload.total || 0);
	const processed = Number(payload.videos_processed || payload.complete || 0);
	const percent = Number(payload.percent_complete || Math.round((processed / Math.max(total,1)) * 100 * 10)/10 || 0);
	const fill = document.querySelector('#scan-progress-fill');
	if (fill) fill.style.width = `${percent}%`;
	const overallCount = document.querySelector('#overall-count');
	if (overallCount) overallCount.textContent = `${processed} / ${total} videos`;
	const overallPercent = document.querySelector('#overall-percent');
	if (overallPercent) overallPercent.textContent = `${percent}%`;
	const currentVideoEl = document.querySelector('#overall-current-video');
	if (currentVideoEl && payload.current_video_name) currentVideoEl.textContent = `Current: ${payload.current_video_name}`;

	// Current video
	if (payload.current_video_name) document.querySelector('#current-video-name').textContent = payload.current_video_name;
	if (payload.frames_total || payload.frames_processed) document.querySelector('#current-video-frames').textContent = `Frames: ${payload.frames_processed || 0} / ${payload.frames_total || 0}`;
	if (payload.fps != null) document.querySelector('#current-video-fps').textContent = `FPS: ${payload.fps}`;
	if (payload.duration_seconds != null) document.querySelector('#current-video-duration').textContent = `Duration: ${formatDurationSeconds(payload.duration_seconds)}`;
	if (payload.current_percent != null) document.querySelector('#current-video-percent').textContent = `Processing: ${payload.current_percent}%`;

	// Results counters - only show keys that exist
	const results = document.querySelector('#results-list');
	if (results) {
	  results.innerHTML = '';
	  const keys = ['videos_scanned','motion','images','birds','cats','dogs','other','errors'];
	  keys.forEach(k => {
		if (payload[k] != null) {
		  const sp = document.createElement('span');
		  sp.textContent = `${k.replace(/_/g,' ')}: ${payload[k]}`;
		  results.appendChild(sp);
		}
	  });
	}

	// Performance
	if (payload.fps != null) document.querySelector('#perf-fps').textContent = `Current FPS: ${payload.fps}`;
	if (payload.avg_fps != null) document.querySelector('#perf-avg-fps').textContent = `Average FPS: ${payload.avg_fps}`;
	if (payload.videos_per_minute != null) document.querySelector('#perf-vpm').textContent = `Videos/min: ${payload.videos_per_minute}`;
	if (payload.elapsed_seconds != null) document.querySelector('#perf-elapsed').textContent = `Elapsed: ${formatDurationSeconds(payload.elapsed_seconds)}`;
	// ETA: calculate if we have enough info
	const etaEl = document.querySelector('#perf-eta');
	if (payload.eta_seconds != null) {
	  etaEl.textContent = `ETA: ${formatDurationSeconds(payload.eta_seconds)}`;
	} else if (payload.videos_total && payload.videos_processed && payload.elapsed_seconds && payload.videos_processed > 0) {
	  const rate = payload.videos_processed / Math.max(payload.elapsed_seconds,1);
	  const remaining = Math.max(0, (payload.videos_total - payload.videos_processed));
	  const eta = rate ? Math.round(remaining / rate) : null;
	  etaEl.textContent = eta != null ? `ETA: ${formatDurationSeconds(eta)}` : 'ETA: Calculating...';
	} else {
	  etaEl.textContent = 'ETA: Calculating...';
	}

	// Chart update
	try { updateScanChart(Number(payload.complete||payload.videos_processed||0), Number(payload.processing||0), Number(payload.failed||0), Number(payload.total||payload.videos_total||0)); } catch(e){}
  } catch (e) {
	console.debug('updateStructuredProgress failed', e);
  }
}
let current = null;
let species = [];
let allQueue = [];
let knownAnimals = [];
let selectedAnimalId = null;
let page = 1;
let perPage = 20;
let filterAnimalId = null;
let animalSearch = '';
let animalSort = 'last_seen';
let animalSpeciesFilter = '';
let animalQuickFilter = 'all';
// Charts
let labelsChart = null;
let reviewGaugeChart = null;
let recentChart = null;
let recentHistory = [];
let speciesCounts = [];
let animalIdentityRequestId = 0;
let duplicateSuggestions = [];
let mergeHistory = [];
let detectorMistakes = [];
let learningStatus = null;
// scan progress chart instance
let scanProgressChart = null;

const gaugeCenterTextPlugin = {
	id: 'gaugeCenterText',
	afterDraw(chart) {
		if (chart.config.type !== 'doughnut') return;
		const { ctx, chartArea: { width, height }} = chart;
		const value = chart.data.datasets[0].data[0] || 0;
		ctx.save();
		ctx.fillStyle = '#ffffff';
		ctx.font = '700 18px system-ui';
		ctx.textAlign = 'center';
		ctx.textBaseline = 'middle';
		ctx.fillText(value.toString(), width / 2, height / 2 - 7);
		ctx.font = '400 11px system-ui';
		ctx.fillText('unreviewed', width / 2, height / 2 + 13);
		ctx.restore();
	}
};

const get = async (path) => {
	const response = await fetch(path);
	if (!response.ok) throw new Error(`Request failed: ${response.status}`);
	return response.json();
};

const getOr = async (path, fallback) => {
	try {
		return await get(path);
	} catch (error) {
		console.error(`Unable to load ${path}`, error);
		return fallback;
	}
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

function animalAgeText(animal) {
	if (animal.age) return escapeHtml(animal.age);
	if (animal.age_hint) {
		return `${escapeHtml(animal.age_hint.label)} (${escapeHtml(animal.age_hint.reason)})`;
	}
	return 'unknown';
}

function recognitionFlagHtml(animal) {
	const flags = Array.isArray(animal.recognition_flags) ? animal.recognition_flags : [];
	if (!flags.length) return '';
	return `<div class="recognition-flags">${flags.map(flag => `<span>${escapeHtml(flag)}</span>`).join('')}</div>`;
}

function renderMetrics(status) {
	const videoStatus = status.video_status || {};
	// The service flag is authoritative. Stale database rows can remain marked
	// "processing" after an interrupted run and must not make the UI claim that
	// a scanner is currently active.
	const scanning = Boolean(status.scanning);
	const items = Object.entries(status)
		.filter(([k]) => !['events', 'scanning', 'scanner', 'video_status', 'current_video'].includes(k))
		.map(([k, v]) => `<span class="metric"><b>${escapeHtml(k)}</b><br>${escapeHtml(v)}</span>`)
		.join('');
	const statusText = [
		`complete ${Number(videoStatus.complete || 0)}`,
		`processing ${Number(videoStatus.processing || 0)}`,
		`failed ${Number(videoStatus.failed || 0)}`
	].join(' / ');
	document.querySelector('#metrics').innerHTML = `${items}<span class="metric"><b>scanner</b><br>${scanning ? 'running' : 'idle'}</span><span class="metric"><b>video status</b><br>${escapeHtml(statusText)}</span>`;
	document.querySelector('#scanner-state').textContent = scanning ? 'Scanning...' : 'Idle';
}

function renderLogs(status) {
	const events = status.events || [];
	const currentVideo = status.current_video;
	const videoStatus = status.video_status || {};
	const dbScanText = currentVideo
		? `Current video: ${currentVideo.name}\nFrame: ${currentVideo.last_frame_scanned || 0}/${currentVideo.frame_count || '?'}\nVideos: ${videoStatus.complete || 0} complete, ${videoStatus.processing || 0} processing, ${videoStatus.failed || 0} failed`
		: `Videos: ${videoStatus.complete || 0} complete, ${videoStatus.processing || 0} processing, ${videoStatus.failed || 0} failed`;
	const scanText = events.length ? `${dbScanText}\n\n${events.join('\n')}` : dbScanText;
	const historyText = mergeHistory.length ? mergeHistory.map(item => {
		const score = item.match_score == null ? '' : ` (${(item.match_score * 100).toFixed(1)}%)`;
		return `${item.method}: kept ${item.kept_name || item.kept_animal_id}, merged ${item.merged_name || item.merged_animal_id}${score}, moved ${item.moved_detections}`;
	}).join('\n') : 'No merge decisions yet.';
	document.querySelector('#logs').textContent = `${scanText}\n\nMerge learning:\n${historyText}`;

	// update scan progress chart if available
	try {
		const videoStatus = status.video_status || {};
		const complete = Number(videoStatus.complete || 0);
		const processing = Number(videoStatus.processing || 0);
		const failed = Number(videoStatus.failed || 0);
		const total = Number(videoStatus.total || (complete + processing + failed) || 0);
		updateScanChart(complete, processing, failed, total);
	} catch (err) {
		console.debug('updateScanChart failed', err);
	}
}

function initScanChart() {
	const ctx = document.getElementById('scanProgressChart');
	if (!ctx) return;
	try {
		scanProgressChart = new Chart(ctx.getContext('2d'), {
			type: 'bar',
			data: {
				labels: ['Complete', 'Processing', 'Failed'],
				datasets: [{
					label: 'Videos',
					data: [0,0,0],
					backgroundColor: ['#10b981', '#f59e0b', '#ef4444']
				}]
			},
			options: {
				responsive: true,
				maintainAspectRatio: false,
				scales: { y: { beginAtZero: true } },
				plugins: { legend: { display: false } }
			}
		});
	} catch (e) {
		console.debug('Chart init failed', e);
	}
}

function updateScanChart(complete, processing, failed, total) {
	if (!scanProgressChart) return;
	scanProgressChart.data.datasets[0].data = [complete, processing, failed];
	// if total is 0, try to infer a max from sum
	const max = Math.max(total || complete + processing + failed, 1);
	scanProgressChart.options.scales.y.max = max;
	scanProgressChart.update();
}

function renderLearning(status) {
	const container = document.querySelector('#learning-panel');
	if (!container) return;
	if (!status) {
		container.innerHTML = '<div class="empty-state">Learning status unavailable.</div>';
		return;
	}
	const ready = Object.entries(status.ready_species || {}).sort((a, b) => b[1] - a[1]).slice(0, 5);
	const needsMore = Object.entries(status.needs_more || {}).sort((a, b) => b[1].count - a[1].count).slice(0, 4);
	const readyHtml = ready.length
		? ready.map(([name, count]) => `<span>${escapeHtml(name)} <b>${count}</b></span>`).join('')
		: '<em>No species ready yet</em>';
	const needsHtml = needsMore.length
		? needsMore.map(([name, item]) => `<span>${escapeHtml(name)} needs ${item.needed}</span>`).join('')
		: '<span>All listed species have enough examples</span>';
	container.innerHTML = `
		<div class="learning-stats">
			<span><b>${status.total_examples || 0}</b> examples</span>
			<span><b>${status.ready_species_count || 0}</b> trainable species</span>
			<span><b>${status.model_exists ? 'yes' : 'no'}</b> model</span>
		</div>
		<div class="learning-list"><strong>Ready</strong>${readyHtml}</div>
		<div class="learning-list"><strong>Needs more</strong>${needsHtml}</div>
		<div class="learning-actions">
			<button id="export-learning-examples" type="button">Export examples</button>
			<button id="prepare-learning-dataset" type="button"${status.can_train ? '' : ' disabled'}>Prepare dataset</button>
		</div>
	`;
	const exportButton = container.querySelector('#export-learning-examples');
	const prepareButton = container.querySelector('#prepare-learning-dataset');
	exportButton.onclick = async () => runLearningAction(exportButton, 'Exporting...', '/api/learning/export-confirmed');
	prepareButton.onclick = async () => runLearningAction(prepareButton, 'Preparing...', '/api/learning/prepare-dataset', { min_images: status.min_images || 2 });
}

async function runLearningAction(button, busyText, path, payload = {}) {
	const originalText = button.textContent;
	button.disabled = true;
	button.textContent = busyText;
	try {
		const response = await fetch(path, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify(payload)
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Learning action failed.');
			return;
		}
		const detail = body.exported || body.dataset || {};
		const count = Object.values(detail).reduce((sum, value) => sum + Number(value || 0), 0);
		alert(`${originalText} complete: ${count} image(s).`);
		await refresh();
	} finally {
		button.disabled = false;
		button.textContent = originalText;
	}
}

function applyKnownAnimalFilters(animals) {
	const q = animalSearch.trim().toLowerCase();
	const duplicateIds = new Set(duplicateSuggestions.flatMap(item => [item.left.id, item.right.id]));
	return animals.filter(a => {
		if (animalSpeciesFilter && String(a.species_id) !== animalSpeciesFilter) return false;
		if (animalQuickFilter === 'magpies' && String(a.species_name || '').toLowerCase() !== 'australian magpie') return false;
		if (animalQuickFilter === 'other' && String(a.species_name || '').toLowerCase() === 'australian magpie') return false;
		if (animalQuickFilter === 'singletons' && Number(a.detections || a.visits || 0) > 1) return false;
		if (animalQuickFilter === 'duplicates' && !duplicateIds.has(a.id)) return false;
		if (!q) return true;
		const text = `${a.name || ''} ${a.species_name || ''} ${a.age || ''} ${a.sex || ''} ${a.first_seen || ''} ${a.last_seen || ''}`.toLowerCase();
		return text.includes(q);
	});
}

function animalQuickFilterCounts(animals) {
	const duplicateIds = new Set(duplicateSuggestions.flatMap(item => [item.left.id, item.right.id]));
	return {
		all: animals.length,
		magpies: animals.filter(a => String(a.species_name || '').toLowerCase() === 'australian magpie').length,
		other: animals.filter(a => String(a.species_name || '').toLowerCase() !== 'australian magpie').length,
		singletons: animals.filter(a => Number(a.detections || a.visits || 0) <= 1).length,
		duplicates: animals.filter(a => duplicateIds.has(a.id)).length,
	};
}

function renderAnimalOverview(animals) {
	const container = document.querySelector('#animal-overview');
	if (!container) return;
	const species = new Set(animals.map(a => a.species_name).filter(Boolean));
	const magpies = animals.filter(a => String(a.species_name || '').toLowerCase() === 'australian magpie').length;
	const needsReview = animals.filter(a => {
		const age = String(animalAgeText(a) || 'unknown').toLowerCase();
		const sex = String(a.sex || '').toLowerCase();
		return !sex || sex === 'unknown' || age.includes('unclear') || age.includes('unknown');
	}).length;
	container.innerHTML = [
		['Tracked', animals.length, 'individual animals'],
		['Species', species.size, 'identified groups'],
		['Magpies', magpies, 'Australian Magpie IDs'],
		['Needs review', needsReview, 'age or sex incomplete'],
	].map(([label, value, detail]) => `<div class="animal-overview-card"><span>${label}</span><strong>${value.toLocaleString()}</strong><small>${detail}</small></div>`).join('');
}

function renderAnimalQuickFilters(animals) {
	const container = document.querySelector('#animal-quick-filters');
	if (!container) return;
	const counts = animalQuickFilterCounts(animals);
	const filters = [
		['all', 'All'],
		['magpies', 'Magpies'],
		['other', 'Other'],
		['singletons', 'One-shot IDs'],
		['duplicates', 'Duplicates'],
	];
	container.innerHTML = filters.map(([value, label]) => `
		<button class="quick-filter${animalQuickFilter === value ? ' active' : ''}" type="button" data-filter="${value}">
			${label} <span>${counts[value]}</span>
		</button>
	`).join('');
	container.querySelectorAll('.quick-filter').forEach(button => {
		button.onclick = (e) => {
			animalQuickFilter = e.currentTarget.dataset.filter || 'all';
			renderAnimalQuickFilters(knownAnimals);
			renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals)));
		};
	});
}

function sortKnownAnimals(animals) {
	return animals.slice().sort((a, b) => {
		if (animalSort === 'visits') {
			return b.visits - a.visits;
		}
		if (animalSort === 'name') {
			return String(a.name || `Unnamed #${a.id}`).localeCompare(String(b.name || `Unnamed #${b.id}`), undefined, { numeric: true, sensitivity: 'base' });
		}
		// last_seen default ordering: most recent first
		const aDate = a.last_seen ? new Date(a.last_seen).getTime() : 0;
		const bDate = b.last_seen ? new Date(b.last_seen).getTime() : 0;
		return bDate - aDate;
	});
}

function renderMagpieIds(animals) {
	const magpies = animals
		.filter(animal => String(animal.species_name || '').toLowerCase() === 'australian magpie')
		.sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), undefined, { numeric: true, sensitivity: 'base' }));
	const container = document.querySelector('#magpie-ids');
	if (!container) return;
	if (!magpies.length) {
		container.innerHTML = '<div class="empty-state">No individual magpie IDs yet.</div>';
		return;
	}
	container.innerHTML = magpies.map(animal => {
		const displayName = escapeHtml(animal.name || `Magpie #${animal.id}`);
		const firstSeen = escapeHtml(animal.first_seen || 'unknown');
		const lastSeen = escapeHtml(animal.last_seen || 'never');
		const age = animalAgeText(animal);
		const sex = escapeHtml(animal.sex || 'unknown');
		const sessions = Number(animal.visit_sessions || animal.visits || 0);
		const detections = Number(animal.detections || animal.visits || 0);
		const thumbHtml = animal.thumb_url ? `<img class="id-thumb" src="${escapeHtml(animal.thumb_url)}" alt="${displayName}">` : '<div class="id-thumb animal-thumb-empty"></div>';
		return `<div class="id-row" role="button" tabindex="0" data-animal-id="${animal.id}">
			${thumbHtml}
			<div class="id-row-body">
				<div class="id-title"><b>${displayName}</b><small>DB #${animal.id}</small></div>
				<div class="id-facts">
					<span>${sessions} visit${sessions === 1 ? '' : 's'}</span>
					<span>${detections} detection${detections === 1 ? '' : 's'}</span>
					<span>Age: ${age}</span>
					<span>Sex: ${sex}</span>
				</div>
				<div class="id-dates">First: ${firstSeen}<br>Last: ${lastSeen}</div>
			</div>
			<button class="id-review" type="button" data-animal-id="${animal.id}">Review</button>
		</div>`;
	}).join('');
	container.querySelectorAll('.id-row').forEach(row => row.onclick = (e) => {
		if (e.target.closest('button')) return;
		const aid = Number(e.currentTarget.dataset.animalId);
		selectedAnimalId = aid;
		renderAnimalIdentity(knownAnimals.find(a => a.id === aid));
	});
	container.querySelectorAll('.id-row').forEach(row => row.onkeydown = (e) => {
		if (e.key !== 'Enter' && e.key !== ' ') return;
		e.preventDefault();
		const aid = Number(e.currentTarget.dataset.animalId);
		selectedAnimalId = aid;
		renderAnimalIdentity(knownAnimals.find(a => a.id === aid));
	});
	container.querySelectorAll('.id-review').forEach(button => button.onclick = async (e) => {
		const aid = Number(e.currentTarget.dataset.animalId);
		const animal = knownAnimals.find(a => a.id === aid);
		selectedAnimalId = aid;
		renderAnimalIdentity(animal);
		if (animal?.species_id) document.querySelector('#filter-species').value = animal.species_id;
		filterAnimalId = aid;
		page = 1;
		const filteredQueue = applyFilters();
		renderQueue(filteredQueue);
		if (filteredQueue.length) {
			openReview(filteredQueue[0].id, e.currentTarget);
		}
	});
}

function renderUnknownBirds(queue) {
	const container = document.querySelector('#unknown-birds');
	if (!container) return;
	const unknowns = queue.filter(item =>
		String(item.detected_label || '').toLowerCase() === 'bird'
		&& String(item.species_name || '').toLowerCase() === 'unknown bird'
	).slice(0, 6);
	if (!unknowns.length) {
		container.innerHTML = '<div class="empty-state">No unknown birds waiting for ID.</div>';
		return;
	}
	container.innerHTML = `<h3>Unknown birds to ID</h3><div class="unknown-strip">${unknowns.map(item => `
		<button class="unknown-bird" type="button" data-detection-id="${item.id}">
			<img src="/media/detection/${item.id}" alt="Unknown bird crop">
			<span>${(item.confidence * 100).toFixed(1)}%</span>
		</button>
	`).join('')}</div>`;
	container.querySelectorAll('.unknown-bird').forEach(button => button.onclick = (e) => {
		openReview(Number(e.currentTarget.dataset.detectionId), e.currentTarget);
	});
}

function renderDetectorMistakes(items) {
	const container = document.querySelector('#detector-mistakes');
	if (!container) return;
	if (!items.length) {
		container.innerHTML = '<div class="empty-state">No cat/dog magpie mistakes found.</div>';
		return;
	}
	container.innerHTML = `<div class="mistake-strip">${items.slice(0, 12).map(item => `
		<button class="mistake-item" type="button" data-detection-id="${item.id}">
			<img src="${escapeHtml(item.crop_url)}" alt="Detector mistake crop">
			<span><b>${escapeHtml(item.detected_label)}</b> ${(item.confidence * 100).toFixed(1)}%</span>
			<small>${escapeHtml(item.animal_name || 'unassigned')}</small>
		</button>
	`).join('')}</div>`;
	container.querySelectorAll('.mistake-item').forEach(button => button.onclick = (e) => {
		openReview(Number(e.currentTarget.dataset.detectionId), e.currentTarget);
	});
}

function renderKnownAnimals(animals) {
	if (!animals.length) {
		const emptyMessage = animalSearch.trim() || animalQuickFilter !== 'all' ? 'No tracked animals match this view.' : 'No tracked animals yet.';
		document.querySelector('#known-animals').innerHTML = `<div class="empty-state">${emptyMessage}</div>`;
		return;
	}

	document.querySelector('#known-animals').innerHTML = animals.map(animal => {
		const displayName = escapeHtml(animal.name || `Unnamed #${animal.id}`);
		const speciesName = escapeHtml(animal.species_name);
		const ageText = `Age: ${animalAgeText(animal)}`;
		const sexText = animal.sex ? `Sex: ${escapeHtml(animal.sex)}` : 'Sex: unknown';
		const firstSeen = escapeHtml(animal.first_seen || 'unknown');
		const lastSeen = escapeHtml(animal.last_seen || 'never');
		const sessions = Number(animal.visit_sessions || animal.visits || 0);
		const detections = Number(animal.detections || animal.visits || 0);
		const thumbHtml = animal.thumb_url ? `<img class="animal-thumb" src="${escapeHtml(animal.thumb_url)}" alt="${displayName}">` : '<div class="animal-thumb animal-thumb-empty"></div>';
		return `
		<div class="card animal-card${selectedAnimalId === animal.id ? ' active' : ''}" data-animal-id="${animal.id}" tabindex="0" role="button" aria-label="View ${displayName}">
			${thumbHtml}
			<div class="animal-card-body">
				<div class="animal-card-title"><b>${displayName}</b><span>${speciesName}</span></div>
				<div class="animal-meta">
					<span>${sessions} visit${sessions === 1 ? '' : 's'}</span>
					<span>${detections} detection${detections === 1 ? '' : 's'}</span>
					<span>${ageText}</span>
					<span>${sexText}</span>
				</div>
				<div class="animal-dates">First: ${firstSeen}<br>Last: ${lastSeen}</div>
				${recognitionFlagHtml(animal)}
			</div>
			<div class="animal-card-actions">
				<button class="animal-review-btn" data-animal-id="${animal.id}" data-species-id="${animal.species_id}">Review</button>
				<button class="animal-clear-btn" data-animal-id="${animal.id}">Clear</button>
			</div>
		</div>
		`;
	}).join('');

	document.querySelectorAll('.animal-card').forEach(card => {
		card.onclick = (e) => {
			if (e.target.closest('button')) return;
			const aid = Number(e.currentTarget.dataset.animalId);
			selectedAnimalId = aid;
			renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals)));
			renderAnimalIdentity(knownAnimals.find(a => a.id === aid));
		};
		card.onkeydown = (e) => {
			if (e.key !== 'Enter' && e.key !== ' ') return;
			e.preventDefault();
			const aid = Number(e.currentTarget.dataset.animalId);
			selectedAnimalId = aid;
			renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals)));
			renderAnimalIdentity(knownAnimals.find(a => a.id === aid));
		};
	});


	// attach review handlers
	document.querySelectorAll('.animal-review-btn').forEach(btn => btn.onclick = async (e) => {
		const aid = Number(e.currentTarget.dataset.animalId);
		const sid = Number(e.currentTarget.dataset.speciesId) || null;
		filterAnimalId = aid;
		selectedAnimalId = aid;
		renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals)));
		renderAnimalIdentity(knownAnimals.find(a => a.id === aid));
		if (sid) document.querySelector('#filter-species').value = sid;
		page = 1;
		const filteredQueue = applyFilters();
		renderQueue(filteredQueue);
		if (filteredQueue.length) {
			openReview(filteredQueue[0].id, e.currentTarget);
			return;
		}
		try {
			const recent = await get(`/api/animals/${aid}/recent`);
			if (recent.length) {
				openReview(recent[0].id, e.currentTarget);
				return;
			}
			alert('No detections are available for this tracked animal yet.');
		} catch (error) {
			alert(`Unable to load detections for this tracked animal: ${error.message}`);
		}
	});
	// attach identity selection handlers
	document.querySelectorAll('.animal-select-btn').forEach(btn => btn.onclick = (e) => {
		const aid = Number(e.currentTarget.dataset.animalId);
		selectedAnimalId = aid;
		renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals)));
		renderAnimalIdentity(knownAnimals.find(a => a.id === aid));
	});
	// attach clear handlers
	document.querySelectorAll('.animal-clear-btn').forEach(btn => btn.onclick = (e) => {
		filterAnimalId = null;
		selectedAnimalId = null;
		document.querySelector('#filter-species').value = '';
		page = 1;
		renderQueue(applyFilters());
		renderAnimalIdentity(null);
		renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals)));
	});

}

function updateAnimalOptions(speciesId) {
	const animalSelect = document.querySelector('#animal');
	const candidates = speciesId ? knownAnimals.filter(a => a.species_id === speciesId) : [];
	animalSelect.innerHTML = '<option value="">Create new animal record</option>' + candidates.map(a => {
		const sessions = Number(a.visit_sessions || a.visits || 0);
		const detections = Number(a.detections || a.visits || 0);
		return `<option value="${a.id}">${escapeHtml(a.name || `Unnamed #${a.id}`)} (${sessions} visits, ${detections} detections)</option>`;
	}).join('');
}

function renderAnimalIdentity(animal) {
	const container = document.querySelector('#animal-identity');
	if (!animal) {
		animalIdentityRequestId += 1;
		container.innerHTML = '<div class="empty-state">Select a tracked animal to view its identity summary, visits, age, sex, and possible duplicate matches.</div>';
		return;
	}
	const displayName = escapeHtml(animal.name || `Unnamed #${animal.id}`);
	const speciesName = escapeHtml(animal.species_name);
	const ageText = animalAgeText(animal);
	const sexText = escapeHtml(animal.sex ? animal.sex : 'unknown');
	const firstSeen = escapeHtml(animal.first_seen || 'unknown');
	const lastSeen = escapeHtml(animal.last_seen || 'never');
	const sessions = Number(animal.visit_sessions || animal.visits || 0);
	const detections = Number(animal.detections || animal.visits || 0);
	container.innerHTML = `
		<div class="identity-card">
			<h3>${displayName}</h3>
			<div>ID: <strong>${animal.id}</strong></div>
			<div>Species: <strong>${speciesName}</strong></div>
			<div>Visits: <strong>${sessions}</strong></div>
			<div>Detections: <strong>${detections}</strong></div>
			<div>Age: <strong>${ageText}</strong></div>
			<div>Sex: <strong>${sexText}</strong></div>
			<div>First seen: <strong>${firstSeen}</strong></div>
			<div>Last seen: <strong>${lastSeen}</strong></div>
			<div class="thumb-row" id="animal-identity-thumbs"><div class="empty-state">Loading recent detections...</div></div>
			<div id="animal-duplicate-suggestions"></div>
		</div>
	`;
	const requestId = ++animalIdentityRequestId;
	fetch(`/api/animals/${animal.id}/recent`).then(r => r.json()).then(items => {
		if (requestId !== animalIdentityRequestId) return;
		const thumbContainer = document.querySelector('#animal-identity-thumbs');
		if (!thumbContainer) return;
		if (!items.length) {
			thumbContainer.innerHTML = '<div class="empty-state">No recent detections for this tracked animal yet.</div>';
			return;
		}
		thumbContainer.innerHTML = items.map(it => `
			<button class="identity-thumb" type="button" data-detection-id="${it.id}">
				<img src="${escapeHtml(it.crop_url)}" alt="Recent detection">
				<span>frame ${escapeHtml(it.frame_number)}</span>
			</button>
		`).join('');
		thumbContainer.querySelectorAll('.identity-thumb').forEach(button => button.onclick = (e) => openReview(Number(e.currentTarget.dataset.detectionId), e.currentTarget));
	}).catch(() => {
		if (requestId !== animalIdentityRequestId) return;
		const thumbContainer = document.querySelector('#animal-identity-thumbs');
		if (thumbContainer) thumbContainer.innerHTML = '<div class="empty-state">Recent detections unavailable right now.</div>';
	});
	renderAnimalDuplicateSuggestions(animal);
}

function renderAnimalDuplicateSuggestions(animal) {
	const container = document.querySelector('#animal-duplicate-suggestions');
	if (!container) return;
	const matches = duplicateSuggestions.filter(item => item.left.id === animal.id || item.right.id === animal.id).slice(0, 3);
	if (!matches.length) {
		container.innerHTML = '<div class="empty-state">No strong duplicate matches yet.</div>';
		return;
	}
	container.innerHTML = `
		<div class="merge-panel-head">
			<h3>Possible same animal</h3>
			<button class="auto-merge-btn" type="button">Auto-merge safest</button>
		</div>
		${matches.map((match, index) => {
		const other = match.left.id === animal.id ? match.right : match.left;
		const keepId = animal.id;
		const mergeId = other.id;
		const animalName = escapeHtml(animal.name || `Animal #${animal.id}`);
		const otherName = escapeHtml(other.name || `Animal #${other.id}`);
		return `<div class="duplicate-row">
			<div class="merge-copy">
				<b>${(match.score * 100).toFixed(1)}% visual match</b>
				<span>Keep ${animalName} and merge in ${otherName} (${other.visits} visits)</span>
			</div>
			<div class="merge-compare">
				<div>
					<span>Keep</span>
					<div class="compare-thumbs" id="merge-keep-${index}"></div>
				</div>
				<div>
					<span>Merge in</span>
					<div class="compare-thumbs" id="merge-other-${index}"></div>
				</div>
			</div>
			<button class="merge-btn" data-keep-id="${keepId}" data-merge-id="${mergeId}" data-match-score="${match.score}" type="button">Merge into ${animalName}</button>
		</div>`;
	}).join('')}`;
	matches.forEach((match, index) => {
		const other = match.left.id === animal.id ? match.right : match.left;
		renderAnimalThumbStrip(`#merge-keep-${index}`, animal.id);
		renderAnimalThumbStrip(`#merge-other-${index}`, other.id);
	});
	const autoMergeButton = document.querySelector('.auto-merge-btn');
	if (autoMergeButton) autoMergeButton.onclick = async () => {
		if (!confirm('Auto-merge only the strongest same-species matches? This keeps the record with more visits.')) return;
		autoMergeButton.disabled = true;
		autoMergeButton.textContent = 'Merging...';
		const response = await fetch('/api/animals/auto-merge', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ threshold: 0.995, limit: 10 })
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to auto-merge tracked animals.');
			autoMergeButton.disabled = false;
			autoMergeButton.textContent = 'Auto-merge safest';
			return;
		}
		alert(`Auto-merged ${body.merged?.length || 0} tracked animal pair(s).`);
		selectedAnimalId = animal.id;
		await refresh();
	};
	document.querySelectorAll('.merge-btn').forEach(btn => btn.onclick = async (e) => {
		const keepId = Number(e.currentTarget.dataset.keepId);
		const mergeId = Number(e.currentTarget.dataset.mergeId);
		const matchScore = Number(e.currentTarget.dataset.matchScore);
		const keep = knownAnimals.find(a => a.id === keepId);
		const merge = knownAnimals.find(a => a.id === mergeId);
		if (!confirm(`Keep ${keep?.name || keepId} and merge ${merge?.name || mergeId} into it?`)) return;
		const response = await fetch('/api/animals/merge', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ keep_animal_id: keepId, merge_animal_id: mergeId, match_score: matchScore })
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to merge tracked animals.');
			return;
		}
		selectedAnimalId = keepId;
		await refresh();
	});
}

function makeCard(item) {
	const detectedLabel = escapeHtml(item.detected_label);
	const suggestion = item.suggested_animal;
	const suggestionHtml = suggestion ? `<div class="suggestion">Identity match: <b>${escapeHtml(suggestion.name || 'Unknown')}</b> (${(suggestion.score*100).toFixed(1)}%)</div>` : '';
	const likelySpeciesName = item.suggested_species_name || (suggestion && suggestion.score >= 0.9 ? suggestion.species_name : null);
	const likelySpeciesHtml = likelySpeciesName ? `<div class="suggestion likely">Likely species: <b>${escapeHtml(likelySpeciesName)}</b></div>` : '';
	const speciesHtml = item.species_name ? `<div class="suggestion">Assigned species: <b>${escapeHtml(item.species_name)}</b></div>` : '';
	return `
		<div class="card review-card" data-id="${item.id}">
			<img class="thumb" src="/media/detection/${item.id}" alt="Detection crop" tabindex="0" role="button" aria-label="Open preview" data-src="/media/detection/${item.id}">
			<div class="review-card-body">
				<div class="review-card-title">Detector label: <b>${detectedLabel}</b> ${(item.confidence * 100).toFixed(1)}%</div>
				<div class="review-card-frame">frame ${item.frame_number}</div>
				${likelySpeciesHtml}
				${speciesHtml}
				${suggestionHtml}
			</div>
			<button class="review-btn" data-id="${item.id}" type="button">Review</button>
		</div>`;
}

function renderQueue(queue) {
	if (!queue.length) {
		document.querySelector('#queue').innerHTML = '<div class="empty-state">No unreviewed detections.</div>';
		document.querySelector('#pagination').innerHTML = '';
		return;
	}
	const pages = Math.max(1, Math.ceil(queue.length / perPage));
	if (page > pages) page = pages;
	const start = (page - 1) * perPage;
	const pageItems = queue.slice(start, start + perPage);
	document.querySelector('#queue').innerHTML = pageItems.map(makeCard).join('');
	renderPagination(queue.length);
	// attach review button handlers
	document.querySelectorAll('.review-btn').forEach(btn => btn.onclick = (e) => openReview(Number(e.currentTarget.dataset.id)));
	// make thumbnails keyboard interactive
	document.querySelectorAll('.thumb').forEach(img => {
		img.onkeydown = (e) => {
			if (e.key === 'Enter' || e.key === ' ') {
				e.preventDefault();
				openLightbox(img.dataset.src);
			}
		};
		img.onclick = () => openLightbox(img.dataset.src);
	});
}

function renderPagination(total) {
	const pages = Math.max(1, Math.ceil(total / perPage));
	const container = document.querySelector('#pagination');
	container.innerHTML = '';
	for (let i = 1; i <= pages; i++) {
		const btn = document.createElement('button');
		btn.textContent = i;
		btn.className = 'page-btn' + (i === page ? ' active' : '');
		btn.onclick = () => { page = i; renderQueue(applyFilters()); };
		container.appendChild(btn);
	}
}

function applyFilters() {
	const q = document.querySelector('#search').value.trim().toLowerCase();
	const label = document.querySelector('#filter-label').value;
	const speciesId = Number(document.querySelector('#filter-species').value) || null;
	let list = allQueue.slice();
	if (filterAnimalId) list = list.filter(i => i.animal_id === filterAnimalId);
	if (label) list = list.filter(i => String(i.detected_label).toLowerCase() === label.toLowerCase());
	if (speciesId) list = list.filter(i => i.species_id === speciesId);
	if (q) list = list.filter(i => (String(i.detected_label) + ' ' + (i.note || '')).toLowerCase().includes(q));
	return list;
}

async function refresh() {
	try {
		const [status, queue, allSpecies, fetchedAnimals, fetchedSpeciesCounts, fetchedDuplicates, fetchedMergeHistory, fetchedMistakes, fetchedLearningStatus] = await Promise.all([
			get('/api/status'),
			getOr('/api/queue', allQueue),
			getOr('/api/species', species),
			getOr('/api/animals', knownAnimals),
			getOr('/api/species-counts', speciesCounts),
			getOr('/api/animals/duplicates', []),
			getOr('/api/animals/merge-history', mergeHistory),
			getOr('/api/detector-mistakes?species=Australian%20Magpie&limit=24', detectorMistakes),
			getOr('/api/learning/status', learningStatus)
		]);
		species = allSpecies;
		allQueue = queue;
		knownAnimals = fetchedAnimals;
		renderAnimalOverview(knownAnimals);
		speciesCounts = fetchedSpeciesCounts;
		duplicateSuggestions = fetchedDuplicates;
		mergeHistory = fetchedMergeHistory;
		detectorMistakes = fetchedMistakes;
		learningStatus = fetchedLearningStatus;
		// update charts with new data
		updateCharts(status, speciesCounts);
		// populate filters
		const labelSet = Array.from(new Set(allQueue.map(i => i.detected_label))).sort();
		const labelSelect = document.querySelector('#filter-label');
		labelSelect.innerHTML = '<option value="">All labels</option>' + labelSet.map(l => `<option value="${escapeHtml(l)}">${escapeHtml(l)}</option>`).join('');
		const speciesSelect = document.querySelector('#filter-species');
		speciesSelect.innerHTML = '<option value="">All species</option>' + species.map(s => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join('');
		const animalSpeciesSelect = document.querySelector('#animal-species-filter');
		if (animalSpeciesSelect) {
			const currentAnimalSpecies = animalSpeciesFilter;
			animalSpeciesSelect.innerHTML = '<option value="">All species</option>' + species
				.filter(s => knownAnimals.some(a => String(a.species_id) === String(s.id)))
				.map(s => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join('');
			animalSpeciesSelect.value = currentAnimalSpecies;
		}
		renderMetrics(status);
		renderLogs(status);
		renderLearning(learningStatus);
		renderDetectorMistakes(detectorMistakes);
		renderMagpieIds(knownAnimals);
		renderUnknownBirds(allQueue);
		renderAnimalQuickFilters(knownAnimals);
		// render known animals
		renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals)));
		// render selected identity if there is one
		if (selectedAnimalId) {
			renderAnimalIdentity(knownAnimals.find(a => a.id === selectedAnimalId));
		} else {
			renderAnimalIdentity(null);
		}
		// apply filters and render queue
		const filtered = applyFilters();
		renderQueue(filtered);
	} catch (error) {
		document.querySelector('#metrics').innerHTML = '<span class="metric"><b>status</b><br>refresh failed</span>';
		document.querySelector('#logs').textContent = `Unable to refresh dashboard: ${error.message}`;
		document.querySelector('#queue').innerHTML = '<div class="empty-state">Unable to load queue right now.</div>';
	}
}

// initialize scan chart after DOM loads and Chart.js is ready
document.addEventListener('DOMContentLoaded', () => {
	try { initScanChart(); } catch (e) { console.debug('initScanChart DOMContentLoaded failed', e); }
});

function updateCharts(status, speciesDistribution) {
	// ensure chart objects exist before updating
	if (!labelsChart || !reviewGaugeChart || !recentChart) initCharts();

	// species distribution from all assigned detections in the database
	const labels = speciesDistribution.map(item => item.species_name);
	const data = speciesDistribution.map(item => item.detections);
	labelsChart.data.labels = labels.length ? labels : ['none'];
	labelsChart.data.datasets[0].data = labels.length ? data : [1];
	labelsChart.data.datasets[0].backgroundColor = labels.length ? labels.map((_, index) => ['#38bdf8', '#22c55e', '#fb923c', '#f472b6', '#a78bfa', '#facc15'][index % 6]) : ['#64748b'];
	labelsChart.update();

	// review gauge: unreviewed vs reviewed
	const unrev = Number(status.unreviewed || 0);
	const total = Math.max(1, Number(status.detections || 0));
	const reviewed = Math.max(0, total - unrev);
	reviewGaugeChart.data.datasets[0].data = [unrev, reviewed];
	reviewGaugeChart.data.datasets[0].backgroundColor = ['#fb7185', '#34d399'];
	reviewGaugeChart.update();

	// recent trend (keep last 20 points)
	recentHistory.push(unrev);
	if (recentHistory.length > 20) recentHistory.shift();
	recentChart.data.labels = recentHistory.map((_, i) => `${i - recentHistory.length + 1}`);
	recentChart.data.datasets[0].data = recentHistory.slice();
	recentChart.update();
}

function initCharts() {
	const ctxLabels = document.getElementById('labelsChart').getContext('2d');
	labelsChart = new Chart(ctxLabels, {
		type: 'pie',
		data: { labels: ['none'], datasets: [{ data: [1], backgroundColor: ['#38bdf8', '#22c55e', '#fb923c', '#f472b6', '#a78bfa', '#facc15'] }] },
		options: {
			responsive: true,
			maintainAspectRatio: false,
			plugins: {
				legend: {
					position: 'right',
					labels: { color: '#94a3b8', boxWidth: 10, font: { size: 11 } }
				}
			}
		}
	});

	const ctxGauge = document.getElementById('reviewGauge').getContext('2d');
	reviewGaugeChart = new Chart(ctxGauge, {
		type: 'doughnut',
		data: { labels: ['Unreviewed', 'Reviewed'], datasets: [{ data: [1, 1], backgroundColor: ['#fb7185', '#34d399'], borderWidth: 0 }] },
		options: {
			cutout: '72%',
			responsive: true,
			maintainAspectRatio: false,
			plugins: { legend: { display: false }, tooltip: { enabled: false } }
		},
		plugins: [gaugeCenterTextPlugin]
	});

	const ctxRecent = document.getElementById('recentChart').getContext('2d');
	recentChart = new Chart(ctxRecent, {
		type: 'line',
		data: { labels: [], datasets: [{ label: 'Unreviewed', data: [], borderColor: '#38bdf8', backgroundColor: 'rgba(56, 189, 248, 0.25)', tension: 0.35, pointRadius: 3, pointBackgroundColor: '#38bdf8', fill: true }] },
		options: {
			responsive: true,
			maintainAspectRatio: false,
			plugins: { legend: { display: false } },
			scales: { x: { display: false }, y: { grid: { color: 'rgba(148,163,184,0.16)' }, ticks: { color: '#cbd5e1', font: { size: 10 } } } }
		}
	});
}

let _lastOpener = null;
function applySuggestedMatch() {
	if (!current || !current.suggested_animal) return false;
	document.querySelector('#species').value = current.suggested_animal.species_id;
	updateAnimalOptions(current.suggested_animal.species_id);
	const animalSelect = document.querySelector('#animal');
	if (!Array.from(animalSelect.options).some(o => Number(o.value) === current.suggested_animal.animal_id)) {
		const opt = document.createElement('option');
		opt.value = current.suggested_animal.animal_id;
		opt.textContent = `${current.suggested_animal.name} (suggested)`;
		animalSelect.prepend(opt);
	}
	animalSelect.value = current.suggested_animal.animal_id;
	showReferences();
	return true;
}

window.openReview = async (id, opener = null) => {
	_lastOpener = opener || document.activeElement;
	current = allQueue.find(x => x.id === id) || await get(`/api/detections/${id}`);
	if (!current) return;
	resetReviewForm();
	document.querySelector('#crop').src = `/media/detection/${id}`;
	let candidateText = `YOLO candidate: ${current.detected_label} (${(current.confidence * 100).toFixed(1)}%). Choose the actual species yourself.`;
	if (current.suggested_animal) {
		candidateText += ` Identity match: ${current.suggested_animal.name} (${(current.suggested_animal.score*100).toFixed(1)}%).`;
		if (current.suggested_animal.score >= 0.9) candidateText += ' Strong enough for quick confirm.';
	}
	document.querySelector('#candidate').textContent = candidateText;
	const select = document.querySelector('#species');
	select.innerHTML = '<option value="">Choose a species</option>' + species.map(s => `<option value="${s.id}">${escapeHtml(s.name)}</option>`).join('');
	const initialSpeciesId = current.suggested_species_id || current.species_id || null;
	if (initialSpeciesId) select.value = initialSpeciesId;
	updateAnimalOptions(initialSpeciesId);
	showReferences();
	// If there's a suggested animal, pre-select its species and populate animal select
	if (current.suggested_animal) {
		applySuggestedMatch();
	}
	const dialog = document.querySelector('#review');
	dialog.showModal();
	// focus the species select for keyboard users
	select.focus();
};

function showReferences() {
	const selected = species.find(s => s.id === Number(document.querySelector('#species').value));
	document.querySelector('#references').innerHTML = selected ? `<h3>Known ${escapeHtml(selected.name)} references</h3>${selected.references.map(path => `<img class="reference" src="/media/reference?path=${encodeURIComponent(path)}" alt="Reference image">`).join('')}` : '<div class="empty-state">Choose a species to compare its known reference images.</div>';
}

function resetReviewForm() {
	document.querySelector('#species').value = '';
	document.querySelector('#animal').innerHTML = '<option value="">Create new animal record</option>';
	document.querySelector('#individual_code').value = '';
	document.querySelector('#age').value = '';
	document.querySelector('#sex').value = '';
	document.querySelector('#note').value = '';
	showReferences();
}

document.querySelector('#species').onchange = () => {
	showReferences();
	updateAnimalOptions(Number(document.querySelector('#species').value) || null);
};
document.querySelector('.close').onclick = () => {
	const dialog = document.querySelector('#review');
	dialog.close();
	// return focus to opener
	if (_lastOpener && typeof _lastOpener.focus === 'function') _lastOpener.focus();
};

async function submit(accepted) {
	if (accepted && !document.querySelector('#species').value) {
		alert('Choose the confirmed species first.');
		return;
	}
	const speciesId = Number(document.querySelector('#species').value) || null;
	const animalValue = document.querySelector('#animal').value;
	const parsedAnimalId = animalValue ? Number(animalValue) : null;
	const selectedAnimal = Number.isFinite(parsedAnimalId) ? knownAnimals.find(a => a.id === parsedAnimalId) : null;
	const selectedSuggestion = current?.suggested_animal && Number(current.suggested_animal.animal_id) === parsedAnimalId
		? current.suggested_animal
		: null;
	const selectedAnimalSpeciesId = selectedAnimal?.species_id || selectedSuggestion?.species_id || null;
	const animalId = selectedAnimalSpeciesId === speciesId ? parsedAnimalId : null;
	try {
		const response = await fetch(`/api/detections/${current.id}/review`, {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				accepted,
				species_id: speciesId,
				note: document.querySelector('#note').value,
				reviewer: 'local user',
				animal_id: animalId,
				individual_code: document.querySelector('#individual_code').value || null,
				age: document.querySelector('#age').value || null,
				sex: document.querySelector('#sex').value || null,
			})
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to save the review.');
			return;
		}
		document.querySelector('#review').close();
		refresh();
	} catch (error) {
		alert(`Unable to save the review: ${error.message}`);
	}
}

document.querySelector('#accept').onclick = () => submit(true);
document.querySelector('#reject').onclick = () => submit(false);
document.querySelector('#use-suggestion').onclick = () => {
	if (!current || !current.suggested_animal) { alert('No suggestion available for this detection.'); return; }
	applySuggestedMatch();
	if (current.suggested_animal.score >= 0.9) {
		submit(true);
		return;
	}
	document.querySelector('#accept').focus();
};
document.querySelector('#reference').onclick = async () => {
	const selected = species.find(s => s.id === Number(document.querySelector('#species').value));
	if (!selected) { alert('Choose a species first.'); return; }
	const response = await fetch(`/api/detections/${current.id}/reference`, {
		method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ species_name: selected.name })
	});
	const body = await response.json().catch(() => ({}));
	if (!response.ok) { alert(body.error || 'Unable to add the reference image.'); return; }
	alert('Crop added. It will appear after the next refresh.');
	refresh();
};

const batchAcceptButton = document.querySelector('#batch-accept-identities');
if (batchAcceptButton) batchAcceptButton.onclick = async () => {
	if (!confirm('Auto-accept every unreviewed detection with a 90%+ individual ID match?')) return;
	batchAcceptButton.disabled = true;
	batchAcceptButton.textContent = 'Accepting...';
	try {
		const response = await fetch('/api/review/auto-accept-identities', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({ threshold: 0.9, min_margin: 0.03 })
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to batch accept identity matches.');
			return;
		}
		const accepted = body.accepted || [];
		const examples = accepted.slice(0, 5).map(item => `${item.animal_name || item.animal_id} (${(item.score * 100).toFixed(1)}%, +${((item.margin || 0) * 100).toFixed(1)}%)`);
		const suffix = examples.length ? `\n\n${examples.join('\n')}` : '';
		alert(`Auto-accepted ${accepted.length} detection(s).${suffix}`);
		await refresh();
	} finally {
		batchAcceptButton.disabled = false;
		batchAcceptButton.textContent = 'Batch accept 90% IDs';
	}
};

const fixMistakesButton = document.querySelector('#fix-detector-mistakes');
if (fixMistakesButton) fixMistakesButton.onclick = async () => {
	if (!confirm('Fix unreviewed cat/dog detections when identity matching strongly says Australian Magpie?')) return;
	fixMistakesButton.disabled = true;
	fixMistakesButton.textContent = 'Fixing...';
	try {
		const response = await fetch('/api/review/fix-detector-mistakes', {
			method: 'POST',
			headers: { 'Content-Type': 'application/json' },
			body: JSON.stringify({
				species_name: 'Australian Magpie',
				threshold: 0.85,
				min_margin: 0.03
			})
		});
		const body = await response.json().catch(() => ({}));
		if (!response.ok) {
			alert(body.error || 'Unable to fix detector mistakes.');
			return;
		}
		const fixed = body.fixed || [];
		const examples = fixed.slice(0, 5).map(item => `${item.animal_name || item.animal_id} (${(item.score * 100).toFixed(1)}%, +${((item.margin || 0) * 100).toFixed(1)}%)`);
		const suffix = examples.length ? `\n\n${examples.join('\n')}` : '';
		alert(`Fixed ${fixed.length} likely detector mistake(s).${suffix}`);
		await refresh();
	} finally {
		fixMistakesButton.disabled = false;
		fixMistakesButton.textContent = 'Fix likely magpie mistakes';
	}
};

document.querySelector('#review-unknown-birds').onclick = () => {
	const item = allQueue.find(candidate =>
		String(candidate.detected_label || '').toLowerCase() === 'bird'
		&& String(candidate.species_name || '').toLowerCase() === 'unknown bird'
	);
	if (!item) {
		alert('No unknown birds are waiting for review.');
		return;
	}
	openReview(item.id, document.querySelector('#review-unknown-birds'));
};

async function startScan({ fullRescan = false, fastScan = false } = {}) {
	if (fastScan && !confirm('Fast scan checks fewer frames at a smaller image size. Start quick scan now?')) return;
	if (fullRescan && !confirm('Full rescan will reprocess every configured video from frame 0, scan all dates and hours, and detect every animal class the model supports. Confirmed detections are kept. Start now?')) return;
	const response = await fetch('/api/scan', {
		method: 'POST',
		headers: { 'Content-Type': 'application/json' },
		body: JSON.stringify({ full_rescan: fullRescan, fast_scan: fastScan })
	});
	const body = await response.json().catch(() => ({}));
	if (!response.ok) {
		alert(body.error || 'Unable to start a scan.');
		return;
	}
	refresh();
}

const scanButton = document.querySelector('#scan');
const fastScanButton = document.querySelector('#fast-scan');
const fullRescanButton = document.querySelector('#full-rescan');
const stopScanButton = document.querySelector('#stop-scan');

if (scanButton) scanButton.onclick = () => startScan();
if (fastScanButton) fastScanButton.onclick = () => startScan({ fastScan: true });
if (fullRescanButton) fullRescanButton.onclick = () => startScan({ fullRescan: true });

// Stop scan button handler
if (stopScanButton) {
	stopScanButton.onclick = async () => {
		try {
			// POST to /api/scan/stop endpoint to cancel the running scan
			const resp = await fetch('/api/scan/stop', { method: 'POST' });
			if (resp.ok) {
				console.log('Scan stop request sent');
				stopScanButton.style.display = 'none';
			} else {
				alert('Failed to stop scan');
			}
		} catch (err) {
			console.error('Stop scan error:', err);
			alert('Error stopping scan: ' + err.message);
		}
	};
}

// Show/hide stop button based on scanner state
function updateStopButtonVisibility() {
	if (!stopScanButton) return;
	try {
		const scannerStateEl = document.querySelector('#scan-status-text');
		const isScanning = scannerStateEl && (
			scannerStateEl.textContent.toLowerCase().includes('scanning') ||
			scannerStateEl.textContent.toLowerCase().includes('running')
		);
		stopScanButton.style.display = isScanning ? 'inline-block' : 'none';
	} catch (e) {
		console.debug('updateStopButtonVisibility error', e);
	}
}

// lightbox helper
window.openLightbox = (src) => {
	if (document.querySelector('.lightbox')) return;
	const node = document.createElement('div'); node.className = 'lightbox';
	const closeButton = document.createElement('button');
	closeButton.className = 'close';
	closeButton.type = 'button';
	closeButton.textContent = 'x';
	const image = document.createElement('img');
	image.src = src;
	node.append(closeButton, image);
	closeButton.onclick = () => node.remove();
	node.onclick = (e) => { if (e.target === node) node.remove(); };
	document.body.appendChild(node);
};

// Focus trapping for lightbox
document.addEventListener('keydown', (e) => {
	const lb = document.querySelector('.lightbox');
	if (!lb) return;
	if (e.key === 'Escape') { lb.remove(); return; }
	if (e.key === 'Tab') {
		const focusable = lb.querySelectorAll('button,a,input,select,textarea,[tabindex]:not([tabindex="-1"])');
		if (focusable.length === 0) { e.preventDefault(); return; }
		const first = focusable[0];
		const last = focusable[focusable.length - 1];
		if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
		else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
	}
});

// filters and pagination handlers
document.querySelector('#search').oninput = () => { page = 1; renderQueue(applyFilters()); };
document.querySelector('#animal-search').oninput = (e) => { animalSearch = e.target.value; renderAnimalQuickFilters(knownAnimals); renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals))); };
document.querySelector('#animal-species-filter').onchange = (e) => { animalSpeciesFilter = e.target.value; renderAnimalQuickFilters(knownAnimals); renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals))); };
document.querySelector('#animal-sort').onchange = (e) => { animalSort = e.target.value; renderKnownAnimals(sortKnownAnimals(applyKnownAnimalFilters(knownAnimals))); };
document.querySelector('#filter-label').onchange = () => { page = 1; renderQueue(applyFilters()); };
document.querySelector('#filter-species').onchange = () => { page = 1; renderQueue(applyFilters()); };
document.querySelector('#per-page').onchange = (e) => { perPage = Number(e.target.value); page = 1; renderQueue(applyFilters()); };



// Ensure logs and basic scanner metrics update frequently even while a review
// dialog is open. Full refresh (which may disrupt open review dialogs) still
// runs on a slower cadence.
__safeRefresh();
// lightweight logs-only refresh (every 2s) so Scan Logs always show progress
// regardless of UI state
async function refreshLogsOnly() {
	try {
		// force no-cache to avoid any browser caching interfering with frequent polls
		const resp = await fetch('/api/status', { cache: 'no-store' });
		if (!resp.ok) throw new Error(`Status fetch failed: ${resp.status}`);
		const status = await resp.json();
		renderMetrics(status);
		renderLogs(status);
	} catch (err) {
		console.error('Unable to refresh scan logs:', err);
	}
}
setInterval(refreshLogsOnly, 2000);
setInterval(__safeRefresh, 5000);

// Server-Sent Events (SSE) hookup: subscribe to /api/scan/events and append
// incoming messages to the logs area and update the scan chart.
function startSSE() {
	if (typeof EventSource === 'undefined') return; // unsupported
	try {
		let es = new EventSource('/api/scan/events');
		const indicator = document.querySelector('#sse-indicator');
		const setIndicator = (state) => { if (indicator) indicator.textContent = state; };
		es.onopen = () => { setIndicator('Connected'); };
		es.onmessage = (e) => {
			// SSE payloads are JSON objects {type, text, timestamp, status}
			try {
				const payload = JSON.parse(e.data);
				if (payload.type === 'log') {
					// render structured log items into #logs-list for better readability
					const list = document.querySelector('#logs-list');
					const rawPre = document.querySelector('#logs');
					const ts = payload.timestamp || new Date().toISOString();
					const item = document.createElement('div');
					item.className = 'log-item';
					const text = payload.text || '';
					if (/error|exception|traceback/i.test(text)) item.classList.add('error');
					item.innerHTML = `<span class="ts">${escapeHtml(ts)}</span><span class="msg">${escapeHtml(text)}</span>`;
					if (list) {
						list.appendChild(item);
						// keep newest visible
						list.scrollTop = list.scrollHeight;
					}
					// keep legacy pre updated for fallback consumers
					if (rawPre) rawPre.textContent = (rawPre.textContent ? rawPre.textContent + '\n' : '') + (payload.text || '');
				}
				// update charts/metrics if status snapshot present
				if (payload.status) {
					try { renderMetrics(payload.status); } catch (e) { console.debug('renderMetrics failed', e); }
					try { renderLogs(payload.status); } catch (e) { console.debug('renderLogs failed', e); }
				} else {
					// fallback to polling for missing fields
					refreshLogsOnly();
				}
				// Prefer structured progress events (scan_progress / video_progress)
				if (payload.type && payload.type.startsWith('scan')) {
					updateStructuredProgress(payload);
				} else if (payload.progress) {
					// legacy fallback
					try {
						const p = payload.progress;
						updateStructuredProgress({
							videos_total: p.total,
							videos_processed: p.complete,
							processing: p.processing,
							failed: p.failed,
							percent_complete: p.percent_complete,
							current_video_name: payload.status && payload.status.current_video && payload.status.current_video.name,
							current_percent: p.current_percent,
							frames_processed: p.current_frame,
							frames_total: p.current_frame_total,
							fps: payload.status && payload.status.current_video && payload.status.current_video.fps
						});
					} catch (e) { console.debug('updateStructuredProgress fallback failed', e); }
				}
			} catch (err) {
				// not JSON - append raw
				const logsEl = document.querySelector('#logs');
				if (logsEl) {
					logsEl.textContent = (logsEl.textContent ? logsEl.textContent + '\n' : '') + e.data;
					logsEl.scrollTop = logsEl.scrollHeight;
				}
				refreshLogsOnly();
			}
		};
		es.onerror = (err) => {
			console.debug('SSE error, will attempt reconnect', err);
			setIndicator('Disconnected');
			try { es.close(); } catch (e) {}
			// attempt quick reconnect; escalate delay on repeated failures
			setTimeout(() => { setIndicator('Reconnecting'); startSSE(); }, 3000);
		};
	} catch (err) {
		console.debug('SSE start failed', err);
	}
}
// start SSE after DOM ready
function syncTopTabs() {
	const hash = window.location.hash || '#dashboard-overview';
	document.querySelectorAll('.header-actions a.button-link').forEach((tab) => {
		tab.classList.toggle('active-tab', tab.getAttribute('href') === hash);
	});
}

document.addEventListener('DOMContentLoaded', () => {
	startSSE();
	syncTopTabs();
	window.addEventListener('hashchange', syncTopTabs);
});

