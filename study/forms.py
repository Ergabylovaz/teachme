from django import forms
from django.core.exceptions import ValidationError


class SourceForm(forms.Form):
    title = forms.CharField(
        required=True,
        max_length=120,
        strip=True,
    )
    text = forms.CharField(
        required=True,
        min_length=80,
        max_length=12000,
        strip=True,
        widget=forms.Textarea,
    )

    def clean_text(self):
        text = self.cleaned_data["text"]
        return text.replace("\r\n", "\n").replace("\r", "\n")


class CardEditForm(forms.Form):
    question = forms.CharField(
        label="Вопрос",
        required=True,
        max_length=300,
        strip=True,
    )
    answer = forms.CharField(
        label="Ответ",
        required=True,
        max_length=1600,
        strip=True,
        widget=forms.Textarea(attrs={"rows": 5}),
    )
    source_quote = forms.CharField(
        label="Точная цитата из конспекта",
        required=True,
        max_length=1600,
        strip=False,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def __init__(self, *args, source_text, **kwargs):
        self.source_text = source_text
        super().__init__(*args, **kwargs)

    def clean_source_quote(self):
        quote = self.cleaned_data["source_quote"]

        if not quote.strip():
            raise ValidationError("Укажите цитату из конспекта.")

        if quote not in self.source_text:
            raise ValidationError(
                "Цитата должна дословно встречаться в исходном конспекте."
            )

        return quote