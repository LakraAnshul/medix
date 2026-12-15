-- ============================================================================
-- 021_medicine_master_data.sql
--
-- Phase 1 medicine master data model (source-grounded, provenance-preserving).
-- Loaded only by the server-side import (medicine-data pipeline ->
-- scripts/medicine/import.mjs --apply). Nothing in the app writes these tables.
--
-- SECURITY MODEL
--   * RLS is enabled on every new table and `revoke all ... from anon,
--     authenticated` is issued for each, because this project's default
--     privileges grant table access to anon/authenticated on CREATE.
--   * Curated tables (data_sources, medicines, medicine_ingredients,
--     medicine_products, medicine_prices, ingredient_aliases) are read-only
--     to `authenticated` (grant select + one `for select` policy each).
--   * Raw data (source_records, source_record_links) gets NO grants and NO
--     policies: only service_role / the migration owner can read it.
--   * `anon` gets nothing. No INSERT/UPDATE/DELETE grant to any app role.
--   * medicine_master_view is security_invoker, so the caller's grants and the
--     underlying tables' RLS apply; it never references the raw tables.
--   * No functions are created (the anon-EXECUTE default from 017 cannot apply).
--
-- DESIGN NOTES (deviations from the spec's suggested schema, see
-- .agents/tasks/phase1-medicine-ingestion/architecture-plan.md §5, §21)
--   * Vocabularies are text + CHECK, deliberately unlike migration 001's enums:
--     they grow with new source versions and enum values cannot be removed.
--   * Ids are deterministic uuid5 values computed by the pipeline; the
--     gen_random_uuid() defaults exist only for ad-hoc manual inserts.
--   * medicine_prices.medicine_id is required and product_id optional: NPPA
--     ceiling prices are formulation-level references, not products.
--   * Raw text is stored NUL-safe (U+0000 -> U+2400, flagged by
--     source_records.raw_record_encoding) because text/jsonb reject U+0000.
--   * NPPA retail prices are historical notified prices as of their SO date,
--     never "current market prices"; history_status records that.
--   * No column states or implies clinical equivalence or substitution.
-- ============================================================================

set local search_path = public, extensions, pg_catalog;

create extension if not exists pg_trgm with schema extensions;

-- `if not exists` is a no-op when pg_trgm already lives in another schema; the
-- extensions.gin_trgm_ops indexes below would then fail obscurely.
do $$
begin
  if exists (select 1 from pg_extension e join pg_namespace n on n.oid = e.extnamespace
             where e.extname = 'pg_trgm' and n.nspname <> 'extensions') then
    raise exception 'pg_trgm is installed outside schema extensions; move it before applying 021';
  end if;
end $$;

-- ----------------------------------------------------------------------------
-- data_sources: one row per source file version
-- ----------------------------------------------------------------------------
create table if not exists public.data_sources (
  id                   uuid primary key default gen_random_uuid(),
  source_code          text not null check (source_code in ('jan_aushadhi','nppa_ceiling','nppa_retail','pharma_sahi_daam')),
  source_name          text not null,
  publisher            text,
  source_type          text not null check (source_type in ('structured_csv','text_pdf','image_pdf')),
  source_file          text not null,
  file_sha256          text not null check (file_sha256 ~ '^[0-9a-f]{64}$'),
  file_size_bytes      bigint not null check (file_size_bytes > 0),
  page_count           int check (page_count is null or page_count >= 1),
  record_count         int check (record_count is null or record_count >= 0),
  document_date        date,
  document_date_basis  text check (document_date_basis is null or document_date_basis in ('pdf_print_date_footer','pdf_creation_date')),
  dataset_version      text not null,
  pipeline_version     text not null,
  source_role          text[] not null default '{primary}'
                       check (cardinality(source_role) >= 1
                              and source_role <@ array['primary','secondary_validation','historical','provenance_only']::text[]),
  default_tax_status   text check (default_tax_status is null or default_tax_status in ('excluding_taxes','excluding_local_taxes_gst','not_stated')),
  description          text,
  is_current           boolean not null default true,
  ingested_at          timestamptz not null,
  extractor_version    text not null,
  constraint data_sources_source_file_version_key unique (source_code, file_sha256)
);
comment on table public.data_sources is 'One row per ingested source file version (SHA-256), with its role in the master data and the pipeline/dataset versions that produced it.';
comment on column public.data_sources.source_role is 'Role decided from measured data: JA/ceiling/retail primary; Pharma Sahi Daam per the pre-registered overlap rules (provenance_only is never combined with another role).';
comment on column public.data_sources.is_current is 'false once a newer file version of the same source has been imported; older prices remain as history.';

