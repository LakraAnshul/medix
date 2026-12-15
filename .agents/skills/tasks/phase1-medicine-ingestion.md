# PHASE 1 — MEDICINE DATA INGESTION, NORMALIZATION & MASTER DATABASE  
  
## Role  
  
You are working as the senior data-engineering + backend architect for an AI-assisted healthcare platform.  
  
You are running with a high-capability reasoning model. **Use your reasoning extensively before implementing anything.**  
  
Do not blindly extract tables from the documents.  
  
Your job in this phase is to design and implement a **reliable, reproducible, source-grounded medicine data pipeline** using the four source files provided in the repository.  
  
The final output of this phase must be a clean, normalized, provenance-preserving medicine database that later phases can safely use for:  
  
* medicine name search  
* prescription medicine identification  
* generic medicine matching  
* Jan Aushadhi alternatives  
* branded medicine comparison  
* NPPA price-reference comparison  
* affordability calculations  
* future web/Tavily enrichment  
* AI-assisted medicine explanations  
  
**Do NOT build the frontend medicine recommendation feature yet.**  
  
**Do NOT build the final AI recommendation engine yet.**  
  
Phase 1 is strictly about:  
  
> SOURCE FILES → EXTRACTION → CLEANING → NORMALIZATION → VALIDATION → MASTER DATASET/DATABASE  
  
---  
  
# 1. FIRST: INSPECT THE EXISTING PROJECT  
  
Before writing code:  
  
1. Inspect the complete repository.  
2. Identify:  
  
   * frontend  
   * backend  
   * existing Supabase setup  
   * existing database migrations  
   * existing scripts  
   * package.json  
   * Python environment if present  
   * existing testing infrastructure  
   * existing data directories  
3. Do NOT unnecessarily modify existing Phase 2/3 healthcare functionality.  
4. Do NOT break existing authentication, RLS, doctor/patient modules, appointments infrastructure, or landing page.  
5. Determine the best location for the medicine-data pipeline.  
  
Prefer a structure similar to:  
  
```text  
medicine-data/  
│  
├── raw/  
│   ├── Jan_Aushadhi_Price.csv  
│   ├── NPPA_CEILING_PRICE.pdf  
│   ├── NPPA_RETAIL_PRICE.pdf  
│   └── PHARMA_SAHI_DAAM.pdf  
│  
├── intermediate/  
│   ├── jan_aushadhi_raw.csv  
│   ├── nppa_ceiling_raw.csv  
│   ├── nppa_retail_raw.csv  
│   └── pharma_sahi_daam_raw.csv  
│  
├── processed/  
│   ├── medicines.csv  
│   ├── ingredients.csv  
│   ├── medicine_sources.csv  
│   ├── medicine_prices.csv  
│   └── ...  
│  
├── reports/  
│   ├── ingestion_report.json  
│   ├── normalization_report.json  
│   ├── validation_report.json  
│   └── duplicate_report.csv  
│  
└── scripts/  
    ├── ingest_janaushadhi.py  
    ├── ingest_nppa_ceiling.py  
    ├── ingest_nppa_retail.py  
    ├── ingest_pharma_sahi_daam.py  
    ├── normalize_medicines.py  
    ├── validate_data.py  
    └── build_master_dataset.py  
```  
  
Adapt this to the existing repository rather than creating unnecessary duplicate architecture.  
  
---  
  
# 2. THE FOUR SOURCE FILES  
  
You have four source datasets.  
  
## SOURCE A — Jan Aushadhi CSV  
  
File:  
  
```text  
Jan_Aushadhi_Price.csv  
```  
  
This is the structured CSV catalogue.  
  
It contains fields such as:  
  
```text  
Sr No  
Drug Code  
Generic Name  
Unit Size  
MRP  
Group Name  
```  
  
The current file contains approximately:  
  
```text  
2,439 rows  
6 columns  
```  
  
There are no missing values in the supplied columns and no completely duplicated rows.  
  
However:  
  
* Generic Name is not unique.  
* Multiple rows can have similar generic descriptions.  
* Unit Size has many variants.  
* Some rows are not medicines.  
* The dataset contains medical/surgical consumables and devices.  
  
For example, the catalogue includes products such as:  
  
```text  
3-way stopcock with 10 cm extension line  
Abdominal Belt  
```  
  
Therefore DO NOT assume every row is a pharmaceutical medicine.  
  
### Requirements  
  
Extract and preserve:  
  
```text  
source  
drug_code  
source_serial_number  
raw_product_name  
raw_unit_size  
raw_mrp  
raw_group_name  
```  
  
Then normalize:  
  
```text  
product_name  
active_ingredients  
strengths  
dosage_form  
pack_size  
pack_unit  
product_category  
```  
  
Do not discard the original values.  
  
---  
  
# 3. SOURCE B — NPPA CEILING PRICE PDF  
  
File:  
  
```text  
NPPA_CEILING_PRICE.pdf  
```  
  
This is a 37-page document titled:  
  
```text  
All Drugs Ceiling Prices  
```  
  
Its table contains fields including:  
  
