"""Phase 1 extension: more Kaggle datasets for the project (symptom classification, medical Q&A, triage, Indian hospitals, doctor specialty).

    python scripts/data/collect_kaggle_extra.py              # download every dataset below that is not on disk yet
    python scripts/data/collect_kaggle_extra.py --list       # only show what would be fetched, with Kaggle's licence and size

Needs a Kaggle API token (it is read from ~/.kaggle/ or KAGGLE_USERNAME / KAGGLE_KEY; never put it in code or chat). Each dataset goes into the folder for its
role with a PROVENANCE.json (Kaggle page, licence AS KAGGLE STATES IT, last-updated date, file hashes, collection date, why it was chosen). Nothing is trained here.

Chosen for: relevance to HealthAssist AI (symptoms -> condition, symptom text, medical questions and answers, triage/emergency, Indian hospitals, which specialist),
a licence that allows research use (kept in the record: several are CC BY-SA, which requires attribution and share-alike), and a small size.
NOT taken, and why:
  muherezaalouzious/disease-symptom-prediction-dataset   291 MB (too large for this folder; MIT)
  yousefsaeedian/ai-medical-chatbot, punyaslokaprusty/chatdoctor   267 MB of patient/doctor forum chats: the original text comes from a commercial site, so the
                                                         "Apache 2.0" the uploader states may not cover it; very noisy
  konradb/medmcqa-database                               150 MB of exam multiple-choice questions, not conversational Q&A (can be added later)
  Second batch, also not taken: drugs.com and 1mg medicine lists (scraped from commercial sites, so the uploader's licence may not cover the text, and the assistant must not
  recommend medicines), Practo doctor listings (scraped, names of real people, no availability), a 63 MB Reddit suicide corpus (platform terms, sensitive), 200 MB and 198 MB
  general medical corpora, audio-only Hindi doctor conversations, copies of MedQuAD (pythonafroz, gvaldenebro) and anything with a non-open "Data files (c) Original Author" licence.
  maalona/hospital-triage-and-patient-history-data       .rdata file, licence unknown, hospital outside India
  doguseryarar/turkish-medical-emergency-triage-dataset  Turkish
Be careful with every label: they are the uploaders' disease names, not confirmed diagnoses, and several of these tables are synthetic (see docs/data/dataset_inventory.md).
"""
import argparse
import sys
from pathlib import Path

from phase1_common import RAW, sha256_file, shown, today, write_json, write_status

