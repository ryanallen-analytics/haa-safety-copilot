# NTSB profile: helicopter air-medical investigations, 2008 to present

Source: NTSB CAROL export retrieved 2026-12-03 (query in
`data/queries/carol_haa_helicopter.md`; files listed in `data/manifest.yaml`).
Produced by `notebooks/profile_ntsb.py`. Events from 2008-02-06 to 2026-10-01.

All counts are events, not rates. CAROL has no flight-hour or fleet-size data,
so a drop in counts is not by itself a drop in risk.

## What is in the set

| | Records |
| --- | --- |
| Total | 170 |
| Accidents / incidents | 152 / 18 |
| U.S. / foreign (AT, CA, FR, GB, HU, KR, TW) | 163 / 7 |
| Completed (all have a probable cause) | 153 |
| Ongoing (U.S., no probable cause yet) | 10 |
| Status N/A (the 7 foreign events, no probable cause) | 7 |

- Highest injury: none 84, fatal 47, minor 20, serious 17, blank 2.
- Damage to the air-medical helicopter: substantial 120, destroyed 27, minor 19, none 4.
- Five records have two aircraft: one collision between two air-medical
  helicopters (DEN08MA116), three involving an airplane, and one with an
  unknown second aircraft. The analysis uses the air-medical helicopter.

## Across the 2014 HAA rule's phase-in

The 2014 HAA final rule (FR 2014-03689) took effect 2014-04-22. Its equipment
requirements (HTAWS, radio altimeter, among others) applied after 2017-04-24, and
flight data monitoring after 2018-04-23.

| Window | Dates | Years | Events | Events/yr | Fatal events | Fatal events/yr |
| --- | --- | --- | --- | --- | --- | --- |
| Before rule | 2008-01-01 to 2014-04-22 | 6.3 | 70 | 11.1 | 24 | 3.8 |
| Rule in effect, equipment phasing in | 2014-04-22 to 2017-04-24 | 3.0 | 26 | 8.6 | 9 | 3.0 |
| Equipment required | 2017-04-24 to 2026-12-03 | 9.6 | 74 | 7.7 | 15 | 1.6 |

Operating rule of the flight, by window:

| Rule | Before | Phase-in | Equipment required |
| --- | --- | --- | --- |
| Part 91 | 38 | 5 | 3 |
| Part 135 | 25 | 20 | 68 |

The shift from Part 91 to Part 135 is the clearest change in the data. It
matches the rule's requirement that flights with medical personnel aboard
operate under Part 135.

## What happened

Defining event, available for 165 of 170 records. In the event code, Tier1 is
the phase of flight and Tier2 the occurrence.

- Most common phases: enroute-cruise 26, landing 22, enroute 21, takeoff 17,
  approach 15.
- Most common occurrences: loss of control in flight 23, collision during
  takeoff/landing 15, birdstrike 10, unknown or undetermined 10, CFIT 9, loss of
  engine power (partial 8, total 7), VFR encounter with IMC 4.

Probable-cause findings: 454 findings across 149 records.

| Top-level finding | Records |
| --- | --- |
| Personnel issues | 108 |
| Aircraft | 91 |
| Environmental issues (weather 29, physical environment 36) | 61 |
| Not determined | 12 |
| Organizational issues | 11 |

The most common single finding is the pilot's control of the aircraft.

## Data issues that affect later phases

1. **Factual narratives are cut off at 8,000 characters** in 17 records. Phase 2
   needs the full NTSB reports for those.
2. **23 completed investigations from 2021 onward have no factual narrative** in
   the export (16 from the same period do). Use the full report if a question
   needs factual detail.
3. **About 260K tokens of narrative text in total**, well past the 100K-token
   pricing cliff. The briefing has to retrieve relevant records, not include
   them all.
4. **Sparse fields:** ReportNumber (98% blank), PrelimNarrative (95%),
   InvestigationClass (59%), airport name/ID (about 50%), LaunchType (27%),
   FlightOperationType (49%), AirMedicalType (37%).
5. **Inconsistent make/model strings** (for example "BELL 407" and "BELL
   HELICOPTER TEXTRON CANADA 407"). Normalize them before grouping by aircraft.
6. **Flags are JSON booleans** and most numbers are integers. Code must not
   compare them with strings.
7. **Some findings end in "- C".** This appears to separate causes from
   contributing factors. Verify against a final report.

## For the Week 5 eval set

- **Candidate pool:** 153 completed U.S. investigations with a probable cause
  and an analysis (136 accidents, 17 incidents). 130 of them have a factual
  narrative in the export. By window: 65 before the rule, 26 during the
  phase-in, 62 with equipment required.
- **Expected answers** come from ProbableCause and the cause findings, cited by
  NTSB number.
- **Open decision:** include incidents, or accidents only.
- **Link to the weather agent:** the 29 records with weather findings and the
  VFR-into-IMC and CFIT events are the natural source of weather-related
  questions.