```text  
SL No  
NLEM Version  
Formulation  
Dosage & Strength  
SO Number  
SO Date  
Ceiling Price (Excluding Taxes)  
(Rs.) (Per Unit)  
```  
  
The document explicitly defines the ceiling price as a price per unit, excluding taxes.  
  
Examples include:  
  
```text  
Acetylsalicylic acid  
Tablet  
300 mg  
1549(E)  
26-Mar-2024  
₹0.28 / tablet  
```  
  
and combination formulations such as:  
  
```text  
Abacavir + Lamivudine  
60 mg + 30 mg  
```  
  
Therefore the parser MUST support:  
  
* single ingredients  
* multiple ingredients  
* multiple strengths  
* tablets  
* capsules  
* injections  
* liquids  
* creams  
* sprays  
* devices  
* combination packs  
* pack-based pricing  
* unit-based pricing  
* ML-based pricing  
* dose-based pricing  
  
### Important  
  
Do NOT interpret every price as:  
  
```text price per tablet  
```  
  
The source itself contains values such as:  
  
```text per tablet  
per capsule  
per ML  
per dose  
each pack  
each vial  
combi pack  
```  
  
Preserve the source unit exactly.  
  
Create normalized fields such as:  
  
```text  
ceiling_price  
ceiling_price_currency  
ceiling_price_basis  
ceiling_price_unit  
```  
  
Example:  
  
```json  
{  
  "price": 2.01,  
  "price_basis": "per_unit",  
  "price_unit": "tablet"  
}  
```  
  
Do not convert unless the conversion is mathematically and semantically valid.  
  
---  
  
# 4. SOURCE C — NPPA RETAIL PRICE INFORMATION  
  
File:  
  
```text  
NPPA_RETAIL_PRICE.pdf  
```  
  
This is the most important and most complex source.  
  
It is approximately 595 pages.  
  
Its table structure contains:  
  
```text  
S.No  
Medicines  
Formulations  
Manufacturer Name  
Marketing Company  
Units  
Retail Prices (Rs.)  
(Exclusive Local Taxes/GST)  
SO NO  
SO Date  
```  
  
The document explicitly identifies retail prices as excluding local taxes/GST.  
  
The records contain actual formulation/product information, including:  
  
* medicine/product name  
* formulation  
* composition  
* manufacturer  
* marketing company  
* units  
* retail price  
* SO number  
* SO date  
  
For example, the document contains detailed combination formulations such as:  
  
```text  
Glibenclamide + Metformin HCL  
```  
  
with individual ingredient strengths and manufacturer/marketing information.  
  
It also contains records such as Paracetamol drops with:  
  
```text  
Paracetamol - 100 mg  
manufacturer  
marketing company  
Drops  
retail price  
SO number  
SO date  
```  
  
### CRITICAL  
  
Do NOT flatten this source into only:  
  
```text  
medicine_name  
price  
```  
  
We need to preserve:  
  
```text  
raw_medicine_name  
raw_formulation  
raw_composition  
manufacturer  
marketing_company  
units  
retail_price  
price_basis  
SO_number  
SO_date  
```  
  
### Date warning  
  
The Retail Price document contains historical notifications/orders, including records dating back to 2013 and later.  
  
Therefore:  
  
**DO NOT call these automatically "current market prices".**  
  
They are source-notified retail price records associated with the stated SO date.  
  
Always preserve:  
  
```text  
source_date  
```  
  
and preferably:  
  
```text  
effective/source notification date  
```  
  
where the document supports it.  
  
---  
  
# 5. SOURCE D — PHARMA SAHI DAAM  
  
File:  
  
```text  
PHARMA_SAHI_DAAM.pdf  
```  
  
This document is approximately 62 pages and is image/table based.  
  
The document contains columns such as:  
  
```text  
S.No.  
Formulation  
Dosage Form & Strength  
Ceiling Price (Excluding Taxes)  
SO Number  
SO Date  
```  
  
The supplied document visually shows formulations, dosage forms/strengths, ceiling prices, SO numbers and SO dates.  
  
Examples include:  
  
```text  
ABACAVIR  
TABLET 300 MG  
₹48.59  
1547(E)  
26-Mar-2024  
```  
  
and:  
  
```text  
AMOXICILLIN  
CAPSULE 500 MG  
₹7.36  
1547(E)  
26-Mar-2024  
```  
  
### Important task  
  
Do NOT blindly import this as another independent medicine database.  
  
First determine:  
  
1. How much of it overlaps with `NPPA_CEILING_PRICE.pdf`.  
2. Whether records are exact duplicates.  
3. Whether it contains additional records.  
4. Whether it contains different SO versions/dates.  
5. Whether it provides a different representation of the same NPPA ceiling-price information.  
6. Whether it should be treated as:  
  
   * primary source,  
   * duplicate/reference source,  
   * historical source,  
   * validation source,  
   * or excluded from the master table while retained for provenance.  
  
Because the document is image-based, use an appropriate table/OCR extraction approach.  
  
**Do not silently discard it simply because the other NPPA ceiling PDF is easier to parse.**  
  
Generate an explicit overlap analysis.  
  
---  
  
