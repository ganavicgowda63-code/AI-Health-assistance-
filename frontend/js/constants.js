// Shared lists. The server is the source of truth for these values (backend/app/api/schemas.py): keep them in step.

export const REGIONS = [
  { code: 'ANY', label: 'Not sure / other' },
  { code: 'IN', label: 'India' },
  { code: 'US', label: 'United States' },
  { code: 'CA', label: 'Canada' },
  { code: 'GB', label: 'United Kingdom' },
  { code: 'EU', label: 'European Union' },
  { code: 'AU', label: 'Australia' },
];

export const FACILITY_KINDS = [
  { code: 'hospital', label: 'Hospitals', search: 'hospitals' },
  { code: 'clinic', label: 'Clinics and doctors', search: 'clinics' },
  { code: 'pharmacy', label: 'Pharmacies', search: 'pharmacies' },
  { code: 'dentist', label: 'Dentists', search: 'dentists' },
  { code: 'laboratory', label: 'Diagnostic labs', search: 'diagnostic labs' },
  { code: 'blood_bank', label: 'Blood banks', search: 'blood banks' },
];
