const STATUS_CLASS_MAP = {
  OPERATING: 'cds--tag--green',
  DOWN: 'cds--tag--red',
  CLOSED: 'cds--tag--cool-gray',
  REFURBISHMENT: 'cds--tag--purple',
};

const THEME_CHART_PALETTES = {
  carbon: {
    'Early Entry': '#8a3ffc',
    Operating: '#0f62fe',
    'Extended Evening': '#009d9a',
    typical: '#8d8d8d',
    temp: '#ff832b',
    rain: '#4589ff',
    weekly: ['#4589ff', '#0f62fe', '#8a3ffc'],
    monthly: '#0f62fe',
  },
  editorial: {
    'Early Entry': '#7c3aed',
    Operating: '#1d4ed8',
    'Extended Evening': '#047857',
    typical: '#78716c',
    temp: '#d97706',
    rain: '#3b82f6',
    weekly: ['#60a5fa', '#1d4ed8', '#7c3aed'],
    monthly: '#1d4ed8',
  },
  swift: {
    'Early Entry': '#a855f7',
    Operating: '#c026d3',
    'Extended Evening': '#ec4899',
    typical: '#a78bfa',
    temp: '#f59e0b',
    rain: '#818cf8',
    weekly: ['#f472b6', '#c026d3', '#8b5cf6'],
    monthly: '#c026d3',
  },
  grogu: {
    'Early Entry': '#d6c3a5',
    Operating: '#7bae7f',
    'Extended Evening': '#4ade80',
    typical: '#9ca3af',
    temp: '#f59e0b',
    rain: '#60a5fa',
    weekly: ['#86efac', '#7bae7f', '#d6c3a5'],
    monthly: '#7bae7f',
  },
  kawaii: {
    'Early Entry': '#a78bfa',
    Operating: '#f472b6',
    'Extended Evening': '#38bdf8',
    typical: '#94a3b8',
    temp: '#fb923c',
    rain: '#60a5fa',
    weekly: ['#93c5fd', '#f472b6', '#c084fc'],
    monthly: '#f472b6',
  },
  'epcot-blueprint': {
    'Early Entry': '#67e8f9',
    Operating: '#facc15',
    'Extended Evening': '#93c5fd',
    typical: '#cbd5e1',
    temp: '#fb923c',
    rain: '#38bdf8',
    weekly: ['#93c5fd', '#facc15', '#67e8f9'],
    monthly: '#facc15',
  },
  'epcot-monorail': {
    'Early Entry': '#6366f1',
    Operating: '#e11d48',
    'Extended Evening': '#0ea5e9',
    typical: '#64748b',
    temp: '#f97316',
    rain: '#38bdf8',
    weekly: ['#fb7185', '#e11d48', '#6366f1'],
    monthly: '#e11d48',
  },
};

const parkRidesCache = new Map();
let currentState = {
  settings: { notificationsEnabled: true, ntfyServer: 'https://ntfy.sh', ntfyTopic: '', cooldownMinutes: 45 },
  trackedRides: [],
  lastPollAt: null,
  lastPollError: null,
  pollIntervalSeconds: 60,
};
let secondsLeft = 60;

const el = {
  notificationsEnabled: document.getElementById('notifications-enabled'),
  ntfyTopic: document.getElementById('ntfy-topic'),
  ntfyServer: document.getElementById('ntfy-server'),
  cooldownMinutes: document.getElementById('cooldown-minutes'),
  generateTopicBtn: document.getElementById('generate-topic-btn'),
  settingsForm: document.getElementById('settings-form'),
  saveSettingsBtn: document.getElementById('save-settings-btn'),
  testAlertBtn: document.getElementById('test-alert-btn'),
  settingsFeedback: document.getElementById('settings-feedback'),
  parkSelect: document.getElementById('park-select'),
  rideSelect: document.getElementById('ride-select'),
  addRideBtn: document.getElementById('add-ride-btn'),
  addRideForm: document.getElementById('add-ride-form'),
  dashboardGrid: document.getElementById('dashboard-grid'),
  refreshAllBtn: document.getElementById('refresh-all-btn'),
  countdown: document.getElementById('countdown'),
  errorBanner: document.getElementById('error-banner'),
  errorMessage: document.getElementById('error-message'),
  tabBtnLive: document.getElementById('tab-btn-live'),
  tabBtnWalkons: document.getElementById('tab-btn-walkons'),
  walkonsTabBadge: document.getElementById('walkons-tab-badge'),
  tabBtnHistory: document.getElementById('tab-btn-history'),
  tabBtnNotifications: document.getElementById('tab-btn-notifications'),
  tabPanelLive: document.getElementById('tab-panel-live'),
  tabPanelWalkons: document.getElementById('tab-panel-walkons'),
  tabPanelHistory: document.getElementById('tab-panel-history'),
  tabPanelNotifications: document.getElementById('tab-panel-notifications'),
  walkonsParkPills: document.getElementById('walkons-park-pills'),
  walkonsSubtitle: document.getElementById('walkons-subtitle'),
  walkonsList: document.getElementById('walkons-list'),
  historyRideSelect: document.getElementById('history-ride-select'),
  dayTodayBtn: document.getElementById('day-today-btn'),
  dayYesterdayBtn: document.getElementById('day-yesterday-btn'),
  operatingWindows: document.getElementById('operating-windows'),
  dailyChartTitle: document.getElementById('daily-chart-title'),
  weatherSummary: document.getElementById('weather-summary'),
  chartDaily: document.getElementById('chart-daily'),
  chartWeekly: document.getElementById('chart-weekly'),
  chartMonthly: document.getElementById('chart-monthly'),
  themeDesktopSelect: document.getElementById('theme-desktop-select'),
  themeMobileSelect: document.getElementById('theme-mobile-select'),
  themeColorSelect: document.getElementById('theme-color-select'),
  addRideSection: document.getElementById('add-ride-section'),
  toggleAddRideBtn: document.getElementById('toggle-add-ride-btn'),
  securitySection: document.getElementById('security-section'),
  logoutBtn: document.getElementById('logout-btn'),
  kioskClock: document.getElementById('kiosk-clock'),
  qrCodeFrame: document.getElementById('qr-code-frame'),
  qrUriText: document.getElementById('qr-uri-text'),
  exportRideCsvBtn: document.getElementById('export-ride-csv-btn'),
  exportRideJsonBtn: document.getElementById('export-ride-json-btn'),
  exportAllCsvBtn: document.getElementById('export-all-csv-btn'),
  exportAllJsonBtn: document.getElementById('export-all-json-btn'),
  toastContainer: document.getElementById('toast-container'),
  historyDateInput: document.getElementById('history-date-input'),
  typicalOverlayToggle: document.getElementById('typical-overlay-toggle'),
  typicalOverlayLabel: document.getElementById('typical-overlay-label'),
  heatmapBestWindows: document.getElementById('heatmap-best-windows'),
  heatmapContainer: document.getElementById('heatmap-container'),
  tripRecapCard: document.getElementById('trip-recap-card'),
  recapHeadline: document.getElementById('recap-headline'),
  recapStatsGrid: document.getElementById('recap-stats-grid'),
  recapLogList: document.getElementById('recap-log-list'),
  historyManualSection: document.getElementById('history-manual-waits-section'),
  historyManualStats: document.getElementById('history-manual-stats'),
  historyManualList: document.getElementById('history-manual-list'),
};

const WALKON_PARK_STORAGE_KEY = 'wdw_walkon_park';

function loadSavedWalkOnPark() {
  try {
    const saved = localStorage.getItem(WALKON_PARK_STORAGE_KEY);
    if (saved && el.walkonsParkPills?.querySelector(`button[data-walkon-park="${saved}"]`)) {
      return saved;
    }
  } catch (_) {}
  return 'all';
}

function syncWalkOnParkPills() {
  if (!el.walkonsParkPills) return;
  for (const pill of el.walkonsParkPills.querySelectorAll('button[data-walkon-park]')) {
    const active = pill.dataset.walkonPark === selectedWalkOnPark;
    pill.className = active
      ? 'cds--btn cds--btn--primary cds--btn--sm'
      : 'cds--btn cds--btn--secondary cds--btn--sm';
  }
}

let activeTab = 'live';
let selectedWalkOnPark = loadSavedWalkOnPark();
syncWalkOnParkPills();
let walkOnSnapshot = null;
let lastWalkOnsSignature = null;
let historyDay = 'today'; // 'today' | 'yesterday' | 'custom'
let historyCustomDate = '';
let showTypicalOverlay = true;
let lastHistoryPayload = null;
let lastDashboardSignature = null;
let lastHistorySelectSignature = null;
let lastHistoryLoadedPollAt = null;
let lastRecapSignature = null;
let isLoadingState = false;
let sseConnected = false;
let eventSource = null;
let sseReconnectTimer = null;
let lastFallbackPollMs = 0;
const rideCardMap = new Map();
const pendingThresholdTimers = new Map();
const chartInstances = { daily: null, weekly: null, monthly: null };

function getCarbonTheme() {
  return document.body.classList.contains('cds--g100') ? 'g100' : 'g10';
}

function getThemePalette() {
  const key = document.body.dataset.theme || 'carbon';
  return THEME_CHART_PALETTES[key] || THEME_CHART_PALETTES.carbon;
}

