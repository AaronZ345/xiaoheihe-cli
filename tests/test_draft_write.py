import unittest
from unittest.mock import Mock, patch

import httpx

from xhh_operator.errors import OperatorError
from xhh_operator.http import HeyboxAPI
from xhh_operator.mcp_server import create_server
from xhh_operator.service import Operator


class DraftTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.writes = []
        self.reply = {"status": "unexpected_private_data", "code": 412, "msg": "secret"}

        def handle(req):
            if req.method == "POST":
                self.writes.append(req.content)
                return httpx.Response(200, json=self.reply)
            assert req.url.path == "/account/restore_login"
            return httpx.Response(200, json={"status": "ok", "result": {"heybox_id": "7"}})

        store = Mock()
        store.load.return_value = {"user_id": "7", "cookies": []}
        self.op = Operator(store, api=HeyboxAPI(transport=httpx.MockTransport(handle), interval=0))
        self.addAsyncCleanup(self.op.api.client.aclose)

    async def test_explicit_failure_is_not_unknown(self):
        self.reply = {"status": "failed", "msg": "发布功能暂不可用"}
        with self.assertRaisesRegex(OperatorError, "发布功能暂不可用"):
            await self.op.write_post("new", "body")
        self.assertEqual(len(self.writes), 1)

    async def test_untrusted_message_is_hidden(self):
        self.reply = {"status": "failed", "msg": "secret"}
        with self.assertRaises(OperatorError) as caught:
            await self.op.write_post("new", "body")
        self.assertEqual(caught.exception.code, "draft_rejected")
        self.assertNotIn("secret", str(caught.exception))

    async def test_unknown_write(self):
        with patch("xhh_operator.mcp_server.Operator", return_value=self.op):
            result = await create_server().call_tool(
                "publish_article", {"title": "new", "content": "body", "dry_run": False}
            )
        self.assertIn("unknown", str(result))
        self.assertIn("412", str(result))
        self.assertNotIn("private", str(result))
        self.assertNotIn("secret", str(result))
        self.assertEqual(len(self.writes), 1)
