"""Run the inactive fork login provider selection and submission code without Apple IO."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts import patch_anisette_autosync as patch
from tests.support.product_sources import declaration_end


OWNER = Path(__file__).resolve().parents[2] / "LiveContainer"
PIN = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"
MODEL = "LiveContainerSwiftUI/Models/V3DiagnosticProviderSequence.swift"


def pinned(path):
    return subprocess.check_output([
        "git", "-C", str(OWNER), "show", f"{PIN}:{path}",
    ], text=True)


def declaration(source, signature):
    start = source.index(signature)
    return source[start:declaration_end(source, start)]


@unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
class LoginProviderSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = pinned(str(patch.V3_SHELL_REL))
        cls.model = pinned(MODEL)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.shell_file = self.root / patch.V3_SHELL_REL
        self.shell_file.parent.mkdir(parents=True)
        self.shell_file.write_text(self.original, encoding="utf-8")

    def patched_shell(self):
        self.assertTrue(patch.patch_repository(self.root))
        return self.shell_file.read_text(encoding="utf-8")

    def test_selection_patch_applies_to_pinned_shell_and_is_idempotent(self):
        shell = self.patched_shell()
        self.assertIn("enum LCAnisetteLoginProviderSelection", shell)
        self.assertIn("lcReconcileDiagnosticProviders(", shell)
        self.assertIn("lcDiagnosticSubmitBlocked", shell)
        self.assertFalse(patch.patch_repository(self.root))
        self.assertEqual(shell, self.shell_file.read_text(encoding="utf-8"))
        if shutil.which("swiftc"):
            subprocess.run([
                "swiftc", "-frontend", "-parse", str(self.shell_file),
            ], check=True, timeout=60, capture_output=True, text=True)

    def test_prompt_lifecycle_reconciles_capabilities_and_blocks_an_empty_submit(self):
        shell = self.patched_shell()
        prompt = declaration(shell, "struct V3PromptSection: View {")
        # Only explicitly enabling diagnostics initializes an empty sequence.
        # Later capability changes cannot select a different provider silently.
        enabled_observer = declaration(prompt, ".onChange(of: diagnosticSequenceEnabled")
        self.assertIn("lcReconcileDiagnosticProviders(initializeWhenEmpty: true)", enabled_observer)
        capability_observer = declaration(prompt, ".onChange(of: offeredDiagnosticProviders?.encoded")
        self.assertIn("lcReconcileDiagnosticProviders()", capability_observer)
        self.assertNotIn("initializeWhenEmpty: true", capability_observer)
        submit_button = prompt[prompt.index('Button("Submit")'): ]
        disabled = submit_button[:submit_button.index("//")]
        self.assertIn("lcDiagnosticSubmitBlocked", disabled)
        submit = declaration(prompt, "private func submit(choice: String)")
        self.assertIn("lcProviderSelectionError = true", submit)
        summary = declaration(prompt, "private var providerSelectionSummary:")
        for copy in ("Sign-in sequence: ", "登录尝试顺序：", "登入嘗試順序："):
            self.assertIn(copy, summary)
        self.assertIn("plan.providers.map", summary)
        self.assertIn("Text(verbatim: summary)", prompt)
        self.assertNotIn("V3LocalizedText(summary)", prompt)

    def test_changed_submit_anchor_does_not_leave_a_partial_patch(self):
        changed = self.original.replace(
            patch.LOGIN_SUBMIT_OLD,
            patch.LOGIN_SUBMIT_OLD.replace("else { return }", "else { return /* drift */ }"),
        )
        self.assertNotEqual(changed, self.original)
        self.shell_file.write_text(changed, encoding="utf-8")
        with self.assertRaises(ValueError):
            patch.patch_repository(self.root)
        self.assertEqual(changed, self.shell_file.read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_fresh_install_capability_changes_and_submit_payloads(self):
        shell = self.patched_shell()
        prompt = declaration(shell, "struct V3PromptSection: View {")
        source = "\n".join([
            "import Foundation",
            declaration(self.model, "enum V3DiagnosticProvider:"),
            declaration(self.model, "struct V3DiagnosticProviderPlan:"),
            declaration(shell, "enum LCAnisetteLoginProviderSelection"),
            HARNESS.replace("__PRODUCTION_METHODS__", "\n".join(
                declaration(prompt, signature) for signature in (
                    "private var lcDiagnosticSubmitBlocked:",
                    "private func lcReconcileDiagnosticProviders(",
                    "private func submit(choice: String)",
                )
            )),
        ])
        source_file = self.root / "provider-selection.swift"
        source_file.write_text(source, encoding="utf-8")
        binary = self.root / "provider-selection"
        built = subprocess.run([
            "swiftc", "-parse-as-library", "-module-cache-path",
            str(self.root / "module-cache"), str(source_file), "-o", str(binary),
        ], capture_output=True, text=True, timeout=90)
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=15)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn("provider selection scenarios passed", ran.stdout)


HARNESS = r'''
final class ProviderPromptHarness {
    var fields = ["sentinel": "fixture"]
    var diagnosticProviderOrder: [String] = []
    var diagnosticSequenceEnabled = false
    var offeredDiagnosticProviders: V3DiagnosticProviderPlan?
    var usesRemoteMacAnisetteForSubmit = true
    var lcProviderSelectionError = false
    var answers: [[String: String]] = []
    var selectedDiagnosticProviders: V3DiagnosticProviderPlan? {
        offeredDiagnosticProviders?.selecting(diagnosticProviderOrder)
    }
    private func respond(_ answer: [String: String]) { answers.append(answer) }
    __PRODUCTION_METHODS__
    var submitBlocked: Bool { lcDiagnosticSubmitBlocked }
    func reconcile(initializeWhenEmpty: Bool = false) {
        lcReconcileDiagnosticProviders(initializeWhenEmpty: initializeWhenEmpty)
    }
    func submitOnce() { submit(choice: "") }
}

@main struct ProviderSelectionHarness {
    static func main() {
        let all = V3DiagnosticProviderPlan(["remoteMac", "onDevice", "remoteServer"])!
        let fresh = V3DiagnosticProviderPlan(["remoteMac", "onDevice"])!
        func reconcile(_ order: [String], _ offered: V3DiagnosticProviderPlan?,
                       initializeWhenEmpty: Bool = false) -> [String] {
            LCAnisetteLoginProviderSelection.reconciled(order, offered: offered,
                initializeWhenEmpty: initializeWhenEmpty)
        }

        // Explicit initialization uses only advertised choices. A fresh install
        // need not offer a server. Passive capability updates never refill it.
        precondition(reconcile([], all).isEmpty)
        precondition(reconcile([], fresh).isEmpty)
        precondition(reconcile([], all, initializeWhenEmpty: true)
            == ["remoteMac", "onDevice", "remoteServer"])
        precondition(reconcile([], fresh, initializeWhenEmpty: true) == ["remoteMac", "onDevice"])
        precondition(reconcile([], nil).isEmpty)
        precondition(reconcile([], nil, initializeWhenEmpty: true).isEmpty)
        precondition(reconcile(["remoteServer"], nil).isEmpty)
        precondition(reconcile(["remoteServer"], all) == ["remoteServer"])
        precondition(reconcile(["remoteServer"], all, initializeWhenEmpty: true) == ["remoteServer"])
        precondition(reconcile(["onDevice", "remoteMac"], all) == ["onDevice", "remoteMac"])
        precondition(reconcile(["remoteServer", "onDevice"], fresh) == ["onDevice"])
        precondition(reconcile(["remoteServer"], fresh).isEmpty)
        precondition(reconcile(["unadvertised"], fresh).isEmpty)
        precondition(reconcile(["unadvertised"], fresh, initializeWhenEmpty: true)
            == ["remoteMac", "onDevice"])
        precondition(reconcile(["onDevice", "onDevice", "remoteMac"], fresh)
            == ["onDevice", "remoteMac"])

        let chooser = ProviderPromptHarness()
        chooser.offeredDiagnosticProviders = fresh
        chooser.diagnosticSequenceEnabled = true
        precondition(chooser.submitBlocked)
        chooser.reconcile(initializeWhenEmpty: true)
        precondition(chooser.diagnosticProviderOrder == ["remoteMac", "onDevice"])
        precondition(!chooser.submitBlocked)
        chooser.diagnosticProviderOrder = ["remoteServer", "onDevice"]
        chooser.reconcile()
        precondition(chooser.diagnosticProviderOrder == ["onDevice"])
        chooser.offeredDiagnosticProviders = nil
        chooser.reconcile()
        precondition(chooser.diagnosticProviderOrder.isEmpty)
        precondition(chooser.diagnosticSequenceEnabled)
        precondition(chooser.submitBlocked)
        chooser.submitOnce()
        precondition(chooser.answers.isEmpty)
        precondition(chooser.lcProviderSelectionError)

        // Losing the only selected provider must block the user's explicit
        // sequence, even when other providers remain available. Only a new
        // deliberate initialization may offer those as selected choices.
        let lostServer = ProviderPromptHarness()
        lostServer.offeredDiagnosticProviders = all
        lostServer.diagnosticSequenceEnabled = true
        lostServer.diagnosticProviderOrder = ["remoteServer"]
        lostServer.offeredDiagnosticProviders = fresh
        lostServer.reconcile()
        precondition(lostServer.diagnosticProviderOrder.isEmpty)
        precondition(lostServer.diagnosticSequenceEnabled)
        precondition(lostServer.submitBlocked)
        lostServer.submitOnce()
        precondition(lostServer.answers.isEmpty)
        precondition(lostServer.lcProviderSelectionError)
        lostServer.reconcile()
        precondition(lostServer.diagnosticProviderOrder.isEmpty)
        precondition(lostServer.submitBlocked)
        lostServer.reconcile(initializeWhenEmpty: true)
        precondition(lostServer.diagnosticProviderOrder == ["remoteMac", "onDevice"])
        precondition(!lostServer.submitBlocked)

        // Bypass button disabling to exercise the actual tap handler. Invalid
        // diagnostic state must report the problem and never replay normal IO.
        for selection in [[], ["unadvertised"], ["remoteMac", "remoteMac"]] as [[String]] {
            let invalid = ProviderPromptHarness()
            invalid.offeredDiagnosticProviders = all
            invalid.diagnosticSequenceEnabled = true
            invalid.diagnosticProviderOrder = selection
            precondition(invalid.submitBlocked)
            invalid.submitOnce()
            precondition(invalid.answers.isEmpty)
            precondition(invalid.lcProviderSelectionError)
        }

        let server = ProviderPromptHarness()
        server.offeredDiagnosticProviders = all
        server.diagnosticSequenceEnabled = true
        server.diagnosticProviderOrder = ["remoteServer"]
        precondition(!server.submitBlocked)
        server.submitOnce()
        precondition(server.answers.count == 1)
        let answer = server.answers[0]
        precondition(answer["diagnosticProviderSequence"] == V3DiagnosticProviderPlan.capability)
        precondition(answer["diagnosticProviderOrder"] == "remoteServer")
        precondition(answer["anisetteProvider"] == nil)
        precondition(answer["sentinel"] == "fixture")

        let normal = ProviderPromptHarness()
        normal.submitOnce()
        precondition(normal.answers.count == 1)
        precondition(normal.answers[0]["anisetteProvider"] == "remoteMac")
        precondition(normal.answers[0]["diagnosticProviderSequence"] == nil)
        precondition(normal.answers[0]["diagnosticProviderOrder"] == nil)
        print("provider selection scenarios passed")
    }
}
'''


if __name__ == "__main__":
    unittest.main()
