import { useQuery } from '@tanstack/react-query';
import type { ApiClient } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import { useSession } from '../../shared/session';
import { Button, Notice } from '../../shared/ui';
import type { ClaimCoverageScope } from './claimCoverageContract';

const mainPart = 'word/document.xml';

interface Row {
  part: string;
  ordinal: number;
  preview: string;
  clipped: boolean;
}

export function ParagraphInspection({
  api,
  row,
  scope,
  onClose,
}: {
  api: ApiClient;
  row: Row;
  scope: ClaimCoverageScope;
  onClose: () => void;
}) {
  const { t } = useLocale();
  const session = useSession();
  const inspection = useQuery({
    queryKey: [
      'paragraph-inspection',
      session.epoch,
      scope.caseId,
      scope.briefId,
      scope.snapshot,
      scope.draftHash,
      row.ordinal,
    ],
    enabled: session.connected,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    queryFn: async ({ signal }) => {
      const base = `/v2/matters/${encodeURIComponent(scope.caseId)}/briefs/${encodeURIComponent(scope.briefId)}`;
      const path = `${base}/dossier/paragraphs/inspection?ordinal=${row.ordinal}&snapshot_hash=${encodeURIComponent(scope.snapshot)}`;
      const raw = await api.get(path, signal);
      if (typeof raw !== 'object' || raw === null)
        throw new Error('Invalid paragraph inspection');
      const value = raw as Record<string, unknown>;
      if (
        value.schema !== 'caseproof-paragraph-inspection-v1' ||
        value.case_id !== scope.caseId ||
        value.brief_id !== scope.briefId ||
        value.snapshot_hash !== scope.snapshot ||
        value.original_sha256 !== scope.draftHash ||
        value.part !== mainPart ||
        row.part !== mainPart ||
        value.ordinal !== row.ordinal ||
        value.review_recorded !== false ||
        typeof value.text !== 'string' ||
        !value.text.trim()
      ) {
        throw new Error('Paragraph scope mismatch');
      }
      const chars = Array.from(value.text);
      if (
        chars.length > 4096 ||
        chars.slice(0, 96).join('') !== row.preview ||
        chars.length > 96 !== row.clipped
      ) {
        throw new Error('Paragraph inspection does not match the roster');
      }
      return value.text;
    },
  });
  return (
    <div>
      <Button onClick={onClose}>{t('paragraphInspectionClose')}</Button>
      <p>{t('paragraphInspectionScope')}</p>
      {session.connected && inspection.isPending && (
        <p role="status">{t('claimCoverageLoading')}</p>
      )}
      {session.connected && inspection.isError && (
        <Notice>{t('paragraphInspectionUnavailable')}</Notice>
      )}
      {session.connected && inspection.isSuccess && (
        <blockquote>{inspection.data}</blockquote>
      )}
    </div>
  );
}
