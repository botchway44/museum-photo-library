/** Small motion helpers (the rest of the motion layer is CSS: styles/motion.css, tokens in theme/skin.css).
 * Everything here is decorative: it never delays content or input, never moves focus, and does nothing under prefers-reduced-motion. */
export const reducedMotion = (): boolean => typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** The next photograph slides in a little from the side (transform and opacity only, 200 ms). The new content is already there and usable; this is only paint. */
export function slideIn(el: HTMLElement | null, dir: 1 | -1 = 1): void {
  if (!el || reducedMotion() || typeof el.animate !== 'function') return;
  el.animate([{opacity: 0.35, transform: 'translateX(' + 14 * dir + 'px)'}, {opacity: 1, transform: 'none'}], {duration: 200, easing: 'cubic-bezier(0.22, 1, 0.36, 1)'});
}

let io: IntersectionObserver | null = null;
/** Marks a picture placeholder as on screen (data-vis="1") or off screen ("0"), so its shimmer runs only while someone can see it. One shared observer. */
export function watchVisible(el: HTMLElement | null): () => void {
  if (!el || typeof IntersectionObserver === 'undefined') return () => {};
  io ??= new IntersectionObserver(es => { for (const e of es) (e.target as HTMLElement).dataset.vis = e.isIntersecting ? '1' : '0'; });
  io.observe(el);
  return () => io?.unobserve(el);
}
