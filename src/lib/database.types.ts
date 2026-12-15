/**
 * Database types for the Phase 2 schema.
 *
 * Hand-maintained to mirror supabase/migrations/*.sql. Keep this file in step
 * with the migrations; they are the source of truth.
 *
 * IMPLEMENTATION NOTE — these are `type` aliases, not `interface` declarations,
 * and that is load-bearing. postgrest-js constrains every table to
 * `{ Row: Record<string, unknown>; Insert: ...; Update: ...; Relationships: ... }`.
 * TypeScript only gives *type aliases* an implicit index signature; an
 * `interface` does not satisfy `Record<string, unknown>`. Declaring these as
 * interfaces makes the schema fail the `GenericSchema` constraint, and every
 * `.insert()` / `.update()` argument silently collapses to `never`.
 *
 * Note also which columns are absent from the Insert shapes — that is deliberate.
 * `profiles.role`, `appointments.fee` and `appointments.time_range` are
 * server-assigned and are overwritten by database triggers, so the type system
 * stops you writing code that tries.
 */

export type AppRole = 'patient' | 'doctor' | 'admin';
export type GenderType = 'male' | 'female' | 'other' | 'prefer_not_to_say';
export type VerificationStatus = 'pending' | 'verified' | 'rejected' | 'suspended';
export type CredentialType =
  | 'medical_registration'
  | 'degree'
  | 'specialization_certificate'
  | 'identity_proof'
  | 'other';
export type AvailabilityStatus = 'available' | 'blocked' | 'booked';
export type AppointmentStatus =
  | 'pending'
  | 'confirmed'
  | 'cancelled'
  | 'completed'
  | 'no_show';
export type ConsentScope = 'medical_records' | 'consultation' | 'reports' | 'general';
export type ConsentStatus = 'granted' | 'revoked';
export type HealthMetric = 'blood_pressure' | 'blood_glucose';
export type PatientDashboardDemoDay = {
  patient_id: string;
  demo_date: string;
  systolic: number;
  diastolic: number;
  fasting_glucose: number;
  pre_meal_glucose: number;
  post_meal_glucose: number;
  random_glucose: number;
  symptom_entries: number;
  medication_entries: number;
};
export type HealthObservationInsert = {
  metric_code: HealthMetric;
  measured_at: string;
  measured_timezone: string;
  unit: 'mmHg' | 'mg/dL' | 'mmol/L';
  value: number;
  diastolic: number | null;
  pulse: number | null;
  measurement_context: string;
  minutes_after_meal: number | null;
  notes: string | null;
  replaces_id: string | null;
};
export type HealthObservationRow = HealthObservationInsert & {
  id: string;
  patient_id: string;
  recorded_at: string;
  source: 'manual';
  glucose_mg_dl: number | null;
  glucose_conversion_version: string | null;
};
export type HealthObservationVoidInsert = {observation_id: string; void_reason: string};
export type HealthObservationTransitionRow = {
  patient_id: string;
  observation_id: string;
  recorded_at: string;
  void_reason: string | null;
};
export type AppointmentHealthShareRow = {
  id: string;
  appointment_id: string;
  patient_id: string;
  doctor_id: string;
  granted_at: string;
  expires_at: string;
  revoked_at: string | null;
};
export type SharedAppointmentReading = Pick<HealthObservationRow,
  'id' | 'metric_code' | 'measured_at' | 'measured_timezone' | 'unit' | 'value'
  | 'diastolic' | 'pulse' | 'measurement_context' | 'minutes_after_meal'>;
