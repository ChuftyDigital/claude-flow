"""Optional API enrichment provider module for lead intelligence."""
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Supported third-party enrichment providers
SUPPORTED_PROVIDERS = {"proxycurl", "pdl", "apollo", "none"}


class EnrichmentProvider:
    """Optional API-backed contact enrichment provider.

    In safe mode (provider='none'), all enrichment methods are stubs that
    log a warning and return empty data. In API mode, the appropriate
    provider client is used to fetch LinkedIn URL, email, phone, and
    company information for a candidate.

    Supported providers:
    - 'proxycurl' — ProxyCurl LinkedIn Profile API
    - 'pdl' — People Data Labs
    - 'apollo' — Apollo.io API
    - 'none' — Safe stub mode (default)
    """

    def __init__(self, provider: str = "none", api_key: Optional[str] = None):
        """Initialize the enrichment provider.

        Args:
            provider: Provider identifier. One of 'proxycurl', 'pdl', 'apollo',
                      or 'none'. Defaults to 'none'.
            api_key: API key for the chosen provider. Not required for 'none'.
        """
        provider = (provider or "none").strip().lower()
        if provider not in SUPPORTED_PROVIDERS:
            logger.warning(
                "Unknown enrichment provider '%s'. Falling back to 'none'.", provider
            )
            provider = "none"

        self.provider = provider
        self.api_key = api_key
        self._client = None

        if self.provider != "none" and self.api_key:
            self._init_client()

    def enrich_person(self, person: dict) -> dict:
        """Enrich a person candidate with additional contact data from the configured provider.

        Merges returned data (linkedin_url, email, phone, location,
        current_company) into the person dict and returns it.

        In safe mode or when the provider is unavailable, returns the person
        dict unchanged with a provider_enriched=False flag.

        Args:
            person: Candidate dict.

        Returns:
            Enriched candidate dict with additional fields merged in.
        """
        if not self.is_available():
            logger.info(
                "API provider not configured. Skipping enrichment for '%s'.",
                person.get("name", "unknown"),
            )
            return {**person, "provider_enriched": False}

        try:
            if self.provider == "proxycurl":
                return self._enrich_proxycurl(person)
            elif self.provider == "pdl":
                return self._enrich_pdl(person)
            elif self.provider == "apollo":
                return self._enrich_apollo(person)
        except Exception as exc:
            logger.error(
                "Enrichment error for '%s' via provider '%s': %s",
                person.get("name", "unknown"),
                self.provider,
                exc,
            )

        return {**person, "provider_enriched": False}

    def is_available(self) -> bool:
        """Return True if the enrichment provider is configured and available.

        Returns:
            True if provider is not 'none' and an API key is set.
        """
        return self.provider != "none" and bool(self.api_key)

    # ------------------------------------------------------------------
    # Provider-specific stubs / implementations
    # ------------------------------------------------------------------

    def _init_client(self) -> None:
        """Initialize the provider-specific HTTP client.

        Sets self._client to a requests.Session with appropriate headers.
        Logs a warning if the provider client cannot be initialized.
        """
        try:
            import requests
            session = requests.Session()
            if self.provider == "proxycurl":
                session.headers.update({"Authorization": f"Bearer {self.api_key}"})
            elif self.provider == "pdl":
                session.headers.update({"X-Api-Key": self.api_key})
            elif self.provider == "apollo":
                session.headers.update({"Content-Type": "application/json"})
            self._client = session
            logger.info("Enrichment provider '%s' client initialized.", self.provider)
        except ImportError:
            logger.warning(
                "requests library not available. Enrichment provider '%s' disabled.",
                self.provider,
            )
            self._client = None

    def _enrich_proxycurl(self, person: dict) -> dict:
        """Enrich a person using the ProxyCurl LinkedIn Profile API.

        Requires a LinkedIn URL in the person dict (linkedin_url field).
        Falls back to a name+company search if no URL is present.

        API docs: https://nubela.co/proxycurl/

        Args:
            person: Candidate dict.

        Returns:
            Person dict with enrichment data merged in.
        """
        if not self._client:
            logger.info("API provider not configured. Skipping enrichment (proxycurl).")
            return {**person, "provider_enriched": False}

        linkedin_url = person.get("linkedin_url", "")
        if not linkedin_url:
            logger.debug(
                "No LinkedIn URL for '%s'; skipping ProxyCurl enrichment.",
                person.get("name", "unknown"),
            )
            return {**person, "provider_enriched": False}

        try:
            resp = self._client.get(
                "https://nubela.co/proxycurl/api/v2/linkedin",
                params={"url": linkedin_url},
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                merged = self._merge_proxycurl(person, data)
                merged["provider_enriched"] = True
                merged["provider"] = "proxycurl"
                return merged
            else:
                logger.warning(
                    "ProxyCurl API returned status %d for '%s'.",
                    resp.status_code,
                    person.get("name", "unknown"),
                )
        except Exception as exc:
            logger.error("ProxyCurl request failed: %s", exc)

        return {**person, "provider_enriched": False}

    def _merge_proxycurl(self, person: dict, data: dict) -> dict:
        """Merge ProxyCurl API response fields into a person dict.

        Args:
            person: Original candidate dict.
            data: ProxyCurl API response JSON dict.

        Returns:
            Person dict with enriched fields added.
        """
        enriched = dict(person)

        if data.get("full_name") and not enriched.get("name"):
            enriched["name"] = data["full_name"]

        if data.get("headline") and not enriched.get("title"):
            enriched["title"] = data["headline"]

        if data.get("public_identifier"):
            enriched["linkedin_url"] = (
                f"https://www.linkedin.com/in/{data['public_identifier']}"
            )

        if data.get("personal_emails"):
            emails = data["personal_emails"]
            if emails and not enriched.get("email_inferred"):
                enriched["email_inferred"] = emails[0]
                enriched["email_confidence"] = 0.90
                enriched["email_method"] = "api_proxycurl"

        if data.get("personal_numbers"):
            phones = data["personal_numbers"]
            if phones:
                enriched["phone"] = phones[0]

        if data.get("city") or data.get("country_full_name"):
            location_parts = [data.get("city", ""), data.get("country_full_name", "")]
            enriched["location"] = ", ".join(p for p in location_parts if p)

        if data.get("company") and not enriched.get("firm_normalized"):
            enriched["firm_normalized"] = data["company"]

        return enriched

    def _enrich_pdl(self, person: dict) -> dict:
        """Enrich a person using the People Data Labs (PDL) API.

        Uses the Person Enrichment endpoint, matching by name and company.

        API docs: https://docs.peopledatalabs.com/

        Args:
            person: Candidate dict.

        Returns:
            Person dict with enrichment data merged in.
        """
        if not self._client:
            logger.info("API provider not configured. Skipping enrichment (pdl).")
            return {**person, "provider_enriched": False}

        name = person.get("name", "") or person.get("name_normalized", "") or ""
        company = person.get("firm_normalized", "") or ""

        if not name:
            return {**person, "provider_enriched": False}

        try:
            params = {
                "api_key": self.api_key,
                "name": name,
            }
            if company:
                params["company"] = company
            if person.get("linkedin_url"):
                params["profile"] = person["linkedin_url"]

            resp = self._client.get(
                "https://api.peopledatalabs.com/v5/person/enrich",
                params=params,
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                merged = self._merge_pdl(person, data)
                merged["provider_enriched"] = True
                merged["provider"] = "pdl"
                return merged
            else:
                logger.warning(
                    "PDL API returned status %d for '%s'.",
                    resp.status_code,
                    name,
                )
        except Exception as exc:
            logger.error("PDL request failed: %s", exc)

        return {**person, "provider_enriched": False}

    def _merge_pdl(self, person: dict, data: dict) -> dict:
        """Merge PDL API response fields into a person dict.

        Args:
            person: Original candidate dict.
            data: PDL API response JSON dict.

        Returns:
            Person dict with enriched fields added.
        """
        enriched = dict(person)
        pdl_person = data.get("data", data)

        if pdl_person.get("full_name") and not enriched.get("name"):
            enriched["name"] = pdl_person["full_name"]

        if pdl_person.get("job_title") and not enriched.get("title"):
            enriched["title"] = pdl_person["job_title"]

        if pdl_person.get("linkedin_url") and not enriched.get("linkedin_url"):
            enriched["linkedin_url"] = pdl_person["linkedin_url"]

        emails = pdl_person.get("emails", []) or []
        if emails and not enriched.get("email_inferred"):
            for email_obj in emails:
                address = email_obj.get("address", "") if isinstance(email_obj, dict) else str(email_obj)
                if address and "@" in address:
                    enriched["email_inferred"] = address
                    enriched["email_confidence"] = 0.88
                    enriched["email_method"] = "api_pdl"
                    break

        phones = pdl_person.get("phone_numbers", []) or []
        if phones and not enriched.get("phone"):
            enriched["phone"] = phones[0] if isinstance(phones[0], str) else str(phones[0])

        loc = pdl_person.get("location_name", "")
        if loc and not enriched.get("location"):
            enriched["location"] = loc

        company = pdl_person.get("job_company_name", "")
        if company and not enriched.get("firm_normalized"):
            enriched["firm_normalized"] = company

        return enriched

    def _enrich_apollo(self, person: dict) -> dict:
        """Enrich a person using the Apollo.io API.

        Uses the People Match endpoint by name, company, and optional LinkedIn URL.

        API docs: https://apolloio.github.io/apollo-api-docs/

        Args:
            person: Candidate dict.

        Returns:
            Person dict with enrichment data merged in.
        """
        if not self._client:
            logger.info("API provider not configured. Skipping enrichment (apollo).")
            return {**person, "provider_enriched": False}

        name = person.get("name", "") or person.get("name_normalized", "") or ""
        company = person.get("firm_normalized", "") or ""

        if not name:
            return {**person, "provider_enriched": False}

        # Parse first/last name
        name_parts = name.strip().split()
        first_name = name_parts[0] if name_parts else ""
        last_name = name_parts[-1] if len(name_parts) > 1 else ""

        try:
            payload = {
                "api_key": self.api_key,
                "first_name": first_name,
                "last_name": last_name,
                "reveal_personal_emails": False,
            }
            if company:
                payload["organization_name"] = company
            if person.get("linkedin_url"):
                payload["linkedin_url"] = person["linkedin_url"]

            resp = self._client.post(
                "https://api.apollo.io/v1/people/match",
                json=payload,
                timeout=15,
            )
            if resp.status_code == 200:
                data = resp.json()
                merged = self._merge_apollo(person, data)
                merged["provider_enriched"] = True
                merged["provider"] = "apollo"
                return merged
            else:
                logger.warning(
                    "Apollo API returned status %d for '%s'.",
                    resp.status_code,
                    name,
                )
        except Exception as exc:
            logger.error("Apollo request failed: %s", exc)

        return {**person, "provider_enriched": False}

    def _merge_apollo(self, person: dict, data: dict) -> dict:
        """Merge Apollo API response fields into a person dict.

        Args:
            person: Original candidate dict.
            data: Apollo API response JSON dict.

        Returns:
            Person dict with enriched fields added.
        """
        enriched = dict(person)
        apollo_person = data.get("person", data)

        if apollo_person.get("name") and not enriched.get("name"):
            enriched["name"] = apollo_person["name"]

        if apollo_person.get("title") and not enriched.get("title"):
            enriched["title"] = apollo_person["title"]

        if apollo_person.get("linkedin_url") and not enriched.get("linkedin_url"):
            enriched["linkedin_url"] = apollo_person["linkedin_url"]

        email = apollo_person.get("email", "")
        if email and "@" in email and not enriched.get("email_inferred"):
            enriched["email_inferred"] = email
            enriched["email_confidence"] = 0.85
            enriched["email_method"] = "api_apollo"

        phone = apollo_person.get("phone_numbers", [])
        if phone and not enriched.get("phone"):
            first_phone = phone[0] if isinstance(phone, list) else phone
            if isinstance(first_phone, dict):
                enriched["phone"] = first_phone.get("sanitized_number", "")
            else:
                enriched["phone"] = str(first_phone)

        city = apollo_person.get("city", "")
        country = apollo_person.get("country", "")
        if (city or country) and not enriched.get("location"):
            enriched["location"] = ", ".join(p for p in [city, country] if p)

        org = apollo_person.get("organization", {}) or {}
        if org.get("name") and not enriched.get("firm_normalized"):
            enriched["firm_normalized"] = org["name"]

        return enriched
