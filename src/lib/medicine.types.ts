/**
 * Phase 1 medicine master data types (migration 021).
 *
 * GENERATED from the live database by scripts/medicine/gen-types.mjs. Do not edit by hand;
 * re-run `npm run medicine:types` after a schema change, `npm run medicine:types:check` to verify.
 *
 * These tables are read-only to signed-in users (SELECT only, no anon access) and are loaded
 * only by the server-side import, so every Insert/Update shape is `Record<string, never>`.
 * source_records and source_record_links are private and intentionally not typed here.
 * NPPA retail prices are notified prices as of source_date, not current market prices.
 */

import type {Json} from './database.types';

/** public.data_sources */
export type DataSourceRow = {
  id: string;
  source_code: string;
  source_name: string;
  publisher: string | null;
  source_type: string;
  source_file: string;
  file_sha256: string;
  file_size_bytes: number;
  page_count: number | null;
  record_count: number | null;
  document_date: string | null;
  document_date_basis: string | null;
  dataset_version: string;
  pipeline_version: string;
  source_role: string[];
  default_tax_status: string | null;
  description: string | null;
  is_current: boolean;
  ingested_at: string;
  extractor_version: string;
};

/** public.medicines */
export type MedicineRow = {
  id: string;
  canonical_key: string;
  representative_strict_key: string;
  canonical_name: string;
  normalized_name: string;
  dosage_form: string;
  dosage_form_detail: string | null;
  release_type: string;
  route: string | null;
  product_category: string;
  product_subcategory: string | null;
  ingredient_count: number;
  is_combination: boolean | null;
  search_name: string | null;
  search_ingredients: string | null;
  search_formulation: string | null;
  search_strength: string | null;
  search_dosage_form: string | null;
  needs_review: boolean;
  review_reasons: string[];
  last_dataset_version: string;
  is_active_in_dataset: boolean;
  created_at: string;
  updated_at: string;
};

/** public.medicine_ingredients */
export type MedicineIngredientRow = {
  id: string;
  medicine_id: string;
  component_order: number;
  ingredient_name: string;
  normalized_ingredient_name: string;
  base_ingredient_name: string;
  salt_form: string | null;
  is_active: boolean;
  strength_value: number | null;
  strength_value_max: number | null;
  strength_unit: string | null;
  strength_basis: string;
  denominator_value: number | null;
  denominator_unit: string | null;
  concentration_value: number | null;
  concentration_unit: string | null;
  release_type: string | null;
  equivalent_of: string | null;
  raw_strength: string | null;
  raw_ingredient_text: string;
};

/** public.medicine_products */
export type MedicineProductRow = {
  id: string;
  medicine_id: string;
  source_id: string;
  source_record_id: string;
  drug_code: string | null;
  brand_name: string | null;
  brand_name_basis: string | null;
  raw_product_name: string;
  product_name: string;
  product_identity_key: string;
  strict_key: string;
  raw_composition: string | null;
  raw_mrp: string | null;
  raw_manufacturer: string | null;
  manufacturer: string | null;
  manufacturer_key: string | null;
  raw_marketing_company: string | null;
  marketing_company: string | null;
  marketing_company_key: string | null;
  pack_quantity: number | null;
  pack_unit: string | null;
  pack_container: string | null;
  raw_pack_description: string | null;
  raw_group_name: string | null;
  group_name: string | null;
  product_category: string;
  product_subcategory: string | null;
  search_brand: string | null;
  source_page: number | null;
  source_row: number;
  source_serial: string;
  needs_review: boolean;
  review_reasons: string[];
  dataset_version: string;
  last_dataset_version: string;
};