export type HealthJournalKind = 'symptom' | 'medication';
export type PatientConditionCode = 'hypertension' | 'diabetes';
export type PatientConditionDetails = {tracking_active: boolean; onset_date: string | null; notes: string | null};
export type PatientConditionInsert = PatientConditionDetails & {condition_code: PatientConditionCode};
export type PatientConditionRow = PatientConditionInsert & {
  id: string;
  patient_id: string;
  created_at: string;
  updated_at: string;
};
export type SymptomSeverity = 'mild' | 'moderate' | 'severe';
export type AdherenceStatus = 'taken' | 'missed' | 'unsure';
export type HealthJournalEventInsert = {
  id?: string;
  kind: HealthJournalKind;
  name: string;
  occurred_at: string;
  time_zone: string;
  severity?: SymptomSeverity | null;
  adherence_status?: AdherenceStatus | null;
  reported_dose?: string | null;
  notes: string | null;
};
export type HealthJournalEventRow = {
  id: string;
  patient_id: string;
  kind: HealthJournalKind;
  name: string;
  occurred_at: string;
  time_zone: string;
  recorded_at: string;
  notes: string | null;
  severity: SymptomSeverity | null;
  adherence_status: AdherenceStatus | null;
  reported_dose: string | null;
};
export type BloodGroup =
  | 'A+'
  | 'A-'
  | 'B+'
  | 'B-'
  | 'AB+'
  | 'AB-'
  | 'O+'
  | 'O-'
  | 'unknown';

export type Json = string | number | boolean | null | {[key: string]: Json} | Json[];

// Phase 1 medicine master data (migration 021). Generated from the live schema by
// scripts/medicine/gen-types.mjs into ./medicine.types.ts; merged into Database below.
import type {MedicineTables, MedicineViews} from './medicine.types';
export type * from './medicine.types';

// ---------------------------------------------------------------- profiles

export type ProfileRow = {
  id: string;
  role: AppRole;
  full_name: string;
  date_of_birth: string | null;
  gender: GenderType | null;
  phone: string | null;
  avatar_url: string | null;
  created_at: string;
  updated_at: string;
};

/** `role` is intentionally omitted: it is assigned by handle_new_user(). */
export type ProfileUpdate = Partial<
  Pick<ProfileRow, 'full_name' | 'date_of_birth' | 'gender' | 'phone' | 'avatar_url'>
>;

export type ProfileInsert = {id: string; full_name: string} & ProfileUpdate;

// -------------------------------------------------------- patient_profiles

export type PatientProfileRow = {
  user_id: string;
  height_cm: number | null;
  weight_kg: number | null;
  blood_group: BloodGroup | null;
  allergies: string[];
  existing_conditions: string[];
  current_medications: string[];
  created_at: string;
  updated_at: string;
};

export type PatientProfileUpdate = Partial<
  Omit<PatientProfileRow, 'user_id' | 'created_at' | 'updated_at'>
>;

export type PatientProfileInsert = {user_id: string} & PatientProfileUpdate;

// --------------------------------------------------------- doctor_profiles

export type DoctorProfileRow = {
  user_id: string;
  specialization: string;
  qualification: string;
  registration_number: string;
  experience_years: number;
  consultation_fee: number;
  bio: string | null;
  verification_status: VerificationStatus;
  verified_by: string | null;
  verified_at: string | null;
  created_at: string;
  updated_at: string;
};

/** Columns a doctor may edit on their own profile. */
export type DoctorProfileSelfUpdate = Partial<
  Pick<
    DoctorProfileRow,
    | 'specialization'
    | 'qualification'
    | 'registration_number'
    | 'experience_years'
    | 'consultation_fee'
    | 'bio'
  >
>;

/**
 * `verification_status` is included because the admin screens legitimately write
 * it. Types cannot express "admin only" — that rule is enforced by
 * guard_doctor_profiles_write(), which rejects the change with SQLSTATE 42501
 * for any non-admin session regardless of what the client sends.
 */
export type DoctorProfileUpdate = DoctorProfileSelfUpdate &
  Partial<Pick<DoctorProfileRow, 'verification_status'>>;

export type DoctorProfileInsert = {
  user_id: string;
  specialization: string;
  qualification: string;
  registration_number: string;
} & DoctorProfileSelfUpdate;

// ------------------------------------------------------ doctor_credentials

export type DoctorCredentialRow = {
  id: string;
  doctor_id: string;
  credential_type: CredentialType;
  document_path: string;
  document_name: string;
  verification_status: VerificationStatus;
  reviewed_by: string | null;
  reviewed_at: string | null;
  rejection_reason: string | null;
  created_at: string;
  updated_at: string;
};

export type DoctorCredentialInsert = {
  doctor_id: string;
  credential_type: CredentialType;
  document_path: string;
  document_name: string;
};

/**
 * Review columns are present for the admin screens. Again, authorization is the
 * database's job: guard_doctor_credentials_write() rejects these fields from a
 * non-admin session, and doctor_credentials_reviewer_not_self makes self-approval
 * impossible even for an admin editing their own record.
 */
