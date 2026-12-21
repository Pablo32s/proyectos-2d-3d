/* Isolated vanilla JS controller for the standalone Remove BG tab (CPU only). */
(() => {
  'use strict';

  const REMOVE_BG_URL = '/api/pro/remove-bg';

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
    const autocropCheck = byId('rbg-autocrop');
    const submitBtn = byId('rbg-submit-btn');
    const alertBox = byId('rbg-alert');
    const progressWrap = byId('rbg-progress');
    const progressFill = byId('rbg-progress-fill');
    const progressStage = byId('rbg-progress-stage');

    const emptyBox = byId('rbg-empty');
    const resultBox = byId('rbg-result');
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
        ['Dimensions', data.width + 'x' + data.height + ' px'],
        ['Width', data.width + ' px'],
        ['Height', data.height + ' px'],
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

    async function handleSubmit(event) {
      event.preventDefault();
      clearAlert();

      const file = fileInput && fileInput.files ? fileInput.files[0] : null;
      if (!file) {
        showAlert('Select an image file before removing the background.');
        return;
      }

      const formData = new FormData();
      formData.append('image', file);
      formData.append('autocrop', autocropCheck && autocropCheck.checked ? 'true' : 'false');

      const thisRequest = ++requestToken;
      if (submitBtn) submitBtn.disabled = true;
      setProgress(true, 35, 'Removing background...');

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

    form.addEventListener('submit', handleSubmit);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
