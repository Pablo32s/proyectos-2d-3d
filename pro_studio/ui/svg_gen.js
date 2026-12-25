/* Isolated vanilla JS controller for the standalone SVG Gen tab (CPU-only raster-to-SVG). */
(() => {
  'use strict';

  const SVG_GEN_URL = '/api/pro/svg-gen/generate';
  const SVG_GEN_OPTIONS_URL = '/api/pro/svg-gen/options';
  const BACKDROP_CLASSES = {
    checker: 'checker-bg',
    light: 'bg-light',
    dark: 'bg-dark',
  };
  const MODE_LABELS = {
    mono_icon: 'Mono Icon',
    multicolor: 'Multicolor',
    outline: 'Outline',
  };
  const CSS_VAR_RE = /^var\(\s*(--[a-zA-Z0-9_-]+)\s*,/;

  function byId(id) {
    return document.getElementById(id);
  }

  function isSafeArtifactUrl(url) {
    if (typeof url !== 'string' || !url.length) return false;
    return url.startsWith('/') && !url.startsWith('//');
  }

  function normalizeHex(value) {
    if (typeof value !== 'string') return '#000000';
    const trimmed = value.trim();
    if (/^#[0-9a-fA-F]{6}$/.test(trimmed)) return trimmed.toUpperCase();
    if (/^#[0-9a-fA-F]{3}$/.test(trimmed)) {
      const r = trimmed[1];
      const g = trimmed[2];
      const b = trimmed[3];
      return ('#' + r + r + g + g + b + b).toUpperCase();
    }
    return '#000000';
  }

  function formatKilobytes(bytes) {
    const safeBytes = Number.isFinite(bytes) && bytes >= 0 ? bytes : 0;
    return (safeBytes / 1024).toFixed(2) + ' KB';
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

  function sanitizeSvgElement(rawSvgText) {
    if (typeof rawSvgText !== 'string' || !rawSvgText.trim()) return null;
    const parser = new DOMParser();
    const doc = parser.parseFromString(rawSvgText, 'image/svg+xml');
    if (doc.querySelector('parsererror')) return null;

    const root = doc.documentElement;
    if (!root || root.tagName.toLowerCase() !== 'svg') return null;

    const forbidden = root.querySelectorAll('script, foreignObject, iframe, object, embed');
    forbidden.forEach((node) => node.remove());

    const allNodes = [root, ...root.querySelectorAll('*')];
    allNodes.forEach((node) => {
      Array.from(node.attributes).forEach((attr) => {
        const name = attr.name.toLowerCase();
        const value = String(attr.value || '').trim().toLowerCase();
        if (name.startsWith('on')) {
          node.removeAttribute(attr.name);
        } else if (
          (name === 'href' || name === 'xlink:href')
          && value.startsWith('javascript:')
        ) {
          node.removeAttribute(attr.name);
        }
      });
    });

    return root;
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      await navigator.clipboard.writeText(text);
      return;
    }
    const helper = document.createElement('textarea');
    helper.value = text;
    helper.setAttribute('readonly', '');
    helper.style.position = 'fixed';
    helper.style.left = '-9999px';
    document.body.appendChild(helper);
    helper.select();
    const copied = document.execCommand('copy');
    document.body.removeChild(helper);
    if (!copied) {
      throw new Error('Clipboard copy is not available in this browser.');
    }
  }

  function init() {
    const form = byId('svgg-form');
    if (!form) return;

    const fileInput = byId('svgg-file');
    const modeSelect = byId('svgg-mode');
    const viewboxSelect = byId('svgg-viewbox');
    const removeBgCheck = byId('svgg-remove-bg');
    const simplifyInput = byId('svgg-simplify');
    const simplifyOut = byId('svgg-simplify-val');
    const thresholdInput = byId('svgg-threshold');
    const thresholdOut = byId('svgg-threshold-val');
    const invertCheck = byId('svgg-invert');
    const currentColorCheck = byId('svgg-use-current-color');
    const interiorModeSelect = byId('svgg-interior-mode');
    const detailThresholdField = byId('svgg-detail-threshold-field');
    const detailThresholdInput = byId('svgg-detail-threshold');
    const detailThresholdOut = byId('svgg-detail-threshold-val');
    const cutoutWidthField = byId('svgg-cutout-width-field');
    const cutoutWidthInput = byId('svgg-cutout-width');
    const cutoutWidthOut = byId('svgg-cutout-width-val');
    const strokeWidthInput = byId('svgg-stroke-width');
    const strokeWidthOut = byId('svgg-stroke-width-val');
    const colorCountSelect = byId('svgg-color-count');
    const cssVarsCheck = byId('svgg-use-css-vars');
    const minAreaInput = byId('svgg-min-area');
    const precisionInput = byId('svgg-precision');

    const monoControls = byId('svgg-mono-controls');
    const interiorControls = byId('svgg-interior-controls');
    const outlineControls = byId('svgg-outline-controls');
    const multicolorControls = byId('svgg-multicolor-controls');

    const submitBtn = byId('svgg-submit-btn');
    const alertBox = byId('svgg-alert');
    const warningBox = byId('svgg-warning');
    const backendBadge = byId('svgg-backend-badge');
    const progressWrap = byId('svgg-progress');
    const progressFill = byId('svgg-progress-fill');
    const progressStage = byId('svgg-progress-stage');

    const emptyBox = byId('svgg-empty');
    const resultBox = byId('svgg-result');
    const backdropBox = byId('svgg-backdrop');
    const bgSwitcher = byId('svgg-bg-switcher');
    const previewContainer = byId('svgg-preview');

    const currentColorBar = byId('svgg-current-color-bar');
    const currentColorPicker = byId('svgg-preview-color');
    const currentColorOut = byId('svgg-preview-color-val');
    const currentColorHint = byId('svgg-preview-color-hint');

    const paletteBar = byId('svgg-palette-bar');
    const swatchGrid = byId('svgg-swatches');
    const resetColorsBtn = byId('svgg-reset-colors');

    const statsBox = byId('svgg-stats');
    const copyBtn = byId('svgg-copy-btn');
    const downloadLink = byId('svgg-download');

    let requestToken = 0;
    let currentSvgEl = null;
    let currentResult = null;
    let currentColors = [];
    let currentBlobUrl = null;
    let copyResetTimer = null;

    function revokeBlobUrl() {
      if (currentBlobUrl) {
        URL.revokeObjectURL(currentBlobUrl);
        currentBlobUrl = null;
      }
    }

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

    function showWarning(message) {
      if (!warningBox) return;
      if (typeof message === 'string' && message.trim()) {
        warningBox.textContent = message.trim();
        warningBox.hidden = false;
      } else {
        warningBox.textContent = '';
        warningBox.hidden = true;
      }
    }

    function updateBackendBadge(backendUsed, warning) {
      if (!backendBadge) return;
      const label = typeof backendUsed === 'string' && backendUsed.trim()
        ? backendUsed.trim()
        : 'cpu';
      const isFallback = label.startsWith('fallback:');
      const hasWarning = typeof warning === 'string' && warning.trim().length > 0;
      backendBadge.textContent = 'Backend: ' + label;
      backendBadge.className = 'badge ' + (isFallback || hasWarning ? 'warn' : 'ok');
      backendBadge.hidden = false;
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

    function updateSliderOutputs() {
      if (simplifyInput && simplifyOut) {
        simplifyOut.textContent = Number(simplifyInput.value).toFixed(1);
      }
      if (thresholdInput && thresholdOut) {
        thresholdOut.textContent = String(thresholdInput.value);
      }
      if (strokeWidthInput && strokeWidthOut) {
        strokeWidthOut.textContent = Number(strokeWidthInput.value).toFixed(1) + ' px';
      }
      if (detailThresholdInput && detailThresholdOut) {
        detailThresholdOut.textContent = Number(detailThresholdInput.value).toFixed(2);
      }
      if (cutoutWidthInput && cutoutWidthOut) {
        cutoutWidthOut.textContent = Number(cutoutWidthInput.value).toFixed(1) + ' px';
      }
    }

    function updateConditionalControls() {
      const mode = modeSelect ? modeSelect.value : 'mono_icon';
      const interiorMode = interiorModeSelect ? interiorModeSelect.value : 'silhouette';
      const isOutline = mode === 'outline';
      const isMulticolor = mode === 'multicolor';
      const isSingleColor = !isMulticolor;

      if (monoControls) monoControls.hidden = !isSingleColor;
      if (interiorControls) interiorControls.hidden = !isSingleColor;
      if (detailThresholdField) {
        detailThresholdField.hidden = !isSingleColor || interiorMode === 'silhouette';
      }
      if (cutoutWidthField) {
        cutoutWidthField.hidden = !isSingleColor || interiorMode !== 'color_edges';
      }
      if (outlineControls) outlineControls.hidden = !isOutline;
      if (multicolorControls) multicolorControls.hidden = !isMulticolor;
    }

    function setBackdrop(mode) {
      if (!backdropBox) return;
      const safeMode = Object.prototype.hasOwnProperty.call(BACKDROP_CLASSES, mode)
        ? mode
        : 'checker';
      backdropBox.className = 'nobg-backdrop svg-gen-stage ' + BACKDROP_CLASSES[safeMode];
      if (!bgSwitcher) return;
      const buttons = bgSwitcher.querySelectorAll('button[data-bg]');
      buttons.forEach((btn) => {
        btn.setAttribute('aria-pressed', btn.dataset.bg === safeMode ? 'true' : 'false');
      });
    }

    function serializeCurrentSvg() {
      if (currentSvgEl) {
        const clone = currentSvgEl.cloneNode(true);
        clone.classList.remove('svg-gen-preview-svg');
        if (clone.getAttribute('class') === '') {
          clone.removeAttribute('class');
        }
        return new XMLSerializer().serializeToString(clone);
      }
      if (currentResult && typeof currentResult.svg_content === 'string') {
        return currentResult.svg_content;
      }
      return '';
    }

    function getByteLength(text) {
      if (typeof TextEncoder === 'function') {
        return new TextEncoder().encode(text).length;
      }
      return text.length;
    }

    function refreshExportArtifacts() {
      const markup = serializeCurrentSvg();
      const filename = currentResult && typeof currentResult.filename === 'string' && currentResult.filename.length
        ? currentResult.filename
        : 'icon.svg';

      revokeBlobUrl();
      if (downloadLink) {
        if (markup) {
          const blob = new Blob([markup], { type: 'image/svg+xml;charset=utf-8' });
          currentBlobUrl = URL.createObjectURL(blob);
          downloadLink.setAttribute('href', currentBlobUrl);
        } else if (currentResult && isSafeArtifactUrl(currentResult.svg_url)) {
          downloadLink.setAttribute('href', currentResult.svg_url);
        } else {
          downloadLink.setAttribute('href', '#');
        }
        downloadLink.setAttribute('download', filename);
        downloadLink.hidden = !markup;
      }

      if (currentResult) {
        const sizeBytes = markup ? getByteLength(markup) : currentResult.byte_size;
        renderStats(currentResult, sizeBytes);
      }
    }

    function renderStats(data, byteSizeOverride) {
      if (!statsBox) return;
      statsBox.innerHTML = '';
      const modeLabel = MODE_LABELS[data.mode] || String(data.mode || 'mono_icon');
      const colorCount = Array.isArray(data.detected_colors) ? data.detected_colors.length : 0;
      const effectiveBytes = typeof byteSizeOverride === 'number'
        ? byteSizeOverride
        : Number(data.byte_size || 0);
      const items = [
        ['viewBox', String(data.viewbox || '0 0 24 24')],
        ['Paths', String(data.path_count ?? 0)],
        ['Colors', String(colorCount)],
        ['Size', formatKilobytes(effectiveBytes)],
        ['Mode', modeLabel],
        ['File', String(data.filename || 'icon.svg')],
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

    function applyPreviewCurrentColor() {
      if (!previewContainer || !currentColorPicker) return;
      const hex = normalizeHex(currentColorPicker.value);
      previewContainer.style.color = hex;
      if (currentColorOut) {
        currentColorOut.textContent = hex;
      }
    }

    function applyLayerColorInDom(layerIndex, nextHex) {
      if (!currentSvgEl) return;
      const hex = normalizeHex(nextHex);
      const targets = currentSvgEl.querySelectorAll('[data-color-id="' + layerIndex + '"]');
      targets.forEach((node) => {
        const currentFill = node.getAttribute('fill');
        if (currentFill && currentFill.trim().toLowerCase() !== 'none') {
          const varMatch = currentFill.trim().match(CSS_VAR_RE);
          if (varMatch) {
            node.setAttribute('fill', 'var(' + varMatch[1] + ', ' + hex + ')');
          } else {
            node.setAttribute('fill', hex);
          }
        }
        const currentStroke = node.getAttribute('stroke');
        if (currentStroke && currentStroke.trim().toLowerCase() !== 'none') {
          const strokeVarMatch = currentStroke.trim().match(CSS_VAR_RE);
          if (strokeVarMatch) {
            node.setAttribute('stroke', 'var(' + strokeVarMatch[1] + ', ' + hex + ')');
          } else {
            node.setAttribute('stroke', hex);
          }
        }
      });
    }

    function renderPaletteSwatches(colors) {
      if (!paletteBar || !swatchGrid) return;
      swatchGrid.innerHTML = '';

      if (!Array.isArray(colors) || !colors.length) {
        paletteBar.hidden = true;
        return;
      }

      colors.forEach((rawHex, index) => {
        const hex = normalizeHex(rawHex);
        const item = document.createElement('label');
        item.className = 'pa-swatch-item';

        const input = document.createElement('input');
        input.type = 'color';
        input.className = 'pa-swatch-input';
        input.value = hex.toLowerCase();
        input.setAttribute('data-color-index', String(index));
        input.setAttribute('aria-label', 'Layer ' + (index + 1) + ' color');

        const code = document.createElement('span');
        code.textContent = hex;

        input.addEventListener('input', () => {
          const updated = normalizeHex(input.value);
          currentColors[index] = updated;
          code.textContent = updated;
          applyLayerColorInDom(index, updated);
          refreshExportArtifacts();
        });

        item.appendChild(input);
        item.appendChild(code);
        swatchGrid.appendChild(item);
      });

      paletteBar.hidden = false;
    }

    function mountSvgResult(data) {
      currentResult = data;
      currentColors = Array.isArray(data.detected_colors)
        ? data.detected_colors.map(normalizeHex)
        : [];
      currentSvgEl = null;

      if (previewContainer) {
        previewContainer.innerHTML = '';
        const sanitized = sanitizeSvgElement(data.svg_content);
        if (sanitized) {
          currentSvgEl = document.importNode(sanitized, true);
          currentSvgEl.classList.add('svg-gen-preview-svg');
          previewContainer.appendChild(currentSvgEl);
        }
      }

      const isMulticolor = data.mode === 'multicolor';
      const hasCurrentColor = typeof data.svg_content === 'string'
        && data.svg_content.includes('currentColor');

      if (currentColorBar) {
        currentColorBar.hidden = isMulticolor;
        if (!isMulticolor && currentColorPicker) {
          currentColorPicker.disabled = !hasCurrentColor;
          applyPreviewCurrentColor();
        }
        if (currentColorHint) {
          currentColorHint.hidden = isMulticolor || hasCurrentColor;
        }
      }

      if (isMulticolor && currentColors.length) {
        renderPaletteSwatches(currentColors);
      } else if (paletteBar) {
        paletteBar.hidden = true;
        if (swatchGrid) swatchGrid.innerHTML = '';
      }

      updateBackendBadge(data.backend_used, data.warning);
      showWarning(data.warning);
      refreshExportArtifacts();
      if (emptyBox) emptyBox.hidden = true;
      if (resultBox) resultBox.hidden = false;
    }

    async function loadOptions() {
      try {
        const response = await fetch(SVG_GEN_OPTIONS_URL);
        if (!response.ok) return;
        const data = await response.json();
        if (!data || typeof data !== 'object') return;

        if (modeSelect && Array.isArray(data.modes) && data.modes.length) {
          const previous = modeSelect.value;
          modeSelect.innerHTML = '';
          data.modes.forEach((entry) => {
            if (!entry || typeof entry.value !== 'string') return;
            const opt = document.createElement('option');
            opt.value = entry.value;
            opt.textContent = typeof entry.label === 'string' && entry.label
              ? entry.label
              : entry.value;
            modeSelect.appendChild(opt);
          });
          const target = previous || (data.defaults && data.defaults.mode) || '';
          if (target) modeSelect.value = target;
        }

        if (viewboxSelect && Array.isArray(data.viewbox_presets) && data.viewbox_presets.length) {
          const previous = viewboxSelect.value;
          viewboxSelect.innerHTML = '';
          data.viewbox_presets.forEach((entry) => {
            if (!entry || typeof entry.value !== 'string') return;
            const opt = document.createElement('option');
            opt.value = entry.value;
            opt.textContent = typeof entry.label === 'string' && entry.label
              ? entry.label
              : entry.value;
            viewboxSelect.appendChild(opt);
          });
          const target = previous || (data.defaults && data.defaults.viewbox_preset) || '';
          if (target) viewboxSelect.value = target;
        }

        if (interiorModeSelect && Array.isArray(data.interior_modes) && data.interior_modes.length) {
          const previous = interiorModeSelect.value;
          interiorModeSelect.innerHTML = '';
          data.interior_modes.forEach((entry) => {
            if (!entry || typeof entry.value !== 'string') return;
            const opt = document.createElement('option');
            opt.value = entry.value;
            opt.textContent = typeof entry.label === 'string' && entry.label
              ? entry.label
              : entry.value;
            interiorModeSelect.appendChild(opt);
          });
          const target = previous || (data.defaults && data.defaults.interior_mode) || '';
          if (target) interiorModeSelect.value = target;
        }

        if (data.defaults && typeof data.defaults === 'object') {
          if (detailThresholdInput && typeof data.defaults.detail_threshold === 'number') {
            detailThresholdInput.value = String(data.defaults.detail_threshold);
          }
          if (cutoutWidthInput && typeof data.defaults.cutout_width_px === 'number') {
            cutoutWidthInput.value = String(data.defaults.cutout_width_px);
          }
        }

        if (data.ranges && typeof data.ranges === 'object') {
          const r = data.ranges;
          if (thresholdInput && Array.isArray(r.threshold) && r.threshold.length === 2) {
            thresholdInput.min = String(r.threshold[0]);
            thresholdInput.max = String(r.threshold[1]);
          }
          if (simplifyInput && Array.isArray(r.simplify_tolerance) && r.simplify_tolerance.length === 2) {
            simplifyInput.min = String(r.simplify_tolerance[0]);
            simplifyInput.max = String(r.simplify_tolerance[1]);
          }
          if (strokeWidthInput && Array.isArray(r.stroke_width) && r.stroke_width.length === 2) {
            strokeWidthInput.min = String(r.stroke_width[0]);
            strokeWidthInput.max = String(r.stroke_width[1]);
          }
          if (minAreaInput && Array.isArray(r.min_area_px) && r.min_area_px.length === 2) {
            minAreaInput.min = String(r.min_area_px[0]);
            minAreaInput.max = String(r.min_area_px[1]);
          }
          if (precisionInput && Array.isArray(r.precision) && r.precision.length === 2) {
            precisionInput.min = String(r.precision[0]);
            precisionInput.max = String(r.precision[1]);
          }
          if (detailThresholdInput && Array.isArray(r.detail_threshold) && r.detail_threshold.length === 2) {
            detailThresholdInput.min = String(r.detail_threshold[0]);
            detailThresholdInput.max = String(r.detail_threshold[1]);
          }
          if (cutoutWidthInput && Array.isArray(r.cutout_width_px) && r.cutout_width_px.length === 2) {
            cutoutWidthInput.min = String(r.cutout_width_px[0]);
            cutoutWidthInput.max = String(r.cutout_width_px[1]);
          }
        }

        updateSliderOutputs();
        updateConditionalControls();
      } catch (_err) {
        // Keep static HTML options if options endpoint is temporarily unreachable.
      }
    }

    async function handleSubmit(event) {
      event.preventDefault();
      clearAlert();
      showWarning('');

      const file = fileInput && fileInput.files ? fileInput.files[0] : null;
      if (!file) {
        showAlert('Select a PNG, JPG, or WebP image before generating an SVG.');
        return;
      }

      const mode = modeSelect && modeSelect.value ? modeSelect.value : 'mono_icon';
      const viewboxPreset = viewboxSelect && viewboxSelect.value ? viewboxSelect.value : 'icon_24';
      const removeBg = Boolean(removeBgCheck && removeBgCheck.checked);
      const simplifyTolerance = simplifyInput ? simplifyInput.value : '1.0';
      const threshold = thresholdInput ? thresholdInput.value : '128';
      const invert = Boolean(invertCheck && invertCheck.checked);
      const useCurrentColor = Boolean(currentColorCheck && currentColorCheck.checked);
      const interiorMode = interiorModeSelect && interiorModeSelect.value
        ? interiorModeSelect.value
        : 'silhouette';
      const detailThreshold = detailThresholdInput ? detailThresholdInput.value : '0.50';
      const cutoutWidthPx = cutoutWidthInput ? cutoutWidthInput.value : '2.0';
      const strokeWidth = strokeWidthInput ? strokeWidthInput.value : '2.0';
      const colorCount = colorCountSelect && colorCountSelect.value ? colorCountSelect.value : 'auto';
      const useCssVars = Boolean(cssVarsCheck && cssVarsCheck.checked);
      const minAreaPx = minAreaInput ? minAreaInput.value : '16';
      const precision = precisionInput ? precisionInput.value : '2';

      const formData = new FormData();
      formData.append('image', file);
      formData.append('mode', mode);
      formData.append('viewbox_preset', viewboxPreset);
      formData.append('remove_bg', removeBg ? 'true' : 'false');
      formData.append('simplify_tolerance', String(simplifyTolerance));
      formData.append('threshold', String(threshold));
      formData.append('invert', invert ? 'true' : 'false');
      formData.append('use_current_color', useCurrentColor ? 'true' : 'false');
      formData.append('interior_mode', interiorMode);
      formData.append('detail_threshold', String(detailThreshold));
      formData.append('cutout_width_px', String(cutoutWidthPx));
      formData.append('stroke_width', String(strokeWidth));
      formData.append('color_count', String(colorCount));
      formData.append('use_css_vars', useCssVars ? 'true' : 'false');
      formData.append('min_area_px', String(minAreaPx));
      formData.append('precision', String(precision));

      const thisRequest = ++requestToken;
      if (submitBtn) submitBtn.disabled = true;
      setProgress(true, 40, 'Vectorizing raster to SVG (' + (MODE_LABELS[mode] || mode) + ')...');

      try {
        const response = await fetch(SVG_GEN_URL, {
          method: 'POST',
          body: formData,
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }

        const data = JSON.parse(rawBody);
        if (thisRequest !== requestToken) return;

        if (!isSafeArtifactUrl(data.svg_url)) {
          throw new Error('Server returned an invalid SVG URL.');
        }
        if (typeof data.svg_content !== 'string' || !data.svg_content.trim()) {
          throw new Error('Server returned empty SVG content.');
        }

        setProgress(true, 90, 'Rendering live SVG preview...');
        mountSvgResult(data);
        setProgress(false, 100, 'Completed');
      } catch (err) {
        if (thisRequest !== requestToken) return;
        const message = err && err.message ? err.message : 'SVG generation failed.';
        showAlert(message);
        setProgress(false, 0, '');
      } finally {
        if (thisRequest === requestToken && submitBtn) {
          submitBtn.disabled = false;
        }
      }
    }

    async function handleCopyClick() {
      const markup = serializeCurrentSvg();
      if (!markup || !copyBtn) return;
      try {
        await copyTextToClipboard(markup);
        const labelEl = copyBtn.querySelector('[data-copy-label]');
        if (labelEl) {
          labelEl.textContent = 'Copied!';
        } else {
          copyBtn.textContent = 'Copied!';
        }
        if (copyResetTimer) clearTimeout(copyResetTimer);
        copyResetTimer = setTimeout(() => {
          if (labelEl) {
            labelEl.textContent = 'Copy <svg>';
          } else {
            copyBtn.textContent = 'Copy <svg>';
          }
          copyResetTimer = null;
        }, 1600);
      } catch (err) {
        showAlert(err && err.message ? err.message : 'Could not copy SVG to clipboard.');
      }
    }

    function handleResetColors() {
      if (!currentResult || !Array.isArray(currentResult.detected_colors)) return;
      currentColors = currentResult.detected_colors.map(normalizeHex);
      currentColors.forEach((hex, index) => applyLayerColorInDom(index, hex));
      renderPaletteSwatches(currentColors);
      refreshExportArtifacts();
    }

    if (modeSelect) {
      modeSelect.addEventListener('change', updateConditionalControls);
    }
    if (interiorModeSelect) {
      interiorModeSelect.addEventListener('change', updateConditionalControls);
    }
    if (detailThresholdInput) {
      detailThresholdInput.addEventListener('input', updateSliderOutputs);
    }
    if (cutoutWidthInput) {
      cutoutWidthInput.addEventListener('input', updateSliderOutputs);
    }
    if (simplifyInput) {
      simplifyInput.addEventListener('input', updateSliderOutputs);
    }
    if (thresholdInput) {
      thresholdInput.addEventListener('input', updateSliderOutputs);
    }
    if (strokeWidthInput) {
      strokeWidthInput.addEventListener('input', updateSliderOutputs);
    }
    if (currentColorPicker) {
      currentColorPicker.addEventListener('input', applyPreviewCurrentColor);
    }
    if (bgSwitcher) {
      bgSwitcher.addEventListener('click', (event) => {
        const button = event.target.closest('button[data-bg]');
        if (!button) return;
        setBackdrop(button.dataset.bg);
      });
    }
    if (copyBtn) {
      copyBtn.addEventListener('click', handleCopyClick);
    }
    if (resetColorsBtn) {
      resetColorsBtn.addEventListener('click', handleResetColors);
    }

    window.addEventListener('beforeunload', revokeBlobUrl);

    setBackdrop('checker');
    updateSliderOutputs();
    updateConditionalControls();
    loadOptions();
    form.addEventListener('submit', handleSubmit);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
