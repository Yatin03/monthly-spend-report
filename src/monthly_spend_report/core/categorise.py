"""Editable category rules. First matching rule wins; unclear items stay Uncategorised."""

from __future__ import annotations

import re
from dataclasses import dataclass

from monthly_spend_report.core.fees import fee_type
from monthly_spend_report.core.types import normalise_description

UNCATEGORISED = "Uncategorised"
PEOPLE = "Payments to people"
RAILS = {"UPI", "NEFT", "IMPS", "RTGS", "POS", "DR", "CR", "P2A", "P2M", "ECOM"}
BUSINESS_WORDS = set(
    "STORE STORES MART SHOP TRADERS TRADING ENTERPRISES SERVICES SOLUTIONS LTD LIMITED PVT LLP "
    "INDIA FOODS KITCHEN HOTEL MEDICAL MEDICALS ELECTRONICS FASHION SUPERMARKET BAKERY SALON "
    "GYM SCHOOL CLINIC HOSPITAL TECH ONLINE PAY BILL".split()
)

NO_PAYEE = "UPI, no name given"
NO_NAME = frozenset({NO_PAYEE, "UNKNOWN"})  # payments to anyone, never one merchant
UPI_WORDS = set(
    "MOB PAYMENT PAY PAID SENT FROM TO VIA USING FOR ON BY PH PHONE PHONEPE GPAY GOOGLE PAYTM BHIM "
    "CRED COLLECT INTENT REQUEST NA NO REMARKS REMARK BANK LTD LIMITED HDFC ICICI AXIS SBI KOTAK "
    "YES IDFC FIRST FEDERAL INDUSIND RBL STATE UNION CANARA BARODA PUNJAB "
    "NATIONAL OF INDIA".split()
)


@dataclass(frozen=True, slots=True)
class Rule:
    pattern: str  # uppercase words of the normalised description
    category: str


