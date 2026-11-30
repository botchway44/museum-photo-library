import {useEffect, useRef, useState} from 'react';
import {Outlet, useLocation, useNavigate} from 'react-router';
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Drawer, DrawerHeader} from '@astryxdesign/core/Drawer';
import {IconButton} from '@astryxdesign/core/IconButton';
import {SideNav, SideNavItem} from '@astryxdesign/core/SideNav';
import {Button} from '@astryxdesign/core/Button';
import {useAuth} from '../auth/AuthContext';
import {useShellData} from '../data/ShellData';
import {appHref, keyForPath, navEntries, type NavEntry} from '../logic/nav';
import {cards, tasksWithWork} from '../logic/home';
import {taskTitle} from '../logic/reviewLogic';
import {S} from '../strings';
import {Thumb} from '../media/Thumb';
import {OverlaysProvider, useOverlays} from './Overlays';
import type {SectionId} from '../theme';
import {IconBack, IconBell, IconGear, IconHelp, IconHome, IconMenu, IconLogout} from './icons';

export const BASENAME = '/app';

const TITLES: Record<string, string> = {'/': 'Home', '/help': 'Help', '/password': 'Change password', '/tasks': 'Tasks', browse: 'Browse', graph: 'Look-alike map', family: 'Family', annotate: 'Face labelling', team: 'Team', admin: 'Admin', photosearch: 'Find faces'};
export function titleFor(path: string): string {
  if (TITLES[path]) return TITLES[path];
  const m = /^\/review\/([a-z]+)/.exec(path);
  if (m) return taskTitle(m[1]);
  if (path.startsWith('/photo')) return 'Photograph';
  if (path.startsWith('/annotate')) return 'Face labelling';
  if (path.startsWith('/policy')) return 'Labelling rules';
  const k = keyForPath(path);
  return TITLES[k] ?? 'Museum photo review';
}

/** Which coloured part of the site a screen belongs to (theme/skin.css: --sec-*). Used for the top bar line, the menu and the bottom bar. */
export function sectionOf(path: string): SectionId {
  if (path === '/' || path === '') return 'home';
  if (/^\/(tasks|review|annotate|policy)/.test(path)) return 'review';
  if (/^\/(browse|photo|graph|findfaces)/.test(path)) return 'explore';
  if (/^\/(family|hierarchy|picturetree)/.test(path)) return 'family';
  if (/^\/(team|admin)/.test(path)) return 'admin';
  if (/^\/help/.test(path)) return 'help';
  return 'home';
}

export function Shell() {
  const {reload} = useShellData();
  return <OverlaysProvider onTourClosed={() => void reload()}><ShellBody /></OverlaysProvider>;
}

/** The name of the screen in the top bar. It is the page's one level-one heading, except on the screens that carry their own (Home, Help, Change password, not found). */
function ScreenTitle({children}: {children: string}) {
  const loc = useLocation();
  const own = ['/', '/help', '/password', '/policy'].includes(loc.pathname) || children === 'Museum photo review';
  return own ? <p className="kiosk-screen" aria-live="polite">{children}</p> : <h1 className="kiosk-screen" aria-live="polite">{children}</h1>;
}

