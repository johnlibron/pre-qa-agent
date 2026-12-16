---
id: VAL-006
title: The summary states the basis of value
bucket: text
severity: warning
section: summary
applies_to: [property_valuation]
when:
  not:
    ask:
      text: $.sections.summary
      question: Does the summary state the basis of value?
      statement: The summary says on what basis the property was valued, such as market value as is or as if complete.
      phrases: [market value, basis of value, as is, as if complete, fair value]
wording: The summary doesn't say what basis the value is on (market value as is, as if complete...).
---
* **Flag when:** the summary doesn't name the basis of value.
