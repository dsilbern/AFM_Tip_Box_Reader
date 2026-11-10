"""
Manufacturer-specific AFM parsing rules.

Stage 1:
- Manufacturer detection
- Manufacturer information
- Coating detection
- Material hints
- Colloidal metadata

Readouts remain in core.parse().
"""

import re


# ==========================================================
# Manufacturer Detection
# ==========================================================

KNOWN_MANUFACTURERS = {

    "nanosensors": [
        "nanosensors"
    ],

    "nanoandmore": [
        "nanoandmore",
        "nanoandmore gmbh"
    ],

    "budgetsensors": [
        "budgetsensors"
    ],

    "anasys": [
        "anasys",
        "nanoir"
    ],

    "opus": [
        "opus"
    ],

    "mikromasch": [
        "umasch",
        "µmasch",
        "mikromasch"
    ],

    "asylum": [
        "asylum research",
        "oxford instruments"
    ],

    "nanotools": [
        "nanotools",
        "biosphere"
    ],

}


def detect_manufacturer(text, s):

    for manufacturer, aliases in (
        KNOWN_MANUFACTURERS.items()
    ):

        for alias in aliases:

            if alias in s:
                return manufacturer

    return ""


# ==========================================================
# NanoSensors
# ==========================================================

def parse_nanosensors(
    d,
    text,
    s,
):

    m = re.search(
        r"type\s*:\s*([^\n]+)",
        text,
        re.I,
    )

    if m:
        d["manufacturer_info"] = (
            m[1].strip()
        )

    m = re.search(
        r"s/n\s*:\s*([^\n]+)",
        text,
        re.I,
    )

    if m:

        serial = re.sub(
            r"\s+",
            "",
            m[1],
        )

        if d["manufacturer_info"]:

            d["manufacturer_info"] += (
                " | S/N: "
                + serial
            )

        else:

            d["manufacturer_info"] = (
                "S/N: "
                + serial
            )

    #
    # coatings
    #

    m = re.search(
        r"tip side\s*:\s*([^\n]+)",
        text,
        re.I,
    )

    if m:
        d["tip_coating"] = (
            m[1].strip()
        )

    m = re.search(
        r"detector side\s*:\s*([^\n]+)",
        text,
        re.I,
    )

    if m:
        d["detector_coating"] = (
            m[1].strip()
        )


# ==========================================================
# NanoAndMore
# ==========================================================

def parse_nanoandmore(
    d,
    text,
    s,
):

    m = re.search(
        r"type\s*:\s*([^\n]+)",
        text,
        re.I,
    )

    if m:
        d["manufacturer_info"] = (
            m[1].strip()
        )

    #
    # colloidal particle
    #

    if "colloidal" in s:
        d["tip_shape"] = (
            "COLLOIDAL"
        )


# ==========================================================
# BudgetSensors
# ==========================================================

def parse_budgetsensors(
    d,
    text,
    s,
):

    #
    # model name
    #

    m = re.search(
        r"\b([A-Za-z0-9]+-[A-Za-z0-9]+)\b",
        text,
    )

    if m:
        d["manufacturer_info"] = (
            m[1]
        )

    #
    # silicon afm probes
    #

    if "silicon afm probes" in s:

        d["base_material"] = (
            "Si"
        )

        d["tip_material"] = (
            "Si"
        )

    #
    # coatings
    #

    if re.search(
        r"cr\s*/\s*pt",
        s,
        re.I,
    ):
        d["tip_coating"] = (
            "Cr/Pt"
        )

    elif re.search(
        r"gold coating",
        s,
        re.I,
    ):
        d["tip_coating"] = (
            "Au"
        )
def parse_budgetsensors_readouts(
    d,
    text,
    s,
):

    # Res. Freq.

    m = re.search(
        r"resonant.*?([0-9]+(?:\.[0-9]+)?)\s*khz",
        s,
        re.I | re.S,
    )

    if m:

        value = float(m[1])

        d["readouts"]["resonance_frequency"].update(
            first=round(value * 0.9, 8),
            second=round(value * 1.1, 8),
            source="ocr_assumed",
            evidence=m[0],
        )

    # Force Constant

    m = re.search(
        r"force.*?constant.*?([0-9]+(?:\.[0-9]+)?)\s*n\s*/\s*m",
        s,
        re.I | re.S,
    )

    if m:

        value = float(m[1])

        d["readouts"]["spring_constant"].update(
            first=round(value * 0.9, 8),
            second=round(value * 1.1, 8),
            source="ocr_assumed",
            evidence=m[0],
        )

# ==========================================================
# Anasys
# ==========================================================

def parse_anasys(
    d,
    text,
    s,
):

    m = re.search(
        r"model\s*:\s*([^\n]+)",
        text,
        re.I,
    )

    if m:
        d["manufacturer_info"] = (
            m[1].strip()
        )
def parse_anasys_readouts(
    d,
    text,
    s,
):

    m = re.search(
        r"res\.\s*freq.*?([0-9.]+)\s*±\s*([0-9.]+)",
        s,
        re.I,
    )

    if m:

        center = float(m[1])
        error = float(m[2])

        d["readouts"][
            "resonance_frequency"
        ].update(
            first=center - error,
            second=center + error,
            source="ocr",
            evidence=m[0],
        )

    m = re.search(
        r"spring\s*const.*?([0-9.]+)\s*-\s*([0-9.]+)",
        s,
        re.I,
    )

    if m:

        d["readouts"][
            "spring_constant"
        ].update(
            first=float(m[1]),
            second=float(m[2]),
            source="ocr",
            evidence=m[0],
        )

