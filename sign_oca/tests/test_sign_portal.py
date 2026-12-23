# Copyright 2023 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import json

from odoo.modules.module import get_module_resource
from odoo.tests.common import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestSign(HttpCase):
    def setUp(self):
        super().setUp()
        self.data = base64.b64encode(
            open(
                get_module_resource("sign_oca", "tests", "empty.pdf"),
                "rb",
            ).read()
        )
        self.signer = self.env["res.partner"].create({"name": "Signer"})
        self.request = self.env["sign.oca.request"].create(
            {
                "data": self.data,
                "name": "Demo template",
                "signer_ids": [
                    (
                        0,
                        0,
                        {
                            "partner_id": self.signer.id,
                            "role_id": self.env.ref("sign_oca.sign_role_customer").id,
                        },
                    )
                ],
            }
        )
        self.item = self.request.add_item(
            {
                "role_id": self.env.ref("sign_oca.sign_role_customer").id,
                "field_id": self.env.ref("sign_oca.sign_field_name").id,
                "page": 1,
                "position_x": 10,
                "position_y": 10,
                "width": 10,
                "height": 10,
            }
        )

    def test_portal(self):
        self.authenticate("portal", "portal")
        self.request.action_send()
        self.url_open(self.request.signer_ids.access_url).raise_for_status()
        self.assertEqual(
            base64.b64decode(self.data),
            self.url_open(
                "/sign_oca/content/%s/%s"
                % (self.request.signer_ids.id, self.request.signer_ids.access_token)
            ).content,
        )
        self.assertEqual(
            self.url_open(
                "/sign_oca/info/%s/%s"
                % (self.request.signer_ids.id, self.request.signer_ids.access_token),
                data="{}",
                headers={"Content-Type": "application/json"},
            ).json()["result"]["items"][str(self.item["id"])],
            self.item,
        )
        data = {}
        for key in self.request.signer_ids.get_info()["items"]:
            val = self.request.signer_ids.get_info()["items"][key].copy()
            val["value"] = "My Name"
            data[key] = val

    def test_portal_sign_from_the_link(self):
        """The signer signs with the link, without logging in."""
        self.request.action_send()
        signer = self.request.signer_ids
        items = {str(self.item["id"]): {"value": "My Name"}}
        self.authenticate(None, None)
        response = self.url_open(
            f"/sign_oca/sign/{signer.id}/{signer.access_token}",
            data=json.dumps({"params": {"items": items}}),
            headers={"Content-Type": "application/json"},
        )
        self.assertNotIn("error", response.json())
        self.env.invalidate_all()
        self.assertEqual(self.request.state, "2_signed")

    def _download(self, sign_request):
        return self.url_open(
            f"/my/sign/{sign_request.id}/download", allow_redirects=False
        )

    def test_portal_download_own_request(self):
        portal_user = self.env["res.users"].search([("login", "=", "portal")])
        self.request.signer_ids.partner_id = portal_user.partner_id
        self.request.action_send()
        self.authenticate("portal", "portal")
        response = self._download(self.request)
        self.assertEqual(response.status_code, 303)
        self.assertIn("/web/content/", response.headers["Location"])

    def test_portal_download_other_request(self):
        """A portal user who is not a signer cannot download the document."""
        self.request.action_send()
        self.authenticate("portal", "portal")
        response = self._download(self.request)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("/web/content/", response.headers.get("Location", ""))

    def test_my_sign_requests_access(self):
        """The list is only for logged in users."""
        self.authenticate(None, None)
        response = self.url_open("/my/sign_requests", allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
        self.assertIn("/web/login", response.headers["Location"])
        self.authenticate("portal", "portal")
        self.assertEqual(self.url_open("/my/sign_requests").status_code, 200)

    def test_my_sign_requests_of_a_contact(self):
        """The user of a company sees the requests of its contacts, but does not sign."""
        portal_user = self.env["res.users"].search([("login", "=", "portal")])
        self.signer.parent_id = portal_user.partner_id
        self.request.action_send()
        self.authenticate("portal", "portal")
        content = self.url_open("/my/sign_requests").text
        self.assertIn(f"/my/sign/{self.request.id}/download", content)
        self.assertNotIn(self.request.signer_ids.access_token, content)

    def test_my_sign_requests_own_request(self):
        portal_user = self.env["res.users"].search([("login", "=", "portal")])
        self.request.signer_ids.partner_id = portal_user.partner_id
        self.request.action_send()
        self.authenticate("portal", "portal")
        content = self.url_open("/my/sign_requests").text
        self.assertIn(self.request.signer_ids.access_token, content)
