/**
 * "Documents" card on the appointment details page, shared by both sides.
 *
 *   patient  sees their attached documents, can view them, add more and remove
 *            them while the appointment is still pending/confirmed
 *   doctor   sees the documents the patient shared for THIS appointment and can
 *            open them; read-only
 *
 * SECURITY - the buttons shown here are a convenience. What a viewer can
 * actually list, open, add or remove is decided by Row Level Security and the
 * Storage policies from migration 022, so a tampered page gains nothing:
 *   - the doctor's query returns no rows unless they are this appointment's
 *     verified doctor and it is pending/confirmed/completed (so cancelling the
 *     appointment hides everything from the doctor at once),
 *   - a removed document disappears for the doctor immediately,
 *   - files open through a signed URL that expires in about a minute.
 * File names are untrusted text and are only ever rendered as escaped React
 * text, never as HTML.
 */
import React, {useCallback, useEffect, useState} from 'react';
import {Eye, FileText, Trash2} from 'lucide-react';
import {useAuth} from '../auth/AuthProvider';
import {toSafeError, type SafeError} from '../lib/errors';
import {
  MAX_DOCUMENTS_PER_APPOINTMENT,
  categoryLabel,
  formatBytes,
  getDocumentSignedUrl,
  listAppointmentDocuments,
  removeAppointmentDocument,
  uploadAppointmentDocuments,
  type StagedDocument,
} from '../lib/appointmentDocuments';
import type {AppointmentDocumentRow, AppointmentStatus} from '../lib/database.types';
import {AppointmentDocumentPicker} from './AppointmentDocumentPicker';
import {
  Banner,
  Card,
  CardSkeleton,
  EmptyState,
  dangerButtonClass,
  primaryButtonClass,
  secondaryButtonClass,
} from '../pages/DashboardLayout';

interface Props {
  appointmentId: string;
  status: AppointmentStatus;
  viewerRole: 'patient' | 'doctor';
  /** The doctor's display name, used in the patient's sharing statement. */
  doctorName: string;
}