SYM, QA, TRI, HOS = RAW / "symptoms", RAW / "medical_qa", RAW / "emergency" / "triage", RAW / "hospitals"
SAFE, MH, CLIN, IND = RAW / "chatbot", RAW / "mental_health", RAW / "clinical_text", RAW / "india_health"
# (ref, role, destination, only these files or None, why chosen)
DATASETS = [
    ("niyarrbarman/symptom2disease", "symptom text -> disease", SYM, None, "free-text symptom descriptions with 24 disease labels: a second text-classification set besides gretelai"),
    ("uom190346a/disease-symptoms-and-patient-profile-dataset", "symptoms + patient profile -> disease", SYM, None, "adds age, gender, fever/cough/fatigue/breathing flags, blood pressure and cholesterol level"),
    ("choongqianzheng/disease-and-symptoms-dataset", "symptoms -> disease, precautions", SYM, None, "disease-symptom rows plus a precaution table"),
    ("sibamsamanta07/disease-symptom-prediction-and-treatment-dataset", "symptoms -> disease, severity, description, diet", SYM, None, "symptom matrix with severity, descriptions and care tables"),
    ("mdtalhask/ai-powered-symptom-checker-dataset-2025", "symptoms -> condition", SYM, None, "recent symptom-checker table (check for synthetic generation)"),
    ("artemminiailo/medicalconversations2disease", "patient conversation -> disease", SYM, None, "conversation-style symptom text: closer to chatbot input"),
    ("ebrahimelgazar/doctor-specialist-recommendation-system", "symptoms/disease -> doctor specialty", SYM, None, "maps diseases to the kind of doctor to see: feeds a later recommendation phase"),
    ("abdelrahmangamal236/medical-conditions50000", "medical questions and answers", QA, None, "50,000 question-answer rows to compare with MedQuAD (check quality)"),
    ("muhammadareebkhan/skin-disease-medical-text-data-for-fine-tuning", "medical questions and answers (skin)", QA, None, "dermatology Q&A, Apache-2.0"),
    ("narendrageek/mental-health-faq-for-chatbot", "mental-health FAQ", QA, None, "short FAQ pairs for the self-care / crisis route"),
    ("rykh466/synthetic-healthcare-triage-dataset", "triage (synthetic)", TRI, None, "patient visits with triage levels; SYNTHETIC, useful for method testing only"),
    ("ilkeryildiz/emergency-service-triage-application", "emergency triage", TRI, None, "emergency-service triage table (inspect before use)"),
    ("jacopoferretti/emergency-triage-venomous-bites-dataset", "snakebite triage", TRI, ["silent_sting_triage_data.parquet"], "venomous-bite triage: snakebite is a major emergency in India (parquet only, 5 MB)"),
    ("chekoduadarsh/indian-medical-facility-dataset", "Indian health facilities (geocoded)", HOS, None, "geocoded National Health Portal directory (the data.gov.in hospital directory that needs a login) plus staff/bed tables"),
    ("dheerajmpai/hospitals-and-beds-in-india", "hospitals and beds by state", HOS, None, "statewise hospital and bed counts (public, ministry tables)"),
    ("gokulprakash22/hospitals-count-in-india-statewise", "hospital counts by state", HOS, None, "statewise hospital counts"),
    # ---- second batch (2026-11-19)
    ("kundanbedmutha/healthcare-symptomsdisease-classification-dataset", "symptoms -> 30 diseases (synthetic)", SYM, None, "CC BY 4.0 symptom table with 30 diseases; Kaggle's description says synthetic"),
    ("abhishekgodara/symptoms-to-diseases", "symptoms -> disease (large binary matrix)", SYM, ["final_symptoms_to_disease.csv"], "large symptom-to-disease matrix (the 190 MB data.csv is skipped, only the 22 MB final file is taken)"),
    ("sarimahsan/daugmented-model", "medical issue description -> symptom labels", SYM, None, "free-text descriptions mapped to symptom labels: material for symptom extraction (NLP); licence not stated"),
    ("sureshbeekhani/patient-doctor-conversation-dataset-50k-samples", "patient-doctor conversations", SYM, None, "50,000 short patient-doctor conversations (MIT); check for templating"),
    ("mahatiratusher/stroke-risk-prediction-dataset-v2", "stroke symptoms -> risk (synthetic from literature)", SYM, None, "stroke warning symptoms as flags (chest pain, dizziness, blurred vision ...): relevant to the stroke emergency category"),
    ("arunsworkspace/indian-healthcare-patient-records", "Indian patient records", SYM, None, "Indian-context patient records (check whether synthetic)"),
    ("imnikhilanand/heart-attack-prediction", "heart disease clinical variables", SYM, None, "small classic heart-disease table (chest pain type, ECG, age ...)"),
    ("zohaibkhandeveloper/medical-chatbot-safety-guardrail-classification", "chatbot safety: safe vs unsafe medical questions", SAFE, None, "safety guardrail and intent classification for a medical chatbot: directly relevant to our no-diagnosis, no-dosing rules"),
    ("mahmoudahmed6/first-aid-intents-dataset", "first-aid intents", SAFE, None, "intents.json of first-aid questions and responses; licence not stated"),
    ("sometimessubodh/bliss-corpus", "mental-health Q&A (NIMH and community)", MH, None, "about 2,964 mental-health question-answer pairs for the self-care route (CC BY-NC-SA: non-commercial)"),
    ("priyangshumukherjee/mental-health-text-classification-dataset", "mental-health text -> suicidal / depression / anxiety / normal", MH, ["mental_health_combined_test.csv", "mental_heath_unbanlanced.csv"], "text labelled for crisis-risk experiments (SENSITIVE content); the 28 MB feature-engineered file is skipped"),
    ("harshitstark/healthcare-documentation-database", "healthcare documentation text", CLIN, None, "documentation-style clinical text (inspect for content and specialty labels)"),
    ("fringewidth/hospitals-in-india", "Indian hospital locations and ratings", HOS, None, "anonymized hospital locations, ratings and influence (CC BY 4.0)"),
    ("swayamchaurasia/district-level-disease-and-weather-dataset-ap", "district disease counts + weather (Andhra Pradesh)", IND, None, "district-level disease (HMIS) merged with weather: context for dengue/malaria seasonality"),
]
REFRESH_LICENSE = ["kaushil268/disease-prediction-using-machine-learning", "itachi9604/disease-symptom-description-dataset"]   # earlier phases: licence was "not verified"


