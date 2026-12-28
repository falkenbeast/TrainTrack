import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.train_classification_service import (
    APPROVED_CATEGORIES,
    CATEGORY_CONFIG,
    classify_train,
    classify_train_by_name,
    normalize_train_name,
)


def test_premium_categories():
    cases = [
        ("Howrah Rajdhani Express", "Rajdhani", "rajdhani", "#F5222D"),
        ("Bhopal Shatabdi Express", "Shatabdi", "shatabdi", "#F2C14E"),
        ("Pune Duronto Express", "Duronto", "duronto", "#A78BFA"),
        ("Guwahati Jan Shatabdi", "Jan Shatabdi", "jan shatabdi", "#55CFA3"),
        ("Tamil Nadu Sampark Kranti", "Sampark Kranti", "sampark kranti", "#E6FF00"),
        ("Vande Bharat Express", "Vande Bharat", "vande bharat", "#32B8F0"),
    ]
    for name, exp_cat, exp_kw, exp_color in cases:
        res = classify_train_by_name(name)
        assert res.category_name == exp_cat, f"{name}: got {res.category_name}"
        assert res.matched_keyword == exp_kw
        assert res.category_color == exp_color
        assert res.classification_method == "NAME_BASED_EXACT"


def test_ordinary_trains_resolve_to_others():
    superfast = [
        "Purushottam Superfast Express",
        "Super Fast Express",
    ]
    for name in superfast:
        res = classify_train_by_name(name)
        assert res.category_name == "Superfast Express", f"{name}: got {res.category_name}"
        assert res.category_color == "#00C2A8"

    express = [
        "Purushottam Express",
        "Garib Rath Express",
        "Tejas Express",
        "Humsafar Express",
        "Amrit Bharat Express",
    ]
    for name in express:
        res = classify_train_by_name(name)
        assert res.category_name == "Express", f"{name}: got {res.category_name}"
        assert res.category_color == "#FF5EC4"

    ordinary = [
        "Passenger Train",
        "Freight Train",
        "Mumbai MEMU",
        "Suburban EMU",
        "Kalka Mail",
    ]
    for name in ordinary:
        res = classify_train_by_name(name)
        assert res.category_name == "Others", f"{name}: got {res.category_name}"
        assert res.category_color == "#FF7043"


def test_normalization():
    assert normalize_train_name("VANDE BHARAT EXPRESS") == "vande bharat express"
    assert normalize_train_name("Howrah   Rajdhani Express") == "howrah rajdhani express"
    assert normalize_train_name("JAN-SHATABDI EXPRESS") == "jan shatabdi express"
    assert normalize_train_name("  New Delhi – Amritsar  Shatabdi/Exp. ") == "new delhi amritsar shatabdi exp"
    assert classify_train_by_name("  JAN—SHATABDI   EXPRESS  ").category_name == "Jan Shatabdi"
    assert classify_train_by_name("howrah   rajdhani").category_name == "Rajdhani"


def test_priority_jan_shatabdi_before_shatabdi():
    assert classify_train_by_name("Jan Shatabdi Express").category_name == "Jan Shatabdi"
    assert classify_train_by_name("Barbil Janshatabdi").category_name == "Jan Shatabdi"
    assert classify_train_by_name("Shatabdi Express").category_name == "Shatabdi"
    # No false conflict between Jan Shatabdi and Shatabdi
    assert classify_train_by_name("Jan Shatabdi Express").has_conflict is False


def test_invalid_inputs():
    for bad in [None, "", "   ", "\t\n", "Unknown Train", "---"]:
        res = classify_train_by_name(bad, train_number="12301")
        assert res.category_name == "Others"
        assert res.category_color == "#FF7043"
    assert classify_train_by_name(None).name_missing is True
    assert classify_train_by_name("   ").name_missing is True


def test_conflicts_and_priority():
    res = classify_train_by_name("Tejas Rajdhani Vande Bharat Special")
    assert res.category_name == "Vande Bharat"
    assert res.has_conflict is True
    assert "vande bharat" in res.conflicting_keywords
    assert "rajdhani" in res.conflicting_keywords

    res2 = classify_train_by_name("Sampark Kranti Duronto Express")
    assert res2.category_name == "Duronto"
    assert res2.has_conflict is True
    assert res2.category_name in APPROVED_CATEGORIES


