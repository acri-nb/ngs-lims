from django.urls import path
from . import views

urlpatterns = [
    path('',                                          views.qc_batch_list,    name='qc-batch-list'),

    path('batch/<int:batch_id>/',                     views.qc_batch_detail,  name='qc-batch-detail'),
    path('batch/<int:batch_id>/gates/save/',          views.qc_gates_save, name='qc-gates-save'),
    path('sample/<int:qc_id>/',                           views.sample_qc_detail, name='qc-detail'),
    path('batch/<int:batch_id>/import/',              views.qc_import_results, name='qc-import-results'),
    
    path('assign/',                                   views.qc_batch_board,   name='qc-project-list'),
    path('assign/board/',                             views.qc_batch_board,   name='qc-batch-board'),
    path('assign/board/samples/',                     views.qc_board_samples, name='qc-board-samples'),
    path('assign/board/batches/search/',              views.qc_batch_search,  name='qc-batch-search'),
    path('assign/board/batches/<int:batch_id>/',      views.qc_batch_data,    name='qc-batch-data'),
    path('assign/board/diff/',                        views.qc_diff_preview,  name='qc-diff-preview'),
    path('assign/board/save/',                        views.qc_save_board,    name='qc-save-board'),
    path('assign/board/audit-log/',                   views.qc_audit_log,     name='qc-audit-log'),

    path('assign/project/<int:project_id>/',          views.qc_batch_board,   name='qc-batch-board-project'),
    path('assign/project/<int:project_id>/diff/',     views.qc_diff_preview,  name='qc-diff-preview-project'),
    path('assign/project/<int:project_id>/save/',     views.qc_save_board,    name='qc-save-board-project'),
    path('assign/project/<int:project_id>/audit-log/',views.qc_audit_log,     name='qc-audit-log-project'),

    
]