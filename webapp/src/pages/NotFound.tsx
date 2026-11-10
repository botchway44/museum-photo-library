import {Button} from '@astryxdesign/core/Button';

export function NotFound() {
  return (
    <div className="kiosk-center">
      <h1 className="kiosk-title">This screen does not exist</h1>
      <p>The address may be old. Go back to the home screen to find what you need.</p>
      <Button label="Go to Home" href="/app/" variant="primary" size="lg" />
    </div>
  );
}
