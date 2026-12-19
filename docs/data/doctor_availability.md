# Doctor availability: investigation (Phase 1)

**Result: no doctor, timing or appointment-slot data was collected, and none was invented.** Live availability is held by hospitals and booking platforms
and is not published as open data. This page records what was found, what each route needs, and how the project can integrate later.
Searches were made on 2026-11-18; official ABDM pages were not all reachable, so items marked *(confirm)* come from secondary sources and must be checked with
ABDM or the provider before relying on them.

## What exists

| Need | Possible source | Open? | Notes |
|---|---|---|---|
| Is this a registered doctor? (name, registration number, council, year) | [National Medical Commission: Indian Medical Register / National Medical Register](https://www.nmc.org.in/information-desk/indian-medical-register/) | Search page only | A web search by name, number, year or council. No official bulk download or API was found; the register page has been described as published only up to 2021 and being replaced by the National Medical Register (NMR) *(confirm)*. Third-party scrapers exist but are unofficial and often paid: do not use. |
| Verified doctor identity, specialty, practice location | ABDM Healthcare Professionals Registry (HPR) | No: approved partners | Access through ABDM sandbox then production credentials; forum reports say clients also need a specific role ("HID") on the gateway *(confirm)*. |
| Verified hospital identity and services | ABDM Health Facility Registry (HFR), [facility.abdm.gov.in](https://facility.abdm.gov.in/) | Public search page, API for partners | Facility information becomes visible on a public search page after registration; there is no public bulk download. A public dashboard shows only aggregate statistics. |
| Hospital address, phone, emergency flag | OpenStreetMap, data.gov.in directory | Yes (collected in Phase 1, partly) | Says nothing about doctors or whether anyone is available now. |
| **Appointment discovery and slot booking** | ABDM **Unified Health Interface (UHI)**: an open network of end-user apps and health-service-provider apps, launched by the National Health Authority, covering discovery of providers and booking of physical or tele-consultations | Network of approved participants | The nearest thing to a national "availability" standard. Becoming an end-user application means joining the network through NHA/ABDM; the specifications must be obtained from their developer documentation *(confirm)*. |
| Consultation timings | Individual hospital websites | Public pages, no standard | Free-text, differs per hospital; scraping is usually restricted by terms, and a page does not prove a doctor is in today. |
| Live slots | Hospital HMIS / appointment systems, or booking platforms (for example Practo-type marketplaces) | No: commercial partnership | Needs a signed agreement and an API key issued by the provider. No public API was found. |
| Google Maps / Places | Google Places API (New) | Paid API | Gives the facility's opening hours and phone, **not** doctors or slots. |

## What this means for the project

1. The assistant can show **facility** facts (address, phone, opening hours, "emergency department" where mapped) from open data, and must keep saying that it
   cannot confirm that a doctor is available.
2. Any "doctor available now" or "book a slot" feature needs **authorised access**; it cannot be built from scraping and must not be faked with sample records.
3. Until then the right behaviour is: show the hospital, show its phone number, say "call to confirm availability".

## Integration routes (in order of realism)

1. **Facility-level, now:** OpenStreetMap hospitals (collected) plus, optionally, Google Places for phone and hours. No doctors.
2. **Verification, apply:** NMC register lookups one doctor at a time for a "verified doctor" badge, if NMC permits automated use (ask them). Or ABDM HPR access as a partner.
3. **Appointments, partner:** register with ABDM (sandbox, compliance tests, security evaluation, production keys) and join UHI as an end-user application; or sign a
   data-sharing agreement with one pilot hospital and read its appointment system through whatever API it offers (HL7 FHIR `Slot` and `Appointment` resources are the
   usual standard).
4. **Manual pilot:** a hospital's front desk keeps a small signed-off list of doctors and timings that your team enters with their written permission. This is real data
   from a named, consenting source, not a sample.

## A schema to use when real data exists (no rows)

`doctor_id`, `name`, `registration_number`, `registration_council`, `specialties[]`, `hospital_id` (links to `hospitals_osm_india.hospital_id` or an ABDM HFR id),
`consultation_days_and_times`, `slot_start`, `slot_end`, `slot_status`, `source`, `source_licence_or_agreement`, `retrieved_at`, `valid_until`.
Availability records must expire (`valid_until`) and show their age to the user.

## Sources used

* ABDM and the registries: [HPR pathways (ABDM)](https://abdm.gov.in:8081/uploads/HPR_Pathways_a9031eb744.pdf), [HFR pathways (ABDM)](https://abdm.gov.in:8081/uploads/HFR_Pathways_cbd50f5183.pdf), [ABDM developer forum](https://devforum.abdm.gov.in/).
* UHI: descriptions in [Policy Circle](https://www.policycircle.org/society/unified-health-interface-soon/) and [Medblocks](https://medblocks.com/blog/ayushman-bharat-digital-mission-ushering-in-the-upi-moment-of-healthcare) (secondary).
* NMC: [Indian Medical Register](https://www.nmc.org.in/information-desk/indian-medical-register/).
* data.gov.in: [Hospital Directory (National Health Portal)](https://data.gov.in/catalog/hospital-directory-national-health-portal).
