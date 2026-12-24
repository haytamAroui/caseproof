import { useState } from 'react';

export const exportCopy = {
  en: {
    selected: 'Selected release',
    frozenRevision: 'Frozen revision',
    noAck: 'Historical release: no explicit release acknowledgement recorded.',
    partial: 'Partial review — incomplete',
    complete: 'All detected findings reviewed',
    partialAck: 'Partial release explicitly acknowledged',
    noPartialAck: 'Partial acknowledgement not recorded',
    legacy:
      'Legacy frozen release. Review completeness was not recorded; do not infer a complete review.',
    noLegalSupport:
      'Machine checks do not establish legal support or approve filing. Unchecked and OCR-unreliable regions remain unresolved.',
    coverageUnknown: 'Word coverage is incomplete or unmeasured.',
    notQes:
      'Not a qualified electronic signature, lawyer approval or constat d’huissier.',
    frozenLimits: 'All frozen scope limitations',
    integrity: 'Integrity details and full hashes',
    annotatedDocx: 'Annotated DOCX',
    snapshotHash: 'Snapshot SHA-256',
    manifestHash: 'Manifest SHA-256',
    copy: 'Copy hash',
    copied: 'Hash copied',
    bytes: 'bytes',
    filterSources: 'Filter manifest sources',
    filterPlaceholder: 'Filter role, version or SHA-256…',
    otherRelease: 'Choose another frozen release',
    previous: 'Previous releases',
    next: 'Next releases',
  },
  fr: {
    selected: 'Version sélectionnée',
    frozenRevision: 'Révision figée',
    noAck:
      'Export historique : aucune autorisation de diffusion explicite enregistrée.',
    partial: 'Revue partielle — incomplète',
    complete: 'Tous les constats détectés ont été examinés',
    partialAck: 'Périmètre partiel expressément accepté',
    noPartialAck: 'Acceptation du périmètre partiel non enregistrée',
    legacy:
      'Export historique. Le périmètre de revue n’a pas été enregistré ; ne pas en déduire une revue complète.',
    noLegalSupport:
      'Les contrôles automatiques ne prouvent pas le bien-fondé juridique et n’autorisent pas le dépôt. Les zones non contrôlées ou OCR non fiables restent non résolues.',
    coverageUnknown: 'Couverture Word incomplète ou non mesurée.',
    notQes:
      'Ni signature électronique qualifiée, ni approbation par un avocat, ni constat d’huissier.',
    frozenLimits: 'Toutes les limites figées du périmètre',
    integrity: 'Intégrité et empreintes complètes',
    annotatedDocx: 'DOCX annoté',
    snapshotHash: 'Empreinte SHA-256 de la révision',
    manifestHash: 'Empreinte SHA-256 du manifeste',
    copy: 'Copier l’empreinte',
    copied: 'Empreinte copiée',
    bytes: 'octets',
    filterSources: 'Filtrer les sources du manifeste',
    filterPlaceholder: 'Filtrer par rôle, version ou SHA-256…',
    otherRelease: 'Choisir une autre version figée',
    previous: 'Versions précédentes',
    next: 'Versions suivantes',
  },
  nl: {
    selected: 'Geselecteerde versie',
    frozenRevision: 'Bevroren revisie',
    noAck:
      'Historische export: geen uitdrukkelijke vrijgavebevestiging geregistreerd.',
    partial: 'Gedeeltelijke beoordeling — onvolledig',
    complete: 'Alle gedetecteerde vaststellingen beoordeeld',
    partialAck: 'Gedeeltelijke vrijgave uitdrukkelijk bevestigd',
    noPartialAck: 'Geen gedeeltelijke bevestiging geregistreerd',
    legacy:
      'Historische export. De volledigheid van de beoordeling werd niet geregistreerd; leid hieruit geen volledige beoordeling af.',
    noLegalSupport:
      'Automatische controles bewijzen geen juridische onderbouwing en keuren geen indiening goed. Ongecontroleerde of onbetrouwbare OCR-zones blijven onopgelost.',
    coverageUnknown: 'Word-dekking onvolledig of niet gemeten.',
    notQes:
      'Geen gekwalificeerde elektronische handtekening, goedkeuring door een advocaat of gerechtsdeurwaardersvaststelling.',
    frozenLimits: 'Alle bevroren beperkingen van het bereik',
    integrity: 'Integriteitsdetails en volledige hashes',
    annotatedDocx: 'Geannoteerde DOCX',
    snapshotHash: 'SHA-256 van revisie',
    manifestHash: 'SHA-256 van manifest',
    copy: 'Hash kopiëren',
    copied: 'Hash gekopieerd',
    bytes: 'bytes',
    filterSources: 'Manifestbronnen filteren',
    filterPlaceholder: 'Filter op rol, versie of SHA-256…',
    otherRelease: 'Kies een andere bevroren versie',
    previous: 'Vorige versies',
    next: 'Volgende versies',
  },
} as const;

export function CopyableHash({
  label,
  value,
  copyLabel,
  copiedLabel,
}: {
  label: string;
  value: string;
  copyLabel: string;
  copiedLabel: string;
}) {
  const [copied, setCopied] = useState(false);
  const [failed, setFailed] = useState(false);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      setFailed(false);
    } catch {
      // Read-only selectable full value remains available offline/without clipboard permission.
      setFailed(true);
      setCopied(false);
    }
  }
  return (
    <div className="export-hash-field">
      <label>
        {label}
        <input
          readOnly
          value={value}
          onFocus={(event) => event.target.select()}
        />
      </label>
      <button
        className="button button-secondary"
        type="button"
        onClick={() => void copy()}
        aria-label={copyLabel + ': ' + label}
      >
        {copied ? copiedLabel : copyLabel}
      </button>
      <span role="status">{failed ? value : ''}</span>
    </div>
  );
}