-- ----------------------------------------------------------------------------
-- source_records: every extracted row, raw + parsed (PRIVATE)
-- ----------------------------------------------------------------------------
create table if not exists public.source_records (
  id                    uuid primary key default gen_random_uuid(),
  source_id             uuid not null references public.data_sources(id),
  source_page           int check (source_page is null or source_page >= 1),
  source_row            int not null check (source_row >= 1),
  source_serial         text,
  raw_record            jsonb not null check (jsonb_typeof(raw_record) = 'object'),
  raw_text              text,
  raw_record_encoding   text not null default 'verbatim' check (raw_record_encoding in ('verbatim','nul_as_u2400')),
  record_hash           text not null,
  parsed_record         jsonb,
  extraction_method     text not null check (extraction_method in ('csv','pdf_table','ocr')),
  ocr_confidence        numeric(4,3) check (ocr_confidence is null or (ocr_confidence >= 0 and ocr_confidence <= 1)),
  extraction_status     text not null check (extraction_status in ('extracted','partial','failed')),
  normalization_status  text not null check (normalization_status in ('normalized','normalized_with_warnings','needs_review','failed','not_applicable')),
  validation_status     text not null check (validation_status in ('valid','warning','invalid')),
  review_reasons        text[] not null default '{}',
  duplicate_status      text not null default 'unique' check (duplicate_status in ('unique','exact_duplicate','probable_duplicate','cross_source_duplicate')),
  duplicate_of          uuid references public.source_records(id),
  confidence            numeric(4,3) check (confidence is null or (confidence >= 0 and confidence <= 1)),
  extracted_at          timestamptz not null,
  constraint source_records_locator_key unique nulls not distinct (source_id, source_page, source_row)
);
comment on table public.source_records is 'PRIVATE. Every extracted source row with verbatim raw cells (raw_record), its own normalization output (parsed_record) and duplicate/review state. Never exposed to app roles.';
comment on column public.source_records.source_row is '1-based data row within the page table (CSV: data-row index). The printed serial is source_serial.';
comment on column public.source_records.source_serial is 'Printed serial (JA Sr No = spec source_serial_number, ceiling SL No, retail S.No, PSD S.No.).';
comment on column public.source_records.raw_record_encoding is 'nul_as_u2400: U+0000 in the source text was stored as U+2400; restore with replace(U+2400 -> U+0000).';
comment on column public.source_records.record_hash is 'SHA-256 of canonical JSON of raw_record minus the printed serial (Level-1 exact duplicate detection).';

