from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field, field_validator

from wiltech_labs_core import (
    NotFoundError,
    Text,
    add_translations,
    clear_translations,
    current_language,
    labels,
    negotiate_language,
    register_error_handlers,
    register_translations,
    t,
    translate,
    use_language,
)

GREEK = {
    "Todo not found": "Η εργασία δεν βρέθηκε",
    "{name} asked for leave from {start:%d/%m/%Y}": "{name} ζήτησε άδεια από {start:%d/%m/%Y}",
    "Annual leave": "Ετήσια άδεια",
    "{kind} approved": "Εγκρίθηκε: {kind}",
    "End before start": "Η λήξη είναι πριν από την έναρξη",
    "Approved": "Εγκρίθηκε",
}


@pytest.fixture(autouse=True)
def greek():
    add_translations("el-CY", GREEK)
    yield
    clear_translations()


def test_sentences_follow_the_language_and_keep_their_values():
    assert t("Todo not found") == "Todo not found"
    with use_language("el-CY"):
        assert current_language() == "el-CY"
        assert t("Todo not found") == "Η εργασία δεν βρέθηκε"
        assert t("{name} asked for leave from {start:%d/%m/%Y}", name="Eleni", start=date(2026, 11, 2)) == (
            "Eleni ζήτησε άδεια από 02/11/2026"
        )
        assert t("Not in the catalogue") == "Not in the catalogue"
    assert current_language() == "en-GB"
    # Another tag of the same language, then the English sentence.
    assert translate("Todo not found", "el-GR") == "Η εργασία δεν βρέθηκε"
    assert translate("Todo not found", "fr-FR") == "Todo not found"


def test_a_translation_with_a_field_the_values_lack_falls_back_on_english():
    add_translations("el-CY", {"Hello {name}": "Γεια σου {nmae}"})
    with use_language("el-CY"):
        assert t("Hello {name}", name="Eleni") == "Hello Eleni"


def test_text_renders_later_in_any_language_with_nested_text():
    title = Text("{kind} approved", kind=Text("Annual leave"))
    assert title.render("el-CY") == "Εγκρίθηκε: Ετήσια άδεια"
    assert title.render("en-GB") == "Annual leave approved"
    assert str(title) == "Annual leave approved"
    with use_language("el-CY"):
        assert str(title) == "Εγκρίθηκε: Ετήσια άδεια"
    assert title == Text("{kind} approved", kind=Text("Annual leave"))


def test_labels_are_translated_when_read():
    statuses = labels({"APPROVED": "Approved"})
    assert statuses["APPROVED"] == "Approved"
    with use_language("el-CY"):
        assert statuses["APPROVED"] == "Εγκρίθηκε"
        assert dict(statuses.items()) == {"APPROVED": "Εγκρίθηκε"}
        assert statuses.english("APPROVED") == "Approved"


@pytest.mark.parametrize(("header", "expected"), [
    (None, "en-GB"),
    ("el-CY", "el-CY"),
    ("el", "el-CY"),
    ("en-US,en;q=0.9", "en-GB"),
    ("fr-FR,el;q=0.5", "el-CY"),
    ("el;q=0.4,en-GB;q=0.8", "en-GB"),
    ("de-DE", "en-GB"),
    ("el;q=0", "en-GB"),
])
def test_accept_language_picks_the_best_supported_language(header, expected):
    assert negotiate_language(header) == expected


class Period(BaseModel):
    start: date
    end: date
    name: str = Field(max_length=5)

    @field_validator("end")
    @classmethod
    def after_start(cls, end: date, info):
        if "start" in info.data and end < info.data["start"]:
            raise ValueError(t("End before start"))
        return end


def build_app() -> FastAPI:
    app = FastAPI()
    register_error_handlers(app)
    register_translations(app)

    @app.get("/missing")
    async def missing():
        raise NotFoundError(t("Todo not found"))

    @app.post("/periods")
    async def periods(body: Period):
        return {"ok": True}

    return app


