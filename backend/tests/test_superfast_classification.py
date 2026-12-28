import unittest

from app.services.train_classification_service import classify_train_by_name


class TestSuperfastClassification(unittest.TestCase):
    def test_20103_and_sf_designations(self) -> None:
        cases = [
            ("20103", "Gorakhpur SF Express", "Superfast Express", "#00C2A8"),
            ("12123", "Deccan Queen SF Express", "Superfast Express", "#00C2A8"),
            ("12129", "PUNE - HOWRAH Azad Hind SF Exp", "Superfast Express", "#00C2A8"),
            ("12127", "MumbaiCST-Pune SF InterCity", "Superfast Express", "#00C2A8"),
            ("04728", "Mumbai BandraT-Bikaner SF Special", "Superfast Express", "#00C2A8"),
            ("12999", "Example S.F. Express", "Superfast Express", "#00C2A8"),
            ("12998", "Example Superfast Mail", "Superfast Express", "#00C2A8"),
        ]
        for tn, name, expected_cat, expected_color in cases:
            res = classify_train_by_name(name, tn)
            self.assertEqual(res.category_name, expected_cat, f"{tn} {name}")
            self.assertEqual(res.category_color, expected_color, f"{tn} {name}")

    def test_precedence_and_non_sf(self) -> None:
        self.assertEqual(
            classify_train_by_name("Howrah Rajdhani Express", "12301").category_name,
            "Rajdhani",
        )
        self.assertEqual(
            classify_train_by_name("New Delhi Varanasi Vande Bharat Express", "22436").category_name,
            "Vande Bharat",
        )
        self.assertEqual(
            classify_train_by_name("Lucknow Jan Shatabdi Express", "12004").category_name,
            "Jan Shatabdi",
        )
        self.assertEqual(
            classify_train_by_name("Bhopal Shatabdi Express", "12002").category_name,
            "Shatabdi",
        )
        self.assertEqual(
            classify_train_by_name("Sealdah Duronto Express", "12259").category_name,
            "Duronto",
        )
        self.assertEqual(
            classify_train_by_name("Uttar Pradesh Sampark Kranti Express", "12447").category_name,
            "Sampark Kranti",
        )
        self.assertEqual(
            classify_train_by_name("Udyan Abha Toofan Express", "13007").category_name,
            "Express",
        )
        self.assertEqual(
            classify_train_by_name("Ratangarh Sardarshahar Passenger", "52401").category_name,
            "Others",
        )


if __name__ == "__main__":
    unittest.main()
