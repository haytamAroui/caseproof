"""Resumable signed-user worker: no stored bearer, no admin/RLS bypass, no LLM."""
from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event, Thread
from typing import Any

from application.capacity_envelope import MAX_INTAKE_BYTES, MAX_TOTAL_DOSSIER_PAGES, MAX_VISUAL_WORKERS
from application.extraction.contracts import ExtractionError
from application.litigation.ocr_cache import OCRCacheKey, OCRPageCache
from apps.api.dossier_journey import canonical
from apps.api.signed_document_parse import parse_verified_original
from apps.api.signed_page_jobs import SignedPageJobs
from infrastructure.parsers.limited import LimitedDocumentParser
from infrastructure.parsers.ocr_geometry_sidecar import encode_page_geometry
from infrastructure.parsers.pdf_ocr import LocalPDFOCR, OCRUnavailable, PDFOCRAdapter
from packages.evidence_kernel.domain.source_versions import SourceVersion


class SignedPageWorker:
    def __init__(
        self,
        jobs: SignedPageJobs,
        ocr: PDFOCRAdapter | None = None,
        *,
        cache: OCRPageCache | None = None,
        max_workers: int = 2,
    ):
        if type(max_workers) is not int or not 1 <= max_workers <= MAX_VISUAL_WORKERS:
            raise ExtractionError('bounded worker concurrency required')
        self.jobs = jobs
        self.ocr = ocr or LocalPDFOCR()
        self.cache = cache
        self.max_workers = max_workers
        self.engine = LimitedDocumentParser().identity + ';ocr=poppler+tesseract-tsv-v1;image=' + os.getenv('CASEPROOF_OCR_IMAGE', 'local-unapproved')

    def inputs(
        self,
        bearer: str,
        case: str,
        request: str,
        *,
        cited_pages: set[tuple[str, int]] | None = None,
    ) -> tuple[dict[str, Any], dict[str, bytes]]:
        context = self.jobs.dossier.rpc(bearer, case, 'context')
        sources, originals = self.jobs.dossier.sources(bearer, case, inspect_pdf=False)
        if sum(len(raw) for raw in originals.values()) > MAX_INTAKE_BYTES:
            raise ExtractionError('worker_bundle_byte_limit')
        pages: list[dict[str, Any]] = []
        for source in sorted(sources, key=lambda x: x['version_id']):
            if source['role'] != 'exhibit' or source['media_type'] != 'application/pdf':
                continue
            _, manifest = parse_verified_original(document_id=source['document_id'], version_id=source['version_id'],
                                                   data=originals[source['version_id']], media_type='application/pdf')
            for page in manifest['pages']:
                entry: dict[str, Any] = {'document_id': source['document_id'], 'version_id': source['version_id'],
                                         'original_sha256': source['sha256'], 'pdf_page': page['pdf_page'],
                                         'needs_ocr': page['status'] == 'needs_ocr'}
                if cited_pages is not None:
                    entry['cited'] = (source['version_id'], page['pdf_page']) in cited_pages
                pages.append(entry)
        if not 1 <= len(pages) <= MAX_TOTAL_DOSSIER_PAGES:
            raise ExtractionError('worker_bundle_page_limit')
        if cited_pages is not None:
            pages.sort(key=lambda item: (0 if item.get('cited') else 1, item['version_id'], item['pdf_page']))
        return {'schema': 'caseproof-page-job-v1', 'case_id': case, 'request_id': request,
                'bundle_signature': context['bundle_signature'], 'engine_version': self.engine, 'pages': pages}, originals

    def enqueue(
        self,
        bearer: str,
        case: str,
        request: str,
        *,
        cited_pages: set[tuple[str, int]] | None = None,
    ) -> dict[str, Any]:
        manifest, _ = self.inputs(bearer, case, request, cited_pages=cited_pages)
        serialized = canonical(manifest)
        return self.jobs.call(bearer, case, request, 'enqueue',
                              {'manifest': serialized, 'manifest_hash': hashlib.sha256(serialized.encode()).hexdigest()})

    def run(
        self,
        bearer: str,
        case: str,
        request: str,
        *,
        max_pages: int = MAX_TOTAL_DOSSIER_PAGES,
        max_workers: int | None = None,
    ) -> dict[str, Any]:
        workers = self.max_workers if max_workers is None else max_workers
        if type(max_pages) is not int or not 1 <= max_pages <= MAX_TOTAL_DOSSIER_PAGES:
            raise ExtractionError('bounded worker batch required')
        if type(workers) is not int or not 1 <= workers <= MAX_VISUAL_WORKERS:
            raise ExtractionError('bounded worker concurrency required')
        status = self.jobs.call(bearer, case, request, 'status')
        stored_manifest_pages: Any = None
        try:
            stored_manifest = json.loads(status['manifest'])
            if isinstance(stored_manifest, dict) and isinstance(stored_manifest.get('pages'), list):
                stored_manifest_pages = stored_manifest['pages']
        except (ValueError, TypeError, KeyError):
            stored_manifest_pages = None
        cited_pages: set[tuple[str, int]] | None = None
        if isinstance(stored_manifest_pages, list) and any(
            isinstance(p, dict) and 'cited' in p for p in stored_manifest_pages
        ):
            cited_pages = {
                (p['version_id'], p['pdf_page'])
                for p in stored_manifest_pages
                if isinstance(p, dict) and p.get('cited') is True
            }
        if cited_pages is not None:
            manifest, originals = self.inputs(bearer, case, request, cited_pages=cited_pages)
        else:
            manifest, originals = self.inputs(bearer, case, request)
        if canonical(manifest) != status['manifest'] or hashlib.sha256(canonical(manifest).encode()).hexdigest() != status['manifest_hash']:
            raise ExtractionError('worker_manifest_changed')
        expected_keys = {p['version_id'] + ':' + str(p['pdf_page']) for p in manifest['pages']}
        if len(expected_keys) != len(manifest['pages']):
            raise ExtractionError('worker_duplicate_page_identity')
        completed_rows = status['results']
        completed = {r['page_key'] for r in completed_rows}
        if len(completed) != len(completed_rows) or not completed.issubset(expected_keys):
            raise ExtractionError('worker_invalid_checkpoint')
        for key in completed:
            self.jobs.read_page(bearer, case, request, key, job=status)
        if status['state'] == 'succeeded':
            return status
        lease = self.jobs.call(bearer, case, request, 'claim')
        token = lease['lease_token']
        stop, lost = Event(), Event()

        def heartbeat() -> None:
            while not stop.wait(20):
                try:
                    self.jobs.call(bearer, case, request, 'heartbeat', {'lease_token': token})
                except Exception:
                    lost.set()
                    return
        renew = Thread(target=heartbeat, daemon=True)
        renew.start()
        pending = sorted(
            [p for p in manifest['pages'] if p['version_id'] + ':' + str(p['pdf_page']) not in completed],
            key=lambda item: (0 if item.get('cited') is True else 1, item['version_id'], item['pdf_page']),
        )[:max_pages]
        # Parse each text-bearing source once, not once per physical page.
        parsed_sources: dict[str, tuple[str, dict[str, Any]]] = {}
        for page in pending:
            if not page['needs_ocr'] and page['version_id'] not in parsed_sources:
                raw = originals[page['version_id']]
                parsed_sources[page['version_id']] = parse_verified_original(
                    document_id=page['document_id'], version_id=page['version_id'],
                    data=raw, media_type='application/pdf')

        def process(page: dict[str, Any]) -> None:
            if lost.is_set():
                raise ExtractionError('worker_lease_lost')
            raw = originals[page['version_id']]
            if hashlib.sha256(raw).hexdigest() != page['original_sha256']:
                raise ExtractionError('worker_source_changed')
            artifact: dict[str, Any] = {'schema': 'caseproof-page-artifact-v1', 'org_id': lease['org_id'],
                'actor_id': lease['actor_id'], 'case_id': case, 'request_id': request, 'manifest_hash': status['manifest_hash'],
                'engine_version': self.engine, **page, 'semantic_support': 'not_assessed'}
            if page['needs_ocr']:
                try:
                    cache_key = OCRCacheKey(
                        tenant_scope=str(lease['org_id']),
                        case_id=case,
                        document_id=page['document_id'],
                        source_version_id=page['version_id'],
                        original_sha256=page['original_sha256'],
                        page_number=page['pdf_page'],
                        engine_version=self.engine[:512],
                        languages='nl+fr',
                        cache_kind='ocr_page',
                    )
                    cached = self.cache.get(cache_key, bearer=bearer) if self.cache is not None else None
                    if (
                        cached is not None
                        and isinstance(cached.get('geometry'), dict)
                        and isinstance(cached.get('geometry_sha256'), str)
                        and isinstance(cached.get('ocr_engine'), str)
                    ):
                        artifact.update({
                            'state': 'ocr_candidate',
                            'geometry': cached['geometry'],
                            'geometry_sha256': cached['geometry_sha256'],
                            'ocr_engine': cached['ocr_engine'],
                            'cache_hit': True,
                        })
                    else:
                        source = SourceVersion(document_id=page['document_id'], version_id=page['version_id'],
                                               sha256_hex=page['original_sha256'], content=raw,
                                               ingested_at=datetime.now(UTC), media_type='application/pdf')
                        ocr = self.ocr.recognize(source, page_number=page['pdf_page'], languages=('nl', 'fr'))
                        reference, geometry = encode_page_geometry(ocr)
                        decoded_geometry = json.loads(geometry)
                        artifact.update({'state': 'ocr_candidate', 'geometry': decoded_geometry,
                                         'geometry_sha256': reference.geometry_sha256, 'ocr_engine': ocr.engine})
                        if self.cache is not None:
                            self.cache.put(
                                cache_key,
                                {
                                    'geometry': decoded_geometry,
                                    'geometry_sha256': reference.geometry_sha256,
                                    'ocr_engine': ocr.engine,
                                },
                                bearer=bearer,
                            )
                except OCRUnavailable:
                    artifact.update({'state': 'ocr_unavailable', 'reason': 'local_ocr_unavailable'})
            else:
                # Parse in a resource-limited child; preserve exact physical page offsets.
                text, parsed = parsed_sources[page['version_id']]
                blocks = [b for b in parsed['blocks'] if b['page_index'] == page['pdf_page'] - 1]
                artifact.update({'state': 'text_extracted', 'blocks': [
                    {**b, 'text': text[b['start']:b['end']]} for b in blocks]})
            artifact['server_receipt'] = self.jobs.seal(artifact)
            serialized = canonical(artifact)
            if lost.is_set():
                raise ExtractionError('worker_lease_lost')
            self.jobs.call(bearer, case, request, 'put', {'lease_token': token,
                'page_key': page['version_id'] + ':' + str(page['pdf_page']), 'serialized': serialized,
                'artifact_hash': hashlib.sha256(serialized.encode()).hexdigest()})
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(process, pending))
            current = self.jobs.call(bearer, case, request, 'status')
            current_keys = {r['page_key'] for r in current['results']}
            if len(current_keys) != len(current['results']) or not current_keys.issubset(expected_keys):
                raise ExtractionError('worker_invalid_checkpoint')
            if current_keys == expected_keys:
                for key in sorted(current_keys):
                    self.jobs.read_page(bearer, case, request, key, job=current)
            if lost.is_set():
                raise ExtractionError('worker_lease_lost')
            action = 'finish' if current_keys == expected_keys else 'yield'
            return self.jobs.call(bearer, case, request, action, {'lease_token': token})
        finally:
            stop.set()
            renew.join(timeout=31)


