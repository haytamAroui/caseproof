import { createContext, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';

export type Locale = 'fr' | 'nl' | 'en';
export type ResultCategory =
  'correspondance' | 'ecart' | 'impossible' | 'appreciation';

const SUPPORTED: readonly Locale[] = ['fr', 'nl', 'en'];

export function detectInitialLocale(
  search: string = typeof window !== 'undefined' ? window.location.search : '',
  browserLang: string = typeof navigator !== 'undefined'
    ? navigator.language
    : 'en',
): Locale {
  const param = new URLSearchParams(search).get('lang')?.toLowerCase();
  if (param === 'fr' || param === 'nl' || param === 'en') return param;
  const base = browserLang.toLowerCase().split('-')[0];
  if (base === 'fr') return 'fr';
  if (base === 'nl') return 'nl';
  return 'en';
}

const MESSAGES: Record<Locale, Record<string, string>> = {
  en: {
    resizeFindingsQueue: 'Resize findings queue',
    resizeDraftSourcePanels: 'Resize draft and source panels',
    svAria: 'Preserved PDF inspection',
    svOpening: 'Opening the authorized source…',
    svRefPageSpaces: 'Reference page spaces',
    svMapConflict: 'Conflicting mapping',
    svMapUnmapped: 'Unmapped',
    svOcrUnreliable:
      'OCR is unreliable for this reference. Inspect the preserved pixels; extracted text does not resolve that uncertainty.',
    svRepresentationConflict:
      'The source representations conflict. Inspect the preserved pixels alongside the literal text; finding states remain unchanged.',
    svBrowsePage: 'Browsing another PDF page. The reference targets PDF page',
    svBrowsePageEnd:
      'printed and bundle labels above describe that reference target.',
    svLegacy: 'Legacy and unsupported raster regions are not guessed.',
    svLegacyEnd:
      'region(s) in this report have unassessed provenance. Overlay outlines are navigation aids, not an assessment or a human decision.',
    svRasterOutline: 'source-bound raster outline(s) aligned on this page.',
    svModes: 'Source inspection modes',
    svOriginalPixels: 'Original pixels',
    svHideOcrWords: 'Hide OCR word positions',
    svShowOcrWords: 'Show OCR word positions',
    svOcrWordsAria: 'OCR words on this page',
    svOcrScope:
      'Derived OCR words and numbered positions are navigation aids, not proof of accuracy or support. Only available valid positions are shown; omissions do not establish complete OCR. Compare them with the preserved pixels.',
    svOcrPositionMissing:
      'Some OCR positions cannot be aligned with this PDF page and are not displayed.',
    svPageControls: 'Source page controls',
    svSearchOccurrences:
      'derived text locations in this page. All occurrences are retained; none is a verified match.',
    svExploreOnly:
      'Page 1 is an exploration starting point, not a mapped reference.',
    svScroll: 'Scrollable source page',
    svPixelsAria: 'Preserved PDF page pixels',
    svCanvasFallback:
      'Use extracted text below or inspect the original document.',
    svDerivedText:
      'Extracted text — derived, not an OCR or fidelity assessment',
    svNoText:
      'No selectable text was extracted. This does not establish OCR coverage or verification.',
    svGeometry: 'Page geometry and provenance',
    svRenderTimeout:
      'Page rendering exceeded its time budget. Reopen this source to retry.',
    svRenderFailed:
      'This page could not be rendered. Reduce zoom or select another page.',
    covOriginalOpening: 'Opening the authorized original.',
    covOriginalRenderedLead: 'Original PDF page',
    covOriginalRenderedEnd:
      'rendered. This is coverage navigation, not a mapped reference or review.',
    covOriginalUnavailable:
      'This preserved source page could not be opened or authorized.',
    covOriginalAria: 'Coverage original source',
    covOriginalPdfTitle: 'Preserved original: PDF page',
    covOriginalClose: 'Close coverage original',
    covOriginalScroll: 'Scrollable coverage source page',
    covOriginalCanvas: 'Preserved original PDF page',
    covDocxChecking: 'Checking access and original bytes.',
    covDocxDownloadStarted:
      'Download started. The saved file is outside the application session.',
    covDocxDownloadUnavailable:
      'The preserved original is unavailable or access has changed.',
    covDownloadDocx: 'Download preserved original DOCX',
    guardUnsupported:
      'Unsupported guarded-term assessment. Review the original.',
    guardAria: 'Deterministic paraphrase review warnings',
    guardTitle: 'Guarded-term review — human assessment required',
    guardScope:
      'No automated claim verification. These lexical signals are warnings, never contradictions, support findings, or authenticated PDF locations.',
    guardPhysicalPage: 'physical PDF page',
    guardNoPinpoint: 'pinpoint unavailable',
    guardHumanScope: 'Human support: not assessed by this guard',
    guardTermsAria: 'Guarded terms requiring attention',
    guardTermMissing:
      'not found in the nearby derived passage; inspect original pixels and adjacent paragraphs',
    guardUnreliable:
      'Guarded terms could not be compared reliably. Inspect the original page and adjoining evidence.',
    guardNoDiscrepancy:
      'No lexical discrepancy identified. This does not establish semantic support.',
    guardUnassessed: 'Unassessed guarded terms from the draft',
    guardInspectAria: 'Guarded terms requiring original source inspection',
    guardDraftOnly:
      'These terms were extracted only from the draft, not confirmed absent from any original exhibit.',
    guardLimits: 'Review limitations',
    guardAdjacentContext: 'Read adjacent derived source context',
    guardDerivedOnly:
      'Derived page text for navigation only. The original PDF remains authoritative for inspection.',
    sourceEvidenceWidth: 'Source evidence panel width',
    preferredSourceWidth: 'Preferred source panel width',
    covDetected: 'Detected references',
    covChecked: 'Checked identity and pinpoint',
    covUnresolved: 'Unresolved',
    covUnsupported: 'Unsupported notation',
    covRegions: 'Unprocessed DOCX regions',
    covInvPending: 'Pending inventory exceptions',
    covKnownSource: 'Known source pages',
    covTotalSource: 'Total source pages',
    covOcrPages: 'Pages processed by OCR worker',
    covFailedPages: 'Pages failed or not processed',
    covVisualPages: 'Visual pages completed',
    covVisualUnassessed: 'Visual findings not assessed',
    covTitle: 'Coverage and exclusions',
    covDenominator:
      'These denominators describe assessed scope, not legal support or full reference recall.',
    covNotSupplied: 'Not supplied',
    covRecall:
      'Reference detection recall has not been measured; an absence of references cannot mean all claims were checked.',
    covPartialDocx:
      'DOCX text coverage is partial or unknown. Unsupported regions may contain additional assertions.',
    covDocxRegionTitle: 'DOCX region coverage',
    covRegionUnknown: 'Region coverage is unavailable or unknown.',
    covRegionInvalid: 'Some region entries could not be displayed safely.',
    covRegionLimited: 'Only the first 1,000 region entries are shown.',
    covRegionEmpty:
      'No region entries are available. This does not prove complete coverage.',
    covRegionAria: 'DOCX coverage regions',
    covOpenRefRegion: 'Open detected reference in this region',
    covNoRegionRef:
      'No detected reference is available for navigation in this region.',
    covRegionScope:
      'Text extraction, visual inspection and editability are separate; a listed region is not a verified finding.',
    covNoDocx: 'Preserved original DOCX access is unavailable for this report.',
    covSourceProcessing: 'Source-page processing',
    covPageUnknown:
      'The total source-page count is unavailable, unknown or inconsistent.',
    covPageInvalid: 'Some page entries could not be displayed safely.',
    covPageLimited: 'Only the first 1,000 page entries are shown.',
    covPageEmpty: 'No source-page entries are available.',
    covPageAria: 'Source-page processing ledger',
    covOpenRefPage: 'Open reference on this source page',
    covNoPageRef: 'No mapped reference is available for this source page.',
    covPageUnavailable:
      'Preserved PDF page access is unavailable for this entry.',
    covProcessingScope:
      'Page processing is not proof of source identity, fidelity or human support.',
    covMachineRecord: 'Machine-readable coverage record',
    covState: 'Status',
    covReason: 'Reason',
    covSourceVersion: 'Source version',
    covPdfPage: 'PDF page',
    covProcessing: 'Processing',
    covOpenPdf: 'Open preserved PDF page',
    quoteHideHighlights: 'Hide exact text highlights',
    quoteShowHighlights: 'Highlight exact text occurrences',
    quoteHighlightScope:
      'exact occurrences in the supplied derived text. Highlights are text navigation only, not verified source locations.',
    quoteDerivedScope:
      'Derived page text; it may contain OCR errors and does not identify a verified crop.',
    quotePartial: 'The supplied text may be incomplete.',
    primaryWorkspaceNavigation: 'Primary workspace',
    matterWorkflowNavigation: 'Matter workflow',
    sessionRecoveryLabel: 'Session recovery',
    sessionRecoveryNotice:
      'Your previous session ended. Private views were cleared. You can reopen the previous location with a fresh access check.',
    sessionRecoveryOpen: 'Reopen previous location',
    sessionRecoveryDismiss: 'Dismiss recovery',
    visualReviewUnavailable:
      'Visual review metadata is unavailable. Human disposition is disabled for this snapshot.',
    skip: 'Skip to content',
    brandSubtitle: 'Evidence workspace',
    endSession: 'End session',
    languageLabel: 'Workspace language',
    navMatter: 'Matter',
    navVerification: 'Verification',
    navLegal: 'Legal articles',
    navExport: 'Export',
    footer: 'Development foundation · Synthetic acceptance only',
    signInEyebrow: 'Private evidence review',
    signInTitle: 'Connect your workspace session',
    signInLead:
      'Sign in to your workspace. Your account must have access to each matter.',
    reviewHeading: 'Review the evidence',
    findingsHeading: 'Findings',
    filterAttention: 'Needs attention',
    filterAll: 'Show all',
    searchPlaceholder: 'Reference text',
    searchLabel: 'Search reference text (this session only)',
    selectedReference: 'Selected reference',
    draftHeading: 'Draft',
    sourceEvidenceHeading: 'Source evidence',
    splitView: 'Split view',
    draftFocus: 'Draft focus',
    sourceFocus: 'Source focus',
    sourcePixelsHeading: 'Preserved source pixels',
    scopeLimits: 'Scope & limits',
    refPdfPage: 'Reference PDF page',
    printedPage: 'Printed page',
    bundlePage: 'Bundle page',
    returnToRefPage: 'Return to reference page',
    findOnPage: 'Find text on this page',
    findOnPagePlaceholder: 'Find text on page…',
    clearPageSearch: 'Clear page search',
    hideBoxes: 'Hide navigation boxes',
    showBoxes: 'Show navigation boxes',
    sourcePageRendered: 'Source page rendered.',
    renderingSourcePage: 'Rendering source page…',
    legalTitle: 'Cited legal articles',
    legalBack: 'Back to preserved reports',
    legalAll: 'All detected',
    legalCompare: 'Compare with stored article',
    legalHide: 'Hide stored article',
    legalDraft: 'Your draft',
    lawLocatorUnchecked:
      'The text of the article does not verify the cited subsection. Check its location.',
    lawEditionDetails: 'Inspect this edition',
    lawReadConsolidation: 'Show or hide the reviewed consolidation',
    lawPublication: 'Publication evidence',
    lawCheckOriginal: 'Check access and download the original PDF',
    lawOriginalUnavailable:
      'The source link or permission to download is unavailable.',
    lawPdfPage: 'Physical PDF page:',
    lawFrozenHelp:
      'This is the copy used for this review. A matching quotation does not establish that the rule applies.',
    lawArticleEdition: 'Act, article, language and edition',
    lawCapture: 'Captured on',
    lawSourceKind: 'Type of stored source',
    lawSynthetic: 'Synthetic test source',
    lawConsolidated: 'Consolidation, not an original publication',
    lawCaptureOnly: 'Stored capture; publication authority unconfirmed',
    lawCaptureHash: 'Captured file SHA-256',
    lawTextHash: 'Article text SHA-256',
    lawPackHash: 'Corpus SHA-256',
    lawRecordedSource: 'Recorded source address',
    lawCompareFrozen: 'Compare statutory editions',
    lawCompareLimit:
      'Each column shows its own preserved edition. Comparing does not select a source or establish which law applies.',
    lawPreviousEdition: 'Before correction',
    lawRecheckedEdition: 'After recheck',
    lawSnapshotId: 'Review snapshot',
    lawEditionNotBound: 'Edition not established',
    legalStored: 'Stored article text',
    legalRulesHeading: 'Lawyer-defined rules on declared facts',
    legalCoverage: 'Coverage & limits',
    legalReviewTitle: 'Reviewer statement',
    legalReviewLead:
      "A person's statement about this finding. It does not change the status above and does not approve filing.",
    legalStatementLabel: 'Statement',
    legalReasonLabel: 'Reason (required)',
    legalRecordBtn: 'Record statement',
    dimIdentity: 'Identity',
    dimPageMapping: 'Page mapping',
    dimFidelity: 'Fidelity',
    dimHumanSupport: 'Human support',
    catCorrespondance: 'Literal match',
    catEcart: 'Mismatch',
    catImpossible: 'Check impossible',
    catAppreciation: 'Appraisal required',
    legalPass: 'Found in the stored text',
    legalArgumentNotChecked: 'Argument not checked',
    legalPassReference: 'Quote matches the stored text',
    legalFail: 'Does not match the stored text',
    legalUnverified: 'Not in the chosen corpus',
    legalUndetermined: 'Cannot be decided',
    journeyCaption: 'Dossier workflow',
    journeyNote: 'Navigation does not establish completion',
    step1: 'Matter & intake',
    step2: 'Confirm inventory',
    step3: 'Verification & coverage',
    step4: 'Evidence review',
    step5: 'Correction & recheck',
    step6: 'Release & export',
    step7: 'Historical reopening',
    linkExports: 'Reviewed exports and historical downloads',
    linkEditDocx: 'Edit current DOCX candidate (not committed)',
    linkReconfirmInv: 'Reconfirm inventory and page mappings',
    reviewSubtitle:
      'Each result describes a separate check. Human judgment remains separate.',
    snapshotCurrentNotice:
      'Current snapshot inspection. Human decisions remain separate from source rendering.',
    snapshotHistoricalNotice:
      'Historical snapshot. Current permissions were checked again, but this report cannot be reviewed, corrected, rechecked or exported as current. Source availability is checked separately.',
    queueAttentionCount: 'need attention out of',
    queueDetectedSuffix: 'detected references. Review coverage separately.',
    queueFilteredSuffix: 'references match the current filter and search.',
    queueShortcutHint:
      'When a reference button is focused, press J/K for next/previous or Space to inspect it. No decision is saved by a shortcut.',
    queueNoFlag: 'No machine discrepancy flagged',
    readingSplitNote:
      'Three-panel review: the preserved draft and original source remain separate. Drag the divider or use arrow keys.',
    readingDraftNote:
      'Draft focus. Source evidence is hidden, not verified or discarded.',
    readingSourceNote:
      'Source focus. Preserved original pixels remain the inspection authority.',
    sourceWidthLabel: 'Source panel width:',
    restoreSourceWidth: 'Restore 400px source',
    draftPaneSubtitle: 'Preserved DOCX · extracted context',
    originalPdfTag: 'original PDF',
    draftContextTitle: 'Preserved DOCX reference context',
    draftContextNotice:
      'Bounded extracted plain text, not Word pagination or a safe editable location. No document mutation is performed.',
    draftContextLoading: 'Loading authorized draft context…',
    draftContextUnavailable:
      'Draft context unavailable; do not infer the reference anchor.',
    draftAnchorUnsupported:
      'Draft anchor unsupported or ambiguous. Do not guess the first matching paragraph.',
    quoteCardTitle: 'Quotation and derived source text',
    noGuardedTermNotice:
      'This frozen report has no guarded-term review. Inspect the preserved source and surrounding context prior to making a semantic decision.',
    quoteCompareHint:
      'Compare this text with the preserved source pixels. A text match is not a finding of legal support.',
    quoteInDraftHeading: 'Quotation in draft',
    quoteUnavailable: 'No supported quotation is available in this report.',
    extractedSourceHeading: 'Extracted source text',
    extractedSourceUnavailable:
      'Extracted source text is unavailable or unsupported. Inspect the preserved pixels.',
    translationNotice:
      'Translation requires human review; the texts may be in different languages.',
    notSupplied: 'Not supplied',
    pdfPageLabel: 'PDF page',
    ofWord: 'of',
    zoomWord: 'Zoom',
    refPageMappingLabel: 'Reference page mapping:',
    sourceScopeBody:
      'Source inspection does not change identity, page mapping, fidelity or human support. Extracted text and search boxes below are derived navigation aids.',
    legalCorpusPrefix: 'Chosen corpus:',
    legalCorpusArticles: 'articles, pack',
    legalCorpusDisclaimer:
      'No applicability or currency claim is made about it.',
    dossierPossibleOverstatement: 'Possible overstatement',
    dossierOverstatementHelp:
      'The draft describes an automatic shift in the burden of proof. The cited text gives the judge discretion in exceptional circumstances. A lawyer must assess applicability.',
    dossierQuotedModalHelp:
      'The draft turns a permission into an obligation. Review the exact rule and whether it applies.',
    dossierQuotedConditionHelp:
      'A condition or exception in the cited text does not appear in this conclusion. Check it in context before relying on the conclusion.',
    dossierLegalReview: 'Review this legal finding',
    dossierLegalInspected:
      'I inspected the frozen citation and its evidence or stated limitation.',
    claimCoverageTitle: 'Pleading coverage',
    pleadingEvidenceTitle: 'Passages with references',
    pleadingEvidenceCaution:
      'A source link shows where to look. It does not confirm the assertion is supported.',
    pleadingEvidenceNoLink:
      'A reference was detected, but no exact source link was established.',
    pleadingEvidenceUnresolved: 'Source not resolved in this snapshot',
    pleadingEvidenceOmitted: 'Additional links not shown',
    pleadingEvidenceNoPage: 'No verified PDF page mapping',
    pleadingEvidenceOpenPage: 'Open the original PDF page',
    pleadingEvidenceFactCue: 'Possible factual assertion',
    argumentReviewTitle: 'Review individual assertions',
    argumentReviewScope:
      'Limited wording patterns only. No finding here establishes a fact, legal support or complete coverage.',
    argumentFact: 'Factual assertion',
    argumentConclusion: 'Legal conclusion',
    argumentNoReference: 'No reference detected in this assertion',
    argumentFactUnverified: 'Reference detected; factual support not checked',
    argumentConditionConflict:
      'Possible conflict with a notice condition in the cited text',
    argumentManual: 'Mark a missed assertion',
    exhibitLeadSearch: 'Search exhibit passages',
    exhibitLeadSelectPhrase:
      'Select an exact phrase from the conclusion below.',
    exhibitLeadSearchPhrase: 'Search selected phrase',
    exhibitLeadChangePhrase: 'Choose another phrase',
    exhibitLeadPhraseInvalid:
      'Select 5 or more complete words, 24–200 characters, from one sentence.',
    exhibitLeadScope:
      'PDF passages with the same reference codes or an exact phrase. These are leads, not proof.',
    exhibitLeadNoIdentifier:
      'No supported reference code or sufficiently long quote. No exhibit search ran.',
    exhibitLeadNone:
      'No exact reference or phrase matched in the pages searched.',
    exhibitLeadPartial:
      'Search was incomplete. Some pages, files or results may be missing.',
    exhibitLeadPage: 'Open PDF page',
    exhibitGapSignature:
      'This passage shows that the contract was sent for signature, not that it was signed. Check for later evidence.',
    exhibitGapDelivery:
      'This passage shows dispatch, not delivery. Check for proof of delivery.',
    exhibitGapPayment:
      'This passage shows that the invoice was sent, not that it was paid. Check for proof of payment.',
    exhibitLeadCompare: 'Compare the assertion and the evidence',
    exhibitLeadClaim: 'Assertion in the brief',
    exhibitLeadExcerpt: 'Selected exhibit passage',
    exhibitLeadOriginalTitle: 'Original PDF page',
    exhibitLeadNoDecision:
      'Inspection only. No review decision has been recorded.',
    recheckExhibitChanges: 'Exhibit changes between reports',
    recheckExhibitChangesUnavailable: 'Exhibit changes could not be compared.',
    recheckParagraphCompare: 'Paragraph wording',
    recheckParagraphRun: 'Compare Word paragraphs',
    recheckParagraphLimits:
      'Exact wording in the main body only. Changed wording may be a reformulation. No review decision is carried forward.',
    recheckParagraphUnavailable:
      'Paragraph comparison is unavailable for these versions.',
    recheckParagraphPrevious: 'Previous wording without an exact match',
    recheckParagraphCurrent: 'Current wording without an exact match',
    recheckRequestWording: 'Prior requests to check',
    recheckRequestWordingLimits:
      'Their wording has no exact match. Check whether each request was rephrased or left out.',
    recheckParagraphNotShown: 'Additional excerpts not shown',
    recheckExhibitChangesNone:
      'No exhibit versions or file contents changed between these reports.',
    recheckExhibitChangesScope:
      'These changes compare the files in the two reports. They do not transfer any prior review.',
    recheckExhibitChanged: 'Different version or contents',
    recheckExhibitAdded: 'Added to this report',
    recheckExhibitRemoved: 'Absent from this report',
    exhibitLeadError:
      'Could not open this evidence. If the dossier changed, rerun verification.',
    argumentManualScope:
      'Mark an exact excerpt for this session only. It is not saved or exported.',
    argumentPassage: 'Word passage',
    argumentSelectedPassage: 'Full selected passage',
    argumentUseSelection: 'Use highlighted text',
    argumentSelectText: 'Highlight text in the full passage first.',
    argumentChoose: 'Choose a passage',
    argumentExactExcerpt: 'Exact excerpt from the selected passage',
    argumentAdd: 'Mark excerpt',
    argumentInvalid:
      'The exact excerpt must occur once in the selected passage.',
    claimCoverageScope:
      'Lists passages found in the supported Word text, with and without references. A reference can point to evidence; it does not verify the assertion.',
    wordParagraphScanCount: 'Paragraphs encountered in scanned Word regions',
    wordParagraphScanUnavailable:
      'This report has no recorded paragraph count.',
    wordParagraphScanPartial: 'Some Word regions were not scanned.',
    wordParagraphScanLimit: 'These counts do not record lawyer review.',
    wordParagraphScanComparison:
      'Equal counts do not mean the drafts have the same paragraphs. No review is transferred.',
    paragraphInventoryTitle: 'Paragraph inventory',
    paragraphInventoryScope:
      'These previews are from supported Word text, including table text when extracted. They do not show page layout, complete content, or assertion review. Check the original.',
    paragraphInventoryNotListed: 'Paragraphs not listed',
    paragraphInventoryUnreviewed: 'Not reviewed',
    paragraphInventoryNoText: 'No text extracted',
    paragraphInspectionOpen: 'Inspect full paragraph',
    paragraphInspectionClose: 'Close paragraph',
    paragraphInspectionScope:
      'Text extracted from the preserved Word file. This is not a Word rendering or a saved review.',
    paragraphInspectionUnavailable:
      'This paragraph cannot be inspected on the current snapshot. It remains unreviewed.',
    reconciliationTitle: 'Exhibit reconciliation',
    reconciliationScope:
      'Compares detected pleading labels, detected list entries and uploaded exhibits. Detection can miss citations. This does not check the content of any exhibit.',
    reconciliationDetected: 'Detected pleading labels',
    reconciliationListed: 'Detected inventory entries',
    reconciliationUploaded: 'Uploaded exhibits',
    reconciliationNeedsBinding:
      'The upload-to-list comparison needs a readable list and confirmed mappings.',
    reconciliationUnavailable: 'Not available',
    reconciliationOmitted: 'Other issues not shown',
    reconciliationNoRows:
      'No differences were found in the available comparison. This is not clearance.',
    reconciliationCitedNotListed: 'Detected citation not found in the list',
    reconciliationLabelDiffers: 'Different label for the same number',
    reconciliationNotationDiffers: 'Different numbering notation',
    reconciliationAmbiguous: 'Conflicting bindings for this entry',
    reconciliationUnbound: 'Listed entry has no confirmed upload link',
    reconciliationMissingUpload: 'Linked upload not in this dossier',
    reconciliationUploadUnlabelled: 'Upload has no confirmed list label',
    reconciliationNotDetected: 'Upload not detected in the scanned pleading',
    reconciliationGroupedReview:
      'These possible grouped citations need manual review. CaseProof does not report uploads as undetected while these groups are unresolved.',
    reconciliationGroupedOmitted: 'Other groups not shown',
    reconciliationUnscanned:
      'The main Word text was not scanned. CaseProof cannot report uploads as not detected in the pleading.',
    crossExhibitTitle: 'Cross-exhibit reconciliation (advisory)',
    crossExhibitScope:
      'Compares dated events, transaction IDs, Decimal amounts, and parties across authorized exhibit passages. Strictly advisory: never confirms legal truth or replaces human review.',
    crossExhibitUnavailable:
      'Cross-exhibit reconciliation data could not be validated.',
    crossExhibitSourcesScanned: 'Authorized exhibits scanned',
    crossExhibitPagesScanned: 'Pages scanned',
    crossExhibitContradictionsCount: 'Contradictory sequences',
    crossExhibitWarningsCount: 'Unresolved warnings',
    crossExhibitCorroboratedCount: 'Corroborated sequences',
    crossExhibitTruncated:
      'Scan bounds were reached; additional pages or events were not analyzed.',
    crossExhibitOmitted: 'Additional clusters not shown',
    crossExhibitExcludedTitle: 'Excluded exhibit pages',
    crossExhibitNoClusters:
      'No cross-exhibit event sequences were linked across two or more exhibits. This is not clearance.',
    crossExhibitClustersAria: 'Cross-exhibit event sequences',
    crossExhibitTimelineAria: 'Chronological source passages',
    crossExhibitContradictory: 'Contradictory evidence — human review required',
    crossExhibitWarning: 'Unresolved evidence warning — human review required',
    crossExhibitCorroborated:
      'Corroborated across exhibits — human review still required',
    crossExhibitHumanRequired: 'Human review required',
    crossExhibitMatchedIds: 'Matched references',
    crossExhibitMatchedAmounts: 'Amounts',
    crossExhibitMatchedParties: 'Parties',
    crossExhibitOcrOrigin: 'Reliable OCR scan (verify original)',
    crossExhibitOpenFinding: 'Open linked citation',
    claimCoverageRun: 'Find passages to review',
    claimCoverageLoading: 'Scanning the preserved draft.',
    claimCoverageError:
      'This draft could not be scanned. Open the latest checked version and try again.',
    claimCoveragePassages: 'Passages listed',
    claimCoverageReferenced: 'Reference detected or linked',
    claimCoverageSupportUnknown: 'Assertion support not assessed',
    claimCoverageBody: 'Main text',
    claimCoverageFootnotes: 'Footnotes',
    claimCoverageEndnotes: 'Endnotes',
    claimCoverageOtherPart: 'Other Word text',
    claimCoverageMissing: 'No reference detected in passage',
    claimCoveragePartial: 'Scan incomplete. Other passages may require review.',
    claimCoverageOmitted: 'Passages not returned',
    claimCoverageUnscanned: 'Unscanned document parts',
    claimCoverageNoGaps:
      'No such passages listed. This does not mean every claim was checked.',
    claimCoveragePrevious: 'Previous passages',
    claimCoverageNext: 'Next passages',
    claimCoveragePriority: 'Prioritized by wording',
    claimCoveragePriorityCaution:
      'These cues are based on wording only. They are not findings, and other passages may still matter.',
    claimCoverageLegalCue: 'Possible legal conclusion',
    claimCoverageDisputeCue: 'Wording that disputes a fact',
    claimCoverageNoNearby: 'No nearby reference detected',
    claimCoverageNearby: 'Nearby reference context',
    claimCoverageNearbyCaution:
      'These passages are adjacent in the draft. CaseProof has not established which reference applies or whether it supports the claim.',
    claimCoverageBefore: 'Previous passage',
    claimCoverageAfter: 'Following passage',
    modelAdviceTitle: 'Independent model advice',
    modelAdviceDisclosure:
      'Run this check only if you intend to send the selected draft excerpt and pinned legal text to',
    modelAdviceNonAuthoritative:
      'Advice only. It does not change this report, record a decision, or approve release.',
    modelAdviceRun: 'Request model advice',
    modelClaimPreview: 'Preview next extracted paragraph',
    modelClaimCaution:
      'Review the exact claim and source before sending. Proximity does not prove that the citation applies.',
    modelClaimUnavailable: 'No eligible following paragraph is available.',
    modelClaimNoConsent:
      'This exact paragraph is not authorized for model review.',
    modelClaimRun: 'Send this paragraph and check',
    modelAdvicePending: 'Checking exact excerpts…',
    modelAdviceUnavailable:
      'No model advice could be verified. No retry was sent automatically.',
    modelAdviceMissing_annex:
      'An annex is missing from this extract. Review it before assessing the claim.',
    modelAdviceMissing_receipt:
      'A receipt is missing from this extract. Review it before assessing the claim.',
    modelAdviceMissing_definition:
      'A definition is missing from this extract. Review it before assessing the claim.',
    modelAdviceUncertainRelevance:
      'The verifier could not reliably identify a relevant source passage. Compare the claim with the source manually.',
    modelAdvice_possible_overstatement: 'Possible overstatement',
    modelAdvice_possibly_unsupported: 'The source may not establish this claim',
    modelAdviceInsufficientSource:
      'No relevant passage was identified in the supplied text. Check that the right source is attached before assessing this claim.',
    modelAdviceUnresolvedConditions:
      'AI flagged no issue, but the legal check remains unresolved. Review the applicable conditions against the source.',
    modelAdvice_no_issue_suggested:
      'No issue suggested; not a legal verification',
    lunaDeepReviewTitle: 'Passages to review',
    lunaVerifyTitle: 'Verify dossier',
    lunaEngineOnly: 'Verify with the engine only',
    lunaConsentDraftDisclosure:
      'By choosing Verify dossier, you allow CaseProof to send the main text of this Word draft revision, in bounded chunks, to',
    lunaConsentDraftScope:
      'This analysis flags passages to review. It does not send original files or exhibits. Permission applies only to this revision and can be withdrawn.',
    lunaConsentInventoryUnconfirmed:
      'The inventory is not confirmed. The report will keep that limitation visible.',
    lunaSelectedConsentDisclosure:
      'This action allows CaseProof to send the quoted assertion and the relevant pinned source excerpt to',
    lunaSelectedConsentScope:
      'This permission covers this assertion only. The advice cannot change the engine’s result.',
    lunaConsentNotConfirmed:
      'The engine report is available. Additional review authorization could not be confirmed.',
    lunaWithdrawConsent: 'Withdraw review permission',
    lunaConsentWithdrawn:
      'Permission withdrawn for this revision and its selected assertions. This does not recall data previously sent.',
    lunaConsentWithdrawalUnconfirmed:
      'Withdrawal could not be confirmed. The permission may still be active.',
    lunaNotAvailable:
      'Analysis is unavailable for this revision. The engine findings are still available.',
    lunaStale:
      'This revision is no longer current. Open the latest report before reviewing any more passages.',
    lunaPartial:
      'Only part of this review finished. The candidates already returned are shown below.',
    lunaRefresh: 'Check progress',
    lunaDeepReviewUnavailable_run_in_progress:
      'Another review of this revision is already running. Check progress to retrieve the result.',
    lunaDeepReviewUnavailable_outcome_unknown:
      'The last request has no confirmed result. No new request will be sent automatically.',
    lunaDeepReviewUnavailable_result_expired:
      'The saved review has expired. It is not evidence for the current review.',
    lunaDeepReviewUnavailable_settings_conflict:
      'A review of this revision already exists with different settings. No second review was started.',
    lunaBodyOnly:
      'Coverage is for the main Word document text only. It does not certify exhibits or the rest of the dossier.',

    engineVerifiedFindingsTitle: 'Engine-verified findings',
    lunaDeepReviewNotVerifiedNotice:
      'Scanned by Luna does not mean verified or compliant. Engine rejections stay visible and unchanged.',
    lunaDeepReviewRunning:
      'Running complementary passage analysis in background…',
    lunaDeepReviewError:
      'Complementary analysis could not be completed. Deterministic engine results remain unchanged.',
    lunaDeepReviewUnavailable_authorization_missing:
      'Complementary analysis was not run: no recorded authorization covers this revision. Engine findings remain available.',
    lunaDeepReviewUnavailable_budget_exhausted:
      'Complementary analysis reached the dossier budget ceiling. Remaining paragraphs stay Not examined; engine findings remain available.',
    lunaDeepReviewUnavailable_provider_error:
      'Complementary analysis could not finish due to a provider error. Engine findings remain available.',
    lunaCoverageAnalyzed: 'Scanned by Luna',
    lunaCoverageNotExamined: 'Not examined',
    lunaCoverageInterrupted: 'Analysis interrupted',
    lunaMetricsPass1: 'Pass 1 candidates',
    lunaMetricsPass2: 'Pass 2 omission candidates',
    lunaQueueEmpty: 'No candidate assertions returned for this snapshot.',
    lunaBadgePass1: 'Pass 1',
    lunaBadgePass2: 'Pass 2 omission',
    lunaTier1Immutable: 'Engine verdict (unchanged)',
    lunaNoAiAdviceYet: 'No AI advice',
    lunaSelectForDecision1: 'Examine link to source',
    lunaAdviceUnavailableInsufficientSource:
      'Advice unavailable: insufficient source',
    lunaAdviceSkippedTier1Caught: 'Already caught by the engine (no AI call)',
    lunaClientSummary:
      'CaseProof checks references and exhibits; AI flags reasoning to review; you decide prior to filing.',
    lunaReviewSideBySide:
      'Lawyer review: engine findings and AI advice kept separate',
    lunaFilterAll: 'All',
    lunaFilterPass1: 'Pass 1',
    lunaCompare: 'Different opinions on the same claim. Compare both sources.',
    lunaFilterPass2: 'Pass 2 omissions',
    lunaFilterUncited: 'Uncited',
    lunaFilterEligible: 'Decision-1 eligible',
    lunaParagraphLedgerTitle: 'Paragraph coverage ledger',
    lunaUnscannedParts: 'Unscanned Word regions',
    lunaQualifierWarning:
      'No advice requested: this excerpt omits a qualification or exception. Review the full paragraph.',
    lunaTier1RejectionBanner:
      'Engine rejection cannot be cleared or downgraded by any AI opinion.',
    lunaExhibitDecision1Run:
      'Request Decision-1 advice on verified exhibit page',
    lunaAiTier1ConflictBanner:
      'Conflict: Decision-1 flagged no issue, but the engine rejection remains authoritative and unchanged.',
    dossierLegalScope:
      'Checks against this report’s pinned corpus. Claim support and applicability were not assessed.',
    lawNamedDocuments:
      'Compare these references with the named document. No exhibit has been identified or verified by this check.',
    lawDraftContract: 'Contract',
    lawDraftInternalRules: 'Internal rules',
    lawDraftLocationsOnly:
      'Recognised article references in the draft only. No statutory text or argument was checked.',
    dossierLegalUnavailable: 'The configured corpus could not be checked.',
    dossierLegalPartial:
      'Legal coverage is partial; some passages or findings were omitted.',
    dossierLegalNoRows:
      'No supported legal references detected in the checked text.',
    dossierLegalSyntheticFixture:
      'Synthetic test sources. Not an official legal corpus.',
    dossierLegalVersionUnresolved:
      'The edition cited in the draft was not verified.',
    dossierLegalEditionChoiceRequired:
      'Several editions are in this corpus. Choose one edition for this act before checking the citation.',
    dossierChooseEdition: 'Use this edition and recheck',
    dossierChooseEditionScope:
      'Starts a new review for this citation only. It does not decide which law applies. Date in the draft:',
    dossierChooseEditionRefused:
      'No edition change was confirmed. Refresh the dossier to check its current review.',
    dossierLegalArticleMissingInEdition:
      'The cited article in this language is not available in the chosen edition. No other edition was used.',
    dossierLegalExcerpt: 'Excerpt, not the complete article.',
    legalNoCorpus:
      'No corpus is chosen for this matter. No article can be found, so nothing is marked as found.',
    legalReasonLabelPrefix: 'Reason:',
    legalClaimSupportUnassessed: 'Claim support: not assessed.',
    legalNoArticleStored: 'No stored article for this citation.',
    legalNoRulesEvaluated:
      'No lawyer-defined rule was evaluated for this run. Nothing here is a legal conclusion.',
    legalChoiceConfirm: 'I confirm this finding exists as shown',
    legalChoiceDismiss: 'I dismiss this finding',
    legalChoiceNeedsInfo: 'More information is needed',
    legalChoiceOmission: 'A relevant passage or piece was not shown',
    legalLedgerUnavailable:
      'The review ledger is unavailable. Nothing can be recorded.',
    legalLedgerStale:
      'The ledger is bound to a different check. Reload before deciding.',
    packDownloadBtn: 'Download offline review pack (ZIP)',
    packPreparing: 'Preparing the pack…',
    packError:
      'The pack could not be prepared or its bytes did not match this check (the review may have changed). Nothing was saved. Reload and try again.',
    exhibitsHeading: 'Exhibit references and the confirmed inventory',
    exhibitsLoading: 'Loading exhibit references…',
    exhibitsError:
      'Exhibit references are unavailable. No cached result is shown.',
    exhibitsNone: 'No numbered exhibit mention was detected.',
    exhibitNotInInventory: 'Not in the confirmed inventory',
    exhibitUndetermined: 'Cannot be decided',
    conditionsHeading: 'Conditions defined by the lawyer',
    conditionsLoading: 'Loading conditions…',
    conditionsUnavailable:
      'Conditions are unavailable. Nothing can be shown or saved.',
    conditionsSaveBtn: 'Save condition',
    conditionsRemoveBtn: 'Remove',
    conditionsIdLabel: 'Identifier (lowercase, digits, dashes)',
    conditionsLabelField: 'Label',
    conditionsQuestionField: 'Question for the lawyer (optional)',
    conditionsTriggerField:
      'Words in the brief that trigger it (comma separated)',
    conditionsEvidenceField: 'Words to find in the pieces (comma separated)',
    conditionsPiecesField: 'Only these pieces (optional, e.g. Pièce 1)',
    conditionNoPassage: 'No passage found in the pieces read',
    triageSummaryLabel: 'Filter findings by verification category',
    bannerInventoryUnconfirmed:
      'Inventory not yet confirmed for this draft: dependent exhibit identities remain NOT_ASSESSED until you confirm mappings.',
    bannerInventoryAction: 'Confirm inventory',
    bannerInventoryInlineBtn: 'Inspect mappings inline',
    bannerInventoryInlineTitle:
      'Unconfirmed exhibit mappings (progressive preview)',
    bannerInventoryInlineHint:
      'These references remain NOT_ASSESSED until you confirm each Pièce/Stuk ↔ file link on the inventory screen.',
    linkConditionsLegal: 'Conditions & legal articles',
    omissionQuickBtn: 'Report missed passage',
    omissionQuickTitle: 'Log an omission note (quick shortcut)',
    omissionQuickHint:
      'If a relevant clause or exhibit passage was omitted from the draft or scan, record it as an explicit omission disposition in the Legal & Review workspace.',
    omissionQuickLink: 'Open legal & omission review',
    lexicalCueReservationTitle: 'Omitted reservation cue · Appraisal required',
    lexicalCueInvoiceTitle:
      'Invoice issued vs payment claimed · Appraisal required',
    lexicalCueExpertTitle:
      'Preliminary expert report vs definitive conclusion · Appraisal required',
    lexicalCueContradictoryTitle:
      'Contradictory evidence across passages · Human review required',
    evidenceStatusUnresolved:
      'Evidence status unavailable. Review the original exhibit.',
    lexicalCueStatusDisclaimer:
      'Flagged for lawyer appraisal — not semantically verified.',
    ariaReferencesQueue: 'References',
    ariaReadingLayout: 'Reading layout',
    ariaQuotationDerived: 'Quotation and derived source text',
    ariaVerificationCoverage: 'Verification and processing coverage',
    processingProgressHeading: 'Processing progress and remaining coverage',
    processingCitedLabel: 'Cited pages processed',
    processingRemainingCitedLabel: 'Cited pages remaining',
    processingFailedCitedLabel: 'Cited pages failed',
    processingUncitedLabel: 'Uncited pages not processed',
    processingCacheHitsLabel: 'OCR cache hits (unchanged versions)',
    processingReliableOcrLabel: 'Reliable OCR scans (advisory eligible)',
    processingUnreliableOcrLabel: 'Unreliable scans (blocked)',
    processingHumanNote:
      'Reliable OCR passages remain derived text requiring human verification and never qualify as exact literal matches.',
    ariaWordHandoff: 'Full Microsoft Word editing and signed import',
    ariaWordRoundtripParity: 'Word round-trip decision parity',
    bannerPaginationUnmapped:
      'Page-space conflict or unmapped pinpoint: PDF, printed, and bundle pages are tracked separately and never auto-equated.',
    bannerOcrUnreliable:
      'Unreadable or low-confidence scan detected: inspect the preserved original page pixels directly.',
    bannerPartialCoverage:
      'Partial DOCX coverage: some story regions (headers, footers, textboxes, or unsupported parts) were not scanned.',
    bannerFilterAction: 'Show affected',
    exhibitsConfirmedComplete: 'Inventory confirmed and declared complete',
    exhibitsConfirmedIncomplete: 'Inventory confirmed, not declared complete',
    exhibitsUnconfirmed:
      'No confirmed inventory for this draft. Nothing is mapped to a file.',
    exhibitsDetectedLabel: 'Detected:',
    exhibitsLocatedLabel: 'located in the inventory:',
    exhibitsContentNotCompared: 'Content not compared to the brief.',
    exhibitsUncitedPrefix:
      'Inventory entries with no mention detected in the assessed text:',
    exhibitsUncitedDisclaimer: 'This is not a finding that they are uncited.',
    statusCueFlagTitle: 'Lexical appraisal flag',
    statusCueFlagClaimVsSource: 'Draft wording vs. source wording:',
    statusCueFlagDisclaimer:
      'Targeted lexical cue only — does not verify legal meaning. Inspect the source passage and decide.',
    runImmediateUnconfirmedBtn: 'Run immediate audit (unconfirmed inventory)',
    reservationCueAdvisory:
      'Advisory, read with the article (status unchanged).',
    reservationCueOutside: 'Reservation word outside the quoted passage',
    reservationCueNegation: 'Negation word in the neighbouring sentence',
    reservationCueAround: 'Stored article text around it:',
    reportEyebrowHistorical: 'Historical report · read-only',
    reportEyebrowCurrent: 'Current preserved report',
    clearReferenceSearch: 'Clear reference search',
    noRefsDetected:
      'No explicit references were detected. Inspect processing coverage before drawing conclusions.',
    noRefsInFilter:
      'No references in this filter. Choose Show all to inspect the full scope.',
    bannerFailedSourcePages:
      'Unprocessed or failed source PDF pages detected in coverage. Inspect source coverage before drawing conclusions.',
    reopenSourceBtn: 'Reopen source',
    viewerPrevPage: 'Previous source page',
    viewerNextPage: 'Next source page',
    viewerZoomOut: 'Zoom out',
    viewerZoomIn: 'Zoom in',
    viewerRotatePage: 'Rotate page',
    legalDetectedPrefix: 'Detected:',
    legalLookedAtPrefix: 'Looked at:',
    legalNotLookedAtPrefix: 'Not looked at:',
    legalNotDetectedDisclaimer:
      'A citation the check does not detect is not a verified citation.',
    legalSourcePrefix: 'Source:',
    legalRowCheckedPrefix: 'This row checked:',
    legalNoQuotationOnly: 'no quotation (the citation only)',
    legalQuoteNotLocated: ' (its exact position could not be located)',
    legalHighlightLegend:
      'Solid highlight = what this row checked. Dashed = another citation or quotation in the same passage, checked separately in its own row',
    legalHighlightDisclaimerSuffix: 'here does not cover the dashed parts.',
    sourceOpenTimeout: 'PDF opening exceeded its time budget.',
    sourceOpenFailed:
      'This source could not be opened. It may be unavailable, unsupported or outside the inspection budget.',
    historicalOriginalPrefix: 'Historical original version · read-only.',
    filingPdfParityTitle: 'Final filing PDF vs. verified DOCX parity',
    filingPdfParityLead:
      'Before uploading to court (e-Deposit / DPA-Deposit), check that the exported PDF text layer matches this verified DOCX snapshot to catch accidental filing of an older draft.',
    filingPdfParityFileLabel: 'Final filing PDF (.pdf, max 10 MiB)',
    filingPdfParityRunBtn: 'Verify final PDF against this DOCX snapshot',
    filingPdfParityChecking:
      'Checking final PDF text layer against verified DOCX…',
    filingPdfParityError:
      'Filing PDF parity check could not run. Ensure a valid, unencrypted PDF (max 10 MiB, max 64 pages) matching the current draft.',
    filingPdfParityVerifiedDocxLabel: 'Verified DOCX SHA-256:',
    filingPdfParityPdfLabel: 'Checked filing PDF SHA-256:',
    filingPdfParityCountsPrefix: 'Pages:',
    filingPdfParityTokensPrefix: 'Tokens (DOCX / PDF):',
    filingPdfParityMissingTextPages:
      'Pages without extractable text layer (OCR unreliable — fail-closed):',
    filingPdfParityDiffsHeading: 'Detected text-layer differences',
    filingPdfParityDocxExcerpt: 'Verified DOCX:',
    filingPdfParityPdfExcerpt: 'Supplied PDF:',
    filingPdfParityReasonsLabel: 'Reason codes:',
    moreActionsLabel: 'More dossier actions',
    signInEmailLabel: 'Email address',
    signInPasswordLabel: 'Password',
    signInShowPassword: 'Show password',
    signInHidePassword: 'Hide password',
    signInSubmit: 'Sign in',
    signInSubmitting: 'Signing in…',
    signInHint:
      'Sign in with an existing workspace account. Reloading requires a fresh sign-in. Session material is kept in memory only.',
    exportsBackLink: 'Back to permitted reports',
    exportsEyebrow: 'F6 · M4 reviewed delivery',
    exportsTitle: 'Reviewed exports and history',
    exportsLead:
      'Releases preserve scope and uncertainty. They do not certify legal support, accuracy or court filing.',
    exportsPreviewHeading: 'Preview release scope',
    exportsHistoryHeading: 'Frozen release history',
    exportsHistoryEmpty: 'No reviewed releases exist for this brief.',
    exportsReviewDetailsBtn: 'Review release details',
    exportsNoEligibleError:
      'No reviewed release is eligible. Save a human decision for a detected finding before exporting.',
    exportsRecallNotMeasured: 'Reference detection recall was not measured.',
    exportsPendingInspectLabel: 'Inspect and review pending findings:',
    exportsReviewIncomplete:
      'Review incomplete. A complete-reviewed release is blocked.',
    exportsReviewComplete:
      'Review complete for detected findings only; this is not complete dossier coverage.',
    draftRegionPrefix: 'Story region',
    draftShaPrefix: 'original SHA-256',
    signInLimitsSummary: 'Processing and access limits',
    signInLimitsBody:
      'Development workspace for synthetic acceptance. A local interface does not establish where documents are processed. Processing location, retention, backups and confidential use require a separately approved deployment policy. Ending a session clears this workspace; downloaded files cannot be recalled.',
    connectSessionBtn: 'Connect session',
    exportsReviewedOf: 'of',
    exportsDetectedReviewed: 'detected findings reviewed;',
    exportsPendingSuffix: 'pending.',
    exportsReviewLinkPrefix: 'Review',
    reviewDecisionTitle: 'Human decision and durable receipt',
    reviewDecisionNotice:
      'Machine findings remain unchanged. This is a separately attributable human decision, not a legal certification.',
    reviewLedgerLoading: 'Reading current human review ledger…',
    reviewLedgerError:
      'Review ledger unavailable. A decision cannot be safely saved.',
    reviewNoDecisionYet: 'No recorded human decision for this reference.',
    reviewInspectFirst:
      'Open and inspect the preserved original reference page before recording a decision.',
    reviewDispositionLegend: 'Disposition — none selected by default',
    reviewNotAssessedPrompt:
      'Not assessed. Select a disposition only after examining the preserved source and relevant context.',
    reviewDispSupported: 'Confirm supported after inspection',
    reviewDispQualified: 'Qualify the support',
    reviewDispLegalQualified: 'Record a qualification or evidence gap',
    reviewDispContradicted: 'Confirm contradiction',
    reviewRationaleLabel:
      'Rationale (required, visible to authorized reviewers)',
    reviewSaveBtn: 'Save human decision',
    reviewNextBtn: 'Next finding',
    reviewSkipForNowBtn: 'Skip for now (no decision)',
    reviewHumanReviewLabel: 'Human review',
    reviewHistoryLabel: 'Saved review history',
    reviewDecisionUnknown: 'Unknown decision',
    reviewSupportUnavailable:
      'Confirming support requires resolved source identity and a checked source location.',
    reviewReviewerLabel: 'Reviewer',
    reviewRequestLabel: 'request',
    exhibitIdentityUnresolved: 'source identity unconfirmed',
    exhibitReferenceGroupsSuffix: 'exhibit/reference groups',
    reviewSavedConfirm:
      'Saved. Your decision is confirmed from the durable ledger.',
    reviewSaveNextBtn: 'Save & Next finding',
    correctionTitle: 'Propose a bounded DOCX correction',
    correctionNotice:
      'Only the exact reference in a supported DOCX paragraph can be replaced. Replacement text inherits the formatting of the first affected run; surrounding text keeps its formatting. Tabs and line breaks are not supported in a replacement. Commit requires your own saved human decision in the current snapshot.',
    correctionReviewRequired:
      'Persisted signed human review for this reference and snapshot is required. Save your decision in Human review first.',
    correctionRefreshReceiptBtn: 'Refresh saved human review receipt',
    correctionExactOriginalLabel: 'Exact original text',
    correctionReplacementLabel: 'Replacement text',
    correctionValidatePreviewBtn: 'Validate exact preview',
    correctionProposedChange: 'Proposed change (not committed)',
    correctionCommitBtn: 'Explicitly commit and activate new draft',
    mattersEyebrow: 'Evidence workspace',
    mattersHeading: 'Your permitted matters',
    mattersLead: 'Choose a matter returned for your current signed session.',
    mattersCreateLink: 'Create a private matter',
    mattersRefreshBtn: 'Refresh matters',
    mattersRefreshingBtn: 'Refreshing matters…',
    mattersOpenByIdLink: 'Open a report by its identifiers',
    mattersSearchPlaceholder: 'Filter matters by title, ID or state…',
    mattersUntitledFallback: 'Untitled matter',
    mattersCreatedPrefix: 'Created',
    reportsLegacyBookmark:
      'This saved page used the former order. Showing the first page in chronological order.',
    mattersColMatter: 'Matter',
    mattersColRevision: 'Revision',
    mattersColState: 'State',
    reportsBackLink: 'Back to permitted matters',
    reportsHeading: 'Preserved reports',
    reportsChronologicalNotice:
      'Reports are ordered newest first (Europe/Brussels). Each is a historical check; opening it rechecks current access and source bindings. No new check runs when you select a report.',
    reportsSourcesLink: 'Sources and intake',
    reportsOpenLabel: 'Open preserved report',
    reportsReviewedExportsLink: 'Reviewed exports',
    reportsColReport: 'Snapshot',
    reportsColDate: 'Created (Brussels)',
    reportsColActions: 'Actions',
    exhibitTabsLabel: 'Detected exhibit tabs',
    exhibitSelectLabel: 'Exhibit',
    exhibitFilterLabel: 'Filter exhibits',
    exhibitFilterPlaceholder: 'Filter exhibits…',
    exhibitCountSuffix: 'exhibits',
    ariaDraftReference: 'Read-only draft reference',
    reportsCreatedPrefix: 'Created:',
    queueOutsideFilterNote:
      ' The selected reference is outside this queue; it remains open for inspection.',
    queueRefPagesLabel: 'Reference pages',
    queuePrevRefs: 'Previous references',
    queueNextRefs: 'Next references',
    railCollapseLabel: 'Collapse rail',
    railExpandLabel: 'Expand rail',
    exportsSelectReleasePrefix: 'Select release',
    exportsSelectedHeading: 'Selected frozen release',
    exportsOutputFormatLabel: 'Output format',
    exportsVerifyDownloadPrefix: 'Verify SHA-256 and download',
    exportsHmacTerm: 'Server-Signed HMAC Receipt',
    exportsHmacDesc:
      ' (authenticated release bound to this snapshot and manifest SHA-256) — distinct from an ',
    exportsDigestTerm: 'Offline SHA-256 Digest',
    exportsDigestDesc: ' (disconnected ZIP byte check). ',
    exportsNotQesPrefix: 'Neither is a qualified electronic signature or ',
    exportsConstatTerm: 'constat d’huissier',
    exportsReleasedByPrefix: 'Released by authenticated account:',
    exportsReleaseIntentNote:
      ' This records release intent, not legal certification or signature.',
    exportsOriginalsLabel: 'Referenced preserved originals:',
    exportsDestinationsHeading: 'Frozen reference destinations',
    openReportEyebrow: 'Evidence workspace',
    openReportHeading: 'Open a preserved report',
    openReportLead:
      'Open an existing snapshot by its identifiers. You can also select a permitted matter to browse its preserved reports. Access is checked again when a report opens.',
    openReportBack: 'Back to permitted matters',
    openReportErrorMissing: 'Enter all three report identifiers.',
    openReportMatterLabel: 'Matter ID',
    openReportBriefLabel: 'Brief version ID',
    openReportSnapshotLabel: 'Snapshot SHA-256',
    openReportSubmitBtn: 'Open report',
    createMatterBack: 'Back to permitted matters',
    createMatterHeading: 'Create a private matter',
    createMatterOrgLabel: 'Organization',
    createMatterOrgPlaceholder: 'Choose organization',
    createMatterTitleLabel: 'Matter title',
    createMatterTitleInvalid:
      'Choose an organization and enter a non-blank title of up to 160 characters, without control characters.',
    createMatterSubmitBtn: 'Create matter',
    createMatterSubmittingBtn: 'Creating matter…',
    createMatterReconcileBtn: 'Reconcile creation',
    intakeBackMatters: 'Permitted matters',
    intakeBackReports: 'Preserved reports',
    intakeHeading: 'Preserve the source bundle',
    intakeRefreshBtn: 'Refresh source state',
    intakeRegisteredHeading: 'Registered originals and signed readback',
    intakeContinueInventory: 'Review inventory and page mappings',
    intakePreserveBtn: 'Preserve or reconcile originals',
    intakePreservingBtn: 'Preserving originals…',
    intakeStopBtn: 'Stop transfer',
    leaveUnsavedTitle: 'Leave unsaved work?',
    leaveUnsavedBody:
      'Form values and selected files will be cleared. A stopped remote operation may already have committed; reopen its current state to reconcile.',
    leaveUnsavedStay: 'Stay here',
    leaveUnsavedDiscard: 'Leave and discard form',
    rightsToggleOpen: 'Processing rights',
    rightsToggleClose: 'Hide processing rights',
    rightsPanelHeading: 'Source processing rights',
    rightsScopeNote:
      'Firm policy for files uploaded by the client and marked confidential. Processing and export stay blocked until a mandate is recorded. The firm mandate reference is stored privately on the server and never displayed back. Recording permissions here logs the firm’s decision; it is not a qualified electronic signature.',
    rightsLoading: 'Reading current processing rights…',
    rightsRefreshBtn: 'Refresh rights',
    rightsRefreshingBtn: 'Refreshing rights…',
    rightsEffectiveHeading: 'In force now (effective permissions)',
    rightsEffectiveNote:
      'What CaseProof currently enforces for this version, including any restrictions on earlier versions.',
    rightsRecordedHeading: 'Recorded on this version',
    rightsRecordedNote:
      'This version’s own latest saved decision. Changes below update only this version.',
    rightsRecordedByPrefix: 'Recorded by ',
    rightsInheritedRowNotice:
      'Automatically copied from an earlier version when this revision was created. It is not a separate manual decision on this version.',
    rightsTimezoneBrussels: 'Brussels',
    rightsStatusLabel: 'Decision status',
    rightsStatusMissing: 'Not recorded (blocked by default)',
    rightsStatusPresentPrefix: 'Recorded · version ',
    rightsAuthRefStatusLabel: 'Firm mandate reference',
    rightsAuthRefPresent: 'On file (never displayed)',
    rightsAuthRefAbsent: 'Not recorded',
    rightsPermProcess: 'Process (verify, extract text & OCR)',
    rightsPermExport: 'Export within this matter',
    rightsPermIndex: 'Index for matter search',
    rightsPermCrossMatter: 'Use across matters',
    rightsAllowed: 'Allowed',
    rightsBlocked: 'Blocked',
    rightsRestrictedByParent: 'Restricted by an earlier version',
    rightsParentMissingNotice:
      'Effective rights are currently blocked because an earlier version of this document has no recorded mandate yet. This version’s own saved decision is preserved below.',
    rightsParentMismatchNotice:
      'Effective rights are currently blocked because an earlier version of this document has a different origin or confidentiality classification. This version’s own saved decision is preserved below.',
    rightsInheritedHeading: 'Earlier versions also restricting this file',
    rightsInheritedNote:
      'A restriction saved on an earlier version continues to apply until updated there:',
    rightsFormLegend: 'Update this version’s recorded decision',
    rightsDerivedFormNote:
      'The boxes below start from this version’s own recorded decision, not the restricted effective view above. Restrictions on an earlier version still apply until updated there.',
    rightsRefInputLabel:
      'Firm mandate reference (engagement letter or mandate ID)',
    rightsRefInputPlaceholder: 'e.g. ENGAGEMENT-2026-041',
    rightsRefInputHint:
      'Required when processing is enabled (max 256 characters, no control characters). Stored privately on the server and never displayed back.',
    rightsRefReenterHint:
      'A reference is already on file. Re-enter your firm mandate reference to save a new version with processing enabled.',
    rightsPermissionsLegend: 'Permissions recorded for this version',
    rightsSubmitCreateBtn: 'Record processing rights (version 1)',
    rightsSubmitUpdatePrefix: 'Record update (version ',
    rightsSubmittingBtn: 'Recording rights…',
    rightsSavedNoticePrefix:
      'Processing rights saved and confirmed as version ',
    rightsSupersededNoticePrefix: 'Your update was saved as version ',
    rightsSupersededNoticeMid:
      ', but a newer version is already active now: version ',
    rightsReplayedNoticePrefix: 'Duplicate submission ignored for version ',
    rightsIdentifiersSummary: 'Technical identifiers',
    rightsErrorRefRequired:
      'Enter a non-empty firm mandate reference before enabling processing.',
    rightsErrorRefInvalid:
      'Firm mandate reference must be at most 256 characters and contain no control characters.',
    rightsLoadDenied:
      'Processing rights for this file are unavailable with your current permissions. Your workspace session remains active.',
    rightsLoadFailed:
      'Current processing rights could not be read. Refresh to inspect the latest saved state.',
    rightsWriteForbidden:
      'Your account does not have permission to change processing rights on this matter. Your workspace session remains active.',
    rightsWriteUnavailable:
      'This file version is no longer available for updating processing rights. Refresh to check the matter state.',
    rightsWriteConflict:
      'Another update was saved before yours. Refresh rights to review the latest version before saving again.',
    rightsWriteValidation:
      'These settings could not be saved. Check the firm mandate reference and selected permissions.',
    rightsWriteUnknown:
      'We could not confirm whether your update was saved. Retry unchanged to safely check without creating a duplicate, or refresh rights to check the latest saved state.',
    rightsErrorInvalidCommand:
      'This submission could not be validated locally. Check the firm mandate reference and try again.',
    rightsRetryUnchangedBtn: 'Retry unchanged submission',
    lunaConsentExpiryNote:
      'Authorization expires automatically after 5 minutes for this exact revision.',
    lunaConsentNotRecalledHint:
      'You can withdraw permission at any time; data already sent cannot be recalled from the external provider.',
    wordRoundtripNoTransfer:
      'No prior signed decision is carried forward to a new DOCX revision. Re-inspect every modified or affected finding before export.',
    mattersVersionLabel: 'Revision',
    mattersStateLabel: 'Recorded state',
    mattersCatalogNotice:
      'This development catalog lists up to 100 matters. Matter access does not grant permission to review, correct or export. Each request is authorized separately. Select a matter to browse preserved reports.',
    mattersLoadingNotice: 'Loading permitted matters…',
    mattersUnavailableNotice:
      'The matter catalog is unavailable. Refresh to try again. No cached matters are shown.',
    mattersEmptyNotice:
      'No permitted matters were returned. Ask your workspace owner to check your matter access, or refresh after access is granted.',
    mattersReturnedCountSuffix: 'returned matters',
    mattersPrevBtn: 'Previous matters',
    mattersNextBtn: 'Next matters',
    mattersPagesNav: 'Matter pages',
    reportsInvalidLinkNotice: 'This matter link is invalid.',
    reportsLoadingNotice: 'Loading preserved reports…',
    reportsUnavailableNotice:
      'Reports are unavailable for this matter. No cached reports are shown.',
    reportsRefreshBtn: 'Refresh reports',
    reportsFirstBtn: 'First reports',
    reportsNextBtn: 'Next reports',
    reportsPagesNav: 'Report pages',
    reportsTzLabel: '(Europe/Brussels)',
    rightsVersionWord: 'version',
    findingMatchScopeInline:
      'Literal check within the checked page representation only; legal reasoning and source authenticity are not assessed.',
    recheckDeltaAria: 'Delta-first recheck comparison',
    recheckNoTransferNotice:
      'Previous AI opinions and human decisions are never carried forward to a new draft revision. Re-inspect every changed or unresolved finding.',
    recheckFilterAria: 'Filter comparison rows',
    recheckFilterChanged: 'Changed & unresolved',
    recheckFilterAllPrev: 'All previous',
    recheckFilterAllCurr: 'All rechecked',
    recheckEmptyFilter: 'No findings match the current comparison filter.',
    recheckColStatus: 'Status',
    recheckColRef: 'Reference',
    recheckColPrev: 'Previous',
    recheckColCurr: 'Rechecked',
    recheckColInspect: 'Inspect',
    recheckStatusResolved: 'Resolved',
    recheckStatusNewlyBroken: 'Newly broken',
    recheckStatusChanged: 'Changed',
    recheckStatusStillUnresolved: 'Still unresolved',
    recheckStatusUnchanged: 'Unchanged',
    recheckStatusAdded: 'Added in recheck',
    recheckStatusRemoved:
      'Absent from recheck — verify whether fixed or re-identified',
    recheckTechDetailsSummary:
      'Technical comparison details, drift & raw coverage JSON',
    recheckOpenPrevPrefix: 'Open',
    recheckOpenPrevSuffix: 'in previous report',
    recheckOpenCurrSuffix: 'in rechecked report',
    recheckCountChanged: 'changed',
    recheckCountResolved: 'resolved',
    recheckCountNewlyBroken: 'newly broken',
    recheckCountStillUnresolved: 'still unresolved',
    recheckCountRemoved: 'absent',
    legalReasonExactMatch:
      'Quoted passage matches the stored article verbatim.',
    legalReasonQuoteMismatch:
      'Quoted passage does not match the stored article text.',
    legalReasonUnchecked:
      'Citation located in corpus; literal quotation comparison was not performed.',
    legalReasonUnknownPrefix: 'Engine reason',
    wbTabsLabel: 'Report workspace views',
    wbTabReview: 'Verification',
    wbTabCoverage: 'Coverage',
    wbTabLegal: 'Legal sources',
    wbTabAi: 'AI review',
    wbMobilePaneLabel: 'Reading pane',
    wbMobileQueue: 'Queue',
    wbMobileDraft: 'Draft',
    wbMobileSource: 'Source',
    wbCopyHash: 'Copy',
    wbCopiedHash: 'Copied',
    wbSnapshotShortLabel: 'Snapshot',
    wbCorpusShortLabel: 'Corpus',
    reportsEmptyBody:
      'No preserved reports were returned for this matter yet. Preserve your source bundle to start verification.',
    reportsEmptyCta: 'Start source intake for this matter',
    lawRoutesSummary: 'Named contracts and internal rules (not legislation)',
    lawUnassessedSummary: 'Unassessed article mentions detected in draft',
    legalTabCitations: 'Citations',
    legalTabExhibits: 'Exhibits',
    legalTabConditions: 'Conditions',
    legalTabRules: 'Rules',
    legalFilterAll: 'All',
  },
  fr: {
    resizeFindingsQueue: 'Redimensionner la liste des constats',
    resizeDraftSourcePanels:
      'Redimensionner les panneaux du projet et de la source',
    svAria: 'Inspection du PDF conservé',
    svOpening: 'Ouverture de la source autorisée…',
    svRefPageSpaces: 'Espaces de pagination de la référence',
    svMapConflict: 'Correspondance de pages contradictoire',
    svMapUnmapped: 'Non localisée',
    svOcrUnreliable:
      'L’OCR est peu fiable pour cette référence. Inspecter les pixels conservés : le texte extrait ne lève pas cette incertitude.',
    svRepresentationConflict:
      'Les représentations de la source sont contradictoires. Comparer les pixels conservés au texte littéral : l’état des constats reste inchangé.',
    svBrowsePage:
      'Vous consultez une autre page PDF. La référence vise la page PDF',
    svBrowsePageEnd:
      'les numéros imprimés et du dossier ci-dessus décrivent cette page de référence.',
    svLegacy:
      'Les zones matricielles anciennes et non prises en charge ne sont pas déduites.',
    svLegacyEnd:
      'zone(s) de ce rapport présentent une provenance non évaluée. Les contours superposés sont des aides à la navigation, non une évaluation ni une décision humaine.',
    svRasterOutline:
      'contour(s) d’image lié(s) à la source aligné(s) sur cette page.',
    svModes: 'Modes d’inspection de la source',
    svOriginalPixels: 'Pixels originaux',
    svHideOcrWords: 'Masquer les positions des mots OCR',
    svShowOcrWords: 'Afficher les positions des mots OCR',
    svOcrWordsAria: 'Mots OCR sur cette page',
    svOcrScope:
      'Les mots OCR dérivés et les positions numérotées servent à naviguer, non à prouver l’exactitude ni l’appui. Seules les positions valides disponibles sont affichées ; les omissions ne prouvent pas un OCR complet. Comparer avec les pixels conservés.',
    svOcrPositionMissing:
      'Certaines positions OCR ne peuvent pas être alignées sur cette page PDF et ne sont pas affichées.',
    svPageControls: 'Commandes de la page source',
    svSearchOccurrences:
      'emplacement(s) de texte dérivé sur cette page. Toutes les occurrences sont conservées ; aucune n’est une correspondance vérifiée.',
    svExploreOnly:
      'La page 1 est un point de départ d’exploration, pas une référence localisée.',
    svScroll: 'Page source défilable',
    svPixelsAria: 'Pixels de la page PDF conservée',
    svCanvasFallback:
      'Utiliser le texte extrait ci-dessous ou inspecter le document original.',
    svDerivedText: 'Texte extrait : dérivé, sans évaluation OCR ni de fidélité',
    svNoText:
      'Aucun texte sélectionnable n’a été extrait. Cela ne démontre ni la couverture OCR ni une vérification.',
    svGeometry: 'Géométrie de page et provenance',
    svRenderTimeout:
      'L’affichage de la page a dépassé le délai imparti. Rouvrir cette source pour réessayer.',
    svRenderFailed:
      'Cette page n’a pas pu être affichée. Réduire le zoom ou sélectionner une autre page.',
    covOriginalOpening: 'Ouverture de l’original autorisé.',
    covOriginalRenderedLead: 'Page PDF originale',
    covOriginalRenderedEnd:
      'affichée. Il s’agit d’une navigation dans la couverture, pas d’une référence localisée ni d’une revue.',
    covOriginalUnavailable:
      'Cette page de source conservée n’a pas pu être ouverte ou autorisée.',
    covOriginalAria: 'Source originale de couverture',
    covOriginalPdfTitle: 'Original conservé : page PDF',
    covOriginalClose: 'Fermer l’original de couverture',
    covOriginalScroll: 'Page de source de couverture défilable',
    covOriginalCanvas: 'Page PDF originale conservée',
    covDocxChecking: 'Contrôle de l’accès et des octets originaux.',
    covDocxDownloadStarted:
      'Téléchargement lancé. Le fichier enregistré échappe à la session de l’application.',
    covDocxDownloadUnavailable:
      'L’original conservé est indisponible ou les droits d’accès ont changé.',
    covDownloadDocx: 'Télécharger le DOCX original conservé',
    guardUnsupported:
      'Évaluation des termes sensibles non prise en charge. Consulter l’original.',
    guardAria: 'Avertissements du contrôle déterministe de reformulation',
    guardTitle: 'Contrôle des termes sensibles : appréciation humaine requise',
    guardScope:
      'Aucune vérification automatique des affirmations. Ces signaux lexicaux sont des avertissements, jamais des contradictions, des validations ni des localisations PDF authentifiées.',
    guardPhysicalPage: 'page PDF physique',
    guardNoPinpoint: 'localisation indisponible',
    guardHumanScope: 'Appui humain : non évalué par ce contrôle',
    guardTermsAria: 'Termes sensibles à examiner',
    guardTermMissing:
      'non trouvé dans le passage dérivé voisin ; inspecter les pixels originaux et les paragraphes adjacents',
    guardUnreliable:
      'Les termes sensibles n’ont pas pu être comparés de manière fiable. Inspecter la page originale et les preuves adjacentes.',
    guardNoDiscrepancy:
      'Aucun écart lexical identifié. Cela n’établit pas l’appui sémantique.',
    guardUnassessed: 'Termes sensibles non évalués du projet',
    guardInspectAria:
      'Termes sensibles nécessitant l’examen de la source originale',
    guardDraftOnly:
      'Ces termes ont été extraits uniquement du projet, et leur absence d’une pièce originale n’a pas été confirmée.',
    guardLimits: 'Limites du contrôle',
    guardAdjacentContext: 'Lire le contexte dérivé de la source adjacente',
    guardDerivedOnly:
      'Texte dérivé de la page, uniquement pour la navigation. Le PDF original reste la référence pour l’inspection.',
    sourceEvidenceWidth: 'Largeur du panneau de la source',
    preferredSourceWidth: 'Largeur souhaitée du panneau de la source',
    covDetected: 'Références détectées',
    covChecked: 'Identité et localisation contrôlées',
    covUnresolved: 'Non résolues',
    covUnsupported: 'Notation non prise en charge',
    covRegions: 'Zones DOCX non traitées',
    covInvPending: 'Anomalies du bordereau en attente',
    covKnownSource: 'Pages de source connues',
    covTotalSource: 'Nombre total de pages de source',
    covOcrPages: 'Pages traitées par OCR',
    covFailedPages: 'Pages en échec ou non traitées',
    covVisualPages: 'Pages contrôlées visuellement',
    covVisualUnassessed: 'Constats visuels non évalués',
    covTitle: 'Couverture et exclusions',
    covDenominator:
      'Ces dénominateurs décrivent le périmètre évalué, non le bien-fondé juridique ni l’exhaustivité de la détection.',
    covNotSupplied: 'Non renseigné',
    covRecall:
      'L’exhaustivité de la détection des références n’a pas été mesurée : leur absence ne prouve pas que toutes les affirmations ont été contrôlées.',
    covPartialDocx:
      'La couverture du texte DOCX est partielle ou inconnue. Les zones non prises en charge peuvent contenir d’autres affirmations.',
    covDocxRegionTitle: 'Couverture des zones DOCX',
    covRegionUnknown: 'La couverture des zones est indisponible ou inconnue.',
    covRegionInvalid:
      'Certaines zones ne peuvent pas être affichées de façon sûre.',
    covRegionLimited: 'Seules les 1 000 premières zones sont affichées.',
    covRegionEmpty:
      'Aucune zone n’est disponible. Cela ne prouve pas que la couverture est complète.',
    covRegionAria: 'Zones de couverture DOCX',
    covOpenRefRegion: 'Ouvrir la référence détectée dans cette zone',
    covNoRegionRef:
      'Aucune référence détectée ne permet de naviguer dans cette zone.',
    covRegionScope:
      'L’extraction du texte, l’inspection visuelle et la possibilité de modification sont distinctes : une zone listée n’est pas un constat vérifié.',
    covNoDocx:
      'L’accès au DOCX original conservé est indisponible pour ce rapport.',
    covSourceProcessing: 'Traitement des pages de source',
    covPageUnknown:
      'Le total des pages de source est indisponible, inconnu ou incohérent.',
    covPageInvalid:
      'Certaines pages ne peuvent pas être affichées de façon sûre.',
    covPageLimited: 'Seules les 1 000 premières pages sont affichées.',
    covPageEmpty: 'Aucune entrée de page de source n’est disponible.',
    covPageAria: 'Registre de traitement des pages de source',
    covOpenRefPage: 'Ouvrir la référence sur cette page de source',
    covNoPageRef:
      'Aucune référence localisée n’est disponible pour cette page de source.',
    covPageUnavailable:
      'L’accès à la page PDF conservée est indisponible pour cette entrée.',
    covProcessingScope:
      'Le traitement d’une page ne prouve ni l’identité de la source, ni sa fidélité, ni sa validation humaine.',
    covMachineRecord: 'Relevé de couverture lisible par machine',
    covState: 'État',
    covReason: 'Motif',
    covSourceVersion: 'Version de la source',
    covPdfPage: 'Page PDF',
    covProcessing: 'Traitement',
    covOpenPdf: 'Ouvrir la page PDF conservée',
    quoteHideHighlights: 'Masquer le surlignage du texte exact',
    quoteShowHighlights: 'Surligner les occurrences exactes',
    quoteHighlightScope:
      'occurrences exactes dans le texte dérivé fourni. Le surlignage sert uniquement à naviguer dans le texte : il ne localise pas une source vérifiée.',
    quoteDerivedScope:
      'Texte dérivé de la page : il peut contenir des erreurs OCR et n’identifie pas un recadrage vérifié.',
    quotePartial: 'Le texte fourni peut être incomplet.',
    primaryWorkspaceNavigation: 'Espace de travail',
    matterWorkflowNavigation: 'Parcours du dossier',
    sessionRecoveryLabel: 'Reprise de session',
    sessionRecoveryNotice:
      'Votre session précédente est terminée. Les vues privées ont été effacées. Vous pouvez rouvrir le dossier après un nouveau contrôle d’accès.',
    sessionRecoveryOpen: 'Rouvrir le dossier précédent',
    sessionRecoveryDismiss: 'Fermer la reprise',
    visualReviewUnavailable:
      'Les métadonnées de contrôle visuel sont indisponibles. La décision humaine est désactivée pour cette révision.',
    skip: 'Aller au contenu',
    brandSubtitle: 'Couche de contrôle avant dépôt',
    endSession: 'Fermer la session',
    languageLabel: 'Langue de l’interface',
    navMatter: 'Dossier',
    navVerification: 'Contrôle pièces',
    navLegal: 'Articles cités',
    navExport: 'Export',
    footer: 'Socle de développement · Recette synthétique uniquement',
    signInEyebrow: 'Revue confidentielle des preuves',
    signInTitle: 'Ouvrir votre session de travail',
    signInLead:
      'Connectez-vous à votre espace. Votre compte doit disposer des droits sur chaque dossier.',
    reviewHeading: 'Contrôle des pièces et citations',
    findingsHeading: 'Constats',
    filterAttention: 'À traiter',
    filterAll: 'Tout afficher',
    searchPlaceholder: 'Rechercher un renvoi',
    searchLabel: 'Filtrer les renvois (session en cours)',
    selectedReference: 'Constat sélectionné',
    draftHeading: 'Conclusions',
    sourceEvidenceHeading: 'Pièce originale',
    splitView: 'Vue partagée',
    draftFocus: 'Conclusions',
    sourceFocus: 'Source PDF',
    sourcePixelsHeading: 'Page originale conservée',
    scopeLimits: 'Périmètre et limites',
    refPdfPage: 'Page PDF',
    printedPage: 'Page imprimée',
    bundlePage: 'Page dossier',
    returnToRefPage: 'Revenir à la page citée',
    findOnPage: 'Rechercher sur cette page',
    findOnPagePlaceholder: 'Rechercher sur la page…',
    clearPageSearch: 'Effacer la recherche',
    hideBoxes: 'Masquer les repères',
    showBoxes: 'Afficher les repères',
    sourcePageRendered: 'Page originale affichée.',
    renderingSourcePage: 'Chargement de la page originale…',
    legalTitle: 'Articles du corpus juridique choisi',
    legalBack: 'Retour aux rapports conservés',
    legalAll: 'Tous les constats',
    legalCompare: 'Comparer avec l’article conservé',
    legalHide: 'Masquer l’article conservé',
    legalDraft: 'Extrait des conclusions',
    lawLocatorUnchecked:
      'Le texte de cet article ne vérifie pas la subdivision citée. Contrôlez cet emplacement.',
    lawEditionDetails: 'Examiner cette édition',
    lawReadConsolidation: 'Afficher ou masquer la consolidation relue',
    lawPublication: "Publication d'origine",
    lawCheckOriginal: 'Vérifier l’accès et télécharger le PDF original',
    lawOriginalUnavailable:
      'La source ou l’autorisation de téléchargement n’est pas disponible.',
    lawPdfPage: 'Page physique du PDF :',
    lawFrozenHelp:
      'Cette copie est celle du contrôle. Une citation conforme ne prouve pas que la règle s’applique.',
    lawArticleEdition: 'Acte, article, langue et édition',
    lawCapture: 'Date de capture',
    lawSourceKind: 'Type de source conservée',
    lawSynthetic: 'Source de test fictive',
    lawConsolidated: 'Consolidation, non une publication originale',
    lawCaptureOnly: 'Copie conservée ; autorité de publication non confirmée',
    lawCaptureHash: 'SHA-256 du fichier capturé',
    lawTextHash: 'SHA-256 du texte de l’article',
    lawPackHash: 'SHA-256 du corpus',
    lawRecordedSource: 'Adresse de la source enregistrée',
    lawCompareFrozen: 'Comparer les éditions législatives',
    lawCompareLimit:
      'Chaque version montre sa propre édition conservée. La comparaison ne sélectionne pas de source et ne détermine pas quelle loi s’applique.',
    lawPreviousEdition: 'Avant correction',
    lawRecheckedEdition: 'Après recontrôle',
    lawSnapshotId: 'Instantané du contrôle',
    lawEditionNotBound: 'Édition non établie',
    legalStored: 'Texte conservé dans le corpus',
    legalRulesHeading: 'Règles d’adéquation sur faits déclarés',
    legalCoverage: 'Couverture et limites d’analyse',
    legalReviewTitle: 'Décision de l’avocat',
    legalReviewLead:
      'Appréciation humaine liée à ce constat. Elle ne modifie pas le constat technique et n’autorise pas automatiquement le dépôt.',
    legalStatementLabel: 'Décision',
    legalReasonLabel: 'Motif (obligatoire)',
    legalRecordBtn: 'Enregistrer la décision',
    dimIdentity: 'Identité pièce',
    dimPageMapping: 'Pagination',
    dimFidelity: 'Fidélité citation',
    dimHumanSupport: 'Décision humaine',
    catCorrespondance: 'Correspondance constatée',
    catEcart: 'Écart constaté',
    catImpossible: 'Contrôle impossible',
    catAppreciation: 'Appréciation requise',
    legalPass: 'Correspondance constatée',
    legalArgumentNotChecked: 'Argument non vérifié',
    legalPassReference: 'Citation conforme au texte conservé',
    legalFail: 'Écart constaté',
    legalUnverified: 'Absent du corpus choisi',
    legalUndetermined: 'Indéterminé (à examiner)',
    journeyCaption: 'Parcours du dossier',
    journeyNote: 'La navigation n’établit pas l’achèvement de la revue',
    step1: 'Dossier et import',
    step2: 'Confirmer le bordereau',
    step3: 'Contrôle et couverture',
    step4: 'Revue des preuves',
    step5: 'Correction et recontrôle',
    step6: 'Clôture et export',
    step7: 'Réouverture historique',
    linkExports: 'Exports revus et téléchargements historiques',
    linkEditDocx: 'Éditer le candidat DOCX courant (non figé)',
    linkReconfirmInv: 'Reconfirmer le bordereau et la pagination',
    reviewSubtitle:
      'Chaque constat décrit un contrôle distinct. L’appréciation de l’avocat reste séparée.',
    snapshotCurrentNotice:
      'Inspection de la version courante. Les décisions de l’avocat restent distinctes du rendu de la source.',
    snapshotHistoricalNotice:
      'Version historique en lecture seule. Les droits courants ont été vérifiés, mais cette version ne peut être modifiée ni exportée comme courante.',
    queueAttentionCount: 'constat(s) à examiner sur',
    queueDetectedSuffix:
      'renvois détectés. Consulter la couverture séparément.',
    queueFilteredSuffix: 'renvoi(s) affiché(s) dans ce filtre.',
    queueShortcutHint:
      'Sur un renvoi sélectionné : J/K pour suivant/précédent, Espace pour inspecter. Aucun raccourci n’enregistre de décision.',
    queueNoFlag: 'Aucun écart machine signalé',
    readingSplitNote:
      'Revue à trois volets : conclusions conservées et pièce originale restent séparées. Faites glisser le séparateur ou utilisez les flèches.',
    readingDraftNote:
      'Vue conclusions. La pièce originale est masquée, pas vérifiée ni écartée.',
    readingSourceNote:
      'Vue source. La page originale conservée fait foi pour l’inspection.',
    sourceWidthLabel: 'Largeur du volet source :',
    restoreSourceWidth: 'Réinitialiser (400px)',
    draftPaneSubtitle: 'DOCX conservé · contexte extrait',
    originalPdfTag: 'PDF original',
    draftContextTitle: 'Contexte conservé dans les conclusions DOCX',
    draftContextNotice:
      'Texte brut extrait et borné, sans pagination Word ni modification du document original.',
    draftContextLoading: 'Chargement du contexte des conclusions…',
    draftContextUnavailable:
      'Contexte des conclusions indisponible ; ne pas présumer l’emplacement exact.',
    draftAnchorUnsupported:
      'Ancrage ambigu ou non pris en charge dans le Word. Ne pas présumer le premier paragraphe correspondant.',
    quoteCardTitle: 'Citation et texte dérivé de la source',
    noGuardedTermNotice:
      'Ce rapport figé ne comporte pas de contrôle de termes réservés. Inspectez la pièce originale et son contexte avant de décider.',
    quoteCompareHint:
      'Comparez ce texte avec la page originale affichée à droite. Une correspondance littérale ne vaut pas validation juridique.',
    quoteInDraftHeading: 'Citation dans les conclusions',
    quoteUnavailable: 'Aucune citation prise en charge dans ce rapport.',
    extractedSourceHeading: 'Texte extrait de la source',
    extractedSourceUnavailable:
      'Texte extrait indisponible ou non pris en charge. Inspectez la page originale.',
    translationNotice:
      'Traduction à apprécier par l’avocat : les conclusions et la pièce sont dans des langues différentes.',
    notSupplied: 'Non renseignée',
    pdfPageLabel: 'Page PDF',
    ofWord: 'sur',
    zoomWord: 'Zoom',
    refPageMappingLabel: 'Pagination :',
    sourceScopeBody:
      'L’inspection de la source ne modifie ni l’identité, ni la pagination, ni la fidélité, ni la décision humaine. Le texte extrait et les repères sont des aides de navigation.',
    legalCorpusPrefix: 'Corpus choisi :',
    legalCorpusArticles: 'articles, pack',
    legalCorpusDisclaimer:
      'Aucune garantie d’applicabilité ni de vigueur actuelle n’est émise.',
    dossierPossibleOverstatement: 'Règle possiblement exagérée',
    dossierOverstatementHelp:
      'Le projet présente le déplacement de la charge de la preuve comme automatique. Le texte cité confère un pouvoir au juge dans des circonstances exceptionnelles. L’applicabilité reste à vérifier par un juriste.',
    dossierQuotedModalHelp:
      'Le projet présente une faculté comme une obligation. Vérifiez le texte exact et son applicabilité.',
    dossierQuotedConditionHelp:
      'Une condition ou une exception du texte cité n’apparaît pas dans cette conclusion. Vérifiez-la dans son contexte avant de vous appuyer sur la conclusion.',
    dossierLegalReview: 'Examiner ce constat juridique',
    dossierLegalInspected:
      'J’ai examiné la citation figée et sa source ou la limite indiquée.',
    claimCoverageTitle: 'Couverture des conclusions',
    pleadingEvidenceTitle: 'Passages avec renvois',
    pleadingEvidenceCaution:
      'Le lien indique où chercher. Il ne confirme pas que la source étaye l’affirmation.',
    pleadingEvidenceNoLink:
      'Un renvoi a été détecté, mais aucun lien exact n’a pu être établi.',
    pleadingEvidenceUnresolved:
      'Source non résolue dans cette version du dossier',
    pleadingEvidenceOmitted: 'Autres liens non affichés',
    pleadingEvidenceNoPage: 'Page PDF non vérifiée',
    pleadingEvidenceOpenPage: 'Ouvrir la page du PDF original',
    pleadingEvidenceFactCue: 'Affirmation factuelle possible',
    argumentReviewTitle: 'Relire les affirmations séparément',
    argumentReviewScope:
      'Repérage limité à certaines formulations. Aucun résultat ne confirme un fait, un fondement juridique ou une couverture complète.',
    argumentFact: 'Affirmation factuelle',
    argumentConclusion: 'Conclusion juridique',
    argumentNoReference: 'Aucun renvoi détecté dans cette affirmation',
    argumentFactUnverified: 'Renvoi détecté ; preuve du fait non vérifiée',
    argumentConditionConflict:
      'Conflit possible avec une condition de préavis dans le texte cité',
    argumentManual: 'Signaler une affirmation omise',
    exhibitLeadSearch: 'Chercher des passages dans les pièces',
    exhibitLeadSelectPhrase:
      'Sélectionnez un passage exact dans le texte ci-dessous.',
    exhibitLeadSearchPhrase: 'Chercher la sélection',
    exhibitLeadChangePhrase: 'Choisir un autre passage',
    exhibitLeadPhraseInvalid:
      'Sélectionnez au moins 5 mots entiers, de 24 à 200 caractères, dans une seule phrase.',
    exhibitLeadScope:
      'Passages PDF qui reprennent les mêmes références ou un passage textuel exact. Ce sont des pistes, pas des preuves.',
    exhibitLeadNoIdentifier:
      'Ni référence reconnue ni citation assez longue. Aucune recherche dans les pièces.',
    exhibitLeadNone:
      'Aucune référence ni passage exact retrouvé dans les pages parcourues.',
    exhibitLeadPartial:
      'Recherche incomplète. Des pages, fichiers ou résultats peuvent manquer.',
    exhibitLeadPage: 'Ouvrir la page PDF',
    exhibitGapSignature:
      'Ce passage montre un envoi pour signature, pas une signature. Chercher une preuve ultérieure.',
    exhibitGapDelivery:
      'Ce passage montre un envoi, pas une livraison. Chercher une preuve de livraison.',
    exhibitGapPayment:
      'Ce passage montre l’envoi de la facture, pas son paiement. Chercher une preuve de paiement.',
    exhibitLeadCompare: 'Comparer l’affirmation et la pièce',
    exhibitLeadClaim: 'Affirmation dans les conclusions',
    exhibitLeadExcerpt: 'Passage sélectionné dans la pièce',
    exhibitLeadOriginalTitle: 'Page du PDF original',
    exhibitLeadNoDecision:
      'Consultation uniquement. Aucune décision de revue n’a été enregistrée.',
    recheckExhibitChanges: 'Évolution des pièces entre les rapports',
    recheckExhibitChangesUnavailable: 'Impossible de comparer les pièces.',
    recheckParagraphCompare: 'Texte des paragraphes',
    recheckParagraphRun: 'Comparer les paragraphes Word',
    recheckParagraphLimits:
      'Comparaison mot à mot du corps du document. Un texte différent peut être une reformulation. Aucune décision de revue n’est reprise.',
    recheckParagraphUnavailable:
      'La comparaison des paragraphes n’est pas disponible pour ces versions.',
    recheckParagraphPrevious: 'Texte précédent sans correspondance exacte',
    recheckParagraphCurrent: 'Texte actuel sans correspondance exacte',
    recheckRequestWording: 'Demandes de la version précédente à vérifier',
    recheckRequestWordingLimits:
      'Leur formulation ne réapparaît pas à l’identique. Vérifier si chaque demande a été reformulée ou omise.',
    recheckParagraphNotShown: 'Extraits supplémentaires non affichés',
    recheckExhibitChangesNone:
      'Aucune version de pièce ni aucun contenu de fichier ne diffère entre ces rapports.',
    recheckExhibitChangesScope:
      'Cette comparaison porte sur les fichiers des deux rapports. Elle ne reporte aucune validation antérieure.',
    recheckExhibitChanged: 'Version ou contenu différent',
    recheckExhibitAdded: 'Ajoutée dans ce rapport',
    recheckExhibitRemoved: 'Absente de ce rapport',
    exhibitLeadError:
      'Impossible d’ouvrir cet élément. Si le dossier a changé, relancez la vérification.',
    argumentManualScope:
      'Marquez un extrait exact pour cette session uniquement. Il ne sera ni enregistré ni exporté.',
    argumentPassage: 'Passage Word',
    argumentSelectedPassage: 'Passage sélectionné en entier',
    argumentUseSelection: 'Utiliser le texte sélectionné',
    argumentSelectText:
      'Sélectionnez d’abord du texte dans le passage complet.',
    argumentChoose: 'Choisir un passage',
    argumentExactExcerpt: 'Extrait exact du passage sélectionné',
    argumentAdd: 'Marquer un extrait',
    argumentInvalid:
      "L'extrait exact doit apparaître une seule fois dans le passage sélectionné.",
    claimCoverageScope:
      'Liste les passages repérés dans le texte Word pris en charge, avec ou sans renvoi. Un renvoi aide à trouver une source, mais ne valide pas l’affirmation.',
    wordParagraphScanCount: 'Paragraphes repérés dans les zones Word lues',
    wordParagraphScanUnavailable:
      'Ce rapport ne contient aucun décompte de paragraphes.',
    wordParagraphScanPartial: 'Certaines zones Word n’ont pas été lues.',
    wordParagraphScanLimit:
      'Ce décompte ne constitue pas une relecture par un avocat.',
    wordParagraphScanComparison:
      'Des nombres identiques ne prouvent pas que les paragraphes sont les mêmes. Aucune décision n’est reportée.',
    paragraphInventoryTitle: 'Inventaire des paragraphes',
    paragraphInventoryScope:
      'Ces aperçus proviennent du texte Word pris en charge, y compris le texte extrait des tableaux. Ils ne montrent ni la mise en page, ni tout le contenu, ni le contrôle des affirmations. Consultez l’original.',
    paragraphInventoryNotListed: 'Paragraphes non affichés',
    paragraphInventoryUnreviewed: 'Non relu',
    paragraphInventoryNoText: 'Aucun texte extrait',
    paragraphInspectionOpen: 'Examiner le paragraphe entier',
    paragraphInspectionClose: 'Fermer le paragraphe',
    paragraphInspectionScope:
      'Texte extrait du Word conservé. Ce n’est ni le rendu Word ni une décision enregistrée.',
    paragraphInspectionUnavailable:
      'Impossible d’examiner ce paragraphe sur cette version. Il reste non vérifié.',
    reconciliationTitle: 'Rapprochement des pièces',
    reconciliationScope:
      'Compare les renvois détectés dans les conclusions, les entrées détectées dans le bordereau et les pièces déposées. Certains renvois peuvent passer inaperçus. Le contenu des pièces n’est pas contrôlé.',
    reconciliationDetected: 'Renvois distincts détectés',
    reconciliationListed: 'Entrées détectées dans le bordereau',
    reconciliationUploaded: 'Pièces déposées',
    reconciliationNeedsBinding:
      'Le rapprochement des pièces nécessite un bordereau lisible et des liens confirmés.',
    reconciliationUnavailable: 'Non disponible',
    reconciliationOmitted: 'Autres écarts non affichés',
    reconciliationNoRows:
      'Aucun écart détecté dans le périmètre disponible. Cela ne vaut pas validation.',
    reconciliationCitedNotListed: 'Renvoi détecté absent du bordereau analysé',
    reconciliationLabelDiffers: 'Libellé différent pour le même numéro',
    reconciliationNotationDiffers: 'Notation du numéro différente',
    reconciliationAmbiguous: 'Liens contradictoires pour cette entrée',
    reconciliationUnbound: 'Entrée sans lien confirmé vers une pièce déposée',
    reconciliationMissingUpload: 'Pièce liée absente de ce dossier',
    reconciliationUploadUnlabelled: 'Pièce déposée sans libellé confirmé',
    reconciliationNotDetected:
      'Pièce non repérée dans les conclusions analysées',
    reconciliationGroupedReview:
      'Vérifiez ces références qui semblent groupées. En attendant, CaseProof ne signale pas de pièces téléversées comme non détectées.',
    reconciliationGroupedOmitted: 'Autres groupes non affichés',
    reconciliationUnscanned:
      'Le texte principal des conclusions n’a pas été analysé. CaseProof ne peut pas signaler de pièces non repérées dans les conclusions.',
    crossExhibitTitle: 'Rapprochement inter-pièces (indicatif)',
    crossExhibitScope:
      'Compare les événements datés, identifiants de transaction, montants décimaux et parties entre pièces autorisées. Strictement indicatif : ne confirme jamais un fait juridique et ne remplace pas la revue humaine.',
    crossExhibitUnavailable:
      'Les données de rapprochement inter-pièces n’ont pas pu être validées.',
    crossExhibitSourcesScanned: 'Pièces autorisées analysées',
    crossExhibitPagesScanned: 'Pages analysées',
    crossExhibitContradictionsCount: 'Séquences contradictoires',
    crossExhibitWarningsCount: 'Alertes non résolues',
    crossExhibitCorroboratedCount: 'Séquences concordantes',
    crossExhibitTruncated:
      'Les limites d’analyse ont été atteintes ; d’autres pages ou événements n’ont pas été examinés.',
    crossExhibitOmitted: 'Autres séquences non affichées',
    crossExhibitExcludedTitle: 'Pages de pièces exclues',
    crossExhibitNoClusters:
      'Aucune séquence inter-pièces n’a été reliée sur deux pièces ou plus. Cela ne vaut pas validation.',
    crossExhibitClustersAria: 'Séquences d’événements inter-pièces',
    crossExhibitTimelineAria: 'Passages sources chronologiques',
    crossExhibitContradictory:
      'Preuves contradictoires — revue humaine requise',
    crossExhibitWarning: 'Alerte non résolue — revue humaine requise',
    crossExhibitCorroborated:
      'Concordance inter-pièces — revue humaine toujours requise',
    crossExhibitHumanRequired: 'Revue humaine requise',
    crossExhibitMatchedIds: 'Références rapprochées',
    crossExhibitMatchedAmounts: 'Montants',
    crossExhibitMatchedParties: 'Parties',
    crossExhibitOcrOrigin: 'Scan OCR fiable (vérifier l’original)',
    crossExhibitOpenFinding: 'Ouvrir la citation liée',
    claimCoverageRun: 'Repérer les passages à relire',
    claimCoverageLoading: 'Analyse de la version conservée.',
    claimCoverageError:
      'Impossible d’analyser cette version. Ouvrez la dernière version contrôlée et réessayez.',
    claimCoveragePassages: 'Passages listés',
    claimCoverageReferenced: 'Renvoi détecté ou relié à une source',
    claimCoverageSupportUnknown: 'Affirmation non vérifiée sur le fond',
    claimCoverageBody: 'Texte principal',
    claimCoverageFootnotes: 'Notes de bas de page',
    claimCoverageEndnotes: 'Notes de fin',
    claimCoverageOtherPart: 'Autre texte Word',
    claimCoverageMissing: 'Aucun renvoi détecté dans le passage',
    claimCoveragePartial:
      'Analyse incomplète. D’autres passages peuvent nécessiter une relecture.',
    claimCoverageOmitted: 'Passages non affichés',
    claimCoverageUnscanned: 'Parties du document non analysées',
    claimCoverageNoGaps:
      'Aucun passage de ce type n’est affiché. Cela ne signifie pas que toutes les affirmations ont été contrôlées.',
    claimCoveragePrevious: 'Passages précédents',
    claimCoverageNext: 'Passages suivants',
    claimCoveragePriority: 'Passages prioritaires selon leur formulation',
    claimCoveragePriorityCaution:
      'Ces indices reposent uniquement sur la formulation. Ce ne sont pas des constats, et d’autres passages peuvent rester importants.',
    claimCoverageLegalCue: 'Conclusion juridique possible',
    claimCoverageDisputeCue: 'Formulation contestant un fait',
    claimCoverageNoNearby: 'Aucun renvoi proche détecté',
    claimCoverageNearby: 'Renvois dans les passages voisins',
    claimCoverageNearbyCaution:
      'Ces passages sont voisins dans le projet. CaseProof n’a pas établi quel renvoi s’applique ni s’il étaye l’affirmation.',
    claimCoverageBefore: 'Passage précédent',
    claimCoverageAfter: 'Passage suivant',
    modelAdviceTitle: 'Avis indépendant du modèle',
    modelAdviceDisclosure:
      'Lancez ce contrôle uniquement si vous souhaitez transmettre l’extrait du projet et le texte juridique figé à',
    modelAdviceNonAuthoritative:
      'Avis uniquement. Il ne modifie pas le rapport, n’enregistre aucune décision et n’autorise pas sa diffusion.',
    modelAdviceRun: 'Demander un avis au modèle',
    modelClaimPreview: 'Voir le paragraphe suivant extrait',
    modelClaimCaution:
      'Relisez le passage exact et la source avant l’envoi. La proximité ne prouve pas que la citation s’applique.',
    modelClaimUnavailable: 'Aucun paragraphe suivant admissible.',
    modelClaimNoConsent:
      'Ce paragraphe précis n’est pas autorisé pour le contrôle par modèle.',
    modelClaimRun: 'Envoyer ce paragraphe pour contrôle',
    modelAdvicePending: 'Contrôle des extraits exacts…',
    modelAdviceUnavailable:
      'Aucun avis du modèle n’a pu être vérifié. Aucun nouvel essai automatique.',
    modelAdviceMissing_annex:
      'Une annexe manque dans cet extrait. Consultez-la avant d’évaluer l’affirmation.',
    modelAdviceMissing_receipt:
      'Un récépissé manque dans cet extrait. Consultez-le avant d’évaluer l’affirmation.',
    modelAdviceMissing_definition:
      'Une définition manque dans cet extrait. Consultez-la avant d’évaluer l’affirmation.',
    modelAdviceUncertainRelevance:
      'Le modèle n’a pas pu identifier de passage pertinent de façon fiable. Comparez l’affirmation à la source.',
    modelAdvice_possible_overstatement: 'Possible exagération de la règle',
    modelAdvice_possibly_unsupported:
      'La source n’établit peut-être pas cette affirmation',
    modelAdviceInsufficientSource:
      'Aucun passage pertinent n’a été identifié dans le texte fourni. Vérifiez que la bonne source est jointe avant d’évaluer cette affirmation.',
    modelAdviceUnresolvedConditions:
      'L’IA ne signale aucun problème, mais le contrôle juridique reste indéterminé. Vérifiez les conditions applicables dans la source.',
    modelAdvice_no_issue_suggested:
      'Aucun problème signalé ; ce n’est pas une validation juridique',
    lunaDeepReviewTitle: 'Passages à relire',
    lunaVerifyTitle: 'Vérifier le dossier',
    lunaEngineOnly: 'Vérifier avec le moteur uniquement',
    lunaConsentDraftDisclosure:
      'En choisissant « Vérifier le dossier », vous autorisez CaseProof à transmettre le texte principal de cette version Word, par blocs de taille limitée, à',
    lunaConsentDraftScope:
      'L’analyse signale des passages à relire. Aucun fichier original ni aucune pièce n’est envoyé. Cette autorisation concerne uniquement cette révision et peut être retirée.',
    lunaConsentInventoryUnconfirmed:
      'L’inventaire n’est pas confirmé. Le rapport affichera cette limite.',
    lunaSelectedConsentDisclosure:
      'Cette action autorise CaseProof à transmettre l’affirmation citée et un extrait de sa source de référence à',
    lunaSelectedConsentScope:
      'L’autorisation concerne uniquement cette affirmation. Cet avis ne modifie pas le constat du moteur.',
    lunaConsentNotConfirmed:
      'Le rapport du moteur est disponible. L’autorisation de l’analyse complémentaire n’a pas pu être confirmée.',
    lunaWithdrawConsent: 'Retirer l’autorisation d’analyse',
    lunaConsentWithdrawn:
      'Autorisation retirée pour cette révision et ses affirmations sélectionnées. Les données déjà transmises ne sont pas rappelées.',
    lunaConsentWithdrawalUnconfirmed:
      'Le retrait n’a pas pu être confirmé. L’autorisation peut toujours être active.',
    lunaNotAvailable:
      'L’analyse complémentaire n’est pas disponible pour cette révision. Les constats du moteur restent accessibles.',
    lunaStale:
      'Cette révision n’est plus à jour. Ouvrez le dernier rapport avant de poursuivre la revue.',
    lunaPartial:
      'Analyse partielle. Les passages déjà repérés sont affichés ci-dessous.',
    lunaRefresh: 'Actualiser le suivi',
    lunaDeepReviewUnavailable_run_in_progress:
      'Une analyse de cette révision est déjà en cours. Actualisez le suivi pour retrouver son résultat.',
    lunaDeepReviewUnavailable_outcome_unknown:
      'Le résultat du dernier appel n’est pas confirmé. Aucun nouvel appel automatique ne sera envoyé.',
    lunaDeepReviewUnavailable_result_expired:
      'L’analyse enregistrée a expiré. Elle ne constitue pas un résultat pour cette revue.',
    lunaDeepReviewUnavailable_settings_conflict:
      'Une analyse de cette révision existe avec d’autres paramètres. Aucune seconde analyse n’a été lancée.',
    lunaBodyOnly:
      'La couverture porte uniquement sur le texte principal du document Word. Elle ne valide ni les pièces ni le reste du dossier.',

    engineVerifiedFindingsTitle: 'Constats vérifiés par le moteur',
    lunaDeepReviewNotVerifiedNotice:
      'Analysé par Luna ne signifie pas vérifié ni conforme. Les rejets du moteur restent visibles et inchangés.',
    lunaDeepReviewRunning:
      'Analyse complémentaire des passages en cours en arrière-plan…',
    lunaDeepReviewError:
      'L’analyse complémentaire n’a pas pu aboutir. Les constats déterministes du moteur restent inchangés.',
    lunaDeepReviewUnavailable_authorization_missing:
      'Analyse complémentaire non lancée : aucune autorisation enregistrée ne couvre cette révision. Les constats du moteur restent disponibles.',
    lunaDeepReviewUnavailable_budget_exhausted:
      'Analyse complémentaire arrêtée : plafond de budget atteint. Les paragraphes restants sont marqués « Non examiné » ; les constats du moteur restent disponibles.',
    lunaDeepReviewUnavailable_provider_error:
      'L’analyse complémentaire n’a pas abouti suite à une erreur du prestataire. Les constats du moteur restent disponibles.',
    lunaCoverageAnalyzed: 'Analysé par Luna',
    lunaCoverageNotExamined: 'Non examiné',
    lunaCoverageInterrupted: 'Analyse interrompue',
    lunaMetricsPass1: 'Candidats passe 1',
    lunaMetricsPass2: 'Omissions ajoutées passe 2',
    lunaQueueEmpty: 'Aucune affirmation candidate pour cette révision.',
    lunaBadgePass1: 'Passe 1',
    lunaBadgePass2: 'Omission passe 2',
    lunaTier1Immutable: 'Constat moteur (inchangé)',
    lunaNoAiAdviceYet: 'Sans avis IA',
    lunaSelectForDecision1: 'Examiner le lien avec la source',
    lunaAdviceUnavailableInsufficientSource:
      'Avis impossible : source insuffisante',
    lunaAdviceSkippedTier1Caught: 'Déjà détecté par le moteur (aucun appel IA)',
    lunaClientSummary:
      'CaseProof vérifie les références et les pièces ; l’IA signale les raisonnements à relire ; vous décidez avant le dépôt.',
    lunaReviewSideBySide:
      'Revue avocat : constats du moteur et avis IA séparés',
    lunaFilterAll: 'Tous',
    lunaFilterPass1: 'Passe 1',
    lunaCompare: 'Avis divergents pour cette affirmation. Comparez les pièces.',
    lunaFilterPass2: 'Omissions passe 2',
    lunaFilterUncited: 'Sans source citée',
    lunaFilterEligible: 'Éligibles Decision-1',
    lunaParagraphLedgerTitle: 'Couverture détaillée par paragraphe',
    lunaUnscannedParts: 'Régions Word non scannées',
    lunaQualifierWarning:
      'Avis non demandé : cet extrait omet une réserve ou une exception. Relisez le paragraphe entier.',
    lunaTier1RejectionBanner:
      'Un rejet du moteur ne peut jamais être levé ou rendu conforme par un avis IA.',
    lunaExhibitDecision1Run:
      'Demander un avis Decision-1 sur la page de pièce vérifiée',
    lunaAiTier1ConflictBanner:
      'Conflit : Decision-1 ne signale rien, mais le rejet du moteur reste visible et inchangé.',
    dossierLegalScope:
      'Contrôle sur le corpus figé de ce rapport. Le soutien des affirmations et l’applicabilité n’ont pas été évalués.',
    lawNamedDocuments:
      'Comparer ces références au document nommé. Ce repérage n’identifie et ne vérifie aucune pièce.',
    lawDraftContract: 'Contrat',
    lawDraftInternalRules: 'Règlement interne',
    lawDraftLocationsOnly:
      'Références d’articles repérées dans le projet uniquement. Aucun texte de loi ni argument n’a été vérifié.',
    dossierLegalUnavailable: 'Le corpus configuré n’a pas pu être contrôlé.',
    dossierLegalPartial:
      'La couverture juridique est partielle : certains passages ou constats ont été omis.',
    dossierLegalNoRows:
      'Aucune référence juridique prise en charge détectée dans le texte contrôlé.',
    dossierLegalSyntheticFixture:
      'Sources fictives de test. Il ne s’agit pas d’un corpus juridique officiel.',
    dossierLegalVersionUnresolved:
      'La version citée dans le document n’a pas été vérifiée.',
    dossierLegalEditionChoiceRequired:
      'Le corpus contient plusieurs versions. Sélectionnez une version pour ce texte avant de vérifier la citation.',
    dossierChooseEdition: 'Utiliser cette édition et revérifier',
    dossierChooseEditionScope:
      'Ouvre une nouvelle revue pour cette citation uniquement, sans décider du droit applicable. Date citée :',
    dossierChooseEditionRefused:
      'Le changement d’édition n’a pas été confirmé. Actualisez le dossier pour vérifier la revue en cours.',
    dossierLegalArticleMissingInEdition:
      'L’article cité n’est pas disponible dans cette langue pour la version choisie. Aucune autre version n’a été utilisée.',
    dossierLegalExcerpt: 'Extrait, pas l’intégralité de l’article.',
    legalNoCorpus:
      'Aucun corpus n’est sélectionné pour ce dossier. Aucun article ne peut être vérifié.',
    legalReasonLabelPrefix: 'Motif :',
    legalClaimSupportUnassessed: 'Portée juridique : à apprécier par l’avocat.',
    legalNoArticleStored: 'Aucun article conservé pour ce renvoi.',
    legalNoRulesEvaluated:
      'Aucune condition d’avocat n’a été évaluée pour ce contrôle.',
    legalChoiceConfirm: 'Je confirme ce constat tel qu’affiché',
    legalChoiceDismiss: 'J’écarte ce constat',
    legalChoiceNeedsInfo: 'Complément d’information nécessaire',
    legalChoiceOmission:
      'Un passage ou une pièce pertinente n’a pas été affiché',
    legalLedgerUnavailable:
      'Le registre signé est indisponible. Aucune décision ne peut être enregistrée.',
    legalLedgerStale:
      'Le registre est lié à un autre contrôle. Rechargez avant de décider.',
    packDownloadBtn: 'Télécharger le pack de revue hors ligne (.zip)',
    packPreparing: 'Préparation du pack en cours…',
    packError:
      'Le pack n’a pas pu être préparé ou son empreinte ne correspond plus à ce contrôle. Rien n’a été enregistré. Rechargez la page.',
    exhibitsHeading: 'Renvois aux pièces et bordereau confirmé',
    exhibitsLoading: 'Chargement des renvois de pièces…',
    exhibitsError:
      'Les renvois de pièces sont indisponibles. Aucun résultat en cache n’est affiché.',
    exhibitsNone: 'Aucun renvoi numéroté à une pièce n’a été détecté.',
    exhibitNotInInventory: 'Absent du bordereau confirmé',
    exhibitUndetermined: 'Appréciation requise',
    conditionsHeading: 'Conditions définies par l’avocat',
    conditionsLoading: 'Chargement des conditions…',
    conditionsUnavailable:
      'Les conditions sont indisponibles. Rien ne peut être affiché ou enregistré.',
    conditionsSaveBtn: 'Enregistrer la condition',
    conditionsRemoveBtn: 'Supprimer',
    conditionsIdLabel: 'Identifiant (minuscules, chiffres, tirets)',
    conditionsLabelField: 'Intitulé de la condition',
    conditionsQuestionField: 'Question à l’avocat (optionnel)',
    conditionsTriggerField:
      'Mots déclencheurs dans les conclusions (séparés par des virgules)',
    conditionsEvidenceField:
      'Mots à retrouver dans les pièces (séparés par des virgules)',
    conditionsPiecesField: 'Limiter à ces pièces (optionnel, ex. Pièce 1)',
    conditionNoPassage: 'Aucun passage trouvé dans les pièces lues',
    triageSummaryLabel: 'Filtrer les constats par catégorie de contrôle',
    bannerInventoryUnconfirmed:
      'Bordereau non encore confirmé : les identités de pièces dépendantes restent « Non évalué » tant que vous ne confirmez pas le rapprochement.',
    bannerInventoryAction: 'Confirmer le bordereau',
    bannerInventoryInlineBtn: 'Voir les liaisons ici',
    bannerInventoryInlineTitle:
      'Liaisons de pièces non confirmées (aperçu progressif)',
    bannerInventoryInlineHint:
      'Ces renvois restent « Non évalué » tant que chaque lien Pièce/Stuk ↔ fichier n’est pas confirmé dans le bordereau.',
    linkConditionsLegal: 'Conditions & articles de loi',
    omissionQuickBtn: 'Signaler une omission',
    omissionQuickTitle: 'Signaler un passage omis (raccourci)',
    omissionQuickHint:
      'Si une clause ou une pièce pertinente manque dans les conclusions ou l’extrait, enregistrez une mention d’omission explicite dans l’espace Juridique & Revue.',
    omissionQuickLink: 'Ouvrir la revue juridique & omissions',
    lexicalCueReservationTitle:
      'Réserve d’ouverture omise · Appréciation requise',
    lexicalCueInvoiceTitle:
      'Facture émise contre paiement affirmé · Appréciation requise',
    lexicalCueExpertTitle:
      'Rapport préliminaire contre conclusion définitive · Appréciation requise',
    lexicalCueContradictoryTitle:
      'Preuves contradictoires entre passages · Revue humaine requise',
    evidenceStatusUnresolved:
      'État de la preuve indisponible. Vérifiez la pièce originale.',
    lexicalCueStatusDisclaimer:
      'Signalé à l’appréciation de l’avocat — non vérifié sémantiquement.',
    ariaReferencesQueue: 'Références détectées',
    ariaReadingLayout: 'Disposition de lecture',
    ariaQuotationDerived: 'Citation et texte dérivé de la pièce',
    ariaVerificationCoverage: 'Couverture de vérification et de traitement',
    processingProgressHeading:
      'Progression du traitement et couverture restante',
    processingCitedLabel: 'Pages citées traitées',
    processingRemainingCitedLabel: 'Pages citées restantes',
    processingFailedCitedLabel: 'Pages citées en échec',
    processingUncitedLabel: 'Pages non citées non traitées',
    processingCacheHitsLabel:
      'Réutilisations du cache OCR (versions inchangées)',
    processingReliableOcrLabel: 'Scans OCR fiables (éligibles à l’avis)',
    processingUnreliableOcrLabel: 'Scans peu fiables (bloqués)',
    processingHumanNote:
      'Les passages OCR fiables restent un texte dérivé nécessitant une vérification humaine et ne valent jamais correspondance littérale exacte.',
    ariaWordHandoff: 'Édition Microsoft Word complète et réimportation signée',
    ariaWordRoundtripParity: 'Parité des décisions après aller-retour Word',
    bannerPaginationUnmapped:
      'Pagination non localisée ou en conflit : page PDF, page imprimée et page dossier restent strictement séparées.',
    bannerOcrUnreliable:
      'Scan illisible ou OCR peu fiable détecté : consultez directement les pixels de la page originale conservée.',
    bannerPartialCoverage:
      'Couverture DOCX partielle : certaines zones (en-têtes, pieds de page, zones de texte ou éléments non pris en charge) n’ont pas été analysées.',
    bannerFilterAction: 'Afficher les constats',
    exhibitsConfirmedComplete: 'Bordereau confirmé et déclaré complet',
    exhibitsConfirmedIncomplete: 'Bordereau confirmé, non déclaré complet',
    exhibitsUnconfirmed:
      'Aucun bordereau confirmé pour ces conclusions. Aucune pièce n’est reliée à un fichier.',
    exhibitsDetectedLabel: 'Détectés :',
    exhibitsLocatedLabel: 'localisés au bordereau :',
    exhibitsContentNotCompared: 'Contenu non comparé aux conclusions.',
    exhibitsUncitedPrefix:
      'Entrées du bordereau sans mention détectée dans le texte analysé :',
    exhibitsUncitedDisclaimer:
      'Ceci ne constitue pas un constat d’absence de citation.',
    statusCueFlagTitle: 'Drapeau lexical · Appréciation requise',
    statusCueFlagClaimVsSource: 'Terme des conclusions vs. pièce :',
    statusCueFlagDisclaimer:
      'Signal lexical ciblé uniquement — ne vérifie pas le sens juridique. Consultez le passage original pour décider.',
    runImmediateUnconfirmedBtn:
      'Lancer l’audit immédiat (bordereau non confirmé)',
    reservationCueAdvisory:
      'Avis informatif, à lire avec l’article complet (statut inchangé).',
    reservationCueOutside: 'Mot de réserve hors du passage cité',
    reservationCueNegation: 'Mot de négation dans la phrase voisine',
    reservationCueAround: 'Texte conservé de l’article autour :',
    reportEyebrowHistorical: 'Rapport historique · lecture seule',
    reportEyebrowCurrent: 'Rapport conservé actuel',
    clearReferenceSearch: 'Effacer le filtre texte',
    noRefsDetected:
      'Aucun renvoi explicite n’a été détecté. Vérifiez la couverture d’analyse avant de conclure.',
    noRefsInFilter:
      'Aucun constat dans ce filtre. Choisissez « Tout afficher » pour consulter tout le périmètre.',
    bannerFailedSourcePages:
      'Pages PDF sources non traitées ou en échec dans la couverture. Vérifiez la couverture des sources avant de conclure.',
    reopenSourceBtn: 'Rouvrir la pièce source',
    viewerPrevPage: 'Page source précédente',
    viewerNextPage: 'Page source suivante',
    viewerZoomOut: 'Zoom arrière',
    viewerZoomIn: 'Zoom avant',
    viewerRotatePage: 'Pivoter la page',
    legalDetectedPrefix: 'Détectés :',
    legalLookedAtPrefix: 'Analysés :',
    legalNotLookedAtPrefix: 'Non analysés :',
    legalNotDetectedDisclaimer:
      'Une citation non détectée par le contrôle n’est pas une citation vérifiée.',
    legalSourcePrefix: 'Source :',
    legalRowCheckedPrefix: 'Passage contrôlé :',
    legalNoQuotationOnly: 'aucune citation textuelle (renvoi uniquement)',
    legalQuoteNotLocated: ' (position exacte non localisée)',
    legalHighlightLegend:
      'Surlignage plein = passage contrôlé par cette ligne. Pointillé = autre renvoi ou citation dans le même paragraphe, contrôlé séparément sur sa propre ligne',
    legalHighlightDisclaimerSuffix:
      'ici ne couvre pas les passages en pointillé.',
    sourceOpenTimeout: 'L’ouverture du PDF a dépassé le délai autorisé.',
    sourceOpenFailed:
      'Impossible d’ouvrir cette pièce source. Elle est peut-être indisponible, non prise en charge ou hors budget d’inspection.',
    historicalOriginalPrefix: 'Version originale historique · lecture seule.',
    filingPdfParityTitle: 'Parité PDF final de dépôt ↔ DOCX vérifié',
    filingPdfParityLead:
      'Avant le dépôt au greffe (e-Deposit / DPA-Deposit), vérifiez que la couche texte du PDF exporté correspond exactement à ce DOCX vérifié afin d’éviter le dépôt accidentel d’un ancien projet.',
    filingPdfParityFileLabel: 'PDF final à déposer (.pdf, max 10 Mio)',
    filingPdfParityRunBtn: 'Vérifier le PDF final par rapport à ce DOCX',
    filingPdfParityChecking:
      'Contrôle de la couche texte du PDF final par rapport au DOCX vérifié…',
    filingPdfParityError:
      'Impossible d’exécuter le contrôle de parité PDF. Vérifiez que le fichier est un PDF non chiffré valide (max 10 Mio, max 64 pages) pour la version courante.',
    filingPdfParityVerifiedDocxLabel: 'SHA-256 du DOCX vérifié :',
    filingPdfParityPdfLabel: 'SHA-256 du PDF contrôlé :',
    filingPdfParityCountsPrefix: 'Pages :',
    filingPdfParityTokensPrefix: 'Jetons (DOCX / PDF) :',
    filingPdfParityMissingTextPages:
      'Pages sans couche texte extractible (OCR non fiable — refus de validation) :',
    filingPdfParityDiffsHeading: 'Différences détectées dans la couche texte',
    filingPdfParityDocxExcerpt: 'DOCX vérifié :',
    filingPdfParityPdfExcerpt: 'PDF fourni :',
    filingPdfParityReasonsLabel: 'Codes de motif :',
    moreActionsLabel: 'Autres actions du dossier',
    signInEmailLabel: 'Adresse e-mail',
    signInPasswordLabel: 'Mot de passe',
    signInShowPassword: 'Afficher le mot de passe',
    signInHidePassword: 'Masquer le mot de passe',
    signInSubmit: 'Se connecter',
    signInSubmitting: 'Connexion…',
    signInHint:
      'Connectez-vous avec un compte autorisé. Un rechargement impose une nouvelle connexion ; la session reste uniquement en mémoire.',
    exportsBackLink: 'Retour aux rapports autorisés',
    exportsEyebrow: 'Clôture et export revu',
    exportsTitle: 'Exports revus et historique',
    exportsLead:
      'Les exports conservent le périmètre et l’incertitude. Ils ne certifient ni le fond juridique, ni l’exactitude, ni le dépôt au greffe.',
    exportsPreviewHeading: 'Aperçu du périmètre d’export',
    exportsHistoryHeading: 'Historique des exports figés',
    exportsHistoryEmpty:
      'Aucun export revu n’existe encore pour ces conclusions.',
    exportsReviewDetailsBtn: 'Examiner les détails de l’export',
    exportsNoEligibleError:
      'Aucun export revu n’est éligible. Enregistrez une décision humaine sur un constat détecté avant d’exporter.',
    exportsRecallNotMeasured:
      'Le taux de rappel de détection des renvois n’a pas été mesuré.',
    exportsPendingInspectLabel:
      'Examiner et décider sur les constats en attente :',
    exportsReviewIncomplete:
      'Revue incomplète. Un export « revue complète » reste bloqué.',
    exportsReviewComplete:
      'Revue achevée pour les constats détectés uniquement ; ceci ne constitue pas une couverture exhaustive du dossier.',
    draftRegionPrefix: 'Zone du document',
    draftShaPrefix: 'SHA-256 original',
    signInLimitsSummary: 'Périmètre de traitement et limites d’accès',
    signInLimitsBody:
      'Espace de travail de recette synthétique. Une interface locale ne démontre pas le lieu de traitement des documents. Le lieu d’hébergement, la rétention, les sauvegardes et l’usage sur dossiers clients exigent une politique de déploiement distincte. Fermer la session vide cet espace ; les fichiers téléchargés ne peuvent pas être rappelés.',
    connectSessionBtn: 'Connecter la session hôte',
    exportsReviewedOf: 'sur',
    exportsDetectedReviewed: 'constats détectés examinés ;',
    exportsPendingSuffix: 'en attente.',
    exportsReviewLinkPrefix: 'Examiner',
    reviewDecisionTitle: 'Décision humaine et reçu durable',
    reviewDecisionNotice:
      'Les constats techniques restent inchangés. Ceci constitue une appréciation humaine imputable, jamais une certification juridique.',
    reviewLedgerLoading: 'Lecture du registre des décisions humaines…',
    reviewLedgerError:
      'Registre de revue indisponible. Aucune décision ne peut être enregistrée en sécurité.',
    reviewNoDecisionYet: 'Aucune décision humaine enregistrée pour ce renvoi.',
    reviewInspectFirst:
      'Ouvrez et examinez la page originale conservée avant d’enregistrer une décision.',
    reviewDispositionLegend: 'Appréciation — aucune sélection par défaut',
    reviewNotAssessedPrompt:
      'Non évalué. Choisissez une appréciation uniquement après examen de la pièce originale et de son contexte.',
    reviewDispSupported: 'Confirmer comme étayé après inspection',
    reviewDispQualified: 'Nuancer le soutien (avec réserve)',
    reviewDispLegalQualified: 'Consigner une nuance ou une lacune de preuve',
    reviewDispContradicted: 'Confirmer la contradiction',
    reviewRationaleLabel:
      'Motivation (obligatoire, visible par les réviseurs autorisés)',
    reviewSaveBtn: 'Enregistrer la décision humaine',
    reviewNextBtn: 'Constat suivant',
    reviewSkipForNowBtn: 'Passer pour le moment (sans décision)',
    reviewHumanReviewLabel: 'Appréciation humaine',
    reviewHistoryLabel: 'Historique des décisions enregistrées',
    reviewDecisionUnknown: 'Décision inconnue',
    reviewSupportUnavailable:
      'Confirmer l’appui exige une pièce identifiée et une localisation vérifiée.',
    reviewReviewerLabel: 'Réviseur',
    reviewRequestLabel: 'requête',
    exhibitIdentityUnresolved: 'identité de la source non confirmée',
    exhibitReferenceGroupsSuffix: 'groupes de pièces et renvois',
    reviewSavedConfirm:
      'Enregistré. Votre décision est confirmée dans le registre durable.',
    reviewSaveNextBtn: 'Enregistrer et passer au suivant',
    correctionTitle: 'Proposer une correction bornée du DOCX',
    correctionNotice:
      'Seul le renvoi exact dans un paragraphe DOCX pris en charge peut être remplacé. Le texte de remplacement hérite du style du premier segment ; le texte environnant reste intact. Les tabulations et sauts de ligne ne sont pas pris en charge. La validation exige votre propre décision humaine enregistrée sur ce cliché.',
    correctionReviewRequired:
      'Une décision humaine signée pour ce renvoi et ce cliché est requise. Enregistrez d’abord votre décision dans le volet Décision humaine.',
    correctionRefreshReceiptBtn: 'Actualiser le reçu de décision humaine',
    correctionExactOriginalLabel: 'Texte original exact',
    correctionReplacementLabel: 'Texte de remplacement proposé',
    correctionValidatePreviewBtn: 'Valider l’aperçu exact',
    correctionProposedChange: 'Modification proposée (non validée)',
    correctionCommitBtn: 'Valider et activer la nouvelle version',
    mattersEyebrow: 'Espace de vérification',
    mattersHeading: 'Vos dossiers autorisés',
    mattersLead:
      'Sélectionnez un dossier rattaché à votre session authentifiée.',
    mattersCreateLink: 'Créer un dossier privé',
    mattersRefreshBtn: 'Actualiser les dossiers',
    mattersRefreshingBtn: 'Actualisation…',
    mattersOpenByIdLink: 'Ouvrir un rapport par identifiants',
    mattersSearchPlaceholder: 'Filtrer par titre, identifiant ou état…',
    mattersUntitledFallback: 'Dossier sans titre',
    mattersCreatedPrefix: 'Créé le',
    reportsLegacyBookmark:
      'Ce lien enregistré utilisait l’ancien ordre. La première page chronologique est affichée.',
    mattersColMatter: 'Dossier',
    mattersColRevision: 'Révision',
    mattersColState: 'État',
    reportsBackLink: 'Retour aux dossiers autorisés',
    reportsHeading: 'Rapports conservés',
    reportsChronologicalNotice:
      'Les rapports sont classés du plus récent au plus ancien (Europe/Brussels). Chacun est un contrôle historique ; son ouverture revérifie les accès et liaisons sources sans relancer de contrôle.',
    reportsSourcesLink: 'Pièces sources et import',
    reportsOpenLabel: 'Ouvrir le rapport conservé',
    reportsReviewedExportsLink: 'Exports revus',
    reportsColReport: 'Cliché (Snapshot)',
    reportsColDate: 'Créé le (Bruxelles)',
    reportsColActions: 'Actions',
    exhibitTabsLabel: 'Onglets des pièces détectées',
    exhibitSelectLabel: 'Pièce',
    exhibitFilterLabel: 'Filtrer les pièces',
    exhibitFilterPlaceholder: 'Filtrer les pièces…',
    exhibitCountSuffix: 'pièces',
    ariaDraftReference: 'Référence en lecture seule dans les conclusions',
    reportsCreatedPrefix: 'Créé le\u00A0:',
    queueOutsideFilterNote:
      ' La référence sélectionnée est hors de ce filtre ; elle reste ouverte pour inspection.',
    queueRefPagesLabel: 'Pages de références',
    queuePrevRefs: 'Références précédentes',
    queueNextRefs: 'Références suivantes',
    railCollapseLabel: 'Réduire',
    railExpandLabel: 'Développer',
    exportsSelectReleasePrefix: 'Sélectionner la version',
    exportsSelectedHeading: 'Version figée sélectionnée',
    exportsOutputFormatLabel: 'Format de sortie',
    exportsVerifyDownloadPrefix: 'Vérifier le SHA-256 et télécharger',
    exportsHmacTerm:
      'Reçu HMAC signé côté serveur (Server-Signed HMAC Receipt)',
    exportsHmacDesc:
      ' (version authentifiée liée à ce cliché et au SHA-256 du manifeste) — distinct d’une ',
    exportsDigestTerm: 'empreinte SHA-256 hors ligne (Offline SHA-256 Digest)',
    exportsDigestDesc: ' (vérification locale des octets du ZIP). ',
    exportsNotQesPrefix:
      'Ni l’un ni l’autre n’est une signature électronique qualifiée ni un ',
    exportsConstatTerm: 'constat d’huissier',
    exportsReleasedByPrefix: 'Diffusé par le compte authentifié\u00A0:',
    exportsReleaseIntentNote:
      ' Ceci consigne l’intention de diffusion, non une certification juridique ni une signature.',
    exportsOriginalsLabel: 'Originaux conservés référencés\u00A0:',
    exportsDestinationsHeading: 'Destinations figées des références',
    openReportEyebrow: 'Espace de preuve',
    openReportHeading: 'Ouvrir un rapport conservé',
    openReportLead:
      'Ouvrez un cliché existant par ses identifiants. Vous pouvez aussi sélectionner un dossier autorisé pour parcourir ses rapports conservés. L’accès est revérifié à l’ouverture.',
    openReportBack: 'Retour aux dossiers autorisés',
    openReportErrorMissing: 'Saisissez les trois identifiants du rapport.',
    openReportMatterLabel: 'Identifiant du dossier',
    openReportBriefLabel: 'Identifiant de la version des conclusions',
    openReportSnapshotLabel: 'SHA-256 du cliché',
    openReportSubmitBtn: 'Ouvrir le rapport',
    createMatterBack: 'Retour aux dossiers autorisés',
    createMatterHeading: 'Créer un dossier privé',
    createMatterOrgLabel: 'Organisation',
    createMatterOrgPlaceholder: 'Choisir une organisation',
    createMatterTitleLabel: 'Intitulé du dossier',
    createMatterTitleInvalid:
      'Choisissez une organisation et saisissez un titre non vide de 160 caractères maximum, sans caractères de contrôle.',
    createMatterSubmitBtn: 'Créer le dossier',
    createMatterSubmittingBtn: 'Création en cours…',
    createMatterReconcileBtn: 'Vérifier la création',
    intakeBackMatters: 'Dossiers autorisés',
    intakeBackReports: 'Rapports conservés',
    intakeHeading: 'Conserver le lot de pièces sources',
    intakeRefreshBtn: 'Actualiser l’état des sources',
    intakeRegisteredHeading: 'Originaux enregistrés et relecture signée',
    intakeContinueInventory: 'Examiner le bordereau et la pagination',
    intakePreserveBtn: 'Conserver ou réconcilier les originaux',
    intakePreservingBtn: 'Conservation en cours…',
    intakeStopBtn: 'Arrêter le transfert',
    leaveUnsavedTitle: 'Quitter les modifications non enregistrées ?',
    leaveUnsavedBody:
      'Les valeurs saisies et les fichiers sélectionnés seront effacés. Une opération distante interrompue a peut-être déjà abouti ; rouvrez l’état actuel pour vérifier.',
    leaveUnsavedStay: 'Rester ici',
    leaveUnsavedDiscard: 'Quitter et abandonner',
    rightsToggleOpen: 'Droits de traitement',
    rightsToggleClose: 'Masquer les droits de traitement',
    rightsPanelHeading: 'Droits de traitement de la pièce',
    rightsScopeNote:
      'Politique du cabinet pour les pièces téléversées par le client et marquées confidentielles. Le traitement et l’export restent bloqués tant qu’aucune décision n’est enregistrée. La référence du mandat du cabinet est conservée de manière privée côté serveur et n’est jamais réaffichée. Cet enregistrement consigne le mandat du cabinet ; il ne constitue pas une signature électronique qualifiée.',
    rightsLoading: 'Lecture des droits de traitement actuels…',
    rightsRefreshBtn: 'Actualiser les droits',
    rightsRefreshingBtn: 'Actualisation des droits…',
    rightsEffectiveHeading: 'En vigueur actuellement (droits effectifs)',
    rightsEffectiveNote:
      'Ce que CaseProof applique actuellement à cette version, compte tenu des éventuelles restrictions sur les versions antérieures.',
    rightsRecordedHeading: 'Décision enregistrée sur cette version',
    rightsRecordedNote:
      'Dernière décision propre à cette version. Les modifications ci-dessous ne mettent à jour que cette version.',
    rightsRecordedByPrefix: 'Enregistré par ',
    rightsInheritedRowNotice:
      'Copié automatiquement depuis une version antérieure lors de la création de cette révision. Il ne s’agit pas d’une décision manuelle distincte sur cette version.',
    rightsTimezoneBrussels: 'Bruxelles',
    rightsStatusLabel: 'Statut de la décision',
    rightsStatusMissing: 'Non enregistrée (bloqué par défaut)',
    rightsStatusPresentPrefix: 'Enregistrée · version ',
    rightsAuthRefStatusLabel: 'Référence du mandat du cabinet',
    rightsAuthRefPresent: 'Enregistrée (jamais réaffichée)',
    rightsAuthRefAbsent: 'Non enregistrée',
    rightsPermProcess: 'Traiter (vérifier, extraire le texte et OCR)',
    rightsPermExport: 'Exporter dans ce dossier',
    rightsPermIndex: 'Indexer pour la recherche du dossier',
    rightsPermCrossMatter: 'Utiliser dans d’autres dossiers',
    rightsAllowed: 'Autorisé',
    rightsBlocked: 'Bloqué',
    rightsRestrictedByParent: 'Restreint par une version antérieure',
    rightsParentMissingNotice:
      'Les droits effectifs sont actuellement bloqués car aucune décision n’est enregistrée sur une version antérieure de ce document. La décision propre à cette version est conservée ci-dessous.',
    rightsParentMismatchNotice:
      'Les droits effectifs sont actuellement bloqués car une version antérieure de ce document présente une origine ou une classification différente. La décision propre à cette version est conservée ci-dessous.',
    rightsInheritedHeading: 'Versions antérieures appliquant une restriction',
    rightsInheritedNote:
      'Toute restriction enregistrée sur une version antérieure continue de s’appliquer tant qu’elle n’y est pas modifiée :',
    rightsFormLegend: 'Mettre à jour la décision enregistrée sur cette version',
    rightsDerivedFormNote:
      'Les cases ci-dessous reprennent la décision enregistrée sur cette version, et non la vue effective restreinte ci-dessus. Les restrictions d’une version antérieure restent applicables tant qu’elles n’y sont pas modifiées.',
    rightsRefInputLabel: 'Référence du mandat du cabinet',
    rightsRefInputPlaceholder: 'ex. MANDAT-2026-041',
    rightsRefInputHint:
      'Obligatoire lorsque le traitement est activé (256 caractères max., sans caractère de contrôle). Conservée de manière privée côté serveur et jamais réaffichée.',
    rightsRefReenterHint:
      'Une référence est déjà enregistrée. Saisissez à nouveau la référence du mandat du cabinet pour enregistrer une nouvelle version avec traitement activé.',
    rightsPermissionsLegend: 'Droits enregistrés pour cette version',
    rightsSubmitCreateBtn: 'Enregistrer les droits de traitement (version 1)',
    rightsSubmitUpdatePrefix: 'Enregistrer la mise à jour (version ',
    rightsSubmittingBtn: 'Enregistrement des droits…',
    rightsSavedNoticePrefix:
      'Droits de traitement enregistrés et confirmés en version ',
    rightsSupersededNoticePrefix:
      'Votre mise à jour a été enregistrée en version ',
    rightsSupersededNoticeMid:
      ', mais une version plus récente est déjà active : version ',
    rightsReplayedNoticePrefix: 'Envoi en double ignoré pour la version ',
    rightsIdentifiersSummary: 'Identifiants techniques',
    rightsErrorRefRequired:
      'Saisissez une référence du mandat du cabinet non vide avant d’activer le traitement.',
    rightsErrorRefInvalid:
      'La référence du mandat du cabinet doit compter au maximum 256 caractères sans caractère de contrôle.',
    rightsLoadDenied:
      'Les droits de traitement de ce fichier ne sont pas disponibles avec vos droits actuels. Votre session reste active.',
    rightsLoadFailed:
      'Impossible de lire les droits de traitement actuels. Actualisez pour consulter le dernier état enregistré.',
    rightsWriteForbidden:
      'Votre compte ne dispose pas des droits nécessaires pour modifier les droits de traitement de ce dossier. Votre session reste active.',
    rightsWriteUnavailable:
      'Cette version du fichier n’est plus disponible pour modifier les droits de traitement. Actualisez pour vérifier l’état du dossier.',
    rightsWriteConflict:
      'Une autre mise à jour a été enregistrée avant la vôtre. Actualisez les droits pour consulter la dernière version avant de réessayer.',
    rightsWriteValidation:
      'Ces paramètres n’ont pas pu être enregistrés. Vérifiez la référence du mandat du cabinet et les droits choisis.',
    rightsWriteUnknown:
      'Impossible de confirmer si votre mise à jour a été enregistrée. Relancez sans modification pour vérifier sans créer de doublon, ou actualisez les droits pour vérifier le dernier état enregistré.',
    rightsErrorInvalidCommand:
      'Cette saisie n’a pas pu être validée localement. Vérifiez la référence du mandat du cabinet et réessayez.',
    rightsRetryUnchangedBtn: 'Relancer la soumission inchangée',
    lunaConsentExpiryNote:
      'L’autorisation expire automatiquement après 5 minutes pour cette révision exacte.',
    lunaConsentNotRecalledHint:
      'Vous pouvez retirer l’autorisation à tout moment ; les données déjà transmises ne peuvent pas être rappelées auprès du prestataire externe.',
    wordRoundtripNoTransfer:
      'Aucune décision humaine antérieure n’est reportée sur une nouvelle révision DOCX. Revérifiez chaque constat modifié ou concerné avant export.',
    mattersVersionLabel: 'Révision',
    mattersStateLabel: 'État enregistré',
    mattersCatalogNotice:
      'Ce catalogue de développement liste jusqu’à 100 dossiers. L’accès à un dossier ne confère aucun droit de revue, de correction ni d’export. Chaque requête est autorisée séparément.',
    mattersLoadingNotice: 'Chargement des dossiers autorisés…',
    mattersUnavailableNotice:
      'Le catalogue des dossiers est indisponible. Actualisez pour réessayer. Aucun dossier en cache n’est affiché.',
    mattersEmptyNotice:
      'Aucun dossier autorisé n’a été retourné. Vérifiez vos accès auprès de l’administrateur ou actualisez.',
    mattersReturnedCountSuffix: 'dossiers retournés',
    mattersPrevBtn: 'Dossiers précédents',
    mattersNextBtn: 'Dossiers suivants',
    mattersPagesNav: 'Pages de dossiers',
    reportsInvalidLinkNotice: 'Ce lien de dossier est invalide.',
    reportsLoadingNotice: 'Chargement des rapports conservés…',
    reportsUnavailableNotice:
      'Les rapports sont indisponibles pour ce dossier. Aucun rapport en cache n’est affiché.',
    reportsRefreshBtn: 'Actualiser les rapports',
    reportsFirstBtn: 'Premiers rapports',
    reportsNextBtn: 'Rapports suivants',
    reportsPagesNav: 'Pages de rapports',
    reportsTzLabel: '(Europe/Bruxelles)',
    rightsVersionWord: 'version',
    findingMatchScopeInline:
      'Contrôle littéral sur la représentation de page vérifiée uniquement ; le raisonnement juridique et l’authenticité de la source ne sont pas évalués.',
    recheckDeltaAria: 'Comparaison par écarts après recontrôle',
    recheckNoTransferNotice:
      'Les avis IA et décisions humaines précédents ne sont jamais reportés sur une nouvelle révision. Réexaminez chaque constat modifié ou non résolu.',
    recheckFilterAria: 'Filtrer les lignes de comparaison',
    recheckFilterChanged: 'Modifiés et non résolus',
    recheckFilterAllPrev: 'Tous précédents',
    recheckFilterAllCurr: 'Tous recontrôlés',
    recheckEmptyFilter: 'Aucun constat ne correspond au filtre actuel.',
    recheckColStatus: 'Statut',
    recheckColRef: 'Référence',
    recheckColPrev: 'Précédent',
    recheckColCurr: 'Recontrôlé',
    recheckColInspect: 'Inspecter',
    recheckStatusResolved: 'Résolu',
    recheckStatusNewlyBroken: 'Nouvel écart',
    recheckStatusChanged: 'Modifié',
    recheckStatusStillUnresolved: 'Toujours non résolu',
    recheckStatusUnchanged: 'Inchangé',
    recheckStatusAdded: 'Ajouté au recontrôle',
    recheckStatusRemoved:
      'Absent du recontrôle — vérifier s’il est corrigé ou réidentifié',
    recheckTechDetailsSummary:
      'Détails techniques, dérive des références et JSON de couverture',
    recheckOpenPrevPrefix: 'Ouvrir',
    recheckOpenPrevSuffix: 'dans le rapport précédent',
    recheckOpenCurrSuffix: 'dans le rapport recontrôlé',
    recheckCountChanged: 'modifiés',
    recheckCountResolved: 'résolus',
    recheckCountNewlyBroken: 'nouveaux écarts',
    recheckCountStillUnresolved: 'toujours non résolus',
    recheckCountRemoved: 'absents',
    legalReasonExactMatch:
      'Le passage cité correspond littéralement à l’article stocké.',
    legalReasonQuoteMismatch:
      'Le passage cité ne correspond pas au texte de l’article stocké.',
    legalReasonUnchecked:
      'Citation localisée dans le corpus ; aucune comparaison littérale effectuée.',
    legalReasonUnknownPrefix: 'Motif moteur',
    wbTabsLabel: 'Vues du rapport',
    wbTabReview: 'Vérification',
    wbTabCoverage: 'Couverture',
    wbTabLegal: 'Sources juridiques',
    wbTabAi: 'Revue IA',
    wbMobilePaneLabel: 'Volet de lecture',
    wbMobileQueue: 'File',
    wbMobileDraft: 'Projet',
    wbMobileSource: 'Pièce',
    wbCopyHash: 'Copier',
    wbCopiedHash: 'Copié',
    wbSnapshotShortLabel: 'Instantané',
    wbCorpusShortLabel: 'Corpus',
    reportsEmptyBody:
      'Aucun rapport conservé n’a encore été renvoyé pour ce dossier. Conservez votre liasse de sources pour lancer le contrôle.',
    reportsEmptyCta: 'Ouvrir l’import des sources',
    lawRoutesSummary:
      'Contrats et règlements internes cités (hors législation)',
    lawUnassessedSummary: 'Mentions d’articles non évaluées dans le projet',
    legalTabCitations: 'Citations',
    legalTabExhibits: 'Pièces',
    legalTabConditions: 'Conditions',
    legalTabRules: 'Règles',
    legalFilterAll: 'Tout',
  },
  nl: {
    resizeFindingsQueue: 'Breedte van de bevindingenlijst aanpassen',
    resizeDraftSourcePanels: 'Breedte van de ontwerp- en bronpanelen aanpassen',
    svAria: 'Inspectie van bewaarde PDF',
    svOpening: 'De geautoriseerde bron wordt geopend…',
    svRefPageSpaces: 'Paginastelsels van de verwijzing',
    svMapConflict: 'Tegenstrijdige paginakoppeling',
    svMapUnmapped: 'Niet gelokaliseerd',
    svOcrUnreliable:
      'OCR is onbetrouwbaar voor deze verwijzing. Controleer de bewaarde pixels; de geëxtraheerde tekst neemt die onzekerheid niet weg.',
    svRepresentationConflict:
      'De bronweergaven zijn tegenstrijdig. Vergelijk de bewaarde pixels met de letterlijke tekst; de bevindingsstatussen blijven ongewijzigd.',
    svBrowsePage:
      'U bekijkt een andere PDF-pagina. De verwijzing betreft PDF-pagina',
    svBrowsePageEnd:
      'de gedrukte en dossierpaginanummers hierboven horen bij dat doel van de verwijzing.',
    svLegacy:
      'Historische en niet-ondersteunde rasterzones worden niet geraden.',
    svLegacyEnd:
      'zone(s) in dit rapport hebben een niet-beoordeelde herkomst. Overlaycontouren zijn navigatiehulpmiddelen, geen beoordeling of menselijke beslissing.',
    svRasterOutline:
      'brongebonden rastercontour(en) uitgelijnd op deze pagina.',
    svModes: 'Broninspectiemodi',
    svOriginalPixels: 'Originele pixels',
    svHideOcrWords: 'OCR-woordposities verbergen',
    svShowOcrWords: 'OCR-woordposities weergeven',
    svOcrWordsAria: 'OCR-woorden op deze pagina',
    svOcrScope:
      'Afgeleide OCR-woorden en genummerde posities zijn navigatiehulpmiddelen, geen bewijs van juistheid of onderbouwing. Alleen beschikbare geldige posities worden getoond; weglatingen bewijzen geen volledige OCR. Vergelijk met de bewaarde pixels.',
    svOcrPositionMissing:
      'Sommige OCR-posities kunnen niet worden uitgelijnd op deze PDF-pagina en worden niet getoond.',
    svPageControls: 'Bediening van de bronpagina',
    svSearchOccurrences:
      'afgeleide tekstlocaties op deze pagina. Alle voorkomens blijven behouden; geen is een geverifieerde overeenkomst.',
    svExploreOnly:
      'Pagina 1 is een startpunt voor verkenning, geen gelokaliseerde verwijzing.',
    svScroll: 'Schuifbare bronpagina',
    svPixelsAria: 'Pixels van de bewaarde PDF-pagina',
    svCanvasFallback:
      'Gebruik de geëxtraheerde tekst hieronder of controleer het originele document.',
    svDerivedText:
      'Geëxtraheerde tekst: afgeleid, geen OCR- of getrouwheidsbeoordeling',
    svNoText:
      'Er is geen selecteerbare tekst geëxtraheerd. Dit bewijst geen OCR-dekking of verificatie.',
    svGeometry: 'Paginageometrie en herkomst',
    svRenderTimeout:
      'De weergave van de pagina duurde te lang. Open deze bron opnieuw om het nogmaals te proberen.',
    svRenderFailed:
      'Deze pagina kon niet worden weergegeven. Verminder de zoom of selecteer een andere pagina.',
    covOriginalOpening: 'Het geautoriseerde origineel wordt geopend.',
    covOriginalRenderedLead: 'Originele PDF-pagina',
    covOriginalRenderedEnd:
      'weergegeven. Dit is navigatie door de dekking, geen gelokaliseerde verwijzing of beoordeling.',
    covOriginalUnavailable:
      'Deze bewaarde bronpagina kon niet worden geopend of geautoriseerd.',
    covOriginalAria: 'Originele bron voor de dekking',
    covOriginalPdfTitle: 'Bewaard origineel: PDF-pagina',
    covOriginalClose: 'Origineel voor dekking sluiten',
    covOriginalScroll: 'Schuifbare bronpagina voor dekking',
    covOriginalCanvas: 'Bewaarde originele PDF-pagina',
    covDocxChecking: 'Toegang en originele bytes worden gecontroleerd.',
    covDocxDownloadStarted:
      'Download gestart. Het opgeslagen bestand valt buiten de applicatiesessie.',
    covDocxDownloadUnavailable:
      'Het bewaarde origineel is niet beschikbaar of de toegang is gewijzigd.',
    covDownloadDocx: 'Bewaarde originele DOCX downloaden',
    guardUnsupported:
      'Deze beoordeling van gevoelige termen wordt niet ondersteund. Raadpleeg het origineel.',
    guardAria: 'Waarschuwingen bij de deterministische parafrasecontrole',
    guardTitle: 'Controle van gevoelige termen: menselijke beoordeling vereist',
    guardScope:
      'Geen automatische verificatie van beweringen. Deze lexicale signalen zijn waarschuwingen, nooit tegenstrijdigheden, onderbouwingsbeslissingen of geauthenticeerde PDF-locaties.',
    guardPhysicalPage: 'fysieke PDF-pagina',
    guardNoPinpoint: 'vindplaats niet beschikbaar',
    guardHumanScope:
      'Menselijke onderbouwing: niet beoordeeld door deze controle',
    guardTermsAria: 'Gevoelige termen die aandacht vereisen',
    guardTermMissing:
      'niet gevonden in de afgeleide passage in de buurt; controleer de originele pixels en aangrenzende alinea’s',
    guardUnreliable:
      'De gevoelige termen konden niet betrouwbaar worden vergeleken. Controleer de originele pagina en het aangrenzende bewijs.',
    guardNoDiscrepancy:
      'Geen lexicaal verschil gevonden. Dit bewijst geen semantische onderbouwing.',
    guardUnassessed: 'Niet-beoordeelde gevoelige termen uit het ontwerp',
    guardInspectAria:
      'Gevoelige termen waarvoor inspectie van de originele bron vereist is',
    guardDraftOnly:
      'Deze termen zijn uitsluitend uit het ontwerp gehaald; hun afwezigheid uit een origineel stuk is niet bevestigd.',
    guardLimits: 'Beperkingen van de controle',
    guardAdjacentContext: 'Aangrenzende afgeleide broncontext lezen',
    guardDerivedOnly:
      'Afgeleide paginatekst, uitsluitend voor navigatie. De originele PDF blijft leidend voor inspectie.',
    sourceEvidenceWidth: 'Breedte van het bronpaneel',
    preferredSourceWidth: 'Gewenste breedte van het bronpaneel',
    covDetected: 'Gevonden verwijzingen',
    covChecked: 'Identiteit en vindplaats gecontroleerd',
    covUnresolved: 'Onopgelost',
    covUnsupported: 'Niet-ondersteunde notatie',
    covRegions: 'Niet-verwerkte DOCX-zones',
    covInvPending: 'Openstaande inventarisafwijkingen',
    covKnownSource: 'Bekende bronpagina’s',
    covTotalSource: 'Totaal aantal bronpagina’s',
    covOcrPages: 'Pagina’s verwerkt met OCR',
    covFailedPages: 'Mislukte of niet-verwerkte pagina’s',
    covVisualPages: 'Visueel gecontroleerde pagina’s',
    covVisualUnassessed: 'Niet-beoordeelde visuele bevindingen',
    covTitle: 'Dekking en uitsluitingen',
    covDenominator:
      'Deze noemers beschrijven het beoordeelde bereik, niet de juridische onderbouwing of volledige detectie van verwijzingen.',
    covNotSupplied: 'Niet opgegeven',
    covRecall:
      'De volledigheid van de verwijzingsdetectie is niet gemeten; geen verwijzingen vinden betekent niet dat alle beweringen zijn gecontroleerd.',
    covPartialDocx:
      'De DOCX-tekstdekking is gedeeltelijk of onbekend. Niet-ondersteunde zones kunnen extra beweringen bevatten.',
    covDocxRegionTitle: 'Dekking van DOCX-zones',
    covRegionUnknown:
      'De dekking van de zones is niet beschikbaar of onbekend.',
    covRegionInvalid:
      'Sommige zonevermeldingen kunnen niet veilig worden weergegeven.',
    covRegionLimited: 'Alleen de eerste 1.000 zonevermeldingen worden getoond.',
    covRegionEmpty:
      'Er zijn geen zonevermeldingen beschikbaar. Dit bewijst geen volledige dekking.',
    covRegionAria: 'DOCX-dekkingszones',
    covOpenRefRegion: 'Gevonden verwijzing in deze zone openen',
    covNoRegionRef:
      'Er is geen gevonden verwijzing beschikbaar voor navigatie in deze zone.',
    covRegionScope:
      'Tekstextractie, visuele controle en bewerkbaarheid zijn afzonderlijk; een vermelde zone is geen geverifieerde bevinding.',
    covNoDocx:
      'Toegang tot de bewaarde originele DOCX is niet beschikbaar voor dit rapport.',
    covSourceProcessing: 'Verwerking van bronpagina’s',
    covPageUnknown:
      'Het totale aantal bronpagina’s is niet beschikbaar, onbekend of inconsistent.',
    covPageInvalid:
      'Sommige paginavermeldingen kunnen niet veilig worden weergegeven.',
    covPageLimited: 'Alleen de eerste 1.000 paginavermeldingen worden getoond.',
    covPageEmpty: 'Er zijn geen bronpaginavermeldingen beschikbaar.',
    covPageAria: 'Register van bronpaginaverwerking',
    covOpenRefPage: 'Verwijzing op deze bronpagina openen',
    covNoPageRef:
      'Er is geen gelokaliseerde verwijzing beschikbaar voor deze bronpagina.',
    covPageUnavailable:
      'Toegang tot de bewaarde PDF-pagina is niet beschikbaar voor deze vermelding.',
    covProcessingScope:
      'Paginaverwerking bewijst geen bronidentiteit, getrouwheid of menselijke onderbouwing.',
    covMachineRecord: 'Machineleesbaar dekkingsregister',
    covState: 'Status',
    covReason: 'Reden',
    covSourceVersion: 'Bronversie',
    covPdfPage: 'PDF-pagina',
    covProcessing: 'Verwerking',
    covOpenPdf: 'Bewaarde PDF-pagina openen',
    quoteHideHighlights: 'Exacte tekstmarkeringen verbergen',
    quoteShowHighlights: 'Exacte tekstvoorkomens markeren',
    quoteHighlightScope:
      'exacte voorkomens in de geleverde afgeleide tekst. Markeringen dienen alleen voor tekstnavigatie, niet als geverifieerde bronlocaties.',
    quoteDerivedScope:
      'Afgeleide paginatekst; deze kan OCR-fouten bevatten en identificeert geen geverifieerde uitsnede.',
    quotePartial: 'De geleverde tekst kan onvolledig zijn.',
    primaryWorkspaceNavigation: 'Werkruimte',
    matterWorkflowNavigation: 'Dossierverloop',
    sessionRecoveryLabel: 'Sessie hervatten',
    sessionRecoveryNotice:
      'Uw vorige sessie is beëindigd. Privéweergaven zijn gewist. U kunt de vorige locatie opnieuw openen na een nieuwe toegangscontrole.',
    sessionRecoveryOpen: 'Vorige locatie opnieuw openen',
    sessionRecoveryDismiss: 'Herstel sluiten',
    visualReviewUnavailable:
      'Metagegevens voor de visuele controle zijn niet beschikbaar. Een menselijke beslissing is voor deze revisie uitgeschakeld.',
    skip: 'Naar inhoud',
    brandSubtitle: 'Controlelaag vóór neerlegging',
    endSession: 'Sessie beëindigen',
    languageLabel: 'Taal van de werkruimte',
    navMatter: 'Dossier',
    navVerification: 'Stukkencontrole',
    navLegal: 'Geciteerde artikelen',
    navExport: 'Export',
    footer: 'Ontwikkelingsbasis · Uitsluitend synthetische validatie',
    signInEyebrow: 'Vertrouwelijke bewijsbeoordeling',
    signInTitle: 'Werkruimtesessie openen',
    signInLead:
      'Meld u aan bij uw werkruimte. Uw account moet toegang hebben tot elk dossier.',
    reviewHeading: 'Controle van stukken en citaten',
    findingsHeading: 'Vaststellingen',
    filterAttention: 'Te behandelen',
    filterAll: 'Alles tonen',
    searchPlaceholder: 'Zoek verwijzing',
    searchLabel: 'Verwijzingen filteren (huidige sessie)',
    selectedReference: 'Geselecteerde vaststelling',
    draftHeading: 'Conclusies',
    sourceEvidenceHeading: 'Oorspronkelijk stuk',
    splitView: 'Gesplitst',
    draftFocus: 'Conclusies',
    sourceFocus: 'Bron-PDF',
    sourcePixelsHeading: 'Bewaarde oorspronkelijke pagina',
    scopeLimits: 'Reikwijdte en grenzen',
    refPdfPage: 'PDF-pagina',
    printedPage: 'Gedrukte pagina',
    bundlePage: 'Bundelpagina',
    returnToRefPage: 'Terug naar geciteerde pagina',
    findOnPage: 'Zoeken op deze pagina',
    findOnPagePlaceholder: 'Zoek op pagina…',
    clearPageSearch: 'Zoekopdracht wissen',
    hideBoxes: 'Kaders verbergen',
    showBoxes: 'Kaders tonen',
    sourcePageRendered: 'Bronpagina weergegeven.',
    renderingSourcePage: 'Bronpagina wordt geladen…',
    legalTitle: 'Geciteerde artikelen uit het gekozen corpus',
    legalBack: 'Terug naar bewaarde rapporten',
    legalAll: 'Alle vaststellingen',
    legalCompare: 'Vergelijken met bewaard artikel',
    legalHide: 'Bewaard artikel verbergen',
    legalDraft: 'Fragment uit conclusies',
    lawLocatorUnchecked:
      'De artikeltekst bevestigt de aangehaalde onderverdeling niet. Controleer de vindplaats.',
    lawEditionDetails: 'Deze editie bekijken',
    lawReadConsolidation: 'Toon of verberg de nagekeken consolidatie',
    lawPublication: 'Oorspronkelijke publicatie',
    lawCheckOriginal: 'Controleer toegang en download de originele pdf',
    lawOriginalUnavailable:
      'De bron of toestemming om te downloaden is niet beschikbaar.',
    lawPdfPage: 'Fysieke pdf-pagina:',
    lawFrozenHelp:
      'Dit is de kopie waarop deze controle berust. Een juist citaat bewijst niet dat de regel van toepassing is.',
    lawArticleEdition: 'Akte, artikel, taal en editie',
    lawCapture: 'Vastgelegd op',
    lawSourceKind: 'Soort opgeslagen bron',
    lawSynthetic: 'Fictieve testbron',
    lawConsolidated: 'Geconsolideerde tekst, geen oorspronkelijke bekendmaking',
    lawCaptureOnly: 'Opgeslagen kopie; publicatiestatus niet bevestigd',
    lawCaptureHash: 'SHA-256 van het vastgelegde bestand',
    lawTextHash: 'SHA-256 van de artikeltekst',
    lawPackHash: 'SHA-256 van het corpus',
    lawRecordedSource: 'Vastgelegd bronadres',
    lawCompareFrozen: 'Wetsedities vergelijken',
    lawCompareLimit:
      'Elke versie toont de eigen vastgelegde editie. Vergelijken selecteert geen bron en bepaalt niet welke wet van toepassing is.',
    lawPreviousEdition: 'Vóór correctie',
    lawRecheckedEdition: 'Na hercontrole',
    lawSnapshotId: 'Controlemomentopname',
    lawEditionNotBound: 'Editie niet vastgesteld',
    legalStored: 'Bewaarde tekst in het corpus',
    legalRulesHeading: 'Door de advocaat bepaalde regels op opgegeven feiten',
    legalCoverage: 'Dekking en analysebeperkingen',
    legalReviewTitle: 'Beslissing van de advocaat',
    legalReviewLead:
      'Menselijke beoordeling gekoppeld aan deze vaststelling. Zij wijzigt de technische vaststelling niet en keurt neerlegging niet goed.',
    legalStatementLabel: 'Beslissing',
    legalReasonLabel: 'Motivering (verplicht)',
    legalRecordBtn: 'Beslissing vastleggen',
    dimIdentity: 'Identiteit stuk',
    dimPageMapping: 'Paginering',
    dimFidelity: 'Citaatgetrouwheid',
    dimHumanSupport: 'Menselijke beoordeling',
    catCorrespondance: 'Overeenstemming vastgesteld',
    catEcart: 'Afwijking vastgesteld',
    catImpossible: 'Controle onmogelijk',
    catAppreciation: 'Beoordeling vereist',
    legalPass: 'Overeenstemming vastgesteld',
    legalArgumentNotChecked: 'Argument niet gecontroleerd',
    legalPassReference: 'Citaat komt overeen met de bewaarde tekst',
    legalFail: 'Afwijking vastgesteld',
    legalUnverified: 'Niet in het gekozen corpus',
    legalUndetermined: 'Niet te bepalen (te beoordelen)',
    journeyCaption: 'Dossiertraject',
    journeyNote: 'Navigatie bevestigt geen volledige beoordeling',
    step1: 'Dossier en invoer',
    step2: 'Inventaris bevestigen',
    step3: 'Controle en dekking',
    step4: 'Bewijsbeoordeling',
    step5: 'Correctie en hercontrole',
    step6: 'Afsluiting en export',
    step7: 'Historisch heropenen',
    linkExports: 'Beoordeelde exports en historische downloads',
    linkEditDocx: 'Huidige DOCX-kandidaat bewerken (niet vastgelegd)',
    linkReconfirmInv: 'Inventaris en paginering opnieuw bevestigen',
    reviewSubtitle:
      'Elk resultaat beschrijft een afzonderlijke controle. Het oordeel van de advocaat blijft gescheiden.',
    snapshotCurrentNotice:
      'Inspectie van de huidige versie. Beslissingen van de advocaat blijven gescheiden van de bronweergave.',
    snapshotHistoricalNotice:
      'Historische versie (alleen-lezen). Huidige rechten zijn opnieuw gecontroleerd, maar deze versie kan niet worden gewijzigd of als actueel geëxporteerd.',
    queueAttentionCount: 'vaststelling(en) te bekijken van',
    queueDetectedSuffix:
      'gedetecteerde verwijzingen. Bekijk dekking afzonderlijk.',
    queueFilteredSuffix: 'verwijzing(en) in dit filter.',
    queueShortcutHint:
      'Op een geselecteerde verwijzing: J/K voor volgende/vorige, Spatie om te inspecteren. Sneltoetsen slaan geen beslissing op.',
    queueNoFlag: 'Geen automatische afwijking gemeld',
    readingSplitNote:
      'Beoordeling in drie panelen: conclusies en oorspronkelijk stuk blijven gescheiden. Versleep de scheidingslijn of gebruik de pijltjestoetsen.',
    readingDraftNote:
      'Focus op conclusies. De bron-PDF is verborgen, niet geverifieerd of genegeerd.',
    readingSourceNote:
      'Focus op bron. De bewaarde oorspronkelijke pagina blijft leidend voor inspectie.',
    sourceWidthLabel: 'Breedte bronpaneel:',
    restoreSourceWidth: 'Herstel 400px',
    draftPaneSubtitle: 'Bewaard DOCX · geëxtraheerde context',
    originalPdfTag: 'oorspronkelijke PDF',
    draftContextTitle: 'Bewaarde context in de DOCX-conclusies',
    draftContextNotice:
      'Begrensde platte tekst zonder Word-paginering of wijziging van het oorspronkelijke document.',
    draftContextLoading: 'Geautoriseerde conclusiecontext wordt geladen…',
    draftContextUnavailable:
      'Conclusiecontext niet beschikbaar; veronderstel het anker niet.',
    draftAnchorUnsupported:
      'Anker in het Word-document niet ondersteund of dubbelzinnig. Gok niet op de eerste alinea.',
    quoteCardTitle: 'Citaat en afgeleide brontekst',
    noGuardedTermNotice:
      'Dit bevroren rapport bevat geen controle op voorbehoudstermen. Inspecteer het oorspronkelijke stuk en de context vóór uw beslissing.',
    quoteCompareHint:
      'Vergelijk deze tekst met de oorspronkelijke pagina rechts. Een tekstovereenkomst bewijst geen juridische draagwijdte.',
    quoteInDraftHeading: 'Citaat in conclusies',
    quoteUnavailable: 'Geen ondersteund citaat beschikbaar in dit rapport.',
    extractedSourceHeading: 'Geëxtraheerde brontekst',
    extractedSourceUnavailable:
      'Geëxtraheerde brontekst niet beschikbaar of niet ondersteund. Inspecteer de oorspronkelijke pagina.',
    translationNotice:
      'Vertaling vereist menselijke beoordeling; conclusies en stuk kunnen in verschillende talen zijn opgesteld.',
    notSupplied: 'Niet opgegeven',
    pdfPageLabel: 'PDF-pagina',
    ofWord: 'van',
    zoomWord: 'Zoom',
    refPageMappingLabel: 'Paginering:',
    sourceScopeBody:
      'Broninspectie wijzigt identiteit, paginering, getrouwheid noch menselijke beoordeling. Geëxtraheerde tekst en kaders zijn enkel navigatiehulpmiddelen.',
    legalCorpusPrefix: 'Gekozen corpus:',
    legalCorpusArticles: 'artikelen, pakket',
    legalCorpusDisclaimer:
      'Geen garantie inzake toepasselijkheid of actuele geldigheid.',
    dossierPossibleOverstatement: 'Mogelijke overdrijving van de regel',
    dossierOverstatementHelp:
      'Het ontwerp stelt dat de bewijslast automatisch verschuift. De aangehaalde tekst geeft de rechter een bevoegdheid in uitzonderlijke omstandigheden. Een jurist moet de toepasselijkheid beoordelen.',
    dossierQuotedModalHelp:
      'Het ontwerp stelt een bevoegdheid voor als een verplichting. Controleer de exacte regel en of die van toepassing is.',
    dossierQuotedConditionHelp:
      'Een voorwaarde of uitzondering uit de aangehaalde tekst ontbreekt in deze conclusie. Controleer de context voordat u op de conclusie vertrouwt.',
    dossierLegalReview: 'Deze juridische bevinding beoordelen',
    dossierLegalInspected:
      'Ik heb de vastgelegde verwijzing en de bron of gemelde beperking bekeken.',
    claimCoverageTitle: 'Dekking van de conclusies',
    pleadingEvidenceTitle: 'Passages met verwijzingen',
    pleadingEvidenceCaution:
      'Een bronverwijzing toont waar je kunt kijken. Ze bevestigt niet dat de bron de bewering staaft.',
    pleadingEvidenceNoLink:
      'Er is een verwijzing gevonden, maar geen exacte bronkoppeling.',
    pleadingEvidenceUnresolved: 'Bron niet gevonden in deze dossierversie',
    pleadingEvidenceOmitted: 'Andere links niet getoond',
    pleadingEvidenceNoPage: 'Geen geverifieerde PDF-paginakoppeling',
    pleadingEvidenceOpenPage: 'Open de pagina van de originele pdf',
    pleadingEvidenceFactCue: 'Mogelijke feitelijke bewering',
    argumentReviewTitle: 'Beweringen afzonderlijk nakijken',
    argumentReviewScope:
      'Beperkt tot bepaalde formuleringen. Geen enkele melding bevestigt een feit, juridische onderbouwing of volledige dekking.',
    argumentFact: 'Feitelijke bewering',
    argumentConclusion: 'Juridische conclusie',
    argumentNoReference: 'Geen verwijzing gevonden in deze bewering',
    argumentFactUnverified:
      'Verwijzing gevonden; feitelijke onderbouwing niet getoetst',
    argumentConditionConflict:
      'Mogelijk conflict met een opzegvoorwaarde in de aangehaalde tekst',
    argumentManual: 'Een gemiste bewering markeren',
    exhibitLeadSearch: 'Zoek passages in de stukken',
    exhibitLeadSelectPhrase:
      'Selecteer hieronder een letterlijke passage uit de conclusie.',
    exhibitLeadSearchPhrase: 'Zoek de selectie',
    exhibitLeadChangePhrase: 'Kies een andere passage',
    exhibitLeadPhraseInvalid:
      'Selecteer minstens 5 volledige woorden, 24–200 tekens, uit één zin.',
    exhibitLeadScope:
      'Passages in de pdf met dezelfde referentiecodes of een letterlijke passage. Dit zijn aanwijzingen, geen bewijs.',
    exhibitLeadNoIdentifier:
      'Geen ondersteunde referentiecode of voldoende lang citaat. Er is niet gezocht in de stukken.',
    exhibitLeadNone:
      'Geen exacte referentie of passage gevonden op de doorzochte pagina’s.',
    exhibitLeadPartial:
      'De zoekopdracht was onvolledig. Mogelijk ontbreken pagina’s, bestanden of resultaten.',
    exhibitLeadPage: 'Open pdf-pagina',
    exhibitGapSignature:
      'Deze passage toont verzending ter ondertekening, niet dat het contract is ondertekend. Zoek naar later bewijs.',
    exhibitGapDelivery:
      'Deze passage toont verzending, geen levering. Zoek naar een leveringsbewijs.',
    exhibitGapPayment:
      'Deze passage toont dat de factuur is verzonden, niet dat ze is betaald. Zoek naar een betalingsbewijs.',
    exhibitLeadCompare: 'Vergelijk de bewering met het bewijsstuk',
    exhibitLeadClaim: 'Bewering in de conclusie',
    exhibitLeadExcerpt: 'Geselecteerde passage uit het bewijsstuk',
    exhibitLeadOriginalTitle: 'Originele pdf-pagina',
    exhibitLeadNoDecision:
      'Alleen inzage. Er is geen beoordelingsbeslissing vastgelegd.',
    recheckExhibitChanges: 'Wijzigingen aan stukken tussen rapporten',
    recheckExhibitChangesUnavailable:
      'De stukken konden niet worden vergeleken.',
    recheckParagraphCompare: 'Tekst van de alinea’s',
    recheckParagraphRun: 'Word-alinea’s vergelijken',
    recheckParagraphLimits:
      'Alleen de letterlijke hoofdtekst. Gewijzigde tekst kan een herformulering zijn. Beoordelingen worden niet overgenomen.',
    recheckParagraphUnavailable:
      'Alineavergelijking is niet beschikbaar voor deze versies.',
    recheckParagraphPrevious: 'Vorige tekst zonder exacte overeenkomst',
    recheckParagraphCurrent: 'Huidige tekst zonder exacte overeenkomst',
    recheckRequestWording: 'Te controleren vorderingen uit de vorige versie',
    recheckRequestWordingLimits:
      'Dezelfde formulering staat niet in de nieuwe versie. Controleer of elke vordering is herformuleerd of weggelaten.',
    recheckParagraphNotShown: 'Extra fragmenten niet getoond',
    recheckExhibitChangesNone:
      'De versies en bestandsinhoud van de stukken zijn gelijk in beide rapporten.',
    recheckExhibitChangesScope:
      'Deze vergelijking betreft de bestanden in beide rapporten. Eerdere beoordelingen worden niet overgenomen.',
    recheckExhibitChanged: 'Andere versie of inhoud',
    recheckExhibitAdded: 'Toegevoegd aan dit rapport',
    recheckExhibitRemoved: 'Ontbreekt in dit rapport',
    exhibitLeadError:
      'Kon dit bewijsstuk niet openen. Start de controle opnieuw als het dossier is gewijzigd.',
    argumentManualScope:
      'Markeer een exact fragment voor deze sessie. Het wordt niet opgeslagen of geëxporteerd.',
    argumentPassage: 'Word-passage',
    argumentSelectedPassage: 'Volledige gekozen passage',
    argumentUseSelection: 'Geselecteerde tekst gebruiken',
    argumentSelectText: 'Selecteer eerst tekst in de volledige passage.',
    argumentChoose: 'Kies een passage',
    argumentExactExcerpt: 'Exact fragment uit de gekozen passage',
    argumentAdd: 'Fragment markeren',
    argumentInvalid:
      'Het exacte fragment moet één keer in de gekozen passage voorkomen.',
    claimCoverageScope:
      'Toont de gevonden passages in de ondersteunde Word-tekst, met en zonder verwijzing. Een verwijzing helpt een bron te vinden, maar verifieert de bewering niet.',
    wordParagraphScanCount: 'Alinea’s aangetroffen in gelezen Word-onderdelen',
    wordParagraphScanUnavailable:
      'Dit rapport bevat geen geregistreerd aantal alinea’s.',
    wordParagraphScanPartial: 'Sommige Word-onderdelen zijn niet gelezen.',
    wordParagraphScanLimit:
      'Dit aantal legt geen beoordeling door een advocaat vast.',
    wordParagraphScanComparison:
      'Gelijke aantallen betekenen niet dat de alinea’s dezelfde zijn. Er worden geen beslissingen overgenomen.',
    paragraphInventoryTitle: 'Alineaoverzicht',
    paragraphInventoryScope:
      'Deze voorbeelden komen uit ondersteunde Word-tekst, inclusief uitgelezen tabeltekst. Ze tonen niet de pagina-indeling, de volledige inhoud of de beoordeling van beweringen. Raadpleeg het origineel.',
    paragraphInventoryNotListed: 'Niet getoonde alinea’s',
    paragraphInventoryUnreviewed: 'Niet nagekeken',
    paragraphInventoryNoText: 'Geen tekst uitgelezen',
    paragraphInspectionOpen: 'Volledige alinea bekijken',
    paragraphInspectionClose: 'Alinea sluiten',
    paragraphInspectionScope:
      'Tekst uit het bewaarde Word-bestand. Dit is geen Word-weergave of opgeslagen beoordeling.',
    paragraphInspectionUnavailable:
      'Deze alinea is niet beschikbaar in deze versie. Ze blijft onbeoordeeld.',
    reconciliationTitle: 'Afstemming van stukken',
    reconciliationScope:
      'Vergelijkt gedetecteerde verwijzingen in de conclusies, gedetecteerde vermeldingen op de stukkenlijst en geüploade stukken. De detectie kan verwijzingen missen. De inhoud van stukken wordt niet gecontroleerd.',
    reconciliationDetected: 'Gedetecteerde verwijzingen',
    reconciliationListed: 'Gedetecteerde vermeldingen op de stukkenlijst',
    reconciliationUploaded: 'Geüploade stukken',
    reconciliationNeedsBinding:
      'Voor de vergelijking van uploads met de stukkenlijst zijn een leesbare lijst en bevestigde koppelingen nodig.',
    reconciliationUnavailable: 'Niet beschikbaar',
    reconciliationOmitted: 'Andere afwijkingen niet getoond',
    reconciliationNoRows:
      'Geen afwijkingen gevonden binnen de beschikbare vergelijking. Dit is geen goedkeuring.',
    reconciliationCitedNotListed:
      'Gedetecteerde verwijzing niet op de uitgelezen lijst',
    reconciliationLabelDiffers: 'Ander label bij hetzelfde nummer',
    reconciliationNotationDiffers: 'Andere nummernotatie',
    reconciliationAmbiguous: 'Conflicterende koppelingen voor deze vermelding',
    reconciliationUnbound:
      'Vermelding zonder bevestigde koppeling met een upload',
    reconciliationMissingUpload: 'Gekoppelde upload ontbreekt in dit dossier',
    reconciliationUploadUnlabelled: 'Upload zonder bevestigd lijstlabel',
    reconciliationNotDetected:
      'Upload niet gedetecteerd in de gescande conclusies',
    reconciliationGroupedReview:
      'Controleer deze mogelijk gegroepeerde verwijzingen handmatig. Zolang ze onopgelost zijn, meldt CaseProof geen uploads als niet gedetecteerd.',
    reconciliationGroupedOmitted: 'Andere groepen niet getoond',
    reconciliationUnscanned:
      'De hoofdtekst van de conclusies is niet gescand. CaseProof kan niet aangeven welke uploads niet in de conclusies zijn gedetecteerd.',
    crossExhibitTitle: 'Afstemming tussen stukken (indicatief)',
    crossExhibitScope:
      'Vergelijkt gedateerde gebeurtenissen, transactiereferenties, decimale bedragen en partijen over gemachtigde stukken. Strikt indicatief: bevestigt nooit een juridisch feit en vervangt geen menselijke beoordeling.',
    crossExhibitUnavailable:
      'De gegevens voor afstemming tussen stukken konden niet worden gevalideerd.',
    crossExhibitSourcesScanned: 'Gescande gemachtigde stukken',
    crossExhibitPagesScanned: 'Gescande pagina’s',
    crossExhibitContradictionsCount: 'Tegenstrijdige reeksen',
    crossExhibitWarningsCount: 'Onopgeloste waarschuwingen',
    crossExhibitCorroboratedCount: 'Overeenstemmende reeksen',
    crossExhibitTruncated:
      'De analysebeperkingen werden bereikt; bijkomende pagina’s of gebeurtenissen zijn niet onderzocht.',
    crossExhibitOmitted: 'Overige reeksen niet getoond',
    crossExhibitExcludedTitle: 'Uitgesloten stukpagina’s',
    crossExhibitNoClusters:
      'Er zijn geen reeksen over twee of meer stukken gekoppeld. Dit is geen goedkeuring.',
    crossExhibitClustersAria: 'Gebeurtenisreeksen tussen stukken',
    crossExhibitTimelineAria: 'Chronologische bronpassages',
    crossExhibitContradictory:
      'Tegenstrijdig bewijs — menselijke beoordeling vereist',
    crossExhibitWarning:
      'Onopgeloste waarschuwing — menselijke beoordeling vereist',
    crossExhibitCorroborated:
      'Overeenstemming tussen stukken — menselijke beoordeling blijft vereist',
    crossExhibitHumanRequired: 'Menselijke beoordeling vereist',
    crossExhibitMatchedIds: 'Gekoppelde referenties',
    crossExhibitMatchedAmounts: 'Bedragen',
    crossExhibitMatchedParties: 'Partijen',
    crossExhibitOcrOrigin: 'Betrouwbare OCR-scan (controleer origineel)',
    crossExhibitOpenFinding: 'Gekoppelde verwijzing openen',
    claimCoverageRun: 'Passages voor nazicht zoeken',
    claimCoverageLoading: 'De bewaarde versie wordt gescand.',
    claimCoverageError:
      'Deze versie kon niet worden gescand. Open de laatst gecontroleerde versie en probeer opnieuw.',
    claimCoveragePassages: 'Weergegeven passages',
    claimCoverageReferenced: 'Verwijzing gevonden of gekoppeld',
    claimCoverageSupportUnknown: 'Onderbouwing van de bewering niet beoordeeld',
    claimCoverageBody: 'Hoofdtekst',
    claimCoverageFootnotes: 'Voetnoten',
    claimCoverageEndnotes: 'Eindnoten',
    claimCoverageOtherPart: 'Andere Word-tekst',
    claimCoverageMissing: 'Geen verwijzing gevonden in de passage',
    claimCoveragePartial:
      'Onvolledige scan. Ook andere passages kunnen nazicht vereisen.',
    claimCoverageOmitted: 'Niet-getoonde passages',
    claimCoverageUnscanned: 'Niet-gescande documentonderdelen',
    claimCoverageNoGaps:
      'Er staan geen dergelijke passages in de lijst. Dat betekent niet dat alle beweringen zijn gecontroleerd.',
    claimCoveragePrevious: 'Vorige passages',
    claimCoverageNext: 'Volgende passages',
    claimCoveragePriority: 'Voorrang op basis van formulering',
    claimCoveragePriorityCaution:
      'Deze signalen zijn alleen gebaseerd op de formulering. Het zijn geen bevindingen en ook andere passages kunnen belangrijk zijn.',
    claimCoverageLegalCue: 'Mogelijke juridische conclusie',
    claimCoverageDisputeCue: 'Formulering die een feit betwist',
    claimCoverageNoNearby: 'Geen verwijzing in de directe omgeving gevonden',
    claimCoverageNearby: 'Verwijzingen in aangrenzende passages',
    claimCoverageNearbyCaution:
      'Deze passages grenzen aan elkaar in het ontwerp. CaseProof heeft niet vastgesteld welke verwijzing van toepassing is of de bewering ondersteunt.',
    claimCoverageBefore: 'Vorige passage',
    claimCoverageAfter: 'Volgende passage',
    modelAdviceTitle: 'Onafhankelijk modeladvies',
    modelAdviceDisclosure:
      'Start deze controle alleen als u het geselecteerde conceptfragment en de vastgelegde wettekst wilt versturen naar',
    modelAdviceNonAuthoritative:
      'Alleen advies. Het wijzigt dit rapport niet, legt geen beslissing vast en geeft geen vrijgave.',
    modelAdviceRun: 'Vraag modeladvies',
    modelClaimPreview: 'Volgende uitgelezen alinea bekijken',
    modelClaimCaution:
      'Lees de exacte passage en bron vóór verzending. Nabijheid bewijst niet dat de verwijzing van toepassing is.',
    modelClaimUnavailable: 'Er is geen geschikte volgende alinea.',
    modelClaimNoConsent:
      'Deze exacte alinea is niet vrijgegeven voor modelcontrole.',
    modelClaimRun: 'Stuur deze alinea voor controle',
    modelAdvicePending: 'Exacte fragmenten worden gecontroleerd…',
    modelAdviceUnavailable:
      'Geen modeladvies geverifieerd. Er is niet automatisch opnieuw geprobeerd.',
    modelAdviceMissing_annex:
      'Een bijlage ontbreekt in dit fragment. Raadpleeg ze voordat u de bewering beoordeelt.',
    modelAdviceMissing_receipt:
      'Een ontvangstbewijs ontbreekt in dit fragment. Raadpleeg het voordat u de bewering beoordeelt.',
    modelAdviceMissing_definition:
      'Een definitie ontbreekt in dit fragment. Raadpleeg ze voordat u de bewering beoordeelt.',
    modelAdviceUncertainRelevance:
      'Het model kon geen betrouwbaar relevant bronfragment aanwijzen. Vergelijk de bewering zelf met de bron.',
    modelAdvice_possible_overstatement: 'Mogelijke overdrijving van de regel',
    modelAdvice_possibly_unsupported:
      'De bron onderbouwt deze bewering mogelijk niet',
    modelAdviceInsufficientSource:
      'In de aangeleverde tekst is geen relevante passage gevonden. Controleer of de juiste bron is toegevoegd voordat u deze bewering beoordeelt.',
    modelAdviceUnresolvedConditions:
      'De AI meldt geen probleem, maar de juridische controle blijft onbeslist. Controleer de toepasselijke voorwaarden in de bron.',
    modelAdvice_no_issue_suggested:
      'Geen probleem gesignaleerd; geen juridische verificatie',
    lunaDeepReviewTitle: 'Na te lezen passages',
    lunaVerifyTitle: 'Dossier verifiëren',
    lunaEngineOnly: 'Alleen met de engine verifiëren',
    lunaConsentDraftDisclosure:
      'Door ‘Dossier verifiëren’ te kiezen, staat u CaseProof toe om de hoofdtekst van deze Word-versie in begrensde delen te versturen naar',
    lunaConsentDraftScope:
      'De analyse wijst passages aan die u kunt nakijken. Er worden geen originele bestanden of bewijsstukken verstuurd. De toestemming geldt alleen voor deze revisie en kan worden ingetrokken.',
    lunaConsentInventoryUnconfirmed:
      'De inventaris is niet bevestigd. Die beperking blijft zichtbaar in het rapport.',
    lunaSelectedConsentDisclosure:
      'Deze actie staat CaseProof toe om de geciteerde bewering en een fragment uit de vastgelegde bron te versturen naar',
    lunaSelectedConsentScope:
      'De toestemming geldt alleen voor deze bewering. Dit advies verandert de bevinding van de engine niet.',
    lunaConsentNotConfirmed:
      'Het rapport van de engine is beschikbaar. Toestemming voor de aanvullende analyse kon niet worden bevestigd.',
    lunaWithdrawConsent: 'Toestemming voor analyse intrekken',
    lunaConsentWithdrawn:
      'De toestemming voor deze revisie en de geselecteerde beweringen is ingetrokken. Al verstuurde gegevens worden niet teruggehaald.',
    lunaConsentWithdrawalUnconfirmed:
      'De intrekking kon niet worden bevestigd. De toestemming kan nog actief zijn.',
    lunaNotAvailable:
      'De aanvullende analyse is niet beschikbaar voor deze revisie. De bevindingen van de motor blijven beschikbaar.',
    lunaStale:
      'Deze revisie is verouderd. Open het nieuwste rapport voordat u de beoordeling voortzet.',
    lunaPartial:
      'De analyse is gedeeltelijk afgerond. De al gevonden passages staan hieronder.',
    lunaRefresh: 'Voortgang vernieuwen',
    lunaDeepReviewUnavailable_run_in_progress:
      'Er loopt al een analyse van deze revisie. Vernieuw de voortgang om het resultaat op te halen.',
    lunaDeepReviewUnavailable_outcome_unknown:
      'De uitkomst van het laatste verzoek is niet bevestigd. Er wordt niet automatisch een nieuw verzoek verstuurd.',
    lunaDeepReviewUnavailable_result_expired:
      'De opgeslagen analyse is verlopen. Ze geldt niet als resultaat voor deze beoordeling.',
    lunaDeepReviewUnavailable_settings_conflict:
      'Er bestaat al een analyse met andere instellingen voor deze revisie. Er is geen tweede analyse gestart.',
    lunaBodyOnly:
      'De dekking betreft alleen de hoofdtekst van het Word-document. Ze bevestigt niets over de bewijsstukken of de rest van het dossier.',

    engineVerifiedFindingsTitle: 'Bevindingen geverifieerd door de motor',
    lunaDeepReviewNotVerifiedNotice:
      'Geanalyseerd door Luna betekent niet geverifieerd of conform. Afwijzingen van de motor blijven zichtbaar en ongewijzigd.',
    lunaDeepReviewRunning:
      'Aanvullende passage-analyse loopt op de achtergrond…',
    lunaDeepReviewError:
      'De aanvullende analyse kon niet worden voltooid. De deterministische motorresultaten blijven ongewijzigd.',
    lunaDeepReviewUnavailable_authorization_missing:
      'Aanvullende analyse niet gestart: geen vastgelegde toestemming voor deze revisie. De bevindingen van de motor blijven beschikbaar.',
    lunaDeepReviewUnavailable_budget_exhausted:
      'Aanvullende analyse gestopt: dossierbudget bereikt. Overige alinea’s blijven « Niet onderzocht »; de motorbevindingen blijven beschikbaar.',
    lunaDeepReviewUnavailable_provider_error:
      'Aanvullende analyse mislukt door een fout bij de aanbieder. De bevindingen van de motor blijven beschikbaar.',
    lunaCoverageAnalyzed: 'Geanalyseerd door Luna',
    lunaCoverageNotExamined: 'Niet onderzocht',
    lunaCoverageInterrupted: 'Analyse onderbroken',
    lunaMetricsPass1: 'Kandidaten ronde 1',
    lunaMetricsPass2: 'Omissies ronde 2',
    lunaQueueEmpty: 'Geen kandidaat-beweringen voor deze revisie.',
    lunaBadgePass1: 'Ronde 1',
    lunaBadgePass2: 'Omissie ronde 2',
    lunaTier1Immutable: 'Motorresultaat (ongewijzigd)',
    lunaNoAiAdviceYet: 'Geen AI-advies',
    lunaSelectForDecision1: 'Verband met de bron onderzoeken',
    lunaAdviceUnavailableInsufficientSource:
      'Advies onmogelijk: onvoldoende bron',
    lunaAdviceSkippedTier1Caught:
      'Al gedetecteerd door de motor (geen AI-oproep)',
    lunaClientSummary:
      'CaseProof controleert de verwijzingen en stukken; de AI signaleert redeneringen om na te lezen; u beslist vóór neerlegging.',
    lunaReviewSideBySide:
      'Nazicht advocaat: motorbevindingen en AI-advies gescheiden',
    lunaFilterAll: 'Alle',
    lunaFilterPass1: 'Ronde 1',
    lunaCompare: 'Afwijkende adviezen bij deze bewering. Vergelijk de stukken.',
    lunaFilterPass2: 'Omissies ronde 2',
    lunaFilterUncited: 'Zonder bronverwijzing',
    lunaFilterEligible: 'Geschikt voor Decision-1',
    lunaParagraphLedgerTitle: 'Gedetailleerde dekking per alinea',
    lunaUnscannedParts: 'Niet-gescande Word-onderdelen',
    lunaQualifierWarning:
      'Geen advies gevraagd: dit fragment laat een voorbehoud of uitzondering weg. Lees de hele alinea na.',
    lunaTier1RejectionBanner:
      'Een afwijzing door de motor kan nooit door een AI-advies worden opgeheven.',
    lunaExhibitDecision1Run:
      'Vraag Decision-1-advies over de geverifieerde stukpagina',
    lunaAiTier1ConflictBanner:
      'Conflict: Decision-1 meldt geen probleem, maar de afwijzing van de motor blijft zichtbaar en ongewijzigd.',
    dossierLegalScope:
      'Controle aan de hand van het vastgelegde corpus. Onderbouwing en toepasselijkheid zijn niet beoordeeld.',
    lawNamedDocuments:
      'Vergelijk deze verwijzingen met het genoemde document. Deze herkenning identificeert of controleert geen stuk.',
    lawDraftContract: 'Overeenkomst',
    lawDraftInternalRules: 'Intern reglement',
    lawDraftLocationsOnly:
      'Enkel artikelverwijzingen herkend in het ontwerp. Er is geen wettekst of argument gecontroleerd.',
    dossierLegalUnavailable:
      'Het ingestelde corpus kon niet worden gecontroleerd.',
    dossierLegalPartial:
      'De juridische dekking is onvolledig: sommige passages of bevindingen ontbreken.',
    dossierLegalNoRows:
      'Geen ondersteunde juridische verwijzingen gevonden in de gecontroleerde tekst.',
    dossierLegalSyntheticFixture:
      'Fictieve testbronnen. Dit is geen officiële juridische collectie.',
    dossierLegalVersionUnresolved:
      'De in het ontwerp aangehaalde versie is niet geverifieerd.',
    dossierLegalEditionChoiceRequired:
      'Het corpus bevat meerdere versies. Kies één versie van deze wet voordat u de verwijzing controleert.',
    dossierChooseEdition: 'Deze editie gebruiken en opnieuw controleren',
    dossierChooseEditionScope:
      'Start een nieuwe controle van alleen deze verwijzing. Dit bepaalt niet welk recht van toepassing is. Datum in het ontwerp:',
    dossierChooseEditionRefused:
      'De editiewijziging is niet bevestigd. Ververs het dossier om de huidige controle te bekijken.',
    dossierLegalArticleMissingInEdition:
      'Het aangehaalde artikel is in deze taal niet beschikbaar in de gekozen versie. Er is geen andere versie gebruikt.',
    dossierLegalExcerpt: 'Fragment, niet het volledige artikel.',
    legalNoCorpus:
      'Er is geen corpus gekozen voor dit dossier. Geen enkel artikel kan worden geverifieerd.',
    legalReasonLabelPrefix: 'Reden:',
    legalClaimSupportUnassessed:
      'Juridische draagwijdte: door advocaat te beoordelen.',
    legalNoArticleStored: 'Geen bewaard artikel voor deze verwijzing.',
    legalNoRulesEvaluated:
      'Er is geen door de advocaat bepaalde voorwaarde geëvalueerd voor deze controle.',
    legalChoiceConfirm: 'Ik bevestig deze vaststelling zoals weergegeven',
    legalChoiceDismiss: 'Ik wijs deze vaststelling af',
    legalChoiceNeedsInfo: 'Bijkomende informatie vereist',
    legalChoiceOmission: 'Een relevante passage of stuk werd niet getoond',
    legalLedgerUnavailable:
      'Het ondertekende register is niet beschikbaar. Er kan niets worden vastgelegd.',
    legalLedgerStale:
      'Het register is gekoppeld aan een andere controle. Herlaad vóór uw beslissing.',
    packDownloadBtn: 'Offline controlepakket downloaden (.zip)',
    packPreparing: 'Pakket wordt voorbereid…',
    packError:
      'Het pakket kon niet worden voorbereid of komt niet overeen met deze controle. Herlaad de pagina.',
    exhibitsHeading: 'Stukverwijzingen en bevestigde inventaris',
    exhibitsLoading: 'Stukverwijzingen laden…',
    exhibitsError:
      'Stukverwijzingen zijn niet beschikbaar. Er wordt geen cache getoond.',
    exhibitsNone: 'Geen genummerde stukverwijzing gedetecteerd.',
    exhibitNotInInventory: 'Niet op bevestigde inventaris',
    exhibitUndetermined: 'Beoordeling vereist',
    conditionsHeading: 'Door de advocaat bepaalde voorwaarden',
    conditionsLoading: 'Voorwaarden laden…',
    conditionsUnavailable:
      'Voorwaarden zijn niet beschikbaar. Er kan niets worden getoond of opgeslagen.',
    conditionsSaveBtn: 'Voorwaarde opslaan',
    conditionsRemoveBtn: 'Verwijderen',
    conditionsIdLabel: 'Identificatie (kleine letters, cijfers, streepjes)',
    conditionsLabelField: 'Titel van de voorwaarde',
    conditionsQuestionField: 'Vraag voor de advocaat (optioneel)',
    conditionsTriggerField:
      'Triggerwoorden in de conclusies (komma-gescheiden)',
    conditionsEvidenceField:
      'Te zoeken woorden in de stukken (komma-gescheiden)',
    conditionsPiecesField: 'Enkel deze stukken (optioneel, bv. Stuk 1)',
    conditionNoPassage: 'Geen passage gevonden in de gelezen stukken',
    triageSummaryLabel: 'Filter vaststellingen per controlecategorie',
    bannerInventoryUnconfirmed:
      'Inventaris nog niet bevestigd: afhankelijke stukidentiteiten blijven “Niet beoordeeld” tot u de koppeling bevestigt.',
    bannerInventoryAction: 'Inventaris bevestigen',
    bannerInventoryInlineBtn: 'Koppelingen hier bekijken',
    bannerInventoryInlineTitle:
      'Niet-bevestigde stukkoppelingen (progressief overzicht)',
    bannerInventoryInlineHint:
      'Deze verwijzingen blijven “Niet beoordeeld” tot elke Stuk/Pièce ↔ bestandskoppeling op het inventarisscherm is bevestigd.',
    linkConditionsLegal: 'Voorwaarden & wetsartikelen',
    omissionQuickBtn: 'Omissie melden',
    omissionQuickTitle: 'Ontbrekende passage melden (snelkoppeling)',
    omissionQuickHint:
      'Indien een relevante clausule of stukpassage ontbreekt in de conclusies of scan, registreer dit als expliciete omissiemelding in het juridisch overzicht.',
    omissionQuickLink: 'Open juridisch & omissie-overzicht',
    lexicalCueReservationTitle: 'Weggelaten voorbehoud · Beoordeling vereist',
    lexicalCueInvoiceTitle:
      'Uitgereikte factuur tegenover beweerde betaling · Beoordeling vereist',
    lexicalCueExpertTitle:
      'Voorlopig deskundigenverslag tegenover definitief besluit · Beoordeling vereist',
    lexicalCueContradictoryTitle:
      'Tegenstrijdig bewijs tussen passages · Menselijke beoordeling vereist',
    evidenceStatusUnresolved:
      'Bewijsstatus niet beschikbaar. Controleer het originele stuk.',
    lexicalCueStatusDisclaimer:
      'Gemarkeerd voor beoordeling door de advocaat — niet semantisch geverifieerd.',
    ariaReferencesQueue: 'Gedetecteerde verwijzingen',
    ariaReadingLayout: 'Leesindeling',
    ariaQuotationDerived: 'Citaat en afgeleide brontekst',
    ariaVerificationCoverage: 'Controle- en verwerkingsdekking',
    processingProgressHeading: 'Verwerkingsvoortgang en resterende dekking',
    processingCitedLabel: 'Verwerkte geciteerde pagina’s',
    processingRemainingCitedLabel: 'Resterende geciteerde pagina’s',
    processingFailedCitedLabel: 'Mislukte geciteerde pagina’s',
    processingUncitedLabel: 'Niet-geciteerde pagina’s niet verwerkt',
    processingCacheHitsLabel: 'OCR-cachetreffers (ongewijzigde versies)',
    processingReliableOcrLabel: 'Betrouwbare OCR-scans (advies mogelijk)',
    processingUnreliableOcrLabel: 'Onbetrouwbare scans (geblokkeerd)',
    processingHumanNote:
      'Betrouwbare OCR-passages blijven afgeleide tekst die menselijke controle vereist en gelden nooit als exacte letterlijke overeenkomst.',
    ariaWordHandoff:
      'Volledige Microsoft Word-bewerking en ondertekende import',
    ariaWordRoundtripParity: 'Beslissingspariteit na Word-rondgang',
    bannerPaginationUnmapped:
      'Niet-gekoppelde of strijdige paginering: PDF-, gedrukte en bundelpagina’s blijven strikt gescheiden.',
    bannerOcrUnreliable:
      'Onleesbare of onbetrouwbare scan gedetecteerd: inspecteer rechtstreeks de bewaarde originele pagina.',
    bannerPartialCoverage:
      'Gedeeltelijke DOCX-dekking: bepaalde zones (kop-/voetteksten, tekstvakken of niet-ondersteunde delen) werden niet gescand.',
    bannerFilterAction: 'Betrokken tonen',
    exhibitsConfirmedComplete: 'Inventaris bevestigd en volledig verklaard',
    exhibitsConfirmedIncomplete:
      'Inventaris bevestigd, niet volledig verklaard',
    exhibitsUnconfirmed:
      'Geen bevestigde inventaris voor deze conclusies. Niets is aan een bestand gekoppeld.',
    exhibitsDetectedLabel: 'Gedetecteerd:',
    exhibitsLocatedLabel: 'teruggevonden op de inventaris:',
    exhibitsContentNotCompared: 'Inhoud niet vergeleken met de conclusies.',
    exhibitsUncitedPrefix:
      'Inventarisposten zonder gedetecteerde vermelding in de geanalyseerde tekst:',
    exhibitsUncitedDisclaimer:
      'Dit is geen vaststelling dat ze niet geciteerd werden.',
    statusCueFlagTitle: 'Lexicale vlag · Beoordeling vereist',
    statusCueFlagClaimVsSource: 'Formulering conclusies vs. stuk:',
    statusCueFlagDisclaimer:
      'Gerichte lexicale signalering — controleert geen juridische betekenis. Inspecteer de oorspronkelijke passage en beslis.',
    runImmediateUnconfirmedBtn:
      'Directe controle starten (inventaris niet bevestigd)',
    reservationCueAdvisory:
      'Adviesmelding, te lezen samen met het volledige artikel (status ongewijzigd).',
    reservationCueOutside: 'Voorbehoudswoord buiten de geciteerde passage',
    reservationCueNegation: 'Ontkenningswoord in de aangrenzende zin',
    reservationCueAround: 'Bewaarde artikeltekst rondom:',
    reportEyebrowHistorical: 'Historisch rapport · alleen-lezen',
    reportEyebrowCurrent: 'Actueel bewaard rapport',
    clearReferenceSearch: 'Zoekfilter wissen',
    noRefsDetected:
      'Geen expliciete verwijzingen gedetecteerd. Controleer de verwerkingsdekking vóór u conclusies trekt.',
    noRefsInFilter:
      'Geen vaststellingen in dit filter. Kies “Alles tonen” om het volledige bereik te bekijken.',
    bannerFailedSourcePages:
      'Niet-verwerkte of mislukte PDF-bronpagina’s gedetecteerd. Inspecteer de brondekking vóór u conclusies trekt.',
    reopenSourceBtn: 'Bron opnieuw openen',
    viewerPrevPage: 'Vorige bronpagina',
    viewerNextPage: 'Volgende bronpagina',
    viewerZoomOut: 'Uitzoomen',
    viewerZoomIn: 'Inzoomen',
    viewerRotatePage: 'Pagina draaien',
    legalDetectedPrefix: 'Gedetecteerd:',
    legalLookedAtPrefix: 'Geanalyseerd:',
    legalNotLookedAtPrefix: 'Niet geanalyseerd:',
    legalNotDetectedDisclaimer:
      'Een niet-gedetecteerde verwijzing is geen geverifieerde verwijzing.',
    legalSourcePrefix: 'Bron:',
    legalRowCheckedPrefix: 'Gecontroleerde passage:',
    legalNoQuotationOnly: 'geen citaat (enkel de verwijzing)',
    legalQuoteNotLocated: ' (exacte positie niet gevonden)',
    legalHighlightLegend:
      'Volle markering = gecontroleerd door deze rij. Gestippeld = andere verwijzing of citaat in dezelfde passage, afzonderlijk gecontroleerd op een eigen rij',
    legalHighlightDisclaimerSuffix: 'hier dekt de gestippelde delen niet.',
    sourceOpenTimeout: 'Het openen van de PDF overschreed het tijdsbudget.',
    sourceOpenFailed:
      'Deze bron kon niet worden geopend. Zij is mogelijk niet beschikbaar, niet ondersteund of buiten het inspectiebudget.',
    historicalOriginalPrefix: 'Historische originele versie · alleen-lezen.',
    filingPdfParityTitle:
      'Pariteit definitieve neerleggings-PDF ↔ geverifieerd DOCX',
    filingPdfParityLead:
      'Controleer vóór neerlegging (e-Deposit / DPA-Deposit) of de tekstlaag van de geëxporteerde PDF overeenstemt met deze geverifieerde DOCX-versie om vergissing met een ouder ontwerp te vermijden.',
    filingPdfParityFileLabel: 'Definitieve neerleggings-PDF (.pdf, max 10 MiB)',
    filingPdfParityRunBtn: 'Definitieve PDF controleren tegenover dit DOCX',
    filingPdfParityChecking:
      'Tekstlaag van definitieve PDF vergelijken met geverifieerd DOCX…',
    filingPdfParityError:
      'Pariteitscontrole van PDF mislukt. Gebruik een geldige, niet-versleutelde PDF (max 10 MiB, max 64 pagina’s) voor het huidige ontwerp.',
    filingPdfParityVerifiedDocxLabel: 'SHA-256 geverifieerd DOCX:',
    filingPdfParityPdfLabel: 'SHA-256 gecontroleerde PDF:',
    filingPdfParityCountsPrefix: 'Pagina’s:',
    filingPdfParityTokensPrefix: 'Tokens (DOCX / PDF):',
    filingPdfParityMissingTextPages:
      'Pagina’s zonder extraheerbare tekstlaag (OCR onbetrouwbaar — geblokkeerd):',
    filingPdfParityDiffsHeading: 'Vastgestelde verschillen in tekstlaag',
    filingPdfParityDocxExcerpt: 'Geverifieerd DOCX:',
    filingPdfParityPdfExcerpt: 'Aangeboden PDF:',
    filingPdfParityReasonsLabel: 'Redencodes:',
    moreActionsLabel: 'Meer dossieracties',
    signInEmailLabel: 'E-mailadres',
    signInPasswordLabel: 'Wachtwoord',
    signInShowPassword: 'Wachtwoord tonen',
    signInHidePassword: 'Wachtwoord verbergen',
    signInSubmit: 'Aanmelden',
    signInSubmitting: 'Aanmelden…',
    signInHint:
      'Meld u aan met een bestaand werkruimteaccount. Herladen vereist opnieuw aanmelden; de sessie blijft uitsluitend in het geheugen.',
    exportsBackLink: 'Terug naar toegestane rapporten',
    exportsEyebrow: 'Afsluiting en beoordeelde export',
    exportsTitle: 'Beoordeelde exports en historiek',
    exportsLead:
      'Exports bewaren het bereik en de onzekerheid. Zij certificeren geen juridische steun, juistheid of neerlegging ter griffie.',
    exportsPreviewHeading: 'Voorbeeld van exportbereik',
    exportsHistoryHeading: 'Historiek van bevroren exports',
    exportsHistoryEmpty:
      'Er bestaan nog geen beoordeelde exports voor deze conclusies.',
    exportsReviewDetailsBtn: 'Exportdetails bekijken',
    exportsNoEligibleError:
      'Geen beoordeelde export mogelijk. Sla eerst een menselijke beslissing op voor een vaststelling.',
    exportsRecallNotMeasured:
      'De detectiegraad van verwijzingen werd niet gemeten.',
    exportsPendingInspectLabel:
      'Inspecteer en beoordeel openstaande vaststellingen:',
    exportsReviewIncomplete:
      'Beoordeling onvolledig. Een volledige export blijft geblokkeerd.',
    exportsReviewComplete:
      'Beoordeling voltooid voor gedetecteerde vaststellingen; dit betekent geen volledige dossierdekking.',
    draftRegionPrefix: 'Documentzone',
    draftShaPrefix: 'originele SHA-256',
    signInLimitsSummary: 'Verwerkings- en toegangsgrenzen',
    signInLimitsBody:
      'Ontwikkelingswerkruimte voor synthetische validatie. Een lokale interface bepaalt niet waar documenten worden verwerkt. Verwerkingslocatie, bewaring, back-ups en vertrouwelijk gebruik vereisen een afzonderlijk goedgekeurd beleid.',
    connectSessionBtn: 'Hostsessie verbinden',
    exportsReviewedOf: 'van',
    exportsDetectedReviewed: 'gedetecteerde vaststellingen beoordeeld;',
    exportsPendingSuffix: 'openstaand.',
    exportsReviewLinkPrefix: 'Beoordeel',
    reviewDecisionTitle: 'Menselijke beslissing en duurzaam ontvangstbewijs',
    reviewDecisionNotice:
      'Technische vaststellingen blijven ongewijzigd. Dit is een afzonderlijk toerekenbare menselijke beslissing, geen juridische certificering.',
    reviewLedgerLoading: 'Huidig beslissingenregister laden…',
    reviewLedgerError:
      'Register niet beschikbaar. Een beslissing kan niet veilig worden opgeslagen.',
    reviewNoDecisionYet:
      'Nog geen menselijke beslissing opgeslagen voor deze verwijzing.',
    reviewInspectFirst:
      'Open en inspecteer eerst de bewaarde originele pagina vóór u een beslissing opslaat.',
    reviewDispositionLegend: 'Beoordeling — geen standaardselectie',
    reviewNotAssessedPrompt:
      'Niet beoordeeld. Kies pas een oordeel na inspectie van het originele stuk en de context.',
    reviewDispSupported: 'Bevestigen als onderbouwd na inspectie',
    reviewDispQualified: 'Onderbouwing nuanceren (met voorbehoud)',
    reviewDispLegalQualified: 'Een nuancering of bewijslacune noteren',
    reviewDispContradicted: 'Tegenspraak bevestigen',
    reviewRationaleLabel:
      'Motivering (verplicht, zichtbaar voor bevoegde beoordelaars)',
    reviewSaveBtn: 'Menselijke beslissing opslaan',
    reviewNextBtn: 'Volgende bevinding',
    reviewSkipForNowBtn: 'Voorlopig overslaan (geen beslissing)',
    reviewHumanReviewLabel: 'Menselijke beoordeling',
    reviewHistoryLabel: 'Opgeslagen beslissingen',
    reviewDecisionUnknown: 'Onbekende beslissing',
    reviewSupportUnavailable:
      'Onderbouwing bevestigen vereist een geïdentificeerd stuk en gecontroleerde bronlocatie.',
    reviewReviewerLabel: 'Beoordelaar',
    reviewRequestLabel: 'verzoek',
    exhibitIdentityUnresolved: 'bronidentiteit niet bevestigd',
    exhibitReferenceGroupsSuffix: 'groepen van stukken en verwijzingen',
    reviewSavedConfirm:
      'Opgeslagen. Uw beslissing is bevestigd in het duurzame register.',
    reviewSaveNextBtn: 'Opslaan en volgende',
    correctionTitle: 'Begrensde DOCX-correctie voorstellen',
    correctionNotice:
      'Enkel de exacte verwijzing in een ondersteunde DOCX-alinea kan worden vervangen. De vervangtekst neemt de opmaak van het eerste segment over; omliggende tekst blijft ongewijzigd. Bevestiging vereist uw eigen opgeslagen menselijke beslissing op deze versie.',
    correctionReviewRequired:
      'Een opgeslagen menselijke beslissing voor deze verwijzing en versie is vereist. Sla eerst uw beslissing op.',
    correctionRefreshReceiptBtn: 'Ontvangstbewijs vernieuwen',
    correctionExactOriginalLabel: 'Exacte oorspronkelijke tekst',
    correctionReplacementLabel: 'Voorgestelde vervangtekst',
    correctionValidatePreviewBtn: 'Exact voorbeeld valideren',
    correctionProposedChange: 'Voorgestelde wijziging (niet bevestigd)',
    correctionCommitBtn: 'Bevestigen en nieuw ontwerp activeren',
    mattersEyebrow: 'Controlewerkruimte',
    mattersHeading: 'Uw toegestane dossiers',
    mattersLead: 'Kies een dossier uit uw huidige aangemelde sessie.',
    mattersCreateLink: 'Privédossier aanmaken',
    mattersRefreshBtn: 'Dossiers vernieuwen',
    mattersRefreshingBtn: 'Vernieuwen…',
    mattersOpenByIdLink: 'Rapport openen via identificatiecodes',
    mattersSearchPlaceholder: 'Filter op titel, dossier-ID of status…',
    mattersUntitledFallback: 'Dossier zonder titel',
    mattersCreatedPrefix: 'Aangemaakt op',
    reportsLegacyBookmark:
      'Deze opgeslagen link gebruikte de vorige volgorde. De eerste chronologische pagina wordt getoond.',
    mattersColMatter: 'Dossier',
    mattersColRevision: 'Revisie',
    mattersColState: 'Status',
    reportsBackLink: 'Terug naar toegestane dossiers',
    reportsHeading: 'Bewaarde rapporten',
    reportsChronologicalNotice:
      'Rapporten staan van nieuwste naar oudste (Europe/Brussels). Elk rapport is een historische controle; openen hercontroleert toegang en bronkoppelingen zonder een nieuwe controle te starten.',
    reportsSourcesLink: 'Bronstukken en import',
    reportsOpenLabel: 'Bewaard rapport openen',
    reportsReviewedExportsLink: 'Beoordeelde exports',
    reportsColReport: 'Snapshot',
    reportsColDate: 'Aangemaakt (Brussel)',
    reportsColActions: 'Acties',
    exhibitTabsLabel: 'Tabbladen van gedetecteerde stukken',
    exhibitSelectLabel: 'Stuk',
    exhibitFilterLabel: 'Stukken filteren',
    exhibitFilterPlaceholder: 'Stukken filteren…',
    exhibitCountSuffix: 'stukken',
    ariaDraftReference: 'Alleen-lezen verwijzing in de conclusie',
    reportsCreatedPrefix: 'Aangemaakt:',
    queueOutsideFilterNote:
      ' De geselecteerde verwijzing valt buiten dit filter; zij blijft open ter inspectie.',
    queueRefPagesLabel: 'Verwijzingspagina’s',
    queuePrevRefs: 'Vorige verwijzingen',
    queueNextRefs: 'Volgende verwijzingen',
    railCollapseLabel: 'Invouwen',
    railExpandLabel: 'Uitvouwen',
    exportsSelectReleasePrefix: 'Selecteer versie',
    exportsSelectedHeading: 'Geselecteerde bevroren versie',
    exportsOutputFormatLabel: 'Uitvoerformaat',
    exportsVerifyDownloadPrefix: 'SHA-256 verifiëren en downloaden',
    exportsHmacTerm:
      'Server-ondertekend HMAC-ontvangstbewijs (Server-Signed HMAC Receipt)',
    exportsHmacDesc:
      ' (geauthenticeerde versie gebonden aan deze snapshot en manifest-SHA-256) — onderscheiden van een ',
    exportsDigestTerm: 'offline SHA-256-digest (Offline SHA-256 Digest)',
    exportsDigestDesc: ' (losstaande ZIP-bytecontrole). ',
    exportsNotQesPrefix:
      'Geen van beide is een gekwalificeerde elektronische handtekening of ',
    exportsConstatTerm: 'constat d’huissier',
    exportsReleasedByPrefix: 'Vrijgegeven door geauthenticeerd account:',
    exportsReleaseIntentNote:
      ' Dit registreert de vrijgave-intentie, geen juridische certificering of handtekening.',
    exportsOriginalsLabel: 'Gekoppelde bewaarde originelen:',
    exportsDestinationsHeading: 'Bevroren verwijzingsbestemmingen',
    openReportEyebrow: 'Bewijswerkruimte',
    openReportHeading: 'Een bewaard rapport openen',
    openReportLead:
      'Open een bestaande snapshot via de identificatiegegevens. U kunt ook een toegestaan dossier selecteren om de bewaarde rapporten te bekijken. De toegang wordt bij opening opnieuw gecontroleerd.',
    openReportBack: 'Terug naar toegestane dossiers',
    openReportErrorMissing: 'Vul alle drie de rapportidentificaties in.',
    openReportMatterLabel: 'Dossier-ID',
    openReportBriefLabel: 'Conclusieversie-ID',
    openReportSnapshotLabel: 'Snapshot SHA-256',
    openReportSubmitBtn: 'Rapport openen',
    createMatterBack: 'Terug naar toegestane dossiers',
    createMatterHeading: 'Een privédossier aanmaken',
    createMatterOrgLabel: 'Organisatie',
    createMatterOrgPlaceholder: 'Kies een organisatie',
    createMatterTitleLabel: 'Dossiertitel',
    createMatterTitleInvalid:
      'Kies een organisatie en vul een niet-lege titel van maximaal 160 tekens in, zonder besturingstekens.',
    createMatterSubmitBtn: 'Dossier aanmaken',
    createMatterSubmittingBtn: 'Dossier aanmaken…',
    createMatterReconcileBtn: 'Aanmaak controleren',
    intakeBackMatters: 'Toegestane dossiers',
    intakeBackReports: 'Bewaarde rapporten',
    intakeHeading: 'De bronbundel bewaren',
    intakeRefreshBtn: 'Bronstatus vernieuwen',
    intakeRegisteredHeading:
      'Geregistreerde originelen en ondertekende teruglezing',
    intakeContinueInventory: 'Inventaris en paginering bekijken',
    intakePreserveBtn: 'Originelen bewaren of verzoenen',
    intakePreservingBtn: 'Originelen bewaren…',
    intakeStopBtn: 'Overdracht stoppen',
    leaveUnsavedTitle: 'Niet-opgeslagen werk verlaten?',
    leaveUnsavedBody:
      'Ingevoerde waarden en geselecteerde bestanden worden gewist. Een gestopte bewerking op afstand kan al zijn opgeslagen; heropen de actuele status ter controle.',
    leaveUnsavedStay: 'Hier blijven',
    leaveUnsavedDiscard: 'Verlaten en wissen',
    rightsToggleOpen: 'Verwerkingsrechten',
    rightsToggleClose: 'Verwerkingsrechten verbergen',
    rightsPanelHeading: 'Verwerkingsrechten van het bronstuk',
    rightsScopeNote:
      'Kantoorbeleid voor stukken die de cliënt heeft geüpload en als vertrouwelijk heeft aangeduid. Verwerking en export blijven geblokkeerd totdat een mandaat is geregistreerd. De mandaatreferentie van het kantoor wordt privé aan de serverzijde bewaard en nooit terug getoond. Deze registratie legt het mandaat van het kantoor vast; zij vormt geen gekwalificeerde elektronische handtekening.',
    rightsLoading: 'Huidige verwerkingsrechten lezen…',
    rightsRefreshBtn: 'Rechten vernieuwen',
    rightsRefreshingBtn: 'Rechten vernieuwen…',
    rightsEffectiveHeading: 'Momenteel van kracht (effectieve rechten)',
    rightsEffectiveNote:
      'Wat CaseProof momenteel op deze versie afdwingt, rekening houdend met eventuele beperkingen op eerdere versies.',
    rightsRecordedHeading: 'Geregistreerde beslissing op deze versie',
    rightsRecordedNote:
      'De laatste eigen beslissing voor deze versie. Wijzigingen hieronder werken alleen deze versie bij.',
    rightsRecordedByPrefix: 'Geregistreerd door ',
    rightsInheritedRowNotice:
      'Automatisch overgenomen van een eerdere versie bij het aanmaken van deze revisie. Dit is geen afzonderlijke handmatige beslissing op deze versie.',
    rightsTimezoneBrussels: 'Brussel',
    rightsStatusLabel: 'Status van de beslissing',
    rightsStatusMissing: 'Niet geregistreerd (standaard geblokkeerd)',
    rightsStatusPresentPrefix: 'Geregistreerd · versie ',
    rightsAuthRefStatusLabel: 'Mandaatreferentie van het kantoor',
    rightsAuthRefPresent: 'Geregistreerd (nooit getoond)',
    rightsAuthRefAbsent: 'Niet geregistreerd',
    rightsPermProcess: 'Verwerken (controleren, tekstextractie en OCR)',
    rightsPermExport: 'Exporteren binnen dit dossier',
    rightsPermIndex: 'Indexeren voor dossierzoekopdrachten',
    rightsPermCrossMatter: 'Gebruiken over dossiers heen',
    rightsAllowed: 'Toegestaan',
    rightsBlocked: 'Geblokkeerd',
    rightsRestrictedByParent: 'Beperkt door een eerdere versie',
    rightsParentMissingNotice:
      'De effectieve rechten zijn momenteel geblokkeerd omdat voor een eerdere versie van dit document nog geen mandaat is geregistreerd. De eigen beslissing van deze versie blijft hieronder bewaard.',
    rightsParentMismatchNotice:
      'De effectieve rechten zijn momenteel geblokkeerd omdat een eerdere versie van dit document een andere oorsprong of classificatie heeft. De eigen beslissing van deze versie blijft hieronder bewaard.',
    rightsInheritedHeading: 'Eerdere versies met een beperking',
    rightsInheritedNote:
      'Een beperking op een eerdere versie blijft van toepassing totdat die daar wordt aangepast:',
    rightsFormLegend: 'Geregistreerde beslissing voor deze versie bijwerken',
    rightsDerivedFormNote:
      'De vakjes hieronder starten vanuit de eigen geregistreerde beslissing van deze versie, niet vanuit het beperkte effectieve overzicht hierboven. Beperkingen op een eerdere versie blijven gelden totdat ze daar worden bijgewerkt.',
    rightsRefInputLabel: 'Mandaatreferentie van het kantoor',
    rightsRefInputPlaceholder: 'bv. MANDAAT-2026-041',
    rightsRefInputHint:
      'Verplicht wanneer verwerking is ingeschakeld (max. 256 tekens, geen besturingstekens). Privé aan de serverzijde bewaard en nooit terug getoond.',
    rightsRefReenterHint:
      'Er is al een referentie geregistreerd. Voer de mandaatreferentie van het kantoor opnieuw in om een nieuwe versie met verwerking op te slaan.',
    rightsPermissionsLegend: 'Toestemmingen geregistreerd voor deze versie',
    rightsSubmitCreateBtn: 'Verwerkingsrechten registreren (versie 1)',
    rightsSubmitUpdatePrefix: 'Update registreren (versie ',
    rightsSubmittingBtn: 'Rechten registreren…',
    rightsSavedNoticePrefix:
      'Verwerkingsrechten opgeslagen en bevestigd als versie ',
    rightsSupersededNoticePrefix: 'Uw update is opgeslagen als versie ',
    rightsSupersededNoticeMid:
      ', maar er is al een nieuwere versie actief: versie ',
    rightsReplayedNoticePrefix: 'Dubbele inzending genegeerd voor versie ',
    rightsIdentifiersSummary: 'Technische identificaties',
    rightsErrorRefRequired:
      'Voer een niet-lege mandaatreferentie van het kantoor in voordat u verwerking inschakelt.',
    rightsErrorRefInvalid:
      'De mandaatreferentie van het kantoor mag maximaal 256 tekens bevatten en geen besturingstekens.',
    rightsLoadDenied:
      'Verwerkingsrechten voor dit bestand zijn niet beschikbaar met uw huidige rechten. Uw sessie blijft actief.',
    rightsLoadFailed:
      'Huidige verwerkingsrechten konden niet worden gelezen. Vernieuw om de laatste opgeslagen status te bekijken.',
    rightsWriteForbidden:
      'Uw account heeft geen toestemming om verwerkingsrechten in dit dossier te wijzigen. Uw sessie blijft actief.',
    rightsWriteUnavailable:
      'Deze bestandsversie is niet langer beschikbaar om verwerkingsrechten te wijzigen. Vernieuw om de dossierstatus te controleren.',
    rightsWriteConflict:
      'Er is een andere update opgeslagen vóór de uwe. Vernieuw de rechten om de nieuwste versie te bekijken voordat u opnieuw opslaat.',
    rightsWriteValidation:
      'Deze instellingen konden niet worden opgeslagen. Controleer de mandaatreferentie van het kantoor en de gekozen toestemmingen.',
    rightsWriteUnknown:
      'We konden niet bevestigen of uw update is opgeslagen. Probeer ongewijzigd opnieuw om veilig te controleren zonder duplicaat, of vernieuw de rechten om de laatste opgeslagen status te bekijken.',
    rightsErrorInvalidCommand:
      'Deze invoer kon lokaal niet worden gevalideerd. Controleer de mandaatreferentie van het kantoor en probeer opnieuw.',
    rightsRetryUnchangedBtn: 'Ongewijzigde inzending opnieuw proberen',
    lunaConsentExpiryNote:
      'De toestemming vervalt automatisch na 5 minuten voor deze exacte versie.',
    lunaConsentNotRecalledHint:
      'U kunt de toestemming op elk moment intrekken; reeds verzonden gegevens kunnen niet bij de externe aanbieder worden teruggehaald.',
    wordRoundtripNoTransfer:
      'Geen eerdere menselijke beslissing wordt overgedragen naar een nieuwe DOCX-versie. Controleer elke gewijzigde of betrokken bevinding opnieuw voor export.',
    mattersVersionLabel: 'Revisie',
    mattersStateLabel: 'Opgeslagen status',
    mattersCatalogNotice:
      'Deze ontwikkelingscatalogus toont maximaal 100 dossiers. Dossiertoegang geeft geen recht tot beoordeling, correctie of export. Elk verzoek wordt afzonderlijk geautoriseerd.',
    mattersLoadingNotice: 'Toegestane dossiers laden…',
    mattersUnavailableNotice:
      'De dossiercatalogus is niet beschikbaar. Vernieuw om opnieuw te proberen. Er worden geen gecachte dossiers getoond.',
    mattersEmptyNotice:
      'Er zijn geen toegestane dossiers teruggegeven. Controleer uw rechten bij de beheerder of vernieuw.',
    mattersReturnedCountSuffix: 'teruggegeven dossiers',
    mattersPrevBtn: 'Vorige dossiers',
    mattersNextBtn: 'Volgende dossiers',
    mattersPagesNav: 'Dossierpagina’s',
    reportsInvalidLinkNotice: 'Deze dossierlink is ongeldig.',
    reportsLoadingNotice: 'Bewaarde rapporten laden…',
    reportsUnavailableNotice:
      'Rapporten zijn niet beschikbaar voor dit dossier. Er worden geen gecachte rapporten getoond.',
    reportsRefreshBtn: 'Rapporten vernieuwen',
    reportsFirstBtn: 'Eerste rapporten',
    reportsNextBtn: 'Volgende rapporten',
    reportsPagesNav: 'Rapportpagina’s',
    reportsTzLabel: '(Europe/Brussel)',
    rightsVersionWord: 'versie',
    findingMatchScopeInline:
      'Letterlijke controle op de gecontroleerde paginaweergave; juridische redenering en echtheid van de bron worden niet beoordeeld.',
    recheckDeltaAria: 'Verschillenvergelijking na hercontrole',
    recheckNoTransferNotice:
      'Eerdere AI-adviezen en menselijke beslissingen worden nooit overgedragen naar een nieuwe revisie. Controleer elke gewijzigde of onopgeloste bevinding opnieuw.',
    recheckFilterAria: 'Vergelijkingsrijen filteren',
    recheckFilterChanged: 'Gewijzigd en onopgelost',
    recheckFilterAllPrev: 'Alle vorige',
    recheckFilterAllCurr: 'Alle hergecontroleerde',
    recheckEmptyFilter:
      'Geen bevindingen komen overeen met het huidige filter.',
    recheckColStatus: 'Status',
    recheckColRef: 'Referentie',
    recheckColPrev: 'Vorig',
    recheckColCurr: 'Hergecontroleerd',
    recheckColInspect: 'Inspecteren',
    recheckStatusResolved: 'Opgelost',
    recheckStatusNewlyBroken: 'Nieuwe afwijking',
    recheckStatusChanged: 'Gewijzigd',
    recheckStatusStillUnresolved: 'Nog onopgelost',
    recheckStatusUnchanged: 'Ongewijzigd',
    recheckStatusAdded: 'Toegevoegd bij hercontrole',
    recheckStatusRemoved:
      'Afwezig bij hercontrole — controleer of opgelost of hergenummerd',
    recheckTechDetailsSummary:
      'Technische details, referentieverloop en ruwe dekkings-JSON',
    recheckOpenPrevPrefix: 'Open',
    recheckOpenPrevSuffix: 'in vorig rapport',
    recheckOpenCurrSuffix: 'in hergecontroleerd rapport',
    recheckCountChanged: 'gewijzigd',
    recheckCountResolved: 'opgelost',
    recheckCountNewlyBroken: 'nieuwe afwijkingen',
    recheckCountStillUnresolved: 'nog onopgelost',
    recheckCountRemoved: 'afwezig',
    legalReasonExactMatch:
      'Het geciteerde fragment komt letterlijk overeen met het opgeslagen artikel.',
    legalReasonQuoteMismatch:
      'Het geciteerde fragment komt niet overeen met de opgeslagen artikeltekst.',
    legalReasonUnchecked:
      'Citatie gevonden in het corpus; geen letterlijke vergelijking uitgevoerd.',
    legalReasonUnknownPrefix: 'Motorreden',
    wbTabsLabel: 'Rapportweergaven',
    wbTabReview: 'Verificatie',
    wbTabCoverage: 'Dekking',
    wbTabLegal: 'Juridische bronnen',
    wbTabAi: 'AI-beoordeling',
    wbMobilePaneLabel: 'Leesvenster',
    wbMobileQueue: 'Lijst',
    wbMobileDraft: 'Ontwerp',
    wbMobileSource: 'Bron',
    wbCopyHash: 'Kopiëren',
    wbCopiedHash: 'Gekopieerd',
    wbSnapshotShortLabel: 'Snapshot',
    wbCorpusShortLabel: 'Corpus',
    reportsEmptyBody:
      'Er zijn nog geen bewaarde rapporten voor dit dossier. Bewaar uw brondocumenten om de controle te starten.',
    reportsEmptyCta: 'Bronneninvoer starten',
    lawRoutesSummary:
      'Genoemde contracten en interne reglementen (geen wetgeving)',
    lawUnassessedSummary: 'Niet-beoordeelde artikelvermeldingen in het ontwerp',
    legalTabCitations: 'Citaties',
    legalTabExhibits: 'Stukken',
    legalTabConditions: 'Voorwaarden',
    legalTabRules: 'Regels',
    legalFilterAll: 'Alles',
  },
};

const STATE_VALUES: Record<Locale, Record<string, string>> = {
  en: {
    resolved: 'Identified',
    not_in_inventory: 'Not in the inventory',
    source_missing: 'Source missing',
    ambiguous: 'Ambiguous',
    not_assessed: 'Not assessed',
    mapped: 'Page located',
    unmapped: 'Page not located',
    conflicting: 'Conflicting pagination',
    exact_match: 'Exact match',
    quote_not_found: 'Quote not found',
    representation_conflict: 'Representation conflict',
    ocr_unreliable: 'OCR unreliable',
    translation_review_required: 'Translation to review',
    multiple_matches: 'Multiple matches',
    supported: 'Support confirmed',
    qualified: 'Support qualified',
    contradicted: 'Support contradicted',
    match_observed: 'Match observed',
    mismatch_detected: 'Mismatch detected',
    cannot_verify: 'Cannot verify',
  },
  fr: {
    resolved: 'Pièce identifiée',
    not_in_inventory: 'Absente du bordereau',
    source_missing: 'Source introuvable',
    ambiguous: 'Identification ambiguë',
    not_assessed: 'Non évaluée',
    mapped: 'Page localisée',
    unmapped: 'Page non localisée',
    conflicting: 'Pagination contradictoire',
    exact_match: 'Citation exacte',
    quote_not_found: 'Citation absente',
    representation_conflict: 'Représentation contradictoire',
    ocr_unreliable: 'Texte OCR peu fiable',
    translation_review_required: 'Traduction à vérifier',
    multiple_matches: 'Plusieurs correspondances',
    supported: 'Appui confirmé',
    qualified: 'Appui nuancé',
    contradicted: 'Appui contredit',
    match_observed: 'Correspondance constatée',
    mismatch_detected: 'Écart constaté',
    cannot_verify: 'Contrôle impossible',
  },
  nl: {
    resolved: 'Stuk geïdentificeerd',
    not_in_inventory: 'Niet in de inventaris',
    source_missing: 'Bron niet gevonden',
    ambiguous: 'Identificatie dubbelzinnig',
    not_assessed: 'Niet beoordeeld',
    mapped: 'Pagina gevonden',
    unmapped: 'Pagina niet gevonden',
    conflicting: 'Paginering tegenstrijdig',
    exact_match: 'Citaat exact',
    quote_not_found: 'Citaat niet gevonden',
    representation_conflict: 'Weergave tegenstrijdig',
    ocr_unreliable: 'OCR-tekst onbetrouwbaar',
    translation_review_required: 'Vertaling te controleren',
    multiple_matches: 'Meerdere overeenkomsten',
    supported: 'Ondersteuning bevestigd',
    qualified: 'Ondersteuning genuanceerd',
    contradicted: 'Ondersteuning tegengesproken',
    match_observed: 'Overeenstemming vastgesteld',
    mismatch_detected: 'Afwijking vastgesteld',
    cannot_verify: 'Controle onmogelijk',
  },
};

const SUPPORT_NOT_ASSESSED_LABEL: Record<Locale, string> = {
  en: 'No decision',
  fr: 'Aucune décision',
  nl: 'Geen beslissing',
};

/** Use the dimension namespace: a human decision is not machine verification. */
export function localizeStateLabel(
  locale: Locale,
  raw: string,
  dimension?: string,
): string {
  const key = raw.toLowerCase();
  if (dimension === 'support' && key === 'not_assessed')
    return SUPPORT_NOT_ASSESSED_LABEL[locale];
  return (
    STATE_VALUES[locale][key] ??
    STATE_VALUES.en[key] ??
    raw.replaceAll('_', ' ')
  );
}

const DIMENSION_LABELS: Record<Locale, Record<string, string>> = {
  en: {},
  fr: {
    Identity: 'Identité pièce',
    'Page mapping': 'Pagination',
    Fidelity: 'Fidélité citation',
    'Human support': 'Décision humaine',
    'Human support (frozen report)': 'Décision humaine (rapport figé)',
  },
  nl: {
    Identity: 'Identiteit stuk',
    'Page mapping': 'Paginering',
    Fidelity: 'Citaatgetrouwheid',
    'Human support': 'Menselijke beoordeling',
    'Human support (frozen report)':
      'Menselijke beoordeling (bevroren rapport)',
  },
};

export interface LocaleContextValue {
  locale: Locale;
  setLocale: (next: Locale) => void;
  t: (key: string) => string;
  stateLabel: (value: string, dimension?: string) => string;
  dimensionLabel: (label: string) => string;
  legalStatusLabel: (status: string) => string;
  categoryLabel: (category: ResultCategory) => string;
}

const LocaleContext = createContext<LocaleContextValue | null>(null);

export function LocaleProvider({
  children,
  initial,
}: {
  children: ReactNode;
  initial?: Locale;
}) {
  const [locale, setLocale] = useState<Locale>(
    () => initial ?? detectInitialLocale(),
  );
  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.documentElement.lang = locale;
    }
  }, [locale]);

  const value = useMemo<LocaleContextValue>(() => {
    const dict = MESSAGES[locale];
    return {
      locale,
      setLocale,
      t: (key: string) => dict[key] ?? MESSAGES.en[key] ?? key,
      stateLabel: (raw: string, dimension?: string) =>
        localizeStateLabel(locale, raw, dimension),
      dimensionLabel: (label: string) =>
        DIMENSION_LABELS[locale][label] ?? label,
      legalStatusLabel: (status: string) => {
        if (status === 'PASS') return dict.legalPass ?? status;
        if (status === 'FAIL') return dict.legalFail ?? status;
        if (status === 'UNVERIFIED') return dict.legalUnverified ?? status;
        if (status === 'UNDETERMINED') return dict.legalUndetermined ?? status;
        return status;
      },
      categoryLabel: (category: ResultCategory) => {
        const map: Record<ResultCategory, string> = {
          correspondance: dict.catCorrespondance ?? 'Literal match',
          ecart: dict.catEcart ?? 'Mismatch',
          impossible: dict.catImpossible ?? 'Check impossible',
          appreciation: dict.catAppreciation ?? 'Appraisal required',
        };
        return map[category];
      },
    };
  }, [locale]);

  return (
    <LocaleContext.Provider value={value}>{children}</LocaleContext.Provider>
  );
}

