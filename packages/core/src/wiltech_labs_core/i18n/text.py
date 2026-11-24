"""Text in the reader's language.

An app writes its sentences in English, and each English sentence is its own key: a catalogue per
language maps it to the translation. `t()` renders a sentence now, in the language of the request
being served (`LanguageMiddleware` sets it from `Accept-Language`); `Text` keeps the sentence and its
values to render later, in someone else's language (a notification, an email). A sentence nobody
translated stays English, so a missing entry never breaks a page.

    raise NotFoundError(t("Employee not found"))
    raise ConflictError(t("Their last employment ended on {day:%d/%m/%Y}: start after it", day=last_day))
    title = Text("{name} asked for leave", name=employee_name)   # rendered per recipient

Placeholders are `str.format` fields, format specs included, and the translation uses the same
names. A value that is itself a `Text` is rendered in the same language, and a date's day and month
names (`{day:%a %d %b}`) are the language's own.
"""

import re
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from typing import Optional, TypeVar

DEFAULT_LANGUAGE = "en-GB"

_language: ContextVar[str] = ContextVar("wiltech_labs_language", default=DEFAULT_LANGUAGE)
_catalogues: dict[str, dict[str, str]] = {}
_supported: list[str] = [DEFAULT_LANGUAGE]

K = TypeVar("K")


def add_translations(language: str, entries: Mapping[str, str]) -> None:
    """Adds `entries` (English sentence → translation) to `language`'s catalogue (`el-CY`), and the
    language to those `negotiate_language` offers. Call it once per catalogue at start-up; a later
    entry for the same sentence replaces the earlier one."""
    _catalogues.setdefault(language, {}).update(entries)
    if language not in _supported:
        _supported.append(language)


def clear_translations() -> None:
    """Forgets every catalogue (tests)."""
    _catalogues.clear()
    del _supported[1:]


def supported_languages() -> tuple[str, ...]:
    """The default language first, then each language with a catalogue, in the order added."""
    return tuple(_supported)


def catalogue(language: str) -> Mapping[str, str]:
    """`language`'s entries as added (empty for the default language, or one with none)."""
    return _catalogues.get(language, {})


def current_language() -> str:
    """The language of the request being served; the default outside one (a scheduled job)."""
    return _language.get()


@contextmanager
def use_language(language: Optional[str]) -> Iterator[None]:
    """Renders everything inside in `language` (the default for None), then restores the
    previous one: an email to one recipient, a job writing for one organisation."""
    token = _language.set(language or DEFAULT_LANGUAGE)
    try:
        yield
    finally:
        _language.reset(token)


def translate(sentence: str, language: Optional[str] = None) -> str:
    """`sentence` in `language` (the current one when None): its entry for the exact tag (`el-CY`),
    else for another tag of the same language (`el-GR` for `el`), else the sentence itself."""
    language = language or current_language()
    if language == DEFAULT_LANGUAGE:
        return sentence
    found = _catalogues.get(language, {}).get(sentence)
    if found is not None:
        return found
    primary = language.split("-")[0].lower()
    for tag, entries in _catalogues.items():
        if tag.split("-")[0].lower() == primary and sentence in entries:
            return entries[sentence]
    return sentence


# Day and month names by primary subtag; English is strftime's own (the C locale's). Months are in
# the form a date uses ("2 Νοεμβρίου 2026", the genitive). Nepali's are CLDR's, for the Gregorian
# calendar (its short month names are the long ones). `add_date_names` adds another language's.
_NAMES: dict[str, dict[str, tuple[str, ...]]] = {
    "el": {
        "a": ("Δευ", "Τρι", "Τετ", "Πέμ", "Παρ", "Σάβ", "Κυρ"),
        "A": ("Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή"),
        "b": ("Ιαν", "Φεβ", "Μαρ", "Απρ", "Μαΐ", "Ιουν", "Ιουλ", "Αυγ", "Σεπ", "Οκτ", "Νοε", "Δεκ"),
        "B": ("Ιανουαρίου", "Φεβρουαρίου", "Μαρτίου", "Απριλίου", "Μαΐου", "Ιουνίου", "Ιουλίου",
              "Αυγούστου", "Σεπτεμβρίου", "Οκτωβρίου", "Νοεμβρίου", "Δεκεμβρίου"),
    },
    "ne": {
        "a": ("सोम", "मङ्गल", "बुध", "बिहि", "शुक्र", "शनि", "आइत"),
        "A": ("सोमबार", "मङ्गलबार", "बुधबार", "बिहिबार", "शुक्रबार", "शनिबार", "आइतबार"),
        "b": ("जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन", "जुलाई", "अगस्ट", "सेप्टेम्बर",
              "अक्टोबर", "नोभेम्बर", "डिसेम्बर"),
        "B": ("जनवरी", "फेब्रुअरी", "मार्च", "अप्रिल", "मे", "जुन", "जुलाई", "अगस्ट", "सेप्टेम्बर",
              "अक्टोबर", "नोभेम्बर", "डिसेम्बर"),
    },
}


