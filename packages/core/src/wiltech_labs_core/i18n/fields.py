"""A response field that shows a built-in English value in the reader's language."""

from typing import Annotated

from pydantic import AfterValidator

from wiltech_labs_core.i18n.text import translate

# A name the app wrote, stored and possibly renamed since (a default leave type, a checklist step):
# while it is still the English sentence it is shown translated, and once renamed, as typed. Use it
# on response models only: on a request model it would store the translation.
Translated = Annotated[str, AfterValidator(lambda value: translate(value))]
