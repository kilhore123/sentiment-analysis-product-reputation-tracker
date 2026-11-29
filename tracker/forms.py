from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from .models import Product, ReviewAlertPreference, SupportRequest

class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=True)
    class Meta:
        model = User
        fields = ("username", "email", "password1", "password2")

class SearchForm(forms.Form):
    name = forms.CharField(
        max_length=200, label="Product name",
        widget=forms.TextInput(attrs={"placeholder": "e.g. Nova wireless headphones"}),
    )
    category = forms.CharField(
        max_length=100, required=False, initial="Uncategorized", label="Product category",
    )
    url = forms.URLField(
        required=False, label="Review page URL (optional)",
        widget=forms.URLInput(attrs={"placeholder": "https://example.com/product/reviews"}),
        help_text="Use a public page that contains customer reviews.",
    )
    pasted = forms.CharField(
        required=False, widget=forms.Textarea(attrs={
            "rows": 5, "placeholder": "Paste customer reviews here, one review per line...",
        }),
        label="Or paste reviews (one per line)",
        help_text="Pasted reviews are a reliable option when a site blocks automated access.",
    )
    max_reviews = forms.IntegerField(
        min_value=5, max_value=500, initial=100,
        help_text="Choose between 5 and 500 reviews to analyze.",
    )
    def clean(self):
        d = super().clean()
        if not d.get("url") and not d.get("pasted"):
            raise forms.ValidationError("Provide a review page URL or paste some reviews.")
        return d

class ReviewCsvImportForm(forms.Form):
    name = forms.CharField(max_length=200, label="Product name")
    category = forms.CharField(max_length=100, required=False, initial="Uncategorized")
    url = forms.URLField(required=False, label="Product or review page URL")
    file = forms.FileField(
        label="Reviews CSV",
        help_text="CSV must include a column named review or text. Maximum 5 MB and 500 reviews.",
        widget=forms.FileInput(attrs={"accept": ".csv,text/csv"}),
    )

    def clean_file(self):
        uploaded_file = self.cleaned_data["file"]
        if not uploaded_file.name.lower().endswith(".csv"):
            raise forms.ValidationError("Choose a .csv file.")
        if uploaded_file.size > 5 * 1024 * 1024:
            raise forms.ValidationError("The CSV file must be 5 MB or smaller.")
        return uploaded_file

class ReportFilterForm(forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none(), required=False, empty_label="All products")
    start_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def __init__(self, *args, products, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = products

    def clean(self):
        cleaned_data = super().clean()
        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date and end_date < start_date:
            self.add_error("end_date", "End date must be on or after the start date.")
        return cleaned_data

class ReviewAlertPreferenceForm(forms.ModelForm):
    class Meta:
        model = ReviewAlertPreference
        fields = ("negative_threshold",)
        labels = {"negative_threshold": "Alert when negative reviews reach"}
        widgets = {
            "negative_threshold": forms.NumberInput(attrs={"min": 1, "max": 100, "step": 1}),
        }

class SupportRequestForm(forms.ModelForm):
    class Meta:
        model = SupportRequest
        fields = ("category", "subject", "message")
        widgets = {
            "subject": forms.TextInput(attrs={"placeholder": "Briefly describe what you need"}),
            "message": forms.Textarea(attrs={
                "rows": 6,
                "placeholder": "Tell us what happened or what you need help with...",
            }),
        }

class AccountProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email")
        widgets = {
            "username": forms.TextInput(attrs={"autocomplete": "username"}),
            "first_name": forms.TextInput(attrs={"autocomplete": "given-name"}),
            "last_name": forms.TextInput(attrs={"autocomplete": "family-name"}),
            "email": forms.EmailInput(attrs={"autocomplete": "email"}),
        }