# ==========================================================
# Oxford / Asylum
# ==========================================================

def parse_asylum(
    d,
    text,
    s,
):

    m = re.search(
        r"model\s*:\s*([^\n]+)",
        text,
        re.I,
    )

    if m:
        d["manufacturer_info"] = (
            m[1].strip()
        )

    m = re.search(
        r"radius\s*:\s*([0-9.]+)\s*nm",
        s,
    )

    if m:

        r = float(m[1])

        d["readouts"][
            "tip_radius"
        ].update(
            first=r,
            second=r,
            source="ocr",
            evidence=m[0],
        )
def parse_asylum_readouts(
    d,
    text,
    s,
):

    #
    # frequency:
    #
    # 300 (200 - 400)
    #

    m = re.search(
        r"([0-9.]+)\s*\(\s*([0-9.]+)\s*-\s*([0-9.]+)\s*\)",
        text
    )

    matches = re.findall(
        r"([0-9.]+)\s*\(\s*([0-9.]+)\s*-\s*([0-9.]+)\s*\)",
        text
    )

    if len(matches) >= 1:

        typ, low, high = matches[0]

        d["readouts"][
            "resonance_frequency"
        ].update(
            first=float(low),
            second=float(high),
            source="ocr",
            evidence=str(matches[0]),
        )

    if len(matches) >= 2:

        typ, low, high = matches[1]

        d["readouts"][
            "spring_constant"
        ].update(
            first=float(low),
            second=float(high),
            source="ocr",
            evidence=str(matches[1]),
        )

# ==========================================================
# OPUS
# ==========================================================

def parse_opus(
    d,
    text,
    s,
):

    m = re.search(
        r"\b([0-9A-Z\-]{4,})\b",
        text,
    )

    if m:
        d["manufacturer_info"] = (
            m[1]
        )


# ==========================================================
# µMasch
# ==========================================================

def parse_mikromasch(
    d,
    text,
    s,
):

    m = re.search(
        r"HQ:[^\s]+",
        text,
    )

    if m:

        d["manufacturer_info"] = (
            m[0]
        )

    if (
        "cantilever a" in s
        and "cantilever b" in s
        and "cantilever c" in s
    ):
        d["multi_cantilever"] = (
            True
        )


# ==========================================================
# NanoTools / Biosphere
# ==========================================================

def parse_nanotools(
    d,
    text,
    s,
):

    m = re.search(
        r"\bB[0-9]+-[A-Z]+\b",
        text,
    )

    if m:
        d["manufacturer_info"] = (
            m[0]
        )

    if "spherical" in s:
        d["tip_shape"] = "SPHERICAL"

    m = re.search(
        r"radius\s*:\s*([0-9.]+)\s*nm",
        s,
    )

    if m:

        r = float(m[1])

        d["readouts"][
            "tip_radius"
        ].update(
            first=r,
            second=r,
            source="ocr",
            evidence=m[0],
        )
def parse_nanotools_readouts(
    d,
    text,
    s,
):

    patterns = {

        "length":
            r"\bl\s*:\s*([0-9.]+)\s*um",

        "width":
            r"\bw\s*:\s*([0-9.]+)\s*um",

        "thickness":
            r"\bt\s*:\s*([0-9.]+)\s*um",

        "spring_constant":
            r"\bk\s*:\s*([0-9.]+)\s*n\s*/\s*m",

        "resonance_frequency":
            r"\bf\s*:\s*([0-9.]+)\s*khz",
    }

    for key, pattern in patterns.items():

        m = re.search(
            pattern,
            s,
            re.I,
        )

        if not m:
            continue

        v = float(m[1])

        d["readouts"][key].update(
            first=v,
            second=v,
            source="ocr",
            evidence=m[0],
        )

# ==========================================================
# Dispatcher
# ==========================================================

def apply_manufacturer_rules(
    d,
    text,
    s,
):

    manufacturer = detect_manufacturer(
        text,
        s,
    )

    if not manufacturer:
        return

    d["manufacturer"] = manufacturer

    if manufacturer == "nanosensors":
        parse_nanosensors(
            d,
            text,
            s,
        )

    elif manufacturer == "nanoandmore":
        parse_nanoandmore(
            d,
            text,
            s,
        )

    elif manufacturer == "budgetsensors":
        parse_budgetsensors(
            d,
            text,
            s,
        )

        parse_budgetsensors_readouts(
            d,
            text,
            s,
        )

    elif manufacturer == "anasys":
        parse_anasys(
            d,
            text,
            s,
        )

        parse_anasys_readouts(
            d,
            text,
            s,
        )

    elif manufacturer == "asylum":
        parse_asylum(
            d,
            text,
            s,
        )

        parse_asylum_readouts(
            d,
            text,
            s,
        )

    elif manufacturer == "opus":
        parse_opus(
            d,
            text,
            s,
        )

    elif manufacturer == "mikromasch":
        parse_mikromasch(
            d,
            text,
            s,
        )

    elif manufacturer == "nanotools":
        parse_nanotools(
            d,
            text,
            s,
        )

        parse_nanotools_readouts(
            d,
            text,
            s,
        )