def main() -> None:
    import argparse

    from apps.api.dossier_journey import DossierStore
    parser = argparse.ArgumentParser(description='Signed development page-worker batch')
    parser.add_argument('--case', required=True)
    parser.add_argument('--job', required=True)
    parser.add_argument('--max-pages', type=int, default=MAX_TOTAL_DOSSIER_PAGES)
    parser.add_argument('--max-workers', type=int, default=2)
    args = parser.parse_args()
    jobs = SignedPageJobs(DossierStore(os.environ['CASEPROOF_DEV_PUBLISHABLE_KEY']),
                          os.environ['CASEPROOF_PAGE_WORKER_SECRET'])
    ocr_url = os.environ.get('CASEPROOF_OCR_WORKER_URL', '').strip()
    ocr_token = os.environ.get('CASEPROOF_OCR_WORKER_TOKEN', '').strip()
    ocr_adapter: PDFOCRAdapter | None = None
    if ocr_url or ocr_token:
        from infrastructure.parsers.remote_ocr_client import RemotePDFOCR
        if not (ocr_url and ocr_token):
            raise RuntimeError('Both CASEPROOF_OCR_WORKER_URL and CASEPROOF_OCR_WORKER_TOKEN are required')
        ocr_adapter = RemotePDFOCR(ocr_url, ocr_token)
    result = SignedPageWorker(jobs, ocr=ocr_adapter, max_workers=args.max_workers).run(
        os.environ['CASEPROOF_WORKER_BEARER'], args.case, args.job, max_pages=args.max_pages,
    )
    # No actor, matter identifier, token, text, source hash or crop in console output.
    print(json.dumps({'schema': 'page-worker-receipt-v1', 'state': result['state'],
                      'pages_checkpointed': len(result['results']), 'semantic_support': 'not_assessed'}))


if __name__ == '__main__':
    main()
