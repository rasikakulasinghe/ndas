"""
referral/utils.py

Utility functions for the referral system.
"""
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.formats import date_format

# 2: assessment findings, problem names and actions, GMA indications and
#    attachment titles. Version 1 snapshots stay as they are; snapshot_sections()
#    shows both.
SNAPSHOT_SCHEMA_VERSION = 2


def build_patient_snapshot(patient):
    """
    Capture a complete, frozen snapshot of the patient record at referral time.

    FR61: snapshot_data is immutable after referral creation.
    AC #2: Includes demographics, all identifiers, perinatal data, all assessment types,
           active problem list with interventions, attachment metadata (no binary).
           Always includes schema_version and captured_at.

    A part that cannot be read raises: the receiver has no other source, so an
    incomplete snapshot must not be sent as if it were complete.

    Returns: dict (JSON-serializable)
    """
    from patients.models import (
        GMAssessment, HINEAssessment, CDICRecord,
        GeneralPaediatricAssessment, DevelopmentalAssessment, Attachment,
    )
    from problemlist.models import Problem

    def serialize_date(dt):
        if dt is None:
            return None
        try:
            return dt.isoformat() if hasattr(dt, 'isoformat') else str(dt)
        except Exception:
            return str(dt)

    def user_name(user):
        return (user.get_full_name() or user.username) if user else ''

    # ── Demographics & Identifiers ────────────────────────────────────────
    demographics = {
        'baby_name':   patient.baby_name,
        'mother_name': patient.mother_name,
        'bht':         patient.bht,
        'nnc_no':      patient.nnc_no,
        'ptc_no':      patient.ptc_no,
        'pc_no':       patient.pc_no,
        'pin':         patient.pin,
        'disk_no':     patient.disk_no,
        'gender':      patient.gender,
        'dob_tob':     serialize_date(patient.dob_tob),
        'address':     patient.address,
        'tp_mobile':   patient.tp_mobile,
        'tp_lan':      patient.tp_lan,
        'moh_area':    patient.moh_area,
        'phm_area':    patient.phm_area,
    }

    # ── Perinatal Data ────────────────────────────────────────────────────
    perinatal = {
        'pog_wks':       patient.pog_wks,
        'pog_days':      patient.pog_days,
        'mo_delivery':   patient.mo_delivery,
        'apgar_1':       patient.apgar_1,
        'apgar_5':       patient.apgar_5,
        'apgar_10':      patient.apgar_10,
        'birth_weight':  patient.birth_weight,
        'length':        getattr(patient, 'length', None),
        'ofc':           getattr(patient, 'ofc', None),
        'resuscitated':  patient.resuscitated,
        'resustn_note':  patient.resustn_note,
        'antenatal_hx':  getattr(patient, 'antenatal_hx', None),
        'intranatal_hx': getattr(patient, 'intranatal_hx', None),
        'postnatal_hx':  getattr(patient, 'postnatal_hx', None),
        'problems':      getattr(patient, 'problems', None),
        'gma_indications': [i.title for i in patient.indecation_for_gma.all()],
        'gma_indications_other': patient.indecation_for_gma_other,
        'other_details': patient.other_relavent_details,
        'do_admission':  serialize_date(patient.do_admission and timezone.localtime(patient.do_admission)),
        'do_discharge':  serialize_date(patient.do_discharge and timezone.localtime(patient.do_discharge)),
    }

    # ── GMA Assessments ───────────────────────────────────────────────────
    gma_records = []
    for gma in (
        GMAssessment.objects.filter(patient=patient)
        .select_related('added_by', 'patient', 'video_file__patient')
        .prefetch_related('diagnosis')
        .order_by('-created_at')
    ):
        gma_records.append({
            'id':                 gma.id,
            'created_at':         serialize_date(gma.created_at),
            'date_of_assessment': serialize_date(gma.date_of_assessment),
            'age_at_recording':   gma.assessment_age,
            'diagnosis_conclusion': gma.diagnosis_conclusion,
            'diagnoses':          [d.title for d in gma.diagnosis.all()],
            'diagnosis_other':    gma.diagnosis_other,
            'management_plan':    gma.management_plan,
            'next_assessment_date': serialize_date(gma.next_assessment_date),
            'parent_informed':    gma.parent_informed,
            'added_by':           user_name(gma.added_by),
        })

    # ── HINE Assessments ──────────────────────────────────────────────────
    hine_records = []
    for hine in HINEAssessment.objects.filter(patient=patient).select_related('added_by').order_by('-created_at'):
        hine_records.append({
            'id':          hine.id,
            'created_at':  serialize_date(hine.created_at),
            'date_of_assessment': serialize_date(hine.date_of_assessment),
            'score':       hine.score,
            'severity':    hine.severity_category,
            'comment':     hine.comment,
            'assessment_done_by': hine.assessment_done_by,
            'added_by':    user_name(hine.added_by),
        })

    # ── Developmental Assessments ─────────────────────────────────────────
    da_records = []
    for da in DevelopmentalAssessment.objects.filter(patient=patient).select_related('added_by').order_by('-created_at'):
        da_records.append({
            'id':         da.id,
            'created_at': serialize_date(da.created_at),
            'date_of_assessment': serialize_date(da.date_of_assessment),
            'result':     DevelopmentalAssessment.RESULT_LABELS[da.is_dx_normal],
            'domains': [
                {
                    'name':     name,
                    'age_from': getattr(da, f'{prefix}_age_from'),
                    'age_to':   getattr(da, f'{prefix}_age_to'),
                    'details':  getattr(da, f'{prefix}_details'),
                }
                for prefix, name in DevelopmentalAssessment.DOMAINS.items()
            ],
            'comment':    da.comment,
            'assessment_done_by': da.assessment_done_by,
            'added_by':   user_name(da.added_by),
        })

    # ── CDIC Records ──────────────────────────────────────────────────────
    cdic_records = []
    for cdic in CDICRecord.objects.filter(patient=patient).select_related('added_by').order_by('-created_at'):
        cdic_records.append({
            'id':         cdic.id,
            'created_at': serialize_date(cdic.created_at),
            'assessment_date':       serialize_date(cdic.assessment_date),
            'assessment':            cdic.assessment,
            'today_interventions':   cdic.today_interventions,
            'next_appointment_date': serialize_date(cdic.next_appointment_date),
            'next_appointment_plan': cdic.next_appointment_plan,
            'is_discharged':         cdic.is_discharged,
            'discharge_date':        serialize_date(cdic.discharge_date),
            'discharged_by':         cdic.discharged_by,
            'discharge_plan':        cdic.discharge_plan,
            'assessment_done_by':    cdic.assessment_done_by,
            'added_by':   user_name(cdic.added_by),
        })

    # ── GPA Assessments ───────────────────────────────────────────────────
    gpa_records = []
    for gpa in GeneralPaediatricAssessment.objects.filter(patient=patient).select_related('added_by', 'discharged_authorized_by').order_by('-created_at'):
        gpa_records.append({
            'id':         gpa.id,
            'created_at': serialize_date(gpa.created_at),
            'assessment_date':        serialize_date(gpa.assessment_date),
            'healthcare_provider':    gpa.healthcare_provider,
            'current_problems':       gpa.current_problems,
            'physical_examination':   gpa.physical_examination,
            'investigation_summary':  gpa.investigation_summary,
            'prescribed_medications': gpa.prescribed_medications,
            'next_plan':              gpa.next_plan,
            'next_assessment_date':   serialize_date(gpa.next_assessment_date),
            'is_discharged':          gpa.is_discharged,
            'discharged_authorized_by': user_name(gpa.discharged_authorized_by),
            'discharge_plan':         gpa.discharge_plan,
            'added_by':   user_name(gpa.added_by),
        })

    # ── Problem List ──────────────────────────────────────────────────────
    problem_list = []
    for prob in (
        Problem.objects.filter(patient=patient)
        .prefetch_related('actions__performed_by')
        .order_by('-created_at')
    ):
        problem_list.append({
            'id':              prob.id,
            'name':            prob.name,
            'description':     prob.description,
            'status':          prob.status,
            'severity':        prob.severity,
            'date_of_onset':   serialize_date(prob.date_of_onset),
            'date_identified': serialize_date(prob.date_identified),
            'date_resolved':   serialize_date(prob.date_resolved),
            'action_taken':    prob.action_taken,
            'outcome':         prob.outcome,
            'comments':        prob.comments,
            'actions': [
                {
                    'date':         serialize_date(action.date),
                    'action':       action.action,
                    'performed_by': user_name(action.performed_by),
                }
                for action in prob.actions.all()
            ],
            'created_at':      serialize_date(prob.created_at),
        })

    # ── Attachments (metadata only — no binary) ───────────────────────────
    attachments = []
    for att in Attachment.objects.filter(patient=patient).order_by('-created_at'):
        attachments.append({
            'id':          att.id,
            'title':       att.title,
            'type':        att.attachment_type,
            'description': att.description,
            'filename':    att.attachment.name.split('/')[-1] if att.attachment else None,
            'created_at':  serialize_date(att.created_at),
        })

    return {
        'schema_version': SNAPSHOT_SCHEMA_VERSION,
        'captured_at':    timezone.now().isoformat(),
        'patient_id':     patient.id,
        'demographics':   demographics,
        'perinatal':      perinatal,
        'assessments': {
            'gma':   gma_records,
            'hine':  hine_records,
            'da':    da_records,
            'cdic':  cdic_records,
            'gpa':   gpa_records,
        },
        'problem_list': problem_list,
        'attachments':  attachments,
    }


