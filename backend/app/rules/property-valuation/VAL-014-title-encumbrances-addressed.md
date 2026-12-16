---
id: VAL-014
title: Easements and other encumbrances on the title are addressed
bucket: llm
severity: warning
section: property_details
applies_to: [property_valuation]
requires: [title_search]
offline:
  flag_when:
    and:
      - contains_any: [$.attachments.title_search, [easement, covenant, caveat, right of way]]
      - not:
          contains_any: [$.sections.property_details, [easement, covenant, caveat, right of way]]
      - not:
          contains_any: [$.sections.risks, [easement, covenant, caveat, right of way]]
  evidence:
    regex: [$.attachments.title_search, "([^\\n]*(?:easement|covenant|caveat|right of way)[^\\n]*)"]
wording: The title search records an easement or other encumbrance that the report never mentions.
---
* **Needs:** the title search attachment.
* **How to check:** list the encumbrances on the title search (easements, covenants, caveats, rights of way) and look for each in the property details and risks.
* **Flag when:** an encumbrance on the title isn't mentioned anywhere in the report.
