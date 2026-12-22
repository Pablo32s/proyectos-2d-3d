/* Isolated vanilla JS controller for the standalone Remove BG tab (CPU ONNX via rembg). */
(() => {
  'use strict';

  const REMOVE_BG_URL = '/api/pro/remove-bg';
  const REMOVE_BG_OPTIONS_URL = '/api/pro/remove-bg/options';
  const BACKDROP_CLASSES = {
    checker: 'checker-bg',
    black: 'bg-black',
    white: 'bg-white',
    green: 'bg-green',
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
      } catch (_err) {
        if (rawBody.trim().length < 240) return rawBody.trim();
      }
    }
    return 'Request failed with HTTP ' + response.status + '.';
  }

  function init() {
    const form = byId('rbg-form');
    if (!form) return;

    const fileInput = byId('rbg-file');
    const modelSelect = byId('rbg-model');
    const alphaMattingCheck = byId('rbg-alpha-matting');
    const autocropCheck = byId('rbg-autocrop');
    const submitBtn = byId('rbg-submit-btn');
    const alertBox = byId('rbg-alert');
    const warningBox = byId('rbg-warning');
    const backendBadge = byId('rbg-backend-badge');
    const progressWrap = byId('rbg-progress');
    const progressFill = byId('rbg-progress-fill');
    const progressStage = byId('rbg-progress-stage');

    const emptyBox = byId('rbg-empty');
    const resultBox = byId('rbg-result');
    const backdropBox = byId('rbg-backdrop');
    const bgSwitcher = byId('rbg-bg-switcher');
    const previewImg = byId('rbg-preview');
    const statsBox = byId('rbg-stats');
    const downloadLink = byId('rbg-download');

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
        : 'unknown';
      const isFallback = label.startsWith('fallback:');
      const hasWarning = typeof warning === 'string' && warning.trim().length > 0;
      backendBadge.textContent = 'Backend: ' + label;
      backendBadge.className = 'badge ' + (isFallback || hasWarning ? 'warn' : 'ok');
      backendBadge.hidden = false;
    }

    function setBackdrop(mode) {
      if (!backdropBox) return;
      const safeMode = Object.prototype.hasOwnProperty.call(BACKDROP_CLASSES, mode)
        ? mode
        : 'checker';
      backdropBox.className = 'nobg-backdrop ' + BACKDROP_CLASSES[safeMode];
      if (!bgSwitcher) return;
      const buttons = bgSwitcher.querySelectorAll('button[data-bg]');
      buttons.forEach((btn) => {
        btn.setAttribute('aria-pressed', btn.dataset.bg === safeMode ? 'true' : 'false');
      });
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

    function renderStats(data) {
      if (!statsBox) return;
      statsBox.innerHTML = '';
      const items = [
        ['Backend', String(data.backend_used || 'unknown')],
        ['Model', String(data.model || 'birefnet-general')],
        ['Alpha matting', data.alpha_matting ? 'on' : 'off'],
        ['Dimensions', data.width + 'x' + data.height + ' px'],
        ['Auto-crop', data.autocropped ? 'enabled' : 'off'],
        ['File', String(data.filename || 'cutout.png')],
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

    async function loadOptions() {
      if (!modelSelect) return;
      try {
        const response = await fetch(REMOVE_BG_OPTIONS_URL);
        if (!response.ok) return;
        const data = await response.json();
        if (!data || !Array.isArray(data.models) || !data.models.length) return;
        const previous = modelSelect.value;
        modelSelect.innerHTML = '';
        data.models.forEach((entry) => {
          if (!entry || typeof entry.id !== 'string') return;
          const opt = document.createElement('option');
          opt.value = entry.id;
          const title = typeof entry.label === 'string' && entry.label ? entry.label : entry.id;
          const desc = typeof entry.description === 'string' && entry.description
            ? ' — ' + entry.description
            : '';
          opt.textContent = title + desc;
          modelSelect.appendChild(opt);
        });
        const target = previous || data.default_model || '';
        if (target) modelSelect.value = target;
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
        showAlert('Select an image file before removing the background.');
        return;
      }

      const selectedModel = modelSelect && modelSelect.value
        ? modelSelect.value
        : 'birefnet-general';
      const alphaMatting = Boolean(alphaMattingCheck && alphaMattingCheck.checked);
      const autocrop = Boolean(autocropCheck && autocropCheck.checked);

      const formData = new FormData();
      formData.append('image', file);
      formData.append('model', selectedModel);
      formData.append('alpha_matting', alphaMatting ? 'true' : 'false');
      formData.append('autocrop', autocrop ? 'true' : 'false');

      const thisRequest = ++requestToken;
      if (submitBtn) submitBtn.disabled = true;
      setProgress(true, 35, 'Removing background with ' + selectedModel + '...');

      try {
        const response = await fetch(REMOVE_BG_URL, {
          method: 'POST',
          body: formData,
        });
        const rawBody = await response.text();
        if (!response.ok) {
          throw new Error(extractErrorMessage(response, rawBody));
        }

        const data = JSON.parse(rawBody);
        if (thisRequest !== requestToken) return;

        if (!isSafeArtifactUrl(data.png_url)) {
          throw new Error('Server returned an invalid PNG URL.');
        }

        setProgress(true, 85, 'Loading cutout preview...');
        if (previewImg) {
          previewImg.src = data.png_url;
        }
        if (downloadLink) {
          const filename = typeof data.filename === 'string' && data.filename.length
            ? data.filename
            : 'cutout.png';
          downloadLink.setAttribute('href', data.png_url);
          downloadLink.setAttribute('download', filename);
          downloadLink.hidden = false;
        }

        updateBackendBadge(data.backend_used, data.warning);
        showWarning(data.warning);
        renderStats(data);
        if (emptyBox) emptyBox.hidden = true;
        if (resultBox) resultBox.hidden = false;
        setProgress(false, 100, 'Completed');
      } catch (err) {
        if (thisRequest !== requestToken) return;
        const message = err && err.message ? err.message : 'Background removal failed.';
        showAlert(message);
        setProgress(false, 0, '');
      } finally {
        if (thisRequest === requestToken && submitBtn) {
          submitBtn.disabled = false;
        }
      }
    }

    if (bgSwitcher) {
      bgSwitcher.addEventListener('click', (event) => {
        const button = event.target.closest('button[data-bg]');
        if (!button) return;
        setBackdrop(button.dataset.bg);
      });
    }

    setBackdrop('checker');
    loadOptions();
    form.addEventListener('submit', handleSubmit);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
