---
id: VAL-015
title: Site photos were taken on the inspection date
bucket: text
severity: critical
section: inspection
applies_to: [property_valuation]
requires: [photos]
when:
  and:
    - any:
        - $.photos
        - and:
            - present: "@.date_stamp"
            - ne: ["@.date_stamp", $.fields.inspection_date]
    - not:
        or:
          - contains_any: [$.text, [taken at the previous inspection, taken at an earlier inspection, camera's date,
                                    camera's clock, date stamp is wrong]]
          - ask:
              text: $.text
              passages: true
              question: Does the report explain why a site photo was taken on a different date from the inspection?
              statement: The report explains that a photo was taken on a different date from the inspection.
              phrases: [photo was taken on, photos were taken on, photo was taken after, photo was taken before,
                        taken after the inspection, taken before the inspection, from the previous inspection]
wording: A site photo's date stamp is not the inspection date, so it may not show the property as inspected.
---
* **Trigger:** any photo whose date stamp, read from the image by OCR, differs from the inspection date, unless the report explains why.
* An old photo (a previous inspection, a listing, a street-view capture) can hide damage or works done since.
* **Cleared by a written explanation.** Code finds the mismatched photo; the text classifier then reads the whole report, a paragraph at a time, for an explanation (and a few plain phrases always count) (for example "the garage photo was taken at the previous inspection; the damp staining was unchanged on the day", or "the camera's date was wrong"). Only when there is none does the rule flag. The card quotes the passage that cleared it.
* A photo whose stamp can't be read is not flagged here; the card lists what OCR read from each photo.