export type DoctorCredentialUpdate = Partial<
  Pick<DoctorCredentialRow, 'document_name' | 'verification_status' | 'rejection_reason'>
>;

// ----------------------------------------------------- doctor_availability

export type DoctorAvailabilityRow = {
  id: string;
  doctor_id: string;
  start_time: string;
  end_time: string;
  status: AvailabilityStatus;
  created_at: string;
  updated_at: string;
};

export type DoctorAvailabilityInsert = {
  doctor_id: string;
  start_time: string;
  end_time: string;
  status?: AvailabilityStatus;
};

export type DoctorAvailabilityUpdate = Partial<
  Pick<DoctorAvailabilityRow, 'start_time' | 'end_time' | 'status'>
>;

// ------------------------------------------------------------ appointments

export type AppointmentRow = {
  id: string;
  patient_id: string;
  doctor_id: string;
  availability_id: string | null;
  scheduled_at: string;
  duration_minutes: number;
  status: AppointmentStatus;
  meeting_id: string | null;
  fee: number;
  cancelled_by: string | null;
  cancellation_reason: string | null;
  time_range: string;
  created_at: string;
  updated_at: string;
};

/**
 * `fee` and `time_range` are absent because the booking trigger derives both.
 * `status` is absent because a patient cannot self-confirm.
 */
export type AppointmentInsert = {
  patient_id: string;
  doctor_id: string;
  availability_id?: string | null;
  scheduled_at: string;
  duration_minutes?: number;
};

/**
 * `meeting_id` is intentionally absent (Phase 4, migration 014):
 * guard_appointments_write() now rejects any client-supplied change to
 * meeting_id outside of public.join_consultation(), so there is no legitimate
 * reason for application code to write it directly. Rescheduling is
 * `scheduled_at`/`duration_minutes`, re-validated server-side exactly like a
 * fresh booking and restricted to the booking patient; `status` covers
 * cancellation (either party) and clinical progression (treating doctor
 * only) — both already enforced by the same trigger.
 */
export type AppointmentUpdate = Partial<
  Pick<AppointmentRow, 'status' | 'scheduled_at' | 'duration_minutes' | 'cancellation_reason'>
>;

// -------------------------------------------------- medical record vault (023)

export type RecordFolderRow = {
  id: string;
  patient_id: string;
  name: string;
  created_at: string;
  updated_at: string;
};

/** `patient_id` is derived from the session by the guard trigger; it cannot be sent. */
export type RecordFolderInsert = {name: string};
export type RecordFolderUpdate = {name?: string};

export type RecordFileRow = {
  id: string;
  patient_id: string;
  /** null = unfiled. */
  folder_id: string | null;
  file_path: string;
  display_name: string;
  mime_type: AppointmentDocumentMimeType;
  size_bytes: number;
  removed_at: string | null;
  created_at: string;
  updated_at: string;
};

export type RecordFileInsert = {
  folder_id?: string | null;
  file_path: string;
  display_name: string;
  mime_type: AppointmentDocumentMimeType;
  size_bytes: number;
};

/** Only renaming and one-way removal are permitted (column-level UPDATE grant). */
export type RecordFileUpdate = {
  display_name?: string;
  removed_at?: string;
};

// ----------------------------------------------------- appointment documents

export type AppointmentDocumentCategory =
  | 'lab_report'
  | 'prescription'
  | 'imaging'
  | 'discharge_summary'
  | 'other';

export type AppointmentDocumentMimeType =
  | 'application/pdf'
  | 'image/png'
  | 'image/jpeg'
  | 'image/webp';

export type AppointmentDocumentRow = {
  id: string;
  appointment_id: string;
  patient_id: string;
  doctor_id: string;
  category: AppointmentDocumentCategory;
  document_path: string;
  document_name: string;
  mime_type: AppointmentDocumentMimeType;
  size_bytes: number;
  removed_at: string | null;
  created_at: string;
  updated_at: string;
};

/**
 * Migration 022. `patient_id` and `doctor_id` are absent on purpose: the guard
 * trigger derives both from the appointment, and column-level INSERT grants
 * reject a payload that tries to name them.
 */
