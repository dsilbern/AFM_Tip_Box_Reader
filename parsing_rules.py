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

    if re.search(r"\bhq\s*:\s*[a-z]+\d", s):
        return "mikromasch"
    if re.search(r"\b(?:ppp|cdt)-[a-z0-9]+-\d+\b", s):
        return "nanosensors"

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
        r"\btype[ \t]*:[ \t]*[= ]*([A-Z0-9]+(?:-[A-Z0-9]+)+)\b",
        text,
        re.I,
    )

    if not m:
        m = re.search(r"^\s*((?:PPP|CDT)-[A-Z0-9-]+)\s*$", text, re.I | re.M)
    if m:
        d["manufacturer_info"] = m[1]

    m = re.search(
        r"s/n\s*:\s*([A-Z0-9]+)",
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
        d["defaults"] = [
            field for field in d["defaults"]
            if field not in ("base_material", "tip_material")
        ]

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
        r"resonant[^\n]*?\n?[^\n]*?\b([0-9]+(?:\.[0-9]+)?)\s*khz",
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
        r"force\s+constant[^\n]*?\n?[^\n]*?\b([0-9]+(?:\.[0-9]+)?)\s*n\s*(?:/\s*i?|i)\s*m",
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
        r"model\s*:\s*([A-Z0-9-]+)",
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
        r"res\.\s*freq[^\n]*?([0-9]+(?:\.[0-9]+)?)\s*(?:±|\+\s*/\s*-|\+)\s*([0-9]+(?:\.[0-9]+)?)",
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
        r"model\s*:\s*([A-Z0-9-]+)",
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
        r"\b(?=[A-Z0-9]*\d)([A-Z0-9]+(?:-[A-Z0-9]+)+)\b",
        text,
    )

    if not m:
        return

    d["manufacturer_info"] = m[1]
    for key, unit in (
        ("resonance_frequency", r"khz"),
        ("spring_constant", r"n\s*/\s*(?:m|in)"),
    ):
        matches = list(re.finditer(rf"\b(\d+(?:\.\d+)?)\s*{unit}\b", s))
        if len(matches) == 1 and d["readouts"][key]["first"] is None:
            match = matches[0]
            value = float(match[1])
            d["readouts"][key].update(
                first=value, second=value, source="ocr", evidence=match[0],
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

    if re.search(r"\b(?:beam silicon cantilevers|cantilever [abc])\b", s):
        d["multi_cantilever"] = (
            True
        )

    height = re.search(
        r"tip height[ \t]*,\s*(?:um|ym|pm)\s*[^\w\s]*\s*"
        r"\d+(?:\.\d+)?\s*\(\s*(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*\)",
        s,
    )
    if height:
        d["readouts"]["tip_height"].update(
            first=float(height[1]), second=float(height[2]),
            source="ocr", evidence=height[0],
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
        r"radius\s*:\s*(\d+(?:\.\d+)?)\s*nm"
        r"(?:\s*\(\s*(?:±|\+\s*/\s*-)\s*(\d+(?:\.\d+)?)\s*nm\s*\))?",
        s,
    )

    if m:

        r = float(m[1])
        tolerance = float(m[2]) if m[2] else 0.0

        d["readouts"][
            "tip_radius"
        ].update(
            first=r - tolerance,
            second=r + tolerance,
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
            r"\b[l1]\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*(?:um|pm|ym)\b",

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

        readout = d["readouts"][key]
        readout.update(
            first=v,
            second=0.0 if readout["kind"] == "value_error" else v,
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
