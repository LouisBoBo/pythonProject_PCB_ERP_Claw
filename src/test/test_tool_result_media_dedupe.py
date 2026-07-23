"""工具结果媒体去重：避免 text 与 images 同图双显；报告内同 URL 只留一张。"""

from __future__ import annotations

import unittest

from api_view.api.chat import drop_images_already_in_markdown_text, serialize_tool_result
from api_view.chart_embed import dedupe_markdown_images


class ToolResultMediaDedupeTests(unittest.TestCase):
    def test_serialize_drops_images_when_markdown_present(self):
        url = "https://mdn.alipayobjects.com/one_clip/afts/img/abc/original"
        md = f"![占比图]({url})"
        out = serialize_tool_result(md)
        self.assertEqual(out["text"], md)
        self.assertEqual(out["images"], [])

    def test_serialize_keeps_images_for_bare_url_text(self):
        url = "https://mdn.alipayobjects.com/one_clip/afts/img/xyz/original"
        out = serialize_tool_result(url)
        self.assertIn(url, out["images"])

    def test_drop_images_keeps_unrelated(self):
        md_url = "https://mdn.alipayobjects.com/a.png"
        other = "https://mdn.alipayobjects.com/b.png"
        out = drop_images_already_in_markdown_text(
            {"text": f"![x]({md_url})", "images": [md_url, other]}
        )
        self.assertEqual(out["images"], [other])

    def test_dedupe_markdown_images_keeps_first(self):
        url = "https://mdn.alipayobjects.com/one_clip/afts/img/dup/original"
        body = (
            "# 报告\n\n"
            f"![物料对比]({url})\n\n"
            "中间说明\n\n"
            f"![物料对比再次]({url})\n\n"
            "结尾\n"
        )
        out = dedupe_markdown_images(body)
        self.assertEqual(out.count(url), 1)
        self.assertIn("中间说明", out)
        self.assertIn("结尾", out)
        self.assertIn("![物料对比](", out)

    def test_dedupe_preserves_different_urls(self):
        a = "https://mdn.alipayobjects.com/a.png"
        b = "https://mdn.alipayobjects.com/b.png"
        body = f"![一]({a})\n\n![二]({b})\n"
        out = dedupe_markdown_images(body)
        self.assertIn(a, out)
        self.assertIn(b, out)


if __name__ == "__main__":
    unittest.main()