export type AppointmentDocumentInsert = {
  appointment_id: string;
  category?: AppointmentDocumentCategory;
  document_path: string;
  document_name: string;
  mime_type: AppointmentDocumentMimeType;
  size_bytes: number;
};

/** The only permitted update is a one-way soft removal (column-level UPDATE grant). */
export type AppointmentDocumentUpdate = {
  removed_at?: string;
};

// ----------------------------------------------------------------- consents

export type ConsentRow = {
  id: string;
  patient_id: string;
  doctor_id: string;
  scope: ConsentScope;
  status: ConsentStatus;
  granted_at: string;
  revoked_at: string | null;
  created_at: string;
  updated_at: string;
};

export type ConsentInsert = {
  patient_id: string;
  doctor_id: string;
  scope: ConsentScope;
};

export type ConsentUpdate = Partial<Pick<ConsentRow, 'status'>>;

// --------------------------------------------------------------- audit_logs

export type AuditLogRow = {
  id: string;
  actor_id: string | null;
  actor_role: AppRole | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  metadata: Json;
  created_at: string;
};

export type AuditLogInsert = {
  actor_id?: string | null;
  action: string;
  resource_type: string;
  resource_id?: string | null;
  metadata?: Json;
};

// ------------------------------------------------------------------- views

export type VerifiedDoctorRow = {
  doctor_id: string;
  full_name: string;
  avatar_url: string | null;
  specialization: string;
  qualification: string;
  experience_years: number;
  consultation_fee: number;
  bio: string | null;
  created_at: string;
};

/** Row shape returned by public.list_doctor_busy_intervals() (migration 016). */
export type BusyIntervalRow = {
  starts_at: string;
  ends_at: string;
};

/** Row shape returned by public.list_doctors_of_record() (migration 018). */
export type DoctorOfRecordRow = {
  doctor_id: string;
  full_name: string;
  avatar_url: string | null;
};

/** Row shape returned by public.list_patients_of_record() (migration 019). */
export type PatientOfRecordRow = {
  patient_id: string;
  full_name: string;
  avatar_url: string | null;
};

// ---------------------------------------------------------------- database

