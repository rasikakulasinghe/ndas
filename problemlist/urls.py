from django.urls import path
from problemlist import views

urlpatterns = [
    # Problem CRUD operations
    path("manager/<int:pid>/", views.problem_manager, name='problem-manager'),
    path("add/<int:pid>/", views.problem_add, name='problem-add'),
    path("view/<int:pk>/", views.problem_view, name='problem-view'),
    path("edit/<int:pk>/", views.problem_edit, name='problem-edit'),
    path("delete/<int:pk>/", views.problem_delete, name='problem-delete'),

    # Status change (quick buttons)
    path("status/<int:pk>/", views.problem_status_change, name='problem-status-change'),

    # Timeline views
    path("timeline/<int:pk>/", views.problem_timeline, name='problem-timeline'),

    # Action logging
    path("action/add/<int:pk>/", views.problem_action_add, name='problem-action-add'),

    # Analysis and export
    path("analysis/", views.problem_analysis, name='problem-analysis'),
    path("analysis/patients/", views.problem_analysis_patients, name='problem-analysis-patients'),
    path("analysis/export/", views.problem_analysis_export, name='problem-analysis-export'),
]
