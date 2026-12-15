"""T12: BHT/NNC/PTC/PC/PIN are unique per institution, not across the system."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from institution.models import Institution
from patients.forms import PatientForm
from patients.models import Patient

FIELDS = ('bht', 'nnc_no', 'ptc_no', 'pc_no', 'pin')


def make_patient(institution, **identifiers):
    return Patient.objects.create(
        baby_name='Baby', mother_name='Mother', gender='Male',
        dob_tob=timezone.now() - timezone.timedelta(days=10),
        mo_delivery='Normal vaginal delivery (NVD)', pog_wks=38, pog_days=0,
        birth_weight=3000, ofc=34, tp_mobile='0771234567',
        institution=institution, **identifiers,
    )


def form_data(**overrides):
    data = {
        'baby_name': 'New Baby', 'mother_name': 'New Mother', 'gender': 'Male',
        'dob_tob': (timezone.now() - timezone.timedelta(days=10)).strftime('%Y-%m-%d %H:%M:%S'),
        'mo_delivery': 'Normal vaginal delivery (NVD)', 'pog_wks': '38', 'pog_days': '0',
        'apgar_1': '10', 'apgar_5': '10', 'apgar_10': '10', 'birth_weight': '3000',
        'ofc': '34', 'tp_mobile': '0771234568',
    }
    data.update(overrides)
    return data


class PatientIdentifierConstraintTest(TestCase):
    def setUp(self):
        self.a = Institution.objects.create(name='Hospital A', slug='hosp-a')
        self.b = Institution.objects.create(name='Hospital B', slug='hosp-b')

    def test_same_identifier_allowed_in_different_institutions(self):
        for f in FIELDS:
            with self.subTest(field=f):
                make_patient(self.a, **{f: f'{f}-1'})
                make_patient(self.b, **{f: f'{f}-1'})

    def test_same_identifier_rejected_in_one_institution(self):
        for f in FIELDS:
            with self.subTest(field=f):
                make_patient(self.a, **{f: f'{f}-2'})
                with self.assertRaises((ValidationError, IntegrityError)), transaction.atomic():
                    make_patient(self.a, **{f: f'{f}-2'})

    def test_phase_1_rows_without_institution_stay_unique(self):
        make_patient(None, pin='P-1')
        with self.assertRaises((ValidationError, IntegrityError)), transaction.atomic():
            make_patient(None, pin='P-1')

    def test_blank_identifiers_never_collide(self):
        make_patient(self.a)
        make_patient(self.a)
        make_patient(None)
        make_patient(None)


class PatientFormIdentifierScopeTest(TestCase):
    def setUp(self):
        self.a = Institution.objects.create(name='Hospital A', slug='hosp-a')
        self.b = Institution.objects.create(name='Hospital B', slug='hosp-b')

    def test_other_institutions_number_is_accepted(self):
        make_patient(self.a, bht='X1', nnc_no='N1', ptc_no='T1', pc_no='C1', pin='I1')
        form = PatientForm(
            form_data(bht='X1', nnc_no='N1', ptc_no='T1', pc_no='C1', pin='I1'),
            institution=self.b,
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_own_institutions_number_is_rejected_for_every_field(self):
        make_patient(self.a, bht='X1', nnc_no='N1', ptc_no='T1', pc_no='C1', pin='I1')
        for f, v in zip(FIELDS, ('X1', 'N1', 'T1', 'C1', 'I1')):
            with self.subTest(field=f):
                form = PatientForm(form_data(**{f: v}), institution=self.a)
                self.assertFalse(form.is_valid())
                self.assertIn(f, form.errors)
                self.assertNotIn('Hospital', str(form.errors))

    def test_edit_keeps_own_number(self):
        patient = make_patient(self.a, bht='X1')
        form = PatientForm(form_data(bht='X1'), instance=patient)
        self.assertTrue(form.is_valid(), form.errors)

    def test_edit_checks_against_the_patients_own_institution(self):
        make_patient(self.a, bht='X1')
        mine = make_patient(self.a, bht='X2')
        self.assertIn('bht', PatientForm(form_data(bht='X1'), instance=mine).errors)
        elsewhere = make_patient(self.b, bht='X9')
        self.assertTrue(PatientForm(form_data(bht='X1'), instance=elsewhere).is_valid())

    def test_phase_1_duplicate_without_institution_rejected(self):
        make_patient(None, pin='P-1')
        form = PatientForm(form_data(pin='P-1'))
        self.assertIn('pin', form.errors)