export type Database = {
  public: {
    Tables: {
      profiles: {
        Row: ProfileRow;
        Insert: ProfileInsert;
        Update: ProfileUpdate;
        Relationships: [];
      };
      patient_profiles: {
        Row: PatientProfileRow;
        Insert: PatientProfileInsert;
        Update: PatientProfileUpdate;
        Relationships: [];
      };
      doctor_profiles: {
        Row: DoctorProfileRow;
        Insert: DoctorProfileInsert;
        Update: DoctorProfileUpdate;
        Relationships: [];
      };
      doctor_credentials: {
        Row: DoctorCredentialRow;
        Insert: DoctorCredentialInsert;
        Update: DoctorCredentialUpdate;
        Relationships: [];
      };
      doctor_availability: {
        Row: DoctorAvailabilityRow;
        Insert: DoctorAvailabilityInsert;
        Update: DoctorAvailabilityUpdate;
        Relationships: [];
      };
      appointments: {
        Row: AppointmentRow;
        Insert: AppointmentInsert;
        Update: AppointmentUpdate;
        Relationships: [];
      };
      record_folders: {
        Row: RecordFolderRow;
        Insert: RecordFolderInsert;
        Update: RecordFolderUpdate;
        Relationships: [];
      };
      record_files: {
        Row: RecordFileRow;
        Insert: RecordFileInsert;
        Update: RecordFileUpdate;
        Relationships: [];
      };
      health_observations: {
        Row: HealthObservationRow;
        Insert: HealthObservationInsert;
        Update: Record<string, never>;
        Relationships: [];
      };
      patient_dashboard_demo_days: {
        Row: PatientDashboardDemoDay;
        Insert: Record<string, never>;
        Update: Record<string, never>;
        Relationships: [];
      };
      health_observation_transitions: {
        Row: HealthObservationTransitionRow;
        Insert: HealthObservationVoidInsert;
        Update: Record<string, never>;
        Relationships: [];
      };
      appointment_health_shares: {
        Row: AppointmentHealthShareRow;
        Insert: Record<string, never>;
        Update: Record<string, never>;
        Relationships: [];
      };
      health_journal_events: {
        Row: HealthJournalEventRow;
        Insert: HealthJournalEventInsert;
        Update: Record<string, never>;
        Relationships: [];
      };
      patient_conditions: {
        Row: PatientConditionRow;
        Insert: PatientConditionInsert;
        Update: PatientConditionDetails;
        Relationships: [];
      };
      appointment_documents: {
        Row: AppointmentDocumentRow;
        Insert: AppointmentDocumentInsert;
        Update: AppointmentDocumentUpdate;
        Relationships: [];
      };
      consents: {
        Row: ConsentRow;
        Insert: ConsentInsert;
        Update: ConsentUpdate;
        Relationships: [];
      };
      audit_logs: {
        Row: AuditLogRow;
        Insert: AuditLogInsert;
        /** Append-only in the database; there is no legitimate update path. */
        Update: Record<string, never>;
        Relationships: [];
      };
    } & MedicineTables;
    Views: {
      current_health_observations: {
        Row: HealthObservationRow;
        Relationships: [];
      };
      verified_doctors: {
        Row: VerifiedDoctorRow;
        Relationships: [];
      };
    } & MedicineViews;
    Functions: {
      set_appointment_health_sharing: {
        Args: {p_appointment_id: string; p_share: boolean};
        Returns: undefined;
      };
      read_appointment_health_readings: {
        Args: {p_appointment_id: string};
        Returns: SharedAppointmentReading[];
      };
      is_verified_doctor: {
        Args: {p_doctor_id: string};
        Returns: boolean;
      };
      record_audit: {
        Args: {
          p_action: string;
          p_resource_type: string;
          p_resource_id?: string | null;
          p_metadata?: Json;
        };
        Returns: undefined;
      };
      /**
       * Phase 4 (migration 014). The sole way appointments.meeting_id is ever
       * assigned. Participant-only; raises the same error for a nonexistent
       * appointment id as for one the caller does not participate in.
       */
      join_consultation: {
        Args: {p_appointment_id: string};
        Returns: string;
      };
      /**
       * Phase 4 (migration 016). Narrow, patient-safe projection of a doctor's
       * live bookings as bare time ranges (no patient identity, no
       * appointment id) — backs the booking page's "don't show already-taken
       * slots" requirement without loosening RLS on appointments itself.
       */
      list_doctor_busy_intervals: {
        Args: {p_doctor_id: string; p_from: string; p_until: string};
        Returns: BusyIntervalRow[];
      };
      /**
       * Phase 4 (migration 018). Narrow {doctor_id, full_name, avatar_url}
       * projection for a patient's own appointment history — covers every
       * appointment status (including cancelled/no_show) and doctors who are
       * no longer verified, which public.verified_doctors deliberately
       * excludes. Membership is proven server-side against auth.uid().
       */
      list_doctors_of_record: {
        Args: {p_doctor_ids: string[]};
        Returns: DoctorOfRecordRow[];
      };
      /**
       * Phase 4 (migration 019). Doctor-side mirror of
       * list_doctors_of_record() — narrow {patient_id, full_name, avatar_url}
       * projection for a doctor's own appointment history, covering every
       * appointment status (including cancelled/no_show), which
       * shares_live_appointment()-gated policies deliberately exclude.
       */
      list_patients_of_record: {
        Args: {p_patient_ids: string[]};
        Returns: PatientOfRecordRow[];
      };
    };
    Enums: {
      app_role: AppRole;
      gender_type: GenderType;
      verification_status: VerificationStatus;
      credential_type: CredentialType;
      availability_status: AvailabilityStatus;
      appointment_status: AppointmentStatus;
      consent_scope: ConsentScope;
      consent_status: ConsentStatus;
      blood_group: BloodGroup;
    };
    CompositeTypes: Record<string, never>;
  };
};

/** Storage bucket ids. All are private; reads need a signed URL. */
export const BUCKETS = {
  appointmentDocuments: 'appointment-documents',
  medicalReports: 'medical-reports',
  doctorCredentials: 'doctor-credentials',
  prescriptions: 'prescriptions',
  profileImages: 'profile-images',
} as const;

export type BucketId = (typeof BUCKETS)[keyof typeof BUCKETS];
