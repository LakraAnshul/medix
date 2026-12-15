/**
 * /patient/records - the patient's medical records vault.
 *
 * Create folders (for example one per treatment), upload files into them, and
 * rename both folders and files. Files can also be left "Unfiled".
 *
 * SECURITY
 *   - Everything here is private to the signed-in patient. The tables have no
 *     doctor or admin policy, and RLS returns only the caller's own rows, so
 *     the queries below are not what scopes the data - the database is.
 *   - A folder or file name is only a label. Stored objects live at
 *     <patient_id>/<random_uuid>.<ext>, so renaming updates one text column and
 *     cannot affect, collide with, or break a stored object.
 *   - Names are untrusted text and are only ever rendered as escaped React
 *     text, never as HTML.
 *   - "Remove" is a one-way soft removal (no DELETE exists anywhere in the
 *     schema); the file simply stops appearing here.
 *   - Files open through a signed URL that expires in about a minute.
 */
import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {Link} from 'react-router-dom';
import {
  ArrowLeft,
  Check,
  Eye,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  Image as ImageIcon,
  Inbox,
  Layers,
  Pencil,
  Trash2,
  X,
} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {toSafeError, type SafeError} from '../lib/errors';
import {displayName, formatBytes, type StagedDocument} from '../lib/appointmentDocuments';
import {
  MAX_FILE_NAME_LENGTH,
  MAX_FOLDER_NAME_LENGTH,
  MAX_RECORD_FILES,
  MAX_RECORD_FOLDERS,
  createFolder,
  getRecordSignedUrl,
  listFiles,
  listFolders,
  removeFile,
  renameFile,
  renameFolder,
  uploadRecordFiles,
  validateLabel,
} from '../lib/recordVault';
import type {RecordFileRow, RecordFolderRow} from '../lib/database.types';
import {RecordUploader} from '../components/records/RecordUploader';
import {
  Banner,
  Card,
  CardSkeleton,
  DashboardLayout,
  EmptyState,
  FadeUp,
  dangerButtonClass,
  fieldInputClass,
  fieldLabelClass,
  primaryButtonClass,
  secondaryButtonClass,
} from './DashboardLayout';

/** 'all' and 'unfiled' are built-in views; any other value is a folder id. */
type View = 'all' | 'unfiled' | string;

const smallButton = '!px-3.5 !py-1.5 !text-xs';