-- ----------------------------------------------------------------------------
-- medicines: canonical formulation (non-medicine catalogue items by category)
-- ----------------------------------------------------------------------------
create table if not exists public.medicines (
  id                         uuid primary key default gen_random_uuid(),
  canonical_key              text not null,
  representative_strict_key  text not null,
  canonical_name             text not null,
  normalized_name            text not null,
  dosage_form                text not null check (dosage_form in ('powder_for_injection','nebuliser_solution','medical_gas','eye_drops','ear_drops','nasal_spray','inhaler','oral_liquid','suspension','syrup','oral_strip','chewing_gum','lozenge','mouthwash','shampoo','paste','vaccine','kit','infusion','injection','suppository','pessary','patch','granules','sachet','powder','tablet','capsule','cream','ointment','gel','lotion','drops','spray','solution','device','consumable','other')),
  dosage_form_detail         text,
  release_type               text not null default 'not_specified' check (release_type in ('not_specified','immediate_release','sustained_release','extended_release','prolonged_release','controlled_release','modified_release','delayed_release','enteric_coated','gastro_resistant','mixed_release')),
  route                      text,
  product_category           text not null check (product_category in ('medicine','medical_device','surgical_consumable','other','unknown')),
  product_subcategory        text,
  ingredient_count           smallint not null default 0 check (ingredient_count >= 0),
  is_combination             boolean generated always as (ingredient_count > 1) stored,
  search_name                text,
  search_ingredients         text,
  search_formulation         text,
  search_strength            text,
  search_dosage_form         text,
  needs_review               boolean not null default false,
  review_reasons             text[] not null default '{}',
  last_dataset_version       text not null,
  is_active_in_dataset       boolean not null default true,
  created_at                 timestamptz not null default now(),
  updated_at                 timestamptz not null default now(),
  constraint medicines_canonical_key_key unique (canonical_key)
);
comment on table public.medicines is 'Canonical formulation identity = sorted active components with strengths + dosage form + release type. Release type is part of identity (Metformin 500 mg != Metformin SR 500 mg). No equivalence between different keys is stored.';
comment on column public.medicines.canonical_key is 'Deterministic key, e.g. paracetamol|650|mg|tablet; non-medicines use <category>|<normalized name>.';
comment on column public.medicines.representative_strict_key is 'Strict key (salt kept, stated denominators) of the representative record only; per-record strict keys live on products/prices.';
comment on column public.medicines.ingredient_count is 'Number of ACTIVE components (excipients excluded).';
comment on column public.medicines.needs_review is 'Own parse reasons or any product/price of this medicine needs review.';

drop trigger if exists medicines_set_updated_at on public.medicines;
create trigger medicines_set_updated_at
  before update on public.medicines
  for each row execute function public.set_updated_at();

-- ----------------------------------------------------------------------------
-- medicine_ingredients
-- ----------------------------------------------------------------------------
create table if not exists public.medicine_ingredients (
  id                          uuid primary key default gen_random_uuid(),
  medicine_id                 uuid not null references public.medicines(id),
  component_order             smallint not null check (component_order >= 1),
  ingredient_name             text not null,
  normalized_ingredient_name  text not null,
  base_ingredient_name        text not null,
  salt_form                   text,
  is_active                   boolean not null default true,
  strength_value              numeric(18,6) check (strength_value is null or strength_value >= 0),
  strength_value_max          numeric(18,6),
  strength_unit               text,
  strength_basis              text not null default 'unspecified' check (strength_basis in ('per_unit_dose','per_volume','per_mass','percent_w_w','percent_w_v','percent_v_v','percent','per_dose','unspecified')),
  denominator_value           numeric(18,6),
  denominator_unit            text,
  concentration_value         numeric(18,6),
  concentration_unit          text,
  release_type                text,
  equivalent_of               text,
  raw_strength                text,
  raw_ingredient_text         text not null,
  constraint medicine_ingredients_order_key unique (medicine_id, component_order),
  constraint medicine_ingredients_range_check check (strength_value_max is null or strength_value_max >= strength_value)
);
comment on table public.medicine_ingredients is 'One row per component of the representative record; combinations keep every component with its own strength.';
comment on column public.medicine_ingredients.strength_unit is 'Canonical unit: mass in mg (1 g -> 1000 mg), volume ml, iu, unit, percent, ratio ...; raw_strength keeps the source text.';
comment on column public.medicine_ingredients.equivalent_of is 'The label''s own "X eq. to" declaration (salt/strength statement), not a clinical equivalence claim.';

