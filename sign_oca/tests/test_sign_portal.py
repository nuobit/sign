# Copyright 2023 Dixmit
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import json

from odoo.tests.common import HttpCase, tagged

from .common import SignOcaCommon


@tagged("post_install", "-at_install")
class TestSignPortal(SignOcaCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.users"].with_context(no_reset_password=True).create(
            {
                "name": "Portal User",
                "login": "portal",
                "password": "portal",
                "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])],
            }
        )
        cls.signer = cls.env["res.partner"].create({"name": "Signer"})
        cls.request = cls.env["sign.oca.request"].create(
            {
                "data": cls.data,
                "name": "Demo template",
                "signer_ids": [
                    (
                        0,
                        0,
                        {
                            "partner_id": cls.signer.id,
                            "role_id": cls.role_customer.id,
                        },
                    )
                ],
            }
        )
        cls.item = cls.request.add_item(
            {
                "role_id": cls.role_customer.id,
                "field_id": cls.env.ref("sign_oca.sign_field_name").id,
                "page": 1,
                "position_x": 10,
                "position_y": 10,
                "width": 10,
                "height": 10,
            }
        )
        cls.request.action_send()
        cls.env.flush_all()
        cls.request.signer_ids.invalidate_recordset()

    def test_portal(self):
        self.authenticate("portal", "portal")
        self.url_open(self.request.signer_ids.access_url).raise_for_status()
        self.assertEqual(
            base64.b64decode(self.data),
            self.url_open(
                f"/sign_oca/content/{self.request.signer_ids.id}/{self.request.signer_ids.access_token}"
            ).content,
        )
        self.assertEqual(
            self.url_open(
                f"/sign_oca/info/{self.request.signer_ids.id}/{self.request.signer_ids.access_token}",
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

    def test_download_access(self):
        """Only signers can download a request, other users get a 404."""
        url = f"/my/sign/{self.request.id}/download"
        self.authenticate("portal", "portal")
        self.assertEqual(self.url_open(url, allow_redirects=False).status_code, 404)
        portal_partner = (
            self.env["res.users"].search([("login", "=", "portal")]).partner_id
        )
        self.request.signer_ids.partner_id = portal_partner
        self.env.flush_all()
        response = self.url_open(url, allow_redirects=False)
        self.assertEqual(response.status_code, 303)
        self.assertIn("/web/content/", response.headers["Location"])

    def test_my_sign_requests_access(self):
        """The list is only for logged in users."""
        self.authenticate(None, None)
        response = self.url_open("/my/sign_requests", allow_redirects=False)
        self.assertIn(response.status_code, (302, 303))
        self.assertIn("/web/login", response.headers["Location"])
        self.authenticate("portal", "portal")
        self.assertEqual(self.url_open("/my/sign_requests").status_code, 200)

    def test_my_sign_requests_of_a_contact(self):
        """The user of a company sees the requests of its contacts but does not sign."""
        portal_user = self.env["res.users"].search([("login", "=", "portal")])
        self.signer.parent_id = portal_user.partner_id
        self.authenticate("portal", "portal")
        content = self.url_open("/my/sign_requests").text
        self.assertIn(f"/my/sign/{self.request.id}/download", content)
        self.assertNotIn(self.request.signer_ids.access_token, content)

    def test_my_sign_requests_own_request(self):
        portal_user = self.env["res.users"].search([("login", "=", "portal")])
        self.request.signer_ids.partner_id = portal_user.partner_id
        self.authenticate("portal", "portal")
        content = self.url_open("/my/sign_requests").text
        self.assertIn(self.request.signer_ids.access_token, content)