def add_date_names(language: str, short_days: Sequence[str], days: Sequence[str], short_months: Sequence[str],
                   months: Sequence[str]) -> None:
    """`format_date`'s `%a %A %b %B` for `language` (its primary subtag: `ne-NP` names `ne`): the
    days from Monday, the months from January, in the form a date uses. Replaces any it had."""
    if len(short_days) != 7 or len(days) != 7 or len(short_months) != 12 or len(months) != 12:
        raise ValueError("give 7 days and 12 months, short and long")
    _NAMES[language.split("-")[0].lower()] = {
        "a": tuple(short_days), "A": tuple(days), "b": tuple(short_months), "B": tuple(months),
    }
_DIRECTIVE = re.compile(r"%(-?[A-Za-z%])")


def format_date(value: date, pattern: str, language: Optional[str] = None) -> str:
    """`strftime` with the day and month names (`%a %A %b %B`) of `language` (the current one when
    None), and `%-d` / `%-m` / `%-H` without the leading zero on every platform."""
    names = _NAMES.get((language or current_language()).split("-")[0].lower(), {})

    def directive(match: re.Match) -> str:
        code = match.group(1)
        if code.startswith("-"):
            return str(int(value.strftime("%" + code[1:])))
        if code in names:
            index = value.weekday() if code in "aA" else value.month - 1
            return names[code][index]
        return value.strftime("%" + code)

    return _DIRECTIVE.sub(directive, pattern)


class _InLanguage:
    """A date as a format field: its spec goes through `format_date` in one language."""

    __slots__ = ("value", "language")

    def __init__(self, value: date, language: str) -> None:
        self.value = value
        self.language = language

    def __format__(self, spec: str) -> str:
        return format_date(self.value, spec, self.language) if spec else str(self.value)

    def __str__(self) -> str:
        return str(self.value)


def _field(value: object, language: str) -> object:
    if isinstance(value, Text):
        return value.render(language)
    if isinstance(value, (date, datetime)):
        return _InLanguage(value, language)
    return value


def render(template: str, params: Mapping[str, object], language: Optional[str] = None) -> str:
    """The template translated into `language`, its fields filled from `params`. A translation that
    names a field the params don't have falls back on the English sentence, rather than failing."""
    language = language or current_language()
    text = translate(template, language)
    if not params:
        return text
    values = {key: _field(value, language) for key, value in params.items()}
    try:
        return text.format(**values)
    except (KeyError, IndexError, ValueError):
        return template.format(**{key: _field(value, DEFAULT_LANGUAGE) for key, value in params.items()})


def t(template: str, /, **params: object) -> str:
    """The sentence in the current language, its fields filled from `params`."""
    return render(template, params)


def N_(sentence: str) -> str:
    """Marks a sentence for translation where it is defined (a module constant) and returns it
    unchanged: it is translated where it is shown, with `t(value)` or `translate(value)`."""
    return sentence


class Text:
    """A sentence and its values, rendered when shown: in a given language with `render(language)`,
    in the current one with `str()`. Two are equal when their template and values are."""

    __slots__ = ("template", "params")

    def __init__(self, template: str, /, **params: object) -> None:
        self.template = template
        self.params: dict[str, object] = params

    def render(self, language: Optional[str] = None) -> str:
        return render(self.template, self.params, language)

    def __str__(self) -> str:
        return self.render()

    def __repr__(self) -> str:
        return f"Text({self.template!r}, **{self.params!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Text) and (self.template, self.params) == (other.template, other.params)

    def __hash__(self) -> int:
        return hash(self.template)


class Labels(Mapping[K, str]):
    """A fixed mapping of keys to English labels (`{Status.APPROVED: "Approved"}`) whose values are
    translated each time they are read, so a module constant follows the request's language."""

    __slots__ = ("_labels",)

    def __init__(self, labels: Mapping[K, str]) -> None:
        self._labels = dict(labels)

    def __getitem__(self, key: K) -> str:
        return translate(self._labels[key])

    def __iter__(self) -> Iterator[K]:
        return iter(self._labels)

    def __len__(self) -> int:
        return len(self._labels)

    def english(self, key: K) -> str:
        """The label as written, untranslated."""
        return self._labels[key]

    def __repr__(self) -> str:
        return f"labels({self._labels!r})"


def labels(mapping: Mapping[K, str]) -> Labels[K]:
    """`Labels` over `mapping`: `labels({Status.APPROVED: "Approved"})`."""
    return Labels(mapping)


def negotiate_language(header: Optional[str], supported: Optional[tuple[str, ...]] = None) -> str:
    """The best of the `supported` languages (by default those with a catalogue) for an
    `Accept-Language` header: `el-CY,el;q=0.9,en;q=0.8` gives `el-CY`, `el` gives `el-CY` too, and
    no header, or nothing supported in it, gives the default language."""
    offered = supported or supported_languages()
    if not header:
        return DEFAULT_LANGUAGE
    wanted: list[tuple[float, int, str]] = []
    for index, part in enumerate(header.split(",")):
        pieces = part.strip().split(";")
        tag = pieces[0].strip()
        quality = 1.0
        for piece in pieces[1:]:
            name, _, value = piece.strip().partition("=")
            if name.strip() == "q":
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
        if tag and tag != "*" and quality > 0:
            wanted.append((-quality, index, tag))
    lowered = {language.lower(): language for language in offered}
    for _, _, tag in sorted(wanted):
        exact = lowered.get(tag.lower())
        if exact:
            return exact
        primary = tag.split("-")[0].lower()
        for language in offered:
            if language.split("-")[0].lower() == primary:
                return language
    return DEFAULT_LANGUAGE