function showToast(message, options = {}) {
  if (!el.toastContainer) return;
  const { actionLabel, onAction, durationMs = 5000 } = options;
  const toast = document.createElement('div');
  toast.className = 'toast-item';

  const text = document.createElement('span');
  text.textContent = message;
  toast.appendChild(text);

  let dismissed = false;
  const dismiss = () => {
    if (dismissed) return;
    dismissed = true;
    toast.remove();
  };

  if (actionLabel && typeof onAction === 'function') {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'toast-undo-btn';
    btn.textContent = actionLabel;
    btn.addEventListener('click', () => {
      dismiss();
      onAction();
    });
    toast.appendChild(btn);
  }

  el.toastContainer.appendChild(toast);
  setTimeout(dismiss, durationMs);
}

function formatTime(isoString, includeSeconds = true) {
  if (!isoString) return '--';
  const date = new Date(isoString);
  return Number.isNaN(date.getTime())
    ? '--'
    : date.toLocaleTimeString(
        [],
        includeSeconds
          ? { hour: 'numeric', minute: '2-digit', second: '2-digit' }
          : { hour: 'numeric', minute: '2-digit' }
      );
}

function formatDurationMinutes(minutes) {
  const abs = Math.abs(Math.round(minutes));
  if (abs < 60) return `${abs} min`;
  const h = Math.floor(abs / 60);
  const m = abs % 60;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

function formatElapsedClock(startedIso) {
  const startMs = new Date(startedIso).getTime();
  if (Number.isNaN(startMs)) return '00:00';
  const totalSec = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const pad = (n) => String(n).padStart(2, '0');
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`;
}

function showError(message) {
  el.errorMessage.textContent = message;
  el.errorBanner.classList.add('is-visible');
}

function clearError() {
  el.errorBanner.classList.remove('is-visible');
}

function setSettingsFeedback(message) {
  el.settingsFeedback.textContent = message;
}

async function apiFetch(url, options = {}) {
  const { timeoutMs = 12000, headers, ...rest } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetch(url, {
      headers: { 'Content-Type': 'application/json', ...(headers || {}) },
      signal: controller.signal,
      ...rest,
    });
    if (resp.status === 401) {
      disconnectSSE();
      window.location.replace('/login');
      throw new Error('Authentication required');
    }
    if (!resp.ok) {
      let detail = `HTTP ${resp.status}`;
      try {
        const errData = await resp.json();
        if (errData.detail) detail = errData.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    return await resp.json();
  } catch (err) {
    if (err && err.name === 'AbortError') {
      throw new Error('Request timed out — check your connection/VPN.');
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

function buildNtfyUri(server, topic) {
  const cleanTopic = (topic || '').trim().replace(/^\/+/, '');
  if (!cleanTopic) return '';
  let host = (server || 'https://ntfy.sh').trim().replace(/^https?:\/\//i, '').replace(/\/+$/, '');
  if (!host) host = 'ntfy.sh';
  return `ntfy://${host}/${cleanTopic}`;
}

function renderNtfyQRCode() {
  if (!el.qrCodeFrame || !el.qrUriText) return;
  const uri = buildNtfyUri(el.ntfyServer.value, el.ntfyTopic.value);
  if (!uri) {
    el.qrCodeFrame.innerHTML = '<span class="qr-placeholder">Enter an ntfy topic to generate a QR code.</span>';
    el.qrUriText.textContent = '';
    return;
  }
  el.qrUriText.textContent = uri;
  if (window.WDWQR && typeof window.WDWQR.renderSVG === 'function') {
    try {
      el.qrCodeFrame.innerHTML = window.WDWQR.renderSVG(uri);
    } catch (_) {
      el.qrCodeFrame.innerHTML = '<span class="qr-placeholder">Topic is too long for QR code.</span>';
    }
  }
}

function populateSettingsForm(settings) {
  el.notificationsEnabled.checked = settings.notificationsEnabled !== false;
  el.ntfyTopic.value = settings.ntfyTopic || '';
  el.ntfyServer.value = settings.ntfyServer || 'https://ntfy.sh';
  el.cooldownMinutes.value = String(settings.cooldownMinutes || 45);
  renderNtfyQRCode();
}

function applyState(state, syncSettingsForm = false) {
  currentState = state;
  if (state.lastPollError) {
    showError(`Background poll error: ${state.lastPollError}`);
  } else {
    clearError();
  }
  if (syncSettingsForm) {
    populateSettingsForm(state.settings);
  }
  if (el.securitySection) {
    el.securitySection.style.display = state.authEnabled ? '' : 'none';
  }
  const dashboardSignature = JSON.stringify({
    lastPollAt: state.lastPollAt,
    trackedRides: state.trackedRides,
    activeTimers: state.activeTimers || [],
    ntfyTopic: state.settings?.ntfyTopic || '',
    notificationsEnabled: state.settings?.notificationsEnabled !== false,
  });
  if (dashboardSignature !== lastDashboardSignature) {
    lastDashboardSignature = dashboardSignature;
    renderDashboard();
  }
  renderTripRecap();
  if (state.walkOns) {
    walkOnSnapshot = state.walkOns;
    renderWalkOns();
  }
  populateHistoryRideSelect();
  if (
    activeTab === 'history' &&
    (historyDay === 'today' || !lastHistoryPayload) &&
    state.lastPollAt !== lastHistoryLoadedPollAt
  ) {
    loadHistory();
  }
  const cachedRides = parkRidesCache.get(el.parkSelect.value);
  if (cachedRides) renderRideOptions(cachedRides);
}

function computeSecondsRemaining() {
  const interval = currentState.pollIntervalSeconds || 60;
  if (!currentState.lastPollAt) return interval;
  const lastMs = new Date(currentState.lastPollAt).getTime();
  if (Number.isNaN(lastMs)) return interval;
  const elapsedSec = Math.floor((Date.now() - lastMs) / 1000);
  return Math.max(0, interval - elapsedSec);
}

function syncCountdownDisplay() {
  if (isLoadingState) return;
  const remaining = computeSecondsRemaining();
  secondsLeft = remaining;
  if (remaining > 0) {
    el.countdown.textContent = `Next check in ${remaining}s`;
  } else {
    el.countdown.textContent = sseConnected ? 'Updating…' : 'Checking…';
  }
}

function disconnectSSE() {
  sseConnected = false;
  if (sseReconnectTimer) {
    clearTimeout(sseReconnectTimer);
    sseReconnectTimer = null;
  }
  if (eventSource) {
    try { eventSource.close(); } catch (_) {}
    eventSource = null;
  }
}

function connectSSE() {
  if (typeof EventSource === 'undefined' || document.visibilityState === 'hidden') {
    sseConnected = false;
    return;
  }
  disconnectSSE();

  let firstEventSynced = false;
  const es = new EventSource('/api/events');
  eventSource = es;

  es.onopen = () => {
    sseConnected = true;
  };

  es.addEventListener('state', (evt) => {
    try {
      const state = JSON.parse(evt.data);
      sseConnected = true;
      applyState(state, !firstEventSynced);
      firstEventSynced = true;
      syncCountdownDisplay();
    } catch (_) {}
  });

  es.onerror = () => {
    sseConnected = false;
    if (es.readyState === EventSource.CLOSED && !sseReconnectTimer && document.visibilityState === 'visible') {
      sseReconnectTimer = setTimeout(() => {
        sseReconnectTimer = null;
        if (navigator.onLine && document.visibilityState === 'visible') connectSSE();
      }, 5000);
    }
  };
}

async function loadState(syncSettingsForm = false) {
  if (isLoadingState) return;
  isLoadingState = true;
  el.countdown.textContent = 'Checking…';
  try {
    const state = await apiFetch('/api/state');
    applyState(state, syncSettingsForm);
    syncCountdownDisplay();
  } catch (err) {
    showError(err instanceof Error ? err.message : 'Unable to load tracker state');
    secondsLeft = Math.min(15, currentState.pollIntervalSeconds || 60);
    el.countdown.textContent = `Retry in ${secondsLeft}s`;
  } finally {
    isLoadingState = false;
  }
}

async function loadRidesForPark(parkId) {
  el.rideSelect.disabled = true;
  el.addRideBtn.disabled = true;
  el.rideSelect.innerHTML = '<option value="">Loading rides…</option>';

  try {
    let rides = parkRidesCache.get(parkId);
    if (!rides) {
      const data = await apiFetch(`/api/parks/${parkId}/rides`);
      rides = data.rides || [];
      parkRidesCache.set(parkId, rides);
    }
    renderRideOptions(rides);
  } catch (err) {
    el.rideSelect.innerHTML = '<option value="">Unable to load rides</option>';
    showError(err instanceof Error ? err.message : 'Network error loading rides');
  }
}

function renderRideOptions(rides) {
  const trackedIds = new Set(currentState.trackedRides.map((r) => r.id));
  el.rideSelect.innerHTML = '';

  if (rides.length === 0) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = 'No attractions found';
    el.rideSelect.appendChild(opt);
    el.rideSelect.disabled = true;
    el.addRideBtn.disabled = true;
    return;
  }

  let hasAvailable = false;
  for (const ride of rides) {
    const opt = document.createElement('option');
    opt.value = ride.id;
    const alreadyTracked = trackedIds.has(ride.id);
    opt.textContent = alreadyTracked ? `${ride.name} (Added)` : ride.name;
    opt.disabled = alreadyTracked;
    if (!alreadyTracked && !hasAvailable) {
      opt.selected = true;
      hasAvailable = true;
    }
    el.rideSelect.appendChild(opt);
  }

  el.rideSelect.disabled = false;
  el.addRideBtn.disabled = !hasAvailable;
}

