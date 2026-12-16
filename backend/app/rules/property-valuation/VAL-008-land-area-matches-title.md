---
id: VAL-008
title: The land area matches the title search
bucket: llm
severity: critical
section: property_details
applies_to: [property_valuation]
requires: [title_search]
value_check:
  label: Land area (sqm)
  path: $.fields.land_area_sqm
  tolerance: 1
offline:
  values:
    Land area (sqm):
      regex: [$.attachments.title_search, "area:?\\s*([\\d,]+(?:\\.\\d+)?)\\s*(?:sqm|m2|square metres)"]
wording: The land area in the report doesn't match the title search.
---
* **Needs:** the title search attachment.
* **How to check:** find the land area on the title search and record it, in square metres, with the label "Land area (sqm)".
* Code compares that figure with the land area in the report, to within one square metre: the model only reads it.
