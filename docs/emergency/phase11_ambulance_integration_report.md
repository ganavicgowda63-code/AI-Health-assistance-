# Phase 11 ambulance integration report

Checked 2026-11-20 (web search only: no site was scraped, no API called, no authentication attempted). **Conclusion: no authorised ambulance-dispatch, booking, tracking or provider-availability integration is available to this project, so none is implemented. `ambulance_dispatch_available` is false, `live_integrations` is empty, and the provider directory is empty.** Nothing is simulated: no fake booking, no fake dispatch confirmation, no fake tracking, no fictional provider.

## 1. What was investigated

| Source | What it offers | What access needs | Finding | Implemented | Tested |
|---|---|---|---|---|---|
| **112 India / ERSS** (Emergency Response Support System; Ministry of Home Affairs, developed by C-DAC) | the national single emergency number; an official "112 India" SOS app that sends a location with a call to 112 | for users: the app; for other systems: arrangements with the state or central authorities | The MHA's ERSS 2.0 guidelines describe standard secure APIs and a push model for data exchange between systems, but **no public developer programme, terms or credentials for third-party ambulance dispatch** were found ([MHA ERSS 2.0 guidelines](https://www.mha.gov.in/files/inline-documents/GuidelinesERSS20_03112026.pdf), [MHA ERSS page](https://www.mha.gov.in/emergency-response-support-system-erss), [112.gov.in](https://112.gov.in/about)). The official app exists ([listing](https://apps.apple.com/in/app/112-india/id1441951304)); it is a separate application, not an integration | no | no |
| **State ambulance services (108 / 102 operators)** | ambulance dispatch where they run | state governments and their operators | 108 does not run in every state (recorded with its official source in the Phase 3 contact file). Integration of state ambulance centres with 112 is described as phased and uneven (for example Bihar's 102 centre; a 2024 report says progress was slow: [Hindustan Times via PressReader](https://www.pressreader.com/india/hindustan-times-ranchi/20240416/281689734854076)). No open API found | no | no |
| **Private ambulance providers and booking platforms** | booking of private ambulances | a commercial agreement and credentials per provider | No agreement. A private platform's own claim that it forwards a patient's location to 108 is a company statement, not an official integration, and was not used | no | no |
| **Hospital ambulance services** | a hospital's own ambulance | the hospital, by agreement | None. The directory's emergency tags are unverified volunteer data and are never used to infer an ambulance | no | no |
| **Authorised manual directory import** | a verified provider listing from an entitled source | the supplier registers as a data source and brings a curated file | Built (`ambulance_import.py`) and tested with temporary fictional records; the shipped directory is empty | yes | yes |

Not investigated: individual state ambulance operators' terms, regional 102 / 1962 / 1099 services, and commercial APIs (no credentials or agreements exist, so there is nothing to test).

## 2. What the project does instead

- It shows the **verified emergency numbers** from the Phase 3 configuration (112 national; 108 ambulance, "state-run in many states", with its caveat and official sources), each as a tap-to-call link that only opens the dialler.
- It says plainly, in every ambulance-related answer, that **ambulance dispatch is not connected** and that the website cannot call, send, book or track an ambulance.
- It offers an optional hospital list by distance with each hospital's recorded phone number and a directions link, labelled unverified, with **no claim** that a hospital is accepting patients or has beds, ICU capacity or an ambulance.
- It keeps a provider directory ready for a future entitled source: empty, validated, expiring and never inferred from anything else.

## 3. Integration status as the API reports it

`GET /api/ambulance/status` (real output with the directory empty, trimmed):

```json
{"success": true, "ambulance_dispatch_available": false, "live_integrations": [], "booking_supported": false, "tracking_supported": false,
 "message": "Live ambulance dispatch is not connected.",
 "limits": "This service cannot call, send, book or track an ambulance, and it does not know whether any ambulance is available. ...",
 "ambulance_numbers": [{"number": "108", "tel_url": "tel:108", "scope": "state_dependent", "caveat": "108 is an ambulance number that exists in many states but not all ..."}],
 "provider_directory": {"present": true, "readable": true, "providers_total": 0, "verified_and_current": 0, "unverified": 0, "expired": 0, "message": "The provider directory is empty: ..."},
 "investigated_sources": ["..."], "checked_on": "2026-11-20"}
```

## 4. Requirements for a future authorised integration

1. **Authority and permission.** A written arrangement with the state authority or the ERSS operator (for 112 and state 108/102 centres) or with each provider, which permits an automated request, defines what data may be sent and what the provider must confirm.
2. **Credentials** held outside the code (environment or a secrets store), never in the repository, never in a chat; separate sandbox and production keys.
3. **A registered data source** naming the agreement (`data_sources`), and a provider interface whose success is defined **only** by the authority's own confirmation: the code must not report "dispatched" from a request being sent. A timeout or an error is "not confirmed", never a retry that could duplicate a dispatch.
4. **Consent and privacy review.** Sending a person's location to a dispatcher is sensitive: explicit, per-request user consent; no storage unless required and justified; retention rules; a data-protection assessment.
5. **Emergency safety review.** The emergency phone number stays the primary action; an integration can only add to it, never replace it or delay it; behaviour when the integration is down must be "call the number yourself"; clinical and legal review of the wording.
6. **End-to-end tests** against the authority's sandbox, including failure, timeout and duplicate-request cases, and a test that `LIVE_INTEGRATIONS` and the frontend wording are reviewed together (the existing test already fails if the status says dispatch is available while the page says it cannot call, send or track an ambulance).
7. **Only then** user interface: a clearly separate, consented "request an ambulance" action with its own confirmation states; tracking only if the authority provides it.

## 5. Why nothing was faked

A fake dispatch confirmation could lead someone to wait for an ambulance that was never sent; a fake provider list or availability could send them to a number that does not answer. In an emergency a false reassurance can cost time, so the module has no code path that can produce a confirmation, an arrival estimate, a vehicle or a position (tests scan every answer for such wording and fields), and the directory refuses to show anything it cannot back with a verified, current record.
