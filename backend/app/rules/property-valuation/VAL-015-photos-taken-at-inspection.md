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
          - contains_any: [$.text, [taken at the previous inspection, taken at an earlier inspection,
                                    camera's date was wrong, camera's clock was wrong, date stamp is wrong]]
          - ask:
              text: $.text
              passages: true
              question: Does the report explain why a site photo was taken on a different date from the inspection?
              statement: The report explains that a photo was taken on a different date from the inspection.
              phrases: [days after the inspection, days before the inspection, weeks after the inspection,
                        weeks before the inspection, photo is from an earlier inspection, clock was set to the wrong]
wording: A site photo's date stamp is not the inspection date, so it may not show the property as inspected.
---
* **Trigger:** any photo whose date stamp, read from the image by OCR, differs from the inspection date, unless the report explains why.
* An old photo (a previous inspection, a listing, a street-view capture) can hide damage or works done since.
* **Cleared by a written explanation.** Code finds the mismatched photo; the text classifier then reads the whole report, a paragraph at a time, for an explanation, for example "the rear photo was taken two days after the inspection, once the weather cleared" or "the camera's clock was set to the wrong year". A few plain phrases ("taken at the previous inspection", "the camera's date was wrong") always count, without asking the classifier. Only when there is no explanation does the rule flag. When the classifier cleared it, the card quotes the passage it accepted.
* A photo whose stamp can't be read is not flagged here; the card lists what OCR read from each photo.
