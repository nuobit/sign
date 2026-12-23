# Copyright 2026 Data Dance s.r.o.
# Copyright 2026 NuoBiT Solutions SL - Eric Antones <eantones@nuobit.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo.exceptions import AccessError
from odoo.tools import misc

from odoo.addons.base.tests.common import BaseCommon


class TestSignAccess(BaseCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        data = base64.b64encode(
            open(misc.file_path("sign_oca/tests/empty.pdf"), "rb").read()
        )
        cls.role = cls.env.ref("sign_oca.sign_role_customer")
        cls.signer_partner = cls.env["res.partner"].create({"name": "Signer"})
        cls.sign_user = cls.env["res.users"].create(
            {
                "name": "Sign user",
                "login": "sign_oca_access_user",
                "group_ids": [(6, 0, cls.env.ref("sign_oca.sign_oca_group_user").ids)],
            }
        )
        cls.request = cls.env["sign.oca.request"].create(
            {
                "data": data,
                "name": "Access test",
                "signer_ids": [
                    (
                        0,
                        0,
                        {"partner_id": cls.signer_partner.id, "role_id": cls.role.id},
                    )
                ],
            }
        )
        cls.item = cls.request.add_item(
            {
                "field_id": cls.env.ref("sign_oca.sign_field_name").id,
                "role_id": cls.role.id,
                "page": 1,
                "position_x": 10,
                "position_y": 10,
                "width": 10,
                "height": 10,
            }
        )
        cls.request.message_subscribe(partner_ids=cls.sign_user.partner_id.ids)
        cls.request.action_send()
        cls.signer = cls.request.signer_ids

    def _items(self):
        return {
            key: dict(val, value="Someone else")
            for key, val in self.signer.get_info()["items"].items()
        }

    def test_sign_on_behalf_of_another_partner_refused(self):
        """A back-office user cannot sign as a signer who is someone else."""
        signer = self.signer.with_user(self.sign_user)
        self.assertFalse(signer.is_allow_signature)
        with self.assertRaises(AccessError):
            signer.action_sign(self._items())
        with self.assertRaises(AccessError):
            signer.action_sign(self._items(), access_token="not-the-token")
        self.assertFalse(self.signer.signed_on)

    def test_sign_with_access_token(self):
        """The portal route signs with the signer's own token."""
        signer = self.signer.sudo()
        signer.action_sign(self._items(), access_token=self.signer.access_token)
        self.assertTrue(self.signer.signed_on)
        self.assertEqual(self.request.state, "2_signed")

    def _assert_token_refused(self, user):
        self.env.flush_all()
        self.env.invalidate_all()
        signer = self.signer.with_user(user)
        self.assertEqual(signer.partner_id, self.signer_partner)
        with self.assertRaises(AccessError):
            signer.read(["access_token"])
        with self.assertRaises(AccessError):
            signer.read(["access_url"])
        with self.assertRaises(AccessError):
            signer.get_portal_url()
        with self.assertRaises(AccessError):
            signer.formatted_read_group([], ["access_token"], ["__count"])
        with self.assertRaises(AccessError):
            signer.request_id.search([("signer_ids.access_token", "!=", False)])

    def test_token_refused_to_a_follower(self):
        self._assert_token_refused(self.sign_user)

    def test_token_refused_to_all_documents(self):
        self.request.message_unsubscribe(partner_ids=self.sign_user.partner_id.ids)
        self.sign_user.group_ids = self.env.ref("sign_oca.sign_oca_group_manager")
        self._assert_token_refused(self.sign_user)

    def test_token_refused_to_a_colleague(self):
        company = self.env["res.partner"].create(
            {"name": "Signer company", "is_company": True}
        )
        self.signer_partner.parent_id = company
        self.sign_user.partner_id.parent_id = company
        self.sign_user.group_ids = self.env.ref("base.group_user")
        self._assert_token_refused(self.sign_user)

    def test_token_not_chosen_by_the_user(self):
        """Who makes a request cannot choose the token of its signers."""
        signers = self.env["sign.oca.request.signer"].with_user(self.sign_user)
        values = {
            "request_id": self.request.id,
            "partner_id": self.signer_partner.id,
            "role_id": self.role.id,
        }
        signer = signers.create(values)
        with self.assertRaises(AccessError):
            signer.write({"access_token": "chosen-token"})
        with self.assertRaises(AccessError):
            signers.create({**values, "access_token": "chosen-token"})

    def test_sender_does_not_read_the_link(self):
        """The link goes in the mail, out of the reach of who sends the request."""
        self.sign_user.email = "sign_user@example.com"
        request = self.request.with_user(self.sign_user).copy()
        request.action_send()
        token = request.sudo().signer_ids.access_token
        mail = self.env["mail.mail"].search([("body_html", "like", token)])
        self.assertEqual(mail.recipient_ids, self.signer_partner)
        self.assertEqual(mail.email_from, self.sign_user.email_formatted)
        messages = self.env["mail.message"].with_user(self.sign_user)
        self.assertFalse(messages.search([("body", "like", token)]))
        with self.assertRaises(AccessError):
            mail.mail_message_id.with_user(self.sign_user).read(["body"])

    def test_mail_with_the_company_of_the_sender(self):
        company = self.env["res.company"].create({"name": "Sender company"})
        self.sign_user.write(
            {
                "email": "sign_user@example.com",
                "company_id": company.id,
                "company_ids": [(6, 0, company.ids)],
            }
        )
        self.request.company_id = company
        request = self.request.with_user(self.sign_user).copy()
        request.action_send()
        token = request.sudo().signer_ids.access_token
        mail = self.env["mail.mail"].search([("body_html", "like", token)])
        self.assertIn("Sender company", mail.body_html)

    def test_sender_who_signs_gets_the_mail(self):
        self.sign_user.email = "sign_user@example.com"
        request = self.request.with_user(self.sign_user).copy()
        request.signer_ids.partner_id = self.sign_user.partner_id
        request.action_send()
        token = request.sudo().signer_ids.access_token
        mail = self.env["mail.mail"].search([("body_html", "like", token)])
        self.assertEqual(mail.recipient_ids, self.sign_user.partner_id)

    def test_signer_opens_their_own_link(self):
        self.signer.partner_id = self.sign_user.partner_id
        self.env.flush_all()
        self.env.invalidate_all()
        action = self.signer.with_user(self.sign_user).sign()
        self.assertEqual(action["url"], self.signer.access_url)
