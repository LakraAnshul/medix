/**
 * File chooser for documents a patient wants to share with their doctor.
 *
 * Used both while booking (AppointmentBookingPage) and later from an existing
 * appointment (AppointmentDocumentsCard), so the rules and the wording live in
 * one place.
 *
 * It only stages files in memory. Nothing leaves the browser until the parent
 * calls uploadAppointmentDocuments(), and the parent must not do that unless
 * `consent` is true. Validation here (type sniffed from the file's bytes, size,
 * count) is a courtesy; Storage and the database enforce the same limits.
 */
import React, {useRef, useState} from 'react';
import {FileText, ShieldCheck, Upload, X} from 'lucide-react';
import {
  DOCUMENT_ACCEPT_ATTRIBUTE,
  DOCUMENT_CATEGORIES,
  MAX_DOCUMENT_BYTES,
  displayName,
  formatBytes,
  validateDocumentFile,
  type StagedDocument,
} from '../lib/appointmentDocuments';
import type {AppointmentDocumentCategory} from '../lib/database.types';
import {fieldInputClass} from '../pages/DashboardLayout';

interface Props {
  staged: StagedDocument[];
  onChange: (next: StagedDocument[]) => void;
  /** How many more documents can still be attached in total (cap minus already attached). */
  remainingSlots: number;
  consent: boolean;
  onConsentChange: (value: boolean) => void;
  /** Shown in the sharing statement, e.g. "Dr. Ananya Sharma". */
  shareWith: string;
  disabled?: boolean;
  /** Unique per instance so labels stay correctly associated. */
  idPrefix: string;
}

export function AppointmentDocumentPicker({
  staged,
  onChange,
  remainingSlots,
  consent,
  onConsentChange,
  shareWith,
  disabled = false,
  idPrefix,
}: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [checking, setChecking] = useState(false);

  const room = Math.max(0, remainingSlots - staged.length);
  const fileInputId = `${idPrefix}-files`;
  const consentId = `${idPrefix}-consent`;
  const problemsId = `${idPrefix}-problems`;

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
            ? 'No more documents can be added to this appointment.'
            : `Only ${room} more document${room === 1 ? '' : 's'} can be added. Extra files were skipped.`,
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

      const result = await validateDocumentFile(file);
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

  const setCategory = (key: string, category: AppointmentDocumentCategory) =>
    onChange(staged.map((s) => (s.key === key ? {...s, category} : s)));

  const remove = (key: string) => {
    setProblems([]);
    onChange(staged.filter((s) => s.key !== key));
  };

  const canAdd = !disabled && !checking && room > 0;

  return (
    <div className="space-y-4">
      <div>
        <input
          ref={inputRef}
          id={fileInputId}
          type="file"
          multiple
          accept={DOCUMENT_ACCEPT_ATTRIBUTE}
          onChange={(e) => void handleFiles(e)}
          disabled={!canAdd}
          className="peer sr-only"
          aria-describedby={problems.length > 0 ? problemsId : undefined}
        />
        <label
          htmlFor={fileInputId}
          className={`flex flex-col items-center justify-center gap-1.5 rounded-2xl border-2 border-dashed px-4 py-6 text-center transition peer-focus-visible:ring-2 peer-focus-visible:ring-[#0f233a]/30 ${
            canAdd
              ? 'border-slate-300 bg-slate-50 cursor-pointer hover:border-[#0f233a]/40'
              : 'border-slate-200 bg-slate-50/50 opacity-60 cursor-not-allowed'
          }`}
        >
          <Upload className="w-5 h-5 text-slate-400" aria-hidden="true" />
          <span className="text-sm font-medium text-[#0f233a]">
            {checking ? 'Checking files…' : staged.length > 0 ? 'Add more files' : 'Choose files'}
          </span>
          <span className="text-xs text-slate-400">
            PDF, PNG, JPEG or WebP, up to {formatBytes(MAX_DOCUMENT_BYTES).replace('.0', '')} each
            {room > 0 ? ` · ${room} more allowed` : ''}
          </span>
        </label>
      </div>

      {problems.length > 0 && (
        <ul id={problemsId} role="alert" className="space-y-1 text-xs text-red-600">
          {problems.map((p, i) => (
            <li key={i}>{p}</li>
          ))}
        </ul>
      )}

      {staged.length > 0 && (
        <ul className="space-y-2" aria-label="Documents to share">
          {staged.map((s) => (
            <li
              key={s.key}
              className="rounded-2xl border border-slate-200 bg-white p-3 flex flex-col sm:flex-row sm:items-center gap-3"
            >
              <div className="flex items-center gap-3 min-w-0 flex-1">
                <FileText className="w-5 h-5 text-[#0f233a] shrink-0" aria-hidden="true" />
                <div className="min-w-0">
                  <p className="text-sm font-medium truncate">{displayName(s.file.name)}</p>
                  <p className="text-xs text-slate-400">{formatBytes(s.file.size)}</p>
                </div>
              </div>
              <div className="flex items-center gap-2 sm:w-64">
                <select
                  aria-label={`Type of document ${displayName(s.file.name)}`}
                  className={`${fieldInputClass} !py-2`}
                  value={s.category}
                  onChange={(e) => setCategory(s.key, e.target.value as AppointmentDocumentCategory)}
                  disabled={disabled}
                >
                  {DOCUMENT_CATEGORIES.map((c) => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => remove(s.key)}
                  disabled={disabled}
                  className="p-1.5 rounded-full hover:bg-slate-100 text-slate-400 hover:text-slate-600 shrink-0 disabled:opacity-50"
                  aria-label={`Remove ${displayName(s.file.name)}`}
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {staged.length > 0 && (
        <div className="rounded-2xl bg-sky-50/70 border border-sky-100 p-4 flex items-start gap-3">
          <ShieldCheck className="w-5 h-5 text-sky-700 shrink-0 mt-0.5" aria-hidden="true" />
          <div className="text-xs text-sky-900 leading-relaxed">
            <p>
              Only {shareWith} can open these files, and only for this appointment. You can
              remove a document any time before the appointment is completed, and{' '}
              {shareWith} loses access to it immediately. Access also ends if the appointment is
              cancelled.
            </p>
            <label htmlFor={consentId} className="mt-3 flex items-start gap-2 cursor-pointer">
              <input
                id={consentId}
                type="checkbox"
                checked={consent}
                onChange={(e) => onConsentChange(e.target.checked)}
                disabled={disabled}
                className="mt-0.5 h-4 w-4 rounded border-slate-300 accent-[#0f233a]"
              />
              <span className="font-medium">
                I agree to share {staged.length === 1 ? 'this document' : 'these documents'} with{' '}
                {shareWith} for this appointment.
              </span>
            </label>
          </div>
        </div>
      )}
    </div>
  );
}
