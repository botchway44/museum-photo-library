import '@testing-library/jest-dom/vitest';
import {afterEach} from 'vitest';
import {cleanup} from '@testing-library/react';

afterEach(() => cleanup());

// jsdom has no matchMedia / ResizeObserver / scrollTo: minimal stand-ins so components that guard for them behave as in a browser
if (!window.matchMedia) {
  window.matchMedia = ((q: string) => ({matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false})) as typeof window.matchMedia;
}
if (!Element.prototype.scrollTo) Element.prototype.scrollTo = (() => {}) as typeof Element.prototype.scrollTo;
