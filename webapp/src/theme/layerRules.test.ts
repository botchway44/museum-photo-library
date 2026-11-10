// Astryx would inject these rules as a <style> element, which the strict CSP blocks. They ship as a static copy; this fails after an
// Astryx upgrade until `node scripts/gen-layer-rules.mjs` is run again (and index.html still carries the element id Astryx looks for).
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
// @ts-expect-error plain .mjs script without types
import {render} from '../../scripts/gen-layer-rules.mjs';

const root = resolve(__dirname, '../..');
describe('static copy of the Astryx layer rules', () => {
  it('matches what the installed Astryx version would inject', () => {
    expect(readFileSync(resolve(root, 'src/styles/layer-slide-rules.css'), 'utf8')).toBe(render());
  });
  it('index.html carries the element id that makes Astryx skip the runtime <style>', () => {
    expect(readFileSync(resolve(root, 'index.html'), 'utf8')).toContain('id="astryx-layer-slide-rules"');
  });
});
