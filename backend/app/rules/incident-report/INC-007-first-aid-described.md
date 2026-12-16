---
id: INC-007
title: Injuries describe the first aid or treatment given
bucket: text
severity: warning
section: immediate_response
applies_to: [incident_report]
when:
  and:
    - eq: [$.fields.injury, true]
    - not:
        ask:
          text: $.sections.immediate_response
          question: Does the response describe first aid or medical treatment?
          statement: The text describes first aid or medical treatment given to an injured person.
          phrases: [first aid, medical, hospital, doctor, ambulance, treated, clinic, paramedic]
wording: Someone was injured, but the response doesn't describe any first aid or treatment.
---
* **Trigger:** an injury is recorded.
* **Flag when:** the immediate response doesn't say what first aid or treatment was given.
