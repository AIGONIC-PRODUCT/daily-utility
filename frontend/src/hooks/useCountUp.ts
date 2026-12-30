import { useEffect, useRef, useState } from 'react';

export function useCountUp(target: number, duration = 400): { value: number; ref: React.RefObject<HTMLElement | null> } {
  const ref = useRef<HTMLElement>(null);
  const [value, setValue] = useState(0);
  useEffect(() => {
    if (!ref.current || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { setValue(target); return; }
    let rafId = 0;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      const started = performance.now();
      const tick = (now: number) => {
        const progress = Math.min((now - started) / duration, 1);
        setValue(Number((target * progress).toFixed(1)));
        if (progress < 1) rafId = requestAnimationFrame(tick);
      };
      rafId = requestAnimationFrame(tick);
      observer.disconnect();
    }, { threshold: 0.3 });
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      if (rafId) cancelAnimationFrame(rafId);
    };
  }, [target, duration]);
  return { value, ref };
}