export function AppointmentDocumentsCard({appointmentId, status, viewerRole, doctorName}: Props) {
  const {user} = useAuth();
  const [documents, setDocuments] = useState<AppointmentDocumentRow[] | undefined>(undefined);
  const [error, setError] = useState<SafeError | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [failures, setFailures] = useState<string[]>([]);

  const [staged, setStaged] = useState<StagedDocument[]>([]);
  const [consent, setConsent] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [openingId, setOpeningId] = useState<string | null>(null);
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [removingId, setRemovingId] = useState<string | null>(null);

  // Mirrors the database: documents can only be added or removed while the
  // appointment is still pending or confirmed.
  const editable = viewerRole === 'patient' && (status === 'pending' || status === 'confirmed');

  const load = useCallback(async () => {
    try {
      setDocuments(await listAppointmentDocuments(appointmentId));
    } catch (caught) {
      setError(toSafeError(caught));
      setDocuments([]);
    }
  }, [appointmentId]);

  useEffect(() => {
    void load();
  }, [load]);

  const view = async (doc: AppointmentDocumentRow) => {
    setOpeningId(doc.id);
    setError(null);
    try {
      const url = await getDocumentSignedUrl(doc.document_path);
      window.open(url, '_blank', 'noopener,noreferrer');
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setOpeningId(null);
    }
  };

  const remove = async (doc: AppointmentDocumentRow) => {
    setRemovingId(doc.id);
    setError(null);
    setNotice(null);
    try {
      await removeAppointmentDocument(doc.id);
      setConfirmingId(null);
      setNotice('Document removed. Your doctor can no longer open it.');
      await load();
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setRemovingId(null);
    }
  };

  const share = async () => {
    if (!user || staged.length === 0 || !consent) return;
    setUploading(true);
    setError(null);
    setNotice(null);
    setFailures([]);
    try {
      const result = await uploadAppointmentDocuments(
        user.id,
        appointmentId,
        staged,
        (e) => toSafeError(e).message,
      );
      setFailures(result.failures.map((f) => `${f.name}: ${f.message}`));
      if (result.uploaded > 0) {
        setNotice(
          `${result.uploaded} document${result.uploaded === 1 ? '' : 's'} shared with ${doctorName}.`,
        );
      }
      // Keep only the files that failed so the patient can retry them.
      const failedKeys = new Set(result.failures.map((f) => f.key));
      setStaged((current) => current.filter((s) => failedKeys.has(s.key)));
      if (result.failures.length === 0) setConsent(false);
      await load();
    } finally {
      setUploading(false);
    }
  };

  const count = documents?.length ?? 0;
  const remainingSlots = Math.max(0, MAX_DOCUMENTS_PER_APPOINTMENT - count);

  const cardTitle = viewerRole === 'patient' ? 'Documents for your doctor' : 'Documents from the patient';

  // A doctor is never shown documents of a cancelled/no-show appointment: RLS
  // returns none, and we say why instead of implying the patient shared nothing.
  const doctorBlocked = viewerRole === 'doctor' && (status === 'cancelled' || status === 'no_show');

  return (
    <Card
      title={cardTitle}
      aside={
        documents !== undefined && !doctorBlocked ? (
          <span className="text-xs text-slate-400">
            {count} of {MAX_DOCUMENTS_PER_APPOINTMENT}
          </span>
        ) : undefined
      }
    >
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

      {documents === undefined ? (
        <CardSkeleton rows={3} />
      ) : doctorBlocked ? (
        <EmptyState
          icon={<FileText className="w-5 h-5" />}
          title="Documents are not available for this appointment."
          description="Access ends when an appointment is cancelled or marked as a no-show."
        />
      ) : documents.length === 0 ? (
        <EmptyState
          icon={<FileText className="w-5 h-5" />}
          title={
            viewerRole === 'patient'
              ? 'You have not shared any documents.'
              : 'The patient has not shared any documents.'
          }
          description={
            viewerRole === 'patient' && editable
              ? 'Lab reports, scans or earlier prescriptions help your doctor prepare.'
              : undefined
          }
        />
      ) : (
        <ul className="divide-y divide-slate-100" aria-label="Shared documents">
          {documents.map((doc) => (
            <li key={doc.id} className="py-3 flex items-center gap-3">
              <div className="w-9 h-9 rounded-xl bg-[#d8effa] flex items-center justify-center text-[#0f233a] shrink-0">
                <FileText className="w-4.5 h-4.5" aria-hidden="true" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium truncate">{doc.document_name}</p>
                <p className="text-xs text-slate-400">
                  {categoryLabel(doc.category)} · {formatBytes(doc.size_bytes)} ·{' '}
                  {new Date(doc.created_at).toLocaleDateString()}
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => void view(doc)}
                  disabled={openingId === doc.id}
                  className={`${secondaryButtonClass} !px-3.5 !py-1.5 !text-xs`}
                  aria-label={`View ${doc.document_name}`}
                >
                  <Eye className="w-3.5 h-3.5" aria-hidden="true" />
                  {openingId === doc.id ? 'Opening…' : 'View'}
                </button>

                {editable &&
                  (confirmingId === doc.id ? (
                    <>
                      <button
                        type="button"
                        onClick={() => void remove(doc)}
                        disabled={removingId === doc.id}
                        className={`${dangerButtonClass} !px-3.5 !py-1.5 !text-xs`}
                      >
                        {removingId === doc.id ? 'Removing…' : 'Confirm'}
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmingId(null)}
                        disabled={removingId === doc.id}
                        className={`${secondaryButtonClass} !px-3.5 !py-1.5 !text-xs`}
                      >
                        Keep
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmingId(doc.id)}
                      className={`${dangerButtonClass} !px-3.5 !py-1.5 !text-xs`}
                      aria-label={`Remove ${doc.document_name}`}
                    >
                      <Trash2 className="w-3.5 h-3.5" aria-hidden="true" />
                      Remove
                    </button>
                  ))}
              </div>
            </li>
          ))}
        </ul>
      )}

      {editable && documents !== undefined && (
        <div className="mt-6 pt-6 border-t border-slate-100">
          <h3 className="text-sm font-semibold text-[#0f233a] mb-3">Add documents</h3>
          {remainingSlots === 0 ? (
            <p className="text-xs text-slate-500">
              This appointment has the maximum of {MAX_DOCUMENTS_PER_APPOINTMENT} documents. Remove
              one to add another.
            </p>
          ) : (
            <>
              <AppointmentDocumentPicker
                idPrefix={`details-${appointmentId}`}
                staged={staged}
                onChange={setStaged}
                remainingSlots={remainingSlots}
                consent={consent}
                onConsentChange={setConsent}
                shareWith={doctorName}
                disabled={uploading}
              />
              {staged.length > 0 && (
                <div className="mt-4">
                  <button
                    type="button"
                    onClick={() => void share()}
                    disabled={uploading || !consent}
                    className={primaryButtonClass}
                  >
                    {uploading
                      ? 'Uploading…'
                      : `Share ${staged.length} document${staged.length === 1 ? '' : 's'}`}
                  </button>
                  {!consent && (
                    <p className="mt-2 text-xs text-slate-400">
                      Tick the box above to confirm you want to share.
                    </p>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </Card>
  );
}