# 6. DO NOT USE AN LLM AS THE PRIMARY PDF PARSER  
  
The extraction pipeline must be reproducible.  
  
Preferred order:  
  
```text  
Native PDF text/table extraction  
        ↓  
Structured parser  
        ↓  
Regex / deterministic cleaning  
        ↓  
OCR only where required  
        ↓  
Validation  
        ↓  
Manual-review queue for ambiguous rows  
```  
  
Do not use an LLM to hallucinate missing values.  
  
If an LLM-assisted normalization step is genuinely useful, it must:  
  
* receive the original source text  
* preserve source values  
* produce structured output  
* have confidence/status  
* never overwrite raw source data  
* flag uncertain records  
  
---  
  
# 7. RAW DATA MUST ALWAYS BE PRESERVED  
  
For every source record, preserve the original/raw values.  
  
Never perform destructive cleaning.  
  
For example:  
  
```text  
raw_formulation  
normalized_formulation  
```  
  
both need to exist.  
  
Likewise:  
  
```text  
raw_medicine_name  
normalized_medicine_name  
```  
  
and:  
  
```text  
raw_strength  
normalized_strength  
```  
  
This is essential for auditing and debugging.  
  
---  
  
# 8. MEDICINE NORMALIZATION  
  
Build a normalization pipeline for:  
  
## 8.1 Medicine names  
  
Normalize:  
  
```text  
case  
whitespace  
punctuation  
hyphens  
line breaks  
OCR artifacts  
common spelling variations  
```  
  
Example:  
  
```text  
Paracetamo l  
PARACETAMOL  
Paracetamol  
paracetamol  
```  
  
should map to a canonical representation where appropriate.  
  
But:  
  
**DO NOT merge different medicines merely because their names look similar.**  
  
---  
  
# 9. ACTIVE INGREDIENT NORMALIZATION  
  
This is one of the most important parts.  
  
Extract individual active ingredients.  
  
For example:  
  
```text  
Amoxicillin + Clavulanic Acid  
```  
  
must become something like:  
  
```json  
[  
  {  
    "ingredient": "amoxicillin",  
    "strength": 500,  
    "unit": "mg"  
  },  
  {  
    "ingredient": "clavulanic acid",  
    "strength": 125,  
    "unit": "mg"  
  }  
]  
```  
  
Do not store only:  
  
```text  
"Amoxicillin + Clavulanic Acid 500/125 mg"  
```  
  
because later matching requires individual components.  
  
---  
  
# 10. COMBINATION MEDICINES  
  
Support:  
  
```text  
A + B  
A + B + C  
```  
  
and formulations where the source gives equivalent strengths.  
  
For example, the Retail Price PDF can contain formulations where one ingredient is described as an equivalent amount.  
  
Preserve both:  
  
```text  
raw composition  
```  
  
and:  
  
```text  
normalized ingredient components  
```  
  
Do not lose equivalence wording.  
  
If an ingredient relationship cannot be safely normalized, flag it for review rather than guessing.  
  
---  
  
# 11. STRENGTH NORMALIZATION  
  
Support:  
  
```text  
mg  
g  
mcg  
µg  
IU  
%  
mg/ml  
mg/5ml  
mg per dose  
mg per tablet  
etc.  
```  
  
Normalize units where mathematically safe:  
  
```text  
1000 mg → 1 g  
```  
  
but preserve:  
  
```text  
raw_strength = "1000 mg"  
normalized_strength = 1  
normalized_unit = "g"  
```  
  
Do not convert fundamentally different bases incorrectly.  
  
For example:  
  
```text  
5 mg/5 ml  
```  
  
must not simply become:  
  
```text  
1 mg  
```  
  
without preserving the concentration context.  
  
---  
  
# 12. DOSAGE FORM NORMALIZATION  
  
Create a controlled vocabulary, but preserve raw values.  
  
Possible normalized values:  
  
```text  
tablet  
capsule  
injection  
oral_liquid  
syrup  
suspension  
cream  
ointment  
gel  
lotion  
drops  
eye_drops  
ear_drops  
nasal_spray  
inhaler  
powder_for_injection  
suppository  
patch  
device  
consumable  
other  
```  
  
Do not force a product into a pharmaceutical dosage form if it is actually a device or consumable.  
  
---  
  
# 13. IMPORTANT: MEDICINE VS NON-MEDICINE  
  
The Jan Aushadhi CSV contains non-pharmaceutical products.  
  
Create:  
  
```text  
product_category  
```  
  
with at least:  
  
```text  
medicine  
medical_device  
surgical_consumable  
other  
unknown  
```  
  
Do NOT delete non-medicinal products.  
  
Classify them.  
  
They may be useful later.  
  
---  
  
# 14. PACK SIZE AND UNITS  
  
Normalize pack information separately from dosage strength.  
  
For example:  
  
```text  
15's  
10's Tablets  
30's Bottle  
500 ml  
1 Vial  
1 Tablet  
```  
  
should not be confused with medicine strength.  
  
Create:  
  
```text  
pack_quantity  
pack_unit  
pack_description  
```  
  
Examples:  
  