# Order matters: the first match wins, so Amazon Prime comes before Amazon. A name with * also
# matches when a bank glues more letters to it, as in SWIGGYLIMITED. Leave out any name that could
# mean two things: an unclear merchant stays Uncategorised.
_KNOWN: tuple[tuple[str, str], ...] = (
    (
        "Subscriptions",
        "AMAZON PRIME*, PRIME VIDEO, NETFLIX*, SPOTIFY*, YOUTUBE*, HOTSTAR*, JIOHOTSTAR*, SONYLIV*,"
        "ZEE5, AUDIBLE*, GOOGLE ONE, GOOGLE PLAY*, GOOGLE STORAGE, ICLOUD*, APPLE MUSIC,"
        "APPLE.COM/BILL, APPLE COM BILL, APPLE SERVICES, MICROSOFT*, ADOBE, DROPBOX*, GITHUB*,"
        "NOTION, CANVA, FIGMA, OPENAI*, CHATGPT*, CLAUDE.AI, ANTHROPIC*, LINKEDIN*, JIOSAAVN*,"
        "GAANA, TRUECALLER*",
    ),
    (
        "Groceries",
        "INSTAMART*, SWIGGYINSTAMART*, BIGBASKET*, BIG BASKET, BLINKIT*, GROFERS*, ZEPTO*, DMART,"
        "D MART, AVENUE SUPERMARTS*, JIOMART*, RELIANCE FRESH, RELIANCE SMART*, RELIANCE RETAIL,"
        "STAR BAZAAR, SPENCERS*, RATNADEEP*, NATURES BASKET, LICIOUS*, COUNTRY DELIGHT*,"
        "MILKBASKET*, SUPERMARKET*, SUPER MARKET, HYPERMARKET*, GROCERY*, GROCERIES, KIRANA*,"
        "PROVISION STORE, VEGETABLE*",
    ),
    (
        "Dining",
        "SWIGGY*, ZOMATO*, RESTAURANT*, CAFE, COFFEE*, STARBUCKS*, CHAAYOS*, CHAI POINT,"
        "DOMINOS*, DOMINO S, PIZZA*, MCDONALD*, KFC, BURGER*, SUBWAY, BARBEQUE*, HALDIRAM*,"
        "BIRYANI*, BAKERY, EATCLUB*, FAASOS*, BOX8, DHABA, EATERY, FOOD COURT, ICE CREAM",
    ),
    (
        "Shopping",
        "AMAZON*, AMZN*, FLIPKART*, MYNTRA*, AJIO, NYKAA*, MEESHO*, TATA CLIQ, TATACLIQ*,"
        "SNAPDEAL*, CROMA, RELIANCE DIGITAL, VIJAY SALES, IKEA, DECATHLON*, LENSKART*, FIRSTCRY*,"
        "PEPPERFRY*, WESTSIDE*, ZUDIO, PANTALOONS*, SHOPPERS STOP*, LIFESTYLE*, MAX FASHION,"
        "RELIANCE TRENDS, H&M, ZARA, UNIQLO*, BATA, NIKE, ADIDAS*, PUMA, TANISHQ*, CARATLANE*,"
        "JEWELLER*, TITAN, HOME CENTRE, APPLE STORE, SAMSUNG*, PURPLLE*",
    ),
    (
        "Travel",
        "UBER, UBERINDIA*, OLA, OLA CABS, OLACABS*, RAPIDO*, NAMMA YATRI*, BLUSMART*, IRCTC*,"
        "MAKEMYTRIP*, MAKE MY TRIP, GOIBIBO*, CLEARTRIP*, EASEMYTRIP*, YATRA, IXIGO*, REDBUS*,"
        "ABHIBUS*, INDIGO, INTERGLOBE*, AIR INDIA*, AKASA*, SPICEJET*, VISTARA*, OYO, AIRBNB*,"
        "BOOKING.COM, AGODA*, FASTAG*, TOLL, PARKING, METRO RAIL*, DMRC, BMRCL, KSRTC, MSRTC",
    ),
    (
        "Fuel",
        "PETROL*, INDIAN OIL, INDIANOIL*, HPCL, BPCL, IOCL, NAYARA*, SHELL, FILLING STATION,"
        "FUEL STATION, FUELS",
    ),
    (
        "Health",
        "PHARMEASY*, APOLLO, APOLLOPHARMACY*, PHARMACY, PHARMA, 1MG, NETMEDS*, MEDPLUS*, PRACTO*,"
        "MEDICALS, MEDICAL STORE, HOSPITAL, HOSPITALS, CLINIC, DIAGNOSTIC*, PATHLABS*, DENTAL,"
        "CULTFIT*, CULT FIT, CUREFIT*",
    ),
    (
        "Bills",
        "AIRTEL*, JIO, RELIANCE JIO*, VODAFONE*, BSNL, ACT FIBERNET*, HATHWAY*, TATA PLAY,"
        "TATAPLAY*, TATASKY*, DISH TV, DTH, BROADBAND*, ELECTRICITY*, BESCOM*, TANGEDCO*, MSEDCL,"
        "MAHADISCOM*, BSES, TATA POWER*, TORRENT POWER, UPPCL, KSEB, APSPDCL, TSSPDCL, TGSPDCL,"
        "PSPCL, INDANE, BHARAT GAS, HP GAS, MAHANAGAR GAS, INDRAPRASTHA GAS, BWSSB, RECHARGE,"
        "POSTPAID*",
    ),
    (
        "Insurance",
        "LIC, LIFE INSURANCE, INSURANCE*, POLICYBAZAAR*, HDFC LIFE, HDFC ERGO, ICICI LOMBARD,"
        "ICICI PRU*, SBI LIFE, MAX LIFE, STAR HEALTH, NIVA BUPA, ACKO, BAJAJ ALLIANZ",
    ),
    (
        "Investments",
        "ZERODHA*, GROWW*, KUVERA*, UPSTOX*, ANGEL ONE, ANGELONE*, INDMONEY*, SMALLCASE*, ETMONEY*,"
        "MUTUAL FUND*, SIP, NPS, PPF, ICCL, INDIAN CLEARING CORP*, NSE CLEARING",
    ),
    (
        "Loans and EMIs",
        "EMI, LOAN, BAJAJ FINANCE*, BAJAJ FINSERV*, HDB FINANCIAL*, MUTHOOT*, MANAPPURAM*,LAZYPAY*",
    ),
    (
        "Education",
        "SCHOOL, COLLEGE, UNIVERSITY, TUITION*, UDEMY*, COURSERA*, UNACADEMY*, PHYSICSWALLAH*",
    ),
    ("Entertainment", "BOOKMYSHOW*, BOOK MY SHOW, PVR, INOX, PVRINOX*, CINEPOLIS*, CINEMAS*"),
    ("Personal care", "SALON, SPA, PARLOUR, URBAN COMPANY, URBANCOMPANY*, URBANCLAP*"),
    ("Taxes", "INCOME TAX*, CBDT, ADVANCE TAX, PROPERTY TAX"),
    (
        "Cash",
        "ATM WDL, ATM CASH, ATM WITHDRAWAL, CASH WITHDRAWAL, CASH WDL, NWD, ATW",
    ),
    ("Rent", "RENT, HOUSE RENT"),
)
DEFAULT_RULES: tuple[Rule, ...] = tuple(
    Rule(name.strip(), category) for category, names in _KNOWN for name in names.split(",")
)