def listing(api, ref: str):
    owner, slug = ref.split("/")
    for d in api.dataset_list(search=slug, user=owner):
        if d.ref == ref:
            return d
    return None


def folder_name(ref: str) -> str:
    return "kaggle_" + ref.split("/")[1].replace("-", "_")


def provenance(dest: Path, ref: str, role: str, why: str, info) -> dict:
    files = {p.name: {"bytes": p.stat().st_size, "sha256": sha256_file(p)} for p in sorted(dest.iterdir()) if p.is_file() and p.name != "PROVENANCE.json"}
    rec = {"dataset": ref, "source_url": f"https://www.kaggle.com/datasets/{ref}", "title": getattr(info, "title", None), "license": getattr(info, "license_name", None) or "not stated by Kaggle",
           "license_verified_from": "Kaggle API listing (license_name)", "kaggle_last_updated": str(getattr(info, "last_updated", "") or ""), "kaggle_votes": getattr(info, "vote_count", None),
           "role": role, "why_chosen": why, "collected_at": today(), "status": "downloaded", "files": files,
           "caveat": "labels and values are the uploader's; they are not confirmed medical diagnoses and may be synthetic"}
    write_json(dest / "PROVENANCE.json", rec)
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    from kaggle.api.kaggle_api_extended import KaggleApi
    api = KaggleApi()
    api.authenticate()
    status = {}
    for ref, role, base, only, why in DATASETS:
        dest = base / folder_name(ref)
        info = listing(api, ref)
        lic = getattr(info, "license_name", "?") if info else "listing not found"
        size = round(getattr(info, "total_bytes", 0) / 1e6, 1) if info else "?"
        if args.list:
            print(f"{ref:<70} {size:>7} MB  {lic}")
            continue
        if dest.exists() and any(p for p in dest.iterdir() if p.name != "PROVENANCE.json"):
            status[ref] = {"status": "already on disk", "folder": shown(dest)}
            if not (dest / "PROVENANCE.json").exists():
                provenance(dest, ref, role, why, info)
            continue
        dest.mkdir(parents=True, exist_ok=True)
        try:
            if only:
                for name in only:
                    api.dataset_download_file(ref, name, path=str(dest), force=True, quiet=True)
                for z in dest.glob("*.zip"):
                    import zipfile
                    zipfile.ZipFile(z).extractall(dest)
                    z.unlink()
            else:
                api.dataset_download_files(ref, path=str(dest), unzip=True, quiet=True)
            rec = provenance(dest, ref, role, why, info)
            status[ref] = {"status": "downloaded", "folder": shown(dest), "license": rec["license"], "files": list(rec["files"])}
            print(f"OK   {ref:<70} {rec['license']}")
        except Exception as e:  # noqa: BLE001  a failed download is reported, never faked
            status[ref] = {"status": "FAILED", "reason": f"{type(e).__name__}: {str(e)[:150]}",
                           "manual_instructions": f"open https://www.kaggle.com/datasets/{ref} , Download, unzip into {shown(dest)}/ and run this script again"}
            print(f"FAIL {ref}: {status[ref]['reason']}")
    if args.list:
        return 0
    # the two Kaggle sets collected in an earlier phase: replace "licence not verified" with what Kaggle states
    for ref in REFRESH_LICENSE:
        info = listing(api, ref)
        folder = SYM / ("kaggle_disease_prediction" if "prediction" in ref else "kaggle_disease_description")
        p = folder / "PROVENANCE.json"
        if info and p.exists():
            import json
            rec = json.loads(p.read_text(encoding="utf-8"))
            rec["license"] = info.license_name
            rec["license_verified_from"] = "Kaggle API listing (license_name)"
            write_json(p, rec)
            status[ref + " (licence refreshed)"] = {"license": info.license_name}
    write_status("kaggle_extra", datasets=status)
    failed = [k for k, v in status.items() if v.get("status") == "FAILED"]
    print(f"\n{sum(1 for v in status.values() if v.get('status') == 'downloaded')} downloaded, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