export default function PatientRecordsPage() {
  const {user} = useAuth();

  const [folders, setFolders] = useState<RecordFolderRow[] | undefined>(undefined);
  const [files, setFiles] = useState<RecordFileRow[] | undefined>(undefined);
  const [view, setView] = useState<View>('all');

  const [error, setError] = useState<SafeError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [failures, setFailures] = useState<string[]>([]);

  const [newFolderName, setNewFolderName] = useState('');
  const [newFolderError, setNewFolderError] = useState<string | null>(null);
  const [creatingFolder, setCreatingFolder] = useState(false);

  const [renamingFolder, setRenamingFolder] = useState(false);
  const [folderDraft, setFolderDraft] = useState('');
  const [folderDraftError, setFolderDraftError] = useState<string | null>(null);
  const [savingFolder, setSavingFolder] = useState(false);

  const [renamingFileId, setRenamingFileId] = useState<string | null>(null);
  const [fileDraft, setFileDraft] = useState('');
  const [fileDraftError, setFileDraftError] = useState<string | null>(null);
  const [savingFile, setSavingFile] = useState(false);

  const [confirmingRemoveId, setConfirmingRemoveId] = useState<string | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);
  const [openingId, setOpeningId] = useState<string | null>(null);

  const [staged, setStaged] = useState<StagedDocument[]>([]);
  const [uploading, setUploading] = useState(false);
  const [progressLabel, setProgressLabel] = useState('Uploading…');

  const reload = useCallback(async () => {
    try {
      const [folderRows, fileRows] = await Promise.all([listFolders(), listFiles()]);
      setFolders(folderRows);
      setFiles(fileRows);
    } catch (caught) {
      setError(toSafeError(caught));
      setFolders((current) => current ?? []);
      setFiles((current) => current ?? []);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const folderById = useMemo(
    () => new Map((folders ?? []).map((f) => [f.id, f])),
    [folders],
  );

  const countsByFolder = useMemo(() => {
    const counts = new Map<string, number>();
    for (const f of files ?? []) {
      if (f.folder_id) counts.set(f.folder_id, (counts.get(f.folder_id) ?? 0) + 1);
    }
    return counts;
  }, [files]);

  const unfiledCount = (files ?? []).filter((f) => f.folder_id === null).length;

  const activeFolder = view !== 'all' && view !== 'unfiled' ? folderById.get(view) ?? null : null;
  // A folder that no longer exists falls back to the full list.
  const effectiveView: View =
    view !== 'all' && view !== 'unfiled' && !activeFolder ? 'all' : view;

  const visibleFiles = (files ?? []).filter((f) =>
    effectiveView === 'all'
      ? true
      : effectiveView === 'unfiled'
        ? f.folder_id === null
        : f.folder_id === effectiveView,
  );

  const viewTitle =
    effectiveView === 'all'
      ? 'All files'
      : effectiveView === 'unfiled'
        ? 'Unfiled'
        : activeFolder?.name ?? 'Folder';

  const uploadTargetId = activeFolder ? activeFolder.id : null;
  const uploadTargetLabel = activeFolder ? activeFolder.name : 'Unfiled';
  const remainingSlots = Math.max(0, MAX_RECORD_FILES - (files?.length ?? 0));

  const selectView = (next: View) => {
    setView(next);
    setRenamingFolder(false);
    setRenamingFileId(null);
    setConfirmingRemoveId(null);
    setFolderDraftError(null);
    setFileDraftError(null);
  };

  // ------------------------------------------------------------- folders

  const handleCreateFolder = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    const problem = validateLabel(newFolderName, 'folder');
    setNewFolderError(problem);
    if (problem) return;

    setCreatingFolder(true);
    try {
      const created = await createFolder(newFolderName);
      setNewFolderName('');
      await reload();
      selectView(created.id);
      setNotice(`Folder “${created.name}” created.`);
    } catch (caught) {
      setNewFolderError(toSafeError(caught).message);
    } finally {
      setCreatingFolder(false);
    }
  };

  const startRenameFolder = () => {
    if (!activeFolder) return;
    setFolderDraft(activeFolder.name);
    setFolderDraftError(null);
    setRenamingFolder(true);
  };

  const handleRenameFolder = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!activeFolder) return;
    const problem = validateLabel(folderDraft, 'folder');
    setFolderDraftError(problem);
    if (problem) return;
    if (folderDraft.trim() === activeFolder.name) {
      setRenamingFolder(false);
      return;
    }

    setSavingFolder(true);
    setNotice(null);
    try {
      await renameFolder(activeFolder.id, folderDraft);
      setRenamingFolder(false);
      await reload();
      setNotice('Folder renamed.');
    } catch (caught) {
      setFolderDraftError(toSafeError(caught).message);
    } finally {
      setSavingFolder(false);
    }
  };

  // --------------------------------------------------------------- files

  const startRenameFile = (file: RecordFileRow) => {
    setRenamingFileId(file.id);
    setFileDraft(file.display_name);
    setFileDraftError(null);
    setConfirmingRemoveId(null);
  };

  const handleRenameFile = async (event: React.FormEvent) => {
    event.preventDefault();
    const file = (files ?? []).find((f) => f.id === renamingFileId);
    if (!file) return;
    const problem = validateLabel(fileDraft, 'file');
    setFileDraftError(problem);
    if (problem) return;
    if (fileDraft.trim() === file.display_name) {
      setRenamingFileId(null);
      return;
    }

    setSavingFile(true);
    setNotice(null);
    try {
      await renameFile(file.id, fileDraft);
      setRenamingFileId(null);
      await reload();
      setNotice('File renamed.');
    } catch (caught) {
      setFileDraftError(toSafeError(caught).message);
    } finally {
      setSavingFile(false);
    }
  };

  const handleRemove = async (file: RecordFileRow) => {
    setRemovingId(file.id);
    setError(null);
    setNotice(null);
    try {
      await removeFile(file.id);
      setConfirmingRemoveId(null);
      await reload();
      setNotice(`“${file.display_name}” removed from your records.`);
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setRemovingId(null);
    }
  };

  const handleView = async (file: RecordFileRow) => {
    setOpeningId(file.id);
    setError(null);
    try {
      const url = await getRecordSignedUrl(file.file_path);
      window.open(url, '_blank', 'noopener,noreferrer');
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setOpeningId(null);
    }
  };

  const handleUpload = async () => {
    if (!user || staged.length === 0) return;
    setUploading(true);
    setError(null);
    setNotice(null);
    setFailures([]);
    setProgressLabel('Uploading…');
    try {
      const result = await uploadRecordFiles(
        user.id,
        uploadTargetId,
        staged,
        (e) => toSafeError(e).message,
        (done, total) => setProgressLabel(`Uploading (${done} of ${total})…`),
      );
      setFailures(result.failures.map((f) => `${f.name}: ${f.message}`));
      if (result.uploaded > 0) {
        setNotice(
          `${result.uploaded} file${result.uploaded === 1 ? '' : 's'} saved to ${uploadTargetLabel}.`,
        );
      }
      // Keep only the files that failed so they can be retried.
      const failedKeys = new Set(result.failures.map((f) => f.key));
      setStaged((current) => current.filter((s) => failedKeys.has(s.key)));
      await reload();
    } finally {
      setUploading(false);
    }
  };

  const loading = folders === undefined || files === undefined;

  return (
    <DashboardLayout
      title="Medical records"
      description="Keep your reports, scans and prescriptions organised in folders, such as one per treatment."
    >
      <div className="mb-4">
        <Link
          to="/patient"
          className="text-sm text-slate-500 hover:text-[#0f233a] inline-flex items-center gap-1.5"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          Back to dashboard
        </Link>
      </div>

      {error && <Banner tone="error">{error.message}</Banner>}
      {notice && <Banner tone="success">{notice}</Banner>}
      {failures.length > 0 && (
        <Banner tone="error">
          <p className="font-medium">Some files could not be uploaded:</p>
          <ul className="mt-1 list-disc pl-5 space-y-0.5">
            {failures.map((f, i) => (
              <li key={i}>{f}</li>
            ))}
          </ul>
        </Banner>
      )}

      <div className="grid gap-6 lg:grid-cols-[18rem_minmax(0,1fr)]">
        {/* ------------------------------------------------- folder list */}
        <FadeUp delay={0.03}>
          <Card title="Folders">
            {loading ? (
              <CardSkeleton rows={4} />
            ) : (
              <>
                <nav aria-label="Record folders">
                  <ul className="space-y-1">
                    <FolderItem
                      icon={<Layers className="w-4 h-4" aria-hidden="true" />}
                      label="All files"
                      count={files.length}
                      selected={effectiveView === 'all'}
                      onSelect={() => selectView('all')}
                    />
                    <FolderItem
                      icon={<Inbox className="w-4 h-4" aria-hidden="true" />}
                      label="Unfiled"
                      count={unfiledCount}
                      selected={effectiveView === 'unfiled'}
                      onSelect={() => selectView('unfiled')}
                    />
                    {folders.map((folder) => (
                      <React.Fragment key={folder.id}>
                        <FolderItem
                          icon={
                            effectiveView === folder.id ? (
                              <FolderOpen className="w-4 h-4" aria-hidden="true" />
                            ) : (
                              <Folder className="w-4 h-4" aria-hidden="true" />
                            )
                          }
                          label={folder.name}
                          count={countsByFolder.get(folder.id) ?? 0}
                          selected={effectiveView === folder.id}
                          onSelect={() => selectView(folder.id)}
                        />
                      </React.Fragment>
                    ))}
                  </ul>
                </nav>

                <form onSubmit={(e) => void handleCreateFolder(e)} className="mt-5 pt-5 border-t border-slate-100" noValidate>
                  <label htmlFor="new_folder_name" className={fieldLabelClass}>
                    New folder
                  </label>
                  <input
                    id="new_folder_name"
                    type="text"
                    className={fieldInputClass}
                    placeholder="e.g. Knee surgery 2025"
                    value={newFolderName}
                    maxLength={MAX_FOLDER_NAME_LENGTH}
                    onChange={(e) => {
                      setNewFolderName(e.target.value);
                      setNewFolderError(null);
                    }}
                    disabled={creatingFolder || folders.length >= MAX_RECORD_FOLDERS}
                    aria-invalid={newFolderError ? true : undefined}
                    aria-describedby={newFolderError ? 'new_folder_error' : undefined}
                  />
                  {newFolderError && (
                    <p id="new_folder_error" role="alert" className="mt-1.5 text-xs text-red-600">
                      {newFolderError}
                    </p>
                  )}
                  <button
                    type="submit"
                    disabled={creatingFolder || folders.length >= MAX_RECORD_FOLDERS}
                    className={`${primaryButtonClass} w-full mt-3`}
                  >
                    <FolderPlus className="w-4 h-4" aria-hidden="true" />
                    {creatingFolder ? 'Creating…' : 'Create folder'}
                  </button>
                  {folders.length >= MAX_RECORD_FOLDERS && (
                    <p className="mt-2 text-xs text-slate-500">
                      You have reached the limit of {MAX_RECORD_FOLDERS} folders.
                    </p>
                  )}
                </form>
              </>
            )}
          </Card>
        </FadeUp>

        {/* --------------------------------------------- files + uploader */}
        <div className="space-y-6 min-w-0">
          <FadeUp delay={0.06}>
            <Card
              title={viewTitle}
              aside={
                activeFolder && !renamingFolder ? (
                  <button
                    type="button"
                    onClick={startRenameFolder}
                    className={`${secondaryButtonClass} ${smallButton}`}
                  >
                    <Pencil className="w-3.5 h-3.5" aria-hidden="true" />
                    Rename folder
                  </button>
                ) : undefined
              }
            >
              {activeFolder && renamingFolder && (
                <form onSubmit={(e) => void handleRenameFolder(e)} className="mb-5" noValidate>
                  <label htmlFor="folder_rename" className={fieldLabelClass}>
                    Folder name
                  </label>
                  <div className="flex flex-col sm:flex-row gap-2">
                    <input
                      id="folder_rename"
                      type="text"
                      className={fieldInputClass}
                      value={folderDraft}
                      maxLength={MAX_FOLDER_NAME_LENGTH}
                      autoFocus
                      onChange={(e) => {
                        setFolderDraft(e.target.value);
                        setFolderDraftError(null);
                      }}
                      onKeyDown={(e) => {
                        if (e.key === 'Escape') setRenamingFolder(false);
                      }}
                      disabled={savingFolder}
                      aria-invalid={folderDraftError ? true : undefined}
                      aria-describedby={folderDraftError ? 'folder_rename_error' : undefined}
                    />
                    <div className="flex gap-2 shrink-0">
                      <button type="submit" disabled={savingFolder} className={primaryButtonClass}>
                        <Check className="w-4 h-4" aria-hidden="true" />
                        {savingFolder ? 'Saving…' : 'Save'}
                      </button>
                      <button
                        type="button"
                        onClick={() => setRenamingFolder(false)}
                        disabled={savingFolder}
                        className={secondaryButtonClass}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                  {folderDraftError && (
                    <p id="folder_rename_error" role="alert" className="mt-1.5 text-xs text-red-600">
                      {folderDraftError}
                    </p>
                  )}
                </form>
              )}

              {loading ? (
                <CardSkeleton rows={4} />
              ) : visibleFiles.length === 0 ? (
                <EmptyState
                  icon={<FileText className="w-5 h-5" />}
                  title={
                    effectiveView === 'all'
                      ? 'No records yet.'
                      : activeFolder
                        ? 'This folder is empty.'
                        : 'Nothing is unfiled.'
                  }
                  description="Upload reports, scans or prescriptions below. You can rename files and folders any time."
                />
              ) : (
                <ul className="divide-y divide-slate-100" aria-label={`Files in ${viewTitle}`}>
                  {visibleFiles.map((file) => {
                    const isImage = file.mime_type.startsWith('image/');
                    const renaming = renamingFileId === file.id;
                    const confirming = confirmingRemoveId === file.id;
                    return (
                      <li key={file.id} className="py-3">
                        <div className="flex items-center gap-3">
                          <div className="w-9 h-9 rounded-xl bg-[#d8effa] flex items-center justify-center text-[#0f233a] shrink-0">
                            {isImage ? (
                              <ImageIcon className="w-4.5 h-4.5" aria-hidden="true" />
                            ) : (
                              <FileText className="w-4.5 h-4.5" aria-hidden="true" />
                            )}
                          </div>

                          <div className="min-w-0 flex-1">
                            {renaming ? (
                              <form onSubmit={(e) => void handleRenameFile(e)} noValidate>
                                <label htmlFor={`file_rename_${file.id}`} className="sr-only">
                                  File name
                                </label>
                                <div className="flex flex-col sm:flex-row gap-2">
                                  <input
                                    id={`file_rename_${file.id}`}
                                    type="text"
                                    className={`${fieldInputClass} !py-2`}
                                    value={fileDraft}
                                    maxLength={MAX_FILE_NAME_LENGTH}
                                    autoFocus
                                    onChange={(e) => {
                                      setFileDraft(e.target.value);
                                      setFileDraftError(null);
                                    }}
                                    onKeyDown={(e) => {
                                      if (e.key === 'Escape') setRenamingFileId(null);
                                    }}
                                    disabled={savingFile}
                                    aria-invalid={fileDraftError ? true : undefined}
                                    aria-describedby={fileDraftError ? `file_rename_error_${file.id}` : undefined}
                                  />
                                  <div className="flex gap-2 shrink-0">
                                    <button
                                      type="submit"
                                      disabled={savingFile}
                                      className={`${primaryButtonClass} ${smallButton}`}
                                    >
                                      <Check className="w-3.5 h-3.5" aria-hidden="true" />
                                      {savingFile ? 'Saving…' : 'Save'}
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setRenamingFileId(null)}
                                      disabled={savingFile}
                                      className={`${secondaryButtonClass} ${smallButton}`}
                                    >
                                      <X className="w-3.5 h-3.5" aria-hidden="true" />
                                      Cancel
                                    </button>
                                  </div>
                                </div>
                                {fileDraftError && (
                                  <p
                                    id={`file_rename_error_${file.id}`}
                                    role="alert"
                                    className="mt-1.5 text-xs text-red-600"
                                  >
                                    {fileDraftError}
                                  </p>
                                )}
                              </form>
                            ) : (
                              <>
                                <p className="text-sm font-medium truncate">{file.display_name}</p>
                                <p className="text-xs text-slate-400 truncate">
                                  {formatBytes(file.size_bytes)} ·{' '}
                                  {new Date(file.created_at).toLocaleDateString()}
                                  {effectiveView === 'all' && (
                                    <>
                                      {' · '}
                                      {file.folder_id
                                        ? folderById.get(file.folder_id)?.name ?? 'Folder'
                                        : 'Unfiled'}
                                    </>
                                  )}
                                </p>
                              </>
                            )}
                          </div>

                          {!renaming && (
                            <div className="flex items-center gap-2 shrink-0 flex-wrap justify-end">
                              <button
                                type="button"
                                onClick={() => void handleView(file)}
                                disabled={openingId === file.id}
                                className={`${secondaryButtonClass} ${smallButton}`}
                                aria-label={`View ${file.display_name}`}
                              >
                                <Eye className="w-3.5 h-3.5" aria-hidden="true" />
                                {openingId === file.id ? 'Opening…' : 'View'}
                              </button>
                              <button
                                type="button"
                                onClick={() => startRenameFile(file)}
                                className={`${secondaryButtonClass} ${smallButton}`}
                                aria-label={`Rename ${file.display_name}`}
                              >
                                <Pencil className="w-3.5 h-3.5" aria-hidden="true" />
                                Rename
                              </button>
                              {confirming ? (
                                <>
                                  <button
                                    type="button"
                                    onClick={() => void handleRemove(file)}
                                    disabled={removingId === file.id}
                                    className={`${dangerButtonClass} ${smallButton}`}
                                  >
                                    {removingId === file.id ? 'Removing…' : 'Confirm'}
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setConfirmingRemoveId(null)}
                                    disabled={removingId === file.id}
                                    className={`${secondaryButtonClass} ${smallButton}`}
                                  >
                                    Keep
                                  </button>
                                </>
                              ) : (
                                <button
                                  type="button"
                                  onClick={() => setConfirmingRemoveId(file.id)}
                                  className={`${dangerButtonClass} ${smallButton}`}
                                  aria-label={`Remove ${file.display_name}`}
                                >
                                  <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                                  Remove
                                </button>
                              )}
                            </div>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </Card>
          </FadeUp>

          <FadeUp delay={0.09}>
            <Card
              title="Upload records"
              aside={
                files ? (
                  <span className="text-xs text-slate-400">
                    {files.length} of {MAX_RECORD_FILES} files
                  </span>
                ) : undefined
              }
            >
              {loading ? (
                <CardSkeleton rows={2} />
              ) : (
                <RecordUploader
                  staged={staged}
                  onChange={setStaged}
                  remainingSlots={remainingSlots}
                  targetLabel={uploadTargetLabel}
                  uploading={uploading}
                  progressLabel={progressLabel}
                  onUpload={() => void handleUpload()}
                />
              )}
              <p className="mt-4 text-xs text-slate-400 leading-relaxed">
                Only you can see your records. Removing a file hides it from this page.
              </p>
            </Card>
          </FadeUp>
        </div>
      </div>
    </DashboardLayout>
  );
}

function FolderItem({
  icon,
  label,
  count,
  selected,
  onSelect,
}: {
  icon: React.ReactNode;
  label: string;
  count: number;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <li>
      <button
        type="button"
        onClick={onSelect}
        aria-current={selected ? 'true' : undefined}
        className={`w-full flex items-center gap-2.5 rounded-xl px-3 py-2 text-left text-sm transition ${
          selected
            ? 'bg-[#0f233a] text-white'
            : 'text-slate-700 hover:bg-slate-50'
        }`}
      >
        <span className={selected ? 'text-white' : 'text-slate-400'}>{icon}</span>
        <span className="min-w-0 flex-1 truncate">{displayName(label)}</span>
        <span className={`text-xs ${selected ? 'text-white/70' : 'text-slate-400'}`}>{count}</span>
      </button>
    </li>
  );
}
