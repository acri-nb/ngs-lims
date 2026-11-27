# Developer Guide

This document covers the project structure, conventions used across the codebase, and step-by-step instructions for adding new Django apps, models, views, and pages.

---

## Project structure

```
ngs-lims/
  ngs_lims/          # Django project package, settings, root URLs, wsgi/asgi
  samples/           # Client, Case, Specimen, Sample, Project
  qc/                # SampleQCBatch, BatchSample, SampleQC, BatchAuditLog
  library/           # Library Prep, Dilution Sheets, index kits, Library QC
  inventory/         # Supplier, Product, ProductSupplier, Inventory, InventoryReceipt
  locations/         # Location, TempLog, Plate, Rack
  templates/         # Project-level base templates (base.html, login.html, home.html)
  static/            # CSS and JS per-view (css/<view>.css, js/<view>.js)
  scripts/           # Backup and restore shell scripts
  mock_data/         # CSV files for development data seeding
```

Each Django app owns its own:

- `models.py`: data and relation layer
- `views.py`: request handling
- `urls.py`: URL patterns for the app
- `admin.py`: admin panel registration
- `templates/<app_name>/`: HTML templates
- `migrations/`: schema migrations

Library dilution sheet layouts and named calculations are maintained in
`library/dilution_sheets.py`. Keep calculations as ordinary Python functions
with focused tests; do not evaluate spreadsheet formulas or duplicate the
calculation logic in JavaScript. The browser requests recalculated values from
the server. Dilution batch records persist run settings and row overrides,
while source sample plate/well and index data are resolved directly through
the `LibraryPrepSample` relationships. The dilution batch type is derived from
the selected source workflows, which must share the same DNA/RNA sample type.
Control status is explicit on `LibraryPrepSample`; `control_type` records
positive or negative controls. Controls can have the same Library QC records
and values as non-control samples. Index assignment also includes control
wells.

The dilution sheet routes are declared in `library/dilution_urls.py` and
included by `library/urls.py`; they are therefore available under the
`/library/` URL prefix. The models, views, templates, and admin registrations
also remain in the `library` app.

Library Prep batches with missing plate/well index assignments can be repaired
from the batch Well Data tab. The assignment endpoint limits kit choices to
those linked to the batch workflow, validates every sample well/index before
writing, and records the change in the batch audit log.

---



## Development Quick Setup

### 1. Clone the repo
```bash
git clone https://github.com/your-org/ngs-lims.git
cd ngs-lims
```

### 2. Create the conda environment
```bash
conda create -n ngs-lims python=3.9
conda activate ngs-lims
pip install -r requirements.txt
```

### 3. Create the `.env` file
Copy the example and fill in your values:
```bash
cp .env.example .env
```
```bash
# .env
DB_ENGINE=django.db.backends.postgresql
DB_NAME=ngs_lims_db
DB_USER=lims_user
DB_PASSWORD=yourpassword
DB_HOST=localhost
DB_PORT=5432
SECRET_KEY=your-secret-key
DEBUG=True
ALLOWED_HOSTS=localhost,127.0.0.1
```

### 4. Set up PostgreSQL (Arch)
```bash
sudo pacman -S postgresql
sudo -u postgres initdb -D /var/lib/postgres/data
sudo systemctl start postgresql
sudo systemctl enable postgresql
```
```bash
sudo -u postgres psql
```
```sql
CREATE DATABASE ngs_lims_db;
CREATE USER lims_user WITH PASSWORD 'yourpassword';
GRANT ALL PRIVILEGES ON DATABASE ngs_lims_db TO lims_user;
ALTER DATABASE ngs_lims_db OWNER TO lims_user;
\q
```
```bash
sudo -u postgres psql -d ngs_lims_db
```
```sql
GRANT ALL ON SCHEMA public TO lims_user;
ALTER SCHEMA public OWNER TO lims_user;
\q
```

### 5. Run migrations
```bash
python manage.py makemigrations
python manage.py migrate
```

### 6. Seed reference data (optional)
```bash
python manage.py seed_db
python manage.py seed_qc_presets
```

### 7. Create a superuser
```bash
python manage.py createsuperuser
```

### 8. Start the server
```bash
python manage.py runserver
```
Admin panel available at `http://127.0.0.1:8000/admin`

---



## Conventions

### Model IDs

All models use auto-incremented integer primary keys (`AutoField`). Where a human-readable identifier is needed (samples, batches), it is generated in `save()` using the auto-incremented PK formatted as uppercase hex, e.g.:

```python
def _generate_sample_name(self):
    hex_id = format(self.sample_id, '05X')
    return f"{case_name}-{specimen_type}-{sample_type}-{hex_id}"

def save(self, *args, **kwargs):
    super().save(*args, **kwargs)       # get the PK first
    self.sample_name = self._generate_sample_name()
    super().save(update_fields=['sample_name'])
```

Follow this two-save pattern whenever the generated identifier depends on the PK.

### on_delete behaviour

The codebase deliberately uses `PROTECT` for foreign keys that represent audit-critical relationships (you cannot delete a `Sample` that has QC results, or a `Supplier` that has receipts). Use `CASCADE` only on junction tables where the child row has no independent meaning without the parent. This is a deliberate choice to make sure no data is lost easily by accident because the data in the Lab is valuable.

### Authentication

Views that should be restricted to logged-in users use the `@login_required` decorator. Researcher vs. lab staff distinction is handled by checking whether `request.user.profile.is_researcher()` is true. Lab staff have no `UserProfile`; researchers do.

