import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {Button} from '@astryxdesign/core/Button';
import {cards} from '../logic/home';
import type {Cover} from '../api/types';
import {DensitySwitch, MosaicGrid, rowsFor, useDensity, usePortrait} from '../layout/MosaicGrid';
import {About, p0, TaskTile, useAbout} from './tiles';
import {S} from '../strings';

/** Tasks: the review tasks as picture tiles in the mosaic, the first one that still has work as the large feature tile. */
export function Tasks() {
  const {user} = useAuth();
  const {overview: ov, error, loading, reload} = useShellData();
  const [about, setAbout] = useAbout();
  const [density, setDensity] = useDensity(user?.username);
  const rows = rowsFor(density, usePortrait());
  if (error && !ov) {
    return (
      <div className="kiosk-center">
        <p className="kiosk-error" role="alert">Could not load your tasks: {error}</p>
        <Button label="Try again" id="btn-retry" variant="primary" size="lg" onClick={() => void reload()} />
      </div>
    );
  }
  if (!ov) return <p className="kiosk-loading" role="status">{loading ? 'Loading your tasks…' : ''}</p>;
  if (!ov.package_id) return <div className="kiosk-center"><p>No photographs have been loaded onto the site yet, so there is nothing to answer. Please ask your project lead.</p></div>;
  const covers: Record<string, Cover> = ov.covers ?? {};
  const all = cards(ov).filter(c => c.id !== 'label' || c.progress.total > 0);   // no names read off any photograph: no tile
  const list = [...all.filter(c => c.progress.remaining > 0), ...all.filter(c => c.progress.remaining <= 0)];   // first unfinished task first (the feature tile)
  return (
    <div className="kiosk-home kiosk-tasks" id="tasks">
      <div className="kiosk-homehead">
        <div className="kiosk-homehead-text"><p className="kiosk-soft" id="tasks-lead">{S.tasks.here}. Pick any, in any order, and stop whenever you like. Your answers are saved as you go.</p></div>
        <DensitySwitch value={density} onChange={setDensity} />
      </div>
      <MosaicGrid label={S.tasks.title} rows={rows} ratio={density === 'small' ? 1.5 : 1.05} featureEvery={0} className="mg-tasks">
        {list.map(c => <TaskTile key={c.id} c={c} cover={covers[c.id]} onInfo={() => setAbout({title: c.title, text: [c.purpose, c.why, ...(c.lines ?? []).map(l => l.label + ': ' + l.done + ' of ' + l.total), p0(c)].filter(Boolean)})} />)}
      </MosaicGrid>
      <About about={about} onClose={() => setAbout(null)} />
    </div>
  );
}
