import { Link } from 'react-router';
import { useLocale } from '../shared/i18n';
import { IconFolder } from '../shared/ui';

const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

/** Global catalogue access; matter routes are navigated only by MatterJourney. */
export function PrimaryNavigation({
  pathname,
}: {
  pathname: string;
  search: string;
}) {
  const { t } = useLocale();
  const segments = pathname.split('/').filter(Boolean);
  if (segments[0] === 'matters' && uuid.test(segments[1] ?? '')) return null;
  return (
    <nav
      className="app-primary-nav"
      aria-label={t('primaryWorkspaceNavigation')}
    >
      <Link to="/" aria-current={pathname === '/' ? 'page' : undefined}>
        <IconFolder size={15} />
        <span>{t('navMatter')}</span>
      </Link>
    </nav>
  );
}
