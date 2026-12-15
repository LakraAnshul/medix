/**
 * Client for the Medicine Recommendation API (FastAPI, backend/).
 *
 * The browser only talks to its own origin: Vite proxies `/api` to the FastAPI server in dev, and a
 * reverse proxy should do the same in production. The signed-in user's Supabase access token is sent
 * as a Bearer token; the server passes it on to the database, so Row Level Security stays the
 * access boundary. No LLM key or service key ever reaches the browser.
 *
 * These types mirror backend/app/schemas.py.
 */
import {supabase} from './supabase';

export type MatchStatus =
  | 'exact'
  | 'needs_confirmation'
  | 'ambiguous'
  | 'related_only'
  | 'no_match'
  | 'invalid_input';

export interface IngredientOut {
  name: string;
  strength: string | null;
  strength_value: number | null;
  strength_unit: string | null;
}

export interface MedicineOut {
  id: string;
  name: string;
  canonical_key: string;
  ingredients: IngredientOut[];
  dosage_form: string;
  release_type: string;
  is_combination: boolean;
  strength_summary: string;
  data_quality_flag: boolean;
}

export interface SourceRef {
  source_code: string;
  source_name: string;
  source_file: string;
  page: number | null;
  serial: string | null;
  order_number: string | null;
  order_date: string | null;
  drug_code: string | null;
}

export interface PriceOut {
  label: string;
  price_type: string;
  price_type_label: string;
  price: number;
  basis: string;
  price_unit: string | null;
  unit_price: number | null;
  unit: string | null;
  pack_description: string | null;
  pack_quantity: number | null;
  tax_status: string;
  tax_label: string;
  brand_name: string | null;
  manufacturer: string | null;
  marketing_company: string | null;
  history_status: string;
  source: SourceRef;
}

export interface ComparisonSide {
  kind: string;
  label: string;
  unit_price: number;
  unit: string;
  date: string | null;
  source_name: string;
}

export interface ComparisonOut {
  status: 'saving' | 'no_saving' | 'not_comparable';
  unit: string | null;
  reference: ComparisonSide | null;
  alternative: ComparisonSide | null;
  saving_per_unit: number | null;
  saving_percent: number | null;
  pack_quantity: number | null;
  saving_per_pack: number | null;
  notes: string[];
}

export interface OptionOut {
  label: string;
  query: string;
  medicine_id: string | null;
  detail: string | null;
}

export interface RelatedOut {
  medicine: MedicineOut;
  difference: 'strength' | 'dosage_form' | 'release_type' | 'strength_and_form';
  difference_text: string;
  has_jan_aushadhi: boolean;
  has_nppa_ceiling: boolean;
  query: string;
  medicine_id: string;
}

export interface ParsedOut {
  ingredients: {name: string; strength: string | null}[];
  dosage_form: string | null;
  release_type: string | null;
  brand: string | null;
}

export interface AiHintOut {
  ingredients: string[];
  note: string;
}

export interface ItemResult {
  input_text: string;
  status: MatchStatus;
  message: string;
  parsed: ParsedOut;
  matched_medicine: MedicineOut | null;
  your_product: PriceOut | null;
  jan_aushadhi: PriceOut[];
  nppa_ceiling: PriceOut[];
  nppa_retail: PriceOut[];
  retail_listing_count: number;
  comparison: ComparisonOut | null;
  related: RelatedOut[];
  options: OptionOut[];
  ai_hint: AiHintOut | null;
  assumptions: string[];
}

export interface RecommendResponse {
  query: string;
  interpretation: {
    method: 'rules' | 'ai';
    provider: string | null;
    model: string | null;
    notes: string[];
  };
  results: ItemResult[];
  data_notes: string[];
  disclaimer: string;
  dataset_version: string | null;
}

export class MedicineApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
    this.name = 'MedicineApiError';
  }
}

/** Mirrors the backend's input limit so the form can stop obviously bad input early. */
export const MAX_QUERY_CHARS = 300;

const FRIENDLY: Record<number, string> = {
  401: 'Your session has expired. Please sign in again.',
  422: 'Please enter a medicine name (up to 300 characters).',
  429: 'Too many searches. Please wait a moment and try again.',
  502: 'The medicine database is temporarily unavailable. Please try again shortly.',
};

export interface RecommendInput {
  query: string;
  medicineId?: string | null;
}

export async function recommendMedicine(
  input: RecommendInput,
  signal?: AbortSignal,
): Promise<RecommendResponse> {
  const {data} = await supabase.auth.getSession();
  const token = data.session?.access_token;
  if (!token) throw new MedicineApiError(FRIENDLY[401], 401);

  let response: Response;
  try {
    response = await fetch('/api/medicine/recommend', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', Authorization: `Bearer ${token}`},
      body: JSON.stringify({
        query: input.query,
        ...(input.medicineId ? {medicine_id: input.medicineId} : {}),
      }),
      signal,
    });
  } catch (error) {
    if ((error as {name?: string})?.name === 'AbortError') throw error;
    throw new MedicineApiError(
      'Cannot reach the recommendation service. Make sure the backend is running and try again.',
      0,
    );
  }

  if (!response.ok) {
    throw new MedicineApiError(
      FRIENDLY[response.status] ?? 'Something went wrong. Please try again.',
      response.status,
    );
  }
  return (await response.json()) as RecommendResponse;
}

const STATUS_LABEL: Record<MatchStatus, string> = {
  exact: 'Exact match',
  needs_confirmation: 'Needs your confirmation',
  ambiguous: 'Choose one',
  related_only: 'No exact match',
  no_match: 'Not found',
  invalid_input: 'Check your input',
};

export function statusLabel(status: MatchStatus): string {
  return STATUS_LABEL[status];
}

/** 'enteric_coated' -> 'enteric coated' */
export function pretty(value: string): string {
  return value.replace(/_/g, ' ');
}
