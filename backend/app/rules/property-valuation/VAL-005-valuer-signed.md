---
id: VAL-005
title: The valuer is named, licensed and has signed
bucket: code
severity: critical
section: sign_off
applies_to: [property_valuation]
when:
  or:
    - absent: $.fields.valuer.name
    - absent: $.fields.valuer.licence_number
    - absent: $.fields.valuer.signed_date
wording: The valuer's name, licence number or signature date is missing.
---
* **Trigger:** any of the valuer's name, licence number or signed date is empty.