function createMetaItem(label, value) {
  const wrapper = document.createElement('div');
  const labelEl = document.createElement('p');
  labelEl.className = 'meta-label';
  labelEl.textContent = label;
  const valueEl = document.createElement('p');
  valueEl.className = 'meta-value';
  valueEl.textContent = value;
  wrapper.append(labelEl, valueEl);
  return { wrapper, labelEl, valueEl };
}

function createRideCard(ride) {
  const card = document.createElement('article');
  card.className = 'cds--tile wait-card';
  card.dataset.rideId = ride.id;

  const top = document.createElement('div');

  // Header
  const header = document.createElement('div');
  header.className = 'card-header';

  const titleWrap = document.createElement('div');
  const parkLabel = document.createElement('p');
  parkLabel.className = 'park-label';

  const title = document.createElement('h3');
  title.className = 'ride-title';
  titleWrap.append(parkLabel, title);

  const statusTag = document.createElement('span');
  const statusLabel = document.createElement('span');
  statusLabel.className = 'cds--tag__label';
  statusTag.appendChild(statusLabel);

  header.append(titleWrap, statusTag);

  // Wait readout
  const waitDisplay = document.createElement('div');
  waitDisplay.className = 'wait-display';
  const waitNumber = document.createElement('span');
  waitNumber.className = 'wait-number';
  const waitUnit = document.createElement('span');
  waitUnit.className = 'wait-unit';
  waitDisplay.append(waitNumber, waitUnit);

  // Metadata
  const metaGrid = document.createElement('div');
  metaGrid.className = 'meta-grid';
  const metaQueue = createMetaItem('Lightning Lane', 'N/A');
  const metaSingle = createMetaItem('Single Rider', 'N/A');
  const metaApiUpdated = createMetaItem('API Updated', '--');
  const metaServerChecked = createMetaItem('Server Checked', '--');
  metaGrid.append(
    metaQueue.wrapper,
    metaSingle.wrapper,
    metaApiUpdated.wrapper,
    metaServerChecked.wrapper,
  );

  // Per-ride alert configuration
  const alertBox = document.createElement('div');
  alertBox.className = 'alert-box';

  const alertRow = document.createElement('div');
  alertRow.className = 'alert-row';

  const toggleLabel = document.createElement('label');
  toggleLabel.className = 'alert-toggle-label';

  const checkbox = document.createElement('input');
  checkbox.type = 'checkbox';

  const toggleText = document.createElement('span');
  toggleText.textContent = 'Notify when ≤';
  toggleLabel.append(checkbox, toggleText);

  const thresholdWrap = document.createElement('div');
  thresholdWrap.className = 'threshold-input-wrap';

  const minusBtn = document.createElement('button');
  minusBtn.type = 'button';
  minusBtn.className = 'stepper-btn';
  minusBtn.textContent = '−';
  minusBtn.setAttribute('aria-label', 'Decrease threshold by 5 minutes');

  const thresholdInput = document.createElement('input');
  thresholdInput.type = 'number';
  thresholdInput.min = '5';
  thresholdInput.max = '300';
  thresholdInput.step = '5';
  thresholdInput.className = 'threshold-input';

  const plusBtn = document.createElement('button');
  plusBtn.type = 'button';
  plusBtn.className = 'stepper-btn';
  plusBtn.textContent = '+';
  plusBtn.setAttribute('aria-label', 'Increase threshold by 5 minutes');

  const minUnit = document.createElement('span');
  minUnit.textContent = 'min';
  thresholdWrap.append(minusBtn, thresholdInput, plusBtn, minUnit);

  alertRow.append(toggleLabel, thresholdWrap);
  alertBox.appendChild(alertRow);

  const alertMeta = document.createElement('p');
  alertMeta.className = 'alert-meta';
  alertBox.appendChild(alertMeta);

  const saveRideAlert = async () => {
    const raw = Number(thresholdInput.value) || 45;
    const snapped = Math.round(raw / 5) * 5;
    const parsedThreshold = Math.max(5, Math.min(300, snapped));
    thresholdInput.value = String(parsedThreshold);
    try {
      await apiFetch(`/api/rides/${ride.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          alertEnabled: checkbox.checked,
          thresholdMinutes: parsedThreshold,
        }),
      });
      if (!sseConnected) await loadState(false);
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Failed to update alert rule');
    }
  };

  const scheduleDebouncedThresholdSave = () => {
    const prev = pendingThresholdTimers.get(ride.id);
    if (prev) clearTimeout(prev);
    const timerId = setTimeout(async () => {
      pendingThresholdTimers.delete(ride.id);
      await saveRideAlert();
    }, 350);
    pendingThresholdTimers.set(ride.id, timerId);
  };

  const stepThreshold = (delta) => {
    const cur = Number(thresholdInput.value) || 45;
    const next = Math.max(5, Math.min(300, Math.round((cur + delta) / 5) * 5));
    thresholdInput.value = String(next);
    scheduleDebouncedThresholdSave();
  };

  minusBtn.addEventListener('click', () => stepThreshold(-5));
  plusBtn.addEventListener('click', () => stepThreshold(5));
  checkbox.addEventListener('change', saveRideAlert);
  thresholdInput.addEventListener('change', saveRideAlert);

  // Active In-Line Queue Timer Banner
  const timerBanner = document.createElement('div');
  timerBanner.className = 'queue-timer-banner';
  const timerInfo = document.createElement('div');
  const timerClock = document.createElement('div');
  timerClock.className = 'queue-timer-clock';
  const timerSub = document.createElement('div');
  timerSub.className = 'queue-timer-sub';
  timerInfo.append(timerClock, timerSub);

  const timerActions = document.createElement('div');
  timerActions.className = 'queue-timer-actions';
  const boardedBtn = document.createElement('button');
  boardedBtn.type = 'button';
  boardedBtn.className = 'cds--btn cds--btn--primary cds--btn--sm';
  boardedBtn.textContent = 'Boarded!';
  const cancelTimerBtn = document.createElement('button');
  cancelTimerBtn.type = 'button';
  cancelTimerBtn.className = 'cds--btn cds--btn--secondary cds--btn--sm';
  cancelTimerBtn.textContent = 'Cancel';
  timerActions.append(boardedBtn, cancelTimerBtn);
  timerBanner.append(timerInfo, timerActions);

  top.append(header, waitDisplay, metaGrid, timerBanner, alertBox);

  // Actions
  const actions = document.createElement('div');
  actions.className = 'card-actions';

  const inLineBtn = document.createElement('button');
  inLineBtn.type = 'button';
  inLineBtn.className = 'cds--btn cds--btn--tertiary cds--btn--sm';
  inLineBtn.textContent = "I'm in line";

  const entry = {
    card,
    rideSnapshot: ride,
    refs: {
      parkLabel,
      title,
      statusTag,
      statusLabel,
      waitNumber,
      waitUnit,
      metaQueue,
      metaSingle,
      metaApiUpdated,
      metaServerChecked,
      timerBanner,
      timerClock,
      timerSub,
      inLineBtn,
      checkbox,
      thresholdInput,
      alertMeta,
    },
  };

  inLineBtn.addEventListener('click', async () => {
    inLineBtn.disabled = true;
    try {
      const res = await apiFetch(`/api/timers/${ride.id}/start`, { method: 'POST' });
      applyState(res.state, false);
      showToast(`Timer started for ${entry.rideSnapshot.name}`);
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Unable to start queue timer');
    } finally {
      inLineBtn.disabled = false;
    }
  });

  boardedBtn.addEventListener('click', async () => {
    boardedBtn.disabled = true;
    try {
      const res = await apiFetch(`/api/timers/${ride.id}/finish`, { method: 'POST' });
      applyState(res.state, false);
      const log = res.log;
      const postedNote =
        typeof log.postedWaitMinutes === 'number'
          ? ` (posted ${log.postedWaitMinutes} min)`
          : '';
      showToast(`Logged ${log.actualWaitMinutes} min actual wait${postedNote}!`);
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Unable to finish queue timer');
    } finally {
      boardedBtn.disabled = false;
    }
  });

  cancelTimerBtn.addEventListener('click', async () => {
    try {
      const res = await apiFetch(`/api/timers/${ride.id}/cancel`, { method: 'POST' });
      applyState(res.state, false);
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Unable to cancel queue timer');
    }
  });

  const removeBtn = document.createElement('button');
  removeBtn.type = 'button';
  removeBtn.className = 'cds--btn cds--btn--danger-ghost cds--btn--sm';
  removeBtn.textContent = 'Remove';
  removeBtn.addEventListener('click', async () => {
    const removed = { ...entry.rideSnapshot };
    try {
      const state = await apiFetch(`/api/rides/${ride.id}`, { method: 'DELETE' });
      applyState(state, false);
      showToast(`Removed ${removed.name}`, {
        actionLabel: 'Undo',
        durationMs: 5500,
        onAction: async () => {
          try {
            const restored = await apiFetch('/api/rides', {
              method: 'POST',
              body: JSON.stringify({
                id: removed.id,
                name: removed.name,
                parkId: removed.parkId,
                alertEnabled: Boolean(removed.alertEnabled),
                thresholdMinutes: Number(removed.thresholdMinutes) || 45,
              }),
            });
            applyState(restored, false);
          } catch (undoErr) {
            showError(undoErr instanceof Error ? undoErr.message : 'Unable to restore ride');
          }
        },
      });
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Failed to remove ride');
    }
  });

  actions.append(inLineBtn, removeBtn);
  card.append(top, actions);

  return entry;
}

function patchRideCard(entry, ride, activeTimer) {
  entry.rideSnapshot = ride;
  const { card, refs } = entry;
  const live = ride.live;
  card.dataset.park = ride.parkName || '';
  const status = live?.status || 'LOADING';
  const standbyWait = live?.queue?.STANDBY?.waitTime;
  if (status !== 'OPERATING' || typeof standbyWait !== 'number') {
    card.dataset.waitTone = 'down';
  } else if (standbyWait <= 30) {
    card.dataset.waitTone = 'short';
  } else if (standbyWait <= 55) {
    card.dataset.waitTone = 'moderate';
  } else {
    card.dataset.waitTone = 'busy';
  }

  refs.parkLabel.textContent = ride.parkName || 'Walt Disney World';
  refs.title.textContent = live?.name || ride.name;
  refs.statusTag.className = `cds--tag ${STATUS_CLASS_MAP[status] || 'cds--tag--cool-gray'}`;
  refs.statusLabel.textContent = status;

  if (typeof standbyWait === 'number') {
    refs.waitNumber.textContent = String(standbyWait);
    refs.waitUnit.textContent = 'min';
  } else {
    refs.waitNumber.textContent = '--';
    refs.waitUnit.textContent = status === 'OPERATING' ? 'min' : '';
  }

  const paid = live?.queue?.PAID_RETURN_TIME;
  const returnQueue = live?.queue?.RETURN_TIME;
  let queueLabel = 'Lightning Lane';
  let queueValue = 'N/A';
  if (paid) {
    const price = paid.price?.formatted ? ` (${paid.price.formatted})` : '';
    queueValue = `${paid.state || 'N/A'}${price}`;
  } else if (returnQueue) {
    queueLabel = 'Return Time';
    queueValue = returnQueue.state || 'N/A';
  }
  refs.metaQueue.labelEl.textContent = queueLabel;
  refs.metaQueue.valueEl.textContent = queueValue;

  const singleRider = live?.queue?.SINGLE_RIDER?.waitTime;
  refs.metaSingle.valueEl.textContent = typeof singleRider === 'number' ? `${singleRider} min` : 'N/A';
  refs.metaApiUpdated.valueEl.textContent = formatTime(live?.lastUpdated);
  refs.metaServerChecked.valueEl.textContent = formatTime(currentState.lastPollAt);

  if (activeTimer) {
    refs.timerBanner.classList.add('is-active');
    refs.timerClock.textContent = `In line: ${formatElapsedClock(activeTimer.startedAt)}`;
    refs.timerSub.textContent =
      typeof activeTimer.postedWaitMinutes === 'number'
        ? `Posted wait: ${activeTimer.postedWaitMinutes} min`
        : 'Tracking actual wait';
    refs.inLineBtn.style.display = 'none';
  } else {
    refs.timerBanner.classList.remove('is-active');
    refs.inLineBtn.style.display = '';
  }

  if (document.activeElement !== refs.checkbox) {
    refs.checkbox.checked = Boolean(ride.alertEnabled);
  }
  if (document.activeElement !== refs.thresholdInput && !pendingThresholdTimers.has(ride.id)) {
    refs.thresholdInput.value = String(ride.thresholdMinutes ?? 45);
  }

  if (currentState.settings.notificationsEnabled === false) {
    refs.alertMeta.textContent = ride.alertEnabled
      ? 'All notifications paused in Settings tab'
      : 'Alert off (all notifications paused)';
  } else if (ride.alertEnabled && !currentState.settings.ntfyTopic) {
    refs.alertMeta.textContent = 'Set an ntfy topic in Settings tab to receive alerts.';
  } else if (ride.lastAlertedAt) {
    refs.alertMeta.textContent = `Last alerted: ${formatTime(ride.lastAlertedAt)}`;
  } else {
    refs.alertMeta.textContent = ride.alertEnabled ? 'Alert armed' : 'Alert off';
  }
}

function renderDashboard() {
  const rides = currentState.trackedRides || [];
  if (rides.length === 0) {
    rideCardMap.clear();
    el.dashboardGrid.innerHTML = '';
    const empty = document.createElement('div');
    empty.className = 'cds--tile empty-state';
    empty.textContent = 'No rides tracked yet. Pick a park and ride above to add one.';
    el.dashboardGrid.appendChild(empty);
    return;
  }

  const emptyEl = el.dashboardGrid.querySelector('.empty-state');
  if (emptyEl) emptyEl.remove();

  const activeIds = new Set(rides.map((r) => r.id));
  for (const [rideId, entry] of rideCardMap.entries()) {
    if (!activeIds.has(rideId)) {
      entry.card.remove();
      rideCardMap.delete(rideId);
    }
  }

  const timersByRide = new Map((currentState.activeTimers || []).map((t) => [t.rideId, t]));

  rides.forEach((ride, idx) => {
    let entry = rideCardMap.get(ride.id);
    if (!entry) {
      entry = createRideCard(ride);
      rideCardMap.set(ride.id, entry);
    }
    patchRideCard(entry, ride, timersByRide.get(ride.id) || null);

    const currentAtIdx = el.dashboardGrid.children[idx];
    if (currentAtIdx !== entry.card) {
      el.dashboardGrid.insertBefore(entry.card, currentAtIdx || null);
    }
  });
}

function renderTripRecap() {
  const summary = currentState.rideLogsSummary;
  const sig = JSON.stringify(summary);
  if (sig === lastRecapSignature) return;
  lastRecapSignature = sig;

  if (!summary || !summary.allTime || summary.allTime.count === 0) {
    el.tripRecapCard.classList.add('is-hidden');
    return;
  }

  el.tripRecapCard.classList.remove('is-hidden');
  const primary = summary.today.count > 0 ? summary.today : summary.allTime;
  const labelScope = summary.today.count > 0 ? 'Today' : 'Trip total';
  const diffText =
    primary.savedMinutes >= 0
      ? `saved ${formatDurationMinutes(primary.savedMinutes)}`
      : `${formatDurationMinutes(primary.savedMinutes)} longer than posted`;

  el.recapHeadline.textContent =
    `${labelScope}: ${primary.count} ride${primary.count === 1 ? '' : 's'} · ` +
    `${Math.round(primary.totalPostedMinutes)} min posted · ` +
    `${Math.round(primary.totalActualMinutes)} min actual — ${diffText}!`;

  const stats = [
    { label: 'Rides Timed (Today)', value: String(summary.today.count) },
    {
      label: 'Posted vs. Actual (Today)',
      value: `${Math.round(summary.today.totalPostedMinutes)}m / ${Math.round(summary.today.totalActualMinutes)}m`,
    },
    {
      label: 'Time Saved (Today)',
      value: `${summary.today.savedMinutes >= 0 ? '−' : '+'}${formatDurationMinutes(summary.today.savedMinutes)}`,
    },
    { label: 'All-Time Rides Timed', value: String(summary.allTime.count) },
  ];

  el.recapStatsGrid.innerHTML = '';
  for (const st of stats) {
    const box = document.createElement('div');
    box.className = 'weather-stat';
    const lbl = document.createElement('p');
    lbl.className = 'weather-stat-label';
    lbl.textContent = st.label;
    const val = document.createElement('p');
    val.className = 'weather-stat-value';
    val.textContent = st.value;
    box.append(lbl, val);
    el.recapStatsGrid.appendChild(box);
  }

  el.recapLogList.innerHTML = '';
  for (const log of summary.recentLogs || []) {
    const row = document.createElement('div');
    row.className = 'recap-log-row';

    const info = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = `${log.rideName} `;
    const meta = document.createElement('span');
    meta.className = 'recap-log-meta';
    const postedStr =
      typeof log.postedWaitMinutes === 'number' ? `Posted ${log.postedWaitMinutes}m → ` : '';
    meta.textContent = `${log.parkName} · ${postedStr}Actual ${log.actualWaitMinutes}m (${formatTime(log.boardedAt, false)})`;
    info.append(title, meta);

    const delBtn = document.createElement('button');
    delBtn.type = 'button';
    delBtn.className = 'cds--btn cds--btn--danger-ghost cds--btn--sm';
    delBtn.textContent = 'Delete';
    delBtn.addEventListener('click', async () => {
      try {
        const res = await apiFetch(`/api/ride-logs/${log.id}`, { method: 'DELETE' });
        applyState(res.state, false);
      } catch (err) {
        showError(err instanceof Error ? err.message : 'Unable to delete log');
      }
    });

    row.append(info, delBtn);
    el.recapLogList.appendChild(row);
  }
}

el.generateTopicBtn.addEventListener('click', () => {
  const bytes = new Uint8Array(6);
  if (window.crypto && typeof window.crypto.getRandomValues === 'function') {
    window.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  }
  const randomHex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  el.ntfyTopic.value = `wdw-trip-${randomHex}`;
  renderNtfyQRCode();
  setSettingsFeedback('Generated a new topic — click Save settings to apply.');
});

el.ntfyTopic.addEventListener('input', renderNtfyQRCode);
el.ntfyServer.addEventListener('input', renderNtfyQRCode);

async function saveSettingsPayload() {
  await apiFetch('/api/settings', {
    method: 'PUT',
    body: JSON.stringify({
      notificationsEnabled: el.notificationsEnabled.checked,
      ntfyTopic: el.ntfyTopic.value.trim(),
      ntfyServer: el.ntfyServer.value.trim() || 'https://ntfy.sh',
      cooldownMinutes: Number(el.cooldownMinutes.value) || 45,
    }),
  });
}

el.notificationsEnabled.addEventListener('change', async () => {
  setSettingsFeedback('Saving…');
  try {
    await saveSettingsPayload();
    await loadState(true);
    setSettingsFeedback(
      el.notificationsEnabled.checked
        ? 'All trip notifications enabled.'
        : 'All trip notifications paused (ride settings kept).'
    );
  } catch (err) {
    setSettingsFeedback('');
    showError(err instanceof Error ? err.message : 'Failed to update notifications setting');
  }
});

el.settingsForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  el.saveSettingsBtn.disabled = true;
  setSettingsFeedback('Saving…');
  try {
    await saveSettingsPayload();
    await loadState(true);
    setSettingsFeedback('Settings saved.');
  } catch (err) {
    setSettingsFeedback('');
    showError(err instanceof Error ? err.message : 'Failed to save settings');
  } finally {
    el.saveSettingsBtn.disabled = false;
  }
});

el.testAlertBtn.addEventListener('click', async () => {
  el.testAlertBtn.disabled = true;
  setSettingsFeedback('Saving & sending test notification…');
  try {
    await saveSettingsPayload();
    await apiFetch('/api/test-alert', { method: 'POST' });
    await loadState(true);
    setSettingsFeedback('Test notification sent! Check your ntfy app.');
  } catch (err) {
    setSettingsFeedback('');
    showError(err instanceof Error ? err.message : 'Test notification failed');
  } finally {
    el.testAlertBtn.disabled = false;
  }
});

el.parkSelect.addEventListener('change', (e) => {
  loadRidesForPark(e.target.value);
});

el.addRideForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const rideId = el.rideSelect.value;
  const parkId = el.parkSelect.value;
  if (!rideId) return;

  const rides = parkRidesCache.get(parkId) || [];
  const selectedRide = rides.find((r) => r.id === rideId);
  if (!selectedRide) return;

  el.addRideBtn.disabled = true;
  try {
    const state = await apiFetch('/api/rides', {
      method: 'POST',
      body: JSON.stringify({
        id: selectedRide.id,
        name: selectedRide.name,
        parkId,
        alertEnabled: false,
        thresholdMinutes: 45,
      }),
    });
    applyState(state, false);
  } catch (err) {
    showError(err instanceof Error ? err.message : 'Failed to add ride');
  }
});

el.refreshAllBtn.addEventListener('click', async () => {
  el.refreshAllBtn.disabled = true;
  try {
    const state = await apiFetch('/api/refresh', { method: 'POST' });
    applyState(state, false);
    secondsLeft = state.pollIntervalSeconds || 60;
    el.countdown.textContent = `Next check in ${secondsLeft}s`;
  } catch (err) {
    showError(err instanceof Error ? err.message : 'Refresh failed');
  } finally {
    el.refreshAllBtn.disabled = false;
  }
});

function updateKioskClock() {
  if (window.__wdwTheme && window.__wdwTheme.isKiosk && el.kioskClock) {
    el.kioskClock.textContent = new Date().toLocaleTimeString([], {
      hour: 'numeric',
      minute: '2-digit',
      second: '2-digit',
    });
  }
}

setInterval(() => {
  updateKioskClock();
  const timersByRide = new Map((currentState.activeTimers || []).map((t) => [t.rideId, t]));
  for (const [rideId, entry] of rideCardMap.entries()) {
    const timer = timersByRide.get(rideId);
    if (timer && entry.refs.timerClock) {
      entry.refs.timerClock.textContent = `In line: ${formatElapsedClock(timer.startedAt)}`;
    }
  }
  if (isLoadingState) return;
  const remaining = computeSecondsRemaining();
  secondsLeft = remaining;
  if (remaining > 0) {
    el.countdown.textContent = `Next check in ${remaining}s`;
  } else {
    el.countdown.textContent = sseConnected ? 'Updating…' : 'Checking…';
    const nowMs = Date.now();
    if (!sseConnected && nowMs - lastFallbackPollMs >= 15000) {
      lastFallbackPollMs = nowMs;
      loadState(false);
    }
  }
}, 1000);

document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') {
    // Release HTTP/1.1 connection slot while tab is in background
    disconnectSSE();
  } else {
    loadState(false);
    connectSSE();
  }
});

window.addEventListener('pagehide', disconnectSSE);
window.addEventListener('beforeunload', disconnectSSE);

document.addEventListener('DOMContentLoaded', () => {
  updateKioskClock();
  loadState(true);
  loadRidesForPark(el.parkSelect.value);
  connectSSE();
});

function renderWalkOns(force = false) {
  const data = walkOnSnapshot || currentState.walkOns;

  if (!data) {
    el.walkonsTabBadge.textContent = '';
    el.walkonsList.innerHTML = '<p class="chart-empty">Loading live wait times…</p>';
    return;
  }

  const allRides = data.rides || [];
  const filtered =
    selectedWalkOnPark === 'all'
      ? allRides
      : allRides.filter((r) => r.parkId === selectedWalkOnPark);

  el.walkonsTabBadge.textContent = filtered.length > 0 ? String(filtered.length) : '';

  const sig = JSON.stringify({
    selectedWalkOnPark,
    parks: data.parks,
    filtered,
  });
  if (!force && sig === lastWalkOnsSignature) return;
  lastWalkOnsSignature = sig;

  const parksMap = data.parks || {};
  const selectedParkInfo = selectedWalkOnPark === 'all' ? null : parksMap[selectedWalkOnPark];
  const anyParkOpen = Object.values(parksMap).some((p) => p.isOpen);
  const anyParkHasData = Object.values(parksMap).some((p) => p.hasData);

  if (selectedParkInfo) {
    el.walkonsSubtitle.textContent = selectedParkInfo.isOpen
      ? `${selectedParkInfo.parkName} is open — showing ${filtered.length} walk-on${filtered.length === 1 ? '' : 's'} (≤ 15 min).`
      : selectedParkInfo.hasData
        ? `${selectedParkInfo.parkName} is currently closed.`
        : `Loading ${selectedParkInfo.parkName} live data…`;
  } else {
    el.walkonsSubtitle.textContent = anyParkOpen
      ? `Showing ${filtered.length} walk-on${filtered.length === 1 ? '' : 's'} (≤ 15 min) across open WDW parks.`
      : anyParkHasData
        ? 'All parks are currently closed.'
        : 'Live walk-on rides auto-updating as wait times cross the 15-minute threshold.';
  }

  el.walkonsList.innerHTML = '';

  if (selectedParkInfo && !selectedParkInfo.hasData) {
    el.walkonsList.innerHTML = '<p class="chart-empty">Loading park wait times…</p>';
    return;
  }

  if ((selectedParkInfo && !selectedParkInfo.isOpen) || (!selectedParkInfo && anyParkHasData && !anyParkOpen)) {
    const label = selectedParkInfo ? selectedParkInfo.parkName : 'All Walt Disney World parks';
    el.walkonsList.innerHTML = `<p class="chart-empty">${label} ${selectedParkInfo ? 'is' : 'are'} currently closed. Walk-ons will appear automatically during park open hours.</p>`;
    return;
  }

  if (filtered.length === 0) {
    el.walkonsList.innerHTML = '<p class="chart-empty">No rides are currently ≤ 15 min. This list updates automatically as waits drop.</p>';
    return;
  }

  for (const ride of filtered) {
    const row = document.createElement('div');
    row.className = 'walkon-row';

    const info = document.createElement('div');
    info.className = 'walkon-info';
    const name = document.createElement('p');
    name.className = 'walkon-name';
    name.textContent = ride.name;

    const meta = document.createElement('p');
    meta.className = 'walkon-meta';
    const parts = [];
    if (selectedWalkOnPark === 'all') parts.push(ride.parkName);
    if (typeof ride.singleRiderWait === 'number') parts.push(`Single Rider ${ride.singleRiderWait} min`);
    if (ride.lastUpdated) parts.push(`Updated ${formatTime(ride.lastUpdated, false)}`);
    meta.textContent = parts.join(' · ');
    info.append(name, meta);

    const right = document.createElement('div');
    right.className = 'walkon-right';

    const pill = document.createElement('span');
    pill.className = 'walkon-wait-pill';
    pill.textContent = `${ride.waitMinutes} min`;

    right.appendChild(pill);
    row.append(info, right);
    el.walkonsList.appendChild(row);
  }
}

async function ensureWalkOnsLoaded(parkKey) {
  const parksMap = (walkOnSnapshot || currentState.walkOns || {}).parks || {};
  const needsFetch =
    parkKey === 'all'
      ? Object.values(parksMap).length === 0 || Object.values(parksMap).some((p) => !p.hasData)
      : !parksMap[parkKey]?.hasData;
  if (!needsFetch) return;

  try {
    const qs = parkKey === 'all' ? '' : `?park_id=${encodeURIComponent(parkKey)}`;
    walkOnSnapshot = await apiFetch(`/api/walk-ons${qs}`);
    renderWalkOns(true);
  } catch (err) {
    showError(err instanceof Error ? err.message : 'Unable to load walk-ons');
  }
}

function switchTab(tab) {
  activeTab = tab;
  const isLive = tab === 'live';
  const isWalkons = tab === 'walkons';
  const isHistory = tab === 'history';
  const isNotifications = tab === 'notifications';

  el.tabPanelLive.classList.toggle('is-active', isLive);
  el.tabPanelWalkons.classList.toggle('is-active', isWalkons);
  el.tabPanelHistory.classList.toggle('is-active', isHistory);
  el.tabPanelNotifications.classList.toggle('is-active', isNotifications);

  el.tabBtnLive.parentElement.classList.toggle('cds--tabs__nav-item--selected', isLive);
  el.tabBtnWalkons.parentElement.classList.toggle('cds--tabs__nav-item--selected', isWalkons);
  el.tabBtnHistory.parentElement.classList.toggle('cds--tabs__nav-item--selected', isHistory);
  el.tabBtnNotifications.parentElement.classList.toggle('cds--tabs__nav-item--selected', isNotifications);

  el.tabBtnLive.setAttribute('aria-selected', String(isLive));
  el.tabBtnWalkons.setAttribute('aria-selected', String(isWalkons));
  el.tabBtnHistory.setAttribute('aria-selected', String(isHistory));
  el.tabBtnNotifications.setAttribute('aria-selected', String(isNotifications));

  if (isWalkons) {
    renderWalkOns(true);
    ensureWalkOnsLoaded(selectedWalkOnPark);
  } else if (isHistory) {
    populateHistoryRideSelect();
    loadHistory();
  }
}

function populateHistoryRideSelect() {
  const signature = JSON.stringify(
    currentState.trackedRides.map((r) => [r.id, r.name, r.parkName])
  );
  if (signature === lastHistorySelectSignature) return;
  lastHistorySelectSignature = signature;

  const previous = el.historyRideSelect.value;
  el.historyRideSelect.innerHTML = '';
  if (currentState.trackedRides.length === 0) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = 'No tracked rides';
    el.historyRideSelect.appendChild(opt);
    el.historyRideSelect.disabled = true;
    return;
  }
  el.historyRideSelect.disabled = false;
  for (const ride of currentState.trackedRides) {
    const opt = document.createElement('option');
    opt.value = ride.id;
    opt.textContent = `${ride.name} (${ride.parkName})`;
    if (ride.id === previous) opt.selected = true;
    el.historyRideSelect.appendChild(opt);
  }
}

function destroyChart(key) {
  if (chartInstances[key]) {
    try {
      chartInstances[key].destroy();
    } catch (_) {}
    chartInstances[key] = null;
  }
}

function renderOperatingWindows(windows) {
  el.operatingWindows.innerHTML = '';
  for (const w of windows || []) {
    const tag = document.createElement('span');
    const type = w.type || 'Operating';
    let tagClass = 'cds--tag--blue';
    if (type === 'Early Entry') tagClass = 'cds--tag--purple';
    else if (type === 'Extended Evening') tagClass = 'cds--tag--teal';
    tag.className = `cds--tag ${tagClass}`;
    const label = document.createElement('span');
    label.className = 'cds--tag__label';
    label.textContent = `${type}: ${formatTime(w.startTime)} – ${formatTime(w.endTime)}`;
    tag.appendChild(label);
    el.operatingWindows.appendChild(tag);
  }
}

function createChartMount(container, key) {
  destroyChart(key);
  const mount = document.createElement('div');
  mount.className = 'chart-mount';
  container.replaceChildren(mount);
  return mount;
}

function renderEmptyChart(container, key, message) {
  destroyChart(key);
  const p = document.createElement('p');
  p.className = 'chart-empty';
  p.textContent = message;
  container.replaceChildren(p);
}

function formatChartDate(dateStr, weekdayStyle = 'short') {
  if (!dateStr) return '';
  const d = new Date(`${dateStr}T12:00:00`);
  if (Number.isNaN(d.getTime())) return dateStr;
  const weekday = d.toLocaleDateString('en-US', { weekday: weekdayStyle });
  const monthDay = d.toLocaleDateString('en-US', { month: 'numeric', day: 'numeric' });
  return `${weekday} ${monthDay}`;
}

function renderWeatherSummary(summary) {
  el.weatherSummary.innerHTML = '';
  if (!summary) return;

  const dryText = typeof summary.avgWaitDry === 'number' ? `${summary.avgWaitDry} min` : '--';
  let rainText = 'No rain';
  if (typeof summary.avgWaitRain === 'number') {
    const diff =
      typeof summary.avgWaitDry === 'number'
        ? Math.round((summary.avgWaitRain - summary.avgWaitDry) * 10) / 10
        : null;
    const diffStr = diff === null ? '' : ` (${diff >= 0 ? '+' : ''}${diff})`;
    rainText = `${summary.avgWaitRain} min${diffStr}`;
  } else if (summary.rainSamples > 0) {
    rainText = '--';
  }

  const tempText =
    typeof summary.tempMin === 'number' && typeof summary.tempMax === 'number'
      ? `${summary.tempMin}°F – ${summary.tempMax}°F`
      : '--';

  const downText = `${summary.downDuringRainMinutes ?? 0} min`;

  const stats = [
    { label: 'Avg Wait (Dry)', value: dryText },
    { label: 'Avg Wait (Rain / Storm)', value: rainText },
    { label: 'Temp Range', value: tempText },
    { label: 'DOWN During Rain', value: downText },
  ];

  for (const s of stats) {
    const card = document.createElement('div');
    card.className = 'weather-stat';
    const lbl = document.createElement('p');
    lbl.className = 'weather-stat-label';
    lbl.textContent = s.label;
    const val = document.createElement('p');
    val.className = 'weather-stat-value';
    val.textContent = s.value;
    card.append(lbl, val);
    el.weatherSummary.appendChild(card);
  }
}

function renderHistoryManualWaits(manual) {
  if (!manual || !manual.count) {
    el.historyManualSection.classList.add('is-hidden');
    el.historyManualStats.innerHTML = '';
    el.historyManualList.innerHTML = '';
    return;
  }

  el.historyManualSection.classList.remove('is-hidden');
  el.historyManualStats.innerHTML = '';

  const avgDiff =
    typeof manual.avgSavedMinutes === 'number'
      ? manual.avgSavedMinutes >= 0
        ? `−${manual.avgSavedMinutes} min (faster)`
        : `+${Math.abs(manual.avgSavedMinutes)} min (longer)`
      : '--';

  const stats = [
    { label: 'Times Timed', value: String(manual.count) },
    {
      label: 'Avg Posted Wait',
      value: typeof manual.avgPostedMinutes === 'number' ? `${manual.avgPostedMinutes} min` : '--',
    },
    {
      label: 'Avg Actual Wait',
      value: typeof manual.avgActualMinutes === 'number' ? `${manual.avgActualMinutes} min` : '--',
    },
    { label: 'Avg vs. Posted', value: avgDiff },
  ];

  for (const s of stats) {
    const card = document.createElement('div');
    card.className = 'weather-stat';
    const lbl = document.createElement('p');
    lbl.className = 'weather-stat-label';
    lbl.textContent = s.label;
    const val = document.createElement('p');
    val.className = 'weather-stat-value';
    val.textContent = s.value;
    card.append(lbl, val);
    el.historyManualStats.appendChild(card);
  }

  el.historyManualList.innerHTML = '';
  for (const log of manual.logs || []) {
    const row = document.createElement('div');
    row.className = 'recap-log-row';

    const info = document.createElement('div');
    const dateLabel = document.createElement('strong');
    dateLabel.textContent = `${formatChartDate(log.localDate, 'short')} · ${formatTime(log.boardedAt, false)}  `;
    const meta = document.createElement('span');
    meta.className = 'recap-log-meta';
    const postedText =
      typeof log.postedWaitMinutes === 'number' ? `Posted ${log.postedWaitMinutes} min → ` : '';
    meta.textContent = `${postedText}Actual ${log.actualWaitMinutes} min`;
    info.append(dateLabel, meta);
    row.appendChild(info);

    if (typeof log.postedWaitMinutes === 'number') {
      const diff = Math.round((log.postedWaitMinutes - log.actualWaitMinutes) * 10) / 10;
      const badge = document.createElement('span');
      badge.className = `wait-diff-pill ${diff >= 0 ? 'is-saved' : 'is-longer'}`;
      badge.textContent =
        diff >= 0 ? `−${diff}m vs posted` : `+${Math.abs(diff)}m vs posted`;
      row.appendChild(badge);
    }

    el.historyManualList.appendChild(row);
  }
}

function renderHeatmap(heatmap) {
  el.heatmapBestWindows.innerHTML = '';
  el.heatmapContainer.innerHTML = '';

  if (!heatmap || !heatmap.cells || heatmap.cells.length === 0) {
    el.heatmapContainer.innerHTML =
      '<p class="chart-empty">Not enough multi-day open-hours data recorded yet for a heatmap.</p>';
    return;
  }

  if (heatmap.bestWindows && heatmap.bestWindows.length > 0) {
    for (const bw of heatmap.bestWindows) {
      const tag = document.createElement('span');
      tag.className = 'cds--tag cds--tag--green';
      const lbl = document.createElement('span');
      lbl.className = 'cds--tag__label';
      lbl.textContent = `Best: ${bw.weekday} ${bw.hourLabel} (${bw.avgWait}m)`;
      tag.appendChild(lbl);
      el.heatmapBestWindows.appendChild(tag);
    }
  }

  const cellMap = new Map(heatmap.cells.map((c) => [`${c.weekdayIndex}|${c.hour}`, c]));
  const vals = heatmap.cells.map((c) => c.avgWait);
  const minW = Math.min(...vals);
  const maxW = Math.max(...vals);
  const span = Math.max(10, maxW - minW);
  const isDark = document.body.classList.contains('cds--g100');

  if (heatmap.specialTypesPresent && heatmap.specialTypesPresent.length > 0) {
    const labels = {
      'early-entry': 'Early Entry',
      'extended-evening': 'Extended Evening',
      'ticketed-event': 'Ticketed / Special Event',
    };
    const legend = document.createElement('div');
    legend.className = 'heatmap-legend';
    for (const key of heatmap.specialTypesPresent) {
      const item = document.createElement('span');
      item.className = 'heatmap-legend-item';
      const bar = document.createElement('span');
      bar.className = `heatmap-legend-bar is-${key}`;
      const txt = document.createElement('span');
      txt.textContent = labels[key] || key;
      item.append(bar, txt);
      legend.appendChild(item);
    }
    el.heatmapContainer.appendChild(legend);
  }

  const scroll = document.createElement('div');
  scroll.className = 'heatmap-scroll';
  const table = document.createElement('table');
  table.className = 'heatmap-table';

  const thead = document.createElement('thead');
  const headRow = document.createElement('tr');
  const corner = document.createElement('th');
  corner.className = 'heatmap-day-col';
  corner.textContent = 'Day';
  headRow.appendChild(corner);

  for (const h of heatmap.hours) {
    const th = document.createElement('th');
    th.textContent = h.label;
    headRow.appendChild(th);
  }
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement('tbody');
  heatmap.days.forEach((dayName, wdIdx) => {
    const tr = document.createElement('tr');
    const dayTh = document.createElement('th');
    dayTh.className = 'heatmap-day-col';
    dayTh.textContent = dayName;
    tr.appendChild(dayTh);

    for (const h of heatmap.hours) {
      const td = document.createElement('td');
      const cell = cellMap.get(`${wdIdx}|${h.hour}`);
      if (!cell) {
        td.className = 'heatmap-cell is-empty';
        td.textContent = '–';
      } else {
        td.className = cell.specialCategory
          ? `heatmap-cell is-${cell.specialCategory}`
          : 'heatmap-cell';
        const ratio = Math.max(0, Math.min(1, (cell.avgWait - minW) / span));
        const hue = Math.round(145 - ratio * 141);
        const bgAlpha = isDark ? 0.34 : 0.24;
        td.style.backgroundColor = `hsla(${hue}, 78%, ${isDark ? 48 : 50}%, ${bgAlpha})`;
        td.style.color = isDark ? `hsl(${hue}, 90%, 82%)` : `hsl(${hue}, 75%, 24%)`;
        td.textContent = `${Math.round(cell.avgWait)}`;
        const opNote = cell.operatingType && cell.operatingType !== 'Operating' ? ` · ${cell.operatingType}` : '';
        td.title = `${cell.weekday} ${cell.hourLabel}: avg ${cell.avgWait} min${opNote} (${cell.samples} samples)`;
      }
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  scroll.appendChild(table);
  el.heatmapContainer.appendChild(scroll);
}

function renderHistoryCharts(payload) {
  lastHistoryPayload = payload;
  const theme = getCarbonTheme();
  const palette = getThemePalette();
  const dayLabel =
    payload.day === 'yesterday' ? 'Yesterday' : payload.day === 'today' ? 'Today' : 'Archive';
  el.dailyChartTitle.textContent = `${payload.rideName} — ${dayLabel} (${payload.targetDate})`;

  if (el.historyDateInput.value !== payload.targetDate) {
    el.historyDateInput.value = payload.targetDate;
  }
  if (payload.availableDates && payload.availableDates.length > 0) {
    el.historyDateInput.min = payload.availableDates[payload.availableDates.length - 1];
    el.historyDateInput.max = payload.availableDates[0];
  }

  const typicalLabel = payload.typicalCurveLabel || '30-Day Typical';
  el.typicalOverlayLabel.textContent = `Overlay ${typicalLabel} curve`;

  renderOperatingWindows(payload.operatingHours);
  renderWeatherSummary(payload.weatherSummary);
  renderHistoryManualWaits(payload.manualWaitLogs);
  renderHeatmap(payload.heatmap);

  // 1. Daily Combo Chart (Wait Time + Optional Typical Day + Temperature + Rain/Storm)
  const hasWaits = payload.dailySeries && payload.dailySeries.length > 0;
  const weatherPts = (payload.weatherSeries || []).filter((w) => typeof w.tempF === 'number');
  const hasWeather = weatherPts.length > 0;
  const typicalPts = showTypicalOverlay ? payload.typicalCurve || [] : [];

  if (!hasWaits && !hasWeather) {
    renderEmptyChart(el.chartDaily, 'daily', 'No OPERATING open-hours samples recorded for this date yet.');
  } else {
    const mount = createChartMount(el.chartDaily, 'daily');
    const waitData = (payload.dailySeries || []).map((pt) => ({
      group: pt.operatingType || 'Operating',
      date: pt.time,
      value: pt.waitMinutes,
    }));

    let filteredTypical = typicalPts;
    if (hasWaits && typicalPts.length > 0) {
      const minWaitMs = new Date(payload.dailySeries[0].time).getTime() - 30 * 60000;
      const maxWaitMs =
        new Date(payload.dailySeries[payload.dailySeries.length - 1].time).getTime() + 30 * 60000;
      filteredTypical = typicalPts.filter((pt) => {
        const t = new Date(pt.time).getTime();
        return t >= minWaitMs && t <= maxWaitMs;
      });
    }

    const typicalData = filteredTypical.map((pt) => ({
      group: typicalLabel,
      date: pt.time,
      value: pt.waitMinutes,
    }));

    const tempData = weatherPts.map((w) => ({
      group: 'Temperature (°F)',
      date: w.time,
      value: w.tempF,
    }));
    const rainData = (payload.weatherSeries || [])
      .filter((w) => w.isRain)
      .map((w) => ({
        group: 'Rain / Storm',
        date: w.time,
        value: 15,
      }));

    const waitDatasets = ['Early Entry', 'Operating', 'Extended Evening'];
    if (typicalData.length > 0) waitDatasets.push(typicalLabel);

    const comboData = [...waitData, ...typicalData, ...tempData, ...rainData];

    if (hasWeather) {
      const comboTypes = [
        {
          type: 'line',
          correspondingDatasets: ['Early Entry', 'Operating', 'Extended Evening'],
        },
        {
          type: 'line',
          options: { points: { enabled: false }, curve: 'curveMonotoneX' },
          correspondingDatasets: ['Temperature (°F)'],
        },
      ];
      if (typicalData.length > 0) {
        comboTypes.push({
          type: 'line',
          options: { points: { enabled: false }, curve: 'curveMonotoneX' },
          correspondingDatasets: [typicalLabel],
        });
      }
      if (rainData.length > 0) {
        comboTypes.push({
          type: 'simple-bar',
          correspondingDatasets: ['Rain / Storm'],
        });
      }

      chartInstances.daily = new Charts.ComboChart(mount, {
        data: comboData,
        options: {
          theme,
          height: '360px',
          axes: {
            bottom: { mapsTo: 'date', scaleType: 'time' },
            left: {
              mapsTo: 'value',
              title: 'Wait (min)',
              scaleType: 'linear',
              correspondingDatasets: [...waitDatasets, 'Rain / Storm'],
            },
            right: {
              mapsTo: 'value',
              title: 'Temp (°F)',
              scaleType: 'linear',
              correspondingDatasets: ['Temperature (°F)'],
            },
          },
          comboChartTypes: comboTypes,
          color: {
            scale: {
              'Early Entry': palette['Early Entry'],
              Operating: palette.Operating,
              'Extended Evening': palette['Extended Evening'],
              [typicalLabel]: palette.typical,
              'Temperature (°F)': palette.temp,
              'Rain / Storm': palette.rain,
            },
          },
          curve: 'curveMonotoneX',
          points: { radius: 3 },
        },
      });
    } else {
      chartInstances.daily = new Charts.LineChart(mount, {
        data: [...waitData, ...typicalData],
        options: {
          theme,
          height: '360px',
          axes: {
            bottom: { mapsTo: 'date', scaleType: 'time' },
            left: { mapsTo: 'value', title: 'Wait (min)', scaleType: 'linear' },
          },
          color: {
            scale: {
              'Early Entry': palette['Early Entry'],
              Operating: palette.Operating,
              'Extended Evening': palette['Extended Evening'],
              [typicalLabel]: palette.typical,
            },
          },
          curve: 'curveMonotoneX',
          points: { radius: 3 },
        },
      });
    }
  }

  // 2. Weekly Grouped Bar Chart
  if (!payload.weeklyAverages || payload.weeklyAverages.length === 0) {
    renderEmptyChart(el.chartWeekly, 'weekly', 'No 7-day history recorded yet.');
  } else {
    const mount = createChartMount(el.chartWeekly, 'weekly');
    const periods = ['Morning', 'Afternoon', 'Evening'];
    const lookup = new Map(
      payload.weeklyAverages.map((item) => [`${item.date}|${item.period}`, item.avgWait])
    );
    const dates = [...new Set(payload.weeklyAverages.map((item) => item.date))].sort();
    const weeklyData = [];
    for (const date of dates) {
      const label = formatChartDate(date, 'long');
      for (const period of periods) {
        weeklyData.push({
          group: period,
          key: label,
          value: lookup.get(`${date}|${period}`) ?? null,
        });
      }
    }
    chartInstances.weekly = new Charts.GroupedBarChart(mount, {
      data: weeklyData,
      options: {
        theme,
        height: '340px',
        axes: {
          bottom: { mapsTo: 'key', scaleType: 'labels' },
          left: { mapsTo: 'value', title: 'Avg Wait (min)' },
        },
        color: {
          scale: {
            Morning: palette.weekly[0],
            Afternoon: palette.weekly[1],
            Evening: palette.weekly[2],
          },
        },
        legend: { order: periods },
      },
    });
  }

  // 3. Monthly Daily Average Bar Chart
  if (!payload.monthlyAverages || payload.monthlyAverages.length === 0) {
    renderEmptyChart(el.chartMonthly, 'monthly', 'No 30-day history recorded yet.');
  } else {
    const mount = createChartMount(el.chartMonthly, 'monthly');
    const monthlyData = [...payload.monthlyAverages]
      .sort((a, b) => a.date.localeCompare(b.date))
      .map((item) => ({
        group: 'Daily Average',
        key: formatChartDate(item.date, 'short'),
        value: item.avgWait,
      }));
    chartInstances.monthly = new Charts.SimpleBarChart(mount, {
      data: monthlyData,
      options: {
        theme,
        height: '340px',
        axes: {
          bottom: { mapsTo: 'key', scaleType: 'labels' },
          left: { mapsTo: 'value', title: 'Avg Wait (min)' },
        },
        color: { scale: { 'Daily Average': palette.monthly } },
        legend: { enabled: false },
      },
    });
  }
}

async function loadHistory() {
  const rideId = el.historyRideSelect.value;
  if (!rideId) {
    el.chartDaily.innerHTML = '<p class="chart-empty">Add a ride on the Live Tracker tab to view history.</p>';
    el.heatmapBestWindows.innerHTML = '';
    el.heatmapContainer.innerHTML = '';
    el.chartWeekly.innerHTML = '';
    el.chartMonthly.innerHTML = '';
    return;
  }
  const qs =
    historyDay === 'custom' && historyCustomDate
      ? `date=${encodeURIComponent(historyCustomDate)}`
      : `day=${historyDay === 'yesterday' ? 'yesterday' : 'today'}`;
  try {
    const payload = await apiFetch(`/api/history/${rideId}?${qs}`);
    lastHistoryLoadedPollAt = currentState.lastPollAt;
    renderHistoryCharts(payload);
  } catch (err) {
    showError(err instanceof Error ? err.message : 'Unable to load history');
  }
}

function updateHistoryDayButtons() {
  el.dayTodayBtn.className =
    historyDay === 'today'
      ? 'cds--btn cds--btn--primary cds--btn--sm'
      : 'cds--btn cds--btn--secondary cds--btn--sm';
  el.dayYesterdayBtn.className =
    historyDay === 'yesterday'
      ? 'cds--btn cds--btn--primary cds--btn--sm'
      : 'cds--btn cds--btn--secondary cds--btn--sm';
}

el.tabBtnLive.addEventListener('click', () => switchTab('live'));
el.tabBtnWalkons.addEventListener('click', () => switchTab('walkons'));
el.tabBtnHistory.addEventListener('click', () => switchTab('history'));
el.tabBtnNotifications.addEventListener('click', () => switchTab('notifications'));

el.walkonsParkPills.addEventListener('click', (e) => {
  const btn = e.target.closest('button[data-walkon-park]');
  if (!btn) return;
  selectedWalkOnPark = btn.dataset.walkonPark;
  try {
    localStorage.setItem(WALKON_PARK_STORAGE_KEY, selectedWalkOnPark);
  } catch (_) {}
  syncWalkOnParkPills();
  renderWalkOns(true);
  ensureWalkOnsLoaded(selectedWalkOnPark);
});
el.historyRideSelect.addEventListener('change', () => loadHistory());

el.dayTodayBtn.addEventListener('click', () => {
  historyDay = 'today';
  updateHistoryDayButtons();
  loadHistory();
});

el.dayYesterdayBtn.addEventListener('click', () => {
  historyDay = 'yesterday';
  updateHistoryDayButtons();
  loadHistory();
});

el.historyDateInput.addEventListener('change', () => {
  if (!el.historyDateInput.value) return;
  historyDay = 'custom';
  historyCustomDate = el.historyDateInput.value;
  updateHistoryDayButtons();
  loadHistory();
});

el.typicalOverlayToggle.addEventListener('change', () => {
  showTypicalOverlay = el.typicalOverlayToggle.checked;
  if (lastHistoryPayload) renderHistoryCharts(lastHistoryPayload);
});

function triggerDownload(url) {
  const a = document.createElement('a');
  a.href = url;
  a.download = '';
  document.body.appendChild(a);
  a.click();
  a.remove();
}

el.exportRideCsvBtn.addEventListener('click', () => {
  const rid = el.historyRideSelect.value;
  if (!rid) return;
  triggerDownload(`/api/export?format=csv&scope=ride&ride_id=${encodeURIComponent(rid)}`);
});

el.exportRideJsonBtn.addEventListener('click', () => {
  const rid = el.historyRideSelect.value;
  if (!rid) return;
  triggerDownload(`/api/export?format=json&scope=ride&ride_id=${encodeURIComponent(rid)}`);
});

el.exportAllCsvBtn.addEventListener('click', () => triggerDownload('/api/export?format=csv&scope=all'));
el.exportAllJsonBtn.addEventListener('click', () => triggerDownload('/api/export?format=json&scope=all'));

function syncThemeControls() {
  const prefs = window.__wdwTheme.load();
  el.themeDesktopSelect.value = prefs.desktopTheme;
  el.themeMobileSelect.value = prefs.mobileMode;
  el.themeColorSelect.value = prefs.colorMode;
}

function updateThemePrefs() {
  const prefs = {
    desktopTheme: el.themeDesktopSelect.value,
    mobileMode: el.themeMobileSelect.value,
    colorMode: el.themeColorSelect.value,
  };
  try {
    localStorage.setItem(window.__wdwTheme.storageKey, JSON.stringify(prefs));
  } catch (_) {}
  window.__wdwTheme.apply(prefs);
  if (activeTab === 'history' && lastHistoryPayload) {
    renderHistoryCharts(lastHistoryPayload);
  }
}

syncThemeControls();
el.themeDesktopSelect.addEventListener('change', updateThemePrefs);
el.themeMobileSelect.addEventListener('change', updateThemePrefs);
el.themeColorSelect.addEventListener('change', updateThemePrefs);

el.toggleAddRideBtn.addEventListener('click', () => {
  const isOpen = el.addRideSection.classList.toggle('is-open');
  el.toggleAddRideBtn.setAttribute('aria-expanded', String(isOpen));
  el.toggleAddRideBtn.textContent = isOpen ? 'Hide' : '+ Add';
});

if (el.logoutBtn) {
  el.logoutBtn.addEventListener('click', async () => {
    disconnectSSE();
    try {
      await fetch('/api/logout', { method: 'POST' });
    } catch (_) {}
    window.location.replace('/login');
  });
}

window.__wdwTheme.mqDark.addEventListener('change', () => {
  window.__wdwTheme.apply(window.__wdwTheme.load());
  if (activeTab === 'history' && lastHistoryPayload) {
    renderHistoryCharts(lastHistoryPayload);
  }
});

window.__wdwTheme.mqMobile.addEventListener('change', () => {
  window.__wdwTheme.apply(window.__wdwTheme.load());
});
