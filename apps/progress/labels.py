"""Words the child reads for the names in data/game.toml.

The names themselves live only in game.toml (CLAUDE.md, rule 2); this is the
translation layer for them, and a test checks it covers exactly those names.
"""

from __future__ import annotations

from django.utils.translation import gettext_lazy as _

STAT_LABELS = {
    "dribble": _("Дрибъл"),
    "shooting": _("Стрелба"),
    "passing": _("Пас"),
    "speed": _("Бързина"),
    "discipline": _("Дисциплина"),
    "game_iq": _("Игрови разум"),
}

#: The stats a clip feeds. Until there is a video, the card says how to unlock them.
TECHNICAL_STATS = ("dribble", "shooting", "passing", "speed")
