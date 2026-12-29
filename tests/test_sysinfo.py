"""System report: what the driver stack supports."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ember.app import sysinfo as S  # noqa: E402


class AntiLag(unittest.TestCase):
    def test_built_into_the_driver_since_mesa_26_3(self):
        vk = "Device Extensions: count = 2\n\tVK_AMD_anti_lag      : extension revision 1\n\tVK_KHR_swapchain : extension revision 70\n"
        self.assertEqual(S.antilag_support(vk, layer=False), "driver")
        self.assertEqual(S.antilag_support(vk, layer=True), "driver")

    def test_separate_layer_before_that(self):
        self.assertEqual(S.antilag_support("VK_KHR_swapchain : extension revision 70", layer=True), "layer")

    def test_missing_and_unknown_are_not_the_same(self):
        self.assertEqual(S.antilag_support("VK_KHR_swapchain : extension revision 70", layer=False), "none")
        self.assertEqual(S.antilag_support("", layer=False), "unknown")      # vulkaninfo is not installed


if __name__ == "__main__":
    unittest.main()