/** public.medicine_prices */
export type MedicinePriceRow = {
  id: string;
  medicine_id: string;
  product_id: string | null;
  source_id: string;
  source_record_id: string;
  price: number;
  currency: string;
  price_type: string;
  price_basis: string;
  price_unit: string | null;
  price_unit_quantity: number | null;
  pack_content_quantity: number | null;
  pack_content_unit: string | null;
  normalized_unit_price: number | null;
  normalized_unit: string | null;
  tax_status: string;
  raw_price_text: string;
  raw_price_unit_text: string | null;
  price_unit_completed: boolean;
  price_unit_completion_source: string | null;
  price_status: string;
  history_status: string;
  nlem_version: string | null;
  source_order_number: string | null;
  source_date: string | null;
  order_refs: Json;
  raw_so_number: string | null;
  raw_so_date: string | null;
  strict_key: string;
  history_group_key: string | null;
  raw_formulation: string | null;
  raw_dosage_strength: string | null;
  corroborated_by_psd: boolean;
  needs_review: boolean;
  review_reasons: string[];
  source_page: number | null;
  source_row: number;
  source_serial: string;
  dataset_version: string;
  last_dataset_version: string;
};

/** public.ingredient_aliases */
export type IngredientAliasRow = {
  alias: string;
  normalized_ingredient_name: string;
  alias_type: string;
  rationale: string;
  source_example: string | null;
};

/** public.medicine_master_view */
export type MedicineMasterViewRow = {
  price_id: string | null;
  product_id: string | null;
  medicine_id: string | null;
  canonical_key: string | null;
  canonical_name: string | null;
  representative_strict_key: string | null;
  dosage_form: string | null;
  dosage_form_detail: string | null;
  release_type: string | null;
  product_category: string | null;
  product_subcategory: string | null;
  ingredient_count: number | null;
  is_combination: boolean | null;
  search_name: string | null;
  search_ingredients: string | null;
  search_formulation: string | null;
  search_strength: string | null;
  search_dosage_form: string | null;
  medicine_needs_review: boolean | null;
  is_active_in_dataset: boolean | null;
  ingredients: Json | null;
  brand_name: string | null;
  raw_product_name: string | null;
  product_name: string | null;
  product_identity_key: string | null;
  product_strict_key: string | null;
  raw_composition: string | null;
  raw_mrp: string | null;
  manufacturer: string | null;
  marketing_company: string | null;
  pack_quantity: number | null;
  pack_unit: string | null;
  raw_pack_description: string | null;
  product_needs_review: boolean | null;
  product_review_reasons: string[] | null;
  price: number | null;
  currency: string | null;
  price_type: string | null;
  price_basis: string | null;
  price_unit: string | null;
  price_unit_quantity: number | null;
  normalized_unit_price: number | null;
  normalized_unit: string | null;
  tax_status: string | null;
  price_status: string | null;
  history_status: string | null;
  history_group_key: string | null;
  nlem_version: string | null;
  source_order_number: string | null;
  source_date: string | null;
  price_strict_key: string | null;
  raw_formulation: string | null;
  raw_dosage_strength: string | null;
  raw_price_text: string | null;
  corroborated_by_psd: boolean | null;
  price_needs_review: boolean | null;
  price_review_reasons: string[] | null;
  source_code: string | null;
  source_name: string | null;
  source_role: string[] | null;
  is_current: boolean | null;
  source_file: string | null;
  source_page: number | null;
  source_row: number | null;
  source_serial: string | null;
  dataset_version: string | null;
};

/** Entries merged into Database["public"] in database.types.ts. */
export type MedicineTables = {
  data_sources: {
    Row: DataSourceRow;
    Insert: Record<string, never>;
    Update: Record<string, never>;
    Relationships: [];
  };
  medicines: {
    Row: MedicineRow;
    Insert: Record<string, never>;
    Update: Record<string, never>;
    Relationships: [];
  };
  medicine_ingredients: {
    Row: MedicineIngredientRow;
    Insert: Record<string, never>;
    Update: Record<string, never>;
    Relationships: [];
  };
  medicine_products: {
    Row: MedicineProductRow;
    Insert: Record<string, never>;
    Update: Record<string, never>;
    Relationships: [];
  };
  medicine_prices: {
    Row: MedicinePriceRow;
    Insert: Record<string, never>;
    Update: Record<string, never>;
    Relationships: [];
  };
  ingredient_aliases: {
    Row: IngredientAliasRow;
    Insert: Record<string, never>;
    Update: Record<string, never>;
    Relationships: [];
  };
};

export type MedicineViews = {
  medicine_master_view: {
    Row: MedicineMasterViewRow;
    Relationships: [];
  };
};