-- ----------------------------------------------------------------------------
-- medicine_products: source listings (Jan Aushadhi items, NPPA retail rows)
-- ----------------------------------------------------------------------------
create table if not exists public.medicine_products (
  id                     uuid primary key default gen_random_uuid(),
  medicine_id            uuid not null references public.medicines(id),
  source_id              uuid not null references public.data_sources(id),
  source_record_id       uuid not null references public.source_records(id),
  drug_code              text,
  brand_name             text,
  brand_name_basis       text check (brand_name_basis is null or brand_name_basis in ('parenthetical','name_not_generic')),
  raw_product_name       text not null,
  product_name           text not null,
  product_identity_key   text not null,
  strict_key             text not null,
  raw_composition        text,
  raw_mrp                text,
  raw_manufacturer       text,
  manufacturer           text,
  manufacturer_key       text,
  raw_marketing_company  text,
  marketing_company      text,
  marketing_company_key  text,
  pack_quantity          numeric(12,3) check (pack_quantity is null or pack_quantity > 0),
  pack_unit              text,
  pack_container         text,
  raw_pack_description   text,
  raw_group_name         text,
  group_name             text,
  product_category       text not null check (product_category in ('medicine','medical_device','surgical_consumable','other','unknown')),
  product_subcategory    text,
  search_brand           text,
  source_page            int,
  source_row             int not null,
  source_serial          text not null,
  needs_review           boolean not null default false,
  review_reasons         text[] not null default '{}',
  dataset_version        text not null,
  last_dataset_version   text not null,
  constraint medicine_products_source_record_key unique (source_record_id)
);
comment on table public.medicine_products is 'A listing = one source row. A product = all listings with equal product_identity_key (stable across SOs).';
comment on column public.medicine_products.raw_product_name is 'JA: Generic Name (= spec raw_product_name). Retail: Medicines column (= spec raw_medicine_name).';
comment on column public.medicine_products.raw_composition is 'Retail: Formulations column (= spec raw_formulation and raw_composition; the source has a single column for both). JA: Generic Name.';
comment on column public.medicine_products.raw_pack_description is 'JA Unit Size (= spec raw_unit_size).';
comment on column public.medicine_products.raw_mrp is 'JA MRP cell verbatim (= spec raw_mrp), including the zero-MRP rows that create no price.';
comment on column public.medicine_products.source_serial is 'Printed serial (JA Sr No = spec source_serial_number).';
comment on column public.medicine_products.product_identity_key is 'Retail: canonical_key|manufacturer_key|marketing_company_key|brand|unit|qty. JA: canonical_key|name|pack_quantity|pack_unit. Price fields never included.';

-- ----------------------------------------------------------------------------
-- medicine_prices: three price types, never mixed
-- ----------------------------------------------------------------------------
create table if not exists public.medicine_prices (
  id                            uuid primary key default gen_random_uuid(),
  medicine_id                   uuid not null references public.medicines(id),
  product_id                    uuid references public.medicine_products(id),
  source_id                     uuid not null references public.data_sources(id),
  source_record_id              uuid not null references public.source_records(id),
  price                         numeric(12,4) not null check (price >= 0),
  currency                      text not null default 'INR' check (currency = 'INR'),
  price_type                    text not null check (price_type in ('jan_aushadhi_mrp','nppa_ceiling_price','nppa_retail_price')),
  price_basis                   text not null check (price_basis in ('per_unit','per_pack','unspecified')),
  price_unit                    text,
  price_unit_quantity           numeric(12,3),
  pack_content_quantity         numeric(12,3),
  pack_content_unit             text,
  normalized_unit_price         numeric(18,6),
  normalized_unit               text,
  tax_status                    text not null check (tax_status in ('excluding_taxes','excluding_local_taxes_gst','not_stated')),
  raw_price_text                text not null,
  raw_price_unit_text           text,
  price_unit_completed          boolean not null default false,
  price_unit_completion_source  text,
  price_status                  text not null default 'listed' check (price_status in ('listed','withdrawn')),
  history_status                text not null check (history_status in ('latest','historical','conflicting','probable_duplicate','single')),
  nlem_version                  text,
  source_order_number           text,
  source_date                   date,
  order_refs                    jsonb not null default '[]',
  raw_so_number                 text,
  raw_so_date                   text,
  strict_key                    text not null,
  history_group_key             text,
  raw_formulation               text,
  raw_dosage_strength           text,
  corroborated_by_psd           boolean not null default false,
  needs_review                  boolean not null default false,
  review_reasons                text[] not null default '{}',
  source_page                   int,
  source_row                    int not null,
  source_serial                 text not null,
  dataset_version               text not null,
  last_dataset_version          text not null,
  constraint medicine_prices_record_type_key unique (source_record_id, price_type),
  constraint medicine_prices_raw_formulation_ceiling_only check (
    price_type = 'nppa_ceiling_price' or (raw_formulation is null and raw_dosage_strength is null))
);
comment on table public.medicine_prices is 'Source prices with type, basis, unit and tax status. Never compare across price types or bases without equal canonical_key and normalized_unit. Retail prices are notified prices as of source_date, not current prices.';
comment on column public.medicine_prices.raw_formulation is 'Ceiling / Pharma Sahi Daam Formulation cell only; null for retail and JA (their raw text is reached via product_id).';
comment on column public.medicine_prices.normalized_unit_price is 'price per 1 normalized_unit, only where mathematically and semantically valid; null otherwise.';
comment on column public.medicine_prices.history_group_key is 'Group key for history_status (null = ungroupable, e.g. unresolved truncated unit).';
comment on column public.medicine_prices.source_serial is 'Printed serial; citation: "<source_name>, page <source_page>, S.No <source_serial> (table row <source_row>), SO <source_order_number> dated <source_date>".';

