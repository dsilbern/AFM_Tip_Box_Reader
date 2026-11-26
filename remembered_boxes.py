"""Local model records for supplementing missing OCR fields."""

import json

from core import FIELDS, blank
from preferences import config_directory, write_json


MODEL_FIELDS = (
    "base_shape", "tip_shape", "base_material", "tip_material",
    "tip_coating", "detector_coating", "particle_diameter_um",
    "particle_tolerance_percent", "particle_material",
)


def model_key(record):
    manufacturer = record.get("manufacturer", "").strip().casefold()
    model = record.get("manufacturer_info", "").split("|", 1)[0].strip().casefold()
    if manufacturer and model and not model.startswith(("s/n", "serial", "lot:", "batch:")):
        return manufacturer, model
    return None


def load_models():
    path = config_directory() / "remembered_boxes.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or any(not isinstance(models, dict) for models in data.values()):
        raise ValueError("Invalid remembered box catalog.")
    return data


def remember_model(record):
    if record.get("multi_cantilever"):
        raise ValueError("Remember requires a model with unambiguous cantilever values.")
    key = model_key(record)
    if key is None:
        raise ValueError("Enter the manufacturer and model in Manufacturer Information.")
    manufacturer, model = key
    models = load_models()
    entry = {field: record[field] for field in MODEL_FIELDS if record.get(field) not in (None, "")}
    entry["readouts"] = {
        field: {"first": readout["first"], "second": readout["second"]}
        for field, readout in record["readouts"].items()
        if readout["first"] is not None
    }
    models.setdefault(manufacturer, {})[model] = entry
    write_json(config_directory() / "remembered_boxes.json", models)
    return model


def supplement_ocr(record):
    key = model_key(record)
    if key is None or record.get("multi_cantilever") or any(
        "OCR passes disagree on the model" in warning for warning in record["warnings"]
    ):
        return set()
    manufacturer, model = key
    entry = load_models().get(manufacturer, {}).get(model)
    if entry is None:
        return set()

    added = set()
    defaults = blank()
    for field in MODEL_FIELDS:
        value = record.get(field)
        is_default = field in record["defaults"] and value == defaults[field]
        if field in entry and (value in (None, "") or is_default):
            record[field] = entry[field]
            added.add(field)
    for field in FIELDS:
        saved = entry.get("readouts", {}).get(field)
        readout = record["readouts"][field]
        if saved and readout["first"] is None:
            readout.update(saved, source="remembered", evidence=model)
            added.add(field)
    return added
