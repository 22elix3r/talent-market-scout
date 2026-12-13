"""Global market profiles (IN, US, GB, CA, AU), alias normalization and location ambiguity checks."""

from __future__ import annotations

import re

from scout.contracts.graph_io import LocationHierarchy
from scout.contracts.provider import MarketProfile

INDIA_PROFILE = MarketProfile(
    country_code="in",
    country_name="India",
    default_currency="INR",
    currency_symbol="₹",
    timezone_name="Asia/Kolkata",
    supported_pay_periods=["annual", "monthly"],
    structured_salary_is_annual_verified=True,
    structured_salary_note=(
        "Adzuna India structured salary fields represent annual INR amounts when non-predicted; "
        "verify explicit LPA/crore/monthly units in snippets whenever present."
    ),
    city_aliases={
        "bangalore": "Bengaluru",
        "bengaluru": "Bengaluru",
        "blr": "Bengaluru",
        "bombay": "Mumbai",
        "mumbai": "Mumbai",
        "madras": "Chennai",
        "chennai": "Chennai",
        "calcutta": "Kolkata",
        "kolkata": "Kolkata",
        "gurgaon": "Gurugram",
        "gurugram": "Gurugram",
        "noida": "Noida",
        "new delhi": "New Delhi",
        "delhi": "New Delhi",
        "delhi ncr": "Delhi NCR",
        "ncr": "Delhi NCR",
        "pune": "Pune",
        "hyderabad": "Hyderabad",
        "hyd": "Hyderabad",
        "ahmedabad": "Ahmedabad",
        "jaipur": "Jaipur",
        "kochi": "Kochi",
        "cochin": "Kochi",
        "chandigarh": "Chandigarh",
        "indore": "Indore",
        "coimbatore": "Coimbatore",
        "thiruvananthapuram": "Thiruvananthapuram",
        "trivandrum": "Thiruvananthapuram",
        "shimla": "Shimla",
    },
    ambiguous_cities={
        "aurangabad": ["Aurangabad, Maharashtra", "Aurangabad, Bihar"],
    },
    states_and_regions=[
        "karnataka",
        "maharashtra",
        "tamil nadu",
        "telangana",
        "uttar pradesh",
        "gujarat",
        "west bengal",
        "kerala",
        "rajasthan",
        "haryana",
        "punjab",
        "madhya pradesh",
        "andhra pradesh",
        "bihar",
        "odisha",
        "himachal pradesh",
    ],
)

US_PROFILE = MarketProfile(
    country_code="us",
    country_name="United States",
    default_currency="USD",
    currency_symbol="$",
    timezone_name="America/New_York",
    supported_pay_periods=["annual", "hourly", "monthly"],
    structured_salary_is_annual_verified=True,
    structured_salary_note=(
        "Adzuna US structured salary fields represent annual USD estimates when non-predicted; "
        "hourly and monthly rates in snippets are normalized explicitly with disclosed assumptions."
    ),
    city_aliases={
        "austin": "Austin, Texas",
        "dallas": "Dallas, Texas",
        "houston": "Houston, Texas",
        "san antonio": "San Antonio, Texas",
        "sf": "San Francisco, California",
        "san francisco": "San Francisco, California",
        "bay area": "San Francisco Bay Area, California",
        "san jose": "San Jose, California",
        "los angeles": "Los Angeles, California",
        "la": "Los Angeles, California",
        "san diego": "San Diego, California",
        "nyc": "New York, New York",
        "new york": "New York, New York",
        "new york city": "New York, New York",
        "manhattan": "New York, New York",
        "seattle": "Seattle, Washington",
        "chicago": "Chicago, Illinois",
        "boston": "Boston, Massachusetts",
        "denver": "Denver, Colorado",
        "atlanta": "Atlanta, Georgia",
        "miami": "Miami, Florida",
        "phoenix": "Phoenix, Arizona",
        "raleigh": "Raleigh, North Carolina",
        "charlotte": "Charlotte, North Carolina",
        "minneapolis": "Minneapolis, Minnesota",
        "detroit": "Detroit, Michigan",
        "philadelphia": "Philadelphia, Pennsylvania",
        "pittsburgh": "Pittsburgh, Pennsylvania",
        "washington dc": "Washington, DC",
        "dc": "Washington, DC",
        "salt lake city": "Salt Lake City, Utah",
        "boise": "Boise, Idaho",
        "nashville": "Nashville, Tennessee",
        "tampa": "Tampa, Florida",
        "orlando": "Orlando, Florida",
        "palo alto": "Palo Alto, California",
        "mountain view": "Mountain View, California",
        "plano": "Plano, Texas",
        "fort worth": "Fort Worth, Texas",
    },
    ambiguous_cities={
        "portland": ["Portland, Oregon", "Portland, Maine"],
        "springfield": [
            "Springfield, Illinois",
            "Springfield, Missouri",
            "Springfield, Massachusetts",
        ],
        "columbus": ["Columbus, Ohio", "Columbus, Georgia"],
        "kansas city": ["Kansas City, Missouri", "Kansas City, Kansas"],
        "jacksonville": ["Jacksonville, Florida", "Jacksonville, North Carolina"],
    },
    states_and_regions=[
        "texas",
        "california",
        "new york",
        "washington",
        "illinois",
        "massachusetts",
        "colorado",
        "georgia",
        "florida",
        "arizona",
        "north carolina",
        "virginia",
        "pennsylvania",
        "ohio",
        "michigan",
        "minnesota",
        "oregon",
        "utah",
        "tennessee",
        "idaho",
        "new jersey",
        "maryland",
        "indiana",
        "wisconsin",
        "missouri",
        "nevada",
    ],
)

