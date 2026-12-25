/* Isolated vanilla JS controller for the B3 Print Figurine tab (2D Reference Prompt + Blender SLA/FDM). */
(() => {
  'use strict';

  const OPTIONS_URL = '/api/pro/figurine/options';
  const PROMPT_URL = '/api/pro/figurine/prompt';
  const PREPARE_URL = '/api/pro/figurine/prepare';
  const NOTES_DEBOUNCE_MS = 260;

  const FALLBACK_CONSTRAINTS = {
    target_height_mm: { min: 50, max: 300 },
    relief_strength: { min: 0, max: 1 },
    base_diameter_mm: { min: 20, max: 320 },
    base_thickness_mm: { min: 1.5, max: 25 },
    extra_notes_max_len: 240,
    max_upload_bytes: 100 * 1024 * 1024,
  };

  const FALLBACK_PROFILES = {
    sla_resin: {
      value: 'sla_resin',
      label: 'Resin (SLA)',
      defaults: {
        target_height_mm: 120,
        relief_strength: 0.35,
        base_thickness_mm: 3.5,
        voxel_size_min_mm: 0.18,
        voxel_size_max_mm: 0.25,
        smooth_factor: 0.35,
        smooth_iterations: 2,
        max_tris: 350000,
        bottom_chamfer_mm: 0.25,
      },
    },
    fdm_filament: {
      value: 'fdm_filament',
      label: 'Filament (FDM)',
      defaults: {
        target_height_mm: 160,
        relief_strength: 0.45,
        base_thickness_mm: 5.0,
        voxel_size_min_mm: 0.35,
        voxel_size_max_mm: 0.45,
        smooth_factor: 0.5,
        smooth_iterations: 4,
        max_tris: 200000,
        bottom_chamfer_mm: 0.6,
      },
    },
  };

  const FALLBACK_PROMPT_DEFAULTS = {
    view_mode: 'turnaround_2x2',
    style: 'resin_1_7',
    subject_scope: 'single_subject',
    pose_mode: 'compact_print_friendly',
    complete_cropped_lower: true,
    extra_notes: '',
  };

  const FALLBACK_PRINT_DEFAULTS = {
    printer_profile: 'sla_resin',
    target_height_mm: 120,
    relief_strength: 0.35,
    add_base: true,
    base_mode: 'merged',
    base_diameter_mm: null,
    base_thickness_mm: 3.5,
    export_3mf: false,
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

  function formatNumber(value) {
    const num = Number(value);
    return Number.isFinite(num) ? num.toLocaleString('en-US') : String(value);
  }

  function formatDecimal(value, digits) {
    const num = Number(value);
    return Number.isFinite(num) ? num.toFixed(digits) : String(value);
  }

  function formatBytesMb(bytes) {
    const num = Number(bytes);
    if (!Number.isFinite(num) || num <= 0) return '100 MB';
    return Math.max(1, Math.round(num / (1024 * 1024))) + ' MB';
  }

  function createSvgIcon(iconId) {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('aria-hidden', 'true');
    const use = document.createElementNS(svgNS, 'use');
    use.setAttribute('href', '/pro-static/sprite.svg#' + iconId);
    svg.appendChild(use);
    return svg;
  }

  function populateSelect(selectEl, items, selectedValue) {
    if (!selectEl || !Array.isArray(items) || !items.length) return;
    selectEl.innerHTML = '';
    items.forEach((item) => {
      if (!item || typeof item.value !== 'string') return;
      const opt = document.createElement('option');
      opt.value = item.value;
      opt.textContent = typeof item.label === 'string' && item.label.length ? item.label : item.value;
      selectEl.appendChild(opt);
    });
    if (typeof selectedValue === 'string' && selectedValue.length) {
      selectEl.value = selectedValue;
    }
  }

  function init() {
    const promptForm = byId('fg-prompt-form');
    const prepareForm = byId('fg-prepare-form');
    if (!promptForm || !prepareForm) return;

    const blenderBadge = byId('fg-blender-badge');
    const availabilityNote = byId('fg-availability-note');

    // Step 1 elements
    const viewModeSelect = byId('fg-view-mode');
    const styleSelect = byId('fg-style');
    const subjectScopeSelect = byId('fg-subject-scope');
    const poseModeSelect = byId('fg-pose-mode');
    const completeLowerCheck = byId('fg-complete-lower');
    const extraNotesInput = byId('fg-extra-notes');
    const notesCount = byId('fg-notes-count');
    const buildPromptBtn = byId('fg-build-prompt-btn');
    const promptAlert = byId('fg-prompt-alert');
    const promptOutput = byId('fg-prompt-output');
    const copyPromptBtn = byId('fg-copy-prompt-btn');
    const checklistEl = byId('fg-checklist');
    const step1Confirm = byId('fg-step1-confirm');
    const gateBadge = byId('fg-gate-badge');

    // Step 2 elements
    const step2Section = byId('fg-step2-section');
    const step2LockNote = byId('fg-step2-lock-note');
    const step2Fieldset = byId('fg-step2-fieldset');
    const fileInput = byId('fg-file');
    const uploadHint = byId('fg-upload-hint');
    const profileButtons = Array.from(document.querySelectorAll('#fg-profile-toggle .fg-profile-btn'));
    const profileHiddenInput = byId('fg-printer-profile');
    const profileHint = byId('fg-profile-hint');
    const heightInput = byId('fg-height');
    const reliefInput = byId('fg-relief');
    const reliefOutput = byId('fg-relief-val');
    const addBaseCheck = byId('fg-add-base');
    const baseBox = byId('fg-base-box');
    const baseModeSelect = byId('fg-base-mode');
    const baseThicknessInput = byId('fg-base-thickness');
    const baseDiameterInput = byId('fg-base-diameter');
    const export3mfCheck = byId('fg-export-3mf');
    const prepareBtn = byId('fg-prepare-btn');
    const resetBtn = byId('fg-reset-btn');
    const prepareAlert = byId('fg-prepare-alert');
    const progressWrap = byId('fg-progress');
    const progressFill = byId('fg-progress-fill');
    const progressStage = byId('fg-progress-stage');

    // Step 2 output elements
    const manifoldBadge = byId('fg-manifold-badge');
    const emptyBox = byId('fg-empty');
    const resultBox = byId('fg-result');
    const statsBox = byId('fg-stats');
    const warningsBox = byId('fg-warnings');
    const downloadsBox = byId('fg-downloads');
    const jobMeta = byId('fg-job-meta');

    let profilesById = {
      sla_resin: Object.assign({}, FALLBACK_PROFILES.sla_resin, {
        defaults: Object.assign({}, FALLBACK_PROFILES.sla_resin.defaults),
      }),
      fdm_filament: Object.assign({}, FALLBACK_PROFILES.fdm_filament, {
        defaults: Object.assign({}, FALLBACK_PROFILES.fdm_filament.defaults),
      }),
    };
    let constraints = {
      target_height_mm: Object.assign({}, FALLBACK_CONSTRAINTS.target_height_mm),
      relief_strength: Object.assign({}, FALLBACK_CONSTRAINTS.relief_strength),
      base_diameter_mm: Object.assign({}, FALLBACK_CONSTRAINTS.base_diameter_mm),
      base_thickness_mm: Object.assign({}, FALLBACK_CONSTRAINTS.base_thickness_mm),
      extra_notes_max_len: FALLBACK_CONSTRAINTS.extra_notes_max_len,
      max_upload_bytes: FALLBACK_CONSTRAINTS.max_upload_bytes,
    };
    let supportedExtensions = ['.glb', '.obj'];
    let printDefaults = Object.assign({}, FALLBACK_PRINT_DEFAULTS);
    let activeProfile = FALLBACK_PRINT_DEFAULTS.printer_profile;
    let promptRequestToken = 0;
    let prepareRequestToken = 0;
    let notesTimer = null;
    let copyResetTimer = null;

    function showAlert(box, message) {
      if (!box) return;
      box.textContent = message;
      box.hidden = false;
    }

    function clearAlert(box) {
      if (!box) return;
      box.textContent = '';
      box.hidden = true;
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

    function syncReliefOutput() {
      if (reliefInput && reliefOutput) {
        reliefOutput.textContent = formatDecimal(reliefInput.value, 2);
      }
    }

    function syncNotesCount() {
      if (!extraNotesInput || !notesCount) return;
      const maxLen = constraints.extra_notes_max_len || 240;
      notesCount.textContent = String(extraNotesInput.value.length) + ' / ' + String(maxLen);
    }

    function syncBaseControls() {
      const enabled = Boolean(addBaseCheck && addBaseCheck.checked);
      if (baseBox) {
        baseBox.classList.toggle('fg-disabled', !enabled);
      }
      if (baseModeSelect) baseModeSelect.disabled = !enabled;
      if (baseThicknessInput) baseThicknessInput.disabled = !enabled;
      if (baseDiameterInput) baseDiameterInput.disabled = !enabled;
    }

    function syncStep2Gate() {
      const unlocked = Boolean(step1Confirm && step1Confirm.checked);
      if (step2Fieldset) step2Fieldset.disabled = !unlocked;
      if (step2LockNote) step2LockNote.hidden = unlocked;
      if (step2Section) {
        step2Section.classList.toggle('fg-locked', !unlocked);
        step2Section.classList.toggle('fg-unlocked', unlocked);
      }
      if (gateBadge) {
        gateBadge.classList.remove('ok', 'warn');
        if (unlocked) {
          gateBadge.textContent = 'Step 2 unlocked';
          gateBadge.classList.add('ok');
        } else {
          gateBadge.textContent = 'Step 2 locked';
          gateBadge.classList.add('warn');
        }
      }
      if (unlocked) {
        syncBaseControls();
      }
    }

    function setBlenderStatus(data) {
      if (!blenderBadge) return;
      const ready = Boolean(data && data.blender_available);
      blenderBadge.classList.remove('ok', 'off');
      if (ready) {
        blenderBadge.textContent = 'Blender: ready';
        blenderBadge.removeAttribute('title');
        blenderBadge.classList.add('ok');
        if (availabilityNote) {
          availabilityNote.textContent = '';
          availabilityNote.hidden = true;
        }
      } else {
        const reason = data && typeof data.reason === 'string' && data.reason.trim()
          ? data.reason.trim()
          : 'Blender is unavailable for Step 2 figurine preparation.';
        blenderBadge.textContent = 'Blender: unavailable';
        blenderBadge.title = reason;
        blenderBadge.classList.add('off');
        if (availabilityNote) {
          availabilityNote.textContent = 'Step 1 (2D Prompt Builder) works offline, but Step 2 requires Blender: ' + reason;
          availabilityNote.hidden = false;
        }
      }
    }

    function updateProfileSummary(profileKey) {
      const entry = profilesById[profileKey] || FALLBACK_PROFILES[profileKey] || FALLBACK_PROFILES.sla_resin;
      const d = entry.defaults || {};
      if (profileHint) {
        const voxelMin = formatDecimal(d.voxel_size_min_mm, 2);
        const voxelMax = formatDecimal(d.voxel_size_max_mm, 2);
        const maxTris = formatNumber(d.max_tris);
        const chamfer = formatDecimal(d.bottom_chamfer_mm, 2);
        const smoothInfo = Number(d.smooth_iterations) > 2
          ? 'gentle smooth pass (' + String(d.smooth_iterations) + ' iters)'
          : 'minimal smoothing';
        profileHint.textContent =
          (entry.label || profileKey) +
          ': Voxel Remesh ' + voxelMin + '\u2013' + voxelMax + ' mm, ' +
          smoothInfo + ', cap ' + maxTris + ' tris, ' + chamfer + ' mm base chamfer.';
      }
    }

    function refreshProfileButtonCaptions() {
      Object.keys(profilesById).forEach((key) => {
        const entry = profilesById[key];
        const subEl = byId('fg-profile-sub-' + key);
        if (!entry || !entry.defaults || !subEl) return;
        const d = entry.defaults;
        const tag = key === 'fdm_filament' ? '0.4 mm nozzle' : 'crisp detail';
        subEl.textContent =
          formatDecimal(d.target_height_mm, 0) + ' mm \u00b7 ' +
          tag + ' \u00b7 ' +
          formatDecimal(d.base_thickness_mm, 1) + ' mm base';
      });
    }

    function applyPrinterProfile(profileKey, updateFields) {
      const normalized = profilesById[profileKey] ? profileKey : 'sla_resin';
      activeProfile = normalized;
      if (profileHiddenInput) profileHiddenInput.value = normalized;
      profileButtons.forEach((btn) => {
        btn.setAttribute('aria-pressed', btn.dataset.profile === normalized ? 'true' : 'false');
      });

      const entry = profilesById[normalized];
      const d = entry && entry.defaults ? entry.defaults : FALLBACK_PROFILES.sla_resin.defaults;
      if (updateFields) {
        if (heightInput && typeof d.target_height_mm === 'number') {
          heightInput.value = String(d.target_height_mm);
        }
        if (reliefInput && typeof d.relief_strength === 'number') {
          reliefInput.value = String(d.relief_strength);
          syncReliefOutput();
        }
        if (baseThicknessInput && typeof d.base_thickness_mm === 'number') {
          baseThicknessInput.value = String(d.base_thickness_mm);
        }
      }
      updateProfileSummary(normalized);
    }

    function applyConstraints() {
      if (heightInput && constraints.target_height_mm) {
        heightInput.min = String(constraints.target_height_mm.min);
        heightInput.max = String(constraints.target_height_mm.max);
      }
      if (reliefInput && constraints.relief_strength) {
        reliefInput.min = String(constraints.relief_strength.min);
        reliefInput.max = String(constraints.relief_strength.max);
      }
      if (baseThicknessInput && constraints.base_thickness_mm) {
        baseThicknessInput.min = String(constraints.base_thickness_mm.min);
        baseThicknessInput.max = String(constraints.base_thickness_mm.max);
      }
      if (baseDiameterInput && constraints.base_diameter_mm) {
        baseDiameterInput.min = String(constraints.base_diameter_mm.min);
        baseDiameterInput.max = String(constraints.base_diameter_mm.max);
      }
      if (extraNotesInput && typeof constraints.extra_notes_max_len === 'number') {
        extraNotesInput.maxLength = constraints.extra_notes_max_len;
      }
      if (fileInput && supportedExtensions.length) {
        fileInput.accept = supportedExtensions.join(',');
      }
      if (uploadHint) {
        uploadHint.textContent =
          'Accepted formats: ' + supportedExtensions.join(', ') +
          ' (up to ' + formatBytesMb(constraints.max_upload_bytes) + ').';
      }
      syncNotesCount();
    }

    function renderChecklist(items) {
      if (!checklistEl) return;
      checklistEl.innerHTML = '';
      if (!Array.isArray(items) || !items.length) return;
      items.forEach((entry) => {
        if (typeof entry !== 'string' || !entry.trim()) return;
        const li = document.createElement('li');
        li.textContent = entry.trim();
        checklistEl.appendChild(li);
      });
    }

    function buildPromptPayload() {
      return {
        view_mode: viewModeSelect ? viewModeSelect.value : FALLBACK_PROMPT_DEFAULTS.view_mode,
        style: styleSelect ? styleSelect.value : FALLBACK_PROMPT_DEFAULTS.style,
        subject_scope: subjectScopeSelect ? subjectScopeSelect.value : FALLBACK_PROMPT_DEFAULTS.subject_scope,
        pose_mode: poseModeSelect ? poseModeSelect.value : FALLBACK_PROMPT_DEFAULTS.pose_mode,
        complete_cropped_lower: Boolean(completeLowerCheck && completeLowerCheck.checked),
        extra_notes: extraNotesInput ? extraNotesInput.value : '',
      };
    }

    async function requestPrompt(isManualTrigger) {
      clearAlert(promptAlert);
      const thisRequest = ++promptRequestToken;
      if (isManualTrigger && buildPromptBtn) {
        buildPromptBtn.disabled = true;
      }
      try {
        const response = await fetch(PROMPT_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(buildPromptPayload()),
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }
        const data = JSON.parse(rawBody);
        if (thisRequest !== promptRequestToken) return;

        const text = typeof data.prompt === 'string' ? data.prompt : '';
        if (promptOutput) promptOutput.value = text;
        if (copyPromptBtn) copyPromptBtn.disabled = !text.length;
        renderChecklist(data.checklist);
      } catch (err) {
        if (thisRequest !== promptRequestToken) return;
        showAlert(promptAlert, err && err.message ? err.message : 'Failed to generate 2D reference prompt.');
      } finally {
        if (isManualTrigger && thisRequest === promptRequestToken && buildPromptBtn) {
          buildPromptBtn.disabled = false;
        }
      }
    }

    function schedulePromptRefresh() {
      if (notesTimer !== null) {
        window.clearTimeout(notesTimer);
      }
      notesTimer = window.setTimeout(() => {
        notesTimer = null;
        requestPrompt(false);
      }, NOTES_DEBOUNCE_MS);
    }

    async function handleCopyPrompt() {
      if (!promptOutput || !promptOutput.value) return;
      const text = promptOutput.value;
      clearAlert(promptAlert);

      let copied = false;
      if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
        try {
          await navigator.clipboard.writeText(text);
          copied = true;
        } catch (_err) {
          copied = false;
        }
      }
      if (!copied) {
        try {
          promptOutput.focus();
          promptOutput.select();
          copied = Boolean(document.execCommand && document.execCommand('copy'));
        } catch (_err) {
          copied = false;
        }
      }

      if (!copied) {
        showAlert(promptAlert, 'Could not access clipboard automatically. Select and copy the prompt manually.');
        return;
      }

      const labelEl = copyPromptBtn ? copyPromptBtn.querySelector('[data-copy-label]') : null;
      if (labelEl) {
        labelEl.textContent = 'Copied!';
        if (copyResetTimer !== null) window.clearTimeout(copyResetTimer);
        copyResetTimer = window.setTimeout(() => {
          labelEl.textContent = 'Copy Prompt';
          copyResetTimer = null;
        }, 1800);
      }
    }

    function applyOptions(data) {
      setBlenderStatus(data);

      if (data && data.constraints && typeof data.constraints === 'object') {
        ['target_height_mm', 'relief_strength', 'base_diameter_mm', 'base_thickness_mm'].forEach((key) => {
          const spec = data.constraints[key];
          if (spec && typeof spec.min === 'number' && typeof spec.max === 'number') {
            constraints[key] = { min: spec.min, max: spec.max };
          }
        });
        if (typeof data.constraints.extra_notes_max_len === 'number') {
          constraints.extra_notes_max_len = data.constraints.extra_notes_max_len;
        }
        if (typeof data.constraints.max_upload_bytes === 'number') {
          constraints.max_upload_bytes = data.constraints.max_upload_bytes;
        }
      }

      if (data && Array.isArray(data.supported_extensions) && data.supported_extensions.length) {
        supportedExtensions = data.supported_extensions.filter((ext) => typeof ext === 'string' && ext.startsWith('.'));
      }

      if (data && Array.isArray(data.printer_profiles) && data.printer_profiles.length) {
        const nextProfiles = {};
        data.printer_profiles.forEach((profile) => {
          if (!profile || typeof profile.value !== 'string') return;
          nextProfiles[profile.value] = {
            value: profile.value,
            label: typeof profile.label === 'string' && profile.label ? profile.label : profile.value,
            defaults: Object.assign(
              {},
              (FALLBACK_PROFILES[profile.value] && FALLBACK_PROFILES[profile.value].defaults) || {},
              profile.defaults || {}
            ),
          };
        });
        if (Object.keys(nextProfiles).length) {
          profilesById = nextProfiles;
        }
      }

      if (data && data.defaults && typeof data.defaults === 'object') {
        printDefaults = Object.assign({}, FALLBACK_PRINT_DEFAULTS, data.defaults);
      }

      if (data && Array.isArray(data.base_modes)) {
        populateSelect(baseModeSelect, data.base_modes, printDefaults.base_mode);
      }

      if (data && data.prompt && typeof data.prompt === 'object') {
        const pDefaults = Object.assign({}, FALLBACK_PROMPT_DEFAULTS, data.prompt.defaults || {});
        populateSelect(viewModeSelect, data.prompt.view_modes, pDefaults.view_mode);
        populateSelect(styleSelect, data.prompt.styles, pDefaults.style);
        populateSelect(subjectScopeSelect, data.prompt.subject_scopes, pDefaults.subject_scope);
        populateSelect(poseModeSelect, data.prompt.pose_modes, pDefaults.pose_mode);
        if (completeLowerCheck) completeLowerCheck.checked = Boolean(pDefaults.complete_cropped_lower);
        if (typeof data.prompt.extra_notes_max_len === 'number') {
          constraints.extra_notes_max_len = data.prompt.extra_notes_max_len;
        }
      }

      applyConstraints();
      refreshProfileButtonCaptions();

      if (addBaseCheck) addBaseCheck.checked = Boolean(printDefaults.add_base);
      if (baseModeSelect && typeof printDefaults.base_mode === 'string') {
        baseModeSelect.value = printDefaults.base_mode;
      }
      if (export3mfCheck) export3mfCheck.checked = Boolean(printDefaults.export_3mf);
      if (baseDiameterInput) {
        baseDiameterInput.value = typeof printDefaults.base_diameter_mm === 'number'
          ? String(printDefaults.base_diameter_mm)
          : '';
      }

      applyPrinterProfile(printDefaults.printer_profile, true);
      syncStep2Gate();
    }

    async function loadOptions() {
      try {
        const response = await fetch(OPTIONS_URL, { method: 'GET' });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }
        applyOptions(JSON.parse(rawBody));
      } catch (err) {
        if (blenderBadge) {
          blenderBadge.textContent = 'Blender: options error';
          blenderBadge.classList.remove('ok');
          blenderBadge.classList.add('off');
        }
        showAlert(promptAlert, err && err.message ? err.message : 'Failed to load Print Figurine options.');
      } finally {
        requestPrompt(false);
      }
    }

    function renderManifoldBadge(data) {
      if (!manifoldBadge) return;
      manifoldBadge.classList.remove('ok', 'warn', 'off');
      if (data.is_manifold) {
        manifoldBadge.textContent = 'Manifold: Watertight';
        manifoldBadge.classList.add('ok');
      } else {
        const nonManifold = Number.isFinite(Number(data.non_manifold_edges))
          ? Number(data.non_manifold_edges)
          : 0;
        manifoldBadge.textContent = 'Non-manifold (' + formatNumber(nonManifold) + ' edges)';
        manifoldBadge.classList.add('warn');
      }
      manifoldBadge.hidden = false;
    }

    function renderStats(data) {
      if (!statsBox) return;
      statsBox.innerHTML = '';

      const dims = data.dimensions_mm && typeof data.dimensions_mm === 'object'
        ? formatDecimal(data.dimensions_mm.x, 1) + ' \u00d7 ' +
          formatDecimal(data.dimensions_mm.y, 1) + ' \u00d7 ' +
          formatDecimal(data.dimensions_mm.z, 1) + ' mm'
        : '\u2014';

      const volumeText = Number.isFinite(Number(data.volume_cm3))
        ? formatDecimal(data.volume_cm3, 2) + ' cm\u00b3'
        : '\u2014';

      const profileEntry = profilesById[data.printer_profile];
      const profileLabel = profileEntry ? profileEntry.label : String(data.printer_profile || '');

      let reliefLabel = 'Off';
      if (Number(data.relief_strength) > 0) {
        reliefLabel = data.relief_applied
          ? 'Applied (' + formatDecimal(data.relief_strength, 2) + ')'
          : 'No texture (skipped)';
      }

      let baseLabel = 'None';
      if (data.add_base) {
        const modeText = data.base_mode === 'separate' ? 'Separate' : 'Merged';
        baseLabel = modeText + ' (' + formatDecimal(data.base_thickness_mm, 1) + ' mm)';
      }

      const items = [
        ['Dimensions (X\u00d7Y\u00d7Z)', dims],
        ['Volume', volumeText],
        ['Triangles', formatNumber(data.tris)],
        ['Vertices', formatNumber(data.verts)],
        ['Profile', profileLabel],
        ['Relief', reliefLabel],
        ['Base', baseLabel],
        ['Time', formatDecimal(data.seconds, 2) + ' s'],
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

    function renderDownloads(data) {
      if (!downloadsBox) return;
      downloadsBox.innerHTML = '';

      const ordered = [];
      const seen = new Set();

      function pushLink(filename, label, url) {
        if (!url || !isSafeArtifactUrl(url) || seen.has(filename)) return;
        seen.add(filename);
        ordered.push({ filename, label, url });
      }

      pushLink('figurine.stl', 'figurine.stl (Print STL)', data.stl_url);
      pushLink('base.stl', 'base.stl (Separate Base)', data.base_stl_url);
      pushLink('figurine.glb', 'figurine.glb (Preview)', data.glb_url);
      pushLink('figurine.3mf', 'figurine.3mf (3MF)', data.threemf_url);

      if (data.downloads && typeof data.downloads === 'object') {
        Object.keys(data.downloads).forEach((filename) => {
          pushLink(filename, filename, data.downloads[filename]);
        });
      }

      ordered.forEach((item) => {
        const link = document.createElement('a');
        link.setAttribute('href', item.url);
        link.setAttribute('download', item.filename);
        link.appendChild(createSvgIcon('icon-download'));
        link.appendChild(document.createTextNode(item.label));
        downloadsBox.appendChild(link);
      });
    }

    function validatePrepareInputs(selectedFile) {
      if (!step1Confirm || !step1Confirm.checked) {
        return 'Complete Step 1 and check the confirmation box before preparing a 3D figurine.';
      }
      if (!selectedFile) {
        return 'Select a .glb or .obj mesh file first.';
      }
      const lowerName = String(selectedFile.name || '').toLowerCase();
      const validExt = supportedExtensions.some((ext) => lowerName.endsWith(ext));
      if (!validExt) {
        return 'Unsupported mesh format. Allowed extensions: ' + supportedExtensions.join(', ') + '.';
      }
      if (selectedFile.size === 0) {
        return 'Selected mesh file is empty.';
      }
      if (constraints.max_upload_bytes && selectedFile.size > constraints.max_upload_bytes) {
        return 'Selected mesh exceeds the ' + formatBytesMb(constraints.max_upload_bytes) + ' upload limit.';
      }

      const heightVal = Number(heightInput ? heightInput.value : NaN);
      if (
        !Number.isFinite(heightVal) ||
        heightVal < constraints.target_height_mm.min ||
        heightVal > constraints.target_height_mm.max
      ) {
        return (
          'Target height must be between ' +
          constraints.target_height_mm.min + ' and ' +
          constraints.target_height_mm.max + ' mm.'
        );
      }

      const reliefVal = Number(reliefInput ? reliefInput.value : NaN);
      if (
        !Number.isFinite(reliefVal) ||
        reliefVal < constraints.relief_strength.min ||
        reliefVal > constraints.relief_strength.max
      ) {
        return (
          'Relief strength must be between ' +
          constraints.relief_strength.min + ' and ' +
          constraints.relief_strength.max + '.'
        );
      }

      if (addBaseCheck && addBaseCheck.checked) {
        const thicknessVal = Number(baseThicknessInput ? baseThicknessInput.value : NaN);
        if (
          !Number.isFinite(thicknessVal) ||
          thicknessVal < constraints.base_thickness_mm.min ||
          thicknessVal > constraints.base_thickness_mm.max
        ) {
          return (
            'Base thickness must be between ' +
            constraints.base_thickness_mm.min + ' and ' +
            constraints.base_thickness_mm.max + ' mm.'
          );
        }
        const rawDiameter = baseDiameterInput ? baseDiameterInput.value.trim() : '';
        if (rawDiameter.length) {
          const diameterVal = Number(rawDiameter);
          if (
            !Number.isFinite(diameterVal) ||
            diameterVal < constraints.base_diameter_mm.min ||
            diameterVal > constraints.base_diameter_mm.max
          ) {
            return (
              'Base diameter must be between ' +
              constraints.base_diameter_mm.min + ' and ' +
              constraints.base_diameter_mm.max + ' mm.'
            );
          }
        }
      }

      return null;
    }

    async function handlePrepareSubmit(event) {
      event.preventDefault();
      clearAlert(prepareAlert);

      const selectedFile = fileInput && fileInput.files && fileInput.files[0] ? fileInput.files[0] : null;
      const validationError = validatePrepareInputs(selectedFile);
      if (validationError) {
        showAlert(prepareAlert, validationError);
        return;
      }

      const addBase = Boolean(addBaseCheck && addBaseCheck.checked);
      const formData = new FormData();
      formData.append('file', selectedFile, selectedFile.name);
      formData.append('printer_profile', activeProfile);
      formData.append('target_height_mm', String(heightInput.value));
      formData.append('relief_strength', String(reliefInput.value));
      formData.append('add_base', addBase ? 'true' : 'false');
      formData.append('base_mode', baseModeSelect ? baseModeSelect.value : 'merged');
      if (addBase) {
        if (baseThicknessInput && baseThicknessInput.value.trim()) {
          formData.append('base_thickness_mm', baseThicknessInput.value.trim());
        }
        if (baseDiameterInput && baseDiameterInput.value.trim()) {
          formData.append('base_diameter_mm', baseDiameterInput.value.trim());
        }
      }
      formData.append('export_3mf', Boolean(export3mfCheck && export3mfCheck.checked) ? 'true' : 'false');

      const thisRequest = ++prepareRequestToken;
      if (prepareBtn) prepareBtn.disabled = true;
      setProgress(true, 35, 'Processing mesh in headless Blender (scale, relief, voxel remesh, STL)...');

      try {
        const response = await fetch(PREPARE_URL, {
          method: 'POST',
          body: formData,
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }
        const data = JSON.parse(rawBody);
        if (thisRequest !== prepareRequestToken) return;

        if (!isSafeArtifactUrl(data.stl_url)) {
          throw new Error('Server returned an invalid STL download URL.');
        }

        renderManifoldBadge(data);
        renderStats(data);
        renderDownloads(data);

        if (warningsBox) {
          const list = Array.isArray(data.warnings)
            ? data.warnings.filter((w) => typeof w === 'string' && w.trim())
            : [];
          if (list.length) {
            warningsBox.textContent = 'Warnings: ' + list.join(' | ');
            warningsBox.hidden = false;
          } else {
            warningsBox.textContent = '';
            warningsBox.hidden = true;
          }
        }

        if (jobMeta) {
          const filesText = Array.isArray(data.files) && data.files.length
            ? data.files.join(', ')
            : 'figurine.stl';
          jobMeta.textContent = 'Job ID: ' + String(data.job_id || '') + ' \u2014 Files: ' + filesText;
        }

        if (emptyBox) emptyBox.hidden = true;
        if (resultBox) resultBox.hidden = false;
        setProgress(false, 100, 'Completed');
      } catch (err) {
        if (thisRequest !== prepareRequestToken) return;
        showAlert(prepareAlert, err && err.message ? err.message : 'Figurine STL preparation failed.');
        setProgress(false, 0, '');
      } finally {
        if (thisRequest === prepareRequestToken && prepareBtn) {
          prepareBtn.disabled = false;
        }
      }
    }

    // Step 1 listeners
    promptForm.addEventListener('submit', (event) => {
      event.preventDefault();
      if (notesTimer !== null) {
        window.clearTimeout(notesTimer);
        notesTimer = null;
      }
      requestPrompt(true);
    });

    [viewModeSelect, styleSelect, subjectScopeSelect, poseModeSelect, completeLowerCheck].forEach((el) => {
      if (el) {
        el.addEventListener('change', () => requestPrompt(false));
      }
    });

    if (extraNotesInput) {
      extraNotesInput.addEventListener('input', () => {
        syncNotesCount();
        schedulePromptRefresh();
      });
    }

    if (copyPromptBtn) {
      copyPromptBtn.addEventListener('click', handleCopyPrompt);
    }

    if (step1Confirm) {
      step1Confirm.addEventListener('change', syncStep2Gate);
    }

    // Step 2 listeners
    profileButtons.forEach((btn) => {
      btn.addEventListener('click', () => {
        const selected = btn.dataset.profile;
        if (!selected) return;
        clearAlert(prepareAlert);
        applyPrinterProfile(selected, true);
      });
    });

    if (reliefInput) {
      reliefInput.addEventListener('input', syncReliefOutput);
    }

    if (addBaseCheck) {
      addBaseCheck.addEventListener('change', syncBaseControls);
    }

    if (resetBtn) {
      resetBtn.addEventListener('click', () => {
        clearAlert(prepareAlert);
        if (addBaseCheck) addBaseCheck.checked = Boolean(printDefaults.add_base);
        if (baseModeSelect && printDefaults.base_mode) baseModeSelect.value = printDefaults.base_mode;
        if (baseDiameterInput) baseDiameterInput.value = '';
        if (export3mfCheck) export3mfCheck.checked = Boolean(printDefaults.export_3mf);
        applyPrinterProfile(activeProfile, true);
        syncBaseControls();
      });
    }

    prepareForm.addEventListener('submit', handlePrepareSubmit);

    // Initial UI sync & options hydration
    syncNotesCount();
    syncReliefOutput();
    applyPrinterProfile(activeProfile, false);
    syncBaseControls();
    syncStep2Gate();
    loadOptions();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