```text  
15's  
```  
  
becomes:  
  
```text  
pack_quantity = 15  
pack_unit = tablet  
```  
  
where the source supports that interpretation.  
  
For:  
  
```text  
500 ml  
```  
  
use:  
  
```text  
pack_quantity = 500  
pack_unit = ml  
```  
  
Do not infer pack size where the source doesn't provide enough information.  
  
---  
  
# 15. PRICE MODEL  
  
Do NOT have only:  
  
```text  
price  
```  
  
because the sources contain different types of prices.  
  
Create:  
  
```text  
price  
price_type  
price_basis  
price_unit  
currency  
tax_status  
```  
  
Possible:  
  
```text  
price_type:  
    jan_aushadhi_mrp  
    nppa_ceiling_price  
    nppa_retail_price  
```  
  
Examples:  
  
```text  
₹15.47  
Jan Aushadhi  
MRP  
15 tablets  
```  
  
versus:  
  
```text  
₹2.01  
NPPA  
ceiling price  
per tablet  
excluding taxes  
```  
  
versus:  
  
```text  
₹X  
NPPA  
notified retail price  
specified units  
excluding local taxes/GST  
```  
  
**Never compare prices directly unless their units/bases have first been normalized.**  
  
---  
  
# 16. SOURCE PROVENANCE  
  
Every record must be traceable to its source.  
  
Create source metadata such as:  
  
```text  
source_id  
source_name  
source_type  
source_file  
source_page  
source_row  
source_order_number  
source_date  
extraction_timestamp  
```  
  
For example:  
  
```json  
{  
  "source_name": "NPPA Retail Price Information",  
  "source_file": "NPPA_RETAIL_PRICE.pdf",  
  "source_page": 2,  
  "source_row": 13,  
  "source_order_number": "3389(E)",  
  "source_date": "05-Nov-2013"  
}  
```  
  
This is mandatory.  
  
If someone later asks:  
  
> "Where did this medicine price come from?"  
  
we must be able to answer:  
  
> "NPPA Retail Price Information, page X, row Y, SO Z."  
  
---  
  
# 17. DATABASE DESIGN  
  
Do NOT force everything into one giant `medicines` table.  
  
Think carefully about normalization.  
  
A recommended architecture is:  
  
## medicines  
  
```text  
id  
canonical_name  
normalized_name  
dosage_form  
product_category  
created_at  
updated_at  
```  
  
## medicine_ingredients  
  
```text  
id  
medicine_id  
ingredient_name  
normalized_ingredient_name  
strength_value  
strength_unit  
strength_basis  
component_order  
raw_ingredient_text  
```  
  
This supports:  
  
```text  
Paracetamol  
  
and  
  
Paracetamol + Caffeine  
```  
  
without corrupting the model.  
  
## medicine_products  
  
```text  
id  
medicine_id  
source_id  
brand_name  
raw_product_name  
manufacturer  
marketing_company  
pack_quantity  
pack_unit  
raw_pack_description  
```  
  
## medicine_prices  
  
```text  
id  
product_id  
price  
currency  
price_type  
price_basis  
price_unit  
tax_status  
source_date  
source_order_number  
```  
  
## data_sources  
  
```text  
id  
source_name  
source_file  
source_type  
document_date  
description  
```  
  
## source_records  
  
```text  
id  
source_id  
source_page  
source_row  
raw_record  
extraction_status  
normalization_status  
validation_status  
confidence  
```  
  
You may modify this schema if your reasoning shows a better normalized design.  
  
**Do not follow this schema blindly. Explain any changes and why they are superior.**  
  
---  
  
# 18. SOURCE-SPECIFIC RELATIONSHIPS  
  
A medicine can have:  
  
```text  
multiple sources  
multiple manufacturers  
multiple marketing companies  
multiple historical prices  
multiple formulations  
multiple pack sizes  
multiple SO notifications  
```  
  
Do not collapse these into one record.  
  
For example:  
  
```text  
Paracetamol 650 mg  
    │  
    ├── Jan Aushadhi product  
    │  
    ├── NPPA ceiling reference  
    │  
    ├── NPPA retail product A  
    │  
    ├── NPPA retail product B  
    │  
    └── historical price records  
```  
  
This structure is required for future price comparison.  
  
---  
  
# 19. HISTORICAL DATA  
  
Do not delete old records just because they are old.  
  
The NPPA Retail Price PDF contains historical notifications.  
  
We need historical provenance because:  
  
* a price can change  
* an SO can supersede another SO  
* manufacturer/product information can change  
* future refreshes may add newer records  
  
Therefore preserve all source records unless there is a demonstrated duplicate.  
  
Create logic to identify:  
  
```text  
exact_duplicate  
probable_duplicate  
historical_record  
latest_record  
conflicting_record  
```  
  
Do not automatically delete historical data.  
  
---  
  
# 20. DUPLICATE DETECTION  
  
Implement multiple levels.  
  
## Level 1 — Exact duplicate  
  
Same:  
  
```text  
source  
raw fields  
```  
  
## Level 2 — Normalized duplicate  
  
Same:  
  
