"""Photograph the illustrated guide. Run as a module from the repository root.

After WebUI changes and before each release:
    PYTHONPATH=src:tests python -m browser.capture_guide --output docs/images/guide

Omit --output for an inspectable temporary directory. Requires the browser suite's
local Chrome and Playwright, Chinese fonts and Pillow. No external services.
"""

import argparse
import io
import logging
import os
import re
import shutil
import sys
import time
import tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import OpenerDirector

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from .guide_demo import ANSWER, FILES, MODEL, MODEL_URL, NAS_DOWNLOADS, NAS_MEDIA, demo, fail_scrape, seed_reviews
from .live_server import live_server, startup_code

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS))
from mount_fakes import fake_mounts

ROOT = TESTS.parent
PUBLISHED = ROOT / "docs/images/guide"


class Guide:
    def __init__(self, page, directory):
        self.page = page
        self.directory = directory

    def button(self, name):
        return self.page.get_by_role("button", name=name, exact=True)

    def check_paths(self, name):
        visible = self.page.locator("body").inner_text()
        values = self.page.locator('input:visible:not([type=password]), textarea:visible').evaluate_all(
            "fields => fields.map(field => field.value)")
        for text in [visible, *values]:
            for private in ("guide-nas-", str(self.directory.parent), "guide-admin-password", "guide-model-key", "first-password"):
                assert private not in text, name

    def shot(self, name, subject, *, center=False):
        expect(subject).to_be_visible()
        if center:
            subject.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        else:
            subject.scroll_into_view_if_needed()
        expect(subject).to_be_in_viewport()
        self.page.mouse.move(0, 0)
        self.check_paths(name)
        raw = self.page.screenshot(animations="disabled", caret="hide")
        with Image.open(io.BytesIO(raw)) as original:
            assert original.size == (1440, 900)
            image = original.convert("RGB").quantize(colors=192, dither=Image.Dither.NONE)
            path = self.directory / (name + ".png")
            image.save(path, optimize=True)
        if path.stat().st_size > 250_000:
            raise ValueError(f"{name} exceeds 250 KB")
        print(path.name, flush=True)

    def setup(self, code, library, downloads):
        page = self.page
        page.get_by_label("用户名", exact=True).fill("家庭管理员")
        page.locator('input[name="password"]').fill("guide-admin-password")
        page.get_by_label("确认密码", exact=True).fill("guide-admin-password")
        setup_code = page.get_by_label("一次性设置码")
        setup_code.fill("••••-••••")
        self.shot("01-admin", setup_code)
        setup_code.fill(code)
        self.button("创建管理员").click()

        form = page.get_by_role("form", name="对话模型")
        form.get_by_label("服务地址").fill(MODEL_URL)
        form.get_by_label("API 密钥").fill("guide-model-key")
        form.get_by_label("模型名称").fill(MODEL)
        self.shot("02-model", self.button("测试并使用"))
        self.button("测试并使用").click()
        expect(page.locator(".guide-steps li").first).to_contain_text("已就绪")
        self.button("下一步").click()

        self.button("选择文件夹").click()
        dialog = page.get_by_role("dialog", name="选择文件夹")
        expect(dialog.get_by_role("button", name=NAS_DOWNLOADS)).to_be_visible()
        dialog.get_by_role("button", name=NAS_MEDIA).click()
        dialog.get_by_role("button", name="电影").click()
        dialog.get_by_role("button", name="已有电影 (2018)").click()
        expect(dialog.get_by_text("已有电影.mkv", exact=True)).to_be_visible()
        self.check_paths("folder preview")
        dialog.get_by_role("button", name=NAS_MEDIA, exact=True).click()
        dialog.get_by_role("button", name="选择此文件夹").click()
        form = page.get_by_role("form", name="媒体库")
        expect(form.get_by_text(NAS_MEDIA, exact=True)).to_be_visible()
        expect(form.get_by_text("检测到 1 部电影")).to_be_visible()
        expect(form.get_by_text("检测到 1 部剧集")).to_be_visible()
        self.shot("03-library", form.get_by_role("textbox", name="名称 剧集"), center=True)
        mode = form.get_by_role("group", name="整理方式")
        mounts = [{"path": str(path), "id": str(n), "filesystem": "ext4"}
                  for n, path in enumerate((downloads, library), 1)]
        with fake_mounts(mounts):
            mode.get_by_role("radio", name=re.compile("^硬链接")).check()
            expect(form.locator(".link-result")).to_contain_text("✗")
            layout = form.locator("details").filter(has_text="共享上级文件夹的设置示例")
            layout.get_by_text("技术详情", exact=True).click()
            expect(form.locator(".link-result")).to_contain_text(f"{NAS_DOWNLOADS} 与 {NAS_MEDIA}")
            self.shot("04-separate-mounts", form.locator(".link-result"), center=True)
        mode.get_by_role("radio", name=re.compile("^软链接")).check()
        self.button("保存并检查").click()
        expect(form.get_by_text("媒体库已保存，可以写入。")).to_be_visible()
        self.button("下一步").click()

        row = page.get_by_role("button", name=re.compile("^qBittorrent"))
        expect(row).to_contain_text("需要登录")
        row.click()
        form = page.get_by_role("form", name="qBittorrent 连接设置")
        self.button("测试并保存").evaluate("el => el.scrollIntoView({block:'end', behavior:'instant'})")
        expect(self.button("让 AI 帮我设置")).to_be_in_viewport()
        self.shot("05-downloader-login", form.get_by_label("密码", exact=True))
        form.get_by_label("用户名").fill("operator")
        form.get_by_label("密码", exact=True).fill("first-password")
        self.button("测试并保存").click()
        expect(row).to_contain_text("已连接")
        folders = page.locator('[aria-label="下载文件夹"]')
        expect(folders).to_contain_text("qBittorrent 把文件下载到 /downloads")
        expect(folders).to_contain_text(NAS_DOWNLOADS)
        expect(self.button("设为下载目录")).to_be_enabled()
        self.shot("06-download-paths", page.get_by_role("listitem").filter(has=row), center=True)
        self.button("设为下载目录").click()
        expect(folders).to_contain_text("已是下载目录")
        self.button("继续").click()
        practice = page.get_by_role("radio", name="仅演练")
        practice.check()
        self.shot("07-approval-mode", practice)
        self.button("保存并完成").click()
        expect(page.get_by_role("heading", name="首页", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="最近完成", exact=True)).to_be_visible()
        self.check_paths("saved storage")

    def review(self, service):
        page = self.page
        seed_reviews(service)
        page.goto("/#/workbench/pending")
        tasks = page.get_by_role("group", name="整理任务")
        movie = tasks.get_by_role("article").filter(has_text="沙丘")
        expect(movie.get_by_role("button", name="修正识别")).to_be_visible()
        self.shot("08-pending", tasks, center=True)
        movie.get_by_role("link", name="查看完整任务").click()
        table = page.get_by_role("table", name="文件清单")
        correct = table.get_by_role("button", name="修正识别")
        expect(correct).to_be_visible()
        table.evaluate("el => el.scrollIntoView({block:'end', behavior:'instant'})")
        self.shot("09-recognition", correct)
        correct.click()
        page.get_by_label("搜索片名").fill("沙丘")
        self.button("搜索").click()
        results = page.get_by_role("group", name="搜索结果")
        expect(results.get_by_role("radio")).to_have_count(4)
        results.get_by_role("radio", name=re.compile("2021")).click()
        expect(page.get_by_role("dialog")).to_contain_text("电影/沙丘 (2021)/沙丘 (2021).mkv")
        expect(self.button("保存识别结果")).to_be_enabled()
        self.shot("10-movie-search", results, center=True)
        self.button("保存识别结果").click()
        expect(self.button("按此方案正式整理")).to_be_visible()
        self.shot("11-approved", page.get_by_text("演练完成：如果正式整理，将会这样放置", exact=True))
        job = fail_scrape(service, FILES[3])
        page.goto("/#/workbench/jobs/" + job)
        explanation = page.get_by_role("region", name="问题说明")
        expect(explanation).to_contain_text("等待刮削已达到设定时限")
        expect(explanation).to_contain_text("资料文件（NFO）")
        expect(explanation).to_contain_text(f"{NAS_MEDIA}/电影")
        expect(explanation.get_by_role("link", name="TMM 数据源设置")).to_be_visible()
        skip = self.button("跳过刮削，继续")
        title = page.get_by_role("heading", name="盗梦空间 (2010)", exact=True)
        title.evaluate("el => el.scrollIntoView({block:'start', behavior:'instant'})")
        expect(skip).to_be_in_viewport(ratio=1)
        expect(explanation).to_be_in_viewport(ratio=1)
        self.shot("12-scrape-failure", skip)

    def settings_and_chat(self, service):
        page = self.page
        service.store.record_model_usage(time.time(), "home", "openai", "openai", MODEL, "chat",
                                         1800, 420, 0, 0, False)
        page.goto("/#/settings")
        nav = page.get_by_role("navigation", name="设置页面")
        expect(nav.get_by_role("link", name="AI 助手")).to_contain_text(MODEL)
        self.shot("13-settings", nav)
        for name, filename, subject in (
                ("媒体库", "14-library-settings", page.get_by_role("region", name="文件流向")),
                ("自动整理", "15-automation", page.get_by_role("switch", name="下载完成后自动整理")),
                ("AI 助手", "16-model-cost", page.get_by_text("累计", exact=True)),
                ("账户与安全", "17-account", self.button("添加访问地址"))):
            nav.get_by_role("link", name=name, exact=True).click()
            expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()
            if name == "媒体库":
                expect(subject.locator("code")).to_have_text(NAS_DOWNLOADS)
                expect(subject.get_by_text(NAS_MEDIA, exact=True)).to_be_visible()
                expect(page.get_by_text("检测到 1 部剧集")).to_be_visible()
                expect(page.get_by_role("combobox", name="Plex 分区 电影")).to_be_enabled()
            self.shot(filename, subject)
            if name == "媒体库":
                page.get_by_text("高级 · 挂载详情", exact=True).click()
                snippet = page.get_by_role("textbox", name="Compose 挂载片段")
                expect(snippet).to_have_value(re.compile(f'target: "{NAS_MEDIA}"'))
                self.check_paths("Compose mounts")
            page.get_by_role("link", name="设置总览").click()
        nav.get_by_role("link", name="下载器", exact=True).click()
        page.get_by_text("高级 · 手动路径映射", exact=True).click()
        self.button("自动检测路径映射").click()
        report = page.get_by_role("group", name="路径映射检测结果")
        expect(report).to_contain_text(f"/downloads/{FILES[0]} → {NAS_DOWNLOADS}/{FILES[0]}")
        self.check_paths("mapping example")
        page.get_by_role("link", name="对话", exact=True).click()
        message = page.get_by_role("textbox", name="消息", exact=True)
        expect(message).to_be_editable()
        message.fill("在哪里可以看到模型花了多少钱？")
        self.button("发送").click()
        reply = page.locator(".chat-reply")
        expect(reply.get_by_text(ANSWER, exact=True)).to_be_visible()
        expect(reply.locator(".chat-steps details")).to_have_js_property("open", False)
        self.shot("18-chat", reply)

    def access(self, origin):
        page = self.page
        page.goto(origin.replace("127.0.0.1", "nas.local"))
        self.shot("19-lan-http", page.get_by_text(re.compile("^当前为 HTTP 连接")))
        response = page.goto(origin.replace("127.0.0.1", "unregistered.localhost"))
        assert response.status == 403
        self.shot("20-host-refused", page.get_by_role("heading", name=re.compile("无法通过 unregistered.localhost")))


