/**
 * Shared reschedule flow, used by PatientAppointmentsPage and
 * AppointmentDetailsPage — a smaller version of AppointmentBookingPage's
 * date/time picker, reusing the exact same slot-generation function and
 * busy-interval RPC so "what's bookable" agrees between booking a new
 * appointment and moving an existing one.
 *
 * SECURITY
 *   The write is a plain `.update({scheduled_at})`. guard_appointments_write()
 *   (migration 014) independently restricts this to the booking patient,
 *   revalidates the new time exactly like a fresh booking (future-only, inside
 *   a published availability window, no overlap via the pre-existing EXCLUDE
 *   constraints), and forces status back to 'pending'. A lost race there is a
 *   normal, handled outcome (SQLSTATE 23P01/42501), not a crash. This
 *   component never renders for a doctor viewer — see the callers — because
 *   the trigger would only ever refuse a doctor-issued reschedule with 42501.
 */
import React, {useCallback, useEffect, useMemo, useState} from 'react';
import {supabase} from '../lib/supabase';
import {toSafeError, type SafeError} from '../lib/errors';
import {dateKeyLabel} from '../lib/format';
import {
  generateBookableSlots,
  groupSlotsByLocalDate,
  type BookableSlot,
} from '../lib/appointments';
import type {AppointmentRow, BusyIntervalRow, DoctorAvailabilityRow} from '../lib/database.types';
import {
  Banner,
  CardSkeleton,
  EmptyState,
  primaryButtonClass,
  secondaryButtonClass,
} from '../pages/DashboardLayout';
import {CalendarClock} from 'lucide-react';

/** Mirrors AppointmentBookingPage's own 30-day slot-grid window. */
const RESCHEDULE_HORIZON_DAYS = 30;

function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

