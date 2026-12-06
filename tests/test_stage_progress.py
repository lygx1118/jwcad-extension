import unittest

from jww_to_dwg.stage_progress import StageProgressTracker


class StageProgressTrackerTests(unittest.TestCase):
    def test_step_increments_and_reports(self) -> None:
        events: list[tuple[int, int, str]] = []

        tracker = StageProgressTracker(lambda current, total, message: events.append((current, total, message)))
        tracker.set_total(3)
        tracker.step("第一步")
        tracker.step("第二步")
        tracker.indeterminate("等待 ODA")
        tracker.step("第三步")

        self.assertEqual(events[0], (1, 3, "第一步"))
        self.assertEqual(events[1], (2, 3, "第二步"))
        self.assertEqual(events[2], (0, 0, "等待 ODA"))
        self.assertEqual(events[3], (3, 3, "第三步"))

    def test_add_steps_extends_total(self) -> None:
        events: list[tuple[int, int, str]] = []
        tracker = StageProgressTracker(lambda current, total, message: events.append((current, total, message)))
        tracker.set_total(2)
        tracker.step("A")
        tracker.add_steps(2)
        tracker.step("B")
        self.assertEqual(events[-1][0], 2)
        self.assertEqual(events[-1][1], 4)


if __name__ == "__main__":
    unittest.main()
