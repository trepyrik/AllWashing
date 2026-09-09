from scripts.sync_minsk_car_washes import parse_overpass


def test_parse_overpass_supports_node_way_and_relation_center() -> None:
    records, received, invalid = parse_overpass(
        {
            "elements": [
                {
                    "type": "node",
                    "id": 101,
                    "lat": 53.9,
                    "lon": 27.56,
                    "tags": {"amenity": "car_wash", "name": "Node Wash"},
                },
                {
                    "type": "way",
                    "id": 202,
                    "center": {"lat": 53.91, "lon": 27.57},
                    "tags": {"amenity": "car_wash", "addr:street": "Main"},
                },
                {
                    "type": "relation",
                    "id": 303,
                    "center": {"lat": 53.92, "lon": 27.58},
                    "tags": {"amenity": "car_wash", "name": "Relation Wash"},
                },
            ]
        }
    )

    assert received == 3
    assert invalid == 0
    assert [(item.external_type, item.external_id) for item in records] == [
        ("node", "101"),
        ("way", "202"),
        ("relation", "303"),
    ]
    assert records[1].name == "Автомойка"
    assert records[1].address == "Main, Минск"


def test_parse_overpass_preserves_partial_address_and_contacts() -> None:
    records, _, _ = parse_overpass(
        {
            "elements": [
                {
                    "type": "node",
                    "id": 404,
                    "lat": 53.9,
                    "lon": 27.56,
                    "tags": {
                        "amenity": "car_wash",
                        "name": "Contact Wash",
                        "addr:street": "Victory",
                        "contact:phone": "+375 29 000 00 00",
                        "opening_hours": "Mo-Su 08:00-22:00",
                    },
                }
            ]
        }
    )

    assert records[0].address == "Victory, Минск"
    assert records[0].phone == "+375 29 000 00 00"
    assert records[0].opening_hours == "Mo-Su 08:00-22:00"


def test_parse_overpass_rejects_invalid_coordinates_and_duplicate_identity() -> None:
    records, received, invalid = parse_overpass(
        {
            "elements": [
                {
                    "type": "node",
                    "id": 505,
                    "lat": 90,
                    "lon": 27.56,
                    "tags": {"amenity": "car_wash"},
                },
                {
                    "type": "node",
                    "id": 506,
                    "lat": 53.9,
                    "lon": 27.56,
                    "tags": {"amenity": "car_wash"},
                },
                {
                    "type": "node",
                    "id": 506,
                    "lat": 53.9,
                    "lon": 27.56,
                    "tags": {"amenity": "car_wash"},
                },
            ]
        }
    )

    assert received == 3
    assert len(records) == 1
    assert invalid == 2
