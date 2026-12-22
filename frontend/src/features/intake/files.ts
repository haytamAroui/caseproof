import capacity from '../../shared/api/capacity-policy.json';

export const DOCX_MIME =
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document' as const;
export const TXT_MIME = 'text/plain' as const;
export const PDF_MIME = 'application/pdf' as const;

export type IntakeRole = 'draft' | 'inventory' | 'exhibit';

export type SelectedSourceFile = {
  role: IntakeRole;
  media_type: typeof DOCX_MIME | typeof TXT_MIME | typeof PDF_MIME;
  accept: '.docx' | '.txt' | '.pdf';
  label: string;
  file: File;
};

export type ManifestSourceMetadata = {
  role: IntakeRole;
  filename: string;
  media_type: typeof DOCX_MIME | typeof TXT_MIME | typeof PDF_MIME;
  byte_length: number;
  sha256: string;
};

export type IntakeFileIssue = {
  filename: string;
  role: string;
  code: string;
  message: string;
};

export class IntakeValidationError extends Error {
  constructor(
    message: string,
    public readonly fileErrors: IntakeFileIssue[],
    public readonly validFiles: string[],
  ) {
    super(message);
  }
}

export function formatBytes(bytes: number): string {
  if (bytes >= 1_048_576) return `${(bytes / 1_048_576).toFixed(1)} MiB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${bytes} B`;
}

export function validateSelectedFiles(items: SelectedSourceFile[]): {
  fileErrors: IntakeFileIssue[];
  validFiles: string[];
} {
  const fileErrors: IntakeFileIssue[] = [];
  const validFiles: string[] = [];
  const seenNames = new Set<string>();
  const exhibits = items.filter((item) => item.role === 'exhibit');
  if (
    exhibits.length < capacity.min_exhibits ||
    exhibits.length > capacity.max_exhibits
  ) {
    fileErrors.push({
      filename: 'exhibits',
      role: 'exhibit',
      code: 'CAPACITY_SOURCE_COUNT',
      message: `Select between ${capacity.min_exhibits} and ${capacity.max_exhibits} PDF exhibits.`,
    });
  }
  const totalBytes = items.reduce((sum, item) => sum + item.file.size, 0);
  if (totalBytes > capacity.max_intake_bytes) {
    fileErrors.push({
      filename: 'bundle',
      role: 'exhibit',
      code: 'CAPACITY_INTAKE_BYTES',
      message: `Combined intake size (${formatBytes(totalBytes)}) exceeds the ${capacity.max_intake_bytes.toLocaleString('en-GB')} byte limit.`,
    });
  }
  for (const item of items) {
    const file = item.file;
    if (seenNames.has(file.name)) {
      fileErrors.push({
        filename: file.name,
        role: item.role,
        code: 'DUPLICATE_FILENAME',
        message: 'Each selected file must have a unique filename.',
      });
      continue;
    }
    seenNames.add(file.name);
    if (file.size < 1) {
      fileErrors.push({
        filename: file.name,
        role: item.role,
        code: 'EMPTY_FILE',
        message: `${item.label} is empty.`,
      });
    } else if (
      file.size > capacity.max_source_bytes ||
      (item.role === 'inventory' && file.size > capacity.max_inventory_bytes)
    ) {
      fileErrors.push({
        filename: file.name,
        role: item.role,
        code: 'OVERSIZED_FILE',
        message: `${item.label} exceeds the per-file size limit.`,
      });
    } else if (
      file.name.length > 128 ||
      /[\\/:]/.test(file.name) ||
      Array.from(file.name).some(
        (c) => c.charCodeAt(0) < 32 || c.charCodeAt(0) === 127,
      ) ||
      file.name.normalize('NFKC') !== file.name ||
      file.name.trim() !== file.name
    ) {
      fileErrors.push({
        filename: file.name,
        role: item.role,
        code: 'FILENAME_INVALID',
        message: `${item.label} has an unsupported filename.`,
      });
    } else if (!file.name.toLowerCase().endsWith(item.accept)) {
      fileErrors.push({
        filename: file.name,
        role: item.role,
        code: 'MEDIA_TYPE_MISMATCH',
        message: `${item.label} must end with ${item.accept}.`,
      });
    } else {
      validFiles.push(file.name);
    }
  }
  return { fileErrors, validFiles };
}

export async function hashFileSha256(
  file: File,
  signal: AbortSignal,
): Promise<{ sha256: string; bytes: Uint8Array }> {
  const bytes = new Uint8Array(await file.arrayBuffer());
  signal.throwIfAborted();
  const sha256 = Array.from(
    new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
    (b) => b.toString(16).padStart(2, '0'),
  ).join('');
  signal.throwIfAborted();
  return { sha256, bytes };
}

export function buildSelection(
  draft: File,
  inventory: File,
  exhibits: File[],
): SelectedSourceFile[] {
  return [
    {
      role: 'draft',
      media_type: DOCX_MIME,
      accept: '.docx',
      label: 'DOCX draft',
      file: draft,
    },
    {
      role: 'inventory',
      media_type: TXT_MIME,
      accept: '.txt',
      label: 'UTF-8 inventory',
      file: inventory,
    },
    ...exhibits.map((file, idx) => ({
      role: 'exhibit' as const,
      media_type: PDF_MIME,
      accept: '.pdf' as const,
      label: `PDF exhibit ${idx + 1}`,
      file,
    })),
  ];
}
