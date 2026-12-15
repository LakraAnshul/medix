"""Column lists shared by the processed CSVs, the import SQL and the migration test (plan §5)."""

DATA_SOURCES = ["id", "source_code", "source_name", "publisher", "source_type", "source_file", "file_sha256",
                "file_size_bytes", "page_count", "record_count", "document_date", "document_date_basis",
                "dataset_version", "pipeline_version", "source_role", "default_tax_status", "description",
                "is_current", "ingested_at", "extractor_version"]
SOURCE_RECORDS = ["id", "source_id", "source_page", "source_row", "source_serial", "raw_record", "raw_text",
                  "raw_record_encoding", "record_hash", "parsed_record", "extraction_method", "ocr_confidence",
                  "extraction_status", "normalization_status", "validation_status", "review_reasons",
                  "duplicate_status", "duplicate_of", "confidence", "extracted_at"]
MEDICINES = ["id", "canonical_key", "representative_strict_key", "canonical_name", "normalized_name", "dosage_form",
             "dosage_form_detail", "release_type", "route", "product_category", "product_subcategory",
             "ingredient_count", "is_combination", "search_name", "search_ingredients", "search_formulation",
             "search_strength", "search_dosage_form", "needs_review", "review_reasons", "last_dataset_version",
             "is_active_in_dataset"]
MEDICINE_INGREDIENTS = ["id", "medicine_id", "component_order", "ingredient_name", "normalized_ingredient_name",
                        "base_ingredient_name", "salt_form", "is_active", "strength_value", "strength_value_max",
                        "strength_unit", "strength_basis", "denominator_value", "denominator_unit",
                        "concentration_value", "concentration_unit", "release_type", "equivalent_of", "raw_strength",
                        "raw_ingredient_text"]
MEDICINE_PRODUCTS = ["id", "medicine_id", "source_id", "source_record_id", "drug_code", "brand_name",
                     "brand_name_basis", "raw_product_name", "product_name", "product_identity_key", "strict_key",
                     "raw_composition", "raw_mrp", "raw_manufacturer", "manufacturer", "manufacturer_key",
                     "raw_marketing_company", "marketing_company", "marketing_company_key", "pack_quantity",
                     "pack_unit", "pack_container", "raw_pack_description", "raw_group_name", "group_name",
                     "product_category", "product_subcategory", "search_brand", "source_page", "source_row",
                     "source_serial", "needs_review", "review_reasons", "dataset_version", "last_dataset_version"]
MEDICINE_PRICES = ["id", "medicine_id", "product_id", "source_id", "source_record_id", "price", "currency",
                   "price_type", "price_basis", "price_unit", "price_unit_quantity", "pack_content_quantity",
                   "pack_content_unit", "normalized_unit_price", "normalized_unit", "tax_status", "raw_price_text",
                   "raw_price_unit_text", "price_unit_completed", "price_unit_completion_source", "price_status",
                   "history_status", "nlem_version", "source_order_number", "source_date", "order_refs",
                   "raw_so_number", "raw_so_date", "strict_key", "history_group_key", "raw_formulation",
                   "raw_dosage_strength", "corroborated_by_psd", "needs_review", "review_reasons", "source_page",
                   "source_row", "source_serial", "dataset_version", "last_dataset_version"]
INGREDIENT_ALIASES = ["alias", "normalized_ingredient_name", "alias_type", "rationale", "source_example"]
SOURCE_RECORD_LINKS = ["id", "source_record_id", "linked_source_record_id", "link_type", "differing_fields",
                       "details"]

VIEW_M = ["canonical_key", "canonical_name", "representative_strict_key", "dosage_form", "dosage_form_detail",
          "release_type", "product_category", "product_subcategory", "ingredient_count", "is_combination",
          "search_name", "search_ingredients", "search_formulation", "search_strength", "search_dosage_form",
          "medicine_needs_review", "is_active_in_dataset"]
VIEW_PR = ["brand_name", "raw_product_name", "product_name", "product_identity_key", "product_strict_key",
           "raw_composition", "raw_mrp", "manufacturer", "marketing_company", "pack_quantity", "pack_unit",
           "raw_pack_description", "product_needs_review", "product_review_reasons"]
VIEW_P = ["price", "currency", "price_type", "price_basis", "price_unit", "price_unit_quantity",
          "normalized_unit_price", "normalized_unit", "tax_status", "price_status", "history_status",
          "history_group_key", "nlem_version", "source_order_number", "source_date", "price_strict_key",
          "raw_formulation", "raw_dosage_strength", "raw_price_text", "corroborated_by_psd", "price_needs_review",
          "price_review_reasons"]
VIEW_DS = ["source_code", "source_name", "source_role", "is_current", "source_file", "source_page", "source_row",
           "source_serial", "dataset_version"]
MASTER_VIEW = ["price_id", "product_id", "medicine_id"] + VIEW_M + ["ingredients"] + VIEW_PR + VIEW_P + VIEW_DS

TABLES = {
    "data_sources": DATA_SOURCES, "source_records": SOURCE_RECORDS, "medicines": MEDICINES,
    "medicine_ingredients": MEDICINE_INGREDIENTS, "medicine_products": MEDICINE_PRODUCTS,
    "medicine_prices": MEDICINE_PRICES, "ingredient_aliases": INGREDIENT_ALIASES,
    "source_record_links": SOURCE_RECORD_LINKS,
}
PROMOTE_ORDER = ["data_sources", "source_records", "medicines", "medicine_ingredients", "medicine_products",
                 "medicine_prices", "ingredient_aliases", "source_record_links", "medicine_master_view"]
# DB-generated / DB-managed columns: present in CSV for convenience but never inserted.
GENERATED = {"medicines": {"is_combination"}}
JSON_COLS = {"raw_record", "parsed_record", "order_refs", "details", "ingredients"}
ARRAY_COLS = {"review_reasons", "source_role", "differing_fields", "product_review_reasons", "price_review_reasons"}
