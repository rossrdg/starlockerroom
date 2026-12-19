"""The child's forms. They carry what was done - never points."""

from __future__ import annotations

from django import forms
from django.utils.translation import gettext_lazy as _

from apps.content.models import Habit, TrainingActivity

YES_NO = [("yes", _("Да")), ("no", _("Не"))]


class DayForm(forms.Form):
    """Every action on a day names the day, so that a form from yesterday stays yesterday's."""

    day = forms.IntegerField(min_value=1)


class QuizForm(DayForm):
    option = forms.CharField(max_length=4)


class HabitsForm(forms.Form):
    """One yes/no per habit. The answers are required, used for nothing and kept nowhere."""

    def __init__(self, *args, habits: list[Habit], **kwargs) -> None:
        super().__init__(*args, **kwargs)
        for habit in habits:
            self.fields[f"habit_{habit.content_id}"] = forms.ChoiceField(
                label=habit.prompt, choices=YES_NO, widget=forms.RadioSelect
            )


class TrainingForm(forms.Form):
    """ "Днес тренирах": the ticked activities, or "Днес почивах" - never both.

    An unknown activity is a forged form (the field refuses it). Nothing ticked
    and no rest is not an error of the child's - the view asks again.
    """

    activities = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)
    rest = forms.BooleanField(required=False)

    def __init__(self, *args, activities: list[TrainingActivity], **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["activities"].choices = [
            (activity.content_id, activity.text) for activity in activities
        ]

    def clean(self) -> dict:
        data = super().clean()
        if data.get("rest") and data.get("activities"):
            raise forms.ValidationError("A rest day with activities.", code="both")
        return data

    @property
    def is_empty(self) -> bool:
        return not self.cleaned_data.get("rest") and not self.cleaned_data.get("activities")
