"""
institution/forms.py

Forms for institution management views.
Story 2.3 — Atomic Institution Onboarding.
Story 3.2 — Clinician Account Management.
"""
from django import forms
from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile

from institution.models import Institution
from ndas.custom_codes.choice import Position, UserType
from ndas.custom_codes.validators import (
    image_extension_validation, sanitize_text_input, validate_phone_number,
)

from users.forms import PASSWORD_HELP_TEXT, UserDetailsMixin, validate_unique_email

User = get_user_model()

# The slug is part of every upload path, which holds 100 characters in all.
SLUG_MAX_LENGTH = 50


class InstitutionOnboardingForm(forms.Form):
    # ── Institution fields ─────────────────────────────────────────────────
    institution_name = forms.CharField(
        max_length=255,
        label="Institution Name",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. City General Hospital',
            'id': 'id_institution_name',
        }),
    )
    institution_slug = forms.SlugField(
        max_length=SLUG_MAX_LENGTH,
        label="Slug (URL identifier)",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. city-general',
            'id': 'id_institution_slug',
        }),
        help_text="Lowercase, hyphens only, at most 50 characters. Auto-populated from name. Immutable after creation.",
    )
    institution_short_name = forms.CharField(
        max_length=10,
        label="Short Name",
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. LRH',
            'id': 'id_institution_short_name',
        }),
        help_text="Compact identifier shown in sidebar (max 10 chars, e.g. LRH).",
    )

    # ── First admin account fields ─────────────────────────────────────────
    admin_first_name = forms.CharField(
        max_length=150,
        label="Admin First Name",
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    admin_last_name = forms.CharField(
        max_length=150,
        label="Admin Last Name",
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    admin_username = forms.CharField(
        max_length=150,
        label="Admin Username",
        validators=[User.username_validator],
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    admin_email = forms.EmailField(
        label="Admin Email",
        widget=forms.EmailInput(attrs={'class': 'form-control'}),
    )
    admin_mobile = forms.CharField(
        max_length=15,
        label="Admin Mobile",
        validators=[validate_phone_number],
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. +94771234567'}),
    )
    admin_position = forms.ChoiceField(
        choices=Position.choices,
        label="Admin Position",
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    admin_password = forms.CharField(
        label="Admin Password",
        widget=forms.PasswordInput(attrs={'class': 'form-control'}),
        help_text=PASSWORD_HELP_TEXT,
    )
    admin_password_confirm = forms.CharField(
        label="Confirm Password",
        widget=forms.PasswordInput(attrs={'class': 'form-control'}),
    )

    # ── Field-level validation ─────────────────────────────────────────────

    def clean_institution_name(self):
        name = sanitize_text_input(self.cleaned_data['institution_name'])
        if Institution.objects.filter(name__iexact=name).exists():
            raise forms.ValidationError("An institution with this name already exists.")
        return name

    def clean_admin_first_name(self):
        return sanitize_text_input(self.cleaned_data['admin_first_name'])

    def clean_institution_slug(self):
        slug = self.cleaned_data['institution_slug'].lower()
        if slug == 'pending':
            # The media folder of patients without an institution
            raise forms.ValidationError("This slug is reserved. Choose another identifier.")
        if Institution.objects.filter(slug=slug).exists():
            raise forms.ValidationError(
                "This slug is already taken. Choose a unique identifier."
            )
        return slug

    def clean_institution_short_name(self):
        return sanitize_text_input(self.cleaned_data['institution_short_name']).upper()

    def clean_admin_username(self):
        username = self.cleaned_data['admin_username']
        if User.objects.filter(username=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_admin_email(self):
        email = self.cleaned_data['admin_email']
        validate_unique_email(email)
        return email

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('admin_password')
        confirm = cleaned_data.get('admin_password_confirm')
        if password and confirm and password != confirm:
            self.add_error('admin_password_confirm', "Passwords do not match.")
            return cleaned_data
        if password:
            admin = User(**{
                name: cleaned_data.get(f'admin_{name}') or ''
                for name in ('username', 'first_name', 'last_name', 'email')
            })
            try:
                validate_password(password, admin)
            except ValidationError as e:
                self.add_error('admin_password', e)
        return cleaned_data


class InstitutionClinicianForm(UserDetailsMixin, forms.ModelForm):
    """
    Form for institution admins to create new USER-type clinician accounts (Story 3.2 — FR57).

    Enforces user_type=USER — institution admins cannot create ADMIN or SUPERADMIN accounts.
    """
    password1 = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
        help_text=PASSWORD_HELP_TEXT,
    )
    password2 = forms.CharField(
        label='Confirm Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password'}),
    )

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'username', 'email', 'position', 'mobile_primary']
        widgets = {
            'first_name':     forms.TextInput(attrs={'class': 'form-control'}),
            'last_name':      forms.TextInput(attrs={'class': 'form-control'}),
            'username':       forms.TextInput(attrs={'class': 'form-control'}),
            'email':          forms.EmailInput(attrs={'class': 'form-control'}),
            'position':       forms.Select(attrs={'class': 'form-control'}),
            'mobile_primary': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def clean_password2(self):
        p1 = self.cleaned_data.get('password1', '')
        p2 = self.cleaned_data.get('password2', '')
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError("Passwords do not match.")
        return p2

    def _post_clean(self):
        # After super(), self.instance holds the posted names and email, which
        # the similarity check compares the password with.
        super()._post_clean()
        password = self.cleaned_data.get('password1')
        if password:
            try:
                validate_password(password, self.instance)
            except ValidationError as e:
                self.add_error('password2', e)

    def save(self, institution, commit=True):
        """
        Create and return a new USER-type clinician bound to the given institution.
        user_type is always forced to USER — never settable by form data (AC #3).
        """
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password1'])
        user.user_type = UserType.USER  # AC #3: ALWAYS forced — never from form input
        user.institution = institution
        user.is_active = True
        if commit:
            user.save()
        return user


class LogoUploadMixin:
    """Check a newly uploaded logo. The stored one is not read: its file may be missing."""

    def clean_logo(self):
        logo = self.cleaned_data.get('logo')
        if isinstance(logo, UploadedFile):
            max_size = getattr(django_settings, 'FILE_UPLOAD_LIMITS', {}).get(
                'IMAGE_MAX_SIZE', 10 * 1024 * 1024
            )
            if logo.size > max_size:
                raise forms.ValidationError(
                    f"Logo file size must not exceed {max_size // (1024 * 1024)}MB."
                )
            image_extension_validation(logo)
        return logo


class InstitutionSettingsForm(LogoUploadMixin, forms.ModelForm):
    """
    Form for institution admin to update logo and display name (Story 3.3 — FR58).
    Slug is NOT editable (immutable after creation).
    """
    class Meta:
        model = Institution
        fields = ['name', 'short_name', 'logo']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'short_name': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'e.g. LRH',
            }),
            'logo': forms.ClearableFileInput(attrs={'class': 'form-control-file'}),
        }

    def clean_name(self):
        return sanitize_text_input(self.cleaned_data['name'])



class SuperadminInstitutionEditForm(LogoUploadMixin, forms.ModelForm):
    """SUPERADMIN: edit any institution's profile by pk."""

    class Meta:
        model = Institution
        fields = ['name', 'short_name', 'logo', 'is_active', 'subscription_status', 'grace_period_end']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'short_name': forms.TextInput(attrs={
                'class': 'form-control', 'placeholder': 'e.g. LRH',
            }),
            'logo': forms.ClearableFileInput(attrs={'class': 'form-control-file'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'custom-control-input'}),
            'subscription_status': forms.Select(attrs={'class': 'form-control'}),
            # A date input accepts only ISO dates as its value
            'grace_period_end': forms.DateInput(
                format='%Y-%m-%d', attrs={'class': 'form-control', 'type': 'date'},
            ),
        }

    def clean_name(self):
        return sanitize_text_input(self.cleaned_data['name'])

    def clean_short_name(self):
        return sanitize_text_input(self.cleaned_data['short_name']).upper()
