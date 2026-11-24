"""Pydantic's validation messages in other languages, by error type (`missing`, `string_too_long`),
filled from the error's `ctx`. A type with no entry keeps Pydantic's English message.

`value_error` and `assertion_error` carry the app's own sentence (raise `ValueError(t("..."))` in a
validator and it is already in the request's language); in a language other than the default the
English "Value error, " in front of it is dropped.
"""

from collections.abc import Mapping
from typing import Any

from wiltech_labs_core.i18n.text import DEFAULT_LANGUAGE, translate

_GREEK_DATE = "Η ημερομηνία πρέπει να είναι έγκυρη, στη μορφή ΕΕΕΕ-ΜΜ-ΗΗ"
_GREEK_DATETIME = "Η ημερομηνία και η ώρα πρέπει να είναι έγκυρες"
_GREEK_NUMBER = "Η τιμή πρέπει να είναι αριθμός"
_GREEK_WHOLE = "Η τιμή πρέπει να είναι ακέραιος αριθμός"

# By the language's primary subtag, so `el-CY` and `el-GR` share them.
VALIDATION_MESSAGES: dict[str, dict[str, str]] = {
    "el": {
        "missing": "Υποχρεωτικό πεδίο",
        "extra_forbidden": "Αυτό το πεδίο δεν επιτρέπεται",
        "json_invalid": "Το JSON δεν είναι έγκυρο",
        "json_type": "Το JSON δεν είναι έγκυρο",
        "none_required": "Αυτό το πεδίο πρέπει να μείνει κενό",
        "greater_than": "Η τιμή πρέπει να είναι μεγαλύτερη από {gt}",
        "greater_than_equal": "Η τιμή πρέπει να είναι τουλάχιστον {ge}",
        "less_than": "Η τιμή πρέπει να είναι μικρότερη από {lt}",
        "less_than_equal": "Η τιμή πρέπει να είναι το πολύ {le}",
        "multiple_of": "Η τιμή πρέπει να είναι πολλαπλάσιο του {multiple_of}",
        "finite_number": _GREEK_NUMBER,
        "too_short": "Χρειάζονται τουλάχιστον {min_length}",
        "too_long": "Επιτρέπονται το πολύ {max_length}",
        "string_type": "Η τιμή πρέπει να είναι κείμενο",
        "string_unicode": "Η τιμή πρέπει να είναι κείμενο",
        "string_too_short": "Χρειάζονται τουλάχιστον {min_length} χαρακτήρες",
        "string_too_long": "Επιτρέπονται το πολύ {max_length} χαρακτήρες",
        "string_pattern_mismatch": "Η τιμή δεν έχει τη σωστή μορφή",
        "string_not_ascii": "Επιτρέπονται μόνο λατινικοί χαρακτήρες, ψηφία και σύμβολα",
        "enum": "Η τιμή πρέπει να είναι {expected}",
        "literal_error": "Η τιμή πρέπει να είναι {expected}",
        "dict_type": "Η τιμή πρέπει να είναι αντικείμενο",
        "model_type": "Η τιμή πρέπει να είναι αντικείμενο",
        "model_attributes_type": "Η τιμή πρέπει να είναι αντικείμενο",
        "dataclass_type": "Η τιμή πρέπει να είναι αντικείμενο",
        "list_type": "Η τιμή πρέπει να είναι λίστα",
        "tuple_type": "Η τιμή πρέπει να είναι λίστα",
        "set_type": "Η τιμή πρέπει να είναι λίστα",
        "bool_type": "Η τιμή πρέπει να είναι true ή false",
        "bool_parsing": "Η τιμή πρέπει να είναι true ή false",
        "int_type": _GREEK_WHOLE,
        "int_parsing": _GREEK_WHOLE,
        "int_parsing_size": "Ο αριθμός είναι πολύ μεγάλος",
        "int_from_float": "Η τιμή πρέπει να είναι ακέραιος αριθμός, χωρίς δεκαδικά",
        "float_type": _GREEK_NUMBER,
        "float_parsing": _GREEK_NUMBER,
        "decimal_type": _GREEK_NUMBER,
        "decimal_parsing": _GREEK_NUMBER,
        "decimal_max_digits": "Επιτρέπονται το πολύ {max_digits} ψηφία",
        "decimal_max_places": "Επιτρέπονται το πολύ {decimal_places} δεκαδικά ψηφία",
        "decimal_whole_digits": "Επιτρέπονται το πολύ {whole_digits} ψηφία πριν από την υποδιαστολή",
        "date_type": _GREEK_DATE,
        "date_parsing": _GREEK_DATE,
        "date_from_datetime_parsing": _GREEK_DATE,
        "date_from_datetime_inexact": "Η ημερομηνία δεν πρέπει να έχει ώρα",
        "date_past": "Η ημερομηνία πρέπει να είναι στο παρελθόν",
        "date_future": "Η ημερομηνία πρέπει να είναι στο μέλλον",
        "time_type": "Η ώρα πρέπει να είναι έγκυρη, στη μορφή ΩΩ:ΛΛ",
        "time_parsing": "Η ώρα πρέπει να είναι έγκυρη, στη μορφή ΩΩ:ΛΛ",
        "datetime_type": _GREEK_DATETIME,
        "datetime_parsing": _GREEK_DATETIME,
        "datetime_from_date_parsing": _GREEK_DATETIME,
        "datetime_object_invalid": _GREEK_DATETIME,
        "datetime_past": "Η στιγμή πρέπει να είναι στο παρελθόν",
        "datetime_future": "Η στιγμή πρέπει να είναι στο μέλλον",
        "timezone_naive": "Η ώρα δεν πρέπει να έχει ζώνη ώρας",
        "timezone_aware": "Η ώρα πρέπει να έχει ζώνη ώρας",
        "time_delta_type": "Η διάρκεια δεν είναι έγκυρη",
        "time_delta_parsing": "Η διάρκεια δεν είναι έγκυρη",
        "uuid_type": "Η τιμή πρέπει να είναι έγκυρο αναγνωριστικό",
        "uuid_parsing": "Η τιμή πρέπει να είναι έγκυρο αναγνωριστικό",
        "url_type": "Η διεύθυνση δεν είναι έγκυρη",
        "url_parsing": "Η διεύθυνση δεν είναι έγκυρη",
        "url_too_long": "Επιτρέπονται το πολύ {max_length} χαρακτήρες",
        "url_scheme": "Η διεύθυνση πρέπει να αρχίζει με {expected_schemes}",
        "bytes_too_long": "Επιτρέπονται το πολύ {max_length} byte",
        "bytes_too_short": "Χρειάζονται τουλάχιστον {min_length} byte",
        "union_tag_invalid": "Η τιμή δεν είναι μία από τις επιτρεπόμενες",
        "union_tag_not_found": "Η τιμή δεν είναι μία από τις επιτρεπόμενες",
        "missing_argument": "Υποχρεωτικό πεδίο",
        "unexpected_keyword_argument": "Αυτό το πεδίο δεν επιτρέπεται",
        "or": "ή",
    },
}

_APP_SENTENCE = {"value_error", "assertion_error"}


def add_validation_messages(language: str, messages: Mapping[str, str]) -> None:
    """Adds or replaces messages for `language`'s primary subtag (`el` for `el-CY`)."""
    VALIDATION_MESSAGES.setdefault(language.split("-")[0].lower(), {}).update(messages)


def validation_message(error: Mapping[str, Any], language: str) -> str:
    """One Pydantic error's message in `language`."""
    message = str(error.get("msg", ""))
    if language == DEFAULT_LANGUAGE:
        return message
    kind = str(error.get("type", ""))
    context = dict(error.get("ctx") or {})
    if kind in _APP_SENTENCE:
        sentence = context.get("error")
        return translate(str(sentence), language) if sentence is not None else message
    messages = VALIDATION_MESSAGES.get(language.split("-")[0].lower(), {})
    template = messages.get(kind)
    if template is None:
        return translate(message, language)
    if "expected" in context and "or" in messages:
        context["expected"] = str(context["expected"]).replace(" or ", f" {messages['or']} ")
    try:
        return template.format(**context)
    except (KeyError, IndexError, ValueError):
        return message
