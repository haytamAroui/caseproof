import { SessionController, SessionEnded } from '../session';
type BinaryBinding = {
  sha256: string;
  snapshot: string;
  length: number;
  media?:
    | 'application/json'
    | 'application/octet-stream'
    | 'application/zip'
    | 'text/markdown'
    | 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
  originalByDigest?: true;
  export?: true;
  offlinePack?: true;
  editorCandidate?: true;
  originalSha256?: string;
};
export type ApiFileIssue = {
  filename: string;
  role: string;
  code: string;
  message: string;
};

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly fileErrors: ApiFileIssue[] = [],
    public readonly validFiles: string[] = [],
  ) {
    super(
      status === 401 || status === 403 || status === 404
        ? 'This report is unavailable for the current session.'
        : status === 409
          ? 'The snapshot changed. Reopen the current report.'
          : status === 412
            ? 'Snapshot stale. Reopen the current report.'
            : 'The service could not return this report. Try again.',
    );
  }
}
export class IntakeReadbackTransient extends ApiError {
  constructor() {
    super(503);
  }
}
const SOURCE_RIGHTS_PATH_RE =
  /^\/v2\/matters\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/sources\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/versions\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/rights$/;

const UUID4_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export class ApiClient {
  constructor(
    private session: SessionController,
    private send: typeof fetch = (...args) => fetch(...args),
  ) {}
  async get(path: string, signal?: AbortSignal): Promise<unknown> {
    return this.read(path, signal);
  }
  async post(
    path: string,
    body: unknown,
    signal?: AbortSignal,
    mutation?: { snapshot: string; idempotencyKey?: string },
  ): Promise<unknown> {
    return this.read(path, signal, undefined, body, mutation);
  }
  async postSourceRights(
    path: string,
    body: unknown,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<unknown> {
    if (
      !SOURCE_RIGHTS_PATH_RE.test(path) ||
      !UUID4_RE.test(idempotencyKey) ||
      typeof body !== 'object' ||
      body === null ||
      Array.isArray(body) ||
      (body as { request_id?: unknown }).request_id !== idempotencyKey
    )
      throw Error('Invalid source rights mutation');
    return this.read(path, signal, undefined, body, undefined, idempotencyKey);
  }
  async delete(
    path: string,
    body: unknown,
    signal: AbortSignal,
    mutation: { snapshot: string },
  ): Promise<unknown> {
    if (
      !/^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/snapshots\/[0-9a-f]{64}\/deep-review\/consent$/.test(
        path,
      )
    ) {
      throw Error('Unsupported deletion scope');
    }
    return this.read(
      path,
      signal,
      undefined,
      body,
      mutation,
      undefined,
      'DELETE',
    );
  }
  async pdf(
    path: string,
    binding: { sha256: string; snapshot: string; length: number },
    signal: AbortSignal,
  ): Promise<Uint8Array> {
    if (
      !/^[0-9a-f]{64}$/.test(binding.sha256) ||
      !/^[0-9a-f]{64}$/.test(binding.snapshot) ||
      !Number.isInteger(binding.length) ||
      binding.length < 1 ||
      binding.length > 52_428_800
    )
      throw new ApiError(502);
    return (await this.read(path, signal, binding)) as Uint8Array;
  }
  async preservedOriginal(
    path: string,
    binding: { sha256: string; snapshot: string; length: number },
    signal: AbortSignal,
  ): Promise<Uint8Array> {
    if (
      !/^[0-9a-f]{64}$/.test(binding.sha256) ||
      !/^[0-9a-f]{64}$/.test(binding.snapshot) ||
      !Number.isInteger(binding.length) ||
      binding.length < 1 ||
      binding.length > 52_428_800
    )
      throw new ApiError(502);
    return (await this.read(path, signal, {
      ...binding,
      media: 'application/octet-stream',
    })) as Uint8Array;
  }
  /** Signed-matter original by digest: the caller already holds the SHA-256 from a signed result. The body must hash to it. */
  async signedOriginal(
    path: string,
    sha256: string,
    signal: AbortSignal,
  ): Promise<Uint8Array> {
    if (
      !/^[0-9a-f]{64}$/.test(sha256) ||
      !/^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/sources\/[^/]+\/versions\/[^/]+\/original$/.test(
        new URL(path, 'https://caseproof.invalid').pathname,
      )
    )
      throw new ApiError(502);
    return (await this.read(path, signal, {
      sha256,
      snapshot: '',
      length: 52_428_800,
      media: 'application/octet-stream',
      originalByDigest: true,
    })) as Uint8Array;
  }
  async offlinePack(
    path: string,
    binding: { sha256: string; snapshot: string; length: number },
    signal: AbortSignal,
  ): Promise<Uint8Array> {
    if (
      !/^[0-9a-f]{64}$/.test(binding.sha256) ||
      !/^[0-9a-f]{64}$/.test(binding.snapshot) ||
      !Number.isInteger(binding.length) ||
      binding.length < 1 ||
      binding.length > 20_000_000 ||
      !/^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/offline-pack$/.test(
        new URL(path, 'https://caseproof.invalid').pathname,
      )
    )
      throw new ApiError(502);
    return (await this.read(path, signal, {
      ...binding,
      media: 'application/zip',
      offlinePack: true,
    })) as Uint8Array;
  }
  async artifact(
    path: string,
    binding: BinaryBinding,
    signal: AbortSignal,
  ): Promise<Uint8Array> {
    if (
      binding.export !== true ||
      !binding.media ||
      !/^[0-9a-f]{64}$/.test(binding.sha256) ||
      !/^[0-9a-f]{64}$/.test(binding.snapshot) ||
      !Number.isInteger(binding.length) ||
      binding.length < 1 ||
      binding.length >
        (binding.media.includes('wordprocessingml') ? 5_242_880 : 2_000_000) ||
      !/^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/releases\/[0-9a-f-]{36}\/artifacts\/(json|markdown|docx)$/.test(
        new URL(path, 'https://caseproof.invalid').pathname,
      )
    )
      throw new ApiError(502);
    return (await this.read(path, signal, binding)) as Uint8Array;
  }
  async editorCandidate(
    path: string,
    command: { snapshot_hash: string; original_sha256: string },
    receipt: { sha256: string; byte_length: number },
    signal: AbortSignal,
  ): Promise<Uint8Array> {
    if (
      !/^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/editor\/candidate$/.test(
        new URL(path, 'https://caseproof.invalid').pathname,
      ) ||
      !/^[0-9a-f]{64}$/.test(receipt.sha256) ||
      !/^[0-9a-f]{64}$/.test(command.original_sha256) ||
      !/^[0-9a-f]{64}$/.test(command.snapshot_hash) ||
      !Number.isInteger(receipt.byte_length) ||
      receipt.byte_length < 1 ||
      receipt.byte_length > 5_242_880
    )
      throw new ApiError(502);
    return (await this.read(
      path,
      signal,
      {
        sha256: receipt.sha256,
        snapshot: command.snapshot_hash,
        length: receipt.byte_length,
        media:
          'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        editorCandidate: true,
        originalSha256: command.original_sha256,
      },
      command,
      { snapshot: command.snapshot_hash },
    )) as Uint8Array;
  }
  async uploadSourceBytes(
    path: string,
    bytes: Uint8Array,
    binding: { sha256: string; mediaType: string; pageProofs?: string },
    signal: AbortSignal,
  ): Promise<unknown> {
    if (
      !/^\/v2\/workspace\/intake\/matters\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}(?:\/preflight\/(?:draft|inventory|exhibit)|\/sources\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/bytes)$/.test(
        path,
      ) ||
      path.includes('://') ||
      /[\\\r\n?#]/.test(path) ||
      !/^[0-9a-f]{64}$/.test(binding.sha256) ||
      (binding.pageProofs !== undefined &&
        (!path.endsWith('/bytes') ||
          binding.pageProofs.length > 400 ||
          !/^[0-9]{10}:[1-9][0-9]{0,2}(,[1-9][0-9]{0,2}){0,49}:[0-9a-f]{64}$/.test(
            binding.pageProofs,
          ))) ||
      bytes.byteLength < 1 ||
      bytes.byteLength > 52_428_800
    )
      throw new ApiError(422);
    const epoch = this.session.getSnapshot().epoch;
    const { controller, release } = this.session.requestController();
    const combined = AbortSignal.any([
      signal,
      controller.signal,
      AbortSignal.timeout(180000),
    ]);
    try {
      const token = await this.session.bearer(epoch);
      this.session.assert(epoch);
      combined.throwIfAborted();
      const response = await this.send(path, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': binding.mediaType,
          'X-CaseProof-SHA256': binding.sha256,
          ...(binding.pageProofs
            ? { 'X-CaseProof-Page-Proofs': binding.pageProofs }
            : {}),
          'Cache-Control': 'no-store',
        },
        body: new Uint8Array(bytes),
        signal: combined,
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
      });
      this.session.assert(epoch);
      combined.throwIfAborted();
      if (!response.ok) {
        // Under rights enforcement, 403/404 keeps the session alive so SourceRightsPanel can open.
        if (response.status === 401) this.session.clear();
        if (
          response.status === 422 &&
          response.headers.get('content-type')?.includes('application/json')
        ) {
          try {
            const text = (await response.text()).slice(0, 8192);
            const parsed = JSON.parse(text) as {
              detail?: { file_errors?: unknown; valid_files?: unknown };
            };
            const detail = parsed?.detail;
            const fileErrors: ApiFileIssue[] = Array.isArray(
              detail?.file_errors,
            )
              ? detail.file_errors
                  .filter(
                    (item): item is ApiFileIssue =>
                      Boolean(item) &&
                      typeof item === 'object' &&
                      typeof (item as ApiFileIssue).filename === 'string' &&
                      typeof (item as ApiFileIssue).role === 'string' &&
                      typeof (item as ApiFileIssue).code === 'string' &&
                      typeof (item as ApiFileIssue).message === 'string',
                  )
                  .slice(0, 16)
              : [];
            const validFiles: string[] = Array.isArray(detail?.valid_files)
              ? detail.valid_files
                  .filter((name): name is string => typeof name === 'string')
                  .slice(0, 16)
              : [];
            if (fileErrors.length > 0) {
              throw new ApiError(422, fileErrors, validFiles);
            }
          } catch (error) {
            if (error instanceof ApiError) throw error;
          }
        }
        throw new ApiError(response.status);
      }
      if (
        !response.headers.get('content-type')?.includes('application/json') ||
        !response.body
      )
        throw new ApiError(502);
      const reader = response.body.getReader();
      let size = 0;
      const chunks: Uint8Array[] = [];
      try {
        while (true) {
          const next = await reader.read();
          this.session.assert(epoch);
          combined.throwIfAborted();
          if (next.done) break;
          size += next.value.byteLength;
          if (size > 65536) throw new ApiError(502);
          chunks.push(next.value);
        }
      } catch (error) {
        await reader.cancel();
        throw error;
      } finally {
        reader.releaseLock();
      }
      const result = new Uint8Array(size);
      let cursor = 0;
      for (const chunk of chunks) {
        result.set(chunk, cursor);
        cursor += chunk.length;
      }
      this.session.assert(epoch);
      return JSON.parse(
        new TextDecoder('utf-8', { fatal: true }).decode(result),
      ) as unknown;
    } finally {
      release();
    }
  }
  async nativeWordUpload(
    path: string,
    binding: {
      snapshot_hash: string;
      original_sha256: string;
      candidate_sha256: string;
      byte_length: number;
    },
    bytes: Uint8Array,
    signal: AbortSignal,
    mutation?: { requestId: string; reviewId: string },
  ): Promise<unknown> {
    if (
      !/^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/editor\/native\/(preview|commit)$/.test(
        path,
      ) ||
      path.includes('://') ||
      /[\\\r\n?#]/.test(path) ||
      (mutation !== undefined && !path.endsWith('/commit')) ||
      (!mutation && !path.endsWith('/preview')) ||
      !/^[0-9a-f]{64}$/.test(binding.snapshot_hash) ||
      !/^[0-9a-f]{64}$/.test(binding.original_sha256) ||
      !/^[0-9a-f]{64}$/.test(binding.candidate_sha256) ||
      binding.candidate_sha256 === binding.original_sha256 ||
      !Number.isInteger(binding.byte_length) ||
      binding.byte_length !== bytes.byteLength ||
      bytes.byteLength < 1 ||
      bytes.byteLength > 5_242_880 ||
      (mutation !== undefined &&
        (!/^[0-9a-f-]{36}$/.test(mutation.requestId) ||
          !/^[0-9a-f-]{36}$/.test(mutation.reviewId)))
    )
      throw new ApiError(422);

    const ownDigest = Array.from(
      new Uint8Array(
        await crypto.subtle.digest('SHA-256', new Uint8Array(bytes)),
      ),
      (b) => b.toString(16).padStart(2, '0'),
    ).join('');
    if (ownDigest !== binding.candidate_sha256) throw new ApiError(422);

    const epoch = this.session.getSnapshot().epoch;
    const { controller, release } = this.session.requestController();
    const combined = AbortSignal.any([
      signal,
      controller.signal,
      AbortSignal.timeout(180000),
    ]);
    try {
      const token = await this.session.bearer(epoch);
      this.session.assert(epoch);
      combined.throwIfAborted();
      const response = await this.send(path, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type':
            'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          'If-Match': `snapshot_id:${binding.snapshot_hash}`,
          'X-CaseProof-Snapshot-Hash': binding.snapshot_hash,
          'X-CaseProof-Original-SHA256': binding.original_sha256,
          'X-CaseProof-Candidate-SHA256': binding.candidate_sha256,
          'X-CaseProof-Byte-Length': String(binding.byte_length),
          ...(mutation
            ? {
                'Idempotency-Key': mutation.requestId,
                'X-CaseProof-Review-Request-ID': mutation.reviewId,
              }
            : {}),
        },
        body: new Uint8Array(bytes),
        signal: combined,
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
      });
      this.session.assert(epoch);
      combined.throwIfAborted();
      if (!response.ok) {
        if (response.status === 401) this.session.clear();
        throw new ApiError(response.status);
      }
      if (
        !response.headers.get('content-type')?.includes('application/json') ||
        !response.body
      )
        throw new ApiError(502);
      const reader = response.body.getReader();
      let size = 0;
      const chunks: Uint8Array[] = [];
      try {
        while (true) {
          const next = await reader.read();
          this.session.assert(epoch);
          combined.throwIfAborted();
          if (next.done) break;
          size += next.value.byteLength;
          if (size > 20000) throw new ApiError(502);
          chunks.push(next.value);
        }
      } catch (error) {
        await reader.cancel();
        throw error;
      } finally {
        reader.releaseLock();
      }
      const result = new Uint8Array(size);
      let cursor = 0;
      for (const chunk of chunks) {
        result.set(chunk, cursor);
        cursor += chunk.length;
      }
      this.session.assert(epoch);
      return JSON.parse(
        new TextDecoder('utf-8', { fatal: true }).decode(result),
      ) as unknown;
    } finally {
      release();
    }
  }
  async filingPdfParityCheck(
    path: string,
    binding: {
      snapshot_hash: string;
      filing_pdf_sha256: string;
      byte_length: number;
    },
    bytes: Uint8Array,
    signal: AbortSignal,
  ): Promise<unknown> {
    if (
      !/^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/releases\/filing-pdf-parity$/.test(
        path,
      ) ||
      path.includes('://') ||
      /[\\\r\n?#]/.test(path) ||
      !/^[0-9a-f]{64}$/.test(binding.snapshot_hash) ||
      !/^[0-9a-f]{64}$/.test(binding.filing_pdf_sha256) ||
      !Number.isInteger(binding.byte_length) ||
      binding.byte_length !== bytes.byteLength ||
      bytes.byteLength < 1 ||
      bytes.byteLength > 10_485_760
    )
      throw new ApiError(422);

    const ownDigest = Array.from(
      new Uint8Array(
        await crypto.subtle.digest('SHA-256', new Uint8Array(bytes)),
      ),
      (b) => b.toString(16).padStart(2, '0'),
    ).join('');
    if (ownDigest !== binding.filing_pdf_sha256) throw new ApiError(422);

    const epoch = this.session.getSnapshot().epoch;
    const { controller, release } = this.session.requestController();
    const combined = AbortSignal.any([
      signal,
      controller.signal,
      AbortSignal.timeout(180000),
    ]);
    try {
      const token = await this.session.bearer(epoch);
      this.session.assert(epoch);
      combined.throwIfAborted();
      const response = await this.send(path, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/pdf',
          'If-Match': `snapshot_id:${binding.snapshot_hash}`,
          'X-CaseProof-Snapshot-Hash': binding.snapshot_hash,
          'X-CaseProof-Filing-PDF-SHA256': binding.filing_pdf_sha256,
          'X-CaseProof-Byte-Length': String(binding.byte_length),
        },
        body: new Uint8Array(bytes),
        signal: combined,
        cache: 'no-store',
        credentials: 'omit',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
      });
      this.session.assert(epoch);
      combined.throwIfAborted();
      if (!response.ok) {
        if (response.status === 401) this.session.clear();
        throw new ApiError(response.status);
      }
      if (
        !response.headers.get('content-type')?.includes('application/json') ||
        !response.body
      )
        throw new ApiError(502);
      const reader = response.body.getReader();
      let size = 0;
      const chunks: Uint8Array[] = [];
      try {
        while (true) {
          const next = await reader.read();
          this.session.assert(epoch);
          combined.throwIfAborted();
          if (next.done) break;
          size += next.value.byteLength;
          if (size > 200_000) throw new ApiError(502);
          chunks.push(next.value);
        }
      } catch (error) {
        await reader.cancel();
        throw error;
      } finally {
        reader.releaseLock();
      }
      const result = new Uint8Array(size);
      let cursor = 0;
      for (const chunk of chunks) {
        result.set(chunk, cursor);
        cursor += chunk.length;
      }
      this.session.assert(epoch);
      return JSON.parse(
        new TextDecoder('utf-8', { fatal: true }).decode(result),
      ) as unknown;
    } finally {
      release();
    }
  }
  private async read(
    path: string,
    signal?: AbortSignal,
    binding?: BinaryBinding,
    body?: unknown,
    mutation?: { snapshot: string; idempotencyKey?: string },
    sourceRightsIdempotencyKey?: string,
    method = body === undefined ? 'GET' : 'POST',
  ): Promise<unknown> {
    if (
      !path.startsWith('/v2/') ||
      path.includes('://') ||
      /[\\\r\n]/.test(path) ||
      !new URL(path, 'https://caseproof.invalid').pathname.startsWith('/v2/')
    )
      throw Error('Only same-origin application API paths are allowed');
    if (
      mutation &&
      (!/^[0-9a-f]{64}$/.test(mutation.snapshot) ||
        (mutation.idempotencyKey !== undefined &&
          !/^[0-9a-f-]{36}$/.test(mutation.idempotencyKey)))
    )
      throw Error('Invalid mutation correspondence');
    if (
      sourceRightsIdempotencyKey !== undefined &&
      (!SOURCE_RIGHTS_PATH_RE.test(path) ||
        !UUID4_RE.test(sourceRightsIdempotencyKey))
    )
      throw Error('Invalid source rights mutation');
    const epoch = this.session.getSnapshot().epoch;
    const { controller, release } = this.session.requestController();
    const combined = AbortSignal.any([
      controller.signal,
      AbortSignal.timeout(
        path.startsWith('/v2/workspace/intake/') ||
          path.includes('/dossier/releases') ||
          path.includes('/dossier/editor/') ||
          path.includes('/deep-review/') ||
          /\/dossier\/(confirmation|checks|recheck|corrections\/(preview|commit))$/.test(
            path,
          )
          ? 180000
          : 30000,
      ),
      ...(signal ? [signal] : []),
    ]);
    try {
      const token = await this.session.bearer(epoch);
      if (combined.aborted) throw new SessionEnded();
      const response = await this.send(path, {
        method,
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
        headers: {
          Authorization: `Bearer ${token}`,
          ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
          ...(mutation?.snapshot
            ? { 'If-Match': `snapshot_id:${mutation.snapshot}` }
            : {}),
          ...(mutation?.idempotencyKey
            ? { 'Idempotency-Key': mutation.idempotencyKey }
            : sourceRightsIdempotencyKey
              ? { 'Idempotency-Key': sourceRightsIdempotencyKey }
              : {}),
        },
        signal: combined,
        credentials: 'omit',
        redirect: 'error',
        cache: 'no-store',
        referrerPolicy: 'no-referrer',
      });
      this.session.assert(epoch);
      combined.throwIfAborted();
      if (!response.ok) {
        if (
          method === 'GET' &&
          body === undefined &&
          /^\/v2\/workspace\/intake\/matters\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(
            path,
          ) &&
          response.status === 503 &&
          response.headers.get('X-CaseProof-Readback') === 'temporary'
        )
          throw new IntakeReadbackTransient();
        // A correction-history reader may lack correction permissions while
        // remaining authorized for their current matter. That denial must not
        // destroy an otherwise valid reader session. Other resource denials
        // retain the existing revocation-clears-session safety behavior.
        const recoveryRead =
          body === undefined &&
          /^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/snapshots\/[0-9a-f]{64}\/references\/[^/]+\/correction-operations$/.test(
            new URL(path, 'https://caseproof.invalid').pathname,
          );
        // Lacking the separate export grant is not session revocation. Do not
        // sign out a valid report reader merely for asking about releases.
        const exportGrantBoundary = /\/dossier\/releases(?:\/|$)/.test(
          new URL(path, 'https://caseproof.invalid').pathname,
        );
        // Editing permissions do not imply the source-reading session is revoked.
        const editorBoundary = /\/dossier\/editor(?:\/|$)/.test(
          new URL(path, 'https://caseproof.invalid').pathname,
        );
        // Optional capability reads can be masked even for a valid dossier reader.
        const optionalModelRead =
          body === undefined &&
          /^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/snapshots\/[0-9a-f]{64}\/references\/law-[0-9a-f]{64}\/model-advisory(?:\/selected-claim)?$/.test(
            new URL(path, 'https://caseproof.invalid').pathname,
          );
        // Optional per-source read permission can be narrower than dossier access.
        const signedSnapshotPath = new URL(path, 'https://caseproof.invalid')
          .pathname;
        const judgmentRead =
          method === 'GET' &&
          /^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/snapshots\/[0-9a-f]{64}\/judgments(?:\/export)?$/.test(
            signedSnapshotPath,
          );
        const sourceRightsBoundary = SOURCE_RIGHTS_PATH_RE.test(path);
        const optionalPublication =
          body === undefined &&
          /^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/snapshots\/[0-9a-f]{64}\/legal\/law-[0-9a-f]{64}\/(?:publications\/[0-9a-f]{64}\/(?:metadata|original)|consolidation)$/.test(
            path,
          );
        // Optional deep-review endpoints may be disabled server-side (404) or
        // ungranted (403) without revoking an otherwise valid dossier session.
        const optionalDeepReviewBoundary =
          /^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/(?:deep-review\/consent-policy|snapshots\/[0-9a-f]{64}\/deep-review\/(?:capability|luna-queue|exhibit-advisory|consent|claims\/lclaim-[0-9a-f]{32}\/model-advisory))$/.test(
            new URL(path, 'https://caseproof.invalid').pathname,
          );
        // Non-installed or intentionally masked read-only extensions return 404.
        // On these routes a genuine 403 is not silently swallowed, and 401 always clears.
        const optionalLegalRead =
          method === 'GET' &&
          /^\/v2\/matters\/[^/]+\/briefs\/[^/]+\/dossier\/snapshots\/[0-9a-f]{64}\/(?:eu-legal-check|legal-discovery|regional-law(?:\/vl-[0-9a-f]{64}\/(?:check|passage))?)$/.test(
            signedSnapshotPath,
          );
        // Under ENFORCE_DOCUMENT_RIGHTS=true, POST .../sources fails closed
        // with 403/404 until processing rights are recorded on each reserved
        // original. Keep the session alive so SourceRightsPanel can open.
        const intakeSourcesUploadBoundary =
          method === 'POST' &&
          body !== undefined &&
          /^\/v2\/workspace\/intake\/matters\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/sources$/.test(
            new URL(path, 'https://caseproof.invalid').pathname,
          );
        if (
          response.status === 401 ||
          ((response.status === 403 || response.status === 404) &&
            !recoveryRead &&
            !exportGrantBoundary &&
            !editorBoundary &&
            !optionalModelRead &&
            !optionalPublication &&
            !judgmentRead &&
            !sourceRightsBoundary &&
            !optionalDeepReviewBoundary &&
            !(optionalLegalRead && response.status === 404) &&
            !intakeSourcesUploadBoundary)
        )
          this.session.clear();
        if (
          response.status === 422 &&
          path.includes('/workspace/intake/') &&
          response.headers.get('content-type')?.includes('application/json')
        ) {
          try {
            const text = (await response.text()).slice(0, 8192);
            const parsed = JSON.parse(text) as {
              detail?: {
                file_errors?: unknown;
                valid_files?: unknown;
              };
            };
            const detail = parsed?.detail;
            const fileErrors: ApiFileIssue[] = Array.isArray(
              detail?.file_errors,
            )
              ? detail.file_errors
                  .filter(
                    (item): item is ApiFileIssue =>
                      Boolean(item) &&
                      typeof item === 'object' &&
                      typeof (item as ApiFileIssue).filename === 'string' &&
                      typeof (item as ApiFileIssue).role === 'string' &&
                      typeof (item as ApiFileIssue).code === 'string' &&
                      typeof (item as ApiFileIssue).message === 'string',
                  )
                  .slice(0, 16)
              : [];
            const validFiles: string[] = Array.isArray(detail?.valid_files)
              ? detail.valid_files
                  .filter((name): name is string => typeof name === 'string')
                  .slice(0, 16)
              : [];
            if (fileErrors.length > 0) {
              throw new ApiError(422, fileErrors, validFiles);
            }
          } catch (error) {
            if (error instanceof ApiError) throw error;
          }
        }
        throw new ApiError(response.status);
      }
      if (
        !response.headers
          .get('content-type')
          ?.includes(
            binding ? (binding.media ?? 'application/pdf') : 'application/json',
          )
      )
        throw new ApiError(502);
      if (!response.body) throw new ApiError(502);
      const reader = response.body.getReader();
      const chunks: Uint8Array[] = [];
      let size = 0;
      try {
        while (true) {
          const part = await reader.read();
          this.session.assert(epoch);
          combined.throwIfAborted();
          if (part.done) break;
          size += part.value.byteLength;
          if (size > (binding?.length ?? 2_000_000)) throw new ApiError(502);
          chunks.push(part.value);
        }
      } catch (error) {
        await reader.cancel();
        throw error;
      } finally {
        reader.releaseLock();
      }
      this.session.assert(epoch);
      combined.throwIfAborted();
      const bytes = new Uint8Array(size);
      let offset = 0;
      for (const chunk of chunks) {
        bytes.set(chunk, offset);
        offset += chunk.byteLength;
      }
      if (binding) {
        if (
          (binding.originalByDigest
            ? size < 1
            : size !== binding.length ||
              response.headers.get('X-CaseProof-Snapshot') !==
                binding.snapshot) ||
          response.headers.get(
            binding.offlinePack
              ? 'X-CaseProof-Pack-SHA256'
              : binding.export
                ? 'X-CaseProof-Export-SHA256'
                : binding.editorCandidate
                  ? 'X-CaseProof-Edit-Candidate-SHA256'
                  : 'X-CaseProof-Original-SHA256',
          ) !== binding.sha256 ||
          (binding.offlinePack &&
            response.headers.get('X-CaseProof-Pack-Size') !==
              String(binding.length)) ||
          (binding.export &&
            response.headers.get('X-CaseProof-Export-Size') !==
              String(binding.length)) ||
          (binding.editorCandidate &&
            response.headers.get('X-CaseProof-Original-SHA256') !==
              binding.originalSha256)
        )
          throw new ApiError(502);
        const digest = new Uint8Array(
          await crypto.subtle.digest('SHA-256', bytes),
        );
        this.session.assert(epoch);
        if (
          combined.aborted ||
          Array.from(digest, (b) => b.toString(16).padStart(2, '0')).join(
            '',
          ) !== binding.sha256
        )
          throw new ApiError(502);
        return bytes;
      }
      return JSON.parse(
        new TextDecoder('utf-8', { fatal: true }).decode(bytes),
      ) as unknown;
    } finally {
      release();
    }
  }
}

