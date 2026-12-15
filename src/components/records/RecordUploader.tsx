/**
 * File chooser + upload button for the medical records vault.
 *
 * It only stages files in memory; nothing leaves the browser until the user
 * presses Upload. Validation here (type sniffed from the file's bytes, size,
 * count, duplicates) is a courtesy so people get an instant message. Storage
 * and the database enforce the same limits regardless.
 */
import React, {useRef, useState} from 'react';
import {FileText, Upload, X} from 'lucide-react';
import {
  DOCUMENT_ACCEPT_ATTRIBUTE,
  displayName,
  formatBytes,
  validateDocumentFile,
  type StagedDocument,
} from '../../lib/appointmentDocuments';
import {MAX_RECORD_FILE_BYTES} from '../../lib/recordVault';
import {primaryButtonClass} from '../../pages/DashboardLayout';

interface Props {
  staged: StagedDocument[];
  onChange: (next: StagedDocument[]) => void;
  /** How many more files can be kept in total (cap minus files already stored). */
  remainingSlots: number;
  /** Where the files will go, e.g. a folder name or "Unfiled". */
  targetLabel: string;
  uploading: boolean;
  progressLabel: string;
  onUpload: () => void;
}

export function RecordUploader({
  staged,
  onChange,
  remainingSlots,
  targetLabel,
  uploading,
  progressLabel,
  onUpload,
}: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [checking, setChecking] = useState(false);

  const room = Math.max(0, remainingSlots - staged.length);
  const canAdd = !uploading && !checking && room > 0;

  const handleFiles = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const picked: File[] = event.target.files ? Array.from(event.target.files) : [];
    // Allow choosing the same file again later.
    if (inputRef.current) inputRef.current.value = '';
    if (picked.length === 0) return;

    setChecking(true);
    const nextProblems: string[] = [];
    const additions: StagedDocument[] = [];

    for (const file of picked) {
      if (additions.length >= room) {
        nextProblems.push(
          room === 0
            ? 'Your records are full. Remove a file to add another.'
            : `Only ${room} more file${room === 1 ? '' : 's'} can be added. Extra files were skipped.`,
        );
        break;
      }

      const duplicate = [...staged, ...additions].some(
        (s) =>
          s.file.name === file.name &&
          s.file.size === file.size &&
          s.file.lastModified === file.lastModified,
      );
      if (duplicate) {
        nextProblems.push(`“${displayName(file.name)}” is already in the list.`);
        continue;
      }

      const result = await validateDocumentFile(file, MAX_RECORD_FILE_BYTES);
      if (result.error || !result.value) {
        nextProblems.push(result.error ?? 'This file could not be used.');
        continue;
      }
      additions.push({
        key: crypto.randomUUID(),
        file: result.value.file,
        mime: result.value.mime,
        category: 'other',
      });
    }

    setProblems(nextProblems);
    setChecking(false);
    if (additions.length > 0) onChange([...staged, ...additions]);
  };

  const remove = (key: string) => {
    setProblems([]);
    onChange(staged.filter((s) => s.key !== key));
  };

  return (
    <div className="space-y-3">
      <div>
        <input
          ref={inputRef}
          id="record-files-input"
          type="file"
          multiple
          accept={DOCUMENT_ACCEPT_ATTRIBUTE}
          onChange={(e) => void handleFiles(e)}
          disabled={!canAdd}
          className="peer sr-only"
          aria-describedby={problems.length > 0 ? 'record-files-problems' : undefined}
        />
        <label
          htmlFor="record-files-input"
          className={`flex flex-col items-center justify-center gap-1.5 rounded-2xl border-2 border-dashed px-4 py-6 text-center transition peer-focus-visible:ring-2 peer-focus-visible:ring-[#0f233a]/30 ${
            canAdd
              ? 'border-slate-300 bg-slate-50 cursor-pointer hover:border-[#0f233a]/40'
              : 'border-slate-200 bg-slate-50/50 opacity-60 cursor-not-allowed'
          }`}
        >
          <Upload className="w-5 h-5 text-slate-400" aria-hidden="true" />
          <span className="text-sm font-medium text-[#0f233a]">
            {checking ? 'Checking files…' : staged.length > 0 ? 'Add more files' : 'Choose files to upload'}
          </span>
          <span className="text-xs text-slate-400">
            PDF, PNG, JPEG or WebP, up to 20 MB each · saving to{' '}
            <span className="font-medium text-slate-500">{targetLabel}</span>
          </span>
        </label>
      </div>

      {problems.length > 0 && (
        <ul id="record-files-problems" role="alert" className="space-y-1 text-xs text-red-600">
          {problems.map((p, i) => (
            <li key={i}>{p}</li>
          ))}
        </ul>
      )}

      {staged.length > 0 && (
        <>
          <ul className="space-y-2" aria-label="Files ready to upload">
            {staged.map((s) => (
              <li
                key={s.key}
                className="rounded-2xl border border-slate-200 bg-white px-3 py-2.5 flex items-center gap-3"
              >
                <FileText className="w-5 h-5 text-[#0f233a] shrink-0" aria-hidden="true" />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-medium truncate">{displayName(s.file.name)}</p>
                  <p className="text-xs text-slate-400">{formatBytes(s.file.size)}</p>
                </div>
                <button
                  type="button"
                  onClick={() => remove(s.key)}
                  disabled={uploading}
                  className="p-1.5 rounded-full hover:bg-slate-100 text-slate-400 hover:text-slate-600 shrink-0 disabled:opacity-50"
                  aria-label={`Remove ${displayName(s.file.name)} from the list`}
                >
                  <X className="w-4 h-4" />
                </button>
              </li>
            ))}
          </ul>
          <button type="button" onClick={onUpload} disabled={uploading} className={primaryButtonClass}>
            {uploading
              ? progressLabel
              : `Upload ${staged.length} file${staged.length === 1 ? '' : 's'}`}
          </button>
        </>
      )}
    </div>
  );
}
