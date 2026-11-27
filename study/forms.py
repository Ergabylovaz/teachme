from django import forms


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