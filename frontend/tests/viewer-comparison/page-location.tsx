/**
 * Unauthenticated fixture view: renders the cited-page section with the exact payload the
 * API now returns for the fictional FR dossier. No session, no API, no data of any kind.
 */
import { createRoot } from 'react-dom/client';
import { LocaleProvider } from '../../src/shared/i18n';
import { ExhibitPageLocation } from '../../src/features/verification/ExhibitPageLocation';

const FIXTURE = [
  {
    reference: 'Pièce 1',
    cited_page: 1,
    actual_page: 2,
    reason: 'exhibit_quotation_absent_on_cited_pdf_page_located_on_other_page',
    location_only: true,
    is_pass: false,
  },
  {
    reference: 'Pièce 2',
    cited_page: 1,
    actual_page: null,
    reason: 'exhibit_quotation_not_found_in_exhibit_text_check_impossible',
    location_only: true,
    is_pass: false,
  },
];

createRoot(document.getElementById('root')!).render(
  <LocaleProvider initial="fr">
    <ExhibitPageLocation value={FIXTURE} />
  </LocaleProvider>,
);