def test_errors_are_answered_in_the_requests_language():
    client = TestClient(build_app())
    english = client.get("/missing")
    assert english.json() == {"detail": "Todo not found"} and english.headers["content-language"] == "en-GB"
    greek = client.get("/missing", headers={"Accept-Language": "el-CY,el;q=0.9"})
    assert greek.status_code == 404 and greek.json() == {"detail": "Η εργασία δεν βρέθηκε"}
    assert greek.headers["content-language"] == "el-CY"

    body = {"start": "2026-11-02", "end": "2026-11-01", "name": "far too long"}
    english = client.post("/periods", json=body).json()["detail"]
    assert [e["msg"] for e in english] == ["Value error, End before start", "String should have at most 5 characters"]
    greek = client.post("/periods", json=body, headers={"Accept-Language": "el"}).json()["detail"]
    assert [e["msg"] for e in greek] == ["Η λήξη είναι πριν από την έναρξη", "Επιτρέπονται το πολύ 5 χαρακτήρες"]
    assert [e["loc"] for e in greek] == [["body", "end"], ["body", "name"]]

    missing = client.post("/periods", json={}, headers={"Accept-Language": "el-CY"}).json()["detail"]
    assert {e["msg"] for e in missing} == {"Υποχρεωτικό πεδίο"}
    bad_date = client.post("/periods", json={"start": "soon", "end": "2026-11-01", "name": "a"},
                           headers={"Accept-Language": "el-CY"}).json()["detail"]
    assert bad_date[0]["msg"] == "Η ημερομηνία πρέπει να είναι έγκυρη, στη μορφή ΕΕΕΕ-ΜΜ-ΗΗ"


def test_dates_have_the_languages_day_and_month_names():
    from wiltech_labs_core import format_date

    monday = date(2026, 11, 2)
    assert format_date(monday, "%a %-d %b %Y", "en-GB") == "Mon 2 Nov 2026"
    assert format_date(monday, "%a %-d %b %Y", "el-CY") == "Δευ 2 Νοε 2026"
    assert format_date(monday, "%A %d %B %Y", "el-CY") == "Δευτέρα 02 Νοεμβρίου 2026"
    add_translations("el-CY", {"Back on {day:%a %-d %b}": "Επιστροφή {day:%a %-d %b}"})
    with use_language("el-CY"):
        assert t("Back on {day:%a %-d %b}", day=monday) == "Επιστροφή Δευ 2 Νοε"
        assert t("From {day}", day=monday) == "From 2026-11-02"
    assert t("Back on {day:%a %-d %b}", day=monday) == "Back on Mon 2 Nov"


def test_nepali_names_are_built_in_and_other_languages_can_add_theirs():
    from wiltech_labs_core import add_date_names, format_date

    monday = date(2026, 11, 2)
    assert format_date(monday, "%a %-d %b", "ne-NP") == "सोम 2 नोभेम्बर"
    assert format_date(monday, "%A", "ne") == "सोमबार"
    with pytest.raises(ValueError):
        add_date_names("tl-PH", ["Lun"], [], [], [])
    add_date_names("tl-PH", ["Lun", "Mar", "Miy", "Huw", "Biy", "Sab", "Lin"],
                   ["Lunes", "Martes", "Miyerkules", "Huwebes", "Biyernes", "Sabado", "Linggo"],
                   ["Ene", "Peb", "Mar", "Abr", "May", "Hun", "Hul", "Ago", "Set", "Okt", "Nob", "Dis"],
                   ["Enero", "Pebrero", "Marso", "Abril", "Mayo", "Hunyo", "Hulyo", "Agosto", "Setyembre",
                    "Oktubre", "Nobyembre", "Disyembre"])
    assert format_date(monday, "%A %-d %B", "tl-PH") == "Lunes 2 Nobyembre"


def test_a_translated_field_shows_a_built_in_value_in_the_readers_language():
    from wiltech_labs_core import Translated

    class LeaveType(BaseModel):
        name: Translated

    assert LeaveType(name="Annual leave").name == "Annual leave"
    with use_language("el-CY"):
        assert LeaveType(name="Annual leave").name == "Ετήσια άδεια"
        assert LeaveType(name="Summer break").name == "Summer break"  # renamed: as typed
