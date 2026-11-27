from django.urls import path

from . import dilution_views


urlpatterns = [
    path("dilution-sheets/", dilution_views.dilution_sheet_list, name="dilution-sheet-list"),
    path("dilution-sheet/create", dilution_views.dilution_sheet_create, name="dilution-sheet-create"),
    path("dilution-sheet/batch-preview", dilution_views.dilution_sheet_batch_preview, name="dilution-sheet-batch-preview"),
    path("dilution-sheet/<int:batch_id>/details", dilution_views.dilution_sheet_details, name="dilution-sheet-details"),
    path("dilution-sheet/<int:batch_id>/plate/<str:plate_kind>/<int:plate_id>/print", dilution_views.dilution_sheet_plate_print, name="dilution-sheet-plate-print"),
    path("dilution-sheet/<int:batch_id>/assign-plate", dilution_views.dilution_sheet_assign_plate, name="dilution-sheet-assign-plate"),
    path("dilution-sheet/<int:batch_id>/update-plate-sample", dilution_views.dilution_sheet_update_plate_sample, name="dilution-sheet-update-plate-sample"),
    path("dilution-sheet/<int:batch_id>/recalculate", dilution_views.dilution_sheet_recalculate, name="dilution-sheet-recalculate"),
    path("dilution-sheet/<int:batch_id>/print", dilution_views.dilution_sheet_print, name="dilution-sheet-print"),
    path("dilution-sheet/<int:batch_id>/xlsx", dilution_views.dilution_sheet_xlsx, name="dilution-sheet-xlsx"),
    path("dilution-sheet/<int:batch_id>/basespace.csv", dilution_views.dilution_sheet_basespace_csv, name="dilution-sheet-basespace-csv"),
]
