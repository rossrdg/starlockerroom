"""The child's daily cycle: one page (/play/) and one POST per action.

Every action redirects back to /play/ (POST -> GET), to the first thing not done
yet (#next), so a reload repeats nothing; what it gave is shown once, as a
message. A new level and new rewards are messages too, with tags /play/ reads to
show them in one window; on any other page they would still read as plain text.
Only a signed-in child plays: ``request.child`` comes from the child's own
cookie (apps.accounts.child_session).
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import wraps
from typing import Any

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST, require_safe

from apps.content import animations
from apps.content.models import Habit, TrainingActivity
from apps.progress import extensions, services
from apps.progress.forms import DayForm, HabitsForm, QuizForm, TrainingForm
from apps.progress.labels import STAT_LABELS
from apps.progress.rules import Kind, Refusal, Step, next_step
from config import clock


def child_required(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    @wraps(view)
    def wrapper(request: HttpRequest, *args, **kwargs) -> HttpResponse:
        if request.child is None:
            return redirect("progress:play")
        return view(request, *args, **kwargs)

    return wrapper


def _habits() -> list[Habit]:
    return list(Habit.objects.order_by("position"))


def _activities() -> list[TrainingActivity]:
    return list(TrainingActivity.objects.order_by("position"))


#: The tags of a message, read by _said(): the level reached, the ref of one
#: reward, and the step the message belongs to when that is not the next one.
LEVEL_TAG = "level:"
REWARD_TAG = "reward:"
STEP_TAG = "step:"


@dataclass
class _Said:
    """The messages of the last action, sorted by where /play/ shows them."""

    notes: list[str] = field(default_factory=list)
    level: int | None = None
    refs: list[str] = field(default_factory=list)
    step: Step | None = None


def _said(request: HttpRequest) -> _Said:
    said = _Said()
    for message in messages.get_messages(request):
        note = True
        for tag in (message.extra_tags or "").split():
            if tag.startswith(LEVEL_TAG):
                said.level, note = int(tag.removeprefix(LEVEL_TAG)), False
            elif tag.startswith(REWARD_TAG):
                said.refs.append(tag.removeprefix(REWARD_TAG))
                note = False
            elif tag.startswith(STEP_TAG):
                said.step = Step(tag.removeprefix(STEP_TAG))
        if note:
            said.notes.append(str(message))
    return said


def _rewards(request: HttpRequest, said: _Said, now: dt.datetime) -> dict[str, Any] | None:
    """The one window for everything new: the level first, then the rewards."""
    if said.level is None and not said.refs:
        return None
    return {
        "level": said.level,
        "parts": [
            {
                "template": extension.reward_template,
                "data": extension.reward_context(request.child, now, said.refs),
            }
            for extension in extensions.extensions()
        ]
        if said.refs
        else [],
    }


def _back() -> HttpResponse:
    """To /play/, at the first thing not done yet - not at the hero every time."""
    return redirect(reverse("progress:play") + "#next")


@require_safe
@never_cache
def play(request: HttpRequest) -> HttpResponse:
    if request.child is None:
        return render(request, "accounts/child/signed_out.html")
    now = clock.now()
    progress = services.progress(request.child, now)
    card = services.card(progress)
    said = _said(request)
    return render(
        request,
        "progress/play.html",
        {
            "child": request.child,
            "progress": progress,
            "card": card,
            "next": said.step or next_step(progress.today),
            "notes": said.notes,
            "rewards": _rewards(request, said, now),
            "day_done": progress.today.started and progress.today.quiz_done,
            "habits_form": HabitsForm(habits=_habits()),
            "training_form": TrainingForm(activities=_activities()),
            "stories": services.stories(request.child, now),
            "rules": services.rules_shelf(request.child, now),
            "extensions": [
                {
                    "template": extension.play_template,
                    "line": extension.line_template,
                    "data": extension.play_context(request.child, now),
                }
                for extension in extensions.extensions()
            ],
            "shelves": [
                {
                    "template": extension.shelf_template,
                    "data": extension.shelf_context(request.child, now),
                }
                for extension in extensions.extensions()
                if extension.shelf_template and extension.shelf_context is not None
            ],
        },
    )


_REFUSALS = {
    Refusal.NOT_PLAYING: lambda: _("Днес няма нов ден."),
    Refusal.DAY_OVER: lambda: _("Този ден свърши. Ето днешния."),
    Refusal.STORY_FIRST: lambda: _("Първо прочети историята."),
    Refusal.DONE: lambda: _("Това вече е отбелязано."),
}


def _tell(request: HttpRequest, award: services.Award) -> HttpResponse:
    if award.refused is not None:
        messages.info(request, _REFUSALS[award.refused]())
        return _back()
    parts = [_("+%(xp)s XP.") % {"xp": award.xp}]
    if award.stat:
        parts.append(_("+1 %(stat)s.") % {"stat": STAT_LABELS[award.stat]})
    for name, points in award.grown.items():
        parts.append(_("+%(n)s %(stat)s.") % {"n": points, "stat": STAT_LABELS[name]})
    messages.success(request, " ".join(parts))
    if award.bonus:
        messages.success(
            request,
            _("Стрийк %(n)s: бонус +%(xp)s XP.") % {"n": award.streak, "xp": award.bonus},
        )
    if award.level_up:
        messages.success(
            request,
            _("Ниво %(n)s!") % {"n": award.level_up},
            extra_tags=f"{LEVEL_TAG}{award.level_up}",
        )
    if award.news:
        messages.success(
            request,
            _("Ново в съблекалнята: %(news)s.") % {"news": ", ".join(n.text for n in award.news)},
            extra_tags=" ".join(f"{REWARD_TAG}{n.ref}" for n in award.news),
        )
    return _back()


def _day_action(request: HttpRequest, kind: Kind) -> HttpResponse:
    form = DayForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest()
    award = services.act(request.child, kind, clock.now(), day_number=form.cleaned_data["day"])
    return _tell(request, award)


@require_POST
@child_required
def story(request: HttpRequest) -> HttpResponse:
    return _day_action(request, Kind.STORY)


@require_POST
@child_required
def quiz(request: HttpRequest) -> HttpResponse:
    form = QuizForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest()
    try:
        award = services.act(
            request.child,
            Kind.QUIZ,
            clock.now(),
            day_number=form.cleaned_data["day"],
            option_id=form.cleaned_data["option"],
        )
    except services.UnknownOption:
        return HttpResponseBadRequest()
    return _tell(request, award)


@require_POST
@child_required
def habits(request: HttpRequest) -> HttpResponse:
    form = HabitsForm(request.POST, habits=_habits())
    if not form.is_valid():
        messages.info(
            request,
            _("Отговори за всеки навик - с да или не."),
            extra_tags=f"{STEP_TAG}{Step.HABITS}",
        )
        return _back()
    # The answers end here: they give the same XP and are stored nowhere.
    return _tell(request, services.act(request.child, Kind.HABITS, clock.now()))


@require_POST
@child_required
def training(request: HttpRequest) -> HttpResponse:
    """Днес тренирах: the ids of the ticked activities, or "rest". Never points."""
    form = TrainingForm(request.POST, activities=_activities())
    if not form.is_valid():
        return HttpResponseBadRequest()
    if form.is_empty:
        messages.info(
            request,
            _("Отметни какво си тренирал или натисни „Днес почивах“."),
            extra_tags=f"{STEP_TAG}{Step.TRAINING}",
        )
        return _back()
    try:
        award = services.act(
            request.child,
            Kind.TRAINING,
            clock.now(),
            activities=form.cleaned_data["activities"],
        )
    except services.UnknownActivity:
        return HttpResponseBadRequest()
    return _tell(request, award)


@require_safe
@never_cache
@child_required
def stories(request: HttpRequest) -> HttpResponse:
    """Every day of the season; the reached ones open to read again."""
    return render(
        request, "progress/stories.html", {"shelf": services.stories(request.child, clock.now())}
    )


@require_safe
@never_cache
@child_required
def stories_day(request: HttpRequest, number: int) -> HttpResponse:
    """One story again: the text and its sources. No question, no form, no XP.

    A day ahead of the child is 404 - the same answer as a day that does not
    exist, so the address tells nothing.
    """
    day = services.story(request.child, clock.now(), number)
    if day is None:
        raise Http404
    return render(request, "progress/story.html", {"day": day})


@require_safe
@never_cache
@child_required
def rules(request: HttpRequest) -> HttpResponse:
    """The rules of the weeks begun, to read again (slice 8c). Reading gives nothing."""
    return render(
        request, "progress/rules.html", {"shelf": services.rules_shelf(request.child, clock.now())}
    )


@require_safe
@never_cache
@child_required
def rules_rule(request: HttpRequest, number: int) -> HttpResponse:
    """One rule again. A rule ahead of the child is 404, like one that does not exist."""
    rule = services.rule_page(request.child, clock.now(), number)
    if rule is None:
        raise Http404
    return render(request, "progress/rule.html", {"rule": rule})


@require_safe
@never_cache
@xframe_options_sameorigin
@child_required
def rules_animation(request: HttpRequest, number: int) -> HttpResponse:
    """The animation of one rule, for the frame in it. A rule ahead of the child: 404."""
    return animations.frame(services.rule_page(request.child, clock.now(), number))
