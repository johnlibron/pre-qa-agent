---
id: EXP-008
title: The summary states a business purpose
bucket: text
severity: warning
section: summary
applies_to: [expense_claim]
when:
  not:
    ask:
      text: $.sections.summary
      question: Does the summary state a business purpose for the trip?
      statement: The text states the business purpose of the trip, such as a client meeting, conference, training or site visit.
      phrases: [client, customer, conference, meeting, training, site visit, workshop, audit, supplier]
wording: The summary doesn't say what the trip was for.
---
* **Flag when:** the summary doesn't name a business purpose (a client, conference, meeting, training...).
