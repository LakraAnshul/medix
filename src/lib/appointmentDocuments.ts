/**
 * Patient-attached documents for an appointment (migration 022).
 *
 * SECURITY NOTE - this module is a UX layer, not the authority. Everything that
 * matters is enforced by PostgreSQL and Storage:
 *   - who may upload (the patient, into <patient_id>/<appointment_id>/, for a
 *     pending/confirmed appointment they booked),
 *   - who may read (that patient and the appointment's own verified doctor,
 *     only while the appointment is pending/confirmed/completed and the
 *     document has not been removed),
 *   - the bucket's own MIME allowlist and 10 MB size limit,
 *   - the 10-active-documents-per-appointment cap.
 * The checks below exist so a person gets an instant, friendly message instead
 * of a round trip to a refusal. If this module and the server ever disagree,
 * the server wins.
 *
 * WHAT THE CLIENT ADDS ON TOP
 *   - The content type sent to Storage is derived from the file's leading
 *     bytes ("magic numbers"), not from `File.type` or the file name, both of
 *     which are trivially spoofable. A file that claims to be a PDF but is not
 *     one is refused here.
 *   - The stored extension comes from the sniffed type, never from the
 *     original file name, so a name like `report.pdf.exe` cannot influence the
 *     object path. The random uuid in the path keeps object names unguessable
 *     and free of patient information.
 *   - The original file name is kept only as display text (control characters
 *     removed, length-capped) and is only ever rendered as escaped text.
 */
import {supabase, SUPABASE_STORAGE_SIGNED_URL_TTL_SECONDS} from './supabase';
import {BUCKETS} from './database.types';
import type {
  AppointmentDocumentCategory,
  AppointmentDocumentMimeType,
  AppointmentDocumentRow,
} from './database.types';

/** Mirrors the appointment-documents bucket and table limits in migration 022. */
export const MAX_DOCUMENT_BYTES = 10 * 1024 * 1024; // 10 MB
export const MAX_DOCUMENTS_PER_APPOINTMENT = 10;

/** MIME type -> the only extension we ever store it under. */
export const EXTENSION_FOR_MIME: Record<AppointmentDocumentMimeType, string> = {
  'application/pdf': 'pdf',
  'image/png': 'png',
  'image/jpeg': 'jpg',
  'image/webp': 'webp',
};

export const DOCUMENT_ACCEPT_ATTRIBUTE = '.pdf,.png,.jpg,.jpeg,.webp,application/pdf,image/png,image/jpeg,image/webp';

export const DOCUMENT_CATEGORIES: {value: AppointmentDocumentCategory; label: string}[] = [
  {value: 'lab_report', label: 'Lab report'},
  {value: 'imaging', label: 'Scan / imaging (X-ray, MRI, CT)'},
  {value: 'prescription', label: 'Earlier prescription'},
  {value: 'discharge_summary', label: 'Discharge summary'},
  {value: 'other', label: 'Other'},
];

