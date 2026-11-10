import {useEffect, useRef, useState} from 'react';
import {Outlet, useLocation, useNavigate} from 'react-router';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Badge} from '@astryxdesign/core/Badge';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Drawer, DrawerHeader} from '@astryxdesign/core/Drawer';
import {IconButton} from '@astryxdesign/core/IconButton';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {SideNav, SideNavItem, SideNavSection} from '@astryxdesign/core/SideNav';
import {Button} from '@astryxdesign/core/Button';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {navEntries, grouped, type NavEntry} from '../logic/nav';
import {tasksWithWork} from '../logic/home';
import {MODES, isMode} from '../theme';
import {useThemeMode} from '../theme/ThemeProvider';
import {IconBack, IconBell, IconGear, IconHelp, IconHome, IconMenu, IconPower} from './icons';

export const BASENAME = '/app';

const TITLES: Record<string, string> = {'/': 'Home', '/help': 'Help', '/password': 'Change password'};
export const titleFor = (path: string): string => TITLES[path] ?? 'Museum photo review';

export function Shell() {
  const {user, mustChange, logout} = useAuth();
  const {overview, pkg} = useShellData();
  const loc = useLocation();
  const navigate = useNavigate();
  const [menu, setMenu] = useState(false);
  const [settings, setSettings] = useState(false);
  const [confirmOut, setConfirmOut] = useState(false);
  const {mode, setMode} = useThemeMode();
  const main = useRef<HTMLElement>(null);

  // a screen change moves focus to the screen (keyboard and screen-reader users start at the top of the new content)
  useEffect(() => { main.current?.focus({preventScroll: true}); }, [loc.pathname]);
  useEffect(() => { document.title = titleFor(loc.pathname) + ' - Museum photo review'; }, [loc.pathname]);

  const entries = navEntries(user?.role ?? 'reviewer', !!overview?.annotate, pkg?.features);
  const count = tasksWithWork(overview);
  const canGoBack = (window.history.state?.idx ?? 0) > 0;

  function open(e: NavEntry) {
    setMenu(false);
    if (e.to) navigate(e.to);
    else if (e.legacy) window.location.assign(e.legacy);   // not migrated yet: the classic page, same tab
  }
  const here = (e: NavEntry) => !!e.to && e.to === loc.pathname;

  return (
    <div className="kiosk">
      <a className="kiosk-skip" href="#main" onClick={ev => { ev.preventDefault(); main.current?.focus(); }}>Skip to the content</a>
      <div className="kiosk-notice" role="note">Private museum collection - do not share outside the team.</div>
      <header className="kiosk-top">
        {!mustChange && <IconButton label="Menu" icon={<IconMenu />} variant="ghost" size="lg" onClick={() => setMenu(true)} />}
        <p className="kiosk-screen" aria-live="polite">{titleFor(loc.pathname)}</p>
      </header>
      <main id="main" ref={main} tabIndex={-1} className="kiosk-main"><Outlet /></main>
      {!mustChange && (
        <nav className="kiosk-bottom" aria-label="Tools">
          <div className="kiosk-group">
            <IconButton label="Back" icon={<IconBack />} variant="ghost" size="lg" isDisabled={!canGoBack} onClick={() => navigate(-1)} />
            <IconButton label="Home" icon={<IconHome />} variant="ghost" size="lg" onClick={() => navigate('/')} />
            <span className="kiosk-bell">
              <IconButton label={count ? 'Tasks with questions left: ' + count : 'No tasks with questions left'} icon={<IconBell />} variant="ghost" size="lg" onClick={() => navigate('/')} />
              {count > 0 && <span className="kiosk-count" aria-hidden="true">{count}</span>}
            </span>
          </div>
          <div className="kiosk-group">
            <IconButton label="Help" icon={<IconHelp />} variant="ghost" size="lg" onClick={() => navigate('/help')} />
            <IconButton label="Settings" icon={<IconGear />} variant="ghost" size="lg" onClick={() => setSettings(true)} />
            <IconButton label="Sign out" icon={<IconPower />} variant="ghost" size="lg" onClick={() => setConfirmOut(true)} />
          </div>
        </nav>
      )}

      {!mustChange && (
        <>
        <Drawer isOpen={menu} onOpenChange={setMenu} side="start" label="Sections" width={340}>
          <DrawerHeader title="Museum photo review" onOpenChange={setMenu} />
          <SideNav>
            {grouped(entries).map(g => (
              <SideNavSection key={g.section} title={g.title}>
                {g.items.map(e => (
                  <SideNavItem key={e.key} label={e.label} size="lg" isSelected={here(e)} href={e.to ? BASENAME + (e.to === '/' ? '/' : e.to) : e.legacy}
                    endContent={e.legacy ? <Badge label="Classic" /> : undefined}
                    onClick={ev => { ev.preventDefault(); open(e); }} />
                ))}
              </SideNavSection>
            ))}
          </SideNav>
        </Drawer>

        <Dialog isOpen={settings} onOpenChange={setSettings} width={440}>
          <DialogHeader title="Settings" onOpenChange={setSettings} />
          <div className="kiosk-dialog">
            <p className="kiosk-label">Colours</p>
            <SegmentedControl label="Colours" value={mode} layout="fill" size="lg" onChange={v => { if (isMode(v)) setMode(v); }}>
              {MODES.map(m => <SegmentedControlItem key={m.id} value={m.id} label={m.label} />)}
            </SegmentedControl>
            <p className="kiosk-label">Account</p>
            <p className="kiosk-soft">Signed in as {user?.display_name || user?.username}.</p>
            <Button label="Change password" variant="secondary" size="lg" onClick={() => { setSettings(false); navigate('/password'); }} />
          </div>
        </Dialog>

        <AlertDialog isOpen={confirmOut} onOpenChange={setConfirmOut} title="Sign out?" description="You will need your username and password to come back. Your answers are already saved."
          actionLabel="Sign out" actionVariant="primary" onAction={() => { setConfirmOut(false); void logout(); }} />
        </>
      )}
    </div>
  );
}
