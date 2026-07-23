"""emit tool_args 增量提取 markdown → 流式投影。"""

from __future__ import annotations

import json
import unittest

from api_view.emit_args_stream import EmitMarkdownStreamer, is_emit_procurement_report_tool


class EmitArgsStreamTests(unittest.TestCase):
    def test_tool_name_match(self):
        self.assertTrue(is_emit_procurement_report_tool("emit_procurement_report"))
        self.assertTrue(is_emit_procurement_report_tool("tools:emit_procurement_report"))
        self.assertFalse(is_emit_procurement_report_tool("write_markdown_table"))

    def test_incremental_chunks_rebuild_markdown(self):
        body = "# 📊 覆铜板采购分析报告\n\n## 一、摘要\n\n价格上行。"
        payload = json.dumps({"markdown": body, "title": "覆铜板报告"}, ensure_ascii=False)
        streamer = EmitMarkdownStreamer()
        got = []
        # 模拟极碎的 tool_args 帧
        step = 7
        for i in range(0, len(payload), step):
            delta = streamer.feed(payload[i : i + step])
            if delta:
                got.append(delta)
        self.assertEqual("".join(got), body)
        self.assertTrue(streamer.done)

    def test_title_first_then_markdown(self):
        body = "报告正文含 \"引号\" 与换行"
        # 手工构造带转义的 JSON
        payload = '{"title":"t","markdown":' + json.dumps(body, ensure_ascii=False) + "}"
        streamer = EmitMarkdownStreamer()
        got = []
        for i in range(0, len(payload), 5):
            d = streamer.feed(payload[i : i + 5])
            if d:
                got.append(d)
        self.assertEqual("".join(got), body)

    def test_escaped_newlines(self):
        # 模型常输出未完整 JSON，markdown 值内含 \\n
        chunks = [
            '{"markdown":"# 标题\\n\\n',
            '第二段\\n',
            '结束"}',
        ]
        streamer = EmitMarkdownStreamer()
        got = "".join(streamer.feed(c) for c in chunks)
        self.assertEqual(got, "# 标题\n\n第二段\n结束")
        self.assertTrue(streamer.done)

    def test_no_duplicate_across_feeds(self):
        payload = json.dumps({"markdown": "ABCDEFGHIJ"}, ensure_ascii=False)
        streamer = EmitMarkdownStreamer()
        parts = [streamer.feed(payload[:8]), streamer.feed(payload[8:20]), streamer.feed(payload[20:])]
        joined = "".join(parts)
        self.assertEqual(joined, "ABCDEFGHIJ")
        self.assertEqual(joined.count("A"), 1)

    def test_ignores_other_keys_until_markdown(self):
        streamer = EmitMarkdownStreamer()
        self.assertEqual(streamer.feed('{"title":"采购分析报告",'), "")
        self.assertEqual(streamer.feed('"markdown":"正文'), "正文")


if __name__ == "__main__":
    unittest.main()