# ── Showing a snapshot ────────────────────────────────────────────────────────

def format_snapshot_date(value):
    """An ISO date or date-time from a snapshot, as text in local time."""
    if not value:
        return ''
    text = str(value)
    try:
        if len(text) == 10:
            return date_format(parse_date(text), 'd M Y')
        moment = parse_datetime(text)
        if timezone.is_aware(moment):
            moment = timezone.localtime(moment)
        return date_format(moment, 'd M Y, H:i')
    except (AttributeError, TypeError, ValueError):
        return text


def _choice_label(model, field, value):
    return dict(model._meta.get_field(field).flatchoices).get(value, value)


def _yes_no(value):
    return None if value is None else ('Yes' if value else 'No')


def _age_range(domain):
    start, end = domain.get('age_from'), domain.get('age_to')
    if start is None and end is None:
        return None
    return f"{'?' if start is None else start} to {'?' if end is None else end} months"


def _rows(*pairs):
    """(label, text) rows without the empty ones. Zero is a value: an APGAR can be 0."""
    return [(label, value) for label, value in pairs if value not in (None, '', [])]


def snapshot_sections(snapshot):
    """
    Everything a snapshot holds, as sections for the thread panel:
    [{'title': ..., 'records': [{'heading': ..., 'rows': [(label, text), ...]}]}].

    Works for every schema version: what an older snapshot did not capture is
    left out.
    """
    from patients.models import Attachment, GMAssessment, Patient
    from problemlist.models import Problem

    date = format_snapshot_date
    demo = snapshot.get('demographics') or {}
    peri = snapshot.get('perinatal') or {}
    assessments = snapshot.get('assessments') or {}

    def when(record, key):
        if record.get(key):
            return date(record[key])
        return f"Entered {date(record.get('created_at')) or 'on an unknown date'}"

    weeks = peri.get('pog_wks')
    gestation = None if weeks is None else f"{weeks} weeks {peri.get('pog_days') or 0} days"

    def measure(key, unit):
        return None if peri.get(key) is None else f'{peri[key]} {unit}'

    patient_rows = _rows(
        ('Name', demo.get('baby_name')),
        ('Mother', demo.get('mother_name')),
        ('BHT', demo.get('bht')),
        ('NNC No.', demo.get('nnc_no')),
        ('PTC No.', demo.get('ptc_no')),
        ('PC No.', demo.get('pc_no')),
        ('PIN', demo.get('pin')),
        ('Disk No.', demo.get('disk_no')),
        ('Gender', _choice_label(Patient, 'gender', demo.get('gender'))),
        ('Born', date(demo.get('dob_tob'))),
        ('Address', demo.get('address')),
        ('Mobile', demo.get('tp_mobile')),
        ('Land line', demo.get('tp_lan')),
        ('MOH area', demo.get('moh_area')),
        ('PHM area', demo.get('phm_area')),
    )
    birth_rows = _rows(
        ('Gestation', gestation),
        ('Mode of delivery', _choice_label(Patient, 'mo_delivery', peri.get('mo_delivery'))),
        ('Birth weight', measure('birth_weight', 'g')),
        ('Length', measure('length', 'cm')),
        ('Head circumference', measure('ofc', 'cm')),
        ('APGAR 1 min', peri.get('apgar_1')),
        ('APGAR 5 min', peri.get('apgar_5')),
        ('APGAR 10 min', peri.get('apgar_10')),
        ('Resuscitated', _yes_no(peri.get('resuscitated'))),
        ('Resuscitation note', peri.get('resustn_note')),
        ('Antenatal history', peri.get('antenatal_hx')),
        ('Intranatal history', peri.get('intranatal_hx')),
        ('Postnatal history', peri.get('postnatal_hx')),
        ('Problems', peri.get('problems')),
        ('Indications for GMA', ', '.join(peri.get('gma_indications') or [])),
        ('Other indications for GMA', peri.get('gma_indications_other')),
        ('Admitted', date(peri.get('do_admission'))),
        ('Discharged', date(peri.get('do_discharge'))),
        ('Other details', peri.get('other_details')),
    )

    def problem(p):
        return {
            'heading': p.get('name') or 'Problem (name not captured)',
            'rows': _rows(
                ('Status', _choice_label(Problem, 'status', p.get('status'))),
                ('Severity', _choice_label(Problem, 'severity', p.get('severity'))),
                ('Onset', date(p.get('date_of_onset'))),
                ('Identified', date(p.get('date_identified'))),
                ('Resolved', date(p.get('date_resolved'))),
                ('Description', p.get('description')),
                ('Action taken', p.get('action_taken')),
                ('Outcome', p.get('outcome')),
                ('Comments', p.get('comments')),
            ) + [
                (f"Action, {date(a.get('date'))}",
                 f"{a.get('action')} ({a['performed_by']})" if a.get('performed_by') else a.get('action'))
                for a in p.get('actions') or []
            ],
        }

    def gma(g):
        return {'heading': when(g, 'date_of_assessment'), 'rows': _rows(
            ('Conclusion', _choice_label(
                GMAssessment, 'diagnosis_conclusion', g.get('diagnosis_conclusion'))),
            ('Age at recording', g.get('age_at_recording')),
            ('Diagnoses', ', '.join(g.get('diagnoses') or [])),
            ('Other diagnosis', g.get('diagnosis_other')),
            ('Management plan', g.get('management_plan')),
            ('Next assessment', date(g.get('next_assessment_date'))),
            ('Parent informed', _yes_no(g.get('parent_informed'))),
            ('Entered by', g.get('added_by')),
        )}

    def hine(h):
        return {'heading': when(h, 'date_of_assessment'), 'rows': _rows(
            ('Score', h.get('score')),
            ('Category', h.get('severity')),
            ('Comments', h.get('comment')),
            ('Assessed by', h.get('assessment_done_by')),
            ('Entered by', h.get('added_by')),
        )}

    def developmental(d):
        rows = _rows(('Result', d.get('result')))
        for domain in d.get('domains') or []:
            rows += _rows(
                (domain.get('name'), _age_range(domain)),
                (f"{domain.get('name')}: details", domain.get('details')),
            )
        return {'heading': when(d, 'date_of_assessment'), 'rows': rows + _rows(
            ('Comments', d.get('comment')),
            ('Assessed by', d.get('assessment_done_by')),
            ('Entered by', d.get('added_by')),
        )}

    def cdic(c):
        return {'heading': when(c, 'assessment_date'), 'rows': _rows(
            ('Assessment', c.get('assessment')),
            ('Interventions', c.get('today_interventions')),
            ('Next appointment', date(c.get('next_appointment_date'))),
            ('Plan for next appointment', c.get('next_appointment_plan')),
            ('Discharged', _yes_no(c.get('is_discharged'))),
            ('Discharge date', date(c.get('discharge_date'))),
            ('Discharged by', c.get('discharged_by')),
            ('Discharge plan', c.get('discharge_plan')),
            ('Assessed by', c.get('assessment_done_by')),
            ('Entered by', c.get('added_by')),
        )}

    def gpa(g):
        return {'heading': when(g, 'assessment_date'), 'rows': _rows(
            ('Current problems', g.get('current_problems')),
            ('Physical examination', g.get('physical_examination')),
            ('Investigations', g.get('investigation_summary')),
            ('Medications', g.get('prescribed_medications')),
            ('Plan', g.get('next_plan')),
            ('Next assessment', date(g.get('next_assessment_date'))),
            ('Discharged', _yes_no(g.get('is_discharged'))),
            ('Discharge authorized by', g.get('discharged_authorized_by')),
            ('Discharge plan', g.get('discharge_plan')),
            ('Healthcare provider', g.get('healthcare_provider')),
            ('Entered by', g.get('added_by')),
        )}

    def attachment(a):
        return {'heading': a.get('title') or a.get('filename') or 'Attachment', 'rows': _rows(
            ('Type', _choice_label(Attachment, 'attachment_type', a.get('type'))),
            ('File name', a.get('filename')),
            ('Description', a.get('description')),
            ('Added', date(a.get('created_at'))),
        )}

    sections = [
        {'title': title, 'records': [{'heading': '', 'rows': rows}]}
        for title, rows in (('Patient', patient_rows), ('Birth and history', birth_rows))
        if rows
    ]
    for title, source, key, describe in (
        ('Problem list', snapshot, 'problem_list', problem),
        ('General Movements (GMA)', assessments, 'gma', gma),
        ('HINE', assessments, 'hine', hine),
        ('Developmental (DA)', assessments, 'da', developmental),
        ('CDIC', assessments, 'cdic', cdic),
        ('General paediatric (GPA)', assessments, 'gpa', gpa),
        ('Attachments (file details only)', snapshot, 'attachments', attachment),
    ):
        if key in source:
            sections.append({'title': title, 'records': [describe(r) for r in source[key]]})
    return sections
