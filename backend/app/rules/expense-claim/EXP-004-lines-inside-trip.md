---
id: EXP-004
title: Every expense falls inside the trip dates
bucket: code
severity: critical
section: itinerary
applies_to: [expense_claim]
when:
  any:
    - $.fields.lines
    - or:
        - lt: ["@.date", $.fields.trip_start]
        - gt: ["@.date", $.fields.trip_end]
wording: An expense is dated outside the trip.
---
* **Trigger:** any line dated before the trip starts or after it ends.
* Bookings made in advance (airfare, hotel deposits) should be dated on the travel day they cover.