-- ----------------------------------------------------------------------------
-- ingredient_aliases (curated) and source_record_links (PRIVATE evidence)
-- ----------------------------------------------------------------------------
create table if not exists public.ingredient_aliases (
  alias                       text primary key,
  normalized_ingredient_name  text not null,
  alias_type                  text not null check (alias_type in ('spelling_variant','inn_variant','abbreviation','salt_form')),
  rationale                   text not null,
  source_example              text
);
comment on table public.ingredient_aliases is 'Curated, reviewed spelling/INN/abbreviation/salt aliases used by the pipeline (no fuzzy merges).';

create table if not exists public.source_record_links (
  id                       uuid primary key default gen_random_uuid(),
  source_record_id         uuid not null references public.source_records(id),
  linked_source_record_id  uuid not null references public.source_records(id),
  link_type                text not null check (link_type in ('exact_overlap','near_overlap','conflicting_price','conflicting_so','exact_duplicate','probable_duplicate','historical_version')),
  differing_fields         text[],
  details                  jsonb,
  constraint source_record_links_triple_key unique (source_record_id, linked_source_record_id, link_type)
);
comment on table public.source_record_links is 'PRIVATE. Overlap (PSD -> ceiling) and duplicate/history (later -> earlier) evidence between source records.';

-- ----------------------------------------------------------------------------
-- Indexes (every FK + lookup paths)
-- ----------------------------------------------------------------------------
create index if not exists source_records_source_id_idx on public.source_records (source_id);
create index if not exists source_records_duplicate_of_idx on public.source_records (duplicate_of);
create index if not exists medicine_ingredients_medicine_id_idx on public.medicine_ingredients (medicine_id);
create index if not exists medicine_ingredients_base_strength_idx on public.medicine_ingredients (base_ingredient_name, strength_value, strength_unit);
create index if not exists medicine_products_medicine_id_idx on public.medicine_products (medicine_id);
create index if not exists medicine_products_source_id_idx on public.medicine_products (source_id);
create index if not exists medicine_products_manufacturer_key_idx on public.medicine_products (manufacturer_key);
create index if not exists medicine_products_marketing_company_key_idx on public.medicine_products (marketing_company_key);
create index if not exists medicine_products_product_identity_key_idx on public.medicine_products (product_identity_key);
create index if not exists medicine_prices_medicine_id_idx on public.medicine_prices (medicine_id);
create index if not exists medicine_prices_product_id_idx on public.medicine_prices (product_id);
create index if not exists medicine_prices_source_id_idx on public.medicine_prices (source_id);
create index if not exists medicine_prices_source_record_id_idx on public.medicine_prices (source_record_id);
create index if not exists medicine_prices_history_group_key_idx on public.medicine_prices (history_group_key);
create index if not exists medicine_prices_type_date_idx on public.medicine_prices (price_type, source_date desc);
create index if not exists medicines_form_release_idx on public.medicines (dosage_form, release_type);
create index if not exists source_record_links_source_record_id_idx on public.source_record_links (source_record_id);
create index if not exists source_record_links_linked_source_record_id_idx on public.source_record_links (linked_source_record_id);
create index if not exists medicines_search_name_trgm_idx on public.medicines using gin (search_name extensions.gin_trgm_ops);
create index if not exists medicines_search_ingredients_trgm_idx on public.medicines using gin (search_ingredients extensions.gin_trgm_ops);
create index if not exists medicine_products_search_brand_trgm_idx on public.medicine_products using gin (search_brand extensions.gin_trgm_ops);

