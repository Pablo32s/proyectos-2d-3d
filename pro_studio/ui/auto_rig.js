/* Isolated vanilla JS controller for B3 Auto-Rig (UniRig, `game_creature` extension). */
(() => {
  'use strict';

  const OPTIONS_URL = '/api/pro/auto-rig/options';
  const RIG_URL = '/api/pro/auto-rig';

  function byId(id) {
    return document.getElementById(id);
  }

  function isSafeArtifactUrl(url) {
    if (typeof url !== 'string' || !url.length) return false;
    return url.startsWith('/') && !url.startsWith('//');
  }

  function extractErrorMessage(response, rawBody) {
    if (rawBody) {
      try {
        const parsed = JSON.parse(rawBody);
        if (parsed && typeof parsed.detail === 'string' && parsed.detail.trim()) {
          return parsed.detail.trim();
        }
      } catch (_err) {
        if (rawBody.trim().length < 240) return rawBody.trim();
      }
    }
    return 'Request failed with HTTP ' + response.status + '.';
  }

  function init() {
    const form = byId('ar-form');
    if (!form) return;

    const statusBadge = byId('ar-availability');
    const availabilityNote = byId('ar-availability-note');
    const meshInput = byId('ar-mesh');
    const engineSelect = byId('ar-engine');
    const seedInput = byId('ar-seed');
    const keepCheck = byId('ar-keep-intermediates');
    const submitBtn = byId('ar-submit-btn');
    const alertBox = byId('ar-alert');
    const progressWrap = byId('ar-progress');
    const progressFill = byId('ar-progress-fill');
    const progressStage = byId('ar-progress-stage');

    const emptyBox = byId('ar-empty');
    const resultBox = byId('ar-result');
    const statsBox = byId('ar-stats');
    const downloadGlb = byId('ar-download-glb');
    const downloadSkeleton = byId('ar-download-skeleton');
    const downloadSkin = byId('ar-download-skin');
    const warningsBox = byId('ar-warnings');

    let requestToken = 0;

    function showAlert(message) {
      if (!alertBox) return;
      alertBox.textContent = message;
      alertBox.hidden = false;
    }

    function clearAlert() {
      if (!alertBox) return;
      alertBox.textContent = '';
      alertBox.hidden = true;
    }

    function setProgress(active, percent, stageText) {
      if (!progressWrap) return;
      progressWrap.hidden = !active;
      if (progressFill && typeof percent === 'number') {
        progressFill.style.width = Math.max(0, Math.min(100, percent)) + '%';
      }
      if (progressStage && typeof stageText === 'string') {
        progressStage.textContent = stageText;
      }
    }

    function renderAvailability(snapshot) {
      if (!statusBadge || !snapshot) return;
      const available = Boolean(snapshot.available);
      statusBadge.textContent = available ? 'UniRig: ready' : 'UniRig: venv missing';
      statusBadge.className = 'badge ' + (available ? 'ok' : 'warn');
      if (availabilityNote) {
        if (available) {
          availabilityNote.textContent = '';
          availabilityNote.hidden = true;
        } else {
          const missing = Array.isArray(snapshot.missing_items) && snapshot.missing_items.length
            ? ' Missing: ' + snapshot.missing_items.join(', ') + '.'
            : '';
          const base = typeof snapshot.warning === 'string' && snapshot.warning
            ? snapshot.warning
            : 'Install UniRig in an isolated Python 3.11 venv to enable auto-rigging.';
          availabilityNote.textContent = base + missing;
          availabilityNote.hidden = false;
        }
      }
    }

    function renderEngines(engines, defaultEngine) {
      if (!engineSelect || !Array.isArray(engines) || !engines.length) return;
      const previous = engineSelect.value;
      engineSelect.innerHTML = '';
      engines.forEach((entry) => {
        if (!entry || typeof entry.id !== 'string') return;
        const opt = document.createElement('option');
        opt.value = entry.id;
        opt.textContent = typeof entry.label === 'string' && entry.label ? entry.label : entry.id;
        engineSelect.appendChild(opt);
      });
      const target = previous || defaultEngine || 'universal_glb';
      if (target) engineSelect.value = target;
    }

    async function loadOptions() {
      try {
        const response = await fetch(OPTIONS_URL);
        if (!response.ok) return;
        const data = await response.json();
        if (!data) return;
        renderAvailability(data.availability || { available: Boolean(data.available) });
        renderEngines(data.engines, data.default_engine);
      } catch (_err) {
        if (statusBadge) {
          statusBadge.textContent = 'UniRig: status unavailable';
          statusBadge.className = 'badge off';
        }
      }
    }

    function renderStats(data) {
      if (!statsBox) return;
      statsBox.innerHTML = '';
      const items = [
        ['Joints', String(data.joint_count ?? 0)],
        ['Skins', String(data.skin_count ?? 0)],
        ['Engine', String(data.target_engine || 'universal_glb')],
        ['Backend', String(data.backend_used || 'unirig')],
      ];
      items.forEach(([label, value]) => {
        const card = document.createElement('div');
        card.className = 'stat';
        const valueEl = document.createElement('b');
        valueEl.textContent = value;
        const labelEl = document.createElement('span');
        labelEl.textContent = label;
        card.appendChild(valueEl);
        card.appendChild(labelEl);
        statsBox.appendChild(card);
      });
    }

    function updateDownloadLink(linkEl, url, fallbackName) {
      if (!linkEl) return;
      if (isSafeArtifactUrl(url)) {
        linkEl.setAttribute('href', url);
        if (fallbackName) linkEl.setAttribute('download', fallbackName);
        linkEl.hidden = false;
      } else {
        linkEl.setAttribute('href', '#');
        linkEl.hidden = true;
      }
    }

    async function handleSubmit(event) {
      event.preventDefault();
      clearAlert();

      const file = meshInput && meshInput.files ? meshInput.files[0] : null;
      if (!file) {
        showAlert('Select a creature mesh (.glb, .gltf, .obj, or .fbx) before rigging.');
        return;
      }

      const engine = engineSelect && engineSelect.value ? engineSelect.value : 'universal_glb';
      const seed = seedInput && seedInput.value !== '' ? seedInput.value : '42';
      const keepIntermediates = Boolean(keepCheck && keepCheck.checked);

      const formData = new FormData();
      formData.append('mesh', file);
      formData.append('target_engine', engine);
      formData.append('seed', String(seed));
      formData.append('keep_intermediates', keepIntermediates ? 'true' : 'false');

      const thisRequest = ++requestToken;
      if (submitBtn) submitBtn.disabled = true;
      setProgress(true, 30, 'Running UniRig (skeleton -> skin -> merge)...');

      try {
        const response = await fetch(RIG_URL, {
          method: 'POST',
          body: formData,
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }

        const data = JSON.parse(rawBody);
        if (thisRequest !== requestToken) return;

        if (!isSafeArtifactUrl(data.glb_url)) {
          throw new Error('Server returned an invalid rigged GLB URL.');
        }

        renderStats(data);
        updateDownloadLink(downloadGlb, data.glb_url, data.filename || 'creature_rigged.glb');
        updateDownloadLink(downloadSkeleton, data.skeleton_fbx_url, 'skeleton.fbx');
        updateDownloadLink(downloadSkin, data.skin_fbx_url, 'skin.fbx');

        if (warningsBox) {
          const warnings = Array.isArray(data.warnings) ? data.warnings.filter(Boolean) : [];
          if (warnings.length) {
            warningsBox.textContent = warnings.join(' ');
            warningsBox.hidden = false;
          } else {
            warningsBox.textContent = '';
            warningsBox.hidden = true;
          }
        }

        if (emptyBox) emptyBox.hidden = true;
        if (resultBox) resultBox.hidden = false;
        setProgress(false, 100, 'Completed');
      } catch (err) {
        if (thisRequest !== requestToken) return;
        showAlert(err && err.message ? err.message : 'Auto-rigging failed.');
        setProgress(false, 0, '');
      } finally {
        if (thisRequest === requestToken && submitBtn) {
          submitBtn.disabled = false;
        }
      }
    }

    loadOptions();
    form.addEventListener('submit', handleSubmit);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
