/**
 * Shared cancel-confirmation modal, used by PatientAppointmentsPage,
 * DoctorAppointmentsPage and AppointmentDetailsPage so the copy, validation and
 * behaviour are defined exactly once.
 *
 * The reason is optional — unlike admin credential rejection, a cancellation
 * does not require an explanation. `validate.cancellationReason` only enforces
 * the same 2000-character ceiling as `appointments_cancellation_reason_length`
 * (migration 007); the server re-validates regardless of what this component
 * lets through.
 *
 * `viewerRole` only changes the copy ("the doctor"/"the patient will see this")
 * — the actual write is identical either way: a plain
 * `.update({status:'cancelled', cancellation_reason})`, which
 * guard_appointments_write() independently re-checks is not already in a final
 * state and stamps `cancelled_by = auth.uid()` regardless of who is calling.
 */
import React, {useEffect, useState} from 'react';
import {validate} from '../lib/errors';
import {fieldInputClass, fieldLabelClass, secondaryButtonClass} from '../pages/DashboardLayout';

export function CancelAppointmentModal({
  open,
  busy,
  viewerRole,
  onClose,
  onConfirm,
}: {
  open: boolean;
  busy: boolean;
  /** Whose confirmation copy to show. Defaults to a neutral phrasing. */
  viewerRole?: 'patient' | 'doctor';
  onClose: () => void;
  onConfirm: (reason: string) => void;
}) {
  const [reason, setReason] = useState('');
  const [fieldError, setFieldError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setReason('');
      setFieldError(null);
    }
  }, [open]);

  if (!open) return null;

  const otherParty = viewerRole === 'doctor' ? 'The patient' : viewerRole === 'patient' ? 'The doctor' : 'The other party';

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4">
      <div className="absolute inset-0 bg-slate-900/60 backdrop-blur-xs" onClick={onClose} />
      <div className="relative w-full max-w-md bg-white rounded-3xl shadow-2xl border border-slate-100 p-6 z-10">
        <h3 className="font-serif-display text-xl text-[#0f233a] font-normal">
          Cancel this appointment?
        </h3>
        <p className="text-sm text-slate-500 mt-1.5">
          This cannot be undone. {otherParty} will see that you cancelled it.
        </p>
        <div className="mt-4">
          <label htmlFor="cancel_reason" className={fieldLabelClass}>
            Reason (optional)
          </label>
          <textarea
            id="cancel_reason"
            rows={3}
            className={fieldInputClass}
            value={reason}
            onChange={(e) => {
              setReason(e.target.value);
              setFieldError(null);
            }}
            aria-invalid={Boolean(fieldError)}
            maxLength={2000}
          />
          {fieldError && <p className="mt-1.5 text-xs text-red-600">{fieldError}</p>}
        </div>
        <div className="mt-5 flex justify-end gap-3">
          <button type="button" className={secondaryButtonClass} onClick={onClose} disabled={busy}>
            Keep appointment
          </button>
          <button
            type="button"
            className="rounded-full bg-red-600 text-white text-sm font-semibold px-5 py-2.5 hover:bg-red-700 active:scale-[0.98] transition disabled:opacity-60"
            disabled={busy}
            onClick={() => {
              const validationError = validate.cancellationReason(reason);
              if (validationError) {
                setFieldError(validationError);
                return;
              }
              onConfirm(reason.trim());
            }}
          >
            {busy ? 'Cancelling…' : 'Cancel appointment'}
          </button>
        </div>
      </div>
    </div>
  );
}
