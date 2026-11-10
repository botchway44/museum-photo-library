import '@testing-library/jest-dom/vitest';
import {afterEach} from 'vitest';
import {cleanup} from '@testing-library/react';

afterEach(() => cleanup());

// jsdom has no matchMedia / ResizeObserver / scrollTo: minimal stand-ins so components that guard for them behave as in a browser
if (!window.matchMedia) {
  window.matchMedia = ((q: string) => ({matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {}, onchange: null, dispatchEvent: () => false})) as typeof window.matchMedia;
}
if (!Element.prototype.scrollTo) Element.prototype.scrollTo = (() => {}) as typeof Element.prototype.scrollTo;

// jsdom has no <dialog> behaviour: model open / close the way a browser does (the open attribute), enough for the popups in the tests
if (typeof HTMLDialogElement !== 'undefined' && !HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.show = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); this.dispatchEvent(new Event('close')); };
}