function ShellBody() {
  const {user, mustChange, logout} = useAuth();
  const {overview, pkg} = useShellData();
  const loc = useLocation();
  const navigate = useNavigate();
  const [menu, setMenu] = useState(false);
  const [notices, setNotices] = useState(false);
  const overlays = useOverlays();
  const [settings, setSettings] = useState(false);
  const [confirmOut, setConfirmOut] = useState(false);
  const main = useRef<HTMLElement>(null);

  // a screen change moves focus to the screen (keyboard and screen-reader users start at the top of the new content)
  useEffect(() => { main.current?.focus({preventScroll: true}); }, [loc.pathname]);
  useEffect(() => { document.title = titleFor(loc.pathname) + ' - Museum photo review'; }, [loc.pathname]);

  const entries = navEntries(user?.role ?? 'reviewer', !!overview?.annotate, pkg?.features);
  // one flat list, no section headers: Home first, then the screens, Help last
  const menuItems: NavEntry[] = [{key: 'home', label: 'Home', section: 'review', to: '/'}, ...entries, {key: 'help', label: 'Help', section: 'review', to: '/help'}];
  const count = tasksWithWork(overview);
  const canGoBack = (window.history.state?.idx ?? 0) > 0;

  function open(e: NavEntry) {
    setMenu(false);
    navigate(e.to);
  }
  const here = (e: NavEntry) => e.key === keyForPath(loc.pathname);
  const waiting = cards(overview).filter(c => c.progress.remaining > 0);
  function openTask(href: string) {
    setNotices(false);
    const a = appHref(href);
    if (a.startsWith('/app/')) navigate(a.slice(4)); else window.location.assign(a);
  }

  return (
    <div className="kiosk" data-section={sectionOf(loc.pathname)}>
      <a className="kiosk-skip" href="#main" onClick={ev => { ev.preventDefault(); main.current?.focus(); }}>{S.shell.skip}</a>
      <aside className="kiosk-notice" aria-label={S.shell.privacyLabel}>{S.shell.privacy}</aside>
      <header className="kiosk-top">
        {!mustChange && <IconButton label="Menu" icon={<IconMenu />} variant="ghost" size="lg" onClick={() => setMenu(true)} />}
        <ScreenTitle>{titleFor(loc.pathname)}</ScreenTitle>
      </header>
      <main id="main" ref={main} tabIndex={-1} className="kiosk-main"><Outlet /></main>
      {!mustChange && (
        <nav className="kiosk-bottom" aria-label={S.shell.tools}>
          <div className="kiosk-group">
            <IconButton label="Back" icon={<IconBack />} variant="ghost" size="lg" isDisabled={!canGoBack} onClick={() => navigate(-1)} />
            <IconButton label="Home" icon={<IconHome />} variant="ghost" size="lg" className={'kiosk-tool' + (loc.pathname === '/' ? ' here' : '')} aria-current={loc.pathname === '/' ? 'page' : undefined} onClick={() => navigate('/')} />
          </div>
          <div className="kiosk-group">
            <span className="kiosk-bell">
              <IconButton label={count ? 'Tasks with questions left: ' + count : 'No tasks with questions left'} icon={<IconBell />} variant="ghost" size="lg" onClick={() => setNotices(true)} />
              {count > 0 && <span className="kiosk-count" key={count} aria-hidden="true">{count}</span>}
            </span>
            <IconButton label="Help" icon={<IconHelp />} variant="ghost" size="lg" className={'kiosk-tool' + (loc.pathname === '/help' ? ' here' : '')} aria-current={loc.pathname === '/help' ? 'page' : undefined} onClick={() => navigate('/help')} />
            <IconButton label="Settings" icon={<IconGear />} variant="ghost" size="lg" onClick={() => setSettings(true)} />
            <Button label="Sign out" icon={<IconLogout />} variant="ghost" size="lg" onClick={() => setConfirmOut(true)} />
          </div>
        </nav>
      )}

      {!mustChange && (
        <>
        <Drawer isOpen={menu} onOpenChange={setMenu} side="start" label={S.shell.sections} width={340} className="menu-drawer">
          <DrawerHeader title="Museum photo review" onOpenChange={setMenu} />
          <SideNav>
            {menuItems.map(e => (
              <SideNavItem key={e.key} label={e.label} size="lg" isSelected={e.key === 'home' ? loc.pathname === '/' : e.key === 'help' ? loc.pathname === '/help' : here(e)} href={BASENAME + e.to}
                onClick={ev => { ev.preventDefault(); open(e); }} />
            ))}
          </SideNav>
        </Drawer>

        <Drawer isOpen={notices} onOpenChange={setNotices} side="end" label={S.notices.title} width={380}>
          <DrawerHeader title={S.notices.title} onOpenChange={setNotices} />
          <div className="kiosk-dialog" id="notices">
            {waiting.length === 0 && <p className="kiosk-soft" id="notices-empty">{S.notices.nothing}</p>}
            {waiting.length > 0 && <p className="kiosk-label">{S.notices.waiting}</p>}
            {waiting.map(c => (
              <div className="kiosk-notice-row" key={c.id} data-task={c.id}>
                <span className="kiosk-notice-pic">{overview?.covers?.[c.id]
                  ? <Thumb id={overview.covers[c.id].id} alt={S.home.coverAlt} width={96} height={72} pos={overview.covers[c.id].focus ? overview.covers[c.id].focus!.x + '% ' + overview.covers[c.id].focus!.y + '%' : undefined} />
                  : null}</span>
                <p><b>{c.title}</b><br /><span className="kiosk-soft">{S.notices.count(c.progress.remaining)}</span></p>
                <Button label={S.notices.open} variant="primary" size="lg" aria-label={S.notices.open + ': ' + c.title} onClick={() => openTask(c.href)} />
              </div>
            ))}
          </div>
        </Drawer>

        <Dialog isOpen={settings} onOpenChange={setSettings} width={440}>
          <DialogHeader title="Settings" onOpenChange={setSettings} />
          <div className="kiosk-dialog">
            <p className="kiosk-label">Account</p>
            <p className="kiosk-soft">Signed in as {user?.display_name || user?.username}.</p>
            <Button label="Change password" variant="secondary" size="lg" onClick={() => { setSettings(false); navigate('/password'); }} />
            <Button label="Show the quick tour" id="nav-tour" variant="secondary" size="lg" onClick={() => { setSettings(false); overlays.openTour(); }} />
            <Button label="Keyboard shortcuts (?)" id="nav-keys" variant="secondary" size="lg" onClick={() => { setSettings(false); overlays.openShortcuts(); }} />
          </div>
        </Dialog>

        <AlertDialog isOpen={confirmOut} onOpenChange={setConfirmOut} title="Sign out?" description="You will need your username and password to come back. Your answers are already saved."
          actionLabel="Sign out" actionVariant="primary" onAction={() => { setConfirmOut(false); void logout(); }} />
        </>
      )}
    </div>
  );
}