### Templates

All templates extend `templates/base.html`. The base template provides the navigation, authentication state, and message display. Every app template should start with:

```html
{% extends "base.html" %}
{% block content %}
...
{% endblock %}
```

### Static files

Per-view CSS and JS files live in `static/css/<view_name>.css` and `static/js/<view_name>.js`. They are loaded inside a `{% block extra_css %}` or `{% block extra_js %}` block in the extending template. There is no asset bundler, files are served directly by Nginx in production after `collectstatic`.

---

## Adding a new Django app

### Step 1: Create the app

```bash
python manage.py startapp <app_name>
```

### Step 2: Register the app

Add the app to `INSTALLED_APPS` in `ngs_lims/settings.py`:

```python
INSTALLED_APPS = [
    # ... existing apps
    '<app_name>',
]
```

### Step 3: Create models

Define models in `<app_name>/models.py`. Follow the existing conventions:

- Use `AutoField` for primary keys
- Use `PROTECT` for FK relationships unless the child is a junction row
- Add `__str__` to every model
- Add a `Meta` class with `verbose_name` and `verbose_name_plural` for readable admin labels

Run migrations after defining models:

```bash
python manage.py makemigrations <app_name>
python manage.py migrate
```

### Step 4: Register models in admin

In `<app_name>/admin.py`:

```python
from django.contrib import admin
from .models import MyModel

@admin.register(MyModel)
class MyModelAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'created_at')
    search_fields = ('name',)
    list_filter = ('some_field',)
```

### Step 5: Write views

Define views in `<app_name>/views.py`. Use function-based views for consistency with the rest of the project. Class-based views are used in `samples` for the sample list (`SampleListView`) either style is acceptable as long as it is consistent within the file.

```python
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from .models import MyModel

@login_required
def my_model_list(request):
    items = MyModel.objects.all()
    return render(request, '<app_name>/my_model_list.html', {'items': items})
```

### Step 6: Create URL patterns

Create `<app_name>/urls.py`:

```python
from django.urls import path
from . import views

urlpatterns = [
    path('', views.my_model_list, name='my-model-list'),
    path('<int:pk>/', views.my_model_detail, name='my-model-detail'),
    path('new/', views.my_model_create, name='my-model-create'),
]
```

### Step 7: Include URLs in the root URL config

In `ngs_lims/urls.py`, add:

```python
path('<app_name>/', include('<app_name>.urls')),
```

### Step 8: Create templates

Create the directory `<app_name>/templates/<app_name>/` and add your HTML files:

```
<app_name>/templates/<app_name>/my_model_list.html
<app_name>/templates/<app_name>/my_model_detail.html
```

All templates extend `base.html`:

```html
{% extends "base.html" %}
{% load static %}

{% block extra_css %}
<link rel="stylesheet" href="{% static 'css/my_model_list.css' %}">
{% endblock %}

{% block content %}
<h1>My Models</h1>
...
{% endblock %}
```

### Step 9: Add static files

Create `static/css/<view_name>.css` and `static/js/<view_name>.js` as needed. Reference them in the template via `{% load static %}` and `{% static 'css/...' %}`.

---

## Adding a new page to an existing app

If the new page is logically part of an existing app (a new report view in `samples`), skip creating a new app and instead:

0. *Recommended adding your ideas to the Draw.io to help conceptualize*
1. Add the view function to the existing `views.py`
2. Add the URL pattern to the existing `urls.py`
3. Add the template to `<app_name>/templates/<app_name>/`
4. Add static files as needed


## Adding a new model to an existing app

1. Define the model in the app's `models.py`
2. Run `python manage.py makemigrations <app_name>`
3. Review the generated migration file
4. Run `python manage.py migrate`
5. Register the model in `admin.py`

If the model has a FK to a model in another app, import it explicitly:

```python
from samples.models import Project
```

Circular imports can occur if two apps import from each other. Resolve with a string reference in the FK:

```python
project = models.ForeignKey('samples.Project', on_delete=models.PROTECT)
```

---

## Working with the researcher portal

The portal (`/portal/`) is a separate, restricted view for external researchers. When adding features that researchers should be able to see (QC results for their own project), add a separate view that filters by `request.user.profile.client` rather than exposing the full staff view.

The pattern used in the existing codebase:

```python
from samples.models import UserProfile

@login_required
def researcher_something(request):
    try:
        profile = request.user.profile
        if not profile.is_researcher():
            return redirect('home')
        client = profile.client
    except UserProfile.DoesNotExist:
        return redirect('home')

    # Filter data to this client only
    projects = Project.objects.filter(client=client)
    ...
```

---

## Modifying the draw.io architecture diagram

The file `ngs-lims.drawio` contains the system design and workflow diagrams. Open it at [https://app.diagrams.net/](https://app.diagrams.net/) via File > Open from Device. After making changes, export and commit the updated file. Keep this diagram in sync with significant model or workflow changes.

---

## Running tests

The test files are minimal stubs (`tests.py` in each app). When adding new functionality, add test cases to the relevant `tests.py`:

```bash
python manage.py test <app_name>
python manage.py test          # run all tests
```

The configured Django test runner disables manifest-based static-file hashing
during Django tests, and the root pytest fixture does the same for pytest.

---

## Mock data

The `mock_data/` directory contains CSV files that can be used to seed a development database. There is no automated seeding script, import them manually through the admin panel or write a management command if repeated seeding is needed.