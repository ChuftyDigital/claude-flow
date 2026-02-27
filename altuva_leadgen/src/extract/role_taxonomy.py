"""Role taxonomy and classification for lead intelligence."""
from enum import Enum
from typing import Optional
import re
import unicodedata


class RoleBucket(str, Enum):
    A_STRUCTURED_CREDIT = "A_structured_credit"
    B_BOARD = "B_board"
    B_C_SUITE = "B_c_suite"
    B_PARTNER_OWNER = "B_partner_owner"
    UNKNOWN = "unknown"


class RoleTaxonomy:
    """Classifies roles into buckets with structured credit detection."""

    STRUCTURED_CREDIT_TITLE_PATTERNS = [
        re.compile(r"\bstructured\s+credit\b", re.IGNORECASE),
        re.compile(r"\bsecuritized\s+products?\b", re.IGNORECASE),
        re.compile(r"\bsecuritisation\b", re.IGNORECASE),
        re.compile(r"\bsecuritization\b", re.IGNORECASE),
        re.compile(r"\b(asset[\s\-]backed|asset[\s\-]back)\b", re.IGNORECASE),
        re.compile(r"\babs\b", re.IGNORECASE),
        re.compile(r"\brmbs\b", re.IGNORECASE),
        re.compile(r"\bcmbs\b", re.IGNORECASE),
        re.compile(r"\bmortgage[\s\-]backed\b", re.IGNORECASE),
        re.compile(r"\bmortgage\s+(securities|products?|finance|investments?)\b", re.IGNORECASE),
        re.compile(r"\bclo\b", re.IGNORECASE),
        re.compile(r"\bcdo\b", re.IGNORECASE),
        re.compile(r"\bstructured\s+finance\b", re.IGNORECASE),
        re.compile(r"\bstructured\s+products?\b", re.IGNORECASE),
        re.compile(r"\bcredit\s+markets?\b", re.IGNORECASE),
        re.compile(r"\bfixed\s+income\b", re.IGNORECASE),
        re.compile(r"\beveraged\s+finance\b", re.IGNORECASE),
        re.compile(r"\bleverage[d]?\s+loan\b", re.IGNORECASE),
        re.compile(r"\bspecialty\s+finance\b", re.IGNORECASE),
        re.compile(r"\bdirect\s+lending\b", re.IGNORECASE),
        re.compile(r"\bcredit\s+risk\s+(transfer|management)\b", re.IGNORECASE),
        re.compile(r"\bwhole\s+loan\b", re.IGNORECASE),
        re.compile(r"\bresidential\s+mortgage\b", re.IGNORECASE),
        re.compile(r"\bcommercial\s+(real\s+estate\s+)?mortgage\b", re.IGNORECASE),
        re.compile(r"\bcollaterali[sz]ed\s+loan\b", re.IGNORECASE),
        re.compile(r"\bnon[\s\-]agency\b", re.IGNORECASE),
        re.compile(r"\bagency\s+mbs\b", re.IGNORECASE),
        re.compile(r"\bmortgage\s+servic\b", re.IGNORECASE),
        re.compile(r"\bsecured\s+(debt|lending|credit)\b", re.IGNORECASE),
        re.compile(r"\bcredit\s+(portfolio|strategies|strategy)\b", re.IGNORECASE),
    ]

    BOARD_TITLE_PATTERNS = [
        re.compile(r"\bboard\s+(member|director|advisor)\b", re.IGNORECASE),
        re.compile(r"\bnon[\s\-]?executive\s+director\b", re.IGNORECASE),
        re.compile(r"\bindependent\s+director\b", re.IGNORECASE),
        re.compile(r"\bchairman\b", re.IGNORECASE),
        re.compile(r"\bchairwoman\b", re.IGNORECASE),
        re.compile(r"\bchair(person)?\b", re.IGNORECASE),
        re.compile(r"\bvice\s+chair(man|woman|person)?\b", re.IGNORECASE),
        re.compile(r"\bexecutive\s+(chair|chairman|chairwoman)\b", re.IGNORECASE),
        re.compile(r"\blead\s+(independent\s+)?director\b", re.IGNORECASE),
        re.compile(r"\btrustee\b", re.IGNORECASE),
        re.compile(r"\bboard\s+observer\b", re.IGNORECASE),
        re.compile(r"\bsupervisory\s+board\b", re.IGNORECASE),
        re.compile(r"\bdirector,?\s*(class\s+[abc]|class\s+[iivx]+)\b", re.IGNORECASE),
    ]

    C_SUITE_PATTERNS = [
        re.compile(r"\bchief\s+executive\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+financial\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+operating\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+investment\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+risk\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+legal\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+technology\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+compliance\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+credit\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+portfolio\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+strategy\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+analytics\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+data\s+officer\b", re.IGNORECASE),
        re.compile(r"\bchief\s+people\s+officer\b", re.IGNORECASE),
        re.compile(r"\b(?<!\w)c[ef]o\b", re.IGNORECASE),
        re.compile(r"\b(?<!\w)c[orit]o\b", re.IGNORECASE),
        re.compile(r"\b(?<!\w)cco\b", re.IGNORECASE),
        re.compile(r"\b(?<!\w)cpo\b", re.IGNORECASE),
        re.compile(r"\b(?<!\w)clo\b(?!\s+(tranche|note|debt))", re.IGNORECASE),
        re.compile(r"\b(?<!\w)cto\b", re.IGNORECASE),
        re.compile(r"\bpresident\b(?!\s+(of\s+the\s+)?board)", re.IGNORECASE),
        re.compile(r"\bmanaging\s+director\b", re.IGNORECASE),
        re.compile(r"\bmanaging\s+partner\b", re.IGNORECASE),
        re.compile(r"\bsenior\s+managing\s+director\b", re.IGNORECASE),
        re.compile(r"\bexecutive\s+vice\s+president\b", re.IGNORECASE),
        re.compile(r"\bsenior\s+vice\s+president\b", re.IGNORECASE),
        re.compile(r"\bgroup\s+(chief|managing)\b", re.IGNORECASE),
        re.compile(r"\bhead\s+of\s+(firm|group|company|enterprise)\b", re.IGNORECASE),
    ]

    PARTNER_OWNER_PATTERNS = [
        re.compile(r"\bfounding\s+partner\b", re.IGNORECASE),
        re.compile(r"\bsenior\s+partner\b", re.IGNORECASE),
        re.compile(r"\bgeneral\s+partner\b", re.IGNORECASE),
        re.compile(r"\blimited\s+partner\b", re.IGNORECASE),
        re.compile(r"\bmanaging\s+member\b", re.IGNORECASE),
        re.compile(r"\b(?<!\w)partner\b", re.IGNORECASE),
        re.compile(r"\bco[\s\-]?founder\b", re.IGNORECASE),
        re.compile(r"\bfounder\b", re.IGNORECASE),
        re.compile(r"\bowner\b", re.IGNORECASE),
        re.compile(r"\bprincipal\b", re.IGNORECASE),
        re.compile(r"\bco[\s\-]?owner\b", re.IGNORECASE),
        re.compile(r"\bsole\s+proprietor\b", re.IGNORECASE),
        re.compile(r"\bequity\s+partner\b", re.IGNORECASE),
    ]

    EXCLUSION_PATTERNS = [
        re.compile(r"\bhuman\s+resources?\b", re.IGNORECASE),
        re.compile(r"\b(?<!\w)hr\b(?!\s+officer)", re.IGNORECASE),
        re.compile(r"\brecruiting\b", re.IGNORECASE),
        re.compile(r"\brecruitment\b", re.IGNORECASE),
        re.compile(r"\btalent\s+acquisition\b", re.IGNORECASE),
        re.compile(r"\bmarketing\s+(manager|coordinator|specialist|analyst|associate|director(?!\s+(of\s+)?structured))\b", re.IGNORECASE),
        re.compile(r"\bdigital\s+marketing\b", re.IGNORECASE),
        re.compile(r"\bsocial\s+media\b", re.IGNORECASE),
        re.compile(r"\badministrative\s+assistant\b", re.IGNORECASE),
        re.compile(r"\breceptionist\b", re.IGNORECASE),
        re.compile(r"\boffice\s+manager\b", re.IGNORECASE),
        re.compile(r"\bit\s+support\b", re.IGNORECASE),
        re.compile(r"\bhelpdesk\b", re.IGNORECASE),
        re.compile(r"\bsales\s+(representative|associate|coordinator|executive)(?!\s+(structured|credit|securiti))\b", re.IGNORECASE),
        re.compile(r"\baccount\s+manager(?!\s*(,\s*structured|\s*credit|\s*securiti))\b", re.IGNORECASE),
        re.compile(r"\bcustomer\s+(service|success|support)\b", re.IGNORECASE),
        re.compile(r"\bintern\b", re.IGNORECASE),
        re.compile(r"\bjanitor\b", re.IGNORECASE),
        re.compile(r"\bjanatorial\b", re.IGNORECASE),
        re.compile(r"\bentry[\s\-]level\b", re.IGNORECASE),
    ]

    SENIORITY_KEYWORDS = {
        5: [
            re.compile(r"\bchief\b", re.IGNORECASE),
            re.compile(r"\bchairman\b", re.IGNORECASE),
            re.compile(r"\bchairwoman\b", re.IGNORECASE),
            re.compile(r"\bchair\b", re.IGNORECASE),
            re.compile(r"\bpresident\b", re.IGNORECASE),
            re.compile(r"\bfounder\b", re.IGNORECASE),
            re.compile(r"\bowner\b", re.IGNORECASE),
            re.compile(r"\bgeneral\s+partner\b", re.IGNORECASE),
        ],
        4: [
            re.compile(r"\bmanaging\s+(director|partner|member)\b", re.IGNORECASE),
            re.compile(r"\bsenior\s+managing\s+director\b", re.IGNORECASE),
            re.compile(r"\bexecutive\s+vice\s+president\b", re.IGNORECASE),
            re.compile(r"\bsenior\s+vice\s+president\b", re.IGNORECASE),
            re.compile(r"\bpartner\b", re.IGNORECASE),
            re.compile(r"\bprincipal\b", re.IGNORECASE),
        ],
        3: [
            re.compile(r"\bvice\s+president\b", re.IGNORECASE),
            re.compile(r"\bdirector\b", re.IGNORECASE),
            re.compile(r"\bhead\s+of\b", re.IGNORECASE),
            re.compile(r"\bportfolio\s+manager\b", re.IGNORECASE),
        ],
        2: [
            re.compile(r"\bsenior\b", re.IGNORECASE),
            re.compile(r"\blead\b", re.IGNORECASE),
            re.compile(r"\bmanager\b", re.IGNORECASE),
        ],
        1: [
            re.compile(r"\banalyst\b", re.IGNORECASE),
            re.compile(r"\bassociate\b", re.IGNORECASE),
            re.compile(r"\bspecialist\b", re.IGNORECASE),
        ],
    }

    DIVISION_PATTERNS = {
        "Structured Credit": re.compile(r"\bstructured\s+(credit|finance|products?)\b", re.IGNORECASE),
        "Fixed Income": re.compile(r"\bfixed\s+income\b", re.IGNORECASE),
        "ABS/MBS": re.compile(r"\b(abs|mbs|rmbs|cmbs)\b", re.IGNORECASE),
        "CLO": re.compile(r"\bclo\b", re.IGNORECASE),
        "Mortgage": re.compile(r"\bmortgage\b", re.IGNORECASE),
        "Leveraged Finance": re.compile(r"\beveraged\s+finance\b", re.IGNORECASE),
        "Credit Markets": re.compile(r"\bcredit\s+markets?\b", re.IGNORECASE),
        "Securitization": re.compile(r"\bsecuriti[sz]ation\b", re.IGNORECASE),
        "Risk": re.compile(r"\brisk\b", re.IGNORECASE),
        "Legal": re.compile(r"\blegal\b", re.IGNORECASE),
        "Technology": re.compile(r"\btechnology\b", re.IGNORECASE),
        "Operations": re.compile(r"\boperations?\b", re.IGNORECASE),
        "Finance": re.compile(r"\bfinance\b", re.IGNORECASE),
        "Investment": re.compile(r"\binvestment\b", re.IGNORECASE),
        "Portfolio": re.compile(r"\bportfolio\b", re.IGNORECASE),
    }

    def classify_role(self, title: str, firm_target_type: str = "") -> RoleBucket:
        """Classify a job title into a role bucket.

        Args:
            title: The job title string to classify.
            firm_target_type: Target type of the firm (e.g., 'group_a', 'group_b').

        Returns:
            A RoleBucket enum value.
        """
        if not title or not isinstance(title, str):
            return RoleBucket.UNKNOWN

        if self.is_exclusion(title):
            return RoleBucket.UNKNOWN

        if self.is_structured_credit_role(title):
            return RoleBucket.A_STRUCTURED_CREDIT

        for pattern in self.BOARD_TITLE_PATTERNS:
            if pattern.search(title):
                return RoleBucket.B_BOARD

        for pattern in self.C_SUITE_PATTERNS:
            if pattern.search(title):
                return RoleBucket.B_C_SUITE

        for pattern in self.PARTNER_OWNER_PATTERNS:
            if pattern.search(title):
                return RoleBucket.B_PARTNER_OWNER

        return RoleBucket.UNKNOWN

    def is_exclusion(self, title: str) -> bool:
        """Check whether a title matches exclusion patterns.

        Args:
            title: The job title to test.

        Returns:
            True if the role should be excluded, False otherwise.
        """
        if not title:
            return False
        for pattern in self.EXCLUSION_PATTERNS:
            if pattern.search(title):
                return True
        return False

    def is_structured_credit_role(self, title: str) -> bool:
        """Determine whether a title indicates a structured credit role.

        Args:
            title: The job title to test.

        Returns:
            True if the title matches structured credit patterns.
        """
        if not title:
            return False
        for pattern in self.STRUCTURED_CREDIT_TITLE_PATTERNS:
            if pattern.search(title):
                return True
        return False

    def get_seniority_level(self, title: str) -> int:
        """Return seniority level from 0 (unknown) to 5 (most senior).

        Args:
            title: The job title string.

        Returns:
            Integer seniority level 0-5.
        """
        if not title:
            return 0
        for level in sorted(self.SENIORITY_KEYWORDS.keys(), reverse=True):
            for pattern in self.SENIORITY_KEYWORDS[level]:
                if pattern.search(title):
                    return level
        return 0

    def extract_division(self, title: str) -> Optional[str]:
        """Extract a division or focus area from the job title.

        Args:
            title: The job title string.

        Returns:
            Division name string or None if not detected.
        """
        if not title:
            return None
        for division_name, pattern in self.DIVISION_PATTERNS.items():
            if pattern.search(title):
                return division_name
        return None