```text  
normalized formulation  
normalized ingredients  
strength  
dosage form  
manufacturer  
marketing company  
pack  
price  
SO number  
SO date  
```  
  
## Level 3 — Same medicine, different product  
  
For example:  
  
```text  
same active ingredients  
same strength  
same dosage form  
different manufacturer  
```  
  
These are NOT duplicates.  
  
They are different products.  
  
## Level 4 — Same formulation, different historical price  
  
These must be retained as historical records.  
  
Generate a duplicate/conflict report.  
  
---  
  
# 21. PHARMA SAHI DAAM OVERLAP ANALYSIS  
  
This must be an explicit deliverable.  
  
Compare:  
  
```text  
PHARMA_SAHI_DAAM.pdf  
```  
  
against:  
  
```text  
NPPA_CEILING_PRICE.pdf  
```  
  
Compare using:  
  
```text  
normalized formulation  
dosage form  
strength  
SO number  
SO date  
price  
price unit  
```  
  
Generate statistics:  
  
```text  
total records extracted from Pharma Sahi Daam  
total records extracted from Ceiling PDF  
exact overlaps  
near overlaps  
records only in Pharma Sahi Daam  
records only in Ceiling PDF  
conflicting prices  
conflicting SO numbers  
```  
  
Then make a recommendation:  
  
```text  
KEEP AS PRIMARY  
KEEP AS SECONDARY VALIDATION SOURCE  
KEEP AS HISTORICAL SOURCE  
DO NOT LOAD INTO MASTER MEDICINE TABLE  
```  
  
But do not make this decision until you have actually compared the datasets.  
  
---  
  
# 22. EXTRACTION QUALITY  
  
Because the documents have different structures:  
  
### Jan Aushadhi  
  
Structured CSV.  
  
Use pandas or equivalent.  
  
### NPPA Ceiling  
  
Text/table PDF.  
  
Use a deterministic PDF parser.  
  
### NPPA Retail  
  
Large 595-page structured table PDF.  
  
Use a scalable parser.  
  
Do NOT manually hard-code individual pages.  
  
### Pharma Sahi Daam  
  
Image/table PDF.  
  
Use OCR/table extraction where necessary.  
  
The pipeline must process all pages automatically.  
  
---  
  
# 23. OCR QUALITY CONTROL  
  
For OCR-derived records:  
  
Create:  
  
```text  
ocr_confidence  
```  
  
or an equivalent quality indicator.  
  
Detect suspicious OCR:  
  
```text  
mg → mg  
mcg → mca  
O → 0  
l → 1  
Cl → C1  
```  
  
Do not silently correct uncertain OCR.  
  
Generate a review file:  
  
```text  
ocr_review_required.csv  
```  
  
containing:  
  
```text  
source  
page  
row  
raw_text  
parsed_text  
reason  
```  
  
---  
  
# 24. NORMALIZATION MUST BE DETERMINISTIC  
  
Build reusable functions such as:  
  
```python  
normalize_name()  
normalize_ingredient()  
normalize_strength()  
normalize_unit()  
normalize_dosage_form()  
normalize_pack_size()  
normalize_company_name()  
parse_price()  
parse_so_number()  
parse_so_date()  
```  
  
These must have unit tests.  
  
Do not bury normalization logic inside one enormous script.  
  
---  
  
# 25. COMPANY NAME NORMALIZATION  
  
The Retail Price PDF contains company names split across PDF lines.  
  
For example, the parsed text may break:  
  
```text  
Glenmark P  
harmaceuticals ltd.  
```  
  
into multiple lines.  
  
The extractor must reconstruct the actual company name where possible.  
  
But preserve:  
  
```text  
raw_manufacturer  
normalized_manufacturer  
```  
  
Do not aggressively merge different companies.  
  
---  
  
# 26. FORMULATION NORMALIZATION  
  
The same medicine can appear as:  
  
```text  
Tablet  
TABLET  
tablets  
Tablet IP  
TABLET 650 MG  
```  
  
Do not use naive string equality.  
  
Build structured representation:  
  
```text  
ingredient set  
strength set  
dosage form  
release type  
route where available  
```  
  
For example:  
  
```text  
Paracetamol  
650 mg  
Tablet  
```  
  
should become a canonical representation.  
  
---  
  
# 27. RELEASE CHARACTERISTICS  
  
Pay attention to:  
  
```text  
SR  
ER  
CR  
MR  
XR  
extended release  
sustained release  
modified release  
enteric coated  
```  
  
These are clinically relevant.  
  
Do NOT treat:  
  
```text  
Metformin 500 mg tablet  
```  
  
and:  
  
```text  
Metformin 500 mg sustained-release tablet  
```  
  
as automatically equivalent.  
  
Preserve:  
  
```text  
release_type  
```  
  
and include it in matching.  
  
---  
  
# 28. COMBINATION MATCHING  
  
The matching system must eventually distinguish:  
  
```text  
Paracetamol 650 mg  
```  
  
from:  
  
```text  
Paracetamol 650 mg + Caffeine 50 mg  
```  
  
They are NOT equivalent.  
  
Likewise:  
  