US_STATE_ABBREVS: dict[str, str] = {
    "tx": "Texas",
    "ca": "California",
    "ny": "New York",
    "wa": "Washington",
    "il": "Illinois",
    "ma": "Massachusetts",
    "co": "Colorado",
    "ga": "Georgia",
    "fl": "Florida",
    "az": "Arizona",
    "nc": "North Carolina",
    "va": "Virginia",
    "pa": "Pennsylvania",
    "oh": "Ohio",
    "mi": "Michigan",
    "mn": "Minnesota",
    "or": "Oregon",
    "ut": "Utah",
    "tn": "Tennessee",
    "id": "Idaho",
    "nj": "New Jersey",
    "md": "Maryland",
    "me": "Maine",
    "mo": "Missouri",
    "dc": "DC",
}

STATE_MAJOR_CITIES: dict[str, list[str]] = {
    "texas": ["All of Texas", "Austin, Texas", "Dallas, Texas", "Houston, Texas"],
    "california": [
        "All of California",
        "San Francisco, California",
        "Los Angeles, California",
        "San Diego, California",
    ],
    "karnataka": ["All of Karnataka", "Bengaluru", "Mysuru", "Mangaluru"],
    "maharashtra": ["All of Maharashtra", "Mumbai", "Pune", "Nagpur"],
    "tamil nadu": ["All of Tamil Nadu", "Chennai", "Coimbatore"],
    "florida": ["All of Florida", "Miami, Florida", "Tampa, Florida", "Orlando, Florida"],
    "north carolina": [
        "All of North Carolina",
        "Raleigh, North Carolina",
        "Charlotte, North Carolina",
    ],
}

UK_PROFILE = MarketProfile(
    country_code="gb",
    country_name="United Kingdom",
    default_currency="GBP",
    currency_symbol="£",
    timezone_name="Europe/London",
    supported_pay_periods=["annual", "monthly", "hourly"],
    structured_salary_is_annual_verified=True,
    structured_salary_note=(
        "Adzuna UK structured salaries represent annual GBP values when non-predicted; "
        "contract day rates in snippets are excluded from comparable annual pay."
    ),
    city_aliases={
        "london": "London",
        "manchester": "Manchester",
        "edinburgh": "Edinburgh",
        "bristol": "Bristol",
        "cambridge": "Cambridge",
        "oxford": "Oxford",
        "birmingham": "Birmingham",
        "leeds": "Leeds",
        "glasgow": "Glasgow",
        "belfast": "Belfast",
        "reading": "Reading",
    },
    states_and_regions=["england", "scotland", "wales", "northern ireland"],
)