export function categoryLabel(category: string): string {
  return DOCUMENT_CATEGORIES.find((c) => c.value === category)?.label ?? 'Other';
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Identifies a file from its first bytes. Returns null for anything that is not
 * a PDF, PNG, JPEG or WebP, whatever the browser or file name claims.
 */
export async function sniffMimeType(file: Blob): Promise<AppointmentDocumentMimeType | null> {
  const head = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const startsWith = (sig: number[], offset = 0) => sig.every((b, i) => head[offset + i] === b);

  if (startsWith([0x25, 0x50, 0x44, 0x46, 0x2d])) return 'application/pdf'; // %PDF-
  if (startsWith([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a])) return 'image/png';
  if (startsWith([0xff, 0xd8, 0xff])) return 'image/jpeg';
  if (startsWith([0x52, 0x49, 0x46, 0x46]) && startsWith([0x57, 0x45, 0x42, 0x50], 8)) {
    return 'image/webp'; // RIFF....WEBP
  }
  return null;
}

export interface ValidatedDocument {
  file: File;
  mime: AppointmentDocumentMimeType;
}

/**
 * Checks one file. Exactly one of `value` / `error` is set: `error` is a
 * user-facing message, `value` is the file together with its sniffed type.
 */
export async function validateDocumentFile(
  file: File,
  maxBytes: number = MAX_DOCUMENT_BYTES,
): Promise<{value: ValidatedDocument | null; error: string | null}> {
  if (file.size === 0) return {value: null, error: `“${displayName(file.name)}” is empty.`};
  if (file.size > maxBytes) {
    return {
      value: null,
      error: `“${displayName(file.name)}” is too large (${formatBytes(file.size)}). The limit is ${formatBytes(maxBytes).replace('.0', '')}.`,
    };
  }
  const mime = await sniffMimeType(file);
  if (!mime) {
    return {
      value: null,
      error: `“${displayName(file.name)}” is not a supported file. Please use a PDF, PNG, JPEG or WebP.`,
    };
  }
  return {value: {file, mime}, error: null};
}

/** Display-only name: control characters removed, length-capped. Never used in a path. */
export function displayName(name: string): string {
  // eslint-disable-next-line no-control-regex
  const cleaned = name.replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim();
  return (cleaned || 'document').slice(0, 255);
}

export interface StagedDocument {
  /** Local-only key for React lists. */
  key: string;
  file: File;
  mime: AppointmentDocumentMimeType;
  category: AppointmentDocumentCategory;
}

export interface UploadFailure {
  /** The StagedDocument.key that failed, so callers can keep exactly those for a retry. */
  key: string;
  name: string;
  message: string;
}

/**
 * Uploads one file and registers it. If registering fails the just-uploaded
 * object is removed again (the Storage delete policy allows exactly this: an
 * object with no metadata row), so a failure does not leave stray files behind.
 */
async function uploadOne(
  userId: string,
  appointmentId: string,
  staged: StagedDocument,
): Promise<void> {
  const ext = EXTENSION_FOR_MIME[staged.mime];
  const objectPath = `${userId}/${appointmentId}/${crypto.randomUUID()}.${ext}`;

  const {error: uploadError} = await supabase.storage
    .from(BUCKETS.appointmentDocuments)
    .upload(objectPath, staged.file, {contentType: staged.mime, upsert: false});
  if (uploadError) throw uploadError;

  const {error: insertError} = await supabase.from('appointment_documents').insert({
    appointment_id: appointmentId,
    category: staged.category,
    document_path: objectPath,
    document_name: displayName(staged.file.name),
    mime_type: staged.mime,
    size_bytes: staged.file.size,
  });

  if (insertError) {
    await supabase.storage
      .from(BUCKETS.appointmentDocuments)
      .remove([objectPath])
      .catch(() => {});
    throw insertError;
  }
}

/**
 * Uploads several files one after another (sequential on purpose: it keeps the
 * per-appointment cap and error reporting simple, and these are small batches).
 * Never throws for an individual file - failures are collected so one bad file
 * does not discard the others.
 */
export async function uploadAppointmentDocuments(
  userId: string,
  appointmentId: string,
  files: StagedDocument[],
  toMessage: (error: unknown) => string,
  onProgress?: (done: number, total: number) => void,
): Promise<{uploaded: number; failures: UploadFailure[]}> {
  const failures: UploadFailure[] = [];
  let uploaded = 0;

  for (const staged of files) {
    try {
      await uploadOne(userId, appointmentId, staged);
      uploaded += 1;
    } catch (caught) {
      failures.push({key: staged.key, name: displayName(staged.file.name), message: toMessage(caught)});
    }
    onProgress?.(uploaded + failures.length, files.length);
  }

  return {uploaded, failures};
}

/** Active (not removed) documents for one appointment, oldest first. */
export async function listAppointmentDocuments(
  appointmentId: string,
): Promise<AppointmentDocumentRow[]> {
  const {data, error} = await supabase
    .from('appointment_documents')
    .select('*')
    .eq('appointment_id', appointmentId)
    .is('removed_at', null)
    .order('created_at', {ascending: true});
  if (error) throw error;
  return (data as AppointmentDocumentRow[]) ?? [];
}

/** One-way soft removal. The row and the stored object are retained by design. */
export async function removeAppointmentDocument(documentId: string): Promise<void> {
  // The server stamps removed_at with its own clock; the value sent is ignored.
  const {error} = await supabase
    .from('appointment_documents')
    .update({removed_at: new Date().toISOString()})
    .eq('id', documentId);
  if (error) throw error;
}

/** Short-lived signed URL for viewing a document. */
export async function getDocumentSignedUrl(documentPath: string): Promise<string> {
  const {data, error} = await supabase.storage
    .from(BUCKETS.appointmentDocuments)
    .createSignedUrl(documentPath, SUPABASE_STORAGE_SIGNED_URL_TTL_SECONDS);
  if (error) throw error;
  if (!data?.signedUrl) throw new Error('No signed URL returned');
  return data.signedUrl;
}