def capture(staging, root):
    original_open = OpenerDirector.open

    def only_loopback(client, request, *args, **kwargs):
        if urlsplit(request.full_url).hostname != "127.0.0.1":
            raise AssertionError("Unexpected non-local integration request")
        return original_open(client, request, *args, **kwargs)

    with ExitStack() as stack:
        enter = stack.enter_context
        enter(patch.object(OpenerDirector, "open", only_loopback))
        factory, library, downloads = enter(demo(root))
        with TestCase().assertLogs("mediaagent.app.web_auth", logging.WARNING) as logs:
            service, origin = enter(live_server(service_factory=factory))
        code = startup_code(logs.records)
        playwright = enter(sync_playwright())
        resolver = ("MAP nas.local 127.0.0.1, MAP unregistered.localhost 127.0.0.1, "
                    "EXCLUDE 127.0.0.1, MAP * ~NOTFOUND")
        browser = playwright.chromium.launch(
            channel=os.getenv("MEDIAAGENT_BROWSER_CHANNEL", "chrome"), headless=True,
            args=["--no-proxy-server", "--host-resolver-rules=" + resolver])
        stack.callback(browser.close)
        context = browser.new_context(base_url=origin, locale="zh-CN", viewport={"width": 1440, "height": 900},
                                      reduced_motion="reduce")
        stack.callback(context.close)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.goto("/")
        guide = Guide(page, staging)
        guide.setup(code, library, downloads)
        assert service.config.library == library and service.config.roots["downloads"] == downloads
        guide.review(service)
        guide.settings_and_chat(service)
        guide.access(origin)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output.resolve() if args.output else None
    if destination and destination.is_relative_to(ROOT) and destination != PUBLISHED:
        parser.error("The only checkout destination is docs/images/guide")
    temp_root = Path(tempfile.gettempdir()).resolve()
    if temp_root.is_relative_to(ROOT):
        parser.error("Set TMPDIR to a directory outside the checkout")
    with tempfile.TemporaryDirectory(prefix="guide-nas-", dir=temp_root) as directory:
        root = Path(directory)
        staging = root / "images"
        staging.mkdir()
        capture(staging, root)
        if destination is None:
            destination = Path(tempfile.mkdtemp(prefix="mediaagent-guide-", dir=temp_root))
        destination.mkdir(parents=True, exist_ok=True)
        for png in sorted(staging.glob("*.png")):
            shutil.copyfile(png, destination / png.name)
    print(destination)


if __name__ == "__main__":
    main()
