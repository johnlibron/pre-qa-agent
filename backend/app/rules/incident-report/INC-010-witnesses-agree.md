---
id: INC-010
title: Witness statements agree with the narrative
bucket: llm
severity: warning
section: what_happened
applies_to: [incident_report]
requires: [witness_statements]
offline:
  flag_when:
    and:
      - contains_any: [$.sections.what_happened, [morning, a.m.]]
      - contains_any: [$.attachments.witness_statements, [afternoon, p.m., after lunch]]
  evidence:
    regex: [$.sections.what_happened, "([^.]*(?:morning|a\\.m\\.)[^.]*\\.)"]
wording: The witness statements describe the incident differently from the narrative.
---
* **Needs:** the witness statements attachment.
* **Flag when:** a witness gives a different time, place or sequence of events from the narrative.