```text  
Amoxicillin 500 mg  
```  
  
must not match:  
  
```text  
Amoxicillin 500 mg + Clavulanic Acid 125 mg  
```  
  
unless a future explicitly defined matching rule says otherwise.  
  
Phase 1 must preserve the data required for this distinction.  
  
---  
  
# 29. DO NOT BUILD MEDICAL RECOMMENDATION LOGIC YET  
  
This phase must NOT make clinical decisions.  
  
Do not implement:  
  
```text  
"this medicine is safer"  
"take this instead"  
"this medicine is equivalent"  
"doctor prescribed X therefore recommend Y"  
```  
  
The database should only establish:  
  
```text  
same/related normalized formulation data  
source price information  
source provenance  
```  
  
Clinical substitution rules belong to a later safety-reviewed phase.  
  
---  
  
# 30. DATA VALIDATION  
  
Build comprehensive validation checks.  
  
At minimum:  
  
### Structural  
  
```text  
required columns exist  
expected files exist  
all pages processed  
no unexplained extraction gaps  
```  
  
### Numeric  
  
```text  
price >= 0  
strength >= 0 where applicable  
pack quantity > 0 where applicable  
```  
  
### Dates  
  
```text  
SO dates parse correctly  
no impossible dates  
```  
  
### Source  
  
```text  
source exists  
source page exists  
source row exists where applicable  
```  
  
### Medicine  
  
```text  
dosage form valid  
ingredient records have valid relationships  
combination medicines preserve all components  
```  
  
### Price  
  
```text  
price type valid  
price basis valid  
tax status preserved  
unit preserved  
```  
  
---  
  
# 31. DATA QUALITY REPORT  
  
Generate a detailed report containing:  
  
```text  
source  
pages/rows processed  
records extracted  
records accepted  
records rejected  
records requiring review  
duplicates  
missing values  
OCR issues  
normalization issues  
price parsing issues  
date parsing issues  
company parsing issues  
```  
  
Example:  
  
```json  
{  
  "source": "NPPA_RETAIL_PRICE.pdf",  
  "pages": 595,  
  "records_extracted": 1234,  
  "records_accepted": 1200,  
  "records_review": 34,  
  "records_rejected": 0  
}  
```  
  
Do not invent numbers.  
  
Use actual results.  
  
---  
  
# 32. MASTER DATASET  
  
At the end, produce a clean master dataset.  
  
Prefer separate normalized files/tables rather than one enormous denormalized CSV.  
  
At minimum:  
  
```text  
medicines  
medicine_ingredients  
medicine_products  
medicine_prices  
data_sources  
source_records  
```  
  
Also produce a convenient denormalized view:  
  
```text  
medicine_master_view  
```  
  
for later search/API development.  
  
---  
  
# 33. SEARCH-READY REPRESENTATION  
  
Create normalized search fields such as:  
  
```text  
search_name  
search_ingredients  
search_formulation  
search_strength  
search_dosage_form  
```  
  
Potentially create:  
  
```text  
canonical_key  
```  
  
for deterministic matching.  
  
Example:  
  
```text  
paracetamol|650|mg|tablet  
```  
  
For combinations:  
  
```text  
amoxicillin|500|mg + clavulanic acid|125|mg|tablet  
```  
  
But be careful with ordering and equivalent formulations.  
  
For combination medicines, canonicalization must sort or otherwise consistently represent components without losing their individual strengths.  
  
---  
  
# 34. FUTURE MATCHING REQUIREMENTS  
  
The resulting Phase 1 database must make it possible for Phase 2 to answer:  
  
```text  
What is Paracetamol 650 mg?  
```  
  
```text  
Which Jan Aushadhi products contain Paracetamol 650 mg?  
```  
  
```text  
Which NPPA retail records contain Paracetamol 650 mg?  
```  
  
```text  
What is the NPPA ceiling-price reference for Paracetamol 650 mg?  
```  
  
```text  
Which manufacturers have products with the same composition?  
```  
  
```text  
What is the source/order/date of each price?  
```  
  
```text  
Are two products actually compositionally comparable?  
```  
  
Do not implement the final recommendation engine yet, but design Phase 1 so these queries are possible without re-parsing the PDFs.  
  
---  
  
# 35. TEST CASES  
  
Create tests around at least these medicines/formulations:  
  
```text  
Paracetamol 650 mg tablet  
  
Paracetamol 500 mg tablet  
  
Amoxicillin 500 mg  
  
Amoxicillin + Clavulanic Acid  
  
Azithromycin 500 mg  
  
Cetirizine 10 mg  
  
Pantoprazole 40 mg  
  
Metformin 500 mg  
  
Metformin SR 500 mg  
  
Combination medicines  
  
Syrups  
  
Injections  
  
Creams  
  
Drops  
```  
  
Also test non-medicinal Jan Aushadhi products:  
  
```text  
3-way stopcock  
Abdominal Belt  
```  
  
These must not accidentally become pharmaceutical medicines.  
  
---  
  
# 36. IMPORTANT PARACETAMOL TEST  
  
Use this as one of the end-to-end validation examples.  
  
Search:  
  