def _matches(pattern: str, text: str) -> bool:
    """Match whole words only, so RENT does not match CURRENT. A last * allows more letters."""
    end = "" if pattern.endswith("*") else "(?![A-Z0-9])"
    name = re.escape(pattern.rstrip("*"))
    return re.search(rf"(?:(?<![A-Z0-9])|(?<=WWW)){name}{end}", text) is not None


def categorise(description: str, own: tuple[Rule, ...] = ()) -> str:
    """The user's rules first, then fees, then known merchants, then people.

    A rule covers only the exact name the user labelled, never a longer one that contains it.
    """
    text, merchant = normalise_description(description), merchant_of(description)
    for rule in own:
        if rule.pattern == merchant:
            return rule.category
    if fee_type(text):
        return "Fees"
    for rule in DEFAULT_RULES:
        if _matches(rule.pattern, text):
            return rule.category
    if looks_like_person(text):
        return PEOPLE
    return UNCATEGORISED


def looks_like_person(text: str) -> bool:
    """A UPI payment to one to three plain words with no business word in them.

    Anything else stays Uncategorised: an unclear payee is never guessed.
    """
    if not _matches("UPI", text):
        return False
    words = _name_words(text)
    if "MOB" in words or UPI_WORDS.issuperset(words):  # UPI/MOB/ is followed by a remark
        return False
    return 1 <= len(words) <= 3 and not BUSINESS_WORDS & set(words)


def _name_words(description: str) -> list[str]:
    parts = re.split(r"[\s/*|:_-]+", normalise_description(description))
    return [
        w
        for w in parts
        if w and w not in RAILS and "@" not in w and not re.search(r"[\d\u2022]", w)
    ]


def merchant_of(description: str) -> str:
    """Rough merchant name: first two words, without payment rails or reference numbers.

    A UPI line also says which app or bank sent it. Without that, "Payment from PhonePe" would
    be the merchant of half the statement. Some banks print no payee at all.
    """
    words = _name_words(description)
    if _matches("UPI", normalise_description(description)):
        if named := [w for w in words if w not in UPI_WORDS]:
            words = named
        elif handle := re.search(r"([A-Z][A-Z.]{2,})[\w.-]*@", normalise_description(description)):
            words = [handle[1].strip(".")]
        elif len(words) != 1 or words == ["MOB"]:
            return NO_PAYEE
    return " ".join(words[:2]) or "UNKNOWN"
