from django.conf import settings
from django.test.runner import DiscoverRunner
from django.test.utils import override_settings


class NoManifestStaticFilesRunner(DiscoverRunner):
    def run_tests(self, test_labels, extra_tests=None, **kwargs):
        storages = {
            **settings.STORAGES,
            'staticfiles': {
                **settings.STORAGES['staticfiles'],
                'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
            },
        }
        with override_settings(STORAGES=storages):
            return super().run_tests(test_labels, extra_tests=extra_tests, **kwargs)