-- ----------------------------------------------------------------------------
-- RLS + grants
-- ----------------------------------------------------------------------------
alter table public.data_sources         enable row level security;
alter table public.source_records       enable row level security;
alter table public.medicines            enable row level security;
alter table public.medicine_ingredients enable row level security;
alter table public.medicine_products    enable row level security;
alter table public.medicine_prices      enable row level security;
alter table public.ingredient_aliases   enable row level security;
alter table public.source_record_links  enable row level security;

revoke all on public.data_sources         from anon, authenticated;
revoke all on public.source_records       from anon, authenticated;
revoke all on public.medicines            from anon, authenticated;
revoke all on public.medicine_ingredients from anon, authenticated;
revoke all on public.medicine_products    from anon, authenticated;
revoke all on public.medicine_prices      from anon, authenticated;
revoke all on public.ingredient_aliases   from anon, authenticated;
revoke all on public.source_record_links  from anon, authenticated;

grant select on public.data_sources         to authenticated;
grant select on public.medicines            to authenticated;
grant select on public.medicine_ingredients to authenticated;
grant select on public.medicine_products    to authenticated;
grant select on public.medicine_prices      to authenticated;
grant select on public.ingredient_aliases   to authenticated;

drop policy if exists data_sources_select_authenticated on public.data_sources;
create policy data_sources_select_authenticated on public.data_sources for select to authenticated using (true);
drop policy if exists medicines_select_authenticated on public.medicines;
create policy medicines_select_authenticated on public.medicines for select to authenticated using (true);
drop policy if exists medicine_ingredients_select_authenticated on public.medicine_ingredients;
create policy medicine_ingredients_select_authenticated on public.medicine_ingredients for select to authenticated using (true);
drop policy if exists medicine_products_select_authenticated on public.medicine_products;
create policy medicine_products_select_authenticated on public.medicine_products for select to authenticated using (true);
drop policy if exists medicine_prices_select_authenticated on public.medicine_prices;
create policy medicine_prices_select_authenticated on public.medicine_prices for select to authenticated using (true);
drop policy if exists ingredient_aliases_select_authenticated on public.ingredient_aliases;
create policy ingredient_aliases_select_authenticated on public.ingredient_aliases for select to authenticated using (true);

-- ----------------------------------------------------------------------------
-- medicine_master_view: one row per price, per priceless product, per bare medicine
-- ----------------------------------------------------------------------------
create or replace view public.medicine_master_view with (security_invoker = true) as
with ing as (
  select medicine_id,
         jsonb_agg(jsonb_build_object('name', ingredient_name, 'base', base_ingredient_name,
                   'strength_value', strength_value, 'strength_unit', strength_unit,
                   'concentration_value', concentration_value, 'concentration_unit', concentration_unit,
                   'release_type', release_type) order by component_order)
           filter (where is_active) as ingredients
  from public.medicine_ingredients
  group by medicine_id
)
select p.id as price_id, pr.id as product_id, m.id as medicine_id,
       m.canonical_key, m.canonical_name, m.representative_strict_key, m.dosage_form, m.dosage_form_detail,
       m.release_type, m.product_category, m.product_subcategory, m.ingredient_count, m.is_combination,
       m.search_name, m.search_ingredients, m.search_formulation, m.search_strength, m.search_dosage_form,
       m.needs_review as medicine_needs_review, m.is_active_in_dataset,
       ing.ingredients,
       pr.brand_name, pr.raw_product_name, pr.product_name, pr.product_identity_key, pr.strict_key as product_strict_key,
       pr.raw_composition, pr.raw_mrp, pr.manufacturer, pr.marketing_company, pr.pack_quantity, pr.pack_unit,
       pr.raw_pack_description, pr.needs_review as product_needs_review, pr.review_reasons as product_review_reasons,
       p.price, p.currency, p.price_type, p.price_basis, p.price_unit, p.price_unit_quantity, p.normalized_unit_price,
       p.normalized_unit, p.tax_status, p.price_status, p.history_status, p.history_group_key, p.nlem_version,
       p.source_order_number, p.source_date, p.strict_key as price_strict_key, p.raw_formulation, p.raw_dosage_strength,
       p.raw_price_text, p.corroborated_by_psd, p.needs_review as price_needs_review, p.review_reasons as price_review_reasons,
       ds.source_code, ds.source_name, ds.source_role, ds.is_current, ds.source_file,
       coalesce(p.source_page, pr.source_page) as source_page,
       coalesce(p.source_row, pr.source_row) as source_row,
       coalesce(p.source_serial, pr.source_serial) as source_serial,
       coalesce(p.last_dataset_version, pr.last_dataset_version, m.last_dataset_version) as dataset_version
