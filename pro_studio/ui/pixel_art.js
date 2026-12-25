/* Isolated vanilla JS controller for the Pro 2D Pixel Art tab (Fase 1 + Normal Maps + Skins 2D). */
(() => {
  'use strict';

  const OPTIONS_URL = '/api/pro/pixel-art/options';
  const PROCESS_URL = '/api/pro/pixel-art/process';
  const RECOLOR_URL = '/api/pro/pixel-art/recolor';

  const CATEGORY_LABELS = {
    character_side: 'Character side (bottom-center)',
    character_topdown: 'Character top-down (bottom-center)',
    item_prop: 'Item / prop (center)',
  };

  const PALETTE_LABELS = {
    adaptive: 'Adaptive',
    pico8: 'PICO-8 (16)',
    gameboy: 'GameBoy (4)',
    endesga32: 'Endesga 32',
    snes: 'SNES (32)',
  };

  const FALLBACK_SKIN_PRESETS = [
    { id: 'fire', label: 'Fire / Ember', colors: ['#5c1313', '#d94814', '#facc15'] },
    { id: 'ice', label: 'Ice / Frost', colors: ['#163554', '#2e8bc0', '#9be7ff'] },
    { id: 'poison', label: 'Poison / Venom', colors: ['#1e3f20', '#4ea832', '#bef264'] },
    { id: 'shadow', label: 'Shadow / Void', colors: ['#22163b', '#5b3299', '#d2b8ff'] },
    { id: 'gold', label: 'Gold / Royal', colors: ['#52370b', '#b8861e', '#fde68a'] },
    { id: 'crimson', label: 'Crimson / Blood', colors: ['#4a0e22', '#b91c48', '#fb7185'] },
  ];

  function byId(id) {
    return document.getElementById(id);
  }

  function isSafeArtifactUrl(url) {
    if (typeof url !== 'string' || !url.length) return false;
    return url.startsWith('/') && !url.startsWith('//');
  }

  function isHexColor(value) {
    return typeof value === 'string' && /^#[0-9a-fA-F]{6}$/.test(value.trim());
  }

  function populateSelect(select, values, labelFn, selectedValue) {
    if (!select || !Array.isArray(values) || !values.length) return;
    const previous = selectedValue !== undefined && selectedValue !== null
      ? String(selectedValue)
      : String(select.value || '');
    select.innerHTML = '';
    values.forEach((raw) => {
      const option = document.createElement('option');
      option.value = String(raw);
      option.textContent = labelFn(raw);
      if (option.value === previous) option.selected = true;
      select.appendChild(option);
    });
    if (select.selectedIndex === -1 && select.options.length > 0) {
      select.selectedIndex = 0;
    }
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

  function loadImage(src) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error('Could not load spritesheet image: ' + src));
      image.src = src;
    });
  }

  function pickPreviewDots(colors) {
    if (!Array.isArray(colors) || !colors.length) return [];
    if (colors.length <= 3) return colors.filter(isHexColor);
    const idxs = [
      Math.floor(colors.length * 0.2),
      Math.floor(colors.length * 0.55),
      Math.min(colors.length - 1, Math.floor(colors.length * 0.85)),
    ];
    return idxs.map((i) => colors[i]).filter(isHexColor);
  }

  function init() {
    const form = byId('pa-form');
    if (!form) return;

    const fileInput = byId('pa-file');
    const resolutionSelect = byId('pa-resolution');
    const categorySelect = byId('pa-category');
    const paletteSelect = byId('pa-palette');
    const colorsSelect = byId('pa-colors');
    const ditheringSelect = byId('pa-dithering');
    const alphaInput = byId('pa-alpha-threshold');
    const outlineCheck = byId('pa-outline');
    const outlineDarkestCheck = byId('pa-outline-darkest');
    const removeBgCheck = byId('pa-remove-bg');
    const staticOnlyCheck = byId('pa-static-only');
    const normalMapCheck = byId('pa-normal-map');
    const normalStrengthInput = byId('pa-normal-strength');
    const normalInvertYCheck = byId('pa-normal-invert-y');
    const animChecks = {
      idle: byId('pa-anim-idle'),
      walk: byId('pa-anim-walk'),
      run: byId('pa-anim-run'),
    };
    const processBtn = byId('pa-process-btn');
    const alertBox = byId('pa-alert');
    const progressWrap = byId('pa-progress');
    const progressFill = byId('pa-progress-fill');
    const progressStage = byId('pa-progress-stage');

    const emptyBox = byId('pa-empty');
    const resultBox = byId('pa-result');
    const previewCanvas = byId('pa-preview');
    const animMeta = byId('pa-animation-meta');
    const baseImg = byId('pa-base');
    const baseCaption = byId('pa-base-caption');
    const normalFigure = byId('pa-normal-figure');
    const normalBaseImg = byId('pa-normal-base');
    const animSelect = byId('pa-animation');
    const previewLayerSelect = byId('pa-preview-layer');
    const statsBox = byId('pa-stats');
    const dlBase = byId('pa-download-base');
    const dlBaseLabel = byId('pa-download-base-label');
    const dlSheet = byId('pa-download-sheet');
    const dlSheetLabel = byId('pa-download-sheet-label');
    const dlJson = byId('pa-download-json');
    const dlJsonLabel = byId('pa-download-json-label');
    const dlBaseNormal = byId('pa-download-base-normal');
    const dlSheetNormal = byId('pa-download-sheet-normal');

    const skinPresetsBox = byId('pa-skin-presets');
    const skinActiveBadge = byId('pa-skin-active-badge');
    const skinPreserveOutlineCheck = byId('pa-skin-preserve-outline');
    const paletteSwatchesBox = byId('pa-palette-swatches');
    const applyCustomSkinBtn = byId('pa-apply-custom-skin');
    const resetSwatchesBtn = byId('pa-reset-swatches');
    const skinAlertBox = byId('pa-skin-alert');

    const ctx = previewCanvas ? previewCanvas.getContext('2d') : null;
    if (previewCanvas) previewCanvas.style.imageRendering = 'pixelated';
    if (baseImg) baseImg.style.imageRendering = 'pixelated';
    if (normalBaseImg) normalBaseImg.style.imageRendering = 'pixelated';

    let rafId = null;
    let currentAssetId = null;
    let currentSheet = null;
    let currentManifest = null;
    let baseArtifacts = null;
    let normalSheet = null;
    let activeSkinKey = 'base';
    let skinPresets = FALLBACK_SKIN_PRESETS.slice();
    let swatchInputs = [];
    let requestToken = 0;
    let recolorToken = 0;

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

    function showSkinAlert(message) {
      if (!skinAlertBox) return;
      skinAlertBox.textContent = message;
      skinAlertBox.hidden = false;
    }

    function clearSkinAlert() {
      if (!skinAlertBox) return;
      skinAlertBox.textContent = '';
      skinAlertBox.hidden = true;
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

    function syncControlStates() {
      if (colorsSelect && paletteSelect) {
        colorsSelect.disabled = paletteSelect.value !== 'adaptive';
      }
      if (outlineDarkestCheck && outlineCheck) {
        outlineDarkestCheck.disabled = !outlineCheck.checked;
      }
      const isStatic = Boolean(staticOnlyCheck && staticOnlyCheck.checked);
      ['idle', 'walk', 'run'].forEach((name) => {
        if (animChecks[name]) {
          animChecks[name].disabled = isStatic;
        }
      });
      const normalOn = Boolean(normalMapCheck && normalMapCheck.checked);
      if (normalStrengthInput) normalStrengthInput.disabled = !normalOn;
      if (normalInvertYCheck) normalInvertYCheck.disabled = !normalOn;
    }

    function stopAnimation() {
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId);
        rafId = null;
      }
    }

    function activePreviewSheet() {
      if (previewLayerSelect && previewLayerSelect.value === 'normal' && normalSheet) {
        return normalSheet;
      }
      return currentSheet;
    }

    function drawFrame(sheet, frameWidth, frameHeight, row, frameIndex) {
      if (!previewCanvas || !ctx || !sheet) return;
      if (previewCanvas.width !== frameWidth || previewCanvas.height !== frameHeight) {
        previewCanvas.width = frameWidth;
        previewCanvas.height = frameHeight;
      }
      ctx.imageSmoothingEnabled = false;
      ctx.clearRect(0, 0, frameWidth, frameHeight);
      ctx.drawImage(
        sheet,
        frameIndex * frameWidth,
        row * frameHeight,
        frameWidth,
        frameHeight,
        0,
        0,
        frameWidth,
        frameHeight
      );
    }

    function renderCurrentPreview() {
      const sheet = activePreviewSheet();
      if (!sheet || !currentManifest) return;
      const animNames = currentManifest.animations ? Object.keys(currentManifest.animations) : [];
      if (animNames.length > 0) {
        const chosen = (animSelect && animSelect.value && currentManifest.animations[animSelect.value])
          ? animSelect.value
          : animNames[0];
        startAnimation(chosen);
      } else {
        stopAnimation();
        const frameWidth = Number((currentManifest.meta && currentManifest.meta.frame_width) || 64) || 64;
        const frameHeight = Number((currentManifest.meta && currentManifest.meta.frame_height) || frameWidth) || frameWidth;
        drawFrame(sheet, frameWidth, frameHeight, 0, 0);
        if (animMeta) {
          const suffix = previewLayerSelect && previewLayerSelect.value === 'normal' ? ' · normal' : '';
          animMeta.textContent = 'static · 1 frame' + suffix;
        }
      }
    }

    function startAnimation(animName) {
      stopAnimation();
      const sheet = activePreviewSheet();
      if (!sheet || !currentManifest || !currentManifest.animations || !currentManifest.meta) {
        return;
      }
      const spec = currentManifest.animations[animName];
      if (!spec) return;

      const frameWidth = Number(currentManifest.meta.frame_width) || 64;
      const frameHeight = Number(currentManifest.meta.frame_height) || frameWidth;
      const row = Number(spec.row) || 0;
      const totalFrames = Math.max(1, Number(spec.frames) || 1);
      const fps = Math.max(1, Number(spec.fps) || 4);
      const loop = spec.loop !== false;
      const frameDurationMs = 1000 / fps;
      const layerTag = previewLayerSelect && previewLayerSelect.value === 'normal' ? ' · normal' : '';

      let frameIndex = 0;
      let lastTick = performance.now();

      function renderMeta() {
        if (!animMeta) return;
        const loopText = loop ? 'loop' : 'once';
        animMeta.textContent = animName + ' · frame ' + (frameIndex + 1) + '/' + totalFrames + ' · ' + fps + ' fps (' + loopText + ')' + layerTag;
      }

      drawFrame(sheet, frameWidth, frameHeight, row, frameIndex);
      renderMeta();

      if (totalFrames <= 1) return;

      function tick(now) {
        const current = activePreviewSheet();
        if (!current) {
          rafId = null;
          return;
        }
        if (now - lastTick >= frameDurationMs) {
          const steps = Math.max(1, Math.floor((now - lastTick) / frameDurationMs));
          lastTick += steps * frameDurationMs;
          const nextIndex = frameIndex + steps;
          if (!loop && nextIndex >= totalFrames) {
            frameIndex = totalFrames - 1;
            drawFrame(current, frameWidth, frameHeight, row, frameIndex);
            renderMeta();
            rafId = null;
            return;
          }
          frameIndex = nextIndex % totalFrames;
          drawFrame(current, frameWidth, frameHeight, row, frameIndex);
          renderMeta();
        }
        rafId = window.requestAnimationFrame(tick);
      }

      rafId = window.requestAnimationFrame(tick);
    }

    function renderStats(data, manifest) {
      if (!statsBox) return;
      statsBox.innerHTML = '';
      const meta = (manifest && manifest.meta) ? manifest.meta : {};
      const pivot = meta.pivot || data.pivot || {};
      const pivotLabel = '(' + (pivot.x !== undefined ? pivot.x : '?') + ', ' + (pivot.y !== undefined ? pivot.y : '?') + ')';
      const items = [
        ['Resolution', data.resolution + 'x' + data.resolution + ' px'],
        ['Palette', data.palette + ' (' + (meta.palette_colors || data.palette_colors) + ')'],
        ['Dithering', String(data.dithering)],
        ['Outline', data.outline_enabled ? '1 px' : 'off'],
        ['Normal Map', data.normal_map_enabled ? '2D ON' : 'off'],
        ['Pivot', pivotLabel],
        ['Time', data.seconds + ' s'],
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

    function selectedAnimations() {
      const names = [];
      ['idle', 'walk', 'run'].forEach((name) => {
        if (animChecks[name] && animChecks[name].checked) names.push(name);
      });
      return names;
    }

    function updateDownloadLink(anchor, url, filename, labelEl) {
      if (!anchor) return;
      if (isSafeArtifactUrl(url)) {
        anchor.setAttribute('href', url);
        anchor.setAttribute('download', filename);
        if (labelEl) labelEl.textContent = filename;
        anchor.hidden = false;
      } else {
        anchor.setAttribute('href', '#');
        anchor.hidden = true;
      }
    }

    function setSkinButtonsDisabled(disabled) {
      if (skinPresetsBox) {
        skinPresetsBox.querySelectorAll('button').forEach((btn) => {
          btn.disabled = disabled;
        });
      }
      if (applyCustomSkinBtn) applyCustomSkinBtn.disabled = disabled;
      if (resetSwatchesBtn) resetSwatchesBtn.disabled = disabled;
    }

    function updateActiveSkinUi(skinKey, badgeLabel) {
      activeSkinKey = skinKey;
      if (skinActiveBadge) {
        skinActiveBadge.textContent = badgeLabel;
      }
      if (skinPresetsBox) {
        skinPresetsBox.querySelectorAll('button').forEach((btn) => {
          btn.setAttribute('aria-pressed', btn.dataset.skinKey === skinKey ? 'true' : 'false');
        });
      }
    }

    function renderPaletteSwatches(paletteHex, appliedMap) {
      swatchInputs = [];
      if (!paletteSwatchesBox) return;
      paletteSwatchesBox.innerHTML = '';
      if (!Array.isArray(paletteHex) || !paletteHex.length) {
        const emptyNote = document.createElement('span');
        emptyNote.className = 'hint';
        emptyNote.textContent = 'No indexed colors detected.';
        paletteSwatchesBox.appendChild(emptyNote);
        return;
      }
      paletteHex.forEach((srcHex) => {
        if (!isHexColor(srcHex)) return;
        const normalized = srcHex.toLowerCase();
        const mapped = appliedMap && isHexColor(appliedMap[normalized])
          ? appliedMap[normalized].toLowerCase()
          : normalized;
        const row = document.createElement('label');
        row.className = 'pa-swatch-item';
        const code = document.createElement('span');
        code.textContent = normalized;
        const picker = document.createElement('input');
        picker.type = 'color';
        picker.className = 'pa-swatch-input';
        picker.value = mapped;
        picker.dataset.sourceHex = normalized;
        picker.setAttribute('aria-label', 'Swap color ' + normalized);
        row.appendChild(code);
        row.appendChild(picker);
        paletteSwatchesBox.appendChild(row);
        swatchInputs.push(picker);
      });
    }

    function renderSkinPresetButtons() {
      if (!skinPresetsBox) return;
      skinPresetsBox.innerHTML = '';

      const baseBtn = document.createElement('button');
      baseBtn.type = 'button';
      baseBtn.className = 'pa-skin-btn';
      baseBtn.dataset.skinKey = 'base';
      baseBtn.setAttribute('aria-pressed', activeSkinKey === 'base' ? 'true' : 'false');
      baseBtn.textContent = 'Base (Original)';
      baseBtn.addEventListener('click', restoreBaseSkin);
      skinPresetsBox.appendChild(baseBtn);

      skinPresets.forEach((preset) => {
        if (!preset || typeof preset.id !== 'string') return;
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'pa-skin-btn';
        btn.dataset.skinKey = preset.id;
        btn.setAttribute('aria-pressed', activeSkinKey === preset.id ? 'true' : 'false');

        const dots = document.createElement('span');
        dots.className = 'pa-skin-dots';
        pickPreviewDots(preset.colors).forEach((hex) => {
          const dot = document.createElement('span');
          dot.className = 'pa-skin-dot';
          dot.style.backgroundColor = hex;
          dots.appendChild(dot);
        });
        const label = document.createElement('span');
        label.textContent = preset.label || preset.id;
        btn.appendChild(dots);
        btn.appendChild(label);
        btn.addEventListener('click', () => {
          applySkinVariant({ preset: preset.id }, preset.id, 'Skin: ' + (preset.label || preset.id));
        });
        skinPresetsBox.appendChild(btn);
      });
    }

    function restoreBaseSkin() {
      clearSkinAlert();
      if (!baseArtifacts) return;
      currentSheet = baseArtifacts.sheet;
      currentManifest = baseArtifacts.manifest;
      if (baseImg) baseImg.src = baseArtifacts.sprite_base_url;
      if (baseCaption) baseCaption.textContent = 'sprite_base.png';
      updateDownloadLink(dlBase, baseArtifacts.sprite_base_url, 'sprite_base.png', dlBaseLabel);
      updateDownloadLink(dlSheet, baseArtifacts.spritesheet_url, 'spritesheet.png', dlSheetLabel);
      updateDownloadLink(dlJson, baseArtifacts.manifest_url, 'spritesheet.json', dlJsonLabel);
      renderPaletteSwatches(baseArtifacts.extracted_palette, null);
      updateActiveSkinUi('base', 'Base');
      renderCurrentPreview();
    }

    async function applySkinVariant(payloadSpec, skinKey, badgeLabel) {
      clearSkinAlert();
      if (!currentAssetId || !baseArtifacts) {
        showSkinAlert('Process a sprite first before generating skins.');
        return;
      }

      const thisRecolor = ++recolorToken;
      setSkinButtonsDisabled(true);
      const body = {
        asset_id: currentAssetId,
        preserve_outline: Boolean(skinPreserveOutlineCheck && skinPreserveOutlineCheck.checked),
      };
      if (payloadSpec.preset) body.preset = payloadSpec.preset;
      if (payloadSpec.color_map) body.color_map = payloadSpec.color_map;

      try {
        const response = await fetch(RECOLOR_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }
        const data = JSON.parse(rawBody);
        if (thisRecolor !== recolorToken) return;

        if (!isSafeArtifactUrl(data.sprite_base_url) || !isSafeArtifactUrl(data.spritesheet_url)) {
          throw new Error('Server returned invalid skin artifact URLs.');
        }

        const cacheBust = '?t=' + Date.now();
        const sheet = await loadImage(data.spritesheet_url + cacheBust);
        if (thisRecolor !== recolorToken) return;

        currentSheet = sheet;
        if (baseImg) baseImg.src = data.sprite_base_url + cacheBust;
        const baseName = 'sprite_base_skin_' + data.skin_id + '.png';
        const sheetName = 'spritesheet_skin_' + data.skin_id + '.png';
        const manifestName = 'spritesheet_skin_' + data.skin_id + '.json';
        if (baseCaption) baseCaption.textContent = baseName;

        updateDownloadLink(dlBase, data.sprite_base_url, baseName, dlBaseLabel);
        updateDownloadLink(dlSheet, data.spritesheet_url, sheetName, dlSheetLabel);
        updateDownloadLink(dlJson, data.manifest_url, manifestName, dlJsonLabel);

        renderPaletteSwatches(data.source_palette || baseArtifacts.extracted_palette, data.applied_map);
        updateActiveSkinUi(skinKey, badgeLabel || ('Skin: ' + data.skin_id));
        if (previewLayerSelect && previewLayerSelect.value === 'normal') {
          previewLayerSelect.value = 'albedo';
        }
        renderCurrentPreview();
      } catch (err) {
        if (thisRecolor !== recolorToken) return;
        showSkinAlert(err && err.message ? err.message : 'Palette recolor failed.');
      } finally {
        if (thisRecolor === recolorToken) {
          setSkinButtonsDisabled(false);
        }
      }
    }

    function handleApplyCustomSwap() {
      clearSkinAlert();
      if (!swatchInputs.length) {
        showSkinAlert('No palette colors available to swap.');
        return;
      }
      const colorMap = {};
      swatchInputs.forEach((input) => {
        const src = (input.dataset.sourceHex || '').toLowerCase();
        const dst = (input.value || '').toLowerCase();
        if (isHexColor(src) && isHexColor(dst) && src !== dst) {
          colorMap[src] = dst;
        }
      });
      if (!Object.keys(colorMap).length) {
        showSkinAlert('Change at least one color swatch before applying a custom swap.');
        return;
      }
      applySkinVariant({ color_map: colorMap }, 'custom', 'Skin: custom');
    }

    async function loadOptions() {
      try {
        const response = await fetch(OPTIONS_URL, { cache: 'no-store' });
        if (!response.ok) return;
        const options = await response.json();

        populateSelect(
          resolutionSelect,
          options.resolutions,
          (value) => value + 'x' + value,
          options.default_resolution
        );
        populateSelect(
          categorySelect,
          options.categories,
          (value) => CATEGORY_LABELS[value] || String(value)
        );
        populateSelect(
          paletteSelect,
          options.palettes,
          (value) => PALETTE_LABELS[value] || String(value)
        );
        populateSelect(
          colorsSelect,
          options.palette_colors,
          (value) => String(value),
          options.default_palette_colors
        );
        populateSelect(
          ditheringSelect,
          options.dithering_modes,
          (value) => String(value)
        );
        if (alphaInput && typeof options.default_alpha_threshold === 'number') {
          alphaInput.value = String(options.default_alpha_threshold);
        }
        if (Array.isArray(options.default_animations)) {
          ['idle', 'walk', 'run'].forEach((name) => {
            if (animChecks[name]) {
              animChecks[name].checked = options.default_animations.indexOf(name) !== -1;
            }
          });
        }
        if (options.normal_map_defaults && typeof options.normal_map_defaults === 'object') {
          if (normalStrengthInput && typeof options.normal_map_defaults.strength === 'number') {
            normalStrengthInput.value = String(options.normal_map_defaults.strength);
          }
          if (normalInvertYCheck && typeof options.normal_map_defaults.invert_y === 'boolean') {
            normalInvertYCheck.checked = options.normal_map_defaults.invert_y;
          }
        }
        if (Array.isArray(options.skin_presets) && options.skin_presets.length > 0) {
          skinPresets = options.skin_presets;
          renderSkinPresetButtons();
        }
        syncControlStates();
      } catch (_err) {
        // Keep static HTML defaults if options endpoint is temporarily unreachable.
      }
    }

    async function handleSubmit(event) {
      event.preventDefault();
      clearAlert();
      clearSkinAlert();

      const file = fileInput && fileInput.files ? fileInput.files[0] : null;
      if (!file) {
        showAlert('Select a sprite image before processing.');
        return;
      }

      const isStatic = Boolean(staticOnlyCheck && staticOnlyCheck.checked);
      const animations = selectedAnimations();
      if (!isStatic && !animations.length) {
        showAlert('Select at least one animation (idle, walk or run), or enable static sprite only.');
        return;
      }

      const alphaThreshold = Number(alphaInput ? alphaInput.value : 128);
      if (!Number.isInteger(alphaThreshold) || alphaThreshold < 1 || alphaThreshold > 255) {
        showAlert('Alpha threshold must be an integer between 1 and 255.');
        return;
      }

      const generateNormal = Boolean(normalMapCheck && normalMapCheck.checked);
      const normalStrength = Number(normalStrengthInput ? normalStrengthInput.value : 2.0);
      if (generateNormal && (!Number.isFinite(normalStrength) || normalStrength < 0.2 || normalStrength > 8.0)) {
        showAlert('Normal map strength must be between 0.2 and 8.0.');
        return;
      }

      const formData = new FormData();
      formData.append('file', file);
      formData.append('resolution', String(resolutionSelect ? resolutionSelect.value : 64));
      formData.append('category', String(categorySelect ? categorySelect.value : 'character_side'));
      formData.append('palette', String(paletteSelect ? paletteSelect.value : 'adaptive'));
      formData.append('colors', String(colorsSelect ? colorsSelect.value : 32));
      formData.append('dithering', String(ditheringSelect ? ditheringSelect.value : 'none'));
      formData.append('outline', outlineCheck && outlineCheck.checked ? 'true' : 'false');
      formData.append('outline_darkest', outlineDarkestCheck && outlineDarkestCheck.checked ? 'true' : 'false');
      formData.append('alpha_threshold', String(alphaThreshold));
      formData.append('static_only', isStatic ? 'true' : 'false');
      if (!isStatic) {
        formData.append('animations', animations.join(','));
      }
      formData.append('remove_bg', removeBgCheck && removeBgCheck.checked ? 'true' : 'false');
      formData.append('generate_normal_map', generateNormal ? 'true' : 'false');
      if (generateNormal) {
        formData.append('normal_strength', String(normalStrength));
        formData.append('normal_invert_y', normalInvertYCheck && normalInvertYCheck.checked ? 'true' : 'false');
      }

      const thisRequest = ++requestToken;
      recolorToken++;
      stopAnimation();
      if (processBtn) processBtn.disabled = true;
      setProgress(true, 25, 'Uploading & cleaning sprite...');

      try {
        const response = await fetch(PROCESS_URL, {
          method: 'POST',
          body: formData,
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }

        const data = JSON.parse(rawBody);
        if (thisRequest !== requestToken) return;

        setProgress(true, 70, 'Loading spritesheet preview...');
        if (!isSafeArtifactUrl(data.sprite_base_url) || !isSafeArtifactUrl(data.spritesheet_url)) {
          throw new Error('Server returned invalid artifact URLs.');
        }

        let manifest = data.manifest || null;
        if (isSafeArtifactUrl(data.manifest_url)) {
          try {
            const manifestResponse = await fetch(data.manifest_url, { cache: 'no-store' });
            if (manifestResponse.ok) {
              manifest = await manifestResponse.json();
            }
          } catch (_err) {
            // Fall back to inline manifest returned in the POST response.
          }
        }

        const sheet = await loadImage(data.spritesheet_url);
        let loadedNormalSheet = null;
        if (data.normal_map_enabled && isSafeArtifactUrl(data.spritesheet_normal_url)) {
          loadedNormalSheet = await loadImage(data.spritesheet_normal_url);
        }
        if (thisRequest !== requestToken) return;

        currentAssetId = data.id;
        currentSheet = sheet;
        currentManifest = manifest;
        normalSheet = loadedNormalSheet;
        baseArtifacts = {
          sprite_base_url: data.sprite_base_url,
          spritesheet_url: data.spritesheet_url,
          manifest_url: data.manifest_url,
          manifest: manifest,
          sheet: sheet,
          extracted_palette: Array.isArray(data.extracted_palette) ? data.extracted_palette : [],
        };

        if (baseImg) baseImg.src = data.sprite_base_url;
        if (baseCaption) baseCaption.textContent = 'sprite_base.png';
        updateDownloadLink(dlBase, data.sprite_base_url, 'sprite_base.png', dlBaseLabel);
        updateDownloadLink(dlSheet, data.spritesheet_url, 'spritesheet.png', dlSheetLabel);
        updateDownloadLink(dlJson, data.manifest_url, 'spritesheet.json', dlJsonLabel);

        const hasNormal = Boolean(
          data.normal_map_enabled
          && isSafeArtifactUrl(data.sprite_base_normal_url)
          && isSafeArtifactUrl(data.spritesheet_normal_url)
        );
        if (normalFigure) normalFigure.hidden = !hasNormal;
        if (normalBaseImg) {
          normalBaseImg.src = hasNormal ? data.sprite_base_normal_url : '';
        }
        updateDownloadLink(
          dlBaseNormal,
          hasNormal ? data.sprite_base_normal_url : '',
          'sprite_base_normal.png',
          null
        );
        updateDownloadLink(
          dlSheetNormal,
          hasNormal ? data.spritesheet_normal_url : '',
          'spritesheet_normal.png',
          null
        );
        if (previewLayerSelect) {
          previewLayerSelect.value = 'albedo';
          previewLayerSelect.disabled = !hasNormal;
        }

        const animNames = manifest && manifest.animations ? Object.keys(manifest.animations) : [];
        if (animNames.length > 0) {
          populateSelect(animSelect, animNames, (name) => {
            const spec = manifest.animations[name];
            return spec && spec.fps ? name + ' (' + spec.fps + ' fps)' : name;
          }, animNames[0]);
          if (animSelect) animSelect.disabled = false;
        } else {
          if (animSelect) {
            animSelect.innerHTML = '';
            const option = document.createElement('option');
            option.value = '';
            option.textContent = 'Static (no animations)';
            animSelect.appendChild(option);
            animSelect.disabled = true;
          }
        }

        renderPaletteSwatches(baseArtifacts.extracted_palette, null);
        updateActiveSkinUi('base', 'Base');
        setSkinButtonsDisabled(false);

        renderStats(data, manifest);
        if (emptyBox) emptyBox.hidden = true;
        if (resultBox) resultBox.hidden = false;

        setProgress(true, 100, 'Completed');
        renderCurrentPreview();
      } catch (err) {
        if (thisRequest !== requestToken) return;
        const message = err && err.message ? err.message : 'Pixel Art processing failed.';
        showAlert(message);
        setProgress(false, 0, '');
      } finally {
        if (thisRequest === requestToken) {
          if (processBtn) processBtn.disabled = false;
          if (resultBox && !resultBox.hidden && alertBox && alertBox.hidden) {
            setProgress(false, 100, 'Completed');
          }
        }
      }
    }

    if (paletteSelect) paletteSelect.addEventListener('change', syncControlStates);
    if (outlineCheck) outlineCheck.addEventListener('change', syncControlStates);
    if (staticOnlyCheck) staticOnlyCheck.addEventListener('change', syncControlStates);
    if (normalMapCheck) normalMapCheck.addEventListener('change', syncControlStates);
    if (animSelect) {
      animSelect.addEventListener('change', () => {
        renderCurrentPreview();
      });
    }
    if (previewLayerSelect) {
      previewLayerSelect.addEventListener('change', () => {
        renderCurrentPreview();
      });
    }
    if (applyCustomSkinBtn) {
      applyCustomSkinBtn.addEventListener('click', handleApplyCustomSwap);
    }
    if (resetSwatchesBtn) {
      resetSwatchesBtn.addEventListener('click', () => {
        clearSkinAlert();
        if (baseArtifacts) {
          renderPaletteSwatches(baseArtifacts.extracted_palette, null);
        }
      });
    }
    form.addEventListener('submit', handleSubmit);

    renderSkinPresetButtons();
    syncControlStates();
    loadOptions();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
