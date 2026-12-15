/**
 * Bookable-slot generation for the patient-facing booking flow.
 *
 * SECURITY NOTE — this module is a UX convenience, not an authorization
 * boundary. It exists so the booking page can show a patient a grid of times
 * that are *likely* to succeed, sparing them a round trip for an obviously bad
 * choice (the past, outside published hours, already taken). The actual
 * guarantee — that a slot cannot be double-booked, booked in the past, or
 * booked outside a doctor's published availability — is enforced by
 * PostgreSQL: the GiST EXCLUDE constraints `appointments_no_double_booking`
 * and `appointments_patient_no_overlap` (migration 007), and the
 * `guard_appointments_write()` trigger's future-time and
 * inside-availability checks (migrations 010/014). If this module ever
 * disagrees with the server about what is bookable, the server wins and the
 * booking attempt fails with a normal, handled error — it does not silently
 * succeed at something the UI thought was blocked, and it does not silently
 * fail at something the UI thought was fine.
 *
 * Everything here is a pure function: no Supabase calls, no Date.now() unless
 * explicitly passed in, so it is straightforward to reason about and test.
 */
import type {DoctorAvailabilityRow} from './database.types';

/**
 * The appointment duration this app books by default.
 *
 * Chosen to match `appointments.duration_minutes`'s own database default
 * (migration 007: `duration_minutes integer not null default 30`), so a slot
 * generated here and a row inserted without an explicit duration agree without
 * either side hardcoding the same number twice. Kept as one named constant
 * (not repeated inline) so a future product decision to change the default
 * consultation length is a one-line change, not a grep-and-replace.
 */
export const DEFAULT_SLOT_DURATION_MINUTES = 30;

/**
 * A candidate slot the patient may attempt to book. `availabilityId` is passed
 * straight to `appointments.availability_id` on insert — purely informational
 * (an FK with `ON DELETE SET NULL`), never itself checked by the booking
 * trigger, which independently re-derives whether `scheduled_at` falls inside
 * a currently-published, currently-available window.
 */
export interface BookableSlot {
  availabilityId: string;
  startIso: string;
  endIso: string;
}

/** [start, end) half-open interval comparison — mirrors the database's own `&&` overlap test. */
function overlaps(aStart: number, aEnd: number, bStart: number, bEnd: number): boolean {
  return aStart < bEnd && bStart < aEnd;
}

/** A doctor's already-occupied time range, as returned by `list_doctor_busy_intervals()` (migration 016). */
export interface BusyInterval {
  startsAt: string;
  endsAt: string;
}

export interface GenerateBookableSlotsOptions {
  /**
   * The doctor's existing live (pending/confirmed) bookings, as bare time
   * ranges — exactly what `public.list_doctor_busy_intervals()` returns. That
   * RPC is itself the reason this shape exists: a browsing patient has no RLS
   * visibility into another patient's appointment row (by design —
   * appointments_select_party restricts SELECT to the two parties involved),
   * so a bare interval with no patient identity or appointment id is the most
   * that can legitimately be shown here.
   */
  busyIntervals: BusyInterval[];
  durationMinutes?: number;
  /** Defaults to `new Date()`. Exposed so callers/tests can pin "now". */
  now?: Date;
  /**
   * Minimum lead time before a slot is offered, purely a UX buffer against a
   * slot going stale between being shown and being clicked — the database's
   * only real requirement is `scheduled_at > now()` at the moment of the
   * INSERT. Defaults to 10 minutes.
   */
  minLeadTimeMinutes?: number;
}

/**
 * Slices a doctor's published availability windows into fixed-length,
 * non-overlapping candidate slots, dropping anything in the past or already
 * covered by one of the doctor's own live (`pending`/`confirmed`) bookings.
 *
 * Slot boundaries are aligned to each window's `start_time`, not to "now" —
 * so two patients looking at the same doctor see the same slot boundaries
 * regardless of when they load the page, which is what makes the concurrent
 * double-booking case in the database constraint actually reachable (both
 * would otherwise generate slightly different, non-conflicting ranges and
 * never actually contend for the same row).
 */
