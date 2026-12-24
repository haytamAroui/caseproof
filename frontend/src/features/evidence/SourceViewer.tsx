import { useEffect, useRef, useState } from 'react';
import type { FindingView } from '../../shared/api';
import {
  boundedInspection,
  InspectionTimeout,
} from '../../shared/pdf/lifecycle';
import { pageSpaceLabel } from './pageSpaces';
import { ApiClient, parseViewer } from '../../shared/api';
import { useLocale } from '../../shared/i18n';
import {
  Button,
  IconChevronLeft,
  IconChevronRight,
  IconMinus,
  IconPlus,
  IconRotateCw,
  Notice,
} from '../../shared/ui';
import type { DocumentInspection } from '../../shared/pdf/geometry';
import type { PdfPageResult, RasterRegion } from '../../shared/pdf/geometry';
import {
  parseRasterRegions,
  projectRasterBox,
} from '../../shared/pdf/geometry';
export interface ViewerScope {
  caseId: string;
  briefId: string;
  snapshot: string;
  referenceId: string;
  historical?: boolean;
}
function positionedOcr(
  regions: RasterRegion[],
  result: PdfPageResult | null,
  page: number,
  hash: string,
) {
  if (!result) return [];
  return regions.flatMap((region) => {
    if (
      region.page_number !== page ||
      region.original_sha256 !== hash ||
      !region.ocr_word
    )
      return [];
    const box = projectRasterBox(
      { ...region, bbox: region.ocr_word.bbox },
      result,
    );
    return box ? [{ region, box }] : [];
  });
}
interface SourceViewerProps {
  api: ApiClient;
  scope: ViewerScope;
  finding: FindingView;
  onInspected?: () => void;
}
export function SourceViewer(props: SourceViewerProps) {
  const [attempt, setAttempt] = useState(0);
  if (props.finding.reference_id !== props.scope.referenceId)
    return (
      <Notice error>The source selection changed. Reopen this report.</Notice>
    );
  return (
    <SourceInspection
      key={JSON.stringify([props.scope, attempt])}
      {...props}
      onRetry={() => setAttempt((value) => value + 1)}
    />
  );
}
function SourceInspection({
  api,
  scope,
  finding,
  onRetry,
  onInspected,
}: SourceViewerProps & { onRetry: () => void }) {
  const frame = useRef<HTMLDivElement>(null);
  const [availableWidth, setAvailableWidth] = useState(600);
  const canvas = useRef<HTMLCanvasElement>(null);
  const overlay = useRef<HTMLCanvasElement>(null);
  const engine = useRef<DocumentInspection | null>(null);
  const [ready, setReady] = useState(false);
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [rendering, setRendering] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<PdfPageResult | null>(null);
  const [search, setSearch] = useState('');
  const [showBoxes, setShowBoxes] = useState(true);
  const [showOcr, setShowOcr] = useState(false);
  const [mapping, setMapping] = useState('');
  const [hash, setHash] = useState('');
  const [legacy, setLegacy] = useState(0);
  const [rasterRegions, setRasterRegions] = useState<RasterRegion[]>([]);
  const [unassessed, setUnassessed] = useState(0);
  const [mappedPage, setMappedPage] = useState<number | null>(null);
  const [version, setVersion] = useState('');
  const { caseId, briefId, snapshot, referenceId, historical = false } = scope;
  useEffect(() => {
    if (!frame.current) return;
    const observer = new ResizeObserver((entries) => {
      const width = Math.max(
        100,
        Math.min(2000, Math.round(entries[0]?.contentRect.width ?? 600)),
      );
      setAvailableWidth((previous) => (previous === width ? previous : width));
    });
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const pixels = canvas.current,
      boxes = overlay.current;
    let inspection: DocumentInspection | null = null;
    const base = `/v2/matters/${encodeURIComponent(caseId)}/briefs/${encodeURIComponent(briefId)}/dossier`;
    const path = historical
      ? `${base}/history/${encodeURIComponent(snapshot)}/references/${encodeURIComponent(referenceId)}/viewer`
      : `${base}/snapshots/${encodeURIComponent(snapshot)}/references/${encodeURIComponent(referenceId)}/viewer`;
    void (async () => {
      try {
        const context = parseViewer(await api.get(path, controller.signal), {
          caseId,
          briefId,
          snapshot,
          referenceId,
        });
        const bytes = await api.pdf(
          path + '/original',
          {
            sha256: context.original_sha256,
            snapshot,
            length: context.byte_length,
          },
          controller.signal,
        );
        const regions = parseRasterRegions(
          await api.get(path + '/regions', controller.signal),
          {
            snapshot,
            sha256: context.original_sha256,
            version: context.version_id,
          },
        );
        if (controller.signal.aborted) return;
        setRasterRegions(regions.regions);
        setUnassessed(regions.unassessed);
        const { PdfInspection } = await import('../../shared/pdf/engine');
        if (controller.signal.aborted) return;
        inspection = new PdfInspection();
        engine.current = inspection;
        await boundedInspection(
          inspection.open(bytes),
          controller.signal,
          () => {
            void inspection?.close();
          },
        );
        if (controller.signal.aborted) return;
        setHash(context.original_sha256);
        setVersion(context.version_id);
        setMappedPage(context.pdf_page);
        setPages(inspection.pages);
        setMapping(context.page_mapping);
        setLegacy(context.legacy_region_count);
        if (context.pdf_page !== null && context.pdf_page > inspection.pages)
          throw new Error('Mapped page unavailable');
        setPage(context.pdf_page ?? 1);
        setRendering(true);
        setReady(true);
      } catch (reason) {
        if (!controller.signal.aborted)
          setError(
            reason instanceof InspectionTimeout
              ? 'sourceOpenTimeout'
              : 'sourceOpenFailed',
          );
        void inspection?.close();
      }
    })();
    return () => {
      controller.abort();
      void inspection?.close();
      engine.current = null;
      if (pixels) {
        pixels.width = 0;
        pixels.height = 0;
      }
      if (boxes) {
        boxes.width = 0;
        boxes.height = 0;
      }
    };
  }, [api, caseId, briefId, snapshot, referenceId, historical]);
  useEffect(() => {
    if (!ready || !engine.current || !canvas.current) return;
    let active = true;
    const inspection = engine.current;
    setRendering(true);
    setError('');
    setResult(null);
    const controller = new AbortController();
    void boundedInspection(
      inspection.render(
        canvas.current,
        page,
        zoom,
        rotation,
        Math.max(1, Math.min(devicePixelRatio || 1, 3)),
        availableWidth,
      ),
      controller.signal,
      () => {
        void inspection.close();
      },
    )
      .then((value) => {
        if (active) setResult(value);
      })
      .catch((reason: unknown) => {
        if (active) {
          if (canvas.current) canvas.current.width = 0;
          setResult(null);
          setError(
            reason instanceof InspectionTimeout
              ? 'svRenderTimeout'
              : 'svRenderFailed',
          );
        }
      })
      .finally(() => {
        if (active) setRendering(false);
      });
    return () => {
      active = false;
      inspection.cancelRender();
      controller.abort();
    };
  }, [ready, page, zoom, rotation, availableWidth]);
  useEffect(() => {
    if (!overlay.current || !canvas.current) return;
    const layer = overlay.current;
    layer.width = canvas.current.width;
    layer.height = canvas.current.height;
    const context = layer.getContext('2d');
    if (!context || !result) return;
    const xScale = layer.width / result.width,
      yScale = layer.height / result.height;
    context.strokeStyle = getComputedStyle(layer).getPropertyValue('--focus');
    context.lineWidth = 2 * xScale;
    for (const region of showBoxes ? rasterRegions : []) {
      if (region.page_number !== page || region.original_sha256 !== hash)
        continue;
      const box = projectRasterBox(region, result);
      if (!box) continue; // Unsupported geometry is never guessed.
      context.strokeRect(
        box[0] * xScale,
        box[1] * yScale,
        (box[2] - box[0]) * xScale,
        (box[3] - box[1]) * yScale,
      );
    }
    if (showOcr) {
      const words = positionedOcr(rasterRegions, result, page, hash);
      words.forEach(({ box }, index) => {
        context.strokeRect(
          box[0] * xScale,
          box[1] * yScale,
          (box[2] - box[0]) * xScale,
          (box[3] - box[1]) * yScale,
        );
        context.font = `${Math.max(12, 12 * xScale)}px sans-serif`;
        context.fillStyle = context.strokeStyle;
        context.fillText(
          String(index + 1),
          box[0] * xScale,
          Math.max(12, box[1] * yScale),
        );
      });
    }
    if (!showBoxes || !search.trim()) return;
    for (const item of result.textBoxes.filter((item) =>
      item.text.includes(search),
    )) {
      const [x1, y1, x2, y2] = item.box;
      context.strokeRect(
        x1 * xScale,
        y1 * yScale,
        (x2 - x1) * xScale,
        (y2 - y1) * yScale,
      );
    }
  }, [result, search, showBoxes, showOcr, rasterRegions, page, hash]);
  useEffect(() => {
    if (
      result &&
      !rendering &&
      mapping === 'mapped' &&
      page === mappedPage &&
      !historical
    ) {
      onInspected?.();
    }
  }, [result, rendering, mapping, page, mappedPage, historical, onInspected]);
  function clearPage() {
    if (canvas.current) canvas.current.width = 0;
    if (overlay.current) overlay.current.width = 0;
    engine.current?.cancelRender();
    setResult(null);
    setRendering(true);
  }
  const matches =
    result && search.trim()
      ? result.textBoxes.filter((item) => item.text.includes(search)).length
      : 0;
  const ocrWords = positionedOcr(rasterRegions, result, page, hash);
  const { t, stateLabel } = useLocale();
  const formatPageSpace = (raw: string) =>
    raw === 'Not supplied' ? t('notSupplied') : raw;
  return (
    <section className="source-viewer" aria-label={t('svAria')}>
      <div className="source-viewer-header">
        <h3>{t('sourcePixelsHeading')}</h3>
        <details className="source-scope-note">
          <summary>{t('scopeLimits')}</summary>
          <Notice>{t('sourceScopeBody')}</Notice>
        </details>
      </div>
      {error && (
        <>
          <Notice error>{t(error)}</Notice>
          <Button onClick={onRetry}>{t('reopenSourceBtn')}</Button>
        </>
      )}
      {!ready && !error && <Notice>{t('svOpening')}</Notice>}
      {ready && (
        <>
          <dl
            className="dimensions dimensions-compact"
            aria-label={t('svRefPageSpaces')}
          >
            <div
              className="dimension"
              data-tone={
                mapping === 'mapped'
                  ? 'success'
                  : mapping === 'conflicting'
                    ? 'error'
                    : 'impossible'
              }
            >
              <dt>{t('refPdfPage')}</dt>
              <dd>
                {mappedPage ??
                  (mapping === 'conflicting'
                    ? t('svMapConflict')
                    : t('svMapUnmapped'))}
              </dd>
            </div>
            <div className="dimension" data-tone="neutral">
              <dt>{t('printedPage')}</dt>
              <dd>
                {formatPageSpace(
                  pageSpaceLabel(finding.page_spaces, 'printed', mappedPage),
                )}
              </dd>
            </div>
            <div className="dimension" data-tone="neutral">
              <dt>{t('bundlePage')}</dt>
              <dd>
                {formatPageSpace(
                  pageSpaceLabel(finding.page_spaces, 'bundle', mappedPage),
                )}
              </dd>
            </div>
          </dl>
          {(finding.fidelity === 'ocr_unreliable' ||
            finding.fidelity === 'representation_conflict') && (
            <Notice>
              {finding.fidelity === 'ocr_unreliable'
                ? t('svOcrUnreliable')
                : t('svRepresentationConflict')}
            </Notice>
          )}
          {mappedPage !== null && page !== mappedPage && (
            <Notice>
              {t('svBrowsePage')} {mappedPage}; {t('svBrowsePageEnd')}
            </Notice>
          )}
          {(legacy > 0 || unassessed > 0) && (
            <Notice>
              {t('svLegacy')} {unassessed}
              {t('svLegacyEnd')}
            </Notice>
          )}
          {rasterRegions.length > 0 && (
            <p role="status" className="viewer-meta-line">
              {
                rasterRegions.filter(
                  (region) =>
                    region.page_number === page &&
                    result &&
                    projectRasterBox(region, result),
                ).length
              }{' '}
              {t('svRasterOutline')}
            </p>
          )}
          {ocrWords.length > 0 && (
            <>
              <div
                className="inspection-modes"
                role="group"
                aria-label={t('svModes')}
              >
                <Button
                  aria-pressed={!showOcr}
                  onClick={() => setShowOcr(false)}
                >
                  {t('svOriginalPixels')}
                </Button>
                <Button
                  aria-pressed={showOcr}
                  onClick={() => setShowOcr((value) => !value)}
                >
                  {showOcr ? t('svHideOcrWords') : t('svShowOcrWords')}
                </Button>
              </div>
              {showOcr && (
                <div>
                  <p>{t('svOcrScope')}</p>
                  <ol aria-label={t('svOcrWordsAria')}>
                    {ocrWords.map(({ region }) => (
                      <li key={region.region_id}>{region.ocr_word!.text}</li>
                    ))}
                  </ol>
                </div>
              )}
            </>
          )}
          {rasterRegions.some(
            (region) => region.page_number === page && region.ocr_word,
          ) &&
            ocrWords.length <
              rasterRegions.filter(
                (region) => region.page_number === page && region.ocr_word,
              ).length && <Notice>{t('svOcrPositionMissing')}</Notice>}
          <div
            className="viewer-controls viewer-controls-compact"
            aria-label={t('svPageControls')}
          >
            <div className="viewer-control-group">
              <Button
                className="button-ghost viewer-btn-compact"
                aria-label={t('viewerPrevPage')}
                title={t('viewerPrevPage')}
                disabled={page <= 1}
                onClick={() => {
                  clearPage();
                  setPage((p) => p - 1);
                }}
              >
                <IconChevronLeft size={14} />
              </Button>
              <span className="viewer-readout">
                {t('pdfPageLabel')} {page} {t('ofWord')} {pages}
              </span>
              <Button
                className="button-ghost viewer-btn-compact"
                aria-label={t('viewerNextPage')}
                title={t('viewerNextPage')}
                disabled={page >= pages}
                onClick={() => {
                  clearPage();
                  setPage((p) => p + 1);
                }}
              >
                <IconChevronRight size={14} />
              </Button>
            </div>
            <div className="viewer-control-group">
              <Button
                className="button-ghost viewer-btn-compact"
                aria-label={t('viewerZoomOut')}
                title={t('viewerZoomOut')}
                disabled={zoom <= 0.5}
                onClick={() => {
                  clearPage();
                  setZoom((z) => z - 0.25);
                }}
              >
                <IconMinus size={14} />
              </Button>
              <span className="viewer-readout">
                {t('zoomWord')} {Math.round(zoom * 100)}%
              </span>
              <Button
                className="button-ghost viewer-btn-compact"
                aria-label={t('viewerZoomIn')}
                title={t('viewerZoomIn')}
                disabled={zoom >= 2}
                onClick={() => {
                  clearPage();
                  setZoom((z) => z + 0.25);
                }}
              >
                <IconPlus size={14} />
              </Button>
              <Button
                className="button-ghost viewer-btn-compact"
                aria-label={t('viewerRotatePage')}
                title={t('viewerRotatePage')}
                onClick={() => {
                  clearPage();
                  setRotation((r) => (r + 90) % 360);
                }}
              >
                <IconRotateCw size={14} />
              </Button>
            </div>
          </div>
          <div className="viewer-utility-row">
            <label className="viewer-search-field">
              <span className="viewer-search-label">{t('findOnPage')}</span>
              <input
                value={search}
                placeholder={t('findOnPagePlaceholder')}
                onChange={(event) => setSearch(event.target.value)}
                autoComplete="off"
                maxLength={4096}
                spellCheck={false}
              />
            </label>
            {search && (
              <Button
                className="button-ghost viewer-btn-compact"
                onClick={() => setSearch('')}
              >
                {t('clearPageSearch')}
              </Button>
            )}
            <Button
              className="button-secondary viewer-btn-compact"
              aria-pressed={showBoxes}
              onClick={() => setShowBoxes((v) => !v)}
            >
              {showBoxes ? t('hideBoxes') : t('showBoxes')}
            </Button>
            {mappedPage !== null && (
              <Button
                className="button-ghost viewer-btn-compact"
                disabled={page === mappedPage}
                onClick={() => {
                  clearPage();
                  setPage(mappedPage);
                }}
              >
                {t('returnToRefPage')}
              </Button>
            )}
          </div>
          {search && (
            <p role="status" className="viewer-meta-line">
              {matches} {t('svSearchOccurrences')}
            </p>
          )}
          <div className="viewer-status-bar">
            <span>
              {historical ? `${t('historicalOriginalPrefix')} ` : ''}
              {t('refPageMappingLabel')} {stateLabel(mapping)}.
              {mapping !== 'mapped' ? ' ' + t('svExploreOnly') : ''}
            </span>
            <p role="status">
              {rendering
                ? t('renderingSourcePage')
                : result
                  ? t('sourcePageRendered')
                  : ''}
            </p>
          </div>
        </>
      )}
      <div
        ref={frame}
        className="viewer-scroll"
        role="region"
        aria-label={t('svScroll')}
        tabIndex={0}
      >
        <div
          className={`viewer-page viewer-zoom-${zoom * 100}`}
          aria-busy={rendering}
        >
          <canvas role="img" ref={canvas} aria-label={t('svPixelsAria')}>
            {t('svCanvasFallback')}
          </canvas>
          <canvas ref={overlay} className="viewer-overlay" aria-hidden="true" />
        </div>
      </div>
      {result && (
        <>
          <details>
            <summary>{t('svDerivedText')}</summary>
            <pre>{result.text || t('svNoText')}</pre>
          </details>
          <details>
            <summary>{t('svGeometry')}</summary>
            <pre>
              {JSON.stringify(
                {
                  originalSha256: hash,
                  sourceVersion: version,
                  referenceId,
                  snapshot,
                  physicalPage: page,
                  viewBox: result.view,
                  userUnit: result.userUnit,
                  rotation: result.rotation,
                  viewportTransform: result.transform,
                  coordinateSpace:
                    'PDF user space → actual viewport → backing pixels; CSS fits the same aspect ratio',
                },
                null,
                2,
              )}
            </pre>
          </details>
        </>
      )}
    </section>
  );
}