def test_exact_colour_palette():
    expected = {
        "Vande Bharat": "#32B8F0",
        "Rajdhani": "#F5222D",
        "Shatabdi": "#F2C14E",
        "Duronto": "#A78BFA",
        "Jan Shatabdi": "#55CFA3",
        "Sampark Kranti": "#E6FF00",
        "Superfast Express": "#00C2A8",
        "Express": "#FF5EC4",
        "Others": "#FF7043",
    }
    actual = {c["category_name"]: c["category_color"] for c in CATEGORY_CONFIG}
    assert actual == expected
    forbidden = {"#FFFFFF", "#FFF", "#808080", "#AAB4C5", "#B8D94B", "#A855FF", "#F05A78", "#F28C45"}
    for col in actual.values():
        assert col.upper() not in forbidden

    # SF abbreviation only resolves to Superfast Express when catalogue_type supports it
    sf_supported = classify_train(train_number="12801", train_name="Purushottam SF Express", catalogue_type="Superfast")
    assert sf_supported.category_name == "Superfast Express"
    assert sf_supported.category_color == "#00C2A8"

    sf_unsupported = classify_train(train_number="12801", train_name="Purushottam SF Express", catalogue_type=None)
    assert sf_unsupported.category_name == "Express"
    assert sf_unsupported.category_color == "#FF5EC4"


def test_hybrid_hierarchy_high_medium_discontinued_and_conflicts():
    # Priority 1: HIGH verified record (22435 Vande Bharat)
    p1 = classify_train(train_number="22435", train_name="NDLS VANDE BHARAT EXP")
    assert p1.category_name == "Vande Bharat"
    assert p1.category_color == "#32B8F0"
    assert p1.priority_level == 1
    assert p1.classification_method == "VERIFIED_NUMBER_RECORD"

    # Conflict: HIGH curated record says Vande Bharat, name says Rajdhani -> flagged, falls back to name
    conflict = classify_train(
        train_number="99991",
        train_name="Mumbai Rajdhani Express",
        curated_record={"category": "Vande Bharat", "confidence": "HIGH", "service_status": "ACTIVE"},
    )
    assert conflict.has_conflict is True
    assert conflict.category_name == "Rajdhani"
    assert conflict.priority_level == 2

    # MEDIUM record (e.g. 12301 in Stage 3.5) must use Priority 2 name matching, not blind Priority 1
    med_with_name = classify_train(train_number="12301", train_name="Howrah Rajdhani Express")
    assert med_with_name.category_name == "Rajdhani"
    assert med_with_name.priority_level == 2
    assert med_with_name.verification_grade == "MEDIUM"

    med_no_name = classify_train(train_number="12301", train_name="")
    assert med_no_name.category_name == "Others"
    assert med_no_name.category_color == "#FF7043"
    assert med_no_name.priority_level == 4

    # DISCONTINUED record (05697) must resolve to Others even if name contains premium keyword
    disc = classify_train(train_number="05697", train_name="Old Rajdhani Special")
    assert disc.category_name == "Others"
    assert disc.category_color == "#FF7043"
    assert disc.classification_method == "DISCONTINUED_FALLBACK"
    assert disc.has_conflict is True

    # Priority 3: Local catalogue fallback when name lacks keyword
    cat_fb = classify_train(train_number="88888", train_name="Special 88888", catalogue_type="Duronto")
    assert cat_fb.category_name == "Duronto"
    assert cat_fb.category_color == "#A78BFA"
    assert cat_fb.priority_level == 3

    # Priority 4: Unknown train -> Others
    unk = classify_train(train_number="00000", train_name=None, catalogue_type=None)
    assert unk.category_name == "Others"
    assert unk.category_color == "#FF7043"
    assert unk.priority_level == 4


if __name__ == "__main__":
    test_premium_categories()
    test_ordinary_trains_resolve_to_others()
    test_normalization()
    test_priority_jan_shatabdi_before_shatabdi()
    test_invalid_inputs()
    test_conflicts_and_priority()
    test_exact_colour_palette()
    test_hybrid_hierarchy_high_medium_discontinued_and_conflicts()
    print("ALL HYBRID & NAME-BASED CLASSIFICATION UNIT TESTS PASSED")
