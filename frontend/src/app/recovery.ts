/** Memory-only, read-only return navigation. Never retain arbitrary URL values. */
export function recoveryDestination(
  pathname: string,
  search: string,
): string | null {
  const uuid =
    '[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}';
  const sha256 = /^[0-9a-f]{64}$/;
  const uuidExact = new RegExp(`^${uuid}$`, 'i');
  const matter = new RegExp(`^/matters/${uuid}$`, 'i');
  const matterReadOnly = new RegExp(
    `^/matters/${uuid}/(sources|inventory)$`,
    'i',
  );
  const exportsRoute = new RegExp(`^/matters/${uuid}/exports$`, 'i');
  const report = new RegExp(`^/matters/${uuid}/briefs/${uuid}$`, 'i');
  const legal = new RegExp(`^/matters/${uuid}/briefs/${uuid}/legal$`, 'i');

  if (matter.test(pathname) || matterReadOnly.test(pathname)) return pathname;

  const params = new URLSearchParams(search);
  const snapshot = params.get('snapshot');
  if (exportsRoute.test(pathname)) {
    const brief = params.get('brief');
    if (
      !brief ||
      !uuidExact.test(brief) ||
      !snapshot ||
      !sha256.test(snapshot)
    ) {
      return null;
    }
    return `${pathname}?brief=${brief}&snapshot=${snapshot}`;
  }
  if (legal.test(pathname)) {
    if (!snapshot) return pathname;
    if (!sha256.test(snapshot)) return null;
    return `${pathname}?snapshot=${snapshot}`;
  }
  if (!report.test(pathname)) return null;
  if (!snapshot || !sha256.test(snapshot)) return null;
  // Selection, arbitrary query parameters and all form values are discarded.
  return `${pathname}?snapshot=${snapshot}`;
}
