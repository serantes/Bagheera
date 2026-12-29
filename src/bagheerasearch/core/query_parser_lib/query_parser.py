#!/usr/bin/env python

"""
Bagheera Query Parser
Converts natural language date expressions (English, Galician and Spanish)
into Baloo-compatible queries.
"""

import calendar
import re
import unicodedata
from datetime import datetime, timedelta

from . import KEYWORDS
from ..quotes import split_quoted


# Baloo keeps no older date: the first day of 1970 in UTC is still the day
# before in some places.
_FIRST_DAY = datetime(1969, 12, 31)
# More units than that ago is always before.
_MOST_UNITS = 10 ** 6


def _without_accents(text: str) -> str:
    """Uppercase text without accents or tildes ("AÑO" is "ANO")."""
    return "".join(c for c in unicodedata.normalize("NFD", text.upper())
                   if not unicodedata.combining(c))


class BagheeraQueryParser:
    """Converts the date expressions of a query into Baloo date ranges.

    The expressions are understood in English, Galician and Spanish at the
    same time, whatever the language of the system, so a saved search works
    everywhere. Their first word (MODIFIED or MODIFICADO) is written in
    uppercase; accents and the articles of the Galician and Spanish forms
    are optional.
    """

    # Number words of the three languages; no word means different numbers
    # in two of them.
    NUMBER_MAP: dict[str, int] = {
        'ONE': 1, 'TWO': 2, 'THREE': 3, 'FOUR': 4, 'FIVE': 5,
        'SIX': 6, 'SEVEN': 7, 'EIGHT': 8, 'NINE': 9, 'TEN': 10,
        'ELEVEN': 11, 'TWELVE': 12, 'THIRTEEN': 13, 'FOURTEEN': 14,
        'FIFTEEN': 15, 'SIXTEEN': 16, 'SEVENTEEN': 17, 'EIGHTEEN': 18,
        'NINETEEN': 19, 'TWENTY': 20,
        # Spanish.
        'UNO': 1, 'UN': 1, 'UNA': 1, 'DOS': 2, 'TRES': 3, 'CUATRO': 4,
        'CINCO': 5, 'SEIS': 6, 'SIETE': 7, 'OCHO': 8, 'NUEVE': 9, 'DIEZ': 10,
        'ONCE': 11, 'DOCE': 12, 'TRECE': 13, 'CATORCE': 14, 'QUINCE': 15,
        'DIECISÉIS': 16, 'DIECISIETE': 17, 'DIECIOCHO': 18, 'DIECINUEVE': 19,
        'VEINTE': 20,
        # Galician.
        'UNHA': 1, 'DOUS': 2, 'DÚAS': 2, 'CATRO': 4, 'SETE': 7, 'OITO': 8,
        'NOVE': 9, 'DEZ': 10, 'DEZASEIS': 16, 'DEZASETE': 17, 'DEZAOITO': 18,
        'DEZANOVE': 19, 'VINTE': 20,
    }
    _NUMBERS = {_without_accents(word): value
                for word, value in NUMBER_MAP.items()}

    # The number of a LAST <N> or <N> AGO expression: digits or a number
    # word. Only there: "One Direction MODIFIED TODAY" keeps its "One".
    _NUMBER = r"(\d+|" + "|".join(sorted(
        set(NUMBER_MAP) | set(_NUMBERS), key=len, reverse=True)) + r")"
    # A unit, singular or plural, in any of the languages.
    _UNIT = (r"(DAYS?|WEEKS?|MONTHS?|YEARS?"
             r"|D[IÍ]AS?|SEMANAS?|MES(?:ES)?|A[ÑN]OS?)")
    _UNITS = (("DAY", ("DAY", "DIA")), ("WEEK", ("WEEK", "SEMANA")),
              ("MONTH", ("MONTH", "MES")), ("YEAR", ("YEAR", "ANO")))

    # Pre-compile regex patterns for performance. Each pattern has the
    # English form first, then the Galician and Spanish one.
    _TODAY_PATTERN = re.compile(
        r"\b(?:MODIFIED\s+TODAY|MODIFICADO\s+(?:HOY|HOXE))\b",
        re.IGNORECASE)
    _YESTERDAY_PATTERN = re.compile(
        r"\b(?:MODIFIED\s+YESTERDAY|MODIFICADO\s+(?:AYER|ONTE))\b",
        re.IGNORECASE)
    # THIS <unit>: ESTE MES, ESTA SEMANA.
    _THIS_PATTERN = re.compile(
        r"\b(?:MODIFIED\s+THIS|MODIFICADO\s+EST[EA])\s+" + _UNIT + r"\b",
        re.IGNORECASE)
    # LAST <unit>, the previous calendar unit: [EL|LA|O|A] MES PASADO.
    _LAST_PATTERN = re.compile(
        r"\b(?:MODIFIED\s+LAST\s+" + _UNIT
        + r"|MODIFICADO\s+(?:(?:EL|LA|O|A)\s+)?" + _UNIT
        + r"\s+PASAD[OA])\b",
        re.IGNORECASE)
    # LAST <N> <units>: [LOS|LAS|OS|AS] ÚLTIMOS 7 DÍAS.
    _LAST_N_PATTERN = re.compile(
        r"\b(?:MODIFIED\s+LAST"
        r"|MODIFICADO\s+(?:(?:LOS|LAS|OS|AS)\s+)?[UÚ]LTIM[OA]S)"
        r"\s+" + _NUMBER + r"\s+" + _UNIT + r"\b",
        re.IGNORECASE)
    # <N> <units> AGO: HACE 3 DÍAS, HAI 3 DÍAS.
    _AGO_PATTERN = re.compile(
        r"\b(?:MODIFIED\s+" + _NUMBER + r"\s+" + _UNIT + r"\s+AGO"
        r"|MODIFICADO\s+(?:HACE|HAI)\s+" + _NUMBER + r"\s+" + _UNIT + r")\b",
        re.IGNORECASE)

    def __init__(self):
        # Initialize today, but it will be refreshed on each parse_date call
        self.today = datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0)

    def _number(self, text: str) -> int:
        """Return the value of the number of an expression: digits or a
        number word from one to twenty, in any case and language."""
        if text.isdigit():
            digits = text.lstrip("0") or "0"
            return int(digits) if len(digits) < 7 else _MOST_UNITS
        return self._NUMBERS[_without_accents(text)]

    def _unit(self, text: str) -> str:
        """Return the unit (DAY, WEEK, MONTH or YEAR) of a unit word in
        any language, singular or plural."""
        word = _without_accents(text)
        for unit, stems in self._UNITS:
            if word.startswith(stems):
                return unit
        raise ValueError(f"Unknown unit: {text}")

    @staticmethod
    def _groups(match) -> list:
        """The groups of an alternation that matched (the others are
        None)."""
        return [group for group in match.groups() if group is not None]

    def _safe_replace_date(self, dt: datetime, year: int | None = None,
                           month: int | None = None,
                           day: int | None = None) -> datetime:
        """Handles date replacement safely (e.g., Feb 29 on non-leap years)."""
        try:
            return dt.replace(
                year=year if year is not None else dt.year,
                month=month if month is not None else dt.month,
                day=day if day is not None else dt.day
            )
        except ValueError:
            # Likely Feb 29 issue, fallback to day 28
            return dt.replace(
                year=year if year is not None else dt.year,
                month=month if month is not None else dt.month,
                day=28
            )

    def _add_months(self, dt: datetime, months: int) -> datetime:
        """Robust month addition/subtraction."""
        month = dt.month - 1 + months
        year = dt.year + month // 12
        month = month % 12 + 1
        day = min(dt.day, calendar.monthrange(year, month)[1])
        return dt.replace(year=year, month=month, day=day)

    def _get_start_of_unit(
            self, dt: datetime, unit: str, offset: int = 0) -> datetime:
        if unit == 'YEAR':
            target_year = dt.year - offset
            return dt.replace(year=target_year, month=1, day=1)
        if unit == 'MONTH':
            # Subtract offset months, then snap to day 1
            target_dt = self._add_months(dt, -offset)
            return target_dt.replace(day=1)
        if unit == 'WEEK':
            # Monday is 0
            return dt - timedelta(days=dt.weekday() + (offset * 7))
        if unit == 'DAY':
            return dt - timedelta(days=offset)
        return dt

    def _subtract_units(self, dt: datetime, unit: str, n: int) -> datetime:
        """Return the date some units before another one, or the first one
        that Baloo keeps."""
        try:
            if unit == 'YEAR':
                date = self._safe_replace_date(dt, year=dt.year - n)
            elif unit == 'MONTH':
                date = self._add_months(dt, -n)
            else:
                date = dt - timedelta(days=n * 7 if unit == 'WEEK' else n)
        except (ValueError, OverflowError):  # Before the year 1.
            return _FIRST_DAY
        return max(date, _FIRST_DAY)

    def parse_date(self, query):
        """Return a query with its date expressions written as Baloo date
        ranges. A quoted text is not one: title:"MODIFIED TODAY"."""
        # Quick exit: If the query doesn't contain 'MODIFIED ' (case sensitive),
        # we can skip the heavy regex processing entirely.
        if not query or not any(word in query for word in KEYWORDS):
            return query

        self.today = datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0)
        return "".join(part if quoted else self._replace_dates(part)
                       for quoted, part in split_quoted(query))

    def _replace_dates(self, query):
        """Replace the date expressions of a text without quotes."""
        q = query

        # 1. Replacement of TODAY / YESTERDAY
        q = self._TODAY_PATTERN.sub(
                   f"modified={self.today.strftime('%Y-%m-%d')}",
                   q)

        yest = self.today - timedelta(days=1)
        q = self._YESTERDAY_PATTERN.sub(
                   f"modified={yest.strftime('%Y-%m-%d')}",
                   q)

        # 2. Replacement of (LAST/THIS) (YEAR/MONTH/WEEK/DAY) tokens.
        # We use re.sub to locate these patterns anywhere within the query
        # string and replace them with their corresponding date range or value.
        def replace_simple(m, mod):
            unit = self._unit(self._groups(m)[0])

            if mod == "THIS":
                start = self._get_start_of_unit(
                    self.today, unit).strftime('%Y-%m-%d')
                end = (self.today + timedelta(days=1)).strftime('%Y-%m-%d')
            else:
                # LAST unit: Start of previous unit -> Start of current unit
                start = self._get_start_of_unit(self.today, unit,
                                                offset=1).strftime('%Y-%m-%d')
                end = (self._get_start_of_unit(self.today, unit)).strftime(
                    '%Y-%m-%d')
            return f"(modified>={start} AND modified<{end})"

        q = self._THIS_PATTERN.sub(lambda m: replace_simple(m, "THIS"), q)
        q = self._LAST_PATTERN.sub(lambda m: replace_simple(m, "LAST"), q)

        # 3. Replacement of LAST <N> (YEAR/MONTH/WEEK/DAY)
        def replace_last_n(m):
            n, unit = self._groups(m)
            unit = self._unit(unit)
            n_val = self._number(n)

            # Rolling window: Now minus N units TO Now (exclusive of tomorrow)
            if unit in ('DAY', 'WEEK'):
                # Today is one of the days.
                days = n_val * 7 if unit == 'WEEK' else n_val
                unit, n_val = 'DAY', max(0, days - 1)
            start = self._subtract_units(
                self.today, unit, n_val).strftime('%Y-%m-%d')

            end = (self.today + timedelta(days=1)).strftime('%Y-%m-%d')
            return f"(modified>={start} AND modified<{end})"

        q = self._LAST_N_PATTERN.sub(replace_last_n, q)

        # 4. Replacement of <N> AGO
        def replace_ago(m):
            n, unit = self._groups(m)
            unit = self._unit(unit)
            n_val = self._number(n)

            # "2 MONTHS AGO": Whole calendar period of that month
            # Base is Start-Of-Current-Unit
            base_start = self._get_start_of_unit(self.today, unit, offset=0)

            # Start: Base - N
            start = self._subtract_units(base_start, unit, n_val)
            # End: Base - (N-1)
            end = self._subtract_units(base_start, unit, n_val - 1)

            return f"(modified>={start.strftime(
                '%Y-%m-%d')} AND modified<{end.strftime('%Y-%m-%d')})"

        q = self._AGO_PATTERN.sub(replace_ago, q)

        return q


