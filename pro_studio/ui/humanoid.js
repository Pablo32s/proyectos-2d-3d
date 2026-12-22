/* Isolated vanilla JS controller for the B2 Phase 1 Humanoid tab (MPFB2 via backend subprocess). */
(() => {
  'use strict';

  const OPTIONS_URL = '/api/pro/humanoid/options';
  const GENERATE_URL = '/api/pro/humanoid/generate';
  const SLIDER_KEYS = ['gender', 'age', 'muscle', 'weight', 'proportions', 'height_m'];
  const DEFAULT_VALUES = {
    gender: 0.5,
    age: 0.5,
    muscle: 0.5,
    weight: 0.5,
    proportions: 0.5,
    height_m: 1.75,
    rig_type: 'game_engine',
    target_engine: 'universal_glb',
    export_fbx: false,
  };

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
        if (parsed && Array.isArray(parsed.detail) && parsed.detail.length) {
          const first = parsed.detail[0];
          if (first && typeof first.msg === 'string') return first.msg;
        }
      } catch (_err) {
        if (rawBody.trim().length < 240) return rawBody.trim();
      }
    }
    return 'Request failed with HTTP ' + response.status + '.';
  }

  function formatSliderValue(key, rawValue) {
    const num = Number(rawValue);
    if (!Number.isFinite(num)) return String(rawValue);
    return key === 'height_m' ? num.toFixed(2) + ' m' : num.toFixed(2);
  }

  function formatNumber(value) {
    const num = Number(value);
    return Number.isFinite(num) ? num.toLocaleString('en-US') : String(value);
  }

  function init() {
    const form = byId('hm-form');
    if (!form) return;

    const availabilityBadge = byId('hm-availability');
    const rigSelect = byId('hm-rig');
    const engineSelect = byId('hm-engine');
    const rigHint = byId('hm-rig-hint');
    const exportFbxCheck = byId('hm-export-fbx');
    const generateBtn = byId('hm-generate-btn');
    const resetBtn = byId('hm-reset-btn');
    const alertBox = byId('hm-alert');
    const progressWrap = byId('hm-progress');
    const progressFill = byId('hm-progress-fill');
    const progressStage = byId('hm-progress-stage');

    const emptyBox = byId('hm-empty');
    const resultBox = byId('hm-result');
    const statsBox = byId('hm-stats');
    const downloadGlb = byId('hm-download-glb');
    const downloadFbx = byId('hm-download-fbx');
    const assetMeta = byId('hm-asset-meta');
    const warningsBox = byId('hm-warnings');

    let defaults = Object.assign({}, DEFAULT_VALUES);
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

    function syncSliderOutput(key) {
      const input = byId('hm-' + key);
      const output = byId('hm-' + key + '-val');
      if (input && output) {
        output.textContent = formatSliderValue(key, input.value);
      }
    }

    function hasRigOption(value) {
      if (!rigSelect) return false;
      return Array.from(rigSelect.options).some((opt) => opt.value === value);
    }

    function updateRigHint(autoSelectRecommended) {
      const engine = engineSelect ? engineSelect.value : '';
      if (engine === 'godot') {
        if (autoSelectRecommended && rigSelect && hasRigOption('mixamo')) {
          rigSelect.value = 'mixamo';
        }
        if (rigHint) {
          const isMixamo = rigSelect && rigSelect.value === 'mixamo';
          rigHint.textContent = isMixamo
            ? 'Godot 4 tip: Mixamo is preselected for SkeletonProfileHumanoid retargeting.'
            : 'Godot 4 tip: Mixamo is recommended for SkeletonProfileHumanoid retargeting.';
          rigHint.hidden = false;
        }
      } else if (rigHint) {
        rigHint.textContent = '';
        rigHint.hidden = true;
      }
    }

    function applyDefaults() {
      SLIDER_KEYS.forEach((key) => {
        const input = byId('hm-' + key);
        if (!input) return;
        const val = defaults[key];
        if (val !== undefined) input.value = String(val);
        syncSliderOutput(key);
      });
      if (rigSelect && defaults.rig_type) rigSelect.value = defaults.rig_type;
      if (engineSelect && defaults.target_engine) engineSelect.value = defaults.target_engine;
      if (exportFbxCheck) exportFbxCheck.checked = Boolean(defaults.export_fbx);
      updateRigHint(true);
    }

    function setAvailabilityBadge(data) {
      if (!availabilityBadge) return;
      const ready = Boolean(data && data.blender_available && data.mpfb2_available);
      availabilityBadge.classList.remove('ok', 'off');
      if (ready) {
        availabilityBadge.textContent = 'MPFB2: ready';
        availabilityBadge.classList.add('ok');
      } else {
        const reason = data && typeof data.reason === 'string' && data.reason.trim()
          ? data.reason.trim()
          : 'unavailable';
        availabilityBadge.textContent = 'MPFB2: unavailable';
        availabilityBadge.title = reason;
        availabilityBadge.classList.add('off');
      }
    }

    function populateOptions(data) {
      setAvailabilityBadge(data);

      if (data && data.morphology && typeof data.morphology === 'object') {
        SLIDER_KEYS.forEach((key) => {
          const spec = data.morphology[key];
          const input = byId('hm-' + key);
          if (!spec || !input) return;
          if (typeof spec.min === 'number') input.min = String(spec.min);
          if (typeof spec.max === 'number') input.max = String(spec.max);
          if (typeof spec.default === 'number') {
            defaults[key] = spec.default;
            input.value = String(spec.default);
          }
          syncSliderOutput(key);
        });
      }

      if (rigSelect && data && Array.isArray(data.rigs) && data.rigs.length) {
        rigSelect.innerHTML = '';
        data.rigs.forEach((rig) => {
          if (!rig || typeof rig.value !== 'string') return;
          const opt = document.createElement('option');
          opt.value = rig.value;
          opt.textContent = typeof rig.label === 'string' && rig.label.length ? rig.label : rig.value;
          rigSelect.appendChild(opt);
        });
      }

      if (engineSelect && data && Array.isArray(data.engines) && data.engines.length) {
        engineSelect.innerHTML = '';
        data.engines.forEach((engine) => {
          if (typeof engine !== 'string') return;
          const opt = document.createElement('option');
          opt.value = engine;
          opt.textContent = engine;
          engineSelect.appendChild(opt);
        });
      }

      if (data && data.defaults && typeof data.defaults === 'object') {
        if (typeof data.defaults.rig_type === 'string') defaults.rig_type = data.defaults.rig_type;
        if (typeof data.defaults.target_engine === 'string') {
          defaults.target_engine = data.defaults.target_engine;
        }
        if (typeof data.defaults.export_fbx === 'boolean') {
          defaults.export_fbx = data.defaults.export_fbx;
        }
      }

      applyDefaults();
    }

    async function loadOptions() {
      try {
        const response = await fetch(OPTIONS_URL, { method: 'GET' });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }
        populateOptions(JSON.parse(rawBody));
      } catch (err) {
        if (availabilityBadge) {
          availabilityBadge.textContent = 'MPFB2: options error';
          availabilityBadge.classList.remove('ok');
          availabilityBadge.classList.add('off');
        }
        showAlert(err && err.message ? err.message : 'Failed to load humanoid options.');
      }
    }

    function renderStats(data) {
      if (!statsBox) return;
      statsBox.innerHTML = '';
      const heightText = Number.isFinite(Number(data.height_m))
        ? Number(data.height_m).toFixed(3) + ' m'
        : String(data.height_m);
      const secondsText = Number.isFinite(Number(data.seconds))
        ? Number(data.seconds).toFixed(2) + ' s'
        : String(data.seconds);
      const items = [
        ['Vertices', formatNumber(data.verts)],
        ['Triangles', formatNumber(data.tris)],
        ['Bones', formatNumber(data.bones)],
        ['Height', heightText],
        ['Rig', String(data.rig_type || 'none')],
        ['Engine', String(data.target_engine || 'universal_glb')],
        ['Time', secondsText],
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

    async function handleSubmit(event) {
      event.preventDefault();
      clearAlert();

      const payload = {
        rig_type: rigSelect ? rigSelect.value : defaults.rig_type,
        target_engine: engineSelect ? engineSelect.value : defaults.target_engine,
        export_fbx: Boolean(exportFbxCheck && exportFbxCheck.checked),
      };
      SLIDER_KEYS.forEach((key) => {
        const input = byId('hm-' + key);
        payload[key] = input ? Number(input.value) : defaults[key];
      });

      const thisRequest = ++requestToken;
      if (generateBtn) generateBtn.disabled = true;
      setProgress(true, 35, 'Generating humanoid in Blender + MPFB2...');

      try {
        const response = await fetch(GENERATE_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }
        const data = JSON.parse(rawBody);
        if (thisRequest !== requestToken) return;

        if (!isSafeArtifactUrl(data.glb_url)) {
          throw new Error('Server returned an invalid GLB URL.');
        }

        if (downloadGlb) {
          downloadGlb.setAttribute('href', data.glb_url);
          downloadGlb.setAttribute('download', 'humanoid.glb');
          downloadGlb.hidden = false;
        }
        if (downloadFbx) {
          if (data.fbx_url && isSafeArtifactUrl(data.fbx_url)) {
            downloadFbx.setAttribute('href', data.fbx_url);
            downloadFbx.setAttribute('download', 'humanoid.fbx');
            downloadFbx.hidden = false;
          } else {
            downloadFbx.removeAttribute('href');
            downloadFbx.hidden = true;
          }
        }

        renderStats(data);
        if (assetMeta) {
          const filesText = Array.isArray(data.files) ? data.files.join(', ') : 'humanoid.glb';
          assetMeta.textContent = 'Asset ID: ' + String(data.asset_id || '') + ' — Files: ' + filesText;
        }
        if (warningsBox) {
          const list = Array.isArray(data.warnings) ? data.warnings.filter((w) => typeof w === 'string' && w.trim()) : [];
          if (list.length) {
            warningsBox.textContent = 'Warnings: ' + list.join(' | ');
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
        showAlert(err && err.message ? err.message : 'Humanoid generation failed.');
        setProgress(false, 0, '');
      } finally {
        if (thisRequest === requestToken && generateBtn) {
          generateBtn.disabled = false;
        }
      }
    }

    SLIDER_KEYS.forEach((key) => {
      const input = byId('hm-' + key);
      if (input) {
        input.addEventListener('input', () => syncSliderOutput(key));
        syncSliderOutput(key);
      }
    });
    if (engineSelect) {
      engineSelect.addEventListener('change', () => updateRigHint(true));
    }
    if (rigSelect) {
      rigSelect.addEventListener('change', () => updateRigHint(false));
    }
    if (resetBtn) {
      resetBtn.addEventListener('click', () => {
        clearAlert();
        applyDefaults();
      });
    }
    updateRigHint(false);
    form.addEventListener('submit', handleSubmit);
    loadOptions();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
