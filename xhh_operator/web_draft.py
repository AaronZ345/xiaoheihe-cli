"""Save a text article using the official website's draft editor."""

import asyncio
import json
import time
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error, async_playwright

from .article import semantic_html
from .browsers import launch_browser
from .errors import DraftOutcomeUnknown, OperatorError
from .http import API_BASE, WEB_BASE

POST = API_BASE + "/bbs/app/api/link/post"


def article_text(markup):
    return "".join("".join(t[1].split()) for t in semantic_html(markup) if t[0] == "text")


def checked_blocks(data, title, markup):
    fields = parse_qs(data, keep_blank_values=True)
    if (
        fields.get("draft") != ["1"]
        or fields.get("title") != [title]
        or fields.get("link_tag") != ["11"]
        or {"edit", "link_id", "topic_ids"} & fields.keys()
    ):
        raise ValueError
    blocks = json.loads(fields["text"][0])
    if (
        not isinstance(blocks, list)
        or len(blocks) != 1
        or not isinstance(blocks[0], dict)
        or not isinstance(blocks[0].get("text"), str)
        or blocks[0]["type"] != "html"
        or article_text(blocks[0]["text"]) != article_text(markup)
    ):
        raise ValueError
    return blocks


async def save_article(session, title, markup, *, preview):
    sent = False
    claimed = False
    ready = asyncio.get_running_loop().create_future()

    async def guard(route):
        nonlocal sent, claimed
        req = route.request
        if req.method in ("GET", "OPTIONS", "HEAD"):
            return await route.continue_()
        if req.method != "POST" or req.url.split("?")[0] != POST or claimed or ready.done():
            return await route.abort()
        claimed = True
        try:
            if parse_qs(urlsplit(req.url).query).get("heybox_id") != [session["user_id"]]:
                raise ValueError
            blocks = checked_blocks(req.post_data or "", title, markup)
        except (ValueError, KeyError, TypeError, IndexError):
            await route.abort()
            ready.set_exception(OperatorError("网页草稿与预期不符，已阻止提交。", "preview"))
            return
        sent = not preview
        if preview:
            await route.abort()
        else:
            await route.continue_()
        ready.set_result((req, blocks))

    try:
        async with async_playwright() as pw:
            browser, _ = await launch_browser(pw, headless=True)
            ctx = await browser.new_context(service_workers="block")
            await ctx.add_cookies(
                [
                    {k: c[k] for k in ("name", "value", "domain", "path")}
                    for c in session["cookies"]
                    if c["domain"].lstrip(".")
                    in ("xiaoheihe.cn", "www.xiaoheihe.cn", "api.xiaoheihe.cn")
                ]
            )
            await ctx.route("**/*", guard)
            page = await ctx.new_page()
            page.set_default_timeout(15000)
            await page.goto(
                f"{WEB_BASE}/creator/editor/draft/article/local_{time.time_ns()}_editor",
                wait_until="domcontentloaded",
            )
            editors = page.locator(".ProseMirror[contenteditable=true]")
            await editors.nth(0).fill(title)
            await editors.nth(1).focus()
            await editors.nth(1).evaluate(
                """(el,html)=>{
              const clipboardData=new DataTransfer();
              clipboardData.setData("text/html",html);
              el.dispatchEvent(new ClipboardEvent("paste",{clipboardData,bubbles:true,cancelable:true}));
            }""",
                markup,
            )
            await page.get_by_text("保存草稿", exact=True).click()
            req, blocks = await asyncio.wait_for(ready, 12)
            if preview:
                return None, blocks
            response = await asyncio.wait_for(req.response(), 25)
            if not response or not response.ok:
                raise DraftOutcomeUnknown()
            data = await response.json()
            if not isinstance(data, dict):
                raise DraftOutcomeUnknown()
            if data.get("status") == "failed":
                msg = (
                    "发布功能暂不可用" if data.get("msg") == "发布功能暂不可用" else "平台返回失败"
                )
                raise OperatorError("网页草稿保存失败：" + msg, "draft_rejected")
            if data.get("status") != "ok":
                raise DraftOutcomeUnknown()
            return data, blocks
    except (Error, TimeoutError, ValueError):
        if sent:
            raise DraftOutcomeUnknown() from None
        raise OperatorError("网页编辑器未能生成草稿请求，未提交。", "preview") from None