if __name__ == '__main__':
    # Basic unit tests for date parsing
    test_queries = [
        "MODIFIED TODAY",
        "first MODIFIED YESTERDAY last",
        "MODIFIED ONE DAY AGO",
        "MODIFIED TWO DAYS AGO",
        "MODIFIED THREE DAYS AGO",
        "MODIFIED LAST TWO DAYS",
        "MODIFIED THIS WEEK",
        "MODIFIED LAST WEEK",
        "MODIFIED LAST TWO WEEKS",
        "MODIFIED ONE WEEK AGO",
        "MODIFIED TWO WEEKS AGO",
        "MODIFIED THREE WEEKS AGO",
        "MODIFIED THIS MONTH",
        "MODIFIED LAST MONTH",
        "MODIFIED LAST TWO MONTHS",
        "MODIFIED ONE MONTH AGO",
        "MODIFIED TWO MONTHS AGO",
        "MODIFIED THREE MONTHS AGO",
        "MODIFIED THIS YEAR",
        "MODIFIED LAST YEAR",
        "MODIFIED LAST TWO YEARS",
        "MODIFIED ONE YEAR AGO",
        "MODIFIED TWO YEARS AGO",
        "MODIFIED THREE YEARS AGO",
        "foto MODIFIED LAST 2 YEARS"
    ]

    parser = BagheeraQueryParser()
    print(f"Testing {__file__}:")
    for q in test_queries:
        print(f"  Input:  '{q}'")
        print(f"  Output: '{parser.parse_date(q)}'")
        print("-" * 20)

    test_queries = [
        "MODIFIED TODAYMODIFIED TODAY",
        "MODIFIED yesterday",
        "MODIFIED THIS MONTHMODIFIED THIS WEEK",
        "MODIFIED LAST YEARMODIFIED YESTERDAY",
        "modified TODAY",
        "modified today"
    ]
    parser = BagheeraQueryParser()
    print(f"Testing {__file__}:")
    for q in test_queries:
        print(f"  Input:  '{q}'")
        print(f"  Output: '{parser.parse_date(q)}'")
        print("-" * 20)
