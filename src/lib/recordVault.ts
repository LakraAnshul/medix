/**
 * Data layer for the patient's medical records vault (migration 023).
 *
 * SECURITY NOTE - this module is a UX layer, not the authority. Row Level
 * Security, column-level grants, guard triggers and Storage policies decide
 * what is allowed:
 *   - only the owning patient can see or change their folders and files
 *     (there is no doctor or admin policy on these tables),
 *   - a file can only be filed into the same patient's folder (composite FK),
 *   - the only edits permitted are renaming and one-way soft removal,
 *   - the bucket enforces the MIME allowlist and the 20 MB limit.
 *
 * NAMES ARE LABELS, NEVER PATHS. A folder or file can be renamed freely
 * because the stored object lives at <patient_id>/<random_uuid>.<ext>, derived
 * from the sniffed file type and never from any name. Renaming is a metadata
 * update; the stored object is untouched and cannot collide or break.
 *
 * File type is decided from the file's leading bytes (see sniffMimeType), not
 * from `File.type` or the file name, both of which are trivially spoofable.
 */
import {supabase, SUPABASE_STORAGE_SIGNED_URL_TTL_SECONDS} from './supabase';
import {BUCKETS} from './database.types';
import type {RecordFileRow, RecordFolderRow} from './database.types';
import {
  EXTENSION_FOR_MIME,
  displayName,
  type StagedDocument,
  type UploadFailure,
} from './appointmentDocuments';

/** Mirrors the medical-reports bucket and migration 023 limits. */
export const MAX_RECORD_FILE_BYTES = 20 * 1024 * 1024; // 20 MB
export const MAX_RECORD_FOLDERS = 50;
export const MAX_RECORD_FILES = 300;
export const MAX_FOLDER_NAME_LENGTH = 100;
export const MAX_FILE_NAME_LENGTH = 255;

/**
 * Validates a user-typed folder/file name. Returns a message, or null when
 * fine. The database re-checks length, control characters and (for folders)
 * uniqueness regardless of what this allows.
 */
export function validateLabel(value: string, kind: 'folder' | 'file'): string | null {
  const v = value.trim();
  const max = kind === 'folder' ? MAX_FOLDER_NAME_LENGTH : MAX_FILE_NAME_LENGTH;
  if (v.length === 0) return `Enter a ${kind} name.`;
  if (v.length > max) return `That ${kind} name is too long (maximum ${max} characters).`;
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f]/.test(v)) return `A ${kind} name cannot contain control characters.`;
  return null;
}

export async function listFolders(): Promise<RecordFolderRow[]> {
  const {data, error} = await supabase
    .from('record_folders')
    .select('*')
    .order('name', {ascending: true});
  if (error) throw error;
  return (data as RecordFolderRow[]) ?? [];
}

/** Active (not removed) files, newest first. */
export async function listFiles(): Promise<RecordFileRow[]> {
  const {data, error} = await supabase
    .from('record_files')
    .select('*')
    .is('removed_at', null)
    .order('created_at', {ascending: false});
  if (error) throw error;
  return (data as RecordFileRow[]) ?? [];
}

export async function createFolder(name: string): Promise<RecordFolderRow> {
  const {data, error} = await supabase
    .from('record_folders')
    .insert({name: name.trim()})
    .select()
    .maybeSingle();
  if (error) throw error;
  if (!data) throw new Error('Folder was not created');
  return data as RecordFolderRow;
}

export async function renameFolder(id: string, name: string): Promise<void> {
  const {error} = await supabase.from('record_folders').update({name: name.trim()}).eq('id', id);
  if (error) throw error;
}

export async function renameFile(id: string, name: string): Promise<void> {
  const {error} = await supabase.from('record_files').update({display_name: name.trim()}).eq('id', id);
  if (error) throw error;
}

/** One-way soft removal. The server stamps removed_at; the value sent is ignored. */
export async function removeFile(id: string): Promise<void> {
  const {error} = await supabase
    .from('record_files')
    .update({removed_at: new Date().toISOString()})
    .eq('id', id);
  if (error) throw error;
}

export async function getRecordSignedUrl(filePath: string): Promise<string> {
  const {data, error} = await supabase.storage
    .from(BUCKETS.medicalReports)
    .createSignedUrl(filePath, SUPABASE_STORAGE_SIGNED_URL_TTL_SECONDS);
  if (error) throw error;
  if (!data?.signedUrl) throw new Error('No signed URL returned');
  return data.signedUrl;
}

/**
 * Uploads one file to the bucket, then registers it. If registering fails the
 * just-uploaded object is removed again, so a failure leaves nothing behind
 * (the owner is allowed to delete their own objects in this bucket).
 */
async function uploadOne(
  userId: string,
  folderId: string | null,
  staged: StagedDocument,
): Promise<void> {
  const ext = EXTENSION_FOR_MIME[staged.mime];
  const objectPath = `${userId}/${crypto.randomUUID()}.${ext}`;

  const {error: uploadError} = await supabase.storage
    .from(BUCKETS.medicalReports)
    .upload(objectPath, staged.file, {contentType: staged.mime, upsert: false});
  if (uploadError) throw uploadError;

  const {error: insertError} = await supabase.from('record_files').insert({
    folder_id: folderId,
    file_path: objectPath,
    display_name: displayName(staged.file.name).slice(0, MAX_FILE_NAME_LENGTH),
    mime_type: staged.mime,
    size_bytes: staged.file.size,
  });

  if (insertError) {
    await supabase.storage
      .from(BUCKETS.medicalReports)
      .remove([objectPath])
      .catch(() => {});
    throw insertError;
  }
}

/**
 * Sequential on purpose (simple, predictable error reporting, small batches).
 * Never throws for an individual file: failures are collected so one bad file
 * does not discard the others.
 */
export async function uploadRecordFiles(
  userId: string,
  folderId: string | null,
  files: StagedDocument[],
  toMessage: (error: unknown) => string,
  onProgress?: (done: number, total: number) => void,
): Promise<{uploaded: number; failures: UploadFailure[]}> {
  const failures: UploadFailure[] = [];
  let uploaded = 0;

  for (const staged of files) {
    try {
      await uploadOne(userId, folderId, staged);
      uploaded += 1;
    } catch (caught) {
      failures.push({key: staged.key, name: displayName(staged.file.name), message: toMessage(caught)});
    }
    onProgress?.(uploaded + failures.length, files.length);
  }

  return {uploaded, failures};
}
