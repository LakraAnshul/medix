/**
 * Turns Supabase/Postgres errors into messages that are safe to show a user.
 *
 * WHY THIS EXISTS
 *   Raw database errors are an information-disclosure channel. A PostgREST error
 *   body can carry constraint names, column names, SQL fragments and policy
 *   details — useful to an attacker mapping the schema. We map known SQLSTATEs to
 *   plain sentences and collapse everything unrecognised into one generic
 *   message, logging the technical detail to the console for the developer only.
 *
 *   Authentication failures are deliberately vague: "invalid email or password"
 *   never reveals *which* was wrong, and signup never confirms whether an address
 *   is already registered (that would be an account-enumeration oracle).
 */

export interface SafeError {
  /** Shown to the user. */
  message: string;
  /** Stable code for branching in the UI. */
  code: string;
}

const GENERIC: SafeError = {
  message: 'Something went wrong. Please try again.',
  code: 'unknown',
};

/** SQLSTATE -> user-facing sentence. */
const SQLSTATE_MESSAGES: Record<string, string> = {
  '23505': 'That record already exists.',
  '23503': 'The related record could not be found.',
  '23514': 'Some of the values submitted are not valid.',
  '23P01': 'That time slot has just been taken. Please choose another.',
  '42501': 'You are not allowed to perform this action.',
  '22007': 'One of the dates or times submitted is not valid.',
  '22P02': 'One of the values submitted was not in the expected format.',
  '40001': 'The request conflicted with another. Please try again.',
  '57014': 'That took too long. Please try again.',
};

/**
 * Messages raised by our own guard triggers. These are written to be safe for a
 * user to read, so they are passed through verbatim rather than masked.
 */
const SAFE_TRIGGER_MESSAGE_PATTERNS: Array<{re: RegExp; message: string}> = [
  {
    re: /not permitted to change your own role|cannot be self-assigned/i,
    message: 'You are not allowed to change your own role.',
  },
  {
    re: /only an administrator may change verification_status/i,
    message: 'Only an administrator can change verification status.',
  },
  {
    re: /only an administrator may review a credential/i,
    message: 'Only an administrator can review credentials.',
  },
  {
    re: /cannot review their own credential|cannot approve their own/i,
    message: 'A doctor cannot approve their own credentials.',
  },
  {
    re: /not verified and cannot be booked/i,
    message: 'This doctor is not yet verified and cannot be booked.',
  },
  {
    re: /not inside the doctor's published availability/i,
    message: 'That time is outside the doctor’s available hours.',
  },
  {
    re: /must be scheduled in the future|must end in the future/i,
    message: 'Please choose a time in the future.',
  },
  {
    re: /only book an appointment for yourself/i,
    message: 'You can only book an appointment for your own account.',
  },
  {
    re: /only the patient may grant consent|only the patient may modify/i,
    message: 'Only the patient can manage their own consent.',
  },
  {
    re: /status .* is final/i,
    message: 'This appointment can no longer be changed.',
  },
  {
    re: /only the treating doctor/i,
    message: 'Only the treating doctor can make that change.',
  },
  {
    re: /audit_logs is append-only/i,
    message: 'Audit records cannot be modified.',
  },
  {
    re: /date_of_birth cannot be in the future/i,
    message: 'Date of birth cannot be in the future.',
  },
  {
    re: /no approved credential/i,
    message: 'This doctor has no approved credential yet.',
  },

  // --- Phase 4: appointments, rescheduling, consultation join --------------
  {
    re: /meeting_id is assigned automatically/i,
    message: 'The consultation room link is assigned automatically when you join.',
  },
  {
    re: /only the booking patient may reschedule/i,
    message: 'Only the patient who booked this appointment can reschedule it.',
  },
  {
    re: /this consultation is not available/i,
    // Deliberately generic — matches join_consultation()'s own wording, which
    // is itself deliberately identical for "no such appointment" and "you are
    // not a participant" so this message must not distinguish them either.
    message: 'This consultation is not available.',
  },
  {
    re: /this appointment has been cancelled and cannot be joined/i,
    message: 'This appointment has been cancelled and cannot be joined.',
  },
  {
    re: /this appointment has already ended/i,
    message: 'This appointment has already ended.',
  },
  {
    re: /authentication required/i,
    message: 'Please sign in to continue.',
  },

  // --- Appointment documents (migration 022) -------------------------------
  {
    re: /documents can only be attached to a pending or confirmed appointment/i,
    message: 'Documents can only be attached to an upcoming appointment.',
  },
  {
    re: /only attach documents to your own appointments/i,
    message: 'You can only attach documents to your own appointments.',
  },
  {
    re: /at most 10 documents/i,
    message: 'An appointment can have at most 10 documents.',
  },
  {
    re: /documents can only be removed while the appointment/i,
    message: 'Documents can no longer be removed from this appointment.',
  },
  {
    re: /exceeded the maximum allowed size|payload too large/i,
    message: 'That file is too large. Please choose a smaller file.',
  },

  // --- Medical records vault (migration 023) --------------------------------
  {
    re: /record_folders_patient_name_key/i,
    message: 'You already have a folder with that name.',
  },
  {
    re: /at most 50 folders/i,
    message: 'You can have at most 50 folders.',
  },
  {
    re: /at most 300 files/i,
    message: 'You can keep at most 300 files in your records.',
  },
  {
    re: /only patients can keep a medical records vault/i,
    message: 'Only patients can use the medical records vault.',
  },
  {
    re: /mime type .*(not supported|not allowed)|invalid.?mime/i,
    message: 'That file type is not supported. Please use a PDF, PNG, JPEG or WebP.',
  },
];

