"""Reject login changes in the fully patched LiveContainer build inputs."""
from pathlib import Path
import subprocess
import sys

from tests.support.product_sources import declaration_end


SHELL = "LiveContainerSwiftUI/Views/V3UnifiedShell.swift"
SUPPORT = "SideStoreSupport/SideStore.swift"
HOOKS = "SideStoreSupport/SideStoreHooks.m"

MODELS = ("LiveContainerSwiftUI/Models/V3DiagnosticProviderSequence.swift",
          "LiveContainerSwiftUI/Models/V3SignInReport.swift")

# Settings still separates the destructive buttons visually. Check the original
# network actions and state store independently of that layout.
DECLARATIONS = {
    SHELL: (
        "struct V3PromptSection: View {",
        "final class V3AuthStore: ObservableObject {",
        "struct V3SignInLink: View {",
        "struct V3SignInView: View {",
        "struct V3SignInSteps: View {",
        "enum V3SignInAnisettePresentation {",
        "final class V3SettingsStore: ObservableObject {",
    ),
    SUPPORT: (
        "public func request(operation: String, target: String",
        "private func updateAuthSessionOwnership(operation: String",
    ),
}


def declaration(source, signature):
    if source.count(signature) != 1:
        raise ValueError(f"Expected one sign-in anchor for {signature}")
    start = source.index(signature)
    return source[start:declaration_end(source, start)]


def verify(original, patched):
    for path in MODELS:
        if original[path] != patched[path]:
            raise ValueError(f"Upstream sign-in model changed in {path}")
    for path, signatures in DECLARATIONS.items():
        for signature in signatures:
            if declaration(original[path], signature) != declaration(patched[path], signature):
                raise ValueError(f"Upstream sign-in changed in {path} at {signature}")
    for view in ("struct V3AnisetteView: View {", "struct V3SideSignView: View {"):
        before, after = (declaration(source[SHELL], view) for source in (original, patched))
        for signature in ("private func reload(", "private func remote("):
            if declaration(before, signature) != declaration(after, signature):
                raise ValueError(f"Upstream service settings changed in {view} at {signature}")
    for path, text in patched.items():
        for marker in ("LC_ANISETTE_AUTOSYNC_V1", "LCAnisetteLoginProviderSelection",
                       "LC_ANISETTE_CLIENT_CONFIG_V1", "LCPerformRequestedAnisetteClientMaintenance",
                       "lcResetSavedSigningState", "lcAnisetteMaintenanceOwner"):
            if marker in text:
                raise ValueError(f"Unexpected fork login patch in {path}: {marker}")


if __name__ == "__main__":
    checkout = Path(sys.argv[1])
    paths = (SHELL, SUPPORT, HOOKS, *MODELS)
    original = {path: subprocess.check_output(
        ["git", "-C", str(checkout), "show", f"HEAD:{path}"]).decode("utf-8") for path in paths}
    verify(original, {path: (checkout / path).read_text(encoding="utf-8") for path in paths})
    print("Verified upstream login, prompts, auth state, provider settings and request dispatch.")
