import { useEffect } from 'react';

const REVEAL_SELECTOR = [
  '.page-title', '.hero-card', '.service-card', '.category-item', '.provider-directory',
  '.provider-card', '.booking-list-item', '.job-card', '.stat-card', '.tracking-card',
  '.booking-map', '.invoice-summary', '.worker-review', '.service-admin-row',
  '.notification-card', '.settings-panel', '.profile-card', '.detail-hero', '.trust-strip',
].join(',');

export function useMotionEffects() {
  useEffect(() => {
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const finePointer = window.matchMedia('(hover: hover) and (pointer: fine)').matches;
    let revealObserver: IntersectionObserver | undefined;
    let mutationObserver: MutationObserver | undefined;
    let frame = 0;

    const reveal = (root: Document | HTMLElement = document) => {
      const elements: HTMLElement[] = [];
      if (root instanceof HTMLElement && root.matches(REVEAL_SELECTOR)) elements.push(root);
      root.querySelectorAll<HTMLElement>(REVEAL_SELECTOR).forEach((element) => elements.push(element));
      elements.forEach((element) => {
        if (element.dataset.motionObserved) return;
        element.dataset.motionObserved = 'true';
        element.classList.add('motion-reveal');
        if (reduceMotion || !revealObserver) element.classList.add('motion-visible');
        else revealObserver.observe(element);
      });
    };

    if ('IntersectionObserver' in window) {
      revealObserver = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add('motion-visible');
          revealObserver?.unobserve(entry.target);
        });
      }, { threshold: 0.12, rootMargin: '0px 0px -36px 0px' });
    }
    reveal();
    mutationObserver = new MutationObserver((records) => {
      records.forEach((record) => record.addedNodes.forEach((node) => {
        if (node instanceof HTMLElement) reveal(node);
      }));
    });
    mutationObserver.observe(document.body, { childList: true, subtree: true });

    const updatePointer = (event: PointerEvent) => {
      if (frame) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        document.documentElement.style.setProperty('--pointer-x', `${event.clientX}px`);
        document.documentElement.style.setProperty('--pointer-y', `${event.clientY}px`);
        const target = event.target instanceof Element ? event.target : null;
        const hero = target?.closest<HTMLElement>('.hero-card, .auth-art');
        if (hero && finePointer) {
          const bounds = hero.getBoundingClientRect();
          hero.style.setProperty('--parallax-x', `${(event.clientX - bounds.left - bounds.width / 2) * 0.012}px`);
          hero.style.setProperty('--parallax-y', `${(event.clientY - bounds.top - bounds.height / 2) * 0.012}px`);
        }
      });
    };

    const updateTilt = (event: PointerEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      const card = target?.closest<HTMLElement>('.service-card');
      if (!card || !finePointer || reduceMotion) return;
      const bounds = card.getBoundingClientRect();
      const x = (event.clientX - bounds.left) / bounds.width - 0.5;
      const y = (event.clientY - bounds.top) / bounds.height - 0.5;
      card.style.setProperty('--tilt-x', `${x * 2.5}deg`);
      card.style.setProperty('--tilt-y', `${y * -2.5}deg`);
    };

    const resetTilt = (event: PointerEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      const card = target?.closest<HTMLElement>('.service-card');
      if (!card) return;
      card.style.removeProperty('--tilt-x');
      card.style.removeProperty('--tilt-y');
    };

    const magnetize = (event: PointerEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      const button = target?.closest<HTMLElement>('.button-primary, .support-fab');
      if (!button || !finePointer || reduceMotion || (button instanceof HTMLButtonElement && button.disabled)) return;
      const bounds = button.getBoundingClientRect();
      button.style.setProperty('--magnet-x', `${(event.clientX - bounds.left - bounds.width / 2) * 0.08}px`);
      button.style.setProperty('--magnet-y', `${(event.clientY - bounds.top - bounds.height / 2) * 0.08}px`);
    };

    const releaseMagnet = (event: PointerEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      const button = target?.closest<HTMLElement>('.button-primary, .support-fab');
      if (!button) return;
      button.style.removeProperty('--magnet-x');
      button.style.removeProperty('--magnet-y');
    };

    const ripple = (event: PointerEvent) => {
      const target = event.target instanceof Element ? event.target : null;
      const button = target?.closest<HTMLElement>('button, .button');
      if (!button || reduceMotion) return;
      const bounds = button.getBoundingClientRect();
      button.style.setProperty('--ripple-x', `${event.clientX - bounds.left}px`);
      button.style.setProperty('--ripple-y', `${event.clientY - bounds.top}px`);
      button.classList.remove('ripple-active');
      requestAnimationFrame(() => button.classList.add('ripple-active'));
      window.setTimeout(() => button.classList.remove('ripple-active'), 550);
    };

    if (finePointer) {
      document.addEventListener('pointermove', updatePointer, { passive: true });
      document.addEventListener('pointermove', updateTilt, { passive: true });
      document.addEventListener('pointermove', magnetize, { passive: true });
      document.addEventListener('pointerleave', resetTilt, true);
      document.addEventListener('pointerleave', releaseMagnet, true);
    }
    document.addEventListener('pointerdown', ripple, { passive: true });

    return () => {
      if (frame) cancelAnimationFrame(frame);
      revealObserver?.disconnect();
      mutationObserver?.disconnect();
      if (finePointer) {
        document.removeEventListener('pointermove', updatePointer);
        document.removeEventListener('pointermove', updateTilt);
        document.removeEventListener('pointermove', magnetize);
        document.removeEventListener('pointerleave', resetTilt, true);
        document.removeEventListener('pointerleave', releaseMagnet, true);
      }
      document.removeEventListener('pointerdown', ripple);
      document.querySelectorAll<HTMLElement>('.motion-reveal:not(.motion-visible)').forEach((element) => {
        delete element.dataset.motionObserved;
        element.classList.remove('motion-reveal');
      });
      document.documentElement.style.removeProperty('--pointer-x');
      document.documentElement.style.removeProperty('--pointer-y');
    };
  }, []);
}
