from puente import events, people


def test_venue_spellings_match():
    for other in ("Jardines del Castillo", "Castell (Jardins)"):
        assert events.venue_similarity("Jardins del Castell", other) >= events.VENUE_THRESHOLD
    assert events.venue_similarity("Jardins del Castell", "Parc del Fòrum") < events.VENUE_THRESHOLD


def test_three_title_styles_give_the_same_artist():
    for title in ("CICLO FARO 26 - DUO BRISA", "Ciclo Faro: Duo Brisa", "Duo Brisa en Ciclo Faro"):
        assert events.split_event_text(title, {"Ciclo Faro"}) == ("Ciclo Faro", "Duo Brisa")


def record(row, name_key, email_key=None, phone=None):
    return {"row": row, "name_key": name_key, "email_key": email_key, "phone": phone}


def test_buyers_are_grouped_by_email_or_phone_and_name():
    groups = people.group_buyers([
        record(0, "ysel zorvel", "ysel@x.com", "600000001"),
        record(1, "ysel zorvel", None, "600000001"),        # same phone and name
        record(2, "a zorvel", "ysel@x.com"),                # same email
        record(3, "ysel zorvel", "other@x.com", "600000002"),  # namesake
        record(4, "joan kurvan", None, "600000001"),      # shared phone, another name
    ])
    assert [[r["row"] for r in g] for g in groups] == [[0, 1, 2], [3], [4]]


def test_a_weak_model_match_is_not_accepted():
    buyer = {"method": "doubtful", "individual_id": None, "possible_duplicate_of": ["IND-1"]}
    people.apply_model_answer(buyer, {"candidate_id": "IND-1", "confidence": 0.5, "reason": "?"})
    assert buyer["method"] == "new" and buyer["individual_id"] is None
    assert buyer["possible_duplicate_of"] == ["IND-1"]


def test_a_failed_batch_stays_unresolved():
    buyer = {"method": "doubtful"}
    people.apply_model_answer(buyer, None)
    assert buyer["method"] == "unresolved"


def person(email, phone):
    return {"individual_id": "IND-1", "first_name": "Ysel", "last_name": "Zorvel",
            "email": email, "phone": phone}


def lookup(email, phone):
    index = people.index_warehouse([person("ysel.zorvel42@x.com", "600000001")])
    buyer = {"name_keys": ["ysel zorvel"], "email_keys": [email], "phones": [phone]}
    return people.decide(buyer, index)[0]


def test_a_name_alone_is_not_a_doubt():
    assert lookup("ysel.zorvel77@y.com", "699999999") == "new"


def test_a_name_with_a_contact_clue_is_a_doubt():
    assert lookup("ysel.zorvel42@y.com", "699999999") == "doubtful"   # same numbered user
    assert lookup("other@y.com", "600000002") == "doubtful"           # one wrong digit
    assert lookup("other@y.com", "600000010") == "doubtful"           # swapped digits


def test_the_numbered_user_clue_survives_gmail_dot_removal():
    assert people.same_numbered_user("ysel.zorvel42@y.com", "yselzorvel42@gmail.com")
