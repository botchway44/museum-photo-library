import {forwardRef, type AnchorHTMLAttributes} from 'react';
import {Link} from 'react-router';

export const BASENAME = '/app';

/** Astryx links and link-buttons render through this: a path inside this app uses the router (no page load), anything else is a plain link
 *  (the classic pages, opened in the same tab). */
export const AppLink = forwardRef<HTMLAnchorElement, AnchorHTMLAttributes<HTMLAnchorElement> & {href?: string; to?: unknown}>(function AppLink({href, children, to: _to, ...rest}: AnchorHTMLAttributes<HTMLAnchorElement> & {href?: string; to?: unknown}, ref) {
  if (href && (href === BASENAME || href.startsWith(BASENAME + '/'))) {
    const to = href.slice(BASENAME.length) || '/';
    return <Link ref={ref} to={to} {...rest}>{children}</Link>;
  }
  return <a ref={ref} href={href} {...rest}>{children}</a>;
});
