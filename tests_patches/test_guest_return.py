"""Check the same return-button policy compiled for the two guest presentation modes."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

UI = Path(__file__).resolve().parents[1] / "scripts/ui"
STYLE = (UI / "GuestReturnStyle.m").read_text(encoding="utf-8")


class GuestReturnTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("clang"), "Clang unavailable")
    def test_idle_modes_rotation_gestures_and_safe_geometry(self):
        policy = STYLE[STYLE.index("typedef enum"):STYLE.index("// End pure policy.")]
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "policy.c"
            binary = source.with_suffix("")
            source.write_text('#include <math.h>\n#include <assert.h>\n' + policy + r'''
int main(void) {
    assert(LCPillIdle(0, 0, 0) == LCPillTab);
    assert(LCPillIdle(0, 1, 0) == LCPillInvisible);
    for (int wide = 0; wide <= 1; ++wide) {
        assert(LCPillIdle(1, wide, 0) == LCPillOpen);
        assert(LCPillIdle(2, wide, 0) == LCPillTab);
        assert(LCPillIdle(3, wide, 0) == LCPillInvisible);
        for (int mode = 0; mode <= 3; ++mode) assert(LCPillIdle(mode, wide, 1) == LCPillOpen);
    }
    assert(LCPillDelay(0, 0) == 3 && LCPillDelay(-1, 0) == 3);
    assert(LCPillDelay(5, 0) == 5 && LCPillDelay(10, 0) == 10);
    assert(LCPillDelay(10, 1) == 1.5 && LCPillDelay(0, 1) == 1.5);
    for (int left = 0; left <= 1; ++left) {
        double sign = left ? 1 : -1;
        assert(LCPillInward(sign * 20, 3, left));
        assert(!LCPillInward(-sign * 80, 0, left));
        assert(!LCPillInward(sign * 17, 0, left));
        assert(!LCPillInward(sign * 25, 40, left));
    }
    double sizes[] = {44, 68, 86};
    double positions[] = {-0.5, 0, 0.3, 0.5, 1, 2, NAN};
    for (int i = 0; i < 3; i++) for (int j = 0; j < 7; j++) {
        double size = sizes[i];
        for (double width = size; width <= 1024; width += 13) {
            double center = LCPillCenter(47, width, size, positions[j]);
            assert(center - size / 2 >= 47 && center + size / 2 <= 47 + width);
        }
    }
    assert(LCPillCenter(0, 44, 44, 1) == 22);
    assert(LCPillCenter(0, 390, 68, 1) == 348);
    return 0;
}
''', encoding="utf-8")
            subprocess.run(["clang", "-Wall", "-Werror", str(source), "-lm", "-o", str(binary)], check=True, timeout=30)
            subprocess.run([str(binary)], check=True, timeout=10)

    def test_settings_and_controls_have_matching_preferences(self):
        settings = (UI / "GuestReturnSettings.swift").read_text(encoding="utf-8")
        for suffix in ("Mode", "Style", "Opacity", "Delay", "FreePosition", "ForgetPosition", "NoHaptics"):
            key = f'"LCGuestReturn{suffix}"'
            self.assertIn(f'@AppStorage({key}, store: UserDefaults.lcShared())', settings)
            self.assertIn("@" + key, STYLE)
        for key in ("LCReturnControlPosition", "LCDirectReturnControlPosition", "Portrait", "Landscape"):
            self.assertIn(f'"{key}"', settings)
            self.assertIn(f'@"{key}"', STYLE)
        self.assertIn("@\"返回\"", STYLE)
        self.assertLess(STYLE.index("addSubview:self.glass"), STYLE.index("addSubview:self.arrow"))
        self.assertLess(STYLE.index("addSubview:self.glass"), STYLE.index("addSubview:self.title"))

    def test_revealing_never_invokes_the_return_action(self):
        self.assertIn("self.host.collapsed = NO;", STYLE)
        self.assertNotIn(".action(", STYLE)
        self.assertNotIn("sendActionsForControlEvents:", STYLE)
        self.assertIn("owner.timer != timer", STYLE)
        self.assertIn("host.button.tracking", STYLE)
        self.assertIn("UIAccessibilityIsVoiceOverRunning()", STYLE)
        self.assertIn("UIAccessibilityIsSwitchControlRunning()", STYLE)
        self.assertIn("[self.edge addGestureRecognizer:", STYLE)
        self.assertNotIn("[host.window addGestureRecognizer:", STYLE)
        self.assertNotIn("[host addGestureRecognizer:", STYLE)
