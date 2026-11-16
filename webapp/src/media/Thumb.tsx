import {useEffect, useRef, useState} from 'react';
import {watchVisible} from './motion';
import {S} from '../strings';

export type MediaKind = 'thumb' | 'crop' | 'display';
/** Authenticated media endpoint (private cache policy is the server's). Never builds a URL for anything but an opaque id. */
export const mediaUrl = (kind: MediaKind, key: string): string => '/media/' + encodeURIComponent(kind) + '/' + encodeURIComponent(String(key));

/**
 * One picture from /media/*: lazy loaded, width and height always set (the layout never jumps), a calm placeholder while it loads and
 * when it fails. `alt` describes the picture, never claims an identity.
 */
export function Thumb({kind = 'thumb', id, alt, width, height, className = '', fit = 'cover', eager, pos}: {kind?: MediaKind; id: string; alt: string; width: number; height: number; className?: string; fit?: 'cover' | 'contain'; eager?: boolean; pos?: string}) {
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading');
  const box = useRef<HTMLSpanElement>(null);
  useEffect(() => watchVisible(box.current), []);
  return (
    <span ref={box} className={'thumb thumb-' + state + ' ' + className} data-media={kind} style={{aspectRatio: width + ' / ' + height}}>
      {state !== 'error' && (
        <img src={mediaUrl(kind, id)} alt={alt} width={width} height={height} loading={eager ? 'eager' : 'lazy'} decoding="async" draggable={false}
          className={'thumb-img thumb-' + fit} style={pos ? {objectPosition: pos} : undefined} onLoad={() => setState('ok')} onError={() => setState('error')} />
      )}
      {state !== 'ok' && <span className="thumb-ph" role={state === 'error' ? 'img' : undefined} aria-label={state === 'error' ? S.common.notAvailable : undefined}>{state === 'error' ? S.common.notAvailable : ''}</span>}
    </span>
  );
}
