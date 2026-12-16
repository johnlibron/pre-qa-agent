---
id: VAL-015
title: Site photos were taken on the inspection date
bucket: code
severity: critical
section: inspection
applies_to: [property_valuation]
requires: [photos]
when:
  any:
    - $.photos
    - and:
        - present: "@.date_stamp"
        - ne: ["@.date_stamp", $.fields.inspection_date]
wording: A site photo's date stamp is not the inspection date, so it may not show the property as inspected.
---
* **Trigger:** any photo whose date stamp, read from the image by OCR, differs from the inspection date.
* An old photo (a previous inspection, a listing, a street-view capture) can hide damage or works done since.
* A photo whose stamp can't be read is not flagged here; the card lists what OCR read from each photo.