export function RescheduleAppointmentModal({
  appointment,
  onClose,
  onRescheduled,
}: {
  appointment: AppointmentRow | null;
  onClose: () => void;
  onRescheduled: () => void;
}) {
  const [slots, setSlots] = useState<BookableSlot[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<SafeError | null>(null);
  const [selectedDateKey, setSelectedDateKey] = useState<string | null>(null);
  const [selectedSlot, setSelectedSlot] = useState<BookableSlot | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    if (!appointment) return;
    setLoading(true);
    setError(null);
    setSelectedDateKey(null);
    setSelectedSlot(null);
    try {
      const now = new Date();
      const until = new Date(now.getTime() + RESCHEDULE_HORIZON_DAYS * 24 * 3600_000);

      const [availabilityResult, busyResult] = await Promise.all([
        supabase
          .from('doctor_availability')
          .select('*')
          .eq('doctor_id', appointment.doctor_id)
          .eq('status', 'available')
          .gt('end_time', now.toISOString())
          .lt('start_time', until.toISOString())
          .order('start_time', {ascending: true}),
        supabase.rpc('list_doctor_busy_intervals', {
          p_doctor_id: appointment.doctor_id,
          p_from: now.toISOString(),
          p_until: until.toISOString(),
        }),
      ]);

      if (availabilityResult.error) throw availabilityResult.error;
      if (busyResult.error) throw busyResult.error;

      const availability = (availabilityResult.data as DoctorAvailabilityRow[]) ?? [];
      // The doctor's busy-interval list includes this very appointment's
      // current slot (it is still pending/confirmed while being rescheduled).
      // That is not a real conflict with itself, so it is filtered out before
      // slot generation — otherwise a patient could never "reschedule" back
      // onto a slot that overlaps their own current one.
      const busy = ((busyResult.data as BusyIntervalRow[]) ?? [])
        .filter((b) => b.starts_at !== appointment.scheduled_at)
        .map((b) => ({startsAt: b.starts_at, endsAt: b.ends_at}));

      setSlots(
        generateBookableSlots(availability, {
          busyIntervals: busy,
          durationMinutes: appointment.duration_minutes,
          now,
        }),
      );
    } catch (caught) {
      setError(toSafeError(caught));
    } finally {
      setLoading(false);
    }
  }, [appointment]);

  useEffect(() => {
    void load();
  }, [load]);

  const byDate = useMemo(() => groupSlotsByLocalDate(slots), [slots]);
  const dateKeys = useMemo(() => [...byDate.keys()].sort(), [byDate]);
  const timesForSelectedDate = selectedDateKey ? byDate.get(selectedDateKey) ?? [] : [];

  const handleConfirm = async () => {
    if (!appointment || !selectedSlot) return;
    setSaving(true);
    setError(null);
    try {
      const {error: updateError} = await supabase
        .from('appointments')
        .update({scheduled_at: selectedSlot.startIso})
        .eq('id', appointment.id);
      if (updateError) throw updateError;
      onRescheduled();
    } catch (caught) {
      const safe = toSafeError(caught);
      setError(safe);
      if (safe.code === '23P01' || safe.code === '42501') {
        setSelectedSlot(null);
        setSelectedDateKey(null);
        await load();
      }
    } finally {
      setSaving(false);
    }
  };

  if (!appointment) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center px-4 py-8 overflow-y-auto">
      <div className="absolute inset-0 bg-slate-900/60 backdrop-blur-xs" onClick={onClose} />
      <div className="relative w-full max-w-lg bg-white rounded-3xl shadow-2xl border border-slate-100 p-6 z-10 my-auto">
        <h3 className="font-serif-display text-xl text-[#0f233a] font-normal">
          Reschedule appointment
        </h3>
        <p className="text-sm text-slate-500 mt-1.5 mb-4">
          Choosing a new time re-sends this appointment to the doctor as pending.
        </p>

        {error && <Banner tone="error">{error.message}</Banner>}

        {loading ? (
          <CardSkeleton rows={4} />
        ) : dateKeys.length === 0 ? (
          <EmptyState
            icon={<CalendarClock className="w-5 h-5" />}
            title="No open slots in the next 30 days"
            description="This doctor has no other published availability right now."
          />
        ) : !selectedDateKey ? (
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
            {dateKeys.map((key) => (
              <button
                key={key}
                onClick={() => setSelectedDateKey(key)}
                className="rounded-2xl border border-slate-200 bg-white px-4 py-3 text-sm font-medium text-[#0f233a] hover:border-[#0f233a]/40 hover:bg-slate-50 transition text-center"
              >
                {dateKeyLabel(key)}
                <span className="block text-xs text-slate-400 mt-0.5">
                  {byDate.get(key)?.length} slot{byDate.get(key)?.length === 1 ? '' : 's'}
                </span>
              </button>
            ))}
          </div>
        ) : !selectedSlot ? (
          <div>
            <button
              onClick={() => setSelectedDateKey(null)}
              className="text-xs font-medium text-[#0f233a] hover:underline mb-3"
            >
              ← Change date
            </button>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-3">
              {timesForSelectedDate.map((slot) => (
                <button
                  key={slot.startIso}
                  onClick={() => setSelectedSlot(slot)}
                  className="rounded-2xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-medium text-[#0f233a] hover:border-[#0f233a]/40 hover:bg-slate-50 transition"
                >
                  {new Date(slot.startIso).toLocaleTimeString(undefined, {
                    hour: 'numeric',
                    minute: '2-digit',
                  })}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div>
            <p className="text-sm text-slate-600 mb-1">New time</p>
            <p className="text-base font-medium text-[#0f233a] mb-5">
              {formatWhen(selectedSlot.startIso)}
            </p>
            <div className="flex items-center gap-3">
              <button
                onClick={() => void handleConfirm()}
                disabled={saving}
                className={primaryButtonClass}
              >
                {saving ? 'Saving…' : 'Confirm new time'}
              </button>
              <button
                onClick={() => setSelectedSlot(null)}
                disabled={saving}
                className={secondaryButtonClass}
              >
                Back
              </button>
            </div>
          </div>
        )}

        <div className="mt-5 pt-4 border-t border-slate-100 flex justify-end">
          <button type="button" className={secondaryButtonClass} onClick={onClose} disabled={saving}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
