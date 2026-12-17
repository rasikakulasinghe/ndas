from django.urls import path
from institution import views
from reports import views as report_views

app_name = 'institution'

urlpatterns = [
    # Story 2.1 — Institution Selector Screen (SUPERADMIN god-view)
    path('', views.institution_selector, name='institution-selector'),

    # Story 2.2 — Context Switching (POST only)
    path('switch/<int:institution_id>/', views.institution_switch, name='institution-switch'),

    # Story 2.3 — Atomic Institution Onboarding
    path('add/', views.institution_add, name='institution-add'),

    # Superadmin: edit any institution by pk
    path('edit/<int:institution_id>/', views.superadmin_institution_edit, name='superadmin-institution-edit'),

    # Story 2.4 — Superadmin Aggregate Analytics Dashboard
    path('superadmin/', views.superadmin_dashboard, name='superadmin-dashboard'),

    # Story 2.5 — Cross-Institution Aggregate Reports
    path('superadmin/reports/', views.superadmin_reports, name='superadmin-reports'),
    # ADV-33: the same status/download views, under /institution/ so a superadmin
    # with no active institution is not bounced to the selector.
    path('superadmin/reports/export/<str:job_id>/', report_views.export_status, name='superadmin-export-status'),
    path('superadmin/reports/export/<str:job_id>/download/', report_views.export_download,
         name='superadmin-export-download'),

    # Story 2.6 — Patient Move Between Institutions
    path('patient-move/<int:patient_id>/', views.superadmin_patient_move, name='superadmin-patient-move'),

    # Story 3.1 — Institution Admin Dashboard
    path('admin/', views.institution_admin_dashboard, name='institution-admin-dashboard'),

    # Story 3.2 — Clinician Account Management
    path('clinicians/', views.institution_clinician_list, name='institution-clinician-list'),
    path('clinicians/add/', views.institution_clinician_add, name='institution-clinician-add'),
    path('clinicians/<int:user_id>/toggle-status/', views.institution_clinician_toggle_status, name='institution-clinician-toggle-status'),

    # Story 3.3 — Institution Branding Setup
    path('settings/', views.institution_settings, name='institution-settings'),
]
