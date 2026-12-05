import type { SourceKind } from '@/services/socialhub/research';

/**
 * Client-side mirror of E02-S01 rule 4, so most mistakes are caught before the request.
 * The server stays the authority.
 */
export function normalizeSourceValue(kind: SourceKind, raw: string): string {
  const trimmed = (raw ?? '').trim();
  if (kind === 'web_search') return trimmed.replace(/\s+/g, ' ');
  if (kind === 'instagram_hashtag')
    return trimmed.replace(/^#/, '').trim().toLowerCase();
  if (kind === 'instagram_account') {
    const value = trimmed.replace(/^@/, '').trim();
    try {
      const url = new URL(value);
      if (
        (url.hostname.toLowerCase() === 'instagram.com' ||
          url.hostname.toLowerCase() === 'www.instagram.com') &&
        url.pathname.split('/').filter(Boolean).length === 1
      ) {
        return url.pathname.split('/').filter(Boolean)[0].toLowerCase();
      }
    } catch {
      // Plain usernames are the normal input.
    }
    return value.toLowerCase();
  }
  const match = /^([a-z][a-z0-9+.-]*):\/\/([^/?#]*)(.*)$/i.exec(trimmed);
  if (!match) return trimmed;
  return `${match[1].toLowerCase()}://${match[2].toLowerCase()}${match[3]}`;
}

function isIpLiteral(host: string): boolean {
  if (/^\d{1,3}(\.\d{1,3}){3}$/.test(host)) return true;
  return host.startsWith('[') || host.includes(':');
}

/** Returns an error message, or null when the value is acceptable. */
export function validateSourceValue(
  kind: SourceKind,
  raw: string,
): string | null {
  const value = normalizeSourceValue(kind, raw);
  if (!value) {
    if (kind === 'web_search') return 'Enter a search query.';
    if (kind === 'rss') return 'Enter a feed address.';
    if (kind === 'instagram_hashtag') return 'Enter a hashtag.';
    return 'Enter an Instagram username.';
  }
  if (kind === 'web_search') {
    if (value.length < 3) return 'Use at least 3 characters.';
    if (value.length > 200) return 'Use at most 200 characters.';
    return null;
  }
  if (kind === 'instagram_hashtag') {
    if (!/^[\p{L}\p{N}_]{1,30}$/u.test(value))
      return 'Use up to 30 letters, numbers, or underscores.';
    return null;
  }
  if (kind === 'instagram_account') {
    if (!/^[a-z0-9._]{1,30}$/.test(value) || value.startsWith('.') || value.endsWith('.'))
      return 'Enter a valid Instagram username.';
    return null;
  }
  if (value.length > 500) return 'Use at most 500 characters.';
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return 'Enter a full address starting with http:// or https://.';
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    return 'Enter a full address starting with http:// or https://.';
  }
  const host = url.hostname.toLowerCase();
  if (!host) return 'Enter a full address starting with http:// or https://.';
  if (host === 'localhost' || isIpLiteral(host)) {
    return 'Use a public web address, not an IP address or localhost.';
  }
  return null;
}

/** Display form used when the label is left empty: the query or the feed's host. */
export function defaultSourceLabel(kind: SourceKind, raw: string): string {
  const value = normalizeSourceValue(kind, raw);
  if (kind === 'web_search') return value;
  if (kind === 'instagram_hashtag') return '#' + value;
  if (kind === 'instagram_account') return '@' + value;
  try {
    return new URL(value).hostname;
  } catch {
    return value;
  }
}
