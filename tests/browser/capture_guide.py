"""Photograph the illustrated guide. Run as a module from the repository root.

After WebUI changes and before each release:
    PYTHONPATH=src:tests python -m browser.capture_guide --output docs/images/guide
    PYTHONPATH=src:tests python -m browser.capture_guide --language en --output docs/images/guide-en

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

from . import guide_demo as sample
from .guide_demo import MODEL, MODEL_URL, NAS_DOWNLOADS, NAS_MEDIA, demo, fail_scrape, seed_reviews
from .live_server import live_server, startup_code

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS))
from mount_fakes import fake_mounts

ROOT = TESTS.parent
PUBLISHED = ROOT / "docs/images/guide"


class Guide:
    def __init__(self, page, directory, language):
        self.page = page
        self.directory = directory
        self.language = language

    def label(self, zh, en):
        return en if self.language == "en" else zh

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
        label = self.label
        page.get_by_label(label("用户名", "Username"), exact=True).fill(label("家庭管理员", "HomeAdmin"))
        page.locator('input[name="password"]').fill("guide-admin-password")
        page.get_by_label(label("确认密码", "Confirm password"), exact=True).fill("guide-admin-password")
        setup_code = page.get_by_label(label("一次性设置码", "One-time setup code"))
        setup_code.fill("••••-••••")
        self.shot("01-admin", setup_code)
        setup_code.fill(code)
        self.button(label("创建管理员", "Create administrator")).click()

        form = page.get_by_role("form", name=label("对话模型", "Chat model"))
        form.get_by_label(label("服务地址", "Service URL")).fill(MODEL_URL)
        form.get_by_label(label("API 密钥", "API key")).fill("guide-model-key")
        form.get_by_label(label("模型名称", "Model name")).fill(MODEL)
        self.shot("02-model", self.button(label("测试并使用", "Test and use")))
        self.button(label("测试并使用", "Test and use")).click()
        expect(page.locator(".guide-steps li").first).to_contain_text(label("已就绪", "Ready"))
        self.button(label("下一步", "Next")).click()

        self.button(label("选择文件夹", "Choose folder")).click()
        dialog = page.get_by_role("dialog", name=label("选择文件夹", "Choose folder"))
        expect(dialog.get_by_role("button", name=NAS_DOWNLOADS)).to_be_visible()
        dialog.get_by_role("button", name=NAS_MEDIA).click()
        dialog.get_by_role("button", name=label("电影", "Movies")).click()
        dialog.get_by_role("button", name=label("已有电影 (2018)", "Example Movie (2018)")).click()
        expect(dialog.get_by_text(label("已有电影.mkv", "Example Movie.mkv"), exact=True)).to_be_visible()
        self.check_paths("folder preview")
        dialog.get_by_role("button", name=NAS_MEDIA, exact=True).click()
        dialog.get_by_role("button", name=label("选择此文件夹", "Use this folder")).click()
        form = page.get_by_role("form", name=label("媒体库", "Library"))
        expect(form.get_by_text(NAS_MEDIA, exact=True)).to_be_visible()
        expect(form.get_by_text(label("检测到 1 部电影", "Found 1 movie"))).to_be_visible()
        expect(form.get_by_text(label("检测到 1 部剧集", "Found 1 TV series"))).to_be_visible()
        self.shot("03-library", form.get_by_role("textbox", name=label("名称 剧集", "Name TV")), center=True)
        mode = form.get_by_role("group", name=label("整理方式", "Organization method"))
        mounts = [{"path": str(path), "id": str(n), "filesystem": "ext4"}
                  for n, path in enumerate((downloads, library), 1)]
        with fake_mounts(mounts):
            mode.get_by_role("radio", name=re.compile(label("^硬链接", "^Hard link"))).check()
            expect(form.locator(".link-result")).to_contain_text("✗")
            layout = form.locator("details").filter(has_text=label("共享上级文件夹的设置示例", "Shared parent folder example"))
            layout.get_by_text(label("技术详情", "Technical details"), exact=True).click()
            expect(form.locator(".link-result")).to_contain_text(label(f"{NAS_DOWNLOADS} 与 {NAS_MEDIA}", f"{NAS_DOWNLOADS} and {NAS_MEDIA}"))
            self.shot("04-separate-mounts", form.locator(".link-result"), center=True)
        mode.get_by_role("radio", name=re.compile(label("^软链接", "^Symbolic link"))).check()
        self.button(label("保存并检查", "Save and check")).click()
        expect(form.get_by_text(label("媒体库已保存，可以写入。", "Library saved and writable."))).to_be_visible()
        self.button(label("下一步", "Next")).click()

        row = page.get_by_role("button", name=re.compile("^qBittorrent"))
        expect(row).to_contain_text(label("需要登录", "Sign-in required"))
        row.click()
        form = page.get_by_role("form", name=label("qBittorrent 连接设置", "qBittorrent connection settings"))
        self.button(label("测试并保存", "Test and save")).evaluate("el => el.scrollIntoView({block:'end', behavior:'instant'})")
        expect(self.button(label("让 AI 帮我设置", "Get setup help"))).to_be_in_viewport()
        self.shot("05-downloader-login", form.get_by_label(label("密码", "Password"), exact=True))
        form.get_by_label(label("用户名", "Username")).fill("operator")
        form.get_by_label(label("密码", "Password"), exact=True).fill("first-password")
        self.button(label("测试并保存", "Test and save")).click()
        expect(row).to_contain_text(label("已连接", "Connected"))
        folders = page.locator(label('[aria-label="下载文件夹"]', '[aria-label="Download folders"]'))
        expect(folders).to_contain_text(label("qBittorrent 把文件下载到 /downloads", "qBittorrent downloads to /downloads"))
        expect(folders).to_contain_text(NAS_DOWNLOADS)
        expect(self.button(label("设为下载目录", "Use as download folder"))).to_be_enabled()
        self.shot("06-download-paths", page.get_by_role("listitem").filter(has=row), center=True)
        self.button(label("设为下载目录", "Use as download folder")).click()
        expect(folders).to_contain_text(label("已是下载目录", "Already a download folder"))
        self.button(label("继续", "Continue")).click()
        practice = page.get_by_role("radio", name=label("只看效果", "Preview only"))
        practice.check()
        expect(page.get_by_text(label("请在「设置 → 媒体库」核对每个文件夹对应的 Plex 分区。",
                                      "Check the Plex section for each folder in Settings → Libraries."), exact=True)).to_be_visible()
        self.shot("07-approval-mode", practice)
        self.button(label("保存并完成", "Save and finish")).click()
        expect(page.get_by_role("heading", name=label("首页", "Home"), exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name=label("最近完成", "Recently completed"), exact=True)).to_be_visible()
        self.check_paths("saved storage")

    def review(self, service):
        page = self.page
        label = self.label
        seed_reviews(service)
        page.goto("/#/workbench/pending")
        tasks = page.get_by_role("group", name=label("整理任务", "Organization tasks"))
        movie = tasks.get_by_role("article").filter(has_text=label("沙丘", "Dune"))
        expect(movie.get_by_role("button", name=label("修正识别", "Correct match"))).to_be_visible()
        self.shot("08-pending", tasks, center=True)
        movie.get_by_role("link", name=label("查看完整任务", "View full task")).click()
        table = page.get_by_role("table", name=label("文件清单", "Files"))
        correct = table.get_by_role("button", name=label("修正识别", "Correct match"))
        expect(correct).to_be_visible()
        table.evaluate("el => el.scrollIntoView({block:'end', behavior:'instant'})")
        self.shot("09-recognition", correct)
        correct.click()
        page.get_by_label(label("搜索片名", "Search by title")).fill(label("沙丘", "Dune"))
        self.button(label("搜索", "Search")).click()
        results = page.get_by_role("group", name=label("搜索结果", "Search results"))
        expect(results.get_by_role("radio")).to_have_count(4)
        results.get_by_role("radio", name=re.compile("2021")).click()
        expect(page.get_by_role("dialog")).to_contain_text(label("电影/沙丘 (2021)/沙丘 (2021).mkv", "Movies/Dune (2021)/Dune (2021).mkv"))
        expect(self.button(label("保存识别结果", "Save matches"))).to_be_enabled()
        self.shot("10-movie-search", results, center=True)
        self.button(label("保存识别结果", "Save matches")).click()
        expect(self.button(label("按此方案正式整理", "Apply this plan"))).to_be_visible()
        expect(page.get_by_text(label("放入 电影", "Library · Movies"), exact=True)).to_be_visible()
        self.shot("11-approved", page.get_by_text(label("演练完成：如果正式整理，将会这样放置", "Dry run complete. Here is where the files would go."), exact=True))
        job = fail_scrape(service, sample.FILES[3])
        page.goto("/#/workbench/jobs/" + job)
        explanation = page.get_by_role("region", name=label("问题说明", "Issue details"))
        expect(explanation).to_contain_text(label("等待刮削已达到设定时限", "The wait for metadata reached the time limit"))
        expect(explanation).to_contain_text(label("资料文件（NFO）", "NFO files"))
        expect(explanation).to_contain_text(f"{NAS_MEDIA}/{sample.MOVIE_FOLDER}")
        expect(explanation.get_by_role("link", name=label("TMM 数据源设置", "TMM data sources"))).to_be_visible()
        skip = self.button(label("跳过刮削，继续", "Skip scraping and continue"))
        title = page.get_by_role("heading", name=label("盗梦空间 (2010)", "Inception (2010)"), exact=True)
        title.evaluate("el => el.scrollIntoView({block:'start', behavior:'instant'})")
        expect(skip).to_be_in_viewport(ratio=1)
        expect(explanation).to_be_in_viewport(ratio=1)
        self.shot("12-scrape-failure", skip)

    def settings_and_chat(self, service):
        page = self.page
        label = self.label
        service.store.record_model_usage(time.time(), "home", "openai", "openai", MODEL, "chat",
                                         1800, 420, 0, 0, False)
        page.goto("/#/settings")
        nav = page.get_by_role("navigation", name=label("设置页面", "Settings pages"))
        expect(nav.get_by_role("link", name=label("AI 助手", "AI assistant"))).to_contain_text(MODEL)
        self.shot("13-settings", nav)
        for name, filename, subject in (
                (label("媒体库", "Libraries"), "14-library-settings", page.get_by_role("region", name=label("文件流向", "File flow"))),
                (label("自动整理", "Automation"), "15-automation", page.get_by_role("switch", name=label("下载完成后自动整理", "Organize completed downloads automatically"))),
                (label("AI 助手", "AI assistant"), "16-model-cost", page.get_by_text(label("累计", "Total"), exact=True)),
                (label("账户与安全", "Account and security"), "17-account", self.button(label("添加访问地址", "Add host")))):
            nav.get_by_role("link", name=name, exact=True).click()
            expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()
            if filename == "14-library-settings":
                expect(subject.locator("code")).to_have_text(NAS_DOWNLOADS)
                expect(subject.get_by_text(NAS_MEDIA, exact=True)).to_be_visible()
                expect(page.get_by_text(label("检测到 1 部剧集", "Found 1 TV series"))).to_be_visible()
                expect(page.get_by_role("combobox", name=label("Plex 分区 电影", "Plex section Movies"))).to_be_enabled()
            self.shot(filename, subject)
            if filename == "14-library-settings":
                page.get_by_text(label("高级 · 挂载详情", "Advanced · Mount details"), exact=True).click()
                snippet = page.get_by_role("textbox", name=label("Compose 挂载片段", "Compose mount snippet"))
                expect(snippet).to_have_value(re.compile(f'target: "{NAS_MEDIA}"'))
                self.check_paths("Compose mounts")
            page.get_by_role("link", name=label("设置总览", "Settings overview")).click()
        nav.get_by_role("link", name=label("下载器", "Downloaders"), exact=True).click()
        page.get_by_text(label("高级 · 手动路径映射", "Advanced · Manual path mappings"), exact=True).click()
        self.button(label("自动检测路径映射", "Detect path mappings")).click()
        report = page.get_by_role("group", name=label("路径映射检测结果", "Path mapping results"))
        expect(report).to_contain_text(f"/downloads/{sample.FILES[0]} → {NAS_DOWNLOADS}/{sample.FILES[0]}")
        self.check_paths("mapping example")
        page.get_by_role("link", name=label("对话", "Chat"), exact=True).click()
        message = page.get_by_role("textbox", name=label("消息", "Message"), exact=True)
        expect(message).to_be_editable()
        message.fill(label("在哪里可以看到模型花了多少钱？", "Where can I see how much the model has cost?"))
        self.button(label("发送", "Send")).click()
        reply = page.locator(".chat-reply")
        expect(reply.get_by_text(sample.ANSWER, exact=True)).to_be_visible()
        expect(reply.locator(".chat-steps details")).to_have_js_property("open", False)
        self.shot("18-chat", reply)

    def access(self, origin):
        page = self.page
        label = self.label
        page.goto(origin.replace("127.0.0.1", "nas.local"))
        self.shot("19-lan-http", page.get_by_text(re.compile(label("^当前为 HTTP 连接", "^This connection uses HTTP"))))
        response = page.goto(origin.replace("127.0.0.1", "unregistered.localhost"))
        assert response.status == 403
        self.shot("20-host-refused", page.get_by_role("heading", name=re.compile(label("无法通过 unregistered.localhost", "Cannot access MediaAgent at unregistered.localhost"))))


def capture(staging, root, language):
    original_open = OpenerDirector.open

    def only_loopback(client, request, *args, **kwargs):
        if urlsplit(request.full_url).hostname != "127.0.0.1":
            raise AssertionError("Unexpected non-local integration request")
        return original_open(client, request, *args, **kwargs)

    with ExitStack() as stack:
        enter = stack.enter_context
        enter(patch.object(OpenerDirector, "open", only_loopback))
        factory, library, downloads = enter(demo(root, language))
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
        context = browser.new_context(base_url=origin, locale="en-US" if language == "en" else "zh-CN",
                                      viewport={"width": 1440, "height": 900},
                                      reduced_motion="reduce")
        stack.callback(context.close)
        page = context.new_page()
        page.set_default_timeout(8000)
        page.goto("/")
        guide = Guide(page, staging, language)
        guide.setup(code, library, downloads)
        assert service.config.library == library and service.config.roots["downloads"] == downloads
        guide.review(service)
        guide.settings_and_chat(service)
        guide.access(origin)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    destination = args.output.resolve() if args.output else None
    published = PUBLISHED if args.language == "zh" else PUBLISHED.with_name("guide-en")
    if destination and destination.is_relative_to(ROOT) and destination != published:
        parser.error(f"The only checkout destination is {published.relative_to(ROOT)}")
    temp_root = Path(tempfile.gettempdir()).resolve()
    if temp_root.is_relative_to(ROOT):
        parser.error("Set TMPDIR to a directory outside the checkout")
    with tempfile.TemporaryDirectory(prefix="guide-nas-", dir=temp_root) as directory:
        root = Path(directory)
        staging = root / "images"
        staging.mkdir()
        capture(staging, root, args.language)
        if destination is None:
            destination = Path(tempfile.mkdtemp(prefix="mediaagent-guide-", dir=temp_root))
        destination.mkdir(parents=True, exist_ok=True)
        for png in sorted(staging.glob("*.png")):
            shutil.copyfile(png, destination / png.name)
    print(destination)


if __name__ == "__main__":
    main()
