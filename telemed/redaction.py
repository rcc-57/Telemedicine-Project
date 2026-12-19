"""Local checks on entity suggestions. Never cache or log user utterances."""

import re
from functools import lru_cache


@lru_cache(maxsize=1)
def _dictionary():
    import pymorphy3

    return pymorphy3.MorphAnalyzer()


EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-zА-Яа-я]{2,}")
DOCUMENT = re.compile(r"\b(?:\d{3}-\d{3}-\d{3}\s?\d{2}|\d{4}\s\d{6}|\d{16})\b")
DOC_CUE = re.compile(r"\b(?:паспорт\w*|полис\w*|снилс\w*|инн|документ\w*|удостоверени\w*)\b", re.I)
CONTACT = re.compile(r"\b(?:телефон\w*|мобильн\w*|звон\w*|позвон\w*|сотов\w*)\b", re.I)
BIRTH = re.compile(r"\b(?:рождени\w*|родил(?:ся|ась|ись)|рожд[её]н\w*)\b", re.I)
MONTH = re.compile(
    r"\b(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр)\w*", re.I
)
DATE = re.compile(r"\b[0-3]?\d[./-][01]?\d[./-](?:19|20)?\d\d\b")
STREET = re.compile(
    r"\b(?:ул(?:иц\w*)?|проспект\w*|переул\w*|шоссе|набережн\w*|бульвар\w*|микрорайон\w*|дом[е]?|квартир\w*|корпус\w*|кв|д)\b",
    re.I,
)
WORK = re.compile(
    r"\b(?:компани\w*|организаци\w*|ооо|пао|ао|оао|фирм\w*|завод\w*|клиник\w*|больниц\w*|школ\w*|университет\w*|поликлиник\w*|работаю в|работает в)\b",
    re.I,
)
INTRO = re.compile(
    r"\b(?:зовут|имя|фамилия|отчество|доктор|врач|пациент(?:ка)?)\s*[:—-]?\s*$", re.I
)
WORD = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")
NUMBER = re.compile(
    r"\d|\b(?:ноль|нул\w*|один|два|три|четыре|пять|шесть|семь|восемь|девять|тысяч\w*|двадцат\w*|тридцат\w*)\b",
    re.I,
)


def _proper(word, categories):
    # Unknown words get guessed tags. Do not treat those guesses as dictionary entries.
    morph = _dictionary()
    return (
        len(word) > 1
        and morph.word_is_known(word)
        and any(
            p.tag.grammemes & categories
            and (p.score >= 0.1 or p.tag.POS == "NOUN" and "Patr" in p.tag)
            for p in morph.parse(word)
        )
    )


def _person(words, prefix, suffix):
    if not words or len(words) > 5:
        return False
    if re.match(r"\s*\d+\s*(?:мг|мл|мкг|таблет)", suffix, re.I):
        return False
    # Keep rare surnames in a full name. A capital at the start of an
    # utterance alone is not evidence that a common noun is a person's name.
    known = [_proper(w, {"Name", "Surn", "Patr"}) for w in words]
    introduced = bool(INTRO.search(prefix))
    if len(words) == 1 and len(words[0]) == 1:
        return False
    if (
        not any(known)
        and not introduced
        and re.search(r"\b(?:принимаю|пью|назначили|таблетки|лекарство|препарат)\s*$", prefix, re.I)
    ):
        return False
    for w, name in zip(words, known):
        if name or (any(known) and len(w) == 1 and w.isupper()):
            continue
        if not (introduced or any(known) or (w.istitle() and not _dictionary().word_is_known(w))):
            return False
        if not w.istitle() and not (introduced and not _dictionary().word_is_known(w)):
            return False
    return True


def plausible(kind, match):
    value = match.group()
    source = match.string
    prefix = re.split(r"[.!?;,\n]", source[max(0, match.start() - 64) : match.start()])[-1]
    suffix = source[match.end() : match.end() + 30]
    context = prefix + value
    words = WORD.findall(value)
    if kind == "EMAIL":
        return bool(
            EMAIL.fullmatch(value) or re.fullmatch(r"\S+\s+собака\s+\S+\s+точка\s+\S+", value, re.I)
        )
    if kind in {"DOCUMENT", "BIRTHDATE", "ADDRESS"} and (
        re.match(r"\s*(?:мг|мл|мкг|градус\w*|раз\w*|дн\w*|лет|час\w*|недел\w*)\b", suffix, re.I)
        and re.fullmatch(r"[\d\s.,/-]+", value)
    ):
        return False
    if kind == "DOCUMENT":
        if CONTACT.search(context) and not DOC_CUE.search(context):
            return False
        if DOCUMENT.fullmatch(value):
            return True
        return bool(
            DOC_CUE.search(context)
            and NUMBER.search(value)
            and (len(re.findall(r"\d", value)) >= 5 or len(NUMBER.findall(value)) >= 3)
        )
    if kind == "BIRTHDATE":
        return bool(
            BIRTH.search(context)
            and (NUMBER.search(value) or MONTH.search(value))
            or DATE.search(value)
            and not prefix.strip()
        )
    if kind == "PERSON":
        return not re.search(r"\d", value) and _person(words, prefix, suffix)
    if kind == "ADDRESS":
        if any(_proper(w, {"Geox"}) for w in words):
            return True
        if STREET.search(context) or re.search(
            r"\b(?:адрес|город|живу в|проживаю в)\b", context, re.I
        ):
            return bool(
                NUMBER.search(value)
                or any(len(w) > 1 and w.istitle() and not STREET.fullmatch(w) for w in words)
            )
        return False
    if kind == "ORGANIZATION":
        return bool(
            re.search(r'[«"][^»"]+[»"]', value)
            or WORK.search(context)
            and (
                re.search(r"\d", value)
                or any(w[0].isupper() and not WORK.fullmatch(w) for w in words)
            )
            or any(_proper(w, {"Orgn"}) and not WORK.fullmatch(w) for w in words)
        )
    return False


def occurrences(text, value):
    """Match complete words, so e.g. a name cannot replace part of a medicine."""
    left = r"(?<!\w)" if value[0].isalnum() else ""
    right = r"(?!\w)" if value[-1].isalnum() else ""
    # Preserve case for ambiguous single words such as Любовь and любовь.
    flags = re.IGNORECASE if value.isupper() or " " in value else 0
    return re.finditer(left + re.escape(value) + right, text, flags)