CANADA_PROFILE = MarketProfile(
    country_code="ca",
    country_name="Canada",
    default_currency="CAD",
    currency_symbol="C$",
    timezone_name="America/Toronto",
    supported_pay_periods=["annual", "hourly"],
    structured_salary_is_annual_verified=True,
    structured_salary_note=(
        "Adzuna Canada structured salaries represent annual CAD values when non-predicted."
    ),
    city_aliases={
        "toronto": "Toronto, Ontario",
        "vancouver": "Vancouver, British Columbia",
        "montreal": "Montreal, Quebec",
        "ottawa": "Ottawa, Ontario",
        "calgary": "Calgary, Alberta",
        "waterloo": "Waterloo, Ontario",
        "edmonton": "Edmonton, Alberta",
        "halifax": "Halifax, Nova Scotia",
    },
    states_and_regions=[
        "ontario",
        "british columbia",
        "quebec",
        "alberta",
        "nova scotia",
        "manitoba",
    ],
)

AUSTRALIA_PROFILE = MarketProfile(
    country_code="au",
    country_name="Australia",
    default_currency="AUD",
    currency_symbol="A$",
    timezone_name="Australia/Sydney",
    supported_pay_periods=["annual", "hourly"],
    structured_salary_is_annual_verified=True,
    structured_salary_note=(
        "Adzuna Australia structured salaries represent annual AUD values when non-predicted."
    ),
    city_aliases={
        "sydney": "Sydney, New South Wales",
        "melbourne": "Melbourne, Victoria",
        "brisbane": "Brisbane, Queensland",
        "perth": "Perth, Western Australia",
        "adelaide": "Adelaide, South Australia",
        "canberra": "Canberra, ACT",
    },
    states_and_regions=[
        "new south wales",
        "victoria",
        "queensland",
        "western australia",
        "south australia",
    ],
)

UNSUPPORTED_MARKETS: dict[str, str] = {
    "berlin": "Germany",
    "germany": "Germany",
    "munich": "Germany",
    "paris": "France",
    "france": "France",
    "singapore": "Singapore",
    "dubai": "United Arab Emirates",
    "uae": "United Arab Emirates",
    "amsterdam": "Netherlands",
    "netherlands": "Netherlands",
    "tokyo": "Japan",
    "japan": "Japan",
    "seoul": "South Korea",
    "south korea": "South Korea",
    "riyadh": "Saudi Arabia",
    "zurich": "Switzerland",
    "ireland": "Ireland",
    "dublin": "Ireland",
}

MARKET_PROFILES: dict[str, MarketProfile] = {
    "in": INDIA_PROFILE,
    "us": US_PROFILE,
    "gb": UK_PROFILE,
    "ca": CANADA_PROFILE,
    "au": AUSTRALIA_PROFILE,
}

# Authoritative unsupported examples (strictly outside MARKET_PROFILES) for prompts/docs
UNSUPPORTED_MARKET_EXAMPLES: tuple[str, ...] = (
    "Germany",
    "France",
    "Singapore",
    "UAE",
    "Japan",
    "Switzerland",
)


def format_supported_markets_summary() -> list[str]:
    """Return authoritative supported market labels derived from MARKET_PROFILES."""
    return [
        f"{p.country_name} ({p.country_code}, {p.default_currency})"
        for p in MARKET_PROFILES.values()
    ]


def format_supported_markets_prompt_list() -> str:
    """Format MARKET_PROFILES cleanly for system prompts without hardcoded drift."""
    items = [
        f"{p.country_name} ['{p.country_code}', {p.default_currency}]"
        for p in MARKET_PROFILES.values()
    ]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f", and {items[-1]}"


def supported_markets_public_metadata() -> list[dict[str, str]]:
    """Return authoritative public /api/v1/config market metadata from MARKET_PROFILES."""
    return [
        {
            "code": p.country_code,
            "name": p.country_name,
            "default_currency": p.default_currency,
        }
        for p in MARKET_PROFILES.values()
    ]