```text  
Paracetamol 650 mg  
```  
  
The system should be able to identify:  
  
```text  
ingredient = Paracetamol  
strength = 650 mg  
form = Tablet  
```  
  
The NPPA ceiling-price source contains a Paracetamol 650 mg tablet entry; retain its source SO number, date, price and price basis.  
  
Then check whether the same normalized formulation exists in:  
  
```text  
Jan Aushadhi  
NPPA Retail Price  
Pharma Sahi Daam  
```  
  
Do NOT fabricate a result if the source does not contain one.  
  
---  
  
# 37. DATABASE / SUPABASE INTEGRATION  
  
First determine whether Phase 1 data should:  
  
A. live entirely as versioned data files initially,  
  
or  
  
B. be loaded into Supabase/PostgreSQL immediately.  
  
Use your architectural judgment.  
  
For this project, I prefer:  
  
```text  
Raw source files  
        ↓  
Reproducible ETL  
        ↓  
Processed normalized datasets  
        ↓  
Validation  
        ↓  
Supabase/PostgreSQL import  
```  
  
The processed dataset should always be reproducible from the raw files.  
  
Do NOT manually edit database rows to fix extraction problems.  
  
Fix the pipeline instead.  
  
---  
  
# 38. MIGRATION SAFETY  
  
If adding database tables:  
  
* create a new migration  
* do not edit applied Phase 2 migrations  
* preserve existing RLS architecture  
* do not weaken RLS  
* do not expose raw source data unnecessarily to frontend users  
* use server-side ingestion/import where appropriate  
  
Medicine source data can initially be read-only from the application.  
  
---  
  
# 39. VERSIONING  
  
Design for future source updates.  
  
We will eventually receive:  
  
```text  
Jan Aushadhi 2027 CSV  
NPPA 2027 price notification  
new Retail Price PDF  
new Pharma Sahi Daam dataset  
```  
  
The pipeline must be able to ingest new versions without destroying historical data.  
  
Include:  
  
```text  
dataset_version  
source_file_hash  
ingested_at  
```  
  
where useful.  
  
---  
  
# 40. SOURCE FILE HASHING  
  
For reproducibility, calculate SHA-256 hashes for the raw source files.  
  
Example:  
  
```text  
source_file  
sha256  
file_size  
ingested_at  
```  
  
This allows us to know exactly which source version generated the database.  
  
---  
  
# 41. NO WEB/TAVILY YET  
  
Do NOT make Tavily or web search a dependency of Phase 1.  
  
The purpose of this phase is to establish a trustworthy baseline from the supplied official/source datasets.  
  
Later we may use Tavily for:  
  
```text  
fresh web-listed prices  
availability  
pharmacy information  
additional product discovery  
```  
  
but those should be an enrichment layer, not a replacement for the source-grounded database.  
  
---  
  
# 42. DO NOT OVERWRITE SOURCE DATA  
  
Never modify:  
  
```text  
Jan_Aushadhi_Price.csv  
NPPA_CEILING_PRICE.pdf  
NPPA_RETAIL_PRICE.pdf  
PHARMA_SAHI_DAAM.pdf  
```  
  
Treat them as immutable raw sources.  
  
---  
  
# 43. PERFORMANCE  
  
The 595-page NPPA Retail PDF is large.  
  
Design the extraction pipeline so that:  
  
* processing is page-aware  
* intermediate output can be checkpointed  
* a failed page doesn't destroy the entire run  
* processing can resume  
* extraction doesn't require loading the entire PDF into memory unnecessarily  
* logs identify the page being processed  
  
If extraction is expensive, implement:  
  
```text  
checkpoint  
resume  
```  
  
support.  
  
---  
  
# 44. LOGGING  
  
Provide useful logs:  
  
```text  
[1/595] Processing NPPA retail page...  
[2/595] Processing...  
...  
```  
  
At the end:  
  
```text  
Extraction complete  
Records extracted: X  
Records requiring review: Y  
Duplicates: Z  
```  
  
Do not flood logs with every normal record.  
  
---  
  
# 45. COMMANDS  
  
Provide clean commands such as:  
  
```bash  
npm run medicine:ingest  
npm run medicine:normalize  
npm run medicine:validate  
npm run medicine:build  
npm run medicine:test  
```  
  
or equivalent Python commands if that fits the existing architecture better.  
  
Prefer a single reproducible command:  
  
```bash  
npm run medicine:pipeline  
```  
  
that performs:  
  
```text  
ingestion  
→ normalization  
→ validation  
→ report generation  
→ processed dataset creation  
```  
  
Do not make this destructive.  
  
---  
  
# 46. FINAL REPORT  
  
At completion, provide a detailed report containing:  
  
## Source A  
  
```text  
Jan Aushadhi:  
rows found  
rows processed  
unique products  
duplicate analysis  
categories  
medicine/non-medicine counts  
```  
  
## Source B  
  
```text  
NPPA Ceiling:  
pages processed  
records extracted  
records validated  
price units  
SO dates  
```  
  
## Source C  
  
