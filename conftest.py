import pytest


@pytest.fixture(autouse=True)
def use_non_manifest_staticfiles_storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        'staticfiles': {
            **settings.STORAGES['staticfiles'],
            'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
        },
    }
