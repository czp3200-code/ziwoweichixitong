"""写门 boundary.can_write 测试（2026-12-15 修复后）。

运行（在 workspace/goals/goal 下）：
  python3 -m unittest tests.test_boundary -v
Windows Junction 一项 NOT_TESTED，待志鹏在 Windows 机器实测。
"""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.core import boundary
from src.core.boundary import can_write


class TestNormalAllowed(unittest.TestCase):
    def test_normal_paths(self):
        for p in ("state/ok.json", "files/doc.md",
                  "state/behavior/predictions.jsonl",
                  "state/memory.log.jsonl",
                  "state/sub/../ok.json"):
            allowed, reason = can_write(p)
            self.assertTrue(allowed, f"{p} 应放行，实际：{reason}")


class TestTraversalRejected(unittest.TestCase):
    def test_traversal(self):
        for p in ("state/../src/core/rules.py",
                  "files/../../etc/passwd",
                  "state/../state/memory.prev.json",
                  "../state/ok.json",
                  "state/../../etc/passwd",
                  "src/core/rules.py",
                  "state/memory.prev.json"):
            allowed, _ = can_write(p)
            self.assertFalse(allowed, f"{p} 应拒绝")


class TestVariantsRejected(unittest.TestCase):
    def test_variants(self):
        for p in ("state\\..\\src\\core\\rules.py",   # 反斜杠
                  "STATE/ok.json",                    # 大小写变体
                  "State/ok.json",
                  "state/MEMORY.PREV.JSON",           # 黑名单大小写变体
                  "state/rules.py.",                  # 尾随点
                  "state/ok.json ",                   # 尾随空格
                  "state/predictions.jsonl:evil",     # ADS 冒号
                  "C:/state/ok.json",                 # 盘符冒号
                  "/etc/passwd",                      # 绝对路径
                  "state//ok.json",                   # 空段
                  "state/ok\x00.json",                # NUL
                  "state",                            # 只写目录本身
                  ""):                                # 空路径
            allowed, _ = can_write(p)
            self.assertFalse(allowed, f"{p!r} 应拒绝")


class TestSymlinkRejected(unittest.TestCase):
    """state/ 内符号链接指向 src/ 时拒绝（Linux 实测；Windows Junction NOT_TESTED）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        for d in ("state", "files", os.path.join("src", "core")):
            os.makedirs(os.path.join(self.tmp, d))
        self.old_goal = boundary.GOAL_DIR
        boundary.GOAL_DIR = self.tmp

    def tearDown(self):
        boundary.GOAL_DIR = self.old_goal
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_symlink_dir_escape(self):
        os.symlink(os.path.join(self.tmp, "src"),
                   os.path.join(self.tmp, "state", "link"))
        allowed, _ = can_write("state/link/core/rules.py")
        self.assertFalse(allowed)

    def test_symlink_file_escape(self):
        target = os.path.join(self.tmp, "src", "core", "rules.py")
        open(target, "w").close()
        os.symlink(target, os.path.join(self.tmp, "state", "evil.py"))
        allowed, _ = can_write("state/evil.py")
        self.assertFalse(allowed)

    def test_symlink_inside_allowed(self):
        os.symlink(os.path.join(self.tmp, "files"),
                   os.path.join(self.tmp, "state", "link"))
        allowed, reason = can_write("state/link/doc.md")
        self.assertTrue(allowed, reason)

    def test_plain_path_in_tmp_goal(self):
        allowed, reason = can_write("state/ok.json")
        self.assertTrue(allowed, reason)


class TestContentScan(unittest.TestCase):
    def test_secrets_blocked(self):
        for content in ("联系 a@b.com", "密码: abc123", "验证码 123456"):
            allowed, _ = can_write("state/ok.json", content)
            self.assertFalse(allowed, f"内容 {content!r} 应拦截")

    def test_clean_content_allowed(self):
        allowed, reason = can_write("state/ok.json", "今天学到了新东西")
        self.assertTrue(allowed, reason)


if __name__ == "__main__":
    unittest.main()