```text  
NPPA Retail:  
pages processed  
records extracted  
manufacturers  
marketing companies  
historical dates  
price records  
records requiring review  
```  
  
## Source D  
  
```text  
Pharma Sahi Daam:  
pages processed  
records extracted  
OCR quality  
overlap with Ceiling PDF  
unique records  
conflicts  
```  
  
## Combined  
  
```text  
unique canonical medicines  
unique ingredients  
unique formulations  
unique products  
unique price records  
source overlaps  
unresolved records  
```  
  
---  
  
# 47. QUALITY GATES  
  
Phase 1 is NOT complete merely because the scripts ran.  
  
It is complete only if:  
  
### Gate 1  
  
All four sources have been processed.  
  
### Gate 2  
  
Every extracted record has source provenance.  
  
### Gate 3  
  
Raw source values are preserved.  
  
### Gate 4  
  
Medicine names/formulations are normalized.  
  
### Gate 5  
  
Multi-ingredient medicines are represented structurally.  
  
### Gate 6  
  
Dosage forms and strengths are normalized.  
  
### Gate 7  
  
Price types and price units are distinguished.  
  
### Gate 8  
  
Historical records are preserved.  
  
### Gate 9  
  
Pharma Sahi Daam overlap has been quantified.  
  
### Gate 10  
  
Validation tests pass.  
  
### Gate 11  
  
The complete pipeline is reproducible from the raw files.  
  
### Gate 12  
  
No unsupported medical equivalence assumptions have been introduced.  
  
---  
  
# 48. IMPORTANT: USE YOUR REASONING BEFORE CODING  
  
Before implementation, produce an internal/visible architecture plan covering:  
  
1. source characteristics  
2. extraction strategy for each source  
3. normalization strategy  
4. database schema  
5. duplicate strategy  
6. historical-record strategy  
7. provenance strategy  
8. price model  
9. combination-medicine model  
10. Pharma Sahi Daam overlap strategy  
11. validation strategy  
12. test strategy  
  
If you identify a better design than the one specified above, **use your judgment and explain why**.  
  
Do not blindly follow my proposed schema if your analysis shows a normalization or provenance problem.  
  
---  
  
# 49. WHAT NOT TO DO  
  
Do NOT:  
  
* scrape NPPA  
* call Tavily  
* depend on external APIs  
* build the medicine recommendation UI  
* let an LLM invent medicine compositions  
* infer pharmaceutical equivalence from name similarity  
* delete historical price records  
* overwrite raw source data  
* silently discard OCR failures  
* silently discard unmatched records  
* treat every Jan Aushadhi item as a medicine  
* treat every price as per-tablet  
* call historical NPPA prices "today's price"  
* mix ceiling price and retail price  
* mix MRP and ceiling price  
* compare prices without normalizing their units/basis  
* modify existing Phase 2 migrations  
* weaken existing RLS  
* make clinical substitution decisions  
  
---  
  
# 50. DEFINITION OF DONE  
  
At the end of Phase 1, I should have:  
  
```text  
                    RAW SOURCES  
                         │  
        ┌────────────────┼────────────────┐  
        │                │                │  
   Jan Aushadhi     NPPA Ceiling     NPPA Retail  
        │                │                │  
        └────────────────┼────────────────┘  
                         │  
                  Pharma Sahi Daam  
                         │  
                         ↓  
                 EXTRACTION LAYER  
                         ↓  
                 NORMALIZATION  
                         ↓  
              DUPLICATE / CONFLICT  
                    RESOLUTION  
                         ↓  
                   VALIDATION  
                         ↓  
             ┌─────────────────────┐  
             │  MASTER DATA MODEL  │  
             ├─────────────────────┤  
             │ medicines           │  
             │ ingredients         │  
             │ products            │  
             │ prices              │  
             │ sources             │  
             │ source_records      │  
             └─────────────────────┘  
                         ↓  
                 SEARCH-READY DATA  
```  
  
The output must be ready for **Phase 2: Medicine Matching & Affordable Alternative Engine**.  
  
Do not proceed into Phase 2 unless Phase 1 quality gates pass.  
  
At the end, report:  
  
1. exactly what was implemented  
2. exact files created/modified  
3. exact source statistics  
4. exact extraction statistics  
5. normalization statistics  
6. duplicate/conflict statistics  
7. unresolved/review records  
8. final database/schema  
9. tests performed  
10. tests passed/failed  
11. commands to reproduce the pipeline  
12. known limitations  
13. recommended next step  
  
**Most importantly: do not claim success based on code existence. Actually execute the pipeline against all four supplied source files and report measured results.**  
 #[[file:c:\Users\anshu\OneDrive\Documents\GitHub\medix-healthcare\PHARMA_SAHI_DAAM.pdf]] #[[file:c:\Users\anshu\OneDrive\Documents\GitHub\medix-healthcare\Jan_Aushadhi_Price.csv]] #[[file:c:\Users\anshu\OneDrive\Documents\GitHub\medix-healthcare\NPPA_CEILING_PRICE.pdf]] #[[file:c:\Users\anshu\OneDrive\Documents\GitHub\medix-healthcare\NPPA_RETAIL_PRICE.pdf]]