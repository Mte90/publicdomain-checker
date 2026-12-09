# This file is part of Public Domain Checker for Wiki Commons
# <https://github.com/Mte90/publicdomain-checker>.
# Written in 2026 by Daniele Scasciafratte.
#
# To the extent possible under law, the author(s) have dedicated all
# copyright and related and neighboring rights to this software to the
# public domain worldwide. This software is distributed without any
# warranty.
#
# You should have received a copy of the CC0 Public Domain Dedication
# along with this software. If not, see
# <https://creativecommons.org/publicdomain/zero/1.0/>.
#
# SPDX-FileCopyrightText: 2026 Daniele Scasciafratte
# SPDX-License-Identifier: CC0-1.0

"""Italian public-domain checker: deterministic evaluation of L. 633/1941.

Import the rules module and call ``evaluate`` (or ``evaluate_many``) with facts
extracted from an image::

    from pd_checker import rules
    verdict = rules.evaluate(facts, current_year=2026)
"""

from .core import rules
from .core.rules import (
    NOT_PUBLIC_DOMAIN,
    PUBLIC_DOMAIN,
    RULE_TABLE_VERSION,
    UNCERTAIN,
    evaluate,
    evaluate_many,
)

__all__ = [
    "rules",
    "PUBLIC_DOMAIN",
    "NOT_PUBLIC_DOMAIN",
    "UNCERTAIN",
    "RULE_TABLE_VERSION",
    "evaluate",
    "evaluate_many",
]
