# Ethiopia Localization & Operational Verification Notes

## Built-In Ethiopian Defaults
- **Currency:** `ETB` (Ethiopian Birr) stored strictly as `Decimal`.
- **Distance:** Kilometers (`km`).
- **Timezone:** `Africa/Addis_Ababa` (East Africa Time, UTC+3), stored timezone-aware.
- **Phone Validation:** Validates Ethiopian mobile formats (`+2519XXXXXXXX`, `+2517XXXXXXXX`, `09XXXXXXXX`, `07XXXXXXXX`) and normalizes to E.164 (`+251...`).
- **Localization Readiness:** `USE_I18N=True` with `en` (English) and `am` (Amharic) configured; location models include `name_am` fields and user profiles store `preferred_language`.
- **Flexible Administrative Hierarchy:** `AdministrativeRegion` supports regions, chartered city administrations (e.g., Addis Ababa, Dire Dawa), and special zones without assuming a rigid uniform hierarchy.

## Items Requiring Official Verification Before Production
1. **Tariffs & Fare Rules:** Municipal and regional taxi tariffs in Ethiopia are regulated locally and change over time. Never deploy the bundled demo rates (`is_demo_rate=True`).
2. **Taximeter Equipment Certification:** The built-in simulated meter is strictly for software testing. Commercial meter taxi operations must use hardware/software approved by the relevant Ethiopian authorities.
3. **Driver & Vehicle Licensing:** Registration plate formats, inspection intervals, and driver licensing rules vary by region/category; verify local requirements before enforcing stricter validators.
4. **Electronic Payments:** Integrate real Ethiopian mobile-money or bank payment providers only after verifying official API documentation, merchant onboarding, and regulatory compliance.
5. **Data Privacy & Retention:** Confirm applicable Ethiopian data protection and telecommunications/location-tracking rules for customer PII and driver GPS retention.
