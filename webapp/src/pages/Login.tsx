import {useState, type FormEvent} from 'react';
import {useLocation, useNavigate} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {TextInput} from '@astryxdesign/core/TextInput';
import {ApiError} from '../api/client';
import {isClassicPath, nextTarget, useAuth} from '../auth/AuthContext';

export function messageForLogin(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 401) return 'Username or password is not correct.';
    if (e.status === 429) return e.message;
    if (e.status === 0) return 'Cannot reach the server. Check your connection and try again.';
    return e.message || 'Sign-in failed.';
  }
  return 'Sign-in failed.';
}

/** Two-column sign-in: the form on the left, plain instructions on the right. The password is read once, sent in the POST body and cleared. */
export function Login() {
  const {login} = useAuth();
  const navigate = useNavigate();
  const loc = useLocation();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (busy) return;
    const u = username.trim();
    setError('');
    if (!u || !password) { setError('Please enter your username and password.'); return; }
    setBusy(true);
    try {
      const r = await login(u, password);
      setPassword('');
      const next = nextTarget(loc.search);
      if (r.mustChange) navigate('/password' + (next !== '/' ? '?next=' + encodeURIComponent(next) : ''), {replace: true});
      else if (isClassicPath(next)) window.location.assign(next);
      else navigate(next, {replace: true});
    } catch (e) {
      setPassword('');
      setError(messageForLogin(e));
      setBusy(false);
    }
  }

  return (
    <div className="kiosk kiosk-split">
      <div className="kiosk-notice" role="note">Private museum collection - do not share outside the team.</div>
      <main id="main" tabIndex={-1} className="kiosk-main kiosk-two">
        <section className="kiosk-pane" aria-labelledby="login-h">
          <h1 id="login-h" className="kiosk-title-sm">Museum photo review</h1>
          <form className="kiosk-form" onSubmit={submit} noValidate>
            <TextInput label="Username" value={username} onChange={setUsername} autoComplete="username" autoCapitalize="none" hasSpellCheck={false} hasAutoCorrect={false} size="lg" hasAutoFocus />
            <TextInput label="Password" type="password" value={password} onChange={setPassword} autoComplete="current-password" size="lg" />
            <p className="kiosk-error" role="alert">{error}</p>
            <Button label={busy ? 'Signing in…' : 'Sign in'} type="submit" variant="primary" size="lg" isDisabled={busy} />
          </form>
        </section>
        <aside className="kiosk-pane kiosk-pane-info" aria-labelledby="login-info">
          <h2 id="login-info" className="kiosk-subtitle">How to sign in</h2>
          <ol className="kiosk-steps">
            <li>Type the username and password your project lead gave you.</li>
            <li>The first time, you will be asked to choose a new password of your own.</li>
            <li>Pick a task on the home screen. Your answers are saved as you go.</li>
          </ol>
          <p className="kiosk-soft">Accounts cannot be created on this screen. If you are locked out, ask the person who gave you your login.</p>
        </aside>
      </main>
    </div>
  );
}
