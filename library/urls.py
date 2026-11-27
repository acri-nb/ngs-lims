from django.urls import include, path
from . import views

urlpatterns = [
    path('', include('library.dilution_urls')),
    path('',                                views.libprep_list,         name='libprep-list'),
    path('batch/<int:batch_id>/',           views.libprep_detail,       name='libprep-detail'),
    path('sample/<int:sample_id>/edit/',    views.library_sample_edit,  name='library-sample-edit'),
    path('batch/<int:batch_id>/mastermix/save/', views.libprep_mastermix_save, name='libprep-mastermix-save'),
    path('batch/<int:batch_id>/mastermix/print/', views.libprep_mastermix_print, name='libprep-mastermix-print'),
    path('batch/<int:batch_id>/mastermix/pdf/', views.libprep_mastermix_pdf, name='libprep-mastermix-pdf'),
    path('batch/<int:batch_id>/prepsheet/print/', views.libprep_prep_sheet_print, name='libprep-prepsheet-print'),
    path('batch/<int:batch_id>/import/', views.libprep_import_results, name='libprep-import-results'),
    path('batch/<int:batch_id>/assign-plate-set/', views.libprep_assign_plate_set, name='libprep-assign-plate-set'),
    path('batch/<int:batch_id>/qc-gates/save/', views.libprep_qc_gates_save, name='libprep-qc-gates-save'),

    path('newbatch/',                       views.libprep_new_batch,    name='libprep-new-batch'),
    path('newbatch/samples/',               views.libprep_project_samples, name='libprep-project-samples'),
    path('newbatch/check/',                 views.libprep_check_batch, name='libprep-check-batch'),
    
]