def get_market_profile(country_code: str) -> MarketProfile:
    code = country_code.lower()
    if code not in MARKET_PROFILES:
        raise ValueError(
            f"Unsupported market country_code '{country_code}'. Supported: in, us, gb, ca, au."
        )
    return MARKET_PROFILES[code]


def _clean_token(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s,.-]", " ", text)).strip()


def resolve_location(
    raw_location: str,
    allow_state_wide: bool = False,
) -> tuple[LocationHierarchy | None, list[str]]:
    """Resolve raw location text into LocationHierarchy plus optional disambiguation choices.

    Returns (LocationHierarchy | None, disambiguation_options).
    - If state-only without `allow_state_wide`, returns scope_level='ambiguous' and city choices.
    - If city is ambiguous (e.g. Portland without state), returns scope_level='ambiguous' + choices.
    - If unsupported country/city (e.g. Berlin, Germany), returns country_code='unsupported'.
    """
    cleaned = _clean_token(raw_location)
    if not cleaned:
        return None, []
    lower = cleaned.lower()

    # Explicit "all of <state>" or "<state> statewide"
    statewide_match = re.match(r"^(?:all\s+of\s+|entire\s+|statewide\s+)(.+)$", lower)
    if statewide_match:
        allow_state_wide = True
        lower = statewide_match.group(1).strip()

    # Explicit remote + country (word-boundary matched so 'us' never matches 'australia'!)
    if "remote" in lower:
        if re.search(r"\b(?:india|inr)\b", lower):
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="Remote, India",
                    country_code="in",
                    country_name="India",
                    scope_level="remote_country",
                ),
                [],
            )
        if re.search(r"\b(?:us|usa|united\s+states|america)\b", lower):
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="Remote, United States",
                    country_code="us",
                    country_name="United States",
                    scope_level="remote_country",
                ),
                [],
            )
        if re.search(r"\b(?:uk|united\s+kingdom|britain|england|gb)\b", lower):
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="Remote, United Kingdom",
                    country_code="gb",
                    country_name="United Kingdom",
                    scope_level="remote_country",
                ),
                [],
            )
        if re.search(r"\b(?:canada|ca)\b", lower):
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="Remote, Canada",
                    country_code="ca",
                    country_name="Canada",
                    scope_level="remote_country",
                ),
                [],
            )
        if re.search(r"\b(?:australia|au)\b", lower):
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="Remote, Australia",
                    country_code="au",
                    country_name="Australia",
                    scope_level="remote_country",
                ),
                [],
            )

    # Check unsupported markets first (whole word match)
    parts = [p.strip().lower() for p in re.split(r"[,/]+", lower) if p.strip()]
    for part in parts:
        if part in UNSUPPORTED_MARKETS:
            country_name = UNSUPPORTED_MARKETS[part]
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=f"{cleaned} ({country_name})",
                    country_code="unsupported",
                    country_name=country_name,
                    scope_level="country",
                ),
                [],
            )

    # Check explicit city + state pair like "Austin, TX" or "Portland, OR" or "Bengaluru, India"
    if len(parts) >= 2:
        first, second = parts[0], parts[1]
        if second in US_STATE_ABBREVS:
            state_full = US_STATE_ABBREVS[second]
            city_norm = first.title()
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=f"{city_norm}, {state_full}, US",
                    city=city_norm,
                    state_or_region=state_full,
                    country_code="us",
                    country_name="United States",
                    scope_level="city",
                    alias_applied=(
                        f"{cleaned} -> {city_norm}, {state_full}, US"
                        if second != state_full.lower()
                        else None
                    ),
                ),
                [],
            )
        if second in US_PROFILE.states_and_regions or second in {"us", "usa", "united states"}:
            if first in US_PROFILE.city_aliases:
                canonical = US_PROFILE.city_aliases[first]
                city_part, *rest = [x.strip() for x in canonical.split(",")]
                state_part = (
                    rest[0]
                    if rest
                    else (second.title() if second not in {"us", "usa", "united states"} else None)
                )
                display = f"{city_part}, {state_part}, US" if state_part else f"{city_part}, US"
                return (
                    LocationHierarchy(
                        original_text=cleaned,
                        normalized_display=display,
                        city=city_part,
                        state_or_region=state_part,
                        country_code="us",
                        country_name="United States",
                        scope_level="city",
                        alias_applied=f"{cleaned} -> {display}"
                        if first != city_part.lower()
                        else None,
                    ),
                    [],
                )
            if first in US_PROFILE.ambiguous_cities and second in US_PROFILE.states_and_regions:
                city_norm = first.title()
                state_norm = second.title()
                return (
                    LocationHierarchy(
                        original_text=cleaned,
                        normalized_display=f"{city_norm}, {state_norm}, US",
                        city=city_norm,
                        state_or_region=state_norm,
                        country_code="us",
                        country_name="United States",
                        scope_level="city",
                    ),
                    [],
                )
            if first in US_PROFILE.states_and_regions and second in {"us", "usa", "united states"}:
                state_norm = first.title()
                if allow_state_wide:
                    return (
                        LocationHierarchy(
                            original_text=cleaned,
                            normalized_display=f"{state_norm}, US",
                            state_or_region=state_norm,
                            country_code="us",
                            country_name="United States",
                            scope_level="state",
                        ),
                        [],
                    )
                choices = STATE_MAJOR_CITIES.get(
                    first, [f"All of {state_norm}", f"Major metro in {state_norm}"]
                )
                return (
                    LocationHierarchy(
                        original_text=cleaned,
                        normalized_display=f"{state_norm}, US",
                        state_or_region=state_norm,
                        country_code="us",
                        country_name="United States",
                        scope_level="ambiguous",
                    ),
                    choices,
                )
            city_norm = first.title()
            state_norm = second.title() if second not in {"us", "usa", "united states"} else None
            display = f"{city_norm}, {state_norm}, US" if state_norm else f"{city_norm}, US"
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=display,
                    city=city_norm,
                    state_or_region=state_norm,
                    country_code="us",
                    country_name="United States",
                    scope_level="city",
                ),
                [],
            )

        if second in {"india", "in"} or second in INDIA_PROFILE.states_and_regions:
            canonical_city = INDIA_PROFILE.city_aliases.get(first, first.title())
            alias_note = (
                f"{first.title()} -> {canonical_city}"
                if first in INDIA_PROFILE.city_aliases and first != canonical_city.lower()
                else None
            )
            state_part = second.title() if second in INDIA_PROFILE.states_and_regions else None
            display = (
                f"{canonical_city}, {state_part}, India"
                if state_part
                else f"{canonical_city}, India"
            )
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=display,
                    city=canonical_city,
                    state_or_region=state_part,
                    country_code="in",
                    country_name="India",
                    scope_level="city",
                    alias_applied=alias_note,
                ),
                [],
            )

        if (
            second in {"uk", "united kingdom", "gb", "britain"}
            or second in UK_PROFILE.states_and_regions
        ):
            city_norm = UK_PROFILE.city_aliases.get(first, first.title())
            region_part = second.title() if second in UK_PROFILE.states_and_regions else None
            display = f"{city_norm}, {region_part}, UK" if region_part else f"{city_norm}, UK"
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=display,
                    city=city_norm,
                    state_or_region=region_part,
                    country_code="gb",
                    country_name="United Kingdom",
                    scope_level="city",
                ),
                [],
            )

        ca_prov_map = {
            "on": "Ontario",
            "bc": "British Columbia",
            "qc": "Quebec",
            "ab": "Alberta",
            "ns": "Nova Scotia",
            "mb": "Manitoba",
        }
        if (
            second in {"canada", "ca"}
            or second in CANADA_PROFILE.states_and_regions
            or second in ca_prov_map
        ):
            canonical_ca = CANADA_PROFILE.city_aliases.get(first)
            if canonical_ca:
                city_norm, *rest = [x.strip() for x in canonical_ca.split(",")]
                prov_part = rest[0] if rest else None
            else:
                city_norm = first.title()
                prov_part = (
                    ca_prov_map[second]
                    if second in ca_prov_map
                    else (second.title() if second in CANADA_PROFILE.states_and_regions else None)
                )
            display = f"{city_norm}, {prov_part}, Canada" if prov_part else f"{city_norm}, Canada"
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=display,
                    city=city_norm,
                    state_or_region=prov_part,
                    country_code="ca",
                    country_name="Canada",
                    scope_level="city",
                ),
                [],
            )

        au_state_map = {
            "nsw": "New South Wales",
            "vic": "Victoria",
            "qld": "Queensland",
            "wa": "Western Australia",
            "sa": "South Australia",
            "act": "ACT",
        }
        if (
            second in {"australia", "au"}
            or second in AUSTRALIA_PROFILE.states_and_regions
            or second in au_state_map
        ):
            canonical_au = AUSTRALIA_PROFILE.city_aliases.get(first)
            if canonical_au:
                city_norm, *rest = [x.strip() for x in canonical_au.split(",")]
                state_part = rest[0] if rest else None
            else:
                city_norm = first.title()
                state_part = (
                    au_state_map[second]
                    if second in au_state_map
                    else (
                        second.title() if second in AUSTRALIA_PROFILE.states_and_regions else None
                    )
                )
            display = (
                f"{city_norm}, {state_part}, Australia" if state_part else f"{city_norm}, Australia"
            )
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=display,
                    city=city_norm,
                    state_or_region=state_part,
                    country_code="au",
                    country_name="Australia",
                    scope_level="city",
                ),
                [],
            )

    # Single token checks
    single = parts[0] if parts else lower

    # India city aliases (e.g. Bangalore -> Bengaluru, India)
    if single in INDIA_PROFILE.city_aliases:
        canonical_city = INDIA_PROFILE.city_aliases[single]
        alias_note = (
            f"{cleaned} -> {canonical_city}, India" if single != canonical_city.lower() else None
        )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=f"{canonical_city}, India",
                city=canonical_city,
                country_code="in",
                country_name="India",
                scope_level="city",
                alias_applied=alias_note,
            ),
            [],
        )

    # US ambiguous cities (e.g. Portland, Springfield)
    if single in US_PROFILE.ambiguous_cities:
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=cleaned.title(),
                city=cleaned.title(),
                country_code="us",
                country_name="United States",
                scope_level="ambiguous",
            ),
            US_PROFILE.ambiguous_cities[single],
        )

    # India ambiguous cities
    if single in INDIA_PROFILE.ambiguous_cities:
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=cleaned.title(),
                city=cleaned.title(),
                country_code="in",
                country_name="India",
                scope_level="ambiguous",
            ),
            INDIA_PROFILE.ambiguous_cities[single],
        )

    # Unambiguous US cities (e.g. Austin, Seattle, San Francisco, NYC)
    if single in US_PROFILE.city_aliases:
        canonical = US_PROFILE.city_aliases[single]
        city_part, *rest = [x.strip() for x in canonical.split(",")]
        state_part = rest[0] if rest else None
        display = f"{city_part}, {state_part}, US" if state_part else f"{city_part}, US"
        alias_note = f"{cleaned} -> {display}" if single != city_part.lower() else None
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=display,
                city=city_part,
                state_or_region=state_part,
                country_code="us",
                country_name="United States",
                scope_level="city",
                alias_applied=alias_note,
            ),
            [],
        )

    # US state-only (e.g. "Texas", "TX", "California")
    state_from_abbrev = US_STATE_ABBREVS.get(single)
    state_lower = state_from_abbrev.lower() if state_from_abbrev else single
    if state_lower in US_PROFILE.states_and_regions:
        state_title = state_lower.title()
        if allow_state_wide:
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=f"{state_title}, US",
                    state_or_region=state_title,
                    country_code="us",
                    country_name="United States",
                    scope_level="state",
                ),
                [],
            )
        choices = STATE_MAJOR_CITIES.get(
            state_lower, [f"All of {state_title}", f"Specify a city in {state_title}"]
        )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=f"{state_title}, US",
                state_or_region=state_title,
                country_code="us",
                country_name="United States",
                scope_level="ambiguous",
            ),
            choices,
        )

    # India state-only (e.g. "Karnataka", "Maharashtra")
    if single in INDIA_PROFILE.states_and_regions:
        state_title = single.title()
        if allow_state_wide:
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display=f"{state_title}, India",
                    state_or_region=state_title,
                    country_code="in",
                    country_name="India",
                    scope_level="state",
                ),
                [],
            )
        choices = STATE_MAJOR_CITIES.get(
            single, [f"All of {state_title}", f"Specify a city in {state_title}"]
        )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=f"{state_title}, India",
                state_or_region=state_title,
                country_code="in",
                country_name="India",
                scope_level="ambiguous",
            ),
            choices,
        )

    # Country-level only ("India", "US", "USA", "United States")
    if single in {"india", "in"}:
        if allow_state_wide:
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="India",
                    country_code="in",
                    country_name="India",
                    scope_level="country",
                ),
                [],
            )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display="India",
                country_code="in",
                country_name="India",
                scope_level="ambiguous",
            ),
            ["All of India", "Bengaluru", "Mumbai", "Hyderabad", "Pune"],
        )
    if single in {"us", "usa", "united states"}:
        if allow_state_wide:
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="United States",
                    country_code="us",
                    country_name="United States",
                    scope_level="country",
                ),
                [],
            )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display="United States",
                country_code="us",
                country_name="United States",
                scope_level="ambiguous",
            ),
            [
                "All of United States",
                "Austin, Texas",
                "San Francisco, California",
                "New York, New York",
            ],
        )

    # Check UK, Canada & Australia cities and countries
    if single in UK_PROFILE.city_aliases:
        city_name = UK_PROFILE.city_aliases[single]
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=f"{city_name}, UK",
                city=city_name,
                country_code="gb",
                country_name="United Kingdom",
                scope_level="city",
            ),
            [],
        )
    if single in CANADA_PROFILE.city_aliases:
        canonical = CANADA_PROFILE.city_aliases[single]
        city_part, *rest = [x.strip() for x in canonical.split(",")]
        prov = rest[0] if rest else None
        display = f"{city_part}, {prov}, Canada" if prov else f"{city_part}, Canada"
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=display,
                city=city_part,
                state_or_region=prov,
                country_code="ca",
                country_name="Canada",
                scope_level="city",
            ),
            [],
        )
    if single in AUSTRALIA_PROFILE.city_aliases:
        canonical = AUSTRALIA_PROFILE.city_aliases[single]
        city_part, *rest = [x.strip() for x in canonical.split(",")]
        state_p = rest[0] if rest else None
        display = f"{city_part}, {state_p}, Australia" if state_p else f"{city_part}, Australia"
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display=display,
                city=city_part,
                state_or_region=state_p,
                country_code="au",
                country_name="Australia",
                scope_level="city",
            ),
            [],
        )

    if single in {"uk", "united kingdom", "gb", "britain", "england"}:
        if allow_state_wide:
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="United Kingdom",
                    country_code="gb",
                    country_name="United Kingdom",
                    scope_level="country",
                ),
                [],
            )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display="United Kingdom",
                country_code="gb",
                country_name="United Kingdom",
                scope_level="ambiguous",
            ),
            ["All of United Kingdom", "London", "Manchester", "Edinburgh", "Bristol"],
        )
    if single in {"canada", "ca"}:
        if allow_state_wide:
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="Canada",
                    country_code="ca",
                    country_name="Canada",
                    scope_level="country",
                ),
                [],
            )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display="Canada",
                country_code="ca",
                country_name="Canada",
                scope_level="ambiguous",
            ),
            ["All of Canada", "Toronto", "Vancouver", "Montreal", "Ottawa"],
        )
    if single in {"australia", "au"}:
        if allow_state_wide:
            return (
                LocationHierarchy(
                    original_text=cleaned,
                    normalized_display="Australia",
                    country_code="au",
                    country_name="Australia",
                    scope_level="country",
                ),
                [],
            )
        return (
            LocationHierarchy(
                original_text=cleaned,
                normalized_display="Australia",
                country_code="au",
                country_name="Australia",
                scope_level="ambiguous",
            ),
            ["All of Australia", "Sydney", "Melbourne", "Brisbane", "Perth"],
        )

    return None, []
