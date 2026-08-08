(() => {
  document.querySelectorAll('[data-capability-choice-dialog]').forEach((dialog) => {
    const opener = document.querySelector('[data-capability-choice-open]');
    const closer = dialog.querySelector('[data-capability-choice-close]');
    if (!opener) return;
    let previous = null;
    const focusable = () => [...dialog.querySelectorAll('button, input, select, textarea, a[href]')].filter((el) => !el.disabled);
    const open = () => { previous = document.activeElement; if (!dialog.open) dialog.showModal(); focusable()[0]?.focus(); };
    opener.addEventListener('click', open);
    if (dialog.dataset.capabilityChoiceAuto === 'true') window.requestAnimationFrame(open);
    closer?.addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => previous?.focus());
    dialog.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') { event.preventDefault(); dialog.close(); return; }
      if (event.key !== 'Tab') return;
      const items = focusable(); if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    });
  });
})();
