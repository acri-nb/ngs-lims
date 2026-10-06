from decimal import Decimal
from datetime import timedelta

from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.urls import reverse
from django.utils import timezone

from .models import Location, TempLog, Rack, Plate

User = get_user_model()


class LocationModelTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="tester",
            password="test123"
        )

        self.room_location = Location.objects.create(
            locationName=Location.PRE_PCR_ROOM,
            storageType=Location.ROOMTEMPATURE
        )

        self.freezer_location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C
        )


    def test_valid_room_temperature_log(self):
        """
        Room temperature locations require humidity.
        """
        log = TempLog(
            location=self.room_location,
            current_temp_c=Decimal("22.0"),
            min_temp_c=Decimal("20.0"),
            max_temp_c=Decimal("24.0"),
            min_humidity=Decimal("40.0"),
            max_humidity=Decimal("50.0"),
            logged_by=self.user
        )

        log.full_clean()
        log.save()

        self.assertEqual(TempLog.objects.count(), 1)

    def test_room_temperature_requires_max_humidity(self):
        log = TempLog(
            location=self.room_location,
            current_temp_c=22,
            min_temp_c=20,
            max_temp_c=24,
            min_humidity=40,
            logged_by=self.user
        )

        with self.assertRaises(ValidationError):
            log.full_clean()

    def test_room_temperature_requires_min_humidity(self):
        log = TempLog(
            location=self.room_location,
            current_temp_c=22,
            min_temp_c=20,
            max_temp_c=24,
            max_humidity=50,
            logged_by=self.user
        )

        with self.assertRaises(ValidationError):
            log.full_clean()

    def test_freezer_cannot_have_humidity(self):
        log = TempLog(
            location=self.freezer_location,
            current_temp_c=-80,
            min_temp_c=-82,
            max_temp_c=-78,
            min_humidity=20,
            max_humidity=30,
            logged_by=self.user
        )

        with self.assertRaises(ValidationError):
            log.full_clean()

    def test_min_temp_cannot_exceed_current(self):
        log = TempLog(
            location=self.freezer_location,
            current_temp_c=-80,
            min_temp_c=-75,
            max_temp_c=-70,
            logged_by=self.user
        )

        with self.assertRaises(ValidationError):
            log.full_clean()

    def test_current_temp_cannot_exceed_max(self):
        log = TempLog(
            location=self.freezer_location,
            current_temp_c=-70,
            min_temp_c=-80,
            max_temp_c=-75,
            logged_by=self.user
        )

        with self.assertRaises(ValidationError):
            log.full_clean()

    def test_min_temp_cannot_exceed_max(self):
        log = TempLog(
            location=self.freezer_location,
            current_temp_c=-75,
            min_temp_c=-70,
            max_temp_c=-80,
            logged_by=self.user
        )

        with self.assertRaises(ValidationError):
            log.full_clean()

    def test_one_log_per_location_per_day(self):
        """
        unique_together(location, date_logged)
        """

        TempLog.objects.create(
            location=self.freezer_location,
            current_temp_c=-80,
            min_temp_c=-82,
            max_temp_c=-78,
            logged_by=self.user
        )

        with self.assertRaises(ValidationError):
            TempLog.objects.create(
                location=self.freezer_location,
                current_temp_c=-81,
                min_temp_c=-83,
                max_temp_c=-79,
                logged_by=self.user
            )


    def test_location_string_representation(self):
        self.assertEqual(
            str(self.freezer_location),
            "Yeti (Freezer(-80C))"
        )


class TempLogNotesViewTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="notes-tester",
            password="test123",
            is_staff=True,
            is_superuser=True,
        )
        self.location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C,
        )
        self.client.force_login(self.user)

    def test_notes_are_saved_on_create_and_edit_and_displayed(self):
        self.client.post(
            reverse('location-add-log', args=[self.location.pk]),
            {
                'current_temp_c': '-80',
                'min_temp_c': '-82',
                'max_temp_c': '-78',
                'notes': 'Compressor serviced',
            },
        )
        log = TempLog.objects.get(location=self.location)
        self.assertEqual(log.notes, 'Compressor serviced')
        self.assertEqual(log.date_logged, timezone.localdate())

        self.client.post(
            reverse('templog-edit', args=[log.temp_log_id]),
            {
                'current_temp_c': '-80',
                'min_temp_c': '-82',
                'max_temp_c': '-78',
                'notes': 'Service confirmed',
            },
        )
        log.refresh_from_db()
        self.assertEqual(log.notes, 'Service confirmed')

        response = self.client.get(
            reverse('location-log-history', args=[self.location.pk])
        )
        self.assertContains(response, 'Service confirmed')

    def test_history_defaults_to_today_and_renders_date_picker(self):
        response = self.client.get(
            reverse('location-log-history', args=[self.location.pk])
        )

        self.assertContains(response, f'value="{timezone.localdate():%Y-%m-%d}"')
        self.assertContains(response, 'Log Today')
        self.assertContains(response, 'type="date" form="history-log-form"')
        self.assertContains(response, 'data-date-picker-trigger')
        self.assertContains(response, 'required data-date-picker-input')

    def test_history_form_saves_backdated_log(self):
        backdated = timezone.localdate() - timedelta(days=2)
        history_url = reverse('location-log-history', args=[self.location.pk])
        response = self.client.get(history_url)
        self.assertContains(response, f'value="{timezone.localdate():%Y-%m-%d}"')

        response = self.client.post(
            reverse('location-add-log', args=[self.location.pk]),
            {
                'date_logged': backdated.isoformat(),
                'current_temp_c': '-80',
                'min_temp_c': '-82',
                'max_temp_c': '-78',
                'next': history_url,
            },
        )

        self.assertEqual(response.url, history_url)
        log = TempLog.objects.get(location=self.location)
        self.assertEqual(log.date_logged, backdated)


class TempLogDeletionViewTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_superuser(
            username="log-deleter",
            email="log-deleter@example.com",
            password="test-password",
        )
        self.location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C,
        )
        self.log = TempLog.objects.create(
            location=self.location,
            current_temp_c=-80,
            min_temp_c=-82,
            max_temp_c=-78,
        )
        self.client.force_login(self.user)

    def test_delete_requires_post(self):
        response = self.client.get(
            reverse('templog-delete', args=[self.log.temp_log_id])
        )

        self.assertEqual(response.status_code, 405)
        self.assertTrue(TempLog.objects.filter(pk=self.log.pk).exists())

    def test_edit_page_renders_confirmation_modal(self):
        response = self.client.get(
            reverse('templog-edit', args=[self.log.temp_log_id])
        )

        self.assertContains(response, 'data-bs-target="#confirmDeleteTempLogModal"')
        self.assertContains(response, 'id="confirmDeleteTempLogModal"')
        self.assertContains(
            response,
            f'action="{reverse("templog-delete", args=[self.log.temp_log_id])}"',
        )
        self.assertContains(response, 'data-bs-dismiss="modal">Cancel</button>')

    def test_post_deletes_log_and_redirects_to_location_history(self):
        response = self.client.post(
            reverse('templog-delete', args=[self.log.temp_log_id])
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse('location-log-history', args=[self.location.pk]),
        )
        self.assertFalse(TempLog.objects.filter(pk=self.log.pk).exists())


class RackTests(TestCase):

    def setUp(self):
        self.location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C
        )

    def test_rack_capacity(self):
        rack = Rack.objects.create(
            location=self.location,
            rack_name="Rack 1",
            rows=4,
            cols=4
        )

        self.assertEqual(rack.capacity, 16)

    def test_available_slots_when_empty(self):
        rack = Rack.objects.create(
            location=self.location,
            rack_name="Rack 1"
        )

        self.assertEqual(rack.occupied_slots, 0)
        self.assertEqual(rack.available_slots, 16)

    def test_unique_rack_name_per_location(self):
        Rack.objects.create(
            location=self.location,
            rack_name="Rack 1"
        )

        with self.assertRaises(IntegrityError):
            Rack.objects.create(
                location=self.location,
                rack_name="Rack 1"
            )


class PlateTests(TestCase):

    def setUp(self):
        self.location = Location.objects.create(
            locationName=Location.YETI,
            storageType=Location.FREEZER80C
        )

    def test_96_well_plate_count(self):
        plate = Plate.objects.create(
            location=self.location,
            plate_name="Plate001"
        )

        self.assertEqual(plate.rows, 8)
        self.assertEqual(plate.cols, 12)
        self.assertEqual(plate.well_count, 96)

    def test_custom_plate_count(self):
        plate = Plate.objects.create(
            location=self.location,
            plate_name="CustomPlate",
            plate_format="CUSTOM",
            custom_rows=5,
            custom_cols=10
        )

        self.assertEqual(plate.well_count, 50)