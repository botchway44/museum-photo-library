import {useState, type FormEvent} from 'react';
import {useLocation, useNavigate} from 'react-router';
import {Button} from '@astryxdesign/core/Button';
import {TextInput} from '@astryxdesign/core/TextInput';
import {ApiError} from '../api/client';
import {isClassicPath, nextTarget, useAuth} from '../auth/AuthContext';

export const MIN_LEN = 12;

/** Same checks, same wording as the classic password page. Returns the first problem, or ''. */
export function checkNewPassword(oldPw: string, n1: string, n2: string): string {
  if (!oldPw) return 'Enter your current password.';
  if (n1.length < MIN_LEN) return 'The new password must have at least ' + MIN_LEN + ' characters.';
  if (n1 !== n2) return 'The two new passwords are not the same.';
  if (n1 === oldPw) return 'The new password must be different from the current one.';
  return '';
}

export function ChangePassword() {
  const {changePassword, mustChange} = useAuth();
  const navigate = useNavigate();
  const loc = useLocation();
  const [oldPw, setOld] = useState('');
  const [n1, setN1] = useState('');
  const [n2, setN2] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(ev: FormEvent) {
    ev.preventDefault();
    if (busy) return;
    const problem = checkNewPassword(oldPw, n1, n2);
    setError(problem);
    if (problem) return;
    setBusy(true);
    try {
      await changePassword(oldPw, n1);
      setOld(''); setN1(''); setN2('');
      const next = nextTarget(loc.search);
      if (isClassicPath(next)) window.location.assign(next); else navigate(next, {replace: true});
    } catch (e) {
      setOld(''); setN1(''); setN2('');
      setError(e instanceof ApiError && e.status === 0 ? 'Cannot reach the server. Try again.' : e instanceof Error ? e.message || 'Password not changed.' : 'Password not changed.');
      setBusy(false);
    }
  }

  return (
    <div className="kiosk-two">
      <section className="kiosk-pane" aria-labelledby="pw-h">
        <h1 id="pw-h" className="kiosk-title-sm">Change password</h1>
        {mustChange && <p className="kiosk-callout" id="forced">Before you start, please choose a password of your own.</p>}
        <form className="kiosk-form" onSubmit={submit} noValidate>
          <TextInput label="Current password" type="password" value={oldPw} onChange={setOld} autoComplete="current-password" size="lg" />
          <TextInput label="New password" type="password" value={n1} onChange={setN1} autoComplete="new-password" size="lg" description={'At least ' + MIN_LEN + ' characters.'} />
          <TextInput label="New password again" type="password" value={n2} onChange={setN2} autoComplete="new-password" size="lg" />
          <p className="kiosk-error" role="alert">{error}</p>
          <div className="kiosk-actions">
            <Button label={busy ? 'Saving…' : 'Change password'} type="submit" variant="primary" size="lg" isDisabled={busy} />
            {!mustChange && <Button label="Cancel" variant="secondary" size="lg" onClick={() => navigate(-1)} />}
          </div>
        </form>
      </section>
      <aside className="kiosk-pane kiosk-pane-info" aria-labelledby="pw-info">
        <h2 id="pw-info" className="kiosk-subtitle">A good password</h2>
        <ul className="kiosk-steps">
          <li>Use at least {MIN_LEN} characters. A few unrelated words work well.</li>
          <li>Do not use your name or username.</li>
          <li>Do not share it. Changing it signs you out on other devices.</li>
        </ul>
      </aside>
    </div>
  );
}
