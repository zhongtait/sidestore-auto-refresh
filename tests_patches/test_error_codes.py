"""Keep the Chinese error guide and offline lookup aligned with the shipped diagnostics."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

from scripts.update_error_codes import GUIDE, LOOKUP, entries, updated_html


ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT.parent / "LiveContainer"
PIN = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"


class ErrorCodeGuideTests(unittest.TestCase):
    def test_offline_copy_and_links(self):
        self.assertEqual(LOOKUP.read_text(encoding="utf-8"), updated_html(),
                         "Run python3 -B scripts/update_error_codes.py")
        for path in (ROOT / "README.zh-CN.md", ROOT / "docs/README.md", ROOT / "docs/USER_GUIDE.zh-CN.md"):
            text = path.read_text(encoding="utf-8")
            for target in (GUIDE, LOOKUP):
                self.assertIn(f"({target.relative_to(path.parent)})", text)
        text = GUIDE.read_text(encoding="utf-8")
        anchors = {heading.lower().replace(" ", "-") for heading in re.findall(r"^#+ (.+)$", text, re.M)}
        self.assertTrue(set(re.findall(r"\]\(#([^)]+)\)", text)) <= anchors)
        for row in entries():
            self.assertRegex(row[2], "[一-龥]", row)

    @unittest.skipUnless(shutil.which("node"), "Node.js unavailable")
    def test_lookup(self):
        html = LOOKUP.read_text(encoding="utf-8")
        data = html.split('id="entries">', 1)[1].split("</script>", 1)[0]
        logic = html.split("const byCode =", 1)[1].split("const get =", 1)[0]
        program = "const rows = " + data + ";\nconst byCode =" + logic + r"""
            const assert = require("node:assert/strict");
            for (const row of rows) {
                const result = lookup(row[1]);
                assert.equal(result.length, 1, row[1]);
                if (row[0] === examples) assert.equal(result[0].summary, row[2]);
                else assert.deepEqual(result[0].rows, [row]);
            }
            const auth = lookup("Error ID: ss-auth-c11-s03-t01-a00")[0];
            assert.deepEqual(auth.rows.map(row => row[1]), ["AUTH","C11","S03","T01","A00"]);
            assert.match(auth.summary, /服务器报错/);
            assert.equal(lookup("D041")[0].rows[0][1], "SS-AUTH-D041");
            assert.equal(lookup("visible_error_id=SS-CMD-D004 diagnostic_code=SS-NET-C01-F19").length, 2);
            assert.equal(lookup("SS-INSTALL-C11-V01")[0].rows.at(-1)[1], "V01");
            assert.equal(lookup("SS-PROV-C11-S06-T01-P01-A00")[0].rows.at(-2)[1], "P01");
            assert.equal(lookup("SS-LAUNCH-C04-L20")[0].rows.at(-1)[1], "L20");
            assert.equal(lookup("SS-PAIR-C11-F99")[0].rows.at(-1)[0], "未知字段");
            for (const code of ["SS-AUTH-D096","SS-AUTH-C11-T01-S03","SS-AUTH-C11-V02",
                                "SS-NET-C11-F19-F20","SS-PROV-C11-P01","SS-NONE-C11"])
                assert.ok(lookup(code)[0].warning, code);
            assert.ok(lookup("配对").length);
            assert.match(lookup("SS-NET-C01-F19")[0].summary, /Wi-Fi/);
            assert.match(lookup("native_code=-45061")[0].rows[0][2], /ADI/);
            assert.match(lookup("case=incorrectVerificationCode")[0].rows[0][2], /验证码/);
            assert.match(lookup("refresh_failure_kind=noVPN")[0].rows[0][2], /VPN/);
            assert.equal(lookup("typed_error=sideSignServerReportedError")[0].rows[0][1], "T01");
            assert.ok(lookup("0xE8008024").some(block => block.rows.some(row => row[1] === "V01")));
            assert.equal(lookup("<img src=x>").length, 0);
        """
        subprocess.run(["node"], input=program, text=True, check=True)

    @unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
    def test_all_source_identifiers_and_token_mappings(self):
        support = subprocess.check_output(["git", "-C", str(OWNER), "show",
                                           PIN + ":SideStoreSupport/SideStore.swift"]).decode()
        literals = subprocess.check_output([
            "git", "-C", str(OWNER), "grep", "-h", "-o", "-E", "SS-[A-Z][A-Z0-9_-]+", PIN, "--",
            "LiveContainerSwiftUI/*.swift", "SideStoreSupport/*.swift", "TweakLoader/*.m", "MultitaskSupport/*.m"
        ]).decode().splitlines()
        rows = {row[1]: row for row in entries()}
        fixed = {code for code, row in rows.items() if code.startswith("SS-") and row[0] != "组合码读法"}
        self.assertEqual(fixed, {code for code in literals if not re.search(r"-C\d{2}", code)})
        self.assertTrue(set(literals) <= rows.keys())
        tokens = support.split("public var diagnosticCode: String {", 1)[1].split("// These diagnostic APIs", 1)[0]
        expected = {token: name for name, token in re.findall(
            r'case \.?"?(\w+)"?: return "([A-Z]+\d*)"', tokens)}
        for names, token in re.findall(r'case ("\w+"(?:, "\w+")*): kindToken = "(A\d+)"', support):
            expected[token] = names.replace('"', '').replace(', ', ' / ')
        actual = {code: row[3] for code, row in rows.items()
                  if len(row) == 4 and not code.startswith("SS-")}
        self.assertEqual(expected.items() - actual.items(), set(), "Undocumented source mappings")
        self.assertEqual(actual.items() - expected.items(), set(), "Stale documented mappings")
        self.assertEqual(set(re.findall(r'parts.append\("([A-Z]\d\d)"\)', tokens)),
                         {code for code in rows if re.fullmatch(r"[VP]\d\d", code)})
        for field, group in (("provider_code", "开发者服务返回值"), ("refresh_failure_kind", "刷新失败分类")):
            choices = support.split(f'case "{field}":', 1)[1].split(".contains(text)", 1)[0]
            self.assertEqual(set(re.findall(r'"([.\w]+)"', choices)), {k for k,v in rows.items() if v[0] == group})
        for fields, group in ((["refreshSelectionPreconditions", "refreshLocalPreconditions"], "刷新前置条件"),
                              (["appleProfileOriginKinds"], "描述文件来源检查"),
                              (["preservationConflictKinds"], "描述文件授权冲突")):
            values = {v for key in fields for v in re.findall(
                r'"(\w+)"', support.split(f"static let {key}:", 1)[1].splitlines()[0])}
            self.assertEqual(values, {k for k,v in rows.items() if v[0] == group})

        native = support.split("let labels: [Int32: String] = [", 1)[1].split("]", 1)[0]
        self.assertEqual(set(re.findall(r"(-\d+):", native)) | {"-6"},
                         {k for k, v in rows.items() if v[0] == "设备认证数字错误"})
        cases = support.split("public static let cases: [String: Set<String>] = [", 1)[1].split(
            "public static let providerCodes:", 1)[0]
        for group in re.findall(r': \[([^\]]+)\]', cases):
            self.assertTrue(set(re.findall(r'"(\w+)"', group)) <= rows.keys(), group)