export function generateBookableSlots(
  availability: Pick<DoctorAvailabilityRow, 'id' | 'start_time' | 'end_time' | 'status'>[],
  options: GenerateBookableSlotsOptions,
): BookableSlot[] {
  const {
    busyIntervals,
    durationMinutes = DEFAULT_SLOT_DURATION_MINUTES,
    now = new Date(),
    minLeadTimeMinutes = 10,
  } = options;

  if (durationMinutes <= 0) return [];

  const durationMs = durationMinutes * 60_000;
  const earliestStartMs = now.getTime() + minLeadTimeMinutes * 60_000;

  const busy = busyIntervals
    .map((b) => ({start: new Date(b.startsAt).getTime(), end: new Date(b.endsAt).getTime()}))
    .filter((b) => Number.isFinite(b.start) && Number.isFinite(b.end));

  const slots: BookableSlot[] = [];

  for (const window of availability) {
    if (window.status !== 'available') continue;

    const windowStartMs = new Date(window.start_time).getTime();
    const windowEndMs = new Date(window.end_time).getTime();
    if (!Number.isFinite(windowStartMs) || !Number.isFinite(windowEndMs)) continue;
    if (windowEndMs <= windowStartMs) continue;

    for (let slotStart = windowStartMs; slotStart + durationMs <= windowEndMs; slotStart += durationMs) {
      const slotEnd = slotStart + durationMs;

      if (slotStart < earliestStartMs) continue;

      const collides = busy.some((b) => overlaps(slotStart, slotEnd, b.start, b.end));
      if (collides) continue;

      slots.push({
        availabilityId: window.id,
        startIso: new Date(slotStart).toISOString(),
        endIso: new Date(slotEnd).toISOString(),
      });
    }
  }

  slots.sort((a, b) => a.startIso.localeCompare(b.startIso));
  return slots;
}

/** Groups slots by their local calendar date, for a day-by-day picker UI. */
export function groupSlotsByLocalDate(slots: BookableSlot[]): Map<string, BookableSlot[]> {
  const byDate = new Map<string, BookableSlot[]>();
  for (const slot of slots) {
    const date = new Date(slot.startIso);
    const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(
      date.getDate(),
    ).padStart(2, '0')}`;
    if (!byDate.has(key)) byDate.set(key, []);
    byDate.get(key)!.push(slot);
  }
  return byDate;
}

/**
 * Statuses for which an appointment still occupies its slot from the
 * patient/doctor's point of view — mirrors the partial index predicate on the
 * two GiST EXCLUDE constraints (`where status in ('pending', 'confirmed')`).
 */
export const LIVE_APPOINTMENT_STATUSES = ['pending', 'confirmed'] as const;

/** Statuses that can never change again (mirrors guard_appointments_write's final-status check). */
export const FINAL_APPOINTMENT_STATUSES = ['completed', 'cancelled', 'no_show'] as const;

export function isLiveAppointment(status: string): boolean {
  return (LIVE_APPOINTMENT_STATUSES as readonly string[]).includes(status);
}

export function isFinalAppointment(status: string): boolean {
  return (FINAL_APPOINTMENT_STATUSES as readonly string[]).includes(status);
}

/**
 * The instant an appointment's booked window ends, derived the same way the
 * database does (`scheduled_at + make_interval(mins => duration_minutes)`,
 * migrations 010/014/016) — kept as one function so client code classifying an
 * appointment as upcoming/past never re-derives this arithmetic by hand.
 */
export function appointmentEndIso(scheduledAtIso: string, durationMinutes: number): string {
  return new Date(new Date(scheduledAtIso).getTime() + durationMinutes * 60_000).toISOString();
}

/**
 * Whether a consultation room can be joined for an appointment in this status.
 * Mirrors `join_consultation()`'s own status gate exactly (migration 014) —
 * kept here so the "Join Consultation" button's enabled/disabled state agrees
 * with what the RPC will actually allow, without duplicating the SQL logic by
 * hand in more than one place.
 */
export function isJoinableStatus(status: string): boolean {
  return status === 'pending' || status === 'confirmed';
}
