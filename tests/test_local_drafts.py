import unittest
from unittest.mock import Mock

import httpx

from xhh_operator.errors import OperatorError
from xhh_operator.http import HeyboxAPI
from xhh_operator.mcp_server import create_server
from xhh_operator.service import Operator


class DraftTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.writes = []
        self.reply = {"status": "unexpected_private_data", "code": 412, "msg": "secret"}
        self.row = {
            "linkid": "42",
            "draft": 1,
            "userid": "7",
            "title": "before",
            "link_tag": 11,
            "modify_at": 123,
        }

        def handle(req):
            if req.method == "POST":
                self.writes.append(req.content)
                return httpx.Response(200, json=self.reply)
            result = {
                "/account/restore_login": {"heybox_id": "7"},
                "/bbs/app/link/drafts": {"links": [self.row], "total_page": 1},
                "/bbs/app/link/edit/info": {"link": self.row},
            }[req.url.path]
            return httpx.Response(200, json={"status": "ok", "result": result})

        store = Mock()
        store.load.return_value = {"user_id": "7", "cookies": []}
        self.op = Operator(store, api=HeyboxAPI(transport=httpx.MockTransport(handle), interval=0))
        self.addAsyncCleanup(self.op.api.client.aclose)

    async def test_tools(self):
        tools = {t.name: t for t in await create_server().list_tools()}
        self.assertTrue({"list_drafts", "get_draft", "update_draft"} <= tools.keys())
        self.assertTrue(tools["update_draft"].inputSchema["properties"]["dry_run"]["default"])

    async def test_list_and_read(self):
        page = await self.op.list_drafts()
        self.assertEqual(page["drafts"][0]["link_id"], "42")
        self.assertIsNone(page["next_offset"])
        self.assertEqual((await self.op.get_draft("42"))["title"], "before")

    async def test_preview(self):
        r = await self.op.update_draft("42", "new", "body", 123)
        self.assertEqual(r["form"]["draft"], "1")
        self.assertEqual(r["form"]["link_id"], "42")
        self.assertFalse(self.writes)

    async def test_block_unsafe_edits(self):
        for change in ({"userid": "8"}, {"draft": 0}, {"linkid": "43"}, {"modify_at": 124}):
            old = self.row.copy()
            self.row.update(change)
            with self.assertRaises(OperatorError):
                await self.op.update_draft("42", "new", "body", 123, dry_run=False)
            self.row = old
        self.assertFalse(self.writes)

    async def test_unknown_write(self):
        try:
            r = await self.op.write_post("new", "body")
        except OperatorError as e:
            self.fail(str(e))
        self.assertIsNone(r["accepted"])
        self.assertFalse(r["verified"])
        self.assertEqual(r["upstream_code"], 412)
        self.assertNotIn("private", str(r))
        self.assertNotIn("secret", str(r))
        self.assertEqual(len(self.writes), 1)

    async def test_update_submits_once_as_draft(self):
        from urllib.parse import parse_qs

        self.reply = {"status": "ok", "result": {"link_id": "42"}}
        self.row["text"] = '[{"type":"html","text":"<p>body</p>"}]'
        r = await self.op.update_draft("42", "before", "body", 123, dry_run=False)
        self.assertTrue(r["accepted"])
        self.assertTrue(r["verified"])
        self.assertEqual(len(self.writes), 1)
        form = parse_qs(self.writes[0].decode())
        self.assertEqual(form["draft"], ["1"])
        self.assertEqual(form["edit"], ["1"])
        self.assertEqual(form["link_id"], ["42"])
