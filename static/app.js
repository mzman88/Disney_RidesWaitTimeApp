(function () {
  'use strict';

  const STATUS_CLASS_MAP = {
    OPERATING: 'cds--tag--green',
    DOWN: 'cds--tag--red',
    CLOSED: 'cds--tag--cool-gray',
    REFURBISHMENT: 'cds--tag--purple',
  };

  const LAST_STATE_CACHE_KEY = 'wdw_last_state_v2';

  const THEME_CHART_PALETTES = {
    carbon: {
      'Early Entry': '#8a3ffc',
      Operating: '#0f62fe',
      'Extended Evening': '#009d9a',
      typical: '#8d8d8d',
      temp: '#ff832b',
      weekly: ['#4589ff', '#0f62fe', '#8a3ffc'],
      monthly: '#0f62fe',
    },
    editorial: {
      'Early Entry': '#7c3aed',
      Operating: '#1d4ed8',
      'Extended Evening': '#047857',
      typical: '#78716c',
      temp: '#d97706',
      weekly: ['#60a5fa', '#1d4ed8', '#7c3aed'],
      monthly: '#1d4ed8',
    },
    swift: {
      'Early Entry': '#a855f7',
      Operating: '#c026d3',
      'Extended Evening': '#ec4899',
      typical: '#a78bfa',
      temp: '#f59e0b',
      weekly: ['#f472b6', '#c026d3', '#8b5cf6'],
      monthly: '#c026d3',
    },
    grogu: {
      'Early Entry': '#d6c3a5',
      Operating: '#7bae7f',
      'Extended Evening': '#4ade80',
      typical: '#9ca3af',
      temp: '#f59e0b',
      weekly: ['#86efac', '#7bae7f', '#d6c3a5'],
      monthly: '#7bae7f',
    },
    kawaii: {
      'Early Entry': '#a78bfa',
      Operating: '#f472b6',
      'Extended Evening': '#38bdf8',
      typical: '#94a3b8',
      temp: '#fb923c',
      weekly: ['#93c5fd', '#f472b6', '#c084fc'],
      monthly: '#f472b6',
    },
    'epcot-blueprint': {
      'Early Entry': '#67e8f9',
      Operating: '#facc15',
      'Extended Evening': '#93c5fd',
      typical: '#cbd5e1',
      temp: '#fb923c',
      weekly: ['#93c5fd', '#facc15', '#67e8f9'],
      monthly: '#facc15',
    },
    'epcot-monorail': {
      'Early Entry': '#6366f1',
      Operating: '#e11d48',
      'Extended Evening': '#0ea5e9',
      typical: '#64748b',
      temp: '#f97316',
      weekly: ['#fb7185', '#e11d48', '#6366f1'],
      monthly: '#e11d48',
    },
  };

  const parkRidesCache = new Map();
  const rideCardNodes = new Map();
  const pendingThresholdTimers = new Map();

  let currentState = {
    settings: {
      notificationsEnabled: true,
      ntfyServer: 'https://ntfy.sh',
      ntfyTopic: '',
      cooldownMinutes: 45,
    },
    trackedRides: [],
    profiles: [],
    activeTimers: [],
    rideLogsSummary: null,
    recordAllParkRides: false,
    lastPollAt: null,
    lastPollError: null,
    pollIntervalSeconds: 60,
  };

  let activeTab = 'live';
  let historyMode = 'today'; // 'today' | 'yesterday' | 'custom'
  let historyCustomDate = '';
  let showTypicalOverlay = true;
  let selectedPulsePark = '47f90d2c-e191-4239-a466-5892ef59a88b';
  let lastPulsePayload = null;
  let lastHistoryPayload = null;
  let lastHistorySelectSignature = null;
  let lastHistoryLoadedPollAt = null;
  let lastProfilesSignature = null;
  let lastRecapSignature = null;
  let parkRidesAbort = null;
  let parkPulseAbort = null;
  let isFetchingState = false;
  let lastFallbackPollMs = 0;
  let sseConnected = false;
  let sseReconnectTimer = null;
  let eventSource = null;
  let dailyBandsResizeObserver = null;
  let lastDailyBandsContext = null;

  const chartInstances = { daily: null, weekly: null, monthly: null };

  const el = {
    kioskClock: document.getElementById('kiosk-clock'),
    sseStatus: document.getElementById('sse-status'),
    sseStatusLabel: document.getElementById('sse-status-label'),
    countdown: document.getElementById('countdown'),
    refreshAllBtn: document.getElementById('refresh-all-btn'),
    offlineBanner: document.getElementById('offline-banner'),
    offlineMessage: document.getElementById('offline-message'),
    errorBanner: document.getElementById('error-banner'),
    errorMessage: document.getElementById('error-message'),
    tabBtnLive: document.getElementById('tab-btn-live'),
    tabBtnPulse: document.getElementById('tab-btn-pulse'),
    tabBtnHistory: document.getElementById('tab-btn-history'),
    tabBtnAlerts: document.getElementById('tab-btn-alerts'),
    tabBtnNotifications: document.getElementById('tab-btn-notifications'),
    alertsTabBadge: document.getElementById('alerts-tab-badge'),
    tabPanelLive: document.getElementById('tab-panel-live'),
    tabPanelPulse: document.getElementById('tab-panel-pulse'),
    tabPanelHistory: document.getElementById('tab-panel-history'),
    tabPanelAlerts: document.getElementById('tab-panel-alerts'),
    tabPanelNotifications: document.getElementById('tab-panel-notifications'),
    profilesList: document.getElementById('profiles-list'),
    profileSaveForm: document.getElementById('profile-save-form'),
    profileNameInput: document.getElementById('profile-name-input'),
    addRideSection: document.getElementById('add-ride-section'),
    toggleAddRideBtn: document.getElementById('toggle-add-ride-btn'),
    parkSelect: document.getElementById('park-select'),
    rideSelect: document.getElementById('ride-select'),
    addRideBtn: document.getElementById('add-ride-btn'),
    addRideForm: document.getElementById('add-ride-form'),
    dashboardGrid: document.getElementById('dashboard-grid'),
    tripRecapCard: document.getElementById('trip-recap-card'),
    recapHeadline: document.getElementById('recap-headline'),
    recapStatsGrid: document.getElementById('recap-stats-grid'),
    recapLogList: document.getElementById('recap-log-list'),
    pulseParkPills: document.getElementById('pulse-park-pills'),
    pulseKpiGrid: document.getElementById('pulse-kpi-grid'),
    pulseWalkons: document.getElementById('pulse-walkons'),
    pulseDown: document.getElementById('pulse-down'),
    pulseAllTitle: document.getElementById('pulse-all-title'),
    pulseSearchInput: document.getElementById('pulse-search-input'),
    pulseAllList: document.getElementById('pulse-all-list'),
    historyRideSelect: document.getElementById('history-ride-select'),
    dayTodayBtn: document.getElementById('day-today-btn'),
    dayYesterdayBtn: document.getElementById('day-yesterday-btn'),
    historyDateInput: document.getElementById('history-date-input'),
    typicalOverlayToggle: document.getElementById('typical-overlay-toggle'),
    typicalOverlayLabel: document.getElementById('typical-overlay-label'),
    exportRideCsvBtn: document.getElementById('export-ride-csv-btn'),
    exportRideJsonBtn: document.getElementById('export-ride-json-btn'),
    exportAllCsvBtn: document.getElementById('export-all-csv-btn'),
    exportAllJsonBtn: document.getElementById('export-all-json-btn'),
    operatingWindows: document.getElementById('operating-windows'),
    dailyChartTitle: document.getElementById('daily-chart-title'),
    weatherSummary: document.getElementById('weather-summary'),
    chartBandsLegend: document.getElementById('chart-bands-legend'),
    chartDaily: document.getElementById('chart-daily'),
    heatmapBestWindows: document.getElementById('heatmap-best-windows'),
    heatmapContainer: document.getElementById('heatmap-container'),
    chartWeekly: document.getElementById('chart-weekly'),
    chartMonthly: document.getElementById('chart-monthly'),
    refreshAlertsBtn: document.getElementById('refresh-alerts-btn'),
    clearAlertsBtn: document.getElementById('clear-alerts-btn'),
    alertsFeed: document.getElementById('alerts-feed'),
    notificationsEnabled: document.getElementById('notifications-enabled'),
    ntfyTopic: document.getElementById('ntfy-topic'),
    ntfyServer: document.getElementById('ntfy-server'),
    cooldownMinutes: document.getElementById('cooldown-minutes'),
    generateTopicBtn: document.getElementById('generate-topic-btn'),
    settingsForm: document.getElementById('settings-form'),
    saveSettingsBtn: document.getElementById('save-settings-btn'),
    testAlertBtn: document.getElementById('test-alert-btn'),
    settingsFeedback: document.getElementById('settings-feedback'),
    qrCodeFrame: document.getElementById('qr-code-frame'),
    qrUriText: document.getElementById('qr-uri-text'),
    themeDesktopSelect: document.getElementById('theme-desktop-select'),
    themeMobileSelect: document.getElementById('theme-mobile-select'),
    themeColorSelect: document.getElementById('theme-color-select'),
    recordAllStatus: document.getElementById('record-all-status'),
    toastContainer: document.getElementById('toast-container'),
  };

  function getCarbonTheme() {
    return document.body.classList.contains('cds--g100') ? 'g100' : 'g10';
  }

  function getActiveThemeKey() {
    return document.body.dataset.theme || 'carbon';
  }

  function getThemePalette() {
    return THEME_CHART_PALETTES[getActiveThemeKey()] || THEME_CHART_PALETTES.carbon;
  }

  function formatTime(isoString, includeSeconds = true) {
    if (!isoString) return '--';
    const date = new Date(isoString);
    if (Number.isNaN(date.getTime())) return '--';
    return date.toLocaleTimeString([], includeSeconds
      ? { hour: 'numeric', minute: '2-digit', second: '2-digit' }
      : { hour: 'numeric', minute: '2-digit' });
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

  function setOfflineMode(isOffline, cachedAtIso = null) {
    el.offlineBanner.classList.toggle('is-visible', isOffline);
    if (isOffline) {
      const when = cachedAtIso ? ` (cached ${formatTime(cachedAtIso, false)})` : '';
      el.offlineMessage.textContent = `Connection lost — showing last cached wait times${when}.`;
      el.sseStatus.classList.remove('is-live');
      el.sseStatus.classList.add('is-offline');
      el.sseStatusLabel.textContent = 'Offline';
    } else {
      el.sseStatus.classList.add('is-live');
      el.sseStatus.classList.remove('is-offline');
      el.sseStatusLabel.textContent = sseConnected ? 'Live' : 'Polling';
    }
  }

  function setSseStatus(connected) {
    sseConnected = connected;
    if (!navigator.onLine) {
      setOfflineMode(true, currentState.lastPollAt);
      return;
    }
    if (connected) {
      el.sseStatus.classList.add('is-live');
      el.sseStatus.classList.remove('is-offline');
      el.sseStatusLabel.textContent = 'Live';
    } else {
      // Keep status green/online if REST polling is still working; only Offline banner marks real outages
      el.sseStatus.classList.add('is-live');
      el.sseStatus.classList.remove('is-offline');
      el.sseStatusLabel.textContent = 'Polling';
    }
  }

  function setSettingsFeedback(message) {
    el.settingsFeedback.textContent = message;
  }

  function showToast(message, options = {}) {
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

  async function apiFetch(url, options = {}) {
    const { timeoutMs = 12000, signal: externalSignal, headers, ...rest } = options;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const onExternalAbort = () => controller.abort();
    if (externalSignal) {
      if (externalSignal.aborted) controller.abort();
      else externalSignal.addEventListener('abort', onExternalAbort, { once: true });
    }
    try {
      const resp = await fetch(url, {
        headers: { 'Content-Type': 'application/json', ...(headers || {}) },
        signal: controller.signal,
        ...rest,
      });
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
        throw new Error(externalSignal?.aborted ? 'Request cancelled' : 'Request timed out');
      }
      throw err;
    } finally {
      clearTimeout(timer);
      if (externalSignal) externalSignal.removeEventListener('abort', onExternalAbort);
    }
  }

  // -------------------------------------------------------------------------
  // QR Code for Family Sharing (Settings)
  // -------------------------------------------------------------------------
  function buildNtfyUri(server, topic) {
    const cleanTopic = (topic || '').trim().replace(/^\/+/, '');
    if (!cleanTopic) return '';
    let host = (server || 'https://ntfy.sh').trim().replace(/^https?:\/\//i, '').replace(/\/+$/, '');
    if (!host) host = 'ntfy.sh';
    return `ntfy://${host}/${cleanTopic}`;
  }

  function renderNtfyQRCode() {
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

  // -------------------------------------------------------------------------
  // Countdown & Kiosk Clock (synced to lastPollAt, zero pile-up)
  // -------------------------------------------------------------------------
  function computeSecondsRemaining() {
    const interval = currentState.pollIntervalSeconds || 60;
    if (!currentState.lastPollAt) return interval;
    const lastMs = new Date(currentState.lastPollAt).getTime();
    if (Number.isNaN(lastMs)) return interval;
    const elapsedSec = Math.floor((Date.now() - lastMs) / 1000);
    return Math.max(0, interval - elapsedSec);
  }

  function updateClockAndTimers() {
    // Kiosk live clock
    if (window.__wdwTheme.isKiosk && el.kioskClock) {
      el.kioskClock.textContent = new Date().toLocaleTimeString([], {
        hour: 'numeric',
        minute: '2-digit',
        second: '2-digit',
      });
    }

    // Synced countdown
    const remaining = computeSecondsRemaining();
    if (remaining <= 0) {
      el.countdown.textContent = sseConnected ? 'Updating…' : 'Checking…';
      // Guarded fallback poll ONLY when SSE is down, no request is in-flight, and >= 15s since last attempt
      const nowMs = Date.now();
      if (!sseConnected && !isFetchingState && navigator.onLine && nowMs - lastFallbackPollMs >= 15000) {
        lastFallbackPollMs = nowMs;
        loadState(false);
      }
    } else {
      el.countdown.textContent = `Next check in ${remaining}s`;
    }

    // Live tick any active "I'm In Line!" stopwatches
    const timersByRide = new Map((currentState.activeTimers || []).map((t) => [t.rideId, t]));
    for (const [rideId, entry] of rideCardNodes.entries()) {
      const timer = timersByRide.get(rideId);
      if (timer && entry.refs.timerClock) {
        entry.refs.timerClock.textContent = `In line: ${formatElapsedClock(timer.startedAt)}`;
      }
    }
  }

  // -------------------------------------------------------------------------
  // State Application + Local Cache (Offline PWA support)
  // -------------------------------------------------------------------------
  function applyState(state, syncSettingsForm = false) {
    currentState = state;
    try {
      localStorage.setItem(LAST_STATE_CACHE_KEY, JSON.stringify(state));
    } catch (_) {}

    if (navigator.onLine) {
      setOfflineMode(false);
    }

    if (state.lastPollError) {
      showError(`Background poll warning: ${state.lastPollError}`);
    } else {
      clearError();
    }

    if (syncSettingsForm) {
      populateSettingsForm(state.settings);
    }

    if (el.recordAllStatus) {
      const flagState = state.recordAllParkRides
        ? 'Whole-park background recording (RECORD_ALL_PARK_RIDES) is ON.'
        : 'Whole-park background recording (RECORD_ALL_PARK_RIDES) is OFF (tracked rides only).';
      el.recordAllStatus.textContent = `${flagState} Download a full SQLite + state backup or open read-only Kiosk Mode.`;
    }

    syncDashboardCards();
    renderProfilesBar();
    renderTripRecap();
    populateHistoryRideSelect();

    if (
      activeTab === 'history' &&
      (historyMode === 'today' || !lastHistoryPayload) &&
      state.lastPollAt !== lastHistoryLoadedPollAt
    ) {
      loadHistory();
    }

    if (activeTab === 'pulse' && (!lastPulsePayload || lastPulsePayload.lastPollAt !== state.lastPollAt)) {
      loadParkPulse(selectedPulsePark);
    }

    if (activeTab === 'alerts') {
      loadAlerts();
    }

    const cachedRides = parkRidesCache.get(el.parkSelect.value);
    if (cachedRides) renderRideOptions(cachedRides);
    updateClockAndTimers();
  }

  async function loadState(syncSettingsForm = false) {
    if (isFetchingState) return;
    isFetchingState = true;
    try {
      const state = await apiFetch('/api/state');
      applyState(state, syncSettingsForm);
    } catch (err) {
      // Fallback to cached state if offline or server unreachable
      try {
        const cachedRaw = localStorage.getItem(LAST_STATE_CACHE_KEY);
        if (cachedRaw) {
          const cached = JSON.parse(cachedRaw);
          applyState(cached, syncSettingsForm);
          setOfflineMode(true, cached.lastPollAt);
          return;
        }
      } catch (_) {}
      showError(err instanceof Error ? err.message : 'Unable to load tracker state');
    } finally {
      isFetchingState = false;
    }
  }

  // -------------------------------------------------------------------------
  // Server-Sent Events (SSE)
  // -------------------------------------------------------------------------
  function connectSSE() {
    if (typeof EventSource === 'undefined') {
      setSseStatus(false);
      return;
    }
    if (eventSource) {
      try { eventSource.close(); } catch (_) {}
      eventSource = null;
    }

    let firstSyncDone = false;
    const es = new EventSource('/api/events');
    eventSource = es;

    es.onopen = () => {
      setSseStatus(true);
      setOfflineMode(false);
    };

    es.addEventListener('state', (evt) => {
      try {
        const state = JSON.parse(evt.data);
        setSseStatus(true);
        applyState(state, !firstSyncDone);
        firstSyncDone = true;
      } catch (_) {}
    });

    es.onerror = () => {
      setSseStatus(false);
      if (!navigator.onLine) {
        setOfflineMode(true, currentState.lastPollAt);
      } else if (es.readyState === EventSource.CLOSED && !sseReconnectTimer) {
        sseReconnectTimer = setTimeout(() => {
          sseReconnectTimer = null;
          if (navigator.onLine) connectSSE();
        }, 5000);
      }
    };
  }

  // -------------------------------------------------------------------------
  // Sparkline & Good Deal Helpers
  // -------------------------------------------------------------------------
  function renderSparklineSVG(svgEl, points) {
    if (!Array.isArray(points) || points.length < 2) {
      svgEl.innerHTML = '';
      svgEl.style.display = 'none';
      return;
    }
    svgEl.style.display = 'block';
    const w = 104;
    const h = 28;
    const pad = 3;
    const minVal = Math.min(...points);
    const maxVal = Math.max(...points);
    const span = Math.max(10, maxVal - minVal);

    const coords = points.map((v, i) => {
      const x = pad + (i / (points.length - 1)) * (w - pad * 2);
      const y = h - pad - ((v - minVal) / span) * (h - pad * 2);
      return [x, y];
    });

    const d = coords
      .map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`)
      .join(' ');
    const [lastX, lastY] = coords[coords.length - 1];
    svgEl.innerHTML =
      `<path class="sparkline-path" d="${d}"/>` +
      `<circle class="sparkline-dot" cx="${lastX.toFixed(1)}" cy="${lastY.toFixed(1)}" r="2.7"/>`;
  }

  function formatQueueMeta(live) {
    const paid = live?.queue?.PAID_RETURN_TIME;
    const returnQueue = live?.queue?.RETURN_TIME;
    let queueLabel = 'Lightning Lane';
    let queueValue = 'N/A';
    if (paid) {
      const price = paid.price?.formatted ? ` (${paid.price.formatted})` : '';
      const retTime = paid.returnStart ? ` · ${formatTime(paid.returnStart, false)}` : '';
      queueValue = `${paid.state || 'N/A'}${retTime}${price}`;
    } else if (returnQueue) {
      queueLabel = 'Return Time';
      const retTime = returnQueue.returnStart ? ` · ${formatTime(returnQueue.returnStart, false)}` : '';
      queueValue = `${returnQueue.state || 'N/A'}${retTime}`;
    }
    return { queueLabel, queueValue };
  }

  // -------------------------------------------------------------------------
  // In-Place Dashboard Card Patching (zero DOM wipe!)
  // -------------------------------------------------------------------------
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

    // Wait display + trend + sparkline
    const waitDisplay = document.createElement('div');
    waitDisplay.className = 'wait-display';

    const readoutGroup = document.createElement('div');
    readoutGroup.className = 'wait-readout-group';
    const waitNumber = document.createElement('span');
    waitNumber.className = 'wait-number';
    const waitUnit = document.createElement('span');
    waitUnit.className = 'wait-unit';
    readoutGroup.append(waitNumber, waitUnit);

    const trendAndSpark = document.createElement('div');
    trendAndSpark.className = 'wait-trend-and-spark';
    const trendChip = document.createElement('span');
    trendChip.className = 'trend-chip';
    const sparkSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    sparkSvg.setAttribute('viewBox', '0 0 104 28');
    sparkSvg.setAttribute('class', 'sparkline-svg');
    sparkSvg.setAttribute('aria-label', "Today's wait time trend");
    trendAndSpark.append(trendChip, sparkSvg);

    waitDisplay.append(readoutGroup, trendAndSpark);

    // Good Deal badge
    const dealBadge = document.createElement('div');
    dealBadge.className = 'deal-badge';

    // Metadata grid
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
      metaServerChecked.wrapper
    );

    // Active In-Line Timer Banner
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

    // Alert Box with tactile -5 / +5 steppers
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
    const alertMeta = document.createElement('p');
    alertMeta.className = 'alert-meta';
    alertBox.append(alertRow, alertMeta);

    top.append(header, waitDisplay, dealBadge, metaGrid, timerBanner, alertBox);

    // Card Actions
    const actions = document.createElement('div');
    actions.className = 'card-actions';

    const actionsLeft = document.createElement('div');
    actionsLeft.className = 'card-actions-left';

    const inLineBtn = document.createElement('button');
    inLineBtn.type = 'button';
    inLineBtn.className = 'cds--btn cds--btn--tertiary cds--btn--sm';
    inLineBtn.textContent = "I'm in line";

    const historyJumpBtn = document.createElement('button');
    historyJumpBtn.type = 'button';
    historyJumpBtn.className = 'cds--btn cds--btn--ghost cds--btn--sm';
    historyJumpBtn.textContent = 'History';

    actionsLeft.append(inLineBtn, historyJumpBtn);

    const removeBtn = document.createElement('button');
    removeBtn.type = 'button';
    removeBtn.className = 'cds--btn cds--btn--danger-ghost cds--btn--sm';
    removeBtn.textContent = 'Remove';

    actions.append(actionsLeft, removeBtn);
    card.append(top, actions);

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
        trendChip,
        sparkSvg,
        dealBadge,
        metaQueue,
        metaSingle,
        metaApiUpdated,
        metaServerChecked,
        timerBanner,
        timerClock,
        timerSub,
        boardedBtn,
        cancelTimerBtn,
        checkbox,
        thresholdInput,
        alertMeta,
        inLineBtn,
      },
    };

    const commitAlertUpdate = async () => {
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
      } catch (err) {
        showError(err instanceof Error ? err.message : 'Failed to update alert rule');
      }
    };

    const scheduleDebouncedThresholdSave = () => {
      const prev = pendingThresholdTimers.get(ride.id);
      if (prev) clearTimeout(prev);
      const timerId = setTimeout(async () => {
        pendingThresholdTimers.delete(ride.id);
        await commitAlertUpdate();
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
    checkbox.addEventListener('change', commitAlertUpdate);
    thresholdInput.addEventListener('change', commitAlertUpdate);

    inLineBtn.addEventListener('click', async () => {
      inLineBtn.disabled = true;
      try {
        const res = await apiFetch(`/api/timers/${ride.id}/start`, { method: 'POST' });
        applyState(res.state, false);
        showToast(`Timer started for ${entry.rideSnapshot.name}`);
      } catch (err) {
        showError(err instanceof Error ? err.message : 'Unable to start timer');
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
        showError(err instanceof Error ? err.message : 'Unable to finish timer');
      } finally {
        boardedBtn.disabled = false;
      }
    });

    cancelTimerBtn.addEventListener('click', async () => {
      try {
        const res = await apiFetch(`/api/timers/${ride.id}/cancel`, { method: 'POST' });
        applyState(res.state, false);
      } catch (err) {
        showError(err instanceof Error ? err.message : 'Unable to cancel timer');
      }
    });

    historyJumpBtn.addEventListener('click', () => {
      switchTab('history', ride.id);
    });

    removeBtn.addEventListener('click', async () => {
      const removedRide = { ...entry.rideSnapshot };
      try {
        const state = await apiFetch(`/api/rides/${ride.id}`, { method: 'DELETE' });
        applyState(state, false);
        showToast(`Removed ${removedRide.name}`, {
          actionLabel: 'Undo',
          durationMs: 5500,
          onAction: async () => {
            try {
              const restored = await apiFetch('/api/rides', {
                method: 'POST',
                body: JSON.stringify({
                  id: removedRide.id,
                  name: removedRide.name,
                  parkId: removedRide.parkId,
                  alertEnabled: Boolean(removedRide.alertEnabled),
                  thresholdMinutes: Number(removedRide.thresholdMinutes) || 45,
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

    return entry;
  }

  function updateRideCard(entry, ride, activeTimer) {
    entry.rideSnapshot = ride;
    const { card, refs } = entry;
    const live = ride.live;
    const insights = ride.insights || {};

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

    // Trend chip
    if (typeof insights.trendDelta === 'number' && status === 'OPERATING') {
      const delta = insights.trendDelta;
      refs.trendChip.style.display = 'inline-block';
      if (delta <= -5) {
        refs.trendChip.className = 'trend-chip is-down';
        refs.trendChip.textContent = `↓ ${Math.abs(delta)}m`;
      } else if (delta >= 5) {
        refs.trendChip.className = 'trend-chip is-up';
        refs.trendChip.textContent = `↑ ${delta}m`;
      } else {
        refs.trendChip.className = 'trend-chip is-flat';
        refs.trendChip.textContent = '→ steady';
      }
      refs.trendChip.title = insights.trendWindowMinutes
        ? `Change over the last ${insights.trendWindowMinutes} min`
        : 'Recent wait trend';
    } else {
      refs.trendChip.style.display = 'none';
    }

    // Sparkline
    renderSparklineSVG(refs.sparkSvg, insights.sparkline);

    // Good Deal / Typical Hour Badge
    if (
      status === 'OPERATING' &&
      typeof standbyWait === 'number' &&
      typeof insights.pctVsTypical === 'number' &&
      insights.hourLabel
    ) {
      const pct = insights.pctVsTypical;
      if (pct <= -15) {
        refs.dealBadge.className = 'deal-badge is-good';
        refs.dealBadge.textContent = `Good deal · ${Math.abs(pct)}% shorter than usual for ${insights.hourLabel}`;
      } else if (pct >= 20) {
        refs.dealBadge.className = 'deal-badge is-busy';
        refs.dealBadge.textContent = `${pct}% busier than usual for ${insights.hourLabel}`;
      } else {
        refs.dealBadge.className = 'deal-badge is-typical';
        refs.dealBadge.textContent = `Typical for ${insights.hourLabel} (avg ${insights.typicalHourWait}m)`;
      }
    } else {
      refs.dealBadge.className = 'deal-badge';
      refs.dealBadge.textContent = '';
    }

    // Metadata
    const { queueLabel, queueValue } = formatQueueMeta(live);
    refs.metaQueue.labelEl.textContent = queueLabel;
    refs.metaQueue.valueEl.textContent = queueValue;
    const singleRider = live?.queue?.SINGLE_RIDER?.waitTime;
    refs.metaSingle.valueEl.textContent = typeof singleRider === 'number' ? `${singleRider} min` : 'N/A';
    refs.metaApiUpdated.valueEl.textContent = formatTime(live?.lastUpdated);
    refs.metaServerChecked.valueEl.textContent = formatTime(currentState.lastPollAt);

    // Active In-Line Timer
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

    // Alert controls (preserve focused / pending inputs!)
    if (document.activeElement !== refs.checkbox) {
      refs.checkbox.checked = Boolean(ride.alertEnabled);
    }
    if (
      document.activeElement !== refs.thresholdInput &&
      !pendingThresholdTimers.has(ride.id)
    ) {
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

  function syncDashboardCards() {
    const rides = currentState.trackedRides || [];
    const timersByRide = new Map((currentState.activeTimers || []).map((t) => [t.rideId, t]));

    if (rides.length === 0) {
      rideCardNodes.clear();
      el.dashboardGrid.innerHTML =
        '<div class="cds--tile empty-state">No rides tracked yet. Pick a park and ride above or add one from Park Pulse.</div>';
      return;
    }

    // Remove empty-state placeholder if present
    const emptyEl = el.dashboardGrid.querySelector('.empty-state');
    if (emptyEl) emptyEl.remove();

    const activeIds = new Set(rides.map((r) => r.id));
    for (const [rideId, entry] of rideCardNodes.entries()) {
      if (!activeIds.has(rideId)) {
        entry.card.remove();
        rideCardNodes.delete(rideId);
      }
    }

    rides.forEach((ride, idx) => {
      let entry = rideCardNodes.get(ride.id);
      if (!entry) {
        entry = createRideCard(ride);
        rideCardNodes.set(ride.id, entry);
      }
      updateRideCard(entry, ride, timersByRide.get(ride.id) || null);

      const currentAtIdx = el.dashboardGrid.children[idx];
      if (currentAtIdx !== entry.card) {
        el.dashboardGrid.insertBefore(entry.card, currentAtIdx || null);
      }
    });
  }

  // -------------------------------------------------------------------------
  // Trip Profiles Bar
  // -------------------------------------------------------------------------
  function renderProfilesBar() {
    const profiles = currentState.profiles || [];
    const sig = JSON.stringify(profiles);
    if (sig === lastProfilesSignature) return;
    lastProfilesSignature = sig;

    el.profilesList.innerHTML = '<span class="profiles-label">Trip Profiles</span>';
    if (profiles.length === 0) {
      const hint = document.createElement('span');
      hint.className = 'status-feedback';
      hint.textContent = 'Save your current rides as a one-click park preset →';
      el.profilesList.appendChild(hint);
      return;
    }

    for (const prof of profiles) {
      const chip = document.createElement('span');
      chip.className = 'profile-chip';

      const applyBtn = document.createElement('button');
      applyBtn.type = 'button';
      applyBtn.className = 'profile-chip-apply';
      applyBtn.textContent = prof.name;
      applyBtn.title = `Switch tracked rides to "${prof.name}" (${prof.rides.length} rides)`;
      applyBtn.addEventListener('click', async () => {
        try {
          const state = await apiFetch(`/api/profiles/${prof.id}/apply`, { method: 'POST' });
          applyState(state, false);
          showToast(`Loaded preset "${prof.name}" (${prof.rides.length} rides)`);
        } catch (err) {
          showError(err instanceof Error ? err.message : 'Failed to apply profile');
        }
      });

      const countSpan = document.createElement('span');
      countSpan.className = 'profile-chip-count';
      countSpan.textContent = `(${prof.rides.length})`;

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'profile-chip-del';
      delBtn.textContent = '×';
      delBtn.setAttribute('aria-label', `Delete profile ${prof.name}`);
      delBtn.addEventListener('click', async () => {
        try {
          const state = await apiFetch(`/api/profiles/${prof.id}`, { method: 'DELETE' });
          applyState(state, false);
          showToast(`Deleted preset "${prof.name}"`);
        } catch (err) {
          showError(err instanceof Error ? err.message : 'Failed to delete profile');
        }
      });

      chip.append(applyBtn, countSpan, delBtn);
      el.profilesList.appendChild(chip);
    }
  }

  // -------------------------------------------------------------------------
  // Trip Recap Card ("I'm In Line!" Actual vs. Posted)
  // -------------------------------------------------------------------------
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
      { label: 'Posted vs. Actual (Today)', value: `${Math.round(summary.today.totalPostedMinutes)}m / ${Math.round(summary.today.totalActualMinutes)}m` },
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
      box.innerHTML = `<p class="weather-stat-label"></p><p class="weather-stat-value"></p>`;
      box.children[0].textContent = st.label;
      box.children[1].textContent = st.value;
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

  // -------------------------------------------------------------------------
  // Park Pulse Tab ("Browse All Rides")
  // -------------------------------------------------------------------------
  function waitPillClass(status, wait) {
    if (status !== 'OPERATING' || typeof wait !== 'number') return 'is-down';
    if (wait <= 15) return 'is-short';
    if (wait <= 45) return 'is-moderate';
    return 'is-busy';
  }

  function createPulseRideRow(ride) {
    const row = document.createElement('div');
    row.className = 'pulse-ride-row';

    const info = document.createElement('div');
    info.className = 'pulse-ride-info';
    const name = document.createElement('p');
    name.className = 'pulse-ride-name';
    name.textContent = ride.name;
    const sub = document.createElement('p');
    sub.className = 'pulse-ride-sub';
    const sr = typeof ride.singleRiderWait === 'number' ? ` · Single Rider ${ride.singleRiderWait}m` : '';
    sub.textContent = `${ride.status}${sr}`;
    info.append(name, sub);

    const right = document.createElement('div');
    right.className = 'pulse-ride-right';

    const pill = document.createElement('span');
    pill.className = `pulse-wait-pill ${waitPillClass(ride.status, ride.waitMinutes)}`;
    pill.textContent = typeof ride.waitMinutes === 'number' ? `${ride.waitMinutes}m` : ride.status;

    const trackedIds = new Set((currentState.trackedRides || []).map((r) => r.id));
    const isTracked = trackedIds.has(ride.id);

    const trackBtn = document.createElement('button');
    trackBtn.type = 'button';
    trackBtn.className = isTracked
      ? 'cds--btn cds--btn--secondary cds--btn--sm'
      : 'cds--btn cds--btn--primary cds--btn--sm';
    trackBtn.textContent = isTracked ? 'Tracked ✓' : '+ Track';
    trackBtn.disabled = isTracked;
    if (!isTracked) {
      trackBtn.addEventListener('click', async () => {
        trackBtn.disabled = true;
        try {
          const state = await apiFetch('/api/rides', {
            method: 'POST',
            body: JSON.stringify({
              id: ride.id,
              name: ride.name,
              parkId: ride.parkId,
              alertEnabled: false,
              thresholdMinutes: 45,
            }),
          });
          applyState(state, false);
          showToast(`Tracking ${ride.name}`);
          if (lastPulsePayload) renderParkPulse(lastPulsePayload);
        } catch (err) {
          trackBtn.disabled = false;
          showError(err instanceof Error ? err.message : 'Unable to track ride');
        }
      });
    }

    right.append(pill, trackBtn);
    row.append(info, right);
    return row;
  }

  function renderParkPulse(data) {
    lastPulsePayload = data;
    el.pulseAllTitle.textContent = `All ${data.parkName} Attractions (${data.allRides.length})`;

    const kpis = [
      { label: 'Park Avg Wait', value: typeof data.avgWait === 'number' ? `${data.avgWait} min` : '--' },
      { label: 'Operating', value: String(data.operatingCount) },
      { label: 'Walk-Ons (≤ 15m)', value: String(data.walkOns.length) },
      { label: 'Currently Down', value: String(data.downCount) },
    ];
    el.pulseKpiGrid.innerHTML = '';
    for (const k of kpis) {
      const card = document.createElement('div');
      card.className = 'weather-stat';
      card.innerHTML = '<p class="weather-stat-label"></p><p class="weather-stat-value"></p>';
      card.children[0].textContent = k.label;
      card.children[1].textContent = k.value;
      el.pulseKpiGrid.appendChild(card);
    }

    el.pulseWalkons.innerHTML = '';
    if (data.walkOns.length === 0) {
      el.pulseWalkons.innerHTML = '<p class="status-feedback">No walk-ons (≤ 15 min) right now.</p>';
    } else {
      for (const r of data.walkOns) el.pulseWalkons.appendChild(createPulseRideRow(r));
    }

    el.pulseDown.innerHTML = '';
    if (data.downRides.length === 0) {
      el.pulseDown.innerHTML = '<p class="status-feedback">No rides reported down right now!</p>';
    } else {
      for (const r of data.downRides) el.pulseDown.appendChild(createPulseRideRow(r));
    }

    renderPulseFilteredList();
  }

  function renderPulseFilteredList() {
    if (!lastPulsePayload) return;
    const q = (el.pulseSearchInput.value || '').trim().toLowerCase();
    const filtered = q
      ? lastPulsePayload.allRides.filter((r) => r.name.toLowerCase().includes(q))
      : lastPulsePayload.allRides;

    el.pulseAllList.innerHTML = '';
    if (filtered.length === 0) {
      el.pulseAllList.innerHTML = '<p class="status-feedback">No matching attractions.</p>';
      return;
    }
    for (const r of filtered) el.pulseAllList.appendChild(createPulseRideRow(r));
  }

  async function loadParkPulse(parkId) {
    selectedPulsePark = parkId;
    for (const btn of el.pulseParkPills.querySelectorAll('button[data-pulse-park]')) {
      const isSelected = btn.dataset.pulsePark === parkId;
      btn.className = isSelected
        ? 'cds--btn cds--btn--primary cds--btn--sm'
        : 'cds--btn cds--btn--secondary cds--btn--sm';
    }
    if (parkPulseAbort) parkPulseAbort.abort();
    const ctrl = new AbortController();
    parkPulseAbort = ctrl;

    const switchingPark = !lastPulsePayload || lastPulsePayload.parkId !== parkId;
    if (switchingPark) {
      el.pulseAllTitle.textContent = 'Loading park attractions…';
      el.pulseWalkons.innerHTML = '<p class="status-feedback">Loading…</p>';
      el.pulseDown.innerHTML = '<p class="status-feedback">Loading…</p>';
      el.pulseAllList.innerHTML = '<p class="status-feedback">Loading…</p>';
    }

    try {
      const data = await apiFetch(`/api/parks/${parkId}/pulse`, { signal: ctrl.signal });
      if (parkPulseAbort !== ctrl) return;
      renderParkPulse(data);
    } catch (err) {
      if (err && err.message === 'Request cancelled') return;
      if (switchingPark) {
        el.pulseAllTitle.textContent = 'Unable to load park attractions';
        el.pulseWalkons.innerHTML = '<p class="status-feedback">Failed to load.</p>';
        el.pulseDown.innerHTML = '<p class="status-feedback">Failed to load.</p>';
        el.pulseAllList.innerHTML = '<p class="status-feedback">Failed to load.</p>';
      }
      showError(err instanceof Error ? err.message : 'Unable to load Park Pulse');
    }
  }

  // -------------------------------------------------------------------------
  // Ride Picker
  // -------------------------------------------------------------------------
  async function loadRidesForPark(parkId) {
    if (parkRidesAbort) parkRidesAbort.abort();
    const ctrl = new AbortController();
    parkRidesAbort = ctrl;

    el.rideSelect.disabled = true;
    el.addRideBtn.disabled = true;
    el.rideSelect.innerHTML = '<option value="">Loading rides…</option>';

    try {
      let rides = parkRidesCache.get(parkId);
      if (!rides) {
        const data = await apiFetch(`/api/parks/${parkId}/rides`, { signal: ctrl.signal });
        if (parkRidesAbort !== ctrl) return;
        rides = data.rides || [];
        parkRidesCache.set(parkId, rides);
      }
      renderRideOptions(rides);
    } catch (err) {
      if (err && err.message === 'Request cancelled') return;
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

  // -------------------------------------------------------------------------
  // History Tab: Daily Chart + Shaded DOWN/Rain Bands + Typical Overlay + Heatmap
  // -------------------------------------------------------------------------
  function populateHistoryRideSelect(forceRideId = null) {
    const signature = JSON.stringify(
      currentState.trackedRides.map((r) => [r.id, r.name, r.parkName])
    );
    if (signature !== lastHistorySelectSignature) {
      lastHistorySelectSignature = signature;
      const previous = forceRideId || el.historyRideSelect.value;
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
    } else if (forceRideId) {
      el.historyRideSelect.value = forceRideId;
    }
  }

  function destroyChart(key) {
    if (key === 'daily' && dailyBandsResizeObserver) {
      dailyBandsResizeObserver.disconnect();
      dailyBandsResizeObserver = null;
    }
    if (chartInstances[key]) {
      try {
        chartInstances[key].destroy();
      } catch (_) {}
      chartInstances[key] = null;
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
      label.textContent = `${type}: ${formatTime(w.startTime, false)} – ${formatTime(w.endTime, false)}`;
      tag.appendChild(label);
      el.operatingWindows.appendChild(tag);
    }
  }

  function renderWeatherAndUptimeSummary(summary, uptimeStats) {
    el.weatherSummary.innerHTML = '';
    const stats = [];

    if (uptimeStats && typeof uptimeStats.uptimePercent === 'number') {
      const outages = uptimeStats.outageCount || 0;
      const outageText = outages === 1 ? '1 outage' : `${outages} outages`;
      stats.push({
        label: 'Uptime',
        value: `${uptimeStats.uptimePercent}% (${outageText})`,
      });
    } else {
      stats.push({ label: 'Uptime', value: '--' });
    }

    if (summary) {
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

      stats.push(
        { label: 'Avg Wait (Dry)', value: dryText },
        { label: 'Avg Wait (Rain / Storm)', value: rainText },
        { label: 'Temp Range', value: tempText },
        { label: 'DOWN During Rain', value: downText }
      );
    }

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

  function injectShadedBandsIntoChart(mount, domainMinMs, domainMaxMs, downSpans, rainSpans) {
    const svg = mount.querySelector('svg.cds--cc--chart-svg');
    if (!svg) return;
    const backdrop = svg.querySelector('rect.chart-grid-backdrop');
    if (!backdrop) return;
    const parentGroup = backdrop.parentElement;
    if (!parentGroup) return;

    const existing = parentGroup.querySelector('g.wdw-chart-bands');
    if (existing) existing.remove();

    const width = parseFloat(backdrop.getAttribute('width') || '0');
    const height = parseFloat(backdrop.getAttribute('height') || '0');
    const bx = parseFloat(backdrop.getAttribute('x') || '0');
    const by = parseFloat(backdrop.getAttribute('y') || '0');
    const spanMs = domainMaxMs - domainMinMs;
    if (width <= 0 || height <= 0 || spanMs <= 0) return;

    const svgNs = 'http://www.w3.org/2000/svg';
    const g = document.createElementNS(svgNs, 'g');
    g.setAttribute('class', 'wdw-chart-bands');

    const addBand = (startIso, endIso, fill, stroke, tooltipText) => {
      const sMs = new Date(startIso).getTime();
      const eMs = new Date(endIso).getTime();
      if (Number.isNaN(sMs) || Number.isNaN(eMs)) return;
      const x1 = Math.max(0, Math.min(width, ((sMs - domainMinMs) / spanMs) * width));
      const x2 = Math.max(0, Math.min(width, ((eMs - domainMinMs) / spanMs) * width));
      const rectW = Math.max(3, x2 - x1);
      if (x1 >= width || x2 <= 0) return;

      const rect = document.createElementNS(svgNs, 'rect');
      rect.setAttribute('x', (bx + x1).toFixed(1));
      rect.setAttribute('y', by.toFixed(1));
      rect.setAttribute('width', Math.min(rectW, width - x1).toFixed(1));
      rect.setAttribute('height', height.toFixed(1));
      rect.setAttribute('fill', fill);
      rect.setAttribute('stroke', stroke);
      rect.setAttribute('stroke-width', '1');
      const title = document.createElementNS(svgNs, 'title');
      title.textContent = tooltipText;
      rect.appendChild(title);
      g.appendChild(rect);
    };

    for (const r of rainSpans || []) {
      addBand(
        r.start,
        r.end,
        'rgba(59, 130, 246, 0.16)',
        'rgba(59, 130, 246, 0.35)',
        `${r.condition || 'Rain'}: ${formatTime(r.start, false)} – ${formatTime(r.end, false)}`
      );
    }

    for (const d of downSpans || []) {
      addBand(
        d.start,
        d.end,
        'rgba(239, 68, 68, 0.22)',
        'rgba(239, 68, 68, 0.55)',
        `DOWN: ${formatTime(d.start, false)} – ${formatTime(d.end, false)} (${d.durationMinutes} min)`
      );
    }

    backdrop.insertAdjacentElement('afterend', g);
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
        tag.innerHTML = `<span class="cds--tag__label">Best: ${bw.weekday} ${bw.hourLabel} (${bw.avgWait}m)</span>`;
        el.heatmapBestWindows.appendChild(tag);
      }
    }

    const cellMap = new Map(heatmap.cells.map((c) => [`${c.weekdayIndex}|${c.hour}`, c]));
    const vals = heatmap.cells.map((c) => c.avgWait);
    const minW = Math.min(...vals);
    const maxW = Math.max(...vals);
    const span = Math.max(10, maxW - minW);
    const isDark = document.body.classList.contains('cds--g100');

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
          td.className = 'heatmap-cell';
          const ratio = Math.max(0, Math.min(1, (cell.avgWait - minW) / span));
          // Green (145) -> Amber (42) -> Red (4)
          const hue = Math.round(145 - ratio * 141);
          const bgAlpha = isDark ? 0.34 : 0.24;
          td.style.backgroundColor = `hsla(${hue}, 78%, ${isDark ? 48 : 50}%, ${bgAlpha})`;
          td.style.color = isDark ? `hsl(${hue}, 90%, 82%)` : `hsl(${hue}, 75%, 24%)`;
          td.textContent = `${Math.round(cell.avgWait)}`;
          td.title = `${cell.weekday} ${cell.hourLabel}: avg ${cell.avgWait} min (${cell.samples} samples)`;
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
    renderWeatherAndUptimeSummary(payload.weatherSummary, payload.uptimeStats);

    // Bands legend
    const downSpans = payload.downSpans || [];
    const rainSpans = payload.rainSpans || [];
    const legendParts = [];
    if (downSpans.length > 0) {
      legendParts.push(`<span><span class="band-swatch is-down"></span>DOWN (${downSpans.length} span${downSpans.length === 1 ? '' : 's'})</span>`);
    }
    if (rainSpans.length > 0) {
      legendParts.push(`<span><span class="band-swatch is-rain"></span>Rain / Storm (${rainSpans.length} span${rainSpans.length === 1 ? '' : 's'})</span>`);
    }
    el.chartBandsLegend.innerHTML = legendParts.join('');

    // 1. Daily Chart (Wait + Optional Typical Overlay + Temperature + Shaded DOWN/Rain Bands)
    const hasWaits = payload.dailySeries && payload.dailySeries.length > 0;
    const weatherPts = (payload.weatherSeries || []).filter((w) => typeof w.tempF === 'number');
    const hasWeather = weatherPts.length > 0;
    const typicalPts = showTypicalOverlay ? payload.typicalCurve || [] : [];

    if (!hasWaits && !hasWeather) {
      renderEmptyChart(el.chartDaily, 'daily', 'No OPERATING open-hours samples recorded for this date.');
    } else if (typeof window.Charts === 'undefined') {
      renderEmptyChart(el.chartDaily, 'daily', 'Chart library is still loading…');
    } else {
      const mount = createChartMount(el.chartDaily, 'daily');
      const waitData = (payload.dailySeries || []).map((pt) => ({
        group: pt.operatingType || 'Operating',
        date: pt.time,
        value: pt.waitMinutes,
      }));

      // Filter typical curve to the ride's plotted time window when waits exist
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

      const waitDatasets = ['Early Entry', 'Operating', 'Extended Evening'];
      if (typicalData.length > 0) waitDatasets.push(typicalLabel);

      const colorScale = {
        'Early Entry': palette['Early Entry'],
        Operating: palette.Operating,
        'Extended Evening': palette['Extended Evening'],
        [typicalLabel]: palette.typical,
        'Temperature (°F)': palette.temp,
      };

      const allPlottedTimes = [...waitData, ...typicalData, ...tempData]
        .map((d) => new Date(d.date).getTime())
        .filter((t) => !Number.isNaN(t));
      const domainMinMs = allPlottedTimes.length ? Math.min(...allPlottedTimes) : 0;
      const domainMaxMs = allPlottedTimes.length ? Math.max(...allPlottedTimes) : 0;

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

        chartInstances.daily = new window.Charts.ComboChart(mount, {
          data: [...waitData, ...typicalData, ...tempData],
          options: {
            theme,
            height: '360px',
            axes: {
              bottom: { mapsTo: 'date', scaleType: 'time' },
              left: {
                mapsTo: 'value',
                title: 'Wait (min)',
                scaleType: 'linear',
                correspondingDatasets: waitDatasets,
              },
              right: {
                mapsTo: 'value',
                title: 'Temp (°F)',
                scaleType: 'linear',
                correspondingDatasets: ['Temperature (°F)'],
              },
            },
            comboChartTypes: comboTypes,
            color: { scale: colorScale },
            curve: 'curveMonotoneX',
            points: { radius: 3 },
          },
        });
      } else {
        chartInstances.daily = new window.Charts.LineChart(mount, {
          data: [...waitData, ...typicalData],
          options: {
            theme,
            height: '360px',
            axes: {
              bottom: { mapsTo: 'date', scaleType: 'time' },
              left: { mapsTo: 'value', title: 'Wait (min)', scaleType: 'linear' },
            },
            color: { scale: colorScale },
            curve: 'curveMonotoneX',
            points: { radius: 3 },
          },
        });
      }

      // Overlay shaded DOWN & Rain bands aligned to the Carbon chart SVG grid
      if (downSpans.length > 0 || rainSpans.length > 0) {
        lastDailyBandsContext = { mount, domainMinMs, domainMaxMs, downSpans, rainSpans };
        const applyBands = () => {
          if (!lastDailyBandsContext) return;
          const ctx = lastDailyBandsContext;
          injectShadedBandsIntoChart(
            ctx.mount,
            ctx.domainMinMs,
            ctx.domainMaxMs,
            ctx.downSpans,
            ctx.rainSpans
          );
        };
        setTimeout(applyBands, 120);
        setTimeout(applyBands, 450);
        if (typeof ResizeObserver !== 'undefined') {
          dailyBandsResizeObserver = new ResizeObserver(() => setTimeout(applyBands, 80));
          dailyBandsResizeObserver.observe(mount);
        }
      }
    }

    // 2. Heatmap
    renderHeatmap(payload.heatmap);

    // 3. Weekly Grouped Bar Chart
    if (!payload.weeklyAverages || payload.weeklyAverages.length === 0) {
      renderEmptyChart(el.chartWeekly, 'weekly', 'No 7-day history recorded yet.');
    } else if (typeof window.Charts !== 'undefined') {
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
      chartInstances.weekly = new window.Charts.GroupedBarChart(mount, {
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

    // 4. Monthly Daily Average Bar Chart
    if (!payload.monthlyAverages || payload.monthlyAverages.length === 0) {
      renderEmptyChart(el.chartMonthly, 'monthly', 'No 30-day history recorded yet.');
    } else if (typeof window.Charts !== 'undefined') {
      const mount = createChartMount(el.chartMonthly, 'monthly');
      const monthlyData = [...payload.monthlyAverages]
        .sort((a, b) => a.date.localeCompare(b.date))
        .map((item) => ({
          group: 'Daily Average',
          key: formatChartDate(item.date, 'short'),
          value: item.avgWait,
        }));
      chartInstances.monthly = new window.Charts.SimpleBarChart(mount, {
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

  function updateHistoryDayButtons() {
    el.dayTodayBtn.className =
      historyMode === 'today'
        ? 'cds--btn cds--btn--primary cds--btn--sm'
        : 'cds--btn cds--btn--secondary cds--btn--sm';
    el.dayYesterdayBtn.className =
      historyMode === 'yesterday'
        ? 'cds--btn cds--btn--primary cds--btn--sm'
        : 'cds--btn cds--btn--secondary cds--btn--sm';
  }

  async function loadHistory() {
    const rideId = el.historyRideSelect.value;
    if (!rideId) {
      el.chartDaily.innerHTML = '<p class="chart-empty">Add a ride on the Live tab to view history.</p>';
      el.heatmapContainer.innerHTML = '';
      el.chartWeekly.innerHTML = '';
      el.chartMonthly.innerHTML = '';
      return;
    }
    const qs =
      historyMode === 'custom' && historyCustomDate
        ? `date=${encodeURIComponent(historyCustomDate)}`
        : `day=${historyMode === 'yesterday' ? 'yesterday' : 'today'}`;
    try {
      const payload = await apiFetch(`/api/history/${rideId}?${qs}`);
      lastHistoryLoadedPollAt = currentState.lastPollAt;
      renderHistoryCharts(payload);
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Unable to load history');
    }
  }

  // -------------------------------------------------------------------------
  // Alerts Feed Tab
  // -------------------------------------------------------------------------
  const ALERT_TYPE_LABELS = {
    threshold: ['Wait Alert', 'cds--tag--blue'],
    back_online: ['Back Online', 'cds--tag--teal'],
    test: ['Test', 'cds--tag--purple'],
  };

  function renderAlertsFeed(alerts) {
    el.alertsTabBadge.textContent = alerts.length > 0 ? String(Math.min(alerts.length, 99)) : '';
    el.alertsFeed.innerHTML = '';
    if (!alerts || alerts.length === 0) {
      el.alertsFeed.innerHTML =
        '<p class="chart-empty">No notifications logged yet. Trigger a test alert in Settings or arm a ride alert.</p>';
      return;
    }

    for (const item of alerts) {
      const row = document.createElement('article');
      row.className = 'alert-log-item';

      const top = document.createElement('div');
      top.className = 'alert-log-top';

      const title = document.createElement('h3');
      title.className = 'alert-log-title';
      title.textContent = item.title;

      const badges = document.createElement('div');
      badges.className = 'alert-log-badges';

      const [typeLabel, typeClass] = ALERT_TYPE_LABELS[item.alertType] || ['Alert', 'cds--tag--cool-gray'];
      const typeTag = document.createElement('span');
      typeTag.className = `cds--tag ${typeClass}`;
      typeTag.innerHTML = `<span class="cds--tag__label">${typeLabel}</span>`;

      const statusTag = document.createElement('span');
      const ok = item.status === 'sent';
      statusTag.className = `cds--tag ${ok ? 'cds--tag--green' : 'cds--tag--red'}`;
      statusTag.innerHTML = `<span class="cds--tag__label">${ok ? 'Sent' : 'Failed'}</span>`;

      badges.append(typeTag, statusTag);
      top.append(title, badges);

      const body = document.createElement('p');
      body.className = 'alert-log-body';
      body.textContent = item.message;

      const meta = document.createElement('p');
      meta.className = 'alert-log-meta';
      const errPart = item.error ? ` · Error: ${item.error}` : '';
      meta.textContent = `${item.parkName} · ${formatTime(item.createdAt)} (${item.localDate})${errPart}`;

      row.append(top, body, meta);
      el.alertsFeed.appendChild(row);
    }
  }

  async function loadAlerts() {
    try {
      const data = await apiFetch('/api/alerts?limit=100');
      renderAlertsFeed(data.alerts || []);
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Unable to load alert log');
    }
  }

  // -------------------------------------------------------------------------
  // Tab Switching
  // -------------------------------------------------------------------------
  function switchTab(tab, preselectRideId = null) {
    activeTab = tab;
    const mapping = [
      ['live', el.tabBtnLive, el.tabPanelLive],
      ['pulse', el.tabBtnPulse, el.tabPanelPulse],
      ['history', el.tabBtnHistory, el.tabPanelHistory],
      ['alerts', el.tabBtnAlerts, el.tabPanelAlerts],
      ['notifications', el.tabBtnNotifications, el.tabPanelNotifications],
    ];

    for (const [key, btn, panel] of mapping) {
      const active = key === tab;
      panel.classList.toggle('is-active', active);
      btn.parentElement.classList.toggle('cds--tabs__nav-item--selected', active);
      btn.setAttribute('aria-selected', String(active));
    }

    if (tab === 'pulse') {
      loadParkPulse(selectedPulsePark);
    } else if (tab === 'history') {
      populateHistoryRideSelect(preselectRideId);
      loadHistory();
    } else if (tab === 'alerts') {
      loadAlerts();
    } else if (tab === 'notifications') {
      renderNtfyQRCode();
    }
  }

  // -------------------------------------------------------------------------
  // Event Wiring
  // -------------------------------------------------------------------------
  el.tabBtnLive.addEventListener('click', () => switchTab('live'));
  el.tabBtnPulse.addEventListener('click', () => switchTab('pulse'));
  el.tabBtnHistory.addEventListener('click', () => switchTab('history'));
  el.tabBtnAlerts.addEventListener('click', () => switchTab('alerts'));
  el.tabBtnNotifications.addEventListener('click', () => switchTab('notifications'));

  // Cryptographically secure random topic generator
  el.generateTopicBtn.addEventListener('click', () => {
    const bytes = new Uint8Array(6);
    if (window.crypto && typeof window.crypto.getRandomValues === 'function') {
      window.crypto.getRandomValues(bytes);
    } else {
      for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
    }
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    el.ntfyTopic.value = `wdw-trip-${hex}`;
    renderNtfyQRCode();
    setSettingsFeedback('Generated a secure random topic — click Save settings to apply.');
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
      loadAlerts();
      setSettingsFeedback('Test notification sent! Check your ntfy app or Alerts tab.');
    } catch (err) {
      setSettingsFeedback('');
      loadAlerts();
      showError(err instanceof Error ? err.message : 'Test notification failed');
    } finally {
      el.testAlertBtn.disabled = false;
    }
  });

  // Profiles form
  el.profileSaveForm.addEventListener('submit', async (e) => {
    e.preventDefault();
    const name = el.profileNameInput.value.trim();
    if (!name) return;
    try {
      const res = await apiFetch('/api/profiles', {
        method: 'POST',
        body: JSON.stringify({ name }),
      });
      el.profileNameInput.value = '';
      applyState(res.state, false);
      showToast(`Saved preset "${name}"`);
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Failed to save preset');
    }
  });

  // Ride picker & add form
  el.parkSelect.addEventListener('change', (e) => loadRidesForPark(e.target.value));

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
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Refresh failed');
    } finally {
      el.refreshAllBtn.disabled = false;
    }
  });

  // Park Pulse controls
  el.pulseParkPills.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-pulse-park]');
    if (!btn) return;
    loadParkPulse(btn.dataset.pulsePark);
  });
  el.pulseSearchInput.addEventListener('input', renderPulseFilteredList);

  // History controls
  el.historyRideSelect.addEventListener('change', () => loadHistory());

  el.dayTodayBtn.addEventListener('click', () => {
    historyMode = 'today';
    updateHistoryDayButtons();
    loadHistory();
  });

  el.dayYesterdayBtn.addEventListener('click', () => {
    historyMode = 'yesterday';
    updateHistoryDayButtons();
    loadHistory();
  });

  el.historyDateInput.addEventListener('change', () => {
    if (!el.historyDateInput.value) return;
    historyMode = 'custom';
    historyCustomDate = el.historyDateInput.value;
    updateHistoryDayButtons();
    loadHistory();
  });

  el.typicalOverlayToggle.addEventListener('change', () => {
    showTypicalOverlay = el.typicalOverlayToggle.checked;
    if (lastHistoryPayload) renderHistoryCharts(lastHistoryPayload);
  });

  // Exports
  const triggerDownload = (url) => {
    const a = document.createElement('a');
    a.href = url;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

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

  // Alerts tab buttons
  el.refreshAlertsBtn.addEventListener('click', loadAlerts);
  el.clearAlertsBtn.addEventListener('click', async () => {
    try {
      await apiFetch('/api/alerts', { method: 'DELETE' });
      renderAlertsFeed([]);
      showToast('Alert log cleared');
    } catch (err) {
      showError(err instanceof Error ? err.message : 'Unable to clear alerts');
    }
  });

  // Theme controls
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

  window.__wdwTheme.mqDark.addEventListener('change', () => {
    window.__wdwTheme.apply(window.__wdwTheme.load());
    if (activeTab === 'history' && lastHistoryPayload) {
      renderHistoryCharts(lastHistoryPayload);
    }
  });

  window.__wdwTheme.mqMobile.addEventListener('change', () => {
    window.__wdwTheme.apply(window.__wdwTheme.load());
  });

  window.addEventListener('online', () => {
    setOfflineMode(false);
    connectSSE();
    loadState(false);
  });

  window.addEventListener('offline', () => {
    setOfflineMode(true, currentState.lastPollAt);
  });

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && navigator.onLine) {
      loadState(false);
      if (!eventSource || eventSource.readyState === EventSource.CLOSED) {
        connectSSE();
      }
    }
  });

  // Register PWA Service Worker
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('/sw.js').catch(() => {});
    });
  }

  // Bootstrap
  setInterval(updateClockAndTimers, 1000);
  loadState(true);
  loadRidesForPark(el.parkSelect.value);
  loadAlerts();
  connectSSE();
})();