export function useLocale(): LocaleContextValue {
  const ctx = useContext(LocaleContext);
  if (ctx) return ctx;
  return {
    locale: 'en',
    setLocale: () => {},
    t: (key: string) => MESSAGES.en[key] ?? key,
    stateLabel: (raw: string, dimension?: string) =>
      localizeStateLabel('en', raw, dimension),
    dimensionLabel: (label: string) => label,
    legalStatusLabel: (status: string) => {
      if (status === 'PASS') return MESSAGES.en.legalPass ?? status;
      if (status === 'FAIL') return MESSAGES.en.legalFail ?? status;
      if (status === 'UNVERIFIED') return MESSAGES.en.legalUnverified ?? status;
      if (status === 'UNDETERMINED')
        return MESSAGES.en.legalUndetermined ?? status;
      return status;
    },
    categoryLabel: (category: ResultCategory) => {
      const map: Record<ResultCategory, string> = {
        correspondance: MESSAGES.en.catCorrespondance ?? 'Literal match',
        ecart: MESSAGES.en.catEcart ?? 'Mismatch',
        impossible: MESSAGES.en.catImpossible ?? 'Check impossible',
        appreciation: MESSAGES.en.catAppreciation ?? 'Appraisal required',
      };
      return map[category];
    },
  };
}

export function LanguageSwitcher() {
  const { locale, setLocale, t } = useLocale();
  return (
    <div className="locale-switch" role="group" aria-label={t('languageLabel')}>
      {SUPPORTED.map((code) => (
        <button
          key={code}
          type="button"
          className="locale-btn"
          aria-pressed={locale === code}
          onClick={() => setLocale(code)}
        >
          {code.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