/** Exact same-origin auth endpoints; no credentials or session material persisted. */
export class AuthTransport {
  constructor(private send: typeof fetch = (...args) => fetch(...args)) {}
  async login(
    email: string,
    password: string,
    signal: AbortSignal,
  ): Promise<unknown> {
    const response = await this.send('/v2/workspace/session', {
      method: 'POST',
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
      signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]),
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, password }),
    });
    if (!response.ok)
      throw new Error(
        response.status === 401
          ? 'Sign-in was rejected. Check your email and password.'
          : response.status === 429
            ? 'Too many sign-in attempts. Wait a minute and try again.'
            : 'Sign-in is unavailable. Try again.',
      );
    if (
      !response.headers.get('content-type')?.includes('application/json') ||
      !response.body
    )
      throw new Error('Invalid sign-in response.');
    const reader = response.body.getReader();
    const parts: Uint8Array[] = [];
    let size = 0;
    try {
      while (true) {
        const part = await reader.read();
        if (part.done) break;
        size += part.value.length;
        if (size > 16384) throw new Error('Invalid sign-in response.');
        parts.push(part.value);
      }
    } catch (error) {
      await reader.cancel();
      throw error;
    } finally {
      reader.releaseLock();
    }
    const bytes = new Uint8Array(size);
    let offset = 0;
    for (const part of parts) {
      bytes.set(part, offset);
      offset += part.length;
    }
    if (signal.aborted) throw new SessionEnded();
    try {
      return JSON.parse(
        new TextDecoder('utf-8', { fatal: true }).decode(bytes),
      ) as unknown;
    } catch {
      throw new Error('Invalid sign-in response.');
    }
  }
  async logout(token: string): Promise<void> {
    const response = await this.send('/v2/workspace/session/end', {
      method: 'POST',
      credentials: 'omit',
      redirect: 'error',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
      signal: AbortSignal.timeout(15000),
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!response.ok)
      throw new Error(
        'Workspace cleared. Provider sign-out could not be confirmed.',
      );
  }
}
