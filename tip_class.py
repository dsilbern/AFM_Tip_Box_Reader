"""
TIP_CLASS generation for AFM probes.

Format:

    <Kc>_<Tip>_<Phys>(_<Material>)

Examples:

    F_S09_N_Si
    C_C46_N_PS
    MF_S09_C_Au
"""

import math


# ==========================================================
# Spring constant classification
# ==========================================================

def classify_kc(
    low,
    high,
    multi_cantilever=False,
):

    if (
        low is None
        or high is None
    ):
        result = "U"

    else:

        mean = (
            low + high
        ) / 2

        if mean < 10:
            result = "N"

        elif mean < 100:
            result = "F"

        else:
            result = "C"

    if multi_cantilever:
        result = "M" + result

    return result


# ==========================================================
# Sharp tip classification
# ==========================================================

def classify_sharp_tip(radius_nm):
    """
    Radius classes:

    < 1 nm
        S10

    1 ... 10 nm
        S09

    > 10 nm
        S08
    """

    if radius_nm is None:
        return "SXX"

    if radius_nm < 1:
        return "S10"

    if radius_nm <= 10:
        return "S09"

    return "S08"


# ==========================================================
# Colloidal tip classification
# ==========================================================

def classify_colloidal_tip(diameter_nm):
    """
    Examples:

        150 nm
            = 1.5 × 10^-7
            -> 2 × 10^-7
            -> C27

        300 nm
            -> C37

        1000 nm
            -> C16

        4000 nm
            -> C46

    Standard rounding:

        < 0.5  down
        >=0.5  up
    """

    if (
        diameter_nm is None
        or diameter_nm <= 0
    ):
        return "CXX"

    exponent = int(
        math.floor(
            math.log10(diameter_nm)
        )
    )

    mantissa = (
        diameter_nm /
        (10 ** exponent)
    )

    rounded_mantissa = int(
        round(mantissa)
    )

    exponent_code = exponent - 9

    return (
        f"C"
        f"{rounded_mantissa}"
        f"{abs(exponent_code)}"
    )


# ==========================================================
# Physical class
# ==========================================================

def classify_physical_state(d):
    """
    N = normal
    C = conductive
    M = modified
    """

    detector = (
        d.get("detector_coating")
        or ""
    )

    tip = (
        d.get("tip_coating")
        or ""
    )

    coating = (
        detector
        + " "
        + tip
    ).lower()

    conductive_markers = (

        "cr/au",
        "gold",
        "au",

        "pt",
        "platinum",

        "iridium",
        "ir",

        "conductive",
    )

    if any(
        marker in coating
        for marker in conductive_markers
    ):
        return "C"

    return "N"


# ==========================================================
# Material class
# ==========================================================

def classify_material(d):

    if d.get("tip_shape") == "COLLOIDAL":

        material = d.get(
            "particle_material"
        )

        if material:

            return (
                material
                .replace(" ", "_")
            )

    material = d.get(
        "tip_material"
    )

    if material:

        return material

    return None


# ==========================================================
# Main classifier
# ==========================================================

def generate_tip_class(d):

    readouts = d["readouts"]

    kc = classify_kc(
        low=readouts[
            "spring_constant"
        ]["first"],

        high=readouts[
            "spring_constant"
        ]["second"],

        multi_cantilever=d.get(
            "multi_cantilever",
            False
        ),
    )

    # ------------------------------------------------------
    # Tip geometry
    # ------------------------------------------------------

    if d.get("tip_shape") == "COLLOIDAL":

        diameter_nm = None

        if (
            d.get(
                "particle_diameter_um"
            )
            is not None
        ):
            diameter_nm = (
                d[
                    "particle_diameter_um"
                ]
                * 1000
            )

        tip = classify_colloidal_tip(
            diameter_nm
        )

    else:

        radius = (
            readouts[
                "tip_radius"
            ]["second"]
        )

        if radius is None:

            radius = (
                readouts[
                    "tip_radius"
                ]["first"]
            )

        tip = classify_sharp_tip(
            radius
        )

    phys = classify_physical_state(
        d
    )

    material = classify_material(
        d
    )

    result = (
        f"{kc}_{tip}_{phys}"
    )

    if material:

        result += (
            f"_{material}"
        )

    return result