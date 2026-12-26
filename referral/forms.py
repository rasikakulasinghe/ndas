"""
referral/forms.py

Referral system forms.
"""
from django import forms
from django.db.models import Q
from institution.models import Institution
from users.models import CustomUser
from ndas.custom_codes.choice import UserType
from ndas.custom_codes.validators import sanitize_text_input

CLINICIAN_OPTION_CAP = 100


def find_clinicians(institution_id, search=''):
    """
    Clinicians of one institution who can receive a referral, narrowed to those
    whose name or username holds every word of `search`.
    """
    clinicians = CustomUser.objects.filter(
        institution_id=institution_id,
        is_active=True,
        user_type=UserType.USER,
    )
    for word in search.split():
        clinicians = clinicians.filter(
            Q(first_name__icontains=word)
            | Q(last_name__icontains=word)
            | Q(username__icontains=word)
        )
    return clinicians.order_by('last_name', 'first_name', 'pk')


class ReferralInitiateForm(forms.Form):
    to_institution = forms.ModelChoiceField(
        queryset=Institution.objects.filter(is_active=True),
        label='Receiving Institution',
        widget=forms.Select(attrs={'class': 'form-control'}),
        empty_label='— Select institution —',
    )
    to_clinician = forms.ModelChoiceField(
        queryset=CustomUser.objects.none(),  # Populated dynamically via HTMX
        label='Receiving Clinician',
        widget=forms.Select(attrs={'class': 'form-control', 'id': 'clinician-select'}),
        empty_label='— Select clinician —',
    )
    initial_message = forms.CharField(
        label='Referral Message',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 5}),
    )

    def __init__(self, *args, sending_institution=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.sending_institution = sending_institution

        # Exclude sending institution from choices (AC #5)
        if sending_institution:
            self.fields['to_institution'].queryset = (
                Institution.objects.filter(is_active=True)
                .exclude(pk=sending_institution.pk)
            )

        # Offer clinicians only for an institution this form may refer to: the
        # page lists them again when the form has errors.
        if 'to_institution' in self.data:
            try:
                to_inst_id = int(self.data.get('to_institution'))
            except (ValueError, TypeError):
                return
            if self.fields['to_institution'].queryset.filter(pk=to_inst_id).exists():
                self.fields['to_clinician'].queryset = find_clinicians(to_inst_id)

    def clinician_options(self):
        """The clinicians to list on the page: the first ones, plus the chosen one."""
        clinicians = self.fields['to_clinician'].queryset
        options = list(clinicians[:CLINICIAN_OPTION_CAP])
        chosen = self['to_clinician'].value()
        if chosen and str(chosen).isdigit() and int(chosen) not in {c.pk for c in options}:
            options.extend(clinicians.filter(pk=int(chosen)))
        return options

    def clean(self):
        cleaned_data = super().clean()
        to_institution = cleaned_data.get('to_institution')
        to_clinician = cleaned_data.get('to_clinician')

        # AC #5: Self-institution referrals not permitted
        if to_institution and self.sending_institution:
            if to_institution.pk == self.sending_institution.pk:
                raise forms.ValidationError(
                    "You cannot refer to a clinician at your own institution. "
                    "Cross-institution referrals only."
                )

        # Ensure clinician belongs to selected to_institution
        if to_institution and to_clinician:
            if to_clinician.institution_id != to_institution.pk:
                raise forms.ValidationError(
                    "The selected clinician does not belong to the selected institution."
                )
        return cleaned_data


class ReferralReplyForm(forms.Form):
    body = forms.CharField(
        label='Clinical Opinion',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 4,
            'placeholder': 'Enter your clinical opinion...',
        }),
        min_length=10,
    )

    def clean_body(self):
        body = sanitize_text_input(self.cleaned_data['body']).strip()
        # Again after cleaning: a reply made only of tags is empty by now.
        minimum = self.fields['body'].min_length
        if len(body) < minimum:
            raise forms.ValidationError(
                f'Write at least {minimum} characters of text.'
            )
        return body


class ReferralCloseForm(forms.Form):
    outcome = forms.CharField(
        label='Outcome (optional)',
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'What was decided, or how the referral ended...',
        }),
    )

    def clean_outcome(self):
        return sanitize_text_input(self.cleaned_data['outcome']).strip()