from public.medicine_prices p
join public.medicines m on m.id = p.medicine_id
left join public.medicine_products pr on pr.id = p.product_id
join public.data_sources ds on ds.id = p.source_id
left join ing on ing.medicine_id = m.id
union all
select null::uuid, pr.id, m.id,
       m.canonical_key, m.canonical_name, m.representative_strict_key, m.dosage_form, m.dosage_form_detail,
       m.release_type, m.product_category, m.product_subcategory, m.ingredient_count, m.is_combination,
       m.search_name, m.search_ingredients, m.search_formulation, m.search_strength, m.search_dosage_form,
       m.needs_review, m.is_active_in_dataset,
       ing.ingredients,
       pr.brand_name, pr.raw_product_name, pr.product_name, pr.product_identity_key, pr.strict_key,
       pr.raw_composition, pr.raw_mrp, pr.manufacturer, pr.marketing_company, pr.pack_quantity, pr.pack_unit,
       pr.raw_pack_description, pr.needs_review, pr.review_reasons,
       null::numeric, null::text, null::text, null::text, null::text, null::numeric, null::numeric,
       null::text, null::text, null::text, null::text, null::text, null::text,
       null::text, null::date, null::text, null::text, null::text,
       null::text, null::boolean, null::boolean, null::text[],
       ds.source_code, ds.source_name, ds.source_role, ds.is_current, ds.source_file,
       pr.source_page, pr.source_row, pr.source_serial,
       coalesce(pr.last_dataset_version, m.last_dataset_version)
from public.medicine_products pr
join public.medicines m on m.id = pr.medicine_id
join public.data_sources ds on ds.id = pr.source_id
left join ing on ing.medicine_id = m.id
where not exists (select 1 from public.medicine_prices p where p.product_id = pr.id)
union all
select null::uuid, null::uuid, m.id,
       m.canonical_key, m.canonical_name, m.representative_strict_key, m.dosage_form, m.dosage_form_detail,
       m.release_type, m.product_category, m.product_subcategory, m.ingredient_count, m.is_combination,
       m.search_name, m.search_ingredients, m.search_formulation, m.search_strength, m.search_dosage_form,
       m.needs_review, m.is_active_in_dataset,
       ing.ingredients,
       null::text, null::text, null::text, null::text, null::text,
       null::text, null::text, null::text, null::text, null::numeric, null::text,
       null::text, null::boolean, null::text[],
       null::numeric, null::text, null::text, null::text, null::text, null::numeric, null::numeric,
       null::text, null::text, null::text, null::text, null::text, null::text,
       null::text, null::date, null::text, null::text, null::text,
       null::text, null::boolean, null::boolean, null::text[],
       null::text, null::text, null::text[], null::boolean, null::text,
       null::int, null::int, null::text,
       m.last_dataset_version
from public.medicines m
left join ing on ing.medicine_id = m.id
where not exists (select 1 from public.medicine_products pr where pr.medicine_id = m.id)
  and not exists (select 1 from public.medicine_prices p where p.medicine_id = m.id);

comment on view public.medicine_master_view is 'Denormalized search/API view: one row per price, per product without a price, and per medicine with neither. security_invoker; never references source_records/source_record_links.';

revoke all on public.medicine_master_view from anon, authenticated;
grant select on public.medicine_master_view to authenticated;
