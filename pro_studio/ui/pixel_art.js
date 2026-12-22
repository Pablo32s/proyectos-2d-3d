/* Isolated vanilla JS controller for the Pro 2D Pixel Art tab (Fase 1: Bloques A + C). */
(() => {
  'use strict';

  const OPTIONS_URL = '/api/pro/pixel-art/options';
  const PROCESS_URL = '/api/pro/pixel-art/process';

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

  function byId(id) {
    return document.getElementById(id);
  }

  function isSafeArtifactUrl(url) {
    if (typeof url !== 'string' || !url.length) return false;
    return url.startsWith('/') && !url.startsWith('//');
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
    const animSelect = byId('pa-animation');
    const statsBox = byId('pa-stats');
    const dlBase = byId('pa-download-base');
    const dlSheet = byId('pa-download-sheet');
    const dlJson = byId('pa-download-json');

    const ctx = previewCanvas ? previewCanvas.getContext('2d') : null;
    if (previewCanvas) previewCanvas.style.imageRendering = 'pixelated';
    if (baseImg) baseImg.style.imageRendering = 'pixelated';

    let rafId = null;
    let currentSheet = null;
    let currentManifest = null;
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
    }

    function stopAnimation() {
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId);
        rafId = null;
      }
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

    function startAnimation(animName) {
      stopAnimation();
      if (!currentSheet || !currentManifest || !currentManifest.animations || !currentManifest.meta) {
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

      let frameIndex = 0;
      let lastTick = performance.now();

      function renderMeta() {
        if (!animMeta) return;
        const loopText = loop ? 'loop' : 'once';
        animMeta.textContent = animName + ' · frame ' + (frameIndex + 1) + '/' + totalFrames + ' · ' + fps + ' fps (' + loopText + ')';
      }

      drawFrame(currentSheet, frameWidth, frameHeight, row, frameIndex);
      renderMeta();

      if (totalFrames <= 1) return;

      function tick(now) {
        if (now - lastTick >= frameDurationMs) {
          const steps = Math.max(1, Math.floor((now - lastTick) / frameDurationMs));
          lastTick += steps * frameDurationMs;
          const nextIndex = frameIndex + steps;
          if (!loop && nextIndex >= totalFrames) {
            frameIndex = totalFrames - 1;
            drawFrame(currentSheet, frameWidth, frameHeight, row, frameIndex);
            renderMeta();
            rafId = null;
            return;
          }
          frameIndex = nextIndex % totalFrames;
          drawFrame(currentSheet, frameWidth, frameHeight, row, frameIndex);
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
        syncControlStates();
      } catch (_err) {
        // Keep static HTML defaults if options endpoint is temporarily unreachable.
      }
    }

    function updateDownloadLink(anchor, url, filename) {
      if (!anchor) return;
      if (isSafeArtifactUrl(url)) {
        anchor.setAttribute('href', url);
        anchor.setAttribute('download', filename);
        anchor.hidden = false;
      } else {
        anchor.setAttribute('href', '#');
        anchor.hidden = true;
      }
    }

    async function handleSubmit(event) {
      event.preventDefault();
      clearAlert();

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

      const thisRequest = ++requestToken;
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
        if (thisRequest !== requestToken) return;

        currentSheet = sheet;
        currentManifest = manifest;

        if (baseImg) {
          baseImg.src = data.sprite_base_url;
        }
        updateDownloadLink(dlBase, data.sprite_base_url, 'sprite_base.png');
        updateDownloadLink(dlSheet, data.spritesheet_url, 'spritesheet.png');
        updateDownloadLink(dlJson, data.manifest_url, 'spritesheet.json');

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
          const frameWidth = Number((manifest && manifest.meta && manifest.meta.frame_width) || data.resolution) || 64;
          const frameHeight = Number((manifest && manifest.meta && manifest.meta.frame_height) || frameWidth) || frameWidth;
          drawFrame(currentSheet, frameWidth, frameHeight, 0, 0);
          if (animMeta) animMeta.textContent = 'static · 1 frame';
        }

        renderStats(data, manifest);
        if (emptyBox) emptyBox.hidden = true;
        if (resultBox) resultBox.hidden = false;

        setProgress(true, 100, 'Completed');
        if (animNames.length > 0) {
          startAnimation(animSelect ? animSelect.value : animNames[0]);
        }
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
    if (animSelect) {
      animSelect.addEventListener('change', () => {
        if (animSelect.value) startAnimation(animSelect.value);
      });
    }
    form.addEventListener('submit', handleSubmit);

    syncControlStates();
    loadOptions();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
