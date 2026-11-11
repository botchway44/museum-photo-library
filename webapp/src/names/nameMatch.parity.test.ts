// The React name matching must give exactly the classic module's answers (the retired classic namematch.js (frozen copy in src/test/oracle)).
import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {describe, expect, it} from 'vitest';
import * as NM from './nameMatch';

const require = createRequire(import.meta.url);
const OLD = require(resolve(__dirname, '../test/oracle/namematch.cjs'));

const NAMES = [
  {name: 'Mary Coleman', count: 3}, {name: 'Marian Coleman', count: 1}, {name: 'Grace Thompson', count: 5}, {name: 'Gracie Thompson', count: 2},
  {name: 'Zoe Marsh', count: 4}, {name: 'Anna Maryland', count: 9}, {name: "Jean O'Neil", count: 2}, {name: 'Zoë Brown', count: 1}, {name: 'Smith-Jones, Alice', count: 1},
  {name: 'Dr. Robert Hale Jr.', count: 2}, {name: 'Bob Hale', count: 1}, {name: 'Elizabeth Ford', count: 6}, {name: 'Betty Ford', count: 1},
];
const E = NM.prepare(NAMES), O = OLD.prepare(NAMES);
const QUERIES = ['', 'm', 'mary', 'ma', 'rac', 'coleman mary', 'ZOE', 'zoë b', 'oneil', "o'neil", 'smith jones', 'hale', 'xyz', '  mary   cole '];
const TYPED = ['', 'Mary Coleman', 'mary coleman', 'Marry Coleman', 'Gracy Thompson', 'Bob Hale', 'Robert Hale', 'Liz Ford', 'Betty Ford', 'Zoe Marsch', 'Ann', 'Jean ONeil'];

describe('nameMatch parity with the classic namematch.js', () => {
  it('fold, tidy, plural', () => {
    for (const s of ['  Zoë   O’Neil-Smith ', 'MARY, COLEMAN.', '', null, '  mary   COLEMAN \t']) {
      expect(NM.fold(s)).toBe(OLD.fold(s));
      expect(NM.tidy(s)).toBe(OLD.tidy(s));
    }
    expect(NM.plural(1)).toBe('1 photograph');
    expect(NM.plural(3)).toBe('3 photographs');
  });
  it('rank gives the same names, kinds, counts and totals, with and without a limit', () => {
    for (const q of QUERIES) for (const limit of [0, 3]) {
      const a = NM.rank(E, q, limit), b = OLD.rank(O, q, limit);
      expect([...a]).toEqual([...b]);
      expect(a.total).toBe(b.total);
    }
  });
  it('status and near-match hints agree', () => {
    for (const t of TYPED) expect(NM.status(E, t)).toEqual(OLD.status(O, t));
    for (const a of TYPED) for (const b of NAMES) expect(NM.nearScore(a, b.name)).toBe(OLD.nearScore(a, b.name));
  });
});