function looksLikeNetworkFailure(error: unknown): boolean {
  const message = String((error as {message?: string})?.message ?? error ?? '');
  return (
    /failed to fetch|networkerror|network request failed|load failed|err_internet/i.test(message)
  );
}

/** Maps any thrown value to something safe to render. */
export function toSafeError(error: unknown): SafeError {
  if (!error) return GENERIC;

  // Developers get the detail; users do not.
  if (import.meta.env.DEV) console.debug('[medpulse] error detail', error);

  if (looksLikeNetworkFailure(error)) {
    return {
      message: 'Cannot reach the server. Check your connection and try again.',
      code: 'network',
    };
  }

  const err = error as {message?: string; code?: string; status?: number; name?: string};
  const rawMessage = err.message ?? '';

  // --- Auth errors ---------------------------------------------------------
  if (/invalid login credentials/i.test(rawMessage)) {
    // Intentionally does not say which field was wrong.
    return {message: 'Invalid email or password.', code: 'invalid_credentials'};
  }
  if (/email not confirmed/i.test(rawMessage)) {
    return {
      message: 'Please confirm your email address, then sign in.',
      code: 'email_not_confirmed',
    };
  }
  if (/user already registered|already been registered/i.test(rawMessage)) {
    // Neutral wording: does not confirm the address exists.
    return {
      message:
        'If that email can be registered, we have sent a confirmation link. Otherwise, try signing in.',
      code: 'signup_conflict',
    };
  }
  if (/password.*(at least|should be|weak)/i.test(rawMessage)) {
    return {
      message: 'Please choose a longer password (at least 8 characters).',
      code: 'weak_password',
    };
  }
  if (/rate limit|too many requests/i.test(rawMessage) || err.status === 429) {
    return {message: 'Too many attempts. Please wait a moment and try again.', code: 'rate_limited'};
  }
  if (
    /jwt expired|token has expired|session_not_found|refresh_token_not_found|invalid refresh token/i.test(
      rawMessage,
    )
  ) {
    return {message: 'Your session has expired. Please sign in again.', code: 'session_expired'};
  }
  if (/user not found|user_not_found/i.test(rawMessage)) {
    return {message: 'This account is no longer available.', code: 'user_missing'};
  }

  // --- Our own guard triggers ---------------------------------------------
  for (const {re, message} of SAFE_TRIGGER_MESSAGE_PATTERNS) {
    if (re.test(rawMessage)) return {message, code: 'forbidden'};
  }

  // --- Postgres SQLSTATEs -------------------------------------------------
  if (err.code && SQLSTATE_MESSAGES[err.code]) {
    return {message: SQLSTATE_MESSAGES[err.code], code: err.code};
  }

  // PostgREST returns 403/401 for an RLS denial with no rows matched.
  if (err.code === 'PGRST301' || err.status === 401) {
    return {message: 'Your session has expired. Please sign in again.', code: 'session_expired'};
  }
  if (err.status === 403) {
    return {message: 'You are not allowed to perform this action.', code: 'forbidden'};
  }

  return GENERIC;
}

