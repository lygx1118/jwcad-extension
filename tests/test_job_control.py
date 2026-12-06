import threading
import unittest

from jww_to_dwg.job_control import (
    JobCancelled,
    JobControl,
    activate_job,
    checkpoint,
    deactivate_job,
)
from jww_to_dwg.stage_progress import StageProgressTracker


class JobControlTests(unittest.TestCase):
    def test_checkpoint_raises_after_cancel(self) -> None:
        job = JobControl()
        job.cancel()
        with self.assertRaises(JobCancelled):
            job.checkpoint()

    def test_pause_blocks_until_resume(self) -> None:
        job = JobControl()
        job.pause()
        self.assertTrue(job.is_paused())
        released = threading.Event()

        def worker() -> None:
            job.checkpoint()
            released.set()

        thread = threading.Thread(target=worker)
        thread.start()
        self.assertFalse(released.wait(0.2))
        job.resume()
        thread.join(timeout=2)
        self.assertTrue(released.is_set())
        self.assertFalse(job.is_paused())

    def test_cancel_unblocks_paused_checkpoint(self) -> None:
        job = JobControl()
        job.pause()
        caught: list[BaseException] = []

        def worker() -> None:
            try:
                job.checkpoint()
            except JobCancelled as extra_exc:
                caught.append(extra_exc)

        thread = threading.Thread(target=worker)
        thread.start()
        self.assertTrue(job.is_paused())
        job.cancel()
        thread.join(timeout=2)
        self.assertEqual(len(caught), 1)

    def test_stage_tracker_uses_active_job(self) -> None:
        job = JobControl()
        token = activate_job(job)
        try:
            tracker = StageProgressTracker()
            job.cancel()
            with self.assertRaises(JobCancelled):
                tracker.step("next")
        finally:
            deactivate_job(token)

    def test_checkpoint_without_active_job_is_noop(self) -> None:
        checkpoint()


if __name__ == "__main__":
    unittest.main()
