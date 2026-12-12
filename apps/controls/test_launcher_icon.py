from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class LauncherIconViewTest(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin = User.objects.create_superuser("icon-admin", password="test-password")
        self.other = User.objects.create_user("icon-other", password="test-password")

    def test_requires_admin_and_post(self):
        url = reverse("launcher_icon")
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_desktop_does_not_invoke_android(self):
        self.client.force_login(self.admin)
        with patch("apps.controls.pdf_output.android_available", return_value=False), patch("apps.controls.launcher_icon.refresh_home_icon") as refresh:
            self.assertRedirects(self.client.post(reverse("launcher_icon")), reverse("identity"), fetch_redirect_response=False)
            refresh.assert_not_called()

    def test_admin_can_request_or_refresh_shortcut(self):
        self.client.force_login(self.admin)
        with patch("apps.controls.pdf_output.android_available", return_value=True), patch("apps.controls.launcher_icon.refresh_home_icon", return_value="requested") as refresh:
            self.assertRedirects(self.client.post(reverse("launcher_icon")), reverse("identity"), fetch_redirect_response=False)
            refresh.assert_called_once()