/** Client-side input checks. Never the only line of defence — the database re-validates. */
export const validate = {
  email(value: string): string | null {
    const v = value.trim();
    if (!v) return 'Email is required.';
    if (v.length > 254) return 'That email address is too long.';
    // Deliberately permissive: the authoritative check is the confirmation email.
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(v)) return 'Enter a valid email address.';
    return null;
  },
  password(value: string): string | null {
    if (!value) return 'Password is required.';
    if (value.length < 8) return 'Use at least 8 characters.';
    if (value.length > 72) return 'Passwords cannot be longer than 72 characters.';
    return null;
  },
  fullName(value: string): string | null {
    const v = value.trim();
    if (v.length < 2) return 'Enter your full name.';
    if (v.length > 120) return 'That name is too long.';
    return null;
  },
  phone(value: string): string | null {
    const v = value.trim();
    if (!v) return null; // optional
    if (!/^\+?[0-9]{7,15}$/.test(v)) return 'Enter digits only, optionally starting with +.';
    return null;
  },

  /** Mirrors profiles_full_name_length: char_length(btrim(full_name)) between 2 and 120. */
  fullNameRequired(value: string): string | null {
    const v = value.trim();
    if (!v) return 'Full name is required.';
    if (v.length < 2) return 'Enter your full name.';
    if (v.length > 120) return 'That name is too long.';
    return null;
  },

  /** Mirrors profiles.date_of_birth_range (>= 1900) and the guard trigger's "not in the future" check. */
  dateOfBirth(value: string): string | null {
    if (!value) return null; // optional
    const date = new Date(`${value}T00:00:00`);
    if (Number.isNaN(date.getTime())) return 'Enter a valid date.';
    if (date > new Date()) return 'Date of birth cannot be in the future.';
    if (date < new Date('1900-01-01')) return 'Enter a valid date of birth.';
    return null;
  },

  /** Mirrors patient_profiles_height_range: 20-275 cm. */
  heightCm(value: string): string | null {
    if (!value) return null; // optional
    const n = Number(value);
    if (Number.isNaN(n)) return 'Enter a number.';
    if (n < 0) return 'Height cannot be negative.';
    if (n < 20 || n > 275) return 'Enter a height between 20 and 275 cm.';
    return null;
  },

  /** Mirrors patient_profiles_weight_range: 0.3-650 kg. */
  weightKg(value: string): string | null {
    if (!value) return null; // optional
    const n = Number(value);
    if (Number.isNaN(n)) return 'Enter a number.';
    if (n < 0) return 'Weight cannot be negative.';
    if (n < 0.3 || n > 650) return 'Enter a weight between 0.3 and 650 kg.';
    return null;
  },

  /** Mirrors doctor_profiles_specialization_length: 2-120 chars. */
  specialization(value: string): string | null {
    const v = value.trim();
    if (!v) return 'Specialization is required.';
    if (v.length < 2 || v.length > 120) return 'Enter a specialization between 2 and 120 characters.';
    return null;
  },

  /** Mirrors doctor_profiles_qualification_length: 2-200 chars. */
  qualification(value: string): string | null {
    const v = value.trim();
    if (!v) return 'Qualification is required.';
    if (v.length < 2 || v.length > 200) return 'Enter a qualification between 2 and 200 characters.';
    return null;
  },

  /** Mirrors doctor_profiles_registration_number_length: 3-64 chars. */
  registrationNumber(value: string): string | null {
    const v = value.trim();
    if (!v) return 'Registration number is required.';
    if (v.length < 3 || v.length > 64) return 'Enter a valid registration number.';
    return null;
  },

  /** Mirrors doctor_profiles_experience_range: 0-70. */
  experienceYears(value: string): string | null {
    if (value === '') return 'Experience is required.';
    const n = Number(value);
    if (Number.isNaN(n) || !Number.isInteger(n)) return 'Enter a whole number of years.';
    if (n < 0) return 'Experience cannot be negative.';
    if (n > 70) return 'Enter a realistic number of years.';
    return null;
  },

  /** Mirrors doctor_profiles_consultation_fee_range: 0-1,000,000. */
  consultationFee(value: string): string | null {
    if (value === '') return 'Consultation fee is required.';
    const n = Number(value);
    if (Number.isNaN(n)) return 'Enter a number.';
    if (n < 0) return 'Fee cannot be negative.';
    if (n > 1000000) return 'Enter a realistic fee.';
    return null;
  },

  /** Mirrors doctor_profiles_bio_length: <= 4000 chars. */
  bio(value: string): string | null {
    if (value.length > 4000) return 'Bio is too long (max 4000 characters).';
    return null;
  },

  /** Mirrors appointments_cancellation_reason_length: optional, <= 2000 chars. */
  cancellationReason(value: string): string | null {
    if (value.length > 2000) return 'Please keep the reason under 2000 characters.';
    return null;
  },
};
