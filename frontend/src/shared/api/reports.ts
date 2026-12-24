import validate from './reports-generated-validator';
import { ContractError } from './contracts';

export const REPORT_CURSOR_RE =
  /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z_[0-9a-f]{64}$/;

const ISO_MICROS_RE =
  /^([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]{1,6}))?(Z|([+-])([0-9]{2}):([0-9]{2}))$/;

export function parseIsoMicros(value: string): bigint {
  const match = ISO_MICROS_RE.exec(value);
  if (!match) throw new ContractError();
  const [, yr, mo, dy, hr, mi, sc, frac = '', tz, sign, tzh = '0', tzm = '0'] =
    match;
  const year = Number(yr);
  const month = Number(mo);
  const day = Number(dy);
  const hour = Number(hr);
  const minute = Number(mi);
  const second = Number(sc);
  const baseMs = Date.UTC(year, month - 1, day, hour, minute, second);
  const check = new Date(baseMs);
  if (
    !Number.isFinite(baseMs) ||
    check.getUTCFullYear() !== year ||
    check.getUTCMonth() !== month - 1 ||
    check.getUTCDate() !== day ||
    check.getUTCHours() !== hour ||
    check.getUTCMinutes() !== minute ||
    check.getUTCSeconds() !== second
  ) {
    throw new ContractError();
  }
  let offsetMs = 0;
  if (tz !== 'Z') {
    const oh = Number(tzh);
    const om = Number(tzm);
    if (oh > 23 || om > 59) throw new ContractError();
    const delta = (oh * 60 + om) * 60_000;
    offsetMs = sign === '+' ? -delta : delta;
  }
  const micros = BigInt(frac.padEnd(6, '0'));
  return BigInt(baseMs + offsetMs) * 1000n + micros;
}

function parseCursor(value: string): { ts: bigint; hash: string } {
  if (!REPORT_CURSOR_RE.test(value)) throw new ContractError();
  const idx = value.indexOf('_');
  return {
    ts: parseIsoMicros(value.slice(0, idx)),
    hash: value.slice(idx + 1),
  };
}

function isBeforeOrEqual(
  a: { ts: bigint; hash: string },
  b: { ts: bigint; hash: string },
): boolean {
  return a.ts < b.ts || (a.ts === b.ts && a.hash <= b.hash);
}

export function parseReports(
  value: unknown,
  caseId: string,
  after: string | null,
) {
  if (!validate(value) || value.case_id !== caseId) throw new ContractError();
  const afterKey = after === null ? null : parseCursor(after);
  const keys = value.reports.map((r) => ({
    ts: parseIsoMicros(r.created_at),
    hash: r.snapshot_hash,
  }));
  const hashes = keys.map((k) => k.hash);
  if (
    new Set(hashes).size !== hashes.length ||
    keys.some((k, i) => {
      if (afterKey !== null && !isBeforeOrEqual(k, afterKey)) return true;
      if (afterKey !== null && k.ts === afterKey.ts && k.hash === afterKey.hash)
        return true;
      if (i > 0) {
        const prev = keys[i - 1]!;
        if (k.ts > prev.ts || (k.ts === prev.ts && k.hash >= prev.hash)) {
          return true;
        }
      }
      return false;
    })
  ) {
    throw new ContractError();
  }
  if (value.next_cursor !== null) {
    if (keys.length !== 20) throw new ContractError();
    const cursorKey = parseCursor(value.next_cursor);
    const last = keys[keys.length - 1]!;
    if (cursorKey.ts !== last.ts || cursorKey.hash !== last.hash) {
      throw new ContractError();
    }
  }
  return value;
}
